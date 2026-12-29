"use client";

import { useState } from "react";
import { Calculator, ChevronDown } from "lucide-react";
import type { CraftSimulation } from "@/lib/api";

const orbs: Record<string, [string, string]> = {
  alch: ["Сфера алхимии", "Orb of Alchemy"], transmute: ["Сфера превращения", "Orb of Transmutation"],
  aug: ["Сфера усиления", "Orb of Augmentation"], regal: ["Сфера царей", "Regal Orb"],
  exalted: ["Сфера возвышения", "Exalted Orb"], chaos: ["Сфера хаоса", "Chaos Orb"],
  annul: ["Сфера отмены", "Orb of Annulment"],
};
export function material(unit: string, ru: boolean) {
  if (orbs[unit]) return orbs[unit][ru ? 0 : 1];
  const grade = /^(greater|perfect)-(orb-of-augmentation|orb-of-transmutation|chaos-orb|regal-orb|exalted-orb)$/.exec(unit);
  if (ru && grade) {
    const type: Record<string, string> = { "orb-of-augmentation": "aug", "orb-of-transmutation": "transmute",
      "chaos-orb": "chaos", "regal-orb": "regal", "exalted-orb": "exalted" };
    return (grade[1] === "greater" ? "Большая " : "Совершенная ") + orbs[type[grade[2]]][0].toLowerCase();
  }
  const name = unit.split("-").map(w => w === "of" || w === "the" ? w : w[0].toUpperCase() + w.slice(1)).join(" ");
  if (!ru || !unit.startsWith("omen-")) return name;
  if (unit.includes("greater")) return "Предзнаменование · два свойства";
  const side = unit.includes("sinistral") ? "префикс" : "суффикс";
  const kind = unit.split("-").at(-1)!;
  const action: Record<string, string> = { erasure: "истирание", annulment: "отмена", coronation: "коронация", exaltation: "возвышение" };
  return "Предзнаменование · " + action[kind] + " · " + side;
}

export function hitFrequency(chance: number, ru: boolean) {
  if (!(chance > 0 && chance <= 0.5)) return "";
  const n = (1 / chance).toLocaleString(ru ? "ru-RU" : "en", { maximumFractionDigits: 1 });
  return ru ? `В среднем ≈ 1 попадание из ${n}` : `About 1 hit per ${n} independent attempts`;
}

const field = "w-full min-w-0 rounded border border-[#634425] bg-[#100b0b] px-2 py-1.5 text-xs text-[#f4e3cc] focus:border-[#edc580] focus:outline-none";
export default function CraftCalculator({ simulation: sim, ru }: { simulation: CraftSimulation; ru: boolean }) {
  const tr = (r: string, e: string) => ru ? r : e;
  const num = (v: number) => v.toLocaleString(ru ? "ru-RU" : "en", { maximumSignificantDigits: 3 });
  const special = sim.opportunity;
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(sim.preferred?.goal ?? special?.goal ?? sim.example?.goal ?? 0);
  const [ask, setAsk] = useState("");
  const [base, setBase] = useState("");
  const price = (s: string) => {
    const n = Number(s.trim().replace(",", "."));
    return Number.isFinite(n) && n > 0 && n < 1e10 ? n : null;
  };
  const sale = price(ask);
  const start = base.trim() ? price(base) : sim.base;
  const label = (g: CraftSimulation["goals"][number]) =>
    (g.side === "Prefix" ? tr("Префикс", "Prefix") : tr("Суффикс", "Suffix")) + " · T" + g.tier + " · " + g.label;
  const choices = sim.goals.map((goal, id) => ({ goal, id })).filter(({ goal }) =>
    label(goal).toLowerCase().includes(query.trim().toLowerCase()));
  const selected = choices.find(c => c.id === index) ?? choices[0];
  const paths = (selected?.goal.paths ?? []).map(([id, chance]) => {
    const method = sim.methods[id];
    const total = start && method.cost != null ? start + method.cost : null;
    const min = total && chance ? Math.floor(total / chance) + 1 : null;
    const ev = chance && sale && total && (method.complete || sim.estimated) ? chance * sale - total : null;
    return { ...method, id, chance, min, ev, score: ev != null ? -ev : chance && method.cost != null ? (method.cost + (start || 0)) / chance : Infinity };
  }).sort((a, b) => Number(b.ev != null) - Number(a.ev != null) || a.score - b.score || (b.chance || 0) - (a.chance || 0));
  const steps = (units: string[]) => units.map(u => material(u, ru)).join(" → ");
  return <section className="min-w-0 rounded-lg border border-[#674829] bg-[#170f0b] text-[11px] leading-snug">
    {special && <div className="space-y-1 border-b border-[#674829] p-3 text-[#ead7b7]">
      <strong className="text-[#ffce79]">{tr("Вариант по вашим продажам", "Option based on your sales")} · +{num(special.ev)} ex</strong>
      <p>{steps(sim.methods[special.method].units)} → {sim.goals[special.goal].label} · {num(special.probability * 100)}%</p>
      <p>{tr("Продажи за 24 ч", "24h sales")} · {special.wins} × ≈ {num(special.price)} ex{special.misses > 0 && (" · " + tr("другие исходы", "other outcomes") + " " + special.misses + " × ≈ " + num(special.miss) + " ex")}</p>
      <p>{tr("Рискованный сценарий. Если промах не купят, выручка будет ниже.", "Risk scenario. Unsold misses reduce this return.")}</p>
    </div>}
    {!!sim.brain_checked && <p className="px-3 pt-2 text-[#c8af97]">poe2brain · {tr("сверено тиров", "tiers matched")} {sim.brain_checked}/{sim.goals.length}</p>}
    <details className="group" open={sim.limited || undefined}>
      <summary className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2.5 text-[#ffda98]">
        <span className="flex items-center gap-2 text-xs font-semibold"><Calculator size={15}/>{tr("Калькулятор свойств", "Modifier calculator")}</span>
        <span className="flex items-center gap-1">{sim.goals.length} {tr("тиров", "tiers")}<ChevronDown size={14} className="group-open:rotate-180"/></span>
      </summary>
      <div className="space-y-2 border-t border-[#50351e] p-2.5">
        <p className="text-[#d3b99a]">ilvl {sim.item_level} · {sim.limited ? tr("Только волшебные свойства", "Magic only") : tr("Выберите точный тир свойства", "Select one exact modifier tier")}</p>
        <input className={field} aria-label={tr("Поиск свойства", "Search modifiers")} placeholder={tr("Например, здоровье или скорость", "Search by modifier")} value={query} onChange={e => { setQuery(e.target.value); setAsk(""); }}/>
        {selected ? <>
          <select className={field} aria-label={tr("Свойство и тир", "Modifier and tier")} value={selected.id} onChange={e => { setIndex(Number(e.target.value)); setAsk(""); }}>
            {choices.map(({ goal, id }) => <option key={id} value={id}>{label(goal)}</option>)}
          </select>
          <p className="break-words text-[#ffe3b4]">{label(selected.goal)} · ilvl ≥ {selected.goal.level}</p>
          {selected.goal.brain && <p className="text-[#c8af97]">poe2brain · {tr("вес", "weight")} {selected.goal.brain.weight} · {selected.goal.brain.confidence === "measured" ? tr("измеренный", "measured") : selected.goal.brain.confidence === "dat_direct" ? tr("из данных игры", "game data") : tr("оценочный", "estimated")}</p>}
          <p className="rounded border border-[#53402c] bg-[#100b0b] p-2 text-[#dec8ae]">
            {tr("Одна попытка — весь указанный путь на одном предмете. Для повторения расчёт берёт другую такую же базу. Процент показывает шанс получить выбранный тир. Число попыток — среднее, без гарантии успеха.", "One attempt runs the entire path on one item. The next starts with another equivalent base. The percentage is the chance of hitting the chosen tier. An average is no guarantee.")}
          </p>
          <div className="grid grid-cols-2 gap-2">
            <label>{tr("База, ex", "Base, ex")}<input className={field} inputMode="decimal" value={base} placeholder={sim.base ? num(sim.base) : "—"} onChange={e => setBase(e.target.value)} /></label>
            <label>{tr("При успехе, ex", "Hit price, ex")}<input className={field} inputMode="decimal" value={ask} placeholder={tr("Ваша оценка", "Your estimate")} onChange={e => setAsk(e.target.value)} /></label>
          </div>
          <div className="divide-y divide-[#4d3323]">
            {paths.map((path, i) => <div key={path.id} className="space-y-1 py-2">
              <div className="flex items-start justify-between gap-2">
                <strong className="min-w-0 break-words text-[#eed6ad]">{steps(path.units)}</strong>
                <span className="shrink-0 font-mono text-[#a6d6ff]">{path.chance != null ? (path.complete ? "" : "≈ ") + num(path.chance * 100) + "%" : tr("Нет весов", "No weights")}</span>
              </div>
              <p>{path.cost != null ? tr("Материалы на одну базу", "Materials per base") + " ≈ " + num(path.cost) + " ex" : tr("Нет курса материалов", "Missing rates")}
                {path.floor && tr(" · уровень мода от ", " · mod level ≥ ") + path.floor}</p>
              {path.chance != null && path.chance > 0 && path.chance <= .5 && (path.complete || sim.estimated) &&
                <p className="text-[#d3b99a]">{hitFrequency(path.chance,ru)}</p>}
              {path.destructive && <p className="text-rose-200">{tr("Удаляет свойство. Учитывайте потерю других модов при оценке результата.", "Removes a modifier. Allow for lost rolls when pricing the result.")}</p>}
              {path.ev != null ? <p className={path.ev > 0 ? "text-emerald-300" : "text-rose-200"}>{i === 0 && path.ev > 0 && tr("Лучший расчёт · ", "Best estimate · ")}{tr("Среднее", "Mean")} {path.ev > 0 ? "+" : ""}{num(path.ev)} ex</p>
                : path.min != null && (path.complete || sim.estimated) && <p className="text-[#e7b967]">{tr("Для прибыли с учётом промахов продать от", "Profitable hit price from")} {path.min} ex</p>}
            </div>)}
          </div>
          {paths.some(p => !p.complete) && <p className="text-[#edc580]">{sim.estimated
            ? tr("Часть весов оценочная. Шансы и прибыль приблизительны.", "Estimated weights. Odds and profit are approximate.")
            : tr("Часть весов неизвестна. Для этих путей прибыль не рассчитана.", "Some weights are missing. Profit omitted for those paths.")}</p>}
          <p className="text-[#bfab94]">{tr("Для расчёта укажите цену исходной вещи и цену продажи при успехе в ex. Здесь выручка при промахе равна нулю. Для разных путей цена успеха может отличаться. Знамение активируют до сферы.", "Enter the starting item and successful sale prices in ex. Misses return zero here. Hit prices may vary by route. Activate omens before orbs.")}</p>
        </> : <p>{tr("Нет доступных тиров. Проверьте уровень и занятые свойства.", "No matching tiers. Check level and occupied groups.")}</p>}
      </div>
    </details>
  </section>;
}
