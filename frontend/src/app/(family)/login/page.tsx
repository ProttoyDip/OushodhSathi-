"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { Suspense, useState } from "react";
import { AccountPage, Card, Field, Note, PasswordField, safeNext } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

export default function LoginPage() {
  return <Suspense><Login /></Suspense>;
}

function Login() {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api.account.login({ email: email.trim(), password });
      router.push(next);
    } catch (err) {
      setBusy(false);
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 401 ? t("wrongPassword") : status === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    }
  }

  return (
    <AccountPage title={t("loginTitle")}>
      <Card as="form" onSubmit={submit}>
        <Field label={t("email")} type="email" required maxLength={254} autoComplete="email" inputMode="email"
          value={email} onChange={(e) => setEmail(e.target.value)} />
        <PasswordField label={t("password")} value={password} onChange={setPassword} autoComplete="current-password" />
        {error && <Note tone="error">{error}</Note>}
        <button type="submit" disabled={busy} className={buttonStyles.primary}>{t("loginButton")}</button>
        <div className="flex flex-wrap justify-between gap-x-6 gap-y-2 text-base">
          <Link href="/forgot" className="inline-flex min-h-11 items-center font-medium text-neel underline-offset-4 hover:underline">{t("forgot")}</Link>
          <Link href={`/signup?next=${encodeURIComponent(next)}`} className="inline-flex min-h-11 items-center font-medium text-neel underline-offset-4 hover:underline">{t("noAccount")}</Link>
        </div>
      </Card>
    </AccountPage>
  );
}
