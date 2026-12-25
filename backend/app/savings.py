"""Same medicine, lower price: other brands of the SAME generic(s), strength, form and release type (switch SAVINGS).

Never switches anything. The family sees a brand only after the pharmacist ticked it (savings_approval), with a
question they can send and a fixed notice. A field missing on either side, or no price, means no suggestion.
Prices are demo reference prices from brands_seed.csv ("verify MRP"), not live MRPs.
"""
from __future__ import annotations

import re

from .check import PRICE_AS_OF
from .models import MedicineItem
from .refills import counts
from .tables import BrandRow, load_brands

NOTICE_BN = "আপনার ফার্মাসিস্ট বা ডাক্তারকে জিজ্ঞেস করুন — ডাক্তার বা ফার্মাসিস্টের অনুমোদন ছাড়া ব্র্যান্ড পরিবর্তন করবেন না।"
NOTICE_EN = "Ask your pharmacist or doctor — do not change the brand without their approval."
DAYS_PER_MONTH = 30
DAYS_PER_YEAR = 365


def norm_strength(s: str | None) -> str:
    """'500 mg' == '500mg' == '500 MG'; '5 mg + 25 mg' keeps its parts in order."""
    return re.sub(r"\s+", "", (s or "").lower())


def _ingredients(generic: str | None) -> tuple[str, ...]:
    return tuple(sorted(g.strip().lower() for g in (generic or "").split("+") if g.strip()))


_RELEASE = re.compile(r"\b(SR|ER|XR|MR|CR|XL|LA|DR|EC|PR|TR|retard|sustained|extended|modified|controlled|delayed)\b", re.I)


def _marker(*texts: str | None) -> str:
    """The release type written in a name, strength or form ("50 mg SR"), or ""."""
    m = _RELEASE.search(" ".join(t or "" for t in texts))
    return m.group(1).upper() if m else ""


def release_of(row: BrandRow) -> str:
    """The row's release type, or "" when it is unknown or its name says something else."""
    marker, listed = _marker(row.brand, row.strength, row.form), row.release.upper()
    return listed if listed and (marker or "PLAIN") == listed else ""


def same_product(row: BrandRow, generics: tuple[str, ...], strength: str, form: str, release: str) -> bool:
    return bool(generics and strength and form and release) and (
        _ingredients(row.generic) == generics and norm_strength(row.strength) == strength
        and row.form == form and release_of(row) == release)


def basis(row: dict) -> str:
    """What the pharmacist's tick is about. If the pack or the suggestion changes, the tick no longer counts."""
    return "|".join((row["brand"], norm_strength(row["strength"]), row["form"], row["alternative"]["brand"])).lower()


def find_savings(items: list[MedicineItem], duplicate_ids: set[int]) -> dict:
    """`duplicate_ids`: items in an open duplicate finding. Those wait for the reviewer's
    decision first, so no price suggestion is made for them."""
    table = load_brands()
    rows = []
    for it in items:
        if not counts(it) or it.id in duplicate_ids or not it.schedule_approved_at or not it.doses_per_day:
            continue
        own = table.get(it.brand.lower())
        if own is None or own.mrp_bdt is None:
            continue
        generics = _ingredients(it.generic or own.generic)
        strength, form, release = norm_strength(it.strength), (it.form or "").lower(), release_of(own)
        if (_marker(it.brand, it.strength, it.form) or "PLAIN") != release or not same_product(own, generics, strength, form, release):
            continue  # this pack's reference price is for another strength, form or release type
        cheaper = [r for r in table.values()
                   if r.brand.lower() != own.brand.lower() and r.mrp_bdt is not None and r.mrp_bdt < own.mrp_bdt
                   and same_product(r, generics, strength, form, release)]
        if not cheaper:
            continue
        best = min(cheaper, key=lambda r: (r.mrp_bdt, r.brand))
        per_day = it.doses_per_day * max(it.per_dose, 1)
        diff = own.mrp_bdt - best.mrp_bdt
        rows.append({
            "item_id": it.id, "brand": it.brand, "generic": it.generic or own.generic, "strength": it.strength or own.strength,
            "form": form, "tablets_per_day": per_day, "current_mrp_bdt": own.mrp_bdt,
            "alternative": {"brand": best.brand, "mrp_bdt": best.mrp_bdt, "pack_source": best.pack_source},
            "monthly_bdt": round(diff * per_day * DAYS_PER_MONTH),
            "yearly_bdt": round(diff * per_day * DAYS_PER_YEAR),
        })
    rows.sort(key=lambda r: -r["yearly_bdt"])
    return {
        "items": rows,
        "total_monthly_bdt": sum(r["monthly_bdt"] for r in rows),
        "total_yearly_bdt": sum(r["yearly_bdt"] for r in rows),
        "notice_bn": NOTICE_BN, "notice_en": NOTICE_EN,
        "price_as_of": PRICE_AS_OF,
        "price_note": "Demo reference prices — verify MRP with the pharmacy",
    }
