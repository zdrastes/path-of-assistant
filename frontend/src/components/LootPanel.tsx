"use client";

import { useEffect, useMemo, useState } from "react";
import { Boxes, FileUp, RefreshCw, ListFilter } from "lucide-react";
import { API_BASE } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface Price { amount: number; currency: string }
interface Row extends Price {
  name: string; base: string; indexed: number; mods: string[];
  tab?: string; estimate?: Price; league?: string;
}
interface View {
  league: string; paired: boolean; at: number | null; items: Row[]; stale: boolean; partial: boolean;
  installed: boolean; filter_name: string; brain: number; hero?: string; ready: boolean;
  groups: Record<"craft" | "sold" | "hero", string[]>;
}

const clean = (x: unknown) => typeof x === "string" ? x.replace(/[\x00-\x1f]/g," ").trim().slice(0,180) : "";
const price = (x?: Price) => x && Number.isFinite(x.amount) && x.amount > 0 && x.amount < 1e10 && /^[\w-]{1,60}$/.test(clean(x.currency))
  ? {amount:x.amount,currency:clean(x.currency)} : null;

// Only project item fields in this window. Never send account, whisper, URL or the source JSON to the server.
export function stashRows(raw: string): Row[] {
  const blob = JSON.parse(raw);
  if (!blob || typeof blob !== "object") return [];
  const decode = (x: unknown) => typeof x === "string" ? JSON.parse(x) : x;
  const keys = Object.keys(blob).filter(k => /^poe2trade_account_.+_items$/.test(k));
  if (keys.length > 1) throw Error();
  const data = decode(keys.length ? blob[keys[0]] : blob.result ?? blob.items ?? blob);
  const active = keys.length ? decode(blob[keys[0].slice(0,-6)]) : null;
  const records = Array.isArray(active) ? active.map(id => data[id]) : Object.values(data);
  const estimates = Number(blob.price_estimates_expiry) < Date.now() ? {} : decode(blob.price_estimates ?? blob.estimates ?? {});
  const seen = new Set<string>();
  const items: Row[] = [];
  for (const row of records as Array<{id?:string; item?:{id?:string; league?:string; name?:string; baseType?:string; typeLine?:string; explicitMods?:string[]}; listing?:{indexed?:string; price?:Price; stash?:{name?:string}}}>) {
    const item = row?.item, listing = row?.listing;
    const id = clean(row?.id || item?.id);
    const ask = price(listing?.price);
    if (!item || !id || seen.has(id) || !ask || !clean(item.baseType || item.typeLine)) continue;
    seen.add(id);
    items.push({ ...ask, name:clean(item.name), base:clean(item.baseType || item.typeLine),
      league:clean(item.league), tab:clean(listing?.stash?.name),
      indexed:Date.parse(listing?.indexed || "")/1000 || 0,
      mods:Array.isArray(item.explicitMods) ? item.explicitMods.slice(0,20).map(clean).filter(Boolean) : [],
      estimate:price(estimates?.[id]?.price) ?? undefined });
    if (items.length >= 2000) break;
  }
  return items;
}

const button = "inline-flex cursor-pointer items-center justify-center gap-1.5 rounded border border-[#674829] bg-[#24170e] px-2.5 py-1.5 text-[#edc580] hover:border-[#af8043] disabled:opacity-50";
const panel = "rounded-lg border border-[#493021] bg-[#170e0b] p-3";
export default function LootPanel({revision}: {revision:number}) {
  const {lang} = useI18n();
  const ru = lang === "ru";
  const t = (a:string,b:string) => ru ? a : b;
  const [view,setView] = useState<View>();
  const [imported,setImported] = useState<Row[]>([]);
  const [mode,setMode] = useState<"live"|"file">("live");
  const [version,refresh] = useState(0);
  const [query,search] = useState("");
  const [old,onlyOld] = useState(false);
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState("");
  const [saved,setSaved] = useState(false);
  const [page,setPage] = useState(1);
  useEffect(() => {
    const ctl = new AbortController();
    fetch(API_BASE+"/api/loot",{signal:ctl.signal,cache:"no-store"}).then(r => {
      if (!r.ok) throw Error(); return r.json();
    }).then(v => {if (!ctl.signal.aborted) {setView(v);setError("");}})
      .catch(()=>{if (!ctl.signal.aborted) setError("load");});
    return () => ctl.abort();
  }, [revision,version]);
  const rows = mode === "file" ? imported : view?.items;
  const matches = useMemo(() => (rows || []).filter(r => (!old || r.indexed && Date.now()/1000-r.indexed>=86400)
    && [r.base,r.name,r.tab,r.league,...r.mods].join(" ").toLowerCase().includes(query.trim().toLowerCase())),[rows,query,old]);
  const sums = new Map<string,number>();
  for (const r of matches) {
    const key = (mode === "file" && r.league ? r.league+" · " : "") + r.currency;
    sums.set(key,(sums.get(key)||0)+r.amount);
  }
  const format = (n:number) => Number(n.toFixed(3)).toLocaleString(lang);
  const stamp = (n:number) => new Date(n*1000).toLocaleString(lang,{day:"2-digit",month:"2-digit",hour:"2-digit",minute:"2-digit"});
  async function loadFile(file:File) {
    try {
      if (file.size > 16*1024*1024) throw Error();
      const items = stashRows((await file.text()).replace(/^\uFEFF/,""));
      if (!items.length) throw Error();
      setImported(items);setMode("file");search("");onlyOld(false);setPage(1);setError("");
    } catch {setError("file");}
  }
  async function saveFilter() {
    setBusy(true);setError("");setSaved(false);
    try {
      const r=await fetch(API_BASE+"/api/loot/filter",{method:"POST"});
      const body=await r.json();
      if (!r.ok) setError(body.detail==="edited" ? "edited" : "folder");
      else {setView(body);setSaved(true);}
    } catch {setError("folder");} finally {setBusy(false);}
  }
  return <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs leading-relaxed text-[#decebb]">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="flex items-center gap-2 font-serif text-base font-semibold text-[#edc580]"><Boxes size={16}/>{t("Сундук","Stash")}</h2>
      <button className={button} onClick={()=>refresh(n=>n+1)}><RefreshCw size={12}/>{t("Обновить снимок","Reload snapshot")}</button>
    </div>
    {error && <p role="alert" className="text-rose-300">{error==="file" ? t("Нужен JSON POE2Stash с объявлениями одного аккаунта, до 16 МБ.","Choose a POE2Stash JSON file for one account, up to 16 MB.") : error==="edited" ? t("Файл изменён вручную. Переименуйте его перед созданием новой версии.","File edited externally. Rename it before creating another.") : error==="folder" ? t("Проверьте папку PoE 2 и исходный фильтр.","Check the game folder and source filter.") : t("Не удалось обновить данные.","Could not refresh data.")}</p>}
    {view && <>
      <details className={panel}>
        <summary className="cursor-pointer font-semibold text-[#ffe0a6]"><ListFilter className="mr-1 inline" size={14}/> NeverSink · Semi-Strict · {view.installed?t("создан","saved"):t("настроить","configure")}</summary>
        <div className="mt-2 space-y-2 break-words">
          <p>{view.hero} · poe2brain · {view.brain} {t("баз","bases")}</p>
          {(["craft","sold","hero"] as const).map((key,i)=><div key={key}>
            <strong className={["text-purple-300","text-amber-300","text-sky-300"][i]}>{[t("Положительный расчёт крафта за 6 ч","Positive craft EV in 6h"),t("От двух продаж за 7 дней","2+ sales in 7 days"),t("Базы героя и гайда","Hero and guide bases")][i]}</strong>
            <p>{view.groups[key].join(" · ") || "—"}</p>
          </div>)}
          <p>{t("Цвет рамки отмечает базу. Проверьте свойства через Alt+E и выгоду через Alt+Q. Набор баз обновляется по кнопке.","Borders identify bases. Use Alt+E and Alt+Q for the actual item. Regenerate to refresh highlights.")}</p>
          <button type="button" disabled={!view.ready||busy} onClick={saveFilter} className={button}>{view.installed?t("Обновить фильтр","Update filter"):t("Создать фильтр","Create filter")}</button>
          {!view.ready && <p>{t("Установите таблицы через backend/scripts/setup_integrations.py.","Install data via backend/scripts/setup_integrations.py.")}</p>}
          {view.installed && <p className={saved?"text-emerald-300":"text-[#edc580]"}>{t("В игре выберите в настройках фильтра предметов","Select in game under Item Filters")} · {view.filter_name}</p>}
        </div>
      </details>
      <div className="flex flex-wrap items-center gap-1">
        <button className={button+" aria-pressed:bg-[#4b3016]"} aria-pressed={mode==="live"} onClick={()=>setMode("live")}>{t("У торговца","Merchant")} · {view.items.length}</button>
        {!!imported.length && <button className={button+" aria-pressed:bg-[#4b3016]"} aria-pressed={mode==="file"} onClick={()=>setMode("file")}>POE2Stash · {imported.length}</button>}
        <label className={button}><FileUp size={13}/>POE2Stash JSON<input type="file" accept=".json,application/json" className="sr-only" onChange={e=>{const f=e.target.files?.[0];if(f)void loadFile(f);e.target.value="";}}/></label>
      </div>
      {mode==="live"?<div>
        <p>{view.league} · {view.at?stamp(view.at):t("Пока нет снимка","Waiting for snapshot")}</p>
        <p className="text-[#c7a781]">{!view.paired?t("Подключите расширение через историю продаж.","Pair the extension under History."):view.stale?t("Нет свежего подтверждения. Вещи могли уже снять с продажи.","Snapshot is stale. Listings may have expired."):view.partial?t("Снимок неполный. До 20 последних объявлений.","Partial snapshot. Up to 20 recent listings."):t("Последняя проверка расширения. До 20 объявлений.","Last extension sync. Up to 20 listings.")}</p>
      </div>:<p>{t("Локальный снимок до 2 000 вещей. Не влияет на продажи. Хранится до закрытия вкладки.","Local snapshot up to 2,000 items. Separate from sales and cleared when leaving this tab.")}</p>}
      <details className="text-[11px] text-[#c8af97]"><summary className="cursor-pointer">{t("Как импортировать POE2Stash","How to import POE2Stash")}</summary>
        {t("Сохраните значение ключа poe2trade_account_…_items из Local Storage POE2Stash в JSON. Поддерживаются также массив объявлений и объект с items и price_estimates. Файл разбирается в этом окне.","Save the poe2trade_account_…_items value from POE2Stash Local Storage as JSON. Arrays or items plus price_estimates are also supported. Parsed in this window.")}
      </details>
      <div className="flex items-center gap-2">
        <input type="search" value={query} onChange={e=>{search(e.target.value);setPage(1);}} placeholder={t("Предмет, свойство или вкладка","Item, modifier or tab")} className="min-w-0 flex-1 rounded border border-[#553322] bg-[#11090a] p-2"/>
        <label className="flex shrink-0 items-center gap-1"><input type="checkbox" checked={old} onChange={e=>{onlyOld(e.target.checked);setPage(1);}}/> {t("От 24 ч","24h+")}</label>
      </div>
      <p className="break-words text-[#edc580]">{t("Выставлено","Listed")} · {matches.length} · {Array.from(sums).map(([k,v])=>format(v)+" "+k).join(" / ") || "—"}</p>
      <section className="divide-y divide-[#4d3323]">
        {matches.slice(0,page*40).map((r,i)=><details key={mode+i+r.indexed} className="py-2">
          <summary className="cursor-pointer"><span className="float-right ml-2 font-mono text-emerald-300">{format(r.amount)} {r.currency}</span><strong className="break-words text-[#ffe0a6]">{r.name||r.base||t("Без названия","Unnamed")}</strong>
            <div className="break-words text-[#c6ab94]">{[r.name&&r.base,r.tab,r.league,r.indexed?stamp(r.indexed):""].filter(Boolean).join(" · ")}</div>
          </summary>
          {r.estimate && <p className="text-amber-200">POE2Stash ≈ {format(r.estimate.amount)} {r.estimate.currency}</p>}
          {r.mods.length?r.mods.map((m,j)=><p key={j} className="break-words text-[#aebff5]">{m}</p>):t("Свойства не переданы","No modifiers available")}
        </details>)}
      </section>
      {matches.length>page*40 && <button className={button} onClick={()=>setPage(n=>n+1)}>{t("Показать ещё","Show more")}</button>}
    </>}
  </div>;
}
