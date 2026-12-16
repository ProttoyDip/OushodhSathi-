"use client";

import { Users } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { buttonStyles } from "@/components/Chrome";
import { api } from "@/lib/api";
import { familyKey } from "@/lib/familyKey";
import { Note, useMe } from "./AccountUi";

/**
 * An old household opened by its family link, seen by someone signed in: offer to move it into their family.
 * Shown only when this browser holds the household's key and it is not already in one of their families.
 */
export function ClaimHousehold({ pid }: { pid: number }) {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const me = useMe();
  const [state, setState] = useState<"idle" | "busy" | "done" | "error">("idle");
  if (!me || !familyKey(pid)) return null;
  if (state !== "done" && me.families.some((f) => f.patients.some((p) => p.id === pid))) return null;

  return state === "done" ? <Note tone="done">{t("claimed")}</Note> : (
    <section className="grid gap-3 rounded-card border border-rule bg-paper-raised p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold text-ink"><Users aria-hidden size={20} className="text-neel" /> {t("claimTitle")}</h2>
      <p className="text-ink-soft">{t("claimBody")}</p>
      <button type="button" disabled={state === "busy"} className={buttonStyles.secondary}
        onClick={async () => {
          setState("busy");
          try {
            await api.account.claim(pid);
            setState("done");
          } catch {
            setState("error");
          }
        }}>
        {t("claimButton")}
      </button>
      {state === "error" && <Note tone="error">{tc("errorGeneric")}</Note>}
    </section>
  );
}
