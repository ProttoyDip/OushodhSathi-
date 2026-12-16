"""Email through the Gmail API (Render's free plan blocks SMTP ports), the sender order, and the daily cap."""
import base64
import json
from email import message_from_bytes

import httpx
import pytest

from app import notify
from tests.conftest import admin_login

MAIL = notify.Email(to="family@example.org", subject="Test", text="Open: https://app.example.org/p/7")
GMAIL = {"GMAIL_CLIENT_ID": "cid", "GMAIL_CLIENT_SECRET": "csecret", "GMAIL_REFRESH_TOKEN": "rtoken",
         "GMAIL_SENDER": "app.mailbox@example.org"}
SMTP = {"SMTP_HOST": "smtp.example.org", "SMTP_USER": "u@example.org", "SMTP_PASSWORD": "p"}


class Now:
    """Runs the mail thread at once, so the test sees the result."""
    def __init__(self, target, daemon=None):
        self.target = target

    def start(self):
        self.target()


@pytest.fixture
def calls(monkeypatch):
    """Every HTTP POST notify makes; the token endpoint answers an access token, everything else 200."""
    seen = []

    def post(url, **kw):
        seen.append((url, kw))
        body = {"access_token": "atoken"} if url == notify.GOOGLE_TOKEN_URL else {"id": "m1"}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    monkeypatch.setattr(notify.httpx, "post", post)
    monkeypatch.setattr(notify.threading, "Thread", Now)
    monkeypatch.setattr(notify.smtplib, "SMTP", lambda *a, **k: pytest.fail("SMTP must not be used"))
    return seen


def _env(monkeypatch, *groups):
    for g in groups:
        for k, v in g.items():
            monkeypatch.setenv(k, v)


# ---- order: Resend key -> Gmail API -> SMTP -> log only ----------------------------------------------------

def test_resend_wins_over_gmail_and_smtp(monkeypatch, calls):
    _env(monkeypatch, GMAIL, SMTP, {"RESEND_API_KEY": "re_x"})
    assert notify.transport() == "resend"
    notify.send(MAIL)
    assert [u for u, _ in calls] == [notify.RESEND_URL]


def test_gmail_api_wins_over_smtp_and_sends_the_branded_message(monkeypatch, calls):
    _env(monkeypatch, GMAIL, SMTP)
    assert notify.transport() == "gmail_api" and notify.configured()
    notify.send(MAIL)
    (token_url, token), (send_url, sent) = calls
    assert token_url == notify.GOOGLE_TOKEN_URL
    assert token["data"] == {"client_id": "cid", "client_secret": "csecret", "refresh_token": "rtoken",
                             "grant_type": "refresh_token"}
    assert send_url == notify.GMAIL_SEND_URL and sent["headers"]["Authorization"] == "Bearer atoken"
    msg = message_from_bytes(base64.urlsafe_b64decode(sent["json"]["raw"]))
    assert msg["To"] == "family@example.org" and "app.mailbox@example.org" in msg["From"]
    assert {p.get_content_type() for p in msg.walk()} >= {"text/plain", "text/html"}


def test_nothing_set_is_log_only(monkeypatch, calls):
    assert notify.transport() is None and not notify.configured()
    notify.send(MAIL)
    assert calls == []


def test_a_failed_gmail_send_never_breaks_the_request(client, monkeypatch, store):
    _env(monkeypatch, GMAIL)
    monkeypatch.setattr(notify.threading, "Thread", Now)

    def down(url, **kw):
        raise httpx.ConnectError("no route", request=httpx.Request("POST", url))

    monkeypatch.setattr(notify.httpx, "post", down)
    assert client.post("/auth/signup", json={"email": "f@example.org", "password": "a long password 1",
                                              "name": "F"}).status_code == 201
    assert client.post("/auth/forgot", json={"email": "f@example.org"}).status_code == 202


# ---- the daily cap ----------------------------------------------------------------------------------------

def test_over_the_daily_cap_mail_waits_for_tomorrow_and_admin_sees_it(client, monkeypatch, store):
    _env(monkeypatch, {"RESEND_API_KEY": "re_x", "EMAIL_DAILY_CAP": "2"})
    sent = []
    monkeypatch.setattr(notify, "send", lambda email: sent.append(email.to))
    results = [notify.deliver(store, notify.Email(f"f{i}@example.org", "s", "t")) for i in range(3)]
    assert results == ["sent", "sent", "queued"] and sent == ["f0@example.org", "f1@example.org"]

    admin = admin_login(client)
    usage = client.get("/admin/email", headers=admin).json()
    assert usage == {"transport": "resend", "cap": 2, "sent_today": 2, "queued": 1}

    # still today: the queue waits
    assert notify.flush_queue(store) == {"sent": 0, "queued": 1}
    # tomorrow: the counter window has moved on, the queue goes out
    store._exec("DELETE FROM rate_counter")
    assert notify.flush_queue(store) == {"sent": 1, "queued": 0}
    assert sent[-1] == "f2@example.org"


def test_a_time_limited_email_is_dropped_not_queued_when_capped(monkeypatch, store):
    """A password reset link works for 2 hours: queued until tomorrow it would be useless, and stored it would
    keep a live token in the database."""
    _env(monkeypatch, {"RESEND_API_KEY": "re_x", "EMAIL_DAILY_CAP": "0"})
    monkeypatch.setattr(notify, "send", lambda email: pytest.fail("over the cap"))
    assert notify.deliver(store, MAIL, queue=False) == "dropped"
    assert notify.flush_queue(store)["queued"] == 0


def test_default_cap_is_400(monkeypatch):
    assert notify.daily_cap() == 400


def test_the_job_tick_sends_the_queue():
    from app import main
    assert "email_queue" in [name for name, _ in main._due_tasks(None)]


def test_admin_email_usage_is_admin_only(client):
    assert client.get("/admin/email").status_code == 401
    assert json.loads(client.get("/admin/email").text)["detail"]
