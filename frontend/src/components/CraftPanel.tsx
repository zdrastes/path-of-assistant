"use client";

import { useEffect, useRef, useState } from "react";
import { recordTiming, timingStart, usePaintTiming, type TimingStart } from "@/lib/appraisalTimings";
import { Hammer, Loader2, Pencil, Square, X } from "lucide-react";
import { API_BASE, streamChat, type CraftResult, type CraftSpec, type MobalyticsItem } from "@/lib/api";
import CraftDecision from "./CraftDecision";
import { material } from "./CraftCalculator";
import { useI18n } from "@/lib/i18n";
import MarkdownRenderer from "./MarkdownRenderer";

type Attempt = { id: string; before: CraftResult; added: string[]; lost: string[]; saved?: boolean };

function StepReview({ attempt, card, ru, done }: { attempt: Attempt; card: CraftResult; ru: boolean; done: () => void }) {
  const { before, added, lost } = attempt;
  const t = (a: string,b: string) => ru ? a : b;
  const sim = before.simulator;
  const steps = new Map<string, number>();
  for (const route of before.routes) if (route.cost) steps.set(route.unit, route.cost);
  for (const method of sim?.methods ?? []) {
    if (method.cost && method.units.filter(u => !u.startsWith("omen-")).length === 1)
      steps.set(method.units.join("+"), method.cost);
  }
  const route = sim?.preferred && sim.methods[sim.preferred.method].units;
  const first = route?.slice(0,route.findIndex(u => !u.startsWith("omen-"))+1).join("+");
  const unit = first && steps.has(first) ? first : [...steps.keys()][0] || "";
  const [chosen,select] = useState(unit);
  const [cost,setCost] = useState(String(steps.get(unit) ?? ""));
  const [status,setStatus] = useState("");
  const ex = Number(cost.replace(",","."));
  async function save() {
    setStatus("busy");
    try {
      const r = await fetch(API_BASE + "/api/economy/cost", { method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({ id: attempt.id, item:before.source?.budget_key, league: before.league, base: before.source?.base, material: chosen || "manual", ex,
          output: card.source?.level && /^(normal|magic|rare)$/i.test(card.source.rarity) ? {
            signature:card.source.signature, level:card.source.level, rarity:card.source.rarity.toLowerCase(), mods:card.source.mods.slice(0,20),
            baseline:before.simulator?.base && before.simulator.base>0 ? before.simulator.base : undefined
          } : undefined }) });
      if (!r.ok) throw Error();
      window.dispatchEvent(new Event("wallet-update"));
      done();
    } catch { setStatus("error"); }
  }
  return <section className="space-y-1 rounded border border-[#634423] bg-[#19100b] p-2 text-xs">
    <strong className="text-[#edc580]">{t("База совпадает. Это та же вещь?", "Same base. Is this your previous item?")}</strong>
    {added.map((s,i) => <p key={"a"+i} className="text-emerald-300">+ {s}</p>)}
    {lost.map((s,i) => <p key={"l"+i} className="text-rose-300">− {s}</p>)}
    <p className="text-[#bca693]">{t("Если подтвердить расход, приложение сопоставит результат с продажей по базе, уровню и свойствам.","Saving the expense allows matching by base, level and rolls.")}</p>
    <p>{card.action === "craft" ? t("Есть следующий шаг. Проверьте расчёт ниже.","Next step available. Check the estimate below.") : t("Остановитесь. Продолжение пока не окупается или не оценено.","Stop. Further profit is negative or unknown.")}</p>
    {before.simulator?.base != null && card.simulator?.base != null && ex>0 && <p className="text-[#edc580]">
      {t("Изменение оценки за вычетом расхода","Estimated change after cost")} · {(card.simulator.base-before.simulator.base-ex).toLocaleString(ru?"ru-RU":"en",{maximumFractionDigits:3,signDisplay:"always"})} ex
    </p>}
    {attempt.saved ? <p className="text-emerald-300">{t("Расход учтён","Expense saved")}</p> :
      <div className="flex flex-wrap items-center gap-1">
        <select className="max-w-full rounded bg-[#342117] p-1" aria-label={t("Материал","Material")} value={chosen}
          onChange={e => {select(e.target.value); setCost(String(steps.get(e.target.value) ?? ""));}}>
          {[...steps.keys()].map(k => <option key={k} value={k}>{k.split("+").map(u => material(u,ru)).join(" + ")}</option>)}
          <option value="">{t("Другие материалы","Other materials")}</option>
        </select>
        <input aria-label={t("Затраты в ex","Cost in ex")} className="w-16 rounded bg-[#342117] p-1" value={cost} onChange={e => setCost(e.target.value)} inputMode="decimal" /> ex
        <button className="rounded border border-[#805321] px-2 py-1 text-[#edc580] disabled:opacity-50" onClick={save} disabled={status === "busy" || !(ex > 0 && ex < 1e10)}>{t("Учесть расход","Record cost")}</button>
        {status === "error" && <span>{t("Не удалось сохранить","Save failed")}</span>}
      </div>}
  </section>;
}

const blank = { mode: "new" as CraftSpec["mode"], goal: "", item: "", budget: "" };

// Keep an in-flight plan alive when the drawer closes or the player switches tabs.
export function useCraftPlan(profile: string) {
  const { lang } = useI18n();
  const [form, setForm] = useState(blank);
  const [answer, setAnswer] = useState("");
  const [result, setResult] = useState<(CraftResult & { retryAt: number }) | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(true);
  const [detailed, setDetailed] = useState(false);
  const [cached, setCached] = useState(false);
  const [timing, setTiming] = useState<TimingStart>();
  const [status, setStatus] = useState<"translation_failed" | "suggestion">();
  const active = useRef<AbortController | null>(null);
  const previousProfile = useRef(profile);
  const previous = useRef<CraftResult | null>(null);
  const [attempt,setAttempt] = useState<Attempt | null>(null);
  const ru = lang === "ru";

  useEffect(() => () => {
    active.current?.abort();
    active.current = null;
  }, []);

  useEffect(() => {
    if (previousProfile.current === profile) return;
    previousProfile.current = profile;
    previous.current = null;
    setAttempt(null);
    // Resale requests send no build or session. A late HUD load must not cancel Alt+Q.
    if (form.mode === "profit") return;
    active.current?.abort();
    active.current = null;
    setForm(blank);
    setResult(null);
    setAnswer("");
    setError("");
    setBusy(false);
    setEditing(true);
  }, [profile, form.mode]);

  const ready = Boolean(form.item.trim() || (form.mode === "new" && form.goal.trim()));
  function forSale(item: string, rawTiming?: unknown) {
    const start = timingStart(rawTiming);
    if (!item.trim() || item.length > 12000) {
      recordTiming(start, "no_result");
      return;
    }
    if (active.current) recordTiming(timing, "cancelled");
    active.current?.abort();
    active.current = null;
    const next = { ...blank, mode: "profit" as const, item };
    setForm(next);
    void generate(null, null, false, next, start);
  }
  async function generate(session: string | null, build: Record<string, unknown> | null, full = false, input = form, start?: TimingStart) {
    if ((!ready && !input.item.trim()) || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setTiming(start);
    setStatus(undefined);
    setDetailed(full);
    setCached(false);
    setBusy(true);
    setResult(null);
    setAnswer("");
    setError("");
    setEditing(false);
    const profit = input.mode === "profit";
    const goal = profit ? (ru ? "Крафт для продажи" : "Craft for resale") : input.goal.trim() || (input.mode === "new"
      ? (ru ? "Повторить ключевые свойства образца" : "Match the key properties of the example")
      : (ru ? "Выбрать полезное улучшение для моего билда" : "Find a useful upgrade for my build"));
    let text = "";
    let finished = false;
    try {
      await streamChat([{ role: "user", content: goal }], "auto", "wiki_only", (event) => {
        if (controller.signal.aborted) return;
        if (event.type === "meta" && event.route_reason === "craft_cache") {
          setCached(true);
        } else if (event.type === "token") {
          if (profit && "craft_status" in event &&
              (event.craft_status === "translation_failed" || event.craft_status === "suggestion")) {
            setStatus(event.craft_status);
          }
          if (profit && event.craft_result) {
            const card = event.craft_result;
            if (!card.preview) {
              const before = previous.current;
              const a = before?.source, b = card.source;
              if (before && a?.base && b && a.base === b.base && a.level && a.level === b.level &&
                  before.league && before.league === card.league) {
                const added = b.mods.filter(s => !a.mods.includes(s));
                const lost = a.mods.filter(s => !b.mods.includes(s));
                if (added.length || lost.length || a.rarity !== b.rarity)
                  setAttempt({ id: crypto.randomUUID(), before, added, lost });
                else setAttempt(null);
              } else setAttempt(null);
              previous.current = card;
            }
            setResult({ ...event.craft_result, retryAt: Date.now() + event.craft_result.retry * 1000 });
          }
          text += event.text;
          setAnswer(text);
        } else if (event.type === "error") {
          finished = true;
          setError(event.message);
        } else if (event.type === "done" && text.trim()) finished = true;
      }, controller.signal, profit ? null : session, undefined, profit ? null : build, undefined, undefined,
      { mode: input.mode, item: input.item.trim(), budget: profit ? "" : input.budget.trim(), language: lang, detailed: full });
      if (!finished && !controller.signal.aborted) {
        setError(ru ? "Ответ прервался. Запросите план ещё раз." : "Incomplete response. Try again.");
      }
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e));
    } finally {
      if (active.current === controller) {
        active.current = null;
        setBusy(false);
      }
    }
  }

  function stop() {
    recordTiming(timing, "cancelled");
    active.current?.abort();
    active.current = null;
    setBusy(false);
    setError(ru ? "Расчёт остановлен. План неполный." : "Stopped. This plan is incomplete.");
  }

  function recorded(id: string) {
    setAttempt(a => a && a.id === id ? { ...a, saved: true } : a);
  }
  return { timing, status, attempt, recorded, form, setForm, ready, busy, answer, result, error, editing, setEditing, detailed, cached, generate, stop, forSale };
}

function itemDescription(item: MobalyticsItem) {
  return [item.slot_label || item.slot, item.name, item.base_type, item.rarity,
    ...(item.stats ?? []), ...(item.modifiers ?? []), ...(item.runes ?? [])].filter(Boolean).join("\n");
}

type Props = {
  plan: ReturnType<typeof useCraftPlan>;
  session: string | null;
  build: Record<string, unknown> | null;
  items?: MobalyticsItem[];
  compared?: string;
};

const field = "w-full min-w-0 rounded border border-[#523527] bg-[#0e090a] px-2.5 py-2 text-xs leading-relaxed text-[#f3e9dc] outline-none placeholder:text-[#998681] focus:border-[#d4a255]";
const small = "inline-flex items-center gap-1 rounded border border-[#634425] bg-[#231509] px-2 py-1 text-[11px] text-[#edc580] hover:border-[#d4a255]";

export default function CraftPanel({ plan, session, build, items = [], compared }: Props) {
  const { lang, t } = useI18n();
  const ru = lang === "ru";
  const { form, setForm, busy, ready, editing, answer, error } = plan;
  const profit = form.mode === "profit";
  const improve = form.mode !== "new";
  const itemLabel = improve ? (ru ? "Ваш предмет" : "Your item") : (ru ? "Образец · необязательно" : "Reference item · optional");
  const change = (patch: Partial<typeof form>) => setForm(prev => ({ ...prev, ...patch }));
  const tooLong = form.item.length > 12000;
  const card = plan.result;
  const limited = card && (card.retry > 0 || card.saved_age != null || card.focus?.error === "rate_limited" ||
    ("market_limit" in card && card.market_limit === true));
  const visible = usePaintTiming<HTMLElement>(
    profit && !editing ? plan.timing : undefined, !!card || plan.status === "suggestion", false,
    busy ? undefined : card && !card.preview && !error ? "final" : "no_result",
    plan.status === "translation_failed" ? "translation_failed" : limited ? "market_limit" : undefined,
    error ? '[role="alert"]' : card?.preview ? "[data-craft-example]" : card
      ? "[data-decision] > section > strong, [data-decision] h3" : "[data-craft-answer]",
  );
  return (
    <section ref={visible} className="mx-auto w-full max-w-2xl space-y-3 pb-3 text-xs text-[#e2d4c9]">
      <div className="rounded-lg border border-[#604024] bg-gradient-to-br from-[#24170e] to-[#100a0b] p-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="flex items-center gap-2 font-serif text-base font-semibold text-[#edc580]">
            <Hammer className="h-4 w-4" />{profit ? (ru ? "Крафт для продажи" : "Craft for resale") : (ru ? "План крафта" : "Crafting plan")}
          </h2>
          {busy ? (
            <button type="button" className={small} onClick={plan.stop}><Square size={11} />{ru ? "Стоп" : "Stop"}</button>
          ) : !editing ? (
            <button type="button" className={small} onClick={() => plan.setEditing(true)}><Pencil size={12} />{ru ? "Изменить" : "Edit"}</button>
          ) : (
            <button type="button" className="text-[11px] text-[#c5aa91] hover:underline" onClick={() => setForm(blank)}>{ru ? "Очистить" : "Reset"}</button>
          )}
        </div>
        {editing ? (
          <form className="mt-3 space-y-3" onSubmit={e => {
            e.preventDefault();
            if (!tooLong) void plan.generate(session, build);
          }}>
            <div className="grid grid-cols-3 rounded border border-[#624329] bg-[#100a0b]">
              {(["new", "improve", "profit"] as const).map(mode => (
                <button key={mode} type="button" aria-pressed={mode === form.mode} onClick={() => change({ mode })}
                  className="rounded py-2 font-medium text-[#c9b2a1] aria-pressed:bg-[#432a13] aria-pressed:text-[#ffdb94]">
                  {mode === "profit" ? (ru ? "На продажу" : "Resale") : mode === "new" ? (ru ? "С нуля" : "From scratch") : (ru ? "Улучшить вещь" : "Improve item")}
                </button>
              ))}
            </div>
            {profit ? <p className="text-[#d6bb92]">{ru ? "В игре наведите курсор на предмет и нажмите Alt+Q. Или вставьте его описание ниже." : "Hover an item in game and press Alt+Q, or paste its text below."}</p> : <label className="block space-y-1.5">
              <span>{ru ? "Что хотите получить?" : "What do you want to craft?"}</span>
              <textarea rows={2} className={field} maxLength={1500} value={form.goal} onChange={e => change({ goal: e.target.value })}
                placeholder={improve ? (ru ? "Сохранить здоровье и добавить защиту от огня" : "Keep life and add fire resistance")
                  : (ru ? "Например, сапоги с 30% скорости, здоровьем и двумя сопротивлениями" : "Boots with 30% movement speed, life and two resistances")} />
            </label>}
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-1">
                <span>{itemLabel}</span>
                {form.item && <button type="button" className="text-[#cfab85]" aria-label={ru ? "Убрать предмет" : "Remove item"} onClick={() => change({ item: "" })}><X size={15} /></button>}
              </div>
              <div className="flex flex-wrap gap-1.5">
                {compared && <button type="button" className={small} onClick={() => change({ item: compared })}>{ru ? "Из сравнения" : "From comparison"}</button>}
              {!profit && items.length > 0 && (
                  <select className={small + " min-w-0 max-w-full flex-1 truncate"} aria-label={t("nav.equipment")} value=""
                    onChange={e => { if (e.target.value) change({ item: itemDescription(items[Number(e.target.value)]) }); }}>
                    <option value="" disabled>{ru ? "Из экипировки…" : "From equipment…"}</option>
                    {items.map((it, i) => <option key={i} value={i}>{it.slot_label || it.slot} · {it.name || it.base_type}</option>)}
                  </select>
                )}
              </div>
              <textarea aria-label={itemLabel} rows={form.item ? 5 : 2} className={field} value={form.item}
                onChange={e => change({ item: e.target.value })}
                placeholder={ru ? "Ctrl+C на предмете в игре, затем Ctrl+V сюда" : "Ctrl+C on an item in game, then Ctrl+V here"} />
              {tooLong && <p role="alert">{ru ? "Вставьте один предмет до 12 000 символов." : "Paste one item up to 12,000 characters."}</p>}
            </div>
            {!profit && <label className="block space-y-1.5">
              <span>{ru ? "Бюджет и материалы · необязательно" : "Budget and materials · optional"}</span>
              <input className={field} maxLength={120} value={form.budget} onChange={e => change({ budget: e.target.value })}
                placeholder={ru ? "Например, до 20 ex, есть 3 эссенции" : "Up to 20 ex, 3 essences on hand"} />
            </label>}
            <div className="flex flex-wrap gap-2">
              <button type="submit" disabled={!ready || tooLong} className="flex flex-1 items-center justify-center gap-2 whitespace-nowrap rounded border border-[#c89446] bg-[#472a11] px-3 py-2 font-semibold text-[#ffe0a2] hover:bg-[#573718] disabled:cursor-not-allowed disabled:opacity-50">
                <Hammer size={14} />{profit ? (ru ? "Проверить выгоду" : "Check profit") : (ru ? "Быстрый план" : "Quick plan")}
              </button>
              {!profit && <button type="button" className={small + " justify-center py-2 disabled:opacity-50"} disabled={!ready || tooLong}
                onClick={() => void plan.generate(session, build, true)}>
                {ru ? "Подробная проверка" : "Detailed check"}
              </button>}
            </div>
          </form>
        ) : profit ? (
          <details className="mt-2"><summary className="cursor-pointer break-words text-[#ffe0ac]">{form.item.split(/\r?\n--------/)[0].split(/\r?\n/).slice(-2).join(" · ")}</summary>
            <pre className="mt-2 whitespace-pre-wrap break-words font-sans text-[#cfb9a2]">{form.item}</pre></details>
        ) : (
          <p className="mt-2 line-clamp-3 break-words text-[#dbc2a6]">{[form.goal || (improve ? (ru ? "Улучшить вещь" : "Improve item") : (ru ? "По образцу" : "Match example")), form.budget].filter(Boolean).join(" · ")}</p>
        )}
      </div>
      {!editing && profit && plan.attempt && plan.result?.source && !busy &&
        <StepReview key={plan.attempt.id} attempt={plan.attempt} card={plan.result} ru={ru} done={() => plan.recorded(plan.attempt!.id)} />}
      {!editing && busy && !plan.result && <div role="status" className="flex items-center gap-2 text-[#edc580]"><Loader2 size={14} className="animate-spin" />{profit ? (ru ? "Проверяю аналоги, курсы и доступные свойства…" : "Checking listings, rates and possible rolls…") : plan.detailed
        ? (ru ? "ИИ проверяет механику и источники…" : "Checking mechanics and sources…")
        : (ru ? "ИИ составляет быстрый план…" : "Preparing quick plan…")}</div>}
      {!editing && plan.cached && <p className="text-[11px] text-[#c5aa91]">{ru ? "План из памяти · не старше 10 минут" : "Cached plan · up to 10 minutes old"}</p>}
      {!editing && error && <p role="alert" className="break-words text-rose-300">{error}</p>}
      {!editing && answer && (profit && plan.result ? (
        <CraftDecision result={plan.result} ru={ru} busy={busy} onRetry={() => plan.forSale(form.item)}>
          <MarkdownRenderer content={answer} />
        </CraftDecision>
      ) : <div data-craft-answer className="max-w-full overflow-x-auto break-words rounded border border-[#49321e] bg-[#120c0d] p-3"><MarkdownRenderer content={answer} /></div>)}
      {!editing && !busy && !plan.detailed && !profit && <button type="button" className={small + " py-2"} onClick={() => void plan.generate(session, build, true)}>
        {ru ? "Подробная проверка" : "Detailed check"}
      </button>}
      {(!profit || !plan.result) && <p className="text-[11px] leading-relaxed text-[#b49c90]">{ru ? "ИИ может ошибиться. Перед тратой валюты сверьте эффект с описанием в игре." : "AI can make mistakes. Check in-game effects before spending currency."}</p>}
    </section>
  );
}
