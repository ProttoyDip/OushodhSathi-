"""Admin and reviewer accounts (Prompt 22, Step 2 = Prompt 20, Stage C).

Admins and reviewers are users (Stage B tables) with the role admin, reviewer_pharmacist or reviewer_doctor.
ADMIN_SETUP_TOKEN only bootstraps the first admin, once, through /admin/setup; after that the route is 404.
A reviewer is invited by email (7 days, single use; the link sets their password), checked by an admin
(BMDC for a doctor, Pharmacy Council certificate for a pharmacist), and only then signs in.
Status: invited -> verified -> active -> revoked. Every admin action is written to audit_log.
"""
from datetime import date

import pytest

from tests.conftest import ORIGIN, active_reviewer, admin_login, session_headers

SETUP = {"email": "admin@example.org", "password": "a long admin password", "name": "Prottoy"}
TOKEN = {"X-Admin-Token": "test-admin"}
DOCTOR_IN = {"name": "Dr. Karim", "email": "karim@example.org", "role": "doctor", "reg_no": "A-12345"}
PHARM_IN = {"name": "Pharm. Rahman", "email": "rahman@example.org", "role": "pharmacist", "reg_no": "PC-A-778"}
CHECKED = {"checked": True, "checked_on": "2026-12-10"}


@pytest.fixture
def admin(client):
    return admin_login(client)


def actions(store) -> list[str]:
    return [r["action"] for r in store._all("SELECT action FROM audit_log ORDER BY id")]


# ---- the first admin, bootstrapped once by ADMIN_SETUP_TOKEN ---------------------------------------------

def test_setup_needs_the_setup_token(client, monkeypatch):
    assert client.post("/admin/setup", json=SETUP).status_code == 401
    assert client.post("/admin/setup", json=SETUP, headers={"X-Admin-Token": "wrong"}).status_code == 401


def test_setup_is_not_found_when_the_setup_token_is_unset(client, monkeypatch):
    monkeypatch.setenv("ADMIN_SETUP_TOKEN", "")
    assert client.post("/admin/setup", json=SETUP, headers=TOKEN).status_code == 404
    monkeypatch.setenv("ADMIN_TOKEN", "test-admin")  # the old name opens nothing
    assert client.post("/admin/setup", json=SETUP, headers=TOKEN).status_code == 404


def test_setup_is_not_found_once_any_admin_exists(client, store):
    store._insert("INSERT INTO users (email, password_hash, name, locale, role, created_at) "
                  "VALUES ('x@example.org', 'h', 'X', 'bn', 'admin', '2026-12-16T00:00:00+00:00')")
    assert client.post("/admin/setup", json=SETUP, headers=TOKEN).status_code == 404
    assert client.post("/admin/setup", json=SETUP).status_code == 404  # no hint whether a token would work


def test_setup_compares_the_token_in_constant_time():
    import inspect
    from app import admin
    src = inspect.getsource(admin)
    assert "compare_digest" in src and 'os.getenv("ADMIN_SETUP_TOKEN"' in src and '"ADMIN_TOKEN"' not in src


def test_setup_is_rate_limited(client, monkeypatch):
    codes = [client.post("/admin/setup", json=SETUP, headers={"X-Admin-Token": "wrong"}).status_code
             for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[5:] == [429, 429]


def test_setup_makes_one_admin_then_turns_itself_off(client, store):
    r = client.post("/admin/setup", json=SETUP, headers=TOKEN)
    assert r.status_code == 201, r.text
    assert r.json()["user"]["role"] == "admin"
    assert store._all("SELECT role FROM users WHERE email = ?", (SETUP["email"],))[0]["role"] == "admin"
    again = client.post("/admin/setup", json={**SETUP, "email": "second@example.org"}, headers=TOKEN)
    assert again.status_code == 404
    assert store._all("SELECT COUNT(*) AS n FROM users WHERE role = 'admin'")[0]["n"] == 1
    assert actions(store) == ["admin.setup"]


def test_the_admin_token_opens_no_admin_route(client, admin):
    for method, url in [("get", "/admin/reviewers"), ("get", "/admin/audit"),
                        ("post", "/admin/reviewers/1/revoke"), ("post", "/admin/patients/1/family-key")]:
        assert getattr(client, method)(url, headers=TOKEN).status_code == 401, url


def test_admin_routes_refuse_families_and_reviewers(client, admin):
    fam = client.post("/auth/signup", headers={"Origin": ORIGIN},
                      json={"email": "fam@example.org", "password": "family password 1", "name": "Fam"})
    family = session_headers(fam)
    doctor = active_reviewer(client, admin, DOCTOR_IN)
    for who in (family, doctor):
        assert client.get("/admin/reviewers", headers=who).status_code == 403
        assert client.post("/admin/reviewers", headers=who, json=PHARM_IN).status_code == 403
    assert client.get("/admin/reviewers").status_code == 401


# ---- inviting, checking and activating a reviewer -------------------------------------------------------

def test_an_invite_is_shown_once_and_stored_hashed(client, store, admin):
    r = client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "invited" and body["invite_url"].endswith(body["token"])
    assert "/review/invite/" in body["invite_url"]
    assert body["token"] not in str(store._all("SELECT * FROM reviewers"))
    listed = client.get("/admin/reviewers", headers=admin).json()
    assert body["token"] not in str(listed) and DOCTOR_IN["email"] in [r["email"] for r in listed]
    assert "reviewer.invite" in actions(store)


@pytest.mark.parametrize("bad", [
    {**DOCTOR_IN, "reg_no": ""}, {**DOCTOR_IN, "email": "not-an-email"}, {**DOCTOR_IN, "role": "admin"},
])
def test_an_invite_needs_a_registration_number_and_an_email(client, admin, bad):
    assert client.post("/admin/reviewers", headers=admin, json=bad).status_code == 422


def test_the_invite_page_shows_who_is_invited(client, admin):
    token = client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN).json()["token"]
    r = client.get(f"/reviewer-invites/{token}")
    assert r.status_code == 200 and r.json() == {"name": "Dr. Karim", "email": "karim@example.org", "role": "doctor"}
    assert client.get("/reviewer-invites/not-a-real-token").status_code == 404


def test_only_an_active_reviewer_signs_in(client, store, admin):
    inv = client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN).json()
    assert client.post("/reviewer-invites/accept",
                       json={"token": inv["token"], "password": "doctor password 1"}).json()["status"] == "invited"
    login = {"email": DOCTOR_IN["email"], "password": "doctor password 1"}
    r = client.post("/auth/login", json=login, headers={"Origin": ORIGIN})
    assert r.status_code == 403 and "not active" in r.json()["detail"]
    # the admin ticks "BMDC checked" with the date: now the doctor is active
    v = client.post(f"/admin/reviewers/{inv['id']}/verify", headers=admin, json=CHECKED)
    assert v.status_code == 200 and v.json()["status"] == "active" and v.json()["checked_on"] == "2026-12-10"
    me = client.get("/reviewer/me", headers=session_headers(client.post("/auth/login", json=login, headers={"Origin": ORIGIN})))
    assert me.status_code == 200 and me.json()["name"] == "Dr. Karim" and me.json()["role"] == "doctor"
    assert actions(store) == ["admin.setup", "reviewer.invite", "reviewer.verify"]


def test_verified_before_the_password_turns_active_on_accept(client, admin):
    inv = client.post("/admin/reviewers", headers=admin, json=PHARM_IN).json()
    assert client.post(f"/admin/reviewers/{inv['id']}/verify", headers=admin, json=CHECKED).json()["status"] == "verified"
    out = client.post("/reviewer-invites/accept", json={"token": inv["token"], "password": "pharm password 1"})
    assert out.json()["status"] == "active"


def test_verifying_needs_the_tick_and_a_date(client, admin):
    rid = client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN).json()["id"]
    for bad in ({"checked": False, "checked_on": "2026-12-10"}, {"checked": True}, {"checked": True, "checked_on": "soon"}):
        assert client.post(f"/admin/reviewers/{rid}/verify", headers=admin, json=bad).status_code == 422
    future = {"checked": True, "checked_on": date(2099, 1, 1).isoformat()}
    assert client.post(f"/admin/reviewers/{rid}/verify", headers=admin, json=future).status_code == 422


def test_an_invite_works_once_and_for_seven_days(client, store, admin):
    inv = client.post("/admin/reviewers", headers=admin, json=PHARM_IN).json()
    ok = client.post("/reviewer-invites/accept", json={"token": inv["token"], "password": "pharm password 1"})
    assert ok.status_code == 200
    again = client.post("/reviewer-invites/accept", json={"token": inv["token"], "password": "another password 2"})
    assert again.status_code in (404, 410)
    late = client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN).json()
    store._exec("UPDATE reviewers SET invite_expires_at = ? WHERE id = ?", ("2000-01-01T00:00:00+00:00", late["id"]))
    assert client.post("/reviewer-invites/accept",
                       json={"token": late["token"], "password": "doctor password 1"}).status_code == 410


def test_an_invited_email_cannot_take_over_a_family_account(client, admin):
    client.post("/auth/signup", headers={"Origin": ORIGIN},
                json={"email": DOCTOR_IN["email"], "password": "family password 1", "name": "Someone"})
    assert client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN).status_code == 409


# ---- revoke and re-invite ---------------------------------------------------------------------------------

def test_a_revoked_reviewer_is_locked_out_at_once(client, store, admin):
    doctor = active_reviewer(client, admin, DOCTOR_IN)
    rid = client.get("/reviewer/me", headers=doctor).json()["id"]
    assert client.post(f"/admin/reviewers/{rid}/revoke", headers=admin).json()["status"] == "revoked"
    assert client.get("/reviewer/me", headers=doctor).status_code == 401
    login = {"email": DOCTOR_IN["email"], "password": "reviewer password 1"}
    assert client.post("/auth/login", json=login, headers={"Origin": ORIGIN}).status_code == 403
    assert "reviewer.revoke" in actions(store)


def test_a_reinvite_issues_a_new_link_and_needs_a_new_check(client, store, admin):
    doctor = active_reviewer(client, admin, DOCTOR_IN)
    rid = client.get("/reviewer/me", headers=doctor).json()["id"]
    client.post(f"/admin/reviewers/{rid}/revoke", headers=admin)
    again = client.post(f"/admin/reviewers/{rid}/reinvite", headers=admin).json()
    assert again["status"] == "invited" and again["token"] and again["checked_on"] is None
    client.post("/reviewer-invites/accept", json={"token": again["token"], "password": "a new password 9"})
    login = {"email": DOCTOR_IN["email"], "password": "a new password 9"}
    assert client.post("/auth/login", json=login, headers={"Origin": ORIGIN}).status_code == 403  # not checked yet
    client.post(f"/admin/reviewers/{rid}/verify", headers=admin, json=CHECKED)
    assert client.post("/auth/login", json=login, headers={"Origin": ORIGIN}).status_code == 200
    assert "reviewer.reinvite" in actions(store)


def test_reviewer_actions_on_a_missing_reviewer_are_404(client, admin):
    for url in ("/admin/reviewers/999/revoke", "/admin/reviewers/999/reinvite"):
        assert client.post(url, headers=admin).status_code == 404
    assert client.post("/admin/reviewers/999/verify", headers=admin, json=CHECKED).status_code == 404


# ---- the audit log, re-issuing a family link ------------------------------------------------------------

def test_the_audit_log_filters_by_who_what_and_when(client, admin):
    client.post("/admin/reviewers", headers=admin, json=DOCTOR_IN)
    client.post("/admin/reviewers", headers=admin, json=PHARM_IN)
    everything = client.get("/admin/audit", headers=admin).json()
    assert [r["action"] for r in everything] == ["reviewer.invite", "reviewer.invite", "admin.setup"]  # newest first
    assert all(r["actor"] == SETUP["email"] for r in everything)
    assert len(client.get("/admin/audit?action=reviewer.invite", headers=admin).json()) == 2
    assert client.get("/admin/audit?actor=nobody@example.org", headers=admin).json() == []
    assert client.get("/admin/audit?since=2099-01-01", headers=admin).json() == []
    assert len(client.get("/admin/audit?until=2099-01-01", headers=admin).json()) == 3


def test_reissuing_a_family_link_is_audited(client, store, admin):
    pid = client.post("/patients", json={"name": "Lost Link", "age": 70, "consent": True}).json()["id"]
    r = client.post(f"/admin/patients/{pid}/family-key", headers=admin)
    assert r.status_code == 200 and r.json()["family_key"]
    row = store._all("SELECT * FROM audit_log WHERE action = 'family.link_reissue'")[0]
    assert row["target"] == f"patient:{pid}" and r.json()["family_key"] not in row["detail"]


# ---- demo reviewer accounts (DEMO_MODE only); the +doctor token is gone ----------------------------------

def test_two_demo_reviewer_sign_ins_in_demo_mode(client):
    for role in ("pharmacist", "doctor"):
        r = client.post("/auth/demo-reviewer", json={"role": role}, headers={"Origin": ORIGIN})
        assert r.status_code == 200, r.text
        me = client.get("/reviewer/me", headers=session_headers(r)).json()
        assert me["role"] == role and me["is_demo"] is True


def test_demo_reviewer_sign_in_is_off_on_the_pilot(client, monkeypatch):
    r = client.post("/auth/demo-reviewer", json={"role": "doctor"}, headers={"Origin": ORIGIN})
    doctor = session_headers(r)
    monkeypatch.setenv("DEMO_MODE", "false")
    assert client.post("/auth/demo-reviewer", json={"role": "doctor"}, headers={"Origin": ORIGIN}).status_code == 404
    assert client.get("/reviewer/me", headers=doctor).status_code == 401  # a demo account never works on the pilot


def test_the_plus_doctor_token_no_longer_exists(client):
    assert client.get("/reviewer/me", headers={"X-Reviewer-Token": "test-token+doctor"}).status_code == 401
    assert client.get("/reviewer/me", headers={"X-Reviewer-Token": "test-token"}).json()["role"] == "pharmacist"


def test_the_weekly_email_runs_in_the_tick():
    from app import main
    assert "weekly_email" in [name for name, _ in main._due_tasks(None)]  # type: ignore[arg-type]
