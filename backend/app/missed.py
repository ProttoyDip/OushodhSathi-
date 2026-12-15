"""Missed doses (Prompt 22 Stage F), on /jobs/tick.

A slot is missed when a medicine on the pharmacist-approved plan has no tick (dose_events, from the app, a call,
WhatsApp or push) by the slot time plus the household's grace period (120 minutes unless the pharmacist changed
it). Only today's slots (Dhaka date) are checked, and only slots after the plan was approved. Each household and
slot is announced once a day (the notifications table).

Channels: the in-app feed always; push to opted-in devices; WhatsApp to the number the family consented to for
check-ins, Telegram to the family's chat, and a next-morning email digest only when the family turned each on.
Between 22:00 and 07:00 only the feed is written. WhatsApp stops at WHATSAPP_MONTHLY_CAP sends a month in all.

Wording: Bangla first, says only that a medicine was not marked as taken, and points to the pharmacist. It never
tells anyone to take it now, that it is late, or to double up (tests/test_stage_f.py checks every channel).
Families see missed or taken only; adherence percentages stay with the pharmacist.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta

import httpx

from . import push
from .store import Store
from .voice_calls import phone
from .voice_calls import service as calls
from .whatsapp_checkin import cloud
from .whatsapp_checkin.flow import TEMPLATE_LANGUAGE

log = logging.getLogger("oushodh")

DEFAULT_GRACE_MIN = 120
GRACE_RANGE = (30, 360)
WHATSAPP_MONTHLY_CAP = 300
WHATSAPP_USD = 0.004  # one utility template message to Bangladesh, about
WHATSAPP_TEMPLATE = "oushodh_missed_dose"  # utility template, Bangla, one body parameter: the slot
SLOT_BN = {"morning": "সকালের", "noon": "দুপুরের", "night": "রাতের"}
SLOT_EN = {"morning": "morning", "noon": "midday", "night": "evening"}

TEXTS = {
    "push": "একটি ওষুধ এখনো 'খেয়েছি' চিহ্ন পায়নি। · A medicine has not been marked as taken.",
    # the approved template body; {{1}} is SLOT_BN[slot]
    "whatsapp": ("ওষুধসাথী: {{1}} ওষুধ এখনো 'খেয়েছি' চিহ্ন পায়নি। প্রশ্ন থাকলে ফার্মাসিস্টকে জিজ্ঞেস করুন।\n"
                 "OushodhSathi: a medicine has not been marked as taken. Questions? Ask the pharmacist."),
    "telegram": ("ওষুধসাথী: একটি ওষুধ এখনো 'খেয়েছি' চিহ্ন পায়নি। প্রশ্ন থাকলে ফার্মাসিস্টকে জিজ্ঞেস করুন।\n"
                 "OushodhSathi: a medicine has not been marked as taken. Questions? Ask the pharmacist."),
    "email": ("গতকাল এই সময়ের ওষুধ 'খেয়েছি' চিহ্ন পায়নি। প্রশ্ন থাকলে ফার্মাসিস্টকে জিজ্ঞেস করুন।\n"
              "Yesterday these medicine times were not marked as taken. Questions? Ask the pharmacist."),
}


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def _approved_at(it) -> datetime:
    v = it.schedule_approved_at
    return v if isinstance(v, datetime) else datetime.fromisoformat(v)


def missed_slots(store: Store, p, at: datetime) -> list[str]:
    day = at.date()
    ds = day.isoformat()
    ticked = {(d["item_id"], d["slot"]) for d in store.list_doses(p.id, since=ds) if d["day"] == ds}
    items = [it for it in store.list_items(p.id, confirmed_only=True) if calls._tickable(it)]
    out = []
    for slot, t in push.SLOT_TIMES.items():
        due = datetime.combine(day, t, calls.DHAKA)
        if at < due + timedelta(minutes=p.missed_grace_min):
            continue
        if any(slot in it.schedule and _approved_at(it) <= due and (it.id, slot) not in ticked for it in items):
            out.append(slot)
    return out


def _whatsapp(to: str, slot: str) -> None:
    cloud.send_body({
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
        "template": {"name": _env("WHATSAPP_MISSED_TEMPLATE") or WHATSAPP_TEMPLATE,
                     "language": {"code": TEMPLATE_LANGUAGE},
                     "components": [{"type": "body", "parameters": [{"type": "text", "text": SLOT_BN[slot]}]}]},
    })


def _telegram(chat: str, text: str) -> None:
    """Bot API sendMessage (https://core.telegram.org/bots/api#sendmessage)."""
    r = httpx.post(f"https://api.telegram.org/bot{_env('TELEGRAM_BOT_TOKEN')}/sendMessage",
                   json={"chat_id": chat, "text": text}, timeout=15)
    r.raise_for_status()


def whatsapp_sent_this_month(store: Store, day: date) -> int:
    return store.count_notifications("wa_missed:%", day.isoformat()[:7] + "%")


def _skip(out: dict, why: str) -> None:
    out["skipped"][why] = out["skipped"].get(why, 0) + 1


def _send(store: Store, p, slot: str, day: date, out: dict) -> None:
    if push.configured():
        payload = {"title": push.TITLE, "body": TEXTS["push"], "pid": p.id, "url": f"/p/{p.id}"}
        for d in store.push_subscriptions(p.id):
            if push.send(d, payload):
                out["push"] += 1
            else:
                store.push_remove(d["endpoint"])
    if p.missed_whatsapp and cloud.configured():
        to = phone.decrypt((store.get_call_schedule(p.id) or {}).get("phone_enc"))
        if not to:
            _skip(out, "whatsapp_no_number")
        elif whatsapp_sent_this_month(store, day) >= WHATSAPP_MONTHLY_CAP:
            _skip(out, "whatsapp_cap")
        else:
            try:
                _whatsapp(to, slot)
                store.notification_once(p.id, f"wa_missed:{slot}", day.isoformat())
                out["whatsapp"] += 1
            except cloud.SendFailed:
                _skip(out, "whatsapp_failed")
    if p.missed_telegram_chat and _env("TELEGRAM_BOT_TOKEN"):
        try:
            _telegram(p.missed_telegram_chat, TEXTS["telegram"])
            out["telegram"] += 1
        except httpx.HTTPError as e:
            log.warning("telegram failed: %s", type(e).__name__)  # never the URL: it holds the token
            _skip(out, "telegram_failed")


def _digest(store: Store, p, today: date, out: dict) -> None:
    """The next-morning email: which times of yesterday were not marked."""
    if not (p.missed_email and p.family_email):
        return
    yday = (today - timedelta(days=1)).isoformat()
    slots = [s for s in push.SLOT_TIMES if store.count_notifications(f"missed:{s}", yday, pid=p.id)]
    if not slots or not store.notification_once(p.id, "missed_digest", yday):
        return
    lines = [TEXTS["email"], "", *(f"• {SLOT_BN[s]} ওষুধ · {SLOT_EN[s]}" for s in slots)]
    store.email_queue_add(p.family_email, "ওষুধসাথী: গতকালের ওষুধ · Yesterday's medicines", "\n".join(lines))
    out["emails"] += 1


def run_due(store: Store, at: datetime) -> dict:
    """Idempotent: each (household, slot, day) is announced once."""
    at = at.astimezone(calls.DHAKA)
    out = {"missed": 0, "push": 0, "whatsapp": 0, "telegram": 0, "emails": 0, "skipped": {}}
    quiet = calls.quiet(at)
    for p in store.list_patients():
        if p.is_demo:
            continue
        if not quiet:
            _digest(store, p, at.date(), out)
        for slot in missed_slots(store, p, at):
            if not store.notification_once(p.id, f"missed:{slot}", at.date().isoformat()):
                continue
            out["missed"] += 1
            store.log_activity(p.id, f"missed_{slot}")
            if not quiet:
                _send(store, p, slot, at.date(), out)
    return out


def settings(store: Store, p) -> dict:
    """What the family sees: its own switches and the WhatsApp ceiling for its plan. No percentages."""
    most = len(calls.approved_slots(store, p.id)) * 30
    return {
        "grace_min": p.missed_grace_min, "whatsapp": p.missed_whatsapp, "email": p.missed_email,
        "telegram_chat": p.missed_telegram_chat,
        "whatsapp_ready": cloud.configured(), "telegram_ready": bool(_env("TELEGRAM_BOT_TOKEN")),
        "whatsapp_estimate": {"max_per_month": most, "usd": round(most * WHATSAPP_USD, 2)},
        "whatsapp_cap": WHATSAPP_MONTHLY_CAP,
    }
