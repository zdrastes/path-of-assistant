"use client";

import { useEffect, useState } from "react";
import { ChevronRight, Store } from "lucide-react";
import { merchantRequest, MerchantState } from "@/lib/api";
import { useI18n } from "@/lib/i18n";

export default function MerchantSales({revision, initiallyOpen = false}: {revision: number; initiallyOpen?: boolean}) {
  const {lang} = useI18n();
  const tr = (ru: string, en: string) => lang === "ru" ? ru : en;
  const outcomes:Record<string,string> = {
    sold:tr("Продано за 24 ч","Sold within 24h"), late:tr("Продано позже 24 ч","Sold after 24h"),
    interval:tr("Интервал пересекает 24 ч","Interval crosses 24h"),
    gap:tr("Пропуск в истории","Observation gap"), repriced:tr("Отдельно из-за смены цены","Repriced"),
    unknown:tr("Исход за сутки неизвестен","24h outcome unknown"),
  };
  const [open, setOpen] = useState(initiallyOpen);
  const [state, setState] = useState<MerchantState>();
  const [key, setKey] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [limit, setLimit] = useState(20);
  const [queued,queue]=useState(0);
  const [copied, setCopied] = useState(false);
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!open) return;
    setNow(Date.now());
    const timer = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(timer);
  }, [open]);
  const monitor=state?.monitor;
  const blocked=monitor?.blocked && monitor.blocked>now/1000;
  const stale = (stamp?:number|null) => !!stamp && now/1000 - stamp > 1800;
  const disconnected=!!monitor && now/1000-monitor.received>720;
  const reason=(code:string)=>({
    ok:tr("Синхронизация работает","Sync active"),page:tr("Получено со страницы","Synced from page"),
    partial:tr("Неполные данные","Partial results"),limit:tr("Ограничение сайта","Site rate limit"),
    local_error:tr("Снимок отклонён локальным сервером","Local server rejected snapshot"),
    login:tr("Снова войдите на сайт торговли","Sign in to the trade site again"),account:tr("Аккаунт не совпадает","Account mismatch"),
    key:tr("Получите новый код подключения","Get a new pairing code"),league:tr("Выберите подключённую лигу","Select the paired league"),
    profile:tr("Не удалось проверить профиль","Profile unavailable"),website:tr("Сайт недоступен","Site unavailable"),
    tab:tr("Не удалось прочитать вкладку","Could not read tab"),offline:tr("Сервер был отключён","Server was offline"),
    unconfirmed:tr("Сервер не подтвердил запись","Write not confirmed"),waiting:tr("Ожидание","Waiting"),
    rows:tr("Не удалось прочитать предметы","Cannot read items"),format:tr("Изменился формат ответа","Unexpected format"),
    receipts:tr("Нет доступной истории","History unavailable")
  } as Record<string,string>)[code]??code;
  useEffect(() => {
    let ignore = false;
    if (open) merchantRequest("read").then(s => {
      if (!ignore) { setState(s); setFailed(false); if (s.paired) setKey(""); }
    }).catch(() => { if (!ignore) setFailed(true); });
    return () => {ignore = true;};
  }, [open, revision, now]);
  async function act(action: "connect" | "unlink" | "erase") {
    setBusy(true);
    setFailed(false);
    try {
      const result = await merchantRequest(action);
      setKey(result.key ?? "");
      setCopied(false);
      setConfirm(false);
      setState(await merchantRequest("read"));
    } catch {setFailed(true);}
    finally {setBusy(false);}
  }
  function duration(seconds: number | null) {
    if (seconds === null) return tr("Срок неизвестен · нет времени индексации объявления", "Duration unknown · no listing timestamp");
    const mins = Math.floor(seconds/60);
    return tr("От индексации до продажи · ≈ ", "Time from indexing to sale · ≈ ") +
      (mins < 1 ? tr("<1 мин","<1 min") :
       (mins >= 60 ? Math.floor(mins/60) + tr(" ч ", " h ") : "") + mins%60 + tr(" мин", " min"));
  }
  const stamp = (s:number) => new Date(s*1000).toLocaleString(lang, {
    day:"2-digit", month:"2-digit", hour:"2-digit", minute:"2-digit"
  });
  const button = "rounded border border-[#6b4628] bg-[#2c1c12] px-2 py-1 text-[#ebc88e] hover:bg-[#402817] disabled:opacity-50";
  return <section data-merchant className="overflow-hidden rounded-lg border border-[#594026] bg-[#1d120d]">
    <button className="flex w-full items-center gap-2 p-2 text-left font-semibold text-[#eaca91]"
      aria-expanded={open} onClick={() => {setOpen(!open); setKey(""); setConfirm(false);}}>
      <Store size={14}/>{tr("Торговец · продажи", "Merchant sales")}
      <ChevronRight className={"ml-auto " + (open ? "rotate-90" : "")} size={14}/>
    </button>
    {open && <div className="space-y-2 border-t border-[#50321d] p-2">
      {failed && <div role="alert">{tr("Нет связи с приложением", "App unavailable")}</div>}
      {state && <>
        <div className="flex flex-wrap justify-between gap-1">
          <span>{state.league}</span>
          <span>{tr("Продано", "Sold")} · {state.sales.length}</span>
        </div>
        {state.paired && <div role="status" className="rounded border border-[#50321d] bg-black/20 p-2 text-[#cbb49f]">
          <strong className={blocked||disconnected?"text-amber-300":"text-[#efce94]"}>{!monitor||disconnected?
            tr("Нет свежего сигнала от расширения","Waiting for extension heartbeat"):blocked?
            tr("Пауза сайта до ","Site cooldown until ")+stamp(monitor.blocked!):reason(monitor.status)}</strong>
          {monitor?.current&&!disconnected&&<div className="my-1">
            <button disabled={busy||!!blocked||queued>now} className={button} onClick={async()=>{
              setBusy(true);
              try{await merchantRequest("recheck");queue(Date.now()+90000);setFailed(false);}
              catch{setFailed(true);}finally{setBusy(false);}
            }}>{queued>now?tr("Запрос отправлен · с учётом пауз сайта","Queued · site limits apply"):tr("Проверить сейчас","Check now")}</button>
            {monitor.status==="login"&&<a href="https://pathofexile2.com/trade/history" target="_blank" rel="noreferrer" className="ml-2 underline">{tr("Проверить вход","Check login")} ↗</a>}
          </div>}
          {monitor?.version && <p className={monitor.current?"text-emerald-300":"text-[#efce94]"}>
            {tr("Расширение","Extension")} v{monitor.version}
            {monitor.current ? tr(" · актуально"," · up to date") : !monitor.target ? tr(" · проверка отложена"," · check deferred")
              : monitor.reload_failed ? tr(" · проверьте папку расширения"," · check extension folder")
              : monitor.target!==monitor.version ? " → v"+monitor.target : tr(" · сверка файлов"," · checking files")}
          </p>}
          {monitor?.reloaded && <p>{tr("Автообновление","Auto-reloaded")} · {stamp(monitor.reloaded)}</p>}
          {monitor?.checked && <p>{tr("Последняя попытка","Last attempt")} · {stamp(monitor.checked)}</p>}
          {monitor && !disconnected && <p>{tr("Следующая проверка","Next check")} · {monitor.next>now/1000?stamp(monitor.next):tr("ожидание ответа","pending")}</p>}
        </div>}
        {([
          [tr("Продажи","Sales"),state.synced,state.history_partial,monitor?.history_error],
          [tr("Объявления","Listings"),state.listings_at,state.listings_partial,monitor?.listing_error],
        ] as const).map(([label,at,partial,error]) => <div key={label} className="text-[#d5b17d]">
          {label} · {at ? stamp(at) : tr("ещё не загружены","not loaded yet")}
          {partial && tr(" · частично"," · partial")}
          {state.paired && stale(at) && <span className="text-amber-300">{tr(" · старше 30 мин"," · over 30 min old")}</span>}
          {error && <p className="text-amber-300">{tr("Последняя ошибка","Last error")} · {reason(error)}</p>}
        </div>)}
        {!!state.sales.length && <div className="text-[#bca693]">{tr("Известен срок от индексации", "Known time since indexing")} · {state.sales.filter(s=>s.elapsed!=null).length}/{state.sales.length}</div>}
        {state.sales.length > 0 && <div className="max-h-60 overflow-y-auto">
          {state.sales.slice(0,limit).map((s,i) =>
            <div key={i} className="border-t border-[#452d1d] py-2">
              <div className="flex items-start justify-between gap-2">
                <strong className="min-w-0 break-words text-[#f4d18a]">{s.name || s.base}</strong>
                <span className="break-all font-mono text-emerald-300">{s.amount} {s.currency}</span>
              </div>
              {s.base && s.name && s.name !== s.base && <div>{s.base}</div>}
              <div className="text-[#bca693]">{tr("Продано", "Sold")} · {stamp(s.sold)} · {s.league}</div>
              {s.indexed != null && <div className="text-[#bca693]">{tr("Объявление в поиске с", "Indexed since")} {stamp(s.indexed)}</div>}
              {s.checks?.map(c=><div key={c.at} className="text-[#bca693]">{tr("Проверка после выставления","After listing")} · {stamp(c.at)} · ≈ {Number(c.market.toFixed(3))} ex</div>)}
              {s.anchor && <div className="text-[#bca693]">
                {tr("Рынок до выставления","Market before listing")} · {Number(s.anchor.ex.toFixed(3))} ex · {stamp(s.anchor.at)}
                {s.anchor.suggested && <div>{tr("Рекомендация","Suggested")} · {s.anchor.suggested.amount} {s.anchor.suggested.currency}</div>}
              </div>}
              <div>{s.elapsed == null && s.approximate_elapsed != null
                ? tr("Возможное совпадение · ", "Possible match · ") + duration(s.approximate_elapsed)
                : s.visible && s.elapsed == null
                  ? tr("Пока доступна только строка истории", "Only the page receipt is available")
                  : duration(s.elapsed)}{s.changed && tr(" · цена менялась", " · price changed")}</div>
              {s.outcome_24 && <div className="text-[#cbb5a1]">{outcomes[s.outcome_24]}</div>}
              {(s.level != null || s.sockets != null || !!s.mods?.length) && <details>
                <summary className="cursor-pointer text-[#edc580]">{tr("Свойства предмета", "Item details")}
                  {s.level != null && " · ilvl " + s.level}
                  {s.sockets != null && " · " + tr("Гнёзда", "Sockets") + " " + s.sockets}
                </summary>
                {s.mods?.map((mod,j) => <div key={j} className="text-[#c6ccff]">{mod}</div>)}
              </details>}
              {s.first_seen != null && <div className="text-[#bca693]">{tr("Впервые замечено", "First seen")} · {stamp(s.first_seen)}</div>}
              {s.prices && s.prices.length > 1 && <details>
                <summary className="cursor-pointer text-[#edc580]">{tr("История цены", "Price history")}</summary>
                {s.prices.map((p,j) => <div key={j}>{stamp(p.at)} · {p.amount} {p.currency}</div>)}
              </details>}
            </div>)}
          {state.sales.length > limit && <button className={button} onClick={() => setLimit(limit+20)}>{tr("Ещё", "More")}</button>}
        </div>}
        {!state.paired && <p>
          {tr("Загрузите папку merchant-extension в Chrome или Edge. Войдите на сайт торговли PoE 2, откройте поиск своей лиги и вставьте код в расширение. Вкладку можно закрыть после подключения. Оставьте браузер и приложение запущенными.",
           "Load merchant-extension in Chrome or Edge. Sign in on PoE 2 trade, open league search and paste the code in the extension. You can close the tab after pairing. Keep the browser and app running.")}
        </p>}
        {key && <div className="flex gap-1">
          <input className="min-w-0 flex-1 rounded bg-black p-1" readOnly type="password" value={key}
            aria-label="Path of Assistant" onFocus={e => e.currentTarget.select()}/>
          <button className={button} onClick={async e => {
            const field = e.currentTarget.previousElementSibling as HTMLInputElement;
            try {await navigator.clipboard.writeText(key); setCopied(true);}
            catch {field.focus(); field.select();}
          }}>{copied ? tr("Скопировано","Copied") : tr("Копировать код","Copy code")}</button>
        </div>}
        <div className="flex flex-wrap gap-2">
          {!key && <button disabled={busy} className={button} onClick={() => act("connect")}>
            {state.linked ? tr("Новый код","New code") : tr("Получить код","Get code")}</button>}
          {state.linked && <button disabled={busy} className={button} onClick={() => act("unlink")}>{tr("Отключить","Disconnect")}</button>}
          {!confirm && (state.sales.length > 0 || state.synced || state.linked) &&
            <button onClick={() => setConfirm(true)}>{tr("Удалить данные","Delete data")}</button>}
        </div>
        {confirm && <div>
          {tr("Отвязать аккаунт и удалить журнал торговца?","Unlink account and delete merchant history?")}
          <div className="mt-1 flex gap-2"><button className={button} onClick={() => setConfirm(false)}>{tr("Отмена","Cancel")}</button>
          <button disabled={busy} className={button} onClick={() => act("erase")}>{tr("Удалить","Delete")}</button></div>
        </div>}
      </>}
    </div>}
  </section>;
}
