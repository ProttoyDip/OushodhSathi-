"""Keep the free API awake and run due work on a schedule (Prompt 21): /ping, /ping/db and /jobs/tick."""
import pytest
from fastapi.testclient import TestClient

from app import jobs, main

SECRET = {"X-Tick-Secret": "tick-secret-for-tests"}


@pytest.fixture
def tick_env(monkeypatch):
    monkeypatch.setenv("TICK_SECRET", SECRET["X-Tick-Secret"])


# ---- /ping: instant, no database ------------------------------------------------------------------

def test_ping_needs_no_database():
    def broken_store():
        raise RuntimeError("database is down")
    main.app.dependency_overrides[main.get_store] = broken_store
    try:
        c = TestClient(main.app)
        r = c.get("/ping")
        assert r.status_code == 200 and r.json()["ok"] is True and r.json()["t"]
        assert r.headers["cache-control"] == "private, no-store"  # like every answer (app/edge.py)
        assert c.head("/ping").status_code == 200
    finally:
        main.app.dependency_overrides.clear()


def test_ping_is_never_rate_limited(client, monkeypatch):
    monkeypatch.setenv("WRITE_LIMIT_PER_IP", "1")
    assert all(client.get("/ping").status_code == 200 for _ in range(30))


def test_ping_db_touches_the_database(client):
    assert client.get("/ping/db").json() == {"ok": True, "db": "sqlite"}


# ---- /jobs/tick: secret, once at a time, within its budget -------------------------------------------

def test_tick_without_a_configured_secret_is_unavailable(client, monkeypatch):
    monkeypatch.delenv("TICK_SECRET", raising=False)
    assert client.post("/jobs/tick", headers=SECRET).status_code == 503


def test_tick_refuses_a_wrong_or_missing_secret(client, tick_env):
    assert client.post("/jobs/tick").status_code == 404
    assert client.post("/jobs/tick", headers={"X-Tick-Secret": "guess"}).status_code == 404


def test_tick_runs_the_due_work_and_reports_counts_only(client, tick_env, monkeypatch):
    monkeypatch.setattr(main, "_due_tasks", lambda store: [("calls", lambda: {"placed": 2}), ("whatsapp", lambda: {"sent": 1})])
    r = client.post("/jobs/tick", headers=SECRET)
    assert r.status_code == 200
    body = r.json()
    assert body["ran"] == [{"job": "calls", "placed": 2}, {"job": "whatsapp", "sent": 1}]
    assert body["skipped"] == [] and isinstance(body["took_ms"], int)


def test_two_ticks_close_together_run_the_work_once(client, tick_env, monkeypatch):
    runs = []
    monkeypatch.setattr(main, "_due_tasks", lambda store: [("calls", lambda: runs.append(1) or {"placed": 0})])
    first = client.post("/jobs/tick", headers=SECRET).json()
    second = client.post("/jobs/tick", headers=SECRET).json()
    assert len(runs) == 1
    assert first["ran"] and second["ran"] == [] and second["skipped"] == ["busy"]


def test_an_overlapping_tick_skips_while_the_lease_is_held(store):
    assert jobs.acquire(store, "tick", at=1000.0) is True
    assert jobs.acquire(store, "tick", at=1030.0) is False   # the first run still holds its 2-minute lease
    jobs.release(store, "tick")
    assert jobs.acquire(store, "tick", at=1040.0) is False   # released, but at most one run a minute
    assert jobs.acquire(store, "tick", at=1061.0) is True


def test_a_crashed_tick_frees_the_lock_after_the_lease(store):
    assert jobs.acquire(store, "tick", at=1000.0) is True     # never released: the process died
    assert jobs.acquire(store, "tick", at=1000.0 + 121) is True


def test_tick_stops_at_its_time_budget():
    clock = iter([0.0, 5.0, 15.0, 21.0, 22.0])  # start, then one reading before each task and one at the end
    done = []
    out = jobs.run([("a", lambda: done.append("a") or {}), ("b", lambda: done.append("b") or {}),
                    ("c", lambda: done.append("c") or {})], budget_s=20, clock=lambda: next(clock))
    assert done == ["a", "b"] and out["skipped"] == ["c"]


def test_a_failing_task_does_not_stop_the_others():
    def boom():
        raise RuntimeError("provider down")
    out = jobs.run([("calls", boom), ("whatsapp", lambda: {"sent": 3})], budget_s=20)
    assert out["ran"] == [{"job": "calls", "error": "RuntimeError"}, {"job": "whatsapp", "sent": 3}]



# ---- the tick replaced the old GitHub Actions crons (item 6, Dec 2026) -----------------------------------

def test_the_tick_covers_weekly_emails_and_check_in_calls(store, monkeypatch):
    ran = []
    monkeypatch.setattr(main, "weekly_if_due", lambda s: ran.append("weekly") or {})
    monkeypatch.setattr(main.calls, "run_due", lambda *a: ran.append("calls") or {})
    names = []
    for name, job in main._due_tasks(store):
        names.append(name)
        if name in ("weekly_email", "calls"):
            job()
    assert {"calls", "weekly_email", "whatsapp", "missed", "push", "email_queue"} <= set(names)
    assert sorted(ran) == ["calls", "weekly"]


def test_the_old_cron_workflows_are_gone():
    from pathlib import Path
    wf = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    assert not (wf / "weekly-email.yml").exists() and not (wf / "check-in-calls.yml").exists()
