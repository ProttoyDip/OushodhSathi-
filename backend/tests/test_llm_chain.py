"""FallbackChain: our own Runnable.with_fallbacks(). Fake providers and a fake clock, no network."""
import logging

import pytest

from app.llm.chain import Breaker, FallbackChain, GuardFailure, Provider, ProviderError


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(name, fn, *, privacy="no_retention", timeout=3.0, enabled=True):
    return Provider(name=name, kind="text", call=fn, timeout_s=timeout, privacy=privacy, enabled=enabled)


def answers(text, seen=None):
    def call(payload, timeout_s):
        if seen is not None:
            seen.append(payload)
        return text
    return call


def fails(reason, seen=None):
    def call(payload, timeout_s):
        if seen is not None:
            seen.append(payload)
        raise ProviderError(reason)
    return call


def chain(providers, clock=None, budget=8.0, breaker=None):
    clock = clock or Clock()
    return FallbackChain("test", providers, total_budget_s=budget, final=lambda: "FIXED",
                         breaker=breaker or Breaker(clock=clock, cold_start_s=0), clock=clock)  # a warm process


def outcomes(result):
    return [(a.provider, a.outcome) for a in result.attempts]


def test_first_fails_second_answers():
    out = chain([make("a", fails("5xx")), make("b", answers("hello"))]).invoke("q")
    assert out.value == "hello" and out.provider == "b"
    assert outcomes(out) == [("a", "5xx"), ("b", "ok")]


def test_all_fail_gives_the_fixed_final():
    out = chain([make("a", fails("429")), make("b", fails("connection"))]).invoke("q")
    assert out.value == "FIXED" and out.provider == "final"


@pytest.mark.parametrize("exc,reason", [(TimeoutError(), "timeout"), (ConnectionError(), "connection")])
def test_plain_exceptions_count_as_failures(exc, reason):
    def boom(payload, timeout_s):
        raise exc
    out = chain([make("a", boom), make("b", answers("ok"))]).invoke("q")
    assert outcomes(out)[0] == ("a", reason) and out.provider == "b"


def test_empty_and_invalid_output_move_on():
    def strict(text):
        if text != "good":
            raise ValueError("schema")
        return text.upper()
    out = chain([make("a", answers("  ")), make("b", answers("bad")), make("c", answers("good"))]).invoke(
        "q", validate=strict)
    assert outcomes(out) == [("a", "empty"), ("b", "invalid"), ("c", "ok")] and out.value == "GOOD"


def test_guard_failing_output_moves_to_the_next_provider():
    def guard(text):
        if "stop" in text:
            raise GuardFailure("stop/start/change instruction")
        return text
    out = chain([make("a", answers("stop the tablet")), make("b", answers("open the passport"))]).invoke(
        "q", validate=guard)
    assert outcomes(out) == [("a", "guard"), ("b", "ok")] and out.value == "open the passport"


def test_budget_runs_out_mid_chain_and_total_time_stays_within_it():
    clock = Clock()
    given = []

    def slow(payload, timeout_s):
        given.append(timeout_s)
        clock.t += timeout_s  # waits the whole timeout, then times out
        raise TimeoutError()

    start = clock()
    out = chain([make("a", slow, timeout=6), make("b", slow, timeout=3), make("c", answers("late"), timeout=3)],
                clock=clock, budget=8).invoke("q")
    assert out.provider == "final" and out.value == "FIXED"
    assert given == [6, 2]  # the second provider only gets what is left of the 8 s
    assert clock() - start <= 8
    assert ("c", "budget") in outcomes(out)


def test_429_is_skipped_and_the_breaker_opens_after_three():
    clock = Clock()
    breaker = Breaker(clock=clock)
    seen = []
    providers = [make("a", fails("429", seen)), make("b", answers("ok"))]
    for _ in range(3):
        out = chain(providers, clock, breaker=breaker).invoke("q")
        assert out.provider == "b"
        clock.t += 10
    assert len(seen) == 3
    out = chain(providers, clock, breaker=breaker).invoke("q")
    assert ("a", "skipped:breaker") in outcomes(out) and len(seen) == 3  # not called while open
    clock.t += 121  # open for 2 minutes, then tried again
    chain(providers, clock, breaker=breaker).invoke("q")
    assert len(seen) == 4


def test_failures_spread_over_more_than_five_minutes_do_not_open_the_breaker():
    clock = Clock()
    breaker = Breaker(clock=clock)
    seen = []
    providers = [make("a", fails("5xx", seen)), make("b", answers("ok"))]
    for _ in range(4):
        chain(providers, clock, breaker=breaker).invoke("q")
        clock.t += 160
    assert len(seen) == 4


def test_invalid_output_does_not_count_towards_the_breaker():
    clock = Clock()
    breaker = Breaker(clock=clock)
    seen = []

    def strict(text):
        raise ValueError("schema")
    for _ in range(4):
        chain([make("a", answers("x", seen))], clock, breaker=breaker).invoke("q", validate=strict)
    assert len(seen) == 4  # a model that answers is not down


def test_patient_content_never_reaches_a_may_log_provider():
    logged, private = [], []
    providers = [make("cloud", answers("from cloud", logged), privacy="may_log"),
                 make("local", answers("from local", private), privacy="local")]
    out = chain(providers).invoke("patient question", patient_content=True)
    assert logged == [] and out.provider == "local"
    assert ("cloud", "skipped:privacy") in outcomes(out)
    out = chain(providers).invoke("how do I print the passport?", patient_content=False)
    assert out.provider == "cloud"  # a general how-to question may use it


def test_patient_content_is_the_default():
    seen = []
    out = chain([make("cloud", answers("x", seen), privacy="may_log")]).invoke("q")
    assert seen == [] and out.provider == "final"


def test_redaction_happens_once_before_the_first_attempt():
    calls, seen = [], []

    def redact(payload):
        calls.append(payload)
        return payload.replace("01711000000", "[ফোন]")

    out = chain([make("a", fails("timeout", seen)), make("b", answers("ok", seen))]).invoke(
        "call 01711000000", redact=redact)
    assert calls == ["call 01711000000"]
    assert seen == ["call [ফোন]", "call [ফোন]"]  # every provider gets the same redacted input
    assert out.provider == "b"


def test_the_same_provider_is_never_tried_twice_in_one_request():
    seen = []
    out = chain([make("a", fails("5xx", seen)), make("a", fails("5xx", seen)), make("b", answers("ok"))]).invoke("q")
    assert len(seen) == 1 and out.provider == "b"


def test_disabled_providers_are_not_called():
    seen = []
    out = chain([make("a", answers("x", seen), enabled=False), make("b", answers("ok"))]).invoke("q")
    assert seen == [] and out.provider == "b"


def test_one_log_line_per_request_without_prompt_text(caplog):
    caplog.set_level(logging.INFO, logger="oushodh.chain")
    chain([make("a", fails("429")), make("b", answers("secret answer"))]).invoke("Rahima 01711000000 question")
    lines = [r.getMessage() for r in caplog.records if r.name == "oushodh.chain"]
    assert len(lines) == 1
    line = lines[0]
    assert "chain=test" in line and "answered=b" in line and "a:429:" in line and "ms" in line
    assert "Rahima" not in line and "01711" not in line and "secret" not in line


def test_final_is_logged_as_final(caplog):
    caplog.set_level(logging.INFO, logger="oushodh.chain")
    chain([make("a", fails("5xx"))]).invoke("q")
    assert any("answered=final" in r.getMessage() for r in caplog.records)


def test_a_provider_that_overruns_its_timeout_is_cut_off_at_the_budget():
    """httpx timeouts are per phase (connect, then read): a call can run past them. The chain stops
    waiting at the deadline itself, so a family never waits longer than the budget."""
    import time

    def stuck(payload, timeout_s):
        time.sleep(3)
        return "late"

    start = time.monotonic()
    out = FallbackChain("test", [make("a", stuck, timeout=6), make("b", answers("too late"))],
                        total_budget_s=1.5, final=lambda: "FIXED", breaker=Breaker(cold_start_s=0)).invoke("q")
    took = time.monotonic() - start
    assert out.provider == "final" and out.value == "FIXED"
    assert took < 2.0
    assert outcomes(out)[0] == ("a", "timeout")


# ---- the only allowed provider, cold starts, one test call after the breaker opens -------------

def test_the_only_allowed_provider_gets_the_whole_budget():
    given = []

    def rec(payload, timeout_s):
        given.append(timeout_s)
        return "hi"
    providers = [make("cloud", answers("x"), privacy="may_log", timeout=6), make("private", rec, timeout=6)]
    out = chain(providers, budget=8).invoke("q", patient_content=True)
    assert out.provider == "private" and given == [8]


def test_two_allowed_providers_keep_their_own_timeouts():
    given = []

    def rec(payload, timeout_s):
        given.append(timeout_s)
        raise ProviderError("5xx")
    chain([make("a", rec, timeout=6), make("b", rec, timeout=3)], budget=8).invoke("q")
    assert given == [6, 3]  # each its own timeout (the fake clock does not move, so 8 s are always left)


def test_timeouts_in_the_first_60_s_are_cold_start_misses():
    clock = Clock()
    breaker = Breaker(clock=clock)  # the process (Render waking up) starts now
    seen = []
    providers = [make("a", fails("timeout", seen)), make("b", answers("ok"))]
    for _ in range(4):
        out = chain(providers, clock, breaker=breaker).invoke("q")
        assert ("a", "cold-start") in outcomes(out) and out.provider == "b"
        clock.t += 14
    assert len(seen) == 4  # never skipped: a slow start is not a failure
    clock.t = 1061
    for _ in range(3):
        assert ("a", "timeout") in outcomes(chain(providers, clock, breaker=breaker).invoke("q"))
        clock.t += 1
    assert ("a", "skipped:breaker") in outcomes(chain(providers, clock, breaker=breaker).invoke("q"))


def test_429_during_a_cold_start_still_counts():
    clock = Clock()
    breaker = Breaker(clock=clock)
    providers = [make("a", fails("429")), make("b", answers("ok"))]
    for _ in range(3):
        chain(providers, clock, breaker=breaker).invoke("q")
    assert ("a", "skipped:breaker") in outcomes(chain(providers, clock, breaker=breaker).invoke("q"))


def test_an_open_breaker_lets_one_test_call_through_after_60_s():
    clock = Clock()
    breaker = Breaker(clock=clock)
    up, seen = {"ok": False}, []

    def flaky(payload, timeout_s):
        seen.append(clock())
        if not up["ok"]:
            raise ProviderError("5xx")
        return "back"
    providers = [make("a", flaky), make("b", answers("ok"))]
    for _ in range(3):
        chain(providers, clock, breaker=breaker).invoke("q")
    clock.t += 30
    assert ("a", "skipped:breaker") in outcomes(chain(providers, clock, breaker=breaker).invoke("q"))
    clock.t += 31  # 61 s after it opened: one test call
    assert ("a", "5xx") in outcomes(chain(providers, clock, breaker=breaker).invoke("q"))
    assert len(seen) == 4
    clock.t += 30  # the test call failed: open for another 60 s
    assert ("a", "skipped:breaker") in outcomes(chain(providers, clock, breaker=breaker).invoke("q"))
    clock.t += 31
    up["ok"] = True
    assert chain(providers, clock, breaker=breaker).invoke("q").provider == "a"  # test call passed: closed
    assert chain(providers, clock, breaker=breaker).invoke("q").provider == "a"


def test_only_one_request_makes_the_test_call():
    clock = Clock()
    breaker = Breaker(clock=clock)
    for _ in range(3):
        breaker.failed("a")
    assert breaker.is_open("a")
    clock.t += 61
    assert breaker.is_open("a") is False  # this request makes the test call
    assert breaker.is_open("a") is True   # others keep skipping while it runs
    breaker.succeeded("a")
    assert breaker.is_open("a") is False and breaker.is_open("a") is False


def test_patient_ok_names_may_log_providers_a_request_may_still_use():
    seen = []
    providers = [make("nara", answers("demo answer", seen), privacy="may_log"),
                 make("other", answers("x"), privacy="may_log")]
    out = chain(providers).invoke("redacted", patient_content=True, patient_ok={"nara"})
    assert out.provider == "nara" and seen == ["redacted"]
    out = chain(providers[1:]).invoke("redacted", patient_content=True, patient_ok={"nara"})
    assert out.provider == "final"
