import type { CraftResult, OverlayComparisonResult } from "./api";
import type { RouteOption } from "./craftAlternatives";

// Keep the input that produced the result, independent of later edits to the form.
export type CraftSnapshot = CraftResult & { forItem: string; forProfile: string; calculatedAt: number };
export function matchingCraft(card: CraftSnapshot | null | undefined, text: string, profile?: string | null, league?: string, now=Date.now()) {
  const clean=(s:string)=>s.trim().replace(/\r\n?/g,"\n");
  if (!card || !profile || profile!==card.forProfile || !league || league!==card.league ||
      !text.trim() || clean(text)!==clean(card.forItem) || card.preview || card.market_limit ||
      card.saved_age!=null || card.archive_age!=null || card.saved_rates || card.estimated ||
      !card.alternatives?.rows.length || now<card.calculatedAt || now-card.calculatedAt>=300000) return;
  return card;
}

export function findAdvice(data:OverlayComparisonResult, route?:RouteOption) {
  const {sale,verdict,goal_fit:guide}=data;
  const hero=data.deltas.character;
  const market=sale?.market;
  const outlook=sale?.outlook;
  const quick=outlook?.tiers.quick;
  const target=market?.plans?.[outlook?.pick??"market"]??market?.plans?.market;
  const waiting=data.pob_pending||data.weapon_pending||data.character_pending;
  const incompatible=hero?.attack_unavailable||!!hero?.unsupported?.length||
    !!(hero?.weapon && Object.keys(hero.weapon.short).length);
  const known=!!target && Number.isInteger(target.amount) && target.amount>=1 && !!target.currency.trim();
  const reliable=known && !market?.error && !market?.similar && !market?.broad && market?.saved_age==null &&
    !market?.reliability?.low_confidence && !market?.reliability?.partial && !market?.reliability?.mixed_currency &&
    !sale?.price_reason?.weak && !sale?.price_reason?.local;
  if (waiting) return "pending";
  if (verdict==="upgrade") return hero && !incompatible ? "hero" : "try";
  if ((guide?.percent??0)>=75) return "guide";
  if (sale?.refining||sale?.rates_pending) return "pending";
  if (route && !route.conditional && route.ev>0 && sale?.craft?.status!=="locked") return "craft";
  if ((sale?.margin??0)>0) return "checkCraft";
  const tier=outlook?.tiers[outlook.pick??"market"];
  if (reliable && (sale?.decision==="list" || tier?.wins || tier?.chance==="high")) return "market";
  if (sale?.pending) return "pending";
  // A low asking price alone says nothing about whether an item actually sells.
  if (reliable && sale?.decision==="skip" && quick?.chance==="low" && quick.trials>=3 &&
      quick.wins===0 && (outlook?.sample??0)>=10 && target?.currency==="regal" && target.amount===1 &&
      !Object.values(outlook?.tiers??{}).some(r=>r?.wins || r?.chance==="high") &&
      !sale.price_reason?.sales && !sale.prediction?.sales && !outlook?.personal?.sales &&
      verdict==="downgrade" && hero && !incompatible && !guide?.matched &&
      sale.craft?.status!=="base" && sale.craft?.status!=="promising") return "vendor";
  if (sale?.craft?.status==="base" || sale?.craft?.status==="promising") return "checkCraft";
  return "review";
}
