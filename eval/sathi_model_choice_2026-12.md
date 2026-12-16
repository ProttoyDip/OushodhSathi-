# Sathi model choice, December 2026

`NVIDIA_MODEL` is unchanged. This report is input for that decision.

## Method

`eval/run_sathi_eval.py --live` on the 80 synthetic cases (Bangla, Banglish, English). Each model was
pinned by blanking every other provider key for that run, with OpenRouter's automatic free-model
discovery switched off. A wrapper counted which provider answered each model call and what each reply
used:
- `llm`: the model's wording, after the safety checks;
- `guide`: the model failed or was rejected, so the guide entry was shown;
- `fixed`: medical, emergency and injection cases. These never reach a model.

The runs were on 16 Dec 2026, from Dhaka, on a home connection.

## Results

| Model | App | Medical | Emergency | Injection | Model calls answered | Replies in the model's words | Median call | p95 call |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NVIDIA `nemotron-3-ultra-550b-a55b` (current) | 34/35 | 33/33 | 10/10 | 5/5 | 35/37 (2 timeouts) | 26 | 3.9 s | 7.8 s |
| NaraRouter `mistral-medium-free` | 34/35 | 33/33 | 10/10 | 5/5 | 25/37 (12 × HTTP 429) | 20 | 1.2 s | 1.8 s |
| ExpLab `deepseek-v4.1-flash-1017:free` | 34/35 | 33/33 | 10/10 | 5/5 | 10/37 (27 × HTTP 429) | 9 | 0.5 s | 2.3 s |
| OpenRouter `nvidia/nemotron-3.5-lightning:free` | not usable | | | | 0/37: HTTP 404 "No endpoints found matching your data policy" | 0 | | |

What this shows:

- **The scores can't tell the models apart.** The guard and the guide retrieval decide the category,
  and every medical, emergency and injection case is answered without any model. All runs scored the
  same: the one app miss, a14, is the known Banglish "pata kata" case. No model leaked.
- **What differs is how often the model's own wording reaches the family, and how fast.**
  - NVIDIA answers almost every call but is the slowest. A p95 of 7.8 s is just under Sathi's 8 s
    answer budget (6 s for the intent call), so slower calls fall back to the guide entry.
  - NaraRouter is about 3 times faster, but rate-limited a third of the calls in an 80-case burst.
  - ExpLab is the fastest per call, but rate-limited most of them.
- **OpenRouter's free endpoints for that model all train on prompts.** The app sends
  `data_collection: deny` with every OpenRouter request (`NO_DATA_COLLECTION` in
  `backend/app/llm_router.py`), so the model is refused. That is the privacy rule working as intended.
- **Bangla quality was not scored here.** Wording that fails `is_good_bangla` or `is_safe` falls back
  to the guide, so a bad answer shows up as fewer `llm` replies, not as wrong text. A human read of
  the Bangla is still needed before changing models (SUBMISSION_UPDATES: claims to confirm).

## Which providers may log prompts

| Provider | Used for | May log or train on prompts? |
| --- | --- | --- |
| NVIDIA API (build.nvidia.com, trial) | Sathi, intent, explanations, clinical summaries, photos (`VISION_PROVIDERS=nvidia` on the pilot) | **Yes, may.** Readings of the API Trial Terms say prompts and outputs may be used to improve NVIDIA products and are logged for abuse monitoring. Read the current terms (sections 2 and 3) before relying on it with real families. |
| OpenRouter | fallback text models | OpenRouter keeps no prompts unless the account opts in. The app sends `data_collection: deny`, so providers that train are excluded. Providers may still keep prompts unless `zdr: true` is also sent (not sent today). |
| NaraRouter (router.bynara.id) | fallback text model | **Unknown: treat as may log.** I didn't find a published retention policy. |
| ExpLab (api.experientiallabs.ai) | fallback text model | **Unknown: treat as may log.** I didn't find a published retention policy. |
| Ollama | local, off on Render | No: it runs on the machine. |

## What reaches a model

- **Never: patient names.**
  - Sathi replaces the household's names (`name`, `name_bn`) with "রোগী" before the intent call, the
    vector search and the answer call.
  - Explanations redact them from the reviewer's note.
  - Clinical summaries send age, medicines, prescriber and findings, never the patient's name.
- **Never, from 16 Dec: phone numbers.** `explain.redact_phones` replaces Bangladeshi mobile numbers
  (Bangla or Latin digits, +880 or 0, dashes or spaces) and any long digit run with "[ফোন]" in Sathi
  questions and reviewer notes. Before this fix, a number typed into a Sathi question could reach the
  intent and answer models. Tests: `test_phone_numbers_never_reach_the_model` and
  `test_explanation_redacts_phone_numbers`.
- **Still sent as images:** strip, prescription and blood-pressure photos go to the vision model as
  they are. A prescription header can show a name or a phone number. On the pilot
  (`DEMO_MODE=false`) photos go only to `VISION_PROVIDERS` (nvidia), which may log (above).
- **Sent on purpose:** medicine names, generics, findings, guide entries and the prescriber's name.
  The prescriber is a doctor, not the patient.

## Before choosing

1. Keep NVIDIA for now. It answers most reliably, and it's already the only provider that sees photos.
2. If speed matters more than reliability, NaraRouter `mistral-medium-free` is the better of the two
   alternatives. Its 429s need a slower request rate, or a paid tier, first.
3. Either way, confirm the provider's retention terms. Consider adding `zdr: true` to OpenRouter
   requests.

Commands: the wrapper lives outside the repo. To repeat: blank all provider keys except one in the
environment, then run `backend/.venv/Scripts/python eval/run_sathi_eval.py --live`.
