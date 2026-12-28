"use client";

import { useState } from "react";
import { ChevronDown, Gem } from "lucide-react";
import type { SpecialCrafts } from "@/lib/api";

const field = "w-full min-w-0 rounded border border-[#634425] bg-[#100b0b] px-2 py-1.5 text-xs text-[#f4e3cc] focus:border-[#edc580] focus:outline-none";
const tags: Record<string, string> = {
  flesh: "Здоровье", neural: "Мана", carapace: "Защита", "uul-netols": "Физический урон",
  xophs: "Огонь", tuls: "Холод", eshs: "Молния", chayulas: "Хаос", reaver: "Атаки",
  sibilant: "Чары", skittering: "Скорость", adaptive: "Характеристики", necrotic: "Приспешники",
};

function catalyst(unit: string, ru: boolean) {
  const name = unit.replace(/^refined-/, "").replace(/-catalyst$/, "");
  const title = unit.split("-").map(s => s[0].toUpperCase() + s.slice(1)).join(" ");
  return ru ? tags[name] + " · " + title : title;
}

function amount(text: string) {
  const n = Number(text.trim().replace(",", "."));
  return Number.isFinite(n) && n > 0 && n < 1e10 ? n : null;
}

export default function SpecialCraftPanel({ data, ru }: { data: SpecialCrafts; ru: boolean }) {
  const tr = (r: string, en: string) => ru ? r : en;
  const n = (v: number) => v.toLocaleString(ru ? "ru-RU" : "en", { maximumSignificantDigits: 3 });
  const price = (v?: number | null) => v == null ? tr("нет курса", "no rate") : "≈ " + n(v) + " ex";
  const tabs = [
    { id: "catalyst", title: tr("Катализаторы", "Catalysts"), enabled: data.catalysts?.length },
    { id: "essence", title: tr("Сущности", "Essences"), enabled: data.essences?.length },
    { id: "fracture", title: tr("Раскол", "Fracture"), enabled: !!data.fracture },
    { id: "vaal", title: tr("Осквернение", "Corruption"), enabled: !!data.vaal },
  ].filter(t => t.enabled);
  const [tab, setTab] = useState(tabs[0]?.id);
  const [index, setIndex] = useState(0);
  const [choice, setChoice] = useState(0);
  const [ask, setAsk] = useState("");
  const [input, setInput] = useState("");
  const base = input.trim() ? amount(input) : data.base;
  const sale = amount(ask);
  function choose(i: number) {
    setIndex(i);
    setChoice(0);
    setAsk("");
  }
  const options = tab === "catalyst" ? data.catalysts?.map(c => catalyst(c.unit, ru)) :
    tab === "essence" ? data.essences?.map(e => e.name + " · " + e.target) :
    tab === "fracture" ? data.mods : data.vaal?.targets;
  const cat = tab === "catalyst" && data.catalysts?.[index];
  const essence = tab === "essence" && data.essences?.[index];
  const path = essence && essence.paths[choice];
  const cost = cat ? cat.cost : path ? path.cost : tab === "fracture" ? data.fracture?.cost : data.vaal?.cost;
  const chance = tab === "fracture" ? data.fracture?.chance : cat && cat.count && cat.affected.length ? 1 : null;
  const total = base && cost != null ? base + cost : null;
  const mean = sale && total && chance ? sale * chance - total : null;
  if (!tabs.length) return null;
  return <details className="group min-w-0 rounded-lg border border-[#674829] bg-[#160f0c] text-[11px] leading-snug">
    <summary className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2.5 text-[#ffda98]">
      <span className="flex items-center gap-2 text-xs font-semibold"><Gem size={15}/>{tr("Особый крафт", "Special crafts")}</span>
      <span className="flex items-center gap-1">{tabs.length}<ChevronDown size={14} className="group-open:rotate-180"/></span>
    </summary>
    <div className="space-y-2 border-t border-[#50351e] p-2.5">
      <div className="flex flex-wrap gap-1">
        {tabs.map(t => <button key={t.id} type="button" aria-pressed={tab === t.id} onClick={() => { setTab(t.id); choose(0); }}
          className={"rounded border px-2 py-1 " + (tab === t.id ? "border-[#c39245] bg-[#3b2915] text-[#ffda98]" : "border-[#533a29] text-[#d3b99a]")}>{t.title}</button>)}
      </div>
      <select aria-label={tr("Цель особого крафта", "Special craft target")} className={field} value={index} onChange={e => choose(Number(e.target.value))}>
        {options?.map((name, i) => <option key={i} value={i}>{name}</option>)}
      </select>
      <p className="break-words text-[#ffe3b4]">{options?.[index]}</p>
      {cat && <>
        {!!cat.affected.length && <p className="text-emerald-200">{tr("Усиливает", "Affects")} · {cat.affected.join(" · ")}</p>}
        {!cat.affected.length && <p>{tr("Подходящие свойства не подтверждены. Проверьте теги в игре.", "No confirmed matching modifiers. Check the tags in game.")}</p>}
        <p>{tr("За штуку", "Each")} {price(cat.each)} · {tr("Предел", "Cap")} {cat.cap}%</p>
        <p className="text-[#ffce79]">{cat.change ? tr("Другой тип качества может сбросить текущий. Расчёт остановлен.", "Changing quality type can reset current quality. Calculation paused.") :
          cat.count ? tr("До предела нужно", "To reach the cap") + " · " + cat.count + tr(" шт. по 1% качества.", " at 1% each.") : tr("Предел качества достигнут.", "Already at the cap.")}</p>
      </>}
      {essence && path && <>
        <p>{tr("Добавляет", "Adds")} · {essence.side === "Prefix" ? tr("префикс", "prefix") : tr("суффикс", "suffix")}</p>
        <select className={field} aria-label={tr("Как снять свойство", "Removal method")} value={choice} onChange={e => { setChoice(Number(e.target.value)); setAsk(""); }}>
          {essence.paths.map((p, i) => <option key={i} value={i}>{!p.scope ? tr("Без предзнаменования", "No omen") :
            p.scope === "Prefix" ? tr("Кристаллизация левши · снять префикс", "Sinistral Crystallisation · remove prefix") :
            tr("Кристаллизация правши · снять суффикс", "Dextral Crystallisation · remove suffix")} · {price(p.cost)}</option>)}
        </select>
        <p>{path.scope ? tr("Активируйте предзнаменование кристаллизации, затем примените сущность один раз.", "Activate the crystallisation omen, then apply the essence once.") :
          tr("Сущность заменяет одно случайное свойство.", "The essence replaces one random modifier.")}</p>
        <p className="text-rose-200">{tr("Под угрозой", "At risk")} · {tr("по", "each")} {n(100 / path.risks.length)}%</p>
        <ul className="list-inside list-disc text-[#e2d4c9]">{path.risks.map(i => <li key={i}>{data.mods[i]}</li>)}</ul>
      </>}
      {tab === "fracture" && data.fracture && <>
        <p className="text-[#a6d6ff]">{tr("Раскалывающая сфера", "Fracturing Orb")} · 1/{data.mods.length} · {n(data.fracture.chance * 100)}%</p>
        <p className="text-rose-200">{tr("Сфера закрепит одно случайное свойство навсегда. Повторить раскол на этой вещи нельзя.", "One random modifier is locked permanently. You cannot retry on this item.")}</p>
      </>}
      {tab === "vaal" && <>
        <p className="text-rose-200">{tr("Сфера ваал необратимо осквернит предмет. Обычный крафт после этого недоступен.", "A Vaal Orb irreversibly corrupts the item. Ordinary crafting stops here.")}</p>
        <p>{tr("Это один из возможных модов по данным PoB. Можно потерять текущие свойства или не получить улучшения. Точные шансы неизвестны.", "One possible PoB modifier. You may lose rolls or gain nothing. Exact odds are unknown.")}</p>
      </>}
      {!(cat && !cat.count) && <>
        <div className="border-t border-[#50351e] pt-2 text-[#edc580]">{tr("Материалы", "Materials")} · {price(cost)}</div>
        <div className="grid grid-cols-2 gap-2">
          <label>{tr("Без крафта, ex", "As is, ex")}<input className={field} inputMode="decimal" value={input} placeholder={data.base ? n(data.base) : "—"} onChange={e => setInput(e.target.value)}/></label>
          <label>{tr("При успехе, ex", "On success, ex")}<input className={field} inputMode="decimal" value={ask} placeholder={tr("Ваша оценка", "Your estimate")} onChange={e => setAsk(e.target.value)}/></label>
        </div>
        {total != null && chance && <p>{tr("Для прибыли с учётом промахов продать от", "Profitable hit price from")} {Math.floor(total / chance) + 1} ex</p>}
        {mean != null && <p className={mean > 0 ? "text-emerald-300" : "text-rose-200"}>{tr("В среднем за попытку", "Average per attempt")} · {n(mean)} ex</p>}
        {total && sale && !chance && <p className="text-[#ffce79]">{sale > total ?
          tr("Для прибыли нужен шанс выше ", "Profit requires odds above ") + n(total / sale * 100) + "%" :
          tr("Даже успех не покроет затраты.", "Even a success would not return a profit.")}</p>}
      </>}
      <p className="text-[#bfab94]">{tr("Расчёт по вашей цене, при промахе выручка 0. Для снятия и раскола предполагаются равные шансы. Перед тратой проверьте эффект в игре.", "Uses your hit price and zero miss value. Removal and fracture assume equal odds. Check the in-game effect before spending.")}</p>
    </div>
  </details>;
}
