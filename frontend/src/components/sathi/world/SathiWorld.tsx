"use client";

import { useEffect, useRef, useState } from "react";
import { createWorld, type World } from "./engine";
import { CHAT_CONFIG, CLOTH_CONFIG, WORLD_CONFIG, type WorldConfig } from "./entity";
import { motionAllowed, usePauseMotion } from "@/lib/motionPref";

/**
 * Sathi's world behind the open chat: the gradient fills the dialog, the particle body lives in the presence
 * band. Starts one frame after the dialog paints, so opening the chat stays instant. Without WebGL2: a still
 * solid field in the world's own background colour, and the chat works exactly as before.
 */
export function SathiWorld({ onWorld }: { onWorld: (w: World | null) => void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [gl2, setGl2] = useState(true);
  useEffect(() => {
    let w: World | null = null;
    const id = requestAnimationFrame(() => {
      if (!ref.current) return;
      w = createWorld(ref.current, CHAT_CONFIG, true);
      if (!w) setGl2(false);
      onWorld(w);
    });
    return () => { cancelAnimationFrame(id); w?.destroy(); onWorld(null); };
    // mount once; the chat steers the world through onWorld
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return gl2
    ? <canvas ref={ref} aria-hidden className="absolute inset-0 h-full w-full" />
    : <div aria-hidden className="absolute inset-0" style={{ backgroundColor: WORLD_CONFIG.bgColor }} />;
}

/**
 * The landing hero's dyed cloth: the same light in Neel colours, slow and quiet, behind the product card. On any
 * screen with motion allowed, started when the browser is idle (the h1 stays the LCP),
 * and running only while on screen and the tab is visible. Everyone else keeps the CSS cloth.
 */
export function ClothWorld({ config = CLOTH_CONFIG, darkConfig, className = "rounded-[28px]" }: { config?: WorldConfig; darkConfig?: WorldConfig; className?: string }) {
  // any screen size and pointer: only motion must be allowed (one cheap shader pass, no particles)
  const { paused } = usePauseMotion();
  const gate = !paused;
  // an explicit dark theme swaps to darkConfig (when given), rebuilding the light on the fly
  const [dark, setDark] = useState(false);
  useEffect(() => {
    const sync = () => setDark(document.documentElement.dataset.theme === "dark");
    sync();
    const mo = new MutationObserver(sync);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => mo.disconnect();
  }, []);
  const active = dark && darkConfig ? darkConfig : config;
  const ref = useRef<HTMLCanvasElement>(null);
  const [on, setOn] = useState(false);
  useEffect(() => {
    if (!gate) return;
    let w: World | null = null, visible = true;
    const canvas = ref.current;
    if (!canvas) return;
    const sync = () => w?.setRunning(visible && document.visibilityState === "visible" && motionAllowed());
    const io = new IntersectionObserver(([e]) => { visible = !!e?.isIntersecting; sync(); });
    const onMove = (e: PointerEvent) => { const r = canvas.getBoundingClientRect(); w?.pointer(e.clientX - r.left, e.clientY - r.top); };
    const start = () => {
      w = createWorld(canvas, active, false);
      if (!w) return;
      setOn(true);
      io.observe(canvas);
      sync();
    };
    // requestIdleCallback where it exists (not Safari): the h1 stays the LCP; otherwise a short delay
    const idle = typeof requestIdleCallback === "function" ? requestIdleCallback(start, { timeout: 2500 }) : Number(setTimeout(start, 1200));
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("motionpref", sync);
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      if (typeof cancelIdleCallback === "function") cancelIdleCallback(idle);
      clearTimeout(idle);
      io.disconnect();
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("motionpref", sync);
      window.removeEventListener("pointermove", onMove);
      w?.destroy();
    };
  }, [gate, active]);
  if (!gate) return null;
  // a fresh canvas per theme: the old one's WebGL context was lost on destroy and cannot be reused
  return <canvas key={active === config ? "l" : "d"} ref={ref} aria-hidden className={`pointer-events-none absolute inset-0 h-full w-full transition-opacity duration-700 ${className}`} style={{ opacity: on ? 1 : 0 }} />;
}
