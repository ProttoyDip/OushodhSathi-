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
    # Vercel rejects `headers` on a transform route (preview, Dec 2026); API answers stay uncached through the
    # API's own Cache-Control: private, no-store, which Vercel follows by default (test_proxy.py)
    assert "x-vercel-enable-rewrite-caching" not in src and "respectOriginCacheControl" not in src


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


@pytest.mark.skipif(not shutil.which("node") or not (FRONTEND / "node_modules").exists(), reason="needs node + npm install")
def test_the_compiled_config_uses_routes_only_because_vercel_refuses_transforms_beside_rewrites_or_headers():
    js = "import('./vercel.ts').then(m => console.log(JSON.stringify(m.config)))"
    r = subprocess.run(["node", "-e", js], cwd=FRONTEND, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    import json
    cfg = json.loads(r.stdout)
    assert set(cfg) == {"routes"}  # Vercel: "Transforms require the routes format ... not alongside rewrites or headers"
    (api,) = [x for x in cfg["routes"] if "api" in x["src"]]
    assert api["dest"] == "$API_ORIGIN/$1" and api["env"] == ["API_ORIGIN"]
    assert api["transforms"][0]["target"]["key"] == "x-origin-secret" and api["transforms"][0]["args"] == "$ORIGIN_SECRET"
    assert "headers" not in api  # "routes[0] should NOT have additional property headers"
    assert api.get("respectOriginCacheControl", True) is True  # true (default) = follow the origin's no-store
