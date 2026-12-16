"use client";

import { Check, Copy, MessageCircle, UserPlus } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { AccountPage, Card, field, Note, useMe } from "@/components/account/AccountUi";
import { buttonStyles } from "@/components/Chrome";
import { api, ApiError, type FamilyDetail, type FamilyRole } from "@/lib/api";
import { cx, num } from "@/lib/format";

const MAX = 8;
const ROLES: FamilyRole[] = ["owner", "caregiver", "viewer"];
const label = (r: FamilyRole) => `role${r[0].toUpperCase()}${r.slice(1)}` as "roleOwner";

/** Who is in the family and what each may do. Only the owner invites, changes roles and removes people. */
export default function MembersPage() {
  const t = useTranslations("account");
  const tc = useTranslations("common");
  const locale = useLocale();
  const fid = Number(useParams<{ id: string }>().id);
  const router = useRouter();
  const me = useMe();
  const [fam, setFam] = useState<FamilyDetail | null>();
  const [inviteRole, setInviteRole] = useState<"caregiver" | "viewer">("caregiver");
  const [link, setLink] = useState<string>();
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string>();

  const load = useCallback(() => api.account.family(fid).then(setFam).catch(() => setFam(null)), [fid]);
  useEffect(() => {
    if (me === null) router.replace(`/login?next=/family/${fid}/members`);
    else if (me) load();
  }, [me, fid, load, router]);

  async function act(fn: () => Promise<unknown>) {
    setError(undefined);
    try {
      await fn();
      await load();
    } catch (err) {
      const s = err instanceof ApiError ? err.status : 0;
      setError(s === 409 ? t("lastOwner") : s === 429 ? tc("errorTooMany") : tc("errorGeneric"));
    }
  }

  if (!me || fam === undefined) return null;
  if (fam === null) return <AccountPage title={t("members")}><Note tone="error">{tc("errorGeneric")}</Note></AccountPage>;
  const owner = fam.role === "owner";
  const full = fam.members.length >= MAX;

  return (
    <AccountPage title={`${fam.name} · ${t("members")}`} intro={t("membersCount", { n: num(fam.members.length, locale), max: num(MAX, locale) })}>
      <div className="grid gap-4">
        <ul className="grid gap-2">
          {fam.members.map((m) => {
            const self = m.user_id === me.user.id;
            return (
              <li key={m.user_id} className="grid gap-2 rounded-card border border-rule bg-paper-raised p-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center">
                <div className="min-w-0">
                  <p className="text-lg font-semibold text-ink">{m.name}{self && <span className="font-normal text-ink-faint"> ({t("you")})</span>}</p>
                  <p className="text-[15px] text-ink-soft">{t(label(m.role))} · {t(`${label(m.role)}Help` as "roleOwnerHelp")}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                  {owner && !self && (
                    <>
                      <label className="sr-only" htmlFor={`role-${m.user_id}`}>{t("makeRole")}</label>
                      <select id={`role-${m.user_id}`} value={m.role} className={cx(field, "mt-0 w-auto")}
                        onChange={(e) => act(() => api.account.setRole(fid, m.user_id, e.target.value as FamilyRole))}>
                        {ROLES.map((r) => <option key={r} value={r}>{t(label(r))}</option>)}
                      </select>
                      <button type="button" className={buttonStyles.quiet} onClick={() => act(() => api.account.removeMember(fid, m.user_id))}>{t("remove")}</button>
                    </>
                  )}
                  {self && !owner && (
                    <button type="button" className={buttonStyles.quiet}
                      onClick={() => act(async () => { await api.account.removeMember(fid, m.user_id); router.push("/family"); })}>{t("leave")}</button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
        {error && <Note tone="error">{error}</Note>}

        {owner && (
          <Card>
            <h2 className="flex items-center gap-2 text-lg font-semibold text-ink"><UserPlus aria-hidden size={20} className="text-neel" /> {t("invite")}</h2>
            {full ? <Note>{t("familyFull")}</Note> : (
              <>
                <fieldset className="grid gap-2">
                  <legend className="text-base text-ink-soft">{t("inviteAs")}</legend>
                  {(["caregiver", "viewer"] as const).map((r) => (
                    <label key={r} className="flex min-h-12 cursor-pointer items-start gap-3 text-base text-ink">
                      <input type="radio" name="invite-role" checked={inviteRole === r} onChange={() => setInviteRole(r)}
                        className="mt-1 h-5 w-5 accent-[var(--neel)]" />
                      <span><strong className="font-semibold">{t(label(r))}</strong> · {t(`${label(r)}Help` as "roleOwnerHelp")}</span>
                    </label>
                  ))}
                </fieldset>
                <button type="button" className={buttonStyles.secondary}
                  onClick={() => act(async () => { setLink((await api.account.invite(fid, inviteRole)).link); setCopied(false); })}>
                  {t("inviteCreate")}
                </button>
              </>
            )}
            {link && (
              <div className="grid gap-2 border-t border-rule pt-4">
                <p className="font-semibold text-ink">{t("inviteLinkTitle")}</p>
                <p className="break-all rounded-md bg-paper-sunk p-3 font-mono text-[15px] text-ink">{link}</p>
                <p className="text-[15px] text-ink-faint">{t("inviteLinkHelp")}</p>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className={buttonStyles.secondary}
                    onClick={async () => { await navigator.clipboard.writeText(link).catch(() => {}); setCopied(true); }}>
                    {copied ? <Check aria-hidden size={18} /> : <Copy aria-hidden size={18} />} {copied ? t("copied") : t("copy")}
                  </button>
                  <a className={buttonStyles.secondary} target="_blank" rel="noreferrer"
                    href={`https://wa.me/?text=${encodeURIComponent(t("inviteMessage", { link }))}`}>
                    <MessageCircle aria-hidden size={18} /> {t("shareWhatsApp")}
                  </a>
                </div>
              </div>
            )}
          </Card>
        )}
      </div>
    </AccountPage>
  );
}
