"""One redaction, in app/llm/redact.py, reused everywhere (no copies)."""
from app import explain, sathi
from app.llm import redact as r


def test_there_is_one_implementation_and_the_old_import_paths_still_work():
    assert explain.redact_phones is r.redact_phones
    assert explain._PHONE is r._PHONE
    assert explain._redact is r.redact
    assert sathi._redact is r.redact


def test_names_and_phones_are_replaced():
    out = r.redact("rahima BEGUM's son: 01711-000000, ০১৮১১০০০০০০", ["Rahima Begum"])
    assert "rahima" not in out.lower() and "1711" not in out and "১৮১১" not in out
    assert out.count("[ফোন]") == 2 and "রোগী" in out


def test_one_letter_names_are_left_alone():
    assert r.redact("a b c", ["a"]) == "a b c"


def test_messages_redact_text_parts_and_keep_images():
    msgs = [{"role": "system", "content": "rules"},
            {"role": "user", "content": [{"type": "text", "text": "Rahima 01711000000"},
                                         {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}]
    out = r.redact_messages(msgs, ["Rahima"])
    assert out[0] == msgs[0]
    assert out[1]["content"][0]["text"] == "রোগী [ফোন]"
    assert out[1]["content"][1] == msgs[1]["content"][1]
    assert msgs[1]["content"][0]["text"] == "Rahima 01711000000"  # the caller's messages are not changed
