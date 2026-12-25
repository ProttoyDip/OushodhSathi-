"use client";

import { LoaderCircle, RotateCw } from "lucide-react";
import { usePathname } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { wakeServer } from "@/lib/api";
import { cx, num } from "@/lib/format";
import { buttonStyles } from "./Chrome";

const USUAL_S = 60; // a cold start usually takes about this long: the bar fills over it, then waits

// pages that are empty until the API answers get the whole screen; the rest stay readable under a small note
const NEEDS_API = /^\/(p|passport|review|admin|library|family)(\/|$)/;

/**
 * Shown while the hosted API wakes from sleep (lib/api.ts wakeServer). The page keeps waiting and loads by
 * itself; after two minutes without an answer it offers "Try again".
 */
export function ServerWaking() {
  const t = useTranslations("common");
  const locale = useLocale();
  const full = NEEDS_API.test(usePathname());
  const [state, setState] = useState<"awake" | "waking" | "asleep">("awake");
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const on = { "api:waking": () => setState("waking"), "api:awake": () => setState("awake"), "api:asleep": () => setState("asleep") };
    for (const [name, fn] of Object.entries(on)) window.addEventListener(name, fn);
    return () => { for (const [name, fn] of Object.entries(on)) window.removeEventListener(name, fn); };
  }, []);
  useEffect(() => {
    if (state !== "waking") return;
    const from = Date.now();
    setSeconds(0);
    const id = setInterval(() => setSeconds(Math.round((Date.now() - from) / 1000)), 1000);
    return () => clearInterval(id);
  }, [state]);

  const shown = state !== "awake";
  return (
    <div className={cx("no-print fixed z-50 flex justify-center px-4", shown && full ? "inset-0 items-center bg-paper" : "pointer-events-none inset-x-0 bottom-4")}>
      {shown && (
        <div className="pointer-events-auto w-full max-w-[560px] rounded-card border border-rule-strong bg-paper-raised px-5 py-4 text-[18px] leading-relaxed text-ink shadow-lift">
          <div className="flex items-start gap-3" role="status">
            {state === "waking" && <LoaderCircle aria-hidden size={22} className="mt-1 shrink-0 animate-spin text-neel motion-reduce:animate-none" />}
            <p>
              <strong className="block font-semibold">{t(state === "waking" ? "waking" : "asleep")}</strong>
              <span className="text-ink-soft">{t(state === "waking" ? "wakingBody" : "asleepBody")}</span>
            </p>
          </div>
          {state === "waking" ? (
            <div aria-hidden className="mt-3 flex items-center gap-3">
              <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-paper-sunk">
                <span className="block h-full rounded-full bg-neel" style={{ width: `${Math.min(95, (seconds / USUAL_S) * 100)}%` }} />
              </span>
              <span className="tabular text-base text-ink-soft">{t("wakingTime", { s: num(seconds, locale) })}</span>
            </div>
          ) : (
            <button type="button" onClick={() => void wakeServer({ known: true })} className={`${buttonStyles.secondary} mt-4`}>
              <RotateCw aria-hidden size={18} /> {t("retry")}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
