"use client";

import { animate } from "motion/react";
import { useEffect, useRef } from "react";
import { motionAllowed } from "@/lib/motionPref";

const BN = "০১২৩৪৫৬৭৮৯";
const RUN = /[0-9০-৯][0-9০-৯,.]*/g;

/** "৩৩/৩৩" at progress t: every digit run counts up from 0, in its own script (Bangla or Latin). */
function frame(text: string, t: number): string {
  return text.replace(RUN, (run) => {
    const bangla = /[০-৯]/.test(run);
    const latin = run.replace(/[০-৯]/g, (d) => String(BN.indexOf(d))).replace(/,/g, "");
    const decimals = latin.includes(".") ? latin.split(".")[1].length : 0;
    const n = Number(latin);
    if (!Number.isFinite(n)) return run;
    let out = (n * t).toFixed(decimals);
    if (run.includes(",")) out = Number(out).toLocaleString("en-US", { minimumFractionDigits: decimals });
    return bangla ? out.replace(/[0-9]/g, (d) => BN[Number(d)]) : out;
  });
}

/**
 * A number that counts up each time it scrolls into view. The final text is what the server renders, so the
 * real figure is always in the page; with reduced motion or Pause motion it simply stays put.
 */
export function CountUp({ children, ms = 1100 }: { children: string; ms?: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let run: ReturnType<typeof animate> | null = null;
    const play = () => {
      if (!motionAllowed()) return;
      run?.stop();
      // Motion drives the count: 0 to the real figure, easing out
      run = animate(0, 1, { duration: ms / 1000, ease: [0.16, 1, 0.3, 1], onUpdate: (t) => { el.textContent = frame(children, t); } });
    };
    const io = new IntersectionObserver(([e]) => { if (e?.isIntersecting) play(); else { run?.stop(); el.textContent = children; } }, { threshold: 0.6 });
    io.observe(el);
    return () => { io.disconnect(); run?.stop(); el.textContent = children; };
  }, [children, ms]);
  return <span ref={ref}>{children}</span>;
}
