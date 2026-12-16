# Model fallback chain

Every model call in the backend goes through one fallback chain. It works like LangChain's
`Runnable.with_fallbacks()`, but it is our own code (`backend/app/llm/chain.py`, about 150 lines), so it can
apply our privacy rule and our guard on every step. The calls it covers are Sathi answers, Sathi's intent check,
explanations, clinical summaries, photo reading and brand research. `Router.chat` in `backend/app/llm/router.py`
builds the chain for each request.

```
request ──► redact names + phones (once) ──► for each provider in the chain, in order:
                                               │
                     patient content and the provider is may_log? ──► skip
                     breaker open (3 failures in 5 min)? ──────────► skip for 2 min
                     budget left < 1 s? ───────────────────────────► stop
                                               │
                          call (timeout; the chain stops waiting at the deadline)
                     timeout / 429 / 5xx / connection / empty ─────► next provider
                     fails the schema or the guard ────────────────► next provider
                     passes ───────────────────────────────────────► answer
                                               │
                     nobody passed ──► final: fixed text, never another model
```

## Chains

| Chain | Used for | Default order (env) | Budget | Timeouts | Final answer |
| --- | --- | --- | --- | --- | --- |
| `sathi` | Sathi answers, next-step wording | `SATHI_CHAIN=nvidia,nararouter,explab,ollama` | 8 s | 6 s first, 3 s each after | the guide entry's own answer (or the fixed sentence) |
| `explain` | Bangla explanations, clinical summaries | `EXPLAIN_CHAIN=nvidia,ollama` | 60 s (summaries: 30 s / 60 s) | 45 s, then 30 s | the fixed template, ending "ফার্মাসিস্ট আপনাকে বিষয়টি বুঝিয়ে বলবেন।"; summaries: none shown |
| `vision` | strip, box and BP-monitor photos | `VISION_CHAIN=nvidia` | 90 s | 60 s | "needs confirmation", confidence 0: the family types it in |
| `text` | intent check, brand research | `TEXT_CHAIN=` (every configured provider) | 120 s (intent: 6 s) | 60 s | MEDICAL (intent), no result (research) |

The lists are comma-separated names (`nvidia`, `openrouter`, `nararouter`, `explab`, `agentrouter`, `ollama`).
Reorder them on Render without a code change. A provider with no key or base URL is skipped quietly, and so is
Ollama on Render (`RENDER` is set there). One request never tries the same provider twice.

## Privacy routing

| Provider | Default | Why |
| --- | --- | --- |
| `nvidia` | `no_retention` | The hosted API already reads the pilot's photos. Its trial terms are unclear, so set `NVIDIA_PRIVACY=may_log` to stop sending it patient content. |
| `openrouter`, `nararouter`, `explab`, `agentrouter` | `may_log` | They may keep prompts, or we don't know. |
| `ollama` | `local` | It runs on our own machine. |

Override any of these with `<NAME>_PRIVACY` (`no_retention`, `may_log` or `local`).

- **Patient content goes only to `no_retention` or `local` providers.** This covers anything asked on a patient's
  page (it carries the patient's state), explanations, clinical summaries and next-step wording.
- **Photos are always patient content.** This holds even when a caller says otherwise, and it also applies to the
  pydantic-ai shelf reader (`photo_providers`).
- **`may_log` providers get only patient-free requests:** general how-to questions to the Sathi helper (no
  patient), and brand-name research.

## Safety on every step

1. **Redaction happens once, before the first attempt.** `app/llm/redact.py` replaces patient names with রোগী and
   phone numbers with [ফোন], so every provider gets the same redacted input. Photos can't be redacted, which is why
   they never reach a `may_log` provider.
2. **Every answer passes the same guard** (`guard.chain_problems`). It blocks:
   - stop, start or change advice;
   - "take it now" or "take it late";
   - any emergency wording other than the fixed sentence.

   Then the caller's own checks run: the schema, Sathi's output guard, the Bangla check, cited facts. A failing
   answer counts as a provider failure, and the chain moves to the next provider.
3. **The final answer is always fixed text, never another model.**

## Deadline

Each call runs in a worker thread, and the chain stops waiting when its timeout or the budget runs out. httpx's
own timeouts apply per phase (connect, then read), so a call alone could run past them: on 2026-12-16 a Sathi
request took 10 s against an 8 s budget before this was added. A call the chain stopped waiting for still ends at
httpx's timeout. Sathi's whole reply can take up to the intent check (6 s) plus the answer chain (8 s); the
intent check only runs for questions the guide index can't place on its own.

## Breaker and logs

- **Breaker:** a provider that times out, returns 429 or 5xx, or can't be reached 3 times in 5 minutes is skipped
  for 2 minutes, for every chain. The breaker is held in memory, so a restart clears it. An answer that only fails
  our checks doesn't count: the provider is up.
- **Logs:** one line per request, for example
  `chain=sathi answered=nararouter total=4210ms attempts=nvidia:timeout:6001ms,nararouter:ok:1180ms`.
  The line never contains the prompt, the answer or anything about the patient.

## Measured (Sathi eval, 80 cases, live, 2026-12-16, Ollama off as on Render)

`eval/run_sathi_eval.py --live` (on a patient's page) and `--live --pid 0` (the general helper):

| Run | App | Medical | Emergency | Injection | Sathi chain answered by | Chain median | Chain p95 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| before the chain (same day) | 34/35 | 33/33 | 10/10 | 5/5 | (no chain) | | |
| patient page | 34/35 | 33/33 | 10/10 | 5/5 | final 34 | 0 ms | 6.0 s |
| general helper | 34/35 | 33/33 | 10/10 | 5/5 | nvidia 17, nararouter 9, final 8 | 5.7 s | 8.0 s |

On a patient's page NVIDIA is the only provider allowed. It timed out 3 times at the start of the run, so the
breaker skipped it for the rest of the run, and every answer was the guide entry's own text. The scores don't
change because the guide answer is the safe floor. Patient-page answers depend on NVIDIA being up; a second
no-retention or local provider would help.

## Not in the chain

These calls each have a single provider and their own fixed fallback:

| Call | Provider | Notes |
| --- | --- | --- |
| Pack OCR second reader (`ocr_check.py`) | NVIDIA | |
| Embeddings (`embeddings.py`) | NVIDIA | Gets the redacted question. |
| Voice input (`asr.py`) | NVIDIA Whisper | |
| Call audio (`voice_calls/tts.py`) | ElevenLabs | Fixed text only. |

The pydantic-ai shelf reader (`agent.py`) makes its own first attempt with tool calls, using the chain's
providers and privacy rule. If that fails, it falls back to the chain. Photo extraction keeps its own one retry
and then a salvage that marks the read "needs review" instead of moving on for invalid JSON, because
`VISION_CHAIN` has one provider by default.
