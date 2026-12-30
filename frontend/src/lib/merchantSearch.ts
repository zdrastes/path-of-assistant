// Optional, manually pasted search candidates. No game interaction or identity claim.
const BUDGET = 50;
const literal = (name:string) => name.replace(/[.*+?^${}()|[\]\\]/g,"\\$&");

export function merchantSearchBatches(items:{name:string}[]):{text:string;count:number}[] {
  const names=[...new Set(items.map(i=>i.name.trim()).filter(n=>n&&!/["\x00-\x1f]/.test(n)))];
  const output:{text:string;count:number}[]=[];
  let group:string[]=[];
  const flush=()=>{if(group.length)output.push({text:group.length===1?group[0]:('"'+group.map(literal).join("|")+'"'),count:group.length});group=[];};
  for(const name of names){
    if(name.length>BUDGET)continue; // individual copy still available
    const proposed=[...group,name];
    if(group.length&&('"'+proposed.map(literal).join("|")+'"').length>BUDGET)flush();
    group.push(name);
  }
  flush();
  return output;
}
