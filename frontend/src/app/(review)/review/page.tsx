"use client";

import { Pill, Stethoscope } from "lucide-react";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { AccountPage, Card, Field, Note, PasswordField } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";
import { useApi } from "@/lib/useApi";

/** Reviewers sign in with their own account (Prompt 22, Step 2) and land in their team's workspace:
 * /review/pharmacist or /review/doctor. On the judge demo two buttons sign in as the demo accounts. */
export default function ReviewSignIn() {
  const t = useTranslations("review.login");
  const tc = useTranslations("common");
  const router = useRouter();
  const health = useApi(() => api.health(), []);
  const demoServer = health.data?.demo_mode === true;
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [checking, setChecking] = useState(true);

  // already signed in: straight to the right workspace
  useEffect(() => {
    api.me("").then((me) => router.replace(`/review/${me.role}`)).catch(() => setChecking(false));
  }, [router]);

  async function enter(signIn: () => Promise<unknown>) {
    setBusy(true);
    setError(undefined);
    try {
      await signIn();
      const me = await api.me("");
      router.replace(`/review/${me.role}`);
    } catch (err) {
      setBusy(false);
      const status = err instanceof ApiError ? err.status : 0;
      setError(status === 401 ? t("wrongPassword") : status === 403 ? t("notActive")
        : status === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    }
  }

  if (checking) return null;
  return (
    <AccountPage title={t("title")} intro={t("body")}>
      <Card as="form" onSubmit={(e) => { e.preventDefault(); enter(() => api.account.login({ email: email.trim(), password })); }}>
        <Field label={t("email")} type="email" required maxLength={254} autoComplete="email" inputMode="email"
          value={email} onChange={(e) => setEmail(e.target.value)} />
        <PasswordField label={t("password")} value={password} onChange={setPassword} autoComplete="current-password" />
        {error && <Note tone="error">{error}</Note>}
        <button type="submit" disabled={busy} className={buttonStyles.primary}>{t("open")}</button>
        <p className="text-[15px] text-ink-soft">{t("inviteHint")}</p>
      </Card>
      {demoServer && (
        <div className="mt-6 grid gap-3 rounded-card border border-dashed border-rule-strong p-5">
          <p className="text-base text-ink-soft">{t("demoIntro")}</p>
          <button type="button" disabled={busy} onClick={() => enter(() => api.account.demoReviewer("pharmacist"))}
            className={buttonStyles.secondary}>
            <Pill aria-hidden size={18} className="text-turmeric" /> {t("demoPharmacist")}
          </button>
          <button type="button" disabled={busy} onClick={() => enter(() => api.account.demoReviewer("doctor"))}
            className={buttonStyles.secondary}>
            <Stethoscope aria-hidden size={18} className="text-neel" /> {t("demoDoctor")}
          </button>
        </div>
      )}
    </AccountPage>
  );
}
