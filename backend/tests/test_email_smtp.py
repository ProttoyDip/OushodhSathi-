"""Email over SMTP (e.g. a Gmail app password) when Resend is not set, with the branded HTML part."""
from email import message_from_bytes

import pytest

from app import notify

MAIL = notify.Email(to="family@example.org", subject="পরীক্ষা · Test",
                    text="ফলাফল তৈরি <script>x</script>\nOpen: https://app.example.org/p/7" + notify.FOOTER)


class FakeSMTP:
    sent: list = []

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port
        self.logged_in = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        self.tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, msg):
        FakeSMTP.sent.append((self, msg))


class Now:
    """Runs the mail thread at once, so the test sees the result."""
    def __init__(self, target, daemon=None):
        self.target = target

    def start(self):
        self.target()


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.sent = []
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    monkeypatch.setenv("SMTP_HOST", "smtp.example.org")
    monkeypatch.setenv("SMTP_USER", "sender@example.org")
    monkeypatch.setenv("SMTP_PASSWORD", "app password")
    monkeypatch.delenv("SMTP_PORT", raising=False)
    monkeypatch.delenv("NOTIFY_FROM", raising=False)
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(notify.threading, "Thread", Now)
    return FakeSMTP.sent


def test_not_configured_without_resend_or_smtp(monkeypatch):
    for k in ("RESEND_API_KEY", "SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    assert not notify.configured()


def test_smtp_sends_text_and_branded_html(smtp):
    assert notify.configured()
    notify.send(MAIL)
    assert len(smtp) == 1
    conn, msg = smtp[0]
    assert (conn.host, conn.port, conn.tls) == ("smtp.example.org", 587, True)
    assert conn.logged_in == ("sender@example.org", "app password")
    parsed = message_from_bytes(msg.as_bytes())
    assert parsed["To"] == "family@example.org" and "sender@example.org" in parsed["From"]
    kinds = {p.get_content_type(): p.get_payload(decode=True).decode() for p in parsed.walk() if not p.is_multipart()}
    assert "ফলাফল তৈরি" in kinds["text/plain"]
    html = kinds["text/html"]
    assert "OushodhSathi" in html and "#182C66" in html  # the deep lapis band
    assert 'href="https://app.example.org/p/7"' in html


def test_html_escapes_text():
    html = notify.html_body(MAIL)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "never tells anyone to stop or change a medicine" in html  # the safety footer stays
