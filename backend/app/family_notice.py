"""One fixed "your pharmacist would like to talk" note to the family (switch ML_TRIAGE). A pharmacist sends it, after
seeing who will get it; the score never sends anything. The wording is fixed, with no medicine and no advice.

Each accepted member is a recipient: the app's feed always, push on the devices they turned on themselves, email when
the household's opted-in address is their own. Devices and addresses that belong to no known member are the "shared"
entry, the only one for a household that still uses a family link. WhatsApp is not used: a message outside a reply
needs its own approved template. The demo household never emails anyone (any visitor can edit it).
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

from . import accounts, jobs, notify, push
from .store import Store, now
from .voice_calls import service as calls

DAY_S = 86400
KIND = "pharmacist_wants_talk"
TEXT = {
    "bn": "আপনার ফার্মাসিস্ট {name}-এর ওষুধ নিয়ে আজ একটু কথা বলতে চান। সুবিধামতো সময়ে অ্যাপে প্রশ্ন পাঠান বা কলের অপেক্ষা করুন। "
          "জরুরি হলে ৯৯৯-এ কল করুন।",
    "en": "Your pharmacist would like to talk about {name}'s medicines today. Send a question in the app when "
          "convenient, or wait for a call. In an emergency, call 999.",
}


def text(p) -> str:
    return TEXT["bn"].format(name=p.name_bn or p.name) + "\n\n" + TEXT["en"].format(name=p.name)


def _first_name(name: str) -> str:
    """"Karim Uddin" -> "Karim"; the demo's "Karim (son)" keeps its label."""
    label = re.search(r"\([^)]*\)$", name.strip())
    return " ".join(filter(None, [(name.split() or [""])[0], label.group(0) if label else ""]))


def _plan(store: Store, p) -> list[dict]:
    """Every possible recipient with where the note would go. Holds contact details: never returned as it is."""
    fid, _ = accounts.patient_family(store, p.id)
    people = store._all("SELECT u.id, u.name, u.email, m.role FROM family_members m JOIN users u ON u.id = m.user_id "
                        "WHERE m.family_id = ? ORDER BY m.joined_at, u.id", (fid,)) if fid else []
    devices = store.push_subscriptions(p.id) if push.configured() else []
    email = p.family_email if p.email_opt_in and not p.is_demo and notify.configured() else None
    out = [{"id": f"user:{u['id']}", "user_id": u["id"], "name": _first_name(u["name"]), "role": u["role"],
            "devices": [d for d in devices if d["user_id"] == u["id"]],
            "email": email if email and email.lower() == u["email"].lower() else None} for u in people]
    known = {u["id"] for u in people}
    rest = {"id": "shared", "user_id": None, "name": None, "role": None,
            "devices": [d for d in devices if d["user_id"] not in known],
            "email": None if any(r["email"] for r in out) else email}
    if not people or rest["devices"] or rest["email"]:
        out.append(rest)
    return out


def preview(store: Store, p) -> dict:
    last = store._all("SELECT MAX(created_at) AS at FROM family_notice WHERE patient_id = ?", (p.id,))[0]["at"]
    recent = last if last and datetime.now(timezone.utc) - datetime.fromisoformat(last) < timedelta(days=1) else None
    return {"sent_at": recent, "text": {"bn": TEXT["bn"].format(name=p.name_bn or p.name), "en": TEXT["en"].format(name=p.name)},
            "quiet": calls.quiet(calls.dhaka_now()),
            "recipients": [{"id": r["id"], "name": r["name"], "role": r["role"],
                            "channels": ["app", *(["push"] if r["devices"] else []), *(["email"] if r["email"] else [])]}
                           for r in _plan(store, p)]}


def send(store: Store, p, recipients: list[str], urgent: bool, sender: str) -> dict | None:
    """None when this household already had one in the last 24 hours. ValueError for nobody, or not a recipient."""
    plan = {r["id"]: r for r in _plan(store, p)}
    chosen = list(dict.fromkeys(recipients))
    if not chosen or any(i not in plan for i in chosen):
        raise ValueError("Choose people from this household's list")
    lock, t = f"family_notice:{p.id}", time.time()
    jobs._ensure(store, lock)
    if store._exec("UPDATE job_lock SET last_run = ? WHERE name = ? AND (last_run IS NULL OR last_run <= ?)",
                   (t, lock, t - DAY_S)) != 1:  # one statement: two clicks at once still send one note
        return None
    quiet = calls.quiet(calls.dhaka_now()) and not urgent
    for r in (plan[i] for i in chosen):
        store._insert("INSERT INTO family_notice (patient_id, user_id, sent_by, urgent, created_at) VALUES (?, ?, ?, ?, ?)",
                      (p.id, r["user_id"], sender, int(urgent), now()))
        if quiet:
            continue  # the feed has it; no phone rings at night
        for d in r["devices"]:
            if not push.send(d, {"title": push.TITLE, "body": text(p), "pid": p.id, "url": f"/p/{p.id}"}):
                store.push_remove(d["endpoint"])
        if r["email"]:
            notify.deliver(store, notify.Email(r["email"], "ওষুধসাথী: ফার্মাসিস্ট কথা বলতে চান · Your pharmacist would like to talk",
                                               text(p) + notify.FOOTER))
    store.audit(sender, "family_notice", f"patient:{p.id}", {"recipients": len(chosen), "urgent": urgent})
    return {"notified": len(chosen), "quiet": quiet}


def feed(store: Store, p, user_id: int | None) -> list[dict]:
    """Notes for this viewer: their own and the shared ones. In the demo everyone looks on as the whole family."""
    rows = store._all("SELECT user_id, created_at FROM family_notice WHERE patient_id = ? ORDER BY id DESC", (p.id,))
    mine = {r["created_at"] for r in rows if p.is_demo or r["user_id"] is None or r["user_id"] == user_id}
    return [{"kind": KIND, "n": None, "created_at": at} for at in sorted(mine, reverse=True)]
