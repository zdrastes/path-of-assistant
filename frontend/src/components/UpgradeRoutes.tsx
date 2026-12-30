"use client";
import {useEffect,useRef,useState} from "react";
import {API_BASE} from "@/lib/api";

type Input={text:string;source:string;cost:string;resale:string;right:boolean};
type Mode="balance"|"damage"|"defence"|"guide";
type Route={mode:Mode;order?:number[];first:number|null;scores:Record<Mode,number|null>;gain:number;
  steps?:{index:number;requires:number[];total:number;skill:string|null;dps:number|null;lost?:string;changed:boolean}[];
  weaknesses?:Record<string,number>;affordable:boolean;cost:number;resale:number;lost?:string;skill?:string;dps:number|null;losses:Record<string,number>;per_ex:number|null};
type Result={recommended?:Mode;routes:Route[];items:{base:string;name:string;slot?:string;filterable:boolean;blocked?:{reason:string;short:Record<string,number>}}[];
  checked:number;before:{skill?:string;dps:number|null}};
const blank=():Input=>({text:"",source:"found",cost:"0",resale:"0",right:false});
const field="max-w-full rounded border border-[#624124] bg-[#0c0808] p-1";
const button=field+" cursor-pointer text-[#edc580] hover:border-[#edc580] disabled:opacity-50";
const fmt=(n:number|null)=>n==null?"—":Number(n.toFixed(2)).toString();
const num=(s:string)=>Number(s.replace(",","."));
export type SavedRoute={mode:Mode;token?:string;pay?:number;steps:{matches_base?:boolean;priority?:boolean;paid?:boolean;requires?:number[];slot:string;base:string;source:string;cost:number;done:boolean}[]};
export default function UpgradeRoutes({revision,ru,league,initial}:{revision:string;ru:boolean;league:string;initial?:SavedRoute|null}){
  const [saved,remember]=useState(initial);
  const t=(r:string,en:string)=>ru?r:en;
  const [cap,budget]=useState("100");
  const [items,set]=useState([blank(),blank()]);
  const [result,show]=useState<Result>();
  const [busy,wait]=useState(false);
  const [notice,notify]=useState("");
  const ref=useRef<AbortController|null>(null);
  useEffect(()=>()=>ref.current?.abort(),[]);
  const modes={balance:t("Баланс","Balance"),damage:t("Урон","Damage"),defence:t("Выживаемость","Survival"),guide:t("По гайду","Guide")};
  const source:Record<string,string>={found:t("Находка","Found"),buy:t("Купить","Buy"),craft:t("Скрафтить","Craft")};
  const stats:Record<string,string>={BlockChance:"Блок",Life:"Жизнь",EnergyShield:"Энерг. щит",FireResist:"Огонь",LightningResist:"Молния",ColdResist:"Холод",ChaosResist:"Хаос"};
  function edit(i:number,values:Partial<Input>){
    set(items.map((item,k)=>k===i?{...item,...values}:item));show(undefined);notify("");
  }
  const input=items.filter(i=>i.text.trim());
  const valid=(s:string)=>s.trim()!==""&&Number.isFinite(num(s))&&num(s)>=0&&num(s)<=1e9;
  useEffect(()=>{remember(initial)},[initial]);
  const [prices,setPrices]=useState<Record<number,string>>({});
  useEffect(()=>setPrices({}),[saved?.token]);
  async function save(route:SavedRoute){
    wait(true);notify("");
    ref.current=new AbortController();
    try{
      const response=await fetch(API_BASE+"/api/upgrade-routes/save",{method:"POST",
        headers:{"Content-Type":"application/json"},signal:ref.current.signal,
        body:JSON.stringify({...route,token:saved?.token,revision,league})});
      if(!response.ok)throw Error();
      remember(await response.json());
      window.dispatchEvent(new Event("wallet-update"));
      window.dispatchEvent(new Event("route-update"));
      if(typeof BroadcastChannel!=="undefined"){
        const bus=new BroadcastChannel("poa-route");
        bus.postMessage("refresh");bus.close();
      }
      notify(t("Маршрут обновлён","Route updated"));
    }catch{notify(t("Не удалось сохранить. Обновите сводку.","Could not save. Refresh the summary."));}
    finally{wait(false);}
  }
  async function submit(targets?:Record<string,string>){
    wait(true);notify("");
    ref.current=new AbortController();
    try{
      const payload=targets?{revision,targets}:{revision,budget:num(cap),items:input.map(i=>({...i,cost:num(i.cost),resale:num(i.resale)}))};
      const response=await fetch(API_BASE+"/api/upgrade-routes"+(targets?"/filter":""),{method:"POST",
        headers:{"Content-Type":"application/json"},signal:ref.current.signal,body:JSON.stringify(payload)});
      if(!response.ok){notify(response.status===409?t("Проверьте героя и лигу. Обновите сводку.","Refresh hero and league."):t("Проверьте текст предметов, стоимость и PoB2.","Check items, costs and PoB2."));return;}
      const data=await response.json();
      if(!targets)show(data);
      else notify(data.status==="updated"?t("Цели сохранены. После уведомления нажмите Alt+F.","Saved. Press Alt+F after the notice."):
        data.status==="manual"?t("Цели сохранены. Обновите фильтр в сундуке.","Saved. Update the filter in Stash."):
        t("Не удалось обновить фильтр. Старый файл сохранён.","Could not update filter. Previous file retained."));
    }catch{notify(t("Нет ответа сервера","Server unavailable"));}finally{wait(false);}
  }
  return <details className="clear-both space-y-2 border-t border-[#493021] pt-1">
    <summary className="cursor-pointer font-semibold text-[#edc580]">{t("Маршруты развития","Upgrade routes")}</summary>
    <p>{t("Вставьте до трёх вещей через Ctrl+C. Для крафта укажите желаемый результат и лимит на материалы. Расчёт условный, успех не гарантирован.","Paste up to three items. For crafting enter the desired result and material limit. Success is not guaranteed.")}</p>
    {saved&&<fieldset className="rounded border border-[#624124] p-2" disabled={busy}>
      <legend>{t("Сохранено","Saved")} · {modes[saved.mode]} · {league}</legend>
      {saved.steps.map((step,i)=>{
        const patch=(values:Partial<typeof step>)=>save({...saved,steps:saved.steps.map((s,k)=>k===i?{...s,...values}:s)});
        const amount=prices[i]??String(step.cost);
        return <div key={i} className="space-y-1 border-b border-[#513721] py-2">
          <p>{i+1}. {source[step.source]} · {step.base} · {fmt(step.cost)} ex</p>
          {!!step.requires?.length&&<p>{t("Сначала","First")} · {step.requires.map(k=>saved.steps[k].base).join(" → ")}</p>}
          {step.matches_base&&!step.done&&<p>{t("Такая база надета. Подтвердите, если это нужный предмет.","Base equipped. Confirm the item.")}</p>}
          <label><input type="checkbox" checked={step.done} disabled={step.paid} onChange={()=>patch({done:!step.done})}/> {step.paid?t("Оплачено","Paid"):t("Уже есть, без списания","Owned, no debit")}</label>
          {!step.done&&step.source!=="found"&&<>
            <label className="block"><input type="checkbox" checked={step.priority!==false} onChange={()=>patch({priority:step.priority===false})}/> {t("В резерве как цель","Reserve for this goal")}</label>
            <input aria-label={step.base+" ex"} className={field+" w-16"} inputMode="decimal" value={amount} onChange={e=>setPrices({...prices,[i]:e.target.value})}/>
            <button className={button} disabled={!valid(amount)||num(amount)<=0||num(amount)===step.cost} onClick={()=>patch({cost:num(amount)})}>{t("Уточнить цену","Update price")}</button>
            {step.source==="buy"&&<button className={button} disabled={num(amount)!==step.cost||!step.cost} onClick={()=>save({...saved,pay:i})}>{t("Купил, списать ","Bought, debit ")}{fmt(step.cost)} ex</button>}
          </>}
        </div>;
      })}
      <p>{t("Цели NeverSink обновляются по маршруту. Обязательные покупки входят в резерв выбранных целей. Если баланс уже обновлён, отметьте «Уже есть».","Required purchases are reserved too. If the balance already reflects the purchase, mark it owned.")}</p>
      <p>{t("Осталось потратить","Remaining cost")} · {fmt(saved.steps.reduce((n,s)=>n+(s.done?0:s.cost),0))} ex</p>
      <button className={button} onClick={()=>save({...saved,steps:[]})}>{t("Убрать маршрут","Clear route")}</button>
    </fieldset>}
    <fieldset className="space-y-2" disabled={busy}>
      <label>{t("Бюджет","Budget")} <input className={field+" w-20"} value={cap} inputMode="decimal" onChange={e=>{budget(e.target.value);show(undefined);}}/> ex</label>
      {items.map((item,i)=><div key={i} className="space-y-1 rounded border border-[#493021] p-2">
        <textarea className={field+" block w-full"} rows={2} placeholder={t("Предмет ","Item ")+(i+1)} value={item.text} maxLength={20000} onChange={e=>edit(i,{text:e.target.value})}/>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label={t("Источник","Source")+(i+1)} className={field} value={item.source} onChange={e=>edit(i,{source:e.target.value,cost:e.target.value==="found"?"0":""})}>
            {Object.entries(source).map(([v,s])=><option key={v} value={v}>{s}</option>)}
          </select>
          {item.source!=="found"&&<label>{t("Расход","Cost")} <input className={field+" w-16"} inputMode="decimal" value={item.cost} onChange={e=>edit(i,{cost:e.target.value})}/> ex</label>}
          <label>{t("Старая вещь","Old item")} <input className={field+" w-16"} value={item.resale} inputMode="decimal" onChange={e=>edit(i,{resale:e.target.value})}/> ex</label>
          <label><input type="checkbox" checked={item.right} onChange={e=>edit(i,{right:e.target.checked})}/> {t("Правое кольцо","Right ring")}</label>
        </div>
      </div>)}
      <div className="flex flex-wrap gap-2">
        {items.length<3&&<button className={button} onClick={()=>set([...items,blank()])}>+ {t("Предмет","Item")}</button>}
        <button className={button} disabled={!input.length||!valid(cap)||input.some(i=>i.text.trim().length<10||!valid(i.cost)||!valid(i.resale)||(i.source!=="found"&&!num(i.cost)))} onClick={()=>submit()}>{busy?"PoB2…":t("Рассчитать маршруты","Compare routes")}</button>
        <button className={button} onClick={()=>submit({})}>{t("Убрать цели фильтра","Clear filter targets")}</button>
      </div>
    </fieldset>
    {result&&<div className="space-y-2">
      <p>{t("Проверено путей","Paths checked")} · {result.checked} · {result.before.skill} {fmt(result.before.dps)} DPS</p>
      {!result.recommended&&<p>{t("Нет подтверждённого улучшения баланса в бюджете.","No confirmed balanced gain within budget.")}</p>}
      {result.items.map((item,i)=>item.blocked?<p key={i} className="text-amber-200">{item.base} · {item.blocked.reason==="skill"?t("Нужно совместимое умение, DPS несопоставим","Incompatible skill, DPS unavailable"):t("Отдельно не подходит","Cannot equip alone")} {Object.entries(item.blocked.short).map(([k,v])=>(ru?stats[k]||k:k)+" +"+fmt(v)).join(" · ")}</p>:!item.slot&&<p key={i}>{item.base} · {t("Путь исключён. Проверьте слот, уровень, атрибуты, резервы и поддержку свойств в PoB2","Check slot, requirements, reservation and PoB2 modifier support")}</p>)}
      {result.routes.map(r=>{
        const targets=Object.fromEntries((r.order||[]).flatMap(i=>{const x=result.items[i];return x.filterable&&x.slot?[[x.slot,x.base]]:[];}));
        return <details key={r.mode} open={result.recommended===r.mode} className="rounded border border-[#604324] p-2">
          <summary className="cursor-pointer text-[#edc580]">{result.recommended===r.mode?"★ ":""}{modes[r.mode]} · {r.order?fmt(r.gain)+(r.mode==="guide"?t(" п.п."," pp"):"%")+" · "+fmt(r.cost)+" ex":"—"}</summary>
          {r.order?<><p>{!r.affordable?t("Не хватает ","Short by ")+fmt(r.cost-num(cap))+" ex":r.gain<=0?t("Нет прироста","No gain"):t("В бюджете","Within budget")}</p>
            {r.order.map((i,n)=><p key={i}>{n+1}. {source[input[i].source]} · {result.items[i].base} · {input[i].cost} ex</p>)}
            {r.steps?.map(s=><p key={s.index} className="text-[#e7ca94]">{s.requires.length?t("Сначала ","Requires ")+s.requires.map(i=>result.items[i].base).join(" + ")+" → ":""}{result.items[s.index].base} · {t("Всего","Total")} {fmt(s.total)} ex · {s.skill} {s.changed?t("другое умение","skill changed"):fmt(s.dps)+" DPS"}{s.lost?" · "+t("Снимается ","Removed ")+s.lost:""}</p>)}
            <p className="text-emerald-300">{Object.entries(r.weaknesses??{}).map(([k,v])=>(ru?stats[k]||k:k)+" +"+fmt(v)).join(" · ")}</p>
            {r.first==null&&<p>{t("Первый шаг пока недоступен","First step unaffordable")}</p>}
            <p>{r.skill} · {fmt(r.dps)} DPS · Δ DPS {fmt(r.scores.damage)}% · Δ EHP {fmt(r.scores.defence)}%</p>
            <p>{t("Прирост на 1 ex","Gain per ex")} · {fmt(r.per_ex)} · {t("Возможная продажа старых вещей отдельно","Old gear resale excluded")} {fmt(r.resale)} ex</p>
            {r.lost&&<p>{t("Снимается","Removed")} · {r.lost}</p>}
            <p className="text-orange-300">{Object.entries(r.losses).map(([k,v])=>(ru?stats[k]||k:k)+" "+fmt(v)).join(" · ")}</p>
            {league&&<button className={button} disabled={busy} onClick={()=>save({mode:r.mode,steps:r.order!.map(i=>({
              requires:r.steps?.find(s=>s.index===i)?.requires.map(j=>r.order!.indexOf(j))??[],
              slot:result.items[i].slot!,base:result.items[i].base,source:input[i].source,cost:num(input[i].cost),done:false
            }))})}>{saved?t("Заменить маршрут","Replace route"):t("Сохранить маршрут","Save route")}</button>}
            {!saved&&!!Object.keys(targets).length&&<button className={button} disabled={busy} onClick={()=>submit(targets)}>NeverSink · {Object.values(targets).join(", ")}</button>}
          </>:<p>{t("Для сравнения мало данных","Insufficient comparable data")}</p>}
        </details>;
      })}
    </div>}
    {notice&&<p role="status">{notice}</p>}
  </details>;
}
