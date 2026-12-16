"""Bangla explanations for CONFIRMED flags only.

The LLM only rewords a finding the rules engine produced and a clinician confirmed.
Output is post-checked; anything that looks like dosing or an instruction to stop a
medicine is rejected in favour of a fixed template.
"""
from __future__ import annotations

import logging
import re

from . import prompts
from .llm.redact import _PHONE, redact_phones  # noqa: F401 - re-exported: the old import path keeps working
from .llm.chain import GuardFailure
from .llm.redact import redact as _redact  # noqa: F401 - re-exported
from .llm_router import NoProviderAvailable, Router
from .models import MedicineItem, StoredFlag
from .tables import load_generics_bn

log = logging.getLogger("oushodh.explain")

SAFETY_SENTENCE = "ডাক্তারের সাথে কথা না বলে কোনো ওষুধ বন্ধ বা পরিবর্তন করবেন না।"
# Only in EXPLAIN_CHAIN's last resort (no model answered), naming whoever reviewed the finding:
# "the pharmacist / the doctor will explain this". A doctor's finding is never sent on to the pharmacist.
PHARMACIST_EXPLAINS = "ফার্মাসিস্ট আপনাকে বিষয়টি বুঝিয়ে বলবেন।"
DOCTOR_EXPLAINS = "ডাক্তার আপনাকে বিষয়টি বুঝিয়ে বলবেন।"

# digits (Latin or Bangla) followed by a dose unit/count, or stop/skip instructions
_DOSE = re.compile(r"[0-9০-৯]+(?:[.,][0-9০-৯]+)?\s*(?:mg|ml|mcg|মিগ্রা|মিলিগ্রাম|মিলি|টি|টা|বার)", re.I)
_FORBIDDEN = ("বন্ধ করুন", "খাওয়া বাদ দিন", "খাবেন না", "বাদ দিন", "শুরু করুন", "বাড়িয়ে দিন", "কমিয়ে দিন")


def is_safe(text: str) -> bool:
    body = text.replace(SAFETY_SENTENCE, "")
    if _DOSE.search(body):
        return False
    return not any(w in body for w in _FORBIDDEN)


# A Bangla vowel sign or hasant must sit on a consonant. Free models sometimes emit
# broken sequences such as "আে" (a sign on a standalone vowel) that families would see.
_ORPHAN_SIGN = re.compile(
    "(?<![ক-হ়ড়ঢ়য়])[া-ৄেৈোৌ্]"
)
_BENGALI_LETTER = re.compile("[ঀ-৿]")
_LATIN_LETTER = re.compile("[A-Za-z]")


def is_good_bangla(text: str) -> bool:
    """Mostly Bangla, and no malformed vowel signs. Brand names may stay in Latin."""
    body = text.replace(SAFETY_SENTENCE, "")
    # "ো" and "ৌ" may be typed as two signs (ে + া / ে + ৗ): fold them first
    body = body.replace("ো", "ো").replace("ৌ", "ৌ")
    if _ORPHAN_SIGN.search(body):
        return False
    bn, latin = len(_BENGALI_LETTER.findall(body)), len(_LATIN_LETTER.findall(body))
    return bn > 0 and bn >= 3 * latin


def with_safety_sentence(text: str) -> str:
    text = text.strip()
    if not text.endswith(SAFETY_SENTENCE):
        text = text.replace(SAFETY_SENTENCE, "").strip()
        text = f"{text} {SAFETY_SENTENCE}".strip()
    return text


def generic_bn(generic: str | None) -> str:
    if not generic:
        return "একই ওষুধ"
    parts = [load_generics_bn().get(g.strip().lower(), g.strip()) for g in generic.split("+")]
    return " + ".join(parts)


def _brands(items: list[MedicineItem]) -> str:
    names = [it.brand for it in items]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " ও " + names[-1]


def template(flag: StoredFlag, items: list[MedicineItem]) -> str:
    """Fixed, pre-reviewed Bangla text per flag code. Contains no doses or instructions."""
    brands = _brands(items)
    reviewer = "ডাক্তার" if flag.routed_to == "doctor" else "ফার্মাসিস্ট"
    m = flag.meta
    if flag.code == "DUPLICATE_GENERIC":
        text = (f"{brands} — নাম আলাদা হলেও দুটোই আসলে একই ওষুধ: {generic_bn(m.get('generic'))}। "
                f"একসাথে খেলে একই ওষুধ দুইবার খাওয়া হতে পারে। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "THERAPEUTIC_DUPLICATION":
        text = (f"{brands} একই ধরনের ওষুধ; সাধারণত এর একটিই যথেষ্ট। "
                f"{reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "INTERACTION":
        effect = m.get("effect_bn") or "একটি আরেকটির কাজে প্রভাব ফেলতে পারে।"
        text = f"{brands} একসাথে খেলে সমস্যা হতে পারে: {effect} {reviewer} বিষয়টি দেখেছেন।"
    elif flag.code == "BEERS_65":
        reason = m.get("reason_bn") or ""
        text = (f"{brands} বয়স্কদের জন্য সাবধানে ব্যবহারের ওষুধের তালিকায় আছে। {reason} "
                f"{reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "ANTICHOLINERGIC_BURDEN":
        text = (f"{brands} — এই ধরনের ওষুধ একসাথে বেশি হলে বয়স্কদের মাথা ঘোরা, ভুলে যাওয়া বা "
                f"পড়ে যাওয়ার ঝুঁকি বাড়তে পারে। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "LOOK_ALIKE_NAMES":
        text = (f"{brands} — নাম দেখতে বা শুনতে প্রায় একই, কিন্তু এগুলো আলাদা ওষুধ। "
                f"বাসায় বা দোকানে একটির জায়গায় আরেকটি চলে আসতে পারে। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "TRIPLE_WHAMMY":
        text = (f"{brands} — রক্তচাপের ওষুধ, প্রস্রাব বাড়ানোর ওষুধ আর ব্যথার ওষুধ: এই তিন ধরনের ওষুধ "
                f"একসাথে কিডনির ওপর চাপ বাড়াতে পারে, বিশেষ করে বয়স্কদের। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "KIDNEY_DOSE":
        note = m.get("note_bn") or ""
        text = (f"{brands} — শেষ রক্ত পরীক্ষায় কিডনির কার্যক্ষমতা কম দেখা গেছে। {note} "
                f"{reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "KIDNEY_TEST_DUE":
        text = (f"{brands} — এই ওষুধ খেলে বছরে অন্তত একবার কিডনির রক্ত পরীক্ষা (ক্রিয়েটিনিন) করা দরকার; "
                f"গত এক বছরের কোনো পরীক্ষার ফল তালিকায় নেই। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "ANTIBIOTIC_NO_PRESCRIPTION":
        if m.get("aware_group") == "Reserve":
            text = (f"{brands} একটি বিশেষ এন্টিবায়োটিক, যা সাধারণত শেষ উপায় হিসেবে রাখা হয়। "
                    f"{reviewer} বিষয়টি দেখেছেন।")
        else:
            text = (f"{brands} একটি এন্টিবায়োটিক, যা ডাক্তারের প্রেসক্রিপশন ছাড়া পাওয়া গেছে বলে তালিকায় আছে। "
                    f"এন্টিবায়োটিক ঠিকমতো না হলে জীবাণু ওষুধে আর কাজ না-ও করতে পারে। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "STOPP_CRITERION":
        text = (f"{brands} — বয়স্কদের ওষুধ নিয়ে একটি আন্তর্জাতিক তালিকা অনুযায়ী এই ওষুধটি নিয়ে "
                f"আবার ভেবে দেখা দরকার হতে পারে। {reviewer} বিষয়টি দেখেছেন।")
    elif flag.code == "EXPIRED":
        if flag.severity == "red":
            text = f"{brands} ওষুধটির মেয়াদ শেষ হয়ে গেছে। {reviewer} বিষয়টি দেখেছেন।"
        else:
            text = f"{brands} ওষুধটির মেয়াদ শীঘ্রই শেষ হবে। {reviewer} বিষয়টি দেখেছেন।"
    else:
        text = f"{reviewer} একটি বিষয় দেখেছেন।"
    return with_safety_sentence(" ".join(text.split()))


def last_resort(flag: StoredFlag, items: list[MedicineItem]) -> str:
    """EXPLAIN_CHAIN's final step: the fixed template, plus who will explain it."""
    explains = DOCTOR_EXPLAINS if flag.routed_to == "doctor" else PHARMACIST_EXPLAINS
    body = template(flag, items).replace(SAFETY_SENTENCE, "").strip()
    return with_safety_sentence(f"{body} {explains}")


def explain_flag(flag: StoredFlag, items: list[MedicineItem], note: str | None,
                 router: Router | None, redact: list[str] | None = None) -> tuple[str, str]:
    """Returns (bangla_text, how) where how is "llm:<provider>/<model>" or "template".

    Only medicine names, generics and the finding are sent to the model; patient
    names in the reviewer's note are redacted first (AGENTS.md rule 5).
    """
    if flag.status != "confirmed":
        raise ValueError("explanations are only written for confirmed flags")
    if router is None:
        return template(flag, items), "template"
    finding = "\n".join([
        f"Finding: {flag.code} ({flag.severity})",
        "Medicines: " + "; ".join(f"{it.brand} = {it.generic or 'unknown'}" for it in items),
        f"Evidence: {flag.evidence}",
        f"Reviewed by: {flag.routed_to}",
        f"Note from the reviewer: {note or '(none)'}",  # names and phones: removed once in Router.chat
    ])
    messages = [
        {"role": "system", "content": prompts.load("explain_bn")},
        {"role": "user", "content": finding},
    ]

    def check(raw: str) -> str:
        text = raw.strip().strip('"')
        if not text or not is_safe(text) or not is_good_bangla(text):
            raise GuardFailure("explanation post-check")
        return with_safety_sentence(text)

    try:
        result = router.chat("explain_bn", messages, temperature=0.2, validate=check, redact=redact or [])
        text = result.value if isinstance(result.value, str) else check(result.text)
    except (NoProviderAvailable, ValueError) as e:  # the chain's final step: fixed text naming the reviewer
        log.info("explanation via template (%s)", type(e).__name__)
        return last_resort(flag, items), "template"
    return text, f"llm:{result.provider}/{result.model}"
