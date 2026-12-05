"""RQ1 hypothesis tests (preregistration v1.1 §7.1).

All inference resamples procedures (all tiers and steps of a procedure together), with
2,000 BCa resamples, through ``src.evaluation.bootstrap.cluster_bootstrap``.

- H1a: ΔAUROC = AUROC(B) − AUROC(A) for frame failure, pooled over T1–T5, > 0.
- H1b: ΔAURC = AURC(A) − AURC(B) for selective deferral, > 0 (B defers better).
  Confidence for deferral = −(monitor failure score): the most trusted steps are kept first.
- Holm across H1a and H1b; interpretation bands against the 0.02 margin for H1a.
- H1c (secondary, only if H1a holds): alarm lead time for sustained failure events.
- H1d (secondary, only if H1a holds): leave-one-tier-out.
- Pre-specified subgroup: steps whose pixel quality is in the nominal (T1) range.
- Sensitivity: exclude ±2 s around ground-truth phase transitions.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..evaluation.bootstrap import BootResult, cluster_bootstrap, holm
from ..evaluation.metrics import SortedScores, sustained_events, transition_mask
from .monitors import crossfit

MARGIN = 0.02
IMPAIRED = ("T1", "T2", "T3", "T4", "T5")


class _SortedAURC:
    """AURC under procedure weights with a fixed sort order (fast inside the bootstrap)."""

    def __init__(self, confidence, error, group):
        order = np.argsort(-np.asarray(confidence, float), kind="mergesort")
        self.e = np.asarray(error, float)[order]
        self.g = np.asarray(group)[order]

    def __call__(self, gw):
        w = gw[self.g]
        cw = np.cumsum(w)
        if cw[-1] <= 0:
            return np.nan
        risk = np.cumsum(w * self.e) / np.where(cw > 0, cw, 1)
        return float(np.sum(w / cw[-1] * risk))


def _codes(proc):
    u, g = np.unique(proc, return_inverse=True)
    return g, len(u)


def delta_auroc(score_a, score_b, fail, proc, n_boot=2000, seed=20261112) -> BootResult:
    g, n = _codes(proc)
    A, B = SortedScores(score_a, fail, g), SortedScores(score_b, fail, g)
    return cluster_bootstrap(lambda w: B.auroc(w) - A.auroc(w), n, n_boot, seed=seed)


def delta_aurc(score_a, score_b, fail, proc, n_boot=2000, seed=20261112) -> BootResult:
    g, n = _codes(proc)
    A, B = _SortedAURC(-np.asarray(score_a), fail, g), _SortedAURC(-np.asarray(score_b), fail, g)
    return cluster_bootstrap(lambda w: A(w) - B(w), n, n_boot, seed=seed)


def _fmt(r: BootResult, margin=None) -> dict:
    d = {"estimate": round(r.estimate, 5), "ci95": [round(r.lo, 5), round(r.hi, 5)],
         "p_one_sided": round(r.p_one_sided, 5), "ci_width": round(r.hi - r.lo, 5)}
    if margin is not None:
        d["band"] = r.band(margin)
        d["imprecise"] = bool(r.hi - r.lo > 0.03)  # §10: CI wider than 0.03 -> reported as imprecise
    return d


def h1ab(score_a, score_b, table: pd.DataFrame, n_boot=2000, seed=20261112, mask=None) -> dict:
    m = table["cond"].isin(IMPAIRED).to_numpy().copy()
    if mask is not None:
        m &= np.asarray(mask, bool)
    F, proc = table["F"].to_numpy()[m], table["proc"].to_numpy()[m]
    a, b = np.asarray(score_a)[m], np.asarray(score_b)[m]
    r_a = delta_auroc(a, b, F, proc, n_boot, seed)
    r_b = delta_aurc(a, b, F, proc, n_boot, seed)
    rej = holm({"H1a": r_a.p_one_sided, "H1b": r_b.p_one_sided})
    return {"n_steps": int(m.sum()), "n_procedures": int(len(np.unique(proc))), "failure_rate": round(float(F.mean()), 4),
            "H1a_delta_auroc": {**_fmt(r_a, MARGIN), "holm_reject": rej["H1a"]},
            "H1b_delta_aurc": {**_fmt(r_b), "holm_reject": rej["H1b"]}}


# ---------------------------------------------------------------- H1c lead time
def _runs(table):
    return table.groupby(["proc", "cond"], sort=False).indices


def _alarm_onsets(score, thr):
    above = np.asarray(score) > thr
    return np.flatnonzero(above & ~np.r_[False, above[:-1]])


def false_alarm_rate(score, table, thr, min_len=2, lookback=30) -> float:
    """False alarm onsets per minute of event-free time. An onset is false if it is not inside a
    sustained failure event or within ``lookback`` s before one."""
    fa, minutes = 0, 0.0
    for idx in _runs(table).values():
        f = table["F"].to_numpy()[idx]
        near = np.zeros(len(idx), bool)
        for s, e in sustained_events(f, min_len):
            near[max(0, s - lookback):e] = True
        fa += int((~near[_alarm_onsets(score[idx], thr)]).sum())
        minutes += (~near).sum() / 60.0
    return fa / max(minutes, 1e-9)


def threshold_for_rate(score, table, rate=1.0, **kw) -> float:
    """Smallest threshold whose false-alarm rate is <= ``rate`` per minute (searched on quantiles)."""
    qs = np.unique(np.quantile(score, np.linspace(0.5, 0.9999, 200)))
    for q in qs:
        if false_alarm_rate(score, table, q, **kw) <= rate:
            return float(q)
    return float(qs[-1])


def lead_times(score, table, thr, min_len=2, lookback=30) -> pd.DataFrame:
    """One row per sustained failure event.

    - If the alarm is on at the event onset, lead = how long it has been on (capped at
      ``lookback`` s): a warning before the onset.
    - Otherwise lead = −(delay until the first alarm during the event): a late detection.
    - A missed event gets lead = −(event length), so missing is never better than a late alarm.
    An alarm that switched off before the onset is not counted as a warning for this event."""
    rows = []
    for (p, c), idx in _runs(table).items():
        f = table["F"].to_numpy()[idx]
        above = np.asarray(score[idx]) > thr
        for s, e in sustained_events(f, min_len):
            if above[s]:
                start = s
                while start > 0 and above[start - 1] and s - start < lookback:
                    start -= 1
                lead, det = float(s - start), True
            else:
                hit = np.flatnonzero(above[s:e])
                lead, det = (float(-hit[0]), True) if len(hit) else (float(-(e - s)), False)
            rows.append({"proc": p, "cond": c, "onset": int(s), "length": int(e - s), "lead_s": lead, "detected": det})
    return pd.DataFrame(rows)


def _wmedian(x, w):
    o = np.argsort(x)
    x, w = np.asarray(x)[o], np.asarray(w)[o]
    c = np.cumsum(w)
    return float(x[np.searchsorted(c, 0.5 * c[-1])]) if c[-1] > 0 else np.nan


def h1c(score_a, score_b, table, folds, rate=1.0, n_boot=2000, seed=20261112) -> dict:
    """Thresholds per held-out fold are set on the *other* folds' out-of-fold scores
    (training folds only) to give ``rate`` false alarms per minute."""
    fold_of = table["proc"].map(folds).to_numpy()
    imp = table["cond"].isin(IMPAIRED).to_numpy()
    leads = {}
    for name, s in (("A", np.asarray(score_a)), ("B", np.asarray(score_b))):
        parts = []
        for f in np.unique(fold_of):
            tr, te = (fold_of != f) & imp, (fold_of == f) & imp
            thr = threshold_for_rate(s[tr], table[tr].reset_index(drop=True), rate)
            lt = lead_times(s[te], table[te].reset_index(drop=True), thr)
            parts.append(lt.assign(thr=thr))
        leads[name] = pd.concat(parts, ignore_index=True)
    la, lb = leads["A"], leads["B"]
    g, n = _codes(la["proc"].to_numpy())
    r = cluster_bootstrap(lambda w: _wmedian(lb["lead_s"], w[g]) - _wmedian(la["lead_s"], w[g]), n, n_boot, seed=seed)
    return {"n_events": int(len(la)), "median_lead_A_s": _wmedian(la["lead_s"], np.ones(len(la))),
            "median_lead_B_s": _wmedian(lb["lead_s"], np.ones(len(lb))),
            "detected_A": round(float(la["detected"].mean()), 4) if len(la) else None,
            "detected_B": round(float(lb["detected"].mean()), 4) if len(lb) else None,
            "delta_median_lead_s": _fmt(r)}


# ---------------------------------------------------------------- H1d, subgroup, sensitivity
def h1d(tables, table, prefixes_a, prefixes_b, folds, kind="logistic", n_boot=2000, seed=20261112) -> dict:
    out = {}
    cond = table["cond"].to_numpy()
    for tier in IMPAIRED:
        keep = cond != tier
        sa, _ = crossfit(tables, prefixes_a, folds, kind, train_filter=keep, seed=seed)
        sb, _ = crossfit(tables, prefixes_b, folds, kind, train_filter=keep, seed=seed)
        m = cond == tier
        r = delta_auroc(sa[m], sb[m], table["F"].to_numpy()[m], table["proc"].to_numpy()[m], n_boot, seed)
        out[tier] = _fmt(r)
    out["n_tiers_positive"] = int(sum(out[t]["estimate"] > 0 for t in IMPAIRED))
    out["supported"] = out["n_tiers_positive"] >= 4
    return out


def nominal_quality_mask(table: pd.DataFrame, folds: dict, cols, q=(0.025, 0.975)) -> np.ndarray:
    """Steps whose pixel-quality features all lie inside the central 95 % range of T1 steps.
    Ranges are taken from T1 steps of the *other* folds, so the subgroup definition is cross-fitted."""
    fold_of = table["proc"].map(folds).to_numpy()
    t1 = (table["cond"] == "T1").to_numpy()
    out = np.zeros(len(table), bool)
    for f in np.unique(fold_of):
        ref = table[(fold_of != f) & t1]
        ok = np.ones(int((fold_of == f).sum()), bool)
        sub = table[fold_of == f]
        for c in cols:
            lo, hi = ref[c].quantile(q[0]), ref[c].quantile(q[1])
            ok &= sub[c].between(lo, hi).to_numpy()
        out[fold_of == f] = ok
    return out


def transition_relaxed_mask(table: pd.DataFrame, radius: int = 2) -> np.ndarray:
    keep = np.ones(len(table), bool)
    for idx in _runs(table).values():
        keep[idx] = ~transition_mask(table["y"].to_numpy()[idx], radius)
    return keep
