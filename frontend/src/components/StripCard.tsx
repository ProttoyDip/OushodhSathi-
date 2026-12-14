"use client";

import { CalendarClock, CircleHelp, ExternalLink, Globe, ImageOff, Pill, Repeat, ScanEye, Stethoscope } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import Link from "next/link";
import type { CSSProperties, ReactNode } from "react";
import { API_URL } from "@/lib/api";
import { cx, expiry, genericName, num } from "@/lib/format";
import type { MedicineItem } from "@/lib/types";

type StripItem = Pick<
  MedicineItem,
  "brand" | "strength" | "expiry" | "prescriber" | "confidence" | "generic" | "match_method" | "match_source"
  | "frequency" | "image_id" | "used_for_bn" | "used_for_en" | "used_for_source"
> & { second_read?: MedicineItem["second_read"]; thumbnail?: string | null; needs_review?: boolean; confirmed?: boolean; aware_group?: MedicineItem["aware_group"]; drug_class?: string | null };

const LOW = 0.75;

/**
 * A piece of medicine strip lying on prescription paper: foil band with blister
 * domes on the left, punched perforation on the right edge.
 */
export function StripCard({
  item,
  children,
  density = "comfortable",
  className,
  style,
  highlight,
  titleAs: Title = "h3",
  reveal = false,
  askHref,
}: {
  item: StripItem;
  children?: ReactNode;
  density?: "comfortable" | "compact";
  className?: string;
  style?: CSSProperties;
  highlight?: "red" | "amber";
  /** The brand line is an h3 in the app; illustrations (the landing page) pass "p" to keep the outline clean. */
  titleAs?: "h2" | "h3" | "p";
  /** the pharmacist's lens (landing hero): the same card showing what is inside: generic as the title, class in the chip */
  reveal?: boolean;
  /** The family's medicine card (Stage D): photo or "No photo yet", generic in both languages, frequency as
   * written, and "What it's for" (only pharmacist-approved text; otherwise a link here to ask the pharmacist). */
  askHref?: string;
}) {
  const t = useTranslations("strip");
  const locale = useLocale();
  const low = item.confidence < LOW;
  const web = item.match_method === "web_unverified";
  const unknown = item.match_method === "not_found" || !item.generic;
  // the OCR second reader saw a different strength or expiry on the same photo
  const secondStrength = item.second_read?.strength === "disagree";
  const secondExpiry = item.second_read?.expiry === "disagree";
  const needsCheck = !item.confirmed && (low || web || unknown || secondStrength || secondExpiry);
  const compact = density === "compact";
  const pct = Math.round(item.confidence * 100);
  const card = askHref !== undefined;
  // the family's own photo (browser only) first, then an approved library photo
  const photo = item.thumbnail ?? (card && item.image_id ? `${API_URL}/medicine-images/${item.image_id}` : null);
  const otherLocale = locale === "bn" ? "en" : "bn";
  const usedFor = locale === "bn" ? (item.used_for_bn ?? item.used_for_en) : (item.used_for_en ?? item.used_for_bn);

  return (
    <article
      style={style}
      className={cx(
        "relative flex overflow-hidden rounded-card bg-paper-raised text-ink",
        needsCheck ? "border-2 border-dashed border-amber" : "border border-rule shadow-soft",
        highlight === "red" && !needsCheck && "border-red-line",
        highlight === "amber" && !needsCheck && "border-amber-line",
        className,
      )}
    >
      {/* foil band */}
      <div
        aria-hidden
        className={cx("foil flex shrink-0 flex-col items-center justify-center gap-2 border-r border-foil-lo", compact ? "w-11" : "w-14")}
      >
        {[0, 1].map((i) => (
          <span
            key={i}
            className={cx("block rounded-full border border-foil-lo", compact ? "h-[18px] w-[18px]" : "h-6 w-6")}
            style={{
              background: "radial-gradient(circle at 34% 30%, var(--foil-hi), var(--foil) 58%, var(--foil-lo))",
              boxShadow: "inset 0 -2px 3px rgb(0 0 0 / 0.16), 0 1px 0 rgb(255 255 255 / 0.4)",
            }}
          />
        ))}
      </div>

      <div className={cx("min-w-0 flex-1", compact ? "p-3 pr-5" : "p-4 pr-6")}>
        {/* the photo floats so the ingredient chip can drop below it when the column is narrow */}
        <div className="flow-root">
          {photo ? (
            // eslint-disable-next-line @next/next/no-img-element -- a short-lived data URL or a small approved WebP
            <img
              src={photo}
              alt={item.thumbnail ? t("photo", { brand: item.brand }) : t("libraryPhoto", { brand: item.brand })}
              className={cx("float-right ml-3 mb-2 rounded-md border border-rule object-cover", compact ? "h-12 w-12" : "h-16 w-16")}
            />
          ) : card && (
            <div className={cx(
              "float-right ml-3 mb-2 flex flex-col items-center justify-center gap-0.5 rounded-md border border-dashed border-rule bg-paper-sunk p-1 text-center text-[13px] leading-tight text-ink-faint",
              compact ? "h-14 w-16" : "h-16 w-20",
            )}>
              <ImageOff aria-hidden size={18} className="shrink-0" />
              {t("noPhoto")}
            </div>
          )}
          <div className="min-w-0">
            <Title className={cx("flex flex-wrap items-baseline gap-x-2 font-semibold leading-tight", compact ? "text-lg" : "text-[22px]")}>
              <span className="break-words">{reveal && item.generic ? genericName(item.generic, locale) : item.brand}</span>
              {item.strength && (
                <span className={cx("tabular font-medium text-ink-soft", compact ? "text-[15px]" : "text-lg")}>{item.strength}</span>
              )}
            </Title>
            <div className="mt-2">
              {item.generic ? (
                <span
                  className={cx(
                    "inline-flex max-w-full items-center rounded-2xl border px-3 py-1 font-medium leading-snug",
                    compact ? "min-h-7 text-sm" : "min-h-8 text-[15px]",
                    reveal
                      ? "border-stitch bg-neel-tint text-neel"
                      : highlight === "red"
                      ? "border-red-line bg-red-tint text-red"
                      : highlight === "amber"
                        ? "border-amber-line bg-amber-tint text-amber"
                        : "border-rule bg-neel-tint text-ink",
                  )}
                >
                  {reveal ? (item.drug_class ?? genericName(item.generic, locale)) : genericName(item.generic, locale)}
                </span>
              ) : null}
              {card && item.generic && genericName(item.generic, otherLocale) !== genericName(item.generic, locale) && (
                <span lang={otherLocale} className="ml-2 text-[15px] text-ink-soft">{genericName(item.generic, otherLocale)}</span>
              )}
              {item.generic ? null : (
                <span className="inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-2xl border border-rule px-3 py-1 text-[15px] leading-snug text-ink-soft">
                  <CircleHelp aria-hidden size={16} className="shrink-0" /> {t("unknownGeneric")}
                </span>
              )}
              {item.aware_group && (
                // WHO AWaRe group of an antibiotic: always the word, never colour alone
                <span className={cx(
                  "ml-1.5 mt-1.5 inline-flex items-center gap-1 rounded-2xl border px-2.5 py-0.5 text-[13px] font-semibold",
                  item.aware_group === "Access" ? "border-rule text-ink-soft" : "border-amber-line bg-amber-tint text-amber",
                )}>
                  <Pill aria-hidden size={13} /> {t("aware", { group: t(`awareGroup.${item.aware_group}`) })}
                </span>
              )}
            </div>
          </div>
        </div>

        <dl className={cx("mt-3 flex flex-wrap gap-x-4 gap-y-1 text-ink-soft", compact ? "text-sm" : "text-base")}>
          <div className="flex items-center gap-1.5">
            <CalendarClock aria-hidden size={16} className="shrink-0" />
            <dt className="sr-only">{t("expiry")}</dt>
            <dd className="tabular">
              {item.expiry ? `${t("expiry")} ${expiry(item.expiry, locale)}` : t("noExpiry")}
            </dd>
          </div>
          {item.prescriber && (
            <div className="flex min-w-0 max-w-full items-center gap-1.5">
              <Stethoscope aria-hidden size={16} className="shrink-0 self-start mt-1" />
              <dt className="sr-only">{t("prescriber")}</dt>
              <dd className="min-w-0 break-words leading-snug">{item.prescriber}</dd>
            </div>
          )}
          {card && item.frequency && (
            <div className="flex basis-full flex-wrap items-center gap-x-1.5">
              <Repeat aria-hidden size={16} className="shrink-0" />
              <dt>{t("frequency")}:</dt>
              <dd className="tabular font-semibold text-ink">{item.frequency}</dd>
            </div>
          )}
        </dl>

        {card && (
          <div className="mt-3 rounded-md border border-rule bg-paper p-3">
            <p className="text-sm font-semibold text-ink-soft">{t("usedFor")}</p>
            {usedFor ? (
              <>
                <p className="mt-1 text-base leading-snug text-ink">{usedFor}</p>
                {item.used_for_source && (
                  <a href={item.used_for_source} target="_blank" rel="noreferrer" className="mt-1 inline-flex min-h-8 items-center gap-1 text-sm text-ink-soft underline">
                    {t("source")}: {safeHost(item.used_for_source)} <ExternalLink aria-hidden size={13} />
                  </a>
                )}
              </>
            ) : (
              <p className="mt-1 text-base leading-snug text-ink-soft">
                {t("usedForPending")}{" "}
                <Link href={askHref} className="inline-flex min-h-8 items-center font-medium text-neel underline">{t("askPharmacist")}</Link>
              </p>
            )}
          </div>
        )}

        {/* confidence */}
        <div className="mt-3 flex items-center gap-3">
          <span className={cx("shrink-0 text-ink-faint", compact ? "text-[13px]" : "text-sm")}>{t("confidence")}</span>
          <div
            role="meter"
            aria-label={t("confidence")}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={pct}
            className="h-1.5 flex-1 overflow-hidden rounded-chip bg-paper-sunk"
          >
            <div className={cx("h-full rounded-chip", low ? "bg-amber" : "bg-neel")} style={{ width: `${pct}%` }} />
          </div>
          <span className={cx("tabular shrink-0 font-medium", low ? "text-amber" : "text-ink-soft", compact ? "text-[13px]" : "text-sm")}>
            {num(pct, locale)}%
          </span>
        </div>

        {needsCheck && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {(low || unknown) && !web && (
              <span className="inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-2xl border border-amber-line bg-amber-tint px-3 py-1 text-[15px] font-semibold leading-snug text-amber">
                <ScanEye aria-hidden size={16} className="shrink-0" />
                {unknown ? t("notFound") : t("checkPlease")}
              </span>
            )}
            {(secondStrength || secondExpiry) && (
              <span className="inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-2xl border border-amber-line bg-amber-tint px-3 py-1 text-[15px] font-semibold leading-snug text-amber">
                <ScanEye aria-hidden size={16} className="shrink-0" />
                {secondStrength && secondExpiry ? t("secondBoth") : secondStrength
                  ? t("secondStrength", { seen: item.second_read?.seen_strengths.join(", ") ?? "" })
                  : t("secondExpiry", { seen: (item.second_read?.seen_expiries ?? []).map((e) => expiry(e, locale)).join(", ") })}
              </span>
            )}
            {web && (
              <span className="inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-2xl border border-amber-line bg-amber-tint px-3 py-1 text-[15px] font-semibold leading-snug text-amber">
                <Globe aria-hidden size={16} className="shrink-0" />
                {t("webUnverified")}
              </span>
            )}
            {web && item.match_source && (
              <a
                href={item.match_source}
                target="_blank"
                rel="noreferrer"
                className="inline-flex min-h-8 items-center gap-1 text-sm text-ink-soft underline"
              >
                {t("source")}: {safeHost(item.match_source)} <ExternalLink aria-hidden size={13} />
              </a>
            )}
          </div>
        )}

        {children && <div className="mt-4">{children}</div>}
      </div>

      {/* punched perforation on the cut edge */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-y-0 right-0 w-[7px]"
        style={{
          backgroundImage: "radial-gradient(circle at 100% 50%, var(--paper) 3.4px, transparent 3.9px)",
          backgroundSize: "100% 14px",
          backgroundRepeat: "repeat-y",
        }}
      />
    </article>
  );
}

function safeHost(url: string) {
  try {
    return new URL(url).host;
  } catch {
    return url;
  }
}
