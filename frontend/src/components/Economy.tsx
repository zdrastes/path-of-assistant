"use client";

import { useState, useEffect } from "react";
import { API_BASE, type MarketTrend, type OverlayComparisonResult } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

import {MarketFollow,type Job} from "./MarketFollow";
import { VisiblePrice } from "./ItemSaleSection";
import { AppraisalQuality, TimingReport, type Quality } from "./AppraisalQuality";

import EconomyDetails, {type Details} from "./EconomyDetails";

interface Summary extends Details {
  quality?: Quality;
  daily:{date:string;income:number;spent:number;sold:number;unknown:number}[];
  materials:[string,number][];median:number|null;within_day:number;watches:Job[];
  league: string; count: number; totals: Record<string, number>; unknown: number;
  income: number; spent: number; net: number; timed: number; average: number | null;
  top: [string, number][]; synced?: number; partial: boolean;
  validation?: {median_error:number|null;counts:Record<string,number>;bands:Record<string,{sold:number;n:number}>};
  accuracy: { price_n: number; error: number | null; demand_n: number; correct: number };
}

const stamp = (at: number, ru: boolean) => new Date(at * 1000).toLocaleString(ru ? "ru" : "en", {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
});

export function SyncStamp({ build }: { build?: { synced_at?: number; local_saved_at?: number; url: string } | null }) {
  const { lang } = useI18n();
  const ru = lang === "ru";
  if (!build?.url?.startsWith("pob2-local://")) return null;
  const old = !build.local_saved_at || Date.now()/1000 - build.local_saved_at > 86400;
  return <details className={"basis-full text-[11px] " + (old ? "text-amber-300" : "text-[#c1a58d]")}>
    <summary className="cursor-pointer">PoB2 · {build.synced_at ? (ru ? "синхронизация " : "synced ") + stamp(build.synced_at, ru) : (ru ? "нет даты синхронизации" : "sync time unknown")}
      {old && (ru ? " · проверьте актуальность" : " · check save")}</summary>
    {build.local_saved_at && <p>{ru ? "Файл сохранён " : "File saved "}{stamp(build.local_saved_at, ru)}</p>}
    {ru ? "Импортируйте героя в PoB2 и нажмите Ctrl+S. Закреплённый профиль обновляется автоматически, если нет локальных правок." :
      "Import your character in PoB2 and press Ctrl+S. The pinned profile refreshes automatically unless locally edited."}
  </details>;
}

export function Trend({ data, ru }: { data?: MarketTrend | null; ru: boolean }) {
  if (!data) return null;
  return <div className="mt-1 flex flex-wrap gap-x-2 text-[11px] text-[#cbb5a0]">
    <span>{ru ? "Медиана" : "Median"} ≈ {Number(data.median.toPrecision(3))} ex · {stamp(data.at, ru)} · {ru ? "замеров" : "samples"} {data.samples}</span>
    {[1,3,7].map(d => {
      const n = data.changes[d];
      return <span key={d}>{d}{ru ? "д" : "d"} {n == null ? "—" : (n > 0 ? "+" : "") + n + "%"}</span>;
    })}
  </div>;
}

export function QuickVerdict({ data, ru }: { data: OverlayComparisonResult; ru: boolean }) {
  const { sale, goal_fit: fit, verdict, deltas } = data;
  if (!sale && !fit) return null;
  const t = (a: string,b: string) => ru ? a : b;
  const dps = deltas.character;
  const outlook = sale?.outlook;
  const quick = outlook?.tiers.quick;
  const price = sale?.market?.plans?.market;
  const npc = sale?.decision === "skip" && quick?.chance === "low" && (outlook?.sample ?? 0) >= 10 &&
    quick.trials >= 3 && !quick.wins && price?.currency === "regal" && price.amount <= 1 && verdict === "downgrade" && !fit;
  const [label, color] = data.pob_pending ? [t("Считаю в PoB…","Checking PoB…"),"text-white"]
    : data.weapon_pending ? [t("Примеряю оружие…","Trying weapon…"),"text-white"]
    : verdict === "upgrade" && !data.character_pending ? [t("Надеть","Equip"),"text-emerald-300"]
    : (fit?.percent ?? 0) >= 75 ? [t("Оставить для гайда","Keep for guide"),"text-sky-300"]
    : sale?.pending || data.character_pending ? [t("Сравниваю…","Comparing…"),"text-white"]
    : (sale?.margin ?? 0) > 0 ? [t("Проверить крафт","Check craft") + " · Alt+Q","text-purple-300"]
    : sale?.decision === "list" && price ? [t("Выставить","List"),"text-yellow-300"]
    : npc ? [t("Предложить NPC","Check NPC offer"),"text-rose-300"]
    : [t("Нужна проверка","Check item"),"text-white"];
  return <div className="rounded border border-[#483124] bg-[#180f0d] px-2.5 py-1.5 text-xs text-[#decebb]">
    <div className="flex flex-wrap justify-between gap-1"><strong className={color}>{label}</strong>
      {dps?.dps_before != null && dps.dps_after != null && <span>{dps.weapon && Object.keys(dps.weapon.short).length ? t("Потенциал","Potential") : "DPS"} {Math.round(dps.dps_before)} → {Math.round(dps.dps_after)}</span>}</div>
    {sale && <VisiblePrice sale={sale} ru={ru} />}
    {!!sale?.margin && <p className="text-purple-200">{t("Крафт по сохранённым ценам","Craft at saved prices")} ≈ +{Number(sale.margin.toPrecision(3))} ex</p>}
    {fit && <details><summary className="cursor-pointer">{t("Гайд","Guide")} · {fit.percent == null ? "—" : fit.percent + "%"} · {fit.name}</summary>
      <p>{t("Совпало","Matched")} {fit.matched}/{fit.total} · {t("частично","partial")} {fit.partial} · {t("без оценки","unknown")} {fit.ignored}</p>
      {fit.missing.map((s,i) => <p key={i}>− {s}</p>)}</details>}
    <Trend data={sale?.trend} ru={ru} />
  </div>;
}

export function Economy() {
  const { lang } = useI18n();
  const ru = lang === "ru";
  const t = (a: string,b: string) => ru ? a : b;
  const [days, setDays] = useState(7);
  const [data, setData] = useState<Summary>();
  const [error,setError] = useState(false);
  const [revision,refresh] = useState(0);
  useEffect(()=>{
    const timer=window.setInterval(()=>{if(!document.hidden)refresh(n=>n+1);},300000);
    return ()=>window.clearInterval(timer);
  },[]);
  useEffect(() => {
    const ctl = new AbortController();
    setData(undefined);
    setError(false);
    fetch(API_BASE + "/api/economy?days=" + days, { signal: ctl.signal, cache: "no-store" })
      .then(r => { if (!r.ok) throw Error(); return r.json(); })
      .then(d => { if (!ctl.signal.aborted) setData(d); })
      .catch(() => { if (!ctl.signal.aborted) setError(true); });
    return () => ctl.abort();
  }, [days, revision]);
  const fmt = (n: number) => n.toLocaleString(lang,{maximumFractionDigits: 3});
  const a = data?.accuracy;
  const box = "rounded-lg border border-[#51331e] bg-[#1a100d] p-3 space-y-2";
  return <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs text-[#decebb]">
    <div className="flex flex-wrap items-center gap-1">
      {[1,7,30].map((n,i) => <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}
        className="rounded border border-[#62432b] px-3 py-1.5 aria-pressed:bg-[#4b3016] aria-pressed:text-[#ffe4a8]">
        {(ru ? ["Сутки","Неделя","30 дней"] : ["Day","Week","30 days"])[i]}</button>)}
      <button className="ml-auto text-[#edc580]" onClick={() => refresh(n => n+1)}>{t("Обновить","Refresh")}</button>
    </div>
    <TimingReport revision={revision} ru={ru}/>
    {!data || !a ? <p role="status">{error ? t("Не удалось прочитать журнал.","Journal unavailable.") : t("Считаю…","Loading…")}</p> : <>
      <div className={box}>
        <p>{data.league} · {t("Продано","Sold")} {data.count}</p>
        <div className="grid grid-cols-3 gap-1">
          {[t("Выручка","Revenue"), t("Расходы","Spent"), t("Итого","Net")].map((label,i) =>
            <div key={label}>{label}<p className={"break-words font-mono text-sm " + (i===2 ? data.net < 0 ? "text-rose-300" : "text-emerald-300" : "text-[#ffe1a0]")}>{fmt([data.income,data.spent,data.net][i])} ex</p></div>)}
        </div>
        <p>{Object.entries(data.totals).map(([k,v]) => fmt(v)+" "+k).join(" · ")}</p>
        <p className="text-[11px] text-[#c1a58d]">{t("По текущим курсам. Вычтены только подтверждённые расходы Alt+Q.","Current rates. Only confirmed Alt+Q costs deducted.")}</p>
        {(data.partial || data.unknown > 0 || !data.synced) && <p className="text-amber-300">{t("Данные неполные. Без курса","Partial data. Unpriced sales")} · {data.unknown}</p>}
      </div>
      <EconomyDetails data={data} ru={ru}/>
      {data.quality && <AppraisalQuality data={data.quality} ru={ru}/>}
      <div className={box}>
        <h4 className="font-semibold text-[#edc580]">{t("Динамика объявлений","Listing changes")}</h4>
        {!data.watches?.length&&<p>{t("Откройте Alt+E → Поиск и аналоги → Следить за спросом.","Open Alt+E → Search and peers → Track demand.")}</p>}
        {data.watches?.map(job=><MarketFollow key={job.token} job={job} token={job.token} ru={ru} changes={job.changes}/>)}
      </div>
      <div className={box}>
        <h4 className="font-semibold text-[#edc580]">{t("По дням · ex","Daily · ex")}</h4>
        <div className="grid grid-cols-5 gap-1 text-[11px] tabular-nums">
          {(ru?["Дата","Сделки","Доход","Затраты","Итог"]:["Date","Sales","Income","Costs","Net"]).map(h=><span key={h} className="text-[#c7a781]">{h}</span>)}
          {data.daily?.map(r=><div key={r.date} className="contents"><span>{r.date}</span><span>{r.sold}</span>
            <span>{fmt(r.income)}{r.unknown?"*":""}</span><span>{fmt(r.spent)}</span>
            <b className={r.income>=r.spent?"text-emerald-300":"text-rose-300"}>{fmt(r.income-r.spent)}</b></div>)}
        </div>
        {!!data.unknown&&<p>{t("* Часть продаж без курса","* Some sales lack rates")}</p>}
        {!!data.materials?.length&&<details><summary className="cursor-pointer text-[#edc580]">{t("Расходы на крафт","Craft costs")}</summary>
          {data.materials.map(([m,v])=><p key={m}>{m} · {fmt(v)} ex</p>)}</details>}
      </div>
      <div className={box}>
        <p>{t("Продано за 24 часа","Sold within 24h")} · {data.timed?data.within_day+"/"+data.timed:"—"} · {t("Без срока","Unknown time")} {data.count-data.timed}</p>
        <p>{t("Медиана","Median")} · {data.median==null?"—":fmt(data.median/3600)+t(" ч"," h")}</p>
        <p>{t("Среднее время продажи","Mean time to sale")} · {data.average == null ? "—" : fmt(Math.round(data.average/36)/100) + t(" ч"," h")} ({data.timed})</p>
        <h4 className="font-semibold text-[#edc580]">{t("Итог по базам","Net by base")}</h4>
        {data.top.map(([name,v]) => <p key={name} className="flex justify-between gap-2"><span>{name}</span><span className="font-mono">{fmt(v)} ex</span></p>)}
        {!data.top.length && <p>{t("За период нет операций с известной ценой.","No priced activity in this period.")}</p>}
      </div>
      <div className={box}>
        <h4 className="font-semibold text-[#edc580]">{t("Точность оценок","Appraisal accuracy")}</h4>
        {data.validation&&<>
          <p>{t("Медианная ошибка цены","Median price error")} · {data.validation.median_error==null?"—":fmt(data.validation.median_error)+"%"}</p>
          <p>{t("Наблюдались без продажи ≥ 24 ч","Observed unsold ≥ 24h")} · {data.validation.counts.active??0}</p>
          {Object.entries(data.validation.bands).map(([k,v])=><p key={k}>
            {t("Купили за сутки","Sold in 24h")} · {ru?({high:"высокий шанс",medium:"средний шанс",low:"низкий шанс"} as Record<string,string>)[k]:k} · {v.sold}/{v.n} ({Math.round(100*v.sold/v.n)}%)
          </p>)}
          <p className="text-[#cbb5a1]">{t("Для спроса учитываем известные исходы при отклонении цены менее 10%. Для ошибки цены — только сделки.","Demand uses known outcomes within 10% of the quote. Price errors use sales only.")}</p>
        </>}
        <p>{t("Средняя ошибка цены","Mean price error")} · {a.error == null ? "—" : fmt(a.error)+"%"} ({a.price_n})</p>
        <p>{t("Верные прогнозы спроса за 24 часа","Correct 24h demand forecasts")} · {a.demand_n ? a.correct + "/" + a.demand_n : "—"}</p>
        <p className="text-[11px] text-[#c1a58d]">{t("Только сопоставленные результаты. Прочерк означает, что данных пока нет.","Matched outcomes only. A dash means no data yet.")}</p>
        {data.synced && <p>{t("История на","Last sync")} {stamp(data.synced,ru)}</p>}
      </div>
    </>}
  </div>;
}
