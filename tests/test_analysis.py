"""Pre-registered analysis code (src/analysis): monitors, RQ1, RQ2, RQ3 on small simulated tables."""
import numpy as np
import pandas as pd
import pytest

from src.analysis import rq1, rq2, rq3
from src.analysis.monitors import KEYS, columns, crossfit
from src.analysis.simulate import simulate_study
from src.evaluation.crossfit import procedure_folds

PROCS = list(range(41, 53))


@pytest.fixture(scope="module")
def study():
    tables, calib, r3, vmaf = simulate_study(test_procs=PROCS, calib_procs=range(33, 37), n_steps=120,
                                             telemetry_effect=4.0, seed=3)
    return tables, calib, r3, vmaf, procedure_folds(PROCS, n_folds=4)


def test_columns_never_include_keys(study):
    t = study[0][1.0]
    for pre in (("v0", "v1"), ("v0", "v1", "n1", "n2"), ("n1", "n2")):
        cols = columns(t, pre)
        assert cols and not set(cols) & KEYS and "cond" not in cols


def test_crossfit_out_of_fold(study):
    tables, *_, folds = study
    oof, info = crossfit({1.0: tables[1.0], 2.0: tables[2.0]}, ("v0", "v1"), folds, n_inner=3)
    assert not np.isnan(oof).any() and len(info) == 4
    assert all(i["W"] in (1.0, 2.0) for i in info)


def test_delta_auroc_and_aurc_signs():
    g = np.random.default_rng(0)
    proc = np.repeat(np.arange(30), 200)
    F = (g.random(len(proc)) < 0.2).astype(int)
    a = g.normal(size=len(F)) + 0.5 * F
    b = a + 1.0 * F  # strictly more informative
    r = rq1.delta_auroc(a, b, F, proc, n_boot=300)
    assert r.estimate > 0 and r.lo > 0
    assert rq1.delta_auroc(a, a, F, proc, n_boot=200).estimate == pytest.approx(0, abs=1e-12)
    assert rq1.delta_aurc(a, b, F, proc, n_boot=200).estimate > 0  # B defers better -> AURC(A) - AURC(B) > 0


def test_h1ab_reports_bands_and_holm(study):
    tables, *_, folds = study
    t = tables[1.0]
    sa, _ = crossfit({1.0: t}, ("v0", "v1"), folds, n_inner=3)
    sb, _ = crossfit({1.0: t}, ("v0", "v1", "n1", "n2"), folds, n_inner=3)
    h = rq1.h1ab(sa, sb, t, n_boot=200)
    assert h["n_procedures"] == len(PROCS) and set(h) >= {"H1a_delta_auroc", "H1b_delta_aurc"}
    assert h["H1a_delta_auroc"]["band"] in {"practically relevant gain", "detectable gain; practical relevance not established",
                                            "no detectable gain", "any gain is below the practical margin"}
    sub = rq1.h1ab(sa, sb, t, n_boot=100, mask=rq1.transition_relaxed_mask(t))
    assert sub["n_steps"] < h["n_steps"]


def test_lead_times_definition():
    t = pd.DataFrame({"proc": 1, "cond": "T3", "F": [0] * 10 + [1] * 5 + [0] * 10 + [1] * 4 + [0] * 5})
    score = np.zeros(len(t))
    score[7:15] = 1.0   # alarm 3 s before the first event
    lt = rq1.lead_times(score, t, thr=0.5, lookback=30)
    assert lt.lead_s.tolist() == [3.0, -4.0]  # second event missed: lead = -(length)
    assert lt.detected.tolist() == [True, False]


def test_false_alarm_threshold_is_monotone(study):
    t = study[0][1.0]
    s = np.random.default_rng(0).random(len(t))
    lo = rq1.false_alarm_rate(s, t, 0.5)
    hi = rq1.false_alarm_rate(s, t, 0.95)
    assert hi < lo
    thr = rq1.threshold_for_rate(s, t, rate=1.0)
    assert rq1.false_alarm_rate(s, t, thr) <= 1.0


def test_nominal_mask_is_cross_fitted(study):
    t = study[0][1.0]
    folds = study[4]
    m = rq1.nominal_quality_mask(t, folds, ["v1_niqe"])
    assert 0.5 < m[t.cond.eq("T1").to_numpy()].mean() <= 1.0
    assert m[t.cond.eq("T3").to_numpy()].mean() < m[t.cond.eq("T1").to_numpy()].mean()


def test_h2a_clean_coverage_near_nominal(study):
    tables, calib, *_ = study
    r = rq2.h2a(calib, tables[1.0], n_boot=100)
    t0 = r["methods"]["APS"]["per_tier"]["T0"]["coverage"]
    assert abs(t0 - 0.9) < 0.05
    assert set(r["calibration"]) == {"T0", "T1", "T2", "T3", "T4", "T5"}


def test_telemetry_strata_loss_first_and_h2b_runs(study):
    t = study[0][1.0]
    codes = rq2.telemetry_strata(t, t)
    assert codes.min() >= 0 and codes.max() <= 8
    hi_loss = t[rq2.LOSS_COL] > t[rq2.LOSS_COL].quantile(0.9)
    assert codes[hi_loss.to_numpy()].mean() > codes[~hi_loss.to_numpy()].mean()
    r = rq2.h2b(t, study[4], min_n=200, min_groups=3)
    assert r["strata"] and "H2b_holds" in r


def test_rq3_matching_and_h3(study):
    *_, r3, vmaf, _ = study
    pairs = rq3.matched_pairs(vmaf, tol=3.0)
    assert all(abs(d) <= 3.0 for *_, d in pairs)
    rates = rq3.sustained_failure_rate(r3)
    assert ((rates.frac_in_events >= 0) & (rates.frac_in_events <= 1)).all()
    res = rq3.h3(rates, pairs or [("C-loss1", "C-bw4", 0.0)], n_boot=200)
    assert res["n_procedures"] == len(PROCS)
    assert rq3.h3(rates, [])["H3_holds"] is None
