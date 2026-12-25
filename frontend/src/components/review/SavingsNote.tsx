"use client";

import { Wallet } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { api } from "@/lib/api";
import { date, num } from "@/lib/format";
import { useApi } from "@/lib/useApi";

/** Pharmacist only: cheaper brands of exactly the same medicine. The family sees one only once it is ticked here. */
export function SavingsNote({ token, patientId }: { token: string; patientId: number }) {
  const t = useTranslations("review.savings");
  const locale = useLocale();
  // the switch is asked first, so a server with SAVINGS off is never sent a request it would refuse
  const r = useApi(async () => ((await api.health()).features?.savings ? api.savingsReview(token, patientId) : null), [token, patientId]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  const d = r.data;
  if (!d?.items.length) return null;
  const taka = (n: number, digits = 0) => `৳${num(n, locale, digits)}`;

  async function tick(item: number, alternative: string, show: boolean) {
    setBusy(true);
    setError(false);
    try { await api.savingsTick(token, patientId, item, { alternative, show }); } catch { setError(true); }
    setBusy(false);
    r.reload();
  }

  return (
    <section className="mt-4 rounded-card border border-rule bg-paper-raised/60 px-4 py-3 text-sm" aria-label={t("title")}>
      <p className="flex items-center gap-2 font-semibold text-ink"><Wallet aria-hidden size={16} className="text-neel" /> {t("title")}</p>
      <p className="mt-1 text-ink-soft">{t("help")}</p>
      <ul className="mt-2 divide-y divide-rule">
        {d.items.map((i) => (
          <li key={i.item_id} className="flex flex-wrap items-center justify-between gap-x-4 py-1">
            <span className="text-ink">
              {t("row", { brand: i.brand, now: taka(i.current_mrp_bdt, 2), alt: i.alternative.brand, other: taka(i.alternative.mrp_bdt, 2),
                strength: i.strength, form: i.form, month: taka(i.monthly_bdt) })}
            </span>
            <label className="flex min-h-11 items-center gap-2.5 font-medium text-ink">
              <input type="checkbox" checked={!!i.shown} disabled={busy} className="h-5 w-5 accent-[var(--neel)]"
                onChange={(e) => tick(i.item_id, i.alternative.brand, e.target.checked)} />
              {t("show")}
            </label>
          </li>
        ))}
      </ul>
      <p className="mt-1 text-[13px] text-ink-faint">{t("price", { date: date(d.price_as_of, locale, { day: "numeric", month: "short", year: "numeric" }) })}</p>
      {error && <p role="alert" className="mt-1 text-red">{t("error")}</p>}
    </section>
  );
}
