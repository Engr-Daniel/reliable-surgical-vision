"""Hyperparameter search for the causal MS-TCN with Optuna (Module 4).

Protocol (see docs/modules/M4-tuning-and-optimisation.md §2):
- The search never sees videos 33–40. Each trial is scored by **inner 4-fold
  procedure-level cross-validation on videos 1–32** (train on 24, validate on 8).
- After the search, the best configuration is retrained once on 1–32 with early stopping
  on 33–40, and its 33–40 score is reported as the held-out estimate. Because 33–40 was not
  used to choose the hyperparameters, that estimate is not inflated by the search.
- Test videos 41–80 are never touched.

Search: TPE sampler (Bayesian-style: models which regions of the space score well) and a
median pruner (a trial whose running fold average falls below the median of earlier trials
at the same fold is stopped early). Studies are stored in SQLite, so an interrupted search
resumes where it stopped.

    python -m src.tuning.optuna_tcn --features ... --frames ... --out runs/m4/optuna --trials 40
"""
from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict

import numpy as np
import optuna

from ..data.datasets import FeatureSequenceDataset
from ..evaluation.crossfit import CHOLEC80_TRAIN, CHOLEC80_VAL
from ..models.train_tcn import TCNConfig, train

SEARCH_SPACE_DOC = {
    "n_stages": "int 1..4",
    "n_layers": "int 6..11 (receptive field per stage 127..4095 s)",
    "ch": "categorical 32, 64, 128",
    "dropout": "float 0.1..0.7",
    "input_dropout": "float 0.0..0.5",
    "lr": "log-float 1e-4..3e-3",
    "weight_decay": "log-float 1e-6..1e-2",
    "smooth_lambda": "float 0.0..0.3",
}


def suggest(trial: optuna.Trial, base: TCNConfig) -> TCNConfig:
    d = asdict(base)
    d.update(
        n_stages=trial.suggest_int("n_stages", 1, 4),
        n_layers=trial.suggest_int("n_layers", 6, 11),
        ch=trial.suggest_categorical("ch", [32, 64, 128]),
        dropout=trial.suggest_float("dropout", 0.1, 0.7),
        input_dropout=trial.suggest_float("input_dropout", 0.0, 0.5),
        lr=trial.suggest_float("lr", 1e-4, 3e-3, log=True),
        weight_decay=trial.suggest_float("weight_decay", 1e-6, 1e-2, log=True),
        smooth_lambda=trial.suggest_float("smooth_lambda", 0.0, 0.3),
    )
    return TCNConfig(**d)


def inner_folds(vids, k: int = 4, seed: int = 20261112) -> list:
    """Procedure-level folds: each video is in exactly one inner validation fold."""
    v = np.random.default_rng(seed).permutation(list(vids))
    return [sorted(int(x) for x in v[i::k]) for i in range(k)]


class Objective:
    def __init__(self, feature_dir, frames_dir, tune_vids=CHOLEC80_TRAIN, k=4, base: TCNConfig | None = None):
        self.base = base or TCNConfig(epochs=60, patience=10)
        self.folds = inner_folds(tune_vids, k)
        self.all = {it["vid"]: it for it in FeatureSequenceDataset(feature_dir, frames_dir, list(tune_vids))}
        self.feature_dir, self.frames_dir = feature_dir, frames_dir

    def _ds(self, vids):
        return [self.all[v] for v in vids]

    def __call__(self, trial: optuna.Trial) -> float:
        cfg = suggest(trial, self.base)
        scores, epochs = [], []
        for i, val in enumerate(self.folds):
            trn = [v for f in self.folds if f is not val for v in f]
            fold_cfg = TCNConfig(**{**asdict(cfg), "train_vids": trn, "val_vids": val})
            ck = train(fold_cfg, self.feature_dir, self.frames_dir, None, verbose=False,
                       datasets=(self._ds(trn), self._ds(val)))
            scores.append(ck["val"]["frame_macro_f1"])
            epochs.append(ck["epoch"])
            trial.report(float(np.mean(scores)), i)
            if trial.should_prune():
                raise optuna.TrialPruned()
        trial.set_user_attr("fold_scores", [round(s, 4) for s in scores])
        trial.set_user_attr("best_epochs", epochs)
        return float(np.mean(scores))


def run_study(feature_dir, frames_dir, out_dir, n_trials=40, base: TCNConfig | None = None, tune_vids=CHOLEC80_TRAIN,
              k=4, seed=20261112, study_name="tcn") -> optuna.Study:
    os.makedirs(out_dir, exist_ok=True)
    storage = f"sqlite:///{os.path.join(out_dir, 'study.db')}"
    study = optuna.create_study(study_name=study_name, storage=storage, load_if_exists=True, direction="maximize",
                                sampler=optuna.samplers.TPESampler(seed=seed, n_startup_trials=min(10, n_trials)),
                                pruner=optuna.pruners.MedianPruner(n_startup_trials=5, n_warmup_steps=1))
    remaining = n_trials - len([t for t in study.trials if t.state.is_finished()])
    if remaining > 0:
        study.optimize(Objective(feature_dir, frames_dir, tune_vids, k, base), n_trials=remaining)
    study.trials_dataframe().to_csv(os.path.join(out_dir, "trials.csv"), index=False)
    return study


def refit_best(study: optuna.Study, feature_dir, frames_dir, out_dir, base: TCNConfig | None = None,
               train_vids=CHOLEC80_TRAIN, val_vids=CHOLEC80_VAL) -> dict:
    """Retrain the best configuration on 1–32, early-stop and report on 33–40 (held out from the search)."""
    base = base or TCNConfig()
    cfg = TCNConfig(**{**asdict(base), **study.best_params, "train_vids": list(train_vids), "val_vids": list(val_vids)})
    ck = train(cfg, feature_dir, frames_dir, os.path.join(out_dir, "refit"), verbose=False)
    summary = {"best_params": study.best_params, "inner_cv_macro_f1": study.best_value,
               "heldout_33_40": {k: ck["val"][k] for k in ["frame_accuracy", "frame_macro_f1", "video_accuracy_mean",
                                                            "edit_score_mean", "pred_switches_per_hour"]},
               "n_trials": len(study.trials),
               "n_pruned": sum(t.state == optuna.trial.TrialState.PRUNED for t in study.trials)}
    with open(os.path.join(out_dir, "best.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--trials", type=int, default=40)
    a = ap.parse_args()
    study = run_study(a.features, a.frames, a.out, a.trials)
    print(json.dumps(refit_best(study, a.features, a.frames, a.out), indent=1))
    try:
        imp = optuna.importance.get_param_importances(study)
        print("parameter importance (fANOVA):", {k: round(v, 3) for k, v in imp.items()})
    except Exception as e:  # needs enough completed trials
        print("importance not available:", e)


if __name__ == "__main__":
    main()
