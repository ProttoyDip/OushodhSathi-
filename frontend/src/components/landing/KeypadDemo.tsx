"use client";

import { Check, Pause, Play, PhoneCall } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef, useState } from "react";
import { SPRING } from "@/components/Motion";
import { cx } from "@/lib/format";
import { usePauseMotion } from "@/lib/motionPref";

export type CallStep = { prompt: string; key: string; answer: string };

const KEYS = ["১", "২", "৩", "৪", "৫", "৬", "৭", "৮", "৯"];
const STEP_MS = 2600;

/**
 * The daily check-in call, played: each prompt is spoken, the right key lights up and is pressed, and the
 * answer is recorded. It plays while on screen (pausable, WCAG 2.2.2); anyone can press the lit key to answer
 * it themselves. With reduced motion or Pause motion it shows every step with its answer, still.
 */
export function KeypadDemo({ steps, pauseLabel, playLabel }: { steps: CallStep[]; pauseLabel: string; playLabel: string }) {
  const { paused: still } = usePauseMotion();
  const [i, setI] = useState(0);
  const [pressed, setPressed] = useState(false);
  const [stopped, setStopped] = useState(false);
  const [seen, setSeen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const io = new IntersectionObserver(([e]) => setSeen(!!e?.isIntersecting), { threshold: 0.4 });
    if (ref.current) io.observe(ref.current);
    return () => io.disconnect();
  }, []);

  const advance = () => {
    setPressed(true);
    window.setTimeout(() => { setPressed(false); setI((n) => (n + 1) % (steps.length + 1)); }, 450);
  };
  useEffect(() => {
    if (still || stopped || !seen) return;
    const t = window.setTimeout(advance, i === steps.length ? 1800 : STEP_MS);
    return () => window.clearTimeout(t);
    // advance only reads setters
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [i, still, stopped, seen, steps.length]);

  const done = still ? steps.length : i;            // answers recorded so far
  const current = still ? null : steps[i] ?? null;  // null: the call has ended, about to start again
  return (
    <div ref={ref}>
      <div className="mt-4 flex min-h-[3.4em] items-start gap-2" aria-live="off">
        <PhoneCall aria-hidden size={18} className={cx("mt-1 shrink-0 text-neel", current && !still && "call-ring")} />
        <p lang="bn" className="text-[17px] leading-[1.7] text-ink">{current ? `“${current.prompt}”` : steps.map((s) => s.prompt).slice(0, 1)[0]}</p>
      </div>
      <div className="mt-3 grid max-w-[240px] grid-cols-3 gap-2">
        {KEYS.map((d) => {
          const lit = current?.key === d;
          return (
            <button key={d} type="button" tabIndex={lit ? 0 : -1} aria-hidden={!lit}
              onClick={() => { if (lit) { setStopped(true); advance(); } }}
              className={cx("grid h-12 place-items-center rounded-full border text-[19px] font-semibold transition-[transform,background-color,color] duration-200",
                lit ? (d === "৯" ? "border-red text-red" : "border-neel text-neel") : "border-rule text-ink-faint",
                lit && pressed && (d === "৯" ? "scale-90 bg-red text-paper-raised" : "scale-90 bg-neel text-on-neel"),
                lit && !pressed && "key-glow")}>
              {d}
            </button>
          );
        })}
      </div>
      <ol lang="bn" className="mt-4 grid gap-1.5 text-[16px]">
        <AnimatePresence initial={false}>
          {steps.slice(0, done).map((s) => (
            <motion.li key={s.prompt} className="flex items-center gap-2 text-ink-soft"
              initial={{ opacity: 0, x: -12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }} transition={SPRING}>
              <Check aria-hidden size={16} className={s.key === "৯" ? "text-red" : "text-green"} /> {s.answer}
            </motion.li>
          ))}
        </AnimatePresence>
      </ol>
      {!still && (
        <button type="button" aria-pressed={stopped} onClick={() => setStopped((s) => !s)}
          className="mt-3 inline-flex h-11 items-center gap-2 rounded-chip border border-rule px-4 text-[15px] font-medium text-ink-soft hover:text-ink">
          {stopped ? <Play aria-hidden size={15} /> : <Pause aria-hidden size={15} />} {stopped ? playLabel : pauseLabel}
        </button>
      )}
    </div>
  );
}
