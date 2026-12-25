"use client";

import { CircleCheck, PhoneCall, Send } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { api } from "@/lib/api";
import { cx, date, num } from "@/lib/format";
import type { Flag } from "@/lib/types";
import { useApi } from "@/lib/useApi";

type Triage = NonNullable<Flag["triage"]>;

/** The level in words with an icon; lapis, so it is never mistaken for a finding's red or amber. */
export function PriorityBadge({ level }: { level: Triage["level"] }) {
  const t = useTranslations("review.triage");
  return (
    <span className={cx("inline-flex h-7 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-chip border px-2.5 text-[13px] font-semibold leading-none",
      level === "high" ? "border-neel bg-neel text-on-neel" : "border-rule-strong bg-paper-raised text-ink-soft")}>
      <PhoneCall aria-hidden size={14} strokeWidth={2.25} />
      {t(`badge.${level}`)}
    </span>
  );
}

/** Reviewer only: why this household is first in the queue (a synthetic prototype, docs/ML_TRIAGE.md), and for a
 *  pharmacist on a high household, "Notify family". Nothing is sent until the pharmacist confirms the list. */
export function PriorityNote({ triage, token, patientId, canNotify }: {
  triage: Triage; token: string; patientId: number; canNotify: boolean;
}) {
  const t = useTranslations("review.triage");
  const locale = useLocale();
  return (
    <section className="mt-4 rounded-card border border-rule bg-paper-raised/60 px-4 py-3 text-sm" aria-label={t("title")}>
      <div className="flex flex-wrap items-center gap-3">
        <p className="font-semibold text-ink">{t("title")}</p>
        <PriorityBadge level={triage.level} />
      </div>
      {triage.reasons.length > 0 && (
        <ul className="mt-2 grid list-disc gap-1 pl-5 text-ink">
          {triage.reasons.map((r) => <li key={r.code}>{t(`reasons.${r.code}`, { value: num(r.value, locale) })}</li>)}
        </ul>
      )}
      <p className="mt-2 text-[13px] text-ink-faint">{t("caveat")}</p>
      {canNotify && triage.level === "high" && <NotifyFamily token={token} patientId={patientId} />}
    </section>
  );
}

function NotifyFamily({ token, patientId }: { token: string; patientId: number }) {
  const t = useTranslations("review.triage");
  const locale = useLocale();
  const plan = useApi(() => api.notifyPreview(token, patientId), [token, patientId]);
  const [open, setOpen] = useState(false);
  const [off, setOff] = useState<Set<string>>(new Set());
  const [urgent, setUrgent] = useState(false);
  const [state, setState] = useState<"idle" | "busy" | "sent" | "error">("idle");
  const p = plan.data;
  if (!p) return null;

  if (p.sent_at) {
    return (
      <p role="status" className="mt-3 flex items-start gap-2 text-ink">
        <CircleCheck aria-hidden size={18} className="mt-0.5 shrink-0 text-green" />
        <span>{state === "sent" && <strong className="font-semibold">{t("sent")} · </strong>}
          {t("sentAt", { time: date(p.sent_at, locale, { hour: "numeric", minute: "2-digit" }) })}</span>
      </p>
    );
  }
  const button = "press inline-flex h-11 items-center gap-2 rounded-card px-5 font-semibold disabled:opacity-50";
  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} className={cx(button, "mt-3 border border-rule-strong bg-paper-raised text-ink hover:border-ink-faint")}>
        <Send aria-hidden size={17} /> {t("notify")}
      </button>
    );
  }
  const chosen = p.recipients.filter((r) => !off.has(r.id)).map((r) => r.id);

  async function send() {
    setState("busy");
    try {
      await api.notifyFamily(token, patientId, { recipients: chosen, urgent });
      setState("sent");
      plan.reload();
    } catch {
      setState("error");
      plan.reload(); // someone else may have told the family a moment ago
    }
  }

  return (
    <div className="mt-3 grid gap-3 border-t border-rule pt-3">
      <fieldset>
        <legend className="font-semibold text-ink">{t("to")}</legend>
        {p.recipients.map((r) => (
          <label key={r.id} className="flex min-h-11 items-center gap-2.5 text-ink">
            <input type="checkbox" checked={!off.has(r.id)} className="h-5 w-5 accent-[var(--neel)]"
              onChange={(e) => setOff((s) => { const n = new Set(s); if (e.target.checked) n.delete(r.id); else n.add(r.id); return n; })} />
            <span>
              <strong className="font-semibold">{r.name ?? t("shared")}</strong>
              <span className="text-ink-soft">{r.role ? ` · ${t(`role.${r.role}`)}` : ""} · {r.channels.map((c) => t(`channel.${c}`)).join(", ")}</span>
            </span>
          </label>
        ))}
      </fieldset>
      <div>
        <p className="font-semibold text-ink">{t("message")}</p>
        <p lang="bn" className="mt-1 text-ink">{p.text.bn}</p>
        <p lang="en" className="mt-1 text-ink-soft">{p.text.en}</p>
      </div>
      <label className="flex min-h-11 items-center gap-2.5 text-ink">
        <input type="checkbox" checked={urgent} onChange={(e) => setUrgent(e.target.checked)} className="h-5 w-5 accent-[var(--neel)]" />
        {t("urgent")}
      </label>
      {p.quiet && !urgent && <p className="text-ink-soft">{t("quiet")}</p>}
      <div className="flex flex-wrap gap-3">
        <button type="button" disabled={state === "busy" || chosen.length === 0} onClick={send} className={cx(button, "bg-neel text-on-neel hover:bg-neel-hover")}>
          <Send aria-hidden size={17} /> {t("confirm", { count: chosen.length, n: num(chosen.length, locale) })}
        </button>
        <button type="button" onClick={() => setOpen(false)} className={cx(button, "border border-rule-strong bg-paper-raised text-ink hover:border-ink-faint")}>{t("cancel")}</button>
      </div>
      {state === "error" && <p role="alert" className="text-red">{t("error")}</p>}
    </div>
  );
}
