import { cx } from "@/lib/format";

/**
 * The app icon: two cupped hands in a kantha running stitch holding a tilted indigo-and-white capsule
 * (docs/brand/icon/icon.svg, inlined so the header has no extra request or flash). Its colours are fixed:
 * the brand icon does not follow the theme.
 */
export function BrandMark({ size = 28, className }: { size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 1024 1024" aria-hidden className={cx("shrink-0", className)}>
      <rect width="1024" height="1024" rx="229.0688" fill="#2A3B91"/>
      <g transform="translate(184.32 211.84511999999995) scale(0.65536)">  <path d="M 288 900 C 250 840 190 792 140 742 C 80 682 48 602 44 520 C 42 420 48 320 56 248 A 29 29 0 0 1 114 250 L 118 330 L 128 196 A 29 29 0 0 1 186 196 L 190 410 M 196 400 L 200 312 A 25 25 0 0 1 250 312 L 254 452" stroke="#F3F5F9" strokeWidth="24" strokeLinecap="round" strokeLinejoin="round" strokeDasharray="30 17" fill="none"/>
      <path d="M 430 900 C 424 816 380 742 330 692 C 272 634 204 556 156 492 A 24 24 0 0 1 196 466 C 238 520 292 590 348 642" stroke="#F3F5F9" strokeWidth="24" strokeLinecap="round" strokeLinejoin="round" strokeDasharray="30 17" fill="none"/>
      <path d="M 712 900 C 750 840 810 792 860 742 C 920 682 952 602 956 520 C 958 420 952 320 944 248 A 29 29 -0 0 0 886 250 L 882 330 L 872 196 A 29 29 -0 0 0 814 196 L 810 410 M 804 400 L 800 312 A 25 25 -0 0 0 750 312 L 746 452" stroke="#F3F5F9" strokeWidth="24" strokeLinecap="round" strokeLinejoin="round" strokeDasharray="30 17" fill="none"/>
      <path d="M 570 900 C 576 816 620 742 670 692 C 728 634 796 556 844 492 A 24 24 -0 0 0 804 466 C 762 520 708 590 652 642" stroke="#F3F5F9" strokeWidth="24" strokeLinecap="round" strokeLinejoin="round" strokeDasharray="30 17" fill="none"/>
      <g transform="rotate(12 515 330)">
      <path d="M 397.0 330.0 V 148.0 A 118.0 118.0 0 0 1 633.0 148.0 V 330.0 Z" fill="#98A8F6"/>
      <path d="M 397.0 330.0 V 512.0 A 118.0 118.0 0 0 0 633.0 512.0 V 330.0 Z" fill="#F3F5F9"/>
      <path d="M 435.0 304.0 V 148.0 A 80.0 80.0 0 0 1 595.0 148.0 V 304.0" stroke="#F3F5F9" strokeDasharray="18 12" strokeLinecap="round" fill="none" strokeWidth="8"/>
      <path d="M 435.0 356.0 V 512.0 A 80.0 80.0 0 0 0 595.0 512.0 V 356.0" stroke="#2A3B91" strokeDasharray="18 12" strokeLinecap="round" fill="none" strokeWidth="8"/>
      <line x1="397.0" y1="330.0" x2="633.0" y2="330.0" stroke="#F3F5F9" strokeWidth="0.006"/>
      <rect x="397.0" y="30.0" width="236" height="600" rx="118.0" fill="none" stroke="#F3F5F9" strokeWidth="0.01"/>
      </g></g>
    </svg>
  );
}

/** The wordmark: icon, then ওষুধসাথী (Anek Bangla 600) and OushodhSathi (Poppins 500, upright) on one baseline. */
export function Wordmark({ className, compact = false }: { className?: string; compact?: boolean }) {
  return (
    <span className={cx("inline-flex items-center gap-2 text-ink", className)}>
      <BrandMark />
      <span className="flex items-baseline gap-2">
        <span lang="bn" className="font-brand-bn text-[22px] leading-none text-ink">ওষুধসাথী</span>
        {!compact && (
          <span lang="en" className="font-brand hidden text-[19px] leading-none text-ink-soft sm:inline">OushodhSathi</span>
        )}
      </span>
    </span>
  );
}
