# API reference

Generated from the FastAPI app by [`backend/scripts/gen_docs.py`](../backend/scripts/gen_docs.py); do not edit by hand.
110 endpoints.

The interactive version (Swagger) runs at `/docs` on the demo API only: <https://oushodhsathi-demo.vercel.app/api/docs>, or http://localhost:8000/docs with `DEMO_MODE=true`.

**Who may call it**

- **public**: anyone (rate limits still apply).
- **family link**: the household's private key in the `X-Family-Key` header (the invented demo household needs none). A wrong key answers "not found", so household ids cannot be probed.
- **reviewer**: the session cookie of an active pharmacist or doctor account (the shared demo token in `X-Reviewer-Token` and the two demo accounts work only when `DEMO_MODE=true`).
- **admin**: the session cookie of the admin account.
- **setup token (once)**: `ADMIN_SETUP_TOKEN` in `X-Admin-Token`, only to make the first admin; 404 when unset or once an admin exists.

Webhook routes check the provider's signature themselves.

## Service

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/health` | public | Configured providers are reported by NAME only, never keys. |

## Households, medicines and findings

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/patients` | reviewer | Reviewer only. |
| `POST` | `/patients` | public | Creates a household after the family accepts the privacy notice. |
| `POST` | `/patients/{pid}/family-key/rotate` | family link | A new private link for the household. |
| `GET` | `/patients/{pid}/export` | family link | Everything the family can see, as one JSON file. |
| `DELETE` | `/patients/{pid}` | family link | The family deletes the household and everything about it. |
| `GET` | `/patients/{pid}` | family link |  |
| `GET` | `/patients/{pid}/items` | family link |  |
| `POST` | `/patients/{pid}/items` | family link |  |
| `PATCH` | `/items/{item_id}` | family link |  |
| `DELETE` | `/items/{item_id}` | family link |  |
| `POST` | `/patients/{pid}/check` | family link | Runs the deterministic rules on CONFIRMED items. |
| `GET` | `/patients/{pid}/status` | family link | Family-safe status: says whether a review is in progress, never what is pending. |
| `GET` | `/patients/{pid}/flags` | family link | view=family returns ONLY confirmed flags (AGENTS.md rule 2). |
| `GET` | `/patients/{pid}/notify-family` | reviewer | Who would get the note, by first name and channel (never an address or number), and the fixed text. |
| `POST` | `/patients/{pid}/notify-family` | reviewer | The pharmacist asks the family to talk: the fixed note to the ticked people, once per household in 24 hours. |
| `GET` | `/patients/{pid}/reviews` | reviewer |  |
| `GET` | `/patients/{pid}/passport` | family link |  |
| `POST` | `/patients/{pid}/bp` | family link | JSON body {systolic, diastolic, taken_on?}; query parameters still work for automations. |
| `GET` | `/patients/{pid}/report` | family link |  |
| `POST` | `/patients/{pid}/scan` | family link | Photos -> shelf agent -> unconfirmed items. |
| `GET` | `/patients/{pid}/next-step` | family link | The one thing to do next. |
| `POST` | `/patients/{pid}/questions` | family link | A family question for the reviewing pharmacist. |
| `GET` | `/patients/{pid}/questions` | family link |  |
| `POST` | `/patients/{pid}/questions/seen` | family link |  |
| `POST` | `/patients/{pid}/seen` | family link | The family opened results or the passport; moves the next step along. |
| `PATCH` | `/patients/{pid}` | family link | Allergies, emergency contact and visit questions, entered by the family. |
| `POST` | `/patients/{pid}/allergies/confirm` | reviewer |  |
| `PATCH` | `/items/{item_id}/clinical` | reviewer | What it is for, and stopped: written by the pharmacist, never by AI. |
| `POST` | `/patients/{pid}/schedule/approve` | reviewer | The pharmacist approves the times on the list. |
| `GET` | `/patients/{pid}/case-summary` | reviewer | AI summary for the reviewer, facts only; names are checked against the record. |
| `GET` | `/patients/{pid}/bp-trend` | reviewer | Reviewer only: straight-line trend of the last `days` of home readings with a 95% CI. |
| `POST` | `/patients/{pid}/bp/read` | family link | A photo of the BP monitor -> numbers for the family to check and save. |
| `POST` | `/patients/{pid}/emergency` | family link | Turns on (or renews) the emergency page behind the passport QR. |
| `GET` | `/patients/{pid}/emergency` | family link |  |
| `DELETE` | `/patients/{pid}/emergency` | family link |  |
| `GET` | `/patients/{pid}/fhir` | family link | FHIR R4 Bundle: Patient + one MedicationStatement per current medicine. |
| `GET` | `/patients/{pid}/today` | family link | Today's medicines from the APPROVED plan only. |
| `GET` | `/patients/{pid}/visit` | family link | Before the doctor visit: medicines, what changed since the last visit and who changed it, confirmed findings and notes, recent blood pressure, and the family's questions. |
| `POST` | `/patients/{pid}/visit/done` | family link | After the visit: start counting changes from now; the family scans the new prescription next. |
| `GET` | `/patients/{pid}/cleanup` | family link | Strips to set aside so nobody takes them by mistake: expired, or stopped by the reviewer. |
| `GET` | `/patients/{pid}/savings` | family link | Lower-price brands of the same medicine that the pharmacist ticked for this family. |
| `GET` | `/patients/{pid}/savings/review` | reviewer | Every suggestion for this household, and which ones the family can see. |
| `PUT` | `/patients/{pid}/savings/{item_id}` | reviewer | The pharmacist shows one suggestion to the family, or hides it again. |
| `POST` | `/patients/{pid}/ramadan-request` | family link | The family asks for a fasting review. |
| `DELETE` | `/patients/{pid}/ramadan` | family link | End of Ramadan (or a withdrawn request): back to the usual approved times. |
| `POST` | `/patients/{pid}/ramadan-approve` | reviewer | The doctor maps each medicine to sehri and/or iftar, with a note (changing timing while fasting is a prescribing decision). |
| `GET` | `/patients/{pid}/activity` | family link | What happened in this household, for siblings far away: kinds and counts only. |
| `GET` | `/patients/{pid}/kidney` | reviewer | Reviewer only: the latest creatinine, its eGFR (CKD-EPI 2021) and KDIGO stage. |
| `POST` | `/patients/{pid}/kidney-tests` | reviewer | Pharmacist only (the kidney-test-due finding is theirs): a creatinine result (mg/dL or umol/L). |
| `POST` | `/patients/{pid}/doses` | family link | The family ticks a dose as taken or not taken. |
| `GET` | `/patients/{pid}/doses` | family link | The family's own ticks. |
| `GET` | `/patients/{pid}/adherence` | reviewer | Reviewer only: 14-day adherence per medicine with 95% Wilson intervals. |
| `GET` | `/patients/{pid}/missed-alerts` | family link | The family's missed-dose channels and the WhatsApp ceiling for its plan. |
| `POST` | `/patients/{pid}/missed-grace` | reviewer | The pharmacist decides how long after a dose time a slot counts as missed for this household. |
| `GET` | `/patients/{pid}/start-notes` | reviewer | Possible omissions (START v3), for the doctor. |
| `GET` | `/patients/{pid}/calls/settings` | family link |  |
| `PUT` | `/patients/{pid}/calls/settings` | family link | The family turns on the daily call (with consent) or changes its time. |
| `DELETE` | `/patients/{pid}/calls/settings` | family link | Stop the calls at any time; the number is erased at once. |
| `POST` | `/patients/{pid}/calls/test` | family link | "Call now (test)". |
| `GET` | `/patients/{pid}/calls/current` | family link | The simulator page: the call that is ringing or in progress now, if any. |
| `POST` | `/patients/{pid}/push` | family link | This device gets the household's medicine-time reminders (no medicine named in them). |
| `DELETE` | `/patients/{pid}/push` | family link |  |
| `GET` | `/patients/{pid}/calls` | reviewer | Reviewer only: recent check-in calls and the answer rate (95% Wilson interval). |
| `POST` | `/patients/{pid}/whatsapp/test` | family link | "Send now (test)". |
| `GET` | `/patients/{pid}/whatsapp/current` | family link |  |

## Reviewer queue and decisions

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/flags` | reviewer | Reviewer queue across patients: red first, then the higher-risk household, then longest waiting. |
| `POST` | `/flags/{flag_id}/review` | reviewer |  |
| `POST` | `/flags/{flag_id}/undo` | reviewer |  |
| `GET` | `/flags/{flag_id}/why` | reviewer | Reviewer only: the knowledge-graph path that explains a finding (brand -> generic -> class -> group / rule, each step with its source). |
| `POST` | `/flags/{flag_id}/opened` | reviewer |  |
| `GET` | `/reviewer/me` | reviewer | Who is signed in: shown in the dashboard and recorded on every decision. |

## Administration

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `POST` | `/admin/patients/{pid}/family-key` | admin | A family lost its link (new phone, cleared browser): a fresh link replaces the old one. |
| `POST` | `/admin/notify/weekly` | admin | The admin can send this week's reports by hand; the tick sends them on Friday evening. |
| `POST` | `/admin/flags/{flag_id}/reassign` | admin | The reason goes into the finding's review history, next to the decisions, so the move is on record. |

## Sathi (in-app helper)

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `POST` | `/assistant/ask` | family link |  |
| `POST` | `/sathi/transcribe` | family link | Speech to text for Sathi's text box. |

## Daily check-in call

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `POST` | `/calls/sim/{aid}/answer` | family link |  |
| `POST` | `/calls/sim/{aid}/decline` | family link |  |
| `POST` | `/calls/sim/{aid}/press` | family link |  |
| `POST` | `/calls/run-due` | admin | The cron (GitHub Actions, every 15 minutes) places due calls and the one retry, and sends the daily WhatsApp message to households that chose it. |
| `POST` | `/calls/webhook/{name}` | public | Provider callbacks. |

## Daily WhatsApp check-in

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `POST` | `/whatsapp/sim/{cid}/reply` | family link |  |
| `POST` | `/whatsapp/sim/{cid}/text` | family link |  |
| `GET` | `/whatsapp/webhook` | public | Meta's subscription check: echo hub.challenge when hub.verify_token matches WHATSAPP_VERIFY_TOKEN. |
| `POST` | `/whatsapp/webhook` | public | Taps and messages from WhatsApp. |

## Brands and research

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/brands/suggest` | public | "Did you mean?" for a brand the app did not recognise: up to three table brands, for the family to tap if one is what is printed. |

## Emergency page

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/emergency/{token}` | public | Read-only, no login: medicines, allergies and the emergency contact. |

## Evaluation (public numbers)

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/eval/results` | public | Summaries of eval/results_*.json. |
| `GET` | `/eval/synthetic` | public | The synthetic benchmark (eval/synthetic/), kept apart from real-photo accuracy and always labelled. |
| `GET` | `/pilot/stats` | public | Pilot proportions with 95% Wilson intervals, from eval/pilot.csv (real households only). |
| `GET` | `/eval/sathi` | public | Summaries of eval/sathi_results_*.json, read by /docs and the README. |
| `GET` | `/eval/review-time` | public | Median minutes from opening a finding to deciding it: the cost of a review. |
| `GET` | `/eval/retrieval` | public | Sathi app-guide retrieval: recall@1 and recall@3 with 95% Wilson CIs for keyword, vector and hybrid search, from eval/help_retrieval_results.json (empty until the eval has run). |
| `GET` | `/eval/models` | public | Status of the escalate-only Sathi intent classifier and the missed-dose risk model, from their evaluation files. |

## AI models

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/models` | public | The model chain per task (first answers, the rest are fallbacks), the user's choice, and what actually answered last. |
| `PUT` | `/models/preference` | reviewer |  |

## Demo

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `POST` | `/demo/reset` | public | Fresh demo household for the next judge: some findings confirmed for the family view, some pending for the reviewer queue. |

## Other

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| `GET` | `/questions` | reviewer |  |
| `POST` | `/questions/{qid}/reply` | reviewer |  |
| `GET` | `/ramadan/requests` | reviewer | Fasting reviews waiting for a pharmacist or doctor, oldest first. |
| `GET` | `/voice/{name}` | public | ElevenLabs audio of one fixed call prompt (public: the phone provider fetches it). |
| `GET` | `/push/key` | public | The VAPID public key the browser subscribes with; 404 when reminders are off. |
| `POST` | `/push/taken` | public | "Mark taken" on a reminder. |
| `GET` | `/ping` | public | Instant: no database, no AI, no files. |
| `GET` | `/ping/db` | public | One trivial query, once a day: a free Supabase project pauses after a week without activity. |
| `POST` | `/jobs/tick` | public | Runs all due work within ~20 s (free cron services stop waiting at 30). |
| `GET` | `/docs` | public | Swagger UI, on the demo API only. |
| `GET` | `/openapi.json` | public | The OpenAPI schema behind /docs, on the demo API only. |
| `GET` | `/docs-assets/{name}` | public | The two Swagger UI files, on the demo API only. |
