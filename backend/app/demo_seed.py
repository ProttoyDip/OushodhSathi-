"""Seeds the invented demo household (Rahima Begum, 68). Used by scripts/seed_demo.py and
by POST /demo/reset, so every judge starts from the same fresh state in about a second.

Modes:
  judge    (default) both views have something to show: the paracetamol duplicate and the
           diclofenac + losartan interaction are confirmed with notes (the family sees them);
           the amlodipine duplicate, the clonazepam + amitriptyline interaction, the expired
           amitriptyline and the rest stay pending in the reviewer's queue.
  pending  every finding waits for the reviewer.
  reviewed every finding is confirmed.

Confirmations use the fixed, pre-reviewed Bangla templates (no model call): fast and
the same every time. Safety flags still come only from rules.py.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta
from typing import Literal

from . import features, missed, push
from .agent import resolve_brand
from .demo import (
    DEMO_ALLERGIES, DEMO_BP, DEMO_CONTACT, DEMO_CREATININE_MG_DL, DEMO_INSULIN, DEMO_INSULIN_MATCH, DEMO_ITEMS,
    DEMO_KIDNEY_DAYS_AGO, DEMO_MEMBERS, DEMO_NOTES, DEMO_OTHERS, DEMO_PATIENT, DEMO_PURPOSE, DEMO_SEX, demo_bp_dates,
)
from .kidney import context_from
from .explain import template
from .models import ReviewIn, RuleItem
from .rules import run_rules
from .savings import basis, find_savings
from .store import Store, now
from .tables import load_rule_tables
from .voice_calls import service as calls

Mode = Literal["judge", "pending", "reviewed"]
DEMO_REVIEWER = "Demo pharmacist (invented)"
DEMO_USED_FOR = {"used_for_bn": "ডেমো লেখা, রোগীর জন্য নয়।", "used_for_en": "Demo text, not for patients.",
                 "source_url": None}  # the team writes no medical text; a pharmacist adds the real lines

# judge mode: which findings arrive already confirmed, by rule and the brands involved
JUDGE_CONFIRMED = {
    ("DUPLICATE_GENERIC", frozenset({"Napa", "Ace"})):
        "Both strips are paracetamol. Please bring both strips to the next visit so we can decide together.",
    ("INTERACTION", frozenset({"Clofenac", "Angilock"})):
        "Diclofenac can weaken losartan's effect on blood pressure and strain the kidneys. I have flagged this for Dr. A to review at the next visit.",
}


def demo_patient_id(store: Store, name: str = DEMO_PATIENT.name) -> int | None:
    found = [p for p in store.list_patients() if p.is_demo and p.name == name]
    return found[0].id if found else None


def _seed_family(store: Store, pid: int) -> None:
    """The invented relatives the pharmacist sees under "Notify family". Made once; a reset keeps them."""
    if store._all("SELECT family_id FROM patients WHERE id = ?", (pid,))[0]["family_id"]:
        return
    ts = now()
    fid = store._insert("INSERT INTO families (name, created_at) VALUES (?, ?)", ("Demo family (invented)", ts))
    for email, name, role in DEMO_MEMBERS:
        found = store._all("SELECT id FROM users WHERE email = ?", (email,))
        uid = found[0]["id"] if found else store._insert(  # "!" matches no password
            "INSERT INTO users (email, password_hash, name, locale, role, created_at) VALUES (?, '!', ?, 'bn', 'family', ?)",
            (email, name, ts))
        store._exec("INSERT INTO family_members (family_id, user_id, role, joined_at) VALUES (?, ?, ?, ?)", (fid, uid, role, ts))
    store._exec("UPDATE patients SET family_id = ? WHERE id = ?", (fid, pid))


def _seed_missed_dose(store: Store, pid: int, seeded: datetime) -> None:
    """One dose not taken, so the family feed already shows a missed-dose alert. Slots are fixed (push.SLOT_TIMES),
    so it is the latest slot at least 2.5 h before seeding (today, else last night); every other due dose that
    day is marked taken. The alert itself comes from the normal path, missed.announce."""
    items = [it for it in store.list_items(pid, confirmed_only=True) if calls._tickable(it)]
    target = seeded - timedelta(hours=2, minutes=30)
    day, slot = target.date(), None
    for d in (target.date(), target.date() - timedelta(days=1)):
        due = [s for s, t in push.SLOT_TIMES.items()
               if datetime.combine(d, t, calls.DHAKA) <= target and any(s in it.schedule for it in items)]
        if due:
            day, slot = d, due[-1]
            break
    if slot is None:
        return
    skip = next((it.id, slot) for it in items if slot in it.schedule)
    for s, t in push.SLOT_TIMES.items():
        if datetime.combine(day, t, calls.DHAKA) <= seeded:
            for it in items:
                if s in it.schedule and (it.id, s) != skip:
                    store.record_dose(pid, it.id, day.isoformat(), s, "taken")
    p = store.get_patient(pid)
    at = datetime.combine(day, push.SLOT_TIMES[slot], calls.DHAKA) + timedelta(minutes=p.missed_grace_min)
    missed.announce(store, p, at, missed.new_out())


def _find(store: Store, pid: int) -> list:
    """The rules engine makes every finding, for the demo as for a real household."""
    p = store.get_patient(pid)
    rule_items = [RuleItem(**it.model_dump(include=set(RuleItem.model_fields))) for it in store.list_items(pid, confirmed_only=True)]
    kidney = context_from(store.latest_kidney_test(pid), p.age, p.sex)
    found = store.sync_flags(pid, run_rules(rule_items, p.age, load_rule_tables(), date.today(), kidney, conditions=p.conditions))
    store.mark_checked(pid)
    return found


def _seed_others(store: Store, seeded: datetime) -> None:
    """The three households that give "who to call first" something to rank. Every tick is on a finished day, all
    slots marked, so the order stays the same in the days after seeding."""
    for patient, medicines, bp, missed_times in DEMO_OTHERS:
        pid = demo_patient_id(store, patient.name)
        if pid is None:
            pid = store.create_patient(patient).id
        else:
            store.reset_household(pid)
        for m in medicines:
            m = m if m.expiry else m.model_copy(update={"expiry": date.today().strftime("%Y-%m")})
            it = store.add_item(pid, m, **resolve_brand(m.brand, m.strength, store), prompt_version="demo-seed",
                                model_id="demo (no model called)", confirmed=True)
            store.update_item(it.id, schedule_approved_by=DEMO_REVIEWER,
                              schedule_approved_at=(seeded - timedelta(days=7)).isoformat())
        left = missed_times
        for back in (2, 3):
            for it in store.list_items(pid):
                for slot in it.schedule:
                    store.record_dose(pid, it.id, (seeded - timedelta(days=back)).date().isoformat(), slot,
                                      "missed" if left > 0 else "taken")
                    left -= 1
        for day, (sys_, dia) in zip(demo_bp_dates(date.today()), bp):
            store.add_bp(pid, day, sys_, dia)
        _find(store, pid)


def seed_demo(store: Store, mode: Mode = "judge", at: datetime | None = None) -> dict:
    seeded = (at or calls.dhaka_now()).astimezone(calls.DHAKA)
    pid = demo_patient_id(store)
    if pid is None:
        pid = store.create_patient(DEMO_PATIENT).id
    else:
        store.reset_household(pid)

    for it in DEMO_ITEMS:
        store.add_item(pid, it, **resolve_brand(it.brand, it.strength, store),
                       prompt_version="demo-seed", model_id="demo (no model called)", confirmed=True)
    if features.on("ML_TRIAGE"):
        store.add_item(pid, DEMO_INSULIN, **DEMO_INSULIN_MATCH, prompt_version="demo-seed",
                       model_id="demo (no model called)", confirmed=True)
        _seed_family(store, pid)
    for day, (sys_, dia) in zip(demo_bp_dates(date.today()), DEMO_BP):
        store.add_bp(pid, day, sys_, dia)
    # what the demo pharmacist already did: purposes, approved times, allergy confirmed
    ts = now()
    approved = (seeded - timedelta(days=2)).isoformat()  # before any slot the seeded miss can fall on
    for it in store.list_items(pid):
        purpose, purpose_bn = DEMO_PURPOSE.get(it.brand, (None, None))
        store.update_item(it.id, purpose=purpose, purpose_bn=purpose_bn,
                          schedule_approved_by=DEMO_REVIEWER, schedule_approved_at=approved)
    store.update_patient(pid, allergies=DEMO_ALLERGIES, allergies_confirmed_by=DEMO_REVIEWER,
                         allergies_confirmed_at=ts, emergency_contact_name=DEMO_CONTACT[0],
                         emergency_contact_phone=DEMO_CONTACT[1], sex=DEMO_SEX)
    # Stage D: "What it's for" placeholders, labelled as demo text; shown only on a demo server, never over a real row
    for g in {it.generic.strip().lower() for it in store.list_items(pid) if it.generic}:
        if not store._all("SELECT 1 FROM generic_info WHERE generic = ?", (g,)):
            store.generic_info_put(g, DEMO_USED_FOR, DEMO_REVIEWER, is_demo=True)
            store.generic_info_approve(g, DEMO_REVIEWER)
    kidney_day = (date.today() - timedelta(days=DEMO_KIDNEY_DAYS_AGO)).isoformat()
    store.add_kidney_test(pid, kidney_day, DEMO_CREATININE_MG_DL, DEMO_REVIEWER, "lab_report")
    if not store.emergency_token(pid):
        store.update_patient(pid, emergency_token=secrets.token_urlsafe(18))

    # the rules engine makes every finding; the demo pharmacist confirms some of them
    items = store.list_items(pid, confirmed_only=True)
    by_id = {it.id: it for it in items}
    stored = _find(store, pid)
    store.log_activity(pid, "scanned", len(items))
    store.log_activity(pid, "sent_for_review", len(items))
    confirmed = 0
    for f in stored:
        brands = frozenset(by_id[i].brand for i in f.item_ids if i in by_id)
        note = None
        if mode == "reviewed":
            note = DEMO_NOTES.get(f"{f.code}:{f.meta.get('generic', '')}", "Reviewed. We will discuss this at the next visit.")
        elif mode == "judge":
            note = JUDGE_CONFIRMED.get((f.code, brands))
        if note is None:
            continue
        flag_items = [by_id[i] for i in f.item_ids if i in by_id]
        explanation = template(f.model_copy(update={"status": "confirmed"}), flag_items)
        store.review_flag(f.id, ReviewIn(status="confirmed", reviewer=DEMO_REVIEWER, note=note), explanation)
        confirmed += 1
    if confirmed:
        store.log_activity(pid, "finding_confirmed", confirmed)
    store.log_activity(pid, "schedule_approved", len(items))
    _seed_missed_dose(store, pid, seeded)
    if features.on("SAVINGS"):  # one cheaper brand the demo pharmacist already ticked
        for r in find_savings([it for it in items if it.brand == "Angilock"], set())["items"]:
            store.savings_approve(pid, r["item_id"], basis(r), True, DEMO_REVIEWER)
    for it in items:
        if it.brand == DEMO_INSULIN.brand:  # one insulin time two days ago marked "not taken"
            store.record_dose(pid, it.id, (seeded - timedelta(days=2)).date().isoformat(), "night", "missed")
    if features.on("ML_TRIAGE"):
        _seed_others(store, seeded)
    return {"patient_id": pid, "items": len(items), "flags": len(stored), "confirmed": confirmed,
            "pending": len(stored) - confirmed, "mode": mode}
