"""Call audio. The prompts are the fixed texts in script.PROMPTS (no name, no number), so audio is made once.

With ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID and Supabase Storage set, each Bangla prompt is spoken by
ElevenLabs once and kept in the private "call-audio" bucket under sha256(script + voice + model); the API serves
it at /voice/<sha>.mp3. Otherwise the recorded files in frontend/public/audio/call are used (the browser
simulator falls back to the device's speech voice when a file is missing). Off by default: a paid path.
"""
from __future__ import annotations

import hashlib
import os

import httpx

from ..library import _supabase
from . import script

BUCKET = "call-audio"
_ready: set[str] = set()  # cache keys known to be in storage (this process)


def _env(name: str) -> str:
    return os.getenv(name, "").strip()


def model() -> str:
    return _env("ELEVENLABS_MODEL") or "eleven_multilingual_v2"


def configured() -> bool:
    return bool(_env("ELEVENLABS_API_KEY") and _env("ELEVENLABS_VOICE_ID") and _supabase())


def cache_key(text: str, voice: str, model_id: str) -> str:
    return hashlib.sha256(f"{text}\n{voice}\n{model_id}".encode()).hexdigest()


def key_for(prompt_id: str) -> str:
    return cache_key(script.PROMPTS[prompt_id]["bn"], _env("ELEVENLABS_VOICE_ID"), model())


def known_keys() -> set[str]:
    """The only audio the /voice route may serve: one per fixed prompt."""
    return {key_for(p) for p in script.PROMPTS} if configured() else set()


def forget() -> None:
    _ready.clear()


def audio_url(prompt_id: str) -> str:
    if configured() and key_for(prompt_id) in _ready:
        return f"{_env('PUBLIC_API_URL').rstrip('/')}/voice/{key_for(prompt_id)}.mp3"
    return f"{_env('PUBLIC_APP_URL').rstrip('/')}/audio/call/{prompt_id}.mp3"


def _object(sha: str) -> str:
    url, _ = _supabase()  # type: ignore[misc]
    return f"{url}/storage/v1/object/{BUCKET}/{sha}.mp3"


def load(sha: str, client: httpx.Client | None = None) -> bytes | None:
    sb = _supabase()
    if sb is None:
        return None
    c = client or httpx.Client(timeout=20)
    url, key = sb
    r = c.get(f"{url}/storage/v1/object/authenticated/{BUCKET}/{sha}.mp3",
              headers={"Authorization": f"Bearer {key}", "apikey": key})
    return r.content if r.status_code == 200 else None


def ensure_all(client: httpx.Client | None = None) -> dict:
    """On /jobs/tick: every prompt exists in storage (made by ElevenLabs only when missing). Idempotent."""
    if not configured():
        return {"configured": False}
    c = client or httpx.Client(timeout=30)
    _, sb_key = _supabase()  # type: ignore[misc]
    made = 0
    for p in script.PROMPTS:
        sha = key_for(p)
        if sha in _ready:
            continue
        if load(sha, c) is None:
            r = c.post(f"https://api.elevenlabs.io/v1/text-to-speech/{_env('ELEVENLABS_VOICE_ID')}"
                       "?output_format=mp3_44100_64", headers={"xi-api-key": _env("ELEVENLABS_API_KEY")},
                       json={"text": script.PROMPTS[p]["bn"], "model_id": model()})
            r.raise_for_status()
            up = c.post(_object(sha), content=r.content,
                        headers={"Authorization": f"Bearer {sb_key}", "apikey": sb_key, "Content-Type": "audio/mpeg",
                                 "x-upsert": "true"})
            up.raise_for_status()
            made += 1
        _ready.add(sha)
    return {"configured": True, "made": made, "ready": len(_ready)}
