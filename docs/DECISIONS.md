# Decisions

One line per design decision: what was decided and why. Newest last.

- **2026-12-13** The API is reached through the site's own address (`/api/*`, a Vercel external route in `frontend/vercel.json`), so the sign-in cookie is first-party; Safari blocks cookies between two sites.
- **2026-12-13** One `vercel.json` serves both Vercel projects: the destination is `${API_ORIGIN}`, set per project (pilot API or demo API), because Vercel documents env vars in `routes` but not in `rewrites`.
- **2026-12-13** The `/api` rewrite in `next.config.ts` runs whenever the build is not on Vercel (local `next dev` and local `next start`), not only in `next dev`: a local production build must reach the API too. On Vercel it is off, so no path to the API exists without the origin secret.
- **2026-12-13** A write with no `Origin` header is allowed only when it carries no session cookie (cron, n8n, providers); no `Origin` plus the session cookie gets 403, and so does a foreign `Origin`.
- **2026-12-13** Household-level reviewer work has a fixed owner: family questions, allergies, the schedule, an item's purpose and kidney tests are the pharmacist's; a Ramadan timing plan is the doctor's; a doctor opens a case summary only when the household has a doctor's finding.
- **2026-12-13** A reassigned finding is recorded twice: in its review history (status `reassigned`, next to the decisions) and in `audit_log` (with every other admin action).
- **2026-12-13** Rate limits use fixed windows in the database table `rate_counter` instead of in-memory sliding windows, so they survive restarts; memory remains the fallback when the database cannot be reached.
- **2026-12-13** A pilot API without `DATABASE_URL` refuses to start unless `OUSHODH_DB` names a SQLite file on purpose (local work), so a laptop can still run the pilot mode.
- **2026-12-13** A reviewer is a user account (role `reviewer_pharmacist` or `reviewer_doctor`) plus its row in the old `reviewers` table, which now holds the invite hash, status and the admin's check; personal reviewer tokens are gone, and old token rows read as revoked.
- **2026-12-13** `/admin/setup` turns itself off by looking for an `admin.setup` row in `audit_log`, not for an existing admin, so deleting the admin can never reopen it.
- **2026-12-13** The two demo reviewer accounts are made the first time a demo button is pressed, not at start-up; they have no usable password and are refused whenever `DEMO_MODE` is off.
- **2026-12-13** The weekly email now runs in `/jobs/tick` (Friday from 18:00 Dhaka, once per ISO week). `weekly-email.yml` and `check-in-calls.yml` call routes that now need an admin session (the origin gate already hid them), so those two workflow files are for Prottoy to delete; nothing else calls them.
- **2026-12-13** Reviewer invite links are `/review/invite/<token>`; the token is never put in a query string, so it stays out of the `/review` page's history and logs.
- **2026-12-13** Sathi (the family helper) is hidden on `/review` and `/admin`: clinicians and the team have their own tools, and the floating button covered the demo sign-in buttons on phones.
- **2026-12-14** Email: SMTP (e.g. Gmail with an app password, free) is the fallback when RESEND_API_KEY is blank; every email gets a branded HTML part (lapis band, turmeric stitch) built from the same escaped plain text, so it never says more than the text does.
- **2026-12-14** The /api proxy moved from `frontend/vercel.json` to `frontend/vercel.ts` (`@vercel/config`, `deploymentEnv`) on request: one config file, both settings read from the deployment, and the build still fails without them.
- **2026-12-15** Email sender order is Resend, then the Gmail API over HTTPS (Render's free plan blocks SMTP ports), then SMTP, then log only; at most EMAIL_DAILY_CAP (400) a day, counted in rate_counter, the rest queued in email_queue for /jobs/tick and shown on /admin. Password-reset emails are dropped, never queued, over the cap: the link expires in 2 hours and must not sit in the database.
