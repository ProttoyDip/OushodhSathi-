"""QR check on /check (switch QR_VERIFY): the server opens a code's link only when the host is on the admin's list of
official sites, over https, never following a redirect off that list, and reports what the site says in its own
words. It never says genuine, real, fake (or আসল, নকল)."""
import json
import logging
from pathlib import Path

import httpx
import pytest

from app import qr_verify
from tests.conftest import admin_login

ROOT = Path(__file__).resolve().parents[2]
OK = "https://dgda.gov.bd/verify?serial=SECRET123"
PAGE = "<html><head><title>Product check</title><script>var x='genuine'</script></head><body><p>Napa 500 mg, batch B12.</p></body></html>"


@pytest.fixture
def web(monkeypatch):
    """A fake internet: set web.pages[url] = (status, headers, body) or an exception; web.asked lists what was opened."""
    class Web:
        pages: dict = {}
        asked: list = []
    w = Web()
    w.pages, w.asked = {OK: (200, {"content-type": "text/html; charset=utf-8"}, PAGE)}, []

    def handler(request):
        w.asked.append(request)
        page = w.pages.get(str(request.url), (404, {}, ""))
        if isinstance(page, Exception):
            raise page
        return httpx.Response(page[0], headers=page[1], content=page[2])
    monkeypatch.setattr(qr_verify, "_transport", lambda: httpx.MockTransport(handler))
    monkeypatch.setattr(qr_verify, "_is_public", lambda host: True)
    monkeypatch.setenv("QR_VERIFY", "1")
    return w


def scan(client, text):
    r = client.post("/check/qr", json={"text": text})
    assert r.status_code == 200, r.text
    return r.json()


def test_an_official_link_is_opened_and_quoted_with_its_site_and_time(client, web):
    r = scan(client, OK)
    assert r["result"] == "official" and r["host"] == "dgda.gov.bd" and r["checked_at"] and r["url"] == OK
    assert "Napa 500 mg, batch B12." in r["says"] and "var x" not in r["says"]
    assert "cookie" not in web.asked[0].headers and "authorization" not in web.asked[0].headers


def test_a_subdomain_of_a_listed_site_counts(client, web):
    web.pages["https://www.squarepharma.com.bd/p/1"] = (200, {"content-type": "text/html"}, "<p>Seclo 20</p>")
    assert scan(client, "https://www.squarepharma.com.bd/p/1")["result"] == "official"


@pytest.mark.parametrize("link", [
    "https://dgda.gov.bd.evil.com/verify", "https://evildgda.gov.bd/x", "https://dgda-gov.bd/x", "http://dgda.gov.bd/verify",
    "https://xn--dgd-5cd.gov.bd/x", "https://xn--e1a.dgda.gov.bd/x", "https://dgdа.gov.bd/x", "https://dgda.gov.bd@evil.com/x",
    "https://user:pw@dgda.gov.bd/x", "https://evil.com\\@dgda.gov.bd/x", "https://dgda.gov.bd:8443/x", "https://127.0.0.1/x",
    "https://[::1]/x", "https://169.254.169.254/latest", "ftp://dgda.gov.bd/x", "https://dgda.gov.bd./x", "www.evil.com/x",
    "https://[bad", "https://dgda.gov.bd:99999/x", "https://dgda.gov.bd/\r\nHost: evil"])
def test_anything_else_is_an_unknown_site_and_is_never_opened(client, web, link):
    r = scan(client, link)
    assert r["result"] == "unknown_site" and web.asked == []
    assert "url" not in r and "says" not in r


def test_a_redirect_off_the_list_is_not_followed(client, web):
    web.pages[OK] = (302, {"location": "https://evil.com/ok"}, "")
    assert scan(client, OK)["result"] == "unknown_site"
    assert [r.url.host for r in web.asked] == ["dgda.gov.bd"]
    web.pages[OK] = (302, {"location": "http://dgda.gov.bd/plain"}, "")
    assert scan(client, OK)["result"] == "unknown_site"


def test_a_redirect_between_listed_sites_is_followed_but_not_for_ever(client, web):
    web.pages[OK] = (301, {"location": "/v2"}, "")
    web.pages["https://dgda.gov.bd/v2"] = (200, {"content-type": "text/html"}, "<p>Batch B12</p>")
    assert scan(client, OK)["says"] == "Batch B12"
    web.pages["https://dgda.gov.bd/v2"] = (301, {"location": "/v2"}, "")
    web.asked.clear()
    assert scan(client, OK)["result"] == "official_unread" and len(web.asked) <= 5


@pytest.mark.parametrize("page", [httpx.ReadTimeout("slow"), httpx.ConnectError("down"), (500, {}, "oops"),
                                  (200, {"content-type": "application/pdf"}, "%PDF"), (200, {"content-type": "text/html"}, "")])
def test_a_site_that_does_not_answer_is_said_plainly(client, web, page):
    web.pages[OK] = page
    r = scan(client, OK)
    assert r["result"] == "official_unread" and r["url"] == OK and "says" not in r


def test_only_the_first_part_of_a_huge_page_is_read(client, web):
    web.pages[OK] = (200, {"content-type": "text/html"}, "<p>Napa</p>" + "x" * 5_000_000)
    r = scan(client, OK)
    assert r["result"] == "official" and len(r["says"]) <= qr_verify.SAYS_MAX


def test_a_slow_drip_stops_at_five_seconds(client, web, monkeypatch):
    def drip():
        for _ in range(100):
            yield b"<p>x</p>"
    web.pages[OK] = (200, {"content-type": "text/html"}, drip())
    clock = iter(range(0, 1000, 3))
    monkeypatch.setattr(qr_verify, "_clock", lambda: next(clock))
    assert scan(client, OK)["result"] == "official_unread"


def test_a_host_that_resolves_to_a_private_address_is_not_opened(client, web, monkeypatch):
    monkeypatch.setattr(qr_verify, "_is_public", lambda host: False)
    assert scan(client, OK)["result"] == "official_unread" and web.asked == []


@pytest.mark.parametrize("word", ["genuine", "Real", "authentic", "fake", "counterfeit", "আসল", "নকল নয়"])
def test_a_verdict_word_from_the_site_is_never_repeated(client, web, word):
    web.pages[OK] = (200, {"content-type": "text/html; charset=utf-8"}, f"<p>This product is {word}.</p>")
    r = scan(client, OK)
    assert r["result"] == "official_unread" and word.lower() not in json.dumps(r, ensure_ascii=False).lower()


@pytest.mark.parametrize("text", ["123456789", "(01)08941100123456(21)ABC", "BATCH:B12 EXP 11/27"])
def test_a_serial_points_to_the_number_on_the_pack(client, web, text):
    r = scan(client, text)
    assert r["result"] == "code" and web.asked == [] and text not in json.dumps(r)


DEMO_LABEL = {"bn": "ডেমো কোড: স্কয়ারের অফিসিয়াল সাইটের লিংক, আসল প্যাক থেকে নয়",
              "en": "Demo code linking to Square's official site, not from a real pack"}


def test_the_words_on_screen_promise_nothing_and_name_no_sms_number():
    for lang in ("bn", "en"):
        m = json.loads((ROOT / f"frontend/messages/{lang}.json").read_text(encoding="utf-8"))["check"]["qrScan"]
        assert m.pop("demoCode") == DEMO_LABEL[lang]  # the one fixed sentence that may say it, about our own demo code
        said = " ".join(m.values()).lower()
        assert not any(w in said for w in ("genuine", "real", "authentic", "fake", "আসল", "নকল")), said
        assert not any(ch.isdigit() for ch in m["code"])
        assert "SMS" in m["code"]


def test_only_the_host_is_logged(client, web, caplog):
    with caplog.at_level(logging.DEBUG):
        scan(client, OK)
    assert "dgda.gov.bd" in caplog.text and "SECRET123" not in caplog.text


def test_it_shares_the_typed_checks_hourly_limit(client, web, monkeypatch):
    from app import check
    monkeypatch.setattr(check, "TYPED_PER_HOUR", 2)
    scan(client, "1"), scan(client, "2")
    assert client.post("/check/qr", json={"text": "3"}).status_code == 429


def test_switched_off_there_is_no_route_to_use(client, web, monkeypatch):
    monkeypatch.setenv("QR_VERIFY", "0")
    assert client.post("/check/qr", json={"text": OK}).status_code == 404 and web.asked == []


def test_the_admin_edits_the_list_with_a_record(client, web, store):
    admin = admin_login(client)
    assert client.get("/admin/domains").status_code in (401, 403)
    rows = client.get("/admin/domains", headers=admin).json()
    assert {"dgda.gov.bd", "squarepharma.com.bd"} <= {r["domain"] for r in rows}
    assert all(r["name"] and r["source_url"].startswith("https://") and r["checked_on"] for r in rows)
    body = {"domain": "Example-Pharma.com", "name": "Example", "source_url": "https://example-pharma.com/", "checked_on": "2026-12-25"}
    assert client.post("/admin/domains", json=body, headers=admin).status_code == 201
    web.pages["https://example-pharma.com/a"] = (200, {"content-type": "text/html"}, "<p>Hello</p>")
    assert scan(client, "https://example-pharma.com/a")["result"] == "official"
    assert client.delete("/admin/domains/dgda.gov.bd", headers=admin).status_code == 200
    assert scan(client, OK)["result"] == "unknown_site"  # and the seed does not bring it back
    assert client.delete("/admin/domains/dgda.gov.bd", headers=admin).status_code == 404
    actions = [a["action"] for a in store.audits()] if hasattr(store, "audits") else [a["action"] for a in store._all("SELECT action FROM audit_log")]
    assert "domain.add" in actions and "domain.remove" in actions


@pytest.mark.parametrize("domain", ["gov.bd", "com.bd", "com", "localhost", "10.0.0.1", "xn--e1a.com", "a b.com", "https://x.com", "x.com/a", "dgdа.gov.bd"])
def test_a_domain_that_would_open_the_list_too_wide_is_refused(client, web, domain):
    body = {"domain": domain, "name": "Bad", "source_url": "https://example.com/", "checked_on": "2026-12-25"}
    assert client.post("/admin/domains", json=body, headers=admin_login(client)).status_code == 422
