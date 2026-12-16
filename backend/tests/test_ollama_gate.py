"""The gate in front of Ollama on the laptop (scripts/ollama_gate.py): the Cloudflare quick tunnel points at it,
so a visitor who finds the tunnel URL gets nothing without the OLLAMA_TUNNEL_TOKEN header."""
import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

_spec = importlib.util.spec_from_file_location("ollama_gate", Path(__file__).resolve().parent.parent / "scripts" / "ollama_gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

TOKEN = "s3cret-token-for-tests"


@pytest.fixture
def servers():
    seen = []

    class Upstream(BaseHTTPRequestHandler):
        def do_GET(self):
            self._reply()

        def do_POST(self):
            self._reply(self.rfile.read(int(self.headers.get("Content-Length") or 0)))

        def _reply(self, body=b""):
            seen.append({"path": self.path, "host": self.headers["Host"], "token": self.headers.get("X-Ollama-Token"),
                         "body": body})
            out = json.dumps({"ok": True, "path": self.path}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    proxy = gate.make_server(f"http://127.0.0.1:{upstream.server_port}", TOKEN, port=0)
    for s in (upstream, proxy):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{proxy.server_port}", upstream.server_port, seen
    for s in (upstream, proxy):
        s.shutdown()


def test_without_the_token_nothing_reaches_ollama(servers):
    url, _, seen = servers
    assert httpx.post(f"{url}/v1/chat/completions", json={"model": "m"}).status_code == 401
    assert httpx.post(f"{url}/v1/chat/completions", json={}, headers={"X-Ollama-Token": "wrong"}).status_code == 401
    assert seen == []


def test_with_the_token_a_chat_call_is_forwarded(servers):
    url, port, seen = servers
    r = httpx.post(f"{url}/v1/chat/completions", json={"model": "m"}, headers={"X-Ollama-Token": TOKEN})
    assert r.status_code == 200 and r.json()["path"] == "/v1/chat/completions"
    assert seen[0]["host"] == f"127.0.0.1:{port}"  # Ollama only answers requests addressed to localhost
    assert seen[0]["token"] is None  # the token stops at the gate
    assert json.loads(seen[0]["body"]) == {"model": "m"}


@pytest.mark.parametrize("method, path", [("POST", "/api/pull"), ("DELETE", "/api/delete"), ("POST", "/api/create"),
                                          ("GET", "/../etc/passwd")])
def test_only_chat_and_health_paths_are_open_even_with_the_token(servers, method, path):
    url, _, seen = servers
    r = httpx.request(method, f"{url}{path}", headers={"X-Ollama-Token": TOKEN})
    assert r.status_code in (404, 405) and seen == []


def test_health_path_works_with_the_token(servers):
    url, _, _ = servers
    assert httpx.get(f"{url}/api/tags", headers={"X-Ollama-Token": TOKEN}).status_code == 200


def test_the_gate_refuses_to_start_without_a_long_token():
    with pytest.raises(ValueError):
        gate.make_server("http://127.0.0.1:11434", "", port=0)
    with pytest.raises(ValueError):
        gate.make_server("http://127.0.0.1:11434", "short", port=0)
