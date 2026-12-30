"use client";
import {useEffect,useState} from "react";

type Box=[number,number,number,number];
export type Aging={at:number;expires:number;map_expires:number;partial?:boolean;observed?:number;total?:number|null;items:{name:string;base:string;since:number;box:Box|null}[]};

export default function MerchantAging({aging,grid,ru}:{aging?:Aging|null;grid?:string[];ru:boolean}){
  const [show,setShow]=useState(true),[,tick]=useState(0);
  const t=(r:string,e:string)=>ru?r:e;
  const [copied,setCopied]=useState("");
  const now=Date.now()/1000;
  useEffect(()=>{
    // Suppress stale marks even when the next API request is still in flight.
    const expiry=[aging?.expires,aging?.map_expires].filter((n):n is number=>!!n&&n>=Date.now()/1000);
    if(!expiry.length)return;
    const id=setTimeout(()=>tick(n=>n+1),Math.max(1,Math.min(...expiry)*1000-Date.now()+1));
    return ()=>clearTimeout(id);
  },[aging?.expires,aging?.map_expires,now>=Number(aging?.map_expires)]);
  const fresh=aging&&aging.at<=now&&now<=aging.expires?aging:null;
  const visibleGrid=!!(fresh&&!fresh.partial&&grid?.length&&now<=fresh.map_expires);
  const items=fresh?.items??[];
  const cells=new Map<number,string>();
  if(visibleGrid&&grid)for(const item of items){
    if(!item.box)continue;
    const [x,y,w,h]=item.box;
    for(let j=y;j<y+h;j++)for(let i=x;i<x+w;i++)cells.set(j*grid[0].length+i,item.name||item.base);
  }
  const n=items.filter(i=>visibleGrid&&i.box).length;
  return <section aria-label={t("Подсветка у торговца","Merchant highlights")} className="space-y-2 border-b border-[#674321] pb-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <strong className="font-serif text-[#edc580]">{t("У торговца · 48 ч без продажи","Merchant · unsold for 48h")} · {fresh?(fresh.partial?(items.length?"≥"+items.length:"—"):items.length):"—"}</strong>
      <label className="flex items-center gap-1"><input type="checkbox" checked={show} onChange={e=>setShow(e.target.checked)}/>{t("Подсветить","Highlight")}</label>
    </div>
    {fresh?.partial&&<p role="status" className="text-[#dcb67c]">{t("Подтверждено активных объявлений","Active listings confirmed")} {fresh.observed}/{fresh.total??"?"}. {t("Неполный снимок: показаны только подтверждённые объявления; точные позиции пока недоступны.","Partial snapshot: only confirmed listings are shown; exact positions are unavailable.")}</p>}
    {!fresh?<p>{t("Нужен свежий снимок объявлений этой лиги.","Waiting for a fresh listing snapshot for this league.")}</p>:
      !items.length?<p>{t("В последнем снимке нет подтверждённых объявлений от 48 часов.","No confirmed 48-hour listings in the latest snapshot.")}{fresh.partial&&t(" По остальным данных нет."," Other listings are unknown.")}</p>:
      show&&<>{!fresh.partial&&<p>{t("На карте оверлея","Located on overlay map")}: {n}/{items.length}. {t("Откройте вкладку торговца в игре на несколько секунд, оставив фокус на игре. Без точной привязки вещь остаётся в списке.","Keep the game focused with the merchant tab open for a few seconds. Items without a confirmed position stay in the list.")}</p>}
        <p>{t("Можно скопировать название и вручную найти вещь в игре. Проверяйте совпадения.","Copy a name to find the item manually in game. Verify matches.")}</p>
        <p role="status">{copied}</p>
        {n>0&&grid&&<div role="img" aria-label={t("Янтарные клетки: вещи в продаже от 48 часов","Amber cells: items listed for at least 48 hours")} className="grid w-44 gap-px" style={{gridTemplateColumns:"repeat("+grid[0].length+",1fr)"}}>
          {grid.join("").split("").map((c,i)=><span key={i} title={cells.get(i)} className="aspect-square" style={{background:cells.has(i)?"#f8bc4e":c==="#"?"#74573c":c==="."?"#26463f":"#514c54",outline:cells.has(i)?"1px solid #fff0ab":undefined}}/>)}
        </div>}
        <ul className="max-h-44 space-y-1 overflow-y-auto">{items.map((item,i)=><li key={i} className="border-l-2 border-[#f8bc4e] pl-2">
          <b>{item.name||item.base}</b>{item.name&&item.base&&" · "+item.base} · {Math.floor((fresh.at-item.since)/3600)} {t("ч","h")}
          {item.name&&<button type="button" className="ml-1 rounded border border-[#69452b] px-1 text-[#edc580]" onClick={async()=>{
            try{await navigator.clipboard.writeText(item.name);setCopied(t("Название скопировано","Name copied"));}
            catch{setCopied(t("Не удалось скопировать. Выделите название вручную.","Copy failed. Select the name manually."));}
          }}>{t("Копировать название","Copy name")}</button>}
          {visibleGrid&&item.box&&<span> · {t("строка","row")} {item.box[1]+1}, {t("столбец","column")} {item.box[0]+1}</span>}
        </li>)}</ul></>}
  </section>;
}
