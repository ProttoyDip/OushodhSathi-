"use client";

import Lenis from "lenis";
import "lenis/dist/lenis.css";
import { useEffect } from "react";
import { usePauseMotion } from "@/lib/motionPref";

/**
 * Smooth wheel scrolling (Lenis). Phones keep their own touch scrolling (Lenis leaves touch alone by default).
 * Off with reduced motion or Pause motion. Sathi's chat and inner scroll areas scroll natively, and while a
 * dialog locks the page (body overflow hidden) the smooth scroll holds still too.
 */
export function SmoothScroll() {
  const { paused } = usePauseMotion();
  useEffect(() => {
    if (paused) return;
    const lenis = new Lenis({
      autoRaf: true,
      lerp: 0.1,
      anchors: true, // Lenis honours scroll-padding-top and each section's scroll-margin, as a native jump does
      allowNestedScroll: true,
      prevent: (node) => !!node.closest("[role=dialog]"),
    });
    const sync = () => (document.body.style.overflow === "hidden" ? lenis.stop() : lenis.start());
    const mo = new MutationObserver(sync);
    mo.observe(document.body, { attributes: true, attributeFilter: ["style"] });
    return () => { mo.disconnect(); lenis.destroy(); };
  }, [paused]);
  return null;
}
