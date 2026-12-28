"use client";

import { useState } from "react";
import { CheckCircle2, ExternalLink, Loader2, LogIn } from "lucide-react";
import { finishSignIn, startSignIn } from "@/lib/api";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";

interface GoogleSignInProps {
  /** Signed in: the question that could not be answered can be sent again. */
  onSignedIn: () => void;
}

/** Shown in place of an answer when the Antigravity CLI has no Google account: open the page, paste its code. */
export default function GoogleSignIn({ onSignedIn }: GoogleSignInProps) {
  const { t, ts } = useI18n();
  const [step, setStep] = useState<"start" | "code" | "done">("start");
  const [busy, setBusy] = useState(false);
  const [url, setUrl] = useState("");
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    setBusy(true);
    setError(null);
    setCode("");
    try {
      setUrl((await startSignIn()).url);
      setStep("code");
    } catch (err) {
      setError(errorText("signin.failed", err));
    } finally {
      setBusy(false);
    }
  };

  const finish = async () => {
    if (!code.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (await finishSignIn(code)) {
        setStep("done");
        onSignedIn();
      } else {
        // The link is used up as well, so begin again
        setStep("start");
        setError(t("signin.bad_code"));
      }
    } catch (err) {
      setError(errorText("signin.failed", err));
    } finally {
      setBusy(false);
    }
  };

  const button =
    "inline-flex shrink-0 items-center gap-1.5 rounded bg-gradient-to-r from-[#8f2626] to-[#b53535] px-3 py-1.5 text-[11.5px] font-semibold text-white transition hover:brightness-110 disabled:opacity-50";

  if (step === "done") {
    return (
      <div className="mt-2.5 flex items-center gap-2 rounded-md border border-[#3f6b46] bg-[#0f1c12] px-3.5 py-3 text-xs text-[#bfe3c5]">
        <CheckCircle2 className="h-4 w-4 shrink-0" />
        {t("signin.done")}
      </div>
    );
  }

  return (
    <div className="mt-2.5 space-y-2.5 rounded-md border border-[#6b4a24] bg-[#1a1210] px-3.5 py-3 text-xs text-[#e8d9c0]">
      <div className="space-y-1">
        <div className="font-semibold text-[#f3dca4]">{t("signin.title")}</div>
        <p className="text-[11.5px] leading-relaxed text-[#c9b8a4]">
          {t(step === "code" ? "signin.code_help" : "signin.body")}
        </p>
      </div>

      {step === "code" ? (
        <>
          <form
            className="flex flex-wrap gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void finish();
            }}
          >
            <input
              autoFocus
              value={code}
              onChange={(e) => setCode(e.target.value)}
              aria-label={t("signin.code_label")}
              placeholder={t("signin.code_label")}
              autoComplete="off"
              spellCheck={false}
              className="min-w-0 flex-1 basis-48 rounded border border-[#452124] bg-[#0f090a] px-2.5 py-1.5 font-mono text-[11.5px] text-[#f0e4d6] outline-none focus:border-[#9a2c2c]"
            />
            <button type="submit" disabled={busy || !code.trim()} className={button}>
              {busy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {t("signin.finish")}
            </button>
          </form>
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-[11px] text-[#dfba78] hover:underline"
          >
            {t("signin.open_again")}
            <ExternalLink className="h-3 w-3" />
          </a>
        </>
      ) : (
        <button type="button" onClick={() => void start()} disabled={busy} className={button}>
          {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <LogIn className="h-3.5 w-3.5" />}
          {t("signin.start")}
        </button>
      )}

      {error && <p className="text-[11.5px] text-[#f08a7e]">{ts(error)}</p>}
    </div>
  );
}
