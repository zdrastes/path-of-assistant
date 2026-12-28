"use client";

import { useEffect, useRef, useState } from "react";
import { Coins, ExternalLink, Loader2 } from "lucide-react";
import { ItemPriceResult, OverlayItemValue, RollComparison, checkItemPrice } from "@/lib/api";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import { type MessageKey, errorText } from "@/lib/translate";

const VERDICTS: Record<OverlayItemValue["verdict"], { label: MessageKey; cls: string }> = {
  keep: { label: "value.keep", cls: "border-emerald-500/45 bg-emerald-500/15 text-emerald-300" },
  check: { label: "value.check", cls: "border-[#dfba78]/45 bg-[#dfba78]/15 text-[#f2d291]" },
  sell: { label: "value.sell", cls: "border-zinc-500/40 bg-zinc-500/15 text-zinc-200" },
};

interface ItemValueSectionProps {
  value: OverlayItemValue;
  /** The copied text: what the price check searches for. */
  rawText: string;
  hasSale?: boolean;
}

const modStyles = {
  top: "border-amber-400/40 bg-amber-400/[0.08] text-[#ffda86]",
  good: "border-emerald-500/35 bg-emerald-500/[0.07] text-emerald-300",
  normal: "border-[#483033] text-[#c5b6b0]",
  unknown: "border-dashed border-[#60433d] text-[#b8a59c]",
};

/** Match by the English stat line before localization, including on a cached search. */
export function ModList({ mods, comparisons = [], locStat }: {
  mods: OverlayItemValue["mods"];
  comparisons?: RollComparison[];
  locStat: (line: string) => string;
}) {
  const { t, lang } = useI18n();
  const grouped = new Set(mods.flatMap((mod) => mod.lines));
  const extra = comparisons.filter((row) => !grouped.has(row.line));
  if (!mods.length && !extra.length) return null;
  const byLine = new Map(comparisons.map((row) => [row.line, row]));
  const stat = (line: string, label: string) => {
    const row = byLine.get(line);
    return (
      <div key={line} className="flex items-start justify-between gap-1.5">
        <span className="min-w-0 break-words">{label}</span>
        {row && (
          <span data-roll className="shrink-0 font-mono text-[10.5px] tabular-nums text-[#ebd9c6]">
            {row.own === row.median ? "=" : row.own > row.median ? "↑" : "↓"} {row.median.toLocaleString(lang)}
            <span className="text-[#b29f95]"> ({row.count})</span>
          </span>
        )}
      </div>
    );
  };
  return (
    <div className="space-y-1">
      <div className="flex items-center justify-between gap-1 text-[10.5px] text-[#c7a77b]">
        <span>{t("sale.mods")}</span>
        {!!comparisons.length && <span>{t("sale.rolls")}</span>}
      </div>
      {mods.map((mod, idx) => {
        const tone = mod.tier == null ? "unknown" : mod.good && mod.fits ? mod.tier === 1 ? "top" : "good" : "normal";
        const title = mod.tier ? t("value.tier_of", { tier: mod.tier, max: mod.tiers ?? 0 }) : t("value.tier_unknown");
        return (
          <div key={idx} data-mod={tone} title={title}
               className={`flex items-start gap-1.5 rounded border-l-2 py-0.5 pl-1 pr-1.5 text-[11px] leading-snug ${modStyles[tone]}`}>
            <span className="w-6 shrink-0 text-center font-mono font-semibold">{mod.tier ? `T${mod.tier}` : "T?"}</span>
            <div className="min-w-0 flex-1">
              {mod.lines.map((line) => stat(line, locStat(line)))}
              {!mod.fits && <span className="text-[10px] italic text-[#ac9990]">{t("value.no_fit")}</span>}
            </div>
          </div>
        );
      })}
      {extra.map((row) => (
        <div key={row.line} className="px-1.5 text-[11px] text-[#d6c9bf]">
          {stat(row.line, ["DPS", "pDPS", "eDPS"].includes(row.line) ? `${row.line} · ${row.own.toLocaleString(lang)}` : locStat(row.line))}
        </div>
      ))}
    </div>
  );
}

/** Whether the copied item suits some other build: mod tiers, keep or sell, and a price on click. */
export default function ItemValueSection({ value, rawText, hasSale }: ItemValueSectionProps) {
  const { lang, t } = useI18n();
  const { locStat } = useLocalizedGameTexts([], value.mods.flatMap((m) => m.lines));
  const [price, setPrice] = useState<ItemPriceResult | null>(null);
  const [checking, setChecking] = useState(false);
  const [error, setError] = useState("");
  const currentItem = useRef(rawText);

  // Another item was copied: its price is not this one's
  useEffect(() => {
    currentItem.current = rawText;
    setPrice(null);
    setError("");
    setChecking(false);
  }, [rawText]);

  const handlePrice = async () => {
    setChecking(true);
    setError("");
    try {
      const result = await checkItemPrice(rawText);
      if (currentItem.current !== rawText) return;
      setPrice(result);
      if (result.error) setError(errorText("value.price_failed", result.message));
    } catch (err) {
      if (currentItem.current === rawText) setError(errorText("value.price_failed", err));
    } finally {
      if (currentItem.current === rawText) setChecking(false);
    }
  };

  const verdict = VERDICTS[value.verdict];
  const fits = value.fits.map((build) => t(`value.fit_${build}`)).join(", ");
  const amount = (n: number, currency: string) => `${n.toLocaleString(lang)} ${currency}`;

  return (
    <div className="rounded-lg border border-[#352022] bg-[#110809] p-2.5" data-item-value={value.verdict}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-[10.5px] font-semibold uppercase tracking-wider text-[#b7a39c]">{t("value.title")}</span>
        {!hasSale && <span className={`rounded border px-2 py-0.5 text-[11px] font-semibold ${verdict.cls}`}>{t(verdict.label)}</span>}
      </div>
      <p className="mt-1.5 text-[11.5px] leading-snug text-[#d6c9bf]">
        {t(`value.reason_${value.reason}`)}
        {fits && <span className="block text-[#c9a86a]">{t("value.suits", { builds: fits })}</span>}
      </p>

      {!hasSale && value.mods.length > 0 && (
        <div className="mt-2"><ModList mods={value.mods} locStat={locStat} /></div>
      )}

      {value.price_check && !hasSale && (
        <button
          type="button"
          onClick={handlePrice}
          disabled={checking}
          className="mt-2 inline-flex items-center gap-1.5 rounded-md border border-[#5c392a] bg-[#1b0f11] px-2.5 py-1 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78] disabled:opacity-50"
        >
          {checking ? <Loader2 className="h-3 w-3 animate-spin" /> : <Coins className="h-3 w-3" />}
          {t("value.price_button")}
        </button>
      )}
      {!hasSale && price && !price.error && (
        <div className="mt-2 text-[11.5px] leading-snug text-[#d6c9bf]" data-price>
          {price.price && price.cheapest_price ? (
            <>
              <strong className="font-mono text-[#f3cf88]">
                {t("value.price_cheapest", { price: amount(price.cheapest_price.amount, price.cheapest_price.currency) })}
              </strong>{" "}
              {t("value.price_median", {
                price: amount(price.price.median, price.price.currency),
                n: price.price.listings,
              })}
              {price.reliability?.low_confidence && (
                <span className="block text-amber-200">{t("value.price_unsure")}</span>
              )}
            </>
          ) : (
            t("value.price_none")
          )}
          <span className="block text-[10px] text-[#8a7671]">{t("value.price_note")}</span>
        </div>
      )}
      {!hasSale && error && <div className="mt-2 text-[11px] leading-snug text-rose-200">{error}</div>}
      {!hasSale && price?.url && (
        <a
          href={price.url}
          target="_blank"
          rel="noreferrer"
          className="mt-1 inline-flex items-center gap-1 text-[11px] text-[#dfba78] hover:underline"
        >
          <ExternalLink className="h-3 w-3" />
          {t("value.price_link")}
        </a>
      )}

      {value.mods.length > 0 && (
        <p className="mt-2 text-[10px] leading-snug text-[#8a7671]">{t("value.note")}</p>
      )}
    </div>
  );
}
