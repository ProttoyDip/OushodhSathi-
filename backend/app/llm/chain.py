"""A fallback chain modelled on LangChain's Runnable.with_fallbacks(), in our own code.

Providers are tried in order. The chain moves to the next one on a timeout, 429, 5xx, connection
error, or an answer that is empty, fails the caller's schema, or fails the guard. No provider is
tried twice in one request. Once total_budget_s is spent the chain stops and returns final(),
which is always fixed text, never another model.

Privacy: a request with patient content never reaches a provider marked "may_log".
Circuit breaker: a provider that fails 3 times in 5 minutes is skipped for 60 s, then one request makes a
test call; if it fails the provider is skipped for another 60 s (in memory). A timeout in the first 60 s
after the process starts (Render waking up) is a cold-start miss, not a failure.
Budget: when only one provider is allowed for a request, it gets the whole budget.
Logging: one line per request (chain, who answered, each attempt's outcome and ms). Never the
prompt, the answer or anything about the patient.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Collection, Literal

import httpx

log = logging.getLogger("oushodh.chain")

Privacy = Literal["no_retention", "may_log", "local"]
Kind = Literal["text", "vision"]

# outcomes that mean the provider itself is down or refusing; an answer that fails our checks does not count
BREAKER_OUTCOMES = {"timeout", "429", "5xx", "connection", "4xx"}
# a call with less time than this left cannot finish: the family gets the fixed answer instead
MIN_CALL_S = 1.0


class ProviderError(Exception):
    """A provider failed in a way the chain should step past. reason: timeout | 429 | 5xx | 4xx | connection."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class GuardFailure(ValueError):
    """The answer reached us but must not be shown (advice, free-form emergency wording, ...)."""


@dataclass
class Provider:
    name: str
    kind: Kind
    call: Callable[[Any, float], str]  # (payload, timeout_s) -> raw text
    timeout_s: float
    privacy: Privacy
    enabled: bool = True
    model: str = ""


@dataclass
class Attempt:
    provider: str
    outcome: str  # ok | timeout | cold-start | 429 | 5xx | 4xx | connection | empty | invalid | guard | budget | skipped:*
    ms: int = 0


@dataclass
class ChainResult:
    value: Any
    provider: str  # the provider that answered, or "final"
    model: str = ""
    text: str = ""
    attempts: list[Attempt] = field(default_factory=list)
    ms: int = 0


class Breaker:
    def __init__(self, failures: int = 3, window_s: float = 300, cooldown_s: float = 60, cold_start_s: float = 60,
                 clock: Callable[[], float] = time.monotonic):
        self.failures, self.window_s, self.cooldown_s, self.clock = failures, window_s, cooldown_s, clock
        self.cold_start_s, self.started = cold_start_s, clock()
        self._recent: dict[str, deque[float]] = defaultdict(deque)
        self._open_until: dict[str, float] = {}
        self._trial_until: dict[str, float] = {}  # one test call in flight after the cooldown
        self._lock = threading.Lock()

    def cold(self) -> bool:
        """Within cold_start_s of the process starting: a timeout then is a slow start, not a failure."""
        return self.clock() - self.started < self.cold_start_s

    def is_open(self, name: str) -> bool:
        """False lets the call go ahead. After the cooldown the first caller gets False and makes the one
        test call; everyone else is skipped until it reports back (or a cooldown passes)."""
        now = self.clock()
        with self._lock:
            if self._trial_until.get(name, 0) > now:
                return True
            if name in self._open_until:
                if self._open_until[name] > now:
                    return True
                del self._open_until[name]
                self._trial_until[name] = now + self.cooldown_s
            return False

    def failed(self, name: str) -> None:
        now = self.clock()
        with self._lock:
            if self._trial_until.pop(name, None) is not None:  # the test call failed: open again
                self._open_until[name] = now + self.cooldown_s
                return
            recent = self._recent[name]
            recent.append(now)
            while recent and recent[0] <= now - self.window_s:
                recent.popleft()
            if len(recent) >= self.failures:
                self._open_until[name] = now + self.cooldown_s
                recent.clear()

    def succeeded(self, name: str) -> None:
        with self._lock:
            self._recent.pop(name, None)
            self._trial_until.pop(name, None)

    def answered(self, name: str) -> None:
        """A reply we could not use (empty, invalid, guard) or a cold-start miss: not a failure, and
        a test call that ends this way does not hold the provider open."""
        with self._lock:
            self._trial_until.pop(name, None)

    def reset(self) -> None:
        with self._lock:
            self._recent.clear()
            self._open_until.clear()
            self._trial_until.clear()


BREAKER = Breaker()  # one per process, shared by every chain: a provider that is down is down for all
# Each call runs here so the chain can stop waiting at its deadline: httpx timeouts are per phase
# (connect, then read), so a call can run past them. A call we stop waiting for still ends at httpx's own timeout.
_CALLS = ThreadPoolExecutor(max_workers=32, thread_name_prefix="llm-call")


def _reason(e: Exception) -> str:
    if isinstance(e, ProviderError):
        return e.reason
    if isinstance(e, (TimeoutError, httpx.TimeoutException)):
        return "timeout"
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        return "429" if code == 429 else "5xx" if code >= 500 else "4xx"
    return "connection"  # httpx.HTTPError, ConnectionError, OSError


class FallbackChain:
    def __init__(self, name: str, providers: list[Provider], total_budget_s: float, final: Callable[[], Any],
                 breaker: Breaker = BREAKER, clock: Callable[[], float] = time.monotonic):
        self.name, self.providers, self.total_budget_s, self.final = name, providers, total_budget_s, final
        self.breaker, self.clock = breaker, clock

    def invoke(self, payload: Any, *, validate: Callable[[str], Any] | None = None, patient_content: bool = True,
               redact: Callable[[Any], Any] | None = None, patient_ok: Collection[str] = ()) -> ChainResult:
        """patient_content defaults to True: only a caller that knows the request carries no patient
        data may open the chain to may_log providers. patient_ok names may_log providers that may still
        get this (redacted) patient content: the demo instance's made-up patients only."""
        if redact is not None:
            payload = redact(payload)  # once, so every provider sees the same redacted input
        start = self.clock()
        attempts: list[Attempt] = []
        tried: set[str] = set()
        def blocked(p: Provider) -> bool:
            return patient_content and p.privacy == "may_log" and p.name not in patient_ok

        allowed = {p.name for p in self.providers if p.enabled and not blocked(p)}
        for p in self.providers:
            if not p.enabled or p.name in tried:
                continue
            tried.add(p.name)
            if blocked(p):
                attempts.append(Attempt(p.name, "skipped:privacy"))
                continue
            left = self.total_budget_s - (self.clock() - start)
            if left < MIN_CALL_S:  # before the breaker: a test call is only claimed when it can run
                attempts.append(Attempt(p.name, "budget"))
                break
            if self.breaker.is_open(p.name):
                attempts.append(Attempt(p.name, "skipped:breaker"))
                continue
            t0 = self.clock()
            outcome, value, text = "ok", None, ""
            try:
                wait = left if len(allowed) == 1 else min(p.timeout_s, left)  # the only one: the whole budget
                text = _CALLS.submit(p.call, payload, wait).result(timeout=wait) or ""
                if not text.strip():
                    outcome = "empty"
                else:
                    value = validate(text) if validate else text
            except GuardFailure:
                outcome = "guard"
            except ValueError:  # includes pydantic's ValidationError
                outcome = "invalid"
            except Exception as e:  # noqa: BLE001 - any provider failure moves on; the reason is logged
                outcome = _reason(e)
            if outcome == "timeout" and self.breaker.cold():
                outcome = "cold-start"
            attempts.append(Attempt(p.name, outcome, int((self.clock() - t0) * 1000)))
            if outcome == "ok":
                self.breaker.succeeded(p.name)
                return self._done(ChainResult(value, p.name, p.model, text, attempts), start)
            if outcome in BREAKER_OUTCOMES:
                self.breaker.failed(p.name)
            else:
                self.breaker.answered(p.name)
        return self._done(ChainResult(self.final(), "final", "", "", attempts), start)

    def _done(self, result: ChainResult, start: float) -> ChainResult:
        result.ms = int((self.clock() - start) * 1000)
        steps = ",".join(f"{a.provider}:{a.outcome}:{a.ms}ms" for a in result.attempts) or "none"
        log.info("chain=%s answered=%s total=%dms attempts=%s", self.name, result.provider, result.ms, steps)
        return result
