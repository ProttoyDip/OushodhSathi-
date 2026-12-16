"""Stage F (Prompt 22 Step 5): missed doses.

A slot is missed when an approved medicine has no tick (dose_event) by the slot time plus a grace period
(120 minutes; the pharmacist can change it per household). Each household and slot is announced once a day.
Channels: the in-app feed and push always; WhatsApp to the consented number, Telegram and an email digest
only when the family turns them on. WhatsApp sends stop at 300 a month in all. Every text is Bangla first and
never says to take it now, that it is late, or to double up. Families see missed or taken, never percentages.
"""
import json
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from app import missed, push
from app.voice_calls import phone
from tests.conftest import DOCTOR
from tests.test_calls import approved_household, at
from tests.test_clinical import TOKEN

MESSAGES = Path(__file__).resolve().parents[2] / "frontend" / "messages"
APPROVED = "2026-11-14T00:00:00+00:00"  # before every slot the tests check
PHONE_KEY = Fernet.generate_key().decode()  # one key, so every household's number stays readable


def setup(client, store, slots=("morning", "night")):
    pid, item_id = approved_household(client, slots)
    store.update_item(item_id, schedule_approved_at=APPROVED)
    return pid, item_id


def feed(store, pid):
    return [a["kind"] for a in store.list_activity(pid) if a["kind"].startswith("missed_")]


# ---- detection ----------------------------------------------------------------------------------

def test_a_slot_is_missed_only_after_the_grace_period_and_only_once(client, store):
    pid, _ = setup(client, store)
    assert missed.DEFAULT_GRACE_MIN == 120
    assert missed.run_due(store, at(9, 59))["missed"] == 0
    assert missed.run_due(store, at(10, 0))["missed"] == 1
    assert missed.run_due(store, at(10, 30))["missed"] == 0
    assert feed(store, pid) == ["missed_morning"]


def test_a_tick_before_the_grace_ends_means_nothing_is_missed(client, store):
    pid, item_id = setup(client, store)
    store.record_dose(pid, item_id, "2026-11-15", "morning", "taken")
    assert missed.run_due(store, at(10, 0))["missed"] == 0
    assert feed(store, pid) == []


def test_slots_before_the_plan_was_approved_are_never_missed(client, store):
    pid, item_id = setup(client, store)
    store.update_item(item_id, schedule_approved_at="2026-11-15T03:00:00+00:00")  # 09:00 Dhaka
    assert missed.run_due(store, at(10, 30))["missed"] == 0


def test_the_morning_of_the_next_day_is_counted_by_dhaka_time(client, store):
    setup(client, store)
    assert missed.run_due(store, at(0, 30, day="2026-11-16"))["missed"] == 0  # still the 15th in UTC


def test_demo_households_are_skipped(client, store):
    pid, _ = setup(client, store)
    store._exec("UPDATE patients SET is_demo = 1 WHERE id = ?", (pid,))
    assert missed.run_due(store, at(10, 0))["missed"] == 0


def test_the_pharmacist_sets_the_grace_and_it_is_audited(client, store):
    pid, _ = setup(client, store)
    url = f"/patients/{pid}/missed-grace"
    assert client.post(url, json={"minutes": 60}).status_code in (401, 403)  # the family cannot
    assert client.post(url, json={"minutes": 60}, headers=DOCTOR).status_code == 403
    assert client.post(url, json={"minutes": 10}, headers=TOKEN).status_code == 422
    assert client.post(url, json={"minutes": 600}, headers=TOKEN).status_code == 422
    r = client.post(url, json={"minutes": 60}, headers=TOKEN)
    assert r.status_code == 200 and r.json()["grace_min"] == 60
    assert any(a["action"] == "missed_grace" for a in store._all("SELECT action FROM audit_log"))
    assert missed.run_due(store, at(9, 0))["missed"] == 1


def test_missed_doses_run_on_the_tick():
    src = Path(__file__).resolve().parents[1].joinpath("app", "main.py").read_text(encoding="utf-8")
    assert '("missed", ' in src


# ---- wording ------------------------------------------------------------------------------------

BANNED = ("এখনই", "দেরি", "দ্বিগুণ", "ডাবল", "দুটো একসাথে", "দুই ডোজ", "now", "late", "double", "extra dose")


def test_no_channel_says_take_it_now_late_or_double():
    texts = missed.TEXTS
    assert set(texts) == {"push", "whatsapp", "telegram", "email", "email_alert"}
    for channel, text in texts.items():
        low = text.lower()
        for word in BANNED:
            assert word not in low, (channel, word)
        assert text.index("ওষুধ") < low.index("medicine"), channel  # Bangla first
    for lang in ("bn", "en"):
        kinds = json.loads((MESSAGES / f"{lang}.json").read_text(encoding="utf-8"))["activity"]["kind"]
        feed_texts = [v for k, v in kinds.items() if k.startswith("missed_")]
        assert len(feed_texts) == 3
        for text in feed_texts:
            assert not any(w in text.lower() for w in BANNED), (lang, text)


# ---- channels -----------------------------------------------------------------------------------

@pytest.fixture
def sent(monkeypatch):
    out = {"push": [], "whatsapp": [], "telegram": []}
    monkeypatch.setattr(push, "send", lambda sub, payload: out["push"].append(payload) or True)
    monkeypatch.setattr(missed, "_whatsapp", lambda to, slot: out["whatsapp"].append((to, slot)))
    monkeypatch.setattr(missed, "_telegram", lambda chat, text: out["telegram"].append((chat, text)))
    return out


def _vapid(monkeypatch):
    monkeypatch.setenv("VAPID_PUBLIC_KEY", "pub")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "priv")


def _whatsapp_ready(monkeypatch, store, pid):
    monkeypatch.setenv("PHONE_ENCRYPTION_KEY", PHONE_KEY)
    for k in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_NUMBER_ID", "WHATSAPP_APP_SECRET"):
        monkeypatch.setenv(k, "x")
    store.set_call_schedule(pid, "19:30", "daughter", phone.encrypt("+8801711000000"), keep_phone=False)


def test_push_goes_out_with_no_medicine_in_it(client, store, monkeypatch, sent):
    _vapid(monkeypatch)
    pid, _ = setup(client, store)
    store.push_add(pid, "https://push.example.org/1", "p", "a")
    missed.run_due(store, at(10, 0))
    [p] = sent["push"]
    assert p["body"] == missed.TEXTS["push"] and "Seclo" not in json.dumps(p, ensure_ascii=False)
    assert "token" not in p  # nothing to tick from a missed-dose message


def test_whatsapp_telegram_and_email_are_off_by_default(client, store, monkeypatch, sent):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    pid, _ = setup(client, store)
    _whatsapp_ready(monkeypatch, store, pid)
    client.patch(f"/patients/{pid}", json={"family_email": "fam@example.org", "email_opt_in": True})
    missed.run_due(store, at(10, 0))
    missed.run_due(store, at(7, 30, day="2026-11-16"))
    assert sent["whatsapp"] == [] and sent["telegram"] == [] and store.email_queue_count() == 0


def test_whatsapp_goes_to_the_consented_number_when_turned_on(client, store, monkeypatch, sent):
    pid, _ = setup(client, store)
    _whatsapp_ready(monkeypatch, store, pid)
    assert client.patch(f"/patients/{pid}", json={"missed_whatsapp": True}).status_code == 200
    missed.run_due(store, at(10, 0))
    assert sent["whatsapp"] == [("+8801711000000", "morning")]


def test_whatsapp_stops_at_the_monthly_cap(client, store, monkeypatch, sent):
    monkeypatch.setattr(missed, "WHATSAPP_MONTHLY_CAP", 1)
    for _ in range(2):
        pid, _ = setup(client, store)
        _whatsapp_ready(monkeypatch, store, pid)
        client.patch(f"/patients/{pid}", json={"missed_whatsapp": True})
    r = missed.run_due(store, at(10, 0))
    assert len(sent["whatsapp"]) == 1 and r["skipped"].get("whatsapp_cap") == 1


def test_the_family_sees_the_whatsapp_estimate_and_no_percentages(client, store):
    pid, _ = setup(client, store)  # two slots a day
    r = client.get(f"/patients/{pid}/missed-alerts")
    assert r.status_code == 200
    body = r.json()
    assert body["grace_min"] == 120 and body["whatsapp"] is False and body["email"] is False
    assert body["telegram_chat"] is None
    assert body["whatsapp_estimate"] == {"max_per_month": 60, "usd": 0.24}
    assert body["whatsapp_cap"] == 300
    assert "%" not in r.text and "adherence" not in r.text
    assert client.get(f"/patients/{pid}/adherence").status_code in (401, 403)


def test_telegram_needs_the_bot_token_and_a_chat(client, store, monkeypatch, sent):
    pid, _ = setup(client, store)
    assert client.patch(f"/patients/{pid}", json={"missed_telegram_chat": "not a chat"}).status_code == 422
    client.patch(f"/patients/{pid}", json={"missed_telegram_chat": "-1001234567890"})
    missed.run_due(store, at(10, 0))
    assert sent["telegram"] == []  # no TELEGRAM_BOT_TOKEN
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    missed.run_due(store, at(10, 0, day="2026-11-16"))
    assert sent["telegram"] == [("-1001234567890", missed.TEXTS["telegram"])]


def test_email_digest_lists_yesterday_once_when_turned_on(client, store, sent):
    pid, _ = setup(client, store)
    client.patch(f"/patients/{pid}", json={"family_email": "fam@example.org", "email_opt_in": True,
                                          "missed_email": True})
    missed.run_due(store, at(10, 0))
    assert store.email_queue_count() == 0
    missed.run_due(store, at(7, 30, day="2026-11-16"))
    missed.run_due(store, at(8, 0, day="2026-11-16"))
    [mail] = store.email_queue_take(5)
    assert mail["to_addr"] == "fam@example.org"
    assert not any(w in mail["body"].lower() for w in BANNED)


def test_quiet_hours_keep_the_feed_but_send_nothing_outside(client, store, monkeypatch, sent):
    _vapid(monkeypatch)
    pid, item_id = setup(client, store)
    store.record_dose(pid, item_id, "2026-11-15", "morning", "taken")
    store.push_add(pid, "https://push.example.org/1", "p", "a")
    _whatsapp_ready(monkeypatch, store, pid)
    client.patch(f"/patients/{pid}", json={"missed_whatsapp": True})
    assert missed.run_due(store, at(23, 0))["missed"] == 1  # night slot 21:00 + 2 h
    assert feed(store, pid) == ["missed_night"]
    assert sent["push"] == [] and sent["whatsapp"] == []


# ---- safety alerts never wait for tomorrow (item 3, Dec 2026) -------------------------------------------

@pytest.fixture
def mail(monkeypatch):
    from app import notify
    out = []
    monkeypatch.setattr(notify, "configured", lambda: True)
    monkeypatch.setattr(notify, "send", lambda email: out.append(email))
    return out


def _email_on(client, pid):
    client.patch(f"/patients/{pid}", json={"family_email": "fam@example.org", "email_opt_in": True,
                                          "missed_email": True})


def test_the_email_alert_goes_out_at_once_never_queued(client, store, sent, mail):
    pid, _ = setup(client, store)
    _email_on(client, pid)
    missed.run_due(store, at(10, 0))
    assert [m.text for m in mail] == [missed.TEXTS["email_alert"]] and mail[0].to == "fam@example.org"
    assert store.email_queue_count() == 0


def test_over_the_email_cap_the_alert_goes_by_push_then_whatsapp_and_the_feed(client, store, monkeypatch,
                                                                             sent, mail):
    monkeypatch.setenv("EMAIL_DAILY_CAP", "0")
    _vapid(monkeypatch)
    pid, _ = setup(client, store)
    _email_on(client, pid)
    store.push_add(pid, "https://push.example.org/1", "p", "a")
    _whatsapp_ready(monkeypatch, store, pid)
    client.patch(f"/patients/{pid}", json={"missed_whatsapp": True})
    out = missed.run_due(store, at(10, 0))
    assert mail == [] and store.email_queue_count() == 0  # nothing waits for tomorrow
    assert out["skipped"].get("email_cap") == 1
    assert len(sent["push"]) == 1 and sent["whatsapp"] == [("+8801711000000", "morning")]
    assert feed(store, pid) == ["missed_morning"]


def test_alerts_go_before_digests_and_weekly_emails(client, store, monkeypatch, sent, mail):
    from app import main
    names = [n for n, _ in main._due_tasks(store)]
    assert names.index("missed") < names.index("weekly_email") < names.index("email_queue")
    order = []
    monkeypatch.setattr(missed, "_digest", lambda *a: order.append("digest"))
    monkeypatch.setattr(missed, "_send", lambda *a: order.append("alert"))
    a, _ = setup(client, store)
    b, _ = setup(client, store)
    missed.run_due(store, at(10, 0))
    assert order == ["alert", "alert", "digest", "digest"]


def test_an_alert_more_than_two_hours_past_due_is_dropped_and_logged(client, store, monkeypatch, sent, caplog):
    _vapid(monkeypatch)
    pid, _ = setup(client, store)
    store.push_add(pid, "https://push.example.org/1", "p", "a")
    with caplog.at_level("INFO", logger="oushodh"):
        out = missed.run_due(store, at(12, 1))  # morning 08:00 + 120 min grace = 10:00; 12:01 is past 2 h
    assert sent["push"] == [] and out["dropped"] == 1
    assert feed(store, pid) == ["missed_morning"]  # the family still sees it in the app
    assert any("missed alert dropped" in r.getMessage() and f"pid={pid}" in r.getMessage() for r in caplog.records)
    out = missed.run_due(store, at(12, 0, day="2026-11-16"))  # within 2 h: goes out
    assert out["dropped"] == 0 and len(sent["push"]) == 1


def test_quiet_hours_drop_is_logged(client, store, caplog, sent):
    pid, _ = setup(client, store)
    with caplog.at_level("INFO", logger="oushodh"):
        missed.run_due(store, at(23, 0))
    assert any("missed alert dropped" in r.getMessage() and "quiet" in r.getMessage() for r in caplog.records)


def test_emergency_alerts_go_out_in_the_request_even_with_the_email_cap_reached(store, monkeypatch):
    from app import main
    monkeypatch.setenv("EMAIL_DAILY_CAP", "0")
    monkeypatch.setenv("N8N_ALERT_WEBHOOK", "https://n8n.example.org/hook")
    posted = []
    monkeypatch.setattr(main.httpx, "post", lambda url, timeout, json: posted.append(json))

    class Now:
        def __init__(self, target, daemon):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(main.threading, "Thread", Now)
    main._notify_emergency(7, "call_emergency")
    assert posted == [{"patient_id": 7, "event": "call_emergency", "flags": []}]
    assert store.email_queue_count() == 0
