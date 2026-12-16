# What OushodhSathi costs to run

Every paid path is off by default, and the app works fully without it. The defaults below cost $0 a month.
Prices are monthly, in US dollars, as of December 2026; check each provider's page before you turn a paid
path on.

## The free base

| Part | Service | Free limit that matters | Where the app watches it |
| --- | --- | --- | --- |
| Website | Vercel Hobby | Non-commercial use | - |
| API | Render free | Sleeps after 15 idle minutes; first request after that takes up to about a minute | "Starting up" notice; [KEEP_AWAKE.md](KEEP_AWAKE.md) |
| Database | Supabase Postgres free | 500 MB | `/admin` storage line; photos capped at 500 in the database (`DB_PHOTO_CAP`) |
| Photos | Supabase Storage free | 1 GB | `/admin` storage line |
| Email | Gmail API (or SMTP) | `EMAIL_DAILY_CAP`, default 400 a day; digests and weekly emails over it wait for the next day, missed-dose alerts never do (below) | `/admin` email line |
| Push reminders | Web Push (VAPID) | Free | - |
| Telegram alerts | Telegram Bot API | Free | - |
| Bot check on `/check` | Cloudflare Turnstile | Free | - |
| AI models | NVIDIA API, OpenRouter free models, other free routers | Rate limits per key; the chain falls through to the next model | `/models` |
| Public pack check photos | the same free models | `PUBLIC_CHECK_DAILY_BUDGET`, default 150 model reads a day across everyone | `/admin` check-usage line |

## Paid paths (all off until you set their keys)

| Path | Price | Built-in cap | Most it can cost a month |
| --- | --- | --- | --- |
| Render Starter (API never sleeps) | $7 a month | - | $7 |
| WhatsApp missed-dose alert (utility template) | about $0.004 a message | 300 a month across all families (`WHATSAPP_MONTHLY_CAP`) | about $1.20 |
| Phone check-in calls (Twilio) | Twilio's per-minute rate to Bangladesh | `CALLS_DAILY_CAP`, default 20 calls a day; 2 a day per household | 20 × 30 = 600 calls; price them with Twilio's current rate first |
| Call voice (ElevenLabs) | Free tier, then paid | Each fixed prompt is made once and cached by its hash | Usually $0: the prompts are the same for every family |

## 10, 100 and 1,000 families

Assumes three medicine times a day, a weekly email per family, and the defaults above.

| | 10 families | 100 families | 1,000 families |
| --- | --- | --- | --- |
| Hosting | $0 (Render free) | $0, or $7 so the API never sleeps | $7 (Render Starter) |
| Weekly family email | about 2 a day | about 15 a day | about 143 a day, under the 400 cap |
| Missed-dose email alert (families who turn it on) | at most 30 a day | at most 300 a day | up to 3,000 a day, over the 400 cap. Alerts go first and are never queued: at the cap an alert goes by push, then WhatsApp (if on), then the in-app feed, and one that cannot go out within 2 hours of its due time is dropped and logged. Raise `EMAIL_DAILY_CAP` only if the sending account allows it |
| Missed-dose email digest (next morning) | at most 10 a day | at most 100 a day | at most 1,000 a day: after the alerts, so over the cap the rest wait for the next day |
| WhatsApp missed-dose alerts | under the cap | the 300 cap can run out late in the month | the 300 cap covers few families; at most 90 a month per family (about $0.36) if you raise it |
| Push reminders and Telegram | $0 | $0 | $0 |
| Database | well under 500 MB | under 500 MB | watch the `/admin` storage line; Supabase Pro is $25 a month if it fills |
| **Total with defaults** | **$0** | **$0 to $7** | **about $7 to $8** (plus $25 if the database fills) |

Calls are left out of the totals: they stay off until someone sets the Twilio keys, and then
`CALLS_DAILY_CAP` sets the most they can cost.
