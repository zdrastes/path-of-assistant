import type { ItemSale } from "./api";
import type { RouteOption } from "./craftAlternatives";

// A 24-hour forecast belongs to one price tier. Never attach it to the
// local prediction or a fallback quote from a different tier.
export function saleSummary(sale:ItemSale,ru:boolean) {
  const m=sale.market, p=sale.price_reason, o=sale.outlook;
  const key=o?.pick??"market";
  const tier=!p?.local && m?.plans?.[key] && !m.error ? o?.tiers[key] : undefined;
  const probability=tier?.probability;
  const estimate=p?.local || p?.weak || p?.wide || m?.saved_age!=null || m?.similar ||
    m?.broad || m?.reliability?.low_confidence || m?.reliability?.partial || m?.reliability?.mixed_currency;
  const chance=typeof probability==="number" && probability>=0 && probability<=100
    ? "≈ "+probability+"%"
    : tier && tier.chance!=="unknown"
      ? ru?({high:"высокий",medium:"средний",low:"низкий"})[tier.chance]:tier.chance
      : ru?"мало данных":"too little data";
  const evidence=tier && tier.trials>0 ? (ru?"За сутки продано ":"Sold in 24h ")+tier.wins+"/"+tier.trials
    : p?.sales ? (ru?"Сделок · ":"Sales · ")+p.sales
    : !p?.local && m?.price?.listings ? (ru?"Объявлений · ":"Listings · ")+m.price.listings
    : sale.prediction?.count ? (ru?"В прогнозе · ":"In forecast · ")+sale.prediction.count
    : "";
  return {chance,evidence,estimate:!!estimate};
}

export function firstOperation(row:RouteOption) {
  if(row.kind==="tree" || row.kind==="rune") return [row.unit];
  // Omens are activated before applying the orb. Never instruct the player
  // to perform the remainder of a probabilistic sequence unconditionally.
  const first=row.units.findIndex(u=>!u.startsWith("omen-"));
  return row.units.slice(0,first<0?1:first+1);
}
