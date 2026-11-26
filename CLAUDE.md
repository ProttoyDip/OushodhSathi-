> **Freeze until 8 Dec 2026 (competition rule; breaking it can disqualify the team).** Nothing may reach
> GitHub or the live site: no `git push` in any form, no `gh` writes, no GitHub edits, no deploys (Vercel,
> Render, hosted Supabase). Work on local branches (`local/...`) and commit locally only, as
> `ProttoyDip <152083828+ProttoyDip@users.noreply.github.com>`, with no co-author or AI lines. If unsure, ask Prottoy.

Read AGENTS.md and DESIGN.md first. They are the source of truth.

## Commands

Backend (from `/backend`):
- Install: `python -m venv .venv && .venv/Scripts/pip install -r requirements.txt` (Windows) or `.venv/bin/pip` (macOS/Linux)
- Seed demo household: `.venv/Scripts/python scripts/seed_demo.py`
- Run API: `.venv/Scripts/uvicorn app.main:app --reload --port 8000` (docs at http://localhost:8000/docs)
- Tests: `.venv/Scripts/python -m pytest`

Frontend (from `/frontend`):
- `npm install`, `npm run dev` (http://localhost:3000)
- Before commit: `npm run lint && npm run build`

Eval: `backend/.venv/Scripts/python eval/run_eval.py`
