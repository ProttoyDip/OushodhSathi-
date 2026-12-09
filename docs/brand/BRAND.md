# OushodhSathi brand

## The mark

Two cupped hands, drawn as a kantha running stitch, hold a tilted capsule that is indigo on top and white below. The hands are the family and the pharmacist; the stitch is the Bangladeshi quilt the whole design system is drawn from; the capsule is what they look after together. It replaces the old blister-strip mark, which is retired.

## Wordmark

| | Typeface | Weight | Style |
|---|---|---|---|
| OushodhSathi | Poppins | 500 (Medium) | upright, never italic |
| ওষুধসাথী | Anek Bangla | 600 (SemiBold) | upright |

- In the app the two names sit on **one baseline** after the icon (`Wordmark` in `frontend/src/components/BrandMark.tsx`); the Bangla name comes first.
- The pairing is for the brand name only. Body text stays Instrument Sans / Hind Siliguri, and headings stay Schibsted Grotesk / Anek Bangla.

## Colours

| Role | Light | Dark |
|---|---|---|
| Neel (mark, Bangla name) | `#2A3B91` | `#98A8F6` (lines), `#4F63C9` (capsule top) |
| Ink (English name, outlines) | `#0E1530` | `#F3F5F9` |
| Paper | `#F3F5F9` | `#0A0E1C` |
| App icon | Neel `#2A3B91` background, paper stitches, `#98A8F6` capsule top | the same in both themes |

The icon's colours are fixed: it does not follow the site's theme.

## Clear space and minimum sizes

- **Clear space:** keep at least the height of the capsule's indigo half clear on every side of the symbol or a lockup.
- **Minimum sizes:**
  - app icon: 16 px (favicon); 28 px in the header
  - symbol: 24 px tall on screen; the black-and-white symbol at 28 px or more in print
  - horizontal lockup: 120 px wide
  - stacked logo: 140 px wide

## Do

- Use the files in this folder as they are.
- Use the dark versions on dark backgrounds, and the black-and-white symbol for black-and-white printing.

## Don't

- Don't italicise, stretch, outline or recolour the names.
- Don't set the names in another font.
- Don't add effects to the mark: no shadows, gradients or glows.
- Don't rotate the capsule differently, or draw the hands with solid lines.
- Don't place the light logo on dark backgrounds.

## Files

| Folder | What |
|---|---|
| `logo/` | stacked logos (light, light-transparent, dark; SVG and 3840 PNG), horizontal lockups (light, dark), the logo sheet |
| `icon/` | app icon (SVG, 192/512/1024 PNG), full-bleed and maskable icons, Apple touch icon, favicon.ico |
| `symbol/` | the hands and capsule alone: colour, dark, black-and-white |
| `social/` | the 1200×630 link-preview image |
| `readme/` | the README banners (light, dark) |
| `source/build_brand.py` | builds everything above from the logo pack, and copies what the site serves into `frontend/` |

Rebuild with `python docs/brand/source/build_brand.py [path/to/oushodhsathi-logo-pack]`.
