"""Synthetic stand-in for exported backbone features (tests and the M3 demo; no clinical data).

Each procedure walks through the 7 phases in order with random durations. Each second gets
a feature vector = phase prototype + noise, built so that a single-frame classifier is
imperfect in the same ways a real one is:

- noise is time-correlated (AR(1)), so errors come in short bursts, not single frames;
- phases 3 (gallbladder dissection) and 5 (cleaning & coagulation) have nearly the same
  prototype: they *look* alike and differ mainly in *when* they occur.

A frame classifier must confuse 3 and 5; a temporal model can separate them by order.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

N_PHASES = 7


def prototypes(dim: int, seed: int = 0, lookalike: float = 0.9) -> np.ndarray:
    g = np.random.default_rng(seed)
    p = g.normal(size=(N_PHASES, dim))
    p[5] = lookalike * p[3] + np.sqrt(1 - lookalike ** 2) * p[5]  # 5 looks like 3
    return p / np.linalg.norm(p, axis=1, keepdims=True) * np.sqrt(dim)


def make_sequence(vid: int, protos: np.ndarray, mean_len: int = 600, noise: float = 1.6, rho: float = 0.8,
                  seed: int = 0):
    g = np.random.default_rng(seed * 1000 + vid)
    dur = np.maximum(20, (g.dirichlet(np.full(N_PHASES, 3.0)) * mean_len * N_PHASES / 2).astype(int))
    y = np.repeat(np.arange(N_PHASES), dur)
    dim = protos.shape[1]
    e = np.empty((len(y), dim))
    e[0] = g.normal(size=dim)
    for t in range(1, len(y)):
        e[t] = rho * e[t - 1] + np.sqrt(1 - rho ** 2) * g.normal(size=dim)
    x = protos[y] + noise * np.sqrt(dim) / 4 * e
    return x.astype(np.float16), y


def write_dataset(feature_dir: str, frames_dir: str, vids, dim: int = 64, seed: int = 0, **kw):
    os.makedirs(feature_dir, exist_ok=True)
    os.makedirs(frames_dir, exist_ok=True)
    protos = prototypes(dim, seed)
    for v in vids:
        x, y = make_sequence(v, protos, seed=seed, **kw)
        np.save(os.path.join(feature_dir, f"video{v:02d}.npy"), x)
        pd.DataFrame({"t": np.arange(len(y)), "phase": y}).to_csv(
            os.path.join(frames_dir, f"video{v:02d}.labels.csv"), index=False)
