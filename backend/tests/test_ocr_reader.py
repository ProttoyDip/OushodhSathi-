"""The backup first reader: the photo model is down, and the family still gets the medicine or a plain error."""
import asyncio
import io

import httpx
import pytest

from app import agent, brand_suggest, ocr_check, research
from app.agent import ExtractedItem
from app.llm_router import NoProviderAvailable, Provider
from app.ocr_reader import find_medicines

NAPA = ["নাপা", "প্যারাসিটামল", "৫০০ মি.গ্রা.", "BEXIMCO", "PHARMA", "Napa", "Paracetamol", "500 mg", "Napa", "Paracetamol 500 mg"]
NAPA_EXTRA = ["Napa", "Extra", "Paracetamol 500 mg &", "Caffeine 65 mg", "BEXIMCO PHARMA", "Napa Extra", "Mfg. Lic. No. 379 & 119"]


def got(lines):
    return [(f.brand, f.strength) for f in find_medicines(lines)]


@pytest.mark.parametrize("lines,want", [
    (NAPA, [("Napa", "500 mg")]),
    (NAPA_EXTRA, [("Napa Extra", "500 mg + 65 mg")]),
    (["Napa", "Extra", "Paracetamol 500 mg &", "Caffeine 65 mg", "Napa", "Extra"], [("Napa Extra", "500 mg + 65 mg")]),
])
def test_real_strip_print_is_read(lines, want):
    assert got(lines) == want
    assert all(f.confidence < 0.75 for f in find_medicines(lines))  # always "please check"


def test_nothing_is_guessed():
    assert find_medicines([]) == []
    assert find_medicines(["BEXIMCO PHARMA", "Keep out of reach of children"]) == []
    assert got(["Napa"]) == []                                   # a lone word supports nothing
    assert got(["Napa 500 mg", "Napa 650 mg", "Paracetamol"]) == [("Napa", "")]  # two strengths: left empty


def test_other_words_on_the_photo_never_start_a_fuzzy_search(monkeypatch):
    from app import brands
    def slow(*a, **k):
        raise AssertionError("a fuzzy search of the whole table for every word is too slow on the free server")
    monkeypatch.setattr(brands.process, "extractOne", slow)
    assert got(["take one tablet after every meal", "Napa 500 mg", "Paracetamol"]) == [("Napa", "500 mg")]


def test_expiry_only_from_a_line_that_says_exp():
    assert find_medicines(NAPA + ["EXP 03/2027"])[0].expiry == "2027-03"
    assert find_medicines(NAPA + ["MFG 03/2025"])[0].expiry is None


def test_a_pack_not_in_the_table_gives_its_repeated_name():
    assert got(["Zzyqora", "Zzyqoril 5 mg", "Zzyqora"]) == [("Zzyqora", "")]


def test_a_patient_name_on_a_prescription_never_becomes_a_medicine():
    lines = ["Dr. Karim MBBS", "Name: Rahima Begum", "Rahima", "Rahima", "Napa 500 mg 1+0+1"]
    f = find_medicines(lines)
    assert [(x.brand, x.source) for x in f] == [("Napa", "prescription")]
    assert find_medicines(["Dr. Karim MBBS", "Rahima", "Rahima", "5 mg"]) == []


def photo() -> bytes:
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (40, 40), "white").save(b, "JPEG")
    return b.getvalue()


@pytest.fixture
def vision_down(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    monkeypatch.setattr(agent, "configured_providers", lambda task: [Provider("nvidia", "u", "k", "m")])

    async def down(*a):
        raise NoProviderAvailable("503")
    monkeypatch.setattr(agent, "_extract_one", down)


def test_the_backup_reader_takes_over(monkeypatch, vision_down):
    calls = []
    monkeypatch.setattr(ocr_check, "read_lines", lambda img: (calls.append(1) or NAPA_EXTRA, "nvidia/nemotron-ocr-v2"))
    out = asyncio.run(agent.read_shelf([photo()]))
    it = out.items[0]
    assert (it.item.brand, it.item.strength, it.match["generic"]) == ("Napa Extra", "500 mg + 65 mg", "paracetamol + caffeine")
    assert out.needs_review and out.unread == 0 and it.thumbnail
    assert "second_read" not in it.match and len(calls) == 1  # the backup never checks itself


def test_every_reader_down_is_an_error_not_an_empty_list(monkeypatch, vision_down):
    def off(img):
        raise ocr_check.OcrUnavailable("503")
    monkeypatch.setattr(ocr_check, "read_lines", off)
    with pytest.raises(NoProviderAvailable):
        asyncio.run(agent.read_shelf([photo()]))


def test_a_slow_model_is_cut_off_and_unread_photos_are_counted(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nv")
    monkeypatch.setattr(agent, "configured_providers", lambda task: [Provider("nvidia", "u", "k", "m")])
    monkeypatch.setattr(agent, "READ_BUDGET_S", 0.05)
    good, slow = photo(), photo() + b"x"

    async def extract(p, *a):
        if p == slow:
            await asyncio.sleep(5)
        return [ExtractedItem(brand="Napa", strength="500 mg", confidence=0.95)], "nvidia", "m", False
    monkeypatch.setattr(agent, "_extract_one", extract)
    monkeypatch.setattr(ocr_check, "read_lines", lambda img: (["blur"], "o"))
    out = asyncio.run(agent.read_shelf([good, slow]))
    assert [i.item.brand for i in out.items] == ["Napa"] and out.unread == 1


def web(monkeypatch, titles):
    monkeypatch.setenv("TAVILY_API_KEY", "t")
    monkeypatch.delenv("WEB_LOOKUP", raising=False)
    research._web_names.clear()
    body = {"results": [{"title": t, "url": f"https://medex.com.bd/{i}"} for i, t in enumerate(titles)]}
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body)))


def test_the_web_offers_the_correct_spelling(monkeypatch):
    c = web(monkeypatch, ["Zyqoral 20 mg Tablet | MedEx", "Zyqoral Tablet 20 mg", "Rupain 10 mg", "How to buy medicine"])
    assert research.web_names("Zyqoral1", c) == [{"brand": "Zyqoral", "source_url": "https://medex.com.bd/0"}]


def test_web_names_are_offered_only_when_the_table_has_none(monkeypatch):
    monkeypatch.setattr(brand_suggest, "_meaning", lambda q, k: [])
    monkeypatch.setattr(brand_suggest, "web_names", lambda q: [{"brand": "Webbrand", "source_url": "https://medex.com.bd/1"}])
    assert brand_suggest.suggest("Napa Extr")[0]["brand"] == "Napa Extra"
    monkeypatch.setattr(brand_suggest, "_spelling", lambda q, n, k: [])
    assert brand_suggest.suggest("Webbrend") == [{"brand": "Webbrand", "generic": None, "strength": None,
                                                  "source_url": "https://medex.com.bd/1"}]


@pytest.fixture
def zdr_model(monkeypatch, vision_down):
    """The real OpenAI client against a fake OpenRouter: what is sent, and what the family gets."""
    import json
    from openai import AsyncOpenAI
    from pydantic_ai.providers.openai import OpenAIProvider
    monkeypatch.setenv("OPENROUTER_API_KEY", "or")
    sent = []

    def answer(request):
        body = json.loads(request.content)
        sent.append((str(request.url), body))
        call = {"id": "1", "type": "function", "function": {"name": body["tools"][-1]["function"]["name"], "arguments": json.dumps(
            {"items": [{"brand": "Napa", "strength": "500 mg", "confidence": 0.99}]})}}
        return httpx.Response(200, json={"id": "x", "object": "chat.completion", "created": 1, "model": body["model"], "choices": [
            {"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [call]}}]})
    client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    monkeypatch.setattr(agent, "OpenAIProvider", lambda base_url, api_key: OpenAIProvider(
        openai_client=AsyncOpenAI(base_url=base_url, api_key=api_key, http_client=client)))
    monkeypatch.setattr(ocr_check, "read_lines", lambda img: (NAPA_EXTRA, "ocr"))
    return sent


def test_nvidia_down_reads_through_openrouter_with_zero_retention_forced(zdr_model):
    out = asyncio.run(agent.read_shelf([photo()]))
    (url, body), = zdr_model
    assert url.startswith("https://openrouter.ai/") and body["provider"] == {"zdr": True, "data_collection": "deny"}
    assert (body["model"], body["reasoning"]) == ("openai/gpt-6-luna", {"effort": "none"})
    assert (out.items[0].item.brand, out.items[0].item.confidence, out.provider) == ("Napa", 0.6, "openrouter-zdr")
    assert out.needs_review and out.unread == 0


@pytest.mark.parametrize("env", [
    {"OPENROUTER_ZDR_VISION_MODEL": "off"}, {"OPENROUTER_ZDR_PRIVACY": "may_log"},
    {"DEMO_MODE": "0", "VISION_PROVIDERS": "nvidia"},   # a pilot that has not allowed it
])
def test_openrouter_sees_no_photo_where_it_is_not_allowed(zdr_model, monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert asyncio.run(agent.read_shelf([photo()])).items[0].item.brand == "Napa Extra"  # the OCR backup
    assert zdr_model == []


def test_openrouter_sees_no_photo_when_nvidia_answered(zdr_model, monkeypatch):
    async def nothing(*a):
        return [], "nvidia", "m", False
    monkeypatch.setattr(agent, "_extract_one", nothing)
    asyncio.run(agent.read_shelf([photo()]))
    assert zdr_model == []


def test_nvidia_down_reads_through_openai_when_it_has_a_key(zdr_model, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "oa")
    out = asyncio.run(agent.read_shelf([photo()]))
    (url, body), = zdr_model
    assert url.startswith("https://api.openai.com/") and (body["store"], body["reasoning_effort"]) == (False, "none")
    assert (out.provider, out.items[0].item.confidence, out.needs_review) == ("openai", 0.6, True)


@pytest.mark.parametrize("providers,host", [("", "api.openai.com"), ("nvidia,openrouter-zdr", "openrouter.ai")])
def test_the_pilot_uses_openai_unless_vision_providers_leaves_it_out(zdr_model, monkeypatch, providers, host):
    for k, v in {"OPENAI_API_KEY": "oa", "DEMO_MODE": "0", "VISION_PROVIDERS": providers}.items():
        monkeypatch.setenv(k, v)
    asyncio.run(agent.read_shelf([photo()]))
    (url, _), = zdr_model
    assert host in url
