import { ArrowLeft } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { getTranslations } from "next-intl/server";
import { Suspense } from "react";
import { Wordmark } from "@/components/BrandMark";
import { LangToggle, ThemeToggle } from "@/components/Chrome";
import { PackCheck } from "@/components/check/PackCheck";
import { stickyBar } from "@/lib/layout";

export const metadata: Metadata = {
  title: "Check a medicine pack",
  description: "Compare what a medicine pack says with the register, recall notices and reference prices, with sources and dates.",
};

/** The public pack check (Stage G). Open to everyone; no account needed. */
export default async function CheckPage() {
  const t = await getTranslations("check");
  const back = await getTranslations("legal");
  return (
    <div className="min-h-dvh">
      <div className={stickyBar}>
        <nav aria-label="Main" className="mx-auto flex max-w-[1200px] items-center justify-between gap-3 px-5 py-3 sm:px-8">
          <Link href="/" className="inline-flex h-11 items-center gap-2 rounded-chip pr-2 text-[15px] font-medium text-ink-soft hover:text-ink">
            <ArrowLeft aria-hidden size={18} /> <span className="sr-only">{back("back")}</span> <Wordmark />
          </Link>
          <div className="flex items-center gap-2">
            <ThemeToggle className="h-11 w-11" />
            <LangToggle className="h-11" />
          </div>
        </nav>
      </div>
      <main className="mx-auto max-w-[760px] px-5 pb-20 pt-10 sm:px-8 lg:pt-16">
        <h1 className="font-bn-display text-[32px] leading-[1.2] text-ink lg:text-[44px]">{t("title")}</h1>
        <p className="mt-4 text-lg leading-relaxed text-ink-soft">{t("intro")}</p>
        {/* ?qr= and ?brand= prefill the form (the QR route); useSearchParams needs a Suspense boundary */}
        <Suspense>
          <PackCheck />
        </Suspense>
      </main>
    </div>
  );
}
