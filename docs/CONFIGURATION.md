# Configuration

Every setting the API reads, generated from [`backend/.env.example`](../backend/.env.example) by [`backend/scripts/gen_docs.py`](../backend/scripts/gen_docs.py); do not edit by hand.

Put values in `backend/.env` locally (never commit it) and in the Render environment when hosted. With nothing set, everything still runs: `DEMO_MODE=true`, SQLite, fixed templates instead of model wording, keyword search instead of vectors, and simulators for the check-in call and the WhatsApp message.
Settings marked **secret** are keys or tokens: keep them out of the repository, chats and screenshots.

## AI providers

| Setting | Default | What it does |
| --- | --- | --- |
| `NVIDIA_API_KEY` (secret) | unset | NVIDIA API catalog key (nvapi-...), tried first |
| `NVIDIA_MODEL` | unset | e.g. nvidia/nemotron-3-ultra-550b-a55b (lookup + Bangla) |
| `NVIDIA_VISION_MODEL` | unset | e.g. nvidia/nemotron-3.5-super-vl-120b-a12b (photos) |
| `NVIDIA_BASE_URL` | unset | blank = https://integrate.api.nvidia.com/v1 |
| `NVIDIA_ASR_FUNCTION_ID` | unset | Whisper large-v3 on build.nvidia.com: copy the function-id from https://build.nvidia.com/openai/whisper-large-v3/api (blank = voice uses the browser) |
| `NVIDIA_ASR_SERVER` | unset | blank = grpc.nvcf.nvidia.com:443 (the hosted Riva gRPC endpoint) |
| `OPENROUTER_API_KEY` (secret) | unset |  |
| `OPENROUTER_VISION_MODEL` | unset | photos only if OPENROUTER_PRIVACY=no_retention; plain OpenRouter may log, so never |
| `OPENROUTER_TEXT_MODEL` | unset | blank = auto-pick a free text model |
| `OPENROUTER_ZDR_MODEL` | unset | openrouter-zdr (zero data retention forced): blank = z-ai/glm-5.3:free |
| `OPENROUTER_ZDR_VISION_MODEL` | unset | medicine photos when NVIDIA fails, zero data retention forced: blank = openai/gpt-6-luna; off = never |
| `NARAROUTER_BASE_URL` | unset | e.g. https://router.bynara.id/v1 |
| `NARAROUTER_API_KEY` (secret) | unset |  |
| `NARAROUTER_MODEL` | unset |  |
| `NARAROUTER_VISION_MODEL` | unset | optional: model for photos; "none" = text-only, skip for photos |
| `EXPLAB_BASE_URL` | unset | e.g. https://api.experientiallabs.ai/v1 |
| `EXPLAB_API_KEY` (secret) | unset |  |
| `EXPLAB_MODEL` | unset |  |
| `EXPLAB_VISION_MODEL` | unset | optional: model for photos; "none" = text-only, skip for photos |
| `AGENTROUTER_BASE_URL` | unset | e.g. https://agentrouter.org/v1 |
| `AGENTROUTER_API_KEY` (secret) | unset |  |
| `AGENTROUTER_MODEL` | unset |  |
| `AGENTROUTER_VISION_MODEL` | unset | optional: model for photos; "none" = text-only, skip for photos |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` |  |
| `OLLAMA_MODEL` | `qwen2.5:3b` |  |
| `OLLAMA_TUNNEL_TOKEN` (secret) | unset | Ollama on the laptop through a Cloudflare quick tunnel (docs/OLLAMA_TUNNEL.md): the gate's token |
| `OLLAMA_VISION_MODEL` | unset | optional: a local vision model (e.g. qwen2.5vl:3b) as the last scan fallback |
| `PERPLEXITY_API_KEY` (secret) | unset |  |
| `PERPLEXITY_EFFORT` | `fast` | Perplexity Agent API tier ("fast" = the old Sonar) |
| `TAVILY_API_KEY` (secret) | unset |  |
| `NVIDIA_PRIVACY` | unset | blank = no_retention; may_log keeps patient content and photos away from NVIDIA |

## Access, modes and photo privacy

| Setting | Default | What it does |
| --- | --- | --- |
| `REVIEWER_TOKEN` (secret) | unset | shared DEMO reviewer token; works only when DEMO_MODE=true |
| `DEMO_MODE` | `true` | false on the pilot server: reviewer accounts only, no demo logins or reset |
| `ADMIN_SETUP_TOKEN` (secret) | unset | makes the first admin account once (/admin/setup); 404 when unset or once an admin exists |
| `PRIVATE_VISION` | unset | blank = on when DEMO_MODE=false: photos only go to VISION_PROVIDERS |
| `VISION_PROVIDERS` | `nvidia,ollama,openrouter-zdr` | providers allowed to see photos when PRIVATE_VISION is on |

## Photo reading

| Setting | Default | What it does |
| --- | --- | --- |
| `OCR_CHECK_DISABLED` | unset | 1 turns off the OCR second reader (uses NVIDIA_API_KEY; app/ocr_check.py) |

## Notifications

| Setting | Default | What it does |
| --- | --- | --- |
| `RESEND_API_KEY` (secret) | unset | optional: family emails ("results ready", weekly report). Sender order: Resend -> Gmail API -> SMTP -> log only |
| `NOTIFY_FROM` | unset | e.g. OushodhSathi <hello@your-verified-domain> |
| `GMAIL_CLIENT_ID` | unset | Gmail API (HTTPS; works on Render's free plan, which blocks SMTP): Desktop OAuth client id |
| `GMAIL_CLIENT_SECRET` (secret) | unset | that client's secret |
| `GMAIL_REFRESH_TOKEN` (secret) | unset | from backend/scripts/gmail_oauth_setup.py; you paste it here yourself |
| `GMAIL_SENDER` | unset | the app's own Gmail address (the account that gave consent) |
| `EMAIL_DAILY_CAP` | `400` | emails a day at most (Gmail allows ~500); the rest wait for tomorrow, shown on /admin |
| `SMTP_HOST` | unset | optional, used when Resend and the Gmail API are blank: e.g. smtp.gmail.com (needs Render Starter) |
| `SMTP_PORT` | unset | 587 (STARTTLS, default) or 465 (SSL) |
| `SMTP_USER` | unset | the sending mailbox |
| `SMTP_PASSWORD` (secret) | unset | a Gmail app password, never the account password |
| `PUBLIC_APP_URL` | unset | frontend URL used in emails and invite links |
| `N8N_ALERT_WEBHOOK` | unset | optional: n8n webhook URL for red-flag doctor alerts |

### Email through the Gmail API (free; works on Render's free plan)

Render's free plan blocks outgoing SMTP (ports 25, 465 and 587), so there the email goes over HTTPS through the Gmail API. Sender order: `RESEND_API_KEY`, then the Gmail API, then SMTP, then log only. On Render Starter ($7 a month) SMTP works again (`SMTP_HOST=smtp.gmail.com` with an app password), and this section is optional. At most `EMAIL_DAILY_CAP` emails go out per day (the counter resets at 00:00 UTC, 06:00 in Dhaka); the rest wait for the next `/jobs/tick` with room, and `/admin` shows today's count and the queue. Password-reset emails are never queued: their link expires in 2 hours.

1. Use a Gmail account only for the app, not a personal inbox.
2. [Google Cloud console](https://console.cloud.google.com): create a project (e.g. `oushodhsathi-mail`).
3. APIs & Services → Library → **Gmail API** → Enable.
4. APIs & Services → OAuth consent screen: user type **External**, publishing status **Testing**. Add the scope `https://www.googleapis.com/auth/gmail.send` (send only; the app cannot read the mailbox) and add the app's Gmail address as a **test user**.
5. APIs & Services → Credentials → Create credentials → OAuth client ID → application type **Desktop app**. Put its client ID and secret in `backend/.env` as `GMAIL_CLIENT_ID` and `GMAIL_CLIENT_SECRET`, and the app's address as `GMAIL_SENDER`.
6. Run `backend/.venv/Scripts/python backend/scripts/gmail_oauth_setup.py`. Sign in as the app's address in the browser it opens. It prints `GMAIL_REFRESH_TOKEN=...` in your terminal only: copy that line into `backend/.env` and the Render environment yourself. Never commit it or paste it into a chat.
7. **The token's lifetime.** While the consent screen is in **Testing**, Google expires the refresh token after 7 days (a sensitive scope), and email stops until step 6 is run again. To avoid that, set the publishing status to **In production**: for an app used only by its own account no Google review is needed; you accept the "Google hasn't verified this app" warning once when you sign in.

## Daily check-in call

| Setting | Default | What it does |
| --- | --- | --- |
| `CALL_PROVIDER` | unset | simulator (default) or twilio (paid; needs the TWILIO_* settings below) |
| `PUBLIC_API_URL` | unset | this API's public URL, for the provider's callback (webhook) address |
| `PHONE_ENCRYPTION_KEY` (secret) | unset | Fernet key (python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())") |
| `AZURE_SPEECH_KEY` (secret) | unset | optional: generate the call prompts with Azure bn-BD voices (backend/scripts/make_call_audio.py) |
| `AZURE_SPEECH_REGION` | unset | e.g. southeastasia |

## Daily WhatsApp check-in

| Setting | Default | What it does |
| --- | --- | --- |
| `WHATSAPP_TOKEN` (secret) | unset | system-user access token (WhatsApp Cloud API) |
| `WHATSAPP_PHONE_NUMBER_ID` | unset | the business phone number ID that sends the messages |
| `WHATSAPP_APP_SECRET` (secret) | unset | app secret, to check X-Hub-Signature-256 on webhooks |
| `WHATSAPP_VERIFY_TOKEN` (secret) | unset | any long random string; enter the same in the app's webhook settings |
| `WHATSAPP_BUSINESS_ACCOUNT_ID` | unset | only for backend/scripts/create_whatsapp_template.py |
| `WHATSAPP_TEMPLATE` | unset | optional: approved template name (default oushodh_daily_checkin) |
| `WHATSAPP_MISSED_TEMPLATE` | unset | optional: approved missed-dose utility template (default oushodh_missed_dose; Stage F, off until the family turns it on) |
| `WHATSAPP_API_VERSION` | unset | optional: Graph API version (default v27.0) |

## Sathi (in-app helper)

| Setting | Default | What it does |
| --- | --- | --- |
| `SATHI_CHAIN` | unset | blank = nvidia,ollama,nararouter,openrouter-zdr (nararouter: general questions only); SYNTHETIC_DATA_ONLY=1 adds explab (8 s; docs/LLM_FALLBACK.md) |
| `SATHI_INTENT_MODEL` | `off` | escalate-only intent classifier; turn on only after eval/run_intent_eval.py passes (200+ human held-out examples) |
| `EMBEDDINGS_DISABLED` | unset | 1 = never call the embeddings API (Sathi uses keyword search only) |
| `HELP_INDEX_ON_START` | unset | 1 = build Sathi's vector index at start-up if it is empty (needs NVIDIA_API_KEY) |
| `HELP_VECTOR_ACCEPT` | unset | blank = 0.50: cosine at which the vector side alone counts as "in the guide" |

## Web, database and rate limits

| Setting | Default | What it does |
| --- | --- | --- |
| `CORS_ORIGINS` | unset | comma-separated frontend URLs (defaults to localhost:3000) |
| `CORS_ORIGIN_REGEX` | unset | optional, e.g. preview deploy URLs |
| `OUSHODH_DB` | unset | optional SQLite path (default backend/oushodh.db); with DEMO_MODE=false the API refuses to start without DATABASE_URL unless this names a SQLite file on purpose (local work only) |
| `DATABASE_URL` | unset | Postgres instead of SQLite, e.g. the Supabase session pooler (see docs/DEPLOY.md) |
| `SUPABASE_URL` | unset | optional: keep approved pack photos in Supabase Storage (private bucket "medicine-images") |
| `SUPABASE_SERVICE_ROLE_KEY` (secret) | unset | server only, never in the frontend; without both, photos (WebP, 200 KB max) stay in the database |
| `SCAN_LIMIT_PER_IP` | `10` | photo scans per IP per hour |
| `SCAN_LIMIT_GLOBAL` | `200` | photo scans per day, all visitors |
| `PATIENT_LIMIT_PER_IP` | `5` | new households per IP per hour |
| `WRITE_LIMIT_PER_IP` | `120` | item, check and BP writes per IP per hour |
| `SATHI_LIMIT_PER_IP` | `60` | questions to Sathi per IP per hour |
| `SATHI_LIMIT_GLOBAL` | `500` | questions to Sathi per day, all visitors; past it, the guide's fixed answer |

## Other

| Setting | Default | What it does |
| --- | --- | --- |
| `OPENAI_API_KEY` (secret) | unset | DEMO API only: reads medicine photos when NVIDIA fails, before OpenRouter; ignored when PRIVATE_VISION is on (OpenAI may keep data 30 days) |
| `OPENAI_VISION_MODEL` | unset | blank = gpt-6-luna |
| `WEB_LOOKUP` | `tavily` | unknown-brand web lookups, in order; add ",perplexity" for its fallback (paid credits) |
| `SYNTHETIC_DATA_ONLY` | unset | 1 on the DEMO API only: patient-page questions may reach nararouter/explab (redacted); refuses to start if any household is real |
| `EXPLAIN_CHAIN` | `nvidia,ollama` | explanations and clinical summaries; final = the fixed template |
| `VISION_CHAIN` | `nvidia` | photos; never a may_log provider; final = needs confirmation |
| `TEXT_CHAIN` | unset | intent check and brand research; blank = every configured provider |
| `CALLS_DAILY_CAP` | `20` | calls a day across all households; one per household per slot, never 22:00-07:00 |
| `AUTH_LIMIT_PER_IP` | `20` | sign-up, sign-in and password-reset tries per IP per hour |
| `BANGLISH` | unset | Banglish questions to Sathi are answered in Bangla script (emergency words in Banglish always work) |
| `ML_TRIAGE` | unset | reviewer queue: priority badge and "Notify family" (docs/ML_TRIAGE.md) |
| `QR_VERIFY` | unset | /check: scan the pack's QR and show what an official site on the admin's list says |
| `SAVINGS` | unset | cheaper same-medicine brands, shown to the family only after a pharmacist ticks them |
| `ORIGIN_SECRET` (secret) | unset | long random string; Vercel adds it to every /api request (frontend/vercel.ts). When set, requests without it get 404, except /ping, /ping/db, /health, /jobs/tick and the provider webhooks. Blank = no gate (local work). Same value in Vercel. |
| `TICK_SECRET` (secret) | unset | long random string; cron-job.org and GitHub Actions send it to POST /jobs/tick (docs/KEEP_AWAKE.md) |
| `TURNSTILE_SECRET_KEY` (secret) | unset | Cloudflare Turnstile secret, checked on the server for the public medicine check (Stage G) |
| `PUBLIC_CHECK_DAILY_BUDGET` | `150` | photo checks per day for everyone on /check, then typed checks only (Stage G) |
| `VAPID_PUBLIC_KEY` (secret) | unset | Web Push keys for reminders (Stage E); generate with backend/scripts/make_vapid_keys.py |
| `VAPID_PRIVATE_KEY` (secret) | unset |  |
| `VAPID_SUBJECT` | unset | mailto: address push services can contact, e.g. mailto:team@example.org |
| `ELEVENLABS_API_KEY` (secret) | unset | optional: Bangla voice clips for reminder calls, generated once and cached (Stage E) |
| `ELEVENLABS_VOICE_ID` | unset |  |
| `TWILIO_ACCOUNT_SID` | unset | optional: real reminder calls when CALL_PROVIDER=twilio (Stage E; trial = verified numbers only) |
| `TWILIO_AUTH_TOKEN` (secret) | unset |  |
| `TWILIO_FROM` | unset | the Twilio number that calls, in +E.164 form |
| `TELEGRAM_BOT_TOKEN` (secret) | unset | optional, off by default: missed-dose messages to a family Telegram group (Stage F) |

The frontend reads `NEXT_PUBLIC_API_URL` (the API's address; required for a production build), `NEXT_PUBLIC_SITE_URL` and `NEXT_PUBLIC_DEMO_SITE_URL` from `frontend/.env.local` or the Vercel project.
