"use client";

import {useEffect,useState} from "react";
import {API_BASE} from "@/lib/api";
import MerchantAging, {type Aging} from "./MerchantAging";

type Counts=Record<string,number>;
type Scan={layout:string;rejected:number;seen:number;elapsed:number};
type Report={aging?:Aging|null;scope:string;version:number;league:string;balances:Counts;pending:Counts;disputed:Counts;
  stash?:Scan;merchant?:Scan&{grid:string[];fits:boolean;items:{match:string}[]}};

export default function PanelReadings({ru,revision}:{ru:boolean;revision:number}){
  const [data,setData]=useState<Report>(),[tick,refresh]=useState(0),[busy,setBusy]=useState(false);
  const [error,setError]=useState(false),[name,choose]=useState("Exalted Orb"),[amount,enter]=useState("");
  const t=(r:string,e:string)=>ru?r:e;
  const url=API_BASE+"/api/panels";
  useEffect(()=>{
    setData(undefined);
    const ctl=new AbortController();
    let timer:ReturnType<typeof setTimeout>;
    async function read(){
      try {
        const res=await fetch(url,{cache:"no-store",signal:ctl.signal});
        if(!res.ok)throw Error();
        const value:Report=await res.json();
        if(!ctl.signal.aborted)setData(value);
      }catch{if(!ctl.signal.aborted)setData(undefined);}
      if(!ctl.signal.aborted)timer=setTimeout(read,5000);
    }
    void read();
    return ()=>{ctl.abort();clearTimeout(timer);};
  },[url,tick,revision]);
  useEffect(()=>{enter("");choose("Exalted Orb");},[data?.scope]);
  if(!data)return <p className="text-xs text-[#b8a18e]">{t("Для сверки сундука нужны профиль и лига.","Select a profile and league to check the stash.")}</p>;
  const g=data.merchant,s=data.stash;
  const changes=Object.entries(data.pending);
  const field="rounded border border-[#69452b] bg-[#160d09] px-2 py-1 text-[#f9ddad] disabled:opacity-50";
  async function save(action:"edit"|"dismiss",balances:Counts){
    if(!data||busy)return;
    setBusy(true);setError(false);
    try{
      const res=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({scope:data.scope,version:data.version,action,balances})});
      if(!res.ok)throw Error();
      window.dispatchEvent(new Event("wallet-update"));
      enter("");
    }catch{setError(true);}
    finally{setBusy(false);refresh(v=>v+1);}
  }
  const time=(v:Scan)=>new Date(v.seen*1000).toLocaleString(ru?"ru":"en");
  return <section className="space-y-2 rounded border border-[#674321] bg-[#170e0b] p-2 text-xs">
    <MerchantAging aging={data.aging} ru={ru}/>
    {changes.length>0&&<div className="space-y-1 text-amber-200" role="status">
      <b>{t("Сверьте изменения","Review changes")} · {data.league}</b>
      {changes.map(([key,n])=><div key={key} className="flex flex-wrap items-center gap-1">
        <span>{key} · {data.balances[key]} → {n}</span>
        <button className={field} disabled={busy} onClick={()=>save("edit",{[key]:n})}>{t("Принять","Accept")}</button>
        <button className={field} disabled={busy} onClick={()=>save("dismiss",{[key]:n})}>{t("Оставить прежнее","Keep previous")}</button>
      </div>)}
    </div>}
    {error&&<p role="alert">{t("Данные изменились или сервер недоступен. Проверьте числа ещё раз.","Data changed or server unavailable. Check values again.")}</p>}
    <details className="space-y-2">
      <summary className="cursor-pointer font-semibold text-[#ffe0a6]">{t("Валюта и места торговца","Currency and merchant space")} · {Object.keys(data.balances).length} {t("валют","currencies")}</summary>
      <p>{data.league} · {t("Фоновое чтение экрана отключено. Сохранённые данные исторические, количества можно уточнить вручную.","Background screen capture is disabled. Saved readings are historical; counts can be corrected manually.")}</p>
      <p className="text-[#dcb67c]">{t("Сохранённые количества не являются текущим балансом всей вкладки. Проверьте суммы вручную.","Saved counts are not the current balance of the whole tab. Check totals manually.")}</p>
      {s?.layout==="unsupported"&&<p>{t("Макет не распознан. Введите количество вручную.","Unknown layout. Enter counts manually.")}</p>}
      {s&&<p>{s.layout} · {time(s)} · {t("Не прочитано","Unread")} {s.rejected}</p>}
      <div className="flex flex-wrap gap-1">{Object.entries(data.balances).map(([k,v])=>
        <button className={field} key={k} onClick={()=>{choose(k);enter(String(v));}}>{k} · {v}</button>)}</div>
      {Object.entries(data.disputed).map(([k,v])=><p key={k}>{t("Под сомнением","Disputed")} · {k} · {v}</p>)}
      <form className="flex flex-wrap gap-1" onSubmit={e=>{e.preventDefault();void save("edit",{[name.trim()]:Number(amount)});}}>
        <input aria-label={t("Название валюты","Currency name")} className={field+" w-36"} value={name} onChange={e=>choose(e.target.value)} list="poa-currencies" maxLength={96} required/>
        <datalist id="poa-currencies">{Array.from(new Set(["Exalted Orb","Divine Orb","Regal Orb","Chaos Orb","Orb of Alchemy",...Object.keys(data.balances)])).map(k=><option key={k}>{k}</option>)}</datalist>
        <input aria-label={t("Количество","Count")} className={field+" w-20"} type="number" min={0} max={99999999} required value={amount} onChange={e=>enter(e.target.value)}/>
        <button className={field} disabled={busy||!name.trim()}>{t("Уточнить","Correct")}</button>
      </form>
      {g?.grid.length?<div className="flex flex-wrap gap-3" aria-label={t("Историческая сетка","Historical grid")}>
        <div className="grid w-32 gap-px" style={{gridTemplateColumns:"repeat("+g.grid[0].length+",1fr)"}}>
          {g.grid.join("").split("").map((c,i)=><span key={i} className="aspect-square" style={{background:c==="."?"#409e83":c==="#"?"#9e7148":"#574f58"}}/>)}
        </div>
        <div><p>{t("Последний сохранённый снимок","Last saved snapshot")} · {time(g)}</p><p>{t("Свободно","Free")} · {g.grid.join("").split(".").length-1}</p>
          <p>2 × 3 · {g.fits?t("было место","fit at snapshot"):t("нет подтверждения","unconfirmed")}</p>
          <p>{t("Серые клетки не прочитаны","Grey cells are unknown")} · {g.rejected}</p>
          <p>{t("Без точной привязки","Unmatched")} · {g.items.filter(i=>i.match!=="matched").length}/{g.items.length}</p>
        </div></div>:<p>{t("Пока нет читаемой сетки торговца.","No readable merchant grid yet.")}</p>}
    </details>
  </section>;
}
