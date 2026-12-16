"""The API's front door: it is reached through the site's own address (a Vercel external rewrite /api/* -> Render).

1. Origin secret. Vercel sets x-origin-secret on every proxied request (frontend/vercel.ts, from ORIGIN_SECRET). With
   ORIGIN_SECRET set here, anything without it gets 404, so the onrender.com address is closed to the world, except
   the routes that are called directly on purpose: /ping, /ping/db and /health (cron-job.org, uptime checks),
   /jobs/tick (its own TICK_SECRET) and the provider webhooks (their own signatures). Unset: no gate (local work).
2. Nothing is cached: every response says Cache-Control: private, no-store, because Vercel caches rewrites by
   default on projects created after 6 April 2026 and these answers are private.
3. Cross-site writes: now that the session cookie is first-party, a POST/PUT/PATCH/DELETE carrying another site's
   Origin is refused (403). The site's own origins are CORS_ORIGINS and CORS_ORIGIN_REGEX. A write with no Origin
   at all passes only without the session cookie (cron, n8n, a provider); with the cookie it is refused too.
"""
from __future__ import annotations

import hmac
import os
import re

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

NO_STORE = "private, no-store"
SESSION_COOKIE = "__Host-session"  # accounts.COOKIE; repeated here so this module stays import-free
WRITES = ("POST", "PUT", "PATCH", "DELETE")
_OPEN_EXACT = ("/ping", "/health", "/jobs/tick", "/whatsapp/webhook")
_OPEN_PREFIX = ("/ping/", "/calls/webhook/")


def via_site(request: Request) -> bool:
    """True only when ORIGIN_SECRET is set and the request carries it (timing-safe)."""
    secret = os.getenv("ORIGIN_SECRET", "")
    given = request.headers.get("x-origin-secret", "")
    return bool(secret) and hmac.compare_digest(given.encode(), secret.encode())


def _open(path: str) -> bool:
    return path in _OPEN_EXACT or path.startswith(_OPEN_PREFIX)


def site_origins() -> list[str]:
    return [o.strip().rstrip("/") for o in (os.getenv("CORS_ORIGINS") or "http://localhost:3000,http://127.0.0.1:3000").split(",") if o.strip()]


def is_site(origin: str) -> bool:
    origin = origin.rstrip("/")
    if origin in site_origins():
        return True
    pattern = os.getenv("CORS_ORIGIN_REGEX")
    return bool(pattern) and re.fullmatch(pattern, origin) is not None


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def front_door(request: Request, call_next):
        if os.getenv("ORIGIN_SECRET") and not _open(request.url.path) and not via_site(request):
            return JSONResponse({"detail": "Not Found"}, status_code=404, headers={"Cache-Control": NO_STORE})
        origin = request.headers.get("origin")
        if request.method in WRITES and (
                (origin and not is_site(origin)) or (not origin and request.cookies.get(SESSION_COOKIE))):
            return JSONResponse({"detail": "This request came from another site"}, status_code=403,
                                headers={"Cache-Control": NO_STORE})
        response = await call_next(request)
        response.headers["Cache-Control"] = NO_STORE
        return response
