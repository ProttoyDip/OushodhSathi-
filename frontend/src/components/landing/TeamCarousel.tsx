"use client";

import { ChevronLeft, ChevronRight, ExternalLink, Pause, Play } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { cx } from "@/lib/format";
import { usePauseMotion } from "@/lib/motionPref";

export type Member = { name: string; role: string; photo: string; github: string };

const EVERY_MS = 3000;
const SWIPE_PX = 60;

/**
 * The team, one person at a time: the photo with the card laid over it. It moves on by itself while on screen
 * (paused on hover or focus, and by its own Pause button: WCAG 2.2.2); arrows, dots, a swipe and the arrow keys
 * move it by hand. With reduced motion or Pause motion it never moves on its own.
 */
export function TeamCarousel({ members, labels }: {
  members: readonly Member[];
  labels: { prev: string; next: string; pause: string; play: string; region: string; goTo: string };
}) {
  const { paused: still } = usePauseMotion();
  const [[i, dir], setSlide] = useState<[number, number]>([0, 1]);
  const [stopped, setStopped] = useState(false);
  const [held, setHeld] = useState(false); // hover or focus inside
  const [seen, setSeen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const n = members.length;
  const go = (d: number) => setSlide(([k]) => [(k + d + n) % n, d]);
  const to = (k: number) => setSlide(([c]) => [k, k >= c ? 1 : -1]);

  useEffect(() => {
    const io = new IntersectionObserver(([e]) => setSeen(!!e?.isIntersecting), { threshold: 0.4 });
    if (ref.current) io.observe(ref.current);
    return () => io.disconnect();
  }, []);
  useEffect(() => {
    if (still || stopped || held || !seen) return;
    const t = window.setTimeout(() => go(1), EVERY_MS);
    return () => window.clearTimeout(t);
    // go only uses the setter
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [i, still, stopped, held, seen]);

  const m = members[i];
  const slide = {
    initial: (d: number) => ({ opacity: 0, x: still ? 0 : d * 40 }),
    animate: { opacity: 1, x: 0 },
    exit: (d: number) => ({ opacity: 0, x: still ? 0 : d * -40 }),
  };
  const round = "press inline-flex h-12 w-12 items-center justify-center rounded-full border border-rule-strong bg-paper-raised text-ink shadow-soft hover:border-neel";

  return (
    <div ref={ref} role="region" aria-roledescription="carousel" aria-label={labels.region}
      onMouseEnter={() => setHeld(true)} onMouseLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setHeld(false); }}
      onKeyDown={(e) => { if (e.key === "ArrowRight") go(1); if (e.key === "ArrowLeft") go(-1); }}>
      <AnimatePresence mode="wait" custom={dir} initial={false}>
        <motion.div key={m.github} custom={dir} variants={slide} initial="initial" animate="animate" exit="exit"
          transition={{ duration: 0.35, ease: [0.16, 1, 0.3, 1] }}
          drag={still ? false : "x"} dragConstraints={{ left: 0, right: 0 }} dragElastic={0.2}
          onDragEnd={(_, info) => { if (Math.abs(info.offset.x) > SWIPE_PX) { setStopped(true); go(info.offset.x < 0 ? 1 : -1); } }}
          aria-live={stopped || still ? "polite" : "off"}
          className="flex cursor-grab touch-pan-y select-none flex-col items-center active:cursor-grabbing md:flex-row">
          <Image src={m.photo} alt={m.name} width={480} height={600} draggable={false} priority={i === 0}
            sizes="(min-width: 768px) 420px, 90vw"
            className="aspect-[4/5] w-full max-w-[280px] shrink-0 rounded-[24px] border border-rule object-cover md:w-[420px] md:max-w-none" />
          <div className="relative z-10 -mt-16 w-[88%] max-w-[520px] rounded-[24px] border border-rule bg-paper-raised p-6 shadow-soft md:-ml-20 md:mt-0 md:w-auto md:flex-1 md:p-8">
            <p className="text-[15px] font-medium text-ink-faint">{i + 1} / {n}</p>
            <h3 className="mt-2 font-display text-[clamp(26px,3vw,36px)] leading-tight text-ink">{m.name}</h3>
            <p className="mt-2 text-lg text-ink-soft">{m.role}</p>
            <a href={`https://github.com/${m.github}`} target="_blank" rel="noreferrer"
              className="press mt-6 inline-flex min-h-11 items-center gap-2 rounded-chip bg-neel px-4 text-[15px] font-semibold text-on-neel hover:bg-neel-hover">
              github.com/{m.github} <ExternalLink aria-hidden size={14} />
            </a>
          </div>
        </motion.div>
      </AnimatePresence>

      <div className="mt-8 flex flex-wrap items-center justify-center gap-4">
        <button type="button" onClick={() => { setStopped(true); go(-1); }} aria-label={labels.prev} className={round}><ChevronLeft aria-hidden size={22} /></button>
        <div className="flex">
          {members.map((p, k) => (
            <button key={p.github} type="button" onClick={() => { setStopped(true); to(k); }}
              aria-label={labels.goTo.replace("{name}", p.name)} aria-current={k === i ? "true" : undefined}
              className="grid h-11 w-8 place-items-center">
              <span className={cx("h-2.5 rounded-full transition-[width,background-color] duration-300", k === i ? "w-6 bg-neel" : "w-2.5 bg-rule-strong")} />
            </button>
          ))}
        </div>
        <button type="button" onClick={() => { setStopped(true); go(1); }} aria-label={labels.next} className={round}><ChevronRight aria-hidden size={22} /></button>
        {!still && (
          <button type="button" aria-pressed={stopped} onClick={() => setStopped((s) => !s)}
            className="inline-flex h-11 items-center gap-2 rounded-chip border border-rule px-4 text-[15px] font-medium text-ink-soft hover:text-ink">
            {stopped ? <Play aria-hidden size={15} /> : <Pause aria-hidden size={15} />} {stopped ? labels.play : labels.pause}
          </button>
        )}
      </div>
    </div>
  );
}
