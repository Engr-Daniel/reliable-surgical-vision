"""Synthetic study tables for dry-running the full pre-registered analysis (no clinical data).

The point is to test the *analysis code* before any real data exist: does it run end to end,
does it find an effect that is planted, and does it stay quiet when there is none?

Generative story per (procedure, condition):
- a phase sequence (7 phases in order, random durations);
- network trouble episodes whose frequency grows with the condition's severity. Each episode
  has a pixel-visible part ``v`` (freezes, artefacts) and a hidden part ``h`` (trouble the
  receiver can see in its transport logs before or without visible damage);
- frame failure: logit = base + 2.5·v + ``telemetry_effect``·h, plus extra risk near phase
  transitions;
- features: V0 from the simulated model probabilities, V1 = noisy views of ``v``, N1/N2 = noisy
  views of ``h`` and (if ``net_sees_visible``) of ``v``.
- **Null scenario** (``telemetry_effect`` = 0, ``net_sees_visible`` = False): the network
  features depend only on ``h`` and noise, and ``h`` does not affect failure, so they carry no
  failure information at all. H1a should then be supported in about 2.5 % of datasets (the
  one-sided level), which ``scripts/analysis_dry_run.py --null-calibration`` checks.
- RQ3 conditions: VMAF falls with bitrate cap (compression) and with loss; at matched VMAF,
  ``loss_vs_compression`` adds failure risk under loss.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..features.model_features import v0_features

SEVERITY = {"T0": 0.0, "T1": 0.05, "T2": 0.3, "T3": 0.9, "T4": 0.6, "T5": 0.7}
RQ3_LOSS = {"C-loss0p5": 0.25, "C-loss1": 0.45, "C-loss2": 0.7, "C-loss4": 0.95}
RQ3_COMP = {"C-bw8": 0.1, "C-bw4": 0.3, "C-bw2": 0.6, "C-bw1": 0.9}
WINDOWS = (0.5, 1.0, 2.0)


def _phases(g, n):
    d = g.dirichlet(np.full(7, 3.0)) * n
    d = np.maximum(d.astype(int), 5)
    y = np.repeat(np.arange(7), d)[:n]
    return np.r_[y, np.full(n - len(y), 6)] if len(y) < n else y


def _episodes(g, n, sev):
    """Binary trouble process: on/off Markov chain, on-rate grows with severity."""
    on = np.zeros(n)
    p_start, p_stop = 0.004 + 0.08 * sev, 0.2
    s = 0
    for t in range(n):
        s = (g.random() < p_start) if s == 0 else (g.random() > p_stop)
        on[t] = s
    return on


def _smooth(x, w_steps):
    return pd.Series(x).rolling(max(1, int(round(w_steps))), min_periods=1).mean().to_numpy()


def simulate_run(g, proc, cond, n, sev, telemetry_effect, extra_logit=0.0, base=-3.0, net_sees_visible=True):
    y = _phases(np.random.default_rng(proc), n)  # same phase sequence in every condition of a procedure
    trouble = _episodes(g, n, sev)
    visible = trouble * (g.random(n) < 0.35)                      # some trouble reaches the pixels
    hidden = np.roll(trouble, 2) * (1 - visible)                  # the rest is seen only in transport logs, earlier
    near_tr = np.zeros(n)
    for c in np.flatnonzero(np.diff(y)) + 1:
        near_tr[max(0, c - 3):c + 3] = 1
    logit = base + 2.5 * visible + telemetry_effect * hidden + 1.2 * near_tr + extra_logit
    F = (g.random(n) < 1 / (1 + np.exp(-logit))).astype(int)
    # model probabilities: confident when right, less so when wrong; damage makes it over-confident
    conc = np.where(F == 1, 5.2, 6.0) + 4.0 * visible
    pred = np.where(F == 1, (y + g.integers(1, 7, n)) % 7, y)
    probs = np.stack([g.dirichlet(np.r_[np.ones(6), conc[t]]) for t in range(n)])
    probs = _place(probs, pred)
    rows = {"proc": proc, "cond": cond, "step": np.arange(n), "y": y, "F": F}
    for k in range(7):
        rows[f"prob_{k}"] = probs[:, k]
    base_df = pd.DataFrame(rows)
    v0 = v0_features(probs).add_prefix("v0_")
    nv = visible if net_sees_visible else np.zeros(n)
    tables = {}
    for W in WINDOWS:
        ws = W * 4  # windows are in 0.25 s units inside this toy model
        f = pd.DataFrame({
            "v1_freeze_px_W": _smooth(visible + 0.3 * g.random(n), ws),
            "v1_niqe": 5 + 3 * visible + g.normal(0, 1.0, n),
            "v1_flow_residual": 2 + 2 * np.r_[0, np.abs(np.diff(visible))] + g.normal(0, 0.5, n),
            "v1_blockiness_full": 1.2 + 0.4 * visible + g.normal(0, 0.15, n),
            "n1_loss_frac_W": np.maximum(_smooth(0.02 * (hidden + nv) + g.normal(0, 0.006, n), ws), 0),
            "n1_jitter_ms": 5 + 20 * _smooth(hidden, ws) + g.normal(0, 3, n),
            "n2_jb_lost_W": np.maximum(_smooth(3 * (hidden + nv) + g.normal(0, 1, n), ws), 0),
            "n2_freeze_frac_W_decoder": np.clip(_smooth(nv + 0.5 * hidden + g.normal(0, 0.1, n), ws), 0, 1),
            "n2_rtx_ok_frac_W": np.clip(1 - 0.6 * _smooth(hidden, ws) + g.normal(0, 0.1, n), 0, 1),
        })
        tables[W] = pd.concat([base_df, v0, f], axis=1)
    return tables


def _place(dir_probs, pred):
    """Move the Dirichlet's concentrated last component to the predicted class."""
    n, k = dir_probs.shape
    out = np.empty_like(dir_probs)
    for t in range(n):
        order = [c for c in range(k) if c != pred[t]] + [pred[t]]
        out[t, order] = dir_probs[t]
    return out


def simulate_study(test_procs=range(41, 81), calib_procs=range(33, 41), n_steps=300, telemetry_effect=2.0,
                   loss_vs_compression=0.6, rq3=True, seed=20261112, net_sees_visible=True):
    """Returns (tables {W: test table}, calib table (clean 33–40), rq3 table, rq3 VMAF means)."""
    g = np.random.default_rng(seed)
    parts = {W: [] for W in WINDOWS}
    for p in test_procs:
        for c, sev in SEVERITY.items():
            for W, t in simulate_run(g, p, c, n_steps, sev, telemetry_effect, net_sees_visible=net_sees_visible).items():
                parts[W].append(t)
    tables = {W: pd.concat(v, ignore_index=True) for W, v in parts.items()}
    calib = pd.concat([simulate_run(g, p, "T0", n_steps, 0.0, telemetry_effect, net_sees_visible=net_sees_visible)[1.0] for p in calib_procs],
                      ignore_index=True)
    rq3_rows, vmaf = [], {}
    if rq3:
        for c, sev in {**RQ3_LOSS, **RQ3_COMP}.items():
            extra = loss_vs_compression * sev if c in RQ3_LOSS else 0.0
            for p in test_procs:
                rq3_rows.append(simulate_run(g, p, c, n_steps, sev, telemetry_effect, extra_logit=extra,
                                             net_sees_visible=net_sees_visible)[1.0])
            vmaf[c] = 95 - 40 * sev + g.normal(0, 0.5)
    rq3_table = pd.concat(rq3_rows, ignore_index=True) if rq3_rows else None
    return tables, calib, rq3_table, vmaf
