"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { AccountPage, Note, useMe } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError } from "@/lib/api";

/** An invite link from a relative. Signed out: sign in or sign up first, then come back here. */
export default function InvitePage() {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const token = useParams<{ token: string }>().token;
  const router = useRouter();
  const me = useMe();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const here = `/invite/${encodeURIComponent(token)}`;

  async function accept() {
    setBusy(true);
    setError(undefined);
    try {
      await api.account.acceptInvite(token);
      router.push("/family");
    } catch (err) {
      setBusy(false);
      const s = err instanceof ApiError ? err.status : 0;
      setError(s === 404 ? t("inviteInvalid") : s === 410 ? t("inviteUsed") : s === 409 ? t("familyFull")
        : s === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    }
  }

  if (me === undefined) return null;
  return (
    <AccountPage title={t("inviteTitle")} intro={me ? undefined : t("inviteIntro")}>
      <div className="grid gap-3">
        {me ? (
          <button type="button" disabled={busy} onClick={accept} className={buttonStyles.primary}>{t("inviteAccept")}</button>
        ) : (
          <>
            <Link href={`/signup?next=${encodeURIComponent(here)}`} className={buttonStyles.primary}>{t("signupButton")}</Link>
            <Link href={`/login?next=${encodeURIComponent(here)}`} className={buttonStyles.secondary}>{t("loginButton")}</Link>
          </>
        )}
        {error && <Note tone="error">{error}</Note>}
      </div>
    </AccountPage>
  );
}
