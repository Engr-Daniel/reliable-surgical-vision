"""RQ2 analyses (preregistration v1.1 §7.2): conformal coverage and calibration under impairment.

- H2a: APS and RAPS sets (1 − α = 0.90) calibrated on clean Cholec80 33–40; marginal coverage
  per tier on the test procedures. H2a holds if coverage falls by more than 2 percentage points
  in at least one of T2–T5. ECE (15 bins) and NLL per tier are reported with procedure-level
  bootstrap CIs.
- H2b: Mondrian conformal with strata from binned receiver telemetry (tertiles of N1 loss and
  N2 freeze fraction; cut points fit on training folds; codes ordered loss-first so small strata
  merge along the loss axis), cross-fitted over the test procedures, against global
  recalibration on the same mixed-tier training folds. H2b holds if every stratum's coverage is
  within 2 pp of nominal and the Mondrian mean set size is smaller than the global one.

RAPS regularisation (λ = 0.01, k_reg = 1) follows the RAPS paper's defaults for small label
sets; it is fixed here before any data and recorded in feature-spec §7.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..evaluation.bootstrap import cluster_bootstrap
from ..evaluation.metrics import ece, nll
from ..uncertainty.conformal import MondrianConformal, SplitConformal, coverage, merge_small_strata

ALPHA = 0.10
RAPS = {"lam": 0.01, "k_reg": 1}
LOSS_COL, FREEZE_COL = "n1_loss_frac_W", "n2_freeze_frac_W_decoder"


def probs_of(table: pd.DataFrame) -> np.ndarray:
    cols = sorted([c for c in table.columns if c.startswith("prob_")], key=lambda c: int(c.split("_")[1]))
    return table[cols].to_numpy(float)


def _codes(proc):
    u, g = np.unique(proc, return_inverse=True)
    return g, len(u)


def _boot_mean(values, proc, n_boot, seed):
    g, n = _codes(proc)
    v = np.asarray(values, float)
    return cluster_bootstrap(lambda w: float(np.sum(w[g] * v) / np.sum(w[g])), n, n_boot, seed=seed)


def _boot_stat(fn, proc, n_boot, seed):
    g, n = _codes(proc)
    return cluster_bootstrap(lambda w: fn(w[g]), n, n_boot, seed=seed)


def _w_ece(p, y, w, n_bins=15):
    conf, correct = p.max(1), (p.argmax(1) == y).astype(float)
    bins = np.minimum((conf * n_bins).astype(int), n_bins - 1)
    tot = w.sum()
    return float(sum(abs(np.sum(w[m] * correct[m]) - np.sum(w[m] * conf[m])) / tot
                     for b in range(n_bins) if (m := bins == b).any()))


def h2a(calib: pd.DataFrame, test: pd.DataFrame, n_boot=2000, seed=20261112) -> dict:
    """calib: clean rows of videos 33–40; test: test-procedure rows of all tiers."""
    pc, yc = probs_of(calib), calib["y"].to_numpy()
    out = {"nominal": 1 - ALPHA, "methods": {}}
    for name, kw in (("APS", {}), ("RAPS", RAPS)):
        cp = SplitConformal(ALPHA, seed=seed, **kw).fit(pc, yc)
        per = {}
        for cond, t in test.groupby("cond", sort=True):
            p, y = probs_of(t), t["y"].to_numpy()
            member = cp.predict(p)
            hit = member[np.arange(len(y)), y].astype(float)
            r = _boot_mean(hit, t["proc"].to_numpy(), n_boot, seed)
            per[cond] = {"coverage": round(r.estimate, 4), "ci95": [round(r.lo, 4), round(r.hi, 4)],
                         "drop_pp": round(100 * (1 - ALPHA - r.estimate), 2), "mean_set_size": round(float(member.sum(1).mean()), 3)}
        drops = [per[c]["drop_pp"] for c in ("T2", "T3", "T4", "T5") if c in per]
        out["methods"][name] = {"per_tier": per, "max_drop_pp_T2_T5": max(drops) if drops else None,
                                "H2a_holds": bool(drops and max(drops) > 2.0)}
    calib_q = {}
    for cond, t in test.groupby("cond", sort=True):
        p, y, proc = probs_of(t), t["y"].to_numpy(), t["proc"].to_numpy()
        e = _boot_stat(lambda w: _w_ece(p, y, w), proc, n_boot, seed)
        lp = -np.log(np.clip(p[np.arange(len(y)), y], 1e-12, 1))
        nl = _boot_mean(lp, proc, n_boot, seed)
        calib_q[cond] = {"ece": round(e.estimate, 4), "ece_ci95": [round(e.lo, 4), round(e.hi, 4)],
                         "nll": round(nl.estimate, 4), "nll_ci95": [round(nl.lo, 4), round(nl.hi, 4)]}
    out["calibration"] = calib_q
    return out


def telemetry_strata(train: pd.DataFrame, rows: pd.DataFrame) -> np.ndarray:
    """3 × 3 strata codes (loss tertile × freeze tertile), loss-first: code = 3·loss_bin + freeze_bin.
    Cut points come from ``train`` only. Ties (many zero-loss steps) collapse bins rather than split them."""
    def bins(col):
        cuts = np.unique(np.quantile(train[col].to_numpy(float), [1 / 3, 2 / 3]))
        return np.searchsorted(cuts, rows[col].to_numpy(float), side="right")
    return 3 * bins(LOSS_COL) + bins(FREEZE_COL)


def h2b(test: pd.DataFrame, folds: dict, min_n=1500, min_groups=4, seed=20261112) -> dict:
    fold_of = test["proc"].map(folds).to_numpy()
    p_all, y_all = probs_of(test), test["y"].to_numpy()
    member_m = np.zeros(p_all.shape, bool)
    member_g = np.zeros(p_all.shape, bool)
    strata = np.zeros(len(test), int)
    for f in np.unique(fold_of):
        tr, te = fold_of != f, fold_of == f
        s_tr = telemetry_strata(test[tr], test[tr])
        s_te = telemetry_strata(test[tr], test[te])
        merged = merge_small_strata(s_tr, test["proc"].to_numpy()[tr], min_n, min_groups)
        remap = {int(a): int(b) for a, b in zip(s_tr, merged)}
        known = np.unique(merged)
        # a test code never seen in training maps to the nearest lower merged code
        s_te = np.array([remap.get(int(c), int(known[known <= c].max()) if (known <= c).any() else int(known.min()))
                         for c in s_te])
        mc = MondrianConformal(ALPHA, seed=seed).fit(p_all[tr], y_all[tr], merged)
        member_m[te] = mc.predict(p_all[te], s_te)
        member_g[te] = SplitConformal(ALPHA, seed=seed).fit(p_all[tr], y_all[tr]).predict(p_all[te])
        strata[te] = s_te
    per = {}
    for s in np.unique(strata):
        m = strata == s
        per[int(s)] = {"n": int(m.sum()), "procedures": int(test["proc"][m].nunique()),
                       "coverage_mondrian": round(coverage(member_m[m], y_all[m]), 4),
                       "coverage_global": round(coverage(member_g[m], y_all[m]), 4)}
    dev = max(abs(v["coverage_mondrian"] - (1 - ALPHA)) for v in per.values())
    size_m, size_g = float(member_m.sum(1).mean()), float(member_g.sum(1).mean())
    return {"strata": per, "max_abs_deviation_pp": round(100 * dev, 2),
            "mean_set_size_mondrian": round(size_m, 3), "mean_set_size_global": round(size_g, 3),
            "H2b_holds": bool(dev <= 0.02 and size_m < size_g)}
