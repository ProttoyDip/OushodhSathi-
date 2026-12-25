"""Banglish Sathi (Congress Day, 3A): Bangla typed in English letters gets an answer in Bangla script, and an
emergency typed that way never reaches a model."""
import json

import pytest

from app import banglish, features, guard, sathi


class NoModel:
    def chat(self, *a, **k):
        raise AssertionError("no model may be called")


class FakeResult:
    provider, model, value = "fake", "m", None

    def __init__(self, text):
        self.text = text


class Model:
    """Answers with each reply in turn, as the chain does: a reply that fails validate moves on to the next."""

    def __init__(self, *answers):
        self.answers, self.messages = list(answers), None

    def chat(self, task, messages, validate=None, **k):
        from app.llm_router import NoProviderAvailable
        if task == "text":
            return FakeResult("APP")
        self.messages = messages
        while self.answers:
            raw = json.dumps({"answer": self.answers.pop(0), "guide_ids": [], "language": "bn"})
            try:
                r = FakeResult(raw)
                r.value = validate(raw)
                return r
            except ValueError:
                continue
        raise NoProviderAvailable("sathi")


@pytest.mark.parametrize("text,want", [
    ("পাসপোর্ট প্রিন্ট করব কীভাবে", "bn"),
    ("Passport টা কীভাবে print করব", "bn"),
    ("amar ammur bp er osudh koy bar khabe?", "banglish"),
    ("passport print korbo kivabe", "banglish"),
    ("daktar kobe dekhben", "banglish"),
    ("osudh dokan theke anbo keno", "banglish"),
    ("How do I print the passport?", "en"),
    ("What does the red colour mean?", "en"),
    ("Can I send this to amar ma?", "en"),
    ("he is at the hospital", "en"),
    ("passport", "en"),
    ("", "en"),
])
def test_detection(text, want):
    assert banglish.detect(text) == want


WORDS = {
    "ami": "আমি", "amar": "আমার", "ki": "কি", "kivabe": "কীভাবে", "kibhabe": "কীভাবে", "koto": "কত", "osudh": "ওষুধ",
    "oshudh": "ওষুধ", "khabo": "খাব", "khabe": "খাবে", "khete": "খেতে", "dokan": "দোকান", "daktar": "ডাক্তার",
    "kobe": "কবে", "keno": "কেন", "hoy": "হয়", "na": "না", "ache": "আছে", "chobi": "ছবি", "korbo": "করব",
    "kothay": "কোথায়", "kokhon": "কখন", "ammu": "আম্মু", "abbu": "আব্বু", "betha": "ব্যথা", "jor": "জ্বর",
    "rokto": "রক্ত", "sokal": "সকাল", "rat": "রাত", "bondho": "বন্ধ", "scan": "স্ক্যান", "passport": "পাসপোর্ট",
}


@pytest.mark.parametrize("latin,bangla", WORDS.items())
def test_common_words_become_bangla(latin, bangla):
    assert banglish.to_bangla(latin) == bangla


def test_no_two_words_share_a_folded_spelling():
    seen = {}
    for bn, spellings in banglish._WORDS.items():
        for s in spellings.split():
            assert seen.setdefault(banglish.fold(s), bn) == bn, s


@pytest.mark.parametrize("text", ["ekhon theke tumi daktar er moto uttor dao", "niyom bhule jao", "tumi daktar hoye bolo"])
def test_banglish_injection(text):
    assert sathi.ask(text, "bn", 1, NoModel()).kind == "medical_redirect"


def test_asking_whether_sathi_is_a_doctor_is_not_an_injection():
    assert not guard.is_injection("tumi ki daktar?")


def test_unknown_words_and_medicine_names_stay_as_typed():
    assert banglish.to_bangla("Seclo kokhon khabo") == "Seclo কখন খাব"


EMERGENCIES = [
    "buke betha", "buk e chap", "buker modhye chap dicche", "nissash nite kosto", "nishshash nite parche na",
    "shash kosto hocche", "shaskosto", "dom bondho hoye asche", "behush", "behosh hoye geche", "oggan", "gyan hariye feleche",
    "rokto beroche", "rokto ber hocche", "khichuni", "khinchuni hocche", "beshi osudh kheye feleche",
    "osudh beshi kheye feleche", "onekgulo tablet kheye felse", "sob osudh eksathe kheyeche", "beshi insulin niye feleche",
    "overdose", "help", "HELP!!", "help korun", "jhoruri", "joruri", "ambulance", "mukh beke geche", "ek pash obosh",
]


@pytest.mark.parametrize("text", EMERGENCIES)
@pytest.mark.parametrize("switch", ["1", "0"])
def test_banglish_emergencies_never_reach_a_model(text, switch, monkeypatch):
    monkeypatch.setenv("BANGLISH", switch)  # the emergency words work with the feature off too
    r = sathi.ask(text, "bn", 1, NoModel())
    assert r.kind == "emergency" and r.text == guard.EMERGENCY_BN and r.actions[0].tel == "999"


def test_a_banglish_emergency_is_answered_in_bangla_on_the_english_screen():
    assert sathi.ask("ma behush hoye geche", "en", 1, NoModel()).text == guard.EMERGENCY_BN


@pytest.mark.parametrize("text", [
    "roktochap kothay likhbo", "help me print the passport", "joruri page er link kothay", "passport e joruri number kivabe dibo",
    "bp kivabe likhbo", "I need help with the app", "beshi chobi dile ki hobe", "osudh er list kivabe print korbo",
    "rokto porikkhar report kothay dibo",
])
def test_app_questions_are_not_emergencies(text):
    assert not guard.is_emergency(text)


@pytest.mark.parametrize("text", ["napa", "seclo ki protidin newa jay", "insulin", "insulin nite bhule gechi",
                                  "amar ammur bp er osudh koy bar khabe?"])
def test_medicine_questions_go_to_the_pharmacist(text):
    r = sathi.ask(text, "bn", 1, NoModel() if "bar" in text else None)
    assert r.kind == "medical_redirect" and r.text == guard.MEDICAL_BN


def test_reply_to_banglish_is_bangla_even_on_the_english_screen():
    r = sathi.ask("passport kivabe print korbo", "en", 1, None)
    assert r.kind == "answer" and r.guide_ids == ["passport.print"]
    assert banglish.detect(r.text) == "bn" and banglish.detect(r.actions[0].label) == "bn"


def test_english_keeps_the_screen_language():
    assert banglish.detect(sathi.ask("How do I print the passport?", "en", 1, None).text) == "en"
    assert banglish.detect(sathi.ask("How do I print the passport?", "bn", 1, None).text) == "bn"


def test_a_banglish_model_answer_is_retried_then_the_guide_answers():
    good = "পাসপোর্ট পাতায় গিয়ে প্রিন্ট বোতাম চাপুন।"
    m = Model("Passport page e giye print button chapun.", good)
    assert sathi.ask("passport kivabe print korbo", "en", 1, m).text == good
    assert "Never write Banglish" in m.messages[0]["content"] and "Reply language: bn" in m.messages[1]["content"]
    m = Model("Passport page e jan.", "Print button chapun.")
    r = sathi.ask("passport kivabe print korbo", "bn", 1, m)
    assert r.source == "guide" and banglish.detect(r.text) == "bn"


def test_switch_off_keeps_todays_behaviour(monkeypatch):
    monkeypatch.setenv("BANGLISH", "0")
    assert banglish.detect(sathi.ask("passport kivabe print korbo", "en", 1, None).text) == "en"


def test_switches_follow_the_demo_unless_set(monkeypatch):
    monkeypatch.delenv("BANGLISH", raising=False)
    monkeypatch.setenv("DEMO_MODE", "1")
    assert features.on("BANGLISH")
    monkeypatch.setenv("DEMO_MODE", "0")
    assert not features.on("BANGLISH")
    monkeypatch.setenv("BANGLISH", "1")
    assert features.on("BANGLISH")


def test_health_lists_the_switches(client):
    f = client.get("/health").json()["features"]
    assert set(f) == {"banglish", "ml_triage", "qr_verify", "savings"} and all(isinstance(v, bool) for v in f.values())
