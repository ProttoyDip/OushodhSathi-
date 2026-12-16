"""Times every configured model (backend/.env) on one short Bangla request, fastest first.

    .venv/Scripts/python scripts/bench_models.py [--nvidia-catalog]

Prints provider, model, milliseconds and ok/failed only, never a key. --nvidia-catalog also times the
NVIDIA catalog's chat models (free with an NVIDIA developer key) so a faster NVIDIA_MODEL can be chosen.
Paste a model name into backend/.env yourself; this script changes nothing.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from app import llm_router  # noqa: E402

PROMPT = [{"role": "user", "content": "এক বাক্যে বলুন: পানি খাওয়া কেন দরকার?"}]


def timed(base: str, key: str, model: str, c: httpx.Client) -> tuple[float | None, str]:
    t = time.monotonic()
    try:
        r = c.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                   json={"model": model, "max_tokens": 60, "messages": PROMPT})
    except httpx.HTTPError as e:
        return None, type(e).__name__
    if r.status_code != 200:
        return None, f"HTTP {r.status_code}"
    return time.monotonic() - t, "ok"


def main() -> None:
    c = httpx.Client(timeout=30)
    rows = []
    seen = set()
    for task in ("text", "vision"):
        for p in llm_router.configured_providers(task, c):  # type: ignore[arg-type]
            if (p.name, p.model) in seen:
                continue
            seen.add((p.name, p.model))
            took, status = timed(p.base_url, p.api_key, p.model, c)
            rows.append((took, p.name, p.model, status))
    if "--nvidia-catalog" in sys.argv and (key := llm_router._env("NVIDIA_API_KEY")):
        base = (llm_router._env("NVIDIA_BASE_URL") or llm_router.NVIDIA_BASE).rstrip("/")
        ids = [m["id"] for m in c.get(f"{base}/models", headers={"Authorization": f"Bearer {key}"}).json()["data"]]
        for m in ids:
            if ("nvidia", m) in seen or any(w in m for w in ("embed", "rerank", "guard", "safety", "parse", "reward")):
                continue
            took, status = timed(base, key, m, c)
            rows.append((took, "nvidia", m, status))
    for took, name, model, status in sorted(rows, key=lambda r: (r[0] is None, r[0] or 0)):
        print(f"{name:12} {model:60} {'' if took is None else f'{took * 1000:6.0f} ms'} {status}")


if __name__ == "__main__":
    main()
