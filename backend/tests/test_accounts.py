"""Real accounts and proper families (Prompt 20, Stage B): email + password, a session cookie, families with
owner / caregiver / viewer roles, invites, and claiming an old family-key household. Permissions are enforced by
the API, never only by the UI."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app import accounts, main

PW = "correct horse battery"


@pytest.fixture
def browser(store):
    """A browser on https (the session cookie is Secure): a TestClient keeps cookies between requests."""
    main.app.dependency_overrides[main.get_store] = lambda: store
    # a real browser sends Origin on every write; without it the session cookie is refused (app/edge.py)
    yield lambda: TestClient(main.app, base_url="https://testserver", headers={"Origin": "http://localhost:3000"})
    main.app.dependency_overrides.clear()


def signup(b, email="nusrat@example.org", name="Nusrat", password=PW):
    r = b.post("/auth/signup", json={"email": email, "password": password, "name": name})
    assert r.status_code == 201, r.text
    return r.json()["user"]


def new_family(b, name="Karim family", patient="Abdul Karim"):
    r = b.post("/families", json={"name": name, "consent": True, "patient": {"name": patient, "age": 72}})
    assert r.status_code == 201, r.text
    return r.json()["family"]["id"], r.json()["patient"]["id"]


def invite(b, fid, role="caregiver"):
    r = b.post(f"/families/{fid}/invites", json={"role": role})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def join(store, browser, fid, token, email):
    b = browser()
    signup(b, email=email, name=email.split("@")[0])
    return b, b.post("/invites/accept", json={"token": token})


# ---- signing up, in and out ---------------------------------------------------------------------

def test_signup_signs_in_and_me_knows_who(browser):
    b = browser()
    user = signup(b)
    assert user["email"] == "nusrat@example.org" and "password" not in str(user)
    me = b.get("/auth/me")
    assert me.status_code == 200 and me.json()["user"]["name"] == "Nusrat"


def test_session_cookie_is_httponly_secure_lax(browser):
    r = browser().post("/auth/signup", json={"email": "a@example.org", "password": PW, "name": "A"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie


def test_passwords_and_sessions_are_stored_only_as_hashes(browser, store):
    b = browser()
    signup(b)
    row = store._all("SELECT password_hash FROM users WHERE email = ?", ("nusrat@example.org",))[0]
    assert PW not in row["password_hash"] and row["password_hash"].startswith("$argon2id$")
    token = b.cookies.get(accounts.COOKIE)
    assert token and not store._all("SELECT id FROM sessions WHERE token_hash = ?", (token,))


def test_login_logout_and_wrong_password(browser):
    signup(browser())
    b = browser()
    assert b.post("/auth/login", json={"email": "nusrat@example.org", "password": "wrong password!"}).status_code == 401
    assert b.post("/auth/login", json={"email": "nobody@example.org", "password": PW}).status_code == 401
    assert b.post("/auth/login", json={"email": "NUSRAT@example.org ", "password": PW}).status_code == 200
    assert b.get("/auth/me").status_code == 200
    assert b.post("/auth/logout").status_code == 204
    assert b.get("/auth/me").status_code == 401


def test_a_logged_out_session_cannot_be_replayed(browser):
    b = browser()
    signup(b)
    token = b.cookies.get(accounts.COOKIE)
    b.post("/auth/logout")
    replay = browser()
    replay.cookies.set(accounts.COOKIE, token)
    assert replay.get("/auth/me").status_code == 401


def test_short_passwords_and_duplicate_emails_are_refused(browser):
    b = browser()
    assert b.post("/auth/signup", json={"email": "x@example.org", "password": "short", "name": "X"}).status_code == 422
    signup(b, email="dup@example.org")
    r = browser().post("/auth/signup", json={"email": "Dup@example.org", "password": PW, "name": "Y"})
    assert r.status_code == 409


def test_forgot_password_never_says_whether_the_email_exists_and_reset_works(browser, monkeypatch):
    signup(browser())
    sent = {}
    monkeypatch.setattr(accounts, "send_reset", lambda store, email, link: sent.update(email=email, link=link))
    b = browser()
    assert b.post("/auth/forgot", json={"email": "nusrat@example.org"}).status_code == 202
    assert b.post("/auth/forgot", json={"email": "nobody@example.org"}).status_code == 202
    assert sent["email"] == "nusrat@example.org"
    token = sent["link"].split("token=")[1]
    assert b.post("/auth/reset", json={"token": token, "password": "a brand new passphrase"}).status_code == 204
    assert b.post("/auth/reset", json={"token": token, "password": "another new passphrase"}).status_code == 410
    assert b.post("/auth/login", json={"email": "nusrat@example.org", "password": PW}).status_code == 401
    assert b.post("/auth/login", json={"email": "nusrat@example.org", "password": "a brand new passphrase"}).status_code == 200


# ---- families ------------------------------------------------------------------------------------

def test_creating_a_family_makes_the_creator_owner_of_its_first_patient(browser):
    b = browser()
    signup(b)
    fid, pid = new_family(b)
    fam = b.get("/auth/me").json()["families"]
    assert fam == [{"id": fid, "name": "Karim family", "role": "owner",
                    "patients": [{"id": pid, "name": "Abdul Karim"}]}]
    assert b.get(f"/patients/{pid}").status_code == 200  # no family key needed: the session opens it


def test_a_family_needs_consent_and_a_signed_in_user(browser):
    b = browser()
    assert b.post("/families", json={"name": "F", "consent": True, "patient": {"name": "P", "age": 70}}).status_code == 401
    signup(b)
    assert b.post("/families", json={"name": "F", "consent": False, "patient": {"name": "P", "age": 70}}).status_code == 422


def test_another_familys_patient_is_not_found(browser):
    a = browser()
    signup(a, email="a@example.org")
    _, pid = new_family(a)
    outsider = browser()
    signup(outsider, email="b@example.org")
    for url in (f"/patients/{pid}", f"/patients/{pid}/items", f"/patients/{pid}/passport"):
        assert outsider.get(url).status_code == 404, url
    assert outsider.post(f"/patients/{pid}/items", json={"brand": "Napa"}).status_code == 404
    assert browser().get(f"/patients/{pid}").status_code == 404  # signed out


def test_outsiders_cannot_see_a_familys_members(browser):
    a = browser()
    signup(a, email="a@example.org")
    fid, _ = new_family(a)
    o = browser()
    signup(o, email="o@example.org")
    assert o.get(f"/families/{fid}").status_code == 404
    assert o.post(f"/families/{fid}/invites", json={"role": "caregiver"}).status_code == 404


# ---- invites and roles -----------------------------------------------------------------------------

def test_a_caregiver_writes_a_viewer_only_reads(browser, store):
    owner = browser()
    signup(owner)
    fid, pid = new_family(owner)
    carer, r = join(store, browser, fid, invite(owner, fid, "caregiver"), "carer@example.org")
    assert r.status_code == 200 and r.json()["role"] == "caregiver"
    viewer, r = join(store, browser, fid, invite(owner, fid, "viewer"), "viewer@example.org")
    assert r.status_code == 200

    assert carer.post(f"/patients/{pid}/items", json={"brand": "Napa"}).status_code == 201
    assert viewer.get(f"/patients/{pid}/items").status_code == 200
    assert viewer.post(f"/patients/{pid}/items", json={"brand": "Ace"}).status_code == 403
    item = viewer.get(f"/patients/{pid}/items").json()[0]["id"]
    assert viewer.delete(f"/items/{item}").status_code == 403
    assert viewer.post(f"/families/{fid}/invites", json={"role": "viewer"}).status_code == 403
    assert carer.post(f"/families/{fid}/invites", json={"role": "viewer"}).status_code == 403  # owner only


def test_an_invite_works_once(browser, store):
    owner = browser()
    signup(owner)
    fid, _ = new_family(owner)
    token = invite(owner, fid)
    _, first = join(store, browser, fid, token, "one@example.org")
    _, second = join(store, browser, fid, token, "two@example.org")
    assert first.status_code == 200 and second.status_code == 410


def test_an_invite_expires_after_seven_days(browser, store, monkeypatch):
    owner = browser()
    signup(owner)
    fid, _ = new_family(owner)
    token = invite(owner, fid)
    later = datetime.now(timezone.utc) + timedelta(days=7, minutes=1)
    monkeypatch.setattr(accounts, "_now", lambda: later)
    _, r = join(store, browser, fid, token, "late@example.org")
    assert r.status_code == 410


def test_a_bad_invite_token_is_not_found(browser):
    b = browser()
    signup(b)
    assert b.post("/invites/accept", json={"token": "made-up"}).status_code == 404


def test_the_ninth_member_is_refused(browser, store):
    owner = browser()
    signup(owner)
    fid, _ = new_family(owner)
    for i in range(7):  # owner + 7 = 8, the WhatsApp-group limit
        assert join(store, browser, fid, invite(owner, fid), f"m{i}@example.org")[1].status_code == 200
    assert owner.post(f"/families/{fid}/invites", json={"role": "viewer"}).status_code == 409
    assert len(owner.get(f"/families/{fid}").json()["members"]) == 8


def test_owner_changes_roles_and_removes_members_but_keeps_an_owner(browser, store):
    owner = browser()
    me = signup(owner)
    fid, pid = new_family(owner)
    carer, _ = join(store, browser, fid, invite(owner, fid), "carer@example.org")
    cid = carer.get("/auth/me").json()["user"]["id"]
    assert owner.patch(f"/families/{fid}/members/{cid}", json={"role": "viewer"}).status_code == 200
    assert carer.post(f"/patients/{pid}/items", json={"brand": "Napa"}).status_code == 403
    assert owner.patch(f"/families/{fid}/members/{me['id']}", json={"role": "viewer"}).status_code == 409  # last owner
    assert owner.delete(f"/families/{fid}/members/{cid}").status_code == 204
    assert carer.get(f"/patients/{pid}").status_code == 404


# ---- old family-key households -----------------------------------------------------------------

def test_claiming_a_household_moves_it_into_my_family(browser, client):
    old = client.post("/patients", json={"name": "Old Household", "age": 75, "consent": True}).json()
    pid, key = old["id"], old["family_key"]
    b = browser()
    signup(b)
    assert b.post(f"/patients/{pid}/claim", headers={"X-Family-Key": "wrong"}).status_code == 404
    r = b.post(f"/patients/{pid}/claim", headers={"X-Family-Key": key})
    assert r.status_code == 200
    fid = r.json()["family"]["id"]
    assert b.get("/auth/me").json()["families"][0]["patients"] == [{"id": pid, "name": "Old Household"}]
    assert b.get(f"/patients/{pid}").status_code == 200  # by session now
    # the old link keeps working for relatives who still have it ...
    assert client.get(f"/patients/{pid}", headers={"X-Family-Key": key}).status_code == 200
    # ... and a second claim is refused: it already belongs to a family
    other = browser()
    signup(other, email="other@example.org")
    assert other.post(f"/patients/{pid}/claim", headers={"X-Family-Key": key}).status_code == 409
    assert fid


def test_an_old_link_turns_read_only_thirty_days_after_the_claim(browser, client, monkeypatch):
    old = client.post("/patients", json={"name": "Old Household", "age": 75, "consent": True}).json()
    pid, key = old["id"], old["family_key"]
    b = browser()
    signup(b)
    b.post(f"/patients/{pid}/claim", headers={"X-Family-Key": key})
    later = datetime.now(timezone.utc) + timedelta(days=31)
    monkeypatch.setattr(accounts, "_now", lambda: later)
    assert client.get(f"/patients/{pid}", headers={"X-Family-Key": key}).status_code == 200
    assert client.post(f"/patients/{pid}/items", json={"brand": "Napa"}, headers={"X-Family-Key": key}).status_code == 403
    assert b.post(f"/patients/{pid}/items", json={"brand": "Napa"}).status_code == 404  # 30-day session expired too
    b.post("/auth/login", json={"email": "nusrat@example.org", "password": PW})
    assert b.post(f"/patients/{pid}/items", json={"brand": "Napa"}).status_code == 201  # signed in, the family writes


def test_unclaimed_family_links_keep_working(client):
    old = client.post("/patients", json={"name": "Old Household", "age": 75, "consent": True}).json()
    r = client.post(f"/patients/{old['id']}/items", json={"brand": "Napa"}, headers={"X-Family-Key": old["family_key"]})
    assert r.status_code == 201


def test_the_demo_household_needs_no_account(client, store):
    from app.demo_seed import seed_demo
    pid = seed_demo(store)["patient_id"]
    assert client.get(f"/patients/{pid}").status_code == 200
    assert client.get(f"/patients/{pid}/items").status_code == 200
