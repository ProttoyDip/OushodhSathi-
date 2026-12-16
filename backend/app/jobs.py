"""Scheduled work on a free server that sleeps (Prompt 21): POST /jobs/tick runs every due job.

A free cron service (cron-job.org, with GitHub Actions as the backup) calls the tick every few minutes. Free
cron services give up after 30 seconds, so the tick works for about 20 and leaves the rest for the next one.
Two ticks never run together: a lease in `job_lock` (2 minutes, so a crashed run frees itself) plus at most
one run a minute. Every job is idempotent anyway, so a repeat never sends anything twice.
"""
from __future__ import annotations

import logging
import time
from typing import Callable, Iterable

from .store import Store

log = logging.getLogger("oushodh")

LEASE_S = 120
MIN_INTERVAL_S = 60
BUDGET_S = 20.0


def _ensure(store: Store, name: str) -> None:
    store._exec("INSERT INTO job_lock (name) VALUES (?) ON CONFLICT (name) DO NOTHING", (name,))


def acquire(store: Store, name: str, at: float | None = None) -> bool:
    """True when this caller may run `name` now: no live lease, and the last run started a minute or more ago."""
    t = time.time() if at is None else at
    _ensure(store, name)
    taken = store._exec(
        "UPDATE job_lock SET locked_until = ?, last_run = ? WHERE name = ? "
        "AND (locked_until IS NULL OR locked_until < ?) AND (last_run IS NULL OR last_run <= ?)",
        (t + LEASE_S, t, name, t, t - MIN_INTERVAL_S))
    return taken == 1


def release(store: Store, name: str) -> None:
    store._exec("UPDATE job_lock SET locked_until = NULL WHERE name = ?", (name,))


def run(tasks: Iterable[tuple[str, Callable[[], dict]]], budget_s: float = BUDGET_S,
        clock: Callable[[], float] = time.monotonic) -> dict:
    """Runs each task in turn until the budget is spent; the rest wait for the next tick. One failing task
    is logged and reported by its error type only; the others still run."""
    start = clock()
    ran: list[dict] = []
    skipped: list[str] = []
    for name, fn in tasks:
        if clock() - start >= budget_s:
            skipped.append(name)
            continue
        try:
            ran.append({"job": name, **(fn() or {})})
        except Exception as e:  # noqa: BLE001 - one broken provider must not stop the reminders
            log.exception("tick job %s failed", name)
            ran.append({"job": name, "error": type(e).__name__})
    return {"ran": ran, "skipped": skipped, "took_ms": int((clock() - start) * 1000)}
