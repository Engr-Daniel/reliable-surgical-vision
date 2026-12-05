"""V0: model-internal monitor features from the online phase model's outputs (feature-spec §1).

Input: the temporal model's per-step probabilities (1 fps, causal), shape (T, C).
All features at step t use steps <= t only.

Temperature scaling (Guo et al., ICML 2017) is fitted once on clean Cholec80 videos 33–40
(the pre-registered calibration set) and then frozen: one scalar T divides the log-probabilities
before the softmax. It changes confidence, never the argmax.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

EPS = 1e-12


def _log(p):
    return np.log(np.clip(p, EPS, 1.0))


def apply_temperature(probs: np.ndarray, temperature: float) -> np.ndarray:
    z = _log(probs) / temperature
    z = z - z.max(-1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(-1, keepdims=True)


def fit_temperature(probs: np.ndarray, labels: np.ndarray, bounds=(0.05, 20.0)) -> float:
    """Scalar T minimising NLL of the labels (searched on log T)."""
    y = np.asarray(labels)

    def nll(log_t):
        q = apply_temperature(probs, float(np.exp(log_t)))
        return -float(np.mean(np.log(np.clip(q[np.arange(len(y)), y], EPS, 1.0))))

    r = minimize_scalar(nll, bounds=np.log(bounds), method="bounded")
    return float(np.exp(r.x))


def v0_features(probs: np.ndarray, window_steps: int = 2, ensemble: list | None = None) -> pd.DataFrame:
    """probs (T, C), already temperature-scaled. ``window_steps`` is W in 1-fps model steps
    (2 = the pre-registered 2 s window). ``ensemble``: optional list of (T, C) arrays from
    TCN heads trained with different seeds (M1 only)."""
    p = np.asarray(probs, float)
    T = len(p)
    srt = np.sort(p, axis=1)
    pred = p.argmax(1)
    changed = np.r_[False, pred[1:] != pred[:-1]].astype(float)
    run = np.zeros(T)
    for t in range(1, T):
        run[t] = 0 if changed[t] else run[t - 1] + 1
    kl = np.r_[0.0, np.sum(p[1:] * (_log(p[1:]) - _log(p[:-1])), axis=1)]
    out = pd.DataFrame({
        "msp": srt[:, -1],
        "entropy": -np.sum(p * _log(p), axis=1),
        "margin": srt[:, -1] - srt[:, -2],
        "change_rate_W": pd.Series(changed).rolling(window_steps, min_periods=1).mean().to_numpy(),
        "run_len": run,
        "kl_prev": kl,
    })
    if ensemble is not None and len(ensemble) >= 2:
        votes = np.stack([np.asarray(e).argmax(1) for e in ensemble])  # (H, T)
        h = len(votes)
        dis = np.zeros(T)
        for i in range(h):
            for j in range(i + 1, h):
                dis += votes[i] != votes[j]
        out["ens_disagree"] = dis / (h * (h - 1) / 2)
    return out
