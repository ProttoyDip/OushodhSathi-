"""Stage D: the team's medicine library. "What it's for" text (generic_info) and pack photos (medicine_image) are
written by the admin or a pharmacist and reach families only once approved: text by a pharmacist, photos by a
pharmacist or the admin. Nothing is scraped. Photos are stored as WebP of 200 KB or less, in Supabase Storage when
SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are set, otherwise in the database row."""
from __future__ import annotations

import base64
import csv
import json
import os
import re
import uuid
from datetime import date
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Callable

import httpx
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Request, Response, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field, field_validator

from . import accounts
from .brands import normalise
from .store import Store

MAX_BYTES = 200 * 1024
MAX_SIDE = 800  # pack photos are shown small; this keeps every WebP well under the limit
BUCKET = "medicine-images"
DATA_PREFIX = "data:image/webp;base64,"
DB_PHOTO_CAP = 500  # while photos live in the database: the free Postgres is 500 MB
BRANDS_FULL = Path(__file__).resolve().parent.parent / "data" / "brands_full.csv"
# short forms seen on Bangladeshi packs and prescriptions; strength is never part of the key
ABBREVIATIONS = {"ext": "extend", "extn": "extend", "xtnd": "extend", "extnd": "extend", "frt": "forte",
                 "fort": "forte", "pls": "plus", "mx": "max"}
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")


def photo_key(name: str) -> str:
    """"Napa Ext." == "NAPA-EXTEND" == "napa extend 665 mg": lowercase, no punctuation, strength and form words
    dropped (brands.normalise), single spaces, common short forms written out."""
    words = normalise((name or "").replace("+", " plus ")).split()
    return " ".join(ABBREVIATIONS.get(w, w) for w in words)


def norm_strength(s: str | None) -> str:
    return re.sub(r"\s+", "", (s or "").translate(_BN_DIGITS).lower())


@lru_cache(maxsize=1)
def _brand_ids() -> dict[str, str]:
    """photo key -> the brand as registered in brands_full.csv (names there are unique, so the name is the id)."""
    if not BRANDS_FULL.exists():
        return {}
    with BRANDS_FULL.open(encoding="utf-8", newline="") as f:
        return {photo_key(r["brand"]): r["brand"].strip() for r in csv.DictReader(f) if r.get("brand")}


def brand_id(name: str) -> str | None:
    """Exact key match only: a fuzzy match can pick the wrong brand ("napa ext" is not Napa Extra)."""
    return _brand_ids().get(photo_key(name))


def match_image(store: Store, brand: str, strength: str | None) -> int | None:
    """The approved photo for this brand AND strength, or none. A medicine whose strength was not read gets no
    photo: another strength's pack would be a wrong photo."""
    s = norm_strength(strength)
    if not s or not brand:
        return None
    key, bid = photo_key(brand), brand_id(brand)
    for img in store.approved_images():
        if norm_strength(img["strength"]) != s:
            continue
        keys = {img["brand_key"], *(photo_key(a) for a in json.loads(img["aliases"] or "[]"))}
        if key in keys or (bid is not None and img["brand_id"] == bid):
            return img["id"]
    return None


class AliasesIn(BaseModel):
    aliases: list[str] = Field(max_length=20)


class GenericInfoIn(BaseModel):
    used_for_bn: str = Field(min_length=1, max_length=400)
    used_for_en: str = Field(min_length=1, max_length=400)
    source_url: str = Field(min_length=8, max_length=500)
    review_by: date | None = None

    @field_validator("source_url")
    @classmethod
    def _https(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise ValueError("The source must be an https:// link")
        return v


def to_webp(raw: bytes) -> bytes:
    """Decode (so a renamed PDF or a broken file is refused), drop EXIF and everything else, re-encode as WebP."""
    try:
        with Image.open(BytesIO(raw)) as img:
            if img.format not in ("PNG", "JPEG", "WEBP"):
                raise HTTPException(415, "Send a PNG, JPEG or WebP photo")
            if img.width * img.height > 40_000_000:
                raise HTTPException(413, "This photo is too large")
            img = img.convert("RGB")
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            for quality in (80, 60, 40):
                buf = BytesIO()
                img.save(buf, "WEBP", quality=quality)
                if buf.tell() <= MAX_BYTES:
                    return buf.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(415, "This file is not a photo") from exc
    raise HTTPException(413, "This photo is still over 200 KB")


def _supabase() -> tuple[str, str] | None:
    url, key = os.getenv("SUPABASE_URL", "").rstrip("/"), os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    return (url, key) if url and key else None


def save(webp: bytes) -> str:
    sb = _supabase()
    if sb is None:
        return DATA_PREFIX + base64.b64encode(webp).decode()
    url, key = sb
    path = f"{uuid.uuid4().hex}.webp"
    r = httpx.post(f"{url}/storage/v1/object/{BUCKET}/{path}", content=webp, timeout=20,
                   headers={"Authorization": f"Bearer {key}", "Content-Type": "image/webp"})
    if r.status_code >= 300:
        raise HTTPException(502, "Photo storage is not answering. Try again later.")
    return f"supabase:{path}"


def load(file: str) -> bytes | None:
    if file.startswith(DATA_PREFIX):
        return base64.b64decode(file[len(DATA_PREFIX):])
    sb = _supabase()
    if not file.startswith("supabase:") or sb is None:
        return None
    url, key = sb  # the bucket stays private; the API fetches the bytes, so the page's CSP needs no new host
    try:
        r = httpx.get(f"{url}/storage/v1/object/authenticated/{BUCKET}/{file[9:]}", timeout=20,
                      headers={"Authorization": f"Bearer {key}"})
    except httpx.HTTPError:
        return None
    return r.content if r.status_code == 200 else None


def make_router(get_store: Callable[[], Store], reviewer_from: Callable, limit_writes: Callable) -> APIRouter:
    r = APIRouter()

    def editor(request: Request, x_reviewer_token: str | None = Header(default=None),
               store: Store = Depends(get_store)) -> tuple[str, str]:
        """(name for the audit log, "pharmacist" | "admin"). Doctors and families are refused."""
        rev = reviewer_from(x_reviewer_token, request.cookies, store)
        if rev is not None:
            if rev.role != "pharmacist":
                raise HTTPException(403, "Only a pharmacist or the admin can change the library")
            return rev.name, "pharmacist"
        user = accounts.session_user(store, request.cookies.get(accounts.COOKIE))
        if user is None:
            raise HTTPException(401, "Please sign in")
        if user["role"] != "admin":
            raise HTTPException(403, "Only a pharmacist or the admin can change the library")
        return user["email"], "admin"

    @r.get("/library")
    def library(_: tuple = Depends(editor), store: Store = Depends(get_store)):
        return store.library()

    @r.put("/library/generic-info/{generic}", dependencies=[Depends(limit_writes)])
    def put_info(generic: str, body: GenericInfoIn, who: tuple = Depends(editor), store: Store = Depends(get_store)):
        g = generic.strip().lower()
        fields = body.model_dump()
        fields["review_by"] = body.review_by.isoformat() if body.review_by else None
        store.generic_info_put(g, fields, who[0])
        store.audit(who[0], "generic_info.write", f"generic:{g}", {"source_url": body.source_url})
        return {"generic": g, "approved": False}

    @r.post("/library/generic-info/{generic}/approve", dependencies=[Depends(limit_writes)])
    def approve_info(generic: str, who: tuple = Depends(editor), store: Store = Depends(get_store)):
        if who[1] != "pharmacist":
            raise HTTPException(403, "Only a pharmacist approves what a medicine is for")
        g = generic.strip().lower()
        if not store.generic_info_approve(g, who[0]):
            raise HTTPException(404, "No text for this generic yet")
        store.audit(who[0], "generic_info.approve", f"generic:{g}")
        return {"generic": g, "approved": True}

    @r.post("/library/images", status_code=201, dependencies=[Depends(limit_writes)])
    async def upload(file: UploadFile = File(...), brand: str = Form(min_length=1, max_length=80),
                     strength: str = Form(min_length=1, max_length=40),
                     source: str = Form(min_length=3, max_length=200), licence: str = Form(min_length=3, max_length=200),
                     who: tuple = Depends(editor), store: Store = Depends(get_store)):
        if _supabase() is None and store.photo_usage()["photos"] >= DB_PHOTO_CAP:
            raise HTTPException(507, f"The library holds {DB_PHOTO_CAP} photos while they are kept in the database. "
                                     "Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY to add more.")
        raw = await file.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise HTTPException(413, "Photos must be 200 KB or less")
        stored = save(to_webp(raw))
        b = brand.strip()
        iid = store.image_add(b, stored, source.strip(), licence.strip(), who[0], brand_key=photo_key(b),
                              brand_id=brand_id(b), strength=strength.strip())
        store.audit(who[0], "medicine_image.upload", f"medicine_image:{iid}", {"brand": b, "strength": strength.strip()})
        return {"id": iid, "approved": False}

    @r.put("/library/images/{iid}/aliases", dependencies=[Depends(limit_writes)])
    def aliases(iid: int, body: AliasesIn, who: tuple = Depends(editor), store: Store = Depends(get_store)):
        """Other names this pack is known by. They decide which families see the photo, so a pharmacist edits them."""
        if who[1] != "pharmacist":
            raise HTTPException(403, "Only a pharmacist edits the names a photo is matched by")
        clean = list(dict.fromkeys(a.strip()[:80] for a in body.aliases if a.strip()))
        if not store.image_set_aliases(iid, clean):
            raise HTTPException(404, "Photo not found")
        store.audit(who[0], "medicine_image.aliases", f"medicine_image:{iid}", {"aliases": clean})
        return {"id": iid, "aliases": clean}

    @r.get("/library/usage")
    def usage(_: tuple = Depends(editor), store: Store = Depends(get_store)):
        u = store.photo_usage()
        return {"photos": u["photos"], "bytes": u["chars"] * 3 // 4,  # base64 text -> bytes, roughly
                "cap": None if _supabase() else DB_PHOTO_CAP, "storage": "supabase" if _supabase() else "database"}

    @r.post("/library/images/{iid}/approve", dependencies=[Depends(limit_writes)])
    def approve_image(iid: int, who: tuple = Depends(editor), store: Store = Depends(get_store)):
        if not store.image_approve(iid, who[0]):
            raise HTTPException(404, "Photo not found")
        store.audit(who[0], "medicine_image.approve", f"medicine_image:{iid}")
        return {"id": iid, "approved": True}

    @r.get("/medicine-images/{iid}")
    def image(iid: int, store: Store = Depends(get_store)):
        row = store.image_get(iid)
        data = load(row["file"]) if row and row["approved_by"] else None
        if data is None:
            raise HTTPException(404, "No photo")
        return Response(data, media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"})

    @r.get("/library/images/{iid}")
    def preview(iid: int, _: tuple = Depends(editor), store: Store = Depends(get_store)):
        """The team sees a photo before approving it; families never do."""
        row = store.image_get(iid)
        data = load(row["file"]) if row else None
        if data is None:
            raise HTTPException(404, "No photo")
        return Response(data, media_type="image/webp", headers={"Cache-Control": "private, no-store"})

    return r
