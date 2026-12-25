"""The public pack check at /check (Prompt 22 Stage G).

Anyone can type what is printed on a pack, or send one photo, and see how it compares with the records this app
holds. Each check says what it compared, its source and how current that source is:

- register: is the brand in the brand list (Medicinal Products in Bangladesh, Mendeley Data, plus the seed)?
- maker: does the maker printed on the pack match the maker registered for that brand?
- expiry: is the printed month already past?
- recall: is there a recall alert for this brand (and batch), entered by the admin from a DGDA notice?
- price: is the price per tablet well above the app's reference price (a demo reference, not a live MRP)?
- qr: does a QR code point to dgda.gov.bd or somewhere else?
- checklist: the buyer's own answers (seal, print, spelling, expiry and price printed).

Three levels: matches_records, ask_pharmacist, do_not_use. The app never calls a pack fake or genuine
(AGENTS.md): matching records is not proof, and a gap in our data is not proof of anything either.

Limits, counted in the database (rate_counter): typed 60 an hour per IP; photos 3 a day anonymous and 20 signed
in; PUBLIC_CHECK_DAILY_BUDGET photo reads a day in all (150). The same photo within 24 h is answered from the
cache by its perceptual hash, without calling a model. Turnstile guards both forms when TURNSTILE_SECRET_KEY is
set. Photos are read in memory and never stored; reports keep no IP, account or email.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from . import accounts, features, qr_verify
from .models import MedicineItemIn
from .ratelimit import client_ip
from .store import Store
from .tables import load_brands

log = logging.getLogger("oushodh")

TYPED_PER_HOUR = 60
PHOTOS_ANONYMOUS = 3
PHOTOS_SIGNED_IN = 20
REPORTS_PER_DAY = 10
CACHE_HOURS = 24
DAY, HOUR = 86400, 3600
MAX_PHOTO_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 40_000_000  # a 40 MP phone photo is the largest real pack picture
BRANDS_FULL = Path(__file__).resolve().parent.parent / "data" / "brands_full.csv"

REGISTER_SOURCE = "Medicinal Products in Bangladesh (Mendeley Data, doi:10.17632/zhtvkny53n.1)"
REGISTER_AS_OF = "2026-11-20"      # when this copy was added to the app
PRICE_SOURCE = "Demo reference price in this app (brands_seed.csv), not a live MRP"
PRICE_AS_OF = "2026-11-14"
RECALL_SOURCE = "OushodhSathi recall list, entered from DGDA notices"
PRICE_MARGIN = 1.10                # more than 10% above the reference raises a question
DGDA_HOST = "dgda.gov.bd"
CHECKLIST = ("seal_intact", "print_clear", "spelling_ok", "expiry_printed", "price_printed")


def daily_budget() -> int:
    try:
        return max(0, int(os.getenv("PUBLIC_CHECK_DAILY_BUDGET") or 150))
    except ValueError:
        return 150


# ---- the records ---------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _makers() -> dict[str, str]:
    """brand (lowercase) -> registered maker, from brands_full.csv (the seed has no makers)."""
    if not BRANDS_FULL.exists():
        return {}
    with BRANDS_FULL.open(encoding="utf-8", newline="") as f:
        return {r["brand"].strip().lower(): r["manufacturer"].strip() for r in csv.DictReader(f) if r.get("manufacturer")}


_MAKER_NOISE = {"ltd", "limited", "plc", "pharmaceuticals", "pharmaceutical", "pharma", "laboratories", "labs",
                "lab", "industries", "company", "co", "bangladesh", "bd", "the", "and"}


def _maker_words(s: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", s.lower())) - _MAKER_NOISE


def same_maker(printed: str, registered: str) -> bool:
    a, b = _maker_words(printed), _maker_words(registered)
    return bool(a and b) and (a <= b or b <= a)


def reference_price(brand: str) -> float | None:
    row = load_brands().get(brand.strip().lower())
    return row.mrp_bdt if row else None


def _today() -> str:
    return date.today().isoformat()


# ---- the checks ------------------------------------------------------------------------------------

def evaluate(store: Store, brand: str, maker: str | None = None, expiry: str | None = None, batch: str | None = None,
             price_per_unit: float | None = None, qr_text: str | None = None,
             checklist: dict[str, bool] | None = None) -> dict:
    key = brand.strip().lower()
    checks: list[dict] = []

    def add(name: str, status: str, source: str, as_of: str, **extra) -> None:
        checks.append({"key": name, "status": status, "source": source, "as_of": as_of, **extra})

    add("register", "match" if key in load_brands() or key in _makers() else "not_found", REGISTER_SOURCE, REGISTER_AS_OF)
    if maker and maker.strip():
        registered = _makers().get(key)
        status = "unknown" if not registered else "match" if same_maker(maker, registered) else "mismatch"
        add("maker", status, REGISTER_SOURCE, REGISTER_AS_OF, registered=registered)
    if expiry:
        add("expiry", "expired" if expiry < date.today().isoformat()[:7] else "in_date", "printed_on_pack", _today())
    hits = [r for r in store.recalls(brand)
            if not r["batch"] or (batch and r["batch"].strip().lower() == batch.strip().lower())]
    if hits:
        add("recall", "recalled", hits[0]["source_url"], hits[0]["issued_on"], reason=hits[0]["reason"])
    else:
        latest = store.recalls()
        add("recall", "none_found", RECALL_SOURCE, latest[0]["issued_on"] if latest else _today())
    if price_per_unit is not None:
        ref = reference_price(brand)
        status = "no_reference" if ref is None else "above_reference" if price_per_unit > ref * PRICE_MARGIN else "within_reference"
        add("price", status, PRICE_SOURCE, PRICE_AS_OF, reference=ref)
    if qr_text and qr_text.strip():
        u = urlparse(qr_text.strip())
        host = (u.hostname or "").lower()
        official = host == DGDA_HOST or host.endswith("." + DGDA_HOST) or qr_verify.listed(qr_text.strip(), store.official_domains())
        status = ("not_a_link" if u.scheme not in ("http", "https") or not host
                  else "match" if official else "elsewhere")
        add("qr", status, "qr_code", _today(), host=host or None)
    if checklist:
        concerns = sorted(k for k, v in checklist.items() if v is False)
        add("checklist", "concern" if concerns else "ok", "your_answers", _today(), concerns=concerns)

    st = {c["key"]: c["status"] for c in checks}
    if "recalled" in st.values() or st.get("expiry") == "expired" or st.get("maker") == "mismatch":
        level = "do_not_use"
    elif (st["register"] == "not_found" or st.get("price") == "above_reference" or st.get("qr") == "elsewhere"
          or st.get("checklist") == "concern"):
        level = "ask_pharmacist"
    else:
        level = "matches_records"
    return {"level": level, "checks": checks, "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


# ---- Turnstile, callers, photos ---------------------------------------------------------------------

def _siteverify(token: str, ip: str) -> bool:
    """https://developers.cloudflare.com/turnstile/get-started/server-side-validation/"""
    try:
        r = httpx.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                       data={"secret": os.getenv("TURNSTILE_SECRET_KEY", "").strip(), "response": token, "remoteip": ip},
                       timeout=10)
        return r.json().get("success") is True
    except (httpx.HTTPError, ValueError):
        return False


def _turnstile(token: str | None, ip: str) -> None:
    if not os.getenv("TURNSTILE_SECRET_KEY", "").strip():
        return  # off until the admin sets the keys
    if not token or not _siteverify(token, ip):
        raise HTTPException(403, "Please complete the check that you are a person")


def _user_id(store: Store, request: Request) -> int | None:
    user = accounts.session_user(store, request.cookies.get(accounts.COOKIE))
    return user["id"] if user else None


def phash(data: bytes) -> str:
    """dHash (9x8 grey, neighbour differences): the same photo, re-sent or re-compressed, gives the same 64 bits.
    shortcut: exact hash match only, not a Hamming-distance search; widen if near-duplicates slip through."""
    from PIL import Image
    img = Image.open(io.BytesIO(data))  # reads the header only
    if img.width * img.height > MAX_PIXELS:  # a few kB can declare a size that fills the server's memory
        raise ValueError("too many pixels")
    img.draft("RGB", (64, 64))  # JPEG decodes at reduced size; no-op for other formats
    img = img.convert("L").resize((9, 8))
    px = img.tobytes()
    bits = "".join("1" if px[r * 9 + c] > px[r * 9 + c + 1] else "0" for r in range(8) for c in range(8))
    return f"{int(bits, 2):016x}"


async def _read_photo(data: bytes, store: Store) -> MedicineItemIn | None:
    from .agent import read_shelf
    outcome = await read_shelf([data], store=store)
    return outcome.items[0].item if outcome.items else None


# ---- routes -------------------------------------------------------------------------------------------

class TypedIn(BaseModel):
    brand: str = Field(min_length=1, max_length=80)
    maker: str | None = Field(default=None, max_length=120)
    expiry: str | None = Field(default=None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    batch: str | None = Field(default=None, max_length=40)
    price_per_unit: float | None = Field(default=None, gt=0, le=100000)
    qr_text: str | None = Field(default=None, max_length=500)
    checklist: dict[Literal["seal_intact", "print_clear", "spelling_ok", "expiry_printed", "price_printed"], bool] = {}
    turnstile: str | None = Field(default=None, max_length=2048)


class QrIn(BaseModel):
    text: str = Field(min_length=1, max_length=2048)
    turnstile: str | None = Field(default=None, max_length=2048)


class DomainIn(BaseModel):
    domain: str = Field(max_length=253)
    name: str = Field(min_length=2, max_length=80)
    source_url: str = Field(max_length=500, pattern=r"^https://")
    checked_on: date


class ReportIn(BaseModel):
    brand: str = Field(min_length=1, max_length=80)
    maker: str | None = Field(default=None, max_length=120)
    batch: str | None = Field(default=None, max_length=40)
    expiry: str | None = Field(default=None, max_length=7)
    note: str = Field(default="", max_length=500)
    turnstile: str | None = Field(default=None, max_length=2048)


class RecallIn(BaseModel):
    brand: str = Field(min_length=1, max_length=80)
    batch: str | None = Field(default=None, max_length=40)
    maker: str | None = Field(default=None, max_length=120)
    reason: str = Field(min_length=3, max_length=300)
    source_url: str = Field(max_length=500, pattern=r"^https://")
    issued_on: date


def make_router(get_store: Callable, require_admin: Callable) -> APIRouter:
    r = APIRouter()

    @r.post("/check/typed")
    def check_typed(body: TypedIn, request: Request, store: Store = Depends(get_store)) -> dict:
        ip = client_ip(request)
        _turnstile(body.turnstile, ip)
        if not store.rate_hit(f"check_typed:{ip}", TYPED_PER_HOUR, HOUR):
            raise HTTPException(429, "Too many checks from here this hour; please try again later")
        store.rate_hit("check_typed_all", 10**9, DAY)
        return evaluate(store, body.brand, body.maker, body.expiry, body.batch, body.price_per_unit, body.qr_text,
                        body.checklist)

    @r.post("/check/qr")
    def check_qr(body: QrIn, request: Request, store: Store = Depends(get_store)) -> dict:
        """What the pack's QR code points to (app/qr_verify.py). Counts as one typed check."""
        if not features.on("QR_VERIFY"):
            raise HTTPException(404, "Not found")
        ip = client_ip(request)
        _turnstile(body.turnstile, ip)
        if not store.rate_hit(f"check_typed:{ip}", TYPED_PER_HOUR, HOUR):
            raise HTTPException(429, "Too many checks from here this hour; please try again later")
        store.rate_hit("check_typed_all", 10**9, DAY)
        return qr_verify.look(body.text, store.official_domains())

    @r.post("/check/photo")
    async def check_photo(request: Request, photo: UploadFile = File(...), turnstile: str | None = Form(None),
                          store: Store = Depends(get_store)) -> dict:
        ip = client_ip(request)
        _turnstile(turnstile, ip)
        uid = _user_id(store, request)
        who, limit = (f"user:{uid}", PHOTOS_SIGNED_IN) if uid else (f"ip:{ip}", PHOTOS_ANONYMOUS)
        if not store.rate_hit(f"check_photo:{who}", limit, DAY):
            raise HTTPException(429, f"Photo checks are limited to {limit} a day; you can still type what the pack says")
        data = await photo.read(MAX_PHOTO_BYTES + 1)
        try:
            if len(data) > MAX_PHOTO_BYTES:
                raise HTTPException(413, "The photo is too large (12 MB max)")
            try:
                h = phash(data)
            except Exception as e:  # noqa: BLE001 - not an image Pillow can open
                raise HTTPException(422, "That file is not a photo we can read") from e
            cached = store.cache_get(f"check_photo:{h}")
            if cached:
                c = json.loads(cached)
                if datetime.fromisoformat(c["at"]) > datetime.now(timezone.utc) - timedelta(hours=CACHE_HOURS):
                    return {**c["result"], "cached": True}
            if not store.rate_hit("check_budget", daily_budget(), DAY):
                raise HTTPException(429, "The daily budget for photo checks is used up; please type what the pack says")
            from .llm_router import NoProviderAvailable
            try:
                item = await _read_photo(data, store)
            except NoProviderAvailable as e:
                raise HTTPException(503, "Photo reading is not available right now; please type what the pack says") from e
        finally:
            del data  # never keep photos (AGENTS.md rule 6)
        if item is None or not item.brand:
            raise HTTPException(422, "No brand name could be read; please type what the pack says")
        result = {**evaluate(store, item.brand, expiry=item.expiry),
                  "read": {"brand": item.brand, "strength": item.strength, "expiry": item.expiry}}
        store.cache_set(f"check_photo:{h}", json.dumps({"at": datetime.now(timezone.utc).isoformat(), "result": result},
                                                       ensure_ascii=False))
        return {**result, "cached": False}

    @r.post("/check/report", status_code=201)
    def report_pack(body: ReportIn, request: Request, store: Store = Depends(get_store)) -> dict:
        ip = client_ip(request)
        _turnstile(body.turnstile, ip)
        if not store.rate_hit(f"check_report:{ip}", REPORTS_PER_DAY, DAY):
            raise HTTPException(429, "Too many reports from here today")
        store.pack_report_add(body.brand.strip(), body.maker, body.batch, body.expiry, body.note.strip())
        return {"reported": True}

    @r.get("/admin/recalls")
    def list_recalls(admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> list[dict]:
        return store.recalls()

    @r.post("/admin/recalls", status_code=201)
    def add_recall(body: RecallIn, admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        rid = store.recall_add(body.brand.strip(), body.batch, body.maker, body.reason.strip(), body.source_url,
                               body.issued_on.isoformat(), admin["email"])
        store.audit(admin["email"], "recall.add", f"recall:{rid}", {"brand": body.brand, "batch": body.batch})
        return {"id": rid}

    @r.get("/admin/domains")
    def list_domains(admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> list[dict]:
        return store.official_domains()

    @r.post("/admin/domains", status_code=201)
    def add_domain(body: DomainIn, admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        try:
            domain = qr_verify.clean_domain(body.domain)
        except ValueError as e:
            raise HTTPException(422, "Give one site's own domain, for example dgda.gov.bd") from e
        store.official_domain_put(domain, body.name.strip(), body.source_url, body.checked_on.isoformat(), admin["email"])
        store.audit(admin["email"], "domain.add", f"domain:{domain}", {"source_url": body.source_url})
        return {"domain": domain}

    @r.delete("/admin/domains/{domain}")
    def remove_domain(domain: str, admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        if not store.official_domain_remove(domain.lower()):
            raise HTTPException(404, "That domain is not on the list")
        store.audit(admin["email"], "domain.remove", f"domain:{domain.lower()}", {})
        return {"removed": domain.lower()}

    @r.get("/admin/check-usage")
    def check_usage(admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        """Today's public checks (UTC day) against the photo budget, and reports so far. Counts only."""
        return {"typed_today": store.rate_count("check_typed_all", DAY),
                "photos_today": store.rate_count("check_budget", DAY), "budget": daily_budget(),
                "reports": store.pack_report_count()}

    return r
