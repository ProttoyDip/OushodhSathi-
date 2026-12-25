"""Abuse guards for the public deployment: per-key rate limits.

The running API counts in the database (`rate_counter`, fixed windows), so limits survive restarts and a
sleeping free instance; `main.get_store` connects it with `use_store`. Without a store (tests, scripts) the
in-memory sliding window counts instead, and it is also the fallback if the database cannot be reached.
Keyed by client IP: CF-Connecting-IP on Render, else the first X-Forwarded-For entry.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

HOUR = 3600
DAY = 24 * HOUR


def _limit(name: str, default: int) -> int:
    try:
        return int(os.getenv(name) or default)
    except ValueError:
        return default


class SlidingWindow:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: int) -> bool:
        """Records one hit; False when the key already had `limit` hits in the window."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


windows = SlidingWindow()
_store = None  # the database counters; None = in memory


def use_store(store) -> None:
    global _store
    _store = store


def hit(key: str, limit: int, window: int) -> bool:
    if _store is not None:
        try:
            return _store.rate_hit(key, limit, window)
        except Exception:  # noqa: BLE001 - a database hiccup must not take the API down: count in memory
            logging.getLogger("oushodh").exception("rate counter unavailable; counting in memory")
    return windows.hit(key, limit, window)


def client_ip(request: Request) -> str:
    # Through the site's /api rewrite, Render sees Vercel's address; Vercel passes the visitor's in x-real-ip and
    # x-forwarded-for. Those are trusted ONLY with a valid origin secret: anyone can send the headers themselves.
    from .edge import via_site
    if via_site(request):
        real = request.headers.get("x-real-ip")
        if real:
            return real.strip()
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()
    # Render sits behind Cloudflare, which overwrites CF-Connecting-IP; the first
    # X-Forwarded-For entry can be set by the client, so it is only a fallback elsewhere.
    cf = request.headers.get("cf-connecting-ip")
    if cf:
        return cf.strip()
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _too_many() -> HTTPException:
    return HTTPException(429, "Too many requests from here. Please try again later. / অনেক বেশি অনুরোধ; একটু পরে চেষ্টা করুন।")


def limit_scan(request: Request) -> None:
    """Photo reading spends AI credits: per-IP per hour, plus a global daily ceiling."""
    if not hit(f"scan:{client_ip(request)}", _limit("SCAN_LIMIT_PER_IP", 10), HOUR):
        raise _too_many()
    if not hit("scan:*", _limit("SCAN_LIMIT_GLOBAL", 200), DAY):
        raise _too_many()


def limit_new_patient(request: Request) -> None:
    if not hit(f"patient:{client_ip(request)}", _limit("PATIENT_LIMIT_PER_IP", 5), HOUR):
        raise _too_many()


def limit_writes(request: Request) -> None:
    if not hit(f"write:{client_ip(request)}", _limit("WRITE_LIMIT_PER_IP", 120), HOUR):
        raise _too_many()


def limit_sathi(request: Request) -> None:
    """Questions to Sathi can call a model; generous for a family, closed to scripts."""
    if not hit(f"sathi:{client_ip(request)}", _limit("SATHI_LIMIT_PER_IP", 60), HOUR):
        raise _too_many()
    # past the global daily ceiling no model is called: the routes answer from the app guide (main.assistant_ask)
    request.state.sathi_busy = not hit("sathi:*", _limit("SATHI_LIMIT_GLOBAL", 500), DAY)


def limit_auth(request: Request) -> None:
    """Sign-up, sign-in and password resets: enough for a family, too few to guess passwords."""
    if not hit(f"auth:{client_ip(request)}", _limit("AUTH_LIMIT_PER_IP", 20), HOUR):
        raise _too_many()


def limit_setup(request: Request) -> None:
    """/admin/setup: used once in a server's life, so a handful of tries an hour is plenty."""
    if not hit(f"setup:{client_ip(request)}", _limit("SETUP_LIMIT_PER_IP", 5), HOUR):
        raise _too_many()
