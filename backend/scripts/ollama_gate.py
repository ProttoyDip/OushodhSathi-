"""A small gate in front of Ollama on the laptop, for a Cloudflare quick tunnel (docs/OLLAMA_TUNNEL.md).

A quick tunnel URL (https://*.trycloudflare.com) is public: anyone who finds it could use the laptop's models.
The tunnel points at this gate, not at Ollama. The gate forwards a request only when its X-Ollama-Token header
matches OLLAMA_TUNNEL_TOKEN, and only to the paths the API uses: chat completions, the model list and /api/tags
(health). Pulling, deleting or creating models is never reachable from outside. The token is not passed on.

  set OLLAMA_TUNNEL_TOKEN=<a long random value>        (the same value goes on Render)
  backend\\.venv\\Scripts\\python backend\\scripts\\ollama_gate.py      (listens on 127.0.0.1:11435)

Standard library only. Logs the request line and status, never bodies or headers.
"""
from __future__ import annotations

import argparse
import hmac
import http.client
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

HEADER = "X-Ollama-Token"
OPEN = {("POST", "/v1/chat/completions"), ("GET", "/v1/models"), ("GET", "/api/tags")}
MAX_BODY = 8 * 1024 * 1024  # a chat request with a photo stays far below this
MIN_TOKEN = 16
# not forwarded: hop-by-hop headers, the Host the tunnel used, and our own token
_DROP = {"connection", "keep-alive", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade", "host",
         "content-length", HEADER.lower()}


def make_server(upstream: str, token: str, host: str = "127.0.0.1", port: int = 11435) -> ThreadingHTTPServer:
    if len(token) < MIN_TOKEN:
        raise ValueError(f"OLLAMA_TUNNEL_TOKEN must be at least {MIN_TOKEN} characters")
    up = urlsplit(upstream)
    up_host, up_port = up.hostname or "127.0.0.1", up.port or 11434

    class Gate(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _send(self, status: int, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _handle(self) -> None:
            if not hmac.compare_digest(self.headers.get(HEADER, "").encode(), token.encode()):
                return self._send(401, b'{"error":"unauthorized"}')
            path = self.path.split("?", 1)[0]
            if (self.command, path) not in OPEN:
                return self._send(404, b'{"error":"not found"}')
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._send(413, b'{"error":"too large"}')
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items() if k.lower() not in _DROP}
            headers["Host"] = f"{up_host}:{up_port}"  # Ollama only answers requests addressed to localhost
            try:
                conn = http.client.HTTPConnection(up_host, up_port, timeout=300)
                conn.request(self.command, path, body=body, headers=headers)
                r = conn.getresponse()
                data = r.read()
                conn.close()
            except OSError:
                return self._send(502, b'{"error":"ollama is not running"}')
            self._send(r.status, data, r.getheader("Content-Type") or "application/json")

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = _handle

    return ThreadingHTTPServer((host, port), Gate)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=11435)
    ap.add_argument("--upstream", default="http://127.0.0.1:11434", help="where Ollama listens")
    args = ap.parse_args()
    try:
        server = make_server(args.upstream, os.environ.get("OLLAMA_TUNNEL_TOKEN", ""), port=args.port)
    except ValueError as e:
        print(f"not started: {e}", file=sys.stderr)
        return 1
    print(f"gate on http://127.0.0.1:{args.port} -> {args.upstream} (needs the {HEADER} header)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
