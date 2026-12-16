"""Part B2: while DEMO_MODE=1, the demo reviewer logins (the shared demo token and the two /auth/demo-reviewer
accounts) open demo households (is_demo=1) only. A real household (is_demo=0) is 'not found' to them, in
lists and on every reviewer route. A real, checked reviewer account still sees everyone."""
import pytest

from app.models import Flag, PatientIn
from tests.conftest import DEMO_TOKEN as PHARMACIST, ORIGIN, active_reviewer, admin_login, session_headers


@pytest.fixture
def homes(store):
    """One demo household and one real one, each with a pending pharmacist finding and an open question."""
    out = {}
    for kind, demo in (("demo", True), ("real", False)):
        p = store.create_patient(PatientIn(name=f"{kind} home", age=70, is_demo=demo), consent=True)
        store.sync_flags(p.id, [Flag(key=f"x:{kind}", code="DUPLICATE_GENERIC", severity="red", item_ids=[],
                                     evidence="e", routed_to="pharmacist", data_source="test")])
        flag = store.list_flags(p.id)[0]
        q = store.add_question(p.id, "can I take this with food?")
        store.update_patient(p.id, ramadan_status="requested", ramadan_requested_at="2026-12-01T00:00:00+00:00")
        out[kind] = {"pid": p.id, "flag": flag.id, "qid": q["id"]}
    return out


def demo_logins(client):
    signed = client.post("/auth/demo-reviewer", json={"role": "pharmacist"}, headers={"Origin": ORIGIN})
    assert signed.status_code == 200, signed.text
    return {"token": PHARMACIST, "account": session_headers(signed)}


@pytest.mark.parametrize("login", ["token", "account"])
def test_demo_reviewer_lists_show_demo_households_only(client, homes, login):
    h = demo_logins(client)[login]
    demo = homes["demo"]["pid"]
    assert {p["id"] for p in client.get("/patients", headers=h).json()} == {demo}
    assert {f["patient_id"] for f in client.get("/flags", headers=h).json()["flags"]} == {demo}
    assert {q["patient_id"] for q in client.get("/questions", headers=h).json()["questions"]} == {demo}
    assert {r["patient"]["id"] for r in client.get("/ramadan/requests", headers=h).json()} == {demo}


@pytest.mark.parametrize("login", ["token", "account"])
def test_demo_reviewer_cannot_open_a_real_household(client, homes, login):
    h = demo_logins(client)[login]
    real = homes["real"]
    for path in (f"/patients/{real['pid']}", f"/patients/{real['pid']}/reviews", f"/patients/{real['pid']}/items",
                 f"/patients/{real['pid']}/adherence", f"/flags/{real['flag']}/why"):
        assert client.get(path, headers=h).status_code == 404, path
    r = client.post(f"/flags/{real['flag']}/review", headers=h, json={"decision": "confirmed", "note": "ok"})
    assert r.status_code == 404
    r = client.post(f"/questions/{real['qid']}/reply", headers=h, json={"reply": "yes, with food"})
    assert r.status_code == 404
    # the demo household still opens
    demo = homes["demo"]
    assert client.get(f"/patients/{demo['pid']}/reviews", headers=h).status_code == 200
    assert client.get(f"/flags/{demo['flag']}/why", headers=h).status_code == 200


def test_a_real_reviewer_account_still_sees_every_household(client, homes):
    admin = admin_login(client)
    rev = active_reviewer(client, admin, {"name": "Real Pharmacist", "email": "ph@example.org", "role": "pharmacist",
                                         "reg_no": "PC-A-1"})
    assert {p["id"] for p in client.get("/patients", headers=rev).json()} == {homes["demo"]["pid"], homes["real"]["pid"]}
    assert client.get(f"/patients/{homes['real']['pid']}/reviews", headers=rev).status_code == 200


# ---- Part B1: SYNTHETIC_DATA_ONLY=1 refuses to start while any household is real ----------------

def test_synthetic_data_only_refuses_to_start_with_a_real_household(store, monkeypatch):
    from fastapi.testclient import TestClient

    from app import main
    from app.store import StorageError
    monkeypatch.setattr(main, "get_store", lambda: store)
    monkeypatch.setenv("SYNTHETIC_DATA_ONLY", "1")
    store.create_patient(PatientIn(name="seed", age=70, is_demo=True), consent=True)
    with TestClient(main.app):
        pass  # demo households only: starts
    store.create_patient(PatientIn(name="a real family", age=70), consent=True)
    with pytest.raises(StorageError, match="1 real household"):
        with TestClient(main.app):
            pass
    monkeypatch.setenv("SYNTHETIC_DATA_ONLY", "0")
    with TestClient(main.app):
        pass  # the pilot setting: real households are expected
