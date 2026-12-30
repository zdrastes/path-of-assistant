"use client";

import { useEffect, useMemo, useState } from "react";
import { Boxes, FileUp, RefreshCw, ListFilter } from "lucide-react";
import CraftHistory from "./CraftHistory";
import WalletPanel from "./WalletPanel";
import PanelReadings from "./PanelReadings";
import StashPricing from "./StashPricing";
import { opportunities, type Finishing } from "@/lib/finishing";
import { material } from "./CraftCalculator";
import { API_BASE } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

interface Price { amount: number; currency: string }
interface Row extends Price {
  name: string; base: string; indexed: number; mods: string[]; marketBase?:string; marketMods?:string[];
  review?:import("./ListingReview").Review; checks?:import("@/lib/api").PriceCheck[];
  tab?: string; estimate?: Price; league?: string;
  rarity?:string; corrupted?:boolean; level?:number; first_seen?:number; prices?:(Price & {at:number})[];
}
interface View {
  absent?:number;
  total?:number; league: string; paired: boolean; at: number | null; items: Row[]; stale: boolean; partial: boolean;
  installed: boolean; filter_name: string; brain: number; hero?: string; level: number;
  strictness: string; levels: string[]; available: string[]; automatic: boolean;
  modified: number | null; filter_error: string | null;
  groups: Record<"route" | "craft" | "liquid" | "sold" | "market" | "guide" | "hero", string[]> & {windows?:Record<string,{low:number; high:number; estimated:boolean}>};
}

// Examples refer to the pinned NeverSink PoE 2 1.0.3b templates.
const strictnessHelp: Record<string, [string,string]> = {
  Soft: [
    "Самый мягкий. Для старта с нуля и самостоятельного поиска снаряжения. Оставляет на экране даже многие простые белые и синие предметы. Полезно, если вы проверяете почти каждую базу, но подбирать вещи придётся чаще.",
    "For a fresh start or self-found gear. Shows many ordinary white and blue bases. Expect more clutter and frequent stops.",
  ],
  Regular: [
    "Для прохождения кампании и частой смены экипировки. По мере роста уровня зоны убирает устаревшие флаконы, при этом показывает много вещей для примерки, разбора и недорогого крафта.",
    "For campaign upgrades. Filters outdated flasks as zones progress, keeping plenty of equipment, salvage and crafting bases.",
  ],
  "Semi-Strict": [
    "Для конца кампании и первых карт. Скрывает часть слабых редких вещей, расходников и предметов для разбора. Хороший выбор, если вы ещё улучшаете экипировку и проверяете находки через Alt+E и Alt+Q.",
    "For late campaign and early maps. Hides some weak rares, supplies and salvage. A good fit while upgrading and price-checking drops.",
  ],
  Strict: [
    "Для регулярного фарма карт, когда основные слоты уже собраны. Реже показывает обычные базы, обереги и предметы для разбора. Подойдёт, если вы тратите слишком много времени на осмотр дешёвых вещей.",
    "For regular mapping with established gear. Fewer ordinary bases, charms and salvage drops to check.",
  ],
  "Very-Strict": [
    "Для быстрого фарма карт с большим количеством добычи. Убирает мелкие кучки золота, часть недорогой валюты и больше слабых редких вещей. Если собираете дешёвые базы на продажу, можно пропустить полезную находку.",
    "For fast, dense maps. Removes small gold stacks, some low-value currency and more low-tier rares. You may miss budget crafting bases.",
  ],
  "Uber-Strict": [
    "Для хорошо одетого героя, который быстро зачищает карты. Отсекает больше бижутерии, фрагментов и недорогих уникальных предметов. Выбирайте, если остановки ради мелких продаж уже замедляют фарм.",
    "For fast clears on a well-geared character. Filters more jewellery, fragments and inexpensive uniques when small sales slow you down.",
  ],
  "Uber-Plus-Strict": [
    "Максимальная строгость для очень плотных карт и охоты за дорогими находками. Прячет даже часть средних кучек золота, волшебных самоцветов и камней. Для прокачки и заработка на недорогих вещах лучше выбрать более мягкий вариант.",
    "For very dense maps and premium drops. Even some medium gold piles, magic jewels and gems are hidden. Use a softer level for progression and small sales.",
  ],
};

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
  for (const row of records as Array<{id?:string; item?:{id?:string; league?:string; name?:string; baseType?:string; typeLine?:string; explicitMods?:string[]; ilvl?:number; rarity?:string; frameType?:number; corrupted?:boolean; mirrored?:boolean; identified?:boolean; fracturedMods?:string[]}; listing?:{indexed?:string; price?:Price; stash?:{name?:string}}}>) {
    const item = row?.item, listing = row?.listing;
    const id = clean(row?.id || item?.id);
    const ask = price(listing?.price);
    if (!item || !id || seen.has(id) || !ask || !clean(item.baseType || item.typeLine)) continue;
    seen.add(id);
    items.push({ ...ask, name:clean(item.name), base:clean(item.baseType || item.typeLine),
      league:clean(item.league), tab:clean(listing?.stash?.name), level:item.ilvl,
      rarity:["normal","magic","rare","unique"][item.frameType??-1] ?? clean(item.rarity).toLowerCase(),
      corrupted:!!(item.corrupted || item.mirrored || item.identified===false || item.fracturedMods?.length),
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
  const [selection,select] = useState<string>();
  const [auto,setAuto] = useState<boolean>();
  const strictness = selection ?? view?.strictness ?? "Semi-Strict";
  const automatic = auto ?? view?.automatic ?? false;
  const [page,setPage] = useState(1);
  useEffect(() => {
    const ctl = new AbortController();
    fetch(API_BASE+"/api/loot",{signal:ctl.signal,cache:"no-store"}).then(r => {
      if (!r.ok) throw Error(); return r.json();
    }).then(v => {if (!ctl.signal.aborted) {setView(v);setError("");}})
      .catch(()=>{if (!ctl.signal.aborted) setError("load");});
    return () => ctl.abort();
  }, [revision,version]);
  useEffect(() => {
    let timer:number|undefined;
    const changed=()=>{
      window.clearTimeout(timer);
      timer=window.setTimeout(()=>refresh(n=>n+1),500);
    };
    window.addEventListener("route-update",changed);
    return ()=>{
      window.clearTimeout(timer);
      window.removeEventListener("route-update",changed);
    };
  },[]);
  useEffect(() => {
    if (!view) return;
    const id = window.setInterval(() => {
      if (!document.hidden) refresh(n => n+1);
    }, 300000);
    return () => window.clearInterval(id);
  }, [view?.league]);
  const rows = mode === "file" ? imported : view?.items;
  const [finishing,setFinishing] = useState<Finishing>();
  const [failedScan,failScan] = useState(false);
  useEffect(()=>{
    setFinishing(undefined);
    failScan(false);
    if (!view?.league) return;
    const ctl=new AbortController();
    fetch(API_BASE+"/api/loot/finishing?league="+encodeURIComponent(view.league),{signal:ctl.signal,cache:"no-store"})
      .then(r=>{if(!r.ok) throw Error();return r.json();})
      .then(v=>{if(!ctl.signal.aborted)setFinishing(v);})
      .catch(()=>{if(!ctl.signal.aborted)failScan(true);});
    return ()=>ctl.abort();
  },[view]);
  const matches = useMemo(() => (rows || []).filter(r => (!old || r.indexed && Date.now()/1000-r.indexed>=86400)
    && [r.base,r.name,r.tab,r.league,...r.mods].join(" ").toLowerCase().includes(query.trim().toLowerCase())),[rows,query,old]);
  const marketItems=useMemo(()=>matches.map(r=>({...r,base:r.marketBase||r.base,mods:r.marketMods??r.mods})),[matches]);
  const picks=useMemo(()=>finishing && view?.league ? opportunities(marketItems,finishing,view.league):[],[finishing,marketItems,view?.league]);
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
      const r=await fetch(API_BASE+"/api/loot/filter",{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({strictness,automatic})});
      const body=await r.json();
      if (!r.ok) {
        setError(body.detail==="edited" ? "edited" : "folder");
        if (view?.automatic && !automatic) {
          const status=await fetch(API_BASE+"/api/loot",{cache:"no-store"});
          if(status.ok) setView(await status.json());
        }
      }
      else {setView(body);select(undefined);setAuto(undefined);setSaved(true);}
    } catch {setError("folder");} finally {setBusy(false);}
  }
  return <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3 text-xs leading-relaxed text-[#decebb]">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="flex items-center gap-2 font-serif text-base font-semibold text-[#edc580]"><Boxes size={16}/>{t("Сундук","Stash")}</h2>
      <button className={button} onClick={()=>refresh(n=>n+1)}><RefreshCw size={12}/>{t("Обновить снимок","Reload snapshot")}</button>
    </div>
    <WalletPanel ru={ru}/>
    <CraftHistory ru={ru}/>
    <PanelReadings ru={ru} revision={revision}/>
    {error && <p role="alert" className="text-rose-300">{error==="file" ? t("Нужен JSON POE2Stash с объявлениями одного аккаунта, до 16 МБ.","Choose a POE2Stash JSON file for one account, up to 16 MB.") : error==="edited" ? t("Файл изменён вручную. Переименуйте его перед созданием новой версии.","File edited externally. Rename it before creating another.") : error==="folder" ? t("Проверьте папку PoE 2 и исходный фильтр.","Check the game folder and source filter.") : t("Не удалось обновить данные.","Could not refresh data.")}</p>}
    {view && <>
      <details className={panel}>
        <summary className="cursor-pointer font-semibold text-[#ffe0a6]"><ListFilter className="mr-1 inline" size={14}/> NeverSink · {view.strictness} · {view.filter_error?t("проверьте файл","check file"):view.automatic?t("авто","auto"):view.installed?t("вручную","manual"):t("настроить","configure")}</summary>
        <div className="mt-2 space-y-2 break-words">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex flex-wrap items-center gap-2">{t("Строгость","Strictness")}
              <select className="rounded border border-[#81532c] bg-[#211610] px-2 py-1 text-[#ffdb92]" disabled={busy} value={strictness}
                onChange={e=>{select(e.target.value);setSaved(false);}}>
                {view.levels.map((s,i)=><option key={s} value={s} disabled={!view.available.includes(s)}>{i} · {s}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2"><input type="checkbox" className="accent-[#d4a450]" disabled={busy} checked={automatic}
              onChange={e=>{setAuto(e.target.checked);setSaved(false);}}/>{t("Обновлять каждые 5 минут","Refresh every 5 minutes")}</label>
          </div>
          <div className="rounded border border-[#624428] bg-[#140e0b] px-2.5 py-2" data-strictness-help>
            <p className="text-[#efdecb]"><strong className="text-[#ffdb92]">{strictness} · </strong>{strictnessHelp[strictness]?.[lang==="ru"?0:1]}</p>
            <details className="mt-1.5">
              <summary className="cursor-pointer text-[#edc580]">{t("Сравнить все 7 уровней","Compare all 7 levels")}</summary>
              <p className="my-2 text-[#cbb49f]">{t("Чем выше число, тем меньше добычи видно. Строгость не меняет то, что выпадает. Наши цветные правила проверяются раньше NeverSink и могут показать скрываемую базу.","Higher numbers show fewer items without changing drops. Personal borders take priority and can reveal a hidden base.")}</p>
              <div className="divide-y divide-[#4d3323]">
                {view.levels.map((s,i)=><div key={s} className="py-1.5">
                  <strong className={s===strictness?"text-emerald-300":"text-[#ffdb92]"}>{i} · {s}</strong>
                  <p>{strictnessHelp[s]?.[lang==="ru"?0:1]}</p>
                </div>)}
              </div>
            </details>
          </div>
          {strictness!==view.strictness && <p className="text-[#ffdb92]">{t("В файле пока","Still in file")} · {view.strictness}. {t("Сохраните изменения кнопкой ниже.","Save the selection below.")}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" disabled={busy || ((!view.brain || !view.available.includes(strictness)) && !(view.automatic && !automatic))} onClick={saveFilter} className={button}>{view.installed?t("Обновить фильтр","Update filter"):t("Создать фильтр","Create filter")}</button>
            {view.modified && <span className="text-[#ccae8f]">{t("Файл","File")} · {stamp(view.modified)}</span>}
          </div>
          {(!view.brain || view.available.length < view.levels.length) && <p>{t("Для всех уровней запустите backend/scripts/setup_integrations.py.","For all levels run backend/scripts/setup_integrations.py.")}</p>}
          {view.filter_error && !error && <p className="text-rose-300">{view.filter_error==="edited"?t("Ручные правки сохранены. Переименуйте файл для продолжения.","Manual edits preserved. Rename the file to resume."):t("Проверьте папку и исходный фильтр.","Check the folder and source filter.")}</p>}
          {view.installed && <div className="space-y-1">
            <p className={saved?"text-emerald-300":"text-[#edc580]"}>{t("Выберите в игре","Select in game")} · {view.filter_name}</p>
            <p><kbd className="font-mono text-[#ffdb92]">Alt+F</kbd> · {t("После уведомления перезагрузите активный фильтр в игре. Нажимайте при закрытом чате.","Reload the active filter in game after the notification. Keep chat closed when pressing this shortcut.")}</p>
          </div>}
          <p>{view.hero} · poe2brain · {view.brain} {t("баз","bases")}</p>
          {view.groups.windows && <div className="text-[#64fff5]">
            <strong>{t("Белые базы · лучший диапазон из проверенных","Normal bases · best tested range")}</strong>
            {Object.entries(view.groups.windows).map(([base,w])=><p key={base}>{base} · ilvl {w.low}–{w.high}{w.estimated?" ≈":""}</p>)}
          </div>}
          {!!view.groups.route?.length&&<p className="text-[#fff7a4]"><b>{t("Маршрут героя","Hero route")}</b> · {view.groups.route.join(" · ")}</p>}
          {(["craft","liquid","sold","market","guide","hero"] as const).map((key,i)=><div key={key}>
            <strong className={["text-purple-300","text-emerald-300","text-amber-300","text-orange-300","text-pink-300","text-sky-300"][i]}>
              {[t("Выгодный крафт · 6 ч","Positive craft EV · 6h"),t("Высокий спрос за 24 ч","High 24h demand"),
                t("От двух продаж за 7 дней","2+ sales in 7 days"),t("Оценка от 1 regal · 1 ч","Appraised at 1+ regal · 1h"),
                t("Цели гайда","Guide targets"),t("Экипировка героя","Equipped bases")+(view.level>8?" · ilvl ≥ "+Math.min(82,view.level-8):"")][i]}
            </strong>
            <p>{view.groups[key].join(" · ") || "—"}</p>
          </div>)}
          <p>{t("При совпадении важнее цвет выше в списке. Рамка отмечает базу. Цену вещи проверьте через Alt+E, крафт через Alt+Q.","First matching color wins. Borders identify bases. Use Alt+E for the item price and Alt+Q for crafting.")}</p>
        </div>
      </details>
      <div className="flex flex-wrap items-center gap-1">
        <button className={button+" aria-pressed:bg-[#4b3016]"} aria-pressed={mode==="live"} onClick={()=>setMode("live")}>{t("У торговца","Merchant")} · {view.items.length}</button>
        {!!imported.length && <button className={button+" aria-pressed:bg-[#4b3016]"} aria-pressed={mode==="file"} onClick={()=>setMode("file")}>POE2Stash · {imported.length}</button>}
        <label className={button}><FileUp size={13}/>POE2Stash JSON<input type="file" accept=".json,application/json" className="sr-only" onChange={e=>{const f=e.target.files?.[0];if(f)void loadFile(f);e.target.value="";}}/></label>
      </div>
      {mode==="live"?<div>
        <p>{view.league} · {view.at?stamp(view.at):t("Пока нет снимка","Waiting for snapshot")}</p>
        {!!view.absent&&<p>{t("Больше не видны в полном снимке. Снятие или продажа пока не подтверждены","Absent from a full snapshot. Removal or sale unconfirmed")} · {view.absent}</p>}
        <p className="text-[#c7a781]">{!view.paired?t("Подключите расширение через историю продаж.","Pair the extension under History."):view.stale?t("Нет свежего подтверждения. Вещи могли уже снять с продажи.","Snapshot is stale. Listings may have expired."):view.partial?t("Список неполный.","Partial results."):t("Снимок объявлений получен.","Listings received.")} {view.total!=null && view.items.length+" / "+view.total}</p>
      </div>:<p>{t("Локальный снимок до 2 000 вещей. Не влияет на продажи. Хранится до закрытия вкладки.","Local snapshot up to 2,000 items. Separate from sales and cleared when leaving this tab.")}</p>}
      <details className="text-[11px] text-[#c8af97]"><summary className="cursor-pointer">{t("Как импортировать POE2Stash","How to import POE2Stash")}</summary>
        {t("Сохраните значение ключа poe2trade_account_…_items из Local Storage POE2Stash в JSON. Поддерживаются также массив объявлений и объект с items и price_estimates. Файл разбирается в этом окне.","Save the poe2trade_account_…_items value from POE2Stash Local Storage as JSON. Arrays or items plus price_estimates are also supported. Parsed in this window.")}
      </details>
      <div className="flex items-center gap-2">
        <input type="search" value={query} onChange={e=>{search(e.target.value);setPage(1);}} placeholder={t("Предмет, свойство или вкладка","Item, modifier or tab")} className="min-w-0 flex-1 rounded border border-[#553322] bg-[#11090a] p-2"/>
        <label className="flex shrink-0 items-center gap-1"><input type="checkbox" checked={old} onChange={e=>{onlyOld(e.target.checked);setPage(1);}}/> {t("От 24 ч","24h+")}</label>
      </div>
      <StashPricing live={mode==="live"&&!view.stale&&!view.partial} key={mode+view.league} items={marketItems} finishing={finishing} league={view.league} ru={ru} version={version}/>
      <details className="rounded border border-[#67472c] bg-[#19100b] p-2" open={picks.length>0}>
        <summary className="cursor-pointer font-semibold text-[#edc580]">{t("Возможности заработка","Finishing opportunities")} · {failedScan?"—":finishing?picks.length:"…"}</summary>
        <p className="my-1 text-[11px] text-[#cbb5a1]">{failedScan?t("Архив не прочитан","Archive unavailable"):
          t("Архив за 6 часов · совпадения базы и свойств в этой лиге. Цена аналога не учитывает затраты. Перед крафтом проверьте вещь через Alt+Q.","6h archive · matching base and rolls in this league. Asking prices exclude costs. Check each item with Alt+Q first.")}</p>
        {finishing && !picks.length && <p>{t("Нет проверенных путей или трёх сопоставимых объявлений. Пополняйте архив через Alt+Q.","No known routes or three comparable offers. Use Alt+Q to collect samples.")}</p>}
        {picks.slice(0,page*10).map(({item,option},i)=><div key={i} className="border-t border-[#493022] py-1.5">
          <strong>{item.name||item.base}</strong> · {item.amount} {item.currency}
          {option.recipe?<p className="text-[#c5e4ff]">{option.recipe.units.map(u=>material(u,ru)).join(" → ")} · {option.recipe.target}
            <br/>{t("Для проверенной вещи","For the checked item")} ilvl {option.recipe.level} · ≈ +{format(option.recipe.margin)} ex</p>
            :<p className="text-[#c5e4ff]">{t("Аналог с дополнительными свойствами","Comparable with extra rolls")} · ≈ {format(option.ask!)} ex · {option.extra}</p>}
        </div>)}
        {picks.length>page*10 && <button className={button} onClick={()=>setPage(n=>n+1)}>{t("Ещё","More")}</button>}
      </details>
      <p className="break-words text-[#edc580]">{t("Выставлено","Listed")} · {matches.length} · {Array.from(sums).map(([k,v])=>format(v)+" "+k).join(" / ") || "—"}</p>
      <section className="divide-y divide-[#4d3323]">
        {matches.slice(0,page*40).map((r,i)=><details key={mode+i+r.indexed} className="py-2">
          <summary className="cursor-pointer"><span className="float-right ml-2 font-mono text-emerald-300">{format(r.amount)} {r.currency}</span><strong className="break-words text-[#ffe0a6]">{r.name||r.base||t("Без названия","Unnamed")}</strong>
            <div className="break-words text-[#c6ab94]">{[r.name&&r.base,r.tab,r.league,r.indexed?stamp(r.indexed):""].filter(Boolean).join(" · ")}</div>
          </summary>
          {r.first_seen && <p>{t("Впервые замечено","First seen")} · {stamp(r.first_seen)}</p>}
          {r.prices && r.prices.length>1 && r.prices.map((p,j)=><p key={j}>{stamp(p.at)} · {p.amount} {p.currency}</p>)}
          {r.estimate && <p className="text-amber-200">POE2Stash ≈ {format(r.estimate.amount)} {r.estimate.currency}</p>}
          {r.mods.length?r.mods.map((m,j)=><p key={j} className="break-words text-[#aebff5]">{m}</p>):t("Свойства не переданы","No modifiers available")}
        </details>)}
      </section>
      {matches.length>page*40 && <button className={button} onClick={()=>setPage(n=>n+1)}>{t("Показать ещё","Show more")}</button>}
    </>}
  </div>;
}
