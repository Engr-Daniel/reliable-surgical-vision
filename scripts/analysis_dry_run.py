#!/usr/bin/env python3
"""Dry run of the complete pre-registered analysis on simulated study tables (no clinical data).

Two scenarios:
- ``effect``: telemetry carries failure information the pixels do not (H1a should be supported);
- ``null``:   telemetry adds nothing beyond the pixels (H1a should not be supported).

Writes experiments/dry-run/<scenario>.json and experiments/dry-run/README.md (summary table).

    python scripts/analysis_dry_run.py              # both scenarios, H1d included (~15 min on 2 CPUs)
    python scripts/analysis_dry_run.py --fast       # skips H1d and the GBM secondary
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src.analysis import rq1, rq2, rq3  # noqa: E402
from src.analysis.monitors import crossfit  # noqa: E402
from src.analysis.simulate import simulate_study  # noqa: E402
from src.evaluation.crossfit import CHOLEC80_TEST, procedure_folds  # noqa: E402

A, B = ("v0", "v1"), ("v0", "v1", "n1", "n2")
OUT = os.path.join(ROOT, "experiments", "dry-run")


def run(scenario: str, effect: float, fast: bool, n_steps: int, n_boot: int, seed: int = 20261112) -> dict:
    t0 = time.time()
    null = scenario == "null"
    tables, calib, r3_table, vmaf = simulate_study(n_steps=n_steps, telemetry_effect=effect, seed=seed,
                                                   loss_vs_compression=0.0 if null else 0.6, net_sees_visible=not null)
    T = tables[1.0]
    folds = procedure_folds(CHOLEC80_TEST)
    res = {"scenario": scenario, "telemetry_effect": effect, "n_steps_per_run": n_steps, "n_boot": n_boot}
    sa, info_a = crossfit(tables, A, folds, "logistic")
    sb, info_b = crossfit(tables, B, folds, "logistic")
    res["monitor_selection"] = {"A": info_a, "B": info_b}
    res["H1ab_primary_logistic"] = rq1.h1ab(sa, sb, T, n_boot)
    nominal = rq1.nominal_quality_mask(T, folds, ["v1_niqe", "v1_blockiness_full", "v1_freeze_px_W"])
    res["subgroup_nominal_pixel_quality"] = rq1.h1ab(sa, sb, T, n_boot, mask=nominal)
    res["sensitivity_transition_relaxed"] = rq1.h1ab(sa, sb, T, n_boot, mask=rq1.transition_relaxed_mask(T))
    h1a_holds = res["H1ab_primary_logistic"]["H1a_delta_auroc"]["holm_reject"]
    if h1a_holds:
        res["H1c_lead_time"] = rq1.h1c(sa, sb, T, folds, n_boot=n_boot)
        if not fast:
            res["H1d_leave_one_tier_out"] = rq1.h1d(tables, T, A, B, folds, n_boot=n_boot)
    else:
        res["H1c_H1d"] = "not run: H1a not supported (preregistration §9)"
    if not fast:
        ga, _ = crossfit(tables, A, folds, "gbm")
        gb, _ = crossfit(tables, B, folds, "gbm")
        res["H1ab_secondary_gbm"] = rq1.h1ab(ga, gb, T, n_boot)
    res["H2a"] = rq2.h2a(calib, T, n_boot)
    res["H2b"] = rq2.h2b(T, folds)
    rates = rq3.sustained_failure_rate(r3_table)
    pairs = rq3.matched_pairs(vmaf)
    res["RQ3"] = {"vmaf_means": {k: round(v, 2) for k, v in vmaf.items()}, **rq3.h3(rates, pairs, n_boot=n_boot)}
    res["runtime_s"] = round(time.time() - t0, 1)
    return res


def null_calibration(n_sets: int, n_steps: int, n_boot: int):
    """Type-I error of the whole H1a/H1b chain (simulation, cross-fitted monitors, BCa, Holm)."""
    folds = procedure_folds(CHOLEC80_TEST)
    rows = []
    for k in range(n_sets):
        tables, *_ = simulate_study(n_steps=n_steps, telemetry_effect=0.0, rq3=False, seed=1000 + k,
                                    net_sees_visible=False)
        sa, _ = crossfit(tables, A, folds, "logistic")
        sb, _ = crossfit(tables, B, folds, "logistic")
        h = rq1.h1ab(sa, sb, tables[1.0], n_boot)
        rows.append({"seed": 1000 + k, "delta_auroc": h["H1a_delta_auroc"]["estimate"],
                     "H1a_reject": h["H1a_delta_auroc"]["holm_reject"], "H1b_reject": h["H1b_delta_aurc"]["holm_reject"]})
        print(rows[-1], flush=True)
    import pandas as pd

    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(OUT, "null_calibration.csv"), index=False)
    print("false-positive rate H1a:", df.H1a_reject.mean(), "H1b:", df.H1b_reject.mean(), "n =", len(df))


def summary_md(results: list) -> str:
    rows = []
    for r in results:
        h = r["H1ab_primary_logistic"]
        rows.append(f"| {r['scenario']} | {h['H1a_delta_auroc']['estimate']:.4f} [{h['H1a_delta_auroc']['ci95'][0]:.4f}, "
                    f"{h['H1a_delta_auroc']['ci95'][1]:.4f}] | {h['H1a_delta_auroc']['holm_reject']} | {h['H1a_delta_auroc']['band']} | "
                    f"{h['H1b_delta_aurc']['estimate']:.4f} [{h['H1b_delta_aurc']['ci95'][0]:.4f}, {h['H1b_delta_aurc']['ci95'][1]:.4f}] | "
                    f"{h['H1b_delta_aurc']['holm_reject']} | {r['H2a']['methods']['APS']['max_drop_pp_T2_T5']} | {r['H2b']['H2b_holds']} | "
                    f"{r['RQ3'].get('H3_holds')} |")
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--steps", type=int, default=300)
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--null-calibration", type=int, default=0, metavar="N",
                    help="also simulate N null datasets (H1a/H1b only) and report the false-positive rate")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    if a.null_calibration:
        null_calibration(a.null_calibration, a.steps, a.n_boot)
        return
    results = []
    for scenario, effect in (("effect", 3.0), ("null", 0.0)):
        r = run(scenario, effect, a.fast, a.steps, a.n_boot)
        with open(os.path.join(OUT, f"{scenario}.json"), "w") as fh:
            json.dump(r, fh, indent=1, default=str)
        results.append(r)
        print(scenario, json.dumps(r["H1ab_primary_logistic"], default=str), f"{r['runtime_s']} s", flush=True)
    with open(os.path.join(OUT, "summary_rows.md"), "w") as fh:
        fh.write(summary_md(results) + "\n")


if __name__ == "__main__":
    main()
