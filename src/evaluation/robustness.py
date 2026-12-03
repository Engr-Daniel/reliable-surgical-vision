"""Robustness evaluation over a grid of damage types and severities (Module 6, also usable in M5).

For each (kind, severity) the same validation frames are damaged and scored. Besides
accuracy and macro-F1, we report calibration under damage: ECE, NLL, mean confidence and
**overconfidence** = mean confidence − accuracy. A model that gets worse *and* stays
confident is the dangerous case for a live system, and the case a failure monitor must catch.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import torch

from ..data.datasets import FrameDataset
from ..interpret import degrade
from ..models.transforms import eval_transform
from .metrics import ece, nll
from .phase_metrics import phase_report


def sample_index(frames_dir, vids, per_video=50) -> pd.DataFrame:
    ds = FrameDataset(frames_dir, vids)
    rows = []
    for v in vids:
        idx = np.flatnonzero(ds.index.vid.to_numpy() == v)
        rows += [int(i) for i in idx[np.linspace(0, len(idx) - 1, min(per_video, len(idx))).astype(int)]]
    return ds.index.iloc[rows].reset_index(drop=True)


@torch.no_grad()
def _probs(model, images, tf, device, bs=64):
    out = []
    for j in range(0, len(images), bs):
        x = torch.stack([tf(im) for im in images[j:j + bs]]).to(device)
        out.append(model(x)["phase_logits"].float().softmax(-1).cpu().numpy())
    return np.concatenate(out)


def evaluate_grid(models: dict, frames_dir, vids, kinds=degrade.KINDS, severities=(0, 1, 2, 3, 4), per_video=50,
                  size=(224, 400), device=None, seed=0) -> pd.DataFrame:
    """models: {name: PhaseToolNet}. Returns one row per (model, kind, severity).
    Severity 0 is the clean frame (reported once per model as kind='clean')."""
    from ..data.framepack import FramePack

    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    idx = sample_index(frames_dir, vids, per_video)
    packs = {}

    def img(v, t):
        if v not in packs:
            packs[v] = FramePack(f"{frames_dir}/video{v:02d}")
        return packs[v].image(t)

    clean = [img(int(v), int(t)) for v, t in zip(idx.vid, idx.t)]
    prev = [img(int(v), max(int(t) - 1, 0)) for v, t in zip(idx.vid, idx.t)]
    y = idx.phase.to_numpy()
    tf = eval_transform(size)
    conds = [("clean", 0, clean, float("inf"))]
    for k in kinds:
        for s in severities:
            if s == 0:
                continue
            d = [degrade.apply(a, k, s, p, seed=seed + i) for i, (a, p) in enumerate(zip(clean, prev))]
            conds.append((k, s, d, degrade.psnr_pooled(clean, d)))
    rows = []
    for name, m in models.items():
        m = m.eval().to(device)
        p_clean = None
        for kind, sev, images, ps in conds:
            p = _probs(m, images, tf, device)
            if p_clean is None:
                p_clean = p
            rep = phase_report({v: (y[idx.vid.to_numpy() == v], p[idx.vid.to_numpy() == v].argmax(1))
                                for v in np.unique(idx.vid)})
            conf = p.max(1)
            acc = float(np.mean(p.argmax(1) == y))
            rows.append({"model": name, "kind": kind, "severity": sev, "psnr_db": round(ps, 2), "n": len(y),
                         "accuracy": acc, "macro_f1": rep["frame_macro_f1"], "ece": ece(p, y), "nll": nll(p, y),
                         "mean_conf": float(conf.mean()), "overconfidence": float(conf.mean() - acc),
                         "flip_vs_clean": float(np.mean(p.argmax(1) != p_clean.argmax(1)))})
    return pd.DataFrame(rows)


def compare(grid: pd.DataFrame, baseline: str, other: str) -> pd.DataFrame:
    """Per condition: other − baseline for accuracy, macro-F1, ECE and overconfidence."""
    cols = ["accuracy", "macro_f1", "ece", "overconfidence"]
    a = grid[grid.model == baseline].set_index(["kind", "severity"])[cols]
    b = grid[grid.model == other].set_index(["kind", "severity"])[cols]
    return (b - a).add_prefix("delta_").round(4)
