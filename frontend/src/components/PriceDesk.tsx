"use client";

import { useEffect, useRef, useState } from "react";
import { API_BASE, openTradeLink, type PriceDeskData, type MarketOffer } from "@/lib/api";
import { MarketFollow } from "./MarketFollow";
import { labels } from "./EquipmentPreview";

type Result = {trackable?:boolean;changes?:PriceDeskData["changes"];rows?: MarketOffer[]; total?: number; error?: string; url?: string; retry_after_seconds?: number;
  price?: {median: number; currency: string}};
const btn = "rounded border border-[#674829] px-2 py-1 text-[#edc580] hover:bg-[#372418] disabled:opacity-50";
export default function PriceDesk({data,ru,loc}:{data:PriceDeskData;ru:boolean;loc:(s:string)=>string}) {
  const t=(a:string,b:string)=>ru?a:b;
  const [mode,setMode]=useState("quick");
  const [enabled,setEnabled]=useState(data.options.map(x=>x.active));
  const [base,setBase]=useState(false);
  const [result,setResult]=useState<Result>();
  const [busy,setBusy]=useState(false);
  const [cost,setCost]=useState("");
  const [deals,setDeals]=useState(false);
  const controller=useRef<AbortController|null>(null);
  useEffect(()=>()=>controller.current?.abort(),[]);
  const name=(key:string)=>labels[key]?.[ru?0:1] ?? loc(key);
  const num=(v:number)=>v.toLocaleString(ru?"ru":"en",{maximumFractionDigits:3});
  const rows=result?.rows ?? (result ? [] : data.rows);
  const dealsOnly=rows.filter(x=>x.reference);
  const extra=Math.max(0,Number(cost)||0);
  async function search(){
    controller.current?.abort();
    const ctl=new AbortController();
    controller.current=ctl;
    setBusy(true);setDeals(false);
    try {
      const r=await fetch(API_BASE+"/api/overlay/price-desk",{method:"POST",signal:ctl.signal,
        headers:{"Content-Type":"application/json"},body:JSON.stringify({token:data.token,mode,base,
          selected:enabled.flatMap((on,i)=>on?[i]:[])})});
      if(!r.ok) throw Error();
      const value=await r.json();
      if(!ctl.signal.aborted)setResult(value);
    } catch { if(!ctl.signal.aborted)setResult({error:"offline"}); }
    finally { if(!ctl.signal.aborted)setBusy(false); }
  }
  return <details className="my-2 rounded-md border border-[#674829] bg-[#170e0b] p-2 text-xs leading-relaxed">
    <summary className="cursor-pointer font-semibold text-[#f3cd8c]">{t("Поиск и аналоги","Search and peers")} · {rows.length}
      {!!dealsOnly.length && <span className="ml-2 text-emerald-300">{t("Ниже рынка","Below market")} · {dealsOnly.length}</span>}</summary>
    <fieldset disabled={busy} className="my-2 space-y-1">
      <div className="flex flex-wrap gap-1">{["quick","exact","wide"].map((id,i)=>
        <button key={id} type="button" className={btn+" aria-pressed:bg-[#52331c]"} aria-pressed={mode===id}
          onClick={()=>{setMode(id);setResult(undefined);}}>{[t("Исходный","Original"),t("Точный","Exact"),t("Шире","Wider")][i]}</button>)}</div>
      <p className="text-[#c8ac89]">{t("Точный — от ваших значений. Шире — от 80% для обычных числовых свойств.","Exact uses your rolls as minimums. Wider uses 80% for ordinary rolls.")}</p>
      {data.required.map((s,i)=><div className="text-[#ffd48c]" key={i}>◆ {loc(s)}</div>)}
      {data.base && <label className="block"><input type="checkbox" checked={base} onChange={()=>{setBase(!base);setResult(undefined);}}/> {t("Только","Only")} {data.base}</label>}
      {data.options.map((o,i)=><label className="block break-words" key={i}>
        <input type="checkbox" checked={enabled[i]} onChange={()=>{setEnabled(enabled.map((v,j)=>j===i?!v:v));setResult(undefined);}}/> {o.key?name(o.key)+" · "+num(o.value!):loc(o.line!)}</label>)}
      <button type="button" className={btn} onClick={search}>{busy?t("Поиск…","Searching…"):t("Найти по фильтрам","Apply filters")}</button>
    </fieldset>
    {result?.error && <p className="text-amber-200">{result.error==="expired"?t("Обновите оценку Alt+E.","Refresh with Alt+E."):result.error==="empty"?t("Выберите хотя бы один фильтр.","Select a filter."):t("Поиск недоступен","Search unavailable")+" · "+result.error}
      {!!result.retry_after_seconds && " · "+result.retry_after_seconds+" s"}</p>}
    <div className="text-[#edc580]">{result?t("Свой поиск","Your search"):t("Исходная выборка","Initial sample")}
      {result?.price && " · "+t("медиана","median")+" "+num(result.price.median)+" "+result.price.currency}
      {result?.total!=null && " · "+result.total}
      {result?.url && <a className="ml-2 underline" target="_blank" rel="noreferrer" href={result.url} onClick={e=>openTradeLink(e,result.url)}>Trade ↗</a>}</div>
    {(result??data).trackable&&<MarketFollow token={data.token} ru={ru} changes={(result??data).changes}/>}
    {!!rows.length && <>
      <label className="my-1 block"><input type="checkbox" checked={deals} onChange={()=>setDeals(!deals)}/> {t("Кандидаты на перепродажу","Resale candidates")} · {dealsOnly.length}</label>
      {(deals || dealsOnly.length>0) && <div className="mb-2 text-[#d8b990]">
        {t("Скидка от 20% к четырём и более аналогам за сутки. Проверьте цену, моды и доступность вручную.","20% below at least four recent peers. Verify rolls and availability.")}
        <label className="block">{t("Затраты на улучшение","Upgrade budget")} · ex <input className="w-16 rounded border border-[#674829] bg-black/50 px-1" type="number" step="any" min="0" placeholder="0" value={cost} onChange={e=>setCost(e.target.value)}/></label>
      </div>}
      <div className="max-h-64 overflow-auto">{(deals?dealsOnly:rows).map((r,i)=><details key={i} className="border-t border-[#513822] py-1" open={deals}>
        <summary className="cursor-pointer"><span className="float-right font-mono text-[#ffdc95]">{num(r.amount)} {r.currency}</span>{r.base||"—"}
          {r.reference && <span className="ml-1 text-emerald-300">◆</span>}</summary>
        <p>{r.listed?new Date(r.listed*1000).toLocaleString(ru?"ru":"en"):""} {r.ex!=null && " ≈ "+num(r.ex)+" ex"}</p>
        {r.reference && r.ex!=null && <p className="text-[#ffda98]">{t("Купить","Buy")} {num(r.ex)} → {t("ориентир","ask")} {num(r.reference)} ex · {r.peers} {t("аналогов","peers")} · {t("остаток после затрат","spread after costs")} {num(r.reference-r.ex-extra)} ex</p>}
        {Object.entries(data.own).map(([k,v])=>{
          const x=r.values[k], d=x-v;
          return <div key={k} className="flex justify-between gap-2"><span>{name(k)}</span>
            <span className={"shrink-0 tabular-nums "+(d>0?"text-sky-300":d<0?"text-amber-300":"")}>{num(v)} → {x==null?"—":num(x)+(d?" ("+(d>0?"+":"")+num(d)+")":"")}</span></div>;
        })}
      </details>)}</div>
      <p className="text-[#c8ac89]">{t("Ваша вещь → объявление. Разница цен не гарантирует прибыль.","Yours → listing. Spreads are not guaranteed profits.")}</p>
    </>}
  </details>;
}
