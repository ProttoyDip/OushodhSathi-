"""The backup first reader: when the vision model cannot read a photo, the OCR model that is normally the
second reader (ocr_check.py, same provider) reads the print, and fixed rules look for a medicine in it.

No language model. A name is taken only when it is exactly a brand in the table AND something else in the
photo supports it (its generic, a strength on the same line, or the name repeated, as strips do). Every
item stays under the 0.75 cut-off, so the family always sees "please check".

The text of a photo can hold a patient's name (a prescription). It is never stored or logged, and only one
kind of text the table does not know may leave as a candidate name (which is then looked up on the web):
a word repeated on a pack that also prints a strength, never from anything that looks like a prescription.
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from rapidfuzz import fuzz

from .brands import _index, has_bangla, match_brand, normalise
from .ocr_check import _EXP, _STRENGTH, expiry_dates, strengths_in

SUPPORTED, WEAK, UNKNOWN = 0.6, 0.5, 0.3   # all under the 0.75 "please check" cut-off
_WORD = re.compile(r"[A-Za-z\u0980-\u09FF][A-Za-z0-9\u0980-\u09FF\-]*")
_RX = re.compile(r"\b(rx|dr|prof|mbbs|fcps|md|patient|name|age|sex|chamber|clinic|hospital|prescription)\b\s*[.:]?"
                 r"|ডা[ঃ.:]|রোগী|নাম|বয়স|চেম্বার|হাসপাতাল", re.I)
# "do not use without prescription of registered physician" is printed on packs: not a prescription
_PACK_WARNING = re.compile(r"without|registered|physician|keep|store|manufactured|warning", re.I)
# print that repeats on packs and is not a brand
_NOT_A_NAME = {"tablet", "tablets", "capsule", "capsules", "syrup", "cream", "pharma", "pharmaceuticals", "limited",
               "ltd", "plc", "bangladesh", "dhaka", "batch", "price", "tk", "exp", "mfg", "lic", "only", "each",
               "contains", "beximco", "square", "incepta", "popular", "renata", "acme", "healthcare", "aristopharma",
               "opsonin", "eskayef", "strip", "physician", "prescription", "film", "coated", "hydrochloride", "sodium"}


@dataclass
class Found:
    brand: str
    strength: str
    expiry: str | None
    source: str        # strip | prescription
    confidence: float


def looks_like_prescription(lines: list[str]) -> bool:
    return any(_RX.search(x) and not _PACK_WARNING.search(x) for x in lines)


def _parts(generic: str | None) -> list[str]:
    """First word of each ingredient: "cefuroxime axetil + clavulanic acid" -> [cefuroxime, clavulanic]."""
    out = []
    for p in (generic or "").lower().split("+"):
        words = re.findall(r"[a-z]{4,}", p)
        if words:
            out.append(words[0])
    return out


def _seen(word: str, words: set[str]) -> bool:
    return any(w == word or (len(w) >= 6 and fuzz.ratio(w, word) >= 85) for w in words)


def _exact_brands(line: str) -> list[str]:
    """Brands of the table printed on this line, longest name first ("Napa Extra" before "Napa")."""
    words, out, i = _WORD.findall(line), [], 0
    while i < len(words):
        for n in (4, 3, 2, 1):
            chunk = " ".join(words[i:i + n])
            if len(words) - i < n or len(chunk) < 3 or chunk.lower() in _NOT_A_NAME:
                continue
            # Latin names are looked up directly: match_brand would fuzzy-search the whole table for every other word
            m = match_brand(chunk) if has_bangla(chunk) else None
            row = _index().get(normalise(chunk)) if m is None else m.row if m.match_method == "exact" else None
            if row is not None and normalise(chunk) not in _parts(row.generic):  # a generic's own name is not a brand
                out.append(row.brand)
                i += n - 1
                break
        i += 1
    return out


def _longer_brand(brand: str, words: set[str]) -> str:
    """A pack can print "Napa" and "Extra" as two pieces of text. Take the longer brand when its extra
    word and all its ingredients are in the photo."""
    base = normalise(brand)
    for key, row in _index().items():
        if key.startswith(base + " ") and _seen_all(key[len(base) + 1:].split(), words) \
                and _parts(row.generic) and _seen_all(_parts(row.generic), words):
            return row.brand
    return brand


def _seen_all(wanted: list[str], words: set[str]) -> bool:
    return bool(wanted) and all(_seen(w, words) for w in wanted)


def _strength(brand: str, parts: list[str], lines: list[str]) -> str:
    """The strengths printed beside this brand or its ingredients, only when there is exactly one for each
    ingredient. Otherwise empty: the family types it, nothing is guessed."""
    found: list[str] = []
    for i, line in enumerate(lines):
        low = line.lower()
        near = brand.lower() in low or any(_seen(p, set(re.findall(r"[a-z]+", low))) for p in parts)
        if not near:
            continue
        text = line if strengths_in(line) else (lines[i + 1] if i + 1 < len(lines) else "")
        for num, unit in _STRENGTH.findall(text.translate(str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789"))):
            s = f"{num.replace(',', '.')} {unit.lower()}"
            if s not in found:
                found.append(s)
    return " + ".join(found) if found and len(found) == max(len(parts), 1) else ""


def find_medicines(lines: list[str]) -> list[Found]:
    lines = [x.strip() for x in lines if x and x.strip()][:200]
    if not lines:
        return []
    rx = looks_like_prescription(lines)
    source = "prescription" if rx else "strip"
    words = {w.lower() for x in lines for w in re.findall(r"[A-Za-z]{3,}", x)}
    count: Counter[str] = Counter()
    beside_strength: set[str] = set()
    for line in lines:
        for b in _exact_brands(line):
            count[b] += 1
            if strengths_in(line):
                beside_strength.add(b)

    found: dict[str, Found] = {}
    for brand, n in count.items():
        generic_seen = _seen_all(_parts(match_brand(brand).generic), words)
        if not (generic_seen or brand in beside_strength or (n >= 2 and not rx)):
            continue
        full = _longer_brand(brand, words)
        found.setdefault(full, Found(full, _strength(full, _parts(match_brand(full).generic), lines), None, source,
                                     SUPPORTED if generic_seen else WEAK))

    if not found and not rx and (name := _repeated_name(lines)):
        found[name] = Found(name, "", None, source, UNKNOWN)
    marked = expiry_dates(lines) if any(_EXP.search(x) for x in lines) else set()
    if len(found) == 1 and len(marked) == 1:
        next(iter(found.values())).expiry = next(iter(marked))
    return list(found.values())


def _repeated_name(lines: list[str]) -> str | None:
    """A pack whose brand is not in the table: the word it repeats most, if it also prints a strength."""
    if not strengths_in(" ".join(lines)):
        return None
    count: Counter[str] = Counter()
    for line in lines:
        for w in _WORD.findall(line):
            if len(w) >= 4 and not has_bangla(w) and w.lower() not in _NOT_A_NAME:
                count[w.capitalize()] += 1
    top = count.most_common(1)
    return top[0][0] if top and top[0][1] >= 2 else None
