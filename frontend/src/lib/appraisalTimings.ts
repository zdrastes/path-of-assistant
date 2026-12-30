"use client";

import { useEffect, useRef } from "react";
import type { ItemSale } from "./api";

/** The native HTTP response and SSE events may arrive in either order. */
export function newerCard<T extends {sale?: ItemSale | null}>(current: T | null, incoming: T, update = false): T {
  const before = current?.sale;
  const next = incoming.sale;
  if (current && before?.journal_id && next?.journal_id) {
    if (before.journal_id === next.journal_id) {
      if ((before.revision ?? 0) > (next.revision ?? 0)) return current;
    } else if (update || (before.timing?.started_ms ?? 0) > (next.timing?.started_ms ?? Infinity)) {
      return current;
    }
  }
  return incoming;
}

export function priceForDisplay(sale: ItemSale, ru: boolean) {
  const market = sale.market;
  if (market?.reference_issue && !sale.price_reason?.local) return;
  const plan = market?.plans?.[sale.outlook?.pick ?? "market"] ?? market?.plans?.market;
  const quote = plan ?? market?.quick_sale ?? (market?.price && {
    amount: market.price.median, currency: market.price.currency,
  });
  if (!sale.price_reason?.local && quote && Number.isFinite(quote.amount) && quote.amount > 0 && quote.currency?.trim()) {
    const source = market?.saved_age != null ? (ru ? "Архив объявлений" : "Saved listings")
      : market?.broad ? (ru ? "Широкая выборка" : "Broad listings")
      : market?.similar ? (ru ? "Похожие объявления" : "Similar listings")
      : (ru ? "Объявления" : "Listings");
    return {...quote, source, refined: !sale.refining && !sale.rates_pending};
  }
  if (sale.prediction && Number.isFinite(sale.prediction.median) && sale.prediction.median > 0)
    return {amount: sale.prediction.median, currency: "ex", source: sale.prediction.exact_cache
      ? (ru ? "Архив объявлений" : "Saved listings") : (ru ? "Локальный прогноз" : "Local estimate"), refined: false};
  if (sale.scout && Number.isFinite(sale.scout.ex) && sale.scout.ex > 0)
    return {amount: sale.scout.ex, currency: "ex", source: "POE2 Scout", refined: false};
}

export type TimingStart = {
  id: string;
  key: "alt_e" | "alt_q";
  cache: "cold" | "warm";
  started_ms: number;
};
type Metric = {count: number; p50: number | null; p95: number | null};
export type TimingSummary = {runtime?:Record<string,{failed?:number;count:number;p50:number|null;p95:number|null}>;rows: (Pick<TimingStart, "key" | "cache"> & {
  count: number; first: Metric; refined: Metric; final: Metric;
  cancelled: number; no_result: number; market_limit: number; translation_failed: number; pending: number;
})[]};
type Reason = "market_limit" | "translation_failed";
type Stage = "first" | "refined" | "final" | "no_result" | "cancelled";

// Explicit allowlist for the native bridge. Never spread a command payload into a metric.
export function timingStart(raw: unknown): TimingStart | undefined {
  const t = raw as Partial<TimingStart> | null;
  if (!t || typeof t.id !== "string" || !/^[a-f0-9]{32}$/.test(t.id) ||
      (t.key !== "alt_e" && t.key !== "alt_q") || (t.cache !== "cold" && t.cache !== "warm") ||
      typeof t.started_ms !== "number" || !Number.isSafeInteger(t.started_ms)) return;
  return {id: t.id, key: t.key, cache: t.cache, started_ms: t.started_ms};
}

// Both SSE updates and re-opening a drawer can mount the same result more than once.
const sent = new Map<string, Set<Stage>>();
export function recordTiming(raw: TimingStart | undefined, stage: Stage, reason?: Reason) {
  const t = timingStart(raw);
  if (!t || new URLSearchParams(location.search).get("native") !== "1") return;
  const ms = Date.now() - t.started_ms;
  if (ms < 0 || ms > 300000) return;
  const stages = sent.get(t.id) ?? new Set<Stage>();
  if (stages.has(stage) || stages.has("cancelled") || stages.has("final") || stages.has("no_result")) return;
  stages.add(stage);
  sent.set(t.id, stages);
  if (sent.size > 256) sent.delete(sent.keys().next().value!);
  // The native overlay is always served by its own local FastAPI instance.
  void fetch("/api/overlay/timings", {
    method: "POST", headers: {"Content-Type": "application/json"}, keepalive: true,
    body: JSON.stringify({...t, stage, ms, reason}),
  }).catch(() => {});
}

/** IntersectionObserver runs after layout. Sample on the next frame, never
 * record a hidden WebView, unmounted card or element scrolled out of view. */
export function afterVisiblePaint(node: Element, painted: () => void) {
  let frame = 0;
  let visible = false;
  let disposed = false;
  const observe = () => {
    cancelAnimationFrame(frame);
    if (!visible || document.hidden || disposed) return;
    frame = requestAnimationFrame(() => {
      if (node.isConnected && !document.hidden && visible && !disposed) painted();
    });
  };
  const observer = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting && entry.intersectionRatio >= 0.5;
    observe();
  }, {threshold: 0.5});
  observer.observe(node);
  document.addEventListener("visibilitychange", observe);
  return () => {
    disposed = true;
    observer.disconnect();
    cancelAnimationFrame(frame);
    document.removeEventListener("visibilitychange", observe);
  };
}

export function usePaintTiming<T extends HTMLElement>(
  timing: TimingStart | undefined, first: boolean, refined: boolean,
  end?: "final" | "no_result", reason?: Reason, selector?: string,
) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const node = selector ? ref.current?.querySelector(selector) : ref.current;
    if (!node || !timing || (!first && !refined && !end) ||
        new URLSearchParams(location.search).get("native") !== "1") return;
    return afterVisiblePaint(node, () => {
      if (first) recordTiming(timing, "first");
      if (refined) recordTiming(timing, "refined");
      if (end) recordTiming(timing, end, reason);
    });
  }, [timing, first, refined, end, reason, selector]);
  return ref;
}
