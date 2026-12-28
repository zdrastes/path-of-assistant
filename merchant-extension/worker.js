const storage = chrome.storage.local;
const code = /^(876[5-9]|877[0-5])\.[\w-]{32}$/;
const trade = ["https://www.pathofexile.com/trade2/*", "https://ru.pathofexile.com/trade2/*"];
const poe2 = "https://pathofexile2.com";
const modernPages = [poe2 + "/trade/*", poe2 + "/ru/trade/*"];
const minute = 60000;
const schedule = () => chrome.alarms.create("merchant", {periodInMinutes: 5});
storage.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
async function startSchedule() {
  await schedule();
  await run();
}
chrome.runtime.onStartup.addListener(startSchedule);
chrome.runtime.onInstalled.addListener(startSchedule);

async function send({key, account}, signal, batch) {
  if (!code.test(key)) throw new Error("key");
  signal.throwIfAborted();
  const local = "http://127.0.0.1:" + key.slice(0,4) + "/api/overlay/merchant/sync";
  let response;
  try {
    response = await fetch(local, {method: "POST", credentials: "omit", redirect: "error",
      signal: AbortSignal.any([signal, AbortSignal.timeout(6000)]),
      headers: {"Content-Type":"application/json","X-Poa-Link": key, "X-Poa-Account":account},
      body: JSON.stringify(batch ?? null)});
  } catch { throw new Error("offline"); }
  if (response.status === 403) throw new Error("key");
  if (response.status === 409) throw new Error("account");
  if (!response.ok) throw new Error("format");
  return response.json();
}

async function backgroundSync(link, history, signal) {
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
      type:"merchant-sync", origin, league:link.league, account:link.account, history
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

async function visibleHistory(link, signal) {
  const tabs = await chrome.tabs.query({url:modernPages});
  let error = "tab";
  for (const tab of tabs) {
    if (tab.discarded || !/^https:\/\/pathofexile2\.com\/(ru\/)?trade\/history\/?([?#]|$)/.test(tab.url)) continue;
    const {account,league} = link;
    const info = await chrome.tabs.sendMessage(tab.id, {type:"read-history",account,league}).catch(() => null);
    if (info?.error) { error = info.error; continue; }
    if (!info?.sales?.length || info.account !== account || info.league !== league) continue;
    if ((await storage.get("link")).link?.key !== link.key) return;
    const result = await send(link,signal,{account,league,history:true,partial:true,listings:[],sales:info.sales});
    signal.throwIfAborted();
    await storage.set({status:"page",lastHistory:Date.now(),added:result.added});
    return {status:"page"};
  }
  return {status:error};
}

let active;
async function run(key, useModern = false) {
  if (active) return {status:"busy"};
  active = new AbortController();
  const {signal} = active;
  try {
    const saved = await storage.get(["link", "next", "historyAt", "blocked", "modernAt"]);
    if (!saved.link && !key) return;
    if (!key && !useModern && (saved.next > Date.now() || saved.blocked > Date.now())) return;
    const link = key ? await pair(key) : {...saved.link};
    // The local server must accept the key before any website request.
    if (!(await send(link, signal)).ready) throw new Error("offline");
    signal.throwIfAborted();
    if (key) {
      await storage.remove(["checked","lastHistory","added","background"]);
      signal.throwIfAborted();
      await storage.set({link, status:"waiting"});
      await schedule();
    }
    const now = Date.now();
    if (useModern === "page") return await visibleHistory(link,signal);
    const switching = useModern && new URL(link.path).origin !== poe2;
    if (saved.blocked > now || (saved.next > now && (!switching || saved.modernAt > now))) return {status:"waiting"};
    if (switching) link.path = poe2 + "/trade/history";
    const history = switching || !!key || !(saved.historyAt > now);
    // Reserve the slot before making requests, even across a browser restart.
    await storage.set({next: now + 5*minute, ...(switching ? {modernAt: now + 5*minute} : {})});
    const res = await backgroundSync(link, history, signal);
    if (res.wait) await storage.set({blocked: Date.now() + res.wait*1000});
    if (signal.aborted || (await storage.get("link")).link?.key !== link.key) return;
    if (res.error) throw new Error(res.error);
    const result = await send(link, signal, res.batch);
    signal.throwIfAborted();
    const status = res.wait ? "limit" : res.batch.partial ? "partial" : "ok";
    await storage.set({status, checked: now, background:true, ...(switching ? {link} : {}),
      ...(history ? {historyAt:now + 20*minute, lastHistory: now, added: result.added} : {})});
    return {status};
  } catch (e) {
    if (signal.aborted) return;
    const status = ["format","key","account","login","profile","tab","offline","limit"].includes(e.message) ? e.message : "website";
    await storage.set({status});
    return {status};
  } finally { active = null; }
}

async function stop() {
  active?.abort();
  // Closing our temporary document also cancels its pending network requests.
  await Promise.all([
    chrome.offscreen.closeDocument().catch(() => {}),
    storage.remove(["link","status","checked","lastHistory","added","background"])
  ]);
}

chrome.alarms.onAlarm.addListener(a => { if (a.name === "merchant") void run(); });
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.url !== chrome.runtime.getURL("popup.html")) return;
  if (msg.type === "start" && code.test(msg.key)) run(msg.key).then(reply);
  else if (msg.type === "modern") run(null,true).then(reply);
  else if (msg.type === "page") run(null,"page").then(reply);
  else if (msg.type === "stop") stop().then(() => reply({}));
  else return;
  return true;
});
