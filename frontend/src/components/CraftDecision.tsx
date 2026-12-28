"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, Coins, Hammer, PauseCircle, RefreshCw } from "lucide-react";
import type { CraftResult } from "@/lib/api";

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
  const craft = result.action === "craft" && best;
  const list = result.action === "list";
  const Icon = craft ? Hammer : list ? Coins : PauseCircle;
  const title = craft ? tr("Попробуйте одну сферу", "Try one orb") :
    list ? tr("Выставить без крафта", "List as is") : tr("Отложите предмет", "Hold the item");
  const reason = craft ? tr("Лучший средний результат среди проверенных вариантов.", "Best average among checked routes.") :
    !list ? tr("Надёжной цены продажи нет. Не тратьте валюту.", "No reliable listing price. Save your currency.") :
    !result.complete ? tr("Часть весов неизвестна или оценочная. Выгода не подтверждена.", "Incomplete or estimated weights. Profit unconfirmed.") :
    best?.ev != null && best.ev <= 0 ? tr("По доступным ценам крафт не окупается с учётом промахов.", "At available prices, crafting does not cover misses.") :
    tr("Недостаточно цен для оценки прибыли.", "Too few quotes to estimate profit.");
  const steps = craft ? [
    tr("Примените один раз", "Use once") + " · " + orbs[best.unit][ru ? 0 : 1],
    tr("Проверьте результат через Alt+E. До новой оценки остановитесь.", "Reprice with Alt+E before spending more."),
  ] : list ? [
    tr("Оставьте предмет у торговца в убежище.", "Place the item with your hideout merchant."),
    tr("Назначьте цену", "Set the price") + " · " + result.price,
  ] : [tr("Проверьте цену через Alt+E, когда торговля станет доступна.", "Check Alt+E when trade is available.")];

  return (
    <div className="space-y-2" ref={panel} data-decision={result.action}>
      <section className="overflow-hidden rounded-lg border border-[#76552f] bg-gradient-to-br from-[#2b1d0f] to-[#140e0b]">
        <div className="p-3" aria-live="polite">
          <div className="flex flex-wrap items-center justify-between gap-1.5">
            <h3 className="flex items-center gap-2 font-serif text-[15px] font-semibold leading-tight text-[#ffe0a6]">
              <Icon size={16} className="text-[#e7b967]" />{title}
            </h3>
            {result.price && <span className="font-mono text-sm font-bold text-emerald-300">
              {craft ? signed(best.ev!) : result.price}
            </span>}
          </div>
          <p className="mt-1.5 leading-snug text-[#decebb]">{reason}</p>
          <ol className="mt-2 space-y-1.5 border-t border-[#67472c]/70 pt-2">
            {steps.map((step, i) => <li key={i} className="flex items-start gap-2 leading-snug">
              <span className="shrink-0 rounded-sm border border-[#846133] px-1 font-mono text-[10px] text-[#ffce79]">{i + 1}</span>
              <span className="text-[#f6ead9]">{step}</span>
            </li>)}
          </ol>
        </div>
      </section>
      {result.routes.length > 0 && <section className="divide-y divide-[#4d3323] rounded-md border border-[#4d3323] bg-[#100b0b]">
        <header className="flex justify-between gap-2 px-3 py-1.5 text-[10px] uppercase tracking-wide text-[#d2aa70]">
          <span>{tr("Варианты", "Options")}</span><span>{tr("В среднем за попытку", "Average per attempt")}</span>
        </header>
        {result.routes.map(row => (
          <div key={row.unit} className="space-y-1 px-3 py-2">
            <div className="flex flex-wrap justify-between gap-1.5">
              <strong className="text-[#ffe1b3]">{orbs[row.unit][ru ? 0 : 1]}</strong>
              {row.ev != null ? <span className={"font-mono font-semibold " + (row.ev > 0 && result.complete ? "text-emerald-300" : row.ev < 0 ? "text-rose-300" : "text-amber-200")}>
                {signed(row.ev)}
              </span> : <span className="text-[#d5b078]">{row.issue === "rate_limited" ? tr("Лимит торговли", "Trade limit") : tr("Нет оценки", "No estimate")}</span>}
            </div>
            {row.target && <p className="break-words text-[11px] leading-snug text-[#ded2c3]">
              {row.target}{row.chance != null && <span className="whitespace-nowrap text-[#9dc9fc]"> · {num(row.chance * 100)}%</span>}
            </p>}
            <div className="flex flex-wrap gap-x-3 text-[11px] text-[#c6ab91]">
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
