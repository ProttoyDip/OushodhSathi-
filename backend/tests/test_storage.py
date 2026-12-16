"""Families must never disappear (Prompt 20, Stage A): where data lives, and that it outlives a restart."""
import os

import pytest
from fastapi.testclient import TestClient

from app import main, ratelimit
from app.store import StorageError, Store, check_storage


# ---- the pilot refuses a disk that vanishes ----------------------------------------------------

def test_pilot_without_a_database_refuses_to_start(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("OUSHODH_DB", raising=False)
    with pytest.raises(StorageError, match="DATABASE_URL"):
        check_storage(demo=False)


def test_demo_without_a_database_runs_on_temporary_storage(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    assert check_storage(demo=True) == "temporary"


def test_a_database_url_means_postgres_and_a_local_file_needs_saying_so(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@example/db")
    assert check_storage(demo=False) == "postgres"
    monkeypatch.delenv("DATABASE_URL")
    monkeypatch.setenv("OUSHODH_DB", "local.db")  # a deliberate local SQLite file for pilot work on a laptop
    assert check_storage(demo=False) == "temporary"


def test_health_reports_the_storage_kind_never_the_url(client, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:hunter2@example/db")  # the test store stays SQLite
    r = client.get("/health").json()
    assert r["storage"] == "temporary"
    assert "hunter2" not in str(r) and "postgresql://" not in str(r)


# ---- a household outlives a restart ----------------------------------------------------------------

def _restart_keeps_household(open_store):
    """Create a household through the API, throw the process's store away, open a new one on the same
    database: the household and its private family link still open."""
    first = open_store()
    main.app.dependency_overrides[main.get_store] = lambda: first
    try:
        r = TestClient(main.app).post("/patients", json={"name": "Kept Household", "age": 71, "consent": True})
        assert r.status_code == 201
        pid, key = r.json()["id"], r.json()["family_key"]
        first.close()

        second = open_store()  # "restart": a fresh connection, nothing kept in memory
        main.app.dependency_overrides[main.get_store] = lambda: second
        c = TestClient(main.app)
        assert c.get(f"/patients/{pid}", headers={"X-Family-Key": key}).json()["name"] == "Kept Household"
        assert c.get(f"/patients/{pid}", headers={"X-Family-Key": "wrong"}).status_code == 404
        return second, pid
    finally:
        main.app.dependency_overrides.clear()


def test_household_and_family_link_survive_a_restart(tmp_path):
    second, _ = _restart_keeps_household(lambda: Store(tmp_path / "kept.db"))
    second.close()


@pytest.mark.skipif(not os.getenv("TEST_DATABASE_URL"), reason="set TEST_DATABASE_URL to a scratch Postgres")
def test_household_survives_a_restart_on_postgres():
    url = os.environ["TEST_DATABASE_URL"]
    second, pid = _restart_keeps_household(lambda: Store(url=url))
    second._exec("DELETE FROM activity WHERE patient_id = ?", (pid,))
    second._exec("DELETE FROM patients WHERE id = ?", (pid,))
    second.close()


# ---- rate limits outlive a restart ----------------------------------------------------------------

def test_rate_limits_survive_a_restart(tmp_path):
    a = Store(tmp_path / "limits.db")
    assert [a.rate_hit("scan:203.0.113.9", 3, 3600, at=1000) for _ in range(3)] == [True, True, True]
    a.close()
    b = Store(tmp_path / "limits.db")  # restarted: the count is still there
    assert b.rate_hit("scan:203.0.113.9", 3, 3600, at=1200) is False
    assert b.rate_hit("scan:198.51.100.7", 3, 3600, at=1200) is True  # another visitor is not affected
    assert b.rate_hit("scan:203.0.113.9", 3, 3600, at=3600 + 5) is True  # a new window opens


def test_old_windows_are_cleaned_up(store):
    store.rate_hit("k", 5, 60, at=0)
    store.rate_hit("k", 5, 60, at=3 * 86400)  # first hit of a window two days later sweeps the old ones
    assert [r["window_start"] for r in store._all("SELECT window_start FROM rate_counter")] == [3 * 86400]


def test_the_api_counts_in_the_database_when_connected(client, store, monkeypatch):
    monkeypatch.setenv("PATIENT_LIMIT_PER_IP", "2")
    ratelimit.use_store(store)
    for _ in range(2):
        assert client.post("/patients", json={"name": "A", "age": 70, "consent": True}).status_code == 201
    assert client.post("/patients", json={"name": "A", "age": 70, "consent": True}).status_code == 429
    assert store._all("SELECT count FROM rate_counter WHERE key LIKE 'patient:%'")[0]["count"] == 3


def test_a_broken_rate_table_falls_back_to_memory(client, store, monkeypatch):
    class Broken:
        def rate_hit(self, *a, **k):
            raise RuntimeError("database down")
    ratelimit.use_store(Broken())
    assert client.post("/patients", json={"name": "A", "age": 70, "consent": True}).status_code == 201
