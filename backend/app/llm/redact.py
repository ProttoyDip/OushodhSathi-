"""What never reaches a model: patient names and phone numbers (AGENTS.md rule 5).

The one place both live; explain.redact_phones, explain._redact and sathi._redact re-export them.
Router.chat applies redact_messages once per request, before the first provider is tried.
"""
from __future__ import annotations

import re

# Bangladeshi mobiles (01X-XXXXXXXX, +880 1X..., Bangla or Latin digits, dashes or spaces), then any long digit run
_PHONE = re.compile(r"(?:(?:\+?(?:880|৮৮০))[-\s]?|[0০])[1১][3-9৩-৯](?:[-\s]?[0-9০-৯]){8}"
                    r"|\+?[0-9০-৯](?:[-\s]?[0-9০-৯]){9,}")


def redact_phones(text: str) -> str:
    return _PHONE.sub("[ফোন]", text)


def redact(text: str, names: list[str] | tuple[str, ...] = ()) -> str:
    for n in names:
        if n and len(n.strip()) >= 2:
            text = re.sub(re.escape(n.strip()), "রোগী", text, flags=re.IGNORECASE)
    return redact_phones(text)


def redact_messages(messages: list[dict], names: list[str] | tuple[str, ...] = ()) -> list[dict]:
    """Text parts only; image parts pass unchanged (a photo cannot be redacted, so photos only go
    to providers that do not keep them)."""
    out = []
    for m in messages:
        content = m.get("content")
        if isinstance(content, str):
            content = redact(content, names)
        elif isinstance(content, list):
            content = [{**part, "text": redact(part["text"], names)} if part.get("type") == "text" else part
                       for part in content]
        out.append({**m, "content": content})
    return out
