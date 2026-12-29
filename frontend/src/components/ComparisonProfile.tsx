"use client";

import { useState } from "react";
import { API_BASE, syncLocalPoB2Build, type OverlayStateResponse } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";

type Save = { path: string; name: string; modified_at: number };

function savedAt(seconds: number, ru: boolean) {
  return new Date(seconds * 1000).toLocaleString(ru ? "ru" : "en", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

export function ProfileSummary({ state }: { state: OverlayStateResponse | null }) {
  const { lang } = useI18n();
  const ru = lang === "ru";
  const build = state?.build;
  const pin = state?.preferences.comparison_session_id;
  if (!build) return pin ? (
    <p className="mb-1 text-[11px] text-amber-300">
      {ru ? "Закреплённый профиль недоступен. Выберите персонажа." : "Pinned profile unavailable. Select a character."}
    </p>
  ) : null;
  const local = build.url.startsWith("pob2-local://");
  const saved = build.local_saved_at;
  const old = local && (!saved || Date.now() / 1000 - saved > 86400);
  const source = local ? (ru ? "Локальный PoB2" : "Local PoB2") : (ru ? "Импорт" : "Import");
  return (
    <div className="mb-1 flex flex-wrap gap-x-2 text-[11px] text-[#c1a58d]">
      <strong className="break-all text-[#dfba78]">
        {local ? build.url.slice("pob2-local://".length) : build.title}
      </strong>
      {build.level && <span>{ru ? "Ур." : "Lv."} {build.level}</span>}
      {build.weapon_set && !build.url.includes("mobalytics.gg") &&
        <span>{ru ? "Комплект" : "Weapon set"} {build.weapon_set}</span>}
      <span>{source} · {pin ? (ru ? "закреплён" : "pinned") : (ru ? "автовыбор" : "auto")}</span>
      {local && <span className={old ? "text-amber-300" : undefined}>
        {saved ? (ru ? "Сохранён " : "Saved ") + savedAt(saved, ru) : (ru ? "Дата неизвестна" : "Save time unknown")}
        {old && (ru ? " · проверьте XML" : " · check XML")}
      </span>}
      {!!build.local_changes?.length && <span className="text-amber-300">
        {ru ? "Есть локальные правки" : "Local changes"}
      </span>}
    </div>
  );
}

export function LocalProfilePicker({ onSelect }: { onSelect: (id: string) => Promise<void> }) {
  const { lang } = useI18n();
  const ru = lang === "ru";
  const [saves, setSaves] = useState<Save[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const choose = async (path?: string) => {
    setBusy(true);
    setError("");
    try {
      if (path) {
        // A new profile must never replace a guide or another character's local changes.
        const build = await syncLocalPoB2Build(null, path);
        if (!build.session) throw new Error("Missing PoB2 session");
        await onSelect(build.session.id);
        setSaves(null);
      } else {
        const res = await fetch(`${API_BASE}/api/pob/local-builds`, { cache: "no-store" });
        if (!res.ok) throw new Error(`PoB2 (${res.status})`);
        setSaves((await res.json()).builds);
      }
    } catch (e) {
      setError(errorText("err.refresh", e));
    } finally {
      setBusy(false);
    }
  };
  return <div className="mt-2 space-y-1 text-[11px]">
    <button type="button" className="text-[#dfba78] underline disabled:opacity-50" disabled={busy}
      onClick={() => saves ? setSaves(null) : void choose()}>
      {busy ? "PoB2…" : saves ? (ru ? "Закрыть" : "Close") : (ru ? "Создать профиль из XML PoB2" : "Create profile from PoB2 XML")}
    </button>
    {saves && (saves.length ? <select className="w-full rounded border border-[#362022] bg-[#090506] px-2 py-1.5"
      aria-label="PoB2 XML" value="" disabled={busy} onChange={(e) => void choose(e.target.value)}>
      <option disabled value="">{ru ? "Выберите и закрепите сохранение" : "Select and pin a save"}</option>
      {saves.map(file => <option key={file.path} value={file.path} title={file.path}>
        {file.name} · {savedAt(file.modified_at, ru)}
      </option>)}
    </select> : <p>{ru ? "Сохраните персонажа в PoB2 через Ctrl+S." : "Save your character in PoB2 with Ctrl+S."}</p>)}
    {error && <p role="alert" className="text-rose-300">{error}</p>}
  </div>;
}
