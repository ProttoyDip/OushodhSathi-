"use client";

import { useEffect, useRef } from "react";
import { cx } from "@/lib/format";
import { usePauseMotion } from "@/lib/motionPref";
import type { Gaze } from "@/lib/sathiGaze";

/**
 * Sathi's face: a plain lapis orb with two eyes that turn toward the pointer and blink now and then.
 * A calm companion, not a robot: no glow, no gradient, no sparkles. With reduced motion or the
 * "Pause motion" switch the eyes stay still and look ahead. Decorative: the parent owns the name.
 */
export function SathiMark({ size = 28, className, gaze = null, blinkKey = 0 }: {
  size?: number; className?: string;
  /** set: the eyes ease to this point (screen directions, -1..1) instead of following the pointer */
  gaze?: Gaze;
  /** each change blinks once (skipped when motion is paused) */
  blinkKey?: number;
}) {
  const ref = useRef<HTMLSpanElement>(null);
  const { paused } = usePauseMotion();
  const gazeRef = useRef<Gaze>(gaze);
  gazeRef.current = gaze;

  useEffect(() => {
    const el = ref.current;
    if (!el || !gaze || paused) return;
    el.style.setProperty("--ex", `${gaze.x * size * 0.1}px`);
    el.style.setProperty("--ey", `${gaze.y * size * 0.1}px`);
  }, [gaze, paused, size]);

  useEffect(() => {
    const el = ref.current;
    if (!el || !blinkKey || paused) return;
    el.classList.remove("sathi-blink-now");
    void el.offsetWidth; // restart the animation
    el.classList.add("sathi-blink-now");
    const t = window.setTimeout(() => el.classList.remove("sathi-blink-now"), 260);
    return () => window.clearTimeout(t);
  }, [blinkKey, paused]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.setProperty("--ex", "0px");
    el.style.setProperty("--ey", "0px");
    if (paused) return;
    let raf = 0;
    let last = 0;
    const lookAt = (x: number, y: number) => {
      last = Date.now();
      if (gazeRef.current) return; // a state is steering the eyes
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const r = el.getBoundingClientRect();
        const dx = x - (r.left + r.width / 2);
        const dy = y - (r.top + r.height / 2);
        const dist = Math.hypot(dx, dy) || 1;
        const reach = Math.min(1, dist / 240) * size * 0.1; // the eyes travel at most a tenth of the orb
        el.style.setProperty("--ex", `${(dx / dist) * reach}px`);
        el.style.setProperty("--ey", `${(dy / dist) * reach}px`);
      });
    };
    const onPointer = (e: PointerEvent) => lookAt(e.clientX, e.clientY);
    // phones have no hover: follow the finger, and look around now and then when nothing moves
    const onTouch = (e: TouchEvent) => { const t = e.touches[0]; if (t) lookAt(t.clientX, t.clientY); };
    // a fling sends no touch events: the eyes follow the scroll itself, down the page or back up
    let lastY = window.scrollY;
    const onScroll = () => {
      const dy = window.scrollY - lastY;
      lastY = window.scrollY;
      if (!dy) return;
      const r = el.getBoundingClientRect();
      lookAt(r.left + r.width / 2, r.top + r.height / 2 + Math.sign(dy) * 240);
    };
    const glance = window.setInterval(() => {
      if (gazeRef.current || Date.now() - last < 3000) return;
      const k = size * 0.08;
      const away = Math.random() < 0.3;
      el.style.setProperty("--ex", `${away ? 0 : (Math.random() * 2 - 1) * k}px`);
      el.style.setProperty("--ey", `${away ? 0 : (Math.random() * 2 - 1) * k * 0.6}px`);
    }, 2600);
    window.addEventListener("pointermove", onPointer, { passive: true });
    window.addEventListener("pointerdown", onPointer, { passive: true });
    window.addEventListener("touchstart", onTouch, { passive: true });
    window.addEventListener("touchmove", onTouch, { passive: true });
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("pointermove", onPointer);
      window.removeEventListener("pointerdown", onPointer);
      window.removeEventListener("touchstart", onTouch);
      window.removeEventListener("touchmove", onTouch);
      window.clearInterval(glance);
      cancelAnimationFrame(raf);
    };
  }, [paused, size]);

  return (
    <span ref={ref} aria-hidden className={cx("sathi-orb relative inline-block shrink-0 rounded-full bg-neel", className)}
      style={{ width: size, height: size }}>
      <span className="sathi-eyes absolute inset-0">
        <span className="sathi-eye" style={{ left: "31%" }} />
        <span className="sathi-eye" style={{ left: "56%" }} />
      </span>
    </span>
  );
}
