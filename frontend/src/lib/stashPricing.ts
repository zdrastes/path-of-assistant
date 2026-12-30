import type {Finishing,FinishItem} from "./finishing";

export type Reward = {unit:string;name:string;local?:string;ex:number;category:string};
export type Catalog = {items:Reward[];rates?:Record<string,number>;missing?:string[];league?:string;error?:string};
const clean=(s:string)=>s.toLowerCase().replace(/ё/g,"е").replace(/\s+/g," ").trim();

export type MerchantMap={grid:string[];seen:number;historical?:boolean;items:{x:number;y:number;w:number;h:number;offer_id?:string;match:string}[]};
type SpacePlan={action:"free"|"move"|"replace"|"hold"|"estimate";x?:number;y?:number;slot?:string;cost?:number;benefit?:number};
export function place(map:MerchantMap|undefined,w:number,h:number,daily:number,asks:Map<string,number>,now:number):SpacePlan {
  if(!map||map.historical||!map.grid.length||now-map.seen>120||now<map.seen)return {action:"estimate"};
  const {grid,items}=map;
  const positions=(width:number,height:number)=>{
    const points=[];
    for(let y=0;y<=grid.length-height;y++)for(let x=0;x<=grid[0].length-width;x++)points.push({x,y});
    return points;
  };
  const cells=(x:number,y:number,width:number,height:number)=>{
    const a:number[]=[];
    for(let j=y;j<y+height;j++)for(let i=x;i<x+width;i++)a.push(j*grid[0].length+i);
    return a;
  };
  const board=grid.join("");
  const options=positions(w,h).map(pos=>({...pos,area:cells(pos.x,pos.y,w,h)}));
  const free=options.find(o=>o.area.every(k=>board[k]==="."));
  if(free)return {action:"free",x:free.x,y:free.y};
  let best:SpacePlan={action:"hold"};
  for(const item of items){
    const {x,y,w:width,h:height,offer_id:id}=item;
    if(x<0||y<0||x+width>grid[0].length||y+height>grid.length)continue;
    const box=new Set(cells(x,y,width,height));
    if([...box].some(k=>board[k]!=="#"))continue;
    for(const o of options){
      if(!o.area.every(k=>board[k]==="."||box.has(k)))continue;
      // Move one complete piece only, never rely on rearranging unknown cells.
      if(positions(width,height).some(p=>cells(p.x,p.y,width,height).every(k=>
        !o.area.includes(k)&&(board[k]==="."||box.has(k)))))
        return {action:"move",x:o.x,y:o.y};
      const cost=id&&item.match==="matched"?asks.get(id):undefined;
      if(cost!=null&&daily>cost&&cost<(best.cost??Infinity)){
        best={action:"replace",x:o.x,y:o.y,slot:id,cost,benefit:daily-cost};
      }
    }
  }
  return best;
}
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
      const totals: Record<string,number|undefined>={armour:item.equipment?.ar,energy_shield:item.equipment?.es,
        evasion_rating:item.equipment?.ev,sockets:item.sockets??undefined,DPS:item.equipment?.dps};
      const peers=sample.offers.filter(o=>Object.keys(o.rolls).length===mods.size &&
        Object.entries(totals).every(([k,n])=>!n||Math.abs((k==="DPS"?o.dps:o.equipment?.[k])! - n)<=n*.15) &&
        [...mods].every(([k,n])=>Math.abs(o.rolls[k]-n)<=Math.abs(n)*.1)).map(o=>o.ex).sort((a,b)=>a-b);
      if(peers.length>=3&&peers[peers.length-1]<=3*peers[0]){
        const mid=Math.floor(peers.length/2);
        return {ask, market:(peers[mid]+peers[peers.length-1-mid])/2, count:peers.length};
      }
    }
    return {ask};
  });
}

export function reprice(item:FinishItem, value:{market?:number;ask?:number}, rates:Record<string,number>, now:number){
  const age=Math.max(0,now-(item.indexed||now));
  const {market,ask}=value;
  if(!ask)return;
  const floor=rates.regal;
  if(age>=7*86400 && floor && ask<=floor && market && market<=floor)return {action:"remove",age};
  if(!market)return age>=3*86400?{action:"review",age}:undefined;
  const action=ask>market*1.2 && age>=86400?"lower":ask<market*.8?"raise":"keep";
  if(action==="keep")return {action,age};
  const options=Array.from(new Set([item.currency,"exalted","regal","chaos","divine"])).flatMap(unit=>{
    const rate=unit==="exalted"?1:rates[unit];
    if(!rate)return [];
    const amount=Math.max(1,Math.round(market/rate)), ex=amount*rate;
    if(Math.abs(ex-market)>market*.15 || (action==="lower"?ex>=ask:ex<=ask))return [];
    return [{unit,amount,ex}];
  }).sort((a,b)=>Math.abs(a.ex-market)-Math.abs(b.ex-market));
  return options.length?{action,age,...options[0]}:{action:"review",age};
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
