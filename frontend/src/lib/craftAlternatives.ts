export interface RouteOption {
  kind:"orb"|"method"|"rune"|"tree"|"replace"; unit:string; units:string[]; firstCost:number|null;
  target:string; exposure:number; coverage:number; ev:number; conditional:boolean; misses:number;
  cost:number; zero:number; half:number|null; retained:number|null; required:number|null;
}
export interface Alternatives {base:number; truncated:boolean; demand:string; rows:RouteOption[]}

export function fitsBudget(row:RouteOption,base:number,left:number|null,free:number|null){
  return left!=null && free!=null && row.exposure>0 && row.exposure<=left &&
    Math.max(row.cost,row.exposure-base)<=free;
}
export function chooseRoute(data:Alternatives|undefined,left:number|null,free:number|null){
  if (!data || data.truncated) return;
  return data.rows.find(r=>!r.conditional && r.ev>0 && fitsBudget(r,data.base,left,free));
}
