"use client";

import { BadgeInfo, CircleAlert, CircleHelp, ExternalLink, Images, MessageSquareText, ScanQrCode } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { buttonStyles } from "@/components/Chrome";
import { LiveCamera } from "@/components/camera/LiveCamera";
import { api, ApiError, type QrCheck } from "@/lib/api";
import { hasCamera } from "@/lib/camera";
import { cx, date } from "@/lib/format";
import { isDemoCode, readQr, readQrFromPhoto } from "@/lib/qr";

/** Scan the pack's QR with the camera, or read it from a photo, and say what it points to. The code is read in the
 *  browser; only its text goes to the server, which opens a link only when its site is on the admin's list. */
export function QrScan({ turnstile }: { turnstile: { token: string | null; reset: () => void } }) {
  const t = useTranslations("check.qrScan");
  const tCheck = useTranslations("check");
  const tCamera = useTranslations("camera");
  const [camera, setCamera] = useState(true);
  const [live, setLive] = useState(false);
  const [denied, setDenied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [found, setFound] = useState<QrCheck | { result: "none" } | null>(null);
  const gallery = useRef<HTMLInputElement>(null);
  const done = useRef(false); // one scan, one request, even if two frames both hold the code
  useEffect(() => { hasCamera(navigator.mediaDevices).then(setCamera); }, []);

  function start() {
    done.current = false;
    setFound(null); setError(null); setDenied(false); setDemo(false);
  }

  async function check(text: string) {
    setLive(false);
    setBusy(true);
    setDemo(isDemoCode(text));
    try {
      setFound(await api.packCheck.qr(text, turnstile.token));
    } catch (e) {
      setError(e instanceof ApiError && e.status === 403 ? "robot" : e instanceof ApiError && e.status === 429 ? "limitTyped" : "offline");
    } finally {
      setBusy(false);
      turnstile.reset();
    }
  }

  async function onFrame(frame: HTMLCanvasElement) {
    if (done.current) return;
    const text = await readQr(frame);
    if (text && !done.current) { done.current = true; await check(text); }
  }

  async function onPhoto(e: React.ChangeEvent<HTMLInputElement>) {
    const photo = e.target.files?.[0];
    e.target.value = "";
    if (!photo) return;
    start();
    setBusy(true);
    const text = await readQrFromPhoto(photo).catch(() => null);
    setBusy(false);
    if (text) await check(text);
    else setFound({ result: "none" });
  }

  const button = cx(buttonStyles.secondary, "min-h-[88px] flex-col gap-1.5 py-2.5");
  return (
    <div className="grid gap-4 rounded-card border border-rule bg-paper p-5">
      <p className="text-ink-soft">{t("help")}</p>
      {live ? (
        <LiveCamera onFrame={onFrame} onClose={() => setLive(false)} onDenied={() => { setLive(false); setDenied(true); }} />
      ) : (
        <div className={cx("grid gap-3", camera && "grid-cols-2")}>
          {camera && (
            <button type="button" disabled={busy} onClick={() => { start(); setLive(true); }} className={button}>
              <ScanQrCode aria-hidden size={26} /> {t("start")}
            </button>
          )}
          <button type="button" disabled={busy} onClick={() => gallery.current?.click()} className={button}>
            <Images aria-hidden size={26} /> {tCamera("gallery")}
          </button>
        </div>
      )}
      {(!camera || denied) && <p role="status" className="text-base text-ink-soft">{tCamera(camera ? "denied" : "none")}</p>}
      <input ref={gallery} type="file" accept="image/*" className="sr-only" tabIndex={-1} aria-hidden onChange={onPhoto} />
      {busy && <p role="status" className="text-ink-soft">{tCheck("checking")}</p>}
      {error && <p role="alert" className="rounded-card border border-red-line bg-red-tint p-4 text-red">{tCheck(`errors.${error}`)}</p>}
      {demo && <p className="rounded-card border border-dashed border-stitch bg-neel-tint/50 px-4 py-3 text-ink">{t("demoCode")}</p>}
      {found && <Answer found={found} />}
    </div>
  );
}

function Answer({ found }: { found: QrCheck | { result: "none" } }) {
  const t = useTranslations("check.qrScan");
  const locale = useLocale();
  const official = found.result === "official" || found.result === "official_unread";
  const [Icon, tone] = found.result === "unknown_site" ? [CircleAlert, "border-amber-line bg-amber-tint text-amber"] as const
    : [found.result === "none" ? CircleHelp : official ? BadgeInfo : MessageSquareText, "border-rule-strong bg-paper-raised text-ink"] as const;
  return (
    <section aria-live="polite" className={cx("rounded-card border p-5", tone)}>
      <div className="flex items-start gap-3">
        <Icon aria-hidden size={24} className="mt-0.5 shrink-0" />
        <div className="grid min-w-0 gap-2 text-lg text-ink">
          {official && "site" in found ? (
            <>
              <h2 className="font-semibold">{t(found.says ? "official" : "officialSite", { site: found.site ?? "" })}</h2>
              {found.says ? <blockquote className="break-words border-l-2 border-rule-strong pl-3">{found.says}</blockquote> : <p>{t("unread")}</p>}
              <a href={found.url} target="_blank" rel="noopener noreferrer"
                className="inline-flex min-h-12 w-fit items-center gap-1.5 break-all font-medium text-neel underline-offset-4 hover:underline">
                <ExternalLink aria-hidden size={18} className="shrink-0" /> {t("open", { host: found.host ?? "" })}
              </a>
              <p className="text-base text-ink-soft">{t("copied")}</p>
            </>
          ) : <p>{t(found.result as "unknown_site" | "code" | "none")}</p>}
          {"checked_at" in found && (
            <p className="text-base text-ink-soft">{t("checkedAt", { time: date(found.checked_at, locale, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }) })}</p>
          )}
        </div>
      </div>
    </section>
  );
}
