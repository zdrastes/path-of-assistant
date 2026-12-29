import type {CraftSimulation} from "./api";

type Pool=NonNullable<CraftSimulation["pool"]>;
export type Step={unit:string;goal:number};
export function branch(pool:Pool, limited:boolean, path:Step[]){
  const used=new Set<string>();
  let {rarity,p,s}=pool, chance=1, cost=0, maximum=0;
  const actions=()=>rarity==="normal"?["transmute"]:rarity==="magic"?
    [...(p+s<2?["aug"]:[]),...(limited?[]:["regal"])]:!limited&&p+s<6?["exalted"]:[];
  const eligible=(unit:string,side:string,group:string)=>
    !used.has(group)&&(side==="p"?p:s)<(["transmute","aug"].includes(unit)?1:3);
  const rows=[];
  for(const {unit,goal} of path.slice(0,4)){
    const tier=pool.tiers[goal];
    if(!actions().includes(unit)||!tier||!eligible(unit,tier[0],tier[1]))break;
    const total=pool.groups.reduce((n,[side,group,w])=>n+(eligible(unit,side,group)?w:0),0);
    if(!(total>=tier[2]&&tier[2]>0))break;
    const price=pool.costs[unit]??NaN;
    const prob=tier[2]/total;
    cost+=chance*price;maximum+=price;
    rows.push({unit,goal,price,prob,fail:chance*(1-prob)});
    chance*=prob;
    used.add(tier[1]);
    if(tier[0]==="p")p++;else s++;
    rarity=["transmute","aug"].includes(unit)?"magic":"rare";
  }
  const options=rows.length===4?[]:actions().map(unit=>({unit,goals:Object.entries(pool.tiers)
    .filter(([, [side,g]])=>eligible(unit,side,g)).map(([i])=>Number(i))})).filter(o=>o.goals.length);
  return {chance,cost,maximum,options,rows};
}
