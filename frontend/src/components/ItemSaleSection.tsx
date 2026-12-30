"use client";

import { Coins, ExternalLink, Hammer, Loader2, RefreshCw } from "lucide-react";
import { ItemSale, OverlayItemValue, openTradeLink } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { priceForDisplay, usePaintTiming } from "@/lib/appraisalTimings";
import {saleSummary} from "@/lib/compactCard";
import PriceDesk from "./PriceDesk";
import EquipmentPreview from "./EquipmentPreview";
import { ModList } from "./ItemValueSection";

interface Props {
  sale?: ItemSale;
  value?: OverlayItemValue;
  locStat: (line: string) => string;
  onAppraise?: () => void;
  busy?: boolean;
  protect?: boolean;
}

function ageLabel(seconds: number, ru: boolean) {
  if (seconds < 60) return ru ? "меньше минуты" : "under a minute";
  if (seconds < 3600) return Math.floor(seconds/60) + (ru ? " мин" : " min");
  if (seconds < 86400) return Math.floor(seconds/3600) + (ru ? " ч" : " h");
  return Math.floor(seconds/86400) + (ru ? " дн." : " d");
}

/** Above the fold even when the equipment comparison pushes the sale panel out of view. */
export function VisiblePrice({sale, ru}: {sale: ItemSale; ru: boolean}) {
  const price = priceForDisplay(sale, ru);
  const summary=saleSummary(sale,ru);
  const market = sale.market;
  const limited = market?.error === "rate_limited" || market?.error === "trade_site_blocked" || market?.saved_age != null ||
    (market && "partial_limit" in market && market.partial_limit === true);
  const reason = market?.error === "translation_failed" ? "translation_failed" : limited ? "market_limit" : undefined;
  const ref = usePaintTiming<HTMLParagraphElement>(sale.timing, !!price, !!price?.refined,
    sale.pending ? undefined : price ? "final" : "no_result", reason);
  if (!price && sale.pending) return <span className="text-[#ffdb88]">{ru?"Уточняю цену…":"Checking price…"}</span>;
  return <p ref={ref} className="mt-0.5 text-[#ffdb88]" data-visible-price={price?.source}>
    {price ? <>
      <strong className="font-mono text-sm">≈ {price.amount.toLocaleString(ru ? "ru-RU" : "en", {maximumSignificantDigits: 4})} {price.currency}</strong>
      {" · "}{ru?"Шанс за 24 ч":"24h chance"} {summary.chance}
      <span className="block text-[11px] text-[#cbb5a1]">{price.source}{summary.evidence&&" · "+summary.evidence}
        {(summary.estimate||sale.refining||sale.rates_pending)&&(ru?" · ориентир":" · estimate")}</span>
    </> : reason === "translation_failed" ? (ru ? "Не удалось перевести предмет" : "Translation failed")
      : limited ? (ru ? "Лимит торговли · цены нет" : "Trade limit · no price")
      : market?.reference_issue ? <>
        {ru ? "Нет надёжной цены" : "No reliable price"}
        {market.lower_quotes && <span className="block text-[11px] text-[#cbb5a1]">
          {ru ? "Дешевле по объявлениям" : "Lower asks"} · {market.lower_quotes.min.toLocaleString(ru ? "ru-RU" : "en")}–{market.lower_quotes.max.toLocaleString(ru ? "ru-RU" : "en")} {market.lower_quotes.currency}
        </span>}
      </>
      : (ru ? "Нет оценки цены" : "No price estimate")}
  </p>;
}

export default function ItemSaleSection({ sale, value, locStat, onAppraise, busy, protect }: Props) {
  const { t, ts, lang } = useI18n();
  if (!sale) {
    return (
      <button
        type="button" onClick={onAppraise} disabled={busy}
        className="flex w-full items-center gap-2 rounded-md border border-[#67472c] bg-[#21140f] px-3 py-2 text-xs font-semibold text-[#f3cf88] hover:border-[#dfba78] disabled:opacity-50"
      >
        {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Coins className="h-4 w-4" />}
        {t("sale.title")}
        <kbd className="ml-auto font-mono text-[10px] text-[#c7a77b]">Alt+E</kbd>
      </button>
    );
  }

  const ru = lang === "ru";
  const market = sale.market;
  const model = sale.prediction;
  const reason = sale.price_reason;
  const quote = market?.quick_sale;
  const price = market?.price;
  const plans = market?.plans;
  const liquidity = market?.liquidity;
  const quick = plans?.quick;
  const single = plans?.market && !quick && !plans.patient;
  const craft = sale.craft;
  const amount = (n: number, currency: string) => `${n.toLocaleString(lang)} ${currency}`;
  const outlook = sale.outlook;
  const focus = outlook?.pick ?? "market";
  const target = plans?.[focus];
  const info = outlook?.tiers[focus];
  const personal = outlook?.personal;
  const fallback = outlook?.after && plans?.[outlook.after];
  const unpricedList = sale.decision === "list" && !target;
  const decision = unpricedList ? "check" : sale.decision;
  const tone = { list: "text-emerald-300", skip: "text-rose-300", check: "text-amber-200" }[decision];
  const headline = protect!=null && target ? t("sale.reference", { price: amount(target.amount,target.currency) })
    : target && decision !== "skip"
    ? t(decision === "list" ? "sale.list_at" : "sale.reference", { price: amount(target.amount, target.currency) })
    : reason?.local && model ? (ru ? "Ориентир ≈ " : "Estimate ≈ ") + amount(model.median, "ex")
    : market?.reference_issue ? (ru ? "Нет надёжной цены" : "No reliable price")
    : !target && price ? (ru ? "По объявлениям ≈ " : "Listings ≈ ") + amount(price.median, price.currency)
    : model && !target ? (ru ? "Предварительная оценка" : "Preliminary estimate")
    : t(decision === "check" && !sale.pending ? "sale.unpriced" : `sale.${decision}`);
  const unavailable = () => {
    if (market?.error === "price_check_disabled") return t("sale.off");
    if (market?.error === "translation_failed") {
      const note = ru ? "Поиск цены остановлен из-за перевода предмета." : "Price lookup stopped because the item translation failed.";
      return market.message ? note + " " + ts(market.message) : note;
    }
    if (market?.error === "nothing_to_search") return t("sale.no_match");
    if (market?.error) return market.message ? ts(market.message) : t("value.price_failed");
    if (market?.reference_issue === "missing_rates") return ru ? "Не все курсы известны; объявления пока нельзя сравнить." : "Not all exchange rates are known; listings cannot be compared yet.";
    if (market?.reference_issue === "weak_sellers") return ru ? "Не хватает независимых продавцов для надёжной цены." : "Too few verified independent sellers for a reliable price.";
    if (market?.reference_issue === "lower_quotes") return ru ? "Есть заметно более дешёвые аналоги. Единой надёжной цены нет." : "There are materially cheaper comparable offers. No single reliable price.";
    if (!price) return t("value.price_none");
    if (market?.reliability?.partial) return t("sale.partial");
    if (market?.reliability?.mixed_currency) return t("sale.mixed");
    if (market?.reliability?.low_confidence) return t("value.price_unsure");
    return t("sale.spread");
  };
  return (
    <section aria-live="polite" data-sale={decision} className="space-y-1.5 rounded-lg border border-[#73502b] bg-gradient-to-br from-[#25180f] to-[#10090a] px-3 py-2 text-[11.5px] leading-snug text-[#d6c9bf]">
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-1.5 font-semibold text-[#dfba78]">
          <Coins className="h-4 w-4" /> {t("sale.title")}
        </div>
        {sale.pending || busy ? (
          <span className="inline-flex items-center gap-1 text-[10.5px] text-[#d8bc91]">
            <Loader2 className="h-3 w-3 animate-spin" />{sale.refining ? (ru ? "Уточняю поиск…" : "Refining…") : t(sale.rates_pending ? "sale.rates_pending" : market ? "sale.ai_pending" : "sale.searching")}
          </span>
        ) : onAppraise ? (
          <button type="button" onClick={onAppraise} title={t("sale.retry")} aria-label={t("sale.retry")} className="rounded p-1 text-[#d8bc91] hover:bg-[#513526]">
            <RefreshCw className="h-3.5 w-3.5" />
          </button>
        ) : null}
      </div>
      <div>
        <div className="flex items-baseline justify-between gap-2">
          <strong className={`text-sm ${tone}`}>{headline}</strong>
          <span className="text-[10px] text-[#bba797]">{target || (market?.reference_issue && !reason?.local) ? (ru ? "По объявлениям" : "Listings") : t("sale.local")}</span>
        </div>
        {protect==null && !sale.ai && !unpricedList && <p className="mt-0.5">{sale.explanation || (value && t(`value.reason_${value.reason}`))}</p>}
      </div>
      {reason && !!reason.previous_ex && !!reason.ex && (
        <p className="rounded border border-[#67472c] bg-[#2b1d0f] px-2 py-1 text-[#ffdb88]">
          <strong>{amount(reason.previous_ex,"ex")} → {amount(reason.ex,"ex")}</strong>{" · "}
          {reason.local ? (ru ? "Уточнение по архиву" : "Archive revision") :
            reason.sales ? (ru ? "Учтены ваши продажи" : "Personal sales included") :
            market?.screened ? (ru ? "Отобраны близкие по свойствам вещи" : "Closer matches selected") :
            (ru ? "Уточнение по объявлениям" : "Updated from listings")}
        </p>
      )}
      {reason && !!reason.count && <p className="text-[11px] text-[#cbb5a1]">
        {ru ? "Объявлений" : "Listings"} · {reason.count}
        {!!reason.sellers && <> · {ru ? "продавцов" : "sellers"} {reason.sellers}</>}
        {!!reason.alternatives && <> · {ru ? "других баз" : "other bases"} {reason.alternatives}</>}
        {!!reason.sales && <> · {ru ? "своих продаж" : "own sales"} {reason.sales}</>}
        {reason.age != null && <> · {ageLabel(reason.age,ru)} {ru ? "назад" : "ago"}</>}
        {reason.wide && <span className="block text-amber-200">{ru ? "Большой разброс цен" : "Wide price spread"}</span>}
        {reason.weak && !reason.local && <span className="block text-amber-200">{ru ? "Мало надёжных аналогов. Считайте цену ориентиром." : "Limited evidence. Treat the price as an estimate."}</span>}
        {reason.local && <span className="block">{ru ? "Рынок пока даёт меньше надёжных данных, чем архив." : "Less reliable market evidence than in the archive."}</span>}
      </p>}
      {!!market?.incompatible && <p>{ru ? "Исключено из-за отличий умений или характеристик" : "Different skill or stats excluded"} · {market.incompatible}</p>}
      {!!market?.retry_after_seconds && <p className="text-amber-200">{ru ? "Пауза торговли на момент запроса" : "Trade cooldown at request time"} · {Math.ceil(market.retry_after_seconds/60)} {ru ? "мин" : "min"}</p>}
      {!model && !price && !sale.scout && sale.archive_status && <p className="text-[#cbb5a1]">
        {sale.archive_status === "league" ? (ru ? "Лига пока неизвестна. Цены разных лиг не смешиваются." : "League unknown. Prices from different leagues stay separate.") :
          sale.archive_status === "unavailable" ? (ru ? "Не удалось прочитать архив." : "Could not read the archive.") :
          (ru ? "В архиве недостаточно похожих объявлений." : "Not enough comparable listings in the archive.")}
      </p>}
      {sale.scout && <p className="text-[#ffdb88]">
        POE2 Scout · ≈ {amount(sale.scout.ex, "ex")} · {new Date(sale.scout.at*1000).toLocaleString(lang)}
        <span className="block text-[#cbb5a1]">{ru ? "Ориентир для уникального предмета без поправки на значения свойств." : "Unique price before roll adjustments."}</span>
      </p>}
      {model && <details open={!price || reason?.local} className="group/archive">
        <summary className="cursor-pointer text-[#dfba78]">
          {model.receipts_only?(ru?"Мои продажи · ориентир":"My sales · reference"):(ru ? "Архив объявлений" : "Listing archive")} · {model.count}
          {model.age != null && <> · {ageLabel(model.age,ru)} {ru ? "назад" : "ago"}</>}
          {model.relaxed && (ru ? " · приблизительно" : " · approximate")}
        </summary>
        <div className="rounded border border-[#584128] bg-black/25 px-2 py-1.5">
          <div className="flex flex-wrap justify-between gap-1">
            <span>{model.receipts_only?(ru?"Сделки":"Sales"):model.catboost ? "CatBoost" : ru ? "Локальный прогноз" : "Local estimate"} · {model.count} {ru ? "аналогов" : "peers"}</span>
            <strong className="font-mono text-[#ffdb88]">≈ {amount(model.median, "ex")}</strong>
          </div>
          <div className="text-[11px] text-[#cbb5a1]">
            {model.low.toLocaleString(lang)}–{amount(model.high, "ex")} · {model.receipts_only?(ru?"по моим продажам":"own sales"):(ru ? "по архиву объявлений" : "archived asks")} · {ru
              ? model.confidence === "medium" ? "средняя уверенность" : "низкая уверенность"
              : model.confidence + " confidence"}
          </div>
          {model.sales != null && <p className="text-[11px] text-[#cbb5a1]">
            {ru ? "Похожих продаж" : "Similar sales"} · {model.sales} · {ru ? "С известным исходом за 24 ч" : "Known 24h outcomes"} · {model.trials}
          </p>}
          {(model.effects.length > 0 || !!model.unknown?.length) && <details className="mt-1">
            <summary className="cursor-pointer text-[#dfba78]">{ru ? "Как свойства связаны с ценой" : "Price by modifier"}</summary>
            {model.effects.map(effect => (
              <div key={effect.stat} className="mt-1 flex justify-between gap-2">
                <span>{locStat(effect.stat)}</span>
                <span className={`shrink-0 font-mono ${effect.delta > 0 ? "text-emerald-300" : effect.delta < 0 ? "text-rose-300" : "text-stone-300"}`}>
                  {effect.delta > 0 ? "+" : ""}{amount(effect.delta, "ex")}
                </span>
              </div>
            ))}
            {!!model.unknown?.length && <p className="mt-1 text-[#cbb5a1]">
              {ru ? "Мало данных" : "Insufficient data"} · {model.unknown.map(locStat).join(" · ")}
            </p>}
            {!!model.effects.length && <p className="mt-1 text-[10px] text-[#cbb5a1]">{ru ? "Разница медиан у похожих вещей с таким свойством и без него или со слабым значением. Суммировать нельзя." : "Median differences vs. items with a missing or weaker roll. Not additive."}</p>}
          </details>}
        </div>
      </details>}
      {market && (
        <div className="space-y-1.5">
          {market.broad && <p className="text-amber-200">{ru ? "Широкая выборка. Цены объявлений не гарантируют продажу." : "Broad search. Asking prices do not guarantee a sale."}</p>}
          {market.lower_quotes && <p data-lower-quotes className="text-[#ffdb88]">
            {ru ? "Более дешёвые предложения" : "Lower-priced comparable offers"} · {market.lower_quotes.min.toLocaleString(lang)}–{amount(market.lower_quotes.max, market.lower_quotes.currency)}
            {" · "}{ru ? "Продавцов: " : "Sellers: "}{market.lower_quotes.count}{" · "}{ru ? "не цена продажи" : "not a sale price"}
          </p>}
          {!!market.refined_from && <p>{ru ? "Уточнён поиск" : "Refined search"} · {market.refined_from.toLocaleString(lang)} → {market.total?.toLocaleString(lang)}</p>}
          {!!market.screened && <p>{ru ? "Близкие по свойствам" : "Similar rolls"} · {market.reliability?.sellers ?? price?.listings ?? 0} / {market.screened}</p>}
          {outlook && (
            <div className="text-[11px] font-medium text-[#dfba78]">
              {t("sale.chance24")}{decision === "skip" && ` · ${t("sale.reference_only")}`}
            </div>
          )}
          {plans?.market ? (
            <div className="flex divide-x divide-[#624329]/70 overflow-hidden rounded-md border border-[#67472c] bg-[#100a08] text-center">
              {(["quick", "market", "patient"] as const).map((key) => {
                const plan = plans[key];
                if (!plan) return null;
                const chance = outlook?.tiers[key]?.chance;
                const active = outlook ? outlook.pick === key : key === "market";
                return (
                <div key={key} data-target={key} className={`flex min-w-0 flex-1 flex-col px-1 py-1.5 ${active ? "bg-[#382415]" : ""}`}>
                  <span className="break-words text-[10.5px] text-[#d9c1a8]">
                    {single ? t("sale.single") : t(`sale.target_${key}`)}
                    {plan.discount && <span className="ml-1 text-amber-300">−{plan.discount}%</span>}
                  </span>
                  <strong className={`mt-0.5 break-words font-mono text-[13px] leading-4 ${active ? "text-[#ffdb88]" : "text-[#f6e8d8]"}`}>
                    {amount(plan.amount, plan.currency)}
                  </strong>
                  {price && !plan.discount && plan.equivalent != null && (
                    <span data-equivalent className="mt-0.5 break-words text-[10px] tabular-nums text-[#d9c1a8]">
                      ≈ {amount(plan.equivalent, price.currency)}
                    </span>
                  )}
                  {chance && (
                    <span data-chance={chance} className={`mt-auto pt-1 text-[10.5px] font-medium ${{
                      high: "text-emerald-300", medium: "text-amber-200", low: "text-rose-300", unknown: "text-zinc-400",
                    }[chance]}`}>{t(`sale.chance_${chance}`)}
                      {outlook?.tiers[key] && <span className="block">
                        {outlook.tiers[key]?.probability != null && `≈ ${outlook.tiers[key]?.probability}% · `}
                        {outlook.tiers[key]?.revenue24 != null && <span className="block text-[#edc580]">
                          {ru?"За сутки ≈ ":"24h ≈ "}{amount(outlook.tiers[key]!.revenue24!,outlook.tiers[key]!.revenue_unit!)}
                        </span>}
                        {outlook.tiers[key]?.trials ? `${outlook.tiers[key]?.wins}/${outlook.tiers[key]?.trials} ${ru?"за 24 ч":"in 24h"}`
                          : (ru?"Нет исходов":"No outcomes")}
                      </span>}
                    </span>
                  )}
                </div>
                );
              })}
            </div>
          ) : quote && Number.isSafeInteger(quote.amount) && quote.amount > 0 ? (
            <div className="flex flex-wrap items-baseline justify-between gap-x-2">
              <span>{t("sale.quick")}</span>
              <strong className="font-mono text-lg leading-6 text-[#ffe0a2]">{amount(quote.amount, quote.currency)}</strong>
            </div>
          ) : <p className="break-words text-amber-200">{unavailable()}</p>}
          {outlook?.optimized&&<p className="text-[11px] text-[#cbb5a1]">{ru?"Выделена наибольшая ожидаемая выручка за сутки (цена × шанс).":"Highest expected 24h revenue highlighted (price × chance)."}</p>}
          {!!market?.excluded_traits&&<p>{ru?"Исключены из-за отличий встроенных свойств":"Different innate effects excluded"} · {market.excluded_traits}</p>}
          {!!market?.excluded_slots&&<p>{ru?"Меньше свободных гнёзд":"Fewer open sockets"} · {market.excluded_slots}</p>}
          {!!market?.quote_basis?.merged.length && <p className="text-[11px] text-[#cbb5a1]">
            {ru ? "Совпадающие цены объединены. Отдельная сумма в целой валюте не подтверждена."
                : "Matching tiers combined. No distinct whole-unit quote supported."}
          </p>}
          {protect!=null && sale.ai && sale.explanation && <details>
            <summary className="cursor-pointer text-[#edc580]">{t("sale.ai")}</summary>
            <p>{sale.explanation}</p>
          </details>}
          {sale.ai && protect==null && (
            <div className="border-t border-[#513822] pt-1.5">
              <strong className="text-[#edc580]">{t("sale.ai")} · {sale.destination === "vendor" && !protect
                ? (ru ? "Можно сдать обычному торговцу" : "Consider an NPC vendor")
                : sale.destination === "market" ? (ru ? "Выставить на рынок" : "List on the market")
                : (ru ? "Проверить перед продажей" : "Review before selling")}</strong>
              <p>{sale.explanation}</p>
            </div>
          )}
          {outlook && info && (
            <div data-outlook className="space-y-0.5 text-[11px] text-[#cbb5a1]">
              {outlook.reason !== "normal" && <div className="text-[#efd1a4]">{t(`sale.reason_${outlook.reason}`)}</div>}
              <div>{t("sale.cheaper", { n: info.cheaper, total: outlook.sample })}
                {outlook.compared > 0 && ` · ${t("sale.stronger", { n: info.stronger, total: outlook.compared })}`}</div>
              {outlook.dated > 0 && <div>{t("sale.older", { n: outlook.old, total: outlook.dated })}</div>}
              {personal && <div className="rounded border border-[#584128] bg-black/20 px-2 py-1 text-[#eaca91]">
                <div>{ru ? "Мои продажи в расчёте цены" : "My sales used for pricing"} · {personal.sales}
                  {personal.other_bases>0 && (ru ? " · другие базы " : " · other bases ") + personal.other_bases}</div>
                {personal.converted>0 && <div>{ru?"По историческому курсу":"Historical FX"} · {personal.converted}</div>}
                {personal.missed>0 && <div>{ru?"Не продано за сутки при близкой цене":"Missed 24h at similar prices"} · {personal.missed}</div>}
                <div>{personal.changed ? (ru?"Цена скорректирована":"Price adjusted") : (ru?"Цена без изменений":"Price unchanged")}
                  {personal.price_model && " · " + (personal.methods?.map(method => {
                    const names:Record<string,string> = {tree:"CatBoost",nearest:"аналоги",base:"база",ratio:"продажа к рынку",sales:"сделки",attributes:"свойства",adjustment:"поправка к рынку"};
                    return ru ? names[method] || method : method;
                  }).join(", ") || "CatBoost")}
                  {info.model && (ru?" · модель спроса 24 ч":" · 24h demand model")}</div>
              </div>}
              {!info.trials && <div>{lang==="ru"?"Спрос рассчитан по объявлениям. Сроков похожих продаж пока нет.":"Listing-based demand. No matching sale times yet."}</div>}
              {info.trials > 0 && <div>{outlook.imported ? (ru ? "С учётом импорта" : "Includes imports") + " · " + info.wins + "/" + info.trials : t("sale.personal", { n: info.wins, total: info.trials })}</div>}
              {outlook.horizons?.[focus] && <p>{Object.entries(outlook.horizons[focus]!).filter(([h])=>h!=="24" || !info.model).map(([h,v]) =>
                h + (ru ? " ч " : "h ") + (v.probability == null ? v.wins + "/" + v.n : "≈ " + v.probability + "%")
              ).join(" · ")}</p>}
              {fallback && <div className="text-[#f4d18a]">{t("sale.after24", { price: amount(fallback.amount, fallback.currency) })}</div>}
            </div>
          )}
          {quick?.discount && plans?.market && (
            <div data-discount className="text-[10.5px] text-[#dfba78]">
              {market?.quote_basis ? (ru ? "Ниже рынка по объявлениям" : "Lower observed ask") : t("sale.discount")}{quick.currency !== plans.market.currency && quick.equivalent != null && ` ≈ ${amount(quick.equivalent, price?.currency ?? plans.market.currency)}`}
            </div>
          )}
          {price && !plans?.market && (
            <div className="flex flex-wrap items-baseline justify-between gap-x-2 text-[11px]">
              <span>{t("sale.median", { n: price.listings })}</span>
              <span className="font-mono">{amount(price.median, price.currency)}</span>
            </div>
          )}
          {price && (
            <div data-sample className="flex flex-wrap justify-between gap-x-2 text-[10.5px] text-[#cbb5a1]">
              <span>{t("sale.sample", { n: price.listings, total: (market.total ?? price.listings) >= 10000 ? "10 000+" : market.total ?? price.listings })}</span>
              {price.min != null && price.max != null && price.min !== price.max && (
                <span className="font-mono">{market.converted && "≈ "}{price.min.toLocaleString(lang)}–{amount(price.max, price.currency)}</span>
              )}
            </div>
          )}
          {market.reliability?.sellers != null && <p className="text-[11px] text-[#cbb5a1]">
            {lang === "ru" ? "Продавцов" : "Sellers"} · {market.reliability.sellers}
            {!!market.reliability.anonymous && ` + ${market.reliability.anonymous} ${lang === "ru" ? "без имени" : "anonymous"}`}
            {!!market.reliability.duplicates && ` · ${lang === "ru" ? "исключено повторов" : "duplicates removed"} ${market.reliability.duplicates}`}
          </p>}
          {market.saved_age != null && <p className="text-[11px] text-amber-200">
            {lang === "ru" ? "Архив цен · минут назад" : "Cached prices · minutes ago"} {Math.ceil(market.saved_age / 60)}
          </p>}
          {market.similar && <p className="text-[11px] text-amber-200">
            {market.similar === "fewer" ? (lang === "ru" ? "Ориентир без одного второстепенного свойства" : "Estimate with one less modifier")
              : (lang === "ru" ? "Ориентир по близким значениям свойств" : "Estimate from nearby rolls")}
          </p>}
          {liquidity && market.saved_age == null && !market.similar && !market.broad && (
            <div data-liquidity={liquidity.level} className="flex flex-wrap items-baseline justify-between gap-x-1 text-[10.5px]">
              <span>{t("sale.liquidity")} <strong className={liquidity.level === "high" ? "text-emerald-300" : liquidity.level === "low" ? "text-amber-300" : "text-[#d6c9bf]"}>
                {t(`sale.liq_${liquidity.level}`)}
              </strong></span>
              <span className="text-[#cbb5a1]">{t(`sale.liq_${liquidity.reason}`)}</span>
            </div>
          )}
        </div>
      )}
      {sale.desk && <PriceDesk key={sale.desk.token} data={sale.desk} ru={lang==="ru"} loc={locStat} />}
      {sale.equipment && <EquipmentPreview data={sale.equipment} ru={lang === "ru"} localize={locStat} />}
      <ModList mods={value?.mods ?? []} comparisons={sale.comparisons} locStat={locStat} />
      {craft && (
        <div data-craft={craft.status} className="border-t border-[#624329]/60 pt-1.5">
          <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 text-[10.5px]">
            <span className="inline-flex items-center gap-1 font-semibold text-[#dfba78]">
              <Hammer className="h-3 w-3" />{t("sale.craft")}
            </span>
            {craft.prefixes != null && craft.suffixes != null && (
              <span className="text-[#ddc7b6]">{t("sale.open", { p: craft.prefixes, s: craft.suffixes })}</span>
            )}
          </div>
          <div className={`mt-0.5 text-[11px] ${craft.status === "promising" ? "text-emerald-300" : "text-[#d6c9bf]"}`}>
            {t(`sale.craft_${craft.status}`)}
          </div>
        </div>
      )}
      {market && (
        <div className="flex flex-wrap items-center justify-between gap-x-2 gap-y-1 text-[10.5px]">
          {market.url && (
            <a href={market.url} onClick={(e) => openTradeLink(e, market.url)} target="_blank" rel="noreferrer"
               className="inline-flex items-center gap-1 text-[11px] text-[#dfba78] hover:underline">
              <ExternalLink className="h-3 w-3" />{t("value.price_link")}
            </a>
          )}
          {market.league && <span className="text-[#bba797]">{market.league}</span>}
          {market.exchange && (
            <p data-exchange className="w-full text-[10.5px] text-[#cbb5a1]">
              {market.converted && `${t("sale.converted")} · `}1 {market.exchange.currency} ≈ {amount(market.exchange.amount, "exalted")}
              {market.quote_basis?.times[market.exchange.currency] && " · " +
                new Date(market.quote_basis.times[market.exchange.currency]*1000).toLocaleString(lang)}
            </p>
          )}
          {!market.error && <p className="w-full text-[10px] text-[#bba797]">{t("value.price_note")}</p>}
        </div>
      )}
    </section>
  );
}
