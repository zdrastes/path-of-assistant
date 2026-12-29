// Isolated content script. Never reads cookies or sends credentials to the local app.
const modern = location.origin === "https://pathofexile2.com";
const profile = root => modern
  ? [...root.querySelectorAll("button [data-text], button span, button")]
    .map(e => (e.dataset.text || e.textContent).trim()).find(t => /^[^#\n]{1,100}#\d+$/.test(t))
  : root.querySelector("#statusBar .profile-link a")?.textContent.trim();
const currentLeague = () => modern
  ? (document.querySelector(".history option:checked") ??
      document.querySelector(".history .filter-select:not(select)"))?.textContent.trim()
  : decodeURIComponent(location.pathname.match(/^\/trade2\/search\/poe2\/([^/]+)/)?.[1] || "");
async function accountTag(name) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode("poa-merchant:" + name));
  return Array.from(new Uint8Array(bytes), x => x.toString(16).padStart(2, "0")).join("");
}

// Read only completed receipts on the merchant history page. Relative times are never guessed.
function pageSales(root) {
  const units = new Map([
    ["regal orb","regal"], ["exalted orb","exalted"], ["divine orb","divine"],
    ["orb of transmutation","transmute"], ["сфера превращения","transmute"],
    ["vaal orb","vaal"], ["сфера ваал","vaal"],
    ["chaos orb","chaos"], ["orb of augmentation","aug"], ["orb of alchemy","alch"],
    ["сфера царей","regal"], ["сфера возвышения","exalted"], ["божественная сфера","divine"],
    ["сфера хаоса","chaos"], ["сфера усиления","aug"], ["сфера алхимии","alch"]
  ]);
  const sales = [], counts = new Map();
  for (const row of root.querySelectorAll(".history .filter-group-body .filter-title-clickable")) {
    const [item, price] = row.children;
    const name = item?.textContent.trim();
    const currency = units.get(price?.textContent.trim().toLowerCase());
    const amount = Number(price?.previousSibling?.textContent.match(/(\d+)\s*[xх×]\s*$/i)?.[1]);
    const title = row.querySelector("[title]")?.title?.replace(/\s+/gu," ").replace(" at "," ");
    if (!title || !/\d+:\d\d:\d\d/.test(title)) continue;
    const sold = Math.floor(Date.parse(title)/1000);
    if (!(sold > 1600000000 && sold <= Date.now()/1000+300) || !name || name.length>180 ||
        /^(unknown|неизвестно)$/i.test(name) || !currency || !(amount>0 && amount<=1e9)) continue;
    const stamp = JSON.stringify([sold,name,currency,amount]);
    const index = counts.get(stamp) || 0;
    counts.set(stamp,index+1);
    sales.push({sold,name,base:"",amount,currency,index});
    if (sales.length === 250) break;
  }
  return sales;
}

if (location.protocol === "https:") chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.id !== chrome.runtime.id || !(modern || location.pathname.startsWith("/trade2/"))) return;
  if (msg.type === "identify") {
    const seller = profile(document);
    if (!seller) reply({error: "login"});
    else accountTag(seller).then(account => reply({account, league: currentLeague()}));
  } else if (msg.type === "read-history" && modern && /^\/(ru\/)?trade\/history\/?$/.test(location.pathname)) {
    const seller = profile(document), league = currentLeague();
    if (!seller || !league) reply({error: !seller ? "profile" : "league"});
    else accountTag(seller).then(async account => {
      if (account !== msg.account || seller !== profile(document)) return reply({error:"account"});
      if (league !== msg.league || league !== currentLeague()) return reply({error:"league"});
      const sales = msg.listingsOnly ? [] : await Promise.all(pageSales(document).map(async row => {
        const id = "page_" + await accountTag(JSON.stringify(row));
        const {index, ...sale} = row;
        return {...sale,id,visible:true};
      }));
      // During initial page load, give receipts time to render before the single listing query.
      if (!sales.length && (msg.waitForRows || (!msg.includeListings && !msg.includeDetails))) return reply({error:"receipts"});
      const result = {sales,account,league};
      // The DOM contains only display names. Read the same account's item IDs
      // and rolls once per history check, without extending host permissions.
      if (msg.includeDetails && !msg.listingsOnly && typeof request === "function" && typeof readRows === "function") {
        try {
          const response = await request(location.origin, apiPath(location.origin) + "/history/poe2/" + encodeURIComponent(league));
          const feed = await response.json();
          if (Array.isArray(feed?.result)) {
            const {rows:detailed, skipped} = readRows(feed.result, league);
            // Keep unmatched page rows for the server's localized base matching.
            // Compare multiplicities separately since the page and feed may be in different languages.
            const counts = new Map();
            const stamp = s => JSON.stringify([s.sold,s.currency,s.amount]);
            for (const s of detailed) counts.set(stamp(s),(counts.get(stamp(s)) || 0)+1);
            result.fullHistory = !skipped && detailed.length <= 250 && sales.every(s=>{
              const n = counts.get(stamp(s)) || 0;
              counts.set(stamp(s),n-1);
              return n>0;
            });
            const unmatched = [...sales];
            for (const entry of detailed) {
              const i = unmatched.findIndex(s => s.sold === entry.sold && s.amount === entry.amount &&
                s.currency === entry.currency && s.name === [entry.name,entry.base].filter(Boolean).join(" "));
              if (i !== -1) unmatched.splice(i,1);
            }
            if (detailed.length) result.sales = [...detailed, ...unmatched].slice(0,250);
          } else result.historyError = "format";
        } catch (e) {
          result.wait = remaining(e);
          result.historyError = ["limit","login","website"].includes(e.message) ? e.message : "format";
        }
        if (profile(document) !== seller || currentLeague() !== league) return reply({error:"account",wait:result.wait});
        // A rendered page can be stale after logout. Don't ingest its rows or issue a second request.
        if (result.historyError === "login") return reply({error:"login",wait:result.wait});
      }
      if (msg.includeListings && !result.wait && typeof readListings === "function") {
        try {
          const {batch,wait,listingError,listingTotal} = await readListings(location.origin, encodeURIComponent(league), seller,
            {league, history:true, partial:false, listings:[]});
          result.wait = wait;
          result.listingError = listingError;
          result.listingTotal = listingTotal;
          result.listingsPartial = batch.partial;
          if (batch.listings_checked || batch.listings.length) {
            result.listings = batch.listings;
            result.listings_checked = !!batch.listings_checked;
          }
        } catch { result.listingError = "website"; }
        if (profile(document) !== seller || currentLeague() !== league) return reply({error:"account",wait:result.wait});
      }
      reply(result);
    });
  } else return;
  return true;
});
