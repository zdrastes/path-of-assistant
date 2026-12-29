// A successful search is never a receipt. Only the authenticated sales feed confirms a sale.
function epoch(value) {
  const num = Number(value);
  const ts = Math.floor(num > 0 ? (num > 1e12 ? num / 1000 : num) : Date.parse(value) / 1000);
  return ts > 1600000000 && ts <= Date.now() / 1000 + 300 ? ts : null;
}

// Only send fields used for local comparisons, never raw items or listing metadata.
function comparable(item, clean) {
  const rarity = ({0: "normal", 1: "magic", 2: "rare", 3: "unique"})[item?.frameType]
    ?? clean(item?.rarity).toLowerCase();
  if (!["normal", "magic", "rare", "unique"].includes(rarity) || item.unidentified || item.identified === false || item.mirrored)
    return {};
  const lines = field => Array.isArray(field)
    ? field.map(line => clean(line?.description ?? line)).filter(Boolean) : [];
  const mods = [...lines(item.explicitMods), ...lines(item.fracturedMods), ...lines(item.craftedMods),
    ...lines(item.desecratedMods)].slice(0, 20);
  const implicit_mods = lines(item.implicitMods).slice(0,20);
  const rune_mods = lines(item.runeMods).slice(0,20);
  const granted_skills = Array.isArray(item.grantedSkills)
    ? item.grantedSkills.map(skill => clean(skill?.description ?? skill?.name ?? skill)).filter(Boolean).slice(0,20)
    : [];
  const stats = {};
  for (const key of ["pdps", "edps", "dps", "ar", "ev", "es", "aps", "block", "spirit", "ward"]) {
    const n = item.extended?.[key];
    if (Number.isFinite(n) && n > 0 && n < 1e9) stats[key] = n;
  }
  return {details: {rarity, corrupted: item.corrupted === true, mods, implicit_mods, rune_mods, granted_skills, stats,
    ...(Array.isArray(item.runeMods) ? {rune_lines:rune_mods.length} : {}),
    ...(Number.isInteger(item.ilvl) && item.ilvl>0 && item.ilvl<=100 ? {level:item.ilvl} : {}),
    ...(Array.isArray(item.sockets) && item.sockets.length<=12 ? {sockets:item.sockets.length} : {})}};
}

function readRows(rows, league, seller = null) {
  const output = [];
  let skipped = 0;
  const clean = s => typeof s === "string" ? s.replace(/[\x00-\x1f]/g, " ").trim().slice(0, 180) : "";
  for (const row of rows) {
    const item = row?.item;
    if (item?.league && item.league !== league) continue;
    if (seller && row?.listing?.account?.name !== seller) continue;
    if (!seller && (row?.direction === "buy" || row?.direction === "bought")) continue;
    const id = seller ? item?.id : row?.item_id || item?.id;
    const time = epoch(seller ? row?.listing?.indexed : row?.time);
    const price = seller ? row?.listing?.price : row?.price;
    const amount = Number(price?.amount);
    const currency = price?.currency;
    const name = clean(item?.name);
    const base = clean(item?.baseType || item?.typeLine);
    if (!time || !id || !/^[\w-]{1,160}$/.test(id) || !(base || name) ||
        !Number.isSafeInteger(amount) || amount <= 0 || amount > 1e9 ||
        !currency || !/^[\w-]{1,80}$/.test(currency)) {
      skipped++;
      continue;
    }
    output.push({ id: String(id), name, base, amount, currency, [seller ? "indexed" : "sold"]: time,
      ...comparable(item, clean) });
  }
  return { rows: output, skipped };
}

if (typeof module !== "undefined") module.exports = { readRows, epoch };
