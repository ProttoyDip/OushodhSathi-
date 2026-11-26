"use client";

import { Eye } from "lucide-react";
import { animate, motion, useMotionTemplate, useMotionValue, useSpring, useTransform, type MotionStyle, type MotionValue } from "motion/react";
import { useRef, useState, type ReactNode } from "react";
import { cx } from "@/lib/format";
import { usePauseMotion } from "@/lib/motionPref";

const RADIUS = 120;
const EASE = [0.16, 1, 0.3, 1] as const;
const SPOT_SPRING = { stiffness: 380, damping: 36, mass: 0.6 }; // the lens glides, never snaps

/**
 * The pharmacist's lens: a round lens follows the cursor over the hero shelf and shows, aligned to the pixel,
 * what OushodhSathi reads on each strip (generic, strength, class): holding a strip up to the light. Napa and
 * Ace both read paracetamol 500 mg inside it. Every word comes from the same demo items as the cards. The twin
 * is aria-hidden; the toggle shows the whole twin at once for touch, keyboard and magnifier users.
 */
export function PharmacistLens({ base, twin, label, active, tilt }: {
  base: ReactNode; twin: ReactNode; label: string;
  /** the hero intro has finished (data-step 4) */
  active: boolean;
  /** the card's tilt multiplier: a third while the lens is open, so reading inside it stays steady */
  tilt: MotionValue<number>;
}) {
  const { paused } = usePauseMotion();
  const gate = !paused; // any pointer and width; on touch it is a press-and-hold magnifier
  const [all, setAll] = useState(false);
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const r = useMotionValue(0);
  const sx = useSpring(x, SPOT_SPRING);
  const sy = useSpring(y, SPOT_SPRING);
  const open = useRef(false);
  const style = {
    "--lens-x": useMotionTemplate`${sx}px`,
    "--lens-y": useMotionTemplate`${sy}px`,
    "--lens-r": useMotionTemplate`${r}px`,
  } as MotionStyle;
  const ringLeft = useTransform(() => sx.get() - r.get());
  const ringTop = useTransform(() => sy.get() - r.get());
  const ringSize = useTransform(r, (v) => v * 2);

  const close = () => {
    if (!open.current) return;
    open.current = false;
    tilt.set(1);
    animate(r, 0, { duration: 0.45, ease: EASE });
  };
  const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!gate || !active || all) return;
    if ((e.target as Element).closest("button")) return close();
    const rect = e.currentTarget.getBoundingClientRect();
    const px = e.clientX - rect.left;
    const py = e.clientY - rect.top;
    if (!open.current) {
      open.current = true;
      tilt.set(1 / 3);
      if (r.get() < 1) { x.jump(px); y.jump(py); sx.jump(px); sy.jump(py); }
      animate(r, RADIUS, { duration: 0.6, ease: EASE });
    }
    x.set(px);
    y.set(py);
  };

  return (
    <div>
      <motion.div className={cx("lens relative", all && "lens-all")} style={style} onPointerMove={onMove} onPointerDown={onMove} onPointerUp={(e) => { if (e.pointerType !== "mouse") close(); }} onPointerLeave={close}>
        <div className="lens-base">{base}</div>
        <div aria-hidden className="lens-twin pointer-events-none absolute inset-0">{twin}</div>
        {!all && (
          <motion.span aria-hidden className="lens-ring pointer-events-none absolute rounded-full"
            style={{ left: ringLeft, top: ringTop, width: ringSize, height: ringSize }} />
        )}
      </motion.div>
      <button type="button" aria-pressed={all} onClick={() => { close(); setAll((a) => !a); }}
        className="press mt-3 inline-flex min-h-11 items-center gap-2 rounded-chip border border-rule-strong bg-paper-raised px-4 text-[15px] font-semibold text-ink hover:border-neel">
        <Eye aria-hidden size={17} /> {label}
      </button>
    </div>
  );
}
