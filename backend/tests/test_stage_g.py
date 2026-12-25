"""Stage G (Prompt 22 Step 6): the public pack check at /check.

Anyone can type what is on a pack (or send one photo) and see how it compares with the records the app holds: the
brand register and its maker, the printed expiry, recall alerts, the reference price, where a QR code points, and
their own checklist. Three result levels, every check with its source and date, and "Report this pack". The app
never calls a pack fake or genuine (or আসল / নকল): it says what matched the records it checked.
Turnstile protects both forms when TURNSTILE_SECRET_KEY is set. Limits: typed 60 an hour per IP; photos 3 a day
anonymous, 20 a day signed in, PUBLIC_CHECK_DAILY_BUDGET (150) a day in all; the same photo within 24 h is
answered from a perceptual-hash cache. Counters live in the database and /admin shows them.
"""
import io
import json
from pathlib import Path

import pytest
from PIL import Image

from app import check
from app.models import MedicineItemIn
from tests.conftest import admin_login
from tests.test_qr_verify import DEMO_LABEL

ROOT = Path(__file__).resolve().parents[2]
TYPED = "/check/typed"
SEAPHEN = {"brand": "Napa", "maker": "Beximco Pharmaceuticals Ltd.", "expiry": "2099-12"}


@pytest.fixture
def admin(client):
    return admin_login(client)


def typed(client, **body):
    return client.post(TYPED, json={**SEAPHEN, **body})


def by_key(result):
    return {c["key"]: c for c in result["checks"]}


# ---- what the typed check says ------------------------------------------------------------------

def test_a_registered_pack_with_its_maker_matches_the_records(client):
    r = typed(client)
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["level"] == "matches_records"
    checks = by_key(res)
    assert checks["register"]["status"] == "match" and checks["maker"]["status"] == "match"
    for c in res["checks"]:
        assert c["source"] and c["as_of"], c  # every check names where it came from and how current it is


def test_an_unknown_brand_asks_for_a_pharmacist_not_a_verdict(client):
    res = typed(client, brand="Zzqxv Forte", maker=None).json()
    assert res["level"] == "ask_pharmacist" and by_key(res)["register"]["status"] == "not_found"


def test_a_different_maker_or_an_expired_pack_means_stop(client):
    assert typed(client, maker="Some Other Labs").json()["level"] == "do_not_use"
    res = typed(client, expiry="2020-01").json()
    assert res["level"] == "do_not_use" and by_key(res)["expiry"]["status"] == "expired"


def test_a_recall_alert_from_the_admin_stops_that_batch(client, admin):
    r = client.post("/admin/recalls", json={"brand": "Napa", "batch": "B123", "reason": "Quality alert",
                                            "source_url": "https://dgda.gov.bd/notice/1", "issued_on": "2026-11-01"},
                    headers=admin)
    assert r.status_code == 201, r.text
    assert client.post("/admin/recalls", json={"brand": "x"}).status_code in (401, 403)  # admins only
    res = typed(client, batch="B123").json()
    assert res["level"] == "do_not_use"
    rc = by_key(res)["recall"]
    assert rc["status"] == "recalled" and rc["source"] == "https://dgda.gov.bd/notice/1" and rc["as_of"] == "2026-11-01"
    assert typed(client, batch="OTHER").json()["level"] == "matches_records"


def test_price_qr_and_checklist_raise_questions_not_verdicts(client):
    assert typed(client, checklist={"seal_intact": False}).json()["level"] == "ask_pharmacist"
    res = typed(client, qr_text="https://example.com/verify?x=1").json()
    assert by_key(res)["qr"]["status"] == "elsewhere" and res["level"] == "ask_pharmacist"
    assert by_key(typed(client, qr_text="https://dgda.gov.bd/x").json())["qr"]["status"] == "match"
    ref = check.reference_price("Napa")
    if ref:  # the seed has a demo reference price for Napa
        res = typed(client, price_per_unit=round(ref * 3, 2)).json()
        assert by_key(res)["price"]["status"] == "above_reference" and res["level"] == "ask_pharmacist"


def test_no_text_anywhere_calls_a_pack_fake_or_genuine(client):
    banned = ("fake", "genuine", "counterfeit", "authentic", "আসল", "নকল", "ভেজাল")
    blobs = [json.dumps(typed(client, **case).json(), ensure_ascii=False).lower() for case in (
        {}, {"brand": "Zzqxv"}, {"expiry": "2020-01"}, {"maker": "Other Labs"})]
    for lang in ("bn", "en"):
        words = json.loads((ROOT / "frontend" / "messages" / f"{lang}.json").read_text(encoding="utf-8"))["check"]
        assert words["qrScan"].pop("demoCode") == DEMO_LABEL[lang]  # one fixed sentence about our own demo code, no pack
        blobs.append(json.dumps(words, ensure_ascii=False).lower())
    for blob in blobs:
        for word in banned:
            assert word not in blob, word
    agents = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "আসল" in agents and "নকল" in agents and "fake" in agents.lower()


# ---- report this pack ---------------------------------------------------------------------------

def test_report_this_pack_is_stored_without_who_sent_it(client, store, admin):
    r = client.post("/check/report", json={**SEAPHEN, "batch": "B9", "note": "Print looks blurred"})
    assert r.status_code == 201
    [row] = store._all("SELECT * FROM pack_report")
    assert row["brand"] == "Napa" and row["note"] == "Print looks blurred"
    assert not any(k in row for k in ("ip", "user_id", "email"))
    assert client.get("/admin/check-usage", headers=admin).json()["reports"] == 1


# ---- Turnstile ----------------------------------------------------------------------------------

def test_turnstile_guards_both_forms_when_its_secret_is_set(client, monkeypatch):
    assert typed(client).status_code == 200  # off by default
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "secret")
    monkeypatch.setattr(check, "_siteverify", lambda token, ip: token == "good")
    assert typed(client).status_code == 403
    assert typed(client, turnstile="bad").status_code == 403
    assert typed(client, turnstile="good").status_code == 200
    assert client.post("/check/photo", files={"photo": ("p.jpg", _jpeg(), "image/jpeg")}).status_code == 403


# ---- limits ---------------------------------------------------------------------------------------

def test_typed_checks_stop_at_60_an_hour_per_ip(client, monkeypatch):
    monkeypatch.setattr(check, "TYPED_PER_HOUR", 2)
    assert [typed(client).status_code for _ in range(3)] == [200, 200, 429]


def _jpeg(shade=128):
    buf = io.BytesIO()
    img = Image.new("RGB", (64, 64), (shade, 0, 0))
    for x in range(0, 64, 8):
        for y in range(64):
            img.putpixel((x, y), (255 - shade, 255, x * 3))
    img.save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def reads(monkeypatch):
    calls = []

    async def fake_read(data, store):
        calls.append(len(data))
        return MedicineItemIn(brand="Napa", expiry="2099-12")

    monkeypatch.setattr(check, "_read_photo", fake_read)
    return calls


def photo(client, shade=128, **kw):
    return client.post("/check/photo", files={"photo": ("p.jpg", _jpeg(shade), "image/jpeg")}, **kw)


def test_a_photo_is_read_and_checked_like_a_typed_pack(client, reads):
    r = photo(client)
    assert r.status_code == 200, r.text
    assert r.json()["read"]["brand"] == "Napa" and r.json()["level"] == "matches_records"


def test_anonymous_photos_stop_at_3_a_day(client, reads):
    codes = [photo(client, shade=s).status_code for s in (10, 60, 110, 160)]
    assert codes == [200, 200, 200, 429]


def test_signed_in_people_get_20_photos_a_day(client, reads, monkeypatch):
    monkeypatch.setattr(check, "_user_id", lambda store, request: 7)
    monkeypatch.setattr(check, "PHOTOS_SIGNED_IN", 4)
    codes = [photo(client, shade=s).status_code for s in (10, 60, 110, 160, 210)]
    assert codes == [200, 200, 200, 200, 429]


def test_the_daily_budget_counts_every_caller(client, reads, monkeypatch):
    monkeypatch.setenv("PUBLIC_CHECK_DAILY_BUDGET", "1")
    assert photo(client, shade=10).status_code == 200
    monkeypatch.setattr(check, "_user_id", lambda store, request: 8)  # another caller
    r = photo(client, shade=200)
    assert r.status_code == 429 and "budget" in r.json()["detail"].lower()
    monkeypatch.delenv("PUBLIC_CHECK_DAILY_BUDGET")
    assert check.daily_budget() == 150


def test_the_same_photo_within_24_hours_comes_from_the_cache(client, store, reads, monkeypatch):
    assert photo(client, shade=90).status_code == 200
    r = photo(client, shade=90)
    assert r.status_code == 200 and r.json()["cached"] is True and len(reads) == 1
    key = store._all("SELECT key FROM cache WHERE key LIKE 'check_photo:%'")[0]["key"]
    store._exec("UPDATE cache SET value = ? WHERE key = ?",
                (json.dumps({"at": "2026-01-01T00:00:00+00:00", "result": {}}), key))
    assert photo(client, shade=90).json().get("cached") is False and len(reads) == 2


def test_admin_sees_todays_usage(client, reads, admin):
    typed(client)
    photo(client)
    u = client.get("/admin/check-usage", headers=admin)
    assert u.status_code == 200
    body = u.json()
    assert body["photos_today"] == 1 and body["budget"] == 150 and body["reports"] == 0
    assert client.get("/admin/check-usage").status_code in (401, 403)


def test_a_photo_with_huge_dimensions_is_refused_before_it_is_decoded(client, reads):
    """A small file can declare tens of megapixels; decoding it whole would exhaust the server's memory."""
    buf = io.BytesIO()
    Image.new("1", (7000, 7000)).save(buf, "PNG")  # 49 megapixels, a few kB on disk
    r = client.post("/check/photo", files={"photo": ("p.png", buf.getvalue(), "image/png")})
    assert r.status_code == 422 and reads == []


def test_a_listed_official_site_is_not_called_unknown(client):
    res = by_key(typed(client, qr_text="https://www.squarepharma.com.bd/x").json())["qr"]
    assert res["status"] == "match" and res["host"] == "www.squarepharma.com.bd"
    assert by_key(typed(client, qr_text="https://squarepharma.com.bd.evil.com/").json())["qr"]["status"] == "elsewhere"


def test_an_unlisted_site_gets_the_planned_words_in_both_places():
    words = {"bn": "এই কোডটি এমন একটি সাইটে নিয়ে যায় যা আমরা নিশ্চিত করতে পারি না। এতে ভরসা করবেন না, একজন ফার্মাসিস্টকে দেখান।",
             "en": "This code opens a site we can't confirm. Don't trust it; show a pharmacist."}
    root = Path(__file__).resolve().parents[2]
    for lang, said in words.items():
        m = json.loads((root / f"frontend/messages/{lang}.json").read_text(encoding="utf-8"))["check"]
        assert m["row"]["qr"]["elsewhere"] == said and m["qrScan"]["unknown_site"] == said
