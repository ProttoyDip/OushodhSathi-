"""Congress Day fix 6: a new household's age is 18 to 120, on the server as on /start."""
import pytest

from tests.test_accounts import browser  # noqa: F401 - fixture


def _create(client, age):
    return client.post("/patients", json={"name": "Test", "age": age, "consent": True})


@pytest.mark.parametrize("age", [0, 5, 17, 121])
def test_age_outside_18_to_120_is_refused(client, age):
    assert _create(client, age).status_code == 422


@pytest.mark.parametrize("age", [18, 68, 120])
def test_age_18_to_120_is_accepted(client, age):
    assert _create(client, age).status_code == 201


@pytest.mark.parametrize("age,code", [(17, 422), (121, 422), (18, 201)])
def test_a_new_family_household_has_the_same_age_limit(browser, age, code):
    from tests.test_accounts import signup
    b = browser()
    signup(b)
    r = b.post("/families", json={"name": "F", "consent": True, "patient": {"name": "P", "age": age}})
    assert r.status_code == code, r.text
