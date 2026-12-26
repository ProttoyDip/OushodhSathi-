import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Tests run on the curated 30-brand seed so results do not depend on whether data/brands_full.csv is present;
# tests/test_brands_full.py covers the full list on its own.
os.environ.setdefault("OUSHODH_BRANDS", "seed")

# Tests never call real providers: blank every key before the app reads the environment
_BLANK = [*("BANGLISH", "ML_TRIAGE", "QR_VERIFY", "SAVINGS"),  # the switches follow DEMO_MODE in tests
          "NVIDIA_API_KEY", "OPENAI_API_KEY", "OPENROUTER_API_KEY", "NARAROUTER_BASE_URL", "EXPLAB_BASE_URL", "AGENTROUTER_BASE_URL",
          "TAVILY_API_KEY", "PERPLEXITY_API_KEY", "N8N_ALERT_WEBHOOK", "RESEND_API_KEY", "PRIVATE_VISION",
          "VISION_PROVIDERS",
          # main.py loads backend/.env: never let a real mailbox send during tests
          "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "NOTIFY_FROM", "EMAIL_DAILY_CAP",
          "GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN", "GMAIL_SENDER", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY"]


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch):
    for k in _BLANK:
        monkeypatch.setenv(k, "")
    monkeypatch.setenv("OLLAMA_DISABLED", "1")
    # no live free-model discovery in tests: the chain is exactly what each test configures
    from app import llm_router
    monkeypatch.setattr(llm_router, "_auto_models", {"vision": [], "text": []})
    monkeypatch.setattr(llm_router, "_preferred", {})
    llm_router.fallback.BREAKER.reset()  # the breaker is per process: no test inherits another's failures
    monkeypatch.delenv("RENDER", raising=False)
    for k in ("SATHI_CHAIN", "EXPLAIN_CHAIN", "VISION_CHAIN", "TEXT_CHAIN", "NVIDIA_PRIVACY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REVIEWER_TOKEN", "test-token")
    monkeypatch.setenv("ADMIN_SETUP_TOKEN", "test-admin")
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("SYNTHETIC_DATA_ONLY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app import ratelimit
    ratelimit.windows.reset()
    monkeypatch.setattr(ratelimit, "_store", None)  # tests count in memory unless a test connects a store
    from app import embeddings
    embeddings._cache.clear()
    monkeypatch.setenv("EMBEDDINGS_DISABLED", "")


DOCTOR_SESSION = "test-doctor-session"
PHARMACIST_SESSION = "test-pharmacist-session"


def _real_reviewer(s, role: str, session: str) -> None:
    """A checked, active reviewer account (is_demo=0) with a known session: tests review real households with it.
    The demo logins open demo households only (tests/test_demo_scope.py)."""
    from app.store import now, token_hash
    name = "Test pharmacist" if role == "pharmacist" else "Test doctor"
    uid = s._insert("INSERT INTO users (email, password_hash, name, locale, role, created_at) VALUES (?, '!', ?, 'bn', ?, ?)",
                    (f"test-{role}@example.org", name, f"reviewer_{role}", now()))
    s._insert("INSERT INTO reviewers (name, role, email, token_hash, status, is_demo, user_id, checked_on, created_at) "
              "VALUES (?, ?, ?, ?, 'active', 0, ?, '2026-12-01', ?)",
              (name, role, f"test-{role}@example.org", token_hash(session + "-unused"), uid, now()))
    s._insert("INSERT INTO sessions (user_id, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?)",
              (uid, token_hash(session), now(), "2999-01-01T00:00:00+00:00"))


@pytest.fixture
def store(tmp_path):
    from app.store import Store
    s = Store(tmp_path / "test.db")
    _real_reviewer(s, "doctor", DOCTOR_SESSION)
    _real_reviewer(s, "pharmacist", PHARMACIST_SESSION)
    return s


@pytest.fixture
def client(store):
    from fastapi.testclient import TestClient

    from app import main
    main.app.dependency_overrides[main.get_store] = lambda: store
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _reset_embedding_pause():
    """The outage pause is module state; never let one test's failure pause embeddings for the next."""
    from app import embeddings
    embeddings._down_until = 0.0
    yield
    embeddings._down_until = 0.0


# ---- reviewer logins by role (Prompt 20, Stage C: no cross-reviewing) -----------------------------------------
ORIGIN = "http://localhost:3000"
PHARMACIST = {"Cookie": f"__Host-session={PHARMACIST_SESSION}", "Origin": ORIGIN}
DOCTOR = {"Cookie": f"__Host-session={DOCTOR_SESSION}", "Origin": ORIGIN}
DEMO_TOKEN = {"X-Reviewer-Token": "test-token"}  # the shared demo pharmacist: demo households only


def owner_of(client, flag_id: int) -> dict:
    """The reviewer login of the role this finding is routed to: only that role may decide, undo, open or explain it."""
    for headers in (PHARMACIST, DOCTOR):
        r = client.get(f"/flags/{flag_id}/why", headers=headers)
        if r.status_code != 403:
            return headers
    raise AssertionError(f"no reviewer role may act on flag {flag_id}")


# ---- admin and reviewer accounts (Prompt 22, Step 2) ----------------------------------------------------------
def session_headers(response) -> dict:
    """The session cookie a response set, as headers (the test client is plain http, so it would not send a
    Secure cookie by itself). Origin comes along: a cookie write without it is refused."""
    import re
    m = re.search(r"__Host-session=([^;]+)", response.headers.get("set-cookie", ""))
    assert m, (response.status_code, response.text)
    return {"Cookie": f"__Host-session={m.group(1)}", "Origin": ORIGIN}


def admin_login(client) -> dict:
    r = client.post("/admin/setup", headers={"X-Admin-Token": "test-admin"},
                    json={"email": "admin@example.org", "password": "a long admin password", "name": "Prottoy"})
    assert r.status_code == 201, r.text
    return session_headers(r)


def active_reviewer(client, admin: dict, body: dict, password: str = "reviewer password 1") -> dict:
    """Invite, set the password, tick the check, sign in: the headers of an active reviewer."""
    inv = client.post("/admin/reviewers", headers=admin, json=body)
    assert inv.status_code == 201, inv.text
    assert client.post("/reviewer-invites/accept", json={"token": inv.json()["token"], "password": password}).status_code == 200
    v = client.post(f"/admin/reviewers/{inv.json()['id']}/verify", headers=admin,
                    json={"checked": True, "checked_on": "2026-12-10"})
    assert v.status_code == 200, v.text
    return session_headers(client.post("/auth/login", json={"email": body["email"], "password": password},
                                       headers={"Origin": ORIGIN}))
