"""docs/WHATSAPP_TEMPLATES.md is what Meta approves; the code must send the same name, language and variables."""
import re
from pathlib import Path

from app import guard, missed
from app.whatsapp_checkin.flow import TEMPLATE_LANGUAGE
from tests.test_stage_f import BANNED

DOC = (Path(__file__).resolve().parents[2] / "docs" / "WHATSAPP_TEMPLATES.md").read_text(encoding="utf-8")


def body(name: str, lang: str) -> str:
    m = re.search(rf"<!-- body:{name}:{lang} -->\s*```text\n(.*?)\n```", DOC, re.S)
    assert m, (name, lang)
    return m.group(1)


def test_the_missed_dose_template_is_the_one_the_code_sends():
    assert missed.WHATSAPP_TEMPLATE == "oushodh_missed_dose" and TEMPLATE_LANGUAGE == "bn"
    assert body("oushodh_missed_dose", "bn") == missed.TEXTS["whatsapp"]
    assert "# 1. `oushodh_missed_dose`" in DOC and "Utility" in DOC


def test_each_template_has_one_variable_and_an_example():
    for name in ("oushodh_missed_dose", "oushodh_emergency_alert"):
        for lang in ("bn", "en"):
            assert re.findall(r"\{\{\d+\}\}", body(name, lang)) == ["{{1}}"], (name, lang)
    assert all(slot in DOC for slot in missed.SLOT_BN.values())  # every value the code can put in {{1}}


def test_the_code_sends_one_body_parameter_the_slot(monkeypatch):
    sent = []
    monkeypatch.setattr(missed.cloud, "send_body", sent.append)
    missed._whatsapp("+8801711000000", "morning")
    t = sent[0]["template"]
    assert t["name"] == "oushodh_missed_dose" and t["language"] == {"code": "bn"}
    assert t["components"] == [{"type": "body", "parameters": [{"type": "text", "text": "সকালের"}]}]


def test_missed_dose_templates_never_say_now_late_or_double():
    for lang in ("bn", "en"):
        text = body("oushodh_missed_dose", lang).lower()
        assert not any(w in text for w in BANNED), lang


def test_the_emergency_template_is_the_fixed_guard_wording():
    assert body("oushodh_emergency_alert", "bn").endswith(guard.EMERGENCY_BN)
    assert body("oushodh_emergency_alert", "en").endswith(guard.EMERGENCY_EN)
    assert "does not send this template yet" in DOC
