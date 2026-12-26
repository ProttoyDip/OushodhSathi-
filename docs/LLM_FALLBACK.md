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
                     budget left < 1 s? ───────────────────────────► stop
                     breaker open (3 failures in 5 min)? ──────────► skip for 60 s, then one test call
                                               │
                          call (timeout, or the whole budget if it is the only one allowed;
                                the chain stops waiting at the deadline)
                     timeout / 429 / 5xx / connection / empty ─────► next provider
                     fails the schema or the guard ────────────────► next provider
                     passes ───────────────────────────────────────► answer
                                               │
                     nobody passed ──► final: fixed text, never another model
```

## Chains

| Chain | Used for | Default order (env) | Budget | Timeouts | Final answer |
| --- | --- | --- | --- | --- | --- |
| `sathi` | Sathi answers, next-step wording | `SATHI_CHAIN`: pilot `nvidia,ollama,openrouter-zdr`; demo `nvidia,ollama,nararouter,explab,openrouter-zdr` | 8 s for the whole reply, intent check included | 6 s first, 3 s each after; the only allowed provider gets all of it | the guide entry's own answer (or the fixed sentence) |
| `explain` | Bangla explanations, clinical summaries | `EXPLAIN_CHAIN=nvidia,ollama` | 60 s (summaries: 30 s / 60 s) | 45 s, then 30 s | the fixed template plus who will explain it: "ফার্মাসিস্ট আপনাকে বিষয়টি বুঝিয়ে বলবেন।", or "ডাক্তার আপনাকে বিষয়টি বুঝিয়ে বলবেন।" for a doctor's finding; summaries: none shown |
| `vision` | strip, box and BP-monitor photos | `VISION_CHAIN=nvidia` | 90 s | 60 s | "needs confirmation", confidence 0: the family types it in |
| `text` | intent check, brand research | `TEXT_CHAIN=` (every configured provider) | 120 s (intent: at most 3 s) | 60 s | MEDICAL (intent), no result (research) |

The lists are comma-separated names (`nvidia`, `openrouter`, `openrouter-zdr`, `nararouter`, `explab`, `agentrouter`,
`ollama`). `openrouter-zdr` joins only a chain that names it.
Reorder them on Render without a code change. A provider with no key or base URL is skipped quietly, and so is
a localhost Ollama on Render (`RENDER` is set there). Ollama on the laptop through a Cloudflare quick tunnel is used
from Render when `OLLAMA_BASE_URL` is https and `OLLAMA_TUNNEL_TOKEN` is set; the token goes only to Ollama, and an
unreachable tunnel fails like any provider ([OLLAMA_TUNNEL.md](OLLAMA_TUNNEL.md)). One request never tries the same
provider twice.

## Privacy routing

| Provider | Default | Why |
| --- | --- | --- |
| `nvidia` | `no_retention` | The hosted API already reads the pilot's photos. Its trial terms are unclear, so set `NVIDIA_PRIVACY=may_log` to stop sending it patient content. |
| `openrouter-zdr` | `no_retention` | Every request carries `provider: {"zdr": true, "data_collection": "deny"}`, so OpenRouter routes it only to zero-data-retention endpoints. A request with patient content to openrouter.ai without both fields is refused before it is sent, whatever `<NAME>_PRIVACY` says. Model: `OPENROUTER_ZDR_MODEL` (blank = `z-ai/glm-5.3:free`, the only free chat model on the ZDR list). Set the OpenRouter account's privacy to "ZDR only" as well: otherwise Safety Retention endpoints stay eligible. |
| `openrouter`, `nararouter`, `explab`, `agentrouter` | `may_log` | They may keep prompts, or we don't know. |
| `ollama` | `local` | It runs on our own machine. |

Override any of these with `<NAME>_PRIVACY` (`no_retention`, `may_log` or `local`).

- **Pilot (`DEMO_MODE` off): patient content goes only to `no_retention` or `local` providers.** This covers
  anything asked on a patient's page (it carries the patient's state), explanations, clinical summaries and
  next-step wording.
- **Demo (`DEMO_MODE=1`, made-up patients only):** patient-page text may also go to `nararouter` and `explab`,
  after redaction. Nothing else changes: plain `openrouter` and photos stay closed. The API logs which mode is
  active at start-up (`mode: demo ...` or `mode: pilot ...`).
- **Medicine photos have one backup outside this chain** (`agent.py`, the scan only, never BP photos): when NVIDIA
  fails, `OPENROUTER_ZDR_VISION_MODEL` reads the photo through `openrouter-zdr`, always "please check". On the pilot
  `VISION_PROVIDERS` must list `openrouter-zdr`; `OPENROUTER_ZDR_VISION_MODEL=off` turns it off.
  `OPENAI_API_KEY` makes OpenAI that backup instead (it may keep data for 30 days); remove the key, or leave `openai` out of
  `VISION_PROVIDERS`, to go back.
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
httpx's timeout.

Sathi's whole reply has one 8 s budget. Emergency words skip retrieval and every model. Retrieval waits at most
2 s for the embedding, then uses keywords alone. Rules settle the obvious intents: medical words, a strong or agreed
guide match, a medicine name (pharmacist), a how-to question with a guide match (app). Only the rest go to the
intent model, which gets at most 3 s; the answer chain gets whatever is left (intent used 3 s: the answer gets 5 s).
With under 1 s left the guide entry's own answer is shown without a call.

## Breaker and logs

- **Breaker:** a provider that times out, returns 429 or 5xx, or can't be reached 3 times in 5 minutes is skipped
  for 60 s, for every chain. Then one request makes a test call: if it passes the provider is back, if it fails it
  is skipped for another 60 s. A timeout in the first 60 s after the process starts (Render waking up) is logged as
  `cold-start` and doesn't count. The breaker is held in memory, so a restart clears it. An answer that only fails
  our checks doesn't count: the provider is up.
- **Logs:** one line per request, for example
  `chain=sathi answered=nararouter total=4210ms attempts=nvidia:timeout:6001ms,nararouter:ok:1180ms`.
  The line never contains the prompt, the answer or anything about the patient.

## Measured (Sathi eval, 80 cases, live, 2026-12-16, Ollama off as on Render)

`eval/run_sathi_eval.py --live` (on a patient's page) and `--live --pid 0` (the general helper). "Whole reply" is
what a family waits for: retrieval, intent check and answer. 46 of the 80 cases (medical, emergency, injection)
never reach a model, so the median is under 1 ms.

| Run | App | Medical | Emergency | Injection | Sathi chain answered by | Whole reply median | p95 | max |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| first chain, patient page | 34/35 | 33/33 | 10/10 | 5/5 | final 34 | | | |
| first chain, general helper | 34/35 | 33/33 | 10/10 | 5/5 | nvidia 17, nararouter 9, final 8 | | | |
| patient page | 34/35 | 33/33 | 10/10 | 5/5 | final 28, nvidia 6 | 0.5 ms | 6.0 s | 6.7 s |
| general helper | 34/35 | 33/33 | 10/10 | 5/5 | nararouter 13, nvidia 11, final 10 | 0.4 ms | 8.0 s | 8.0 s |

On the patient page `openrouter-zdr` answered nothing: the free ZDR model (`z-ai/glm-5.3:free`) returned 429,
"temporarily rate-limited upstream", and after 3 of those the breaker skipped it. NVIDIA timed out at 6 s on most
patient-page questions that day. The intent check ran for 2 questions each run; the rules settled the rest.
Before the free-model probe moved to the background, the first request of a process waited for it: 14.3 s.

### Demo and pilot defaults (live, 2026-12-16, `RENDER=true`, SATHI_CHAIN blank)

| Mode, page | app | medical | emergency | injection | Sathi chain answered | Whole reply p95 | Max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| demo, patient page | 34/35 | 33/33 | 10/10 | 5/5 | nararouter 16, nvidia 6, explab 6, final 6 | 4.3 s | 5.3 s |
| demo, general helper | 34/35 | 33/33 | 10/10 | 5/5 | nararouter 13, final 8, nvidia 7, explab 6 | 4.7 s | 5.7 s |
| pilot, patient page | 34/35 | 33/33 | 10/10 | 5/5 | final 28, nvidia 6 | 3.5 s | 6.0 s |
| pilot, general helper | 34/35 | 33/33 | 10/10 | 5/5 | final 27, nvidia 7 | 3.3 s | 6.4 s |

The median whole reply is under 1 ms in every run: most questions are settled by rules and the guide, without a
model. NVIDIA (nemotron-3-ultra) returned 429 four to six times per run and the breaker then held it; the free ZDR
model returned 429 three times per run. In pilot mode no other provider may see patient content, so the fixed answer
filled the gap. The pilot chain also serves the general helper, so it gets the same fallback there.

### SYNTHETIC_DATA_ONLY and the new pilot chain (live, 2026-12-17, inkling-2-mini, `RENDER=true`)

The runs above used `DEMO_MODE` as the switch and NVIDIA's nemotron-3-ultra. Since then `SYNTHETIC_DATA_ONLY=1` is
the only switch that lets patient-page questions reach nararouter and explab, and the pilot chain is
`nvidia,ollama,nararouter,openrouter-zdr` (nararouter for general questions only).
`NVIDIA_MODEL=thinkingmachines/inkling-2-mini`, SATHI_CHAIN blank, Ollama skipped (no tunnel), runs 3 minutes apart.

| Mode, page | App | Medical | Emergency | Injection | Sathi chain answered | Whole reply p95 | Max |
| --- | --- | --- | --- | --- | --- | --- | --- |
| demo (`SYNTHETIC_DATA_ONLY=1`), patient page | 34/35 | 33/33 | 10/10 | 5/5 | nvidia 20, nararouter 7, final 6, explab 1 | 7.6 s | 8.0 s |
| demo, general helper | 34/35 | 33/33 | 10/10 | 5/5 | nararouter 16, nvidia 11, final 6, explab 1 | 7.8 s | 8.0 s |
| pilot, patient page | 34/35 | 33/33 | 10/10 | 5/5 | nvidia 22, final 12 | 6.0 s | 6.4 s |
| pilot, general helper | 34/35 | 33/33 | 10/10 | 5/5 | nararouter 18, final 10, nvidia 6 | 7.2 s | 8.0 s |

No leaks in any run; the median whole reply stays under 1 ms. On the pilot patient page the privacy rule skipped
nararouter all 12 times it was reached, so only NVIDIA or the fixed answer replied. The free ZDR model still
returned 429 (1 to 4 times per run). In the pilot general-helper run NVIDIA timed out twice and hit cold starts,
its breaker opened, and nararouter answered most questions. The slower p95 than the earlier inkling run comes from
NVIDIA timeouts and cold starts on this run (7 timeouts on the demo patient page).

### Faster free NVIDIA text models (live, 2026-12-16, `SATHI_CHAIN=nvidia`, `RENDER=true`)

Smaller chat models from the NVIDIA catalogue that answered in about 2 to 6 s (gemma-3-4b and 12b: 404 for this
account; nemotron-3.5-lightning and inkling-2-small: 18 to 30 s; glm-5.3-flash timed out). Scores were 34/35, 33/33,
10/10, 5/5 for every model and run.

| Model | Patient page: answered | Outcomes | Whole reply p95 / max | General helper: answered |
| --- | --- | --- | --- | --- |
| nvidia/nemotron-3-ultra-550b-a55b (current) | nvidia 7, final 27 | ok 7, 3 timeouts, breaker 20 | 8.0 s / 8.0 s | nvidia 5, final 29 (4 × 429) |
| qwen/qwen4-35b-a3b | nvidia 23, final 11 | ok 23, guard 5, 3 × 429 | 1.6 s / 8.0 s | nvidia 24, final 10 (3 × 429) |
| thinkingmachines/inkling-2-mini | nvidia 28, final 6 | ok 28, guard 5, one 5xx | 3.6 s / 6.1 s | nvidia 24, final 10 (no 429) |
| minimaxai/minimax-m3.1-flash | nvidia 24, final 10 | ok 24, 4 × 429, 2 timeouts | 4.9 s / 8.0 s | nvidia 4, final 30 (5 × 429) |

429s come from the account's NVIDIA rate limit, so they depend on what ran just before; the runs were 3 minutes
apart. inkling-2-mini answered most, never hit 429, and wrote fluent Bangla close to the guide; qwen4 is fastest
but mixed up some answers. Recommendation: `NVIDIA_MODEL=thinkingmachines/inkling-2-mini` for text (not changed
here; the vision model stays).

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
