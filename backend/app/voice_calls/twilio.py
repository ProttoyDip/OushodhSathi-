"""Twilio Programmable Voice (CALL_PROVIDER=twilio). Off unless TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and
TWILIO_FROM are set; a paid path, so the simulator stays the default.

Callbacks are trusted only with a valid X-Twilio-Signature (HMAC-SHA1 of the URL plus the sorted form fields,
keyed by the auth token). The call itself is TwiML built from the fixed prompts: no name, no number, no AI.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from xml.sax.saxutils import escape, quoteattr

import httpx

from . import tts
from .base import CallEvent

API = "https://api.twilio.com/2010-04-01"


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


class TwilioProvider:
    name = "twilio"
    needs_phone = True

    def __init__(self, client: httpx.Client | None = None):
        self._client = client

    def place_call(self, attempt_id: int, phone_e164: str | None, callback_url: str) -> str:
        sid = _env("TWILIO_ACCOUNT_SID")
        c = self._client or httpx.Client(timeout=10)
        r = c.post(f"{API}/Accounts/{sid}/Calls.json", auth=(sid, _env("TWILIO_AUTH_TOKEN")),
                   data={"To": phone_e164 or "", "From": _env("TWILIO_FROM"), "Url": callback_url,
                         "StatusCallback": callback_url, "Timeout": "40"})
        r.raise_for_status()
        return r.json()["sid"]

    def parse_webhook(self, params: dict[str, str]) -> CallEvent:
        return CallEvent(params.get("CallSid", ""), params.get("Digits") or None, params.get("CallStatus"))

    def verify_signature(self, url: str, params: dict[str, str], headers: dict[str, str]) -> bool:
        token = _env("TWILIO_AUTH_TOKEN")
        sig = {k.lower(): v for k, v in headers.items()}.get("x-twilio-signature", "")
        if not token or not sig:
            return False
        data = url + "".join(k + params[k] for k in sorted(params))
        expected = base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()
        return hmac.compare_digest(expected, sig)


def twiml(turn: dict, callback_url: str) -> str:
    """The next part of the call: play the prompts, then wait for one key (no key re-asks via the redirect)."""
    plays = "".join(f"<Play>{escape(tts.audio_url(p))}</Play>" for p in turn["play"])
    if not turn["expects_input"]:
        return f'<?xml version="1.0" encoding="UTF-8"?><Response>{plays}<Hangup/></Response>'
    action = quoteattr(f"{callback_url}?seq={turn['seq']}")
    return ('<?xml version="1.0" encoding="UTF-8"?><Response>'
            f'<Gather numDigits="1" timeout="8" method="POST" action={action}>{plays}</Gather>'
            f'<Redirect method="POST">{escape(callback_url)}?seq={turn["seq"]}</Redirect></Response>')
