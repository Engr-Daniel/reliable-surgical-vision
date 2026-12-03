"""How damage travels through the causal temporal model (Module 5; feeds RQ3).

A frozen display repeats the last good frame, so the backbone feature is constant for the
length of the freeze. ``freeze_response`` injects such a freeze into a feature sequence and
measures, per stage, how far the predicted distribution moves away from the clean run:
when it starts, how large it gets, and how long the model needs to recover after
the freeze ends. Causality means nothing can change before the freeze; the receptive field
bounds how long the memory of the freeze can last.

``effective_receptive_field`` asks a different question: the *theoretical* receptive
field is 1,021 s, but how much does the output actually depend on inputs k seconds ago?
It averages |d logit_t / d x_{t-k}| over time points (Luo et al., NeurIPS 2016, for CNNs).
"""
from __future__ import annotations

import numpy as np
import torch

from ..models.tcn import CausalMSTCN


def inject_freeze(feats: np.ndarray, t0: int, length: int) -> np.ndarray:
    """feats (T, D): seconds t0 .. t0+length-1 repeat the feature of second t0-1."""
    if not (1 <= t0 and t0 + length <= len(feats)):
        raise ValueError(f"freeze [{t0}, {t0 + length}) does not fit in a sequence of {len(feats)} s")
    out = feats.copy()
    out[t0:t0 + length] = feats[t0 - 1]
    return out


@torch.no_grad()
def stage_probs(model: CausalMSTCN, feats: np.ndarray) -> np.ndarray:
    """(S, T, C) probabilities of every stage for a (T, D) feature sequence."""
    model.eval()
    x = torch.from_numpy(np.asarray(feats, np.float32)).T.unsqueeze(0)
    return np.stack([o[0].softmax(0).T.numpy() for o in model(x)])


def freeze_response(model: CausalMSTCN, feats: np.ndarray, t0: int, length: int, tol: float = 0.05) -> dict:
    """Total-variation distance between frozen and clean predictions, per stage and second.
    recovery_s: seconds after the freeze ends until the distance stays below ``tol``."""
    clean = stage_probs(model, feats)
    frozen = stage_probs(model, inject_freeze(feats, t0, length))
    tv = 0.5 * np.abs(frozen - clean).sum(-1)  # (S, T)
    end = t0 + length
    res = {"tv": tv, "t0": t0, "length": length, "stages": []}
    for s in range(tv.shape[0]):
        after = tv[s, end:]
        bad = np.flatnonzero(after >= tol)
        res["stages"].append({
            "max_tv_before": float(tv[s, :t0].max()) if t0 > 0 else 0.0,
            "mean_tv_during": float(tv[s, t0:end].mean()),
            "max_tv": float(tv[s].max()),
            "pred_changed_frac_during": float(np.mean(frozen[s, t0:end].argmax(-1) != clean[s, t0:end].argmax(-1))),
            "recovery_s": int(bad[-1] + 1) if len(bad) else 0,
        })
    return res


def effective_receptive_field(model: CausalMSTCN, feats: np.ndarray, t_points=None, stage: int = -1,
                              max_lag: int | None = None) -> np.ndarray:
    """Mean |gradient| of the predicted-class logit at time t w.r.t. the input at t-k,
    normalised to sum to 1 over lags k = 0..max_lag."""
    model.eval()
    T = len(feats)
    rf = model.receptive_field()
    max_lag = max_lag or min(rf, T) - 1
    t_points = t_points if t_points is not None else np.linspace(max_lag, T - 1, 8).astype(int)
    x = torch.from_numpy(np.asarray(feats, np.float32)).T.unsqueeze(0).requires_grad_(True)
    acc = np.zeros(max_lag + 1)
    for t in t_points:
        x.grad = None
        out = model(x)[stage][0, :, t]
        out[out.argmax()].backward()
        g = x.grad[0].abs().sum(0).numpy()  # (T,)
        lags = t - np.arange(max(0, t - max_lag), t + 1)
        acc[lags] += g[max(0, t - max_lag):t + 1]
    return acc / max(acc.sum(), 1e-12)


def lag_quantile(erf: np.ndarray, q: float = 0.9) -> int:
    """Smallest lag that contains a fraction q of the gradient mass."""
    return int(np.searchsorted(np.cumsum(erf), q))
