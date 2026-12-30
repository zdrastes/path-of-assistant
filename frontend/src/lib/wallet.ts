export interface Wallet {
  scope:string;league:string;at:number;total_ex:number;lower_ex:number;reserve:number;goal:number;
  manual_reserve?:number;route_reserve?:{base:string;slot:string;cost:number;source:string;needs:string[]}[];
  partial:boolean;unknown:string[];spent:Record<string,number|null>;
  balances:{currency:string;amount:number;lower:number;disputed:number|null;rate:number|null;rate_at?:number|null;ex:number|null;at:number;confirmed:boolean}[];
  events:{id:string;source:string;kind:string;currency:string;amount:number;at:number;received:number;ex:number|null;covered:boolean;item:string}[];
}
export function allowance(w:Pick<Wallet,"lower_ex"|"reserve"|"spent">,key?:string,risk?:{exposure:number;base:number;cost:number}){
  const free=Math.max(0,w.lower_ex-w.reserve);
  const spent=key?(Object.hasOwn(w.spent,key)?w.spent[key]:0):null;
  const left=spent==null?null:Math.max(0,free*.2-spent);
  const materials=risk?Math.max(risk.cost,risk.exposure-risk.base):null;
  const known=risk&&risk.base>0&&risk.cost>=0&&risk.exposure>=risk.base+risk.cost-1e-8&&Number.isFinite(risk.exposure);
  return {free,spent,left,materials,decision:!known||left==null||materials==null?"unknown":
    materials>free?"funds":risk.exposure>left?"limit":"within"};
}
