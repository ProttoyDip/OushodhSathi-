"""Congress Day switches. Each new feature has an env var of its own; unset, it follows DEMO_MODE:
on for the demo API, off for the pilot."""
from __future__ import annotations

import os

SWITCHES = ("BANGLISH", "ML_TRIAGE", "QR_VERIFY", "SAVINGS")
_TRUE = ("1", "true", "yes", "on")


def on(name: str) -> bool:
    value = os.getenv(name, "").strip().lower()
    return (value or os.getenv("DEMO_MODE", "").strip().lower()) in _TRUE


def all_states() -> dict[str, bool]:
    return {s.lower(): on(s) for s in SWITCHES}
