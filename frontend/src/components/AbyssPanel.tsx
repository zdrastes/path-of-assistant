"use client";

import {useState} from "react";
import type {AbyssInfo} from "@/lib/api";
import {outcome, reveal} from "@/lib/abyss";

const read=(s:string)=>s.trim()?Number(s.replace(",",".")):NaN;
const currency:Record<string,string>={"omen-of-light":"Знамение света",annul:"Сфера отмены","omen-of-abyssal-echoes":"Знамение эха Бездны"};
export default function AbyssPanel({data,ru}:{data:AbyssInfo;ru:boolean}) {
  const t=(a:string,b:string)=>ru?a:b;
  const [base,setBase]=useState(""), [hit,setHit]=useState(""), [miss,setMiss]=useState("");
  const [target,setTarget]=useState(0), [chance,setChance]=useState(""), [count,setCount]=useState(3);
  const [risk,setRisk]=useState("abyss");
  const [prices,setPrices]=useState<Record<string,string>>({});
  const goal=data.goals[target];
  const fmt=(n:number)=>n.toLocaleString(ru?"ru":"en",{maximumFractionDigits:3});
  const input="block w-full min-w-0 rounded border border-[#624124] bg-[#110c08] px-1.5 py-1 text-[#ffdf9a]";
  const reset=data.reset.length>0;
  const costOf=(u:{id:string;price?:number})=>{
    const value=prices[u.id]?read(prices[u.id]):u.price??NaN;
    return value>=0&&Number.isFinite(value)?value:NaN;
  };
  const routes=data.routes.flatMap(r=>{
    if(goal && goal.level<r.floor)return [];
    const p=chance?read(chance)/100:goal?reveal(goal.weight,r.weights,count,false):undefined;
    const prob=p!=null && p>=0 && p<=1?(r.echo?1-(1-p)**2:p):undefined;
    const cost=r.units.reduce((n,u)=>n+costOf(u),0);
    const calc=outcome(base?read(base):data.base??NaN,read(hit),read(miss),cost,prob??NaN);
    return [{...r,cost,prob,calc}];
  }).sort((a,b)=>(b.calc?.ev??-Infinity)-(a.calc?.ev??-Infinity));
  const units=Array.from(new Map(routes.flatMap(r=>r.units.map(u=>[u.id,u] as const))).values());
  const best=routes[0]?.calc;
  return <details className="rounded-md border border-[#624124] bg-[#170e0b] p-2 text-xs leading-relaxed text-[#e2d1bd]" open={reset}>
    <summary className="cursor-pointer font-semibold text-[#f3cf86]">{t("Риск потери модов и осквернение Бездны","Removal risk and Desecration")} · {data.routes.length}</summary>
    <select className={input+" my-2"} value={risk} onChange={e=>setRisk(e.target.value)}>
      <option value="abyss">{t("Осквернение Бездны","Desecration")}</option>
      <option value="all">{t("Случайное удаление","Random removal")}</option>
      <option value="Prefix">{t("Удаление префикса","Remove prefix")}</option>
      <option value="Suffix">{t("Удаление суффикса","Remove suffix")}</option>
    </select>
    {data.reset.map(s=><div key={s} className="text-rose-300">− {s}</div>)}
    {data.mods.map((m,i)=>{
      const danger=data.uncertain || (risk==="abyss"?data.full:risk==="all"||risk===m.side);
      return <div key={i} className={danger?"text-rose-300":"text-emerald-300"}>{danger?"⚠ ":"✓ "}
        {m.side==="Prefix"?t("Преф.","Prefix"):m.side==="Suffix"?t("Суф.","Suffix"):"?"} {m.tier?"T"+m.tier:""} · {m.label}</div>;
    })}
    {data.uncertain?<p>{t("Состав модов не подтверждён. Не тратьте валюту по этой копии.","Unverified affixes. Do not spend currency based on this copy.")}</p>:risk!=="abyss"?
      <p>{t("Красным отмечены все возможные потери. Для выбора стороны нужно соответствующее знамение.","Red marks possible losses. A side-specific omen is required to restrict removal.")}</p>:<>
      <p className="my-1 text-[#f1c97e]">{reset?t("Сначала активируйте Omen of Light и примените Сферу отмены. Проверьте освободившееся место.","Use Omen of Light with an Orb of Annulment first. Verify the freed slot."):
        data.full?t("Все места заняты. Кость удалит случайное свойство. Учитывайте потерю в обеих ценах.","Full item. A random mod is lost. Price both outcomes accordingly."):t("Есть свободное место. Проверьте его в игре перед использованием кости.","Verify the open slot before using the bone.")}</p>
      <p>{t("Примените одну кость из выбранного маршрута. У Колодца душ выберите мод. Эхо даёт один повтор выбора.","Use one bone, then choose a modifier at the Well of Souls. Echoes allows one reroll.")}</p>
      {goal && <select className={input+" my-2"} value={target} onChange={e=>{setTarget(+e.target.value);setChance("");setHit("");}}>
        {data.goals.map((g,i)=><option key={i} value={i}>{g.label} · {g.level}</option>)}</select>}
      {goal && <p>{goal.label} · {goal.side==="prefix"?t("Префикс","Prefix"):t("Суффикс","Suffix")}</p>}
      <div className="my-2 grid grid-cols-3 gap-1">
        <label>{t("Сейчас","As is")} · ex<input className={input} inputMode="decimal" value={base} placeholder={data.base==null?"—":fmt(data.base)} onChange={e=>setBase(e.target.value)}/></label>
        <label>{t("Успех","Hit")} · ex<input className={input} inputMode="decimal" value={hit} onChange={e=>setHit(e.target.value)}/></label>
        <label>{t("Промах","Miss")} · ex<input className={input} inputMode="decimal" value={miss} onChange={e=>setMiss(e.target.value)}/></label>
      </div>
      <div className="grid grid-cols-2 gap-1">
        <label>{t("Шанс без эха, %","Chance without echo, %")}<input className={input} value={chance} inputMode="decimal" placeholder={t("По весам","From weights")} onChange={e=>setChance(e.target.value)}/></label>
        <label>{t("Вариантов в выборе","Choices")}<select className={input} disabled={!!chance} value={count} onChange={e=>setCount(+e.target.value)}>{[1,2,3].map(n=><option key={n}>{n}</option>)}</select></label>
      </div>
      <details className="my-2"><summary className="cursor-pointer text-[#edc580]">{t("Цены материалов · ex","Material costs · ex")}</summary>
        {units.map(u=><label key={u.id} className="grid grid-cols-[1fr_80px] items-center gap-1 py-0.5">{ru&&currency[u.id]||u.id}<input className={input} inputMode="decimal" placeholder={u.price==null?"—":fmt(u.price)} value={prices[u.id]||""} onChange={e=>setPrices({...prices,[u.id]:e.target.value})}/></label>)}</details>
      <p className="text-[#ccae8c]">{t("Модель с независимыми вариантами и оценочными весами. При неполных весах введите шанс вручную. Укажите цену продажи после успеха и промаха, включая возможную потерю мода.","Independent choices and estimated weights. Enter a manual chance for incomplete pools. Price hit and miss including any removal.")}</p>
      {best && <p className="font-semibold text-[#ffe0a6]">{best.ev>0?t("Лучший из рассчитанных","Best calculated")+" · "+routes[0].name+(routes[0].echo?" + Echoes":""):t("Среди рассчитанных нет прибыли","No positive result among calculated routes")}</p>}
      {routes.map(r=><div key={r.name+String(r.echo)} className="mt-1 border-t border-[#573926] pt-1">
        <b>{r.name}{r.echo?" + Echoes":""}</b> · {Number.isFinite(r.cost)?fmt(r.cost)+" ex":t("Нет курса","No quote")} · {r.prob==null?t("Укажите шанс","Set chance"):"≈ "+fmt(r.prob*100)+"%"}
        {r.calc && <div className={r.calc.ev>0?"text-emerald-300":"text-rose-300"}>{t("В среднем","Mean")} {fmt(r.calc.ev)} ex · {t("успех","hit")} {fmt(r.calc.net)} · {t("промах","miss")} {fmt(r.calc.loss)}</div>}
      </div>)}
    </>}
  </details>;
}
