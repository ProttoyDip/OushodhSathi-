# Who should the pharmacist call first? (`ML_TRIAGE`)

**Prototype trained on synthetic data. Not clinically validated. Used only to order the pharmacist's queue.**

A small logistic regression gives each household in the review queue a priority: high, medium or low, with up to
three reasons in words. It never creates or changes a finding, never touches a dose, never sends anything by
itself, and a family never sees it. Red findings still come before amber ones; the model only orders households
inside each colour.

## What it looks at

Nine numbers from the household's own records of the last 14 days. No name, phone number or free text.

| Feature | Meaning | Counts up to |
| --- | --- | --- |
| `bp_high` | home readings at or above 160/100 | 7 |
| `bp_rising` | blood pressure rising (the whole 95% interval above zero) | 1 |
| `missed_bp` | blood-pressure doses not marked as taken | 7 |
| `missed_diabetes` | diabetes doses not marked as taken | 7 |
| `insulin_sulfonylurea` | insulin and a sulfonylurea on the same list | 1 |
| `insulin_late` | insulin marked more than 2 hours after its time | 5 |
| `age_75` | 75 or older | 1 |
| `kidney` | a kidney finding is open or confirmed | 1 |
| `open_findings` | findings waiting for review | 5 |

The cap limits the weight only; the reviewer sees the true count. A dose with no mark counts as missed only on a past
day when the family marked something else, so a family that does not use the ticks is not scored as missing everything.

## How it was trained

[`eval/train_triage_model.py`](../eval/train_triage_model.py) invents 5,000 households (seed 20261226), labels them
with the team's rules of thumb plus noise, and fits the model on 80% of them. No real household was used, and no
clinician has reviewed the rules of thumb. The result is a list of coefficients in
[`backend/data/triage_model.json`](../backend/data/triage_model.json); scoring is plain arithmetic, on our own server.

| On the 20% held out | Value |
| --- | --- |
| AUC | 0.8126 |
| Precision in the top 10% | 0.57 (base rate 0.123) |
| Brier score | 0.0826 |

**These numbers only show that the model recovers our own rules through the noise.** They say nothing about how well
it would work for real patients. That needs outcomes from real households and a clinical review.

"High" starts at 0.3404 and "medium" at 0.1342.

## "Notify family"

1. The pharmacist opens a case, sees the badge and its reasons, and presses **Notify family**.
2. A panel lists who would get the note, by first name and channel, with the fixed text. Nothing has been sent yet.
3. The pharmacist ticks people and confirms. Only a pharmacist can do this, not a doctor and not the model.

The note says the pharmacist would like to talk, and to call 999 in an emergency. It names no medicine and gives no
advice or score. Limits: one note per household in 24 hours; between 22:00 and 07:00 it goes to the in-app feed only,
unless the pharmacist marks it urgent; email goes only to the address the family opted in; the demo household never
sends email. WhatsApp is not used, because it needs its own approved template. Each note is in the audit log.

## Switch

`ML_TRIAGE=1` or `0`. Unset, it follows `DEMO_MODE`: on for the demo, off for the pilot. Off, the queue is ordered by
the explainable household score as before, and the notify routes answer 404.
