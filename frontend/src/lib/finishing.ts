// Screen a local snapshot against a single league's recent samples. No network here.
export interface FinishItem {
  base:string; mods:string[]; rarity?:string; league?:string; corrupted?:boolean;
  level?:number; amount:number; currency:string; indexed?:number; first_seen?:number; sockets?:number|null; equipment?:Record<string,number>;
}
type Recipe = {base:string; mods:string[]; level:number; rarity:string; units:string[]; target?:string; margin:number};
type Sample = {base:string; rarity:string; offers:{rolls: Record<string,number>; ex:number; equipment?:Record<string,number>; dps?:number}[]};
export type Finishing = {recipes:Recipe[]; samples:Sample[]};
type Option = {recipe?:Recipe; extra?:string; ask?:number};
const normalized = (s:string) => s.toLowerCase().trim().replace(/\s+/g," ");
const signature = (a:string[]) => a.map(normalized).sort().join("\n");

export function opportunities<T extends FinishItem>(items:T[], data:Finishing, league:string) {
  const groups = new Map<string,Sample[]>();
  for (const sample of data.samples) {
    const group = groups.get(sample.base) ?? [];
    group.push(sample);
    groups.set(sample.base,group);
  }
  const found:{item:T; option:Option}[] = [];
  for (const item of items) {
    if (!league || item.league!==league || item.corrupted!==false ||
      !["normal","magic","rare"].includes(item.rarity??"") || item.mods.length>=6) continue;
    const recipe = data.recipes.find(r=>r.base===item.base && r.rarity===item.rarity &&
      (!item.level || item.level===r.level) && signature(item.mods)===signature(r.mods));
    if (recipe) {
      found.push({item,option:{recipe}});
      continue;
    }
    const rolls = new Map<string,number>();
    for (const line of item.mods) {
      const numbers = line.match(/-?\d+(?:\.\d+)?/g);
      if (numbers?.length===1) rolls.set(normalized(line.replace(numbers[0],"#")),Number(numbers[0]));
    }
    if (rolls.size!==item.mods.length || !rolls.size) continue;
    let best: Option | undefined;
    for (const sample of groups.get(item.base)??[]) {
      if (item.rarity==="rare" && sample.rarity!=="rare") continue;
      const buckets = new Map<string,number[]>();
      for (const offer of sample.offers) {
        const keys=Object.keys(offer.rolls);
        if (keys.length>rolls.size+2 || keys.length<=rolls.size ||
            (sample.rarity==="magic" && keys.length>2)) continue;
        if ([...rolls].some(([k,v])=>!(k in offer.rolls) || Math.abs(offer.rolls[k]-v)>Math.abs(v)*.1)) continue;
        const added=keys.filter(k=>!rolls.has(k)).sort().join(" + ");
        const prices=buckets.get(added)??[];
        prices.push(offer.ex);
        buckets.set(added,prices);
      }
      for (const [extra,prices] of buckets) {
        prices.sort((a,b)=>a-b);
        if (prices.length<3 || prices[prices.length-1]>prices[0]*3) continue;
        const ask=prices[Math.floor((prices.length-1)/4)];
        if (ask>(best?.ask??0) && (item.currency!=="exalted" || ask>item.amount)) best={extra,ask};
      }
    }
    if (best) found.push({item,option:best});
  }
  return found.sort((a,b)=>(b.option.recipe?.margin??0)-(a.option.recipe?.margin??0));
}
