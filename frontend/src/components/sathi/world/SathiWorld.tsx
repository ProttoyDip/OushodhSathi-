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
 * and alive only near the viewport (running only while the tab is visible). Everyone else keeps the CSS cloth.
 */
export function ClothWorld({ config = CLOTH_CONFIG, darkConfig, className = "rounded-[28px]" }: { config?: WorldConfig; darkConfig?: WorldConfig; className?: string }) {
  // any screen size and pointer: only motion must be allowed (one cheap shader pass, no particles)
  const { paused } = usePauseMotion();
  const gate = !paused;
  // an explicit dark theme swaps to darkConfig (when given), rebuilding the light on the fly
  const [dark, setDark] = useState(false);
  useEffect(() => {
    // the page's real paper colour decides: covers the toggle, the system setting and the landing's forced light
    const sync = () => {
      const hex = getComputedStyle(ref.current ?? document.body).getPropertyValue("--paper").trim();
      const n = parseInt(hex.slice(1), 16);
      setDark(/^#[0-9a-f]{6}$/i.test(hex) && ((n >> 16) & 255) + ((n >> 8) & 255) + (n & 255) < 384);
    };
    sync();
    const mo = new MutationObserver(sync);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme", "class"] });
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    mq.addEventListener("change", sync);
    return () => { mo.disconnect(); mq.removeEventListener("change", sync); };
  }, []);
  const active = dark && darkConfig ? darkConfig : config;
  const ref = useRef<HTMLCanvasElement>(null);
  const [on, setOn] = useState(false);
  const [gen, setGen] = useState(0); // a new canvas each time the light is torn down (a lost context can't be reused)
  useEffect(() => {
    if (!gate) return;
    const canvas = ref.current;
    if (!canvas) return;
    let w: World | null = null, near = false, ready = false;
    const sync = () => w?.setRunning(near && document.visibilityState === "visible" && motionAllowed());
    const build = () => {
      if (w || !ready || !near) return;
      w = createWorld(canvas, active, false);
      if (w) { setOn(true); sync(); }
    };
    // a page holds a dozen of these and browsers cap live WebGL contexts (~16): one exists only near the viewport
    const io = new IntersectionObserver(([e]) => {
      near = !!e?.isIntersecting;
      if (near) build();
      else if (w) { w.destroy(); w = null; setOn(false); setGen((g) => g + 1); }
    }, { rootMargin: "300px 0px" });
    io.observe(canvas);
    const start = () => { ready = true; build(); };
    // requestIdleCallback where it exists (not Safari): the h1 stays the LCP; otherwise a short delay
    const idle = typeof requestIdleCallback === "function" ? requestIdleCallback(start, { timeout: 2500 }) : Number(setTimeout(start, 1200));
    const onMove = (e: PointerEvent) => { const r = canvas.getBoundingClientRect(); w?.pointer(e.clientX - r.left, e.clientY - r.top); };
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
  }, [gate, active, gen]);
  if (!gate) return null;
  // a fresh canvas per theme: the old one's WebGL context was lost on destroy and cannot be reused
  return <canvas key={`${dark && darkConfig ? "d" : "l"}-${gen}`} ref={ref} aria-hidden className={`pointer-events-none absolute inset-0 h-full w-full transition-opacity duration-700 ${className}`} style={{ opacity: on ? 1 : 0 }} />;
}
