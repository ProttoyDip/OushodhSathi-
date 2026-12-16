"use client";

import { ArrowLeft, Check, Clock, ExternalLink, Upload } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Wordmark } from "@/components/BrandMark";
import { LangToggle, ThemeToggle } from "@/components/Chrome";
import { useMe } from "@/components/account/AccountUi";
import { api, API_URL, ApiError, type LibraryImage, type LibraryInfo } from "@/lib/api";
import { cx } from "@/lib/format";
import { useApi } from "@/lib/useApi";

const field = "mt-1.5 block w-full rounded-md border border-rule-strong bg-paper px-3 text-base text-ink";
const button = "press inline-flex h-11 items-center justify-center gap-2 rounded-card px-4 font-semibold transition-colors disabled:opacity-60";
const MAX = 200 * 1024;

/** Stage D: the team's medicine library. Pack photos and "What it's for" lines reach families only once approved
 * (text by a pharmacist; photos by a pharmacist or the admin). The server checks every permission. */
export default function LibraryPage() {
  const t = useTranslations("library");
  const me = useMe();
  const lib = useApi(() => api.library.list(), []);
  const status = lib.error instanceof ApiError ? lib.error.status : 0;
  const pharmacist = me?.user.role === "reviewer_pharmacist";

  return (
    <main className="mx-auto min-h-dvh max-w-[960px] px-6 py-10">
      <div className="mb-8 flex items-center justify-between gap-2">
        <Link href="/" className="-ml-2 inline-flex h-11 items-center gap-1.5 rounded-chip px-2 font-medium text-ink-soft hover:text-ink">
          <ArrowLeft aria-hidden size={18} /> <Wordmark />
        </Link>
        <div className="flex items-center gap-2">
          <ThemeToggle className="h-11 w-11" />
          <LangToggle className="h-11" />
        </div>
      </div>
      <h1 className="font-display text-[36px] leading-[1.1] text-ink">{t("title")}</h1>
      <p className="mt-2 max-w-[60ch] text-ink-soft">{t("body")}</p>

      {status === 401 ? (
        <div className="mt-8 grid max-w-[480px] gap-3">
          <p className="text-ink-soft">{t("signIn")}</p>
          <div className="flex flex-wrap gap-2">
            <Link href="/review" className={cx(button, "bg-neel text-paper")}>{t("signInPharmacist")}</Link>
            <Link href="/admin" className={cx(button, "border border-rule text-ink")}>{t("signInAdmin")}</Link>
          </div>
        </div>
      ) : status === 403 ? (
        <p role="alert" className="mt-8 rounded-md border border-red-line bg-red-tint px-3 py-2 text-red">{t("notAllowed")}</p>
      ) : lib.error ? (
        <p role="alert" className="mt-8 text-red">{t("error")}</p>
      ) : lib.data ? (
        <div className="mt-10 grid grid-cols-[minmax(0,1fr)] gap-12">
          <Texts rows={lib.data.generic_info} pharmacist={pharmacist} reload={lib.reload} />
          <Photos rows={lib.data.images} pharmacist={pharmacist} reload={lib.reload} />
        </div>
      ) : null}
    </main>
  );
}

function Status({ approvedBy, demo }: { approvedBy: string | null; demo?: boolean }) {
  const t = useTranslations("library");
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
      <span className={cx(
        "inline-flex min-h-7 items-center gap-1.5 rounded-2xl border px-2.5 text-sm font-medium",
        approvedBy ? "border-rule text-green" : "border-amber-line bg-amber-tint text-amber",
      )}>
        {approvedBy ? <Check aria-hidden size={14} className="shrink-0" /> : <Clock aria-hidden size={14} className="shrink-0" />}
        {approvedBy ? t("approvedBy", { name: approvedBy }) : t("waiting")}
      </span>
      {demo && <span className="text-sm text-ink-soft">{t("demo")}</span>}
    </span>
  );
}

function Texts({ rows, pharmacist, reload }: { rows: LibraryInfo[]; pharmacist: boolean; reload: () => void }) {
  const t = useTranslations("library");
  const [f, setF] = useState({ generic: "", used_for_bn: "", used_for_en: "", source_url: "", review_by: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError(undefined);
    try {
      await action();
      reload();
      return true;
    } catch {
      setError(t("error"));
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="texts-h">
      <h2 id="texts-h" className="text-2xl font-semibold text-ink">{t("textTitle")}</h2>
      <p className="mt-1 max-w-[60ch] text-ink-soft">{t("textNote")}</p>
      <form
        className="mt-5 grid gap-4 rounded-card border border-rule bg-paper-raised p-5 sm:grid-cols-2"
        onSubmit={async (e) => {
          e.preventDefault();
          const { generic, review_by, ...body } = f;
          if (await run(() => api.library.putInfo(generic.trim(), { ...body, ...(review_by ? { review_by } : {}) })))
            setF({ generic: "", used_for_bn: "", used_for_en: "", source_url: "", review_by: "" });
        }}
      >
        <label className="block font-medium text-ink">{t("generic")}
          <input required maxLength={80} value={f.generic} onChange={set("generic")} className={cx(field, "h-11")} />
        </label>
        <label className="block font-medium text-ink">{t("sourceUrl")}
          <input required type="url" pattern="https://.*" maxLength={500} value={f.source_url} onChange={set("source_url")} className={cx(field, "h-11")} />
        </label>
        <label className="block font-medium text-ink">{t("usedForBn")}
          <textarea required lang="bn" maxLength={400} rows={3} value={f.used_for_bn} onChange={set("used_for_bn")} className={cx(field, "py-2")} />
        </label>
        <label className="block font-medium text-ink">{t("usedForEn")}
          <textarea required lang="en" maxLength={400} rows={3} value={f.used_for_en} onChange={set("used_for_en")} className={cx(field, "py-2")} />
        </label>
        <label className="block font-medium text-ink">{t("reviewBy")}
          <input type="date" value={f.review_by} onChange={set("review_by")} className={cx(field, "h-11")} />
        </label>
        <div className="flex items-end">
          <button type="submit" disabled={busy} className={cx(button, "w-full bg-neel text-paper")}>{t("save")}</button>
        </div>
        {error && <p role="alert" className="text-red sm:col-span-2">{error}</p>}
      </form>

      {rows.length === 0 ? <p className="mt-5 text-ink-soft">{t("empty")}</p> : (
        <ul className="mt-5 grid gap-3">
          {rows.map((r) => (
            <li key={r.generic} className="rounded-card border border-rule bg-paper-raised p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-lg font-semibold text-ink">{r.generic}</p>
                <Status approvedBy={r.approved_by} demo={!!r.is_demo} />
              </div>
              <p lang="bn" className="mt-2 text-ink">{r.used_for_bn}</p>
              <p lang="en" className="mt-1 text-ink-soft">{r.used_for_en}</p>
              <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-soft">
                <span>{t("writtenBy", { name: r.written_by })}</span>
                {r.source_url && (
                  <a href={r.source_url} target="_blank" rel="noreferrer" className="inline-flex min-h-8 items-center gap-1 underline">
                    {hostOf(r.source_url)} <ExternalLink aria-hidden size={13} />
                  </a>
                )}
              </div>
              {!r.approved_by && (
                pharmacist ? (
                  <button type="button" disabled={busy} onClick={() => run(() => api.library.approveInfo(r.generic))}
                    className={cx(button, "mt-3 border border-neel text-neel")}>
                    <Check aria-hidden size={18} /> {t("approve")}
                  </button>
                ) : <p className="mt-3 text-sm text-ink-soft">{t("pharmacistOnly")}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function Photos({ rows, pharmacist, reload }: { rows: LibraryImage[]; pharmacist: boolean; reload: () => void }) {
  const t = useTranslations("library");
  const [meta, setMeta] = useState({ brand: "", strength: "", source: "", licence: "" });
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const set = (k: keyof typeof meta) => (e: React.ChangeEvent<HTMLInputElement>) => setMeta({ ...meta, [k]: e.target.value });

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = e.currentTarget;
    if (!file) return;
    if (file.size > MAX) return setError(t("tooBig"));
    setBusy(true);
    setError(undefined);
    try {
      await api.library.upload(file, { brand: meta.brand.trim(), strength: meta.strength.trim(), source: meta.source.trim(), licence: meta.licence.trim() });
      setMeta({ brand: "", strength: "", source: "", licence: "" });
      setFile(null);
      form.reset();
      reload();
    } catch (err) {
      const s = err instanceof ApiError ? err.status : 0;
      setError(s === 413 ? t("tooBig") : s === 415 ? t("notImage") : s === 507 ? t("full") : t("error"));
    } finally {
      setBusy(false);
    }
  }

  async function approve(id: number) {
    setBusy(true);
    setError(undefined);
    try {
      await api.library.approveImage(id);
      reload();
    } catch {
      setError(t("error"));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="photos-h">
      <h2 id="photos-h" className="text-2xl font-semibold text-ink">{t("photosTitle")}</h2>
      <p className="mt-1 max-w-[60ch] text-ink-soft">{t("photosNote")}</p>
      <form className="mt-5 grid gap-4 rounded-card border border-rule bg-paper-raised p-5 sm:grid-cols-2" onSubmit={submit}>
        <label className="block font-medium text-ink">{t("brand")}
          <input required maxLength={80} value={meta.brand} onChange={set("brand")} className={cx(field, "h-11")} />
        </label>
        <label className="block font-medium text-ink">{t("strength")}
          <input required maxLength={40} placeholder="500 mg" value={meta.strength} onChange={set("strength")} className={cx(field, "h-11")} />
        </label>
        <label className="block font-medium text-ink">{t("source")}
          <input required minLength={3} maxLength={200} value={meta.source} onChange={set("source")} className={cx(field, "h-11")} />
        </label>
        <label className="block font-medium text-ink">{t("licence")}
          <input required minLength={3} maxLength={200} value={meta.licence} onChange={set("licence")} className={cx(field, "h-11")} />
        </label>
        <label className="block font-medium text-ink">{t("file")}
          <input required type="file" accept="image/png,image/jpeg,image/webp" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className={cx(field, "py-2 file:mr-3 file:rounded-md file:border-0 file:bg-neel-tint file:px-3 file:py-1.5 file:text-neel")} />
        </label>
        <div className="sm:col-span-2">
          <button type="submit" disabled={busy || !file} className={cx(button, "bg-neel text-paper")}>
            <Upload aria-hidden size={18} /> {t("upload")}
          </button>
        </div>
        {error && <p role="alert" className="text-red sm:col-span-2">{error}</p>}
      </form>

      {rows.length === 0 ? <p className="mt-5 text-ink-soft">{t("empty")}</p> : (
        <ul className="mt-5 grid gap-3 sm:grid-cols-2">
          {rows.map((r) => (
            <li key={r.id} className="flex gap-4 rounded-card border border-rule bg-paper-raised p-4">
              {/* eslint-disable-next-line @next/next/no-img-element -- a small WebP the team previews before approving */}
              <img src={`${API_URL}/library/images/${r.id}`} alt={t("photoAlt", { brand: r.brand })}
                className="h-20 w-20 shrink-0 rounded-md border border-rule object-cover" />
              <div className="min-w-0 flex-1">
                <p className="text-lg font-semibold text-ink">{r.brand} <span className="tabular font-medium text-ink-soft">{r.strength}</span></p>
                <p className="text-sm text-ink-soft">{r.brand_id ? t("brandId", { name: r.brand_id }) : t("noBrandId")}</p>
                <p className="break-words text-sm text-ink-soft">{r.source} · {r.licence}</p>
                <div className="mt-2"><Status approvedBy={r.approved_by} /></div>
                {!r.approved_by && (
                  <button type="button" disabled={busy} onClick={() => approve(r.id)} className={cx(button, "mt-3 border border-neel text-neel")}>
                    <Check aria-hidden size={18} /> {t("approve")}
                  </button>
                )}
                <Aliases row={r} editable={pharmacist} onSaved={reload} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** "Also known as": other spellings this pack is matched by. A pharmacist edits them (the server checks). */
function Aliases({ row, editable, onSaved }: { row: LibraryImage; editable: boolean; onSaved: () => void }) {
  const t = useTranslations("library");
  const saved: string[] = JSON.parse(row.aliases || "[]");
  const [text, setText] = useState(saved.join(", "));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);
  if (!editable) return saved.length ? <p className="mt-2 text-sm text-ink-soft">{t("aliases")}: {saved.join(", ")}</p> : null;
  return (
    <form className="mt-3 grid gap-2" onSubmit={async (e) => {
      e.preventDefault();
      setBusy(true);
      setError(false);
      try { await api.library.setAliases(row.id, text.split(",").map((a) => a.trim()).filter(Boolean)); onSaved(); }
      catch { setError(true); } finally { setBusy(false); }
    }}>
      <label className="block text-sm font-medium text-ink">{t("aliases")}
        <input value={text} onChange={(e) => setText(e.target.value)} maxLength={600} placeholder={t("aliasesHint")} className={cx(field, "h-11")} />
      </label>
      <button type="submit" disabled={busy} className={cx(button, "w-fit border border-rule text-ink")}>{t("saveAliases")}</button>
      {error && <p role="alert" className="text-sm text-red">{t("error")}</p>}
    </form>
  );
}

function hostOf(url: string) {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}
