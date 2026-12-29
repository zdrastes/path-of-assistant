import type {Finishing,FinishItem} from "./finishing";

export type Reward = {unit:string;name:string;local?:string;ex:number;category:string};
export type Catalog = {items:Reward[];rates?:Record<string,number>;missing?:string[];league?:string;error?:string};
const clean=(s:string)=>s.toLowerCase().replace(/ё/g,"е").replace(/\s+/g," ").trim();
export function estimateStash(items:FinishItem[],data:Finishing|undefined,league:string,rates:Record<string,number>){
  const groups=new Map<string,Finishing["samples"]>();
  for(const sample of data?.samples??[]){
    const key=sample.base+"|"+sample.rarity;
    const pool=groups.get(key)??[];
    pool.push(sample);groups.set(key,pool);
  }
  return items.map(item=>{
    if(item.league!==league)return {};
    const rate=item.currency==="exalted"?1:rates[item.currency];
    const ask=rate?item.amount*rate:undefined;
    if(item.corrupted!==false||!item.mods.length||!["rare","magic"].includes(item.rarity??""))return {ask};
    const mods=new Map<string,number>();
    for(const line of item.mods){
      const numbers=line.match(/-?\d+(?:\.\d+)?/g);
      if(numbers?.length===1)mods.set(clean(line.replace(numbers[0],"#")),Number(numbers[0]));
    }
    if(mods.size!==item.mods.length)return {ask};
    for(const sample of groups.get(item.base+"|"+item.rarity)??[]){
      const peers=sample.offers.filter(o=>Object.keys(o.rolls).length===mods.size &&
        [...mods].every(([k,n])=>Math.abs(o.rolls[k]-n)<=Math.abs(n)*.1)).map(o=>o.ex).sort((a,b)=>a-b);
      if(peers.length>=3&&peers[peers.length-1]<=3*peers[0]){
        const mid=Math.floor(peers.length/2);
        return {ask, market:(peers[mid]+peers[peers.length-1-mid])/2, count:peers.length};
      }
    }
    return {ask};
  });
}

export function rewards(input:string,prices:Reward[]){
  const byName=new Map<string,Reward|null>();
  for(const item of prices)for(const label of [item.name,item.local,item.unit]){
    if(!label)continue;
    const key=clean(label);
    byName.set(key,byName.has(key)&&byName.get(key)!==item?null:item);
  }
  // Accept one clipboard item, or one name and optional quantity per line.
  const text=input.trim();
  const header=text.split(/^-{5,}\s*$/m)[0].trim();
  const stack=text.match(/(?:Stack Size|Размер стопки|Размер пачки):\s*([\d, ]+)/i)?.[1];
  const lines=/^(?:Item Class|Класс предмета|Rarity|Редкость):/im.test(header)
    ? [(stack?.replace(/[ ,]/g,"")||"1")+" x "+header.split(/\r?\n/).at(-1)]
    : text.split(/\r?\n/).filter(Boolean).slice(0,250);
  return lines.map(line=>{
    const match=line.match(/^\s*(?:(\d+)\s*[xх×*]?\s+)?(.+?)(?:\s+[xх×*]\s*(\d+))?\s*$/i);
    const name=match?.[2]||line, n=Number(match?.[1]||match?.[3]||1);
    const row=byName.get(clean(name));
    return {name,n,ex:row&&n>0&&n<=1e7?row.ex*n:undefined};
  });
}
