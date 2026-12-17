# Keeping the free API awake

## Why

Render's free plan spins a web service down after **15 minutes without requests**, and waking it takes about a
minute. While it sleeps, judges wait, and scheduled work (reminder calls, WhatsApp check-ins, later the
reminders and missed-dose checks) does not run on time.

Render gives each workspace **750 free hours a month**. A service kept awake all month uses about 744 of them,
so **keep only one service awake around the clock: the demo API** (`oushodhsathi-demo-api`). If both APIs stay
awake, the hours run out mid-month and Render suspends the free services until the 1st. The pilot API can sleep;
it wakes in about a minute on its first visit.

## What the API offers

| Route | What it does | How often |
|---|---|---|
| `GET` / `HEAD /ping` | Answers at once: no database, no AI, no files. Never rate-limited, and kept out of the access log. | every 10 minutes |
| `POST /jobs/tick` | Runs all due work: check-in calls and their retries, WhatsApp check-ins, push reminders, missed-dose alerts, the weekly email and the email queue (it replaced the old weekly-email and check-in-calls GitHub workflows). Needs the header `X-Tick-Secret` equal to `TICK_SECRET`; without the setting it answers 503, with a wrong secret 404. At most one run a minute; finishes within about 20 seconds and leaves the rest for the next tick. Answers ids and counts only. | every 10 minutes |
| `GET /ping/db` | One trivial query, so a free Supabase project never counts as inactive (it pauses after a week). | once a day |

`/health` stays as it is for people: it reads files and lists households, too heavy to call every few minutes.

## Set up cron-job.org (the main pinger, free, about 5 minutes)

1. **Make a tick secret**, any long random string, for example
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Put the same value in three places:
   - Render → `oushodhsathi-demo-api` → **Environment** → `TICK_SECRET`
   - GitHub → repository **Settings → Secrets and variables → Actions** → `TICK_SECRET`
   - your local `backend/.env`
2. **Sign up at cron-job.org** (free) and create three jobs:

   | Job | URL | Method | Schedule | Extra |
   |---|---|---|---|---|
   | Keep awake | `https://<demo-api>.onrender.com/ping` | GET | every 10 minutes | turn on failure emails |
   | Run due work | `https://<demo-api>.onrender.com/jobs/tick` | POST | every 10 minutes | header `X-Tick-Secret: <your secret>` |
   | Keep databases active | `https://<demo-api>.onrender.com/ping/db`, and the pilot API's `/ping/db` | GET | daily, 02:13 Asia/Dhaka | — |

3. **GitHub Actions secrets for the backup pinger**
   ([`.github/workflows/keep-awake.yml`](../.github/workflows/keep-awake.yml)):
   - `KEEP_AWAKE_URL`: the demo API address, with no trailing slash;
   - `TICK_SECRET`;
   - `PILOT_API_URL` (optional): the pilot API, which then gets only the daily `/ping/db`.

   The workflow only runs once it is on `main`.

## Why GitHub Actions is only the backup

- GitHub runs schedules only from the default branch.
- The shortest interval is 5 minutes, and runs are often late when GitHub is busy.
- Schedules stop after 60 days without activity in the repository.

## The paid alternative

**Render Starter, $7 a month for one service**, never sleeps. Then `/ping` is not needed, and the cron jobs only
call `/jobs/tick` (scheduled work still needs a clock).

## Check that it works

After a day:
- Render dashboard → the service → **Events** shows no more "spun down" entries;
- cron-job.org's history shows `200` responses.

## Also

Opening the landing page, `/demo`, `/check`, `/login` or `/review` sends one background `/ping` (at most once
per tab every 5 minutes), so the server is already waking by the time the first real request goes out.
