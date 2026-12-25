"""Swagger UI for the judges: /docs and /openapi.json on the DEMO API only; the pilot answers 404.

Reached at <demo site>/api/docs through the Vercel proxy. Every address in the page is relative, so the same page
works at /docs (local) and /api/docs, and "Try it out" calls the API the page came from. The Swagger UI files are
our own copies (app/swagger_ui/): the site's Content-Security-Policy allows no other origin, and stays as it is.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.routing import APIRoute

ASSETS = {"swagger-ui-bundle.js": "text/javascript", "swagger-ui.css": "text/css"}

DESCRIPTION = """Medicine safety for elderly people in Bangladesh. A family scans the medicine strips at home; the API
lists the medicines, checks them with fixed rules, and a pharmacist or doctor confirms each finding before the family
sees it.

**Safety rules**
- AI only reads photos and text. Fixed, tested rules create the findings.
- A pharmacist or doctor confirms a finding before a family sees it.
- The API never tells anyone to stop, start or change a medicine, and never says that a pack is genuine or fake.

**Demo data only.** Every household here is invented. Please do not enter a real person's details.

**Try it out:** open `GET /patients/{pid}` with `pid` = 1. For the *review* group, first run `POST /auth/demo-reviewer`
with `{"role": "pharmacist"}`; the browser then keeps you signed in."""

TAGS = {
    "family": "What a family sees and does: the household, results, passport, reminders, sharing and accounts.",
    "scan": "From a photo to a checked medicine list: scanning, editing items and running the safety rules.",
    "review": "For the pharmacist and doctor: the priority queue, decisions, and what a family may see.",
    "sathi": "Sathi, the helper that answers in Bangla. Emergencies get a fixed answer, not an AI one.",
    "check": "The public pack check. It compares a pack with the records we hold and gives no verdict.",
    "admin": "For the signed-in admin: reviewer accounts, recall notices, official sites and the audit log.",
    "jobs": "Work that is normally run on a schedule. Admin only.",
    "service": "Health, AI models, evaluation numbers and the demo reset.",
}

SUMMARIES = {
    "GET /patients/{pid}": "One household",
    "GET /patients/{pid}/flags": "Findings the family may see (confirmed ones only)",
    "GET /patients/{pid}/status": "Is the review finished?",
    "GET /patients/{pid}/today": "Today's medicines by time of day",
    "GET /patients/{pid}/passport": "Medicine passport to show a doctor",
    "GET /patients/{pid}/report": "Weekly report: blood pressure, refills, doses",
    "GET /patients/{pid}/savings": "Lower-price brands the pharmacist approved for this family",
    "GET /patients/{pid}/missed-alerts": "Missed-dose alerts",
    "GET /patients/{pid}/fhir": "The household as a FHIR bundle",
    "GET /emergency/{token}": "Read-only emergency page behind the passport's QR",
    "POST /patients/{pid}/scan": "Read medicine strips from photos",
    "GET /patients/{pid}/items": "Medicine list",
    "POST /patients/{pid}/items": "Add a medicine by hand",
    "PATCH /items/{item_id}": "Correct a medicine",
    "POST /patients/{pid}/check": "Run the safety rules on the list",
    "GET /brands/suggest": "Suggest brand names while typing",
    "POST /patients/{pid}/bp/read": "Read a blood-pressure machine from a photo",
    "POST /auth/demo-reviewer": "Sign in as the demo pharmacist or doctor",
    "GET /flags": "Review queue, highest priority first",
    "GET /flags/{flag_id}/why": "Why a rule raised this finding",
    "POST /flags/{flag_id}/review": "Confirm or dismiss a finding",
    "POST /flags/{flag_id}/undo": "Undo a decision",
    "GET /patients/{pid}/case-summary": "Case summary for the reviewer",
    "POST /patients/{pid}/notify-family": "Send the family a note to call",
    "GET /patients/{pid}/savings/review": "Lower-price brands waiting for the pharmacist's tick",
    "PUT /patients/{pid}/savings/{item_id}": "Show a lower-price brand to the family, or hide it",
    "POST /assistant/ask": "Ask Sathi a question",
    "POST /sathi/transcribe": "Turn a spoken question into text",
    "POST /check/typed": "Check a pack from what is printed on it",
    "POST /check/photo": "Check a pack from a photo",
    "POST /check/qr": "Where does the pack's QR code lead?",
    "POST /check/report": "Report a pack",
    "GET /admin/reviewers": "Reviewer accounts",
    "GET /admin/audit": "Audit log",
    "GET /admin/recalls": "Recall notices",
    "GET /admin/domains": "Official sites a QR code may lead to",
    "POST /calls/run-due": "Place the check-in calls that are due",
    "POST /admin/notify/weekly": "Send the weekly emails",
    "GET /health": "Server status and switches",
    "GET /eval/results": "Evaluation results",
    "POST /demo/reset": "Reset the demo household",
}

_JOBS = {"/calls/run-due", "/admin/notify/weekly"}
_PREFIX = [("/admin", "admin"), ("/check", "check"), ("/assistant", "sathi"), ("/sathi", "sathi"), ("/library", "review"),
           ("/reviewer", "review"), ("/auth/demo-reviewer", "review"), ("/items/{item_id}/clinical", "review"),
           ("/items", "scan"), ("/brands", "scan"), ("/health", "service"), ("/models", "service"), ("/eval", "service"),
           ("/pilot", "service"), ("/demo", "service")]
_SCAN = ("/patients/{pid}/scan", "/patients/{pid}/items", "/patients/{pid}/check", "/patients/{pid}/bp/read")


def _tag(path: str, for_reviewer: bool) -> str:
    if path in _JOBS:
        return "jobs"
    if path in _SCAN:
        return "scan"
    return next((tag for prefix, tag in _PREFIX if path.startswith(prefix)), "review" if for_reviewer else "family")


def install(app: FastAPI, demo_mode: Callable[[], bool]) -> None:
    """Call it after the last route: the app itself is made with docs_url, redoc_url and openapi_url all None."""

    def openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        spec = get_openapi(title=app.title, version=app.version, description=DESCRIPTION, routes=app.routes,
                           tags=[{"name": n, "description": d} for n, d in TAGS.items()],
                           servers=[{"url": ".", "description": "This demo server"}])
        reviewer = {(r.path, m) for r in app.routes if isinstance(r, APIRoute) for m in r.methods
                    if {"current_reviewer", "require_reviewer"} & {d.call.__name__ for d in r.dependant.dependencies}}
        for path, methods in spec["paths"].items():
            for method, op in methods.items():
                op["tags"] = [_tag(path, (path, method.upper()) in reviewer)]
                op["summary"] = SUMMARIES.get(f"{method.upper()} {path}", op["summary"])
        app.openapi_schema = spec
        return spec

    app.openapi = openapi  # type: ignore[method-assign]

    def demo_only() -> None:
        if not demo_mode():
            raise HTTPException(404, "Not Found")

    @app.get("/docs", include_in_schema=False)
    def docs() -> HTMLResponse:
        """Swagger UI, on the demo API only."""
        demo_only()
        return get_swagger_ui_html(
            openapi_url="openapi.json", title=app.title, swagger_js_url="docs-assets/swagger-ui-bundle.js",
            swagger_css_url="docs-assets/swagger-ui.css", swagger_favicon_url="/icon-192.png",
            swagger_ui_parameters={"docExpansion": "none", "defaultModelsExpandDepth": -1, "tryItOutEnabled": True,
                                   "validatorUrl": None})

    @app.get("/openapi.json", include_in_schema=False)
    def openapi_json() -> dict:
        """The OpenAPI schema behind /docs, on the demo API only."""
        demo_only()
        return app.openapi()

    @app.get("/docs-assets/{name}", include_in_schema=False)
    def docs_asset(name: str) -> FileResponse:
        """The two Swagger UI files, on the demo API only."""
        demo_only()
        if name not in ASSETS:
            raise HTTPException(404, "Not Found")
        return FileResponse(Path(__file__).parent / "swagger_ui" / name, media_type=ASSETS[name])
