"use client";

import { useMotionValue, useSpring } from "motion/react";
import { useEffect, useState } from "react";
import { motionAllowed } from "@/lib/motionPref";

/** Layers ease after the cursor instead of tracking it. */
export const DEPTH_SPRING = { stiffness: 50, damping: 18, mass: 0.9 };

/**
 * Cursor-driven motion runs only with a fine pointer that can hover, on a screen at least 1024px wide, with
 * motion allowed (no reduced motion, Pause motion off). Everyone else gets the still page.
 */
export function useFinePointerMotion(): boolean {
  const [ok, setOk] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(hover: hover) and (pointer: fine) and (min-width: 1024px)");
    const update = () => setOk(mq.matches && motionAllowed());
    update();
    mq.addEventListener("change", update);
    window.addEventListener("motionpref", update);
    return () => {
      mq.removeEventListener("change", update);
      window.removeEventListener("motionpref", update);
    };
  }, []);
  return ok;
}

/**
 * The pointer over the viewport, -1..1 on each axis, through the slow depth spring. Motion values only:
 * moving the mouse never re-renders React. Back to 0 when the pointer leaves or the gate closes.
 */
export function usePointerDepth() {
  const enabled = useFinePointerMotion();
  const px = useMotionValue(0);
  const py = useMotionValue(0);
  const x = useSpring(px, DEPTH_SPRING);
  const y = useSpring(py, DEPTH_SPRING);
  useEffect(() => {
    px.set(0);
    py.set(0);
    if (!enabled) return;
    const onMove = (e: PointerEvent) => {
      px.set((e.clientX / window.innerWidth) * 2 - 1);
      py.set((e.clientY / window.innerHeight) * 2 - 1);
    };
    const onLeave = () => { px.set(0); py.set(0); };
    window.addEventListener("pointermove", onMove, { passive: true });
    document.documentElement.addEventListener("pointerleave", onLeave);
    return () => {
      window.removeEventListener("pointermove", onMove);
      document.documentElement.removeEventListener("pointerleave", onLeave);
    };
  }, [enabled, px, py]);
  return { x, y, enabled };
}
