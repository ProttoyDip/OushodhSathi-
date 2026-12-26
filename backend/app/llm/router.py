"""The one place that talks to language models. Every provider is OpenAI-compatible.

Every call goes through a FallbackChain (app/llm/chain.py). The chain per task, its order and its
timeouts come from env (SATHI_CHAIN, EXPLAIN_CHAIN, VISION_CHAIN, TEXT_CHAIN; docs/LLM_FALLBACK.md).
Names and phone numbers are redacted once before the first attempt; patient content and photos only
go to providers marked no_retention or local; every answer passes guard.chain_problems.
Responses are cached in SQLite by SHA-256 of (task, model, redacted messages).
Never logs API keys, prompts or photo bytes.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable, Literal

import httpx

from . import chain as fallback
from .redact import redact_messages

log = logging.getLogger("oushodh.router")

Task = Literal["vision", "text", "explain_bn", "clinical", "sathi"]
# Bangla writing for families: local Ollama first (private), and the global model choice does not apply
LOCAL_FIRST = ("explain_bn", "sathi")
OPENROUTER_BASE = "https://openrouter.ai/api/v1"
NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"  # NVIDIA API catalog (build.nvidia.com)


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str


@dataclass(frozen=True)
class RouterResult:
    text: str
    provider: str
    model: str
    cached: bool = False
    value: Any = None  # what the caller's validate() returned for this answer


class NoProviderAvailable(RuntimeError):
    pass


def _env(name: str) -> str:
    # tolerate inline comments copied from .env.example ("KEY=   # note")
    return os.getenv(name, "").split("#", 1)[0].strip()


_auto_models: dict[str, list[str]] = {}
OPENROUTER_FALLBACK = "openrouter/free"  # OpenRouter's own router across whatever is free today
AUTO_LIMIT = 3
PROBE_LIMIT = 8  # free models probed per kind at start-up (one token each)

# The user's chosen model per task ("vision" | "text"), as (provider, model). Loaded from the
# store by the API at startup and whenever it changes; moves that model to the front.
_preferred: dict[str, tuple[str, str]] = {}
# What actually answered last, per task: shown in the app so the model in use is visible.
last_used: dict[str, dict] = {}


def set_preferred(kind: str, provider: str | None, model: str | None) -> None:
    if provider and model:
        _preferred[kind] = (provider, model)
    else:
        _preferred.pop(kind, None)


def preferred(kind: str) -> tuple[str, str] | None:
    return _preferred.get(kind)


def _probe(model: str, key: str, client: httpx.Client) -> float | None:
    """One-token call: free models come and go (some are agent-app only), so test before trusting.
    Seconds it took, or None when it did not answer."""
    t = time.monotonic()
    try:
        r = client.post(f"{OPENROUTER_BASE}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                        json={"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "hi"}]})
    except httpx.HTTPError:
        return None
    return time.monotonic() - t if r.status_code == 200 else None


def free_openrouter_candidates(kind: Literal["vision", "text"], client: httpx.Client | None = None) -> list[str]:
    """Free OpenRouter chat models (price 0) with the right input, largest context first. Not probed."""
    try:
        c = client or httpx.Client(timeout=20)
        data = c.get(f"{OPENROUTER_BASE}/models").json().get("data", [])
    except (httpx.HTTPError, ValueError) as e:
        log.warning("OpenRouter model list failed: %s", type(e).__name__)
        return []

    def free(m: dict) -> bool:
        p = m.get("pricing") or {}
        try:
            return float(p.get("prompt", 1)) == 0 and float(p.get("completion", 1)) == 0
        except (TypeError, ValueError):
            return False

    want = "image" if kind == "vision" else "text"
    arch = lambda m: m.get("architecture") or {}  # noqa: E731
    candidates = [
        m for m in data
        if free(m) and want in (arch(m).get("input_modalities") or [])
        and (arch(m).get("output_modalities") or ["text"]) == ["text"]
    ]
    return [m["id"] for m in sorted(candidates, key=lambda m: -(m.get("context_length") or 0))]


def pick_free_openrouter_models(kind: Literal["vision", "text"], key: str = "",
                                client: httpx.Client | None = None) -> list[str]:
    """The AUTO_LIMIT fastest of up to PROBE_LIMIT free models that actually answer, then openrouter/free as
    the last resort. Latency counts in 50 ms steps, so near-ties keep the larger-context model first.
    Probed once per process and cached."""
    if kind in _auto_models:
        return _auto_models[kind]
    c = client or httpx.Client(timeout=20)
    timed: list[tuple[int, int, str]] = []
    candidates = [m for m in free_openrouter_candidates(kind, c) if m != OPENROUTER_FALLBACK][:PROBE_LIMIT]
    for i, model in enumerate(candidates):
        took = _probe(model, key, c) if key else 0.0
        if took is not None:
            timed.append((int(took / 0.05), i, model))
    picked = [m for _, _, m in sorted(timed)[:AUTO_LIMIT]] + [OPENROUTER_FALLBACK]
    _auto_models[kind] = picked
    log.info("free OpenRouter %s models (probed): %s", kind, ", ".join(picked))
    return picked


_probing: set[str] = set()
_probe_lock = threading.Lock()


def free_models_now(kind: Literal["vision", "text"], key: str, client: httpx.Client | None = None) -> list[str]:
    """For a request: the probed free models if the probe has run, else OpenRouter's own free router while the
    probe runs in the background. A family never waits for the probe (up to PROBE_LIMIT test calls)."""
    if kind in _auto_models:
        return _auto_models[kind]
    with _probe_lock:
        start = kind not in _probing
        _probing.add(kind)
    if start:
        def run() -> None:
            try:
                pick_free_openrouter_models(kind, key, client)
            finally:
                _probing.discard(kind)
        threading.Thread(target=run, name=f"probe-{kind}", daemon=True).start()
    return [OPENROUTER_FALLBACK]


def pick_free_openrouter_model(kind: Literal["vision", "text"], client: httpx.Client | None = None) -> str | None:
    """Back-compat: the first auto-picked model."""
    models = pick_free_openrouter_models(kind, "", client)
    return models[0] if models else None


def router_model(prefix: str, task: Task) -> str:
    """Model a fallback router uses for a task. For photos, <PREFIX>_VISION_MODEL wins when
    set; "none" keeps a text-only router out of the photo-reading chain."""
    if task == "vision":
        vision = _env(f"{prefix}_VISION_MODEL")
        if vision.lower() in ("none", "-", "off"):
            return ""
        if vision:
            return vision
    return _env(f"{prefix}_MODEL")


# OpenRouter request field: route only to providers that do not store or train on prompts
NO_DATA_COLLECTION = {"provider": {"data_collection": "deny"}}
# "openrouter-zdr": every request forces Zero Data Retention endpoints (docs/DECISIONS.md quotes OpenRouter's
# docs). Only with this in the body is OpenRouter allowed to see patient content.
ZDR_ROUTING = {"provider": {"zdr": True, "data_collection": "deny"}}
# the one free ZDR chat endpoint on OpenRouter's list (Dec 2026); OPENROUTER_ZDR_MODEL picks another
OPENROUTER_ZDR_MODEL = "z-ai/glm-5.3:free"

# reads medicine photos when NVIDIA fails (the scan only, agent.py); OPENROUTER_ZDR_VISION_MODEL picks another, "off" = none
OPENROUTER_ZDR_VISION_MODEL = "openai/gpt-6-luna"
OPENAI_BASE = "https://api.openai.com/v1"
OPENAI_VISION_MODEL = "gpt-6-luna"


def zdr_forced(body: dict) -> bool:
    provider = body.get("provider") or {}
    return provider.get("zdr") is True and provider.get("data_collection") == "deny"


def private_vision() -> bool:
    """Photos (prescription headers can carry a patient's name) go only to providers we trust not
    to keep them. On by default for a real (non-demo) server; PRIVATE_VISION=0/1 overrides."""
    flag = _env("PRIVATE_VISION").lower()
    if flag in ("0", "false", "no", "off"):
        return False
    if flag in ("1", "true", "yes", "on"):
        return True
    return _env("DEMO_MODE").lower() not in ("1", "true", "yes")


def vision_allowed() -> set[str] | None:
    """Provider names allowed to see photos, or None for no restriction."""
    if not private_vision():
        return None
    return {x.strip().lower() for x in (_env("VISION_PROVIDERS") or "nvidia,ollama,openai,openrouter-zdr").split(",") if x.strip()}


_LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", "0.0.0.0", "host.docker.internal")


def ollama_off() -> bool:
    """Skip Ollama quietly when it cannot be used from here: a localhost URL on Render (RENDER is set
    there), or a tunnel to the laptop (docs/OLLAMA_TUNNEL.md) that is not https or has no OLLAMA_TUNNEL_TOKEN,
    which the gate in front of Ollama requires. An unreachable tunnel fails like any provider (breaker)."""
    if _env("OLLAMA_DISABLED").lower() in ("1", "true"):
        return True
    url = httpx.URL(_env("OLLAMA_BASE_URL") or "http://localhost:11434")
    if url.host in _LOCAL_HOSTS:
        return bool(_env("RENDER"))
    return url.scheme != "https" or not _env("OLLAMA_TUNNEL_TOKEN")


def ollama_headers() -> dict[str, str]:
    """The tunnel gate's header (scripts/ollama_gate.py); sent to Ollama only, never to another provider."""
    token = _env("OLLAMA_TUNNEL_TOKEN")
    return {"X-Ollama-Token": token} if token else {}


def demo_mode() -> bool:
    """The demo instance (made-up patients only). Off = a pilot with real families."""
    return _env("DEMO_MODE").lower() in ("1", "true", "yes")


def synthetic_only() -> bool:
    """Every household is made up (the demo API only). The ONLY switch that lets patient-page questions reach
    may_log providers; DEMO_MODE alone does not. main.py refuses to start if a real household exists."""
    return _env("SYNTHETIC_DATA_ONLY").lower() in ("1", "true", "yes")


# SYNTHETIC_DATA_ONLY only: may_log providers that may get patient-page questions, after redaction (never photos)
DEMO_PATIENT_OK = frozenset({"nararouter", "explab"})


def mode_line() -> str:
    flags = f"DEMO_MODE={int(demo_mode())} SYNTHETIC_DATA_ONLY={int(synthetic_only())}"
    if synthetic_only():
        return (f"mode: {flags}: made-up patients only: patient-page questions may also go to nararouter and "
                "explab, after redaction; photos only to no_retention or local providers")
    return f"mode: {flags}: patient content only to no_retention or local providers"


def configured_providers(task: Task, client: httpx.Client | None = None) -> list[Provider]:
    kind = "vision" if task == "vision" else "text"
    allowed = vision_allowed() if task == "vision" else None
    out: list[Provider] = []
    # NVIDIA's own API leads: in testing it read cut strips correctly where the free
    # OpenRouter copies did not, and wrote clean Bangla. NVIDIA_VISION_MODEL for photos.
    if (key := _env("NVIDIA_API_KEY")) and (model := router_model("NVIDIA", task)):
        out.append(Provider("nvidia", (_env("NVIDIA_BASE_URL") or NVIDIA_BASE).rstrip("/"), key, model))
    if (key := _env("OPENROUTER_API_KEY")) and (allowed is None or "openrouter" in allowed):
        env_model = _env("OPENROUTER_VISION_MODEL" if kind == "vision" else "OPENROUTER_TEXT_MODEL")
        models = ([env_model] if env_model else []) + free_models_now(kind, key, client)
        for m in dict.fromkeys(models):  # keep order, drop repeats
            out.append(Provider("openrouter", OPENROUTER_BASE, key, m))
    for prefix in ("NARAROUTER", "EXPLAB", "AGENTROUTER"):
        base, key, model = _env(f"{prefix}_BASE_URL"), _env(f"{prefix}_API_KEY"), router_model(prefix, task)
        if base and key and model:
            out.append(Provider(prefix.lower(), base.rstrip("/"), key, model))
    ollama_model = _env("OLLAMA_VISION_MODEL") if task == "vision" else _env("OLLAMA_MODEL")
    if (base := _env("OLLAMA_BASE_URL")) and ollama_model and not ollama_off():
        ollama = Provider("ollama", base.rstrip("/"), "ollama", ollama_model)
        if task in LOCAL_FIRST:
            out.insert(0, ollama)  # private and local first for Bangla explanations
        else:
            out.append(ollama)
    if allowed is not None:
        out = [p for p in out if p.name in allowed]
    if task == "vision":  # a photo never goes to a provider that may keep it, in any mode (demo included)
        out = [p for p in out if privacy(p.name) != "may_log"]
    # the user's chosen model goes first; the rest of the chain stays as the fallback
    if (pref := _preferred.get(kind)) and task not in LOCAL_FIRST:
        chosen = [p for p in out if (p.name, p.model) == pref]
        out = chosen + [p for p in out if (p.name, p.model) != pref]
    return out


def provider_names(task: Task) -> list[str]:
    """For /health: names only, never keys. Does not trigger model auto-pick."""
    names = _provider_names(task)
    allowed = vision_allowed() if task == "vision" else None
    if task == "vision":
        names = [n for n in names if privacy(n) != "may_log"]
    return names if allowed is None else [n for n in names if n in allowed]


def _provider_names(task: Task) -> list[str]:
    names = []
    if _env("NVIDIA_API_KEY") and router_model("NVIDIA", task):
        names.append("nvidia")
    if _env("OPENROUTER_API_KEY"):
        names.append("openrouter")
        if "openrouter-zdr" in chain_names(chain_spec(task)):
            names.append("openrouter-zdr")
    names += [p.lower() for p in ("NARAROUTER", "EXPLAB", "AGENTROUTER")
              if _env(f"{p}_BASE_URL") and _env(f"{p}_API_KEY") and router_model(p, task)]
    if _env("OLLAMA_BASE_URL") and (_env("OLLAMA_VISION_MODEL") if task == "vision" else _env("OLLAMA_MODEL")) \
            and not ollama_off():
        names.insert(0 if task in LOCAL_FIRST else len(names), "ollama")
    return names


def cache_key(task: str, model: str, messages: list[dict]) -> str:
    raw = json.dumps([task, model, messages], sort_keys=True, ensure_ascii=False)
    return "llm:" + hashlib.sha256(raw.encode()).hexdigest()


# ---- fallback chains -------------------------------------------------------------------------

@dataclass(frozen=True)
class ChainSpec:
    name: str
    env: str
    default: str  # comma-separated provider names; "" = every configured provider in the usual order
    budget_s: float
    first_timeout_s: float
    other_timeout_s: float
    demo_default: str = ""  # the default with SYNTHETIC_DATA_ONLY, when it differs


CHAINS = {
    # a family is waiting: 8 s in all, the first provider gets 6 s, the rest 3 s each (the only allowed one: all 8).
    # Pilot: nvidia, ollama (the laptop, through the tunnel), nararouter, openrouter-zdr, then the fixed answer.
    # nararouter is may_log: the privacy rule skips it for patient-page questions, so it serves general how-to only.
    # SYNTHETIC_DATA_ONLY (made-up patients): explab joins too, and both may take patient-page questions.
    "sathi": ChainSpec("sathi", "SATHI_CHAIN", "nvidia,ollama,nararouter,openrouter-zdr", 8, 6, 3,
                       demo_default="nvidia,ollama,nararouter,explab,openrouter-zdr"),
    "explain": ChainSpec("explain", "EXPLAIN_CHAIN", "nvidia,ollama", 60, 45, 30),
    "vision": ChainSpec("vision", "VISION_CHAIN", "nvidia", 90, 60, 60),
    "text": ChainSpec("text", "TEXT_CHAIN", "", 120, 60, 60),
}
TASK_CHAIN = {"sathi": "sathi", "explain_bn": "explain", "clinical": "explain", "vision": "vision", "text": "text"}

# Who may keep what we send. NVIDIA (build.nvidia.com hosted API) is treated as not keeping prompts: the
# pilot already sends it photos. Its trial terms are unclear, so NVIDIA_PRIVACY=may_log turns that off.
# OpenRouter and the free routers may keep prompts; openrouter-zdr forces ZDR in every request (and a request
# with patient content is refused unless it does). Ollama runs locally. <NAME>_PRIVACY overrides each.
PRIVACY = {"nvidia": "no_retention", "openai": "may_log", "openrouter": "may_log", "openrouter-zdr": "no_retention",
           "nararouter": "may_log", "explab": "may_log", "agentrouter": "may_log", "ollama": "local"}


def privacy(name: str) -> fallback.Privacy:
    value = _env(f"{name.upper().replace('-', '_')}_PRIVACY").lower()
    if value in ("no_retention", "may_log", "local"):
        return value  # type: ignore[return-value]
    return PRIVACY.get(name, "may_log")  # type: ignore[return-value]


def chain_spec(task: str) -> ChainSpec:
    return CHAINS[TASK_CHAIN.get(task, "text")]


def chain_names(spec: ChainSpec) -> list[str]:
    default = spec.demo_default if spec.demo_default and synthetic_only() else spec.default
    return [n.strip().lower() for n in (_env(spec.env) or default).split(",") if n.strip()]


def _order(providers: list[Provider], spec: ChainSpec) -> list[Provider]:
    names = chain_names(spec)
    if not names:
        return providers
    return sorted((p for p in providers if p.name in names), key=lambda p: names.index(p.name))


def zdr_providers(spec: ChainSpec) -> list[Provider]:
    """OpenRouter with ZDR forced: only in a chain that names "openrouter-zdr", and never in the photo chain."""
    key = _env("OPENROUTER_API_KEY")
    if not key or spec.name == "vision" or "openrouter-zdr" not in chain_names(spec):
        return []
    return [Provider("openrouter-zdr", OPENROUTER_BASE, key, _env("OPENROUTER_ZDR_MODEL") or OPENROUTER_ZDR_MODEL)]


def photo_backup() -> Provider | None:
    """Who reads a medicine photo when NVIDIA fails: OpenAI where it has a key, else OpenRouter with ZDR forced."""
    allowed = vision_allowed()
    # OpenAI may keep API data for 30 days (the scan and privacy pages say so): remove its key to stop sending photos
    if (key := _env("OPENAI_API_KEY")) and (allowed is None or "openai" in allowed):
        return Provider("openai", OPENAI_BASE, key, _env("OPENAI_VISION_MODEL") or OPENAI_VISION_MODEL)
    key, model = _env("OPENROUTER_API_KEY"), _env("OPENROUTER_ZDR_VISION_MODEL") or OPENROUTER_ZDR_VISION_MODEL
    if not key or model.lower() == "off" or privacy("openrouter-zdr") == "may_log" \
            or (allowed is not None and "openrouter-zdr" not in allowed):
        return None
    return Provider("openrouter-zdr", OPENROUTER_BASE, key, model)


def chain_providers(task: Task, client: httpx.Client | None = None) -> list[Provider]:
    """Configured providers (a missing key or base URL drops one quietly), in the chain's order."""
    spec = chain_spec(task)
    return _order(configured_providers(task, client) + zdr_providers(spec), spec)


def photo_providers(providers: list[Provider]) -> list[Provider]:
    """For the one caller that talks to vision models itself (the pydantic-ai shelf reader):
    VISION_CHAIN order, and never a provider that may keep the photo."""
    return [p for p in _order(providers, CHAINS["vision"]) if privacy(p.name) != "may_log"]


class Router:
    def __init__(self, store=None, client: httpx.Client | None = None, timeout: float = 60):
        self.store = store
        self.client = client or httpx.Client(timeout=timeout)

    def chat(self, task: Task, messages: list[dict], *, json_mode: bool = False, temperature: float = 0,
             budget_s: float | None = None, validate: Callable[[str], Any] | None = None, patient: bool = True,
             redact: list[str] | tuple[str, ...] = ()) -> RouterResult:
        """Runs the task's FallbackChain. validate(text) -> value raises ValueError (schema) or
        GuardFailure to move on to the next provider. patient=False only for requests with no
        patient data (general how-to Sathi questions, brand lookups); photos are always patient
        content. Raises NoProviderAvailable when the chain ends in its final step: every caller then
        answers with its own fixed text, never another model."""
        from .. import guard  # guard imports this module

        spec = chain_spec(task)
        providers = chain_providers(task, self.client)
        if not providers:
            raise NoProviderAvailable(f"no provider configured for task {task!r}")
        twice = Counter(p.name for p in providers)
        names = [p.name if twice[p.name] == 1 else f"{p.name}:{p.model}" for p in providers]
        by_name = dict(zip(names, providers))
        cached: set[str] = set()
        keys: dict[str, str] = {}
        steps = [fallback.Provider(name=n, kind="vision" if spec.name == "vision" else "text",
                                   call=self._caller(n, p, task, json_mode, temperature, cached, keys,
                                                     patient or spec.name == "vision"),
                                   timeout_s=spec.first_timeout_s if i == 0 else spec.other_timeout_s,
                                   privacy=privacy(p.name), model=p.model)
                 for i, (n, p) in enumerate(zip(names, providers))]

        def check(text: str) -> Any:
            if problems := guard.chain_problems(text):
                raise fallback.GuardFailure(", ".join(problems))
            return validate(text) if validate else text

        out = fallback.FallbackChain(spec.name, steps, spec.budget_s if budget_s is None else budget_s,
                                     final=lambda: None).invoke(
            messages, validate=check, patient_content=patient or spec.name == "vision",
            redact=lambda m: redact_messages(m, redact),
            patient_ok=DEMO_PATIENT_OK if synthetic_only() and spec.name != "vision" else ())
        if out.provider == "final":
            raise NoProviderAvailable("all providers failed: " + "; ".join(
                f"{a.provider}: {a.outcome}" for a in out.attempts))
        p, hit = by_name[out.provider], out.provider in cached
        last_used[task] = {"provider": p.name, "model": p.model, "at": time.time(), **({"cached": True} if hit else {})}
        if self.store is not None and not hit:
            self.store.cache_set(keys[out.provider], out.text)  # only answers that passed every check
        return RouterResult(out.text, p.name, p.model, cached=hit, value=out.value)

    def _caller(self, name: str, p: Provider, task: str, json_mode: bool, temperature: float,
                cached: set[str], keys: dict[str, str], patient: bool) -> Callable[[list[dict], float], str]:
        def call(messages: list[dict], timeout_s: float) -> str:
            key = keys[name] = cache_key(task, p.model, messages)
            if self.store is not None and (hit := self.store.cache_get(key)) is not None:
                cached.add(name)
                return hit
            body: dict = {"model": p.model, "messages": messages, "temperature": temperature}
            if json_mode and p.name != "ollama":
                body["response_format"] = {"type": "json_object"}
            if p.name == "openrouter":
                body.update(NO_DATA_COLLECTION)
            elif p.name == "openrouter-zdr":
                body.update(ZDR_ROUTING)
            if patient and p.base_url == OPENROUTER_BASE and not zdr_forced(body):
                raise fallback.ProviderError("refused:privacy")  # never sent: OpenRouter sees patient content only with ZDR
            headers = {"Authorization": f"Bearer {p.api_key}", **(ollama_headers() if p.name == "ollama" else {})}
            try:
                r = self.client.post(f"{p.base_url}/chat/completions", json=body, headers=headers, timeout=timeout_s)
            except httpx.TimeoutException as e:
                raise fallback.ProviderError("timeout") from e
            except httpx.HTTPError as e:  # connection refused (e.g. Ollama not running), TLS, ...
                raise fallback.ProviderError("connection") from e
            if r.status_code >= 400:
                raise fallback.ProviderError("429" if r.status_code == 429 else "5xx" if r.status_code >= 500 else "4xx")
            try:
                return r.json()["choices"][0]["message"]["content"] or ""
            except (KeyError, IndexError, TypeError, ValueError) as e:
                raise ValueError("malformed response") from e
        return call


def parse_json(text: str) -> dict:
    """Models sometimes wrap JSON in ``` fences or prose; take the outermost object."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in model output")
    return json.loads(text[start:end + 1])
