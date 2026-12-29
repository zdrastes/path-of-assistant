// All inputs are in exalted orbs. A missing resale value is not a zero.
export function outcome(base:number, hit:number, miss:number, cost:number, chance:number) {
  if (![base,hit,miss,cost,chance].every(Number.isFinite) || Math.min(base,hit,miss,cost,chance)<0 || chance>1) return;
  return {net:hit-base-cost, loss:miss-base-cost, ev:chance*hit+(1-chance)*miss-base-cost,
    threshold:hit>miss?(base+cost-miss)/(hit-miss):null};
}

export function reveal(weight:number,total:number,options:number,echo:boolean){
  if (!(weight>0 && total>=weight && Number.isInteger(options) && options>=1 && options<=3)) return;
  return 1-Math.pow(1-weight/total,options*(echo?2:1));
}
