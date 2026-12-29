"use client";

import { openTradeLink, type EquipmentSummary } from "@/lib/api";

export const labels: Record<string, [string, string]> = {
  armour: ["Броня", "Armour"], evasion_rating: ["Уклонение", "Evasion"], energy_shield: ["Энерг. щит", "Energy shield"],
  runic_ward: ["Рунический барьер", "Runic ward"], block_chance: ["Блок, %", "Block, %"], spirit: ["Дух", "Spirit"],
  total_dps: ["Урон/с", "DPS"], physical_dps: ["Физ. урон/с", "Physical DPS"], elemental_dps: ["Урон стихий/с", "Elemental DPS"],
  elemental_res: ["Сумма стихий, %", "Total ele. res., %"], chaos_res: ["Сопр. хаосу, %", "Chaos res., %"],
  sockets: ["Гнёзда", "Sockets"],
};

const effects: Record<string, string> = {
  "Immune to Curses": "Иммунитет к проклятиям",
  "+18% to Fire Resistance": "+18% к сопротивлению огню",
  "+18% to Cold Resistance": "+18% к сопротивлению холоду",
  "+18% to Lightning Resistance": "+18% к сопротивлению молнии",
  "18% increased Physical Damage": "+18% к увеличению физического урона",
  "50% increased Spell Damage": "+50% к увеличению урона чар",
};

export default function EquipmentPreview({ data, ru, craft, localize }: {
  data: EquipmentSummary; ru: boolean; craft?: boolean; localize?: (s: string) => string;
}) {
  const { own, minimum, medians, implicit, alternative, rune, forge } = data;
  const stat = (s: string) => ru ? effects[s] || localize?.(s) || s : s;
  const keys = Object.keys(labels).filter(k => own[k] != null);
  const title = (k: string) => labels[k]?.[ru ? 0 : 1] || k;
  const num = (n?: number) => n == null ? "—" : n.toLocaleString(ru ? "ru" : "en", {maximumFractionDigits: 3});
  const price = (n: number) => num(n) + " ex";
  const link = (url?: string | null) => url && (
    <a className="block text-[#e8bd73] underline underline-offset-2" href={url} onClick={e => openTradeLink(e, url)}
       target="_blank" rel="noreferrer">{ru ? "Проверить такие вещи на торговле" : "Check these on Trade"} ↗</a>
  );
  if (!keys.length && !implicit.length && !rune && !forge) return null;
  return <section className="my-2 space-y-1.5 rounded-md border border-[#533924] bg-black/20 p-2 text-xs leading-relaxed text-[#e4d7c8]">
    {implicit.map(s => <div key={s} className="text-[#f6ce83]">{ru ? "Собственное" : "Implicit"} · {stat(s)}</div>)}
    {keys.length > 0 && <details open={!craft}>
      <summary className="cursor-pointer font-semibold text-[#ebc88e]">{ru ? "Сравнение с рынком" : "Market comparison"}</summary>
      <table className="mt-1 w-full text-right tabular-nums">
        <thead className="text-[11px] text-[#c8ac89]"><tr>
          <th className="text-left">{ru ? "Параметр" : "Stat"}</th><th>{ru ? "Вещь" : "Item"}</th>
          <th>{ru ? "Поиск от" : "Min"}</th><th>{ru ? "Медиана" : "Median"}</th>
        </tr></thead>
        <tbody>{keys.map(k => <tr key={k}>
          <td className="text-left">{title(k)}</td><td className="text-[#ffdf9a]">{num(own[k])}</td>
          <td>{num(minimum[k])}</td><td>{num(medians[k])}</td>
        </tr>)}</tbody>
      </table>
      {alternative && <p>{ru ? "Другая база в выборке" : "Other base in sample"} · {alternative.base} ≈ {price(alternative.price)}</p>}
    </details>}
    {data.empty != null && <p>{ru ? "Свободно гнёзд по тексту" : "Empty sockets from text"} · {data.empty}/{own.sockets}</p>}
    {rune && <details open={craft}>
      <summary className="cursor-pointer text-[#edc789]">{ru ? "Одна руна" : "One rune"} · {stat(rune.effect)}</summary>
      <p>{rune.name} · {ru ? "ур." : "lvl"} {rune.level}{rune.cost != null && " ≈ " + price(rune.cost)}</p>
      {rune.target != null && <p>{ru ? "Сумма сопротивлений стихиям после" : "New elemental resistance total"} · {rune.target}%</p>}
      {rune.break_even != null && <p>{ru ? "Окупится при продаже дороже" : "Breaks even above"} {price(rune.break_even)}</p>}
      {rune.margin != null && rune.median != null
        ? <p>{ru ? "Медиана объявлений" : "Median asking price"} ({rune.count}) ≈ {price(rune.median)} · {ru ? "разница за вычетом руны" : "spread after rune"} {rune.margin > 0 ? "+" : ""}{price(rune.margin)}</p>
        : <p>{ru ? "Нет надёжной оценки доплаты. Пока оставьте гнездо пустым." : "No reliable premium. Leave the socket open for now."}</p>}
      {link(rune.url)}
    </details>}
    {forge && <details open={craft}>
      <summary className="cursor-pointer text-[#edc789]">{ru ? "Наковальня · изменение базы" : "Anvil · base changes"}</summary>
      <p>{forge.base}</p>
      {Object.entries(forge.changes).map(([k, [a,b]]) => <div key={k}>{title(k)} · {a} → {b}</div>)}
      <p>{ru ? "Без модов и качества. Проверьте рецепт и итог в игре до ковки." : "Before mods and quality. Verify the recipe and preview in game."}</p>
      {link(forge.url)}
    </details>}
    {(rune || forge) && <p className="text-[11px] text-[#c8ac89]">{ru ? "Улучшения не входят в цену вещи. Объявления не гарантируют продажу." : "Upgrades excluded from item value. Listings are not sales."}</p>}
  </section>;
}
