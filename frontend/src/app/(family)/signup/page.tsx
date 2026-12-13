"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { Suspense, useState } from "react";
import { AccountPage, Card, Field, Note, PasswordField, safeNext } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

export default function SignupPage() {
  return <Suspense><Signup /></Suspense>;
}

function Signup() {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const locale = useLocale() === "en" ? "en" : "bn";
  const router = useRouter();
  const next = safeNext(useSearchParams().get("next"));
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      await api.account.signup({ name: name.trim(), email: email.trim(), password, locale });
      router.push(next);
    } catch (err) {
      setBusy(false);
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 409 ? t("emailTaken") : status === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    }
  }

  return (
    <AccountPage title={t("signupTitle")} intro={t("signupIntro")}>
      <Card as="form" onSubmit={submit}>
        <Field label={t("name")} required maxLength={80} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />
        <Field label={t("email")} type="email" required maxLength={254} autoComplete="email" inputMode="email"
          value={email} onChange={(e) => setEmail(e.target.value)} />
        <PasswordField label={t("password")} value={password} onChange={setPassword} autoComplete="new-password" hint={t("passwordHint")} />
        {error && <Note tone="error">{error}</Note>}
        <button type="submit" disabled={busy || password.length < 10} className={buttonStyles.primary}>{t("signupButton")}</button>
        <Link href={`/login?next=${encodeURIComponent(next)}`} className="inline-flex min-h-11 items-center text-base font-medium text-neel underline-offset-4 hover:underline">{t("haveAccount")}</Link>
      </Card>
    </AccountPage>
  );
}
