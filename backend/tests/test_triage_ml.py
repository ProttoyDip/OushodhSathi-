"""3C: the synthetic "who to call first" score (ML_TRIAGE) and "Notify family" with the pharmacist in the loop.
The score only orders the reviewer queue; families never see it, and it never sends anything by itself."""
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import family_notice, missed, push, triage_ml
from app.demo_seed import seed_demo
from app.models import MedicineItemIn, PatientIn
from tests.conftest import DOCTOR_SESSION, PHARMACIST_SESSION

ROOT = Path(__file__).resolve().parents[2]
TOKEN = {"X-Reviewer-Token": "test-token"}
def cookie(session):
    return {"Cookie": f"__Host-session={session}", "Origin": "http://localhost:3000"}


PHARMACIST, DOCTOR = cookie(PHARMACIST_SESSION), cookie(DOCTOR_SESSION)
ZERO = dict.fromkeys(triage_ml.FEATURES, 0)


@pytest.fixture(autouse=True)
def daytime(monkeypatch):
    monkeypatch.setattr(family_notice.calls, "quiet", lambda at: False)


@pytest.fixture
def outbox(monkeypatch):
    sent = {"push": [], "email": []}
    monkeypatch.setattr(push, "configured", lambda: True)
    monkeypatch.setattr(push, "send", lambda d, payload: sent["push"].append((d["endpoint"], payload)) or True)
    monkeypatch.setattr(family_notice.notify, "configured", lambda: True)
    monkeypatch.setattr(family_notice.notify, "deliver", lambda s, e, queue=True: sent["email"].append(e) or "sent")
    return sent


def person(store, email, name):
    return store._insert("INSERT INTO users (email, password_hash, name, locale, role, created_at) VALUES "
                         "(?, '!', ?, 'bn', 'family', '2026-12-01')", (email, name))


@pytest.fixture
def household(store):
    """A real household with two accepted members, one of them on push, one on the household's email."""
    p = store.create_patient(PatientIn(name="Amena Khatun", name_bn="আমেনা খাতুন", age=77, conditions=[]),
                             family_email="nasrin@example.org", email_opt_in=True)
    fid = store._insert("INSERT INTO families (name, created_at) VALUES ('Khatun', '2026-12-01')", ())
    ids = [person(store, "karim@example.org", "Karim Uddin"), person(store, "nasrin@example.org", "Nasrin Akter")]
    for uid, role in zip(ids, ("owner", "caregiver")):
        store._exec("INSERT INTO family_members (family_id, user_id, role, joined_at) VALUES (?, ?, ?, '2026-12-01')",
                    (fid, uid, role))
    store._exec("UPDATE patients SET family_id = ? WHERE id = ?", (fid, p.id))
    store.push_add(p.id, "https://push.example.org/karim", "k", "a", user_id=ids[0])
    return p.id, ids


# ---- the score -------------------------------------------------------------------------------------

def test_the_score_is_deterministic_and_grows_with_each_risk():
    assert triage_ml.probability(ZERO) == triage_ml.probability(dict(ZERO)) < 0.2
    for f in triage_ml.FEATURES:
        assert triage_ml.probability({**ZERO, f: 1}) > triage_ml.probability(ZERO), f


def test_levels_and_three_reasons():
    calm = triage_ml.assess(ZERO)
    assert calm == {"level": "low", "reasons": []}
    worst = triage_ml.assess({f: cap for f, cap in triage_ml.CAPS.items()})
    assert worst["level"] == "high" and len(worst["reasons"]) == 3
    assert {r["code"] for r in worst["reasons"]} <= set(triage_ml.FEATURES)


def test_the_published_metrics_match_a_fresh_training_run():
    """Same seed, same coefficients: the JSON was not edited by hand."""
    import sys
    sys.path.insert(0, str(ROOT / "eval"))
    import train_triage_model as t
    saved = json.loads(triage_ml.MODEL_PATH.read_text(encoding="utf-8"))
    assert saved["synthetic"] is True and saved["households"] == 5000 and set(saved["coef"]) == set(triage_ml.FEATURES)
    fresh = t.train()
    assert fresh["coef"] == pytest.approx(saved["coef"], abs=1e-6)
    assert fresh["metrics"]["auc"] == pytest.approx(saved["metrics"]["auc"], abs=1e-6)


def test_features_come_from_the_last_14_days(store):
    p = store.create_patient(PatientIn(name="Test", age=80, conditions=[]))
    today = date.today()
    store.add_bp(p.id, today.isoformat(), 172, 95)
    store.add_bp(p.id, (today - timedelta(days=1)).isoformat(), 150, 101)
    store.add_bp(p.id, (today - timedelta(days=30)).isoformat(), 190, 110)  # too old
    ids = {}
    for brand, generic, cls in (("NovoMix", "biphasic insulin aspart [rdna]", None), ("Secrin", "glimepiride", "sulfonylurea"),
                                ("Angilock", "losartan", "ARB")):
        it = store.add_item(p.id, MedicineItemIn(brand=brand, schedule=["morning"], source="manual"), generic=generic,
                            drug_class=cls, match_method="exact", match_score=None, match_source="t", confirmed=True)
        store.update_item(it.id, schedule_approved_by="x", schedule_approved_at="2026-01-01T00:00:00+00:00")
        ids[brand] = it.id
    yday = (today - timedelta(days=1)).isoformat()
    store.record_dose(p.id, ids["NovoMix"], yday, "morning", "missed")
    store.record_dose(p.id, ids["Secrin"], yday, "morning", "taken")  # Angilock has no tick on a day with ticks: missed
    f = triage_ml.features(store, store.get_patient(p.id))
    assert (f["bp_high"], f["missed_bp"], f["missed_diabetes"], f["insulin_sulfonylurea"], f["age_75"]) == (2, 1, 1, 1, 1)


def test_a_household_that_never_ticks_is_not_scored_as_missing_everything(store):
    p = store.create_patient(PatientIn(name="Test", age=60, conditions=[]))
    it = store.add_item(p.id, MedicineItemIn(brand="Angilock", schedule=["morning"], source="manual"), generic="losartan",
                        drug_class="ARB", match_method="exact", match_score=None, match_source="t", confirmed=True)
    store.update_item(it.id, schedule_approved_by="x", schedule_approved_at="2026-01-01T00:00:00+00:00")
    assert triage_ml.features(store, store.get_patient(p.id)) == ZERO


# ---- who sees it --------------------------------------------------------------------------------------

def test_the_demo_household_is_high_in_the_reviewer_queue(client, store):
    pid = seed_demo(store)["patient_id"]
    everyone = client.get("/flags", headers=TOKEN).json()["flags"]
    flags = [f for f in everyone if f["patient_id"] == pid]  # Rahima; the other three are in test_demo_ranking
    assert flags and all(f["triage"]["level"] == "high" and len(f["triage"]["reasons"]) == 3 for f in flags)
    assert "probability" not in json.dumps(everyone) and "coef" not in json.dumps(everyone)


def test_switch_off_means_nothing_shows(client, store, monkeypatch):
    pid = seed_demo(store)["patient_id"]
    monkeypatch.setenv("ML_TRIAGE", "0")
    assert all("triage" not in f for f in client.get("/flags", headers=TOKEN).json()["flags"])
    assert client.get(f"/patients/{pid}/notify-family", headers=TOKEN).status_code == 404
    assert client.post(f"/patients/{pid}/notify-family", json={"recipients": ["shared"]}, headers=TOKEN).status_code == 404


def test_family_endpoints_never_carry_the_score(client, store):
    pid = seed_demo(store)["patient_id"]
    for path in ("", "/status", "/flags", "/items", "/report", "/activity", "/today", "/summary"):
        r = client.get(f"/patients/{pid}{path}")
        assert not re.search(r'"(triage|priority|probability|level|score)"\s*:', r.text), path


def test_reasons_and_message_have_no_dose_words():
    dose = re.compile(r"\bdoses?\b|\bmg\b|\btablets?\b|increase|reduce|\bstop\b|\bskip\b|ডোজ|মাত্রা|বাড়া|কমা|বন্ধ|মিগ্রা", re.I)
    for lang in ("bn", "en"):
        m = json.loads((ROOT / f"frontend/messages/{lang}.json").read_text(encoding="utf-8"))
        texts = m["review"]["triage"]
        assert set(texts["reasons"]) == set(triage_ml.FEATURES)
        for text in [*texts["reasons"].values(), m["activity"]["kind"]["pharmacist_wants_talk"], family_notice.TEXT[lang]]:
            assert not dose.search(text), text


# ---- notify the family ---------------------------------------------------------------------------------

def test_the_recipient_list_has_first_names_and_channels_but_no_contact_details(client, household):
    pid, (karim, nasrin) = household
    r = client.get(f"/patients/{pid}/notify-family", headers=PHARMACIST)
    assert r.status_code == 200, r.text
    assert r.json()["recipients"] == [
        {"id": f"user:{karim}", "name": "Karim", "role": "owner", "channels": ["app"]},
        {"id": f"user:{nasrin}", "name": "Nasrin", "role": "caregiver", "channels": ["app"]}]
    assert "@" not in r.text and "push.example" not in r.text


def test_every_ticked_member_gets_the_fixed_message_on_their_own_channels(client, store, household, outbox):
    pid, (karim, nasrin) = household
    listed = client.get(f"/patients/{pid}/notify-family", headers=PHARMACIST).json()["recipients"]
    assert [r["channels"] for r in listed] == [["app", "push"], ["app", "email"]]
    r = client.post(f"/patients/{pid}/notify-family", json={"recipients": [x["id"] for x in listed]}, headers=PHARMACIST)
    assert r.status_code == 200 and r.json()["notified"] == 2
    assert [e for e, _ in outbox["push"]] == ["https://push.example.org/karim"]
    assert [e.to for e in outbox["email"]] == ["nasrin@example.org"]
    text = outbox["email"][0].text
    assert "আমেনা খাতুন-এর ওষুধ নিয়ে আজ একটু কথা বলতে চান" in text and "৯৯৯" in text and "call 999" in text
    audit = store._all("SELECT actor, target, detail FROM audit_log WHERE action = 'family_notice'")
    assert len(audit) == 1 and json.loads(audit[0]["detail"]) == {"recipients": 2, "urgent": False}
    assert "@" not in audit[0]["detail"] and "Karim" not in audit[0]["detail"]


def feed(client, pid, session):
    return [a["kind"] for a in client.get(f"/patients/{pid}/activity", headers=cookie(session)).json()]


def sign_in(store, uid):
    from app.store import token_hash
    store._insert("INSERT INTO sessions (user_id, token_hash, created_at, expires_at) VALUES (?, ?, '2026-12-01', "
                  "'2999-01-01T00:00:00+00:00')", (uid, token_hash(f"s{uid}")))
    return f"s{uid}"


def test_an_unticked_member_gets_nothing(client, store, household, outbox):
    pid, (karim, nasrin) = household
    r = client.post(f"/patients/{pid}/notify-family", json={"recipients": [f"user:{nasrin}"]}, headers=PHARMACIST)
    assert r.json()["notified"] == 1 and outbox["push"] == [] and len(outbox["email"]) == 1
    assert "pharmacist_wants_talk" in feed(client, pid, sign_in(store, nasrin))
    assert "pharmacist_wants_talk" not in feed(client, pid, sign_in(store, karim))


def test_someone_who_has_not_accepted_cannot_be_added(client, store, household, outbox):
    pid, _ = household
    stranger = person(store, "x@example.org", "Stranger")
    for ids in ([f"user:{stranger}"], [], ["shared"], ["user:999999"]):
        assert client.post(f"/patients/{pid}/notify-family", json={"recipients": ids}, headers=PHARMACIST).status_code == 422
    assert outbox == {"push": [], "email": []}


def test_only_the_pharmacist_can_notify(client, store, household, outbox):
    pid, (karim, _) = household
    body = {"recipients": [f"user:{karim}"]}
    assert client.post(f"/patients/{pid}/notify-family", json=body).status_code == 401
    assert client.post(f"/patients/{pid}/notify-family", json=body,
                       headers=cookie(sign_in(store, karim))).status_code == 401
    assert client.post(f"/patients/{pid}/notify-family", json=body, headers=DOCTOR).status_code == 403
    assert client.post(f"/patients/{pid}/notify-family", json=body, headers=TOKEN).status_code == 404  # demo login, real family
    assert outbox == {"push": [], "email": []}


def test_once_per_household_in_24_hours(client, store, household, outbox):
    pid, (karim, _) = household
    body = {"recipients": [f"user:{karim}"]}
    assert client.post(f"/patients/{pid}/notify-family", json=body, headers=PHARMACIST).status_code == 200
    assert client.get(f"/patients/{pid}/notify-family", headers=PHARMACIST).json()["sent_at"]
    assert client.post(f"/patients/{pid}/notify-family", json=body, headers=PHARMACIST).status_code == 409
    assert len(outbox["push"]) == 1
    store._exec("UPDATE job_lock SET last_run = last_run - 86401 WHERE name = ?", (f"family_notice:{pid}",))
    assert client.post(f"/patients/{pid}/notify-family", json=body, headers=PHARMACIST).status_code == 200


def test_quiet_hours_keep_phones_silent_unless_urgent(client, store, household, outbox, monkeypatch):
    pid, (karim, _) = household
    monkeypatch.setattr(family_notice.calls, "quiet", lambda at: True)
    r = client.post(f"/patients/{pid}/notify-family", json={"recipients": [f"user:{karim}"]}, headers=PHARMACIST)
    assert r.json() == {"notified": 1, "quiet": True} and outbox["push"] == []
    assert "pharmacist_wants_talk" in feed(client, pid, sign_in(store, karim))
    store._exec("DELETE FROM job_lock WHERE name = ?", (f"family_notice:{pid}",))
    client.post(f"/patients/{pid}/notify-family", json={"recipients": [f"user:{karim}"], "urgent": True}, headers=PHARMACIST)
    assert len(outbox["push"]) == 1


def test_a_family_key_household_gets_one_shared_entry(client, store, outbox):
    p = store.create_patient(PatientIn(name="Old Household", age=70, conditions=[]))
    store.push_add(p.id, "https://push.example.org/phone", "k", "a")
    r = client.get(f"/patients/{p.id}/notify-family", headers=PHARMACIST).json()["recipients"]
    assert r == [{"id": "shared", "name": None, "role": None, "channels": ["app", "push"]}]
    client.post(f"/patients/{p.id}/notify-family", json={"recipients": ["shared"]}, headers=PHARMACIST)
    key = {"X-Family-Key": store.family_key(p.id)}
    kinds = [a["kind"] for a in client.get(f"/patients/{p.id}/activity", headers=key).json()]
    assert len(outbox["push"]) == 1 and "pharmacist_wants_talk" in kinds


def test_the_demo_shows_invented_members_and_a_reset_starts_over(client, store, outbox):
    pid = seed_demo(store)["patient_id"]
    listed = client.get(f"/patients/{pid}/notify-family", headers=TOKEN).json()["recipients"]
    assert [x["name"] for x in listed] == ["Karim (son)", "Nasrin (daughter)"]
    assert client.post(f"/patients/{pid}/notify-family", json={"recipients": [listed[0]["id"]]}, headers=TOKEN).status_code == 200
    assert client.get(f"/patients/{pid}/activity").json()[0]["kind"] == "pharmacist_wants_talk"
    assert outbox["email"] == []  # the demo household never emails anyone
    seed_demo(store)
    assert "pharmacist_wants_talk" not in client.get(f"/patients/{pid}/activity").text
    assert client.get(f"/patients/{pid}/notify-family", headers=TOKEN).json()["sent_at"] is None
    assert len(client.get(f"/patients/{pid}/notify-family", headers=TOKEN).json()["recipients"]) == 2


def test_the_tick_never_notifies_by_itself(store, household, outbox):
    missed.run_due(store, datetime(2026, 12, 25, 12, tzinfo=timezone.utc))
    assert store._all("SELECT * FROM family_notice") == []


def test_reasons_show_the_true_count_while_the_score_is_capped():
    x = dict.fromkeys(triage_ml.FEATURES, 0) | {"open_findings": 11}
    assert triage_ml.assess(x)["reasons"] == [{"code": "open_findings", "value": 11}]
    assert triage_ml.probability(x) == triage_ml.probability(x | {"open_findings": triage_ml.CAPS["open_findings"]})
