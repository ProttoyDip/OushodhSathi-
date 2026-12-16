"""Every model call goes through a FallbackChain: chain order from env, privacy routing, one guard
on every step, redaction once, fixed text as the final answer. Real Router, mocked HTTP."""
import io
import json

import httpx
import pytest

from app import clinical, guard, llm_router, sathi
from app.explain import PHARMACIST_EXPLAINS, explain_flag, template
from app.llm_router import NoProviderAvailable, Router, chain_providers, photo_providers
from app.models import MedicineItem, Patient, StoredFlag

HOSTS = {"integrate.api.nvidia.com": "nvidia", "nara.example": "nararouter", "explab.example": "explab"}
SAFE_BN = "পাসপোর্ট পাতায় গিয়ে প্রিন্ট বোতাম চাপুন।"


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
        hits.append({"name": name, "timeout": request.extensions.get("timeout", {}).get("read"), "body": body})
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
    assert names(chain_providers("sathi")) == ["nvidia", "nararouter", "explab"]  # ollama is off in tests
    assert names(chain_providers("explain_bn")) == ["nvidia"]
    assert names(chain_providers("clinical")) == ["nvidia"]
    assert names(chain_providers("vision")) == ["nvidia"]


def test_ollama_is_skipped_quietly_on_render(three, monkeypatch):
    monkeypatch.setenv("OLLAMA_DISABLED", "")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
    monkeypatch.setenv("OLLAMA_MODEL", "qwen")
    assert names(chain_providers("sathi"))[-1] == "ollama"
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

def test_patient_content_never_reaches_a_may_log_provider(three):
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


def test_sathi_routing_a_patient_question_vs_a_general_how_to_question(three):
    """On a patient's page the question carries the patient's state: NVIDIA (no retention) or the
    fixed guide answer only. The general helper (no patient) may also use NaraRouter and ExpLab."""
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


def test_explanation_final_is_the_fixed_template(three):
    text, how = explain_flag(FLAG, ITEMS, None, make_router({"nvidia": "ওষুধটা বন্ধ করুন।"}, []))
    assert (text, how) == (template(FLAG, ITEMS), "template")
    assert PHARMACIST_EXPLAINS in text  # "a pharmacist will explain this"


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
