"""The API behind the site's own address (Vercel external rewrite /api/* -> Render).

- Vercel adds x-origin-secret; without it the API answers 404, except the routes cron-job.org and the
  providers call directly (/ping, /ping/db, /health, /jobs/tick and the provider webhooks).
- The visitor's IP comes from x-real-ip / x-forwarded-for only when the secret is valid.
- Nothing is cached by Vercel's rewrite cache: every response is private, no-store.
- The session cookie is __Host- prefixed; writes from another site's page are refused by Origin.
"""
import pytest
from fastapi import Request

from app import accounts, ratelimit

SECRET = "origin-secret-for-tests"
VIA_SITE = {"x-origin-secret": SECRET}
GATE = {"detail": "Not Found"}


@pytest.fixture
def gated(monkeypatch):
    monkeypatch.setenv("ORIGIN_SECRET", SECRET)


# ---- nothing is cached ------------------------------------------------------------------------------

def test_every_response_is_private_and_not_stored(client):
    for r in (client.get("/health"), client.get("/patients/999999"), client.post("/patients", json={}),
              client.get("/ping")):
        assert r.headers["cache-control"] == "private, no-store", r.request.url


def test_proxied_answers_stay_private_and_not_stored(client, gated):
    """frontend/vercel.ts leaves Vercel following the origin's Cache-Control, so this header is what keeps
    every answer through the site's /api/* out of Vercel's rewrite cache."""
    created = client.post("/patients", json={"name": "A", "age": 70, "consent": True}, headers=VIA_SITE)
    for r in (created, client.get(f"/patients/{created.json()['id']}", headers=VIA_SITE),
              client.get("/patients/999999", headers=VIA_SITE), client.get("/health", headers=VIA_SITE)):
        assert r.headers["cache-control"] == "private, no-store", (r.request.url, r.status_code)


# ---- the origin secret -----------------------------------------------------------------------------

def test_without_the_secret_the_api_is_not_found(client, gated):
    assert client.get("/patients").status_code == 404
    assert client.post("/patients", json={"name": "A", "age": 70, "consent": True}).status_code == 404
    assert client.get("/docs").status_code == 404
    assert client.get("/patients", headers={"x-origin-secret": "wrong"}).status_code == 404


def test_with_the_secret_requests_go_through(client, gated):
    r = client.post("/patients", json={"name": "A", "age": 70, "consent": True}, headers=VIA_SITE)
    assert r.status_code == 201


def test_cron_and_health_routes_need_no_secret(client, gated, monkeypatch):
    monkeypatch.setenv("TICK_SECRET", "t")
    assert client.get("/ping").status_code == 200
    assert client.head("/ping").status_code == 200
    assert client.get("/ping/db").status_code == 200
    assert client.get("/health").status_code == 200
    assert client.post("/jobs/tick", headers={"X-Tick-Secret": "t"}).status_code == 200


def test_provider_webhooks_get_past_the_gate(client, gated):
    """They check the provider's own signature instead; here only that the gate's 404 is not what answers."""
    for r in (client.get("/whatsapp/webhook"), client.post("/whatsapp/webhook", content=b"{}"),
              client.post("/calls/webhook/simulator")):
        assert not (r.status_code == 404 and r.json() == GATE), r.request.url


def test_without_a_configured_secret_nothing_is_gated(client, monkeypatch):
    monkeypatch.delenv("ORIGIN_SECRET", raising=False)  # local development talks to the API directly
    assert client.post("/patients", json={"name": "A", "age": 70, "consent": True}).status_code == 201


# ---- the visitor's IP ----------------------------------------------------------------------------------

def _req(headers: dict, peer: str = "10.0.0.1") -> Request:
    return Request({"type": "http", "method": "GET", "path": "/", "client": (peer, 1),
                    "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]})


def test_the_proxy_ip_is_trusted_only_with_the_secret(gated):
    proxied = {**VIA_SITE, "x-real-ip": "203.0.113.5", "x-forwarded-for": "198.51.100.1, 10.1.1.1",
               "cf-connecting-ip": "76.76.21.9"}  # the last one is Vercel's own address, as Render sees it
    assert ratelimit.client_ip(_req(proxied)) == "203.0.113.5"
    no_real = {k: v for k, v in proxied.items() if k != "x-real-ip"}
    assert ratelimit.client_ip(_req(no_real)) == "198.51.100.1"
    forged = {**proxied, "x-origin-secret": "guess"}
    assert ratelimit.client_ip(_req(forged)) == "76.76.21.9"   # falls back to the Cloudflare / peer logic
    assert ratelimit.client_ip(_req({"x-real-ip": "203.0.113.5"})) == "10.0.0.1"


def test_rate_limits_count_each_visitor_behind_the_proxy(client, gated, monkeypatch):
    monkeypatch.setenv("PATIENT_LIMIT_PER_IP", "1")
    body = {"name": "A", "age": 70, "consent": True}
    one = {**VIA_SITE, "x-real-ip": "203.0.113.5", "cf-connecting-ip": "76.76.21.9"}
    two = {**VIA_SITE, "x-real-ip": "203.0.113.6", "cf-connecting-ip": "76.76.21.9"}
    assert client.post("/patients", json=body, headers=one).status_code == 201
    assert client.post("/patients", json=body, headers=two).status_code == 201   # not the same bucket as Vercel's IP
    assert client.post("/patients", json=body, headers=one).status_code == 429


# ---- the cookie and cross-site writes ----------------------------------------------------------------

def test_the_session_cookie_is_host_prefixed():
    assert accounts.COOKIE == "__Host-session"


def test_signup_cookie_has_no_domain_and_root_path(store):
    from fastapi.testclient import TestClient

    from app import main
    main.app.dependency_overrides[main.get_store] = lambda: store
    try:
        r = TestClient(main.app, base_url="https://testserver").post(
            "/auth/signup", json={"email": "a@example.org", "password": "a long passphrase", "name": "A"})
        cookie = r.headers["set-cookie"]
        assert cookie.startswith("__Host-session=") and "Path=/" in cookie and "domain" not in cookie.lower()
    finally:
        main.app.dependency_overrides.clear()


def test_writes_from_another_sites_page_are_refused(client, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://oushodhsathi.vercel.app")
    body = {"name": "A", "age": 70, "consent": True}
    assert client.post("/patients", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/patients", json=body, headers={"Origin": "https://oushodhsathi.vercel.app"}).status_code == 201
    assert client.post("/patients", json=body).status_code == 201   # no Origin: not a browser (cron, n8n)
    assert client.get("/health", headers={"Origin": "https://evil.example"}).status_code == 200  # reads are fine


def test_preview_deploys_count_as_the_site(client, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://oushodhsathi.vercel.app")
    monkeypatch.setenv("CORS_ORIGIN_REGEX", r"^https://oushodhsathi-.*\.vercel\.app$")
    r = client.post("/patients", json={"name": "A", "age": 70, "consent": True},
                    headers={"Origin": "https://oushodhsathi-git-preview.vercel.app"})
    assert r.status_code == 201


def test_a_write_without_origin_is_refused_when_it_carries_the_session_cookie(client, monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://oushodhsathi.vercel.app")
    body = {"name": "A", "age": 70, "consent": True}
    with_cookie = {"Cookie": f"{accounts.COOKIE}=some-session"}
    assert client.post("/patients", json=body, headers=with_cookie).status_code == 403   # a browser that hid its Origin
    assert client.post("/patients", json=body,
                       headers={**with_cookie, "Origin": "https://oushodhsathi.vercel.app"}).status_code == 201
    assert client.post("/patients", json=body).status_code == 201                          # cron, n8n: no cookie, no Origin
