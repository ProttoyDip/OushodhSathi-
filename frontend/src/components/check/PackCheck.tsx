"use client";

import { CircleAlert, CircleCheck, Flag, ShieldAlert } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { buttonStyles } from "@/components/Chrome";
import { PhotoButtons } from "@/components/camera/PhotoButtons";
import { api, ApiError, type PackCheck as Result, type PackTyped } from "@/lib/api";
import { cx, date } from "@/lib/format";
import { QrScan } from "./QrScan";

const SITE_KEY = process.env.NEXT_PUBLIC_TURNSTILE_SITE_KEY || "";
const CHECKLIST = ["seal_intact", "print_clear", "spelling_ok", "expiry_printed", "price_printed"] as const;
const field = "block h-12 w-full rounded-md border border-rule-strong bg-paper-raised px-3 text-lg text-ink";

type TurnstileApi = { render: (el: HTMLElement, o: { sitekey: string; callback: (t: string) => void;
  "expired-callback": () => void }) => string; reset: (id: string) => void };

/** Cloudflare Turnstile, only when a site key is set; gives a one-use token. */
function useTurnstile() {
  const ref = useRef<HTMLDivElement>(null);
  const id = useRef<string | null>(null);
  const [token, setToken] = useState<string | null>(null);
  useEffect(() => {
    if (!SITE_KEY || !ref.current) return;
    const el = ref.current;
    const draw = () => {
      const ts = (window as unknown as { turnstile?: TurnstileApi }).turnstile;
      if (ts && id.current === null) {
        id.current = ts.render(el, { sitekey: SITE_KEY, callback: setToken, "expired-callback": () => setToken(null) });
      }
    };
    if (!document.querySelector("script[data-turnstile]")) {
      const s = document.createElement("script");
      s.src = "https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit";
      s.async = true;
      s.dataset.turnstile = "";
      s.onload = draw;
      document.head.appendChild(s);
    } else draw();
  }, []);
  const reset = () => {
    const ts = (window as unknown as { turnstile?: TurnstileApi }).turnstile;
    if (ts && id.current) ts.reset(id.current);
    setToken(null);
  };
  return { box: SITE_KEY ? <div ref={ref} className="min-h-[65px]" /> : null, token, reset };
}

function errorKey(e: unknown, photo: boolean): string {
  if (!(e instanceof ApiError)) return "offline";
  if (e.status === 403) return "robot";
  if (e.status === 429) return photo ? "limitPhoto" : "limitTyped";
  if (e.status === 422 && photo) return "noBrand";
  return "offline";
}

/** The public pack check: typed or photo, then the result with every source and date, and "Report this pack". */
export function PackCheck() {
  const t = useTranslations("check");
  const params = useSearchParams();
  const [tab, setTab] = useState<"typed" | "photo" | "qr">("typed");
  const [form, setForm] = useState({ brand: params.get("brand") ?? "", maker: "", expiry: "", batch: "", price: "",
    qr: params.get("qr") ?? "" });
  const [list, setList] = useState<Record<string, boolean>>({});
  const [result, setResult] = useState<Result | null>(null);
  const [sent, setSent] = useState<PackTyped | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ts = useTurnstile();
  const [qrOn, setQrOn] = useState(false);
  useEffect(() => { api.health().then((h) => setQrOn(!!h.features?.qr_verify)).catch(() => {}); }, []);

  async function run(go: () => Promise<Result>, photo: boolean) {
    setBusy(true); setError(null); setResult(null);
    try {
      setResult(await go());
    } catch (e) {
      setError(errorKey(e, photo));
    } finally {
      setBusy(false);
      ts.reset();
    }
  }

  function submitTyped(e: React.FormEvent) {
    e.preventDefault();
    const body: PackTyped = {
      brand: form.brand.trim(), maker: form.maker.trim() || null, expiry: form.expiry || null,
      batch: form.batch.trim() || null, price_per_unit: form.price ? Number(form.price) : null,
      qr_text: form.qr.trim() || null, checklist: list, turnstile: ts.token,
    };
    setSent(body);
    run(() => api.packCheck.typed(body), false);
  }

  function submitPhoto(file: File) {
    setSent(null);
    run(async () => {
      const r = await api.packCheck.photo(file, ts.token);
      if (r.read) setSent({ brand: r.read.brand, expiry: r.read.expiry });
      return r;
    }, true);
  }

  const set = (k: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });
  const tabCls = (on: boolean) => cx("min-h-12 flex-1 rounded-md px-4 text-base font-semibold",
    on ? "bg-neel text-on-neel" : "text-ink-soft hover:text-ink");
  const opt = <span className="text-sm text-ink-faint">{t("optional")}</span>;

  return (
    <div className="mt-8 grid gap-6">
      <div role="tablist" className="flex gap-1 rounded-card border border-rule bg-paper p-1">
        <button type="button" role="tab" aria-selected={tab === "typed"} className={tabCls(tab === "typed")} onClick={() => setTab("typed")}>{t("tabTyped")}</button>
        <button type="button" role="tab" aria-selected={tab === "photo"} className={tabCls(tab === "photo")} onClick={() => setTab("photo")}>{t("tabPhoto")}</button>
        {qrOn && <button type="button" role="tab" aria-selected={tab === "qr"} className={tabCls(tab === "qr")}
          onClick={() => { setTab("qr"); setResult(null); setError(null); }}>{t("qrScan.tab")}</button>}
      </div>

      {tab === "typed" ? (
        <form onSubmit={submitTyped} className="grid gap-4 rounded-card border border-rule bg-paper p-5">
          <label className="grid gap-1 text-ink">{t("brand")}
            <input required maxLength={80} value={form.brand} onChange={set("brand")} className={field} />
          </label>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="grid gap-1 text-ink"><span>{t("maker")} {opt}</span>
              <input maxLength={120} value={form.maker} onChange={set("maker")} className={field} />
            </label>
            <label className="grid gap-1 text-ink"><span>{t("expiry")} {opt}</span>
              <input type="month" value={form.expiry} onChange={set("expiry")} className={field} />
            </label>
            <label className="grid gap-1 text-ink"><span>{t("batch")} {opt}</span>
              <input maxLength={40} value={form.batch} onChange={set("batch")} className={field} />
            </label>
            <label className="grid gap-1 text-ink"><span>{t("price")} {opt}</span>
              <input type="number" inputMode="decimal" min="0" step="0.01" value={form.price} onChange={set("price")} className={field} />
            </label>
          </div>
          <label className="grid gap-1 text-ink"><span>{t("qr")} {opt}</span>
            <input maxLength={500} value={form.qr} onChange={set("qr")} className={field} />
          </label>
          <fieldset className="grid gap-1">
            <legend className="mb-1 font-semibold text-ink">{t("checklistTitle")} {opt}</legend>
            {CHECKLIST.map((k) => (
              <div key={k} className="flex flex-wrap items-center justify-between gap-2 border-t border-rule py-2">
                <span className="text-ink">{t(`checklist.${k}`)}</span>
                <span className="flex gap-2">
                  {([true, false] as const).map((v) => (
                    <button key={String(v)} type="button" aria-pressed={list[k] === v}
                      onClick={() => setList({ ...list, [k]: v })}
                      className={cx("min-h-11 min-w-16 rounded-md border px-3 text-base",
                        list[k] === v ? "border-neel bg-neel-tint text-ink" : "border-rule-strong text-ink-soft")}>
                      {v ? t("yes") : t("no")}
                    </button>
                  ))}
                </span>
              </div>
            ))}
          </fieldset>
          <button type="submit" disabled={busy || !form.brand.trim()} className={buttonStyles.primary}>
            {busy ? t("checking") : t("submit")}
          </button>
        </form>
      ) : tab === "qr" ? <QrScan turnstile={ts} /> : (
        <div className="grid gap-4 rounded-card border border-rule bg-paper p-5">
          <p className="text-ink-soft">{t("photoHelp")}</p>
          <PhotoButtons disabled={busy} onPhotos={([photo]) => submitPhoto(photo)} />
          {busy && <p role="status" className="text-ink-soft">{t("checking")}</p>}
        </div>
      )}

      {ts.box}
      {error && <p role="alert" className="rounded-card border border-red-line bg-red-tint p-4 text-red">{t(`errors.${error}`)}</p>}
      {result && <ResultCard result={result} sent={sent} turnstile={ts} />}
    </div>
  );
}

function ResultCard({ result, sent, turnstile }: { result: Result; sent: PackTyped | null;
  turnstile: ReturnType<typeof useTurnstile> }) {
  const t = useTranslations("check");
  const locale = useLocale();
  const tone = {
    matches_records: { Icon: CircleCheck, cls: "border-green-line bg-green-tint text-green" },
    ask_pharmacist: { Icon: CircleAlert, cls: "border-amber-line bg-amber-tint text-amber" },
    do_not_use: { Icon: ShieldAlert, cls: "border-red-line bg-red-tint text-red" },
  }[result.level];
  const sourceText = (s: string) => (t.has(`sources.${s}`) ? t(`sources.${s}`) : s);
  const asOf = (d: string) => (/^\d{4}-\d{2}-\d{2}/.test(d) ? date(d, locale) : d);

  return (
    <section aria-live="polite" className="grid gap-4">
      <div className={cx("rounded-card border p-5", tone.cls)}>
        <h2 className="flex items-start gap-2 text-xl font-semibold">
          <tone.Icon aria-hidden size={24} className="mt-0.5 shrink-0" /> {t(`level.${result.level}.title`)}
        </h2>
        <p className="mt-2 text-ink">{t(`level.${result.level}.body`)}</p>
        {result.read && <p className="mt-2 text-ink-soft">{t("read", { brand: result.read.brand })}</p>}
        {result.cached && <p className="mt-1 text-sm text-ink-soft">{t("cached")}</p>}
      </div>
      <ul className="grid gap-2">
        {result.checks.map((c) => (
          <li key={c.key} className="rounded-card border border-rule bg-paper p-4">
            <p className="text-sm font-semibold uppercase tracking-[0.06em] text-ink-faint">{t(`row.${c.key}.label`)}</p>
            <p className="mt-1 text-lg text-ink">
              {t(`row.${c.key}.${c.status}`, { registered: c.registered ?? "", reason: c.reason ?? "",
                reference: c.reference ?? "", host: c.host ?? "" })}
            </p>
            {c.key === "checklist" && !!c.concerns?.length && (
              <p className="text-ink-soft">{c.concerns.map((k) => t(`checklist.${k}`)).join(" · ")}</p>
            )}
            <p className="mt-1 break-words text-sm text-ink-soft">
              {t("source")}: {/^https:\/\//.test(c.source)
                ? <a href={c.source} target="_blank" rel="noreferrer" className="text-neel underline-offset-4 hover:underline">{c.source}</a>
                : sourceText(c.source)} · {t("asOf")}: {asOf(c.as_of)}
            </p>
          </li>
        ))}
      </ul>
      {sent?.brand && <ReportBox sent={sent} turnstile={turnstile} />}
    </section>
  );
}

function ReportBox({ sent, turnstile }: { sent: PackTyped; turnstile: ReturnType<typeof useTurnstile> }) {
  const t = useTranslations("check");
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");

  async function send() {
    setState("busy");
    try {
      await api.packCheck.report({ brand: sent.brand, maker: sent.maker ?? null, batch: sent.batch ?? null,
        expiry: sent.expiry ?? null, note: note.trim(), turnstile: turnstile.token });
      setState("done");
    } catch {
      setState("error");
    } finally {
      turnstile.reset();
    }
  }

  if (state === "done") return <p role="status" className="text-green">{t("reported")}</p>;
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className={buttonStyles.secondary}>
        <Flag aria-hidden size={18} /> {t("report")}
      </button>
    );
  }
  return (
    <div className="grid gap-3 rounded-card border border-rule bg-paper p-5">
      <label className="grid gap-1 text-ink">{t("reportNote")}
        <textarea maxLength={500} rows={3} value={note} onChange={(e) => setNote(e.target.value)}
          className="w-full rounded-md border border-rule-strong bg-paper-raised p-3 text-lg text-ink" />
      </label>
      <button type="button" disabled={state === "busy"} onClick={send} className={buttonStyles.primary}>{t("reportSend")}</button>
      {state === "error" && <p role="alert" className="text-red">{t("errors.offline")}</p>}
    </div>
  );
}
