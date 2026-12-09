"""Builds every brand file from the logo pack's three SVGs (app icon, stacked logo light and dark).

    python docs/brand/source/build_brand.py [path/to/oushodhsathi-logo-pack]

Everything is derived from the pack's own paths, so the symbol, the lockups, the favicon and the social
image can never drift from the logo. PNG/ICO files are rendered by headless Chrome (exact SVG rendering,
fonts already outlined in the pack) and packed by Pillow. It writes docs/brand/ and the files Next.js
serves (frontend/src/app/ and frontend/public/).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
BRAND = ROOT / "docs" / "brand"
APP = ROOT / "frontend" / "src" / "app"
PUBLIC = ROOT / "frontend" / "public"
PACK = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Downloads" / "oushodhsathi-logo-pack"
CHROME = r"C:/Program Files/Google/Chrome/Application/chrome.exe"

INK, NEEL, PAPER = "#0E1530", "#2A3B91", "#F3F5F9"
NIGHT = "#0A0E1C"
SYMBOL_BOX = (20, 0, 960, 920)  # the hands and capsule, in the symbol's own coordinates
EN_BOX = (721, 908, 1114, 124)  # "OushodhSathi" in the stacked logo
BN_BOX = (1021, 1079, 527, 175)  # "ওষুধসাথী" (with the descender)


def parts(text: str) -> tuple[str, str, str]:
    """(symbol inner markup, English path, Bangla path) from a stacked logo."""
    m = re.search(r'<g transform="translate\([^)]*\) scale\([^)]*\)">(.*)</g>\s*<path', text, re.S)
    paths = re.findall(r'<path d="M7\d\d\.[^"]*"[^>]*/>|<path d="M10\d\d\.\d+ 11[^"]*"[^>]*/>', text)
    assert m and len(paths) == 2, "unexpected logo structure"
    return m.group(1), paths[0], paths[1]


def svg(w: float, h: float, body: str, view: str | None = None) -> str:
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view or f"0 0 {w} {h}"}" width="{w}" height="{h}">\n{body}\n</svg>\n'


def symbol(inner: str) -> str:
    x, y, w, h = SYMBOL_BOX
    return svg(w, h, inner, f"{x} {y} {w} {h}")


def mono(inner: str) -> str:
    """One colour for black-and-white printers: black lines, white capsule half, no greys."""
    s = inner
    for c in (NEEL, INK, "#C8CDD6"):
        s = s.replace(f'"{c}"', '"#000000"')
    return symbol(s.replace(f'"{PAPER}"', '"#FFFFFF"'))


def horizontal(inner: str, en: str, bn: str, bg: str | None = None, pad: int = 0) -> str:
    """Symbol left, the two names stacked right (English over Bangla, as in the stacked logo)."""
    sx, sy, sw, sh = SYMBOL_BOX
    k = 360 / sh  # the symbol stands as tall as both names
    tx = sw * k + 64
    ex, ey, ew, eh = EN_BOX
    bx, by, bw, bh = BN_BOX
    w, h = tx + max(ew, bw), 360
    gap = (h - eh - bh) / 2
    body = (f'<g transform="translate({pad} {pad})">'
            f'<g transform="scale({k:.5f}) translate({-sx} {-sy})">{inner}</g>'
            f'<g transform="translate({tx - ex:.1f} {gap / 2 - ey:.1f})">{en}</g>'
            f'<g transform="translate({tx - bx:.1f} {gap / 2 + eh + gap - by:.1f})">{bn}</g></g>')
    W, H = round(w + 2 * pad), round(h + 2 * pad)
    return svg(W, H, (f'<rect width="{W}" height="{H}" fill="{bg}"/>' if bg else "") + body)


def full_bleed(icon: str) -> str:
    """The app icon without its rounded corners: iOS and Android masks round it themselves."""
    return re.sub(r'(<rect width="1024" height="1024") rx="[^"]*"', r"\1", icon, count=1)


def render(src: Path, out: Path, w: int, h: int, transparent: bool = True) -> None:
    with tempfile.TemporaryDirectory() as d:
        page = Path(d) / "p.html"
        page.write_text(f'<html><body style="margin:0;background:transparent"><img src="{src.as_uri()}" '
                        f'width="{w}" height="{h}" style="display:block"></body></html>', encoding="utf-8")
        args = [CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--window-size={w},{h}",
                f"--screenshot={out}", page.as_uri()]
        if transparent:
            args.insert(2, "--default-background-color=00000000")
        subprocess.run(args, check=True, capture_output=True, timeout=60)
    assert Image.open(out).size == (w, h), out


def main() -> None:
    assert PACK.is_dir(), f"logo pack not found: {PACK}"
    for sub in ("logo", "icon", "symbol", "social", "readme"):
        (BRAND / sub).mkdir(parents=True, exist_ok=True)
    for f in PACK.glob("oushodhsathi-logo-*"):
        shutil.copy2(f, BRAND / "logo" / f.name)
    icon = (PACK / "oushodhsathi-app-icon.svg").read_text(encoding="utf-8")
    (BRAND / "icon" / "icon.svg").write_text(icon, encoding="utf-8")
    (BRAND / "icon" / "icon-full-bleed.svg").write_text(full_bleed(icon), encoding="utf-8")
    for n in (192, 512, 1024):
        shutil.copy2(PACK / f"oushodhsathi-app-icon-{n}.png", BRAND / "icon" / f"icon-{n}.png")

    light = parts((PACK / "oushodhsathi-logo-light-transparent.svg").read_text(encoding="utf-8"))
    dark = parts((PACK / "oushodhsathi-logo-dark.svg").read_text(encoding="utf-8"))
    files = {
        BRAND / "symbol" / "oushodhsathi-symbol.svg": symbol(light[0]),
        BRAND / "symbol" / "oushodhsathi-symbol-dark.svg": symbol(dark[0]),
        BRAND / "symbol" / "oushodhsathi-symbol-mono.svg": mono(light[0]),
        BRAND / "logo" / "oushodhsathi-logo-horizontal-light.svg": horizontal(*light),
        BRAND / "logo" / "oushodhsathi-logo-horizontal-dark.svg": horizontal(*dark),
        BRAND / "readme" / "banner-light.svg": horizontal(*light, bg=PAPER, pad=120),
        BRAND / "readme" / "banner-dark.svg": horizontal(*dark, bg=NIGHT, pad=120),
    }
    # the link preview: the stacked logo's content (hands to Bangla name), centred on paper at 1200x630
    body = "".join(re.findall(r"<g transform=\"translate.*?</g></g>|<path d=\"M(?:7|10)\d\d\.[^\"]*\"[^>]*/>",
                              (PACK / "oushodhsathi-logo-light-transparent.svg").read_text(encoding="utf-8"), re.S))
    k = 540 / 1100  # the content spans about x 700-1850, y 160-1260
    files[BRAND / "social" / "opengraph-image.svg"] = svg(
        1200, 630, f'<rect width="1200" height="630" fill="{PAPER}"/>'
                   f'<g transform="translate({600 - 1278 * k:.1f} {315 - 712 * k:.1f}) scale({k:.5f})">{body}</g>')
    for p, text in files.items():
        p.write_text(text, encoding="utf-8")

    render(BRAND / "icon" / "icon-full-bleed.svg", BRAND / "icon" / "apple-icon.png", 180, 180)
    render(BRAND / "icon" / "icon-full-bleed.svg", BRAND / "icon" / "icon-maskable-512.png", 512, 512)
    render(BRAND / "social" / "opengraph-image.svg", BRAND / "social" / "opengraph-image.png", 1200, 630, transparent=False)
    big = BRAND / "icon" / "favicon-256.png"
    render(BRAND / "icon" / "icon.svg", big, 256, 256)
    Image.open(big).save(BRAND / "icon" / "favicon.ico", sizes=[(16, 16), (32, 32), (48, 48)])
    big.unlink()

    # what Next.js serves
    shutil.copy2(BRAND / "icon" / "icon.svg", APP / "icon.svg")
    shutil.copy2(BRAND / "icon" / "favicon.ico", APP / "favicon.ico")
    shutil.copy2(BRAND / "icon" / "apple-icon.png", APP / "apple-icon.png")
    for n in ("icon-192.png", "icon-512.png", "icon-maskable-512.png"):
        shutil.copy2(BRAND / "icon" / n, PUBLIC / n)
    for n in ("opengraph-image.png", "twitter-image.png"):
        shutil.copy2(BRAND / "social" / "opengraph-image.png", APP / n)
    (PUBLIC / "brand").mkdir(exist_ok=True)
    for p in list((BRAND / "symbol").glob("*.svg")) + list((BRAND / "logo").glob("*horizontal*.svg")):
        shutil.copy2(p, PUBLIC / "brand" / p.name)
    print("brand built:", len([p for p in BRAND.rglob("*") if p.is_file()]), "files in docs/brand")


if __name__ == "__main__":
    main()
