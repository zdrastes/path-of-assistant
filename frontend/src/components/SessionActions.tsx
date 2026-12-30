"use client";
import {useEffect,useState} from "react";
import UpgradeRoutes from "./UpgradeRoutes";
import {API_BASE} from "@/lib/api";

type Action={kind:"flip"|"upgrade"|"raise"|"lower"|"craft"|"remove";name?:string;base:string;at:number;
  amount?:number;currency?:string;profit?:number;units?:string[];goal?:string;cost?:number;target?:number;
  chance?:number;miss?:number;peers:number;wins:number;n:number;url?:string};
type Report={saved_route?:import("./UpgradeRoutes").SavedRoute|null;hero?:string;revision?:string;league:string;income:number;expenses:number;unknown:number;
  sales:number;actions:Action[];fresh:boolean;at?:number};
type Step={slot?:string;skill?:string;dps?:number;stats:Record<string,number>;short:Record<string,number>;
  supports?:string[];rejected?:string[];lost?:string};
type Pair={level:number;weapon_set:number;before:Step;orders:{ready?:boolean;steps:Step[];failed?:string}[]};
const fmt=(x:number)=>Number(x.toFixed(3));
const control="rounded border border-[#654525] bg-[#21150e] px-2 py-1 text-[#edc580] disabled:opacity-50";

function PairTrial({data,ru}:{data:Report;ru:boolean}){
  const t=(r:string,e:string)=>ru?r:e;
  const [values,set]=useState(["",""]);
  const [right,side]=useState(false);
  const [busy,wait]=useState(false);
  const [pair,show]=useState<Pair>();
  const [error,warn]=useState("");
  const names:Record<string,string>={Life:"Жизнь",EnergyShield:"Щит",BlockChance:"Блок",FireResist:"Огонь",ColdResist:"Холод",
    LightningResist:"Молния",ChaosResist:"Хаос",Str:"Сила",Dex:"Ловкость",Int:"Интеллект",Level:"Уровень",
    "Ring 1":"Левое кольцо","Ring 2":"Правое кольцо","Weapon 1":"Правая рука","Weapon 2":"Левая рука"};
  const label=(k:string)=>ru?names[k.replace(" Swap","")]||k:k;
  function step(s:Step,i:number){
    return <div key={i} className="mt-1 border-l border-[#80562e] pl-2">
      <b>{s.slot?label(s.slot):t("Сейчас","Now")} · {s.skill||"—"} · {s.dps??"—"} DPS</b>
      <p>{Object.entries(s.stats).map(([k,v])=>label(k)+" "+v+(/Resist|Block/.test(k)?"%":"")).join(" · ")}</p>
      {s.lost&&<p className="text-orange-300">{t("Снимается","Removed")} · {s.lost}</p>}
      {!!s.supports?.length&&<p>{t("Перенесены","Transferred")} · {s.supports.join(", ")}</p>}
      {!!s.rejected?.length&&<p>{t("Не подходят","Incompatible")} · {s.rejected.join(", ")}</p>}
      {!!Object.keys(s.short).length&&<p className="text-orange-300">{t("Не хватает","Missing")} · {Object.entries(s.short).map(([k,v])=>label(k)+" "+v).join(", ")}</p>}
    </div>;
  }
  async function run(){
    wait(true);warn("");show(undefined);
    try{
      const res=await fetch(API_BASE+"/api/linked-items",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({revision:data.revision,first:values[0],second:values[1],right})});
      if(!res.ok){warn(res.status===409?t("Герой изменился. Обновите сводку.","Refresh the changed hero."):
        t("Проверьте перевод, разные слоты и доступность PoB2.","Check translation, distinct slots and PoB2."));return;}
      show(await res.json());
    }catch{warn(t("Нет связи с сервером","Server unavailable"));}finally{wait(false);}
  }
  return <details className="border-t border-[#493021] pt-1"><summary className="cursor-pointer text-[#edc580]">{t("Примерить два предмета","Try two items")} · {data.hero}</summary>
    <p>{t("Вставьте по одному предмету из игры в каждое поле. Герой и гайд сохранятся без изменений.","Paste one item per field. No changes to the build or guide.")}</p>
    {values.map((v,i)=><textarea className="mt-1 block w-full rounded border border-[#543823] bg-black/40 p-1" key={i} value={v} maxLength={20000}
      placeholder={t("Предмет ","Item ")+(i+1)} disabled={busy} onChange={e=>{show(undefined);set(values.map((x,j)=>i===j?e.target.value:x));}}/>)}
    <label className="mr-3"><input type="checkbox" disabled={busy} checked={right} onChange={e=>{side(e.target.checked);show(undefined);}}/> {t("Правое кольцо","Right ring")}</label>
    <button className={control} disabled={busy||values.some(v=>v.trim().length<10)||!data.revision} onClick={run}>{busy?"PoB2…":t("Сравнить оба порядка","Compare both orders")}</button>
    {error&&<p>{error}</p>}
    {pair&&<><p>Lv {pair.level} · {t("Набор","Set")} {pair.weapon_set}</p>{step(pair.before,-1)}
      {pair.orders.map((o,i)=><div className="mt-2" key={i}><strong className="text-[#edc580]">{t("Порядок","Order")} {i+1} · {o.ready?t("Доступен","Available"):t("Нужна проверка","Check requirements")}</strong>
        {o.steps.map(step)}{o.failed&&<p>{t("Не удалось надеть","Cannot equip")} · {label(o.failed)}</p>}</div>)}</>}
  </details>;
}

export default function SessionActions({ru,revision}:{ru:boolean;revision:number}){
  const [data,update]=useState<Report>();
  const [refresh,bump]=useState(0);
  const t=(r:string,e:string)=>ru?r:e;
  useEffect(()=>{
    const ctl=new AbortController();
    fetch(API_BASE+"/api/session-actions",{signal:ctl.signal,cache:"no-store"}).then(r=>{if(!r.ok)throw Error();return r.json();})
      .then(v=>{if(!ctl.signal.aborted)update(v);}).catch(()=>{if(!ctl.signal.aborted)update(undefined);});
    const id=setInterval(()=>{if(!document.hidden)bump(x=>x+1);},60000);
    return ()=>{ctl.abort();clearInterval(id);};
  },[revision,refresh]);
  if(!data)return null;
  const labels={raise:t("Поднять цену","Raise"),lower:t("Снизить цену","Lower"),remove:t("Проверить снятие","Review delisting"),
    craft:t("Проверить крафт · Alt+Q","Check craft · Alt+Q"),flip:t("Перепродажа","Resale"),upgrade:t("Купить и улучшить","Buy and improve")};
  return <details className="min-w-0 basis-full text-xs leading-relaxed text-[#dac9b5]">
    <summary className="cursor-pointer text-[#edc580]">{t("Сессия","Session")} · {t("за 24 ч","24h")} {data.sales} {t("продаж","sales")} · {data.actions.length?labels[data.actions[0].kind]+" · "+data.actions[0].base:t("Примерка комплекта","Try a set")}</summary>
    <div className="max-h-[45vh] space-y-2 overflow-auto rounded border border-[#493021] bg-[#170e0b] p-2">
      <button className={control+" float-right"} onClick={()=>bump(x=>x+1)}>{t("Обновить","Refresh")}</button>
      <p>{data.league} · {t("Выручка","Revenue")} ≈ {fmt(data.income)} ex · {t("Записанные расходы","Recorded costs")} {fmt(data.expenses)} ex</p>
      <p>{t("Учёт неполный. Без курса","Partial records. No rate")} · {data.unknown} · {data.fresh?t("Снимок актуален","Current snapshot"):t("Переоценка на паузе","Repricing paused")}</p>
      {data.actions.map((a,i)=><div key={i} className="border-t border-[#493021] pt-1">
        <b className="text-[#edc580]">{labels[a.kind]} · {a.name||a.base} {a.amount&&" · "+a.amount+" "+a.currency}</b>
        {a.profit!=null&&<p>{t("Расчётная прибыль","Estimated profit")} ≈ +{fmt(a.profit)} ex · {a.units?.join(" → ")} {a.goal}</p>}
        {a.target!=null&&<p>{t("Продажа","Exit")} ≈ {fmt(a.target)} ex · {t("резерв","reserve")} 10% · {t("затраты сверх покупки","extra cost")} {fmt(a.cost||0)} ex
          {a.kind==="upgrade"&&" · "+fmt(100*(a.chance||0))+"% · "+t("неудача","miss")+" ≈ "+fmt(a.miss||0)+" ex"}</p>}
        <p>{t("Аналоги","Peers")} · {a.peers} · {t("Продано за сутки по базе","Base sold in 24h")} {a.n?a.wins+"/"+a.n:"—"} · {new Date(a.at*1000).toLocaleTimeString()}
        {a.url&&/^https:\/\/(www\.|ru\.)?pathofexile2?\.com\//.test(a.url)&&<a className="ml-1 underline" href={a.url} target="_blank" rel="noreferrer">Trade ↗</a>}</p>
      </div>)}
      {!data.actions.length&&<p>{t("Нет проверенных вариантов. Учитываются уже полученные объявления.","No qualified ideas in recent listings.")}</p>}
      {data.revision&&<UpgradeRoutes key={"routes"+data.revision+data.league} initial={data.saved_route} league={data.league} revision={data.revision} ru={ru}/>}
      <PairTrial key={data.revision} ru={ru} data={data}/>
    </div>
  </details>;
}
