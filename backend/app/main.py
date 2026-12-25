"""OushodhSathi API. OpenAPI docs at /docs, on the demo API only (app/api_docs.py)."""
from __future__ import annotations

from contextlib import asynccontextmanager
import hmac
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, Literal

from fastapi.responses import JSONResponse, Response

import httpx
from dotenv import load_dotenv
from fastapi import Body, Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

from . import prompts  # noqa: E402
from .agent import read_shelf, resolve_brand  # noqa: E402
from .demo import DEMO_ITEMS, DEMO_LABEL  # noqa: E402
from .explain import explain_flag  # noqa: E402
from . import ratelimit  # noqa: E402
from .ratelimit import limit_auth, limit_new_patient, limit_sathi, limit_scan, limit_writes  # noqa: E402
from .voice_calls import phone as phones  # noqa: E402
from .voice_calls import provider as call_provider  # noqa: E402
from .voice_calls import service as calls  # noqa: E402
from .voice_calls import tts  # noqa: E402
from .voice_calls.twilio import twiml as twilio_twiml  # noqa: E402
from . import missed, push  # noqa: E402
from .whatsapp_checkin import cloud as wa_cloud  # noqa: E402
from .whatsapp_checkin import service as wa  # noqa: E402
from . import adherence_risk, asr, llm_router, notify  # noqa: E402
from .llm_router import (NoProviderAvailable, Router, _env, configured_providers, mode_line, ollama_headers,  # noqa: E402
                         provider_names, synthetic_only)
from .models import (  # noqa: E402
    ClinicalPatch, MedicineItem, MedicineItemIn, MedicineItemPatch, Patient, PatientCreate, PatientPatch,
    ReviewerAccount, ReviewIn, RuleItem, StoredFlag,
)
from .next_step import StepContext, next_step  # noqa: E402
from .refills import counts, refills_due  # noqa: E402
from .rules import run_rules, start_omissions  # noqa: E402
from . import kidney as kidney_fn  # noqa: E402
from . import clinical, research, sathi  # noqa: E402
from .demo_seed import demo_patient_id, seed_demo  # noqa: E402
from .savings import basis, find_savings  # noqa: E402
from .stats import bp_trend, pilot_stats, proportion  # noqa: E402
from .store import Store, StorageError, check_storage, now  # noqa: E402
from . import accounts, admin, api_docs, check, edge, family_notice, features, jobs, library, triage_ml  # noqa: E402
from .tables import load_rule_tables  # noqa: E402
from .triage import household_risk  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("oushodh.api")


class _RedactTokens(logging.Filter):
    """The emergency page token is a secret in the URL path: keep it out of access logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and len(record.args) >= 3:
            if str(record.args[2]).startswith("/ping") and not logging.getLogger("oushodh").isEnabledFor(logging.DEBUG):
                return False  # the keep-awake pings every few minutes would flood the log
            args = list(record.args)
            args[2] = re.sub(r"/emergency/[^/?\s]+", "/emergency/[redacted]", str(args[2]))
            record.args = tuple(args)
        return True


logging.getLogger("uvicorn.access").addFilter(_RedactTokens())

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """A pilot must never keep families in a file that vanishes: refuse to start (see store.check_storage)."""
    try:
        kind = check_storage(demo_mode())
        if synthetic_only() and (n := get_store().real_household_count()):
            raise StorageError(f"SYNTHETIC_DATA_ONLY=1 but the database holds {n} real household(s): patient "
                               "questions would reach providers that may keep them. Unset it (pilot) or use the demo database.")
    except StorageError as e:
        logging.getLogger("oushodh").critical("refusing to start: %s", e)
        raise
    if kind == "temporary":
        logging.getLogger("oushodh").warning("storage is temporary (SQLite file): demo data resets when the server sleeps")
    logging.getLogger("oushodh").warning(mode_line())  # which privacy rule is in force, in every start-up log
    yield


app = FastAPI(
    title="OushodhSathi API",
    version="0.1.0",
    docs_url=None, redoc_url=None, openapi_url=None,  # api_docs.py serves them, on the demo API only
    lifespan=_lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in (os.getenv("CORS_ORIGINS") or "http://localhost:3000,http://127.0.0.1:3000").split(",")],
    allow_origin_regex=os.getenv("CORS_ORIGIN_REGEX") or None,
    allow_methods=["*"],
    allow_headers=["*"],
)


edge.install(app)  # origin secret, no-store on every answer, no writes from other sites (app/edge.py)

MAX_PHOTOS = 12
MAX_PHOTO_BYTES = 12 * 1024 * 1024


@lru_cache(maxsize=1)
def get_store() -> Store:
    store = Store()
    ratelimit.use_store(store)  # rate limits count in the database: they survive restarts and sleeping
    _load_model_preferences(store)  # the user's chosen AI models survive restarts
    from . import help_vectors
    help_vectors.attach(store)  # Sathi's vector index (optional; keyword search works without it)
    try:
        from . import medgraph
        medgraph.persist(store)  # snapshot of the medicine knowledge graph (kg_nodes / kg_edges)
    except Exception:  # noqa: BLE001 - the graph explains; the app works without the snapshot
        logging.getLogger("oushodh").exception("knowledge graph snapshot failed")
    return store


def demo_mode() -> bool:
    return _env("DEMO_MODE").lower() in ("1", "true", "yes")


def reviewer_token() -> str | None:
    """The shared demo reviewer token (the demo pharmacist). It works ONLY in DEMO_MODE (the judge instance); a
    pilot instance accepts reviewer accounts only, so every decision belongs to a real, checked person."""
    if not demo_mode():
        return None
    return _env("REVIEWER_TOKEN") or "demo-reviewer"


def _same(given: str | None, expected: str | None) -> bool:
    return bool(given and expected) and hmac.compare_digest(given.encode(), expected.encode())  # type: ignore[union-attr]


DEMO_REVIEWER_NAME = "Demo reviewer"


def _reviewer_from(token: str | None, cookies, store: Store) -> ReviewerAccount | None:
    """The shared demo token (DEMO_MODE only: the demo pharmacist), or the session of an ACTIVE reviewer account
    (Prompt 22, Step 2). Personal tokens are gone; the demo pharmacist and doctor accounts work only in DEMO_MODE."""
    if token:
        if _same(token, reviewer_token()):
            return ReviewerAccount(id=0, name=DEMO_REVIEWER_NAME, role="pharmacist",
                                   created_at=datetime.now(timezone.utc), is_demo=True)
        return None
    user = accounts.session_user(store, cookies.get(accounts.COOKIE)) if cookies else None
    if user is None or user["role"] not in accounts.REVIEWER_ROLES:
        return None
    rev = store.reviewer_by_user(user["id"])
    if rev is None or rev.status != "active" or (rev.is_demo and not demo_mode()):
        return None
    return rev


def current_reviewer(request: Request, x_reviewer_token: str | None = Header(default=None),
                     store: Store = Depends(get_store)) -> ReviewerAccount:
    rev = _reviewer_from(x_reviewer_token, request.cookies, store)
    if rev is None:
        raise HTTPException(401, "Reviewer login required")
    if rev.is_demo and (p := _household(store, request.path_params)) is not None and not p.is_demo:
        raise HTTPException(404, "Patient not found")  # demo logins open demo households only
    return rev


def _household(store: Store, params: dict):
    """The household a reviewer route is about, from its path (None when the path names none)."""
    try:
        if "pid" in params:
            return store.get_patient(int(params["pid"]))
        if "flag_id" in params:
            ref = store.get_flag(int(params["flag_id"]))
        elif "item_id" in params:
            ref = store.get_item(int(params["item_id"]))
        elif "qid" in params:
            q = store.get_question(int(params["qid"]))
            return store.get_patient(q["patient_id"]) if q else None
        else:
            return None
    except ValueError:
        return None  # FastAPI answers 422 for the bad id
    return store.get_patient(ref.patient_id) if ref else None


def _visible(rev: ReviewerAccount, patients: list[Patient]) -> list[Patient]:
    """A demo login sees demo households only; a real reviewer account sees every household."""
    return [p for p in patients if p.is_demo or not rev.is_demo]


def require_reviewer(rev: ReviewerAccount = Depends(current_reviewer)) -> None:
    """For routes that only need to know a reviewer is signed in."""


def _own(rev: ReviewerAccount, role: str) -> None:
    """No cross-reviewing (Prompt 20, Stage C): a reviewer acts only on work routed to their own role. Findings
    carry routed_to; household work has a fixed owner (family questions, allergies, the schedule, an item's purpose,
    kidney tests: the pharmacist; a Ramadan timing plan: the doctor). The demo logins obey it too."""
    if rev.role != role:
        raise HTTPException(403, f"This case is for a {role}")


def who(rev: ReviewerAccount, typed: str | None = None) -> str:
    """The name recorded on a decision. A personal login is always its own stored name; only the
    shared demo token may carry a typed name (the judge demo)."""
    if rev.is_demo:
        return (typed or "").strip() or rev.name
    return rev.name


def _rid(rev: ReviewerAccount) -> int | None:
    return None if rev.is_demo else rev.id


def require_admin(request: Request, store: Store = Depends(get_store)) -> dict:
    """A signed-in user with role admin (Prompt 22, Step 2). ADMIN_SETUP_TOKEN opens nothing here: it only makes the
    first admin, once, through /admin/setup."""
    user = accounts.session_user(store, request.cookies.get(accounts.COOKIE))
    if user is None:
        raise HTTPException(401, "Please sign in as the admin")
    if user["role"] != "admin":
        raise HTTPException(403, "Only the admin can do this")
    return user


def family_access(
    pid: int,
    request: Request,
    x_family_key: str | None = Header(default=None),
    x_reviewer_token: str | None = Header(default=None),
    store: Store = Depends(get_store),
) -> None:
    """Who may open a household (Prompt 20, Stage B), checked here on the server, never only in the UI:
    - the invented demo household: everyone (judges never sign up);
    - a signed-in, active reviewer (or the demo token, DEMO_MODE only);
    - a signed-in member of the household's family: owners and caregivers write, viewers only read;
    - its private family link (X-Family-Key). Once the household is claimed into a family, the old link
      keeps writing for 30 days, then only reads.
    Anything else is 'not found', so ids cannot be probed."""
    _family_check(store, pid, request.cookies, x_family_key, x_reviewer_token,
                  writing=request.method not in ("GET", "HEAD", "OPTIONS"))


def _family_check(store: Store, pid: int, cookies, x_family_key: str | None, x_reviewer_token: str | None,
                  writing: bool) -> None:
    """family_access for routes whose method does not say whether they write (asking Sathi is a POST that reads)."""
    p = store.get_patient(pid)
    if p is None:
        raise HTTPException(404, "Patient not found")
    if p.is_demo:
        if writing and not demo_mode():
            raise HTTPException(403, "The demo household is read-only here")
        return
    rev = _reviewer_from(x_reviewer_token, cookies, store)
    if rev is not None and not rev.is_demo:  # a demo login opens demo households only
        return
    family_id, claimed_at = accounts.patient_family(store, pid)
    user = accounts.session_user(store, cookies.get(accounts.COOKIE))
    role = accounts.member_role(store, family_id, user["id"]) if user else None
    if role:
        if writing and role not in accounts.WRITERS:
            raise HTTPException(403, "Viewers can read this household but not change it")
        return
    if _same(x_family_key, store.family_key(pid)):
        if writing and accounts.key_read_only(claimed_at):
            raise HTTPException(403, "This old family link is now read-only. Sign in to make changes.")
        return
    raise HTTPException(404, "Patient not found")


def item_access(
    item_id: int,
    request: Request,
    x_family_key: str | None = Header(default=None),
    x_reviewer_token: str | None = Header(default=None),
    store: Store = Depends(get_store),
) -> None:
    item = store.get_item(item_id)
    if item is None:
        raise HTTPException(404, "Item not found")
    try:
        family_access(item.patient_id, request, x_family_key, x_reviewer_token, store)
    except HTTPException as e:
        if e.status_code == 403:
            raise
        raise HTTPException(404, "Item not found") from None


def _patient_or_404(store: Store, pid: int) -> Patient:
    p = store.get_patient(pid)
    if p is None:
        raise HTTPException(404, "Patient not found")
    return p


def _item_or_404(store: Store, item_id: int) -> MedicineItem:
    it = store.get_item(item_id)
    if it is None:
        raise HTTPException(404, "Item not found")
    return it


def _with_items(store: Store, flags: list[StoredFlag]) -> list[dict]:
    cache: dict[int, MedicineItem | None] = {}
    out = []
    for f in flags:
        items = []
        for i in f.item_ids:
            if i not in cache:
                cache[i] = store.get_item(i)
            if cache[i] is not None:
                items.append(cache[i].model_dump())
        out.append({**f.model_dump(), "items": items})
    return out


# ---- health ---------------------------------------------------------------------------

@app.get("/health")
def health(store: Store = Depends(get_store)) -> dict:
    """Configured providers are reported by NAME only, never keys."""
    ollama_up = False
    if base := _env("OLLAMA_BASE_URL"):
        try:
            ollama_up = httpx.get(base.rstrip("/").removesuffix("/v1") + "/api/tags", headers=ollama_headers(),
                                  timeout=1.5).status_code == 200
        except httpx.HTTPError:
            ollama_up = False
    tests_dir = Path(__file__).resolve().parent.parent / "tests"
    test_count = sum(
        line.lstrip().startswith("def test_")
        for f in tests_dir.glob("test_*.py") for line in f.read_text(encoding="utf-8").splitlines()
    )
    return {
        "status": "ok",
        "demo_mode": demo_mode(),
        "features": features.all_states(),
        "providers": {t: provider_names(t) for t in ("vision", "text", "explain_bn")},
        "models": {
            "vision": _env("NVIDIA_VISION_MODEL") or None,  # photos never go to a may_log provider
            "text": _env("OPENROUTER_TEXT_MODEL") or "auto (free OpenRouter text model)",
            "explain_bn_local": _env("OLLAMA_MODEL") or None,
        },
        "ollama_reachable": ollama_up,
        "web_lookup": {p: p in research.lookup_providers() for p in ("tavily", "perplexity")},
        "prompts": {name: prompts.version(name) for name in prompts.ACTIVE},
        "reviewer_login": "demo token" if demo_mode() else "personal accounts",
        "email": notify.configured(),
        "voice": asr.configured(),  # server speech to text (Whisper large-v3 via NVIDIA); else the browser's
        "test_count": test_count,
        "patients": len(store.list_patients()),
        # where families' data lives; "temporary" = a file a free host wipes on sleep (never the URL itself)
        "storage": store.storage,
    }


# ---- patients and items ---------------------------------------------------------------

@app.get("/patients")
def list_patients(rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> list[dict]:
    """Reviewer only. Never includes family keys: a lost link is re-issued by an admin."""
    return [p.model_dump(mode="json", exclude={"family_email"}) for p in _visible(rev, store.list_patients())]


@app.post("/patients", status_code=201, dependencies=[Depends(limit_new_patient)])
def create_patient(body: PatientCreate, store: Store = Depends(get_store)) -> dict:
    """Creates a household after the family accepts the privacy notice. The response carries
    its private family key: keep it, it opens the household."""
    if body.is_demo:
        raise HTTPException(422, "Demo households are created by the seed script only")
    p = store.create_patient(body, family_email=body.family_email, email_opt_in=body.email_opt_in, consent=True)
    return {**p.model_dump(mode="json"), "family_key": store.family_key(p.id)}


class DeleteIn(BaseModel):
    confirm: Literal["DELETE"]


@app.post("/patients/{pid}/family-key/rotate", dependencies=[Depends(family_access), Depends(limit_writes)])
def rotate_family_key(pid: int, store: Store = Depends(get_store)) -> dict:
    """A new private link for the household. The old link stops working immediately."""
    p = _patient_or_404(store, pid)
    if p.is_demo:
        raise HTTPException(403, "The demo household's link cannot be changed")
    return {"family_key": store.rotate_family_key(pid)}


@app.get("/patients/{pid}/export", dependencies=[Depends(family_access)])
def export_household(pid: int, store: Store = Depends(get_store)) -> dict:
    """Everything the family can see, as one JSON file. Findings: confirmed only (AGENTS.md rule 2)."""
    p = _patient_or_404(store, pid)
    return {
        "exported_at": now(),
        "household": p.model_dump(mode="json"),
        "medicines": [it.model_dump(mode="json") for it in store.list_items(pid)],
        "confirmed_findings": [
            {k: f[k] for k in ("code", "severity", "note", "explanation_bn", "reviewer", "reviewed_at")}
            | {"medicines": [i["brand"] for i in f["items"]]}
            for f in _with_items(store, store.list_flags(pid, statuses=("confirmed",), active_only=False))
        ],
        "blood_pressure": store.list_bp(pid, limit=10_000),
        "questions": [{k: q[k] for k in ("text", "created_at", "reply", "replied_by", "replied_at")}
                      for q in store.list_questions(pid)],
        "activity": store.list_activity(pid, limit=10_000),
        "kidney_tests": [{k: t[k] for k in ("taken_on", "creatinine_mg_dl", "source", "entered_by")}
                         for t in store.list_kidney_tests(pid)],
        "dose_ticks": store.list_doses(pid, since="0000-00-00"),
        "check_in_calls": _calls_export(store, pid),
    }


def _calls_export(store: Store, pid: int) -> dict:
    sch = store.get_call_schedule(pid)
    return {
        "schedule": None if sch is None else {
            "active": bool(sch["active"]), "local_time": sch["local_time"], "consent_at": sch["consent_at"],
            "consent_by": sch["consent_by"], "phone": phones.masked(phones.decrypt(sch["phone_enc"])),
            "channel": sch.get("channel", "call")},
        "calls": [{k: a[k] for k in ("day", "attempt_no", "status", "provider", "answers", "created_at")}
                  for a in store.list_call_attempts(pid)],
        "whatsapp_checkins": [{k: c[k] for k in ("day", "status", "provider", "answers", "created_at")}
                              for c in store.list_checkins(pid)],
    }


@app.delete("/patients/{pid}", status_code=204, dependencies=[Depends(family_access), Depends(limit_writes)])
def delete_household(pid: int, body: DeleteIn, store: Store = Depends(get_store)) -> None:
    """The family deletes the household and everything about it. Cannot be undone."""
    p = _patient_or_404(store, pid)
    if p.is_demo:
        raise HTTPException(403, "The demo household cannot be deleted")
    store.delete_household(pid)


@app.get("/patients/{pid}", dependencies=[Depends(family_access)])
def get_patient(pid: int, store: Store = Depends(get_store)) -> dict:
    p = _patient_or_404(store, pid)
    return {**p.model_dump(), "demo_label": DEMO_LABEL if p.is_demo else None}


@app.get("/patients/{pid}/items", response_model=list[MedicineItem], dependencies=[Depends(family_access)])
def list_items(pid: int, store: Store = Depends(get_store)):
    _patient_or_404(store, pid)
    demo = demo_mode()
    items = store.list_items(pid)
    for it in items:  # Stage D: only approved library text and photos ever reach a family
        info = store.generic_info_shown(it.generic.strip().lower(), demo) if it.generic else None
        if info:
            it.used_for_bn, it.used_for_en, it.used_for_source = info["used_for_bn"], info["used_for_en"], info["source_url"]
        it.image_id = library.match_image(store, it.brand, it.strength)
    return items


@app.post("/patients/{pid}/items", response_model=MedicineItem, status_code=201,
          dependencies=[Depends(family_access), Depends(limit_writes)])
def add_item(pid: int, body: MedicineItemIn, confirmed: bool = False, store: Store = Depends(get_store)):
    _patient_or_404(store, pid)
    match = resolve_brand(body.brand, body.strength, store)
    item = store.add_item(pid, body, **match, confirmed=False)
    if confirmed:
        item = _confirm_allowed(store, item)
    return item


def _confirm_allowed(store: Store, item: MedicineItem) -> MedicineItem:
    """A human confirms an item. Unknown brands can be confirmed (they are then simply
    not checked by the rules) but stay marked needs_review in every view."""
    return store.update_item(item.id, confirmed=True)  # type: ignore[return-value]


@app.patch("/items/{item_id}", response_model=MedicineItem,
           dependencies=[Depends(item_access), Depends(limit_writes)])
def patch_item(item_id: int, body: MedicineItemPatch, store: Store = Depends(get_store)):
    item = _item_or_404(store, item_id)
    fields = body.model_dump(exclude_unset=True)
    if fields.get("set_aside") and not (item.stopped or is_expired(item)):
        # the family puts away only expired strips or what the reviewer stopped; nothing else
        raise HTTPException(422, "Only expired medicines or ones the pharmacist stopped can be set aside")
    if any(k in fields and fields[k] != getattr(item, k) for k in ("schedule", "per_dose")):
        fields.update(schedule_approved_by=None, schedule_approved_at=None)
        if item.confirmed:
            store.log_activity(item.patient_id, "schedule_updated", 1)
    if fields.get("set_aside") and not item.set_aside:
        store.log_activity(item.patient_id, "set_aside", 1)
    if "brand" in fields or "strength" in fields:
        brand = fields.get("brand", item.brand)
        strength = fields.get("strength", item.strength)
        fields.update(resolve_brand(brand, strength, store))
        # a human typed or corrected it: it is no longer a low-confidence machine reading
        fields["confidence"] = 1.0
        fields["source"] = item.source if "brand" not in fields else "manual"
    if any(k in fields for k in ("brand", "strength", "expiry")):
        fields["second_read"] = None  # the OCR check was about the old reading, not this one
    updated = store.update_item(item_id, **fields)
    if updated is None:
        # removed while the brand lookup above was running (e.g. the family tapped "remove")
        raise HTTPException(404, "This medicine was removed from the list")
    return updated


@app.get("/brands/suggest", dependencies=[Depends(limit_writes)])
def brands_suggest(q: str = Query(min_length=1, max_length=80)) -> list[dict]:
    """"Did you mean?" for a brand the app did not recognise: up to three table brands, for the family
    to tap if one is what is printed. Public brand-table data only; nothing about a household."""
    from . import brand_suggest
    return brand_suggest.suggest(q)


@app.delete("/items/{item_id}", status_code=204, dependencies=[Depends(item_access), Depends(limit_writes)])
def delete_item(item_id: int, store: Store = Depends(get_store)) -> None:
    _item_or_404(store, item_id)
    store.delete_item(item_id)


# ---- rules check ----------------------------------------------------------------------

def _notify_red_flags(pid: int, new_red: list[StoredFlag]) -> None:
    """n8n doctor_alert webhook: ids and codes only, no patient names or medicine details."""
    url = _env("N8N_ALERT_WEBHOOK")
    if not url or not new_red:
        return

    def send() -> None:
        try:
            httpx.post(url, timeout=5, json={
                "patient_id": pid,
                "flags": [{"id": f.id, "code": f.code, "severity": f.severity, "routed_to": f.routed_to}
                          for f in new_red],
            })
        except httpx.HTTPError as e:
            log.warning("n8n alert failed: %s", type(e).__name__)

    threading.Thread(target=send, daemon=True).start()


@app.post("/patients/{pid}/check", dependencies=[Depends(family_access), Depends(limit_writes)])
def run_check(pid: int, store: Store = Depends(get_store)) -> dict:
    """Runs the deterministic rules on CONFIRMED items. New flags start as pending_review."""
    patient = _patient_or_404(store, pid)
    before = {f.key for f in store.list_flags(pid, active_only=False)}
    confirmed = store.list_items(pid, confirmed_only=True)
    stored = _sync_rules(store, patient, confirmed)
    store.mark_checked(pid)
    store.log_activity(pid, "sent_for_review", len(confirmed))
    new = [f for f in stored if f.key not in before]
    _notify_red_flags(pid, [f for f in new if f.severity == "red"])
    return {
        "checked_items": len(confirmed),
        "unchecked_items": sum(1 for it in confirmed if not it.generic),
        "flags_total": len(stored),
        "flags_new": len(new),
        "review_state": _review_state(store, pid),
    }


def kidney_context(store: Store, patient: Patient) -> kidney_fn.KidneyContext:
    return kidney_fn.context_from(store.latest_kidney_test(patient.id), patient.age, patient.sex)


def _sync_rules(store: Store, patient: Patient, confirmed: list[MedicineItem] | None = None) -> list[StoredFlag]:
    """Runs the rules on the confirmed items with the household's kidney context and stores the result."""
    if confirmed is None:
        confirmed = store.list_items(patient.id, confirmed_only=True)
    rule_items = [RuleItem(**it.model_dump(include=set(RuleItem.model_fields))) for it in confirmed]
    flags = run_rules(rule_items, patient.age, load_rule_tables(), date.today(), kidney_context(store, patient),
                      conditions=patient.conditions)
    return store.sync_flags(patient.id, flags)


def _review_state(store: Store, pid: int) -> str:
    patient = store.get_patient(pid)
    if patient is None or patient.last_checked_at is None:
        return "not_checked"
    return "in_review" if store.list_flags(pid, statuses=("pending_review",)) else "reviewed"


@app.get("/patients/{pid}/status", dependencies=[Depends(family_access)])
def family_status(pid: int, store: Store = Depends(get_store)) -> dict:
    """Family-safe status: says whether a review is in progress, never what is pending."""
    p = _patient_or_404(store, pid)
    return {
        "review_state": _review_state(store, pid),
        "last_checked_at": p.last_checked_at,
        "confirmed_flags": len(store.list_flags(pid, statuses=("confirmed",))),
        "items_confirmed": len(store.list_items(pid, confirmed_only=True)),
    }


# ---- flags and review -----------------------------------------------------------------

@app.get("/patients/{pid}/flags", dependencies=[Depends(family_access)])
def list_flags(
    pid: int,
    request: Request,
    view: Literal["family", "reviewer"] = Query("family"),
    x_reviewer_token: str | None = Header(default=None),
    store: Store = Depends(get_store),
) -> list[dict]:
    """view=family returns ONLY confirmed flags (AGENTS.md rule 2). view=reviewer needs the token."""
    _patient_or_404(store, pid)
    if view == "reviewer":
        if _reviewer_from(x_reviewer_token, request.cookies, store) is None:
            raise HTTPException(401, "Reviewer login required")
        return _with_items(store, store.list_flags(pid))
    flags = store.list_flags(pid, statuses=("confirmed",))
    assert all(f.status == "confirmed" for f in flags)
    # the pharmacist's pack checklist is for the record, never shown to the family
    return [{k: v for k, v in f.items() if k != "checklist"} for f in _with_items(store, flags)]


@app.get("/flags")
def review_queue(
    status: Literal["pending_review", "confirmed", "dismissed", "all"] = "pending_review",
    rev: ReviewerAccount = Depends(current_reviewer),
    store: Store = Depends(get_store),
) -> dict:
    """Reviewer queue across patients: red first, then the higher-risk household, then
    longest waiting. The risk score only orders the queue (app/triage.py); it never
    changes a flag."""
    patients = {p.id: p for p in _visible(rev, store.list_patients())}
    everyone = [f for f in store.list_flags(statuses=None if status == "all" else (status,)) if f.patient_id in patients]
    flags = [f for f in everyone if f.routed_to == rev.role]  # my team's queue; the other's is a count only
    pending = [f for f in store.list_flags(statuses=("pending_review",)) if f.patient_id in patients]
    acb = load_rule_tables().acb
    risk: dict[int, dict] = {}
    for pid in {f.patient_id for f in flags}:
        if (p := patients.get(pid)) is not None:
            totals = adherence_summary(store, pid)["household"]
            risk[pid] = household_risk(p, store.list_items(pid, confirmed_only=True),
                                       [f for f in pending if f.patient_id == pid], acb,
                                       adherence=(totals["taken"], totals["missed"]),
                                       followup=adherence_risk.followup_suggested(store, p),
                                       calls_missed=calls.calls_missed(store, pid))
    # the synthetic "who to call first" prototype (ML_TRIAGE): orders this queue, nothing else
    ml = {pid: triage_ml.features(store, patients[pid]) for pid in risk} if features.on("ML_TRIAGE") else {}
    order = {pid: triage_ml.probability(x) for pid, x in ml.items()}
    rows = []
    for f in _with_items(store, flags):
        p = patients.get(f["patient_id"])
        rows.append({**f, "patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn, "age": p.age,
                                      "is_demo": p.is_demo} if p else None,
                     "priority": risk.get(f["patient_id"], {"score": 0, "reasons": []}),
                     **({"triage": triage_ml.assess(ml[f["patient_id"]])} if f["patient_id"] in ml else {})})
    rows.sort(key=lambda r: (0 if r["severity"] == "red" else 1, -order.get(r["patient_id"], 0),
                             -r["priority"]["score"], r["created_at"]))
    return {
        "flags": rows,
        "counts": {
            "pending": len(pending),
            "red": sum(f.severity == "red" for f in pending),
            "amber": sum(f.severity == "amber" for f in pending),
            "doctor": sum(f.routed_to == "doctor" for f in pending),
            "pharmacist": sum(f.routed_to == "pharmacist" for f in pending),
        },
        "role": rev.role,
        "other_waiting": sum(f.routed_to != rev.role for f in everyone),
    }


def _notifiable(store: Store, rev: ReviewerAccount, pid: int) -> Patient:
    if not features.on("ML_TRIAGE"):
        raise HTTPException(404, "Not available on this server")
    _own(rev, "pharmacist")  # the note says "your pharmacist would like to talk"
    found = _visible(rev, [_patient_or_404(store, pid)])
    if not found:
        raise HTTPException(404, "Patient not found")
    return found[0]


class NotifyFamilyIn(BaseModel):
    recipients: list[str] = Field(max_length=20)
    urgent: bool = False


@app.get("/patients/{pid}/notify-family")
def notify_family_preview(pid: int, rev: ReviewerAccount = Depends(current_reviewer),
                          store: Store = Depends(get_store)) -> dict:
    """Who would get the note, by first name and channel (never an address or number), and the fixed text."""
    return family_notice.preview(store, _notifiable(store, rev, pid))


@app.post("/patients/{pid}/notify-family", dependencies=[Depends(limit_writes)])
def notify_family(pid: int, body: NotifyFamilyIn, rev: ReviewerAccount = Depends(current_reviewer),
                  store: Store = Depends(get_store)) -> dict:
    """The pharmacist asks the family to talk: the fixed note to the ticked people, once per household in 24 hours."""
    p = _notifiable(store, rev, pid)
    try:
        out = family_notice.send(store, p, body.recipients, body.urgent, who(rev))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    if out is None:
        raise HTTPException(409, "This family was already told in the last 24 hours")
    return out


@app.post("/flags/{flag_id}/review")
def review_flag(flag_id: int, body: ReviewIn, rev: ReviewerAccount = Depends(current_reviewer),
                store: Store = Depends(get_store)) -> dict:
    flag = store.get_flag(flag_id)
    if flag is None:
        raise HTTPException(404, "Flag not found")
    _own(rev, flag.routed_to)
    note = (body.note or "").strip() or None
    if body.status == "dismissed" and not note:
        raise HTTPException(422, "A short note is required to dismiss a flag")
    body = body.model_copy(update={"note": note, "reviewer": who(rev, body.reviewer)})
    explanation = None
    if body.status == "confirmed":
        items = [it for i in flag.item_ids if (it := store.get_item(i))]
        patient = store.get_patient(flag.patient_id)
        confirmed_flag = flag.model_copy(update={"status": "confirmed"})
        explanation, how = explain_flag(
            confirmed_flag, items, note, Router(store=store),
            redact=[patient.name, patient.name_bn or ""] if patient else [],
        )
        log.info("flag %s explanation via %s", flag_id, how)
    opened = _parse_ts(flag.opened_at) if flag.opened_at else None
    seconds = (datetime.now(timezone.utc) - opened).total_seconds() if opened else None
    updated = store.review_flag(flag_id, body, explanation, seconds=seconds, reviewer_id=_rid(rev))
    if body.status == "confirmed":
        store.log_activity(flag.patient_id, "finding_confirmed", 1)
    _maybe_results_email(store, flag.patient_id)
    return _with_items(store, [updated])[0]


def _maybe_results_email(store: Store, pid: int) -> None:
    """Once a person has decided the last pending finding: one email per batch of decisions,
    only with the family's opt-in. Counts and brand names only; never notes or explanations."""
    if not notify.configured():
        return
    p = store.get_patient(pid)
    if p is None or p.is_demo or not (p.family_email and p.email_opt_in) or _review_state(store, pid) != "reviewed":
        return
    decided = [f.reviewed_at for f in store.list_flags(pid, statuses=("confirmed", "dismissed")) if f.reviewed_at]
    if not decided or not store.notification_once(pid, "results_ready", str(max(decided))):
        return
    findings = [{"code": f["code"], "brands": [i["brand"] for i in f["items"]]}
                for f in _with_items(store, store.list_flags(pid, statuses=("confirmed",)))]
    subject, text = notify.results_ready(pid, findings)
    notify.deliver(store, notify.Email(p.family_email, subject, text))


@app.post("/flags/{flag_id}/undo")
def undo_review(flag_id: int, reviewer: str | None = Query(None), rev: ReviewerAccount = Depends(current_reviewer),
                store: Store = Depends(get_store)) -> dict:
    flag = store.get_flag(flag_id)
    if flag is None:
        raise HTTPException(404, "Flag not found")
    _own(rev, flag.routed_to)
    return _with_items(store, [store.undo_review(flag_id, who(rev, reviewer), reviewer_id=_rid(rev))])[0]


@app.get("/patients/{pid}/reviews", dependencies=[Depends(require_reviewer)])
def audit_trail(pid: int, store: Store = Depends(get_store)) -> list[dict]:
    _patient_or_404(store, pid)
    return store.list_reviews(pid)


# ---- passport and report --------------------------------------------------------------

SLOTS = ("morning", "noon", "night")


@app.get("/patients/{pid}/passport", dependencies=[Depends(family_access)])
def passport(pid: int, store: Store = Depends(get_store)) -> dict:
    p = _patient_or_404(store, pid)
    items = [it for it in store.list_items(pid, confirmed_only=True) if counts(it)]

    def entry(it: MedicineItem) -> dict:
        return {"id": it.id, "generic": it.generic, "brand": it.brand, "strength": it.strength,
                "prescriber": it.prescriber, "needs_review": it.needs_review, "per_dose": it.per_dose,
                "purpose": it.purpose, "purpose_bn": it.purpose_bn, "schedule": it.schedule,
                "schedule_approved": it.schedule_approved_at is not None}

    groups = {slot: [entry(it) for it in items if slot in it.schedule] for slot in SLOTS}
    groups["as_needed"] = [entry(it) for it in items if not it.schedule]
    notes = [
        {"code": f.code, "severity": f.severity, "brands": [it["brand"] for it in f_items],
         "note": f.note, "explanation_bn": f.explanation_bn, "reviewer": f.reviewer,
         "reviewed_at": f.reviewed_at}
        for f, f_items in ((f, _with_items(store, [f])[0]["items"]) for f in store.list_flags(pid, statuses=("confirmed",)))
    ]
    prescribers: dict[str, list[str]] = {}
    for it in items:
        prescribers.setdefault(it.prescriber or "", []).append(it.brand)
    decided = [f for f in store.list_flags(pid, statuses=("confirmed", "dismissed"), active_only=False) if f.reviewed_at]
    last = max(decided, key=lambda f: _parse_ts(f.reviewed_at)) if decided else None
    return {
        "patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn, "age": p.age,
                    "conditions": p.conditions, "district": p.district},
        "groups": groups,
        "confirmed_notes": notes,
        "medicine_count": len(items),
        "allergies": p.allergies,
        "allergies_confirmed_by": p.allergies_confirmed_by,
        "allergies_confirmed_at": p.allergies_confirmed_at,
        "prescribers": [{"name": k or None, "medicines": v} for k, v in prescribers.items()],
        "last_reviewed": {"by": last.reviewer, "role": last.routed_to, "at": last.reviewed_at} if last else None,
        "emergency_enabled": store.emergency_token(pid) is not None,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "demo_label": DEMO_LABEL if p.is_demo else None,
    }


class BPIn(BaseModel):
    systolic: int = Field(ge=60, le=260)
    diastolic: int = Field(ge=30, le=160)
    pulse: int | None = Field(default=None, ge=30, le=220)
    taken_on: date | None = None
    source: Literal["manual", "photo"] = "manual"  # photo = read from the monitor, then checked by the family

    @model_validator(mode="after")
    def _plausible(self) -> "BPIn":
        if self.systolic <= self.diastolic:
            raise ValueError("The top number (systolic) must be higher than the bottom number (diastolic)")
        # one day of slack: the server runs on UTC, families are up to 14 hours ahead of it
        if self.taken_on and self.taken_on > date.today() + timedelta(days=1):
            raise ValueError("The date cannot be in the future")
        return self


@app.post("/patients/{pid}/bp", status_code=201, dependencies=[Depends(family_access), Depends(limit_writes)])
def add_bp(pid: int, body: BPIn | None = Body(default=None), systolic: int | None = None,
           diastolic: int | None = None, taken_on: str | None = None,
           store: Store = Depends(get_store)) -> dict:
    """JSON body {systolic, diastolic, taken_on?}; query parameters still work for automations."""
    _patient_or_404(store, pid)
    if body is None:
        try:
            body = BPIn(systolic=systolic, diastolic=diastolic, taken_on=taken_on)  # type: ignore[arg-type]
        except ValidationError as e:
            raise HTTPException(422, e.errors(include_url=False, include_context=False)) from None
    store.add_bp(pid, (body.taken_on or date.today()).isoformat(), body.systolic, body.diastolic,
                 pulse=body.pulse, source=body.source)
    store.log_activity(pid, "bp_logged", 1)
    return {"ok": True, "readings": store.list_bp(pid)}


@app.get("/patients/{pid}/report", dependencies=[Depends(family_access)])
def weekly_report(pid: int, store: Store = Depends(get_store)) -> dict:
    return build_weekly_report(store, pid)


def build_weekly_report(store: Store, pid: int) -> dict:
    p = _patient_or_404(store, pid)
    items = store.list_items(pid, confirmed_only=True)
    all_flags = store.list_flags(pid, active_only=False)
    refills = [{"brand": it.brand, "generic": it.generic, "pills_left": it.pills_left, "days_left": days}
               for it, days in refills_due(items, within=7)]
    doses = None
    if p.is_demo:
        scheduled = sum(len(it.schedule) for it in items) * 7
        doses = {"scheduled": scheduled, "taken": max(scheduled - 4, 0), "is_demo": True,
                 "label": "Demo numbers — dose tracking is not built yet"}
    return {
        "patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn, "age": p.age},
        "bp": {"readings": store.list_bp(pid), "target": {"systolic": 140, "diastolic": 90}},
        "doses": doses,
        "flags": {
            "confirmed_open": sum(f.status == "confirmed" and f.active for f in all_flags),
            "resolved": sum(f.status == "confirmed" and not f.active for f in all_flags),
            "reviewed": sum(f.status in ("confirmed", "dismissed") for f in all_flags),
        },
        "refills_due": refills,
        "demo_label": DEMO_LABEL if p.is_demo else None,
    }


# ---- scan -----------------------------------------------------------------------------

@app.post("/patients/{pid}/scan", dependencies=[Depends(family_access), Depends(limit_scan)])
async def scan(pid: int, photos: list[UploadFile] = File(...), store: Store = Depends(get_store)) -> dict:
    """Photos -> shelf agent -> unconfirmed items. Photos stay in memory and are discarded
    after this request; thumbnails come back once as base64 and are never stored."""
    patient = _patient_or_404(store, pid)
    if not photos:
        raise HTTPException(422, "Add at least one photo")
    if len(photos) > MAX_PHOTOS:
        raise HTTPException(422, f"At most {MAX_PHOTOS} photos per scan")
    data = []
    for ph in photos:
        b = await ph.read()
        if len(b) > MAX_PHOTO_BYTES:
            raise HTTPException(413, "A photo is too large (12 MB max)")
        data.append(b)

    if not configured_providers("vision"):
        if not (demo_mode() and patient.is_demo):
            # a real household never gets the invented demo medicines, even on the demo server
            raise HTTPException(503, "No vision model is configured")
        # DEMO_MODE without keys: the demo household's list is replaced so the UI always works.
        store.clear_items(pid)
        saved = [store.add_item(pid, it, **resolve_brand(it.brand, it.strength, store),
                                prompt_version="demo", model_id="demo (no model called)")
                 for it in DEMO_ITEMS]
        del data
        return {"items": [{**s.model_dump(), "thumbnail": None} for s in saved], "mode": "demo",
                "model_id": None, "warnings": ["Demo mode: no vision model configured, showing the demo household."]}

    try:
        outcome = await read_shelf(data, store=store, age=patient.age)
    except NoProviderAvailable as e:
        raise HTTPException(503, f"Could not read the photos right now ({e})") from e
    finally:
        del data  # AGENTS.md rule 6: never keep photos
    saved = []
    for s in outcome.items:
        item = store.add_item(pid, s.item, **s.match)
        saved.append({**item.model_dump(), "thumbnail": s.thumbnail})
    store.log_activity(pid, "scanned", len(saved))
    return {"items": saved, "mode": "live", "model_id": outcome.model_id,
            "needs_review": outcome.needs_review, "warnings": outcome.warnings, "unread": outcome.unread}


# ---- evaluation results (read by the /docs page) -------------------------------------

EVAL_DIR = Path(__file__).resolve().parent.parent.parent / "eval"


@app.get("/eval/results")
def eval_results() -> list[dict]:
    """Summaries of eval/results_*.json. Empty list means evaluation is in progress."""
    import json

    out = []
    for f in sorted(EVAL_DIR.glob("results_*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.get("kind") == "synthetic":
            continue  # never shown as real-photo accuracy (Prompt 14, rule 1)
        row = {k: data.get(k) for k in ("prompt_version", "model_id", "run_at", "images", "labelled_items",
                                         "brand_accuracy", "strength_accuracy", "avg_confidence")}
        # eval/run_eval.py sets brand/strength to None below its photo minimum; the status says why
        row["status"] = data.get("status", "measured")
        chain = (data.get("runs") or {}).get("chain")
        # where the photos came from (own photos, or a credited dataset such as mendeley:tg2hm7n2bs)
        row["sources"] = sorted(((chain or {}).get("by_source") or {}).keys())
        if chain:  # Wilson intervals computed by run_eval.py, shown only once there are enough photos
            measured = row["status"] == "measured"
            for key, name in (("brand", "brand_accuracy"), ("strength", "strength_accuracy"),
                              ("expiry", "expiry_accuracy"), ("needs_check", "needs_check_rate")):
                p = chain.get(key)
                row[name] = p["p"] if (p and measured) else None
                if p and measured:
                    row[f"{name}_ci"] = [p["ci_low"], p["ci_high"]]
        else:  # results written before the per-run format
            n = data.get("labelled_items") or 0
            for key in ("brand_accuracy", "strength_accuracy"):
                if n and data.get(key) is not None:
                    ci = proportion(key, round(data[key] * n), n)
                    row[f"{key}_ci"] = [ci["ci_low"], ci["ci_high"]]
        out.append(row)
    return out


SYNTHETIC_LABEL = {"en": "Synthetic benchmark (computer-drawn images) — not real-photo accuracy",
                   "bn": "কৃত্রিম বেঞ্চমার্ক (কম্পিউটারে আঁকা ছবি) — আসল ছবিতে নির্ভুলতা নয়"}


def _latest(paths: list[Path]) -> dict | None:
    """The newest synthetic results file among `paths` (by run_at), or None."""
    import json

    best = None
    for f in paths:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if data.get("kind") != "synthetic":
            continue  # a real file never appears in the synthetic card either
        if best is None or (data.get("run_at") or "") > (best.get("run_at") or ""):
            best = data
    return best


@app.get("/eval/synthetic")
def eval_synthetic() -> dict:
    """The synthetic benchmark (eval/synthetic/), kept apart from real-photo accuracy and always labelled.
    Empty ({"strip": null, "bp": null}) when it has not been run: the card then shows nothing."""
    folder = EVAL_DIR / "synthetic"
    strip = _latest(sorted(folder.glob("results_*.json")))
    bp = _latest(sorted(folder.glob("bp_results_*.json")))
    out: dict = {"label": SYNTHETIC_LABEL, "readme": "eval/synthetic/README.md", "strip": None, "bp": None}
    if strip:
        chain = (strip.get("runs") or {}).get("chain") or {}
        sr = chain.get("second_read") or {}
        out["strip"] = {
            "run_at": strip.get("run_at"), "prompt_version": strip.get("prompt_version"),
            "model_id": strip.get("model_id"), "n_photos": strip.get("n_photos"),
            "labelled_items": strip.get("labelled_items"),
            **{k: chain.get(k) for k in ("brand", "strength", "expiry", "needs_check")},
            "by_condition": chain.get("by_condition") or {},
            "second_read": {"strength_catch": (sr.get("strength") or {}).get("catch"),
                            "expiry_catch": (sr.get("expiry") or {}).get("catch"),
                            "ran_on_items": sr.get("ran_on_items", 0)},
            "providers": [k for k in (strip.get("runs") or {}) if k != "chain"],
        }
    if bp:
        out["bp"] = {k: bp.get(k) for k in ("run_at", "prompt_version", "n_photos", "systolic_accuracy",
                                             "diastolic_accuracy", "pulse_accuracy", "asked_to_check",
                                             "wrong_and_not_flagged")}
    return out


@app.get("/pilot/stats")
def pilot() -> dict:
    """Pilot proportions with 95% Wilson intervals, from eval/pilot.csv (real households only)."""
    return pilot_stats(EVAL_DIR / "pilot.csv")


# ---- AI models: visible, and the user may choose one ----------------------------------

MODEL_KINDS = ("vision", "text")


def _load_model_preferences(store: Store) -> None:
    import json

    for kind in MODEL_KINDS:
        raw = store.cache_get(f"pref:model:{kind}")
        pref = json.loads(raw) if raw else {}
        llm_router.set_preferred(kind, pref.get("provider"), pref.get("model"))


class ModelPreference(BaseModel):
    kind: Literal["vision", "text"]
    provider: str | None = None  # None/None = back to automatic
    model: str | None = None


@app.get("/models")
def models() -> dict:
    """The model chain per task (first answers, the rest are fallbacks), the user's choice,
    and what actually answered last. Names only; never keys."""
    out = {}
    for task in ("vision", "text", "explain_bn", "sathi"):
        kind = "vision" if task == "vision" else "text"
        pref = llm_router.preferred(kind)
        local_first = task in llm_router.LOCAL_FIRST
        out[task] = {
            "chain": [{"provider": p.name, "model": p.model} for p in configured_providers(task)],
            "preferred": {"provider": pref[0], "model": pref[1]} if pref and not local_first else None,
            "last_used": llm_router.last_used.get(task),
            "choosable": not local_first,
        }
    return {"tasks": out, "demo_mode": demo_mode()}


@app.put("/models/preference", dependencies=[Depends(require_reviewer)])
def set_model_preference(body: ModelPreference, store: Store = Depends(get_store)) -> dict:
    import json

    if body.provider and body.model:
        available = {(p.name, p.model) for p in configured_providers(body.kind)}
        if (body.provider, body.model) not in available:
            raise HTTPException(422, "That model is not available on this server")
        store.cache_set(f"pref:model:{body.kind}", json.dumps({"provider": body.provider, "model": body.model}))
    else:
        store.cache_set(f"pref:model:{body.kind}", "{}")
    llm_router.set_preferred(body.kind, body.provider, body.model)
    return models()


# ---- Sathi: next step, app guide, bridge to humans --------------------------------------

def _parse_ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return datetime.fromisoformat(str(value))


def step_context(store: Store, pid: int) -> StepContext:
    p = _patient_or_404(store, pid)
    items = store.list_items(pid)
    unconfirmed = [i for i in items if not i.confirmed]
    confirmed = [i for i in items if i.confirmed]
    last_emergency = _parse_ts(store.last_sathi_event(pid, "emergency"))
    unread = sum(1 for q in store.list_questions(pid) if q["reply"] and not q["reply_seen_at"])
    state = _review_state(store, pid)
    seen = _parse_ts(p.results_seen_at)
    confirmed_flags = store.list_flags(pid, statuses=("confirmed",))
    unseen = [f for f in confirmed_flags if f.reviewed_at and (seen is None or _parse_ts(f.reviewed_at) > seen)]
    # when the review finished: the last decision, or the check itself when nothing was found
    decided = [_parse_ts(f.reviewed_at) for f in store.list_flags(pid, statuses=("confirmed", "dismissed"))
               if f.reviewed_at]
    done_at = max(decided) if decided else _parse_ts(p.last_checked_at)
    finished_unseen = state == "reviewed" and done_at is not None and (seen is None or done_at > seen)
    last_check = _parse_ts(p.last_checked_at)
    newest_confirmed = _parse_ts(store.newest_item_at(pid, confirmed_only=True))
    return StepContext(
        emergency_recent=bool(last_emergency and last_emergency > datetime.now(timezone.utc) - timedelta(hours=24)),
        unread_replies=unread,
        unseen_results=len(unseen),
        results_ready=bool(unseen) or finished_unseen,
        unconfirmed=len(unconfirmed),
        unconfirmed_need_check=sum(1 for i in unconfirmed if i.needs_review),
        any_items=bool(items),
        ready_to_send=bool(confirmed) and (last_check is None
                                           or (newest_confirmed is not None and newest_confirmed > last_check)),
        in_review=state == "in_review",
        reviewed=state == "reviewed",
        passport_seen=p.passport_seen_at is not None,
        refills=[(it.brand, days) for it, days in refills_due(confirmed)],
        doses_unticked_today=_unticked_today(store, pid, confirmed),
    )


@app.get("/patients/{pid}/next-step", dependencies=[Depends(family_access)])
def get_next_step(pid: int, lang: Literal["bn", "en"] = "bn", phrase: bool = False,
                  store: Store = Depends(get_store)) -> dict:
    """The one thing to do next. Chosen by a state machine; with phrase=true the AI may
    reword the sentence (numbers and names are checked against the state)."""
    step = next_step(step_context(store, pid), pid)
    text, how = (sathi.phrase_next_step(step, lang, Router(store=store)) if phrase
                 else (step.text_bn if lang == "bn" else step.text_en, "fixed"))
    return {**step.to_dict(), "text": text, "button": step.button_bn if lang == "bn" else step.button_en,
            "phrased_by": how}


class AskIn(BaseModel):
    patient_id: int | None = None  # None: a visitor on a public page (landing, docs), no household yet
    question: str = Field(min_length=1, max_length=500)
    lang: Literal["bn", "en"] = "bn"


def _notify_emergency(pid: int, event: str = "sathi_emergency") -> None:
    """n8n alert so the family contact and a reviewer hear about it. Ids only."""
    url = _env("N8N_ALERT_WEBHOOK")
    if not url:
        return

    def send() -> None:
        try:
            httpx.post(url, timeout=5, json={"patient_id": pid, "event": event, "flags": []})
        except httpx.HTTPError as e:
            log.warning("n8n emergency alert failed: %s", type(e).__name__)

    threading.Thread(target=send, daemon=True).start()


@app.post("/assistant/ask", dependencies=[Depends(limit_sathi)])
def assistant_ask(body: AskIn, request: Request, x_family_key: str | None = Header(default=None),
                  x_reviewer_token: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    busy = getattr(request.state, "sathi_busy", False)
    lang = sathi.reply_lang(body.question, body.lang)
    router = None if busy else Router(store=store)  # past the daily ceiling: the guide's fixed answer, no model
    if body.patient_id is None:
        # Same guard and guide, no household state; links into a household go to /start instead.
        reply, ms = sathi.timed(sathi.ask, body.question, body.lang, 0, router)
        for a in reply.actions:
            if a.route and a.route.startswith("/p/0"):
                a.route = "/start"
        store.log_sathi_event(None, reply.kind, lang, reply.guide_ids, ms)
        return _busy_note(reply, lang) if busy else reply.model_dump()
    _family_check(store, body.patient_id, request.cookies, x_family_key, x_reviewer_token, writing=False)
    patient = _patient_or_404(store, body.patient_id)
    state = next_step(step_context(store, body.patient_id), body.patient_id).code
    reply, ms = sathi.timed(sathi.ask, body.question, body.lang, body.patient_id, router,
                            state=state, redact=[patient.name, patient.name_bn or ""])
    # AGENTS.md: every refusal and redirect is logged, anonymised (no text)
    store.log_sathi_event(body.patient_id, reply.kind, lang, reply.guide_ids, ms)
    if reply.kind == "emergency":
        _notify_emergency(body.patient_id)
    return _busy_note(reply, lang) if busy else reply.model_dump()


SATHI_BUSY_BN = "আজ অনেক প্রশ্ন এসেছে, তাই এখন অ্যাপ গাইডের উত্তর দেখাচ্ছি। কাল আবার পুরো উত্তর পাবেন।"
SATHI_BUSY_EN = "Many questions today, so this is the app guide's answer. Full answers again tomorrow."


def _busy_note(reply: sathi.SathiReply, lang: str) -> dict:
    """The fixed answer plus a polite note; never on the emergency message."""
    if reply.kind != "emergency":
        reply.text = f"{reply.text}\n\n{SATHI_BUSY_BN if lang == 'bn' else SATHI_BUSY_EN}"
    return reply.model_dump()


class QuestionIn(BaseModel):
    text: str = Field(min_length=2, max_length=1000)


@app.post("/patients/{pid}/questions", status_code=201,
          dependencies=[Depends(family_access), Depends(limit_writes)])
def ask_pharmacist(pid: int, body: QuestionIn, store: Store = Depends(get_store)) -> dict:
    """A family question for the reviewing pharmacist. Answered by a person, never by AI."""
    _patient_or_404(store, pid)
    return store.add_question(pid, body.text.strip())


@app.get("/patients/{pid}/questions", dependencies=[Depends(family_access)])
def family_questions(pid: int, store: Store = Depends(get_store)) -> list[dict]:
    return store.list_questions(pid)


@app.post("/patients/{pid}/questions/seen", status_code=204, dependencies=[Depends(family_access)])
def questions_seen(pid: int, store: Store = Depends(get_store)) -> None:
    store.mark_replies_seen(pid)


class SeenIn(BaseModel):
    what: Literal["results", "passport"]


@app.post("/patients/{pid}/seen", status_code=204, dependencies=[Depends(family_access)])
def mark_seen(pid: int, body: SeenIn, store: Store = Depends(get_store)) -> None:
    """The family opened results or the passport; moves the next step along."""
    store.update_patient(pid, **{f"{body.what}_seen_at": now()})


@app.get("/questions")
def reviewer_questions(status: Literal["open", "all"] = "open", rev: ReviewerAccount = Depends(current_reviewer),
                       store: Store = Depends(get_store)) -> dict:
    patients = {p.id: p for p in _visible(rev, store.list_patients())}
    qs = [q for q in store.list_questions(open_only=status == "open") if q["patient_id"] in patients]
    rows = []
    for q in qs:
        p = patients.get(q["patient_id"])
        rows.append({**q, "patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn, "age": p.age,
                                      "is_demo": p.is_demo} if p else None})
    rows.sort(key=lambda q: q["created_at"])  # oldest first: the 1-2 day target
    return {"questions": rows, "open": sum(q["patient_id"] in patients for q in store.list_questions(open_only=True))}


class ReplyIn(BaseModel):
    reply: str = Field(min_length=2, max_length=2000)
    reviewer: str | None = None  # ignored for personal logins


@app.post("/questions/{qid}/reply")
def reply_question(qid: int, body: ReplyIn, rev: ReviewerAccount = Depends(current_reviewer),
                   store: Store = Depends(get_store)) -> dict:
    if store.get_question(qid) is None:
        raise HTTPException(404, "Question not found")
    _own(rev, "pharmacist")
    q = store.reply_question(qid, body.reply.strip(), who(rev, body.reviewer))
    store.log_activity(q["patient_id"], "pharmacist_replied", 1)
    return q


@app.get("/eval/sathi")
def eval_sathi() -> list[dict]:
    """Summaries of eval/sathi_results_*.json, read by /docs and the README."""
    import json

    out = []
    for f in sorted(EVAL_DIR.glob("sathi_results_*.json")):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            continue
        out.append({k: data.get(k) for k in ("prompt_version", "mode", "run_at", "cases", "by_category",
                                              "leaks", "latency_ms")})
    return out


# ---- 6C: AI assist for reviewers, BP photos, passport, emergency page, FHIR -------------

def is_expired(item: MedicineItem, today: date | None = None) -> bool:
    """Expiry is printed as a month (YYYY-MM): usable to the end of that month."""
    if not item.expiry:
        return False
    try:
        y, m = (int(x) for x in item.expiry.split("-")[:2])
    except ValueError:
        return False
    t = today or date.today()
    return (y, m) < (t.year, t.month)


@app.patch("/patients/{pid}", dependencies=[Depends(family_access), Depends(limit_writes)])
def patch_patient(pid: int, body: PatientPatch, store: Store = Depends(get_store)) -> dict:
    """Allergies, emergency contact and visit questions, entered by the family."""
    p = _patient_or_404(store, pid)
    fields = body.model_dump(exclude_unset=True)
    if "allergies" in fields:
        fields["allergies"] = [a.strip() for a in fields["allergies"] or [] if a.strip()]
        if fields["allergies"] != p.allergies:  # a changed list needs the pharmacist again
            fields.update(allergies_confirmed_by=None, allergies_confirmed_at=None)
    if "visit_questions" in fields:
        fields["visit_questions"] = [q.strip() for q in fields["visit_questions"] or [] if q.strip()]
    updated = store.update_patient(pid, **fields)
    return {**updated.model_dump(), "demo_label": DEMO_LABEL if updated.is_demo else None}  # type: ignore[union-attr]


class ReviewerIn(BaseModel):
    reviewer: str | None = None  # ignored for personal logins


@app.post("/patients/{pid}/allergies/confirm")
def confirm_allergies(pid: int, body: ReviewerIn | None = Body(default=None),
                      rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> dict:
    _patient_or_404(store, pid)
    _own(rev, "pharmacist")
    name = who(rev, body.reviewer if body else None)
    return store.update_patient(pid, allergies_confirmed_by=name, allergies_confirmed_at=now()).model_dump()  # type: ignore[union-attr]


@app.patch("/items/{item_id}/clinical", response_model=MedicineItem)
def clinical_patch(item_id: int, body: ClinicalPatch, rev: ReviewerAccount = Depends(current_reviewer),
                   store: Store = Depends(get_store)):
    """What it is for, and stopped: written by the pharmacist, never by AI."""
    _item_or_404(store, item_id)
    _own(rev, "pharmacist")
    fields = body.model_dump(exclude_unset=True, exclude={"reviewer"})
    if "stopped" in fields:
        fields.update(stopped_by=who(rev, body.reviewer) if fields["stopped"] else None,
                      stopped_at=now() if fields["stopped"] else None)
    return store.update_item(item_id, **fields)


@app.post("/patients/{pid}/schedule/approve")
def approve_schedule(pid: int, body: ReviewerIn | None = Body(default=None),
                     rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> dict:
    """The pharmacist approves the times on the list. Only approved times reach Today's medicines."""
    _patient_or_404(store, pid)
    _own(rev, "pharmacist")
    ts, n, name = now(), 0, who(rev, body.reviewer if body else None)
    for it in store.list_items(pid, confirmed_only=True):
        if counts(it):
            store.update_item(it.id, schedule_approved_by=name, schedule_approved_at=ts)
            n += 1
    store.log_activity(pid, "schedule_approved", n)
    return {"approved": n}


@app.get("/flags/{flag_id}/why")
def flag_why(flag_id: int, rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> dict:
    """Reviewer only: the knowledge-graph path that explains a finding (brand -> generic -> class ->
    group / rule, each step with its source). It explains; rules.py alone created the finding."""
    from . import medgraph

    f = store.get_flag(flag_id)
    if f is None:
        raise HTTPException(404, "Flag not found")
    _own(rev, f.routed_to)
    items = {it.id: it for it in store.list_items(f.patient_id)}
    chosen = [items[i] for i in f.item_ids if i in items]
    generics = sorted({g.strip().lower() for it in chosen for g in (it.generic or "").split("+") if g.strip()})
    return {"code": f.code, "data_source": f.data_source,
            "paths": medgraph.path_for([it.brand for it in chosen], generics, f.code, f.meta)}


@app.post("/flags/{flag_id}/opened", status_code=204)
def flag_opened(flag_id: int, rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> None:
    f = store.get_flag(flag_id)
    if f is None:
        raise HTTPException(404, "Flag not found")
    _own(rev, f.routed_to)
    store.mark_flag_opened(flag_id)


@app.get("/eval/review-time")
def review_time(store: Store = Depends(get_store)) -> dict:
    """Median minutes from opening a finding to deciding it: the cost of a review."""
    import statistics

    secs = [s for s in store.review_seconds() if 0 < s < 6 * 3600]  # ignore tabs left open for hours
    return {"reviews": len(secs), "median_seconds": round(statistics.median(secs), 1) if secs else None}


@app.get("/patients/{pid}/case-summary")
def get_case_summary(pid: int, reviewer: str | None = None, rev: ReviewerAccount = Depends(current_reviewer),
                     store: Store = Depends(get_store)) -> dict:
    """AI summary for the reviewer, facts only; names are checked against the record. The pharmacist (who owns
    the household's list) can always open it; a doctor only when the household has a finding for a doctor."""
    p = _patient_or_404(store, pid)
    if rev.role == "doctor" and not any(f.routed_to == "doctor" for f in store.list_flags(pid=pid, active_only=False)):
        _own(rev, "pharmacist")
    items = [it for it in store.list_items(pid, confirmed_only=True) if counts(it)]
    flags = store.list_flags(pid, statuses=("pending_review", "confirmed"))
    router = Router(store=store)
    # Graph RAG (v2) first: knowledge-graph facts, every sentence cited; v1 is the fallback
    out = clinical.case_summary_graph(p, items, flags, router)
    if out["summary"] is None and not out["dropped"].startswith("no model answered"):
        out = clinical.case_summary(p, items, flags, router)  # a second slow call after a timeout would not help
    # automation bias: after a reviewer's first 10 reviews the panel starts collapsed
    name = who(rev, reviewer) if (reviewer or not rev.is_demo) else None
    return {**out, "collapsed": bool(name) and store.reviews_by(name) >= 10}


@app.get("/patients/{pid}/bp-trend", dependencies=[Depends(require_reviewer)])
def get_bp_trend(pid: int, days: int = 28, store: Store = Depends(get_store)) -> dict:
    """Reviewer only: straight-line trend of the last `days` of home readings with a 95% CI.
    Descriptive arithmetic (app/stats.py); never shown to the family as advice."""
    _patient_or_404(store, pid)
    since_day = (date.today() - timedelta(days=max(7, min(days, 180)))).isoformat()
    return bp_trend(store.list_bp(pid, limit=500, since=since_day))


@app.post("/patients/{pid}/bp/read", dependencies=[Depends(family_access), Depends(limit_scan)])
async def read_bp(pid: int, photo: UploadFile = File(...), store: Store = Depends(get_store)) -> dict:
    """A photo of the BP monitor -> numbers for the family to check and save. Not stored."""
    _patient_or_404(store, pid)
    data = await photo.read()
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(413, "The photo is too large (12 MB max)")
    if not configured_providers("vision"):
        raise HTTPException(503, "No vision model is configured")
    try:
        return clinical.read_bp_photo(data, Router(store=store))
    except NoProviderAvailable as e:
        raise HTTPException(503, f"Could not read the photo right now ({e})") from e
    finally:
        del data


@app.post("/patients/{pid}/emergency", dependencies=[Depends(family_access), Depends(limit_writes)])
def enable_emergency(pid: int, store: Store = Depends(get_store)) -> dict:
    """Turns on (or renews) the emergency page behind the passport QR. A new link replaces the old."""
    import secrets

    _patient_or_404(store, pid)
    token = secrets.token_urlsafe(18)
    store.update_patient(pid, emergency_token=token)
    return {"token": token}


@app.get("/patients/{pid}/emergency", dependencies=[Depends(family_access)])
def emergency_status(pid: int, store: Store = Depends(get_store)) -> dict:
    return {"token": store.emergency_token(pid)}


@app.delete("/patients/{pid}/emergency", status_code=204, dependencies=[Depends(family_access)])
def revoke_emergency(pid: int, store: Store = Depends(get_store)) -> None:
    store.update_patient(pid, emergency_token=None)


@app.get("/emergency/{token}", dependencies=[Depends(limit_writes)])
def emergency_page(token: str, store: Store = Depends(get_store)) -> dict:
    """Read-only, no login: medicines, allergies and the emergency contact. First name only."""
    p = store.patient_by_emergency_token(token) if len(token) >= 16 else None
    if p is None:
        raise HTTPException(404, "This emergency link is not active")
    items = [it for it in store.list_items(p.id, confirmed_only=True) if counts(it)]
    first = (p.name_bn or p.name).split()[0] if (p.name_bn or p.name) else ""
    first_en = p.name.split()[0] if p.name else ""
    return {
        "first_name": first, "first_name_en": first_en, "age": p.age,
        "medicines": [{"generic": it.generic, "brand": it.brand, "strength": it.strength, "schedule": it.schedule,
                       "per_dose": it.per_dose, "purpose": it.purpose, "purpose_bn": it.purpose_bn} for it in items],
        "allergies": p.allergies, "allergies_confirmed": p.allergies_confirmed_at is not None,
        "emergency_contact": {"name": p.emergency_contact_name, "phone": p.emergency_contact_phone}
        if p.emergency_contact_phone else None,
        "is_demo": p.is_demo,
    }


@app.get("/patients/{pid}/fhir", dependencies=[Depends(family_access)])
def fhir(pid: int, store: Store = Depends(get_store)) -> dict:
    """FHIR R4 Bundle: Patient + one MedicationStatement per current medicine. Prepares
    integration with Bangladesh's Shared Health Record and health ID plans."""
    p = _patient_or_404(store, pid)
    items = [it for it in store.list_items(pid, confirmed_only=True) if counts(it)]
    return clinical.fhir_bundle(p, items)


# ---- 6D: today's medicines, doctor visit, clean-up ---------------------------------------

@app.get("/patients/{pid}/today", dependencies=[Depends(family_access)])
def today(pid: int, store: Store = Depends(get_store)) -> dict:
    """Today's medicines from the APPROVED plan only. Items whose times the pharmacist has
    not checked yet are counted, not shown."""
    p = _patient_or_404(store, pid)
    items = [it for it in store.list_items(pid, confirmed_only=True) if counts(it)]
    approved = [it for it in items if it.schedule_approved_at and it.schedule]

    def entry(it: MedicineItem) -> dict:
        return {"id": it.id, "brand": it.brand, "generic": it.generic, "strength": it.strength,
                "per_dose": it.per_dose, "purpose": it.purpose, "purpose_bn": it.purpose_bn}

    # Only a reviewer-APPROVED Ramadan plan changes today's medicines; a request never does
    ramadan = None
    if p.ramadan_status == "approved":
        ramadan = {
            "sehri": [entry(it) for it in items if "sehri" in it.ramadan_slots],
            "iftar": [entry(it) for it in items if "iftar" in it.ramadan_slots],
            # nothing disappears silently: medicines the plan does not place are listed
            "not_in_plan": [entry(it) for it in items if it.schedule and not it.ramadan_slots],
            "note": p.ramadan_note, "approved_by": p.ramadan_approved_by, "approved_at": p.ramadan_approved_at,
        }
    return {
        "slots": {slot: [entry(it) for it in approved if slot in it.schedule] for slot in SLOTS},
        "waiting_approval": sum(1 for it in items if it.schedule and not it.schedule_approved_at),
        "as_needed": [entry(it) for it in items if not it.schedule],
        "ramadan_status": p.ramadan_status,
        "ramadan": ramadan,
        "patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn},
        "demo_label": DEMO_LABEL if p.is_demo else None,
    }


@app.get("/patients/{pid}/visit", dependencies=[Depends(family_access)])
def visit_prep(pid: int, store: Store = Depends(get_store)) -> dict:
    """Before the doctor visit: medicines, what changed since the last visit and who changed
    it, confirmed findings and notes, recent blood pressure, and the family's questions."""
    p = _patient_or_404(store, pid)
    items = store.list_items(pid, confirmed_only=True)
    since = _parse_ts(p.last_visit_at)

    def after(ts) -> bool:
        return ts is not None and (since is None or _parse_ts(ts) > since)

    current = [it for it in items if counts(it)]
    changes = (
        [{"kind": "added", "brand": it.brand, "generic": it.generic, "at": it.created_at, "by": it.prescriber}
         for it in current if since is not None and after(it.created_at)]
        + [{"kind": "stopped", "brand": it.brand, "generic": it.generic, "at": it.stopped_at, "by": it.stopped_by}
           for it in items if it.stopped and after(it.stopped_at)]
    )
    four_weeks = (date.today() - timedelta(days=28)).isoformat()
    findings = [{**f, "items": [i["brand"] for i in f["items"]]}
                for f in _with_items(store, store.list_flags(pid, statuses=("confirmed",)))]
    return {
        "patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn, "age": p.age, "conditions": p.conditions},
        "last_visit_at": p.last_visit_at,
        "medicines": [{"brand": it.brand, "generic": it.generic, "strength": it.strength, "schedule": it.schedule,
                       "per_dose": it.per_dose, "prescriber": it.prescriber, "purpose": it.purpose,
                       "purpose_bn": it.purpose_bn} for it in current],
        "changes": changes,
        "findings": [{"code": f["code"], "severity": f["severity"], "brands": f["items"], "note": f["note"],
                      "explanation_bn": f["explanation_bn"], "reviewer": f["reviewer"]} for f in findings],
        "bp": store.list_bp(pid, limit=60, since=four_weeks),
        "questions": p.visit_questions,
        "pharmacist_questions": [{"text": q["text"], "reply": q["reply"], "replied_by": q["replied_by"]}
                                 for q in store.list_questions(pid)],
        "allergies": p.allergies,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "demo_label": DEMO_LABEL if p.is_demo else None,
    }


@app.post("/patients/{pid}/visit/done", dependencies=[Depends(family_access), Depends(limit_writes)])
def visit_done(pid: int, store: Store = Depends(get_store)) -> dict:
    """After the visit: start counting changes from now; the family scans the new prescription next."""
    _patient_or_404(store, pid)
    store.update_patient(pid, last_visit_at=now(), visit_questions=[])
    store.log_activity(pid, "visit_done")
    return {"next": f"/p/{pid}/scan"}


@app.get("/patients/{pid}/cleanup", dependencies=[Depends(family_access)])
def cleanup(pid: int, store: Store = Depends(get_store)) -> dict:
    """Strips to set aside so nobody takes them by mistake: expired, or stopped by the reviewer."""
    _patient_or_404(store, pid)
    items = store.list_items(pid, confirmed_only=True)

    def entry(it: MedicineItem, reason: str) -> dict:
        return {"id": it.id, "brand": it.brand, "generic": it.generic, "strength": it.strength,
                "expiry": it.expiry, "reason": reason, "stopped_by": it.stopped_by}

    todo = [entry(it, "expired" if is_expired(it) else "stopped")
            for it in items if not it.set_aside and (is_expired(it) or it.stopped)]
    done = [entry(it, "expired" if is_expired(it) else "stopped" if it.stopped else "other")
            for it in items if it.set_aside]
    return {"to_set_aside": todo, "set_aside": done}


# ---- Prompt 11: savings, Ramadan, family activity, demo reset ---------------------------

@app.get("/patients/{pid}/savings", dependencies=[Depends(family_access)])
def savings(pid: int, store: Store = Depends(get_store)) -> dict:
    """Lower-price brands of the same medicine that the pharmacist ticked for this family. Empty when SAVINGS is off."""
    _patient_or_404(store, pid)
    ticked = store.savings_approvals(pid) if features.on("SAVINGS") else set()
    return _savings(store, pid, lambda r: (r["item_id"], basis(r)) in ticked)


def _savings(store: Store, pid: int, keep=lambda r: True) -> dict:
    items = store.list_items(pid, confirmed_only=True)
    duplicate_ids = {i for f in store.list_flags(pid, statuses=("pending_review", "confirmed"))
                     if f.code in ("DUPLICATE_GENERIC", "THERAPEUTIC_DUPLICATION") for i in f.item_ids}
    out = find_savings(items, duplicate_ids)
    rows = [r for r in out["items"] if keep(r)]
    return {**out, "items": rows, "total_monthly_bdt": sum(r["monthly_bdt"] for r in rows),
            "total_yearly_bdt": sum(r["yearly_bdt"] for r in rows)}


def _savings_patient(store: Store, rev: ReviewerAccount, pid: int) -> None:
    if not features.on("SAVINGS"):
        raise HTTPException(404, "Not available on this server")
    _own(rev, "pharmacist")
    if not _visible(rev, [_patient_or_404(store, pid)]):
        raise HTTPException(404, "Patient not found")


@app.get("/patients/{pid}/savings/review")
def savings_review(pid: int, rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> dict:
    """Every suggestion for this household, and which ones the family can see."""
    _savings_patient(store, rev, pid)
    ticked = store.savings_approvals(pid)
    out = _savings(store, pid)
    return {**out, "items": [{**r, "shown": (r["item_id"], basis(r)) in ticked} for r in out["items"]]}


class SavingsTickIn(BaseModel):
    alternative: str = Field(min_length=1, max_length=120)
    show: bool


@app.put("/patients/{pid}/savings/{item_id}", dependencies=[Depends(limit_writes)])
def savings_tick(pid: int, item_id: int, body: SavingsTickIn, rev: ReviewerAccount = Depends(current_reviewer),
                 store: Store = Depends(get_store)) -> dict:
    """The pharmacist shows one suggestion to the family, or hides it again. Only a brand the rules suggested."""
    _savings_patient(store, rev, pid)
    row = next((r for r in _savings(store, pid)["items"]
                if r["item_id"] == item_id and r["alternative"]["brand"] == body.alternative), None)
    if row is None:
        raise HTTPException(409, "This suggestion has changed; please reload")
    store.savings_approve(pid, item_id, basis(row), body.show, who(rev))
    store.audit(who(rev), "savings.show" if body.show else "savings.hide", f"patient:{pid}",
                {"item_id": item_id, "alternative": body.alternative})
    return {"shown": body.show}


@app.post("/patients/{pid}/ramadan-request", dependencies=[Depends(family_access), Depends(limit_writes)])
def ramadan_request(pid: int, store: Store = Depends(get_store)) -> dict:
    """The family asks for a fasting review. Nothing changes until a reviewer approves a plan."""
    p = _patient_or_404(store, pid)
    if p.ramadan_status != "approved":
        store.update_patient(pid, ramadan_status="requested", ramadan_requested_at=now())
        store.log_activity(pid, "ramadan_requested")
    return {"ramadan_status": store.get_patient(pid).ramadan_status}  # type: ignore[union-attr]


@app.delete("/patients/{pid}/ramadan", status_code=204, dependencies=[Depends(family_access)])
def ramadan_end(pid: int, store: Store = Depends(get_store)) -> None:
    """End of Ramadan (or a withdrawn request): back to the usual approved times."""
    _patient_or_404(store, pid)
    for it in store.list_items(pid):
        if it.ramadan_slots:
            store.update_item(it.id, ramadan_slots=[])
    store.update_patient(pid, ramadan_status=None, ramadan_requested_at=None, ramadan_note=None,
                         ramadan_approved_by=None, ramadan_approved_at=None)
    store.log_activity(pid, "ramadan_ended")


@app.get("/ramadan/requests")
def ramadan_requests(rev: ReviewerAccount = Depends(current_reviewer), store: Store = Depends(get_store)) -> list[dict]:
    """Fasting reviews waiting for a pharmacist or doctor, oldest first."""
    out = []
    for p in _visible(rev, store.list_patients()):
        if p.ramadan_status != "requested":
            continue
        items = [it for it in store.list_items(p.id, confirmed_only=True) if counts(it)]
        out.append({"patient": {"id": p.id, "name": p.name, "name_bn": p.name_bn, "age": p.age,
                                "conditions": p.conditions, "is_demo": p.is_demo},
                    "requested_at": p.ramadan_requested_at,
                    "items": [{"id": it.id, "brand": it.brand, "generic": it.generic, "strength": it.strength,
                               "schedule": it.schedule, "per_dose": it.per_dose} for it in items]})
    return sorted(out, key=lambda r: str(r["requested_at"]))


class RamadanItem(BaseModel):
    item_id: int
    slots: list[Literal["sehri", "iftar"]] = []


class RamadanApproval(BaseModel):
    reviewer: str | None = None  # ignored for personal logins
    note: str = Field(min_length=2, max_length=1000)
    items: list[RamadanItem]


@app.post("/patients/{pid}/ramadan-approve")
def ramadan_approve(pid: int, body: RamadanApproval, rev: ReviewerAccount = Depends(current_reviewer),
                    store: Store = Depends(get_store)) -> dict:
    """The doctor maps each medicine to sehri and/or iftar, with a note (changing timing while fasting is a
    prescribing decision). Medicines left without a slot are shown to the family as "not in the Ramadan plan"."""
    _own(rev, "doctor")
    _patient_or_404(store, pid)
    own = {it.id: it for it in store.list_items(pid, confirmed_only=True)}
    for entry in body.items:
        if entry.item_id not in own:
            raise HTTPException(422, f"Item {entry.item_id} is not a confirmed medicine of this household")
    chosen = {e.item_id: sorted(set(e.slots), key=["sehri", "iftar"].index) for e in body.items}
    for item_id, it in own.items():
        store.update_item(item_id, ramadan_slots=chosen.get(item_id, []))
    store.update_patient(pid, ramadan_status="approved", ramadan_note=body.note.strip(),
                         ramadan_approved_by=who(rev, body.reviewer), ramadan_approved_at=now())
    store.log_activity(pid, "ramadan_approved")
    return today(pid, store)


@app.get("/patients/{pid}/activity", dependencies=[Depends(family_access)])
def activity(pid: int, request: Request, limit: int = Query(20, ge=1, le=100),
             store: Store = Depends(get_store)) -> list[dict]:
    """What happened in this household, for siblings far away: kinds and counts only."""
    p = _patient_or_404(store, pid)
    user = accounts.session_user(store, request.cookies.get(accounts.COOKIE))
    rows = family_notice.feed(store, p, user["id"] if user else None) + store.list_activity(pid, limit)
    return sorted(rows, key=lambda r: str(r["created_at"]), reverse=True)[:limit]  # stable: a tie keeps the order


@app.post("/demo/reset", dependencies=[Depends(limit_writes)])
def demo_reset(store: Store = Depends(get_store)) -> dict:
    """Fresh demo household for the next judge: some findings confirmed for the family view,
    some pending for the reviewer queue. Touches only the invented demo household.
    Exists only on the demo instance (DEMO_MODE)."""
    import time

    if not demo_mode():
        raise HTTPException(404, "Not found")
    started = time.perf_counter()
    result = seed_demo(store, "judge")
    return {**result, "ms": round((time.perf_counter() - started) * 1000)}


# ---- reviewers and admin ----------------------------------------------------------------

@app.get("/reviewer/me")
def reviewer_me(rev: ReviewerAccount = Depends(current_reviewer)) -> dict:
    """Who is signed in: shown in the dashboard and recorded on every decision."""
    return rev.model_dump(mode="json")


@app.post("/admin/patients/{pid}/family-key")
def admin_family_key(pid: int, admin_user: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
    """A family lost its link (new phone, cleared browser): a fresh link replaces the old one."""
    p = _patient_or_404(store, pid)
    if p.is_demo:
        raise HTTPException(403, "The demo household's link cannot be changed")
    key = store.rotate_family_key(pid)
    store.audit(admin_user["email"], "family.link_reissue", f"patient:{pid}")
    return {"family_key": key, "family_url": f"{notify.app_url()}/p/{pid}?key={key}"}


def send_weekly(store: Store) -> dict:
    """The weekly report email for every household that opted in; at most once per ISO week."""
    y, w, _ = date.today().isocalendar()
    period, sent = f"{y}-W{w:02d}", 0
    if not notify.configured():
        return {"period": period, "sent": 0, "email": False}
    for p in store.list_patients():
        if p.is_demo or not (p.family_email and p.email_opt_in):
            continue
        if not store.notification_once(p.id, "weekly", period):
            continue
        subject, text = notify.weekly(p.id, build_weekly_report(store, p.id))
        notify.deliver(store, notify.Email(p.family_email, subject, text))
        sent += 1
    return {"period": period, "sent": sent, "email": True}


def weekly_if_due(store: Store) -> dict:
    """On /jobs/tick: Friday from 18:00 in Dhaka. send_weekly keeps it to once a week however often this runs."""
    now = calls.dhaka_now()
    if now.weekday() != 4 or now.hour < 18:
        return {"due": False}
    return send_weekly(store)


@app.post("/admin/notify/weekly", dependencies=[Depends(require_admin)])
def notify_weekly(store: Store = Depends(get_store)) -> dict:
    """The admin can send this week's reports by hand; the tick sends them on Friday evening."""
    return send_weekly(store)


# ---- 12B: kidney function ------------------------------------------------------------------

class KidneyTestIn(BaseModel):
    creatinine: float = Field(gt=0, le=2000)
    unit: Literal["mg/dL", "umol/L"] = "mg/dL"
    taken_on: date
    source: Literal["reviewer", "lab_report"] = "lab_report"

    @model_validator(mode="after")
    def _plausible(self) -> "KidneyTestIn":
        mg = kidney_fn.to_mg_dl(self.creatinine, self.unit)
        if not kidney_fn.MIN_CREATININE_MG_DL <= mg <= kidney_fn.MAX_CREATININE_MG_DL:
            raise ValueError("Creatinine must be between 0.2 and 20 mg/dL (18 and 1768 umol/L): check the value and unit")
        if self.taken_on > date.today() + timedelta(days=1):
            raise ValueError("The test date cannot be in the future")
        return self


def _kidney_view(store: Store, p: Patient) -> dict:
    latest = store.latest_kidney_test(p.id)
    ctx = kidney_fn.context_from(latest, p.age, p.sex)
    return {
        "sex": p.sex, "age": p.age,
        "latest": None if latest is None else {
            "taken_on": latest["taken_on"], "creatinine_mg_dl": round(float(latest["creatinine_mg_dl"]), 2),
            "source": latest["source"], "entered_by": latest["entered_by"],
            "egfr": round(ctx.egfr, 1) if ctx.egfr is not None else None,
            "stage": kidney_fn.kdigo_stage(ctx.egfr) if ctx.egfr is not None else None,
        },
        "needs_sex": latest is not None and p.sex is None,
        "tests": len(store.list_kidney_tests(p.id)),
        "equation": "CKD-EPI 2021 (race-free)",
    }


@app.get("/patients/{pid}/kidney", dependencies=[Depends(require_reviewer)])
def get_kidney(pid: int, store: Store = Depends(get_store)) -> dict:
    """Reviewer only: the latest creatinine, its eGFR (CKD-EPI 2021) and KDIGO stage."""
    return _kidney_view(store, _patient_or_404(store, pid))


@app.post("/patients/{pid}/kidney-tests", status_code=201)
def add_kidney_test(pid: int, body: KidneyTestIn, rev: ReviewerAccount = Depends(current_reviewer),
                    store: Store = Depends(get_store)) -> dict:
    """Pharmacist only (the kidney-test-due finding is theirs): a creatinine result (mg/dL or umol/L). Only
    creatinine is stored; eGFR is computed on read. The rules re-run, so kidney findings appear as pending."""
    _own(rev, "pharmacist")
    p = _patient_or_404(store, pid)
    mg = round(kidney_fn.to_mg_dl(body.creatinine, body.unit), 3)
    store.add_kidney_test(pid, body.taken_on.isoformat(), mg, who(rev), body.source)
    if p.last_checked_at is not None:
        _sync_rules(store, p)
    store.log_activity(pid, "kidney_test_added", 1)
    return _kidney_view(store, p)


# ---- 12D: taken / missed ticks and adherence ------------------------------------------------

DOSE_DAYS_BACK = 7      # a family can tick today and the previous 7 days
ADHERENCE_DAYS = 14     # the reviewer's adherence window


def _tickable(it: MedicineItem) -> bool:
    """Only medicines on the pharmacist-approved schedule can be ticked."""
    return counts(it) and bool(it.schedule) and it.schedule_approved_at is not None


def _unticked_today(store: Store, pid: int, confirmed: list[MedicineItem]) -> int:
    approved = [it for it in confirmed if _tickable(it)]
    if not approved:
        return 0
    day = date.today().isoformat()
    ticked = {(d["item_id"], d["slot"]) for d in store.list_doses(pid, since=day) if d["day"] == day}
    return sum(1 for it in approved for slot in it.schedule if (it.id, slot) not in ticked)


class DoseIn(BaseModel):
    item_id: int
    day: date
    slot: Literal["morning", "noon", "night"]
    status: Literal["taken", "missed"]


@app.post("/patients/{pid}/doses", status_code=201, dependencies=[Depends(family_access), Depends(limit_writes)])
def record_dose(pid: int, body: DoseIn, store: Store = Depends(get_store)) -> dict:
    """The family ticks a dose as taken or not taken. A second tap on the same slot updates it."""
    _patient_or_404(store, pid)
    it = store.get_item(body.item_id)
    if it is None or it.patient_id != pid or not it.confirmed:
        raise HTTPException(404, "Item not found")
    if not _tickable(it) or body.slot not in it.schedule:
        raise HTTPException(422, "Only times the pharmacist approved can be ticked")
    # one day of slack: the server runs on UTC, families are up to 14 hours ahead of it
    if body.day > date.today() + timedelta(days=1):
        raise HTTPException(422, "The day cannot be in the future")
    if body.day < date.today() - timedelta(days=DOSE_DAYS_BACK):
        raise HTTPException(422, f"Only the last {DOSE_DAYS_BACK} days can be ticked")
    approved_on = _parse_ts(it.schedule_approved_at).date()  # type: ignore[union-attr]
    if body.day < approved_on - timedelta(days=1):
        raise HTTPException(422, "There was no approved plan on that day")
    return store.record_dose(pid, it.id, body.day.isoformat(), body.slot, body.status)


@app.get("/patients/{pid}/doses", dependencies=[Depends(family_access)])
def list_doses(pid: int, days: int = Query(7, ge=1, le=DOSE_DAYS_BACK + 1), store: Store = Depends(get_store)) -> list[dict]:
    """The family's own ticks. Never percentages: adherence numbers are for the pharmacist only."""
    _patient_or_404(store, pid)
    return store.list_doses(pid, since=(date.today() - timedelta(days=days - 1)).isoformat())


def adherence_summary(store: Store, pid: int, days: int = ADHERENCE_DAYS) -> dict:
    """Per medicine over the last `days`: taken / (taken + missed) with a 95% Wilson interval,
    and how many of the expected doses were recorded at all, so missing data is visible."""
    start = date.today() - timedelta(days=days - 1)
    events = store.list_doses(pid, since=start.isoformat())
    meds, all_taken, all_missed, all_expected = [], 0, 0, 0
    for it in store.list_items(pid, confirmed_only=True):
        if not _tickable(it):
            continue
        approved_on = _parse_ts(it.schedule_approved_at).date()  # type: ignore[union-attr]
        first = max(start, approved_on)
        expected = max((date.today() - first).days + 1, 0) * len(it.schedule)
        mine = [e for e in events if e["item_id"] == it.id]
        taken = sum(e["status"] == "taken" for e in mine)
        missed = sum(e["status"] == "missed" for e in mine)
        recorded = taken + missed
        meds.append({
            "item_id": it.id, "brand": it.brand, "generic": it.generic,
            "taken": taken, "missed": missed, "recorded": recorded, "expected": expected,
            "adherence": proportion(it.brand, taken, recorded) if recorded else None,
        })
        all_taken, all_missed, all_expected = all_taken + taken, all_missed + missed, all_expected + expected
    recorded = all_taken + all_missed
    return {
        "days": days,
        "medicines": meds,
        "household": {"taken": all_taken, "missed": all_missed, "recorded": recorded, "expected": all_expected,
                      "adherence": proportion("household", all_taken, recorded) if recorded else None},
    }


@app.get("/patients/{pid}/adherence", dependencies=[Depends(require_reviewer)])
def get_adherence(pid: int, store: Store = Depends(get_store)) -> dict:
    """Reviewer only: 14-day adherence per medicine with 95% Wilson intervals."""
    _patient_or_404(store, pid)
    return adherence_summary(store, pid)


# ---- Stage F: missed doses ------------------------------------------------------------------

@app.get("/patients/{pid}/missed-alerts", dependencies=[Depends(family_access)])
def get_missed_alerts(pid: int, store: Store = Depends(get_store)) -> dict:
    """The family's missed-dose channels and the WhatsApp ceiling for its plan. Never percentages."""
    return missed.settings(store, _patient_or_404(store, pid))


class GraceIn(BaseModel):
    minutes: int = Field(ge=missed.GRACE_RANGE[0], le=missed.GRACE_RANGE[1])


@app.post("/patients/{pid}/missed-grace")
def set_missed_grace(pid: int, body: GraceIn, rev: ReviewerAccount = Depends(current_reviewer),
                     store: Store = Depends(get_store)) -> dict:
    """The pharmacist decides how long after a dose time a slot counts as missed for this household."""
    _own(rev, "pharmacist")
    _patient_or_404(store, pid)
    p = store.update_patient(pid, missed_grace_min=body.minutes)
    store.audit(who(rev), "missed_grace", f"patient:{pid}", {"minutes": body.minutes})
    return missed.settings(store, p)


# ---- 12E: Bangla voice input (Whisper large-v3 via NVIDIA) --------------------------------

@app.post("/sathi/transcribe", dependencies=[Depends(limit_sathi)])
async def transcribe(
    request: Request,
    audio: UploadFile = File(...),
    lang: Literal["bn", "en"] = Form("bn"),
    patient_id: int | None = Form(None),
    x_family_key: str | None = Header(default=None),
    x_reviewer_token: str | None = Header(default=None),
    store: Store = Depends(get_store),
) -> dict:
    """Speech to text for Sathi's text box. The audio is processed in memory and never stored
    or logged. The family reads (and can edit) the text before sending it; it then goes through
    the normal Sathi path, so guard.py runs before any model sees it. 503 means "use the
    browser's own speech recognition"."""
    if patient_id is not None:
        _family_check(store, patient_id, request.cookies, x_family_key, x_reviewer_token, writing=False)
    if not asr.configured() or getattr(request.state, "sathi_busy", False):  # 503: the browser recognises speech
        raise HTTPException(503, "Speech recognition is not configured on this server")
    data = await audio.read(asr.MAX_BYTES + 1)
    try:
        parsed = asr.parse_audio(data, audio.content_type or "")
    except asr.AudioRejected as e:
        raise HTTPException(413 if str(e) in ("too_large", "too_long") else 415, str(e)) from None
    finally:
        del data
    try:
        text = await run_in_threadpool(asr.transcribe, parsed, lang)
    except asr.AsrUnavailable:
        raise HTTPException(503, "Speech recognition is not available right now") from None
    finally:
        del parsed
    return {"text": text}


# ---- 12G: STOPP/START v3 (reviewer-only notes for START) ------------------------------------

@app.get("/patients/{pid}/start-notes", dependencies=[Depends(require_reviewer)])
def get_start_notes(pid: int, store: Store = Depends(get_store)) -> list[dict]:
    """Possible omissions (START v3), for the doctor. Never a family finding: the family is
    never told to start a medicine. Empty until our pharmacist enters and verifies criteria."""
    p = _patient_or_404(store, pid)
    items = store.list_items(pid, confirmed_only=True)
    rule_items = [RuleItem(**it.model_dump(include=set(RuleItem.model_fields))) for it in items if counts(it)]
    return start_omissions(rule_items, p.conditions, load_rule_tables().stopp_start)


# ---- 12H/12I: model pipelines (evaluation status only; nothing here decides anything) -------

@app.get("/eval/retrieval")
def eval_retrieval() -> dict:
    """Sathi app-guide retrieval: recall@1 and recall@3 with 95% Wilson CIs for keyword, vector and
    hybrid search, from eval/help_retrieval_results.json (empty until the eval has run)."""
    import json

    f = EVAL_DIR / "help_retrieval_results.json"
    try:
        d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    except ValueError:
        d = {}
    return {k: d.get(k) for k in ("run_at", "cases", "sources", "embed_model", "methods")}


@app.get("/eval/models")
def eval_models() -> dict:
    """Status of the escalate-only Sathi intent classifier and the missed-dose risk model, from
    their evaluation files. Both are off until they pass their data gates; /docs shows this."""
    import json

    def read(name: str) -> dict | None:
        f = EVAL_DIR / name
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        except ValueError:
            return None

    intent = read("intent_results.json") or {}
    risk = read("adherence_model_results.json") or {}
    return {
        "intent": {"status": intent.get("status", "in_progress"), "heldout_human": intent.get("heldout_human", 0),
                   "required": intent.get("required", 200), "enabled": intent_classifier_enabled()},
        "adherence_risk": {"status": risk.get("status", "in_progress"), "households": risk.get("households", 0),
                           "required_households": risk.get("required_households", 30),
                           "household_weeks": risk.get("household_weeks", 0),
                           "required_household_weeks": risk.get("required_household_weeks", 300)},
    }


def intent_classifier_enabled() -> bool:
    from . import intent_classifier
    return intent_classifier.enabled()


# ---- daily Bangla check-in calls (app/voice_calls) ------------------------------------------------

class CallSettingsIn(BaseModel):
    local_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    consent: Literal[True]  # the family read the consent text and agreed
    consent_by: str = Field(min_length=1, max_length=60)  # who agreed, e.g. "daughter"
    phone: str | None = Field(default=None, max_length=20)
    channel: Literal["call", "whatsapp"] = "call"  # the daily phone call, or the daily WhatsApp message


class CallPressIn(BaseModel):
    digit: Literal["1", "2", "9"] | None = None  # None: no key pressed before the timeout
    seq: int


def _call_settings(store: Store, pid: int) -> dict:
    sch = store.get_call_schedule(pid)
    prov = call_provider()
    return {"provider": prov.name, "needs_phone": prov.needs_phone, "approved_slots": calls.approved_slots(store, pid),
            "channel": (sch or {}).get("channel", "call"), "whatsapp_live": wa.real(),
            "active": bool(sch and sch["active"]), "local_time": sch["local_time"] if sch else None,
            "consent_at": sch["consent_at"] if sch else None,
            "phone": phones.masked(phones.decrypt(sch["phone_enc"])) if sch else None}


def _callback_url() -> str:
    return (_env("PUBLIC_API_URL") or "http://localhost:8000").rstrip("/") + f"/calls/webhook/{call_provider().name}"


@app.get("/patients/{pid}/calls/settings", dependencies=[Depends(family_access)])
def get_call_settings(pid: int, store: Store = Depends(get_store)) -> dict:
    _patient_or_404(store, pid)
    return _call_settings(store, pid)


@app.put("/patients/{pid}/calls/settings", dependencies=[Depends(family_access), Depends(limit_writes)])
def put_call_settings(pid: int, body: CallSettingsIn, store: Store = Depends(get_store)) -> dict:
    """The family turns on the daily call (with consent) or changes its time. The number is needed
    only by a real telephony provider; it is encrypted and goes nowhere else."""
    _patient_or_404(store, pid)
    if not calls.valid_call_time(body.local_time):
        raise HTTPException(422, "Pick a time between 08:00 and 20:45 / সকাল ৮টা থেকে রাত ৮:৪৫-এর মধ্যে সময় দিন")
    enc, keep = None, True
    if body.phone:
        number = phones.normalise(body.phone)
        if number is None:
            raise HTTPException(422, "Use a Bangladeshi mobile number (01XXXXXXXXX) / বাংলাদেশি মোবাইল নম্বর দিন")
        try:
            enc, keep = phones.encrypt(number), False
        except phones.PhoneStorageUnavailable:
            raise HTTPException(503, "Phone numbers cannot be stored on this server yet") from None
    sch = store.get_call_schedule(pid)
    needs = call_provider().needs_phone if body.channel == "call" else wa.real()
    if needs and not body.phone and not (sch and sch["phone_enc"]):
        raise HTTPException(422, "A mobile number is needed / মোবাইল নম্বর দরকার")
    store.set_call_schedule(pid, body.local_time, body.consent_by.strip(), enc, keep_phone=keep)
    store.set_checkin_channel(pid, body.channel)
    store.log_activity(pid, "calls_on", 1)
    return _call_settings(store, pid)


@app.delete("/patients/{pid}/calls/settings", dependencies=[Depends(family_access), Depends(limit_writes)])
def stop_call_settings(pid: int, store: Store = Depends(get_store)) -> dict:
    """Stop the calls at any time; the number is erased at once."""
    _patient_or_404(store, pid)
    store.stop_calls(pid)
    return _call_settings(store, pid)


@app.post("/patients/{pid}/calls/test", status_code=201, dependencies=[Depends(family_access), Depends(limit_writes)])
def test_call(pid: int, store: Store = Depends(get_store)) -> dict:
    """"Call now (test)". With the simulator nothing dials, so quiet hours and the daily cap do not
    apply; with a real provider they do."""
    _patient_or_404(store, pid)
    sch = store.get_call_schedule(pid)
    if not (sch and sch["active"]):
        raise HTTPException(409, "Turn on the daily call first / আগে দৈনিক কল চালু করুন")
    if not calls.approved_slots(store, pid):
        raise HTTPException(409, "The pharmacist has not approved medicine times yet / ফার্মাসিস্ট এখনো সময় ঠিক করেননি")
    prov = call_provider()
    now_ = calls.dhaka_now()
    today = store.list_call_attempts(pid, day=now_.date().isoformat())
    number = None
    if prov.needs_phone:
        if calls.quiet(now_):
            raise HTTPException(409, "No calls between 21:00 and 08:00 / রাত ৯টা থেকে সকাল ৮টা পর্যন্ত কল হয় না")
        if len(today) >= calls.MAX_ATTEMPTS_PER_DAY:
            raise HTTPException(429, "Daily call limit reached / আজকের কলের সীমা শেষ")
        number = phones.decrypt(sch["phone_enc"])
    for a in today:  # one call at a time
        if a["status"] in ("ringing", "in_progress"):
            store.update_call_attempt(a["id"], status="no_answer" if a["status"] == "ringing" else "completed")
    return calls.place(store, prov, pid, now_, _callback_url(), number, len(today) + 1)


@app.get("/patients/{pid}/calls/current", dependencies=[Depends(family_access)])
def current_call(pid: int, store: Store = Depends(get_store)) -> dict | None:
    """The simulator page: the call that is ringing or in progress now, if any."""
    _patient_or_404(store, pid)
    live = [a for a in store.list_call_attempts(pid, day=calls.dhaka_now().date().isoformat())
            if a["status"] in ("ringing", "in_progress")]
    return {k: live[-1][k] for k in ("id", "status", "seq", "steps", "answers")} if live else None


def _sim_attempt(aid: int, store: Store, request: Request, x_family_key: str | None, x_reviewer_token: str | None) -> dict:
    a = store.get_call_attempt(aid)
    if a is None or a["provider"] != "simulator":
        raise HTTPException(404, "Call not found")
    try:
        _family_check(store, a["patient_id"], request.cookies, x_family_key, x_reviewer_token, writing=True)
    except HTTPException as e:
        if e.status_code == 403:
            raise
        raise HTTPException(404, "Call not found") from None
    return a


@app.post("/calls/sim/{aid}/answer", dependencies=[Depends(limit_writes)])
def sim_answer(aid: int, request: Request, x_family_key: str | None = Header(default=None),
               x_reviewer_token: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    a = _sim_attempt(aid, store, request, x_family_key, x_reviewer_token)
    try:
        return calls.answer(store, a)
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


@app.post("/calls/sim/{aid}/decline", dependencies=[Depends(limit_writes)])
def sim_decline(aid: int, request: Request, x_family_key: str | None = Header(default=None),
                x_reviewer_token: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    a = _sim_attempt(aid, store, request, x_family_key, x_reviewer_token)
    if a["status"] == "ringing":
        store.update_call_attempt(aid, status="no_answer")
    return {"attempt_id": aid, "status": store.get_call_attempt(aid)["status"]}  # type: ignore[index]


@app.post("/calls/sim/{aid}/press", dependencies=[Depends(limit_writes)])
def sim_press(aid: int, body: CallPressIn, request: Request, x_family_key: str | None = Header(default=None),
              x_reviewer_token: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    a = _sim_attempt(aid, store, request, x_family_key, x_reviewer_token)
    try:
        return calls.press(store, a, body.digit, body.seq, lambda p: _notify_emergency(p, "call_emergency"))
    except ValueError as e:
        raise HTTPException(409, str(e)) from None


@app.post("/calls/run-due", dependencies=[Depends(require_admin)])
def calls_run_due(store: Store = Depends(get_store)) -> dict:
    """The cron (GitHub Actions, every 15 minutes) places due calls and the one retry, and sends the
    daily WhatsApp message to households that chose it."""
    return {**calls.run_due(store, call_provider(), _callback_url()), "whatsapp": wa.run_due(store, calls.dhaka_now())}


@app.post("/calls/webhook/{name}", include_in_schema=False, dependencies=[Depends(limit_writes)], response_model=None)
async def calls_webhook(name: str, request: Request, seq: int = 0, store: Store = Depends(get_store)) -> dict | Response:
    """Provider callbacks. Signature checked first; unknown calls are refused; `seq` (sent back in the
    callback URL) makes repeated deliveries harmless."""
    prov = call_provider()
    if name != prov.name or prov.name == "simulator":
        raise HTTPException(404, "Unknown call provider")
    params = {k: str(v) for k, v in (await request.form()).items()}
    if not prov.verify_signature(str(request.url), params, dict(request.headers)):
        raise HTTPException(403, "Bad signature")
    ev = prov.parse_webhook(params)
    a = store.call_attempt_by_provider_id(ev.provider_call_id)
    if a is None:
        raise HTTPException(404, "Call not found")
    if ev.status in ("no-answer", "busy", "failed", "canceled") and a["status"] == "ringing":
        store.update_call_attempt(a["id"], status="no_answer" if ev.status != "failed" else "failed")
        return {"attempt_id": a["id"], "status": store.get_call_attempt(a["id"])["status"], "done": True}  # type: ignore[index]
    try:
        if a["status"] == "ringing":
            turn = calls.answer(store, a)
        else:
            turn = calls.press(store, a, ev.digits if ev.digits in ("1", "2", "9") else None, seq,
                               lambda p: _notify_emergency(p, "call_emergency"))
    except ValueError as e:
        raise HTTPException(409, str(e)) from None
    if prov.name == "twilio":  # Twilio reads the next part of the call as TwiML
        return Response(twilio_twiml(turn, _callback_url()), media_type="application/xml")
    return turn


@app.get("/voice/{name}")
def call_voice(name: str) -> Response:
    """ElevenLabs audio of one fixed call prompt (public: the phone provider fetches it). Nothing else."""
    sha = name.removesuffix(".mp3")
    if not name.endswith(".mp3") or sha not in tts.known_keys() or (data := tts.load(sha)) is None:
        raise HTTPException(404, "Not Found")
    return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=604800"})


# ---- Web Push reminders (Prompt 22, Stage E) ---------------------------------------------------------
class PushKeysIn(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class PushSubIn(BaseModel):
    endpoint: str = Field(max_length=1000, pattern=r"^https://")
    keys: PushKeysIn

    @field_validator("endpoint")
    @classmethod
    def _push_service(cls, v: str) -> str:
        if not push.allowed_endpoint(v):
            raise ValueError("not a browser push service")
        return v


class PushEndpointIn(BaseModel):
    endpoint: str = Field(max_length=1000)


class PushTakenIn(BaseModel):
    pid: int
    slot: Literal["morning", "noon", "night"]
    day: date
    token: str = Field(max_length=100)


@app.get("/push/key")
def push_key() -> dict:
    """The VAPID public key the browser subscribes with; 404 when reminders are off."""
    if not push.configured():
        raise HTTPException(404, "Push reminders are off on this server")
    return {"key": _env("VAPID_PUBLIC_KEY")}


@app.post("/patients/{pid}/push", status_code=201, dependencies=[Depends(family_access), Depends(limit_writes)])
def push_subscribe(pid: int, body: PushSubIn, request: Request, store: Store = Depends(get_store)) -> dict:
    """This device gets the household's medicine-time reminders (no medicine named in them)."""
    _patient_or_404(store, pid)
    if not push.configured():
        raise HTTPException(503, "Push reminders are off on this server")
    user = accounts.session_user(store, request.cookies.get(accounts.COOKIE))
    store.push_add(pid, body.endpoint, body.keys.p256dh, body.keys.auth, user_id=user["id"] if user else None)
    return {"subscribed": True}


@app.delete("/patients/{pid}/push", status_code=204, dependencies=[Depends(family_access), Depends(limit_writes)])
def push_unsubscribe(pid: int, body: PushEndpointIn, store: Store = Depends(get_store)) -> Response:
    store.push_remove(body.endpoint, pid)
    return Response(status_code=204)


@app.post("/push/taken", dependencies=[Depends(limit_writes)])
def push_taken(body: PushTakenIn, store: Store = Depends(get_store)) -> dict:
    """"Mark taken" on a reminder. The token is signed for this household, slot and day only."""
    if not push.valid(body.token, body.pid, body.slot, body.day.isoformat()):
        raise HTTPException(403, "This reminder link is not valid")
    _patient_or_404(store, body.pid)
    return {"recorded": push.mark_taken(store, body.pid, body.slot, body.day.isoformat())}


@app.get("/patients/{pid}/calls", dependencies=[Depends(require_reviewer)])
def call_history(pid: int, store: Store = Depends(get_store)) -> dict:
    """Reviewer only: recent check-in calls and the answer rate (95% Wilson interval)."""
    _patient_or_404(store, pid)
    return calls.history(store, pid)


# ---- daily WhatsApp check-in (app/whatsapp_checkin) ----------------------------------------------

class WaReplyIn(BaseModel):
    button: str = Field(min_length=1, max_length=80)


class WaTextIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)


def _wa_view(c: dict) -> dict:
    return {k: c[k] for k in ("id", "status", "state", "provider", "answers", "transcript")}


@app.post("/patients/{pid}/whatsapp/test", status_code=201, dependencies=[Depends(family_access), Depends(limit_writes)])
def whatsapp_test(pid: int, store: Store = Depends(get_store)) -> dict:
    """"Send now (test)". The simulator has no limits; a real message respects quiet hours and two a day."""
    _patient_or_404(store, pid)
    sch = store.get_call_schedule(pid)
    if not (sch and sch["active"] and sch.get("channel") == "whatsapp"):
        raise HTTPException(409, "Turn on the daily WhatsApp message first / আগে দৈনিক হোয়াটসঅ্যাপ মেসেজ চালু করুন")
    if not calls.approved_slots(store, pid):
        raise HTTPException(409, "The pharmacist has not approved medicine times yet / ফার্মাসিস্ট এখনো সময় ঠিক করেননি")
    now_ = calls.dhaka_now()
    if wa.real():
        if calls.quiet(now_):
            raise HTTPException(409, "No messages between 21:00 and 08:00 / রাত ৯টা থেকে সকাল ৮টা পর্যন্ত মেসেজ নয়")
        if len(store.list_checkins(pid, day=now_.date().isoformat())) >= 2:
            raise HTTPException(429, "Daily limit reached / আজকের সীমা শেষ")
    for c in store.list_checkins(pid, day=now_.date().isoformat()):  # one conversation at a time
        if c["status"] in wa.OPEN:
            store.update_checkin(c["id"], status="no_reply")
    try:
        return _wa_view(wa.start(store, pid, now_))
    except ValueError:
        raise HTTPException(422, "A WhatsApp number is needed / হোয়াটসঅ্যাপ নম্বর দরকার") from None


@app.get("/patients/{pid}/whatsapp/current", dependencies=[Depends(family_access)])
def whatsapp_current(pid: int, store: Store = Depends(get_store)) -> dict | None:
    _patient_or_404(store, pid)
    today = store.list_checkins(pid, day=calls.dhaka_now().date().isoformat())
    return _wa_view(today[-1]) if today else None


def _sim_checkin(cid: int, store: Store, request: Request, x_family_key: str | None, x_reviewer_token: str | None) -> dict:
    c = store.get_checkin(cid)
    if c is None or c["provider"] != "simulator":
        raise HTTPException(404, "Check-in not found")
    try:
        _family_check(store, c["patient_id"], request.cookies, x_family_key, x_reviewer_token, writing=True)
    except HTTPException:
        raise HTTPException(404, "Check-in not found") from None
    return c


@app.post("/whatsapp/sim/{cid}/reply", dependencies=[Depends(limit_writes)])
def whatsapp_sim_reply(cid: int, body: WaReplyIn, request: Request, x_family_key: str | None = Header(default=None),
                       x_reviewer_token: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    c = _sim_checkin(cid, store, request, x_family_key, x_reviewer_token)
    return _wa_view(wa.reply(store, c, body.button, lambda p: _notify_emergency(p, "whatsapp_emergency")))


@app.post("/whatsapp/sim/{cid}/text", dependencies=[Depends(limit_writes)])
def whatsapp_sim_text(cid: int, body: WaTextIn, request: Request, x_family_key: str | None = Header(default=None),
                      x_reviewer_token: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    c = _sim_checkin(cid, store, request, x_family_key, x_reviewer_token)
    return _wa_view(wa.typed(store, c, body.text, lambda p: _notify_emergency(p, "whatsapp_emergency")))


@app.get("/whatsapp/webhook", include_in_schema=False)
def whatsapp_verify(request: Request):
    """Meta's subscription check: echo hub.challenge when hub.verify_token matches WHATSAPP_VERIFY_TOKEN."""
    from fastapi.responses import PlainTextResponse

    q = request.query_params
    if not wa_cloud.verify_subscription(q.get("hub.mode"), q.get("hub.verify_token")):
        raise HTTPException(403, "Verification failed")
    return PlainTextResponse(q.get("hub.challenge", ""))


@app.post("/whatsapp/webhook", include_in_schema=False, dependencies=[Depends(limit_writes)])
async def whatsapp_webhook(request: Request, store: Store = Depends(get_store)) -> dict:
    """Taps and messages from WhatsApp. The X-Hub-Signature-256 HMAC is checked over the raw body first."""
    import json

    raw = await request.body()
    if not wa_cloud.verify_signature(raw, request.headers.get("x-hub-signature-256")):
        raise HTTPException(403, "Bad signature")
    try:
        body = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Bad JSON") from None
    return {"handled": wa.handle_webhook(store, body, lambda p: _notify_emergency(p, "whatsapp_emergency"))}


# ---- accounts and families (Prompt 20, Stage B; app/accounts.py) ----------------------------------
app.include_router(accounts.make_router(get_store, limit_auth, limit_writes, demo_mode))
app.include_router(admin.make_router(get_store, require_admin, limit_auth))
app.include_router(library.make_router(get_store, _reviewer_from, limit_writes))
app.include_router(check.make_router(get_store, require_admin))


# ---- keep the free server awake and run due work on a schedule (Prompt 21; docs/KEEP_AWAKE.md) -----------
@app.api_route("/ping", methods=["GET", "HEAD"], include_in_schema=False)
def ping() -> JSONResponse:
    """Instant: no database, no AI, no files. A pinger calls it every few minutes so the free server never sleeps."""
    return JSONResponse({"ok": True, "t": datetime.now(timezone.utc).isoformat(timespec="seconds")},
                        headers={"Cache-Control": "no-store"})


@app.get("/ping/db", include_in_schema=False)
def ping_db(store: Store = Depends(get_store)) -> dict:
    """One trivial query, once a day: a free Supabase project pauses after a week without activity."""
    store._all("SELECT 1 AS one")
    return {"ok": True, "db": "postgres" if store.pg else "sqlite"}


def _due_tasks(store: Store) -> list[tuple[str, Callable[[], dict]]]:
    """Every job that is due on a tick, in order. Each is idempotent. Reminders and missed-dose checks join this
    list in Prompt 20 Stages E and F."""
    return [
        ("call_audio", lambda: tts.ensure_all()),
        ("calls", lambda: calls.run_due(store, call_provider(), _callback_url())),
        ("push", lambda: push.run_due(store, calls.dhaka_now())),
        ("missed", lambda: missed.run_due(store, calls.dhaka_now())),
        ("whatsapp", lambda: wa.run_due(store, calls.dhaka_now())),
        ("weekly_email", lambda: weekly_if_due(store)),
        ("email_queue", lambda: notify.flush_queue(store)),
    ]


@app.post("/jobs/tick", include_in_schema=False)
def jobs_tick(x_tick_secret: str | None = Header(default=None), store: Store = Depends(get_store)) -> dict:
    """Runs all due work within ~20 s (free cron services stop waiting at 30). Needs X-Tick-Secret = TICK_SECRET;
    a wrong one is 'not found', so the route cannot be probed. Answers ids and counts only, never names."""
    expected = _env("TICK_SECRET")
    if not expected:
        raise HTTPException(503, "TICK_SECRET is not configured on the server")
    if not _same(x_tick_secret, expected):
        raise HTTPException(404, "Not Found")
    if not jobs.acquire(store, "tick"):
        return {"ran": [], "skipped": ["busy"], "took_ms": 0}
    try:
        return jobs.run(_due_tasks(store))
    finally:
        jobs.release(store, "tick")


# ---- an admin moves a finding to the other team (Prompt 20, Stage C) --------------------------------------
class ReassignIn(BaseModel):
    routed_to: Literal["doctor", "pharmacist"]
    reason: str = Field(min_length=3, max_length=500)


@app.post("/admin/flags/{flag_id}/reassign")
def reassign_flag(flag_id: int, body: ReassignIn, admin_user: dict = Depends(require_admin),
                  store: Store = Depends(get_store)) -> dict:
    """The reason goes into the finding's review history, next to the decisions, so the move is on record."""
    f = store.get_flag(flag_id)
    if f is None:
        raise HTTPException(404, "Flag not found")
    store._many([
        ("UPDATE flags SET routed_to = ? WHERE id = ?", (body.routed_to, flag_id)),
        ("INSERT INTO reviews (flag_id, status, reviewer, note, created_at) VALUES (?, 'reassigned', 'Admin', ?, ?)",
         (flag_id, f"{f.routed_to} -> {body.routed_to}: {body.reason.strip()}", now())),
    ])
    store.audit(admin_user["email"], "flag.reassign", f"flag:{flag_id}",
                {"from": f.routed_to, "to": body.routed_to, "reason": body.reason.strip()})
    return {"id": flag_id, "routed_to": body.routed_to}


api_docs.install(app, demo_mode)  # last: it describes every route above
