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
