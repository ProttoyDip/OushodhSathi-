"""Congress Day fix 1: on the pilot (DEMO_MODE off) the invented demo household is read-only for everyone.
Reads still work there; on the demo site (DEMO_MODE on) writes still work."""
import pytest

from app.models import MedicineItemIn, PatientIn
from tests.conftest import PHARMACIST


@pytest.fixture
def demo_home(store):
    p = store.create_patient(PatientIn(name="Rahima Begum", age=68, is_demo=True), consent=True)
    item = store.add_item(p.id, MedicineItemIn(brand="Napa", strength="500 mg"))
    return p.id, item.id


def _writes(pid: int, item_id: int):
    return [
        ("post", f"/patients/{pid}/items", {"brand": "Seclo"}),
        ("patch", f"/items/{item_id}", {"pills_left": 5}),
        ("delete", f"/items/{item_id}", None),
        ("patch", f"/patients/{pid}", {"name": "Changed"}),
        ("post", f"/patients/{pid}/bp", {"systolic": 120, "diastolic": 80}),
        ("post", f"/patients/{pid}/questions", {"text": "Is this safe?"}),
        ("post", f"/patients/{pid}/family-key/rotate", None),
        ("delete", f"/patients/{pid}", None),
    ]


@pytest.mark.parametrize("headers", [{}, PHARMACIST], ids=["anyone", "real-reviewer"])
def test_pilot_demo_household_is_read_only(client, demo_home, monkeypatch, headers):
    monkeypatch.setenv("DEMO_MODE", "0")
    pid, item_id = demo_home
    for method, path, body in _writes(pid, item_id):
        kw = {"json": body} if body is not None else {}
        r = getattr(client, method)(path, headers=headers, **kw)
        assert r.status_code == 403, (method, path, r.status_code, r.text)
    # reads still work
    assert client.get(f"/patients/{pid}").status_code == 200
    assert client.get(f"/patients/{pid}/items").status_code == 200


def test_pilot_demo_household_sathi_still_answers(client, demo_home, monkeypatch):
    """Asking Sathi is a POST that only reads."""
    monkeypatch.setenv("DEMO_MODE", "0")
    pid, _ = demo_home
    r = client.post("/assistant/ask", json={"patient_id": pid, "question": "How do I print the passport?"})
    assert r.status_code == 200, r.text


def test_demo_site_demo_household_still_writes(client, demo_home):
    pid, item_id = demo_home  # DEMO_MODE is on in tests by default
    assert client.post(f"/patients/{pid}/items", json={"brand": "Seclo"}).status_code == 201
    assert client.patch(f"/items/{item_id}", json={"pills_left": 5}).status_code == 200
