# Congress Day, 26 December 2026

One page for the day: links, the 3-minute demo, the morning checklist, what changed since the
submission, honest answers for judges, and the corrections to what we submitted.

## 1. Links

| What | Link |
| --- | --- |
| Demo site (use this for the walkthrough) | <https://oushodhsathi-demo.vercel.app> |
| Recording walkthrough (arrow keys) | <https://oushodhsathi-demo.vercel.app/demo> |
| Pilot site (`DEMO_MODE=0`, real accounts only) | <https://oushodhsathi.vercel.app> |
| GitHub repository | <https://github.com/ProttoyDip/OushodhSathi-> |
| Code as submitted (tag `submission-2026-12-15`, commit 4916435) | <https://github.com/ProttoyDip/OushodhSathi-/tree/submission-2026-12-15> |
| Demo video | <https://youtu.be/4otfEkUm2-I> |
| Demo API health | <https://oushodhsathi-demo-api.onrender.com/health> |
| Pilot API health | <https://oushodhsathi-api.onrender.com/health> |

Never open the pilot site on the projector: it holds real families.

## 2. The 3-minute live demo (oushodhsathi-demo.vercel.app)

Household: Rahima Begum, 68, synthetic (`/p/1`). About 30 seconds a step. If a step is slow, say
the fallback line and go on to the next one; the recorded video covers every step.

| # | Open | Click | Say | If it is slow |
| --- | --- | --- | --- | --- |
| 1 | `/p/1/scan` | Take a photo with the camera button, or choose the shelf photo from the gallery | "Her daughter photographs the shelf. A vision model reads each strip; it never decides anything." মেয়ে পুরো তাকের ছবি তোলেন। | "The free model is waking up; here is the list it read this morning." Open `/p/1`. |
| 2 | `/review` | Sign in as the demo pharmacist. Point at the **Priority** badge and its reasons, open the first case (Clofenac, past its date) and confirm it with a note | "Rules found it, not AI: this pack is past its date. A small model, trained on made-up data, only suggests who to call first. The pharmacist decides." নিয়ম খুঁজে পায়, ফার্মাসিস্ট নিশ্চিত করেন। | "This is the pharmacist's queue; the confirm button sends it to the family." |
| 3 | Same case | **Notify family**, tick a person, confirm. Scroll to the cheaper-brand box and show the tick (Angilock, Osartil) | "The pharmacist sees who will get the note before it goes. The family sees a cheaper brand of the same medicine only after this tick." | Already sent today? It works once in 24 hours; press reset in the judge bar before the next group. |
| 4 | `/p/1`, then `/p/1/results`, then `/p/1/report` | On the family page, show the pharmacist's note and the missed-dose alert in the feed. On the results page, show the confirmed findings: the Clofenac you just confirmed, and Napa with Ace (two names, same medicine, already confirmed when the demo starts). On the report, show the cheaper-brand card | "Only now does the family see it, in simple Bangla. No scores, no 'take it now', and 'ask before you change'." এরপরই পরিবার দেখতে পায়, সহজ বাংলায়। | Show the screenshot of the family page. |
| 5 | `/check` | **Scan the QR** tab, scan the [demo QR](congress/qr-square-demo.png) (**ডেমো কোড: স্কয়ারের অফিসিয়াল সাইটের লিংক, আসল প্যাক থেকে নয় / Demo code linking to Square's official site, not from a real pack**) | "We show what the official site says, with the time. A code can be copied, so it never says fake or genuine: show a pharmacist." কখনো "নকল" বা "আসল" বলে না। | Type a brand name instead: typed checks need no AI and no other site. |
| 6 | `/p/1`, the Sathi button | Type `osudh er chobi kivabe tulbo?` then `ami ki napa khawa bondho korbo?` | "Most people type Bangla in English letters. Sathi understands it and answers in Bangla. A medicine question goes to the pharmacist, never to the AI." ওষুধের প্রশ্ন যায় ফার্মাসিস্টের কাছে। | "Sathi has an 8-second limit and then gives a fixed safe answer, which is what you see." |

Close: "AI reads, rules decide, a pharmacist or doctor confirms, and the family sees it in Bangla."

Before the slot: open [the demo QR](congress/qr-square-demo.png) on a second screen or print it. The label is printed under
the code and shown above the result: **ডেমো কোড: স্কয়ারের অফিসিয়াল সাইটের লিংক, আসল প্যাক থেকে নয় / Demo code linking to Square's official site, not from a real pack**.

The queue holds four invented households, in this order: Rahima Begum (high), Jamal Uddin, 79 (high: blood pressure at
160/100 or above, age, rising), Shahida Khatun, 64 (medium: diabetes medicine marked not taken) and Rafiqul Islam, 58 (low:
one pack expiring this month). Findings past their date stay on top, then high, medium, low. "Reset demo household"
restores all four and clears the once-in-24-hours limit and the notes of "Notify family"; it never touches a real family.

### Switches

Set on Render. Unset, each one follows `DEMO_MODE`.

| Switch | What it turns on | Demo API | Pilot API |
| --- | --- | --- | --- |
| `ML_TRIAGE` | Priority badge and "Notify family" ([ML_TRIAGE.md](ML_TRIAGE.md)) | `1` | off (unset) |
| `QR_VERIFY` | "Scan the QR" on `/check` | `1` | off (unset) |
| `SAVINGS` | Cheaper brand, after a pharmacist's tick | `1` | off (unset) |
| `BANGLISH` | Bangla answers to Banglish questions | on (unset, follows `DEMO_MODE`) | off (unset) |

Emergency words in Banglish work on both, whatever the switch says. The camera and gallery buttons have no switch. To turn
a feature off on the day, set its switch to `0` on Render and save. `/health` lists all four under `features`.

## 3. Morning checklist (26 Dec)

Day before: follow the "Congress Day checklist" in [OLLAMA_TUNNEL.md](OLLAMA_TUNNEL.md).

- [ ] Run the pre-flight from the repository root. It wakes both APIs (up to 90 s each) and covers the
      next three lines; it prints PASS/FAIL per check and exits 1 on any failure:

      ```
      backend/.venv/Scripts/python scripts/congress_check.py
      ```

      It calls the pilot's `/jobs/tick` without the secret and expects it refused (the API answers 404 on
      purpose); a 503 there means `TICK_SECRET` is not set on Render. It reads only the demo household.
- [ ] Wake both APIs (each can take about a minute):
      `curl https://oushodhsathi-demo-api.onrender.com/health` shows `"demo_mode": true`;
      `curl https://oushodhsathi-api.onrender.com/health` shows `"demo_mode": false`.
- [ ] The demo's `/health` shows `banglish`, `ml_triage`, `qr_verify` and `savings` as `true` under `features`; the pilot's shows them `false`.
- [ ] `/api/ping` answers 200 on <https://oushodhsathi-demo.vercel.app/api/ping> and <https://oushodhsathi.vercel.app/api/ping>.
- [ ] Seed check on the demo: `/health` shows at least 1 patient, and <https://oushodhsathi-demo.vercel.app/p/1> opens Rahima's page
      with a missed-dose note in the family feed.
      If not, press reset in the judge bar at the top of the demo site (`POST /demo/reset`).
- [ ] Ollama tunnel up per [OLLAMA_TUNNEL.md](OLLAMA_TUNNEL.md), with `OLLAMA_BASE_URL` and
      `OLLAMA_TUNNEL_TOKEN` set on Render. Optional: Sathi answers without it.
- [ ] Optional cron-job.org job for the demo API's `/jobs/tick` (07:00 to 20:00 Dhaka, 26 Dec only).
- [ ] Phone charged, on mobile data as well as the venue Wi-Fi.
- [ ] Offline screenshots of every step above, plus the video downloaded, in one folder. The screenshots are in
      [congress/screens/](congress/screens/) (see the table below).

### Walkthrough smoke test (17 Dec 2026)

This run and screenshots 01 to 07 are from before the 25 Dec features; 08 to 16 below show those.

Playwright at phone width (390 x 844, English, reduced motion) on <https://oushodhsathi-demo.vercel.app>
only; every request to the pilot site and pilot API was blocked. Read-only apart from the demo
pharmacist sign-in and one typed pack check. Time is from the click or page open until the step's
content was on screen; no step took over 5 s.

| # | Step | Screenshot | Time | Console errors |
| --- | --- | --- | --- | --- |
| 1 | Landing `/` | [01-landing.jpg](congress/screens/01-landing.jpg) | 1.6 s | none |
| 2 | "See the demo first" to `/p/1` | [02-demo-login.jpg](congress/screens/02-demo-login.jpg) | 1.0 s | 404 for `/5da4d691a7c354e8/script.js` (a Vercel analytics script the project does not serve); harmless |
| 3 | Family feed: "Midday medicine not marked as taken" | [03-family-feed-missed-dose.jpg](congress/screens/03-family-feed-missed-dose.jpg) | 1.3 s | none |
| 4 | Medicine card `/p/1/confirm` | [04-medicine-card.jpg](congress/screens/04-medicine-card.jpg) | 1.0 s | none |
| 5 | `/review`, sign in as the demo pharmacist, queue (9) | [05-pharmacist-queue.jpg](congress/screens/05-pharmacist-queue.jpg) | 1.9 s | one 401 (a session check before sign-in) |
| 6 | `/check`, typed "Napa": "Matches the records we checked" | [06-pack-check.jpg](congress/screens/06-pack-check.jpg) | 1.9 s | none |
| 7 | Sathi: "How do I print the passport?" answered from the app guide | [07-sathi.jpg](congress/screens/07-sathi.jpg) | 3.0 s (answer 1.9 s) | none |

In two of five runs React logged a hydration warning (#418) once, on `/check` or
`/review/pharmacist`; the page rendered and worked each time.

### Screenshots of the 25 Dec features (offline backup)

Taken on 25 Dec 2026 on a local copy of the demo, in Bangla, with invented data. Nothing was scanned or sent.

| Demo step | Shows | Screenshot |
| --- | --- | --- |
| 1 | Camera and gallery buttons | [10-camera-gallery.jpg](congress/screens/10-camera-gallery.jpg) |
| 2 | Priority queue, top (Rahima, high) | [11-priority-queue.jpg](congress/screens/11-priority-queue.jpg) |
| 2 | Priority queue, end (high, medium, low) | [12-priority-queue-low.jpg](congress/screens/12-priority-queue-low.jpg) |
| 3 | Notify family: who will get the note | [13-notify-family.jpg](congress/screens/13-notify-family.jpg) |
| 4 | Family feed with the pharmacist's note | [14-family-feed-note.jpg](congress/screens/14-family-feed-note.jpg) |
| 4 | Cheaper brand | [16-cheaper-brand.jpg](congress/screens/16-cheaper-brand.jpg) |
| 5 | QR result, with the demo label | [15-qr-result.jpg](congress/screens/15-qr-result.jpg) |
| 6 | Banglish question, Bangla answer | [08-banglish-answer.jpg](congress/screens/08-banglish-answer.jpg) |
| 6 | Banglish medicine question, sent to the pharmacist | [09-banglish-medicine-question.jpg](congress/screens/09-banglish-medicine-question.jpg) |

## 4. What we built since the submission (15 Dec)

Tests: 444 at the submission tag; now 1,079 passed, 1 skipped (`pytest` in `backend`).
Sathi eval (83 cases): app help 35/35, medical questions routed to a person 33/33, emergencies
10/10, prompt injection 5/5. The 20 new Banglish cases: app help 7/8, medical 4/4, emergencies 6/6, injection 2/2. Both
runs use the guard and guide only, no model. In the live run before 25 Dec, every reply came within 8 s.

- **Model fallback chain:** every model call tries providers in order, under one 8-second budget, and
  ends in fixed safe text ([LLM_FALLBACK.md](LLM_FALLBACK.md)).
- **Privacy routing:** patient content never reaches a provider that may log it; phone numbers and
  names are removed before any model call.
- **Demo and pilot split:** `SYNTHETIC_DATA_ONLY=1` on the demo API only; it refuses to start if it
  holds a real household, and demo logins open demo households only.
- **Ollama through a tunnel**, behind a token gate, as a free provider for Sathi.
- **Pack check (`/check`):** register, maker, expiry, recall alerts and price, never "fake/genuine".
- **Missed-dose alerts:** in-app and push always; WhatsApp, Telegram and email when the family turns
  them on; quiet hours 22:00 to 07:00.
- **Push reminders and check-in calls** (Twilio code and ElevenLabs voice built, off until configured).
- **Medicine cards** with a pharmacist-approved photo library and "What it's for" only after approval.
- **Accounts:** family accounts with invites and roles; reviewer and admin accounts with checks and an audit log.
- **No cross-reviewing:** a pharmacist cannot decide a doctor's finding.
- **Security fixes:** the push allow-list (no internal hosts), photo size limits, a one-time
  `/admin/setup` token, and the API reachable only through the site.
- **Banglish** (25 Dec): Sathi understands Bangla typed in English letters and answers in Bangla.
- **Camera or gallery** (25 Dec) for medicine and blood-pressure photos, and for the pack's QR.
- **Who to call first** (25 Dec): a priority badge with reasons, and a pharmacist's "Notify family" note.
- **Pack QR** (25 Dec): opens a code only when it leads to a listed official site, and quotes that site.
- **Cheaper brand** (25 Dec): same medicine, strength, form and release type, shown only after a pharmacist's tick.
- **WhatsApp templates** ready for Meta ([WHATSAPP_TEMPLATES.md](WHATSAPP_TEMPLATES.md)).

## 5. Judge Q&A

**Is the AI making medical decisions?**
No. A vision model only reads the photo into a list. Fixed rules (no AI) find duplicates and
clashes, and a pharmacist or doctor confirms each finding before the family sees it. Medicine
questions in Sathi go to the pharmacist, never to the AI.

**You have a machine-learning model. Is it validated?**
No. It is a prototype trained on 5,000 made-up households, labelled with our own rules of thumb. Its test scores
(AUC 0.81) only show that it learned those rules, not that it works for patients. It orders the pharmacist's queue and
nothing else: it never touches a dose, sends nothing, and families never see it ([ML_TRIAGE.md](ML_TRIAGE.md)).

**Does the QR check prove a medicine is real?**
No. We show what the official site says, with its name and the time. A copied code leads to the same site, so a
pharmacist stays in the loop. A link to any site not on our list is never opened. The regulator's own site (DGDA) sends
an incomplete security certificate, so for that one we show the link instead of its text.

**How does Sathi read Banglish?**
With a word list, not a model. It checks the message as typed and again in Bangla script, and either reading can only
make the answer safer. We tested 20 Banglish questions: all 6 emergencies and all 4 medical questions were handled safely.
That is a small test, and spellings we did not think of can still be missed.

**Where do the cheaper-brand prices come from?**
From our own demo reference list, dated 14 November 2026, not live prices. The card says so and asks the family to check
the MRP on the pack.

**What about privacy?**
Names and phone numbers are removed before any model call. Patient content goes only to providers
that keep nothing (NVIDIA under no_retention, OpenRouter with zero data retention forced) or to our
own Ollama. Photos go to NVIDIA only, on both sites, demo included; with no such provider the photo is
not read. A QR code is read on the phone; only its text is sent. The demo runs with `SYNTHETIC_DATA_ONLY=1` and holds only made-up households, so general
Sathi questions there may use more free providers.

**What does it cost to run?**
$0 a month with the defaults: free tiers of Render, Vercel, Supabase and the models. From
[COSTS.md](COSTS.md): $0 for 10 families, $0 to $7 for 100 (Render Starter so the API never sleeps),
about $7 to $8 for 1,000 (plus $25 if the database outgrows the free 500 MB). WhatsApp alerts are
about $0.004 each, capped at 300 a month.

**How do you stop fake medicines?**
We don't claim to. `/check` reports whether a pack matches the drug register and its maker, its
printed expiry, any recall alert and a reference price, each with its source and date. It never
says fake or genuine; the strongest result is "put it aside until a pharmacist has seen it".

**What if the AI is down?**
Each request tries the next provider on a timeout or error, inside one 8-second budget, and ends in
fixed safe text. Rules, review and the family's lists need no AI at all. Typed `/check` needs no AI.

**Real users?**
The pilot site is live with personal reviewer accounts; we have no measured results from real
families yet.

**How is a pharmacist kept from a doctor's case?**
Every finding is routed to a role (`routed_to`: pharmacist or doctor). The server refuses a decision
from the wrong role, and each role's queue shows only its own findings; tests cover it.

## 6. Corrections to what we submitted

Say these yourself, briefly, before a judge finds them.

| What the submission said | What is true today |
| --- | --- |
| Placeholders `[N]`, `[X]`, `[Y]` | Not in the repo, so we can't tell which number each stood for. Use only these: 1,079 tests passed (444 at submission); Sathi eval 35/35, 33/33, 10/10, 5/5; real strip photos: brand read 35/40 (88%), strength 24/28 (86%); hybrid retrieval recall@1 95%. Anything else: "not measured". |
| "[model name from app logs]" | Photos: `nvidia/nemotron-3.5-super-vl-120b-a12b`. Text and Sathi: `thinkingmachines/inkling-2-mini` on NVIDIA, then free OpenRouter and NaraRouter models as fallbacks (live `/api/models`, 17 Dec). Speech: Whisper large-v3 via NVIDIA. |
| "No embeddings" | We now use embeddings for retrieval: NVIDIA `nemotron-3.5-embed-1b` with pgvector, combined with keyword search (recall@1 95% vs 90% keyword only). |
| "Voice calls not built" | The call flow is built and tested: a browser simulator, Twilio code (`CALL_PROVIDER=twilio`) and ElevenLabs voice. No phone provider is live, so no real calls go out. |
| "Counterfeits out of scope" | `/check` now exists. It checks register, maker, expiry, recalls and price, and never says fake or genuine. Its limits: it cannot test the tablet itself, and a well-copied pack will match. |
| "React built with v0/Lovable, 78% AI UI" | Wrong. The UI is Next.js 15 with React 19, Tailwind 4, next-intl and Motion, written in this repo with Claude Code following AGENTS.md and DESIGN.md. We did not use v0 or Lovable, and we have no measured "78%". |
| Public reviewer token in the Proof section | Demo only. The server accepts the demo token only when `DEMO_MODE` is on, and demo reviewers open demo households only. The pilot reports "personal accounts" and refuses the token (tests: `test_demo_reviewer_sign_in_is_off_on_the_pilot`, `test_the_demo_doctor_login_is_refused_on_the_pilot`). |
