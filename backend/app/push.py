"""Web Push reminders (Prompt 22 Stage E). Off unless VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY are set
(scripts/vapid_keys.py makes them; free, no account).

A household opts in per device. At each pharmacist-approved slot (08:00, 13:00, 21:00 Dhaka) every device gets
one reminder a day. The text never names a medicine, a dose or a strength, so a locked screen shows nothing
private. "Mark taken" sends back a token signed for that household, slot and day only.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
from datetime import datetime, time
from typing import Callable

from .store import Store
from .voice_calls import service as calls

log = logging.getLogger("oushodh")

SLOT_TIMES = {"morning": time(8, 0), "noon": time(13, 0), "night": time(21, 0)}
TITLE = "ওষুধসাথী · OushodhSathi"
BODY = "ওষুধের সময় হয়েছে। · Medicine time."


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


# The server POSTs to a subscription endpoint, so only the browsers' own push services are accepted (no SSRF).
# Chrome/Edge-Android (FCM), Firefox, Safari: exact hosts. Edge on Windows: any subdomain of notify.windows.com.
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")
PUSH_HOST_SUFFIXES = (".notify.windows.com",)


def allowed_endpoint(url: str) -> bool:
    from urllib.parse import urlsplit
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    return u.scheme == "https" and not u.username and u.port in (None, 443) and (
        host in PUSH_HOSTS or host.endswith(PUSH_HOST_SUFFIXES))


def configured() -> bool:
    return bool(_env("VAPID_PUBLIC_KEY") and _env("VAPID_PRIVATE_KEY"))


def token(pid: int, slot: str, day: str) -> str:
    mac = hmac.new(_env("VAPID_PRIVATE_KEY").encode(), f"push-taken:{pid}:{slot}:{day}".encode(), hashlib.sha256)
    return base64.urlsafe_b64encode(mac.digest()).decode().rstrip("=")


def valid(tok: str, pid: int, slot: str, day: str) -> bool:
    return configured() and hmac.compare_digest(token(pid, slot, day), tok)


def send(sub: dict, payload: dict) -> bool:
    """False when the push service says this device is gone (404/410): the row is then removed."""
    from pywebpush import WebPushException, webpush
    try:
        webpush({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["p256dh"], "auth": sub["auth"]}},
                json.dumps(payload, ensure_ascii=False), vapid_private_key=_env("VAPID_PRIVATE_KEY"),
                vapid_claims={"sub": _env("VAPID_SUBJECT") or "mailto:noreply@oushodhsathi.invalid"}, ttl=3600)
        return True
    except WebPushException as e:
        status = getattr(e.response, "status_code", None)
        if status in (404, 410):
            return False
        log.warning("push failed: HTTP %s", status)
        return True


def run_due(store: Store, at: datetime, sender: Callable[[dict, dict], bool] = send) -> dict:
    """On /jobs/tick. Idempotent: a rate_counter key per household, slot and day."""
    out = {"sent": 0, "removed": 0}
    if not configured():
        return {**out, "configured": False}
    at = at.astimezone(calls.DHAKA)
    if calls.quiet(at):
        return out
    day = at.date().isoformat()
    subs: dict[int, list[dict]] = {}
    for s in store.push_subscriptions():
        subs.setdefault(s["patient_id"], []).append(s)
    for pid, devices in subs.items():
        for slot in calls.approved_slots(store, pid):
            if at.time() < SLOT_TIMES[slot]:
                continue
            if not store.rate_hit(f"push:{pid}:{slot}:{day}", 1, 2 * 86400, at=at.timestamp()):
                continue  # already sent today
            payload = {"title": TITLE, "body": BODY, "pid": pid, "slot": slot, "day": day,
                       "token": token(pid, slot, day), "url": f"/p/{pid}"}
            for d in devices:
                if sender(d, payload):
                    out["sent"] += 1
                else:
                    store.push_remove(d["endpoint"])
                    out["removed"] += 1
    return out


def mark_taken(store: Store, pid: int, slot: str, day: str) -> int:
    """Ticks every approved medicine in that slot as taken (source "push"); how many were ticked."""
    calls._record(store, pid, datetime.fromisoformat(day).date(), {slot: "taken"}, source="push")
    return sum(1 for d in store.list_doses(pid, day) if (d["day"], d["slot"], d["source"]) == (day, slot, "push"))
