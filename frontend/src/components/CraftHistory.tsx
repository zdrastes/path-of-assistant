"use client";
import {useEffect,useRef,useState} from "react";
import {API_BASE,type CraftResult} from "@/lib/api";
import {chooseRoute} from "@/lib/craftAlternatives";
import {allowance,type Wallet} from "@/lib/wallet";

type Source=NonNullable<CraftResult["source"]>;
type Option={material:string;ex:number|null};
type Chain={review?:"receipt"|"interval";id:string;version:number;base:string;at:number;source:Source;start:Source;options:Option[];
  purchase:number|null;estimate:number|null;current:number|null;cost:number|null;profit:number|null;gain:number|null;
  steps:{id:string;before_ex:number|null;after_ex:number|null;before:Source;after:Source;auto:boolean;at:number;material:string;ex:number}[];
  allocations:{id:string;amount:number;currency:string;ex:number|null}[];
  sale:{amount:number;currency:string;id:string;at:number;ex:number|null}|null;
  pending:{reason:string;source:Source;materials:string[]}|null};
type Book={outcomes?:{total:number;usable:number;excluded:Record<string,number>;gains:number;losses:number;net:number|null};league:string;scope:string;chains:Chain[];receipts:{id:string;at:number;name:string;base:string;amount:number;currency:string}[]};
const endpoint=API_BASE+"/api/chains";
const field="max-w-full rounded border border-[#674326] bg-[#170e0a] px-2 py-1 text-xs text-[#ffdb95] disabled:opacity-50";
const money=(n:number|null|undefined)=>n==null?"—":n.toLocaleString("ru",{maximumFractionDigits:4})+" ex";
const date=(v:number)=>new Date(v*1000).toLocaleString();
const pin=(b:Book)=>"poa-chain-"+b.scope;
const same=(c:Chain,s:Source)=>!c.sale&&c.base===s.base&&c.source.level===s.level;

function describe(r:CraftResult,w?:Wallet,id?:string){
  const budget=w?.league===r.league&&w?allowance(w,id):null;
  const route=chooseRoute(r.alternatives,budget?.left??null,budget?.free??null);
  const choices=new Map<string,number|null>();
  for(const a of r.routes)choices.set(a.unit,a.cost??null);
  for(const m of r.simulator?.methods??[]){
    if(m.units.length===1)choices.set(m.units[0],m.cost??null);
  }
  if(route?.unit&&route.firstCost!=null)choices.set(route.unit,route.firstCost);
  return {source:r.source,estimate:r.simulator?.base??r.alternatives?.base??null,recommended:route?.unit??null,
    options:[...choices].map(([material,ex])=>({material,ex}))};
}

export function useChains(result?:CraftResult,wallet?:Wallet,ready=true){
  const [book,set]=useState<Book>(),[error,fail]=useState(false),[busy,wait]=useState(false);
  const [selected,select]=useState("");
  const handled=useRef<CraftResult|null>(null);
  const generation=useRef(0);
  const retry=useRef({key:"",id:""});
  const league=result?.league;
  useEffect(()=>{
    const ctl=new AbortController();
    async function read(){
      const seq=++generation.current;
      try{
        const res=await fetch(endpoint,{cache:"no-store",signal:ctl.signal});
        if(!res.ok)throw Error();
        const b:Book=await res.json();
        if(seq!==generation.current||ctl.signal.aborted)return;
        set(b);select(localStorage.getItem(pin(b))??"");fail(false);
      }catch{if(!ctl.signal.aborted)fail(true);}
    }
    void read();
    window.addEventListener("chain-update",read);
    const timer=league?undefined:setInterval(read,30000);
    return ()=>{clearInterval(timer);ctl.abort();window.removeEventListener("chain-update",read);};
  },[league]);
  const source=result?.source;
  const current=book?.chains.find(c=>c.id===selected&&source&&same(c,source)&&book.league===league);
  function bind(id:string){
    handled.current=null;
    if(book)localStorage.setItem(pin(book),id);
    select(id);
  }
  async function send(action:string,c?:Chain,extra:Record<string,unknown>={}){
    if(!book||busy)return;
    const payload={action,chain:c?.id,version:c?.version,...extra};
    const key=book.scope+JSON.stringify(payload);
    if(retry.current.key!==key)retry.current={key,id:crypto.randomUUID()};
    const id=retry.current.id;
    wait(true);fail(false);
    ++generation.current;
    try{
      const res=await fetch(endpoint+"?scope="+encodeURIComponent(book.scope),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...payload,id})});
      if(!res.ok)throw Error();
      const b:Book=await res.json();
      set(b);retry.current.key="";
      if(action==="start")bind(id);
      if(action==="dismiss")bind("");
      window.dispatchEvent(new Event("wallet-update"));
      window.dispatchEvent(new Event("chain-update"));
    }catch{fail(true);}
    finally{wait(false);}
  }
  useEffect(()=>{
    if(!ready||!current||!result||result.preview||busy||error||current.pending||handled.current===result||!wallet||wallet.scope!==book?.scope)return;
    handled.current=result;
    void send("observe",current,describe(result,wallet,current.id));
  });
  return {book,error,busy,current,bind,send,result,wallet};
}

type Control=ReturnType<typeof useChains>;
function Details({c,control,ru}:{c:Chain;control:Control;ru:boolean}){
  const t=(r:string,e:string)=>ru?r:e;
  const sales=control.book?.receipts.filter(s=>s.at>=c.at&&s.base?.toLowerCase()===c.base.toLowerCase())??[];
  const p=c.pending;
  const [material,pick]=useState("manual");
  const [cost,enter]=useState("");
  const [covered,mark]=useState(false);
  const [receipt,choose]=useState("");
  return <div className="space-y-1 border-t border-[#513721] pt-1">
    <p>{t("Покупка","Purchase")} {money(c.purchase)} · {t("Оценка до","Initial estimate")} {money(c.estimate)} · {t("Затраты","Costs")} {money(c.cost)}</p>
    {p&&<div className="space-y-1 text-amber-200">
      <b>{t("Проверьте шаг","Check step")} · {({identity:t("Та же вещь?","Same item?"),multiple:t("Несколько изменений","Multiple changes"),price:t("Уточните стоимость","Confirm cost"),ambiguous:t("Несколько вариантов","Several choices")} as Record<string,string>)[p.reason]}</b>
      <p>{c.source.rarity} → {p.source.rarity} · {t("Гнёзда","Sockets")} {c.source.sockets??"?"} → {p.source.sockets??"?"}</p>
      {p.source.mods.filter(m=>!c.source.mods.includes(m)).map((m,i)=><p key={i} className="text-emerald-300">+ {m}</p>)}
      {c.source.mods.filter(m=>!p.source.mods.includes(m)).map((m,i)=><p key={i} className="text-rose-300">− {m}</p>)}
      <select className={field} value={material} onChange={e=>{pick(e.target.value);enter(String(c.options.find(o=>o.material===e.target.value)?.ex??""));}}>
        <option value="manual">{t("Суммарный расход","Combined cost")}</option>
        {p.materials.map(m=><option key={m} value={m}>{m}</option>)}
      </select>
      <input className={field+" w-24"} placeholder="ex" inputMode="decimal" value={cost} onChange={e=>enter(e.target.value)}/>
      <label className="block"><input type="checkbox" checked={covered} onChange={e=>mark(e.target.checked)}/> {t("Уже учтено последним снимком баланса","Already in last balance")}</label>
      <button className={field} disabled={control.busy||!(Number(cost.replace(",","."))>0)} onClick={()=>control.send("confirm",c,{material,covered,ex:Number(cost.replace(",","."))})}>{t("Учесть расход","Record cost")}</button>
      <button className={field} disabled={control.busy} onClick={()=>control.send("dismiss",c)}>{t("Отвязать без списания","Detach without charge")}</button>
    </div>}
    <details><summary className="cursor-pointer">{t("Шаги","Steps")} · {c.steps.length} · {date(c.at)}</summary>
      <p>{c.start.name} · {c.start.rarity} · {c.start.mods.join(" · ")}</p>
      {c.steps.map(s=><p key={s.id} className="border-t border-[#513721]">{date(s.at)} · {s.material} · {money(s.ex)} {s.auto?"Auto":""}<br/>{s.after.name} · {s.after.rarity} · {s.after.mods.join(" · ")} · {s.after.runes?.join(" · ")} · {money(s.before_ex)} → {money(s.after_ex)}</p>)}
      {c.allocations.map(a=><p key={a.id}>{t("Сверка","Reconciled")} · {a.amount} {a.currency} · {money(a.ex)}</p>)}
    </details>
    {c.review?<p className="text-amber-200">{t("Проверьте сделку и даты расходов","Review receipt and expense dates")}</p>:c.sale?<p className="text-[#ffdb95]">{t("Продано","Sold")} {c.sale.amount} {c.sale.currency} ({money(c.sale.ex)}) · {t("Прибыль","Profit")} {money(c.profit)} · {t("Выгода крафта","Craft gain")} {money(c.gain)}</p>:
      !p&&sales.length>0&&<div><select className={field} value={receipt} onChange={e=>choose(e.target.value)}>
        <option value="">{t("Выберите свою продажу","Choose sale")}</option>
        {sales.map(s=><option key={s.id} value={s.id}>{date(s.at)} · {s.name} {s.amount} {s.currency}</option>)}
      </select><button disabled={control.busy||!receipt} className={field} onClick={()=>control.send("sale",c,{receipt})}>{t("Связать продажу","Link sale")}</button></div>}
  </div>;
}

export function TrackItem({control,ru}:{control:Control;ru:boolean}){
  const {result:r,book,current:c}=control;
  const [covered,mark]=useState(true);
  const [purchase,enter]=useState("");
  const t=(a:string,b:string)=>ru?a:b;
  if(!r?.source?.base||r.preview)return null;
  if(!book||book.league!==r.league)return <p className="text-xs">{t("Для истории нужна активная лига","History needs the active league")}</p>;
  const options=book.chains.filter(x=>same(x,r.source!));
  return <section className="space-y-1 rounded border border-[#684620] bg-[#170e0b] p-2 text-xs">
    <strong>{t("История вещи","Item history")} · {c?"#"+c.id.slice(0,6):t("не выбрана","not selected")}</strong>
    {control.error&&<p role="alert"><button className={field} onClick={()=>window.dispatchEvent(new Event("chain-update"))}>{t("Обновить","Refresh")}</button> {t("Не удалось обновить историю. Проверьте привязку и цену.","Check item link and cost.")}</p>}
    {c&&<Details key={c.id+c.version} c={c} control={control} ru={ru}/>}
    <details open={!c||undefined}><summary className="cursor-pointer text-[#edc580]">{t("Выбрать или начать историю","Choose or start tracking")}</summary>
      {options.map(x=><button key={x.id} className={field} disabled={control.busy||x===c} onClick={()=>control.bind(x.id)}>#{x.id.slice(0,6)} · {date(x.at)} · {x.source.name??x.base}</button>)}
      {c&&<button className={field} onClick={()=>control.bind("")}>{t("Отвязать","Detach")}</button>}
      <p>{t("Цена покупки в ex. Для находки укажите 0, неизвестную оставьте пустой.","Purchase in ex. Use 0 for a drop, leave blank if unknown.")}</p>
      <input className={field+" w-24"} type="number" min={0} step="any" placeholder="ex" value={purchase} onChange={e=>enter(e.target.value)}/>
      {Number(purchase)>0&&<label className="block"><input type="checkbox" checked={covered} onChange={e=>mark(e.target.checked)}/> {t("Покупка уже учтена в балансе","Purchase already reflected in balance")}</label>}
      <button className={field} disabled={control.busy||Number(purchase)<0} onClick={()=>control.send("start",undefined,{...describe(r,control.wallet,r.source?.budget_key),covered,purchase:purchase===""?null:Number(purchase)})}>{t("Начать отслеживание","Start tracking")}</button>
    </details>
  </section>;
}

export default function CraftHistory({ru}:{ru:boolean}){
  const control=useChains();
  const stats=control.book?.outcomes;
  const labels:Record<string,string>={pending:"Шаг ждёт проверки",open:"Нет продажи",receipt:"Сделка не подтверждена",no_step:"Нет расходов на крафт",purchase:"Неизвестна цена покупки",interval:"Спорный срок расхода",unknown:"Нет курса или полных затрат"};
  const t=(a:string,b:string)=>ru?a:b;
  return <details className="space-y-2 rounded border border-[#654222] p-2 text-xs">
    <summary className="cursor-pointer text-[#ffdb95]">{t("История крафта","Craft history")} · {control.book?.chains.length??"—"}</summary>
    {stats&&<div className="space-y-1">
      <p>{t("Подтверждённые цепочки","Confirmed chains")} · {stats.usable}/{stats.total}</p>
      {stats.net!=null?<p>{t("Прибыль","Gains")} {money(stats.gains)} · {t("Убыток","Losses")} {money(stats.losses)} · {t("Итого","Net")} {money(stats.net)}</p>:<p>{t("Пока нет подтверждённого итога","No confirmed result yet")}</p>}
      {Object.entries(stats.excluded).map(([k,n])=><p key={k}>{ru?labels[k]??k:k} · {n}</p>)}
    </div>}
    {control.error&&<p>{t("Ошибка сверки","Reconciliation failed")}</p>}
    {!control.book?.chains.length&&<p>{t("Откройте вещь по Alt+Q и начните отслеживание.","Use Alt+Q and start tracking.")}</p>}
    {control.book?.chains.map(c=><details key={c.id}><summary className="cursor-pointer">{c.base} · #{c.id.slice(0,6)} · {c.review?t("Проверить","Review"):c.sale?t("Продано","Sold"):c.pending?t("Проверить","Review"):t("В работе","Open")} · {money(c.profit)}</summary>
      <Details c={c} key={c.version} control={control} ru={ru}/></details>)}
  </details>;
}
