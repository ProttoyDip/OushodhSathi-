"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { AccountPage, Card, Note, PasswordField } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

type Invite = { name: string; email: string; role: "pharmacist" | "doctor" };

/** A reviewer's invite link (7 days, works once): they choose a password here. They can sign in once the
 * admin has checked their registration (BMDC or Pharmacy Council). */
export default function ReviewerInvitePage() {
  const t = useTranslations("review.invite");
  const tc = useTranslations("common");
  const { token } = useParams<{ token: string }>();
  const [invite, setInvite] = useState<Invite | null>();
  const [gone, setGone] = useState<"invalid" | "expired">();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [status, setStatus] = useState<string>();

  useEffect(() => {
    api.reviewerInvite.get(token).then(setInvite).catch((e) => {
      setInvite(null);
      setGone(e instanceof ApiError && e.status === 410 ? "expired" : "invalid");
    });
  }, [token]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      setStatus((await api.reviewerInvite.accept(token, password)).status);
    } catch (err) {
      setBusy(false);
      const s = err instanceof ApiError ? err.status : 0;
      setError(s === 410 ? t("expired") : s === 404 ? t("invalid") : s === 409 ? t("taken") : tc("errorGeneric"));
    }
  }

  if (invite === undefined) return null;
  return (
    <AccountPage title={t("title")} intro={invite ? t("for", { name: invite.name, role: t(`role.${invite.role}`) }) : undefined}>
      {!invite ? (
        <Note tone="error">{gone === "expired" ? t("expired") : t("invalid")}</Note>
      ) : status ? (
        <Card>
          <Note tone="done">{status === "active" ? t("doneActive") : t("doneWaiting")}</Note>
          {status === "active" && <Link href="/review" className={buttonStyles.primary}>{t("signIn")}</Link>}
        </Card>
      ) : (
        <Card as="form" onSubmit={submit}>
          <p className="text-base text-ink-soft">{t("email", { email: invite.email })}</p>
          <PasswordField label={t("password")} value={password} onChange={setPassword} autoComplete="new-password" hint={t("passwordHint")} />
          {error && <Note tone="error">{error}</Note>}
          <button type="submit" disabled={busy} className={buttonStyles.primary}>{t("set")}</button>
        </Card>
      )}
    </AccountPage>
  );
}
