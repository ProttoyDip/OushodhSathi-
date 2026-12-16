# Extraction prompt v3 vs v4 (synthetic set, 16 Dec 2026)

v4 is v3 plus one field: `frequency`, copied from a prescription exactly as written ("1+0+1", "০+০+১") and never
converted. The brand, strength, form and expiry instructions are word for word the same.

Set: `eval/synthetic/labels.csv`, 45 synthetic photos, 84 medicines, 53 of them with a written frequency (15 new
prescriptions made by `eval/synthetic/make_rx_frequency.py`). Synthetic photos only: these numbers say nothing about
real photos. Each prompt was run once through the app's own provider chain
(`backend/.venv/Scripts/python eval/run_eval.py --prompt extract_strip.vN --kind synthetic --labels eval/synthetic/labels.csv`).

| Field | v3 | v4 |
|---|---|---|
| brand | 77/84 = 92% (95% CI 84–96%) | 75/84 = 89% (81–94%) |
| generic | 77/84 = 92% (84–96%) | 75/84 = 89% (81–94%) |
| strength | 76/84 = 90% (82–95%) | 74/84 = 88% (79–93%) |
| expiry | 18/25 = 72% (52–86%) | 17/25 = 68% (48–83%) |
| frequency | 0/53 = 0% (0–7%) | 33/53 = 62% (49–74%) |

Intervals are Wilson 95%. Full results: `synthetic/results_extract_strip.v3.json` and `.v4.json`.

## Did any field get worse?

Paired by medicine, v4 lost 5 brand (and strength) reads that v3 had and gained 3 that v3 missed: Amdocal and Naprosyn
flip in both directions, on handwritten and glare photos. An exact McNemar test on 5 against 3 gives p ≈ 0.73, and no
medicine changed its expiry result. The free providers also fell through differently on the two runs (NVIDIA vision
timed out on some photos), so part of the difference is the chain, not the prompt.

Decision: v4 stays the active prompt. For brand, strength and expiry the old behaviour is kept, because the
instructions for those fields did not change; frequency is new and only v4 reads it. Re-run both on the same day,
and on real photos once `eval/labels.csv` has them, before reading anything into a 2-point gap.
