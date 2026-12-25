"""Train the "who to call first" prototype on SYNTHETIC households (backend/app/triage_ml.py, docs/ML_TRIAGE.md).

  backend/.venv/Scripts/python eval/train_triage_model.py

No real household is used and nothing is downloaded. 5,000 invented households are drawn at random; the label
"needs a call this week" comes from the rules of thumb in RULES plus noise. The logistic regression is fitted with
Newton's method in plain Python (no numpy), with a fixed seed and an 80/20 split, so every run writes the same file.
The metrics only say how well the model recovers RULES through the noise. They say nothing about real patients.
"""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.triage_ml import CAPS, FEATURES, MODEL_PATH  # noqa: E402

SEED, HOUSEHOLDS, NOISE = 20261226, 5000, 0.7
RIDGE = 1.0

# Rules of thumb, written by the team as log-odds per unit; NOT from a trial and not reviewed by a clinician.
INTERCEPT = -4.0
RULES = {
    "bp_high": 0.60,               # a home reading at or above 160/100
    "bp_rising": 0.70,             # readings rising (the whole 95% interval above zero)
    "missed_bp": 0.35,             # a blood-pressure medicine not marked as taken
    "missed_diabetes": 0.50,       # insulin or another diabetes medicine not marked as taken
    "insulin_sulfonylurea": 0.90,  # both together: low blood sugar is likelier
    "insulin_late": 0.35,          # insulin marked more than 2 hours after its time
    "age_75": 0.60,
    "kidney": 0.80,                # a kidney finding is open or confirmed
    "open_findings": 0.35,         # a finding waiting for review
}


def household(rng: random.Random) -> dict[str, int]:
    def count(p_any: float, mean: float, cap: int) -> int:
        return min(cap, 1 + int(rng.expovariate(1 / mean))) if rng.random() < p_any else 0

    insulin = rng.random() < 0.15
    return {
        "bp_high": count(0.30, 1.5, CAPS["bp_high"]),
        "bp_rising": int(rng.random() < 0.10),
        "missed_bp": count(0.35, 1.5, CAPS["missed_bp"]),
        "missed_diabetes": count(0.25, 1.2, CAPS["missed_diabetes"]),
        "insulin_sulfonylurea": int(insulin and rng.random() < 0.30),
        "insulin_late": count(0.40, 1.0, CAPS["insulin_late"]) if insulin else 0,
        "age_75": int(rng.random() < 0.25),
        "kidney": int(rng.random() < 0.15),
        "open_findings": count(0.45, 1.5, CAPS["open_findings"]),
    }


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with pivoting; a is small (10 x 10) and positive definite."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for i in range(n):
        p = max(range(i, n), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        for r in range(i + 1, n):
            f = m[r][i] / m[i][i]
            for c in range(i, n + 1):
                m[r][c] -= f * m[i][c]
    x = [0.0] * n
    for i in reversed(range(n)):
        x[i] = (m[i][n] - sum(m[i][c] * x[c] for c in range(i + 1, n))) / m[i][i]
    return x


def fit(xs: list[list[float]], ys: list[int]) -> list[float]:
    w = [0.0] * len(xs[0])
    n = len(w)
    for _ in range(12):
        grad = [-(RIDGE * w[j] if j else 0.0) for j in range(n)]
        hess = [[(RIDGE if i == j and i else 0.0) for j in range(n)] for i in range(n)]
        for x, y in zip(xs, ys):
            p = sigmoid(sum(a * b for a, b in zip(w, x)))
            s = p * (1 - p)
            for i, xi in enumerate(x):
                if xi:
                    grad[i] += (y - p) * xi
                    for j in range(i, n):
                        hess[i][j] += s * xi * x[j]
        for i in range(n):
            for j in range(i):
                hess[i][j] = hess[j][i]
        step = solve(hess, grad)
        w = [a + b for a, b in zip(w, step)]
        if max(map(abs, step)) < 1e-9:
            break
    return w


def auc(ps: list[float], ys: list[int]) -> float:
    """Chance that a household that needs a call scores above one that does not (ties count half)."""
    order = sorted(range(len(ps)), key=lambda i: ps[i])
    ranks, i = [0.0] * len(ps), 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and ps[order[j + 1]] == ps[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    pos = sum(ys)
    return (sum(r for r, y in zip(ranks, ys) if y) - pos * (pos + 1) / 2) / (pos * (len(ys) - pos))


def train() -> dict:
    rng = random.Random(SEED)
    rows = []
    for _ in range(HOUSEHOLDS):
        x = household(rng)
        z = INTERCEPT + sum(RULES[k] * x[k] for k in FEATURES) + rng.gauss(0, NOISE)
        rows.append(([1.0, *(float(x[k]) for k in FEATURES)], int(rng.random() < sigmoid(z))))
    cut = HOUSEHOLDS * 8 // 10  # rows are independent draws, so the first 80% is a random 80%
    fit_rows, test = rows[:cut], rows[cut:]
    w = fit([x for x, _ in fit_rows], [y for _, y in fit_rows])

    def predict(x: list[float]) -> float:
        return sigmoid(sum(a * b for a, b in zip(w, x)))

    # levels are shares of the training households: high = the top 10%, medium = the next 20%
    train_p = sorted((predict(x) for x, _ in fit_rows), reverse=True)
    ps, ys = [predict(x) for x, _ in test], [y for _, y in test]
    ranked = sorted(zip(ps, ys), key=lambda t: -t[0])
    top = ranked[:len(ranked) // 10]
    bins = []
    for i in range(5):
        part = ranked[::-1][i * len(ranked) // 5:(i + 1) * len(ranked) // 5]
        bins.append({"predicted": round(sum(p for p, _ in part) / len(part), 3),
                     "observed": round(sum(y for _, y in part) / len(part), 3), "n": len(part)})
    return {
        "synthetic": True,
        "note": "Prototype trained on synthetic data. Not clinically validated. Used only to order the pharmacist's queue.",
        "seed": SEED, "households": HOUSEHOLDS, "split": "80/20",
        "intercept": round(w[0], 6), "coef": {k: round(v, 6) for k, v in zip(FEATURES, w[1:])},
        "thresholds": {"high": round(train_p[cut // 10], 4), "medium": round(train_p[cut * 3 // 10], 4)},
        "metrics": {"auc": round(auc(ps, ys), 4), "precision_top_10": round(sum(y for _, y in top) / len(top), 4),
                    "base_rate": round(sum(ys) / len(ys), 4),
                    "brier": round(sum((p - y) ** 2 for p, y in zip(ps, ys)) / len(ys), 4), "calibration": bins},
    }


if __name__ == "__main__":
    out = train()
    MODEL_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2))
