# Design audit v4 (Prompt 16, stage 1)

Screens captured at 390 px and 1440 px, light and dark (landing, /demo, scan, confirm, family results,
Today, passport, review queue with "Why?", Sathi, docs), plus automatic checks of every screen at 390 px:
page width, text contrast, tap targets under 44 px and what the Sathi launcher covers. Ranked, de-duplicated.

| # | Issue | Screen | Severity | Found by | Fix | Status |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | The page is wider than the phone (402 px at 390): a grid child in the allergies/emergency panel refuses to shrink | Passport | High | width check | `min-w-0` on the panel's children | Fixed |
| 2 | The page is wider than the phone (411 px): live evaluation tables had no scroll box | Docs | High | width check | each table in its own horizontal scroll box | Fixed |
| 3 | The Sathi launcher covered the primary "Scan medicines" button and card text | Family home, confirm, results | High | screenshots | the launcher can be dragged anywhere and remembers its spot | Fixed |
| 4 | The "সা" monogram read as a letter, not a companion | Sathi | Medium | review | the orb with eyes (`SathiMark`) | Fixed |
| 5 | Sathi only existed inside a household; visitors on the landing page had no help | Landing, docs, start | Medium | review | Sathi on every page; guide-only answers without a household | Fixed |
| 6 | No warm accent; every highlight was the same indigo as the primary action | All | Low | palette review | turmeric for highlights only | Fixed |
| 7 | Reviewer dashboard controls are 36-40 px tall (tabs, logout) | Review | Low | target check | acceptable on a laptop-only screen; revisit if pharmacists use tablets | Deferred |
| 8 | Docs text links are 20 px tall | Docs | Low | target check | inline links in running text are exempt (WCAG 2.5.8) | Deferred |
| 9 | Today leaves a long empty area under the morning card when the household has no noon/night doses | Today | Low | screenshots | the page fills the screen by design; not a bug | Deferred |
| 10 | Pharmacist notes in the demo household are English inside Bangla screens | Results, passport | Low | screenshots | demo data; a real pharmacist writes in the family's language | Deferred |

The automatic contrast check also flagged the passport notes and the demo bar; both were false positives
(the checker could not read `oklab()` colours); checked by eye and computed: they pass.
