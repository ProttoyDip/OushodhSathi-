"""Congress Day fix 3: Sathi has a global daily ceiling (SATHI_LIMIT_GLOBAL, default 500). Over it the family still
gets the app guide's fixed answer, with a polite Bangla note, and no model is called."""
from app import llm_router, ratelimit

Q = {"question": "How do I print the passport?", "lang": "bn"}


def _ask(client, i: int):
    return client.post("/assistant/ask", json=Q, headers={"X-Forwarded-For": f"198.51.100.{i}"})


def test_over_the_daily_ceiling_gives_the_fixed_guide_answer(client, monkeypatch):
    monkeypatch.setenv("SATHI_LIMIT_GLOBAL", "2")
    calls = []
    monkeypatch.setattr(llm_router.Router, "chat", lambda self, *a, **k: calls.append(1) or (_ for _ in ()).throw(
        llm_router.NoProviderAvailable("no model in tests")))
    first = [_ask(client, i) for i in range(2)]
    assert all(r.status_code == 200 for r in first)
    assert all("আজ অনেক প্রশ্ন" not in r.json()["text"] for r in first)
    calls.clear()
    over = _ask(client, 9)
    assert over.status_code == 200
    body = over.json()
    assert body["kind"] == "answer" and body["guide_ids"], body
    assert "আজ অনেক প্রশ্ন" in body["text"]
    assert calls == []  # no model past the ceiling


def test_over_the_ceiling_emergency_still_gets_the_emergency_message(client, monkeypatch):
    monkeypatch.setenv("SATHI_LIMIT_GLOBAL", "0")
    r = client.post("/assistant/ask", json={"question": "শ্বাস নিতে পারছে না, অজ্ঞান", "lang": "bn"})
    assert r.status_code == 200 and r.json()["kind"] == "emergency"


def test_over_the_ceiling_transcribe_falls_back_to_the_browser(client, monkeypatch):
    from app import asr
    monkeypatch.setenv("SATHI_LIMIT_GLOBAL", "0")
    monkeypatch.setattr(asr, "configured", lambda: True)
    called = []
    monkeypatch.setattr(asr, "parse_audio", lambda *a: called.append(1))
    r = client.post("/sathi/transcribe", files={"audio": ("a.webm", b"x" * 2000, "audio/webm")}, data={"lang": "bn"})
    assert r.status_code == 503 and called == []


def test_default_ceiling_is_500(monkeypatch):
    monkeypatch.delenv("SATHI_LIMIT_GLOBAL", raising=False)
    assert ratelimit._limit("SATHI_LIMIT_GLOBAL", 500) == 500
