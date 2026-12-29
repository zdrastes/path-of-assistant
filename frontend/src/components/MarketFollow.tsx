"use client";
import {useState} from "react";
import {API_BASE,type WatchDelta} from "@/lib/api";

export type Job={name:string;token:string;due:number;at?:number;count?:number;changes?:WatchDelta;error?:string};
export function MarketFollow({token,ru,changes,job}:{token:string;ru:boolean;changes?:WatchDelta;job?:Job}){
  const t=(a:string,b:string)=>ru?a:b;
  const [active,setActive]=useState(!!job),[error,setError]=useState(""),[busy,setBusy]=useState(false);
  async function toggle(){
    setBusy(true);setError("");
    try{
      const res=await fetch(API_BASE+"/api/overlay/watch",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({token,enable:!active})});
      const result=await res.json();
      if(result.ok)setActive(!active);
      else setError(result.error==="full"?t("Уже 6 наблюдений","Six watches active"):t("Обновите Alt+E","Refresh Alt+E"));
    }catch{setError(t("Сервер недоступен","Offline"));}finally{setBusy(false);}
  }
  if(job&&!active)return null;
  return <div className="my-1 rounded border border-[#57402a] bg-[#130c09] p-2 text-xs text-[#decebb]">
    {job && <b>{job.name} · {job.count??"—"} · {t("Следующая проверка","Next check")} {new Date(job.due*1000).toLocaleTimeString()}</b>}
    {changes?<p>{t("За","Over")} {Math.max(1,Math.round(changes.seconds/60))} {t("мин","min")} · {t("новых","new")} {changes.added} · {t("исчезло","gone")} {changes.gone} · {t("сменили цену","repriced")} {changes.changed} · ↓ {changes.cheaper}</p>
      :job?<p>{t("Ждём два полных замера.","Waiting for two snapshots.")}</p>:null}
    {changes&&<p className="text-[#c8ac89]">{changes.sampled?t("Только первые 20 мест. ","First 20 positions only. "):""}{t("Исчезновение не подтверждает продажу.","Disappearance does not confirm a sale.")}</p>}
    {!job&&<p>{t("Наблюдать за последним поиском каждые 20 минут до суток или перезапуска сервера. Расходует лимит торговли.","Watch the last search every 20 minutes for a day or until restart. Uses Trade quota.")}</p>}
    <button type="button" disabled={busy} onClick={toggle} className="mt-1 text-[#f4cc83] underline">{active?t("Остановить наблюдение","Stop watching"):t("Следить за спросом","Track demand")}</button>
    {active&&!job&&<p>{t("Динамика появится в «Экономике».","See Economy for changes.")}</p>}
    {(error||job?.error)&&<p className="text-amber-300">{error||job?.error}</p>}
  </div>;
}
