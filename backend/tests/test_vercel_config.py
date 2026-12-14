"""The site's /api proxy (frontend/vercel.ts) and the build check that stops a Vercel build without its settings."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def test_one_vercel_config_file_and_it_reads_both_settings_from_the_deployment():
    assert not (FRONTEND / "vercel.json").exists()  # only one config file
    src = (FRONTEND / "vercel.ts").read_text(encoding="utf-8")
    assert re.search(r"routes\.rewrite\(\s*[\"']/api/", src)
    assert "deploymentEnv(\"API_ORIGIN\")" in src or "deploymentEnv('API_ORIGIN')" in src
    assert re.search(r"[\"']x-origin-secret[\"']\s*:\s*deploymentEnv\([\"']ORIGIN_SECRET[\"']\)", src)
    assert "x-vercel-enable-rewrite-caching" in src  # never cache API answers


def _load_next_config(env: dict) -> subprocess.CompletedProcess:
    clean = {k: v for k, v in os.environ.items() if k not in ("VERCEL", "API_ORIGIN", "ORIGIN_SECRET")}
    return subprocess.run(["node", "-e", "import('./next.config.ts').then(() => console.log('loaded'))"],
                          cwd=FRONTEND, env={**clean, **env}, capture_output=True, text=True, timeout=60)


@pytest.mark.skipif(not shutil.which("node") or not (FRONTEND / "node_modules").exists(), reason="needs node + npm install")
def test_a_vercel_build_without_api_origin_or_origin_secret_fails():
    r = _load_next_config({"VERCEL": "1", "API_ORIGIN": "https://api.example.org"})
    assert r.returncode != 0 and "ORIGIN_SECRET" in r.stderr
    ok = _load_next_config({"VERCEL": "1", "API_ORIGIN": "https://api.example.org", "ORIGIN_SECRET": "s"})
    assert ok.returncode == 0 and "loaded" in ok.stdout
    assert _load_next_config({}).returncode == 0  # local work needs neither
