"""Extra synthetic prescriptions with a known frequency ("1+0+1", "১+০+১"), and the generic/frequency columns
for eval/synthetic/labels.csv.

make_synthetic.py drew 5 typed-handwriting prescriptions but did not record the frequency it printed; those
14 rows were labelled by reading the images (HAND_LABELLED below). This script adds 15 more prescriptions
drawn with Pillow and Windows fonts (Ink Free for the handwriting, Nirmala UI for Bangla digits), so the
frequency field has enough rows for an interval that means something. Every image carries "SYNTHETIC".
Fixed seed: the same images come out every time.

  backend/.venv/Scripts/python eval/synthetic/make_rx_frequency.py
"""
from __future__ import annotations

import ast
import csv
import random
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = Path(__file__).resolve().parent
FONTS = Path("C:/Windows/Fonts")
R = random.Random(20261215)
BN = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
FREQS = ["1+0+1", "1+1+1", "0+0+1", "1+0+0", "0+1+0", "1+1+0"]
DURATIONS = ["7 days", "14 days", "1 month", "cont."]

# make_synthetic.py's 5 prescriptions, read off the images (frequency as printed)
HAND_LABELLED = {
    ("photos/handwritten_01.jpg", "Ace"): "0+0+1", ("photos/handwritten_01.jpg", "Naprosyn"): "0+0+1",
    ("photos/handwritten_01.jpg", "Seclo"): "1+0+1",
    ("photos/handwritten_02.jpg", "Atova"): "0+0+1", ("photos/handwritten_02.jpg", "Comet"): "1+0+0",
    ("photos/handwritten_02.jpg", "Secrin"): "1+0+1",
    ("photos/handwritten_03.jpg", "Napa Extra"): "1+0+1", ("photos/handwritten_03.jpg", "Osartil"): "1+0+1",
    ("photos/handwritten_04.jpg", "Maxpro"): "0+0+1", ("photos/handwritten_04.jpg", "Ecosprin"): "0+0+1",
    ("photos/handwritten_04.jpg", "Sergel"): "1+0+0",
    ("photos/handwritten_05.jpg", "Amdocal"): "1+1+1", ("photos/handwritten_05.jpg", "Osartil Plus"): "1+0+0",
    ("photos/handwritten_05.jpg", "Angilock"): "1+0+0",
}


def meds() -> list[tuple]:
    """MEDS from make_synthetic.py, read without importing it (it needs Playwright)."""
    tree = ast.parse((HERE / "make_synthetic.py").read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "MEDS")
    return ast.literal_eval(node.value)


def draw_rx(items: list[tuple[str, str, str, str]]) -> Image.Image:
    """items: (form, brand, strength, frequency) - one handwritten line each."""
    hand = ImageFont.truetype(str(FONTS / "Inkfree.ttf"), 58)
    bangla = ImageFont.truetype(str(FONTS / "Nirmala.ttc"), 52)
    small = ImageFont.truetype(str(FONTS / "arial.ttf"), 22)
    page = Image.new("RGB", (1100, 1400), R.choice([(247, 247, 245), (240, 237, 228), (250, 250, 250)]))
    d = ImageDraw.Draw(page)
    d.rectangle((70, 80, 640, 130), fill=(20, 20, 20))
    d.text((660, 92), "[identifying details removed]", font=small, fill=(90, 90, 90))
    d.line((70, 170, 1030, 170), fill=(40, 90, 160), width=3)
    d.text((80, 200), "Rx", font=ImageFont.truetype(str(FONTS / "arialbd.ttf"), 80), fill=(40, 90, 160))
    ink = R.choice([(28, 40, 110), (20, 20, 30), (25, 70, 60)])
    y = 340
    for i, (form, brand, strength, freq) in enumerate(items, 1):
        x = 90 + R.randint(-10, 20)
        line = f"{i}. {form}. {brand} {strength}   "
        d.text((x, y), line, font=hand, fill=ink)
        x += d.textlength(line, font=hand)
        f_font = bangla if any("০" <= c <= "৯" for c in freq) else hand
        d.text((x, y + (6 if f_font is bangla else 0)), freq, font=f_font, fill=ink)
        x += d.textlength(freq, font=f_font)
        d.text((x, y), "   " + R.choice(DURATIONS), font=hand, fill=ink)
        y += 110 + R.randint(-8, 12)
    d.text((960, 1360), "SYNTHETIC", font=small, fill=(150, 150, 150))
    # a phone photo of the page: on a table, a little rotated and soft
    bg = Image.new("RGB", (1400, 1700), R.choice([(80, 88, 100), (120, 100, 80), (160, 150, 140)]))
    rotated = page.rotate(R.uniform(-7, 7), expand=True, resample=Image.BICUBIC, fillcolor=bg.getpixel((0, 0)))
    bg.paste(rotated, ((1400 - rotated.width) // 2, (1700 - rotated.height) // 2))
    return bg.filter(ImageFilter.GaussianBlur(R.uniform(0.3, 1.1)))


def main() -> None:
    table = meds()
    generic = {m[0]: m[1] for m in table}
    path = HERE / "labels.csv"
    with path.open(encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if not r["image_path"].startswith("photos/rx_freq_")]
    for r in rows:
        r["generic"] = generic.get(r["brand"].split("|")[0], "")
        r["frequency"] = HAND_LABELLED.get((r["image_path"], r["brand"]), "")
    for n in range(1, 16):
        chosen = R.sample(table, R.choice([2, 3]))
        items = []
        for brand, gen, strength, form, _bn in chosen:
            freq = R.choice(FREQS)
            if R.random() < 0.4:
                freq = freq.translate(BN)  # Bangla digits, as many Bangladeshi prescriptions write them
            items.append(("Cap" if form == "Capsule" else "Tab", brand, strength, freq))
        name = f"photos/rx_freq_{n:02d}.jpg"
        draw_rx(items).save(HERE / name, "JPEG", quality=82)
        rows += [{"image_path": name, "brand": b, "strength": s, "expiry": "", "condition": "handwritten",
                  "generic": generic[b], "frequency": fq} for _f, b, s, fq in items]
    cols = ["image_path", "brand", "strength", "expiry", "condition", "generic", "frequency"]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} label rows; {sum(1 for r in rows if r['frequency'])} with a frequency")


if __name__ == "__main__":
    main()
