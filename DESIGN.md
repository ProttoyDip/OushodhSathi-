# OushodhSathi — DESIGN.md

> Source of truth for every UI change. Started from the DESIGN BRIEF in BUILD_PLAN.md;
> the visual identity was revised to "Neel" (indigo) in October 2026, and moved to lapis with one turmeric
> accent in v4 (26 November 2026).


## The idea behind the look
**"Neel" (নীল) — Bengal indigo, medicine foil and the kantha stitch.** Calm, clinical,
trustworthy and unmistakably Bangladeshi, built for a 68-year-old's daughter reading on a
cheap Android phone. It must look like a real health product a hospital would trust, not a
hackathon AI demo and not a generic SaaS template.

Why indigo: Bengal's indigo dye (নীল) is local heritage, and blue is the one hue that never
competes with the red / amber / green severity colours. Warm beige paper and editorial serifs
are deliberately avoided.

Materials:
- Canvas: cool porcelain `#F2F4F8` (light; stays cool, never cream) / indigo night `#0A0E1C` (dark). Cards are white / `#11172C`.
- Ink: deep indigo-black `#0D1530`. Primary action: **lapis** `#23408E` (dark: `#98A8F6`); deep lapis `#182C66` for the dyed
  band; lapis tint `#E3EAF8`. Token names stay `--neel*` / `--dye*`, so every component picked up the change.
- **Turmeric** `#B7791F` (dark `#E0A54A`): the one warm accent, from Bangladeshi kitchens. Highlights only (the
  "Is it one of these?" suggestions), never warnings. It reaches 3.3:1 on porcelain, so it marks borders and icons,
  never small text. Red, amber and green keep their meaning in the safety flags.
- Contrast (WCAG AA, measured): ink on porcelain 16.3:1, lapis text on porcelain 8.7:1, white on lapis 9.6:1,
  porcelain on deep lapis 12.0:1; dark mode: ink 16.2:1, neel 8.5:1.
- Foil accent: cool silver `#C8CDD6` for strip cards and the flow strip (subtle, never shiny).
- **Kantha stitch** (`--stitch`): the dashed running stitch of Bengali quilts. Used sparingly:
  section underlines, the scan frame, completed progress, the stitched hem of the one
  indigo-dyed cloth panel (`.dyed-cloth`) that holds a page's hero object.
- Severity — always colour **+ icon + word**, never colour alone, and reserved for findings:
  - Red `#B42318` = confirmed danger / doctor review ("ডাক্তার দেখবেন")
  - Amber `#B54708` = pharmacist review ("ফার্মাসিস্ট দেখবেন")
  - Green `#067647` = checked, no problem found (use sparingly)
- All colours are CSS variables / Tailwind tokens in `frontend/src/app/globals.css`, with a
  full dark theme. Every text pair passes WCAG AA; body text is ≥ 7:1.

## Typography
- Bangla body: **Hind Siliguri** (fallback Noto Sans Bengali).
- Bangla display: **Anek Bangla** (variable, weight 500 for headings and the passport).
- Latin body: **Instrument Sans**. Latin display: **Schibsted Grotesk** (variable, weight 600,
  tracking −0.035em) — a sturdy newspaper grotesk, set tight but never shouting.
- Family app body text minimum **18px**, line-height 1.6 for Bangla (Bangla needs room).
- Numbers (strengths, BP readings) use tabular figures.

## Brand (v2)

The full guide is [docs/brand/BRAND.md](docs/brand/BRAND.md).

- **The mark:** two cupped hands in a kantha running stitch, holding a tilted capsule (indigo top, white bottom). The blister-strip mark is retired.
- **The wordmark:** "OushodhSathi" in Poppins 500 and ওষুধসাথী in Anek Bangla 600, on one baseline, and never italic. These two faces are for the brand name only (`.font-brand`, `.font-brand-bn`).
- **Colours:**
  - Neel `#2A3B91` and ink `#0E1530` on paper `#F3F5F9`;
  - on dark, `#98A8F6` and `#F3F5F9` on `#0A0E1C`;
  - the app icon is fixed: Neel background with paper stitches.
- **Clear space:** the height of the capsule's indigo half on every side.
- **Minimum sizes:**
  - icon 16 px (28 px in the header)
  - symbol 24 px, or 28 px when printed in black and white
  - horizontal lockup 120 px wide
  - stacked logo 140 px wide
- **Where it appears:** `BrandMark`/`Wordmark` in headers, the horizontal lockup in the landing footer, the black-and-white symbol on the printed Medicine Passport, plus the favicon, the home-screen icons (any + maskable), link previews and the README banners.

## Rules for the family app (elder-friendly)
- Bangla first, English toggle. Every string in a locale file so a native speaker can fix it.
- One primary action per screen. Touch targets ≥ 48px. Body contrast ≥ 7:1 where possible.
- Plain words: "একই ওষুধ দুইবার" not "therapeutic duplication".
- Works on 360px wide screens and slow 3G (no heavy images, no layout shift).

## Rules for the reviewer dashboard (pharmacist/doctor)
- Dense, calm, desktop-first. Keyboard: J/K move, C confirm, D dismiss, N add note.
- Evidence side by side: the two strip photos, brands, generics, the rule that fired,
  and its source. A reviewer should decide in under 30 seconds.

## Signature components (make these beautiful; they carry the demo)
1. **StripCard** — looks like a piece of medicine strip: foil-textured edge, brand in
   bold, generic as a chip, strength, expiry, a small confidence bar, the photo crop.
   Low confidence = dashed border + "যাচাই করুন" (please check).
2. **DuplicateConnector** — when two StripCards share a generic, they slide together
   and a red bracket joins them with the label "দুটোই প্যারাসিটামল" (both are
   paracetamol). This is the hero moment of the video.
3. **SeverityBadge** — icon + word + colour, three sizes.
4. **ReviewRow** — queue row with severity, patient age, rule, time waiting.
5. **MedicinePassport** — an A5/A6 printable card: Anek Bangla title, patient's medicines
   grouped by time of day (সকাল / দুপুর / রাত), generic names large, brand small,
   doctor-confirmed notes, QR code, "Show this at every doctor visit".
6. **BPTrend** (Recharts) — 7-day line with the 140/90 target as a labelled reference line.

## Motion
Motion explains, it never decorates. One spring for the product (`SPRING` in
`components/Motion.tsx`, stiffness 420 / damping 38) and a slower one for large travel.
- **Cards keep their identity**: a strip that appears in two states (pile → list → duplicate
  pair → review) shares a `layoutId` and travels between them instead of popping.
- The duplicate bracket reveals from the middle outwards after the pair lands.
- Panels enter with a short rise (24–28px) and settle; captions crossfade.
- Buttons answer a press (scale 0.97); linked cards lift 2px on hover.
- `MotionConfig reducedMotion="user"` and the CSS reduced-motion rule turn all of it off, and so does the site-wide **Pause motion** switch (WCAG 2.2.2): `lib/motionPref.ts` sets `html.motion-ok` before first paint only when neither applies, and every animation is gated on it.

### The landing page (v3)
- **Static first.** The server renders every section in its final state; nothing waits for a scroll trigger
  and nothing starts at `opacity: 0`. Animation, where there is any, starts from a state that exists only
  under `html.motion-ok`, so without it the reader sees the finished page from the first paint.
- **Three moving things, no more:** the hero moment (once per visit, replayable), the many-names marquee
  (CSS, with a visible pause button) and the how-it-works stage on desktop (scroll-linked crossfade).
- **One dyed band per page** (`.dyed-band`, deep indigo with a kantha hem): the safety rules.
- **Every number is generated** from `backend/data` and `eval/` results into `frontend/src/data/*.json`
  by `backend/scripts/gen_landing_facts.py`; `tests/test_landing_facts.py` fails when they are stale.
- Illustration cards on the landing page use `StripCard titleAs="p"` so the heading outline stays h1 → h2 → h3.

## ANTI-SLOP CHECKLIST — reject the screen if any of these appear
- Purple/blue gradients, glassmorphism, neon glow, 3D blobs, mesh backgrounds.
  (Indigo is a flat dye colour here, never a gradient or a glow.)
- Sparkle "AI" icons, robot mascots, "AI-powered" badges, emoji as icons.
- Generic hero copy ("Revolutionizing healthcare with AI").
- A grid of identical stat cards with fake numbers. Any fake testimonial or logo wall.
- Lorem ipsum, placeholder avatars, stock photos of smiling doctors.
- Inconsistent icon sets, random border radii, more than one accent colour per screen.
- Text over busy images; grey-on-grey low contrast; tiny 12px body text.
- Default shadcn look with no tokens applied.
- Any number on screen that is not real data or clearly labelled demo data.

## Design QA loop (do this for EVERY screen)
1. Build it with the frontend-design skill (if available) and DESIGN.md tokens.
2. Screenshot it with the Playwright/browser MCP at **390×844** and **1440×900**, light and dark.
3. Review the screenshots against this brief and the anti-slop checklist. List problems.
4. Fix and re-screenshot until a demanding product designer would ship it.
5. Save final screenshots to /docs/screens/.

## Sathi's face (v4)
Sathi is a calm companion with eyes, not a robot and not a mascot: a plain lapis orb (`SathiMark`) with two
capsule eyes, no glow, no gradient, no sparkles. The eyes ease toward the pointer or a touch, glance around
when nothing moves, and blink now and then. While the chat works they look where it matters
(`lib/sathiGaze.ts`: down at the text box while typing, up and aside while thinking, toward the mic while
listening, slightly down on an error, at the person when the launcher is hovered or focused); the words on
screen are always the real signal. Reduced motion or Pause motion: the eyes stay still and look ahead.
The launcher can be dragged anywhere and says hello ("Do you need any help?") soon after arrival and every two
minutes while unused. It is on every page; without a household it answers from the app guide only.

