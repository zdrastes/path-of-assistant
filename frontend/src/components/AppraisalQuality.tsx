"use client";

import {useEffect, useState} from "react";
import {API_BASE} from "@/lib/api";
import type {TimingSummary} from "@/lib/appraisalTimings";

type Trial = {
  task:string; group:string; active:string; previous?:string; reason:string; paired:number; total:number;
  counts:Record<string,number>; coverage?:number;p95_ms?:number;actual?:{wins:number;misses:number};scores:Record<string,{error:number;large?:number;calibration?:number}>;
  bins:{version:string;expected:number;wins:number;n:number}[]; validated:number; threshold?:number;
};
type AuditRow={total:number;usable:number;wins:number;misses:number;excluded:Record<string,number>};
type Models = {audit?:{price:AuditRow;demand:AuditRow;manual:number;forecasts:number};minimum:number; fallback:boolean; counts:Record<string,{total:number;linked:number}>; groups:Trial[]};

function ModelReport({models,ru}:{models:Models;ru:boolean}) {
  const t=(a:string,b:string)=>ru?a:b;
  const task=(s:string)=>s==="price"?t("Цена","Price"):t("Спрос за 24 ч","24h demand");
  const why:Record<string,string>={
    collecting:t("Собираем примеры","Collecting examples"), validation:t("Идёт проверка на следующих предметах","Validating on later items"),
    improved:t("Ошибка снизилась в обоих периодах","Lower error in both periods"),
    baseline:t("Улучшение не подтверждено","No confirmed gain"), coverage:t("Есть пропуски у v2","Missing v2 predictions"),
    latency:t("Превышено время расчёта","Too slow"), rollback:t("Возврат к v1 после ухудшения или пропусков","Reverted after regression or missing data"),
    expired:t("Недостаточно свежих данных","Insufficient recent evidence"),
  };
  const reasons:Record<string,string>={future:"Из будущего",duplicate:"Повторное выставление",no_profile:"Нет характеристик",no_rate:"Нет курса на дату события",unconfirmed:"Нет подтверждения",unsold:"Нет продажи",repriced:"Цена менялась",gap:"Перерыв наблюдения",unknown:"Исход неизвестен",interval:"Неточный срок",open:"Сутки не прошли"};
  const percent=(x:number)=>Math.round(1000*x)/10+"%";
  return <details className="border-t border-[#503222] pt-2">
    <summary className="cursor-pointer font-semibold text-[#edc580]">{t("Сравнение моделей · 30 дней","Model comparison · 30 days")}</summary>
    {models.audit&&<div className="space-y-1 py-1">
      <p>{t("Отдельно от сделок","Separate from trades")} · {t("Прогнозы","Forecasts")} {models.audit.forecasts} · {t("Ручные отметки","Manual labels")} {models.audit.manual}</p>
      {(["price","demand"] as const).map(key=>{
        const row=models.audit![key];
        return row&&<details key={key}>
          <summary className="cursor-pointer text-[#edc580]">{task(key)} · {t("Пригодно","Usable")} {row.usable}/{row.total}</summary>
          {key==="demand"&&<p>{t("Продано за сутки","Sold in 24h")} {row.wins} · {t("Не продано за сутки","Unsold at 24h")} {row.misses}</p>}
          {Object.entries(row.excluded).filter(([,n])=>n>0).map(([k,n])=><p key={k}>{ru?reasons[k]||k:k} · {n}</p>)}
        </details>;
      })}
    </div>}
    {models.fallback && <p className="text-amber-300">{t("Ошибка проверки. Используется v1.","Check failed. Using v1.")}</p>}
    <p className="my-1 text-[11px] text-[#cbb5a1]">{t("v1 работает по умолчанию. Для перехода на v2 нужно минимум","v1 is the default. Minimum to switch to v2")} {models.minimum} {t("разных предметов в группе и улучшение в двух периодах.","distinct items per group and an improvement in both periods.")}</p>
    {["price","demand"].map(k=><div key={k}>{task(k)} · {t("с прогнозом до выставления","forecast before listing")} {models.counts[k]?.linked??0}/{models.counts[k]?.total??0}</div>)}
    {models.groups.map(g=><div key={g.group+g.task} className="mt-2 border-t border-[#503222] pt-2">
      <strong>{task(g.task)} · {g.group}</strong>
      <p className="text-[#edc580]">{g.previous && g.previous+" → "}{g.active} · {why[g.reason]??g.reason}</p>
      <p>{t("Общая выборка","Paired")} {g.paired}/{g.total} · {t("Проверка","Validation")} {g.validated}</p>
      {g.coverage!=null&&<p>{t("Покрытие","Coverage")} {percent(g.coverage)} · p95 {g.p95_ms??"—"} {t("мс","ms")}</p>}
      {g.task==="demand"&&g.actual&&<p>{t("Успехи / промахи за сутки","24h wins / misses")} · {g.actual.wins} / {g.actual.misses}</p>}
      <p className="text-[#cbb5a1]">{g.task==="price"?t("Медианная ошибка · промахи свыше 50%","Median error · misses over 50%"):t("Средняя квадратичная ошибка вероятности","Brier score")}</p>
      {Object.entries(g.counts).map(([v,n])=>{
        const m=g.scores[v];
        return <p key={v}>{v==="simple"?t("Простой прогноз","Simple"):v} · {n}/{g.total} · {m ? g.task==="price"?percent(m.error)+" · "+m.large:m.error.toFixed(3):"—"}{m?.calibration!=null?" · "+t("Ошибка калибровки ","Calibration error ")+percent(m.calibration):""}</p>;
      })}
      {g.bins.map((b,i)=><p key={i}>{b.version} · {t("прогноз","forecast")} {percent(b.expected)} · {t("факт","observed")} {b.wins}/{b.n} ({percent(b.wins/b.n)})</p>)}
    </div>)}
  </details>;
}

export interface Quality {
  models?: Models;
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
  auto?:{count:number;late:number;prices:number;demand:number;median_error:number|null;brier:number|null};
  listed_matches?: number;
  legacy_possible?: number;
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
    {q.auto&&<div className="rounded border border-[#503222] p-2">
      <strong>{t("Автопрогнозы торговца","Merchant forecasts")} · {q.auto.count}</strong>
      <p>{t("В первые 15 минут","First 15 min")} · {q.auto.count-q.auto.late} · {t("Вне проверки","Excluded")} · {q.auto.late}</p>
      <p>{t("Проверено по продажам","Price results")} · {q.auto.prices}{q.auto.median_error!=null?" · "+t("медианная ошибка","median error")+" "+Math.round(q.auto.median_error*100)+"%":""}</p>
      <p>{t("Проверено за 24 ч","24h outcomes")} · {q.auto.demand}{q.auto.brier!=null?" · Brier "+q.auto.brier.toFixed(3):""}</p>
    </div>}
    <p>{t("С прогнозом в последнем снимке объявлений","Last snapshot listings with a forecast")} · <b>{q.listed_matches ?? 0}</b></p>
    {!!q.legacy_possible && <p className="text-amber-200">{t("Похожие старые оценки","Possible legacy matches")} · {q.legacy_possible}. {t("Время выставления неизвестно. В проверку прогнозов не входят.","Listing time unknown. Excluded from forecast validation.")}</p>}
    <p className="text-[11px] text-[#c1a58d]">{t("Для отдельной проверки до выставления нажмите Alt+E, дождитесь цены и выставьте вещь в течение суток. Для обучения на сделках прогноз не обязателен.","Press Alt+E, wait for a price and list within 24 hours to validate a forecast. Training on sales does not require a forecast.")}</p>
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
    {q.models && <ModelReport models={q.models} ru={ru}/>}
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
    {stats?.runtime&&<div className="mt-1 border-b border-[#51331e] pb-1">
      <p>{t("После запуска · медиана / p95, мс","Since startup · median / p95, ms")}</p>
      {Object.entries(stats.runtime).map(([k,v])=><p key={k}>{({local:t("Разбор","Parsing"),network:t("Запрос торговли","Trade request"),ai:t("Совет","Advice"),pob:"PoB2"} as Record<string,string>)[k]??k} · {v.p50??"—"} / {v.p95??"—"} · n={v.count} · {t("ошибки","failed")} {v.failed??0}</p>)}
    </div>}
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
