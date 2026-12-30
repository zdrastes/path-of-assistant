"use client";

import {useWallet} from "./WalletPanel";
import {allowance} from "@/lib/wallet";
import {TrackItem,useChains} from "./CraftHistory";
import CraftAlternatives from "./CraftAlternatives";
import RouteTree from "./RouteTree";
import {CraftReview, Risk} from "./CraftReview";
import AbyssPanel from "./AbyssPanel";
import EquipmentPreview from "./EquipmentPreview";
import { Trend } from "./Economy";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, Coins, Hammer, PauseCircle, RefreshCw } from "lucide-react";
import type { CraftResult } from "@/lib/api";
import CraftCalculator, { hitFrequency, material } from "./CraftCalculator";
import SpecialCraftPanel from "./SpecialCraftPanel";

const orbs = {
  transmute: ["Сфера превращения", "Orb of Transmutation"],
  alch: ["Сфера алхимии", "Orb of Alchemy"],
  aug: ["Сфера усиления", "Orb of Augmentation"],
  regal: ["Сфера царей", "Regal Orb"],
  exalted: ["Сфера возвышения", "Exalted Orb"],
};

type Props = {
  result: CraftResult & { retryAt: number };
  ru: boolean;
  busy: boolean;
  onRetry: () => void;
  children: ReactNode;
};

export default function CraftDecision({ result, ru, busy, onRetry, children }: Props) {
  const tr = (r: string, en: string) => ru ? r : en;
  const num = (n: number) => n.toLocaleString(ru ? "ru-RU" : "en", { maximumSignificantDigits: 3 });
  const signed = (n: number) => (n > 0 ? "+" : "") + num(n) + " ex";
  const [now, setNow] = useState(Date.now);
  const panel = useRef<HTMLDivElement>(null);
  const wallet=useWallet(true,result.league);
  const tracking=useChains(result,wallet,!busy&&!result.preview);
  const chain=tracking.current;
  const compared=!!result.alternatives?.rows.length;
  const seconds = Math.max(0, Math.ceil((result.retryAt - now) / 1000));
  useEffect(() => {
    panel.current?.closest("[data-craft-scroll]")?.scrollTo({ top: 0 });
  }, [result]);
  useEffect(() => {
    if (result.retryAt <= Date.now()) return;
    const id = setInterval(() => {
      setNow(Date.now());
      if (Date.now() >= result.retryAt) clearInterval(id);
    }, 1000);
    return () => clearInterval(id);
  }, [result.retryAt]);

  const best = result.routes[0];
  const suggested = result.simulator?.preferred;
  const omen = (prefix: boolean) => prefix
    ? tr("Предзнаменование истирания левши", "Omen of Sinistral Erasure")
    : tr("Предзнаменование истирания правши", "Omen of Dextral Erasure");
  const chaos = tr("Сфера хаоса", "Chaos Orb");
  const replace = result.price && result.replacements?.flatMap(row => [
    { row, directed: true, ev: row.ev ?? 0 }, { row, directed: false, ev: row.plain_ev ?? 0 },
  ]).filter(r => r.row.complete && !r.row.strong && r.ev > (suggested?.ev ?? (result.action === "craft" ? best?.ev ?? 0 : 0)))
    .sort((a, b) => b.ev - a.ev)[0];
  const projected = !replace && suggested && result.simulator;
  const craft = !replace && !projected && result.action === "craft" && (best?.ev??0)>0 && (result.complete || result.estimated) && best;
  const priced = result.simulator?.ranked?.length || (best?.ev != null && result.complete);
  const list = result.action === "list" && !!result.price && (!!priced || result.demand==="high" || result.demand==="medium");
  const vendor = result.action === "vendor";
  const saved = result.saved_age != null;
  const minutes = Math.floor((result.saved_age ?? 0) / 60);
  const age = minutes < 1 ? tr("меньше минуты", "under a minute")
    : minutes < 60 ? tr(`${minutes} мин`, `${minutes} min`)
    : tr(`${Math.floor(minutes / 60)} ч ${minutes % 60} мин`, `${Math.floor(minutes / 60)}h ${minutes % 60}m`);
  const sim = result.simulator;
  const treeWins=sim?.tree&&"ev" in sim.tree&&sim.tree.ev>Math.max(0,replace?replace.ev:0,suggested?.ev??0,craft?best.ev??0:0);
  const sample = sim?.example;
  const example = !vendor && !craft && !projected && !replace && !sim?.ranked?.length && (result.preview || (sim && sample && {
    label: sim.goals[sample.goal].label, tier: sim.goals[sample.goal].tier,
    unit: sim.methods[sample.method].units[0], complete: sim.methods[sample.method].complete,
    probability: sample.probability,
  }));
  const cost = sim && sample && sim.methods[sample.method].cost;
  const transmute = example && (example.unit === "transmute" || example.unit.endsWith("-orb-of-transmutation"));
  const probability = example ? example.probability : null;
  const target = example && (
    <div className="space-y-1 rounded border border-[#67472c] bg-[#100b0b] px-2.5 py-2" data-craft-example>
      <div className="flex items-center justify-between gap-2 font-semibold text-[#ffe0a6]">
        <span>1 × {material(example.unit, ru)}</span>
        {cost != null && <span className="shrink-0 font-mono">{tr("Расход", "Cost")} ≈ {num(cost)} ex</span>}
      </div>
      <p className="text-[11px] leading-snug text-[#d3b99a]">{transmute
        ? tr("Одна сфера превращает один белый предмет в синий с одним случайным свойством. Для повтора нужен другой такой же белый предмет.", "One orb turns one normal item into a magic item with one random modifier. Repeating requires another equivalent normal item.")
        : tr("Одна попытка — одно применение указанного материала к предмету в его текущем состоянии.", "One attempt uses this material once on the item in its current state.")}</p>
      <div className="leading-snug text-[#f6ead9]">{tr("Цель","Target")} · T{example.tier} · {example.label}</div>
      <div className="text-[11px] text-[#edc580]">
        {example.probability == null ? tr("Шанс неизвестен", "Unknown chance")
          : tr("Шанс этого тира", "Chance of this tier") + " · " + num(example.probability * 100) + "%"}
        {!example.complete && (result.estimated ? tr(" · оценочные веса", " · estimated weights") : tr(" · неполные веса", " · incomplete weights"))}
      </div>
      {probability != null && probability > 0 && probability <= .5 && (example.complete || result.estimated) &&
        <p className="text-[11px] text-[#cbb8a4]">{hitFrequency(probability, ru)}. {tr("Гарантии нет. Не повторяйте до успеха.", "Success is not guaranteed. Do not chase the roll.")}</p>}
      {!!sim?.base && cost != null && (example.complete || result.estimated) && example.probability != null && example.probability > 0 &&
        <div className="text-[11px] text-[#cbb8a4]">
          {tr("Для окупаемости при нулевой цене промаха", "Break-even if misses are worthless")} ≈ {num((sim.base + cost) / example.probability)} ex
        </div>}
    </div>
  );
  if (result.preview) return (
    <section className="space-y-2 rounded-lg border border-[#76552f] bg-[#1a100b] p-3" role="status">
      <h3 className="font-serif text-[15px] text-[#ffe0a6]">{tr("Пример расчёта · пока не тратьте валюту", "Example only · hold off on spending")}</h3>
      {target}
      <p className="text-xs text-[#decebb]">{busy ? tr("Проверяю цены и окупаемость…", "Checking prices and profit…")
        : tr("Цены недоступны. Прибыль не подтверждена.", "Prices unavailable. Profit unverified.")}</p>
      {!busy && <button className="text-[#edc580]" onClick={onRetry}>{tr("Повторить", "Retry")}</button>}
    </section>
  );
  const Icon = replace || craft || projected ? Hammer : list ? Coins : PauseCircle;
  const blocked = result.review?.methods.every(m=>m.state==="blocked");

  const check=!!(treeWins||replace||projected||craft);
  const risk=treeWins&&sim?.tree&&"ev" in sim.tree?sim.tree.risk:replace?(replace.directed?replace.row.risk:replace.row.plain_risk):suggested?.risk??(craft?best.risk:undefined);
  const budget=wallet&&wallet.league===result.league?allowance(wallet,tracking.current?.id??result.source?.budget_key,risk):null;
  const limit=budget?.left!=null&&(!chain||(!chain.pending&&chain.cost!=null&&budget.spent===chain.cost))?budget.left:null;
  const stop=check&&(limit==null||budget?.decision!=="within");
  const title = stop ? tr("Пока не тратьте валюту","Hold off on spending") : blocked ? tr("Крафт недоступен","Crafting blocked") :
    saved && (replace || projected || craft) ? tr("По сохранённым ценам крафт выгоден", "Profitable at saved prices") :
    vendor ? tr("Можно сдать обычному торговцу", "Consider selling to an NPC") :
    replace ? tr("Рассмотрите замену", "Consider replacement") :
    projected ? tr("Лучший крафт для продажи", "Best craft for resale") :
    craft ? tr("Попробуйте одну сферу", "Try one orb") :
    list ? tr("Выставить без крафта", "List as is") : tr("Пока не крафтить", "Hold off on crafting");
  const reason = blocked ? tr("Проверьте ограничения ниже. Валюту не тратьте.","Check restrictions below before spending.") :
    vendor ? tr("Низкий спрос за сутки даже по нижней цене, сильных свойств не найдено.", "Weak 24h demand even at the low end, no strong rolls found.") :
    replace ? tr("Возможна прибыль при потере всей стоимости на промахах. Удаление случайное.", "Positive estimate even with worthless misses. Removal is random.") :
    projected && suggested ? projected.goals[suggested.goal].label + (suggested.other == null ? "" : " + " + projected.goals[suggested.other].label) + " · " + num(suggested.probability * 100) + "% · ≈ " + num(suggested.price) + " ex " +
      tr("при успехе", "on hit") + " · " + suggested.peers + (suggested.wins ? tr(" продаж", " sales") : tr(" объявл.", " listings")) :
    craft ? tr("Лучший из оценённых вариантов", "Best priced option") + " · " + orbs[best.unit][ru ? 0 : 1]
      + (best.target ? " · " + best.target : "") + (best.count ? " · " + best.count + tr(" объявл.", " listings") : "") :
    sim?.ranked?.length && sim.ranked[0].ev <= 0 ? tr("По оценённым исходам окупаемость не подтверждена.", "Priced outcomes do not establish a profit.") :
    !list && result.focus?.error ? (seconds > 0 ? tr("Лимит торговли. Сохранённых цен недостаточно.", "Trade limit. Too few cached prices.") : tr("Не удалось проверить цену после крафта.", "Could not check the crafted price.")) :
    !list && result.focus && result.price ? tr("Проверено объявлений по цели", "Listings checked for target") + " · " + result.focus.count +
      tr(". Для расчёта нужны три сопоставимые цены, веса и курс материалов.", ". Need three comparable prices, weights and material costs.") :
    !list && result.demand === "low" ? tr("Низкий спрос за сутки. Проверьте цену и свойства перед продажей.", "Low 24h demand. Recheck price and rolls before selling.") :
    !list && example ? tr("Пока нет данных, что продажа покроет стоимость предмета, материалов и неудач.", "No evidence yet that sales cover the starting item, materials and misses.") :
    !list ? tr("Надёжной цены продажи нет. Не тратьте валюту.", "No reliable listing price. Save your currency.") :
    !result.complete ? tr("Часть весов неизвестна или оценочная. Выгода не подтверждена.", "Incomplete or estimated weights. Profit unconfirmed.") :
    best?.ev != null && best.ev <= 0 ? tr("По доступным ценам крафт не окупается с учётом промахов.", "At available prices, crafting does not cover misses.") :
    tr("Недостаточно цен для оценки прибыли.", "Too few quotes to estimate profit.");
  const steps = vendor ? [tr("Если вещь не нужна вашему герою, проверьте предложение NPC за золото. Продажа вручную.", "If you don't need it, check the NPC gold offer. Sell manually.")] : replace ? [
    tr("Проверьте риск ниже. Можно потерять другой мод.", "Check the risk below. You may lose another mod."),
    ...(replace.directed ? [tr("Активируйте в инвентаре", "Activate in inventory") + " · " + omen(replace.row.side === "Prefix")] : []),
    tr("Если риск приемлем, примените один раз", "If acceptable, use once") + " · " + chaos,
    tr("Снова нажмите Alt+Q для пересчёта.", "Press Alt+Q again to reassess."),
  ] : projected && suggested ? [
    ...projected.methods[suggested.method].units.slice(0, projected.methods[suggested.method].units.findIndex(u => !u.startsWith("omen-")) + 1).map(unit => (unit.startsWith("omen-") ? tr("Активируйте", "Activate") : tr("Примените один раз", "Use once")) + " · " + material(unit, ru)),
    tr("После первого шага остановитесь и нажмите Alt+Q. Продолжайте только при положительной прибавке с учётом следующей траты.", "Stop after step one and press Alt+Q. Continue only if the next step adds value after costs."),
  ] : craft ? [
    tr("Примените один раз", "Use once") + " · " + orbs[best.unit][ru ? 0 : 1],
    tr("Оцените результат через Alt+E. Перед следующей тратой нажмите Alt+Q.", "Reprice with Alt+E. Press Alt+Q before spending again."),
  ] : list ? [
    tr("Оставьте предмет у торговца в убежище.", "Place the item with your hideout merchant."),
    tr("Назначьте цену", "Set the price") + " · " + result.price,
  ] : [
    tr("Оставьте предмет как есть. Наведите на него курсор и нажмите Alt+E для оценки продажи.", "Keep the item unchanged. Hover it and press Alt+E to check its sale price."),
    seconds > 0 ? tr("Дождитесь окончания лимита и нажмите «Обновить цены».", "Wait for the cooldown and refresh quotes.")
      : tr("Чтобы ещё раз проверить выгоду, нажмите «Обновить цены». Валюта не расходуется.", "Refresh quotes to check profitability again. This consumes no currency."),
  ];

  return (
    <div className="space-y-2" ref={panel} data-decision={treeWins ? "craft" : replace ? "replace" : projected ? "craft" : !list && result.action === "list" ? "hold" : result.action}>
      <CraftAlternatives result={result} ru={ru} left={limit} free={budget?.free??null}/>
      {compared&&budget&&<p className="text-xs">{tr("Свободно","Free")} {num(budget.free)} ex · {tr("Остаток лимита 20%","Remaining 20% limit")} {limit==null?"—":num(limit)+" ex"}</p>}
      {!compared&&check&&<div className={"rounded border border-[#604225] p-2 text-xs "+(stop?"text-amber-200":"text-emerald-200")}>
        <strong>{budget?.decision==="within"?tr("В пределах лимита","Within limit"):budget?.decision==="limit"?tr("Риск выше лимита","Risk exceeds limit"):budget?.decision==="funds"?tr("Не хватает на материалы","Insufficient funds"):tr("Риск или баланс не подтверждён","Risk or funds unconfirmed")}</strong>
        {budget&&<p>{tr("Свободно","Free")} {num(budget.free)} ex · {tr("Остаток лимита 20%","Remaining 20% limit")} {budget.left==null?"—":num(budget.left)+" ex"}</p>}
        {risk&&<p>{tr("Под риском","At risk")} {num(risk.exposure)} ex · {tr("Материалы до","Materials up to")} {num(Math.max(risk.cost,risk.exposure-risk.base))} ex</p>}
        {!!budget?.spent&&<p>{tr("Расходы по этой базе и уровню","Spent for this base and level")} {num(budget.spent)} ex</p>}
        {stop&&<p>{tr("Ниже только расчёт. Проверьте остаток в сундуке.","Preview only. Verify stash balance.")}</p>}
      </div>}
      {result.market_limit && !saved && <p className="text-xs text-amber-200">{tr("Лимит торговли. Свежие цены недоступны.","Trade limit. Live prices unavailable.")}</p>}
      {result.outcomes?.length ? <details className="rounded border border-[#594026] p-2 text-xs">
        <summary className="cursor-pointer text-[#edc580]">{tr("Мои продажи после крафта на этой базе","My crafted sales on this base")} · {result.outcomes.length}</summary>
        {result.outcomes.map((o,i)=><div key={i} className="mt-1">{o.material} · {o.revenue.toFixed(2)} ex · {o.hours} {tr("ч","h")}
          <div>{tr("Расход","Cost")} {o.cost} ex · {o.profit==null?tr("Цена до крафта неизвестна","Starting value unknown"):tr("Разница с оценкой до крафта","Net vs starting estimate")+" "+o.profit+" ex"}</div></div>)}
        <p>{tr("Только сопоставленные продажи. Неудачные попытки без продажи сюда не входят.","Matched sales only. Unsold attempts excluded.")}</p>
      </details>:null}
      {!compared&&treeWins&&<RouteTree key={JSON.stringify(result.source)} sim={sim} ru={ru}/>}
      {!compared&&treeWins&&saved&&<p className="text-xs text-amber-200">{tr("Проверьте сохранённые цены перед крафтом","Verify saved prices before crafting")} · {age}</p>}
      {!compared&&!treeWins&&<section className="overflow-hidden rounded-lg border border-[#76552f] bg-gradient-to-br from-[#2b1d0f] to-[#140e0b]">
        <div className="p-3" aria-live="polite">
          {saved && <div className="mb-2 border-b border-[#67472c] pb-2 text-[11px] leading-snug text-[#edc580]" data-saved-quotes>
            <p>{tr("Лимит торговли · сохранённые цены", "Trade limit · saved prices")} · {age}</p>
            {result.saved_rates && <p>{tr("Курсы валют тоже из кэша.", "Exchange rates are cached too.")}</p>}
            <p>{tr("Прогноз предварительный. Перед тратой валюты обновите цены.", "Estimate only. Refresh prices before spending.")}</p>
          </div>}
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <h3 className="flex items-center gap-2 font-serif text-[15px] font-semibold leading-tight text-[#ffe0a6]">
              <Icon size={16} className="text-[#e7b967]" />{title}
            </h3>
            {result.price && !vendor && <span className="font-mono text-sm font-bold text-emerald-300">
              {replace ? signed(replace.ev) : suggested ? signed(suggested.ev) : craft ? signed(best.ev!) : tr("Как есть · ", "As is · ") + result.price}
            </span>}
          </div>
          {!list && !vendor && !craft && !projected && !replace &&
            <p className="mt-1 text-[11px] font-semibold text-[#ffce79]">{tr("Расход сейчас · 0 сфер", "Spend now · 0 orbs")}</p>}
          {(replace || projected || craft) && <p className="mt-1 text-[11px] text-[#edc580]">
            {tr("Средняя прибыль за попытку с учётом промахов", "Average profit per attempt including misses")}
            {result.price && <> · {tr("без крафта", "as is")} {result.price}</>}
            {projected && suggested && <> · {tr("материалы", "materials")} ≈ {num(projected.methods[suggested.method].cost!)} ex</>}
          </p>}
          {projected && suggested && <p className="text-[11px] text-[#d7bea2]">
            {tr("В расчёте один проход", "One full attempt")} · {projected.methods[suggested.method].units.map(unit=>material(unit,ru)).join(" → ")}
            {" · "}{tr("Выручка при промахе", "Assumed resale on miss")} ≈ {num(suggested.miss ?? 0)} ex
          </p>}
          {result.estimated && !replace && <p className="mt-1 text-[11px] text-[#edc580]">{tr("Часть весов оценочная. Расчёт предварительный.", "Estimated weights. Provisional calculation.")}</p>}
          <p className="mt-1.5 leading-snug text-[#decebb]">{reason}</p>
          <Risk ru={ru} data={replace ? (replace.directed?replace.row.risk:replace.row.plain_risk) : suggested?.risk ?? (craft?best.risk:undefined)} />
          {!replace && (suggested?.profit_chance ?? best?.profit_chance) != null &&
            <p className="mt-1 text-[11px] text-[#a8cef2]">{tr("Шанс выйти в плюс по оценённым исходам", "Chance of gain on priced outcomes")} ≈ {num((suggested?.profit_chance ?? best?.profit_chance ?? 0)*100)}%</p>}
          {sim?.window && <p className="text-[11px] text-[#64fff5]">{tr("Белая база для этого пути", "Normal base for this route")} · ilvl {sim.window.low}–{sim.window.high}</p>}
          <Trend data={result.trend} ru={ru} />
          {!!result.archive_age && <p className="text-amber-300">{tr("Цены результата из архива, минут назад", "Outcome prices from archive, minutes ago")} · {Math.ceil(result.archive_age/60)}</p>}
          {result.demand && <p className="mt-1 text-[11px] text-[#edc580]">{tr("Спрос за 24 часа", "24h demand")} · {ru ? ({ high: "высокий", medium: "средний", low: "низкий", unknown: "мало данных" })[result.demand] : result.demand}</p>}
          {saved && (replace || projected || craft || list) && <p className="mt-2 text-[11px] text-[#edc580]">
            {tr("Если цены подтвердятся", "If prices are confirmed")}
          </p>}
          <ol className="mt-2 space-y-1.5 border-t border-[#67472c]/70 pt-2">
            {(stop?[tr("Сначала сверьте капитал и резерв в разделе «Сундук». Не применяйте сферы до проверки.","Verify funds and reserve in Stash before spending.")]:blocked?steps.slice(0,1):steps).map((step, i) => <li key={i} className="flex items-start gap-2 leading-snug">
              <span className="shrink-0 rounded-sm border border-[#846133] px-1 font-mono text-[10px] text-[#ffce79]">{i + 1}</span>
              <span className="text-[#f6ead9]">{step}</span>
            </li>)}
          </ol>
          {target && <details className="mt-2 border-t border-[#67472c]/70 pt-2" data-example-help>
            <summary className="cursor-pointer text-[12px] font-semibold text-[#edc580]">
              {tr("Только пример · как читать расчёт", "Example only · how to read the estimate")}
              {probability != null && " · " + num(probability * 100) + "%"}
            </summary>
            <div className="mt-2">{target}</div>
          </details>}
        </div>
      </section>}
      <CraftReview result={result} ru={ru}/>
      {sim && !!sim.ranked?.length && <section className="space-y-1 text-[11px]">
        <h4 className="px-3 py-1.5 text-[#edc580]">{tr("Маршруты · в среднем за попытку", "Routes · average per attempt")}</h4>
        {sim.ranked.map((row,i) => <details key={row.method} open={i===0 && !!row.outcomes?.length} className="rounded border border-[#57402a] bg-[#140e0b] px-2 py-1.5">
          <summary className="cursor-pointer text-[#edc580]">
            <span className={row.ev>0?"float-right text-emerald-300":"float-right text-amber-200"}>{signed(row.ev)}</span>
            {sim.methods[row.method].units.map(u=>material(u,ru)).join(" → ")}
          </summary>
          <p>{tr("Расход на путь", "Route cost")} ≈ {num(sim.methods[row.method].cost ?? 0)} ex</p>
          <Risk data={row.risk} ru={ru}/>
          {row.profit_chance != null && row.coverage != null && <>
            <p className="text-[#a8cef2]">{tr("Шанс выйти в плюс по ценам объявлений", "Chance of gain at asking prices")} ≈ {num(row.profit_chance*100)}%</p>
            <p>{tr("Оценено исходов по вероятности", "Priced probability mass")} · {num(row.coverage*100)}%</p>
            {row.outcomes?.slice(0,6).map(o=><p key={o.goal+"-"+o.other} className="mt-1 leading-snug">
              {sim.goals[o.goal].label}{o.other!=null && " + "+sim.goals[o.other].label} · {num(o.probability*100)}% · ≈ {num(o.price)} ex
            </p>)}
            {row.coverage<.99999 && <p className="mt-1 text-[#cbb5a1]">{tr("Остальные исходы учтены с нулевой выручкой. Шанс продажи за сутки рассчитывается отдельно.", "Unpriced outcomes count as zero. A 24h sale is a separate estimate.")}</p>}
          </>}
          {!row.outcomes && <p>{sim.goals[row.goal].label}{row.other!=null && " + "+sim.goals[row.other].label} · {num(row.probability*100)}% · ≈ {num(row.price)} ex</p>}
        </details>)}
      </section>}
      {!busy&&<TrackItem control={tracking} ru={ru}/>}
      {!compared&&sim?.tree&&!treeWins&&<RouteTree key={JSON.stringify(result.source)} sim={sim} ru={ru}/>}
      {result.abyss && <AbyssPanel key={JSON.stringify(result.abyss.mods)+result.source?.base} data={result.abyss} ru={ru} />}
      {result.equipment && <EquipmentPreview data={result.equipment} ru={ru} craft />}
      {result.simulator && <CraftCalculator simulation={result.simulator} ru={ru} />}
      {result.special && <SpecialCraftPanel data={result.special} ru={ru} />}
      {result.slots && !!result.replacements?.length && <section className="divide-y divide-[#4d3323] rounded-md border border-[#4d3323] bg-[#100b0b]">
        <div className="space-y-1 px-3 py-2">
          <h4 className="font-semibold text-[#ffdb99]">{tr("Замена свойств", "Replace a modifier")}</h4>
          <div className="flex flex-wrap gap-x-4 text-[11px] text-[#edd3ad]">
            <span>{tr("Префиксы", "Prefixes")} · {3 - result.slots.prefixes}/3</span>
            <span>{tr("Суффиксы", "Suffixes")} · {3 - result.slots.suffixes}/3</span>
          </div>
          <p className="text-[11px] leading-snug text-[#cbb8a4]">{tr("Сфера хаоса снимает случайное свойство и добавляет новое. Предзнаменование ограничивает только снятие.", "Chaos removes a random modifier and adds a new one. The omen restricts removal only.")}</p>
        </div>
        {result.replacements.map(row => {
          const prefix = row.side === "Prefix";
          return <div key={row.side} className="space-y-1.5 px-3 py-2 text-[11px] leading-snug">
            <div className="flex flex-wrap items-baseline justify-between gap-1">
              <strong className="text-[13px] text-[#ffe1b3]">{prefix ? tr("Снять префикс", "Remove prefix") : tr("Снять суффикс", "Remove suffix")}</strong>
              <span className="text-emerald-200">{prefix ? tr("Суффиксы сохранятся", "Keep suffixes") : tr("Префиксы сохранятся", "Keep prefixes")}</span>
            </div>
            <p className="text-[#efc179]">{omen(prefix)} + {chaos}{row.cost != null ? " ≈ " + (row.divines ? num(row.divines) + " div" : num(row.cost) + " ex") : tr(" · нет курса", " · no rate")}</p>
            <p className="text-[#e7d8c6]">{tr("Снять именно это свойство", "Remove this exact modifier")} · <b>1/{row.count}</b><br/>{row.remove}</p>
            {row.strong && <p className="text-rose-300">{tr("На этой стороне все свойства сильные.", "All modifiers on this side are strong.")}</p>}
            {!!row.risks.length && <p className="text-rose-200">{tr("Вместо него можно потерять", "Could lose instead")} · {row.risks.join(" · ")}</p>}
            {row.target && row.chance != null && <p className="text-[#a8cef2]">{tr("Снять и получить", "Remove and roll")} {row.target} · {row.complete ? "" : "≈ "}{num(row.chance * 100)}%</p>}
            {row.minimum && <p>{tr("Чтобы окупить одну попытку, продать от", "To cover one attempt, sell from")} {row.minimum}</p>}
            {row.ev != null && <p>{tr("Среднее с предзнаменованием", "Average with omen")} · {signed(row.ev)}</p>}
            <details>
              <summary className="cursor-pointer text-[#dab98b]">{tr("Без предзнаменования", "Without omen")} · 1/{row.all_count}{row.plain_cost != null && " · " + num(row.plain_cost) + " ex"}</summary>
              <p className="mt-1 text-rose-200">{tr("Рискуете и префиксами, и суффиксами.", "Both prefixes and suffixes are at risk.")}</p>
              {row.plain_chance != null && <p>{tr("Снять и получить цель", "Remove and hit target")} ≈ {num(row.plain_chance * 100)}%</p>}
              {row.plain_ev != null && <p>{tr("В среднем", "Average")} · {signed(row.plain_ev)}</p>}
            </details>
            <p className="text-[#bda88f]">{!row.complete ? tr("Веса неполные или оценочные. Прибыль не подтверждена.", "Incomplete or estimated weights. Profit unconfirmed.") :
              row.price == null ? tr("Недостаточно данных для оценки прибыли.", "Insufficient data to price the outcome.") :
              tr("При успехе", "On hit") + " ≈ " + num(row.price) + " ex · " + row.peers + tr(" объявл.", " listings")}</p>
          </div>;
        })}
        <p className="px-3 py-2 text-[10.5px] text-[#bda88f]">{tr("Модель предполагает равный шанс снятия каждого доступного свойства. В расчёте промахи дают 0 выручки.", "Assumes equally likely removals. Misses have zero resale value in the estimate.")}</p>
      </section>}
      {result.routes.length > 0 && <section className="divide-y divide-[#4d3323] rounded-md border border-[#4d3323] bg-[#100b0b]">
        <header className="flex justify-between gap-2 px-3 py-1.5 text-[10px] uppercase tracking-wide text-[#d2aa70]">
          <span>{tr("Варианты", "Options")}</span><span>{tr("В среднем за попытку", "Average per attempt")}</span>
        </header>
        {result.routes.map(row => (
          <div key={row.unit} className="space-y-1 px-3 py-2">
            <div className="flex flex-wrap justify-between gap-1.5">
              <strong className="text-[#ffe1b3]">{orbs[row.unit][ru ? 0 : 1]}</strong>
              {row.ev != null && (result.complete || result.estimated) ? <span className={"font-mono font-semibold " + (row.ev > 0 && result.complete ? "text-emerald-300" : row.ev < 0 ? "text-rose-300" : "text-amber-200")}>
                {signed(row.ev)}
              </span> : <span className="text-[#d5b078]">{row.issue === "rate_limited" ? tr("Лимит торговли", "Trade limit") : tr("Нет оценки", "No estimate")}</span>}
            </div>
            <Risk data={row.risk} ru={ru}/>
            {row.target && <p className="break-words text-[11px] leading-snug text-[#ded2c3]">
              {row.target}{row.chance != null && <span className="whitespace-nowrap text-[#9dc9fc]"> · {num(row.chance * 100)}%</span>}
            </p>}
            <div className="flex flex-wrap gap-x-3 text-[11px] text-[#c6ab91]">
              {row.profit_chance!=null && (result.complete || result.estimated) && <span>{tr("Шанс плюса по ценам объявлений", "Gain at asking prices")} ≈ {num(row.profit_chance*100)}%</span>}
              {row.cost != null && <span>{tr("Сфера", "Orb")} ≈ {num(row.cost)} ex</span>}
              {row.net != null && <span>{tr("При успехе", "On hit")} {signed(row.net)}</span>}
            </div>
          </div>
        ))}
      </section>}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[11px] text-[#bcaa95]">{result.evidence}</span>
        <button type="button" disabled={busy || seconds > 0} onClick={onRetry}
          className="inline-flex items-center gap-1 rounded border border-[#634425] bg-[#231509] px-2 py-1 text-[11px] text-[#edc580] hover:border-[#d4a255] disabled:opacity-70">
          <RefreshCw size={11} />{seconds ? tr(`Повтор через ${seconds} с`, `Retry in ${seconds}s`) : tr("Обновить цены", "Refresh quotes")}
        </button>
      </div>
      <details className="group rounded border border-[#49321e] bg-[#120c0d]">
        <summary className="flex cursor-pointer items-center justify-between px-3 py-2 text-[#edc580]">
          {tr("Подробный расчёт", "Calculation details")}<ChevronDown size={14} className="group-open:rotate-180" />
        </summary>
        <div className="overflow-x-auto break-words border-t border-[#49321e] p-3">{children}</div>
      </details>
      <p className="text-[10.5px] leading-snug text-[#bda88f]">{tr("Цены взяты из объявлений. Продажа за 24 часа не гарантирована.", "Based on asking prices. A sale within 24 hours is not guaranteed.")}</p>
    </div>
  );
}
