const storage = chrome.storage.local;
const code = /^(876[5-9]|877[0-5])\.[\w-]{32}$/;
const trade = ["https://www.pathofexile.com/trade2/*", "https://ru.pathofexile.com/trade2/*"];
const poe2 = "https://pathofexile2.com";
const modernPages = [poe2 + "/trade/*", poe2 + "/ru/trade/*"];
const minute = 60000;
// Align the next alarm with the reserved slot. A fixed five-minute tick can fall
// just before the deadline and turn every five-minute check into ten minutes.
function listingRetryAt(saved) {
  // At most one extra check per temporary tab cycle. Never shorten a site pause.
  if (saved.listingError !== "limit" || !saved.listingAt || saved.retriedPageAt === saved.pageAt) return Infinity;
  return Math.max(saved.listingAt, saved.blocked || 0);
}
function dueAt(saved, now) {
  if (saved.autoPage && saved.windowWait)
    return Math.max(saved.blocked||0,saved.pageAt||0,saved.retryAt||0,saved.next||0,saved.listingAt||0,saved.historyAt||0);
  const {next,autoPage,retryFeed,pageAt,blocked,retryAt,historyAt} = saved;
  const due = autoPage && retryFeed > now ? Math.min(pageAt || now, retryFeed, listingRetryAt(saved))
    : Math.min(next || 0, historyAt || Infinity);
  return Math.max(blocked || 0, retryAt || 0, due || 0);
}
async function schedule() {
  const saved = await storage.get(["next","historyAt","autoPage","retryFeed","pageAt","blocked","listingAt","listingError","retriedPageAt","retryAt","windowWait"]);
  const now = Date.now();
  const when = dueAt(saved,now);
  await chrome.alarms.create("merchant", {periodInMinutes:5, ...(when > now ? {when} : {})});
}
storage.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
// No downloaded code or management permission. Chrome rereads this unpacked folder itself.
// Record the requested package before reload: a stale folder cannot cause a restart loop.
let reloading=false;
function newer(target,current) {
  const local=current.split(".").map(Number), remote=target.split(".").map(Number);
  for(let i=0;i<4;i++){
    const diff=(remote[i]||0)-(local[i]||0);
    if(diff) return diff>0;
  }
  return false;
}
async function considerReload(link,target) {
  if (!target || typeof target.version!=="string" || !/^\d{1,5}(?:\.\d{1,5}){2,3}$/.test(target.version)
      || typeof target.revision!=="string" || !/^[a-f0-9]{64}$/.test(target.revision)) return;
  const local=chrome.runtime.getManifest().version;
  const s=await storage.get(["link","loadedPackage","reloadAttempt"]);
  if (active || reloading || s.link?.key!==link.key || s.link.account!==link.account) return;
  if (target.version!==local && !newer(target.version,local)) return;
  const pkg={version:target.version,revision:target.revision};
  if (target.version===local && (!s.loadedPackage || s.loadedPackage.version!==local)) {
    await storage.set({loadedPackage:pkg});
    return;
  }
  if (s.loadedPackage?.revision===pkg.revision || s.reloadAttempt?.revision===pkg.revision) return;
  reloading=true;
  try {
    await storage.set({reloadAttempt:pkg});
    const latest=await storage.get("link");
    if (latest.link?.key!==link.key || active) {
      await storage.remove(["reloadAttempt"]);
      reloading=false;
      return;
    }
    chrome.runtime.reload();
  } catch {
    // The persistent attempt prevents retries if Chrome refuses to reload.
  } finally {
    reloading=false;
  }
}

// A heartbeat goes only to the paired localhost server. It never advances either feed.
async function report() {
  const s = await storage.get(["link","next","historyAt","autoPage","retryFeed","pageAt","blocked","listingAt",
    "listingError","retriedPageAt","retryAt","status","attempted","checked","historyError",
    "loadedPackage","reloadAttempt","reloaded","verifiedPackage","historyPartial","listingsPartial","windowWait"]);
  if (!s.link || !code.test(s.link.key)) return;
  const now=Date.now(), due=dueAt(s,now);
  const version=chrome.runtime.getManifest().version;
  const completed=s.status==="limit" && s.blocked && s.blocked<=now && s.checked>=s.attempted
    && !s.historyError && !s.listingError;
  const fields={status:s.blocked>now?"limit":completed?(s.historyPartial||s.listingsPartial?"partial":"ok"):s.status||"waiting",version,
    revision:s.loadedPackage?.version===version?s.loadedPackage.revision:null,
    reload_failed:!!s.reloadAttempt && !reloading,reloaded:s.reloaded||null,
    next:Math.ceil((due>now?due:now+5*minute)/1000),
    blocked:s.blocked>now?Math.ceil(s.blocked/1000):null,
    checked:s.attempted||s.checked?Math.floor((s.attempted||s.checked)/1000):null,
    history_error:s.historyError||null,listing_error:s.listingError||null};
  const response=await fetch("http://127.0.0.1:"+s.link.key.slice(0,4)+"/api/overlay/merchant/monitor",{
    method:"POST",credentials:"omit",redirect:"error",signal:AbortSignal.timeout(4000),
    headers:{"Content-Type":"application/json","X-Poa-Link":s.link.key,"X-Poa-Account":s.link.account},
    body:JSON.stringify(fields)
  }).catch(()=>null);
  if (!response?.ok) return;
  const data=await response.json().catch(()=>null);
  if (data?.ok) {
    await considerReload(s.link,data.extension);
    if (!reloading && s.verifiedPackage!==version && fields.revision && fields.revision===data.extension?.revision &&
        version===data.extension?.version && (await storage.get("link")).link?.key===s.link.key)
      await storage.set({verifiedPackage:version});
  }
  if (data?.ok && data.recheck===true && !active && !reloading && (await storage.get("link")).link?.key===s.link.key)
    await run(null,"recheck");
}
async function tick() {
  try { await run(); } finally { await report(); }
}
async function startSchedule() {
  await chrome.alarms.create("merchant-local",{periodInMinutes:1});
  await schedule();
  await tick();
}
async function installed() {
  const {reloadAttempt,autoPage,status,link,blocked,pageAt,next,listingAt,historyAt,retryAt}=await storage.get(
    ["reloadAttempt","autoPage","status","link","blocked","pageAt","next","listingAt","historyAt","retryAt"]);
  if (reloadAttempt?.version===chrome.runtime.getManifest().version) {
    await storage.set({loadedPackage:reloadAttempt,reloaded:Math.floor(Date.now()/1000)});
    await storage.remove(["reloadAttempt"]);
    // Older versions reported every HTML 403 as a logout. Recheck once in the
    // already authorised page mode, preserving all reserved site deadlines.
    const recover = ["1.13.4","1.13.5","1.13.6","1.13.7"].includes(reloadAttempt.version) ? ["tab","website","login"].includes(status)
      : reloadAttempt.version==="1.13.3" ? status==="tab"
      : ["1.13.0","1.13.1","1.13.2"].includes(reloadAttempt.version) && status==="login";
    if (recover && autoPage && link?.path?.startsWith(poe2+"/")) {
      const due=Math.max(Date.now()+3000,blocked||0,pageAt||0,next||0,listingAt||0,historyAt||0,retryAt||0);
      await storage.set({retryFeed:due+20*minute,retryAt:due});
    }
    // The trade schedule was already reserved before reloading. Only acknowledge locally.
    await chrome.alarms.create("merchant-local",{periodInMinutes:1});
    await schedule();
    await report();
    return;
  }
  await startSchedule();
}
chrome.runtime.onStartup.addListener(startSchedule);
chrome.runtime.onInstalled.addListener(installed);
async function windowReady(win) {
  if (win.type!=="normal" || win.incognito) return;
  const saved = await storage.get(["windowWait","link","autoPage"]);
  if (saved.windowWait && saved.autoPage && saved.link) await tick();
}
chrome.windows?.onCreated?.addListener(windowReady);

async function send({key, account}, signal, batch) {
  if (!code.test(key)) throw new Error("key");
  signal.throwIfAborted();
  const local = "http://127.0.0.1:" + key.slice(0,4) + "/api/overlay/merchant/sync";
  let response;
  try {
    response = await fetch(local, {method: "POST", credentials: "omit", redirect: "error",
      signal: AbortSignal.any([signal, AbortSignal.timeout(batch ? 24000 : 6000)]),
      headers: {"Content-Type":"application/json","X-Poa-Link": key, "X-Poa-Account":account},
      body: JSON.stringify(batch ?? null)});
  } catch {
    // The local parser can still be saving the item profiles after the client timed out.
    // Replaying the write could double-count a receipt. Let the next scheduled check reconcile it.
    throw new Error(batch ? "unconfirmed" : "offline");
  }
  if (response.status === 403) throw new Error("key");
  if (response.status === 409) throw new Error("account");
  if (!response.ok) throw new Error("local_error");
  const result = await response.json().catch(() => null);
  if (batch && !Number.isSafeInteger(result?.added)) throw new Error("unconfirmed");
  return result;
}

async function backgroundSync(link, history, signal, listings) {
  // v1.0 stored a league URL. Only use its trusted origin, never an arbitrary path.
  const {origin} = new URL(link.path);
  if (origin !== poe2 && !trade.includes(origin + "/trade2/*")) throw new Error("account");
  const contexts = await chrome.runtime.getContexts({contextTypes:["OFFSCREEN_DOCUMENT"]});
  if (contexts.length) await chrome.offscreen.closeDocument();
  signal.throwIfAborted();
  await chrome.offscreen.createDocument({
    url: "sync.html", reasons: ["DOM_PARSER"],
    justification: "Проверка профиля торговца по HTML страницы перед загрузкой личных продаж."
  });
  try {
    signal.throwIfAborted();
    const response = await chrome.runtime.sendMessage({
      type:"merchant-sync", origin, league:link.league, account:link.account, history, listings
    });
    if (!response?.batch && !response?.error) throw new Error("format");
    return response;
  } finally {
    await chrome.offscreen.closeDocument().catch(() => {});
  }
}

async function pair(key) {
  const tabs = await chrome.tabs.query({url:[...trade,...modernPages], active:true, lastFocusedWindow:true});
  const tab = tabs.find(t => !t.discarded);
  if (!tab) throw new Error("tab");
  const info = await chrome.tabs.sendMessage(tab.id, {type:"identify"}).catch(() => null);
  if (!info?.league || !info.account) throw new Error(info?.error || "tab");
  const url = new URL(tab.url);
  const path = url.origin + url.pathname.split("/").slice(0,5).join("/");
  return {key, account:info.account, league:info.league, path};
}

const syncFields = ["verifiedPackage","attempted","failures","retryAt","checked","lastHistory","added","background","autoPage","lastTab","retryFeed","tabIssue",
  "historyCount","lastListings","listingCount","listingTotal","listingError","historyError","historyAt","retriedPageAt","detailCount",
  "historyPartial","listingsPartial","windowWait","pageSignedOut"];

// A successful read of one feed must never advance the other feed's clock.
async function deliver(link, signal, res, source, extra = {}) {
  const {batch, historyError, listingError, wait} = res;
  const result = await send(link, signal, batch);
  signal.throwIfAborted();
  const now = Date.now();
  const status = wait ? "limit" : historyError || listingError ? "partial"
    : source === "page" ? "page" : batch.partial ? "partial" : "ok";
  // 84 listings take nine fetch pages plus searches. Scale down full scans, keep receipts at 20 min.
  const interval = Math.min(20,Math.max(5,Math.ceil((batch.listings?.length||0)/25)*5))*minute;
  await storage.set({status, checked:now, background:source !== "page", ...extra, failures:0,retryAt:0,
    ...(!historyError && !listingError ? {pageSignedOut:false,windowWait:false,tabIssue:null} : {}),
    ...(batch.listings_checked && interval>5*minute ? {next:now+interval,listingAt:now+interval} : {}),
    ...(batch.history ? {historyAt:now + 20*minute, lastHistory:now, added:result.added, historyError:historyError || null,
        historyPartial:!!(batch.history_partial ?? batch.partial),
        historyCount:(batch.sales || []).length, detailCount:(batch.sales || []).filter(s=>s.details).length}
      : historyError ? {historyError} : {}),
    ...(batch.listings_checked ? {lastListings:now, listingCount:batch.listings.length,
        listingTotal:res.listingTotal ?? null, listingError:null, listingsPartial:!!batch.listings_partial}
      : listingError ? {listingError} : {})});
  return {status};
}

const historyPage = url => /^https:\/\/pathofexile2\.com\/(ru\/)?trade\/history\/?([?#]|$)/.test(url);
async function visibleHistory(link, signal, temporary = null, includeListings = true, waitForRows = false, listingsOnly = false) {
  const tabs = temporary ? [temporary] : await chrome.tabs.query({url:modernPages});
  let error = "tab";
  for (const tab of tabs) {
    if (tab.discarded || !historyPage(tab.url)) continue;
    const {account,league} = link;
    signal.throwIfAborted();
    const includeDetails = !listingsOnly && !((await storage.get("blocked")).blocked > Date.now());
    const info = await chrome.tabs.sendMessage(tab.id, {type:"read-history",account,league,
      includeListings, includeDetails, waitForRows, listingsOnly}).catch(e => {
        // A missing receiver has not started any requests. A disconnected port
        // could have sent a full search already, never replay it in this cycle.
        if (temporary && !/receiving end does not exist/i.test(e.message)) throw new Error("website");
        return null;
      });
    if (info?.error) {
      error = info.error;
      if (info.wait > 0) await storage.set({blocked:Date.now()+info.wait*1000});
      if (error === "login") throw new Error(error);
      if (info.wait) break;
      continue;
    }
    if (!info || info.account !== account || info.league !== league) continue;
    if (signal.aborted || (await storage.get("link")).link?.key !== link.key) return;
    if (info.wait > 0) await storage.set({blocked:Date.now()+info.wait*1000});
    const history = !listingsOnly && (!!info.sales?.length || !!info.fullHistory);
    const listings = includeListings ? info.listings || [] : [];
    const listings_checked = !!(includeListings && info.listings_checked);
    if (includeListings) await storage.set({next:Date.now()+5*minute,listingAt:Date.now()+5*minute});
    if (!history && !listings_checked && !listings.length) {
      const status = info.wait ? "limit" : info.listingError || info.historyError || "receipts";
      await storage.set({status, ...(!listingsOnly ? {historyError:info.historyError || "receipts"} : {}),
        ...(includeListings ? {listingError:info.listingError || status} : {})});
      return {status};
    }
    return deliver(link,signal,{
      batch:{account,league,history,history_partial:!info.fullHistory,
        partial:(!listingsOnly && !info.fullHistory) || !!info.listingsPartial,listings,listings_checked,
        ...(listings_checked ? {listings_partial:!!info.listingsPartial, listing_total:info.listingTotal} : {}),
        sales:history ? info.sales : []},
      historyError:info.historyError || (history || listingsOnly ? null : "receipts"),
      listingError:info.listingError || (includeListings && !listings_checked && info.wait ? "limit" : null),
      listingTotal:info.listingTotal, wait:info.wait
    },listingsOnly ? "background" : "page",{...(temporary ? {lastTab:Date.now()} : {}),link:{...link,path:historyUrl}});
  }
  if (!signal.aborted && !waitForRows) await storage.set({status:error,...(!listingsOnly ? {historyError:error} : {}),
    ...(includeListings ? {listingError:error} : {})});
  return {status:error};
}

const historyUrl = poe2 + "/trade/history";
async function waitForWindow(signal, includeListings, reason) {
  signal.throwIfAborted();
  await storage.set({status:"tab",tabIssue:reason,windowWait:true,historyError:"tab",
    ...(includeListings ? {listingError:"tab"} : {})});
  return {status:"tab"};
}
async function temporaryHistory(link, signal, includeListings = true) {
  const host = chrome.windows && (await chrome.windows.getAll({windowTypes:["normal"]}))
    .filter(w=>!w.incognito && w.type==="normal").sort((a,b)=>Number(b.focused)-Number(a.focused))[0];
  if (chrome.windows && !host) return waitForWindow(signal,includeListings,"window");
  signal.throwIfAborted();
  let tab;
  try {
    tab = await chrome.tabs.create({url:historyUrl,active:false,...(host ? {windowId:host.id} : {})});
  } catch {
    return waitForWindow(signal,includeListings,"create");
  }
  let touched = tab.active;
  let observedUrl;
  const onActivate = event => { if (event.tabId === tab.id) touched = true; };
  chrome.tabs.onActivated.addListener(onActivate);
  try {
    signal.throwIfAborted();
    await storage.set({pageAt:Date.now()+20*minute,windowWait:false});
    let result = {status:"tab"}, tabIssue = "loading", empty = 0;
    // At document_end the trade UI can be ready long before images finish.
    // Allow locale/trailing slash redirects. Stop on subsequent navigation.
    for (let n=0; n<60; n++) {
      signal.throwIfAborted();
      const current = await chrome.tabs.get(tab.id).catch(() => null);
      if (!current || touched || current.active) { tabIssue = "interrupted"; break; }
      if (!current.pendingUrl && /^https:\/\/pathofexile2\.com\/(ru\/)?login\/?([?#]|$)/.test(current.url))
        throw new Error("login");
      if (observedUrl && observedUrl !== current.url) { tabIssue = "redirect"; break; }
      if (current.discarded) tabIssue = "discarded";
      else if (current.url && !historyPage(current.url) && !current.pendingUrl) tabIssue = "redirect";
      if (historyPage(current.url) && !current.pendingUrl && !current.discarded) {
        observedUrl = current.url;
        tabIssue = "receiver";
        const waitForRows = n < 59 && empty < 10;
        result = await visibleHistory(link,signal,current,includeListings,waitForRows);
        if (!result || !["profile","league","tab","receipts"].includes(result.status) || !waitForRows) break;
        if (result.status === "receipts") empty++;
        if ((await storage.get("blocked")).blocked > Date.now()) break;
      }
      await new Promise(resolve => setTimeout(resolve,500));
    }
    if (result && !signal.aborted && !["ok","partial","page","limit"].includes(result.status))
      await storage.set({...result,tabIssue:result.status==="tab"?tabIssue:null,
        historyError:result.status,...(includeListings ? {listingError:result.status} : {})});
    return result;
  } catch (e) {
    if (!signal.aborted && e.message==="login") await storage.set({pageSignedOut:true});
    throw e;
  } finally {
    const current = await chrome.tabs.get(tab.id).catch(() => null);
    if (!touched && current && !current.active && !current.pinned && !current.pendingUrl &&
        (current.url === (observedUrl || historyUrl) || /^https:\/\/pathofexile2\.com\/(ru\/)?login\/?([?#]|$)/.test(current.url)))
      await chrome.tabs.remove(tab.id).catch(() => {});
    chrome.tabs.onActivated.removeListener(onActivate);
  }
}

let active;
async function run(key, action = "") {
  if (active || reloading) return {status:"busy"};
  active = new AbortController();
  const {signal} = active;
  let checkingHistory = false, checkingListings = false;
  try {
    const saved = await storage.get(["retryAt","link","next","historyAt","blocked","modernAt","autoPage","pageAt","retryFeed","listingAt","listingError","retriedPageAt","windowWait","pageSignedOut"]);
    if (!saved.link && !key) return;
    const scheduled = !key && !action;
    const fallback = scheduled && saved.autoPage && (saved.windowWait || saved.retryFeed > Date.now());
    const retryListings = fallback && saved.pageAt > Date.now() && listingRetryAt(saved) <= Date.now();
    if (scheduled && dueAt(saved,Date.now()) > Date.now()) return;
    checkingHistory = !retryListings && (!!key || !!action || fallback || !!saved.retryFeed || !(saved.historyAt > Date.now()));
    checkingListings = !(saved.blocked > Date.now() || saved.listingAt > Date.now());
    await storage.set({attempted:Date.now()});
    const link = key ? await pair(key) : {...saved.link};
    // The local server must accept the key before any website request.
    if (!(await send(link, signal))?.ready) throw new Error("offline");
    signal.throwIfAborted();
    if (key) {
      await storage.remove(syncFields);
      signal.throwIfAborted();
      await storage.set({link, status:"waiting", attempted:Date.now()});
      await schedule();
    }
    const now = Date.now();
    const listingsDue = !(saved.blocked > now || saved.listingAt > now);
    if (retryListings) {
      // Only reuse an already open, verified history page. No new tab and no stale receipts.
      await storage.set({retriedPageAt:saved.pageAt});
      return await visibleHistory(link,signal,null,true,false,true);
    }
    if (action === "recheck" && saved.autoPage && new URL(link.path).origin===poe2) {
      const due=Math.max(saved.blocked||0,saved.pageAt||0,saved.next||0,saved.historyAt||0,saved.listingAt||0,saved.retryAt||0);
      if (due>now) {
        // Queue one user-requested retry after all reserved site windows.
        await storage.set({retryFeed:due+60*minute,retryAt:due});
        return {status:"waiting"};
      }
      await storage.set({retryFeed:now+60*minute});
      return await temporaryHistory(link,signal,true);
    }
    if (action === "page") return await visibleHistory(link,signal,null,listingsDue);
    if (action === "enable" || fallback) {
      if (action === "enable") {
        await storage.set({autoPage:true, retryFeed:now + 60*minute});
        await schedule();
      }
      if (saved.blocked > now || saved.pageAt > now) return {status:"waiting"};
      return await temporaryHistory(link,signal,listingsDue);
    }
    const switching = !!action && action!=="recheck" && new URL(link.path).origin !== poe2;
    if (saved.blocked > now || (saved.next > now && !(saved.historyAt && saved.historyAt <= now)
        && (!switching || saved.modernAt > now))) return {status:"waiting"};
    if (switching) link.path = poe2 + "/trade/history";
    const history = switching || !!key || !!saved.retryFeed || !(saved.historyAt > now);
    checkingHistory = history;
    checkingListings = listingsDue;
    if (!history && !listingsDue) {
      await storage.set({next:saved.listingAt});
      return {status:"waiting"};
    }
    // Reserve the slot before making requests, even across a browser restart.
    const slot = now + 5*minute;
    await storage.set({next:listingsDue ? slot : saved.listingAt, ...(history && (saved.historyAt || !listingsDue) ? {historyAt:slot} : {}),
      ...(switching ? {modernAt:slot} : {})});
    const res = await backgroundSync(link, history, signal, listingsDue);
    if (res.wait) await storage.set({blocked: Date.now() + res.wait*1000});
    if (signal.aborted || (await storage.get("link")).link?.key !== link.key) return;
    if (res.listingError || res.batch?.listings_checked) await storage.set({listingAt:now + 5*minute});
    const issue = res.error || res.historyError || res.listingError;
    if (scheduled && saved.autoPage && !saved.pageSignedOut && !res.wait && !res.batch &&
        res.checkPage && res.error==="login" && new URL(link.path).origin===poe2) {
      // Initial offscreen request had no usable session. Verify once in the
      // paired first-party page, after every already reserved request window.
      const due=Math.max(slot,saved.pageAt||0,saved.historyAt||0,saved.listingAt||0,saved.next||0);
      await storage.set({retryFeed:due+60*minute,retryAt:due,status:"waiting",tabIssue:"session"});
      return {status:"waiting"};
    }
    const retryPage = scheduled && !res.wait && ![res.error,res.historyError,res.listingError].includes("login")
      && ["website","profile","format","rows"].includes(issue);
    let result;
    if (res.batch) {
      result = await deliver(link,signal,res,"background",{
        retryFeed:0, ...(switching ? {link} : {})
      });
    }
    if (retryPage && saved.autoPage) {
      await storage.set({retryFeed:now + 60*minute});
      if (!(saved.pageAt > now)) return await temporaryHistory(link,signal,listingsDue && !res.batch?.listings_checked);
    }
    if (res.error) {
      throw Object.assign(new Error(res.error),{listingError:res.listingError,historyError:res.historyError});
    }
    return result;
  } catch (e) {
    if (signal.aborted) return;
    const status = ["format","local_error","key","account","login","profile","tab","offline","unconfirmed","limit","rows"].includes(e.message) ? e.message : "website";
    const failures=Math.min(4,((await storage.get("failures")).failures||0)+1);
    const retryAt=Date.now()+Math.min(30,5*2**(failures-1))*minute;
    if (!signal.aborted) await storage.set({status,failures,retryAt,...(status === "login" ? {retryFeed:0} : {}),
      ...(checkingHistory ? {historyError:e.historyError || status} : {}),
      ...(checkingListings ? {listingError:e.listingError || status} : {})});
    return {status};
  } finally {
    active = null;
    if (!signal.aborted) await schedule();
  }
}

async function stop() {
  active?.abort();
  // Closing our temporary document also cancels its pending network requests.
  await Promise.all([
    chrome.offscreen.closeDocument().catch(() => {}),
    storage.remove(["link","status",...syncFields])
  ]);
}

chrome.alarms.onAlarm.addListener(a => {
  if (a.name === "merchant") void tick();
  if (a.name === "merchant-local") void report();
});
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.url !== chrome.runtime.getURL("popup.html")) return;
  if (msg.type === "start" && code.test(msg.key)) run(msg.key).then(reply).then(report);
  else if (msg.type === "modern") run(null,"modern").then(reply).then(report);
  else if (msg.type === "enable") run(null,"enable").then(reply).then(report);
  else if (msg.type === "disable") {
    active?.abort();
    storage.remove(["autoPage","retryFeed","lastTab","windowWait"]).then(schedule).then(() => reply({}));
  }
  else if (msg.type === "page") run(null,"page").then(reply).then(report);
  else if (msg.type === "stop") stop().then(() => reply({}));
  else return;
  return true;
});
