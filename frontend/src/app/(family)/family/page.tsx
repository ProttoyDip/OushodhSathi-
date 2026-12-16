"use client";

import { ArrowRight, LogOut, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useTranslations } from "next-intl";
import { useEffect } from "react";
import { AccountPage, Note, useMe } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api } from "@/lib/api";

/** Signed in: every family you belong to, its patients and its members. Signed out: to /login. */
export default function FamilyHome() {
  const t = useTranslations("account");
  const router = useRouter();
  const me = useMe();
  useEffect(() => {
    if (me === null) router.replace("/login?next=/family");
  }, [me, router]);
  if (!me) return null;

  return (
    <AccountPage title={t("families")} wide>
      <div className="grid gap-4">
        {me.families.length === 0 && <Note>{t("noFamily")}</Note>}
        {me.families.map((f) => (
          <section key={f.id} className="rounded-card border border-rule bg-paper-raised p-5">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <h2 className="text-[22px] font-semibold text-ink">{f.name}</h2>
              <span className="text-[15px] text-ink-faint">{t(`role${f.role[0].toUpperCase()}${f.role.slice(1)}` as "roleOwner")}</span>
            </div>
            <ul className="mt-3 grid gap-2">
              {f.patients.map((p) => (
                <li key={p.id}>
                  <Link href={`/p/${p.id}`} className="flex min-h-12 items-center justify-between gap-3 rounded-card border border-rule px-4 text-lg font-medium text-ink hover:border-neel">
                    {p.name} <ArrowRight aria-hidden size={18} className="shrink-0 text-neel" />
                  </Link>
                </li>
              ))}
            </ul>
            <Link href={`/family/${f.id}/members`} className={`${buttonStyles.quiet} mt-2 -ml-4`}>
              <Users aria-hidden size={18} /> {t("members")}
            </Link>
          </section>
        ))}
        <Link href="/family/new" className={buttonStyles.secondary}><Plus aria-hidden size={18} /> {t("newFamily")}</Link>
        <button type="button" className={`${buttonStyles.quiet} justify-self-start`}
          onClick={async () => { await api.account.logout().catch(() => {}); router.push("/"); }}>
          <LogOut aria-hidden size={18} /> {t("signOut")}
        </button>
      </div>
    </AccountPage>
  );
}
