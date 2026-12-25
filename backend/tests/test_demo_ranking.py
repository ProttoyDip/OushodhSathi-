"""The demo queue has something to rank: three more invented households (low, medium, high) beside Rahima, and a
demo reset that clears the "Notify family" limit on demo households only."""
from datetime import timedelta

import pytest

from app import family_notice, triage_ml
from app.demo_seed import seed_demo
from app.models import PatientIn

TOKEN = {"X-Reviewer-Token": "test-token"}
ORDER = [("Rahima Begum", "high"), ("Jamal Uddin", "high"), ("Shahida Khatun", "medium"), ("Rafiqul Islam", "low")]


def queue(client):
    return client.get("/flags", headers=TOKEN).json()["flags"]


def households(flags):
    return list(dict.fromkeys((f["patient"]["name"], f["triage"]["level"]) for f in flags))


def test_the_queue_shows_high_then_medium_then_low(client, store):
    seed_demo(store)
    flags = queue(client)
    assert households(flags) == ORDER
    rank = {"high": 0, "medium": 1, "low": 2}
    levels = [rank[f["triage"]["level"]] for f in flags]
    assert levels == sorted(levels)  # row by row, red findings included
    assert all(f["patient"]["is_demo"] for f in flags)


def test_each_level_has_reasons_that_fit_it(client, store):
    seed_demo(store)
    why = {f["patient"]["name"]: [r["code"] for r in f["triage"]["reasons"]] for f in queue(client)}
    assert why["Jamal Uddin"] == ["bp_high", "age_75", "bp_rising"]
    assert why["Shahida Khatun"] == ["missed_diabetes", "bp_high", "open_findings"]
    assert why["Rafiqul Islam"] == ["open_findings"]


@pytest.mark.parametrize("days", [1, 3])
def test_the_order_is_the_same_days_after_seeding(client, store, monkeypatch, days):
    seed_demo(store)
    later = triage_ml.calls.dhaka_now() + timedelta(days=days)
    monkeypatch.setattr(triage_ml.calls, "dhaka_now", lambda: later)
    assert households(queue(client)) == ORDER


def test_a_second_reset_adds_no_household(client, store):
    seed_demo(store)
    seed_demo(store)
    assert len(store.list_patients()) == 4 and all(p.is_demo for p in store.list_patients())
    assert households(queue(client)) == ORDER


def test_without_the_switch_only_rahima_is_seeded(store, monkeypatch):
    monkeypatch.setenv("ML_TRIAGE", "0")
    seed_demo(store)
    assert [p.name for p in store.list_patients()] == ["Rahima Begum"]


def test_reset_clears_the_notify_limit_and_notes_for_demo_households_only(client, store, monkeypatch):
    monkeypatch.setattr(family_notice.push, "configured", lambda: False)
    monkeypatch.setattr(family_notice.notify, "configured", lambda: False)
    seed_demo(store)
    real = store.create_patient(PatientIn(name="Rafiqul Islam", age=70, conditions=[]))  # a real family, same name
    everyone = store.list_patients()
    for p in everyone:
        ids = [r["id"] for r in family_notice.preview(store, p)["recipients"]]
        assert family_notice.send(store, p, ids, False, "t") and family_notice.send(store, p, ids, False, "t") is None
    assert client.post("/demo/reset").status_code == 200
    for p in everyone:
        kept = p.id == real.id
        seen = family_notice.preview(store, p)
        ids = [r["id"] for r in seen["recipients"]]
        assert bool(seen["sent_at"]) is kept and bool(family_notice.feed(store, p, None)) is kept, p.name
        assert (family_notice.send(store, p, ids, False, "t") is None) is kept, p.name
    assert store.get_patient(real.id).name == "Rafiqul Islam" and len(store.list_patients()) == 5
