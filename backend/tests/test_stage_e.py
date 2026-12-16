"""Stage E (Prompt 22 Step 4): reminders and calls through /jobs/tick.

Calls: one call per household per slot (no retry), at most two slots a day, CALLS_DAILY_CAP calls a day in all,
never 22:00-07:00 Dhaka. A Twilio adapter behind CALL_PROVIDER that refuses unsigned callbacks and answers in
TwiML. Prompts are fixed texts with no name or number; ElevenLabs audio is cached by sha256(script+voice+model)
and the recorded files are the fallback. Web Push: VAPID keys, opt-in per household, a reminder at each approved
slot once a day with no medicine, dose or strength in it, and "Mark taken" that needs a signed token.
"""
import base64
import hashlib
import hmac
import json
from pathlib import Path

import httpx
import pytest

from app import push
from app.voice_calls import script, service, tts
from app.voice_calls.simulator import SimulatorProvider
from tests.test_calls import CONSENT, approved_household, at
from tests.test_clinical import household


# ---- calls: hours and caps ----------------------------------------------------------------------

def test_quiet_hours_are_22_to_07_dhaka():
    assert not service.quiet(at(21, 59)) and service.quiet(at(22, 0)) and service.quiet(at(6, 59))
    assert not service.quiet(at(7, 0))
    assert service.valid_call_time("07:00") and service.valid_call_time("21:59")
    assert not service.valid_call_time("06:59") and not service.valid_call_time("22:00")


def test_one_call_per_household_per_slot_and_no_retry(client, store, monkeypatch):
    pid, _ = approved_household(client)
    client.put(f"/patients/{pid}/calls/settings", json=CONSENT)  # 19:30
    clock = {"now": at(19, 30)}
    monkeypatch.setattr("app.store.now", lambda: clock["now"].isoformat(timespec="seconds"))
    prov = SimulatorProvider()
    assert service.run_due(store, prov, "x", clock["now"])["placed"] == 1
    clock["now"] = at(19, 50)
    r = service.run_due(store, prov, "x", clock["now"])
    assert r["marked_no_answer"] == 1 and r["placed"] == 0 and r["retried"] == 0
    assert service.run_due(store, prov, "x", at(21, 0))["placed"] == 0
    assert [a["status"] for a in store.list_call_attempts(pid)] == ["no_answer"]
    assert service.MAX_ATTEMPTS_PER_DAY == 2  # two call slots a day at most (the test call counts)


def test_calls_daily_cap_counts_every_household(client, store, monkeypatch):
    monkeypatch.setenv("CALLS_DAILY_CAP", "1")
    for _ in range(2):
        pid, _ = approved_household(client)
        client.put(f"/patients/{pid}/calls/settings", json=CONSENT)
    r = service.run_due(store, SimulatorProvider(), "x", at(19, 30))
    assert r["placed"] == 1 and r["skipped"] == {"calls_daily_cap": 1}
    monkeypatch.delenv("CALLS_DAILY_CAP")
    assert service.calls_daily_cap() == 20


# ---- Twilio adapter -------------------------------------------------------------------------------

def _twilio_env(monkeypatch):
    monkeypatch.setenv("CALL_PROVIDER", "twilio")
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tw-secret")
    monkeypatch.setenv("TWILIO_FROM", "+15550001111")
    monkeypatch.setenv("PUBLIC_API_URL", "https://api.example.org")
    monkeypatch.setenv("PUBLIC_APP_URL", "https://site.example.org")


def _sign(url: str, params: dict, token: str = "tw-secret") -> str:
    data = url + "".join(k + params[k] for k in sorted(params))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def test_twilio_is_chosen_by_call_provider_and_checks_signatures(monkeypatch):
    _twilio_env(monkeypatch)
    from app.voice_calls import provider
    p = provider()
    assert p.name == "twilio" and p.needs_phone
    url, params = "https://api.example.org/calls/webhook/twilio?seq=1", {"CallSid": "CA1", "Digits": "1"}
    assert p.verify_signature(url, params, {"x-twilio-signature": _sign(url, params)})
    assert not p.verify_signature(url, params, {"x-twilio-signature": _sign(url, params, "wrong")})
    assert not p.verify_signature(url, params, {})
    ev = p.parse_webhook({"CallSid": "CA1", "Digits": "2", "CallStatus": "in-progress"})
    assert (ev.provider_call_id, ev.digits, ev.status) == ("CA1", "2", "in-progress")


def test_twilio_places_a_call_with_the_callback(monkeypatch):
    _twilio_env(monkeypatch)
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["body"] = str(req.url), req.content.decode()
        return httpx.Response(201, json={"sid": "CA42"})

    from app.voice_calls.twilio import TwilioProvider
    p = TwilioProvider(client=httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.place_call(7, "+8801712345678", "https://api.example.org/calls/webhook/twilio") == "CA42"
    assert seen["url"] == "https://api.twilio.com/2010-04-01/Accounts/ACtest/Calls.json"
    assert "To=%2B8801712345678" in seen["body"] and "Url=https%3A%2F%2Fapi.example.org" in seen["body"]


def test_twilio_webhook_answers_in_twiml_with_the_recorded_prompts(client, store, monkeypatch):
    _twilio_env(monkeypatch)
    pid, _ = approved_household(client)
    aid = store.add_call_attempt(pid, "2026-11-15", "2026-11-15T19:30+06:00", 1, "twilio",
                                 script.steps_for(["morning", "night"]))
    store.update_call_attempt(aid, provider_call_id="CA9")
    url = "http://testserver/calls/webhook/twilio"
    params = {"CallSid": "CA9", "CallStatus": "in-progress"}
    bad = client.post("/calls/webhook/twilio", data=params, headers={"X-Twilio-Signature": "nope"})
    assert bad.status_code == 403 and store.get_call_attempt(aid)["status"] == "ringing"
    r = client.post("/calls/webhook/twilio", data=params, headers={"X-Twilio-Signature": _sign(url, params)})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("application/xml")
    xml = r.text
    assert "<Gather" in xml and 'numDigits="1"' in xml and "seq=1" in xml
    assert "https://site.example.org/audio/call/greeting.mp3" in xml and "slot_morning.mp3" in xml
    assert "Seclo" not in xml


# ---- ElevenLabs audio: fixed scripts, cached by hash, recordings as fallback ----------------------

def test_the_cache_key_is_script_voice_model():
    k = tts.cache_key("আসসালামু আলাইকুম", "voice-a", "model-b")
    assert k == hashlib.sha256("আসসালামু আলাইকুম\nvoice-a\nmodel-b".encode()).hexdigest()
    assert k != tts.cache_key("আসসালামু আলাইকুম", "voice-c", "model-b")


def test_without_elevenlabs_the_recorded_file_is_used(monkeypatch):
    monkeypatch.setenv("PUBLIC_APP_URL", "https://site.example.org")
    assert not tts.configured()
    assert tts.audio_url("greeting") == "https://site.example.org/audio/call/greeting.mp3"
    assert tts.ensure_all() == {"configured": False}


def test_elevenlabs_audio_is_made_once_and_then_served_from_the_cache(monkeypatch):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "el-key")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "voice-a")
    monkeypatch.setenv("SUPABASE_URL", "https://sb.example.org")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "sb-key")
    monkeypatch.setenv("PUBLIC_API_URL", "https://api.example.org")
    stored: dict[str, bytes] = {}
    calls = {"tts": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if u.startswith("https://api.elevenlabs.io/"):
            calls["tts"] += 1
            assert json.loads(req.content)["model_id"] == tts.model()
            return httpx.Response(200, content=b"ID3fake")
        name = u.rsplit("/", 1)[1]
        if req.method == "POST":
            stored[name] = req.content
            return httpx.Response(200, json={})
        return httpx.Response(200, content=stored[name]) if name in stored else httpx.Response(404)

    tts.forget()
    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert tts.ensure_all(client)["made"] == len(script.PROMPTS) and calls["tts"] == len(script.PROMPTS)
    tts.forget()
    assert tts.ensure_all(client)["made"] == 0 and calls["tts"] == len(script.PROMPTS)  # cached in storage
    k = tts.cache_key(script.PROMPTS["greeting"]["bn"], "voice-a", tts.model())
    assert tts.audio_url("greeting") == f"https://api.example.org/voice/{k}.mp3"
    assert tts.load(k, client) == b"ID3fake"


def test_voice_route_serves_only_the_fixed_prompts(client):
    assert client.get(f"/voice/{'0' * 64}.mp3").status_code == 404
    assert client.get("/voice/not-a-hash.mp3").status_code == 404


# ---- Web Push ------------------------------------------------------------------------------------

@pytest.fixture
def vapid(monkeypatch):
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid02, b64urlencode
    v = Vapid02()
    v.generate_keys()
    priv = b64urlencode(v.private_key.private_numbers().private_value.to_bytes(32, "big"))
    pub = b64urlencode(v.public_key.public_bytes(serialization.Encoding.X962,
                                                 serialization.PublicFormat.UncompressedPoint))
    monkeypatch.setenv("VAPID_PUBLIC_KEY", pub)
    monkeypatch.setenv("VAPID_PRIVATE_KEY", priv)
    monkeypatch.setenv("VAPID_SUBJECT", "mailto:team@example.org")
    return pub


SUB = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "BPk", "auth": "au"}}


def test_push_is_off_without_vapid_keys(client):
    assert client.get("/push/key").status_code == 404
    pid = household(client)
    assert client.post(f"/patients/{pid}/push", json=SUB).status_code == 503


def test_subscribing_needs_an_https_push_service_and_is_one_row_per_device(client, store, vapid):
    assert client.get("/push/key").json() == {"key": vapid}
    pid = household(client)
    assert client.post(f"/patients/{pid}/push", json={**SUB, "endpoint": "http://evil.example/x"}).status_code == 422
    assert client.post(f"/patients/{pid}/push", json=SUB).status_code == 201
    assert client.post(f"/patients/{pid}/push", json=SUB).status_code == 201
    assert len(store.push_subscriptions(pid)) == 1
    assert client.request("DELETE", f"/patients/{pid}/push", json={"endpoint": SUB["endpoint"]}).status_code == 204
    assert store.push_subscriptions(pid) == []


def test_reminders_go_once_per_slot_with_no_medicine_in_them(client, store, vapid):
    pid, _ = approved_household(client, slots=("morning", "night"))
    client.post(f"/patients/{pid}/push", json=SUB)
    sent = []

    def sender(sub, payload):
        sent.append(payload)
        return True

    assert push.run_due(store, at(7, 30), sender)["sent"] == 0             # before 08:00
    assert push.run_due(store, at(8, 5), sender)["sent"] == 1
    assert push.run_due(store, at(8, 20), sender)["sent"] == 0             # once per slot a day
    assert push.run_due(store, at(13, 5), sender)["sent"] == 0             # noon is not an approved slot
    assert push.run_due(store, at(22, 30), sender)["sent"] == 0            # quiet hours
    assert push.run_due(store, at(8, 5, "2026-11-16"), sender)["sent"] == 1
    for payload in sent:
        text = json.dumps(payload, ensure_ascii=False)
        assert "Seclo" not in text and "mg" not in text and "dose" not in text.lower()
        assert payload["slot"] == "morning" and payload["pid"] == pid and payload["token"]


def test_a_gone_subscription_is_removed(client, store, vapid):
    pid, _ = approved_household(client, slots=("morning",))
    client.post(f"/patients/{pid}/push", json=SUB)
    assert push.run_due(store, at(8, 5), lambda sub, payload: False)["removed"] == 1
    assert store.push_subscriptions(pid) == []


def test_mark_taken_needs_the_signed_token_and_records_a_push_tick(client, store, vapid):
    pid, item_id = approved_household(client, slots=("morning", "night"))
    tok = push.token(pid, "morning", "2026-11-15")
    body = {"pid": pid, "slot": "morning", "day": "2026-11-15"}
    assert client.post("/push/taken", json={**body, "token": "x" * 43}).status_code == 403
    assert client.post("/push/taken", json={**body, "slot": "night", "token": tok}).status_code == 403
    r = client.post("/push/taken", json={**body, "token": tok})
    assert r.status_code == 200 and r.json() == {"recorded": 1}
    doses = store.list_doses(pid, "2026-11-01")
    assert [(d["item_id"], d["slot"], d["status"], d["source"]) for d in doses] == [(item_id, "morning", "taken", "push")]


def test_the_tick_runs_reminders_and_call_audio():
    from app import main
    names = [n for n, _ in main._due_tasks(None)]  # type: ignore[arg-type]
    assert "push" in names and "call_audio" in names and names.index("calls") < names.index("push")


def test_vapid_key_script_and_env_example_names_only():
    root = Path(__file__).resolve().parents[1]
    assert (root / "scripts" / "make_vapid_keys.py").exists()
    ex = (root / ".env.example").read_text(encoding="utf-8")
    for name in ("VAPID_PUBLIC_KEY=", "VAPID_PRIVATE_KEY=", "VAPID_SUBJECT=", "CALLS_DAILY_CAP=", "TWILIO_ACCOUNT_SID=",
                 "TWILIO_AUTH_TOKEN=", "TWILIO_FROM=", "ELEVENLABS_API_KEY=", "ELEVENLABS_VOICE_ID=", "PUBLIC_APP_URL="):
        line = next(x for x in ex.splitlines() if x.startswith(name))
        assert line.split("=", 1)[1].split("#")[0].strip() in ("", "20"), line  # names only, no secrets


def test_push_endpoints_must_belong_to_a_browser_push_service(client, vapid):
    """The server POSTs to the endpoint on every tick: any other https host would be server-side request forgery."""
    pid = household(client)
    for bad in ("https://169.254.169.254/latest", "https://internal.render.local/x", "https://evil.example/push",
                "https://fcm.googleapis.com.evil.example/x", "https://user@fcm.googleapis.com@evil.example/x"):
        assert client.post(f"/patients/{pid}/push", json={**SUB, "endpoint": bad}).status_code == 422, bad
    for good in ("https://fcm.googleapis.com/fcm/send/abc", "https://updates.push.services.mozilla.com/wpush/v2/x",
                 "https://web.push.apple.com/QH", "https://wns2-par02p.notify.windows.com/w/?token=x"):
        assert client.post(f"/patients/{pid}/push", json={**SUB, "endpoint": good}).status_code == 201, good



# ---- the push allow-list, host by host (item 5, Dec 2026) -------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://fcm.googleapis.com/fcm/send/abc",                       # Chrome, Edge (Android), Opera
    "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",       # Firefox
    "https://web.push.apple.com/QHxyz",                               # Safari
    "https://wns2-par02p.notify.windows.com/w/?token=x",              # Edge on Windows (*.notify.windows.com)
])
def test_each_browser_push_service_is_allowed(url):
    assert push.allowed_endpoint(url), url


@pytest.mark.parametrize("url", [
    "https://169.254.169.254/latest/meta-data", "https://127.0.0.1/x", "https://localhost/x", "https://10.0.0.5/x",
    "https://[::1]/x", "https://internal.render.local/x", "https://oushodhsathi-api.onrender.com/admin",
    "http://fcm.googleapis.com/fcm/send/abc",                       # not https
    "https://fcm.googleapis.com:8443/fcm/send/abc",                 # not 443
    "https://user@fcm.googleapis.com/x",                            # userinfo
    "https://fcm.googleapis.com.evil.example/x",                    # look-alike
    "https://evil.fcm.googleapis.com/x",                            # not the exact host
    "https://push.services.mozilla.com/x", "https://evil.push.services.mozilla.com/x",
    "https://push.apple.com/x", "https://api.push.apple.com/x",     # APNs, not Web Push
    "https://notify.windows.com/x", "https://evilnotify.windows.com/x",
])
def test_internal_and_other_addresses_are_refused(url):
    assert not push.allowed_endpoint(url), url
