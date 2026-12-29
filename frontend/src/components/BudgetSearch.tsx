"use client";
import {useEffect,useRef,useState} from "react";
import {API_BASE,openTradeLink} from "@/lib/api";
import {useI18n} from "@/lib/i18n";

type Ranked={name:string;base:string;mods:string[];amount:number;currency:string;ex:number;dps:number|null;ehp:number|null;changes?:Record<string,number>};
type Result={error?:string;url?:string;total?:number;checked?:number;upgrades?:Ranked[];retry_after_seconds?:number};

export default function BudgetSearch({session,slot}:{session:string;slot:string}){
  const ru=useI18n().lang==="ru";
  const t=(a:string,b:string)=>ru?a:b;
  const [cap,setCap]=useState("10"),[goal,setGoal]=useState("dps"),[busy,setBusy]=useState(false);
  const [data,setData]=useState<Result>();
  const ctl=useRef<AbortController|null>(null);
  useEffect(()=>()=>ctl.current?.abort(),[]);
  const pct=(n:number|null)=>n==null?"—":(n>0?"+":"")+n+"%";
  const search=async()=>{
    setBusy(true);setData(undefined);
    ctl.current=new AbortController();
    try{
      const response=await fetch(API_BASE+"/api/item-upgrade/budget",{method:"POST",signal:ctl.current.signal,
        headers:{"Content-Type":"application/json"},body:JSON.stringify({session_id:session,slot,cap:Number(cap),goal})});
      if(!response.ok)throw Error();
      setData(await response.json());
    }catch{setData({error:"PoB2"});}finally{setBusy(false);}
  };
  return <details className="rounded border border-[#624124] bg-[#170e0b] p-2 text-xs leading-relaxed text-[#dec7ae]">
    <summary className="cursor-pointer font-semibold text-[#ffdb95]">{t("Найти улучшение по бюджету","Find upgrades within budget")}</summary>
    <fieldset disabled={busy} className="my-2 flex flex-wrap items-center gap-1">
      <input aria-label={t("Бюджет","Budget")} type="number" min={1} max={100000} className="w-16 rounded border border-[#674829] bg-black p-1" value={cap} onChange={e=>{setCap(e.target.value);setData(undefined);}}/> ex
      <select className="rounded border border-[#674829] bg-black p-1" value={goal} onChange={e=>{setGoal(e.target.value);setData(undefined);}}>
        <option value="dps">DPS</option><option value="ehp">EHP</option>
      </select>
      <button type="button" className="rounded border border-[#846235] px-2 py-1 text-[#ffda98] disabled:opacity-50"
        disabled={!Number.isInteger(+cap)||+cap<1||+cap>100000} onClick={search}>{busy?t("Примеряю…","Testing…"):t("Найти","Search")}</button>
    </fieldset>
    <p>{t("Один поиск Trade. До 12 примерок редких вещей в PoB2 для этого слота. Проверьте требования и сопротивления.","One Trade search. Try up to 12 rares for this slot in PoB2. Check requirements and resistances.")}</p>
    {data?.error&&<p className="text-amber-300">{data.error==="no_trials"?t("Нет доступных для примерки вещей или кэш устарел.","No usable offers or expired local sample."):data.error==="disabled"?t("Проверка цен выключена.","Price check disabled."):t("Поиск недоступен","Unavailable")+" · "+data.error} {data.retry_after_seconds&&data.retry_after_seconds+" s"}</p>}
    {data?.checked!=null&&<p>{t("Примерено","Tried")} {data.checked} · {t("Найдено на рынке","Listed")} {data.total}</p>}
    {data?.upgrades?.length===0&&<p>{t("Среди проверенных улучшений нет.","No gains among tested offers.")}</p>}
    {data?.upgrades?.map((row,i)=><details key={i} open={!i} className="my-1 border-t border-[#513721] py-1">
      <summary className="cursor-pointer text-[#ffda98]">{row.name} · {row.amount} {row.currency}</summary>
      <strong className="text-emerald-300">DPS {pct(row.dps)} · EHP {pct(row.ehp)}</strong>
      <p>{row.base}</p>{row.mods.map((m,j)=><p key={j}>{m}</p>)}
      {Object.entries(row.changes??{}).filter(([,n])=>n<0).map(([k,n])=><span className="mr-2 text-rose-300" key={k}>{k} {n}</span>)}
    </details>)}
    {data?.url&&<a className="underline" href={data.url} onClick={e=>openTradeLink(e,data.url)} target="_blank" rel="noreferrer">Trade ↗</a>}
  </details>;
}
