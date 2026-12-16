"""One time, on your own computer: get the Gmail API refresh token for the app's Gmail account.

1. Put GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET (a "Desktop app" OAuth client, see docs/CONFIGURATION.md) in
   backend/.env.
2. Run:  backend/.venv/Scripts/python backend/scripts/gmail_oauth_setup.py
3. A browser opens. Sign in as the app's Gmail account and allow "Send email on your behalf".
4. The refresh token is printed in THIS terminal only. Copy the GMAIL_REFRESH_TOKEN=... line into backend/.env
   (and into Render) yourself. Never commit it, paste it in a chat or put it in a screenshot.

Only the gmail.send scope is asked for: the app can send mail and cannot read the mailbox.
Uses PKCE and a random state; the redirect goes to 127.0.0.1 on a free port and nowhere else.
"""
from __future__ import annotations

import base64
import hashlib
import os
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from dotenv import load_dotenv

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPE = "https://www.googleapis.com/auth/gmail.send"


def pkce() -> tuple[str, str]:
    """(verifier, S256 challenge)"""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    return verifier, challenge


def auth_url(client_id: str, redirect_uri: str, state: str, challenge: str) -> str:
    # access_type=offline + prompt=consent: Google returns a refresh token every time, not only the first
    return AUTH_URL + "?" + urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code", "scope": SCOPE,
        "access_type": "offline", "prompt": "consent", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256"})


def _wait_for_code(server: HTTPServer) -> dict:
    got: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server's name)
            q = parse_qs(urlparse(self.path).query)
            got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Done. You can close this tab and go back to the terminal.".encode())

        def log_message(self, *a):  # keep the code out of the console log
            pass

    server.RequestHandlerClass = Handler
    while "code" not in got and "error" not in got:
        server.handle_request()
    return got


def main() -> int:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    client_id = os.getenv("GMAIL_CLIENT_ID", "").strip()
    client_secret = os.getenv("GMAIL_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        print("Put GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET in backend/.env first (see docs/CONFIGURATION.md).")
        return 1
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    redirect_uri = f"http://127.0.0.1:{server.server_port}"
    state, (verifier, challenge) = secrets.token_urlsafe(24), pkce()
    url = auth_url(client_id, redirect_uri, state, challenge)
    print("Opening your browser. If it does not open, visit:\n" + url + "\n")
    webbrowser.open(url)
    got = _wait_for_code(server)
    server.server_close()
    if got.get("error") or got.get("state") != state:
        print("Google did not give permission (" + (got.get("error") or "state mismatch") + "). Nothing was saved.")
        return 1
    r = httpx.post(TOKEN_URL, timeout=20, data={
        "code": got["code"], "client_id": client_id, "client_secret": client_secret,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier})
    if r.status_code != 200:
        print(f"Google refused the exchange (HTTP {r.status_code}). Check the client id and secret.")
        return 1
    refresh = r.json().get("refresh_token")
    if not refresh:
        print("No refresh token came back. Remove the app at https://myaccount.google.com/permissions and run again.")
        return 1
    print("Copy this line into backend/.env (and the Render environment) yourself. Do not share it:\n")
    print("GMAIL_REFRESH_TOKEN=" + refresh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
