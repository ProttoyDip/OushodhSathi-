/*
 * Waiting for the hosted API to wake (free Render plan: asleep after 15 quiet minutes, up to about a minute to
 * start). While it starts, Render may hold a request open or answer 200 with its own HTML page. Pure helpers,
 * no imports, so they run under node --test; lib/api.ts wires them to fetch.
 */
export const WAKE_EVERY_MS = 5_000;
export const WAKE_LIMIT_MS = 120_000;
export const SLOW_MS = 4_000;

/** Our API never answers a data request with HTML: that is the host's "service waking up" page. */
export function isWakingPage(res: Response): boolean {
  return res.ok && (res.headers.get("content-type") ?? "").includes("text/html");
}

/** Asks every 5 s for up to 120 s. True as soon as the API answers. */
export async function waitAwake(
  healthOk: () => Promise<boolean>,
  { now = Date.now, sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms)) }: {
    now?: () => number; sleep?: (ms: number) => Promise<void>;
  } = {},
): Promise<boolean> {
  const started = now();
  for (;;) {
    if (await healthOk()) return true;
    if (now() - started >= WAKE_LIMIT_MS) return false;
    await sleep(WAKE_EVERY_MS);
  }
}

/**
 * A read that never hangs on a sleeping server: with no answer after slowMs, ask /health. Awake: keep waiting for
 * the first request (never sent twice). Asleep: wait for it to wake, then send again. Null: it never woke.
 * Reads only: a write may already have run.
 */
export async function getOrWake(
  send: () => Promise<Response>,
  { slowMs = SLOW_MS, healthOk, wake }: { slowMs?: number; healthOk: () => Promise<boolean>; wake: () => Promise<boolean> },
): Promise<Response | null> {
  const first = send();
  first.catch(() => {}); // reported by whoever awaits it below
  const late = new Promise<null>((r) => setTimeout(() => r(null), slowMs));
  const quick = await Promise.race([first, late]);
  if (quick) return quick;
  if (await healthOk()) return first;
  return (await wake()) ? send() : null;
}
