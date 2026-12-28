"use client";

import { useState } from "react";
import { Check, Loader2 } from "lucide-react";
import { SaleHistoryEntry, SaleOutcome, saveSaleOutcome } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

const currencies = ["exalted", "regal", "divine", "chaos", "alch", "vaal", "aug", "transmute"];

export default function SaleOutcomeEditor({ entry, onSaved }: {
  entry: SaleHistoryEntry;
  onSaved: (outcome?: SaleOutcome) => void;
}) {
  const { t } = useI18n();
  const saved = entry.outcome;
  const quote = entry.sale.market?.plans?.[entry.sale.outlook?.pick ?? "market"];
  const [status, setStatus] = useState<SaleOutcome["status"]>();
  const [amount, setAmount] = useState(String(saved?.amount ?? quote?.amount ?? ""));
  const [currency, setCurrency] = useState(saved?.currency ?? (quote && currencies.includes(quote.currency) ? quote.currency : "exalted"));
  const [hours, setHours] = useState(String(saved?.hours ?? ""));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const save = async (value?: SaleOutcome) => {
    setBusy(true);
    setError(false);
    try {
      await saveSaleOutcome(entry.at, value);
      onSaved(value);
      setStatus(undefined);
    } catch { setError(true); }
    finally { setBusy(false); }
  };
  const input = "mt-1 h-7 w-full min-w-0 rounded border border-[#634428] bg-[#100a08] px-1 text-[11px] text-[#eee0cd]";
  return (
    <form data-outcome className="space-y-2 border-t border-[#493025] bg-[#21140f] p-2" onSubmit={(e) => {
      e.preventDefault();
      if (!status || busy) return;
      void save(status === "removed" ? { status } : { status, amount: Number(amount), currency, hours: Number(hours) });
    }}>
      <div className="flex flex-wrap items-baseline justify-between gap-1">
        <strong className="text-[#e7c68f]">{t("sale.result")}</strong>
        {saved?.hours != null && <span>{t("sale.hours")} · {saved.hours}</span>}
        {saved && <button type="button" disabled={busy} onClick={() => void save()} className="underline">{t("sale.reset")}</button>}
      </div>
      <div className="flex gap-1">
        {(["sold", "unsold", "removed"] as const).map((key) => (
          <button type="button" key={key} disabled={busy} aria-pressed={(status ?? saved?.status) === key}
            onClick={() => {setStatus(key); setError(false);}}
            className="min-w-0 flex-1 rounded border border-[#654526] px-1 py-1.5 hover:bg-[#39251a] aria-pressed:border-[#dfa85e] aria-pressed:bg-[#4b301a] aria-pressed:text-[#ffe0ac]">
            {t(`sale.${key}`)}
          </button>
        ))}
      </div>
      {status && status !== "removed" && (
        <div className="grid grid-cols-3 items-end gap-1">
          <label>{t(status === "sold" ? "sale.actual" : "sale.ask")}
            <input required min="1" max="1000000000" type="number" step="1" value={amount}
              className={input} onChange={(e) => setAmount(e.target.value)} />
          </label>
          <label>{t("sale.unit")}
            <select className={input} value={currency} onChange={(e) => setCurrency(e.target.value)}>
              {currencies.map((c) => <option key={c}>{c}</option>)}
            </select>
          </label>
          <label>{t("sale.hours")}
            <input required min="0" max="87600" type="number" step="any" value={hours}
              className={input} onChange={(e) => setHours(e.target.value)} />
          </label>
        </div>
      )}
      {status && <div className="flex flex-wrap items-center justify-end gap-2">
        <button type="button" disabled={busy} onClick={() => setStatus(undefined)}>{t("common.cancel")}</button>
        <button type="submit" disabled={busy} className="inline-flex items-center gap-1 rounded border border-[#a97d43] px-2 py-1 text-[#f4d18a]">
          {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : <Check className="h-3 w-3" />}{t("sale.save")}
        </button>
      </div>}
      {error && <p role="alert" className="text-rose-300">{t("sale.save_error")}</p>}
    </form>
  );
}
