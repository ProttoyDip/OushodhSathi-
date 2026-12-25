"use client";

import { ArrowLeft, BookOpen, Check, Copy, ExternalLink, LogOut, RotateCcw, ShieldCheck, ShieldOff, Trash2, UserPlus } from "lucide-react";
import Link from "next/link";
import { useLocale, useTranslations } from "next-intl";
import { useCallback, useEffect, useState } from "react";
import { Wordmark } from "@/components/BrandMark";
import { LangToggle, ThemeToggle } from "@/components/Chrome";
import { useMe } from "@/components/account/AccountUi";
import { api, ApiError, type AuditLogRow, type OfficialDomain } from "@/lib/api";
import { cx, date, num } from "@/lib/format";
import type { ReviewerAccount } from "@/lib/types";

const field = "mt-1.5 block h-11 w-full rounded-md border border-rule-strong bg-paper px-3 text-base text-ink";
const button = "press inline-flex h-11 items-center justify-center gap-2 rounded-card px-4 font-semibold transition-colors disabled:opacity-60";
const today = () => new Date().toISOString().slice(0, 10);

/** The admin (Prompt 22, Step 2): a signed-in account with role admin. Every action here is written to the
 * audit log on the server; permissions are checked there, never only on this page. ADMIN_SETUP_TOKEN is typed
 * only once on a new server, to make the first admin. */
export default function AdminPage() {
  const t = useTranslations("admin");
  const me = useMe();
  if (me === undefined) return null;
  const isAdmin = me?.user.role === "admin";

  return (
    <main className="mx-auto min-h-dvh max-w-[960px] px-6 py-10">
      <div className="mb-8 flex items-center justify-between gap-2">
        <Link href="/" className="-ml-2 inline-flex h-11 items-center gap-1.5 rounded-chip px-2 font-medium text-ink-soft hover:text-ink">
          <ArrowLeft aria-hidden size={18} /> <Wordmark />
        </Link>
        <div className="flex items-center gap-2">
          {me && (
            <button type="button" onClick={async () => { try { await api.account.logout(); } catch {} location.reload(); }}
              className="inline-flex h-11 min-w-11 items-center justify-center gap-1.5 rounded-chip border border-rule px-3 text-sm font-medium text-ink-soft hover:text-ink">
              <LogOut aria-hidden size={16} /> <span className="sr-only sm:not-sr-only">{t("signOut")}</span>
            </button>
          )}
          <ThemeToggle className="h-11 w-11" />
          <LangToggle className="h-11" />
        </div>
      </div>
      <h1 className="font-display text-[36px] leading-[1.1] text-ink">{t("title")}</h1>
      <p className="mt-2 max-w-[60ch] text-ink-soft">{t("body")}</p>
      {!me ? <SignIn /> : isAdmin ? <Panel /> : (
        <p role="alert" className="mt-8 rounded-md border border-red-line bg-red-tint px-3 py-2 text-red">{t("notAdmin")}</p>
      )}
    </main>
  );
}

function SignIn() {
  const t = useTranslations("admin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [token, setToken] = useState("");
  const [setup, setSetup] = useState(false);
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(undefined);
    try {
      if (setup) await api.admin.setup(token.trim(), { email: email.trim(), password, name: name.trim() });
      else await api.account.login({ email: email.trim(), password });
      location.reload();
    } catch (err) {
      const s = err instanceof ApiError ? err.status : 0;
      setError(s === 401 ? (setup ? t("badToken") : t("wrongPassword")) : s === 410 ? t("setupDone")
        : s === 404 ? t("notConfigured") : s === 409 ? t("emailTaken") : t("offline"));
      setBusy(false);
    }
  }

  return (
    <form className="mt-8 grid max-w-[420px] gap-4" onSubmit={submit}>
      {setup && (
        <label className="text-sm font-medium text-ink-soft">
          {t("token")}
          <input required type="password" value={token} onChange={(e) => setToken(e.target.value)} className={field} autoComplete="off" />
        </label>
      )}
      {setup && (
        <label className="text-sm font-medium text-ink-soft">
          {t("name")}
          <input required maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className={field} autoComplete="name" />
        </label>
      )}
      <label className="text-sm font-medium text-ink-soft">
        {t("email")}
        <input required type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} className={field} autoComplete="email" />
      </label>
      <label className="text-sm font-medium text-ink-soft">
        {t("password")}
        <input required type="password" minLength={setup ? 10 : undefined} maxLength={200} value={password}
          onChange={(e) => setPassword(e.target.value)} className={field} autoComplete={setup ? "new-password" : "current-password"} />
      </label>
      {error && <p role="alert" className="rounded-md border border-red-line bg-red-tint px-3 py-2 text-red">{error}</p>}
      <button type="submit" disabled={busy} className={cx(button, "bg-neel text-on-neel hover:bg-neel-hover")}>
        {setup ? t("setupButton") : t("open")}
      </button>
      <button type="button" onClick={() => { setSetup((v) => !v); setError(undefined); }}
        className="min-h-11 text-left text-sm font-medium text-neel underline-offset-4 hover:underline">
        {setup ? t("haveAccount") : t("firstTime")}
      </button>
    </form>
  );
}

function Panel() {
  const t = useTranslations("admin");
  const tl = useTranslations("library");
  const [rows, setRows] = useState<ReviewerAccount[]>([]);
  const [invite, setInvite] = useState<{ name: string; url: string } | null>(null);
  const [error, setError] = useState(false);
  const [auditKey, setAuditKey] = useState(0); // reloads the audit log after each action
  const load = useCallback(() => api.admin.reviewers().then(setRows).catch(() => setError(true)), []);
  useEffect(() => { load(); }, [load]);

  async function act(fn: () => Promise<unknown>) {
    setError(false);
    try { await fn(); await load(); setAuditKey((k) => k + 1); } catch { setError(true); }
  }

  return (
    <div className="mt-8 grid grid-cols-[minmax(0,1fr)] gap-10">
      {invite && <OneTimeLink label={t("inviteFor", { name: invite.name })} url={invite.url} onDone={() => setInvite(null)} />}
      <NewReviewer onCreated={(name, url) => { setInvite({ name, url }); load(); setAuditKey((k) => k + 1); }} />

      <section>
        <h2 className="text-xl font-semibold text-ink">{t("reviewers")}</h2>
        {rows.length === 0 ? <p className="mt-2 text-ink-soft">{t("none")}</p> : (
          <ul className="mt-3 divide-y divide-rule rounded-card border border-rule">
            {rows.map((r) => (
              <ReviewerRow key={r.id} r={r}
                onVerify={(day) => act(() => api.admin.verify(r.id, day))}
                onRevoke={() => act(() => api.admin.revoke(r.id))}
                onReinvite={() => act(async () => {
                  const inv = await api.admin.reinvite(r.id);
                  setInvite({ name: inv.name, url: inv.invite_url });
                })} />
            ))}
          </ul>
        )}
      </section>

      <Reassign onDone={() => setAuditKey((k) => k + 1)} />
      <FamilyLink onDone={() => setAuditKey((k) => k + 1)} />
      <OfficialSites onDone={() => setAuditKey((k) => k + 1)} />
      <AuditLog reloadKey={auditKey} />
      <Link href="/library" className={cx(button, "w-fit border border-rule text-ink")}>
        <BookOpen aria-hidden size={18} /> {tl("open")}
      </Link>
      <EmailToday />
      <PhotoStorage />
      <CheckUsage />
      <Later />
      {error && <p role="alert" className="text-red">{t("error")}</p>}
    </div>
  );
}

/** One reviewer: status, the hand check (BMDC on its website for doctors, the A-grade certificate for
 * pharmacists; nothing is scraped), and revoke / re-invite. */
function ReviewerRow({ r, onVerify, onRevoke, onReinvite }: {
  r: ReviewerAccount; onVerify: (day: string) => void; onRevoke: () => void; onReinvite: () => void;
}) {
  const t = useTranslations("admin");
  const locale = useLocale();
  const [ticked, setTicked] = useState(false);
  const [day, setDay] = useState(today);
  const checkable = r.status === "invited" || (r.status === "verified" && !r.checked_on);
  const tone = { invited: "border-rule text-ink-soft", verified: "border-amber-line text-amber", active: "border-green-line text-green", revoked: "border-red-line text-red" }[r.status];
  return (
    <li className="grid gap-3 px-4 py-4">
      <div className="flex flex-wrap items-start gap-3">
        <span className="min-w-0 flex-1">
          <span className={cx("block font-semibold", r.status === "revoked" ? "text-ink-faint line-through" : "text-ink")}>{r.name}</span>
          <span className="block text-sm text-ink-soft">
            {t(`role.${r.role}`)} · {r.reg_no} · <span translate="no">{r.email}</span>
          </span>
          {r.checked_on && (
            <span className="block text-sm text-ink-soft">
              {t(r.role === "doctor" ? "checkedBmdc" : "checkedCert", { date: date(r.checked_on, locale, { day: "numeric", month: "short", year: "numeric" }), by: r.checked_by ?? "" })}
            </span>
          )}
        </span>
        <span className={cx("rounded-chip border px-2.5 py-0.5 text-sm font-semibold", tone)}>{t(`status.${r.status}`)}</span>
      </div>

      {checkable && (
        <form className="grid gap-3 rounded-md border border-dashed border-rule-strong p-3 sm:grid-cols-[1fr_auto_auto] sm:items-end"
          onSubmit={(e) => { e.preventDefault(); if (ticked) onVerify(day); }}>
          <div className="grid gap-2">
            {r.role === "doctor" && r.verify_url && (
              <a href={r.verify_url} target="_blank" rel="noreferrer noopener"
                className="inline-flex min-h-11 w-fit items-center gap-1.5 text-sm font-medium text-neel underline-offset-4 hover:underline">
                <ExternalLink aria-hidden size={16} /> {t("openBmdc", { reg: r.reg_no ?? "" })}
              </a>
            )}
            <label className="flex min-h-11 items-center gap-2.5 text-base text-ink">
              <input type="checkbox" required checked={ticked} onChange={(e) => setTicked(e.target.checked)} className="h-5 w-5 accent-[var(--neel)]" />
              {t(r.role === "doctor" ? "tickBmdc" : "tickCert")}
            </label>
          </div>
          <label className="text-sm font-medium text-ink-soft">
            {t("checkedOn")}
            <input type="date" required max={today()} value={day} onChange={(e) => setDay(e.target.value)} className={cx(field, "tabular")} />
          </label>
          <button type="submit" disabled={!ticked} className={cx(button, "bg-neel text-on-neel hover:bg-neel-hover")}>
            <ShieldCheck aria-hidden size={18} /> {t("markChecked")}
          </button>
        </form>
      )}

      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={onReinvite} className={cx(button, "border border-rule text-ink-soft hover:text-ink")}>
          <RotateCcw aria-hidden size={16} /> {t("reinvite")}
        </button>
        {r.status !== "revoked" && (
          <button type="button" onClick={onRevoke} className={cx(button, "border border-red-line text-red hover:bg-red-tint")}>
            <ShieldOff aria-hidden size={16} /> {t("revoke")}
          </button>
        )}
      </div>
    </li>
  );
}

function NewReviewer({ onCreated }: { onCreated: (name: string, url: string) => void }) {
  const t = useTranslations("admin");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<"pharmacist" | "doctor">("pharmacist");
  const [reg, setReg] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  return (
    <form className="grid gap-4 rounded-card border border-rule bg-paper p-5 sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setError(undefined);
        try {
          const inv = await api.admin.invite({ name: name.trim(), email: email.trim(), role, reg_no: reg.trim() });
          onCreated(inv.name, inv.invite_url);
          setName(""); setEmail(""); setReg("");
        } catch (err) {
          setError(err instanceof ApiError && err.status === 409 ? t("emailTaken") : t("error"));
        } finally {
          setBusy(false);
        }
      }}>
      <h2 className="text-xl font-semibold text-ink sm:col-span-2">{t("inviteTitle")}</h2>
      <label className="text-sm font-medium text-ink-soft">
        {t("name")}
        <input required minLength={2} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className={field} placeholder={t("namePh")} />
      </label>
      <label className="text-sm font-medium text-ink-soft">
        {t("email")}
        <input required type="email" maxLength={254} value={email} onChange={(e) => setEmail(e.target.value)} className={field} />
      </label>
      <label className="text-sm font-medium text-ink-soft">
        {t("roleLabel")}
        <select value={role} onChange={(e) => setRole(e.target.value as "pharmacist" | "doctor")} className={field}>
          <option value="pharmacist">{t("role.pharmacist")}</option>
          <option value="doctor">{t("role.doctor")}</option>
        </select>
      </label>
      <label className="text-sm font-medium text-ink-soft">
        {t(role === "doctor" ? "regDoctor" : "regPharmacist")}
        <input required minLength={2} maxLength={40} value={reg} onChange={(e) => setReg(e.target.value)} className={cx(field, "tabular")} />
      </label>
      {error && <p role="alert" className="text-red sm:col-span-2">{error}</p>}
      <button type="submit" disabled={busy} className={cx(button, "bg-neel text-on-neel hover:bg-neel-hover sm:col-span-2 sm:w-fit")}>
        <UserPlus aria-hidden size={18} /> {t("create")}
      </button>
    </form>
  );
}

/** A finding sent to the wrong team: move it, with a reason that goes on its record. */
function Reassign({ onDone }: { onDone: () => void }) {
  const t = useTranslations("admin");
  const [flag, setFlag] = useState("");
  const [to, setTo] = useState<"doctor" | "pharmacist">("pharmacist");
  const [reason, setReason] = useState("");
  const [state, setState] = useState<"done" | "error">();
  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("reassignTitle")}</h2>
      <p className="mt-1 text-ink-soft">{t("reassignBody")}</p>
      <form className="mt-3 grid gap-3 sm:grid-cols-[160px_200px_1fr_auto] sm:items-end" onSubmit={async (e) => {
        e.preventDefault();
        setState(undefined);
        try { await api.admin.reassign(Number(flag), to, reason.trim()); setState("done"); setReason(""); onDone(); }
        catch { setState("error"); }
      }}>
        <label className="text-sm font-medium text-ink-soft">
          {t("findingNo")}
          <input required type="number" min={1} value={flag} onChange={(e) => setFlag(e.target.value)} className={cx(field, "tabular")} />
        </label>
        <label className="text-sm font-medium text-ink-soft">
          {t("moveTo")}
          <select value={to} onChange={(e) => setTo(e.target.value as "doctor" | "pharmacist")} className={field}>
            <option value="pharmacist">{t("role.pharmacist")}</option>
            <option value="doctor">{t("role.doctor")}</option>
          </select>
        </label>
        <label className="text-sm font-medium text-ink-soft">
          {t("reason")}
          <input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} className={field} />
        </label>
        <button type="submit" className={cx(button, "border border-rule-strong text-ink hover:border-ink-faint")}>{t("move")}</button>
      </form>
      {state === "done" && <p role="status" className="mt-2 text-green">{t("moved")}</p>}
      {state === "error" && <p role="alert" className="mt-2 text-red">{t("error")}</p>}
    </section>
  );
}

/** The sites /check may open for a pack's QR code. Each one is looked up by hand; the server refuses wide or odd domains. */
function OfficialSites({ onDone }: { onDone: () => void }) {
  const t = useTranslations("admin.domains");
  const ta = useTranslations("admin");
  const locale = useLocale();
  const [rows, setRows] = useState<OfficialDomain[]>([]);
  const [domain, setDomain] = useState("");
  const [name, setName] = useState("");
  const [source, setSource] = useState("https://");
  const [error, setError] = useState<string>();
  const load = useCallback(() => api.admin.domains().then(setRows).catch(() => setError("error")), []);
  useEffect(() => { load(); }, [load]);

  async function act(fn: () => Promise<unknown>) {
    setError(undefined);
    try { await fn(); await load(); onDone(); return true; }
    catch (e) { setError(e instanceof ApiError && e.status === 422 ? "refused" : "error"); return false; }
  }

  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("title")}</h2>
      <p className="mt-1 text-ink-soft">{t("body")}</p>
      <ul className="mt-3 divide-y divide-rule rounded-card border border-rule">
        {rows.map((r) => (
          <li key={r.domain} className="flex items-center justify-between gap-3 px-4 py-2">
            <span className="min-w-0">
              <span className="block break-all font-semibold text-ink">{r.domain}</span>
              <span className="block text-sm text-ink-soft">
                {r.name} · {t("checked", { date: date(r.checked_on, locale, { day: "numeric", month: "short", year: "numeric" }) })}
              </span>
            </span>
            <button type="button" aria-label={t("remove", { domain: r.domain })} onClick={() => act(() => api.admin.removeDomain(r.domain))}
              className={cx(button, "w-11 shrink-0 border border-red-line px-0 text-red hover:bg-red-tint")}>
              <Trash2 aria-hidden size={16} />
            </button>
          </li>
        ))}
      </ul>
      <form className="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_1.4fr_auto] sm:items-end" onSubmit={async (e) => {
        e.preventDefault();
        if (await act(() => api.admin.addDomain({ domain, name: name.trim(), source_url: source.trim(), checked_on: today() }))) {
          setDomain(""); setName(""); setSource("https://");
        }
      }}>
        <label className="text-sm font-medium text-ink-soft">{t("domain")}
          <input required maxLength={253} value={domain} onChange={(e) => setDomain(e.target.value)} className={field} />
        </label>
        <label className="text-sm font-medium text-ink-soft">{t("name")}
          <input required minLength={2} maxLength={80} value={name} onChange={(e) => setName(e.target.value)} className={field} />
        </label>
        <label className="text-sm font-medium text-ink-soft">{t("source")}
          <input required type="url" pattern="https://.*" maxLength={500} value={source} onChange={(e) => setSource(e.target.value)} className={field} />
        </label>
        <button type="submit" className={cx(button, "border border-rule-strong text-ink hover:border-ink-faint")}>{t("add")}</button>
      </form>
      {error && <p role="alert" className="mt-2 text-red">{error === "refused" ? t("refused") : ta("error")}</p>}
    </section>
  );
}

function FamilyLink({ onDone }: { onDone: () => void }) {
  const t = useTranslations("admin");
  const [pid, setPid] = useState("");
  const [link, setLink] = useState<string>();
  const [error, setError] = useState(false);
  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("familyTitle")}</h2>
      <p className="mt-1 text-ink-soft">{t("familyBody")}</p>
      <form className="mt-3 flex flex-wrap items-end gap-3" onSubmit={async (e) => {
        e.preventDefault();
        setError(false);
        try { setLink((await api.admin.familyLink(Number(pid))).family_url); onDone(); } catch { setError(true); }
      }}>
        <label className="text-sm font-medium text-ink-soft">
          {t("household")}
          <input required type="number" min={1} value={pid} onChange={(e) => setPid(e.target.value)} className={cx(field, "w-40 tabular")} />
        </label>
        <button type="submit" className={cx(button, "border border-rule-strong text-ink hover:border-ink-faint")}>{t("familyButton")}</button>
      </form>
      {error && <p role="alert" className="mt-2 text-red">{t("error")}</p>}
      {link && <div className="mt-4"><OneTimeLink label={t("familyNew")} url={link} onDone={() => setLink(undefined)} /></div>}
    </section>
  );
}

const ACTIONS = ["admin.setup", "reviewer.invite", "reviewer.verify", "reviewer.revoke", "reviewer.reinvite",
  "flag.reassign", "family.link_reissue"] as const;

/** Who did what, when: every admin action, newest first. */
function AuditLog({ reloadKey }: { reloadKey: number }) {
  const t = useTranslations("admin");
  const locale = useLocale();
  const [filters, setFilters] = useState({ actor: "", action: "", since: "", until: "" });
  const [rows, setRows] = useState<AuditLogRow[]>();
  const [error, setError] = useState(false);
  const load = useCallback((f: typeof filters) => {
    setError(false);
    api.admin.audit(f).then(setRows).catch(() => setError(true));
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- reload on each admin action, with the filters as they are
  useEffect(() => { load(filters); }, [load, reloadKey]);
  const set = (k: keyof typeof filters) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
    setFilters((f) => ({ ...f, [k]: e.target.value }));

  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("auditTitle")}</h2>
      <form className="mt-3 grid gap-3 sm:grid-cols-[1fr_1fr_160px_160px_auto] sm:items-end"
        onSubmit={(e) => { e.preventDefault(); load(filters); }}>
        <label className="text-sm font-medium text-ink-soft">
          {t("who")}
          <input type="email" value={filters.actor} onChange={set("actor")} className={field} />
        </label>
        <label className="text-sm font-medium text-ink-soft">
          {t("what")}
          <select value={filters.action} onChange={set("action")} className={field}>
            <option value="">{t("anyAction")}</option>
            {ACTIONS.map((a) => <option key={a} value={a}>{t(`action.${a.replace(".", "_")}`)}</option>)}
          </select>
        </label>
        <label className="text-sm font-medium text-ink-soft">
          {t("from")}
          <input type="date" value={filters.since} onChange={set("since")} className={cx(field, "tabular")} />
        </label>
        <label className="text-sm font-medium text-ink-soft">
          {t("to")}
          <input type="date" value={filters.until} onChange={set("until")} className={cx(field, "tabular")} />
        </label>
        <button type="submit" className={cx(button, "border border-rule-strong text-ink hover:border-ink-faint")}>{t("filter")}</button>
      </form>
      {error && <p role="alert" className="mt-2 text-red">{t("error")}</p>}
      {rows && (rows.length === 0 ? <p className="mt-3 text-ink-soft">{t("auditNone")}</p> : (
        <div className="mt-3 overflow-x-auto rounded-card border border-rule">
          <table className="w-full min-w-[560px] text-left text-sm">
            <thead className="bg-paper-sunk text-ink-soft">
              <tr><th className="px-3 py-2 font-semibold">{t("when")}</th><th className="px-3 py-2 font-semibold">{t("who")}</th>
                <th className="px-3 py-2 font-semibold">{t("what")}</th><th className="px-3 py-2 font-semibold">{t("onWhat")}</th></tr>
            </thead>
            <tbody className="divide-y divide-rule">
              {rows.map((r) => (
                <tr key={r.id} className="text-ink">
                  <td className="tabular whitespace-nowrap px-3 py-2">{date(r.at, locale, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</td>
                  <td className="px-3 py-2" translate="no">{r.actor}</td>
                  <td className="px-3 py-2">{ACTIONS.includes(r.action as (typeof ACTIONS)[number]) ? t(`action.${r.action.replace(".", "_")}`) : r.action}</td>
                  <td className="tabular px-3 py-2 text-ink-soft" translate="no">{r.target}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </section>
  );
}

const SENDER = { resend: "Resend", gmail_api: "Gmail API", smtp: "SMTP" } as const;

/** Today's emails against EMAIL_DAILY_CAP; over it they wait for tomorrow (counts only, never addresses). */
/** Pack photos in the library: while they live in the database, a count against the cap and their size
 * (the free Postgres holds 500 MB). */
function PhotoStorage() {
  const t = useTranslations("admin");
  const locale = useLocale();
  const [u, setU] = useState<Awaited<ReturnType<typeof api.library.usage>>>();
  useEffect(() => {
    api.library.usage().then(setU).catch(() => setU(undefined));
  }, []);
  if (!u) return null;
  const size = u.bytes >= 1024 * 1024 ? `${num(u.bytes / 1024 / 1024, locale, 1)} MB` : `${num(Math.ceil(u.bytes / 1024), locale)} KB`;
  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("storageTitle")}</h2>
      <p className="mt-3 rounded-card border border-rule bg-paper-raised p-4 text-lg font-semibold tabular text-ink">
        {u.storage === "database" && u.cap
          ? t("storageDb", { n: num(u.photos, locale), cap: num(u.cap, locale), size })
          : t("storageSupabase", { n: num(u.photos, locale) })}
      </p>
    </section>
  );
}

/** The public pack check today (Stage G): typed checks, photo reads against PUBLIC_CHECK_DAILY_BUDGET, reports. */
function CheckUsage() {
  const t = useTranslations("admin");
  const locale = useLocale();
  const [u, setU] = useState<Awaited<ReturnType<typeof api.packCheck.usage>>>();
  useEffect(() => {
    api.packCheck.usage().then(setU).catch(() => setU(undefined));
  }, []);
  if (!u) return null;
  return (
    <p className="rounded-card border border-rule bg-paper-raised p-4 text-lg font-semibold tabular text-ink">
      {t("checkUsage", { typed: num(u.typed_today, locale), photos: num(u.photos_today, locale),
        budget: num(u.budget, locale), reports: num(u.reports, locale) })}
    </p>
  );
}

function EmailToday() {
  const t = useTranslations("admin.mail");
  const locale = useLocale();
  const [u, setU] = useState<Awaited<ReturnType<typeof api.admin.email>>>();
  useEffect(() => {
    api.admin.email().then(setU).catch(() => setU(undefined));
  }, []);
  if (!u) return null;
  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("title")}</h2>
      <div className="mt-3 rounded-card border border-rule bg-paper-raised p-4 text-ink">
        {u.transport ? (
          <>
            <p className="text-lg font-semibold tabular">{t("today", { sent: num(u.sent_today, locale), cap: num(u.cap, locale) })}</p>
            <p className="mt-1 text-sm text-ink-soft">{t("via", { sender: SENDER[u.transport] })}</p>
            {u.queued > 0 && (
              <p className="mt-2 inline-flex rounded-2xl border border-amber-line bg-amber-tint px-3 py-1 text-[15px] font-semibold text-amber">
                {t("queued", { n: num(u.queued, locale) })}
              </p>
            )}
          </>
        ) : (
          <p className="text-ink-soft">{t("off")}</p>
        )}
      </div>
    </section>
  );
}

/** Stage G adds these; the places are kept so the admin knows where they will be. */
function Later() {
  const t = useTranslations("admin");
  return (
    <section>
      <h2 className="text-xl font-semibold text-ink">{t("laterTitle")}</h2>
      <ul className="mt-3 grid gap-3 sm:grid-cols-3">
        {(["budget", "reports", "recalls"] as const).map((k) => (
          <li key={k} className="rounded-card border border-dashed border-rule-strong p-4">
            <p className="font-semibold text-ink">{t(`later.${k}`)}</p>
            <p className="mt-1 text-sm text-ink-soft">{t("laterBody")}</p>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Shown once: the server never returns this token again. */
function OneTimeLink({ label, url, onDone }: { label: string; url: string; onDone: () => void }) {
  const t = useTranslations("admin");
  const [copied, setCopied] = useState(false);
  return (
    <div role="status" className="rounded-card border border-neel bg-neel-tint p-4">
      <p className="font-semibold text-ink">{label}</p>
      <p className="mt-1 break-all font-mono text-sm text-ink" translate="no">{url}</p>
      <p className="mt-2 text-sm text-ink-soft">{t("onceWarning")}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        <button type="button" onClick={async () => { try { await navigator.clipboard.writeText(url); setCopied(true); } catch {} }}
          className={cx(button, "border border-rule-strong bg-paper text-ink")}>
          {copied ? <Check aria-hidden size={16} /> : <Copy aria-hidden size={16} />} {copied ? t("copied") : t("copy")}
        </button>
        <button type="button" onClick={onDone} className={cx(button, "text-ink-soft hover:text-ink")}>{t("done")}</button>
      </div>
    </div>
  );
}
