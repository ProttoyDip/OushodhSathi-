"use client";

import { BellRing } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

type State = "loading" | "unsupported" | "serverOff" | "denied" | "off" | "on" | "busy";

function b64ToBytes(b64: string): Uint8Array<ArrayBuffer> {
  const s = atob((b64 + "=".repeat((4 - (b64.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(s.length));
  for (let i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
  return out;
}

/** Opt this device in to medicine-time notifications (no medicine or dose named in them). */
export function PushCard({ pid }: { pid: number }) {
  const t = useTranslations("push");
  const [state, setState] = useState<State>("loading");
  const [key, setKey] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
      setState("unsupported");
      return;
    }
    api.push.key()
      .then(async ({ key }) => {
        setKey(key);
        if (Notification.permission === "denied") return setState("denied");
        const reg = await navigator.serviceWorker.getRegistration("/sw.js");
        setState((await reg?.pushManager.getSubscription()) ? "on" : "off");
      })
      .catch(() => setState("serverOff"));
  }, []);

  async function turnOn() {
    if (!key) return;
    setState("busy"); setError(null);
    try {
      if ((await Notification.requestPermission()) !== "granted") return setState("denied");
      const reg = await navigator.serviceWorker.register("/sw.js");
      await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToBytes(key) });
      await api.push.subscribe(pid, sub.toJSON());
      setState("on");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setState("off");
    }
  }

  async function turnOff() {
    setState("busy"); setError(null);
    try {
      const sub = await (await navigator.serviceWorker.getRegistration("/sw.js"))?.pushManager.getSubscription();
      if (sub) {
        await api.push.unsubscribe(pid, sub.endpoint);
        await sub.unsubscribe();
      }
      setState("off");
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
      setState("on");
    }
  }

  if (state === "loading") return null;
  return (
    <section className="rounded-card border border-rule bg-paper p-5">
      <h2 className="flex items-center gap-2 text-xl font-semibold text-ink">
        <BellRing aria-hidden size={22} className="text-neel" /> {t("title")}
      </h2>
      <div className="mt-3 grid gap-3 text-base text-ink-soft">
        <p>{t("intro")}</p>
        {state === "unsupported" && <p role="status">{t("unsupported")}</p>}
        {state === "serverOff" && <p role="status">{t("serverOff")}</p>}
        {state === "denied" && <p role="status">{t("denied")}</p>}
        {state === "on" && <p role="status" className="text-green">{t("enabled")}</p>}
        {(state === "off" || state === "on" || state === "busy") && (
          <div>
            <button type="button" disabled={state === "busy"} onClick={state === "on" ? turnOff : turnOn}
              className={state === "on" ? buttonStyles.secondary : buttonStyles.primary}>
              {state === "on" ? t("off") : t("on")}
            </button>
          </div>
        )}
        {error && <p role="alert" className="text-red">{error}</p>}
      </div>
    </section>
  );
}
