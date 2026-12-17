"""scripts/congress_check.py, the Congress Day pre-flight: one PASS/FAIL line per check, exit 1 on any FAIL,
and the tick checked without its secret. Mocked HTTP, never the live sites."""
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "congress_check.py"
_spec = importlib.util.spec_from_file_location("congress_check", _PATH)
cc = importlib.util.module_from_spec(_spec)
sys.modules["congress_check"] = cc  # @dataclass looks its module up here
_spec.loader.exec_module(cc)


def _handler(overrides=None, seen=None):
    o = overrides or {}

    def handle(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        host, path = request.url.host, request.url.path
        key = (host, path)
        if key in o:
            v = o[key]
            v = v(request) if callable(v) else v
            return v if isinstance(v, httpx.Response) else httpx.Response(v[0], json=v[1])
        if path == "/health":
            return httpx.Response(200, json={"status": "ok", "demo_mode": host == "oushodhsathi-demo-api.onrender.com"})
        if path == "/api/ping":
            return httpx.Response(200, json={"ok": True, "t": "x"})
        if path == "/jobs/tick":
            return httpx.Response(404, json={"detail": "Not Found"})
        if path == "/api/patients/1":
            return httpx.Response(200, json={"id": 1, "is_demo": True, "name": "Rahima Begum"})
        if path == "/api/patients/1/activity":
            return httpx.Response(200, json=[{"kind": "missed_night"}, {"kind": "scanned"}])
        return httpx.Response(404)
    return handle


def _run(overrides=None, seen=None):
    client = httpx.Client(transport=httpx.MockTransport(_handler(overrides, seen)))
    return cc.run(client, wait_s=0.5, pause_s=0)


def test_all_pass_and_exit_zero(capsys):
    results = _run()
    assert [r.ok for r in results] == [True] * len(results) and len(results) == 7
    assert cc.report(results) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 8 and all(ln.startswith("PASS ") for ln in lines[:7]) and " ms " in lines[0]


@pytest.mark.parametrize("overrides", [
    {("oushodhsathi-api.onrender.com", "/health"): (200, {"demo_mode": True})},          # pilot in demo mode
    {("oushodhsathi-demo-api.onrender.com", "/health"): (200, {"demo_mode": False})},
    {("oushodhsathi.vercel.app", "/api/ping"): (200, {"ok": False})},
    {("oushodhsathi-demo.vercel.app", "/api/ping"): (502, {})},
    {("oushodhsathi-api.onrender.com", "/jobs/tick"): (200, {"ran": []})},              # tick open to anyone
    {("oushodhsathi-api.onrender.com", "/jobs/tick"): (503, {})},                       # TICK_SECRET unset
    {("oushodhsathi-demo.vercel.app", "/api/patients/1"): (200, {"id": 1, "is_demo": False})},
    {("oushodhsathi-demo.vercel.app", "/api/patients/1/activity"): (200, [{"kind": "scanned"}])},
])
def test_any_failure_exits_one(overrides, capsys):
    results = _run(overrides)
    assert sum(not r.ok for r in results) == 1
    assert cc.report(results) == 1
    assert "FAIL " in capsys.readouterr().out


@pytest.mark.parametrize("status", [401, 403, 404])
def test_tick_refusal_codes_pass(status):
    r = _run({("oushodhsathi-api.onrender.com", "/jobs/tick"): (status, {})})
    assert all(x.ok for x in r)


def test_cold_start_is_retried():
    calls = []

    def health(request):
        calls.append(1)
        return (502, {}) if len(calls) < 3 else (200, {"demo_mode": False})
    results = _run({("oushodhsathi-api.onrender.com", "/health"): health})
    assert all(r.ok for r in results) and len(calls) == 3


def test_never_sends_the_tick_secret_and_never_reads_pilot_households(monkeypatch):
    monkeypatch.setenv("TICK_SECRET", "must-not-leave")
    seen = []
    _run(seen=seen)
    assert all("x-tick-secret" not in r.headers and b"must-not-leave" not in r.content for r in seen)
    assert not any(r.url.host == "oushodhsathi.vercel.app" and r.url.path.startswith("/api/patients") for r in seen)
    assert not any(r.url.host == "oushodhsathi-api.onrender.com" and r.url.path.startswith("/patients") for r in seen)
