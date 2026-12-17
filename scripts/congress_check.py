"""Congress Day pre-flight (docs/CONGRESS_DAY.md). Read-only; public and demo endpoints only.

    backend/.venv/Scripts/python scripts/congress_check.py

One line per check (PASS/FAIL, ms, detail); exit 1 if any check fails. Waits up to 90 s per API for a
Render cold start. /jobs/tick is called WITHOUT X-Tick-Secret and must be refused: the API answers a
missing or wrong secret with 404 on purpose, so 401, 403 and 404 all pass; 200 (open) and 503
(TICK_SECRET not set on Render) fail. It never reads a pilot household.
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass

import httpx

PILOT_API = "https://oushodhsathi-api.onrender.com"
DEMO_API = "https://oushodhsathi-demo-api.onrender.com"
PILOT_SITE = "https://oushodhsathi.vercel.app"
DEMO_SITE = "https://oushodhsathi-demo.vercel.app"
DEMO_PID = 1  # the seeded household, /p/1 on the demo site


@dataclass
class Result:
    name: str
    ok: bool
    ms: int
    detail: str


def _timed(name: str, fn) -> Result:
    t = time.monotonic()
    try:
        ok, detail = fn()
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        ok, detail = False, type(e).__name__
    return Result(name, ok, int((time.monotonic() - t) * 1000), detail)


def _health(c: httpx.Client, base: str, want_demo: bool, wait_s: float, pause_s: float):
    deadline = time.monotonic() + wait_s
    while True:
        try:
            r = c.get(f"{base}/health", timeout=30)
            if r.status_code == 200:
                got = r.json().get("demo_mode")
                return got is want_demo, f"demo_mode={got}"
            last = f"HTTP {r.status_code}"
        except httpx.HTTPError as e:
            last = type(e).__name__
        if time.monotonic() >= deadline:
            return False, f"{last} after {wait_s:.0f} s"
        time.sleep(pause_s)


def _ping(c: httpx.Client, site: str):
    r = c.get(f"{site}/api/ping", timeout=30)
    return r.status_code == 200 and r.json().get("ok") is True, f"HTTP {r.status_code}"


def _tick_refused(c: httpx.Client, base: str):
    r = c.post(f"{base}/jobs/tick", timeout=30)  # deliberately no X-Tick-Secret
    hint = {200: " (open without a secret)", 503: " (TICK_SECRET not set)"}.get(r.status_code, "")
    return r.status_code in (401, 403, 404), f"HTTP {r.status_code}{hint}"


def _demo_household(c: httpx.Client):
    p = c.get(f"{DEMO_SITE}/api/patients/{DEMO_PID}", timeout=30).json()
    return p.get("is_demo") is True, f"{p.get('name')} is_demo={p.get('is_demo')}"


def _demo_missed(c: httpx.Client):
    kinds = [a["kind"] for a in c.get(f"{DEMO_SITE}/api/patients/{DEMO_PID}/activity", timeout=30).json()]
    hit = [k for k in kinds if k.startswith("missed_")]
    return bool(hit), ",".join(hit) or "no missed_* in the feed"


def run(c: httpx.Client, wait_s: float = 90, pause_s: float = 5) -> list[Result]:
    return [
        _timed("pilot API /health (demo_mode false)", lambda: _health(c, PILOT_API, False, wait_s, pause_s)),
        _timed("demo API /health (demo_mode true)", lambda: _health(c, DEMO_API, True, wait_s, pause_s)),
        _timed("pilot site /api/ping", lambda: _ping(c, PILOT_SITE)),
        _timed("demo site /api/ping", lambda: _ping(c, DEMO_SITE)),
        _timed("pilot /jobs/tick refused without secret", lambda: _tick_refused(c, PILOT_API)),
        _timed("demo seeded household", lambda: _demo_household(c)),
        _timed("demo missed-dose alert in feed", lambda: _demo_missed(c)),
    ]


def report(results: list[Result]) -> int:
    for r in results:
        print(f"{'PASS' if r.ok else 'FAIL'} {r.ms:>6} ms  {r.name}: {r.detail}")
    failed = sum(not r.ok for r in results)
    print(f"{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    with httpx.Client(follow_redirects=True) as client:
        sys.exit(report(run(client)))
