"""The seeded demo household opens with one missed dose already in the family feed, made by the normal
missed-dose path (missed.announce), never by demo-only alert code. Slots are fixed (08:00, 13:00, 21:00
Dhaka), so the missed one is the latest slot at least 2.5 hours before seeding."""
import pytest

from app import missed
from app.demo_seed import seed_demo
from app.models import PatientIn
from tests.test_calls import at


def _missed_feed(store, pid):
    return [a["kind"] for a in store.list_activity(pid, 100) if a["kind"].startswith("missed_")]


@pytest.mark.parametrize("seeded, slot, day", [
    (at(10, 45), "morning", "2026-11-15"),   # 08:00 is 2 h 45 min before
    (at(16, 0), "noon", "2026-11-15"),       # 13:00 is 3 h before; 08:00 doses all taken
    (at(23, 59), "night", "2026-11-15"),
    (at(9, 0), "night", "2026-11-14"),       # nothing today is 2.5 h old yet: last night's dose
])
def test_seed_leaves_one_missed_dose_in_the_feed(store, seeded, slot, day):
    pid = seed_demo(store, at=seeded)["patient_id"]
    assert _missed_feed(store, pid) == [f"missed_{slot}"]
    doses = [d for d in store.list_doses(pid, since=day) if d["day"] == day]
    assert doses and all(d["status"] == "taken" for d in doses)  # every other due dose was marked taken
    assert store.count_notifications(f"missed:{slot}", day, pid=pid) == 1  # the normal path's record


def test_seed_twice_the_same_day_still_shows_the_alert(store):
    pid = seed_demo(store, at=at(10, 45))["patient_id"]
    seed_demo(store, at=at(11, 0))
    assert _missed_feed(store, pid) == ["missed_morning"]


def test_seed_uses_the_normal_alert_path(store, monkeypatch):
    calls = []
    real = missed.announce
    monkeypatch.setattr(missed, "announce", lambda *a, **k: calls.append(a[1].id) or real(*a, **k))
    pid = seed_demo(store, at=at(10, 45))["patient_id"]
    assert calls == [pid]


def test_only_the_demo_household_gets_a_seeded_miss(store):
    real = store.create_patient(PatientIn(name="Real", age=70, conditions=[]))
    seed_demo(store, at=at(10, 45))
    assert _missed_feed(store, real.id) == []
    assert store.list_doses(real.id, since="2026-11-14") == []


def test_the_tick_still_skips_demo_households(store):
    pid = seed_demo(store, at=at(10, 45))["patient_id"]
    out = missed.run_due(store, at(10, 50))
    assert out["missed"] == 0 and _missed_feed(store, pid) == ["missed_morning"]
