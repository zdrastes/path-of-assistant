"use client";
import {useEffect,useState,useRef} from "react";
import CraftGaps from "./CraftGaps";
import {API_BASE} from "@/lib/api";
import {allowance,type Wallet} from "@/lib/wallet";

export function useWallet(brief:boolean,context?:string){
  const [book,set]=useState<Wallet>();
  useEffect(()=>{
    let controller:AbortController|undefined;
    set(undefined);
    async function read(){
      controller?.abort();
      const c=controller=new AbortController();
      try{
        const r=await fetch(API_BASE+"/api/wallet?brief="+brief,{cache:"no-store",signal:c.signal});
        if(!r.ok)throw Error();
        const value=await r.json();
        if(!c.signal.aborted)set(value);
      }catch{if(!c.signal.aborted)set(undefined);}
    }
    void read();
    const timer=setInterval(read,30000);
    const bus=typeof BroadcastChannel!=="undefined"?new BroadcastChannel("poa-route"):null;
    if(bus)bus.onmessage=()=>{set(undefined);void read();};
    window.addEventListener("wallet-update",read);
    return ()=>{bus?.close();clearInterval(timer);controller?.abort();window.removeEventListener("wallet-update",read);};
  },[brief,context]);
  return book;
}

export default function WalletPanel({ru}:{ru:boolean}){
  const w=useWallet(false);
  return w?<Book key={w.scope} w={w} ru={ru}/>:<p className="text-xs">{ru?"Ожидание баланса и лиги…":"Waiting for balance and league…"}</p>;
}
function Book({w,ru}:{w:Wallet;ru:boolean}){
  const [kind,pick]=useState("balance"),[busy,setBusy]=useState(false),[notice,say]=useState("");
  const [limit,more]=useState(15);
  const retry=useRef({key:"",id:""});
  const t=(r:string,e:string)=>ru?r:e;
  const n=(v:number|null)=>v==null?"—":v.toLocaleString(ru?"ru":"en",{maximumFractionDigits:4});
  const date=(v:number)=>new Date(v*1000).toLocaleString(ru?"ru":"en");
  const field="min-w-0 max-w-full rounded border border-[#674322] bg-[#11090a] p-1.5";
  const labels:Record<string,string>={balance:t("Остаток","Balance"),income:t("Поступление","Income"),purchase:t("Покупка","Purchase"),craft:t("Крафт","Craft"),correction:t("Коррекция ±","Adjustment ±"),exchange:t("Обмен","Exchange"),settings:t("Резерв и цель","Reserve and goal"),sale:t("Продажа","Sale")};
  const b=allowance(w,"");
  async function save(form:HTMLFormElement){
    if(busy)return;
    const fd=new FormData(form);
    const data={kind,...Object.fromEntries(fd)};
    const key=JSON.stringify(data);
    if(retry.current.key!==key)retry.current={key,id:crypto.randomUUID()};
    setBusy(true);say("");
    try{
      const r=await fetch(API_BASE+"/api/wallet?scope="+encodeURIComponent(w.scope),{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...data,id:retry.current.id})});
      if(!r.ok)throw Error();
      retry.current.key="";
      window.dispatchEvent(new Event("wallet-update"));
      say(t("Сохранено","Saved"));
      if(kind!=="settings")form.reset();
    }catch{say(t("Проверьте значения и профиль. Повторите запись.","Check values and profile. Retry."));}
    finally{setBusy(false);}
  }
  return <details className="space-y-2 rounded border border-[#624326] bg-[#170e0b] p-2 text-xs">
    <summary className="cursor-pointer font-semibold text-[#ffe0a6]">{t("Капитал","Capital")} · {n(w.total_ex)} ex {w.partial?"≈":""} · {t("Свободно","Free")} {n(b.free)} ex</summary>
    <p>{w.league} · {date(w.at)}</p>
    {w.route_reserve?.map(s=><p key={s.slot}>{s.base} · {n(s.cost)} ex · {s.needs.length?t("Нужно для ","Required for ")+s.needs.join(", "):s.source==="buy"?t("Покупка по маршруту","Planned purchase"):t("Материалы","Materials")}</p>)}
    {!!w.route_reserve?.length&&<p>{t("Ручной резерв добавляется отдельно","Manual reserve added separately")} · {n(w.manual_reserve??0)} ex</p>}
    <p className="text-[#ffdb95]">{t("Резерв","Reserve")} {n(w.reserve)} · {t("Цель","Goal")} {n(w.goal)} · {t("Лимит на вещь","Item limit")} {n(b.free*.2)} ex</p>
    {w.partial&&<p className="text-amber-200">{t("Итог неполный. Для лимита подтвердите остатки в сундуке или вручную. При споре берём меньшую сумму.","Partial total. Confirm balances for the limit. The lower disputed amount is used.")}</p>}
    {w.balances.some(r=>r.currency==="craft-ex"&&r.amount<0)&&<p>{t("craft-ex — общие расходы в эквиваленте ex. После сверки всех материалов запишите для craft-ex остаток 0.","craft-ex tracks combined costs. After reconciling all materials set its balance to 0.")}</p>}
    {!!w.unknown.length&&<p>{t("Без курса","Missing rate")} · {w.unknown.join(", ")}</p>}
    {w.balances.map(row=><div key={row.currency} className="border-t border-[#50301e] pt-1">
      <b>{n(row.amount)} {row.currency}</b> · {n(row.ex)} ex · {row.confirmed?t("сверено","verified"):t("расчёт","estimate")}
      {row.disputed!=null&&<span className="text-amber-200"> · {t("спорно","disputed")} {n(row.disputed)}</span>}
      <p className="text-[11px] text-[#c2ab92]">{date(row.at)} · {t("Курс","Rate")} {n(row.rate)} {row.rate_at?date(row.rate_at):""}</p>
    </div>)}
    <select className={field} aria-label={t("Операция","Operation")} value={kind} onChange={e=>{pick(e.target.value);say("");}}>
      {Object.keys(labels).filter(k=>k!=="sale").map(k=><option key={k} value={k}>{labels[k]}</option>)}
    </select>
    <form key={kind} className="grid grid-cols-2 gap-1" onSubmit={e=>{e.preventDefault();void save(e.currentTarget);}}>
      {kind==="settings"?<>
        <label>{t("Резерв, ex","Reserve, ex")}<input className={field} name="reserve" type="number" step="any" min={0} required defaultValue={w.manual_reserve??w.reserve}/></label>
        <label>{t("Цель, ex","Goal, ex")}<input className={field} name="goal" type="number" step="any" min={0} required defaultValue={w.goal}/></label>
      </>:<>
        <input className={field} aria-label={t("Валюта","Currency")} name="currency" defaultValue="exalted" list="wallet-codes" required/>
        <input className={field} aria-label={t("Сумма","Amount")} name="amount" type="number" min={kind==="correction"?undefined:0} step="any" placeholder={t("Количество","Amount")} required/>
        {kind==="exchange"&&<>
          <input className={field} name="to_currency" list="wallet-codes" placeholder={t("Получено в","Received unit")} required/>
          <input className={field} name="to_amount" type="number" step="any" min={0} placeholder={t("Получено","Received")} required/>
        </>}
        <datalist id="wallet-codes">{Array.from(new Set(["exalted","regal","divine","chaos","alch","aug",...w.balances.map(r=>r.currency)])).map(k=><option key={k}>{k}</option>)}</datalist>
      </>}
      <button className={field+" col-span-2 text-[#ffdb95]"} disabled={busy}>{t("Записать","Save")}</button>
    </form>
    <p role="status">{notice}</p>
    <CraftGaps ru={ru} scope={w.scope} wallet={w}/>
    <details><summary className="cursor-pointer">{t("Движение валюты","Transactions")} · {w.events.length}</summary>
      {w.events.slice(0,limit).map(e=><div key={e.id} className="border-t border-[#523720] py-1">
        {labels[e.kind]} · {n(e.amount)} {e.currency} · {n(e.ex)} ex
        <p className="text-[#c2ab92]">{date(e.at)} · {e.source}{e.covered?t(" · учтено в остатке"," · included in balance"):""}</p>
      </div>)}
      {w.events.length>limit&&<button className={field} onClick={()=>more(limit+30)}>{t("Ещё","More")}</button>}
    </details>
  </details>;
}
