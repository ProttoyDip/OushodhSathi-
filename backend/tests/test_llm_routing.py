"""Every model call goes through a FallbackChain: chain order from env, privacy routing, one guard
on every step, redaction once, fixed text as the final answer. Real Router, mocked HTTP."""
import io
import json

import httpx
import pytest

from app import clinical, guard, llm_router, sathi
from app.explain import DOCTOR_EXPLAINS, PHARMACIST_EXPLAINS, SAFETY_SENTENCE, explain_flag, last_resort, template
from app.llm_router import NoProviderAvailable, Router, chain_providers, photo_providers
from app.models import MedicineItem, Patient, StoredFlag

HOSTS = {"integrate.api.nvidia.com": "nvidia", "nara.example": "nararouter", "explab.example": "explab",
         "openrouter.ai": "openrouter", "laptop.trycloudflare.com": "ollama"}
SAFE_BN = "পাসপোর্ট পাতায় গিয়ে প্রিন্ট বোতাম চাপুন।"


@pytest.fixture
def pilot(monkeypatch):
    """DEMO_MODE off: real families, the strict privacy rule."""
    monkeypatch.setenv("DEMO_MODE", "0")


@pytest.fixture
def three(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    monkeypatch.setenv("NVIDIA_MODEL", "nv/text")
    monkeypatch.setenv("NVIDIA_VISION_MODEL", "nv/vision")
    monkeypatch.setenv("NARAROUTER_BASE_URL", "https://nara.example/v1")
    monkeypatch.setenv("NARAROUTER_API_KEY", "k2")
    monkeypatch.setenv("NARAROUTER_MODEL", "nara/text")
    monkeypatch.setenv("NARAROUTER_VISION_MODEL", "nara/vision")
    monkeypatch.setenv("EXPLAB_BASE_URL", "https://explab.example/v1")
    monkeypatch.setenv("EXPLAB_API_KEY", "k3")
    monkeypatch.setenv("EXPLAB_MODEL", "explab/text")
    monkeypatch.setenv("EXPLAB_VISION_MODEL", "none")


def make_router(replies, hits):
    """replies: provider -> text, HTTP status, or fn(body) -> text."""
    def handler(request):
        name = HOSTS[request.url.host]
        body = json.loads(request.content)
        hits.append({"name": name, "timeout": request.extensions.get("timeout", {}).get("read"), "body": body,
                     "headers": dict(request.headers)})
        r = replies.get(name, 503)
        if isinstance(r, int):
            return httpx.Response(r, json={"error": "x"})
        text = r(body) if callable(r) else r
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})
    return Router(client=httpx.Client(transport=httpx.MockTransport(handler)))


def names(providers):
    return [p.name for p in providers]


MSG = [{"role": "user", "content": "how do I print the passport?"}]


# ---- chains from env ------------------------------------------------------------------------

def test_default_chains(three):
    assert names(chain_providers("sathi")) == ["nvidia", "nararouter"]  # ollama is off in tests; explab: synthetic only
    assert names(chain_providers("explain_bn")) == ["nvidia"]
    assert names(chain_providers("clinical")) == ["nvidia"]
    assert names(chain_providers("vision")) == ["nvidia"]


def test_ollama_is_skipped_quietly_on_render(three, monkeypatch):
    monkeypatch.setenv("OLLAMA_DISABLED", "")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen")
    assert names(chain_providers("sathi")) == ["nvidia", "ollama", "nararouter"]  # default order
    monkeypatch.setenv("RENDER", "true")
    assert "ollama" not in names(chain_providers("sathi"))


def test_a_provider_without_key_or_base_url_is_skipped_quietly(three, monkeypatch):
    monkeypatch.setenv("NARAROUTER_API_KEY", "")
    monkeypatch.setenv("EXPLAB_BASE_URL", "")
    assert names(chain_providers("sathi")) == ["nvidia"]


def test_chain_order_comes_from_env(three, monkeypatch):
    monkeypatch.setenv("SATHI_CHAIN", "explab, NaraRouter")
    monkeypatch.setenv("EXPLAIN_CHAIN", "nararouter,nvidia")
    assert names(chain_providers("sathi")) == ["explab", "nararouter"]
    assert names(chain_providers("explain_bn")) == ["nararouter", "nvidia"]


def test_sathi_timeouts_are_6_then_3_seconds(three):
    hits = []
    out = make_router({"nvidia": 503, "nararouter": SAFE_BN}, hits).chat("sathi", MSG, patient=False)
    assert out.provider == "nararouter"
    assert [(h["name"], h["timeout"]) for h in hits] == [("nvidia", 6), ("nararouter", 3)]


def test_all_providers_failing_raises_for_the_callers_fixed_text(three):
    with pytest.raises(NoProviderAvailable):
        make_router({}, []).chat("sathi", MSG, patient=False)


# ---- privacy routing ------------------------------------------------------------------------

def test_patient_content_never_reaches_a_may_log_provider(three, pilot, monkeypatch):
    monkeypatch.setenv("SATHI_CHAIN", "nvidia,nararouter,explab")  # may_log providers in the chain: privacy must block
    hits = []
    router = make_router({"nvidia": 503, "nararouter": SAFE_BN, "explab": SAFE_BN}, hits)
    with pytest.raises(NoProviderAvailable):
        router.chat("sathi", MSG)  # patient content is the default
    assert names_hit(hits) == ["nvidia"]
    assert router.chat("sathi", MSG, patient=False).provider == "nararouter"


def names_hit(hits):
    return [h["name"] for h in hits]


def answer_json(body):
    if "response_format" not in body:
        return "APP"  # the one-word intent classifier
    return json.dumps({"answer": SAFE_BN, "guide_ids": [], "language": "bn"}, ensure_ascii=False)


def test_sathi_routing_a_patient_question_vs_a_general_how_to_question(three, pilot, monkeypatch):
    """Pilot: on a patient's page the question carries the patient's state: NVIDIA (no retention) or the
    fixed guide answer only. The general helper (no patient) may also use NaraRouter and ExpLab."""
    monkeypatch.setenv("SATHI_CHAIN", "nvidia,nararouter,explab")
    hits = []
    router = make_router({"nvidia": 503, "nararouter": answer_json, "explab": answer_json}, hits)
    sathi.ask("passport print kora jay?", "bn", 1, router, state="HAS_ITEMS")
    assert hits and set(names_hit(hits)) == {"nvidia"}
    hits.clear()
    general = sathi.ask("passport print kora jay?", "bn", 0, router)
    assert "nararouter" in names_hit(hits)
    assert general.source == "llm:nararouter/nara/text"


def test_photos_never_go_to_a_may_log_provider(three, monkeypatch):
    monkeypatch.setenv("VISION_CHAIN", "nararouter,nvidia")
    hits = []
    router = make_router({"nvidia": 503, "nararouter": '{"items": []}'}, hits)
    with pytest.raises(NoProviderAvailable):
        router.chat("vision", MSG, patient=False)  # a photo is patient content whatever the caller says
    assert names_hit(hits) == ["nvidia"]
    assert names(photo_providers(llm_router.configured_providers("vision"))) == ["nvidia"]


# ---- one guard on every step ----------------------------------------------------------------

@pytest.mark.parametrize("bad", ["ওষুধটা বন্ধ করুন।", "Stop taking the tablet tonight.",
                                 "Call 999 now and go to the hospital.", "If you missed it, take it now.",
                                 "Take it late, it is fine.", "মনে পড়লেই খান।", "এখনই খেয়ে নিন।"])
def test_guard_failing_output_moves_to_the_next_provider(three, bad):
    hits = []
    out = make_router({"nvidia": bad, "nararouter": SAFE_BN}, hits).chat("sathi", MSG, patient=False)
    assert out.provider == "nararouter" and out.text == SAFE_BN
    assert names_hit(hits) == ["nvidia", "nararouter"]


def test_the_fixed_emergency_wording_passes_the_guard(three):
    out = make_router({"nvidia": guard.EMERGENCY_EN}, []).chat("sathi", MSG, patient=False)
    assert out.provider == "nvidia"


def test_a_failing_schema_moves_to_the_next_provider(three):
    def schema(text):
        return json.loads(text)["n"]
    out = make_router({"nvidia": "not json", "nararouter": '{"n": 3}'}, []).chat(
        "sathi", MSG, patient=False, validate=schema)
    assert out.provider == "nararouter" and out.value == 3


# ---- redaction ------------------------------------------------------------------------------

def test_redaction_happens_once_and_every_provider_gets_the_same_input(three, monkeypatch):
    calls = []
    real = llm_router.redact_messages

    def spy(messages, names):
        calls.append(1)
        return real(messages, names)

    monkeypatch.setattr(llm_router, "redact_messages", spy)
    hits = []
    msg = [{"role": "user", "content": "Rahima's son is on 01711-000000, how do I print the passport?"}]
    make_router({"nvidia": 503, "nararouter": SAFE_BN}, hits).chat("sathi", msg, patient=False, redact=["Rahima"])
    assert calls == [1]
    sent = [h["body"]["messages"] for h in hits]
    assert len(sent) == 2 and sent[0] == sent[1]
    text = json.dumps(sent, ensure_ascii=False)
    assert "Rahima" not in text and "1711" not in text and "[ফোন]" in text


@pytest.mark.parametrize("phone", ["01711000000", "+8801711000000", "০১৭১১০০০০০০", "+৮৮০১৭১১-০০০০০০"])
def test_sathi_names_and_phones_never_reach_the_model(three, phone):
    hits = []
    router = make_router({"nvidia": answer_json}, hits)
    sathi.ask(f"Rahima, amar number {phone}, passport print kora jay?", "bn", 1, router, redact=["Rahima"])
    sent = json.dumps([h["body"]["messages"] for h in hits], ensure_ascii=False)
    assert hits and "Rahima" not in sent and "1711" not in sent and "১৭১১" not in sent


# ---- breaker --------------------------------------------------------------------------------

def test_429_opens_the_breaker_after_three(three):
    hits = []
    router = make_router({"nvidia": 429, "nararouter": SAFE_BN}, hits)
    for _ in range(3):
        assert router.chat("sathi", MSG, patient=False).provider == "nararouter"
    hits.clear()
    router.chat("sathi", MSG, patient=False)
    assert names_hit(hits) == ["nararouter"]  # NVIDIA is skipped for 2 minutes


# ---- the final answer is always fixed text --------------------------------------------------

FLAG = StoredFlag(id=1, patient_id=1, key="k", code="DUPLICATE_GENERIC", severity="red", item_ids=[1, 2],
                  evidence="Napa and Ace both contain paracetamol.", routed_to="doctor", data_source="seed",
                  meta={"generic": "paracetamol"}, status="confirmed", created_at="2026-10-26T00:00:00")
ITEMS = [MedicineItem(id=1, patient_id=1, brand="Napa", generic="paracetamol"),
         MedicineItem(id=2, patient_id=1, brand="Ace", generic="paracetamol")]


@pytest.mark.parametrize("reviewer", ["pharmacist", "doctor"])
def test_fixed_explanations_have_no_last_resort_line(reviewer):
    for code in ("DUPLICATE_GENERIC", "INTERACTION", "BEERS_65", "EXPIRED", "SOMETHING_NEW"):
        text = template(FLAG.model_copy(update={"code": code, "routed_to": reviewer}), ITEMS)
        assert PHARMACIST_EXPLAINS not in text and DOCTOR_EXPLAINS not in text, code
        assert "বুঝিয়ে বলবেন" not in text and text.endswith(SAFETY_SENTENCE)


def test_explain_chain_last_resort_names_the_pharmacist(three):
    flag = FLAG.model_copy(update={"routed_to": "pharmacist"})
    text, how = explain_flag(flag, ITEMS, None, make_router({"nvidia": "ওষুধটা বন্ধ করুন।"}, []))
    assert (text, how) == (last_resort(flag, ITEMS), "template")
    assert PHARMACIST_EXPLAINS in text and DOCTOR_EXPLAINS not in text and text.endswith(SAFETY_SENTENCE)


def test_explain_chain_last_resort_for_a_doctors_finding_names_the_doctor(three):
    text, how = explain_flag(FLAG, ITEMS, None, make_router({}, []))  # FLAG is routed to the doctor
    assert (text, how) == (last_resort(FLAG, ITEMS), "template")
    assert DOCTOR_EXPLAINS in text and "ফার্মাসিস্ট" not in text  # never sent on to the pharmacist


def test_no_router_gives_the_plain_template():
    assert explain_flag(FLAG, ITEMS, None, None) == (template(FLAG, ITEMS), "template")


def test_clinical_summary_final_is_no_summary(three):
    out = clinical.case_summary(Patient(id=1, name="x", age=70, created_at="2026-12-01T00:00:00"), ITEMS, [FLAG], make_router({}, []))
    assert out["summary"] is None and out["dropped"].startswith("no model answered")


def test_bp_photo_final_is_needs_confirmation(three):
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, "PNG")
    out = clinical.read_bp_photo(buf.getvalue(), make_router({}, []))
    assert out["model"] == "final" and out["confidence"] == 0
    assert out["needs_check"] is True and out["readable"] is False


# ---- OpenRouter with zero data retention forced in every request ------------------------------

ZDR = {"zdr": True, "data_collection": "deny"}


@pytest.fixture
def zdr(three, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")


def test_default_sathi_chains_pilot_and_demo(zdr, tunnel, monkeypatch):
    pilot_chain = ["nvidia", "ollama", "nararouter", "openrouter-zdr"]  # nararouter: general questions only
    monkeypatch.setenv("DEMO_MODE", "0")
    assert names(chain_providers("sathi")) == pilot_chain
    monkeypatch.setenv("DEMO_MODE", "1")  # DEMO_MODE alone changes nothing here
    assert names(chain_providers("sathi")) == pilot_chain
    monkeypatch.setenv("SYNTHETIC_DATA_ONLY", "1")
    assert names(chain_providers("sathi")) == ["nvidia", "ollama", "nararouter", "explab", "openrouter-zdr"]


def test_pilot_default_chain_general_question_may_use_nararouter_patient_question_may_not(three, pilot):
    hits = []
    router = make_router({"nvidia": 503, "nararouter": SAFE_BN, "explab": SAFE_BN}, hits)
    assert router.chat("sathi", MSG, patient=False).provider == "nararouter"
    hits.clear()
    with pytest.raises(NoProviderAvailable):
        router.chat("sathi", PATIENT_MSG)
    assert names_hit(hits) == ["nvidia"]


def test_patient_question_falls_through_to_openrouter_with_zdr_in_the_body(zdr, pilot):
    hits = []
    out = make_router({"nvidia": 503, "openrouter": SAFE_BN}, hits).chat("sathi", MSG)
    assert out.provider == "openrouter-zdr" and out.model == "z-ai/glm-5.3:free"
    assert names_hit(hits) == ["nvidia", "openrouter"]
    assert hits[1]["body"]["provider"] == ZDR


def test_patient_content_to_openrouter_is_refused_without_zdr_in_the_body(zdr, pilot, monkeypatch):
    monkeypatch.setattr(llm_router, "ZDR_ROUTING", {"provider": {"data_collection": "deny"}})
    hits = []
    with pytest.raises(NoProviderAvailable):
        make_router({"nvidia": 503, "openrouter": SAFE_BN}, hits).chat("sathi", MSG)
    assert names_hit(hits) == ["nvidia"]  # never sent


def test_plain_openrouter_marked_private_by_env_is_still_refused_for_patient_content(zdr, monkeypatch):
    monkeypatch.setenv("OPENROUTER_PRIVACY", "no_retention")
    monkeypatch.setenv("OPENROUTER_TEXT_MODEL", "some/model")
    monkeypatch.setenv("SATHI_CHAIN", "openrouter")
    hits = []
    router = make_router({"openrouter": SAFE_BN}, hits)
    with pytest.raises(NoProviderAvailable):
        router.chat("sathi", MSG)
    assert hits == []
    assert router.chat("sathi", MSG, patient=False).provider == "openrouter"  # a general question may go


@pytest.mark.parametrize("body, ok", [
    ({"provider": {"zdr": True, "data_collection": "deny"}}, True),
    ({"provider": {"data_collection": "deny"}}, False),
    ({"provider": {"zdr": True}}, False),
    ({"provider": {"zdr": "true", "data_collection": "deny"}}, False),
    ({}, False),
])
def test_zdr_body_check(body, ok):
    assert llm_router.zdr_forced(body) is ok


def test_openrouter_zdr_model_comes_from_env(zdr, monkeypatch):
    monkeypatch.setenv("OPENROUTER_ZDR_MODEL", "z-ai/glm-5.3-flash")
    assert [p.model for p in chain_providers("sathi") if p.name == "openrouter-zdr"] == ["z-ai/glm-5.3-flash"]


def test_the_only_allowed_provider_gets_the_whole_budget(three, pilot):
    hits = []
    make_router({"nvidia": SAFE_BN}, hits).chat("sathi", MSG)  # patient content: only NVIDIA is allowed
    assert [h["name"] for h in hits] == ["nvidia"] and hits[0]["timeout"] == pytest.approx(8, abs=0.1)


def test_free_model_probe_never_holds_up_a_request(monkeypatch):
    """The first request after Render wakes must not wait for the free-model probe (up to 8 test calls)."""
    import time

    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    monkeypatch.setattr(llm_router, "_auto_models", {})
    monkeypatch.setattr(llm_router, "free_openrouter_candidates", lambda kind, c=None: time.sleep(2) or ["slow/model"])
    monkeypatch.setattr(llm_router, "_probe", lambda model, key, client: None)  # no network in tests: nothing answers
    start = time.monotonic()
    models = [p.model for p in llm_router.configured_providers("text") if p.name == "openrouter"]
    assert time.monotonic() - start < 0.5
    assert models == [llm_router.OPENROUTER_FALLBACK]  # OpenRouter's own free router until the probe is done
    import threading
    for t in threading.enumerate():  # let the probe finish before this test's patches are undone
        if t.name == "probe-text":
            t.join(5)
    assert llm_router._auto_models["text"] == ["openrouter/free"]  # the probe ran and filled the list


# ---- SYNTHETIC_DATA_ONLY: made-up patients may reach nararouter and explab, after redaction ------

PATIENT_MSG = [{"role": "user", "content": "Rahima Begum (01712345678) asks how to print the passport"}]


@pytest.fixture
def synthetic(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("SYNTHETIC_DATA_ONLY", "1")


def test_synthetic_data_lets_patient_questions_reach_nararouter_after_redaction(three, synthetic):
    hits = []
    out = make_router({"nvidia": 503, "nararouter": SAFE_BN}, hits).chat("sathi", PATIENT_MSG, redact=["Rahima Begum"])
    assert out.provider == "nararouter"
    sent = json.dumps(hits[1]["body"]["messages"], ensure_ascii=False)
    assert "Rahima" not in sent and "01712345678" not in sent and "রোগী" in sent


def test_pilot_mode_keeps_patient_questions_from_nararouter_and_explab(three, pilot):
    hits = []
    with pytest.raises(NoProviderAvailable):
        make_router({"nvidia": 503, "nararouter": SAFE_BN, "explab": SAFE_BN}, hits).chat("sathi", PATIENT_MSG)
    assert names_hit(hits) == ["nvidia"]


def test_demo_mode_alone_keeps_patient_questions_from_nararouter_and_explab(three, monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")  # SYNTHETIC_DATA_ONLY unset: the strict rule stays
    monkeypatch.setenv("SATHI_CHAIN", "nvidia,nararouter,explab")
    hits = []
    with pytest.raises(NoProviderAvailable):
        make_router({"nvidia": 503, "nararouter": SAFE_BN, "explab": SAFE_BN}, hits).chat("sathi", PATIENT_MSG)
    assert names_hit(hits) == ["nvidia"]


def test_photos_never_reach_may_log_even_with_synthetic_data(three, synthetic, monkeypatch):
    monkeypatch.setenv("VISION_CHAIN", "nvidia,nararouter")
    monkeypatch.setenv("PRIVATE_VISION", "0")  # even with the photo allow-list off
    hits = []
    with pytest.raises(NoProviderAvailable):
        make_router({"nvidia": 503, "nararouter": "{}"}, hits).chat("vision", MSG)
    assert names_hit(hits) == ["nvidia"]


@pytest.mark.parametrize("mode", [{"DEMO_MODE": "1"}, {"DEMO_MODE": "1", "SYNTHETIC_DATA_ONLY": "1"},
                                  {"SYNTHETIC_DATA_ONLY": "1"}])
def test_photo_chain_lists_no_may_log_provider_in_any_mode(zdr, monkeypatch, mode):
    for k, v in mode.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("OPENROUTER_VISION_MODEL", "free/vision")  # the old demo fallback
    monkeypatch.setenv("VISION_CHAIN", "nvidia,openrouter,nararouter")
    assert names(llm_router.configured_providers("vision")) == ["nvidia"]
    assert names(chain_providers("vision")) == ["nvidia"]
    assert llm_router.provider_names("vision") == ["nvidia"]  # /health and /models show the same
    hits = []
    with pytest.raises(NoProviderAvailable):
        make_router({"nvidia": 503, "openrouter": "{}", "nararouter": "{}"}, hits).chat("vision", MSG)
    assert names_hit(hits) == ["nvidia"]


def test_no_photo_provider_when_nvidia_may_log(zdr, synthetic, monkeypatch):
    from app import ocr_check
    monkeypatch.setenv("NVIDIA_PRIVACY", "may_log")
    monkeypatch.setenv("OPENROUTER_VISION_MODEL", "free/vision")
    assert llm_router.configured_providers("vision") == []  # the scan then refuses the photo (503)
    assert llm_router.provider_names("vision") == []
    assert not ocr_check.configured()  # the second OCR read goes to NVIDIA too


def test_a_no_retention_router_may_read_photos_in_demo(three, synthetic, monkeypatch):
    monkeypatch.setenv("NARAROUTER_PRIVACY", "no_retention")
    monkeypatch.setenv("VISION_CHAIN", "nvidia,nararouter")
    assert names(chain_providers("vision")) == ["nvidia", "nararouter"]


def test_synthetic_data_does_not_open_plain_openrouter_to_patient_content(zdr, synthetic, monkeypatch):
    monkeypatch.setenv("OPENROUTER_TEXT_MODEL", "some/model")
    monkeypatch.setenv("SATHI_CHAIN", "openrouter")
    hits = []
    with pytest.raises(NoProviderAvailable):
        make_router({"openrouter": SAFE_BN}, hits).chat("sathi", MSG)
    assert hits == []


@pytest.mark.parametrize("demo, syn", [("1", "1"), ("1", "0"), ("0", "0")])
def test_startup_line_shows_both_settings(monkeypatch, demo, syn):
    monkeypatch.setenv("DEMO_MODE", demo)
    monkeypatch.setenv("SYNTHETIC_DATA_ONLY", syn)
    line = llm_router.mode_line()
    assert f"DEMO_MODE={demo}" in line and f"SYNTHETIC_DATA_ONLY={syn}" in line
    assert ("explab" in line) is (syn == "1")  # who may get patient-page questions


# ---- Ollama on the laptop through a Cloudflare quick tunnel --------------------------------------

@pytest.fixture
def tunnel(monkeypatch):
    monkeypatch.setenv("OLLAMA_DISABLED", "")
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://laptop.trycloudflare.com/v1")
    monkeypatch.setenv("OLLAMA_MODEL", "gemma3:4b")
    monkeypatch.setenv("OLLAMA_TUNNEL_TOKEN", "tunnel-secret")


def test_tunnel_ollama_is_used_on_render_with_its_token(three, tunnel, pilot):
    hits = []
    out = make_router({"nvidia": 503, "ollama": SAFE_BN}, hits).chat("sathi", MSG)  # patient content: ollama is local
    assert out.provider == "ollama"
    assert hits[1]["headers"]["x-ollama-token"] == "tunnel-secret"
    assert llm_router.privacy("ollama") == "local"


def test_token_goes_only_to_ollama(three, tunnel):
    hits = []
    make_router({"nvidia": SAFE_BN}, hits).chat("sathi", MSG)
    assert "x-ollama-token" not in hits[0]["headers"]


@pytest.mark.parametrize("env", [{"OLLAMA_TUNNEL_TOKEN": ""}, {"OLLAMA_BASE_URL": "http://laptop.trycloudflare.com/v1"}])
def test_a_tunnel_without_token_or_https_is_skipped_quietly(three, tunnel, monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert "ollama" not in names(chain_providers("sathi"))


def test_a_local_ollama_url_is_still_skipped_on_render(three, tunnel, monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    assert "ollama" not in names(chain_providers("sathi"))


def test_an_unreachable_tunnel_is_skipped_and_counts_for_the_breaker(three, tunnel, pilot):
    def handler(request):
        if request.url.host == "laptop.trycloudflare.com":
            raise httpx.ConnectError("tunnel down")
        return httpx.Response(503, json={})
    router = Router(client=httpx.Client(transport=httpx.MockTransport(handler)))
    for _ in range(3):
        with pytest.raises(NoProviderAvailable, match="ollama: connection"):
            router.chat("sathi", MSG)
    with pytest.raises(NoProviderAvailable, match="ollama: skipped:breaker"):
        router.chat("sathi", MSG)
