// Shared by the offscreen document and the isolated script on the user's own history tab.
let cooldown = 0;
async function request(origin, path, body) {
  if (cooldown > Date.now()) throw Object.assign(new Error("limit"), {wait: Math.ceil((cooldown-Date.now())/1000)});
  const response = await fetch(origin + path, {
    method: body ? "POST" : "GET",
    credentials: "include", redirect: "error", cache: "no-store",
    signal: AbortSignal.timeout(10000),
    headers: body ? {"Content-Type": "application/json"} : {},
    body: body && JSON.stringify(body)
  });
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
    throw Object.assign(new Error("limit"), { wait: Math.max(3600, Math.ceil(wait || 0)) });
  }
  if ([401,403].includes(response.status)) throw new Error("login");
  if (!response.ok) throw new Error("website");
  return response;
}

async function sync({ origin, league, account, history }) {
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
  const seller = await checkSession();

  const batch = {league, account, history, sales: [], listings: [], partial: false};
  if (history) {
    const data = await (await request(origin, "/api/trade2/history/poe2/" + encoded)).json();
    if (!Array.isArray(data.result)) throw new Error("format");
    const result = readRows(data.result, league);
    await checkSession();
    batch.sales = result.rows.slice(0, 250);
    batch.partial = result.skipped > 0 || result.rows.length > 250;
  }
  return readListings(origin, encoded, seller, batch);
}

async function readListings(origin, encoded, seller, batch) {
  const {league, history} = batch;
  try {
    const query = { query: { status: {option: "securable"},
      filters: {trade_filters: {filters: {account: {input: seller}}}} }, sort: {indexed:"desc"} };
    const search = await (await request(origin, "/api/trade2/search/poe2/" + encoded, query)).json();
    if (!Array.isArray(search.result) || !search.id) throw new Error("format");
    batch.partial ||= search.total > 20 || search.result.length > 20;
    for (let offset = 0; offset < Math.min(search.result.length, 20); offset += 10) {
      const ids = search.result.slice(offset, offset+10);
      if (!ids.every(id => typeof id === "string" && /^[\w-]+$/.test(id))) throw new Error("format");
      const data = await (await request(origin, "/api/trade2/fetch/" + ids.join(",") +
        "?query=" + encodeURIComponent(search.id))).json();
      if (!Array.isArray(data.result) || data.result.length > ids.length) throw new Error("format");
      const result = readRows(data.result, league, seller);
      batch.listings.push(...result.rows);
      batch.partial ||= result.rows.length !== ids.length;
    }
  } catch (e) {
    if (e.message === "login" && !history) throw e;
    batch.partial = true;
    return {batch, wait: remaining(e)};
  }
  batch.listings_checked = true;
  return {batch, wait: remaining()};
}

function remaining(error) {
  return Math.max(0, error?.wait || 0, Math.ceil((cooldown-Date.now())/1000));
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || sender.tab || msg.type !== "merchant-sync"
      || (sender.url && sender.url !== chrome.runtime.getURL("worker.js"))) return;
  sync(msg).then(reply, e => reply({error: e.message, wait: remaining(e)}));
  return true;
});
