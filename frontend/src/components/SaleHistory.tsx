"use client";

import { useEffect, useState } from "react";
import { ChevronRight, History, Loader2, Trash2 } from "lucide-react";
import { SaleHistoryEntry, clearSaleHistory, getSaleHistory } from "@/lib/api";
import { useI18n, useLocalizedGameTexts } from "@/lib/i18n";
import ItemSaleSection from "./ItemSaleSection";
import SaleOutcomeEditor from "./SaleOutcome";
import MerchantSales from "./MerchantSales";

function Snapshot({ entry }: { entry: SaleHistoryEntry }) {
  const { locStat } = useLocalizedGameTexts([], entry.value?.mods.flatMap((m) => m.lines) ?? []);
  return <ItemSaleSection sale={entry.sale} value={entry.value ?? undefined} locStat={locStat} />;
}

/** Fetch snapshots on opening the tab only. Opening a row never re-appraises it. */
export default function SaleHistory({ revision, workspace = false }: { revision: number; workspace?: boolean }) {
  const { t, lang } = useI18n();
  const [rows, setRows] = useState<SaleHistoryEntry[] | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [failed, setFailed] = useState(false);
  const [clearing, setClearing] = useState(false);
  const { locName } = useLocalizedGameTexts([...new Set(rows?.map((row) => row.base).filter(Boolean))], []);
  useEffect(() => {
    const controller = new AbortController();
    getSaleHistory(controller.signal).then((entries) => {
      if (!controller.signal.aborted) {
        setRows(entries);
        setFailed(false);
      }
    }).catch(() => { if (!controller.signal.aborted) setFailed(true); });
    return () => controller.abort();
  }, [revision]);

  const erase = async () => {
    setClearing(true);
    try {
      await clearSaleHistory();
      setRows([]);
      setSelected(null);
      setFailed(false);
    } catch { setFailed(true); }
    finally { setConfirm(false); setClearing(false); }
  };
  return (
    <div data-sale-history className={workspace
      ? "mx-auto max-w-3xl space-y-3 py-1 text-xs text-[#cbb5a1]"
      : "min-h-0 flex-1 space-y-2 overflow-y-auto p-3 text-[11px] text-[#cbb5a1]"}>
      <MerchantSales revision={revision} initiallyOpen={workspace} />
      <div className="flex items-center justify-between gap-2">
        <h3 className="inline-flex items-center gap-1.5 font-semibold text-[#dfba78]">
          <History className="h-4 w-4" />{t("sale.history")} · {rows?.length ?? 0}/100
        </h3>
        {!!rows?.length && !confirm && (
          <button type="button" onClick={() => setConfirm(true)} className="inline-flex items-center gap-1 rounded border border-[#533427] px-2 py-1 hover:text-rose-200">
            <Trash2 className="h-3 w-3" />{t("common.clear")}
          </button>
        )}
      </div>
      {confirm && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#6e392d] p-2">
          <span>{t("sale.erase")}</span>
          <button type="button" disabled={clearing} onClick={() => setConfirm(false)}>{t("common.cancel")}</button>
          <button type="button" disabled={clearing} onClick={erase} className="font-semibold text-rose-300">{t("common.clear")}</button>
        </div>
      )}
      {failed ? <p role="alert">{t("sale.history_error")}</p> : !rows ? <Loader2 className="h-4 w-4 animate-spin" /> :
        !rows.length && <p className="rounded border border-[#392321] p-3">{t("sale.history_empty")}</p>}
      {rows?.map((row) => {
        const { market, decision } = row.sale;
        const quote = market?.plans?.[row.sale.outlook?.pick ?? "market"];
        const unpriced = !quote && decision !== "skip";
        const open = selected === row.at;
        return (
          <div key={row.at} className="overflow-hidden rounded-lg border border-[#493025] bg-[#140c0a]">
            <button type="button" aria-expanded={open} onClick={() => setSelected(open ? null : row.at)}
                    className="flex w-full items-center gap-2 p-2.5 text-left hover:bg-[#25150d]">
              <ChevronRight className={`h-3.5 w-3.5 shrink-0 text-[#ce9d5a] ${open ? "rotate-90" : ""}`} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-xs font-semibold text-[#f4d18a]">{row.name || row.base}</div>
                {row.base && row.name !== row.base && <div className="truncate">{locName(row.base)}</div>}
                {row.outcome && <div className="text-[11px] text-[#e2bd82]">
                  {t(`sale.${row.outcome.status}`)}
                  {row.outcome.amount && ` · ${row.outcome.amount} ${row.outcome.currency}`}
                </div>}
                <div className="mt-0.5 truncate text-[10px] text-[#b8a198]">
                  {new Date(row.at * 1000).toLocaleString(lang, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })}
                  {market?.league && ` · ${market.league}`}
                </div>
              </div>
              <div className="max-w-[42%] text-right">
                {quote && <div className="font-mono font-semibold text-[#ffe0a2]">{quote.amount.toLocaleString(lang)} {quote.currency}</div>}
                <div className={decision === "list" && quote ? "text-emerald-300" : "text-[#d6c9bf]"}>{t(unpriced ? "sale.unpriced" : `sale.${decision}`)}</div>
              </div>
            </button>
            {open && <>
              <SaleOutcomeEditor entry={row} onSaved={(outcome) => setRows((current) =>
                current?.map((e) => e.at === row.at ? { ...e, outcome } : e) ?? null)} />
              <Snapshot entry={row} />
            </>}
          </div>
        );
      })}
    </div>
  );
}
