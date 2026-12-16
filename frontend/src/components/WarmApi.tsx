"use client";

import { usePathname } from "next/navigation";
import { useEffect } from "react";
import { API_URL } from "@/lib/api";

const PAGES = ["/demo", "/check", "/login", "/review"];
const EVERY_MS = 5 * 60_000;
const KEY = "api:warmed";

/**
 * The free API sleeps after 15 quiet minutes (docs/KEEP_AWAKE.md). Opening a page people are likely to use
 * next sends one fire-and-forget /ping, at most once per tab every 5 minutes, so the server is already waking
 * by the time the first real request goes out. Nothing is awaited or shown; ServerWaking covers real requests.
 */
export function WarmApi() {
  const pathname = usePathname();
  useEffect(() => {
    if (pathname !== "/" && !PAGES.some((p) => pathname.startsWith(p))) return;
    try {
      if (Date.now() - Number(sessionStorage.getItem(KEY) || 0) < EVERY_MS) return;
      sessionStorage.setItem(KEY, String(Date.now()));
    } catch {
      // private mode: warm anyway, just without the 5-minute memory
    }
    fetch(`${API_URL}/ping`, { cache: "no-store", keepalive: true }).catch(() => {});
  }, [pathname]);
  return null;
}
