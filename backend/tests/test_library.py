"""Stage D: medicine cards. The pack-photo library and the "What it's for" text reach families only after a
pharmacist (or, for photos, the admin) has approved them. The team writes no medical text here; tests use
placeholders."""
import os
from io import BytesIO

from PIL import Image

from app import agent, prompts
from app.demo_seed import seed_demo
from tests.conftest import DOCTOR, PHARMACIST, admin_login

INFO = {"used_for_bn": "পরীক্ষার লেখা", "used_for_en": "test text", "source_url": "https://example.org/source"}
META = {"brand": "Napa", "strength": "500 mg", "source": "photographed by the pharmacist", "licence": "own photo, CC BY 4.0"}


def household(client):
    r = client.post("/patients", json={"name": "Card Home", "age": 70, "consent": True})
    pid, h = r.json()["id"], {"X-Family-Key": r.json()["family_key"]}
    assert client.post(f"/patients/{pid}/items?confirmed=true", json={"brand": "Napa", "strength": "500 mg", "frequency": "1+0+1"},
                       headers=h).status_code == 201
    return pid, h


def card(client, pid, h) -> dict:
    return next(i for i in client.get(f"/patients/{pid}/items", headers=h).json() if i["brand"] == "Napa")


def image(size=(80, 80), noise=False, fmt="PNG") -> bytes:
    img = Image.frombytes("RGB", size, os.urandom(size[0] * size[1] * 3)) if noise else Image.new("RGB", size, (35, 64, 142))
    buf = BytesIO()
    img.save(buf, fmt)
    return buf.getvalue()


def upload(client, data: bytes, headers=PHARMACIST, name="pack.png", ctype="image/png", **meta):
    return client.post("/library/images", data={**META, **meta}, files={"file": (name, data, ctype)}, headers=headers)


# ---- "What it's for": never shown before a pharmacist approves it ---------------------------------------------

def test_unapproved_text_never_reaches_the_family(client):
    pid, h = household(client)
    assert client.put("/library/generic-info/paracetamol", json=INFO, headers=PHARMACIST).status_code == 200
    c = card(client, pid, h)
    assert c["used_for_bn"] is None and c["used_for_en"] is None and c["used_for_source"] is None
    assert "test text" not in client.get(f"/patients/{pid}/items", headers=h).text

    assert client.post("/library/generic-info/paracetamol/approve", headers=PHARMACIST).status_code == 200
    c = card(client, pid, h)
    assert (c["used_for_bn"], c["used_for_en"], c["used_for_source"]) == ("পরীক্ষার লেখা", "test text", INFO["source_url"])

    # any edit takes the approval away until a pharmacist approves again
    assert client.put("/library/generic-info/paracetamol", json={**INFO, "used_for_en": "changed"},
                      headers=PHARMACIST).status_code == 200
    assert card(client, pid, h)["used_for_en"] is None


def test_only_a_pharmacist_approves_text(client):
    admin = admin_login(client)
    assert client.put("/library/generic-info/paracetamol", json=INFO, headers=admin).status_code == 200  # admin writes
    assert client.post("/library/generic-info/paracetamol/approve", headers=admin).status_code == 403
    assert client.post("/library/generic-info/paracetamol/approve", headers=DOCTOR).status_code == 403
    assert client.post("/library/generic-info/paracetamol/approve").status_code == 401
    assert client.put("/library/generic-info/paracetamol", json=INFO, headers=DOCTOR).status_code == 403
    assert client.put("/library/generic-info/paracetamol", json=INFO).status_code == 401


def test_text_past_its_review_date_is_hidden(client):
    pid, h = household(client)
    client.put("/library/generic-info/paracetamol", json={**INFO, "review_by": "2020-01-01"}, headers=PHARMACIST)
    client.post("/library/generic-info/paracetamol/approve", headers=PHARMACIST)
    assert card(client, pid, h)["used_for_en"] is None


def test_every_library_change_is_audited(client, store):
    client.put("/library/generic-info/paracetamol", json=INFO, headers=PHARMACIST)
    client.post("/library/generic-info/paracetamol/approve", headers=PHARMACIST)
    upload(client, image())
    actions = {r["action"] for r in store._all("SELECT action FROM audit_log")}
    assert {"generic_info.write", "generic_info.approve", "medicine_image.upload"} <= actions


# ---- demo placeholders ----------------------------------------------------------------------------------------

def test_demo_rows_are_labelled_and_only_shown_in_demo_mode(client, store, monkeypatch):
    pid = seed_demo(store)["patient_id"]
    items = client.get(f"/patients/{pid}/items").json()
    shown = [i for i in items if i["used_for_en"]]
    assert shown and all(i["used_for_en"] == "Demo text, not for patients." for i in shown)
    assert all(i["used_for_bn"] == "ডেমো লেখা, রোগীর জন্য নয়।" for i in shown)
    monkeypatch.setenv("DEMO_MODE", "false")
    assert not any(i["used_for_en"] for i in client.get(f"/patients/{pid}/items").json())


# ---- the pack-photo library -------------------------------------------------------------------------------------

def test_uploads_refuse_non_images_and_anything_over_200_kb(client):
    assert upload(client, b"%PDF-1.4 not an image", name="x.pdf", ctype="application/pdf").status_code == 415
    assert upload(client, b"\x89PNG\r\n\x1a\nbroken", ctype="image/png").status_code == 415  # says png, is not
    big = image((300, 300), noise=True)
    assert len(big) > 200 * 1024
    assert upload(client, big).status_code == 413


def test_only_admin_or_pharmacist_upload(client):
    assert upload(client, image(), headers=DOCTOR).status_code == 403
    assert upload(client, image(), headers={}).status_code == 401
    assert upload(client, image(), headers=admin_login(client)).status_code == 201


def test_a_photo_reaches_the_family_only_after_approval_as_webp(client):
    pid, h = household(client)
    r = upload(client, image(fmt="JPEG"), ctype="image/jpeg")
    assert r.status_code == 201
    iid = r.json()["id"]
    assert client.get(f"/medicine-images/{iid}").status_code == 404
    assert card(client, pid, h)["image_id"] is None
    assert client.get(f"/library/images/{iid}", headers=PHARMACIST).status_code == 200  # the team previews it
    assert client.get(f"/library/images/{iid}", headers=h).status_code == 401  # a family cannot

    assert client.post(f"/library/images/{iid}/approve", headers=PHARMACIST).status_code == 200
    assert card(client, pid, h)["image_id"] == iid
    got = client.get(f"/medicine-images/{iid}")
    assert got.status_code == 200 and got.headers["content-type"] == "image/webp"
    assert got.content[:4] == b"RIFF" and got.content[8:12] == b"WEBP" and len(got.content) <= 200 * 1024


def test_library_lists_are_for_the_team_only(client):
    assert client.get("/library").status_code == 401
    assert client.get("/library", headers=DOCTOR).status_code == 403
    assert client.get("/library", headers=PHARMACIST).status_code == 200


# ---- the card's other fields ----------------------------------------------------------------------------------

def test_frequency_is_kept_as_written(client):
    pid, h = household(client)
    assert card(client, pid, h)["frequency"] == "1+0+1"


def test_extraction_reads_frequency_from_prescriptions():
    assert "frequency" in agent.ExtractedItem.model_fields
    assert '"frequency"' in prompts.load("extract_strip")


def test_photos_go_to_private_supabase_storage_when_configured(client, monkeypatch):
    from app import library
    monkeypatch.setenv("SUPABASE_URL", "https://proj.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "service-key")
    kept: dict = {}

    class R:
        def __init__(self, status_code, content=b""):
            self.status_code, self.content = status_code, content

    def post(url, content, headers, timeout):
        kept["url"], kept["bytes"] = url, content
        return R(200)

    monkeypatch.setattr(library.httpx, "post", post)
    monkeypatch.setattr(library.httpx, "get", lambda url, headers, timeout: R(200, kept["bytes"]))
    iid = upload(client, image()).json()["id"]
    assert kept["url"].startswith("https://proj.supabase.co/storage/v1/object/medicine-images/")
    client.post(f"/library/images/{iid}/approve", headers=PHARMACIST)
    got = client.get(f"/medicine-images/{iid}")  # served through the API: the bucket stays private
    assert got.status_code == 200 and got.content == kept["bytes"]


# ---- photo matching: normalised names, aliases, brand id, and never across strengths -------------------------

def add(client, h, pid, brand, strength):
    r = client.post(f"/patients/{pid}/items?confirmed=true", json={"brand": brand, "strength": strength}, headers=h)
    assert r.status_code == 201
    return r.json()["id"]


def photo_of(client, pid, h, item_id):
    return next(i for i in client.get(f"/patients/{pid}/items", headers=h).json() if i["id"] == item_id)["image_id"]


def approved(client, **meta) -> int:
    iid = upload(client, image(), **meta).json()["id"]
    assert client.post(f"/library/images/{iid}/approve", headers=PHARMACIST).status_code == 200
    return iid


def test_spelling_variants_find_the_same_photo(client):
    from app import library
    assert library.photo_key("Napa Ext.") == library.photo_key("NAPA-EXTEND") == library.photo_key("napa  extend 665 mg")
    assert library.brand_id("Napa Ext") == library.brand_id("napa extend") != library.brand_id("Napa Extra")
    pid, h = household(client)
    iid = approved(client, brand="Napa Extend", strength="665 mg")
    for spelling in ("napa ext", "NAPA-EXTEND", "Napa  Extend."):
        assert photo_of(client, pid, h, add(client, h, pid, spelling, "665mg")) == iid


def test_two_strengths_never_share_a_photo(client):
    pid, h = household(client)
    five = approved(client, brand="Seclo", strength="20 mg")
    assert photo_of(client, pid, h, add(client, h, pid, "Seclo", "40 mg")) is None  # no 40 mg photo: none, not the 20 mg one
    assert photo_of(client, pid, h, add(client, h, pid, "Seclo", "20mg")) == five
    assert photo_of(client, pid, h, add(client, h, pid, "Seclo", "")) is None       # strength unread: no photo


def test_a_pharmacist_edits_the_also_known_as_list(client, store):
    pid, h = household(client)
    iid = approved(client, brand="Seclo", strength="20 mg")
    item = add(client, h, pid, "Seklo", "20 mg")  # a spelling no rule knows
    assert photo_of(client, pid, h, item) is None
    assert client.put(f"/library/images/{iid}/aliases", json={"aliases": ["Seklo"]}, headers=admin_login(client)).status_code == 403
    assert client.put(f"/library/images/{iid}/aliases", json={"aliases": ["Seklo"]}, headers=DOCTOR).status_code == 403
    r = client.put(f"/library/images/{iid}/aliases", json={"aliases": ["Seklo", " "]}, headers=PHARMACIST)
    assert r.status_code == 200 and r.json()["aliases"] == ["Seklo"]
    assert photo_of(client, pid, h, item) == iid
    assert "medicine_image.aliases" in {r["action"] for r in store._all("SELECT action FROM audit_log")}


def test_upload_needs_a_strength(client):
    r = client.post("/library/images", data={k: v for k, v in META.items() if k != "strength"},
                    files={"file": ("p.png", image(), "image/png")}, headers=PHARMACIST)
    assert r.status_code == 422


# ---- storage guard while photos live in the database ----------------------------------------------------------

def test_the_library_stops_at_500_photos_in_the_database_and_reports_its_size(client, monkeypatch):
    from app import library
    monkeypatch.setattr(library, "DB_PHOTO_CAP", 2)
    assert upload(client, image()).status_code == 201
    assert upload(client, image()).status_code == 201
    r = upload(client, image())
    assert r.status_code == 507
    use = client.get("/library/usage", headers=admin_login(client)).json()
    assert use["photos"] == 2 and use["cap"] == 2 and use["storage"] == "database" and use["bytes"] > 0
    assert client.get("/library/usage").status_code == 401
