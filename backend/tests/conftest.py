import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Tests run on the curated 30-brand seed so results do not depend on whether data/brands_full.csv is present;
# tests/test_brands_full.py covers the full list on its own.
os.environ.setdefault("OUSHODH_BRANDS", "seed")

# Tests never call real providers: blank every key before the app reads the environment
_BLANK = ["NVIDIA_API_KEY", "OPENROUTER_API_KEY", "NARAROUTER_BASE_URL", "EXPLAB_BASE_URL", "AGENTROUTER_BASE_URL",
          "TAVILY_API_KEY", "PERPLEXITY_API_KEY", "N8N_ALERT_WEBHOOK", "RESEND_API_KEY", "PRIVATE_VISION",
          "VISION_PROVIDERS"]


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch):
    for k in _BLANK:
        monkeypatch.setenv(k, "")
    monkeypatch.setenv("OLLAMA_DISABLED", "1")
    # no live free-model discovery in tests: the chain is exactly what each test configures
    from app import llm_router
    monkeypatch.setattr(llm_router, "_auto_models", {"vision": [], "text": []})
    monkeypatch.setattr(llm_router, "_preferred", {})
    monkeypatch.setenv("REVIEWER_TOKEN", "test-token")
    monkeypatch.setenv("ADMIN_TOKEN", "test-admin")
    monkeypatch.setenv("DEMO_MODE", "true")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app import ratelimit
    ratelimit.windows.reset()
    monkeypatch.setattr(ratelimit, "_store", None)  # tests count in memory unless a test connects a store
    from app import embeddings
    embeddings._cache.clear()
    monkeypatch.setenv("EMBEDDINGS_DISABLED", "")


@pytest.fixture
def store(tmp_path):
    from app.store import Store
    return Store(tmp_path / "test.db")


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
PHARMACIST = {"X-Reviewer-Token": "test-token"}
DOCTOR = {"X-Reviewer-Token": "test-token+doctor"}


def owner_of(client, flag_id: int) -> dict:
    """The demo login of the role this finding is routed to: only that role may decide, undo, open or explain it."""
    for headers in (PHARMACIST, DOCTOR):
        r = client.get(f"/flags/{flag_id}/why", headers=headers)
        if r.status_code != 403:
            return headers
    raise AssertionError(f"no reviewer role may act on flag {flag_id}")
