"use client";
import {useEffect,useState} from "react";
import {merchantSearchBatches} from "@/lib/merchantSearch";

export type Aging={at:number;expires:number;partial?:boolean;observed?:number;total?:number|null;items:{name:string;base:string;since:number}[]};

export default function MerchantAging({aging,ru}:{aging?:Aging|null;ru:boolean}){
  const [show,setShow]=useState(true),[,tick]=useState(0);
  const t=(r:string,e:string)=>ru?r:e;
  const [copied,setCopied]=useState("");
  const now=Date.now()/1000;
  useEffect(()=>{
    // Hide stale search candidates even when the next API request is still in flight.
    if(!aging?.expires||aging.expires<Date.now()/1000)return;
    const id=setTimeout(()=>tick(n=>n+1),Math.max(1,aging.expires*1000-Date.now()+1));
    return ()=>clearTimeout(id);
  },[aging?.expires]);
  const fresh=aging&&aging.at<=now&&now<=aging.expires?aging:null;
  const items=fresh?.items??[];
  const queries=merchantSearchBatches(items);
  const button="rounded border border-[#69452b] px-2 py-1 text-[#edc580]";
  async function copy(text:string){
    try{await navigator.clipboard.writeText(text);setCopied(t("Скопировано. Вставьте вручную в поле поиска торговца.","Copied. Paste manually into the merchant search field."));}
    catch{setCopied(t("Не удалось скопировать. Выделите текст вручную.","Copy failed. Select the text manually."));}
  }
  return <section aria-label={t("Подсветка у торговца","Merchant highlights")} className="space-y-2 border-b border-[#674321] pb-2">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <strong className="font-serif text-[#edc580]">{t("У торговца · 48 ч без продажи","Merchant · unsold for 48h")} · {fresh?(fresh.partial?(items.length?"≥"+items.length:"—"):items.length):"—"}</strong>
      <label className="flex items-center gap-1"><input type="checkbox" checked={show} onChange={e=>setShow(e.target.checked)}/>{t("Список","List")}</label>
    </div>
    {fresh?.partial&&<p role="status" className="text-[#dcb67c]">{t("Подтверждено активных объявлений","Active listings confirmed")} {fresh.observed}/{fresh.total??"?"}. {t("Неполный снимок: показаны только подтверждённые объявления.","Partial snapshot: only confirmed listings are shown.")}</p>}
    {!fresh?<p>{t("Нужен свежий снимок объявлений этой лиги.","Waiting for a fresh listing snapshot for this league.")}</p>:
      !items.length?<p>{t("В последнем снимке нет подтверждённых объявлений от 48 часов.","No confirmed 48-hour listings in the latest snapshot.")}{fresh.partial&&t(" По остальным данных нет."," Other listings are unknown.")}</p>:
      show&&<>
        <p>{t("В игре откройте «Торговля → Лавка». Скопируйте запрос и вручную вставьте его в поле «Введите слова для поиска». Выделение совпадений выполняет сама игра.","Open the merchant shop in game. Copy a search and paste it manually into the game's search field. The game highlights matching items.")}</p>
        <p className="text-[#dcb67c]">{t("Проверяйте совпадения: одинаковое название ещё не означает тот же предмет. Для нескольких названий предложены пробные короткие запросы через |. Если формат не поддерживается игрой, используйте отдельное название.","Verify matches: the same name does not prove item identity. Short experimental | queries combine names. If the game does not support them, copy individual names instead.")}</p>
        {queries.some(q=>q.count>1)&&<div aria-label={t("Поисковые запросы","Search queries")} className="space-y-1">
          {queries.map((q,i)=><div key={q.text} className="flex flex-wrap items-center gap-1">
            <button type="button" className={button} onClick={()=>void copy(q.text)}>{t("Копировать поиск","Copy search")} {i+1} · {q.count}</button>
            <code className="break-all text-[#dcb67c]">{q.text}</code>
          </div>)}
        </div>}
        <p role="status">{copied}</p>
        <ul className="max-h-44 space-y-1 overflow-y-auto">{items.map((item,i)=><li key={i} className="border-l-2 border-[#f8bc4e] pl-2">
          <b>{item.name||item.base}</b>{item.name&&item.base&&" · "+item.base} · {Math.floor((fresh.at-item.since)/3600)} {t("ч","h")}
          {item.name&&<button type="button" className={"ml-1 "+button} onClick={()=>void copy(item.name)}>{t("Копировать название","Copy name")}</button>}
        </li>)}</ul></>}
  </section>;
}
