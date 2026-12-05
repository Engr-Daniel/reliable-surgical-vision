"""Cross-fitted reliability monitors for RQ1 (preregistration v1.1 §6).

- Learners: L2-regularised logistic regression (primary) and gradient-boosted trees
  (secondary). Hyperparameters **and the telemetry window W** are chosen by inner
  procedure-grouped cross-validation within the training folds only.
- Cross-fitting: 5 procedure-level folds (seeded); each monitor is trained on 4 folds (all
  tiers) and scores the held-out fold, so every row gets an out-of-fold failure score.
- Missing values (e.g. no RTCP report yet) are imputed with training medians plus a missing
  indicator inside the pipeline, so imputation statistics also come from training folds only.
"""
from __future__ import annotations

import itertools

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ..evaluation.crossfit import assert_disjoint
from ..evaluation.metrics import auroc

KEYS = {"proc", "cond", "step", "y", "F", "tick", "t_s", "src_idx_shown", "src_idx_due"}

GRIDS = {
    "logistic": [{"C": c} for c in (0.01, 0.1, 1.0, 10.0)],
    "gbm": [{"max_depth": d, "learning_rate": lr} for d in (3, 6) for lr in (0.05, 0.15)],
}


def columns(table: pd.DataFrame, prefixes) -> list:
    cols = [c for c in table.columns if c.split("_", 1)[0] in prefixes and c not in KEYS]
    assert not set(cols) & KEYS
    return cols


def make_model(kind: str, params: dict, seed: int = 0):
    if kind == "logistic":
        return make_pipeline(SimpleImputer(strategy="median", add_indicator=True), StandardScaler(),
                             LogisticRegression(C=params["C"], max_iter=2000))
    if kind == "gbm":
        return HistGradientBoostingClassifier(max_depth=params["max_depth"], learning_rate=params["learning_rate"],
                                              max_iter=150, random_state=seed)
    raise ValueError(kind)


def _score(model, X):
    return model.predict_proba(X)[:, 1]


def select(tables: dict, rows: np.ndarray, prefixes, kind: str, n_inner: int = 4, seed: int = 0):
    """Inner grouped CV over (W, hyperparameters) on ``rows`` (training folds). Returns best (W, params, score)."""
    any_t = next(iter(tables.values()))
    groups = any_t["proc"].to_numpy()[rows]
    y = any_t["F"].to_numpy()[rows]
    k = min(n_inner, len(np.unique(groups)))
    splits = list(GroupKFold(k).split(rows, y, groups))
    best = (None, None, -np.inf)
    for W, params in itertools.product(sorted(tables), GRIDS[kind]):
        t = tables[W]
        X = t[columns(t, prefixes)].to_numpy(float)[rows]
        sc = []
        for tr, va in splits:
            if len(np.unique(y[tr])) < 2 or len(np.unique(y[va])) < 2:
                continue
            m = make_model(kind, params, seed).fit(X[tr], y[tr])
            sc.append(auroc(_score(m, X[va]), y[va]))
        s = float(np.mean(sc)) if sc else -np.inf
        if s > best[2]:
            best = (W, params, s)
    return best


def crossfit(tables: dict, prefixes, folds: dict, kind: str = "logistic", train_filter=None, seed: int = 0,
             n_inner: int = 4) -> tuple[np.ndarray, list]:
    """Out-of-fold failure scores for every row. ``folds``: {proc: fold}.
    ``train_filter``: optional boolean row mask restricting which rows may be used for training
    (H1d leaves one tier out of training this way)."""
    t0 = next(iter(tables.values()))
    proc = t0["proc"].to_numpy()
    fold_of = np.array([folds[p] for p in proc])
    oof = np.full(len(t0), np.nan)
    info = []
    for f in sorted(set(fold_of)):
        test = fold_of == f
        train = ~test if train_filter is None else (~test & train_filter)
        assert_disjoint(set(proc[train]), set(proc[test]))
        rows = np.flatnonzero(train)
        W, params, inner = select(tables, rows, prefixes, kind, n_inner, seed)
        t = tables[W]
        X = t[columns(t, prefixes)].to_numpy(float)
        m = make_model(kind, params, seed).fit(X[rows], t["F"].to_numpy()[rows])
        oof[test] = _score(m, X[test])
        info.append({"fold": int(f), "W": W, "params": params, "inner_auroc": round(inner, 4),
                     "n_train": int(len(rows)), "n_test": int(test.sum())})
    return oof, info
