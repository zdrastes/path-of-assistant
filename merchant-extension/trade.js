// Shared by the offscreen document and the isolated script on the user's own history tab.
let cooldown = 0;
// The new site's trade client uses /api/trade and scopes fetched IDs to the PoE 2 realm.
const apiPath = origin => origin === "https://pathofexile2.com" ? "/api/trade" : "/api/trade2";
async function request(origin, path, body) {
  if (cooldown > Date.now()) throw Object.assign(new Error("limit"), {wait: Math.ceil((cooldown-Date.now())/1000)});
  const response = await fetch(origin + path, {
    method: body ? "POST" : "GET",
    credentials: "include", redirect: "error", cache: "no-store",
    signal: AbortSignal.timeout(10000),
    headers: body ? {"Content-Type": "application/json"} : {},
    body: body && JSON.stringify(body)
  }).catch(() => { throw new Error("website"); });
  const retry = response.headers.get("Retry-After");
  for (const kind of ["Account","Ip"]) {
    const header = "X-Rate-Limit-" + kind;
    const rules = (response.headers.get(header) || "").split(",");
    (response.headers.get(header+"-State") || "").split(",").forEach((value,i) => {
      const [used, period, lock] = value.split(":").map(Number);
      const limit = Number(rules[i]?.split(":")[0]);
      if (lock || (limit && used >= limit - 1))
        cooldown = Math.max(cooldown, Date.now() + 1000 * Math.max(lock || 0, period || 60));
    });
  }
  if (response.status === 429 || retry) {
    const wait = Number(retry) || (Date.parse(retry) - Date.now()) / 1000;
    cooldown = Math.max(cooldown, Date.now() + 1000 * Math.max(3600, Math.ceil(wait || 0)));
    throw Object.assign(new Error("limit"), { wait: remaining() });
  }
  // An offscreen HTML access challenge doesn't establish that the account signed out.
  if (response.status === 403 && (response.headers.get("cf-mitigated")==="challenge"
      || response.headers.get("content-type")?.includes("text/html"))) throw new Error("website");
  if ([401,403].includes(response.status)) throw new Error("login");
  if (!response.ok) throw new Error("website");
  return response;
}

async function sync({ origin, league, account, history, listings = true }) {
  if (!["https://www.pathofexile.com", "https://ru.pathofexile.com", "https://pathofexile2.com"].includes(origin)
      || typeof league !== "string" || !league || league.length > 180 || /^\.{1,2}$/.test(league)
      || !/^[a-f0-9]{64}$/.test(account)) throw new Error("account");
  const encoded = encodeURIComponent(league);
  async function checkSession() {
    if (origin === "https://pathofexile2.com") {
      const response = await request(origin, "/internal-api/my-account");
      const data = await response.json().catch(() => null);
      const name = data?.name ?? data?.data?.name;
      if (typeof name !== "string" || !name.trim()) throw new Error("profile");
      if (await accountTag(name.trim()) !== account) throw new Error("account");
      return name.trim();
    }
    const page = await request(origin, "/trade2/search/poe2/" + encoded);
    // Detached template: do not activate any scripts, images, forms or frames.
    const template = document.createElement("template");
    template.innerHTML = await page.text();
    const name = profile(template.content);
    if (!name) throw new Error("login");
    if (await accountTag(name) !== account) throw new Error("account");
    return name;
  }
  // Only an initial offscreen account check can be inconclusive. A failure
  // after any account data has been read must still abort the entire batch.
  const seller = await checkSession().catch(e => {
    if (origin === "https://pathofexile2.com" && e.message === "login") e.checkPage = true;
    throw e;
  });

  const batch = {league, account, history:false, sales: [], listings: [], partial: false};
  let historyError;
  if (history) {
    try {
      const data = await (await request(origin, apiPath(origin) + "/history/poe2/" + encoded)).json();
      if (!Array.isArray(data?.result)) throw new Error("format");
      const result = readRows(data.result, league);
      await checkSession();
      if (result.skipped && !result.rows.length) throw new Error("format");
      batch.history = true;
      batch.sales = result.rows.slice(0, 250);
      batch.history_partial = batch.partial = result.skipped > 0 || result.rows.length > 250;
    } catch (e) {
      // A different account, expired session or rate limit stops all further requests.
      if (["account","login","profile"].includes(e.message) || remaining(e)) throw e;
      historyError = e.message === "website" ? "website" : "format";
    }
  }
  if (!listings) return batch.history ? {batch,wait:remaining()} : {error:historyError || "format",wait:remaining()};
  const result = await readListings(origin, encoded, seller, batch);
  if (!batch.history && !batch.listings_checked && !batch.listings.length)
    return {error:result.listingError || historyError || "format", historyError, listingError:result.listingError, wait:result.wait};
  return {...result, historyError};
}

async function readListings(origin, encoded, seller, batch) {
  const {league} = batch;
  let listingTotal;
  try {
    const query = { query: { status: {option: "securable"},
      filters: {trade_filters: {filters: {account: {input: seller}}}} }, sort: {indexed:"desc"} };
    const search = await (await request(origin, apiPath(origin) + "/search/poe2/" + encoded, query)).json();
    if (!Array.isArray(search?.result) || !search.id || (!search.result.length && search.total > 0))
      throw new Error("format");
    if (Number.isSafeInteger(search.total) && search.total >= search.result.length) listingTotal = search.total;
    // The site can cap the first result window at 50 IDs. Request only unseen IDs from the other end.
    const all = [...new Set(search.result)].slice(0, 250);
    let incomplete = all.length !== search.result.length;
    const deadline = Date.now() + 18000;
    const seen = new Set();
    async function pages(all, queryId) {
      for (let offset = 0; offset < all.length; offset += 10) {
        // Wait out short rate windows without losing already read pages. Longer locks go to the scheduler.
        if (cooldown > Date.now() && cooldown < deadline)
          await new Promise(resolve => setTimeout(resolve, cooldown - Date.now() + 100));
        const ids = all.slice(offset, offset+10);
        if (!ids.every(id => typeof id === "string" && /^[\w-]+$/.test(id))) throw new Error("format");
        const data = await (await request(origin, apiPath(origin) + "/fetch/" + ids.join(",") +
          "?query=" + encodeURIComponent(queryId) + (origin === "https://pathofexile2.com" ? "&realm=poe2" : ""))).json();
        if (!Array.isArray(data.result) || data.result.length > ids.length) throw new Error("format");
        const result = readRows(data.result, league, seller);
        if (!result.rows.length) throw new Error("rows");
        for (const row of result.rows) {
          if (row.id && seen.has(row.id)) { incomplete = true; continue; }
          seen.add(row.id);
          batch.listings.push(row);
        }
        incomplete ||= result.rows.length !== ids.length;
      }
    }
    await pages(all, search.id);
    if (listingTotal > all.length && all.length >= 50 && all.length < 250) {
      if (cooldown > Date.now() && cooldown < deadline)
        await new Promise(resolve => setTimeout(resolve, cooldown - Date.now() + 100));
      const tail = await (await request(origin, apiPath(origin) + "/search/poe2/" + encoded,
        {...query, sort:{indexed:"asc"}})).json();
      if (!Array.isArray(tail?.result) || !tail.id) throw new Error("format");
      const requested = new Set(all);
      const extra = [...new Set(tail.result)].filter(id => !requested.has(id)).slice(0, 250-all.length);
      await pages(extra, tail.id);
      if (tail.total !== listingTotal) incomplete = true;
    }
    incomplete ||= listingTotal > batch.listings.length;
    batch.listings_partial = incomplete;
    batch.partial ||= incomplete;
  } catch (e) {
    // A failed second page must not replace the last usable snapshot with the first ten rows.
    batch.listings = [];
    batch.partial = true;
    const listingError = ["login","website","limit","rows"].includes(e.message) ? e.message : "format";
    return {batch, listingError, wait:remaining(e)};
  }
  batch.listings_checked = true;
  if (listingTotal != null) batch.listing_total = listingTotal;
  return {batch, listingTotal, wait: remaining()};
}

function remaining(error) {
  return Math.max(0, error?.wait || 0, Math.ceil((cooldown-Date.now())/1000));
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.tab || msg.type !== "merchant-sync"
      || (sender.url && sender.url !== chrome.runtime.getURL("worker.js"))) return;
  sync(msg).then(reply, e => reply({error: e.message, wait: remaining(e), checkPage: !!e.checkPage}));
  return true;
});
