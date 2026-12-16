"use client";

import { Info } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";

/**
 * On a demo server without a database, families' data lives in a file the host wipes when the server sleeps
 * (/health storage "temporary"). Every family page says so, so nobody types in real data and loses it.
 */
export function StorageNotice() {
  const t = useTranslations("common");
  const [temporary, setTemporary] = useState(false);
  useEffect(() => {
    api.health().then((h) => setTemporary(h.storage === "temporary")).catch(() => {});
  }, []);
  if (!temporary) return null;
  return (
    <div className="no-print border-b border-rule bg-paper-sunk">
      <p role="note" className="mx-auto flex max-w-[720px] items-start gap-2.5 px-4 py-2.5 text-[16px] leading-snug text-ink-soft">
        <Info aria-hidden size={18} className="mt-0.5 shrink-0 text-neel" />
        {t("storageTemporary")}
      </p>
    </div>
  );
}
