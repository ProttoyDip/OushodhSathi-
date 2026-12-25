"""Cheaper brands of the same medicine (switch SAVINGS): same generic, strength, form and release type, prices from
the repo's own list, and nothing reaches the family before the pharmacist ticks it."""
import json
import re
from pathlib import Path

import pytest

from app import savings
from app.models import MedicineItem
from app.tables import BrandRow, load_brands
from tests.conftest import DOCTOR, PHARMACIST

ROOT = Path(__file__).resolve().parents[2]
APPROVED = "2026-10-01T00:00:00+00:00"


def med(**kw):
    return MedicineItem(**{**dict(id=1, patient_id=1, brand="Angilock", generic="losartan", strength="50 mg", form="tablet",
                                  confirmed=True, doses_per_day=1, schedule=["morning"], schedule_approved_at=APPROVED), **kw})


def row(brand, price, release="plain", **kw):
    return BrandRow(**{**dict(brand=brand, generic="metoprolol", drug_class="beta-blocker", manufacturer="", verified=False, note="",
                              source_file="x", strength="50 mg", form="tablet", mrp_bdt=price, pack_source="list", release=release), **kw})


def found(monkeypatch, rows, **item):
    monkeypatch.setattr(savings, "load_brands", lambda: {r.brand.lower(): r for r in rows})
    return savings.find_savings([med(**{"brand": "Metoa", "generic": "metoprolol", **item})], set())["items"]


def test_the_same_product_is_found(monkeypatch):
    assert found(monkeypatch, [row("Metoa", 10), row("Metob", 6)])[0]["alternative"]["brand"] == "Metob"


@pytest.mark.parametrize("other", [
    row("Metob SR", 6, "SR"), row("Metob", 6, "ER"), row("Metob", 6, ""), row("Metob XR", 6), row("Metob", 6, strength="50 mg SR"),
    row("Metob", 6, strength="25 mg"), row("Metob", 6, strength=""), row("Metob", 6, form="capsule"), row("Metob", 6, form=""),
    row("Metob", None), row("Metob", 6, generic="metoprolol + hydrochlorothiazide")])
def test_another_release_strength_form_or_no_price_is_never_matched(monkeypatch, other):
    assert found(monkeypatch, [row("Metoa", 10), other]) == []


@pytest.mark.parametrize("item", [{"strength": None}, {"form": None}, {"strength": "50 mg SR"}, {"form": "SR tablet"}])
def test_a_pack_with_a_missing_or_different_field_gets_no_suggestion(monkeypatch, item):
    assert found(monkeypatch, [row("Metoa", 10), row("Metob", 6)], **item) == []


def test_two_slow_release_brands_match_only_the_same_kind(monkeypatch):
    rows = [row("Metoa SR", 10, "SR"), row("Metob SR", 6, "SR"), row("Metoc ER", 5, "ER"), row("Metod", 4)]
    assert found(monkeypatch, rows, brand="Metoa SR")[0]["alternative"]["brand"] == "Metob SR"


def test_every_price_names_its_source_and_date():
    r = savings.find_savings([med()], set())
    assert r["price_as_of"] and r["items"][0]["alternative"]["pack_source"]
    assert all(b.release for b in load_brands().values() if b.brand in ("Angilock", "Osartil"))


@pytest.fixture
def home(client, monkeypatch):
    monkeypatch.setenv("SAVINGS", "1")
    p = client.post("/patients", json={"name": "Savings", "age": 70, "consent": True}).json()
    client.headers["X-Family-Key"] = p["family_key"]
    client.post(f"/patients/{p['id']}/items?confirmed=true",
                json={"brand": "Angilock", "strength": "50 mg", "form": "tablet", "schedule": ["morning"], "doses_per_day": 1})
    client.post(f"/patients/{p['id']}/check")
    client.post(f"/patients/{p['id']}/schedule/approve", json={"reviewer": "P"}, headers=PHARMACIST)
    return p["id"]


def family(client, pid):
    return client.get(f"/patients/{pid}/savings").json()


def tick(client, pid, show=True, alt="Osartil", headers=PHARMACIST):
    item = client.get(f"/patients/{pid}/savings/review", headers=PHARMACIST).json()["items"][0]["item_id"]
    return client.put(f"/patients/{pid}/savings/{item}", json={"alternative": alt, "show": show}, headers=headers)


def test_the_family_sees_nothing_until_the_pharmacist_ticks_it(client, home, store):
    assert family(client, home)["items"] == []
    [r] = client.get(f"/patients/{home}/savings/review", headers=PHARMACIST).json()["items"]
    assert r["alternative"]["brand"] == "Osartil" and r["shown"] is False
    assert tick(client, home).status_code == 200
    assert [i["alternative"]["brand"] for i in family(client, home)["items"]] == ["Osartil"]
    assert any(a["action"] == "savings.show" for a in store._all("SELECT action FROM audit_log"))
    assert tick(client, home, show=False).status_code == 200 and family(client, home)["items"] == []


def test_only_the_pharmacist_and_only_a_brand_we_suggested(client, home):
    assert tick(client, home, headers=DOCTOR).status_code == 403
    assert tick(client, home, headers={}).status_code in (401, 403)
    assert tick(client, home, alt="Osartil Plus").status_code == 409
    assert client.get(f"/patients/{home}/savings/review").status_code in (401, 403)
    assert family(client, home)["items"] == []


def test_a_tick_does_not_outlive_a_change_to_the_medicine(client, home, store):
    tick(client, home)
    item = store.list_items(home)[0]
    store.update_item(item.id, strength="100 mg")
    assert family(client, home)["items"] == []


def test_switched_off_nothing_is_shown_even_if_it_was_ticked(client, home, monkeypatch):
    tick(client, home)
    monkeypatch.setenv("SAVINGS", "0")
    assert family(client, home)["items"] == []
    assert client.get(f"/patients/{home}/savings/review", headers=PHARMACIST).status_code == 404


def test_no_wording_tells_anyone_to_switch():
    for lang in ("bn", "en"):
        m = json.loads((ROOT / f"frontend/messages/{lang}.json").read_text(encoding="utf-8"))
        said = json.dumps([m["savings"], m["review"]["savings"]], ensure_ascii=False) + savings.NOTICE_BN + savings.NOTICE_EN
        assert not re.search(r"\bswitch|change to|বদলে নিন|বদলে ফেলুন|পরিবর্তন করুন", said, re.I)


def test_the_demo_has_one_ticked_alternative_and_a_reset_keeps_it_at_one(client, store, monkeypatch):
    from app import demo_seed
    monkeypatch.setenv("SAVINGS", "1")
    for _ in range(2):
        pid = demo_seed.seed_demo(store)["patient_id"]
        items = client.get(f"/patients/{pid}/savings").json()["items"]
        assert [(i["brand"], i["alternative"]["brand"]) for i in items] == [("Angilock", "Osartil")]
        assert len(store._all("SELECT * FROM savings_approval")) == 1


@pytest.mark.parametrize("page", ["(family)/p/[id]/report", "(family)/p/[id]/results", "passport/[id]"])
def test_every_family_page_that_should_show_an_approved_brand_asks_for_it(page):
    """The endpoint answered, but the results and passport pages never asked (found on the live demo, 2026-12-25)."""
    assert "<SavingsCard pid={pid} />" in (ROOT / "frontend/src/app" / page / "page.tsx").read_text(encoding="utf-8")


def test_the_card_says_ask_before_changing():
    m = json.loads((ROOT / "frontend/messages/bn.json").read_text(encoding="utf-8"))["savings"]["line"]
    assert m.startswith("একই ওষুধের কম দামের ব্র্যান্ড: {alt}") and m.endswith("বদলানোর আগে ডাক্তার বা ফার্মাসিস্টকে জিজ্ঞেস করুন।")
