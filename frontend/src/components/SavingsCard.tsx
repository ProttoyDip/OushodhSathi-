"use client";

import { Check, Send, Wallet } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { api } from "@/lib/api";
import { date, genericName, num } from "@/lib/format";
import type { SavingsRow } from "@/lib/types";
import { useApi } from "@/lib/useApi";

/** Same medicine, lower price, once the pharmacist has ticked it for this family. Never switches a brand: the family can
 *  only ask. Nothing ticked (or SAVINGS off) = no card. */
export function SavingsCard({ pid }: { pid: number }) {
  const t = useTranslations("savings");
  const locale = useLocale();
  const s = useApi(() => api.savings(pid), [pid]);
  const d = s.data;
  if (!d?.items.length) return null;

  return (
    <section aria-labelledby="savings-h" className="rounded-card border border-rule bg-paper-raised p-5">
      <h2 id="savings-h" className="flex items-center gap-2 font-semibold">
        <Wallet aria-hidden size={20} className="text-neel" /> {t("title")}
      </h2>
      <ul className="mt-4 grid gap-3">
        {d.items.map((r) => <Row key={r.item_id} pid={pid} r={r} />)}
      </ul>
      <p className="mt-3 px-1 text-[15px] text-ink-soft">{t("priceNote", { source: t("source"), date: date(d.price_as_of, locale, { day: "numeric", month: "short", year: "numeric" }) })}</p>
    </section>
  );
}

function Row({ pid, r }: { pid: number; r: SavingsRow }) {
  const t = useTranslations("savings");
  const locale = useLocale();
  const [state, setState] = useState<"idle" | "sending" | "sent" | "failed">("idle");
  return (
    <li className="rounded-md border border-rule p-4">
      <p className="text-ink-soft">{t("for", { brand: r.brand, generic: genericName(r.generic, locale), strength: r.strength })}</p>
      <p className="mt-1 text-lg text-ink">{t("line", { alt: r.alternative.brand, month: `৳${num(r.monthly_bdt, locale)}` })}</p>
      {state === "sent" ? (
        <p role="status" className="mt-3 flex items-center gap-1.5 text-[15px] font-medium text-green">
          <Check aria-hidden size={18} /> {t("sent")}{" "}
          <Link href={`/p/${pid}/questions`} className="text-neel underline underline-offset-4">{t("seeQuestions")}</Link>
        </p>
      ) : (
        <button
          type="button"
          disabled={state === "sending"}
          onClick={async () => {
            setState("sending");
            try {
              await api.askPharmacist(pid, t("question", { alt: r.alternative.brand, brand: r.brand }));
              setState("sent");
            } catch {
              setState("failed");
            }
          }}
          className="press mt-3 inline-flex min-h-12 items-center gap-2 rounded-card border border-neel px-4 text-base font-semibold text-neel hover:bg-neel-tint disabled:opacity-60"
        >
          <Send aria-hidden size={16} /> {t("ask")}
        </button>
      )}
      {state === "failed" && <p role="alert" className="mt-1 text-[15px] text-red">{t("failed")}</p>}
    </li>
  );
}
