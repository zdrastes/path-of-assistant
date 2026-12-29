"use client";

import {useEffect, useState} from "react";
import {BrainCircuit, Upload} from "lucide-react";
import {API_BASE} from "@/lib/api";
import {useI18n} from "@/lib/i18n";

type PrivateFit = {count:number; tested:number; trained?:boolean; active:boolean; error?:number; baseline?:number;
  errors?:{base:string;at:number;predicted:number;actual:number;error:number;factors:string[]}[];
  mean_error?:number; mean_baseline?:number; groups?:Record<string,{n:number;weight:number;pooled?:boolean}>};
type Ensemble = {asks:number; paired:number; pretrained:boolean; relative:boolean; weights:Record<string,Record<string,number>>};
interface Report {
  personal?:{at:number; converted:number; price:PrivateFit; demand:PrivateFit; ensemble?:Ensemble};
  crafts?:import("@/lib/api").CraftOutcome[];
  league:string; enabled:boolean; running:boolean; error?:string;
  sales:number; profiles:number; timed:number;
  horizons:Record<string,{wins:number;missed:number}>;
  feeds:Record<string,{at:number;count:number}>;
  models:{category:string;rarity:string;count:number;tested:number;cat?:number;knn?:number;using:boolean;at:number}[];
  exchanges:{unit:string;ex:number;volume:number}[];
  imports:{source:string;kind:string;count:number}[];
  accuracy:{price_n:number;error?:number};
}

const box="rounded-lg border border-[#523623] bg-[#180e0b] p-3 space-y-2";
const url=API_BASE+"/api/training";
export default function TrainingPanel(){
  const ru=useI18n().lang==="ru";
  const t=(r:string,en:string)=>ru?r:en;
  const [data,setData]=useState<Report>();
  const [failed,setFailed]=useState(false);
  const [source,setSource]=useState("");
  const [file,setFile]=useState<File>();
  const [confirmed,confirm]=useState(false);
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState("");
  const [revision,refresh]=useState(0);
  useEffect(()=>{
    const ctl=new AbortController();
    const update=async()=>{
      try{
        const res=await fetch(url,{cache:"no-store",signal:ctl.signal});
        if(!res.ok)throw Error();
        setData(await res.json());setFailed(false);
      }catch{if(!ctl.signal.aborted)setFailed(true);}
    };
    void update();
    const timer=setInterval(update,15000);
    return ()=>{clearInterval(timer);ctl.abort();};
  },[revision]);
  if(!data)return <p className="p-3 text-xs text-[#ecc898]">{failed?t("Сервер недоступен","Server unavailable"):t("Читаю архив…","Reading archive…")}</p>;
  const stamp=(n:number)=>new Date(n*1000).toLocaleString(ru?"ru":"en",{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
  const upload=async()=>{
    if(!file||!confirmed||busy)return;
    if(file.size>3800000)return setNotice(t("Размер файла до 3,8 МБ","Maximum size 3.8 MB"));
    setBusy(true);setNotice("");
    try{
      const res=await fetch(url+"/import",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({league:data.league,source,confirmed,text:await file.text()})});
      if(!res.ok)throw Error();
      const r=await res.json();
      setNotice(r.invalid?t("Все изменения отменены. Проверьте запись №","Nothing imported. Check row ")+r.invalid:
        t("Добавлено ","Added ")+r.added+t(" · Повторы "," · Duplicates ")+r.duplicates);
      refresh(x=>x+1);
    }catch{setNotice(t("Проверьте размер, лигу и формат файла.","Check size, league and format."));}
    finally{setBusy(false);}
  };
  const labels:Record<string,string>={ggg:t("Биржа GGG","GGG exchange"),scout:t("Scout · валюта","Scout · currency"),unique:t("Scout · уникальные","Scout · uniques")};
  return <section className="space-y-3 p-2 text-xs leading-relaxed text-[#d9c6b5]">
    <h2 className="flex items-center gap-2 font-serif text-lg font-bold text-[#edc584]"><BrainCircuit size={18}/>{t("Обучение модели","Model training")}</h2>
    <p>{data.league||t("Лига не определена","No league")} · {t("30 дней","30 days")}</p>
    {failed&&<p className="text-amber-300">{t("Данные устарели. Сервер недоступен.","Offline. Showing previous report.")}</p>}
    <div className={box}>
      <strong className="text-[#ffdb88]">{t("Продажи у торговца","Merchant sales")}</strong>
      <div className="grid grid-cols-3 gap-1">
        {[[t("Продано","Sold"),data.sales],[t("Со свойствами","With rolls"),data.profiles],[t("Со свойствами и сроком от индексации","Rolls and time since indexing"),data.timed]].map(([label,n])=>
          <div className="rounded bg-black/30 p-1.5" key={label}><b className="block font-mono text-lg text-emerald-300">{n}</b>{label}</div>)}
      </div>
      {Object.entries(data.horizons).map(([h,v])=><div key={h} className="flex justify-between gap-1">
        <b>{h}{t(" ч","h")}</b><span>{t("Продано","Sold")} {v.wins} · {t("Не продано в срок","Missed")} {v.missed}</span>
      </div>)}
      <p>{t("Учитываются вещи с подтверждённым временем и неизменной ценой. Пропажа из списка не доказывает продажу.","Only timed items with an unchanged price qualify. Disappearance is inconclusive.")}</p>
      <p>{t("Ошибка цены по сделкам в ex","Error vs ex sales")} · {data.accuracy.price_n?data.accuracy.error?.toFixed(1)+"% ("+data.accuracy.price_n+")":t("мало данных","insufficient data")}</p>
    </div>
    <div className={box}>
      <strong className="text-[#ffdb88]">{t("CatBoost по моей истории","CatBoost on my history")}</strong>
      {!data.personal ? <p>{t("Ожидание обучения на этом компьютере","Waiting for local training")}</p> : <>
        <p>{stamp(data.personal.at)} · {t("Пересчитано по курсу на дату продажи","Converted at historical rates")} · {data.personal.converted}</p>
        {data.personal.ensemble && <div className="rounded bg-black/30 p-2">
          <div>{t("Объявления для предобучения","Asks for pretraining")} · {data.personal.ensemble.asks}</div>
          <div>{t("Продажи с ценой рынка до выставления","Sales with a pre-listing reference")} · {data.personal.ensemble.paired}</div>
          <div>{t("Группы с проверенной поправкой к рынку","Groups with validated market adjustments")} · {Object.keys(data.personal.ensemble.weights).length}</div>
          <p className="text-[#bca693]">{t("Цена объявления служит ориентиром. Только подтверждённая сделка показывает, сколько заплатили.","Asking prices are references. Only completed sales tell us what buyers paid.")}</p>
        </div>}
        {(["price","demand"] as const).map(key=>{
          const fit=data.personal![key];
          const price=key==="price";
          const metric=(v:number)=>price?(v*100).toFixed(1)+"%":v.toFixed(3);
          return <div key={key} className="border-t border-[#412f21] pt-1">
            <div className="flex flex-wrap justify-between gap-1">
              <b>{price?t("Цена продажи","Sale price"):t("Продажа за 24 часа","Sale within 24h")}</b>
              <span className={fit.active?"text-emerald-300":"text-amber-300"}>{fit.active?t("Влияет на оценку","Active"):fit.trained?t("Только проверка","Validation only"):t("Мало данных","Insufficient data")}</span>
            </div>
            <p>{t("Всего примеров","Samples")} · {fit.count} · {t("Проверено на новых","Held out")} · {fit.tested}</p>
            {price && fit.mean_error!=null && fit.mean_baseline!=null && <p>{t("Средняя ошибка","Mean error")} · {metric(fit.mean_error)} · {t("Базовая","Baseline")} {metric(fit.mean_baseline)}</p>}
            {!!fit.errors?.length && <details>
              <summary className="cursor-pointer text-[#edc584]">{t("Самые большие ошибки цены","Largest price misses")}</summary>
              <p className="text-[#bca693]">{t("Прогноз пересчитан по более ранним сделкам. Свойства ниже влияли на прогноз. Причина расхождения может быть другой.","Replayed on earlier sales. Listed rolls influenced the prediction but may not explain the error.")}</p>
              {fit.errors.map((e,i)=><div className="border-t border-[#493022] py-1" key={i}>
                <span className="float-right text-amber-300">{metric(e.error)}</span>
                <b className="capitalize">{e.base}</b> · {stamp(e.at)}
                <div>{t("Прогноз","Estimate")} {e.predicted} ex → {t("Продано","Sold")} {e.actual} ex</div>
                {e.factors.length>0&&<div className="text-[#bca693]">{e.factors.join(" · ")}</div>}
              </div>)}
            </details>}
            {fit.groups && Object.keys(fit.groups).length>0 && <details>
              <summary className="cursor-pointer text-[#edc584]">{t("Проверка по группам","Group performance")}</summary>
              {Object.entries(fit.groups).sort((a,b)=>b[1].n-a[1].n).map(([group,g])=>{
                const [rarity,kind]=group.split("/");
                const names:Record<string,string>={rare:"Редкие",magic:"Волшебные",normal:"Обычные",unique:"Уникальные",Rings:"кольца",Belts:"пояса",Amulets:"амулеты",Boots:"обувь",Helmets:"шлемы",Gloves:"перчатки","Body Armours":"нательные доспехи",Shields:"щиты",Jewels:"самоцветы"};
                return <div key={group} className="flex flex-wrap justify-between gap-1">
                  <span>{ru?names[rarity]||rarity:rarity} · {ru?names[kind]||kind:kind}</span>
                  <span>{t("Проверено","Tests")} {g.n} · {t("Вес","Weight")} {(100*g.weight).toFixed(1)}%{g.pooled&&t(" · смежные группы"," · pooled")}</span>
                </div>;
              })}
            </details>}
            {fit.error!=null && fit.baseline!=null && <p>{price?t("Медианная ошибка","Median error"):t("Ошибка вероятности (Брайер)","Brier score")} · {metric(fit.error)} · {t("Базовая","Baseline")} {metric(fit.baseline)}</p>}
          </div>;
        })}
        <p className="text-[#bca693]">{t("Проверяем по времени после первых 12 примеров. Меньше ошибка — лучше. Для цены нужно от 5 проверок в группе, для спроса от 6 с разными исходами. Нужен выигрыш более 10% у простого прогноза. У цены дополнительно проверяем среднюю ошибку. Похожие сделки учитываются сразу.","Checks start after 12 examples, in time order. Lower is better. Price needs 5 tests per group, demand needs 6 with both outcomes. Each must beat its baseline by over 10%. We also check mean price error. Similar sales contribute immediately.")}</p>
        <p className="text-[#bca693]">{t("При 2–4 проверках цены или 2–5 проверках спроса возможна подсказка родственных групп той же редкости. Нужно от 8 общих проверок и преимущество в обеих выборках. Вес до 8% для цены и до 6% для спроса.","Smaller groups may borrow from related items of the same rarity with 2 local and 8 pooled tests and gains on both sets. Price weight ≤8%, demand ≤6%.")}</p>
      </>}
    </div>
    <details className={box}>
      <summary className="cursor-pointer text-[#ffdb88]">{t("Продажи после крафта","Crafted sales")} · {data.crafts?.length??0}</summary>
      <p>{t("Подтвердите расход после повторного Alt+Q. Для сопоставления нужны время выставления, уровень и минимум два свойства. Разница учитывает цену продажи, оценку до шага и расход на этот шаг. Сюда не входят непроданные вещи.","Confirm a step after another Alt+Q. Matching needs an indexed listing, level and at least two rolls. Net compares the sale with the pre-step estimate and material cost. Unsold items are excluded.")}</p>
      {data.crafts?.map((c,i)=><div key={i} className="border-t border-[#493022] py-1">
        <b>{c.base}</b> · {c.material} · {c.hours} {t("ч","h")}
        <p>{t("Продано","Sold")} {Number(c.revenue.toFixed(3))} ex · {t("Расход","Cost")} {c.cost} ex</p>
        <p>{c.profit==null?t("Нет исходной оценки","No starting value"):t("До шага ≈ ","Before ≈ ")+c.baseline+" ex · Δ "+c.profit+" ex"}</p>
      </div>)}
    </details>
    <div className={box}>
      <strong className="text-[#ffdb88]">{t("Проверка по объявлениям","Validation against asks")}</strong>
      <p>{data.running?t("Обучение в фоне…","Training…"):data.error?t("CatBoost недоступен. Работает локальный поиск.","CatBoost unavailable. Local search is active."):data.models.length?t("Обновлено ","Updated ")+stamp(data.models[0].at):t("Ожидание первой проверки","Awaiting first run")}</p>
      <p>{t("Медианная ошибка на новых объявлениях. Чем меньше, тем лучше. CatBoost включается для категории при достаточной выборке и выигрыше более 10%.","Median error on later listings. Lower is better. CatBoost needs sufficient evidence and over 10% improvement.")}</p>
      <table className="w-full text-left text-[11px] tabular-nums">
        <thead className="text-[#bda489]"><tr><th>{t("Категория","Class")}</th><th>{t("Всего / тест","Rows / test")}</th><th>kNN</th><th>CatBoost</th></tr></thead>
        <tbody>{data.models.map(m=><tr key={m.category+m.rarity} className="border-t border-[#412f21]">
          <td className="py-1">{m.category} · {m.rarity}</td><td>{m.count} / {m.tested}</td>
          <td>{m.knn==null?"—":m.knn+"%"}</td><td className={m.using?"text-emerald-300":""}>{m.cat==null?"—":m.cat+"%"}{m.using?" ✓":""}</td>
        </tr>)}</tbody>
      </table>
      <p>{t("Прочерк означает, что сравнимых примеров мало. Проверка начинается с 60 предметов в категории.","A dash means insufficient examples. Validation starts at 60 items per class.")}</p>
    </div>
    <div className={box}>
      <strong className="text-[#ffdb88]">{t("Источники","Feeds")}</strong>
      {Object.entries(labels).map(([k,label])=><p key={k}>{label} · {data.feeds[k]?data.feeds[k].count+" · "+stamp(data.feeds[k].at):data.enabled?t("ожидаем данные","waiting"):t("выключено","off")}</p>)}
      {data.exchanges.map(x=><div className="flex justify-between" key={x.unit}><span>1 {x.unit} ≈ {Number(x.ex.toPrecision(4))} ex</span><span>{t("Обменено","Traded")} {x.volume.toLocaleString()}</span></div>)}
    </div>
    <details className={box}>
      <summary className="cursor-pointer font-semibold text-[#ffdb88]">{t("Импорт данных","Import data")} · CSV / JSON</summary>
      <p>{t("UTF-8, до 10 000 записей. Укажите лигу, время UTC, стоимость в ex на момент наблюдения и числовые свойства. Подходят редкие и волшебные неосквернённые предметы за последние 30 дней.","UTF-8, up to 10,000 rows. Use UTC, observed ex prices and numeric stats. Uncorrupted rare or magic items within 30 days only.")}</p>
      <p>ask · {t("объявление","listing")} / sold · {t("продажа","sale")} / unsold · {t("не продано, hours ≥ 24","unsold, hours ≥ 24")}</p>
      <code className="block break-all whitespace-pre-wrap text-[11px]">{JSON.stringify([{league:data.league,at:"YYYY-MM-DDTHH:mm:ssZ",category:"Rings",base:"Iron Ring",rarity:"rare",corrupted:false,kind:"sold",ex:2,hours:6,rolls:{"+# to maximum life":90,"elemental_res":50}}],null,1)}</code>
      <p>{t("Для CSV те же заголовки, rolls — JSON в кавычках. При ошибке файл отклоняется целиком.","CSV uses the same keys and a quoted JSON rolls field. Invalid files are rejected in full.")}</p>
      <input className="w-full rounded bg-black/40 p-2" value={source} maxLength={80} onChange={e=>setSource(e.target.value)} placeholder={t("Название источника","Source name")}/>
      <input className="block w-full" type="file" accept=".csv,.json" onChange={e=>{setFile(e.target.files?.[0]);confirm(false);setNotice("");}}/>
      <label className="block"><input type="checkbox" checked={confirmed} onChange={e=>confirm(e.target.checked)}/> {t("Источник проверен, данные разрешено использовать и в них нет личных сведений","Source verified, permitted data only, no personal information")}</label>
      <button disabled={!confirmed||busy||!source.trim()||!file||!data.league} onClick={upload} className="flex items-center gap-2 rounded border border-[#805927] px-3 py-1 text-[#ffdb88] disabled:opacity-40"><Upload size={13}/>{t("Импортировать","Import")}</button>
      <p role="status">{notice}</p>
      {data.imports.map(r=><p key={r.source+r.kind}>{r.source} · {r.kind} · {r.count}</p>)}
    </details>
  </section>;
}
