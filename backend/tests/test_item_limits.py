"""Congress Day fix 2: limits on what a family (or the scan) may store for one medicine."""
import pytest

from app.agent import ExtractedItem
from app.models import MedicineItemIn
from tests.test_api import make_patient


@pytest.fixture
def pid(client):
    return make_patient(client)


@pytest.mark.parametrize("body", [
    {"brand": ""},
    {"brand": "N" * 121},
    {"brand": "Napa", "strength": "5" * 81},
    {"brand": "Napa", "form": "f" * 81},
    {"brand": "Napa", "prescriber": "p" * 81},
    {"brand": "Napa", "expiry": "03/2027"},
    {"brand": "Napa", "expiry": "2027-13"},
    {"brand": "Napa", "source": "telepathy"},
    {"brand": "Napa", "pills_left": -1},
    {"brand": "Napa", "pills_left": 2001},
    {"brand": "Napa", "doses_per_day": 13},
    {"brand": "Napa", "doses_per_day": -1},
])
def test_over_limit_item_is_422(client, pid, body):
    assert client.post(f"/patients/{pid}/items", json=body).status_code == 422


@pytest.mark.parametrize("body", [
    {"brand": ""}, {"brand": "N" * 121}, {"strength": "5" * 81}, {"prescriber": "p" * 81},
    {"expiry": "next year"}, {"pills_left": 2001}, {"doses_per_day": 13},
])
def test_over_limit_patch_is_422(client, pid, body):
    item = client.post(f"/patients/{pid}/items", json={"brand": "Napa"}).json()
    assert client.patch(f"/items/{item['id']}", json=body).status_code == 422


@pytest.mark.parametrize("body", [
    {"brand": "N" * 120, "strength": "5" * 80, "form": "f" * 80, "prescriber": "p" * 80,
     "expiry": "2027-03", "source": "strip", "pills_left": 2000, "doses_per_day": 12},
    {"brand": "Napa", "expiry": "", "source": "manual", "pills_left": 0, "doses_per_day": 0},
    {"brand": "Napa", "expiry": None, "source": None},
    {"brand": "Napa", "source": "box"},
    {"brand": "Napa", "source": "prescription"},
])
def test_items_at_the_limits_are_accepted(client, pid, body):
    assert client.post(f"/patients/{pid}/items", json=body).status_code == 201


def test_scan_output_still_makes_valid_items():
    """A long reading from the vision model is shortened, never a failed scan."""
    x = ExtractedItem(brand="B" * 300, strength="S" * 200, form="F" * 200, prescriber="P" * 200,
                      expiry="2027-3", source="box", confidence=0.9)
    item = MedicineItemIn(brand=x.brand, strength=x.strength or None, form=x.form or None,
                          expiry=x.expiry, prescriber=x.prescriber, source=x.source, confidence=x.confidence)
    assert len(item.brand) == 120 and len(item.strength) == 80 and item.expiry == "2027-03"


def test_demo_seed_items_are_valid(store):
    from app.demo import DEMO_ITEMS
    from app.demo_seed import seed_demo
    for it in DEMO_ITEMS:
        MedicineItemIn.model_validate(it.model_dump())
    seed_demo(store)
