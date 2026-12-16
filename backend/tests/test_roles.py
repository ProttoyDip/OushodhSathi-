"""No cross-reviewing (Prompt 20, Stage C): a reviewer acts only on work routed to their own role.

Findings carry routed_to (doctor | pharmacist) from the rules engine. Household-level work has a fixed owner:
family questions, allergies, the schedule, an item's purpose and kidney tests are the pharmacist's; a Ramadan
timing plan is the doctor's. The wrong role gets 403 with a plain message; the demo obeys the same rule
(two demo logins: pharmacist and doctor). An admin can reassign a finding, with a reason that is logged.
"""
import pytest

from tests.conftest import DEMO_TOKEN, DOCTOR, ORIGIN, admin_login, session_headers
from tests.conftest import PHARMACIST as PHARM

DOC = DOCTOR
FOR_DOCTOR = "This case is for a doctor"
FOR_PHARMACIST = "This case is for a pharmacist"


@pytest.fixture
def case(client):
    """A household with a doctor finding (Napa + Ace, both paracetamol) and pharmacist findings (Beers)."""
    r = client.post("/patients", json={"name": "Role Test", "age": 72, "consent": True})
    pid, key = r.json()["id"], r.json()["family_key"]
    client.headers["X-Family-Key"] = key
    for b in ("Napa", "Ace", "Rivotril"):
        assert client.post(f"/patients/{pid}/items?confirmed=true", json={"brand": b, "prescriber": b}).status_code == 201
    assert client.post(f"/patients/{pid}/check").status_code == 200
    flags = client.get(f"/patients/{pid}/flags?view=reviewer", headers=PHARM).json()
    doc = next(f["id"] for f in flags if f["routed_to"] == "doctor")
    pharm = next(f["id"] for f in flags if f["routed_to"] == "pharmacist")
    item = client.get(f"/patients/{pid}/items").json()[0]["id"]
    return {"pid": pid, "doc": doc, "pharm": pharm, "item": item}


def _forbidden(r, message):
    assert r.status_code == 403, (r.status_code, r.text)
    assert r.json()["detail"] == message


DECIDE = {"status": "confirmed", "note": "Seen"}


# ---- findings: decide, undo, open, why -----------------------------------------------------------------

def test_a_pharmacist_cannot_decide_a_doctors_finding(client, case):
    _forbidden(client.post(f"/flags/{case['doc']}/review", headers=PHARM, json=DECIDE), FOR_DOCTOR)
    assert client.post(f"/flags/{case['doc']}/review", headers=DOC, json=DECIDE).status_code == 200


def test_a_doctor_cannot_decide_a_pharmacists_finding(client, case):
    _forbidden(client.post(f"/flags/{case['pharm']}/review", headers=DOC, json=DECIDE), FOR_PHARMACIST)
    assert client.post(f"/flags/{case['pharm']}/review", headers=PHARM, json=DECIDE).status_code == 200


def test_undo_open_and_why_follow_the_same_rule(client, case):
    client.post(f"/flags/{case['doc']}/review", headers=DOC, json=DECIDE)
    _forbidden(client.post(f"/flags/{case['doc']}/undo", headers=PHARM), FOR_DOCTOR)
    _forbidden(client.post(f"/flags/{case['doc']}/opened", headers=PHARM), FOR_DOCTOR)
    _forbidden(client.get(f"/flags/{case['doc']}/why", headers=PHARM), FOR_DOCTOR)
    assert client.get(f"/flags/{case['doc']}/why", headers=DOC).status_code == 200
    assert client.post(f"/flags/{case['pharm']}/opened", headers=PHARM).status_code == 204
    _forbidden(client.get(f"/flags/{case['pharm']}/why", headers=DOC), FOR_PHARMACIST)
    assert client.post(f"/flags/{case['doc']}/undo", headers=DOC).status_code == 200


def test_each_queue_holds_only_its_own_findings(client, case):
    pharm = client.get("/flags", headers=PHARM).json()
    doc = client.get("/flags", headers=DOC).json()
    assert pharm["flags"] and all(f["routed_to"] == "pharmacist" for f in pharm["flags"])
    assert doc["flags"] and all(f["routed_to"] == "doctor" for f in doc["flags"])
    assert pharm["other_waiting"] == len(doc["flags"]) and doc["other_waiting"] == len(pharm["flags"])


# ---- household work with a fixed owner -------------------------------------------------------------------

def test_household_work_for_the_pharmacist(client, case):
    pid, item = case["pid"], case["item"]
    qid = client.post(f"/patients/{pid}/questions", json={"text": "Can she take these together?"}).json()["id"]
    attempts = [
        lambda h: client.post(f"/questions/{qid}/reply", headers=h, json={"reply": "Yes, the pharmacist checked."}),
        lambda h: client.post(f"/patients/{pid}/allergies/confirm", headers=h, json={}),
        lambda h: client.post(f"/patients/{pid}/schedule/approve", headers=h, json={}),
        lambda h: client.patch(f"/items/{item}/clinical", headers=h, json={"purpose": "Pain or fever"}),
        lambda h: client.post(f"/patients/{pid}/kidney-tests", headers=h, json={"creatinine": 1.1, "taken_on": "2026-12-01"}),
    ]
    for go in attempts:
        _forbidden(go(DOC), FOR_PHARMACIST)
    for go in attempts:
        assert go(PHARM).status_code in (200, 201), go


def test_a_ramadan_plan_is_the_doctors(client, case):
    body = {"note": "Take the morning dose at sehri.", "items": []}
    _forbidden(client.post(f"/patients/{case['pid']}/ramadan-approve", headers=PHARM, json=body), FOR_DOCTOR)
    assert client.post(f"/patients/{case['pid']}/ramadan-approve", headers=DOC, json=body).status_code != 403


def test_the_case_summary_needs_a_case_for_your_role(client, case):
    assert client.get(f"/patients/{case['pid']}/case-summary", headers=PHARM).status_code == 200
    assert client.get(f"/patients/{case['pid']}/case-summary", headers=DOC).status_code == 200  # it has a doctor finding
    other = client.post("/patients", json={"name": "Only Beers", "age": 72, "consent": True}).json()
    client.headers["X-Family-Key"] = other["family_key"]
    client.post(f"/patients/{other['id']}/items?confirmed=true", json={"brand": "Rivotril"})
    client.post(f"/patients/{other['id']}/check")
    _forbidden(client.get(f"/patients/{other['id']}/case-summary", headers=DOC), FOR_PHARMACIST)


# ---- the admin reassigns, with a logged reason ----------------------------------------------------------

def test_an_admin_reassigns_a_finding_with_a_reason(client, case):
    ADMIN = admin_login(client)
    url = f"/admin/flags/{case['doc']}/reassign"
    assert client.post(url, json={"routed_to": "pharmacist", "reason": "Pack check, not a prescribing question"}).status_code == 401
    assert client.post(url, headers=ADMIN, json={"routed_to": "pharmacist", "reason": ""}).status_code == 422
    r = client.post(url, headers=ADMIN, json={"routed_to": "pharmacist", "reason": "Pack check, not a prescribing question"})
    assert r.status_code == 200 and r.json()["routed_to"] == "pharmacist"
    assert client.post(f"/flags/{case['doc']}/review", headers=PHARM, json=DECIDE).status_code == 200
    history = client.get(f"/patients/{case['pid']}/reviews", headers=PHARM).json()
    moved = [h for h in history if h["status"] == "reassigned"]
    assert moved and "Pack check" in moved[0]["note"] and "doctor" in moved[0]["note"]


def test_the_demo_doctor_login_is_refused_on_the_pilot(client, monkeypatch):
    demo_doc = session_headers(client.post("/auth/demo-reviewer", json={"role": "doctor"}, headers={"Origin": ORIGIN}))
    assert client.get("/flags", headers=demo_doc).status_code == 200  # demo instance: the demo doctor account works
    monkeypatch.setenv("DEMO_MODE", "false")
    assert client.get("/flags", headers=demo_doc).status_code == 401  # pilot: no shared logins at all
    assert client.get("/flags", headers=DEMO_TOKEN).status_code == 401
    assert client.get("/flags", headers=DOC).status_code == 200  # a real, checked account still works


def test_a_reassignment_is_written_to_the_audit_log(client, store, case):
    ADMIN = admin_login(client)
    client.post(f"/admin/flags/{case['doc']}/reassign", headers=ADMIN,
                json={"routed_to": "pharmacist", "reason": "Pack check, not a prescribing question"})
    rows = store._all("SELECT * FROM audit_log WHERE action = 'flag.reassign'")
    assert len(rows) == 1
    row = rows[0]
    assert row["actor"] == "admin@example.org" and row["action"] == "flag.reassign" and row["target"] == f"flag:{case['doc']}"
    assert '"from": "doctor"' in row["detail"] and '"to": "pharmacist"' in row["detail"] and "Pack check" in row["detail"]
    assert row["at"]
