"use client";
import {useState} from "react";
import type {CraftSimulation} from "@/lib/api";
import {branch,type Step} from "@/lib/routeTree";
import {material} from "./CraftCalculator";
import {Risk, Branches} from "./CraftReview";

export default function RouteTree({sim,ru}:{sim:CraftSimulation;ru:boolean}){
  const [path,setPath]=useState<Step[]>([]), [base,setBase]=useState(""), [sale,setSale]=useState("");
  const [miss,setMiss]=useState<string[]>([]);
  const t=(a:string,b:string)=>ru?a:b;
  const fmt=(n:number)=>Number.isFinite(n)?Number(n.toPrecision(3)).toLocaleString(ru?"ru":"en",{maximumFractionDigits:8}):"—";
  const price=(v:string)=>v.trim()&&Number(v.replace(",","."))>=0?Number(v.replace(",",".")):NaN;
  const {tree,pool}=sim;
  if(!tree)return null;
  const plan="steps" in tree?tree:null;
  const live=pool?branch(pool,sim.limited,path):null;
  const ev=live?live.chance*price(sale)+live.rows.reduce((n,r,i)=>n+r.fail*(price(miss[i]||"")||0),0)-live.cost-(base?price(base):sim.base??NaN):NaN;
  const field="w-full min-w-0 rounded border border-[#624124] bg-[#110c08] px-1.5 py-1 text-[#ffdf9a]";
  return <section className="space-y-1 rounded-md border border-[#624124] bg-[#170e0b] p-2 text-xs leading-relaxed text-[#dec7ae]">
    <strong className="text-[#ffdb95]">{t("Маршруты до 4 шагов","Routes up to 4 steps")}</strong>
    {plan?<details open={plan.ev>0}>
      <summary className="cursor-pointer">{t("В среднем за попытку","Expected net")} · <b className={plan.ev>0?"text-emerald-300":"text-amber-200"}>{fmt(plan.ev)} ex</b> · {plan.estimated?t("оценочные веса","estimated weights"):t("по объявлениям","asking prices")}</summary>
      <p>{t("Цена базы","Base")} {fmt(plan.base)} · {t("средние затраты","mean costs")} {fmt(plan.cost)} · {t("выручка","revenue")} {fmt(plan.revenue)} ex</p>
      <p>{t("Оценено исходов по вероятности","Priced probability")} {fmt(plan.coverage*100)}%. {t("Остальные дают 0 выручки в модели.","Unpriced outcomes count as zero revenue.")}</p>
      <Risk data={plan.risk} ru={ru}/>
      <p className="text-[#ffda98]">{plan.ev>0?t("После первого шага остановитесь и пересчитайте через Alt+Q.","Stop after one step and recheck via Alt+Q."):t("При нулевой цене остальных исходов есть убыток.","Loss if other outcomes are worthless.")}</p>
      {plan.branches?.length ? <>
        <b>{plan.ev>0?t("Первый шаг","First step"):t("Для сравнения","For comparison")} · 1 × {material(plan.steps[0].unit,ru)} · {fmt(plan.steps[0].cost)} ex</b>
        <Branches rows={plan.branches} sim={sim} ru={ru}/>
        {!!plan.omitted && <p>+ {plan.omitted} {t("в расчёте","included")}</p>}
        <p>{t("При другом результате не продолжайте вслепую. Нажмите Alt+Q на изменённой вещи.","For other outcomes stop and press Alt+Q on the changed item.")}</p>
      </> : plan.steps.map((r,i)=><div key={i} className="border-t border-[#513721] py-1">
        <b>{i+1}. {material(r.unit,ru)} · {fmt(r.cost)} ex</b>
        <p>{sim.goals[r.goal].label} · {fmt(100*r.chance)}%</p>
        {r.ask!=null?<p>{t("Выставить примерно за","List near")} {fmt(r.ask)} ex · {r.peers} {t("аналогов","peers")}</p>:<p>{t("При совпадении переходите дальше.","Continue on a hit.")}</p>}
      </div>)}
      <p>{t("Поиск ограничен четырьмя добавлениями свойств. Состояний","Search limited to four additions. States")} · {plan.states??"—"}</p>
    </details>:<p>{!pool?t("Не хватает весов. Расчёт цепочки отключён.","Incomplete weights. Chain unavailable."):!sim.base?t("Укажите цену исходной вещи в симуляторе.","Set the starting price in the simulator."):t("Нет маршрута с проверенными ценами. Можно задать цены вручную.","No priced route. Enter your own prices.")}</p>}
    {pool&&live&&<details><summary className="cursor-pointer text-[#edc580]">{t("Собрать свою цепочку","Plan a custom chain")} · {live.rows.length}/4</summary>
      <p>{t("Выберите сферу и нужный тир. После промаха останавливаемся. Пустая цена промаха считается нулевой.","Choose an orb and tier. Stop on a miss. Blank miss prices count as zero.")}</p>
      {live.rows.map((r,i)=><div className="my-1 border-t border-[#513721] py-1" key={i}>
        <button type="button" className="float-right text-[#ffda98]" onClick={()=>{setPath(path.slice(0,i));setMiss(miss.slice(0,i));setSale("");}}>{t("Убрать с шага","Undo from here")}</button>
        <b>{i+1}. {material(r.unit,ru)} · {fmt(r.price)} ex</b>
        <p>{sim.goals[r.goal].label} · {fmt(100*r.prob)}%</p>
        <label>{t("Продажа при промахе","Sale on miss")} · ex<input className={field} inputMode="decimal" value={miss[i]||""} placeholder="0" onChange={e=>{const a=miss.slice();a[i]=e.target.value;setMiss(a);}}/></label>
      </div>)}
      {live.options.map(o=><label key={o.unit} className="mt-1 block">+ {material(o.unit,ru)} · {fmt(pool.costs[o.unit])} ex
        <select className={field} value="" onChange={e=>{if(e.target.value!==""){setPath([...path,{unit:o.unit,goal:Number(e.target.value)}]);setSale("");}}}>
          <option value="">{t("Выберите цель","Select target")}</option>
          {o.goals.map(i=><option key={i} value={i}>T{sim.goals[i].tier} · {sim.goals[i].label}</option>)}
        </select></label>)}
      {!!path.length&&<>
        <div className="my-2 grid grid-cols-2 gap-1">
          <label>{t("Без крафта","As is")} · ex<input className={field} inputMode="decimal" value={base} placeholder={fmt(sim.base??NaN)} onChange={e=>setBase(e.target.value)}/></label>
          <label>{t("При успехе","Success")} · ex<input className={field} inputMode="decimal" value={sale} onChange={e=>setSale(e.target.value)}/></label>
        </div>
        <p>{t("Шанс всей цепочки","Full path probability")} ≈ {fmt(100*live.chance)}% · {t("материалы в среднем","mean cost")} {fmt(live.cost)} ex · {t("максимум","max")} {fmt(live.maximum)} ex</p>
        <b className={ev>0?"text-emerald-300":"text-amber-200"}>{t("Средняя прибыль","Expected net")} {fmt(ev)} ex</b>
        {sim.estimated&&<p>{t("Веса оценочные.","Estimated weights.")}</p>}
      </>}
    </details>}
  </section>;
}
