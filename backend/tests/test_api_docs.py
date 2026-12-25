"""Swagger UI at /docs (app/api_docs.py): on the demo API only, from our own origin, behind the site's /api proxy."""
import re

import pytest

from app import api_docs, main

TAGS = {"family", "scan", "review", "sathi", "check", "admin", "jobs", "service"}


def schema(client):
    return client.get("/openapi.json").json()


@pytest.mark.parametrize("path", ["/docs", "/openapi.json", "/docs-assets/swagger-ui-bundle.js", "/docs-assets/swagger-ui.css"])
def test_docs_are_on_the_demo_and_not_found_on_the_pilot(client, monkeypatch, path):
    monkeypatch.setenv("DEMO_MODE", "1")
    assert client.get(path).status_code == 200
    for off in ("0", "false", ""):
        monkeypatch.setenv("DEMO_MODE", off)
        assert client.get(path).status_code == 404


def test_redoc_is_not_served(client, monkeypatch):
    for mode in ("1", "0"):
        monkeypatch.setenv("DEMO_MODE", mode)
        assert client.get("/redoc").status_code == 404


def test_the_page_loads_nothing_from_another_site_and_works_under_the_proxy(client):
    html = client.get("/docs").text
    assert "https://" not in html and "http://" not in html
    # relative addresses: /docs asks for /openapi.json, /api/docs for /api/openapi.json
    assert "url: 'openapi.json'" in html
    assert {"docs-assets/swagger-ui-bundle.js", "docs-assets/swagger-ui.css"} <= set(re.findall(r'(?:src|href)="([^"]+)"', html))
    assert schema(client)["servers"] == [{"url": ".", "description": "This demo server"}]


def test_only_the_listed_files_are_served(client):
    for name in ("LICENSE.txt", "..%2Fmain.py", "x.js"):
        assert client.get(f"/docs-assets/{name}").status_code == 404


def test_secret_gated_internals_are_hidden(client):
    paths = schema(client)["paths"]
    for hidden in ("/jobs/tick", "/admin/setup", "/whatsapp/webhook", "/calls/webhook/{name}", "/docs", "/openapi.json"):
        assert hidden not in paths
    assert not [p for p in paths if "webhook" in p]


def test_it_reads_well_for_a_judge(client):
    s = schema(client)
    assert s["info"]["title"] == "OushodhSathi API" and "demo data only" in s["info"]["description"].lower()
    assert {t["name"] for t in s["tags"]} == TAGS and all(t["description"] for t in s["tags"])
    ops = {f"{m.upper()} {p}": o for p, methods in s["paths"].items() for m, o in methods.items()}
    assert all(len(o["tags"]) == 1 and o["tags"][0] in TAGS for o in ops.values())
    assert {o["tags"][0] for o in ops.values()} == TAGS
    for route, summary in api_docs.SUMMARIES.items():
        assert ops[route]["summary"] == summary
    for route, tag in {"GET /patients/{pid}": "family", "POST /patients/{pid}/scan": "scan", "GET /flags": "review",
                       "POST /assistant/ask": "sathi", "POST /check/qr": "check", "GET /admin/audit": "admin",
                       "POST /calls/run-due": "jobs", "GET /health": "service",
                       "POST /patients/{pid}/schedule/approve": "review"}.items():
        assert ops[route]["tags"] == [tag], route


def test_no_other_docs_route_is_left_open():
    assert main.app.docs_url is None and main.app.redoc_url is None and main.app.openapi_url is None
