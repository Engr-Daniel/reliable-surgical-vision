# Analysis Code: Mapping of the Pre-Registration to Code (P2.6 / P2.7)

**Status:** implemented and dry-run on simulated data (2026-12-05), before any study data exist. The pre-registration ([`preregistration.md`](preregistration.md), v1.1) is not changed by this document. Where the pre-registration leaves a detail open, the choice made in code is listed in §3; **these choices need the author's confirmation**, and any change after data acquisition goes through the amendment log.

Code: `src/analysis/` (monitors, RQ1, RQ2, RQ3, simulator), building on `src/evaluation/` (metrics, BCa bootstrap, Holm, folds) and `src/uncertainty/` (conformal). Tests: `tests/test_analysis.py`, `tests/test_vmaf.py`. Dry run: `scripts/analysis_dry_run.py` → [`experiments/dry-run/`](../../experiments/dry-run/).

## 1. Hypothesis → code
| Pre-registration | Code | Notes |
|---|---|---|
| §5 frame failure `F_t`, sustained events (≥ 2 s) | `F` column; `evaluation.metrics.sustained_events` | `F_t` uses the label joined on the displayed frame (`src_idx_shown`); the due-frame join is kept for a sensitivity analysis (feature-spec §7) |
| §6 monitors A (V0+V1) and B (V0+V1+N1+N2) | `analysis.monitors.crossfit` with prefixes | Logistic L2 (primary), gradient-boosted trees (secondary); C / depth / learning rate **and window W** chosen by inner grouped CV on training folds |
| §6 cross-fitting, 5 procedure folds, seed 20261112 | `evaluation.crossfit.procedure_folds`, asserted disjoint per fold | All tiers of a procedure in the same fold |
| §7.1 H1a ΔAUROC > 0, pooled T1–T5 | `analysis.rq1.h1ab` → `delta_auroc` | 2,000 procedure-level BCa resamples; one-sided p = share of resamples ≤ 0 |
| §7.1 H1b ΔAURC (A − B) > 0 | `rq1.delta_aurc` | Deferral confidence = −(failure score) |
| Holm over H1a, H1b; bands vs 0.02 | `evaluation.bootstrap.holm`, `BootResult.band` | Also flags CI width > 0.03 as *imprecise* (§10) |
| §7.1 H1c lead time at 1 false alarm/min | `rq1.h1c`, `lead_times`, `threshold_for_rate` | Run only if H1a holds |
| §7.1 H1d leave-one-tier-out | `rq1.h1d` | Training rows exclude the held-out tier; run only if H1a holds |
| §7.1 subgroup: nominal (T1) pixel quality | `rq1.nominal_quality_mask` | Central 95 % range of T1 steps on the *other* folds, for `v1_niqe`, `v1_blockiness_full`, `v1_freeze_px_W` |
| §5 transition-relaxed sensitivity (±2 s) | `rq1.transition_relaxed_mask` | |
| §7.2 H2a APS/RAPS coverage drop > 2 pp in T2–T5 | `analysis.rq2.h2a` | Calibrated on clean 33–40; coverage CIs by procedure bootstrap; ECE and NLL with CIs |
| §7.2 H2b telemetry-stratified Mondrian | `rq2.h2b`, `telemetry_strata`, `conformal.merge_small_strata` | Tertiles of `n1_loss_frac_W` × `n2_freeze_frac_W_decoder`, fit on training folds; loss-first codes; strata < 1,500 steps or < 4 procedures merged |
| §7.3 H3 at matched VMAF | `analysis.rq3`: `display_vmaf`, `matched_pairs`, `sustained_failure_rate`, `h3` | Band fixed from VMAF alone, before model outputs |
| §8 re-stream once, then drop and log | `scripts/run_study_streams.py` | `dropped.csv` |

## 2. What the dry run checks
`scripts/analysis_dry_run.py` simulates study tables (40 test procedures × T0–T5, clean calibration videos 33–40, RQ3 conditions) and runs every analysis above end to end:
- **effect scenario:** network telemetry carries failure information the pixels do not. H1a/H1b should be supported.
- **null scenario:** network features carry no failure information. H1a/H1b should not be supported.
- **null calibration:** 20 independent null datasets through the whole chain (simulation → cross-fitted monitors → BCa → Holm) to check the false-positive rate.

The simulator tests the *code*, not the science: its effect sizes are arbitrary.

## 3. Choices made in code where the pre-registration is silent (author to confirm)
| # | Item | Choice | Alternative |
|---|---|---|---|
| 1 | H1a/H1b one-sided p-value | Share of BCa resamples ≤ 0 | Invert the BCa interval |
| 2 | H1c lead time | Alarm on at onset → lead = how long it has been on (≤ 30 s); else −(delay to first alarm in the event); **missed event → −(event length)**. Alarms that switched off before onset do not count | Exclude missed events and report detection rate separately (both are reported; the paired comparison uses the definition here) |
| 3 | H1c false alarm | Alarm onset outside [event − 30 s, event end), per minute of event-free time; threshold set on the other folds' out-of-fold scores | |
| 4 | H2a decision | Point estimate of the coverage drop > 2 pp in any of T2–T5 (CIs reported) | Require the CI to exclude a 2 pp drop |
| 5 | RAPS parameters | λ = 0.01, k_reg = 1 | Tune on calibration data (would need a split) |
| 6 | H2b decision | All strata within 2 pp **and** Mondrian mean set size < global | |
| 7 | V0 window | *W* in 1-fps model steps (2 steps = 2 s) | |
| 8 | RQ3 VMAF | VMAF of the **25 Hz display sequence** (held frames repeated) against the source frame *due* at each tick; freezes and lateness therefore lower VMAF | VMAF of decoded frames against their own source frames (ignores freezes) |
| 9 | RQ3 rate | Fraction of steps inside sustained failure events (events per hour also reported) | Events per hour as primary |
| 10 | Label join | Displayed frame (pipeline-spec §5) | Due frame (sensitivity) |
| 11 | Monitor grids | Logistic C ∈ {0.01, 0.1, 1, 10}; GBM depth ∈ {3, 6} × learning rate ∈ {0.05, 0.15}, 150 iterations; W ∈ {0.5, 1, 2} s | In the dry run monitor B always chose C = 10 (grid edge); widen the grid if this recurs on real training folds, before the test analysis |
