"use client";

import {useEffect,useMemo,useState} from "react";
import {API_BASE} from "@/lib/api";
import {estimateStash,reprice,rewards,type Catalog} from "@/lib/stashPricing";
import type {Finishing,FinishItem} from "@/lib/finishing";
import ListingReview,{type Review} from "./ListingReview";
import type {PriceCheck} from "@/lib/api";

export default function StashPricing({items,finishing,league,ru,version,live}:{live:boolean;
  items:(FinishItem&{name:string;review?:Review;checks?:PriceCheck[]})[]; finishing?:Finishing; league:string; ru:boolean; version:number;
}){
  const t=(a:string,b:string)=>ru?a:b;
  const [book,setBook]=useState<Catalog>(),[input,setInput]=useState(""),[query,setQuery]=useState(""),[limit,setLimit]=useState(25);
  useEffect(()=>{
    const ctl=new AbortController();
    fetch(API_BASE+"/api/loot/rewards",{signal:ctl.signal,cache:"no-store"}).then(r=>{
      if(!r.ok)throw Error();return r.json();
    }).then(v=>{if(!ctl.signal.aborted)setBook(v);}).catch(()=>{if(!ctl.signal.aborted)setBook({items:[],error:"offline"});});
    return ()=>ctl.abort();
  },[version,league]);
  const values=useMemo(()=>estimateStash(items,finishing,league,book?.league===league?book.rates??{}:{}),[items,finishing,league,book]);
  const suggestions=live?items.flatMap((item,i)=>{
    const rec=reprice(item,values[i],book?.league===league?book.rates??{}:{},Date.now()/1000);
    return rec&&rec.action!=="keep"?[{item,rec,price:values[i].market}]:[];
  }).sort((a,b)=>Number(a.rec.action==="review")-Number(b.rec.action==="review")||b.rec.age-a.rec.age):[];
  const matches=values.map((v,i)=>({...v,item:items[i]})).filter(v=>v.market!=null).sort((a,b)=>(b.market!-(b.ask??b.market!))-(a.market!-(a.ask??a.market!)));
  const listed=values.filter(v=>v.ask!=null);
  const totals=useMemo(()=>rewards(input,book?.items??[]),[input,book]);
  const prices=(book?.items??[]).filter(r=>[r.local,r.name,r.category,r.unit].some(k=>k?.toLowerCase().includes(query.trim().toLowerCase()))).sort((a,b)=>b.ex-a.ex);
  const fmt=(n:number)=>n.toLocaleString(ru?"ru":"en",{maximumFractionDigits:4});
  const field="w-full rounded border border-[#593920] bg-[#11090a] p-1.5";
  return <section className="space-y-2 rounded border border-[#664329] bg-[#170e0b] p-2">
    <strong className="text-[#ffdb95]">{t("Оценка сундука","Stash valuation")} · {league}</strong>
    <p>{t("По вашим ценам","Listed")} · {listed.length}/{items.length} ≈ {fmt(listed.reduce((n,r)=>n+r.ask!,0))} ex</p>
    <ListingReview items={items} live={live} ru={ru} league={league}/>
    {!items.some(item=>item.review)&&<details className="border-t border-[#513721] pt-1">
      <summary className="cursor-pointer text-[#edc580]">{t("Переоценка","Reprice")} · {live?suggestions.length:"—"}</summary>
      <p className="my-1 text-[11px] text-[#c8ac89]">{!live?t("Нужен свежий полный снимок торговца.","Requires a fresh complete merchant snapshot."):
        t("Сверяем с архивом каждые 5 минут. Снижение после суток, проверка без цены через три дня. Измените цену в игре вручную.","Local check every 5 min. Lower after a day, review missing quotes after three days. Change prices in game.")}</p>
      {live&&!suggestions.length&&<p>{t("Сейчас нет рекомендаций. Проверьте охват аналогами ниже.","No suggestions. See coverage below.")}</p>}
      {suggestions.slice(0,limit).map(({item,rec,price},i)=><div className="border-t border-[#513721] py-1" key={i}>
        <b>{item.name||item.base}</b> · {Math.floor(rec.age/3600)}{t(" ч"," h")} · {item.amount} {item.currency}
        <p className={rec.action==="raise"?"text-emerald-300":"text-amber-200"}>{rec.action==="raise"?t("Поднять","Raise"):rec.action==="lower"?t("Снизить","Lower"):
          rec.action==="remove"?t("Рассмотрите снятие · 7 дней по цене до 1 regal","Consider delisting · 7 days at ≤1 regal"):t("Перепроверить через Alt+E","Review via Alt+E")}
          {"unit" in rec && " → "+rec.amount+" "+rec.unit}{price!=null&&" · ≈ "+fmt(price)+" ex"}</p>
      </div>)}
      {suggestions.length>limit&&<button type="button" onClick={()=>setLimit(n=>n+25)}>{t("Ещё","More")}</button>}
    </details>}
    <details>
      <summary className="cursor-pointer text-[#edc580]">{t("По аналогам","Comparable offers")} · {matches.length}/{items.length} ≈ {fmt(matches.reduce((n,r)=>n+r.market!,0))} ex</summary>
      <p className="my-1 text-[11px] text-[#c8ac89]">{t("Оценены только вещи с тремя и более аналогами за 6 ч. Сверяем базу, редкость и числовые моды ±10%. Проверьте гнёзда и защиту через Alt+E.","3+ peers in 6h, same base, rarity and numeric rolls ±10%. Verify sockets and defence via Alt+E.")}</p>
      {matches.slice(0,limit).map((v,i)=><div key={i} className="border-t border-[#513721] py-1">
        <b>{v.item.name||v.item.base}</b> · {v.ask!=null?fmt(v.ask):"—"} → ≈ {fmt(v.market!)} ex ({v.count})
        {v.ask!=null&&v.market!>v.ask*1.2&&<span className="text-emerald-300"> · {t("Проверить цену","Review price")}</span>}
      </div>)}
      {matches.length>limit&&<button type="button" onClick={()=>setLimit(n=>n+25)}>{t("Ещё","More")}</button>}
    </details>
    <details className="space-y-2 border-t border-[#513721] pt-1">
      <summary className="cursor-pointer text-[#edc580]">{t("Цены наград","Reward prices")} · {book?book.items.length:"…"} · {book?.league}</summary>
      {book?.error?<p>{t("Курсы недоступны. Проверьте настройку цен.","Rates unavailable. Check price settings.")}</p>:<>
        {!!book?.missing?.length&&<p>{t("Нет курса","Missing")} · {book.missing.join(", ")}</p>}
        <textarea className={field} rows={3} value={input} maxLength={30000} onChange={e=>setInput(e.target.value)}
          placeholder={t("Вставьте предмет или список, по строке на награду\n3 x Сфера возвышения","Paste an item or one reward per line\n3 x Exalted Orb")}/>
        {!!totals.length&&<div className="max-h-40 overflow-auto">
          <strong>{t("Распознано","Matched")} · {totals.filter(r=>r.ex!=null).length}/{totals.length} ≈ {fmt(totals.reduce((sum,r)=>sum+(r.ex??0),0))} ex</strong>
          {totals.map((r,i)=><p key={i}>{r.n} × {r.name} · {r.ex!=null?fmt(r.ex)+" ex":"—"}</p>)}
        </div>}
        <input type="search" className={field} placeholder={t("Поиск по названию награды","Find reward")} value={query} onChange={e=>setQuery(e.target.value)}/>
        <div className="max-h-48 overflow-auto">{prices.map(r=><p key={r.category+r.unit} className="flex justify-between gap-1">
          <span>{ru&&r.local||r.name}</span><span className="shrink-0 text-emerald-300">{fmt(r.ex)} ex</span></p>)}</div>
        <p className="text-[11px] text-[#c8ac89]">poe.ninja · {t("Обменные цены. Первые 250 строк обрабатываются локально.","Exchange prices. First 250 rows processed locally.")}</p>
      </>}
    </details>
  </section>;
}
