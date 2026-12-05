# Analysis dry run (simulated data, 2026-12-05)

**Purpose:** run the complete pre-registered analysis end to end *before* any study data exist, and check that it finds a planted effect, stays quiet without one, and keeps its false-positive rate. **Simulated data only** (`src/analysis/simulate.py`): the effect sizes are arbitrary and say nothing about the real study.

**Script:** `python scripts/analysis_dry_run.py` (both scenarios with H1d and the GBM secondary, 2,000 BCa resamples: ~16 min on 2 CPUs) and `--null-calibration 20`. **Files:** `effect.json`, `null.json`, `null_calibration.csv`. Code map and open implementation choices: [`research/integrated-study/analysis-code.md`](../../research/integrated-study/analysis-code.md).

Simulated design: 40 test procedures × T0–T5 × 300 one-second steps, clean calibration videos 33–40, and the eight RQ3 bitrate/loss conditions. In the **effect** scenario, part of the network trouble raises failure risk without being visible in the pixels; in the **null** scenario the network features carry no failure information at all.

| Analysis | Effect scenario | Null scenario |
|---|---|---|
| H1a ΔAUROC (B − A), T1–T5 | 0.0165 [0.0153, 0.0179], Holm-rejected; band: detectable gain, practical relevance not established | −0.0003 [−0.0007, −0.0000], not rejected; band: any gain below the 0.02 margin |
| H1b ΔAURC (A − B) | 0.0026 [0.0024, 0.0029], rejected | −0.00002, not rejected |
| GBM secondary, ΔAUROC | 0.0140 [0.0128, 0.0155] | 0.0004 [−0.0005, 0.0009] |
| Subgroup: nominal pixel quality | 0.0200 [0.0181, 0.0221] (telemetry adds most where pixels look fine) | — |
| Transition-relaxed (±2 s) | 0.0142 [0.0129, 0.0156] | — |
| H1c lead time (B − A) | median 0 s [0, 1]; detection 56 % vs 48 % of events | not run (H1a not supported, §9) |
| H1d leave-one-tier-out | Δ > 0 in 5/5 held-out tiers (0.005–0.021) | not run |
| H2a APS max coverage drop T2–T5 | 9.6 pp (T3 coverage 0.80) → holds | 2.2 pp → holds (damage still hurts the model; the null concerns telemetry only) |
| H2b Mondrian vs global | all strata within 0.5 pp of 0.90; set size 2.41 vs 2.51 → holds. Global recalibration covers only 0.73 in the high-loss stratum | strata within 0.2 pp, but set size 1.64 vs 1.62 → does not hold |
| H3 loss − compression at matched VMAF | +0.031 [0.022, 0.040] → holds | −0.002 [−0.005, 0.002] → does not hold |

**Null calibration** (`null_calibration.csv`): 20 independent null datasets (150 steps per run, 500 resamples) through the whole H1a/H1b chain: **0/20 false positives** for H1a and for H1b. With 20 datasets this rules out gross inflation of the false-positive rate (above about 14 % at 95 % confidence), not small departures from 2.5 %.

What the dry run taught:
- In the null scenario B is slightly *worse* than A (CI just below 0): adding uninformative features costs a little. A real null result can therefore be negative, and the pre-registered bands handle that.
- Monitor B selected the largest C in the grid (10) in every fold. If that happens on real training folds, the grid should be widened before the test analysis (recorded in `analysis-code.md`).
- The H1c lead-time definition (missed event = −length) makes medians insensitive when most events are missed or late; detection rates are reported alongside.
