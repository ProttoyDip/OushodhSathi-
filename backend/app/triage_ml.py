"""Who should the pharmacist call first? A small logistic regression (switch ML_TRIAGE).

**Prototype trained on synthetic data. Not clinically validated. Used only to order the pharmacist's queue.**
The model is a list of coefficients (data/triage_model.json, written by eval/train_triage_model.py), so scoring is
plain arithmetic and always gives the same answer for the same household. It sees nine numbers and no name, creates
no finding, sends nothing and is never returned to a family. See docs/ML_TRIAGE.md.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, datetime, timedelta
from functools import lru_cache
from pathlib import Path

from . import push
from .stats import bp_trend
from .voice_calls import service as calls

MODEL_PATH = Path(__file__).resolve().parent.parent / "data" / "triage_model.json"
DAYS = 14
BP_HIGH = (160, 100)
LATE = timedelta(hours=2)

# each feature and the most it can count for, so one bad week cannot run away with the score
CAPS = {"bp_high": 7, "bp_rising": 1, "missed_bp": 7, "missed_diabetes": 7, "insulin_sulfonylurea": 1,
        "insulin_late": 5, "age_75": 1, "kidney": 1, "open_findings": 5}
FEATURES = tuple(CAPS)

_INSULIN = re.compile(r"insulin", re.I)
_SULFONYLUREA = re.compile(r"sulfonylurea|glimepiride|gliclazide|glibenclamide|glyburide|glipizide", re.I)
_DIABETES = re.compile(r"insulin|sulfonylurea|glimepiride|gliclazide|glibenclamide|glyburide|glipizide|metformin|"
                       r"biguanide|gliptin|gliflozin|glitazone|glutide", re.I)
_BP = re.compile(r"\bARB\b|ACE-inhibitor|\bCCB|beta-blocker|diuretic|sartan|pril\b|dipine|olol\b|thiazide|indapamide", re.I)


def features(store, p) -> dict[str, int]:
    """Nine numbers from the last 14 days of this household's own records."""
    today = calls.dhaka_now().date()
    since = (today - timedelta(days=DAYS - 1)).isoformat()
    items = [it for it in store.list_items(p.id, confirmed_only=True) if calls.counts(it)]
    kind = {it.id: f"{it.generic or ''} {it.drug_class or ''}" for it in items}
    bp = store.list_bp(p.id, limit=500, since=since)
    doses = store.list_doses(p.id, since=since)

    # missed: marked "not taken", or left unmarked on a past day when this household did mark something
    marked = {(d["item_id"], d["day"], d["slot"]): d["status"] for d in doses}
    missed = [k[0] for k, status in marked.items() if status == "missed"]
    for day in {d["day"] for d in doses if d["day"] < today.isoformat()}:
        for it in items:
            if calls._tickable(it):
                approved = _when(it.schedule_approved_at)
                missed += [it.id for slot in it.schedule if slot in push.SLOT_TIMES
                           and (it.id, day, slot) not in marked and approved <= _slot(day, slot)]

    late = sum(1 for d in doses if d["status"] == "taken" and d["slot"] in push.SLOT_TIMES
               and _INSULIN.search(kind.get(d["item_id"], ""))
               and LATE < _when(d["recorded_at"]) - _slot(d["day"], d["slot"])
               and _when(d["recorded_at"]).astimezone(calls.DHAKA).date().isoformat() == d["day"])
    flags = store.list_flags(p.id, statuses=("pending_review", "confirmed"))
    raw = {
        "bp_high": sum(r["systolic"] >= BP_HIGH[0] or r["diastolic"] >= BP_HIGH[1] for r in bp),
        "bp_rising": bp_trend(bp).get("status") == "rising",
        "missed_bp": sum(bool(_BP.search(kind.get(i, ""))) for i in missed),
        "missed_diabetes": sum(bool(_DIABETES.search(kind.get(i, ""))) for i in missed),
        "insulin_sulfonylurea": any(_INSULIN.search(k) for k in kind.values()) and any(_SULFONYLUREA.search(k) for k in kind.values()),
        "insulin_late": late,
        "age_75": (p.age or 0) >= 75,
        "kidney": any(f.code == "KIDNEY_DOSE" for f in flags),
        "open_findings": sum(f.status == "pending_review" for f in flags),
    }
    return {k: int(raw[k]) for k in FEATURES}


def _when(v) -> datetime:
    return v if isinstance(v, datetime) else datetime.fromisoformat(v)


def _slot(day: str, slot: str) -> datetime:
    return datetime.combine(date.fromisoformat(day), push.SLOT_TIMES[slot], calls.DHAKA)


@lru_cache(maxsize=1)
def model() -> dict:
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def _weights(x: dict[str, int]) -> dict[str, float]:
    return {k: model()["coef"][k] * min(x[k], CAPS[k]) for k in FEATURES}


def probability(x: dict[str, int]) -> float:
    return 1 / (1 + math.exp(-(model()["intercept"] + sum(_weights(x).values()))))


def assess(x: dict[str, int]) -> dict:
    """What the reviewer sees: a level in words and the three things that weigh most, with their true counts."""
    p, cut = probability(x), model()["thresholds"]
    weight = _weights(x)
    top = sorted((k for k in FEATURES if weight[k] > 0), key=lambda k: -weight[k])[:3]
    return {"level": "high" if p >= cut["high"] else "medium" if p >= cut["medium"] else "low",
            "reasons": [{"code": k, "value": x[k]} for k in top]}
