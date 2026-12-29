"use client";

import {useEffect, useState} from "react";
import {API_BASE} from "@/lib/api";
import type {TimingSummary} from "@/lib/appraisalTimings";

export interface Quality {
  total: number;
  priced: number;
  timed: number;
  profiled: number;
  forecasts: number;
  classes: Record<string, number>;
  price_samples: number;
  demand_samples: number;
  listings_at: number | null;
  listings_partial: boolean;
  reasons: Record<string, number>;
  sources: Record<string, number>;
  currencies: Record<string, number>;
  bases: [string,number][];
}

const box = "rounded-lg border border-[#51331e] bg-[#1a100d] p-3 space-y-2";

export function AppraisalQuality({data:q,ru}:{data:Quality;ru:boolean}) {
  const t=(a:string,b:string)=>ru?a:b;
  const labels:Record<string,string> = {
    no_start:t("Неизвестно начало объявления","Unknown listing time"),
    no_profile:t("Нет свойств","Missing item profile"),
    no_forecast:t("Нет совпадения за сутки до выставления","No match in the preceding day"),
    ambiguous:t("Несколько похожих вещей","Ambiguous item"),
    repriced:t("Цена менялась","Repriced"),
    reference:t("Приблизительные аналоги","Approximate"),
    prediction:t("Локальная модель","Local model"),
    saved:t("Архив","Archive"), market:t("Рынок","Market"),
    legacy:t("Прежняя история","Legacy history"), scout:"PoE2 Scout",
    unknown_class:t("Категория неизвестна","Unknown class"),
  };
  const n = q.reasons.linked ?? 0;
  return <section className={box}>
    <h4 className="font-semibold text-[#edc580]">{t("Качество данных","Evidence quality")}</h4>
    <div className="flex items-baseline justify-between gap-2">
      <span>{t("Продажи с оценкой до выставления","Sales with a pre-listing forecast")}</span>
      <strong className="font-mono text-emerald-300">{n} / {q.total}</strong>
    </div>
    {!!q.total && <div className="h-1 overflow-hidden rounded bg-[#503222]">
      <div className="h-full bg-emerald-400" style={{width:100*n/q.total+"%"}}/>
    </div>}
    <div className="grid grid-cols-3 gap-1 text-[11px]">
      {[[t("С ценой","Priced"),q.priced],[t("Со свойствами","With stats"),q.profiled],[t("Со сроком","Timed"),q.timed]].map(([label,v])=>
        <div key={label} className="rounded border border-[#503222] px-1.5 py-1">{label}<p className="font-mono text-sm text-[#ffe1a0]">{v}</p></div>)}
    </div>
    <p>{t("Оценки с ценой за период","Priced checks in period")} · {q.forecasts}</p>
    <p>{t("Примеры до проверки модели","Samples before model validation")} · {t("цена","price")} {q.price_samples} · {t("спрос за 24 ч","24h demand")} {q.demand_samples}</p>
    <p className="text-[11px] text-[#c1a58d]">{t("Для спроса учитываются и объявления, остававшиеся в продаже сутки.","Demand includes listings still active after one day.")}</p>
    <p>{t("Объявления","Listings")} · {q.listings_at ? new Date(q.listings_at*1000).toLocaleString(ru?"ru-RU":"en-US") : t("нет снимка","no snapshot")}
      {q.listings_partial && <span className="text-amber-300"> · {t("неполный снимок","partial snapshot")}</span>}</p>
    {n<q.total && <details open><summary className="cursor-pointer text-[#edc580]">{t("Причины пропусков","Excluded sales")} · {q.total-n}</summary>
      {Object.entries(q.reasons).filter(([k])=>k!=="linked").map(([k,v])=>
        <p key={k} className="flex justify-between gap-2 py-0.5"><span>{labels[k]??k}</span><b>{v}</b></p>)}
    </details>}
    {!!q.total && <details><summary className="cursor-pointer text-[#edc580]">{t("Источники, валюты, категории и базы","Sources, currencies, classes and bases")}</summary>
      {[Object.entries(q.sources),Object.entries(q.currencies),Object.entries(q.classes??{}),q.bases].map((rows,i)=>
        <p key={i} className="mt-1 break-words">{rows.map(([k,v])=>(labels[k]??k)+" × "+v).join(" · ")}</p>)}
    </details>}
    <p className="text-[11px] text-[#c1a58d]">{t("Только подтверждённые продажи. Исчезновение объявления и примерный срок не считаются подтверждением.","Only verified sales. Disappearing listings and estimated durations are not proof.")}</p>
  </section>;
}

export function TimingReport({revision,ru}:{revision:number;ru:boolean}) {
  const [stats,setStats]=useState<TimingSummary|null>();
  const t=(a:string,b:string)=>ru?a:b;
  useEffect(()=>{
    const ctrl=new AbortController();
    fetch(API_BASE+"/api/overlay/timings",{signal:ctrl.signal,cache:"no-store"})
      .then(r=>r.ok?r.json():null).then(s=>{if(!ctrl.signal.aborted)setStats(s);})
      .catch(()=>{if(!ctrl.signal.aborted)setStats(null);});
    return ()=>ctrl.abort();
  },[revision]);
  const rows=stats?.rows.filter(row=>row.count);
  return <details className={box}>
    <summary className="cursor-pointer font-semibold text-[#edc580]">{t("Скорость оверлея","Overlay speed")} · Alt+E / Alt+Q</summary>
    {rows?.length ? <>
      <p className="text-[11px] text-[#c1a58d]">{t("Последние 1 000 вызовов за всё время. От нажатия до показа, мс. Первая проверка после запуска показана отдельно.","Last 1,000 calls across all periods. Key to display in ms. First check after startup shown separately.")}</p>
      {rows.map(r=><div key={r.key+r.cache} className="space-y-1 border-t border-[#51331e] pt-2">
        <b>{r.key==="alt_e"?"Alt+E":"Alt+Q"} · {r.cache==="cold"?t("Первый","First"):t("Повторные","Repeat")} · {r.count}</b>
        <div className="grid grid-cols-[1fr_auto_auto_auto] gap-x-3 gap-y-1 text-right tabular-nums">
          <span/><span>n</span><span>{t("Медиана","Median")}</span><span>p95</span>
          {[r.first,r.refined,r.final].map((m,i)=>r.key==="alt_q" && i===1 ? null : <div className="contents" key={i}>
            <span className="text-left">{[t("Первый ответ","First result"),t("Уточнение","Refined"),t("Итог","Final")][i]}</span>
            <span>{m.count}</span><span>{m.p50??"—"}</span><span>{m.p95??"—"}</span>
          </div>)}
        </div>
        <p className="text-[11px] text-[#c1a58d]">{t("Без результата","No result")} {r.no_result} · {t("Отмена","Cancelled")} {r.cancelled} · {t("Ожидание","Pending")} {r.pending}</p>
        <p className="text-[11px] text-[#c1a58d]">{t("Лимит торговли","Market limit")} {r.market_limit} · {t("Ошибка перевода","Translation failed")} {r.translation_failed}</p>
      </div>)}
    </>:<p>{stats===null?t("Статистика недоступна","Timings unavailable"):t("Пока нет замеров. Проверьте предмет через Alt+E или Alt+Q.","No measurements yet. Use Alt+E or Alt+Q in game.")}</p>}
  </details>;
}
