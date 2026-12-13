"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";
import { AccountPage, Card, Field, Note } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

/** Always the same answer, whether or not the email has an account (the API never says which). */
export default function ForgotPage() {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api.account.forgot(email.trim());
      setSent(true);
    } catch (err) {
      setError(err instanceof ApiError && err.status === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AccountPage title={t("forgotTitle")} intro={t("forgotIntro")}>
      {sent ? <Note tone="done">{t("forgotSent")}</Note> : (
        <Card as="form" onSubmit={submit}>
          <Field label={t("email")} type="email" required maxLength={254} autoComplete="email" inputMode="email"
            value={email} onChange={(e) => setEmail(e.target.value)} />
          {error && <Note tone="error">{error}</Note>}
          <button type="submit" disabled={busy} className={buttonStyles.primary}>{t("forgotButton")}</button>
        </Card>
      )}
    </AccountPage>
  );
}
