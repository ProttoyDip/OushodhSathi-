"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { Suspense, useState } from "react";
import { AccountPage, Card, Note, PasswordField } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

export default function ResetPage() {
  return <Suspense><Reset /></Suspense>;
}

function Reset() {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const token = useSearchParams().get("token") ?? "";
  const [password, setPassword] = useState("");
  const [state, setState] = useState<"form" | "done" | "expired">(token ? "form" : "expired");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api.account.reset(token, password);
      setState("done");
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      if (status === 404 || status === 410) setState("expired");
      else setError(status === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  const link = "inline-flex min-h-11 items-center text-base font-medium text-neel underline-offset-4 hover:underline";
  return (
    <AccountPage title={t("resetTitle")}>
      {state === "done" ? (
        <div className="grid gap-3"><Note tone="done">{t("resetDone")}</Note><Link href="/login" className={link}>{t("loginButton")}</Link></div>
      ) : state === "expired" ? (
        <div className="grid gap-3"><Note tone="error">{t("resetExpired")}</Note><Link href="/forgot" className={link}>{t("forgot")}</Link></div>
      ) : (
        <Card as="form" onSubmit={submit}>
          <PasswordField label={t("password")} value={password} onChange={setPassword} autoComplete="new-password" hint={t("passwordHint")} />
          {error && <Note tone="error">{error}</Note>}
          <button type="submit" disabled={busy || password.length < 10} className={buttonStyles.primary}>{t("resetButton")}</button>
        </Card>
      )}
    </AccountPage>
  );
}
