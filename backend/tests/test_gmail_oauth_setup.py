"""The one-time Gmail OAuth script asks only to send mail, always gets a refresh token, and uses PKCE."""
import base64
import hashlib
import importlib.util
from pathlib import Path
from urllib.parse import parse_qs, urlparse

_spec = importlib.util.spec_from_file_location(
    "gmail_oauth_setup", Path(__file__).resolve().parents[1] / "scripts" / "gmail_oauth_setup.py")
setup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup)


def test_consent_url_asks_only_to_send_and_for_a_refresh_token():
    verifier, challenge = setup.pkce()
    q = {k: v[0] for k, v in parse_qs(urlparse(setup.auth_url("cid", "http://127.0.0.1:5555", "st", challenge)).query).items()}
    assert q["scope"] == "https://www.googleapis.com/auth/gmail.send"
    assert (q["access_type"], q["prompt"], q["response_type"]) == ("offline", "consent", "code")
    assert q["redirect_uri"].startswith("http://127.0.0.1:") and q["state"] == "st"
    assert q["code_challenge_method"] == "S256"
    assert q["code_challenge"] == base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
