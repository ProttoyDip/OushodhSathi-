"use client";

import { Eye, EyeOff } from "lucide-react";
import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { FamilyHeader, familyWidth } from "@/components/Chrome";
import { api, ApiError, type AccountFamily, type AccountUser } from "@/lib/api";
import { cx } from "@/lib/format";

/** The same field look as /start: 48px tall, 18px text (DESIGN.md, elder-friendly floor). */
export const field = "mt-1 block h-12 w-full rounded-md border border-rule-strong bg-paper-raised px-3 text-lg text-ink";

/** One column, one job: the account screens (sign in, sign up, reset, family). */
export function AccountPage({ title, intro, children, wide }: {
  title: string; intro?: string; children: React.ReactNode; wide?: boolean;
}) {
  return (
    <>
      <FamilyHeader back="/" />
      <main className={cx("mx-auto w-full px-4 pb-16 pt-4 lg:pt-8", wide ? familyWidth : "max-w-[480px]")}>
        <h1 className="font-bn-display text-[32px] leading-[1.2] lg:text-[40px]">{title}</h1>
        {intro && <p className="mt-2 max-w-[60ch] text-ink-soft">{intro}</p>}
        <div className="mt-6">{children}</div>
      </main>
    </>
  );
}

export function Card({ children, as = "div", onSubmit }: {
  children: React.ReactNode; as?: "div" | "form"; onSubmit?: (e: React.FormEvent) => void;
}) {
  const cls = "grid gap-4 rounded-card border border-rule bg-paper-raised p-5 lg:p-6";
  return as === "form" ? <form onSubmit={onSubmit} className={cls}>{children}</form> : <div className={cls}>{children}</div>;
}

export function Field({ label, ...input }: { label: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="text-base text-ink-soft">
      {label}
      <input {...input} className={field} />
    </label>
  );
}

/** A password box with a Show / Hide button (people on phones mistype hidden passwords). */
export function PasswordField({ label, value, onChange, autoComplete, hint }: {
  label: string; value: string; onChange: (v: string) => void; autoComplete: "current-password" | "new-password"; hint?: string;
}) {
  const t = useTranslations("account");
  const [shown, setShown] = useState(false);
  return (
    <label className="text-base text-ink-soft">
      {label}
      <span className="relative mt-1 block">
        <input type={shown ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)} required
          minLength={autoComplete === "new-password" ? 10 : undefined} maxLength={200} autoComplete={autoComplete}
          className={cx(field, "mt-0 pr-24")} />
        <button type="button" onClick={() => setShown((s) => !s)} aria-pressed={shown}
          className="absolute inset-y-0 right-0 inline-flex min-w-11 items-center gap-1.5 px-3 text-[15px] font-medium text-neel">
          {shown ? <EyeOff aria-hidden size={18} /> : <Eye aria-hidden size={18} />} {shown ? t("hide") : t("show")}
        </button>
      </span>
      {hint && <span className="mt-1 block text-[15px] text-ink-faint">{hint}</span>}
    </label>
  );
}

export function Tick({ checked, onChange, required, children }: {
  checked: boolean; onChange: (v: boolean) => void; required?: boolean; children: React.ReactNode;
}) {
  return (
    <label className="flex min-h-12 cursor-pointer items-start gap-3 text-base text-ink">
      <input type="checkbox" checked={checked} required={required} onChange={(e) => onChange(e.target.checked)}
        className="mt-0.5 h-6 w-6 shrink-0 cursor-pointer accent-[var(--neel)]" />
      <span>{children}</span>
    </label>
  );
}

export function Note({ tone = "info", children }: { tone?: "info" | "error" | "done"; children: React.ReactNode }) {
  return (
    <p role={tone === "error" ? "alert" : "status"} className={cx("rounded-card border p-4",
      tone === "error" ? "border-red-line bg-red-tint text-red"
        : tone === "done" ? "border-green-line bg-green-tint text-ink" : "border-rule bg-paper-sunk text-ink-soft")}>
      {children}
    </p>
  );
}

/** Who is signed in: undefined while loading, null when signed out. */
export function useMe() {
  const [me, setMe] = useState<{ user: AccountUser; families: AccountFamily[] } | null | undefined>(undefined);
  useEffect(() => {
    api.account.me().then(setMe).catch((e) => setMe(e instanceof ApiError && e.status === 401 ? null : null));
  }, []);
  return me;
}

/** A `next` link back after signing in, only ever to a path on this site. */
export function safeNext(raw: string | null): string {
  return raw && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/family";
}
