"use client";

import {useEffect,useState} from "react";
import {API_BASE} from "@/lib/api";

type Gap={id:string;currency:string;start:number;at:number;before:number;after:number;
  income:number;known:number;amount:number;rate:number|null;shares:Record<string,number>;
  remaining:number;revision:number;conflict:boolean};
type Item={id:string;base:string};

const field="min-w-0 rounded border border-[#695031] bg-[#11090a] p-1.5";

export default function CraftGaps({ru,scope,wallet}:{ru:boolean;scope:string;wallet?:object}){
  const gaps=(wallet as {gaps?:Gap[]})?.gaps??[];
  const t=(r:string,e:string)=>ru?r:e;
  const [open,toggle]=useState(false),[items,setItems]=useState<Item[]>([]);
  const [limit,more]=useState(8),[error,fail]=useState(false);
  useEffect(()=>{
    if(!open)return;
    const ctl=new AbortController();
    fail(false);
    fetch(API_BASE+"/api/chains",{signal:ctl.signal,cache:"no-store"}).then(async r=>{
      if(!r.ok)throw Error();
      const data=await r.json();
      if(data.scope&&data.scope!==scope)throw Error();
      if(!ctl.signal.aborted)setItems(data.chains??[]);
    }).catch(()=>{if(!ctl.signal.aborted)fail(true);});
    return ()=>ctl.abort();
  },[open,scope]);
  if(!gaps.length)return null;
  return <details onToggle={e=>toggle(e.currentTarget.open)}>
    <summary className="cursor-pointer text-[#ffdb95]">{t("Сверка расходов","Reconcile spending")} · {gaps.filter(g=>g.remaining>0||g.conflict).length}/{gaps.length}</summary>
    <p>{t("Разница уже в остатке. Укажите только известные расходы крафта. Остальное оставьте без привязки.","Balances already include the difference. Assign known craft costs only.")}</p>
    {error&&<p role="alert">{t("Не удалось загрузить вещи. Откройте раздел ещё раз.","Could not load items. Reopen this section.")}</p>}
    {open&&gaps.slice(0,limit).map(g=><Split key={scope+g.id+g.revision} gap={g} items={items} scope={scope} ru={ru}/>)}
    {gaps.length>limit&&<button type="button" className={field} onClick={()=>more(limit+10)}>{t("Ещё","More")}</button>}
  </details>;
}

function Split({gap:g,items,scope,ru}:{gap:Gap;items:Item[];scope:string;ru:boolean}){
  const t=(r:string,e:string)=>ru?r:e;
  const fmt=(n:number)=>n.toLocaleString(ru?"ru":"en",{maximumFractionDigits:6});
  const stamp=(n:number)=>new Date(n*1000).toLocaleString(ru?"ru":"en");
  const [parts,assign]=useState<Record<string,string>>(()=>Object.fromEntries(
    Object.entries(g.shares).map(([k,v])=>[k,String(v)])));
  const [busy,wait]=useState(false),[error,fail]=useState(false);
  const shares=Object.fromEntries(Object.entries(parts).map(([k,v])=>[k,Number(v)] as const).filter(([,v])=>v>0));
  const rest=g.amount-Object.values(shares).reduce((a,b)=>a+b,0);
  async function save(){
    if(busy||rest < -1e-9)return;
    wait(true);fail(false);
    try{
      const r=await fetch(API_BASE+"/api/wallet?scope="+encodeURIComponent(scope),{method:"POST",
        headers:{"Content-Type":"application/json"},body:JSON.stringify({kind:"allocate",
          gap:g.id,revision:g.revision,id:crypto.randomUUID(),shares})});
      if(!r.ok)throw Error();
    }catch{fail(true);}
    finally{wait(false);window.dispatchEvent(new Event("wallet-update"));window.dispatchEvent(new Event("chain-update"));}
  }
  return <details className="mt-2 border-t border-[#624326] pt-1">
    <summary className="cursor-pointer">{stamp(g.at)} · {fmt(g.amount)} {g.currency} · {g.conflict?t("проверьте","review"):t("без привязки ","unassigned ")+fmt(g.remaining)}</summary>
    <p>{stamp(g.start)} → {stamp(g.at)}</p>
    <p>{fmt(g.before)} + {fmt(g.income)} − {fmt(g.known)} − {fmt(g.after)} = {fmt(g.amount)} {g.currency}</p>
    {g.conflict&&<p className="text-rose-200">{t("Появились новые операции. Пересмотрите распределение.","New entries. Review the split.")}</p>}
    {!g.rate&&<p>{t("Нет курса на дату снимка. Прибыль останется неизвестной.","Missing historical rate. Profit remains unknown.")}</p>}
    <form className="mt-1 space-y-1" onSubmit={e=>{e.preventDefault();void save();}}>
      <select aria-label={t("Добавить вещь","Add item")} value="" className={field+" w-full"}
        onChange={e=>{const key=e.target.value;if(key)assign({...parts,[key]:""});}}>
        <option value="">{t("Добавить вещь из истории","Add item from history")}</option>
        {items.filter(i=>!(i.id in parts)).map(i=><option key={i.id} value={i.id}>{i.base} · {i.id.slice(0,8)}</option>)}
      </select>
      {Object.keys(parts).map(id=><label key={id} className="flex items-center justify-between gap-1">
        <span>{items.find(i=>i.id===id)?.base} · {id.slice(0,8)}</span>
        <input className={field+" w-20"} type="number" min={0} step="any" value={parts[id]}
          onChange={e=>assign({...parts,[id]:e.target.value})}/>
      </label>)}
      <p className={rest < -1e-9?"text-rose-200":""}>{t("Остаток","Remaining")} · {fmt(rest)} {g.currency}</p>
      <button className={field} disabled={busy||rest < -1e-9||!Object.keys(parts).length}>{t("Сохранить привязку","Save split")}</button>
      {error&&<p role="alert">{t("Данные изменились. Проверьте сумму.","Review the latest amount.")}</p>}
    </form>
  </details>;
}
