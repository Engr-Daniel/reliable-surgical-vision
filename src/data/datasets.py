"""PyTorch datasets for the two training stages (Module 1, used by Modules 2–3).

Stage 1 (Colab GPU): ``FrameDataset`` serves single 1-fps frames + phase (+ tool) labels
for fine-tuning the image backbone.
Stage 2 (CPU is enough): ``FeatureSequenceDataset`` serves one whole procedure at a time
as a (T, D) feature matrix + (T,) labels for the causal temporal model.

Both index by procedure id, so a split is always a list of procedures; leakage across
splits is checked with ``assert_disjoint``.
"""
from __future__ import annotations

import os

import numpy as np
import pandas as pd

from .cholec80 import PHASES, TOOLS
from .framepack import FramePack
from ..evaluation.crossfit import assert_disjoint


def phase_class_weights(labels: np.ndarray, n_classes: int = len(PHASES)) -> np.ndarray:
    """Median-frequency balancing weights (Eigen & Fergus 2015), as used by TeCNO.

    w_c = median(freq) / freq_c, so rare phases (e.g. ClippingCutting) weigh more and the
    loss does not let the model ignore them.
    """
    counts = np.bincount(labels, minlength=n_classes).astype(float)
    freq = counts / counts.sum()
    freq[freq == 0] = np.nan
    w = np.nanmedian(freq) / freq
    return np.nan_to_num(w, nan=0.0)


class FrameDataset:
    """Map-style dataset over (procedure, second) pairs. Torch-compatible without importing torch."""

    def __init__(self, frames_dir: str, vids: list[int], transform=None, with_tools: bool = True):
        self.frames_dir, self.vids, self.transform, self.with_tools = frames_dir, list(vids), transform, with_tools
        self.packs = {}
        rows = []
        for v in self.vids:
            lab = pd.read_csv(os.path.join(frames_dir, f"video{v:02d}.labels.csv"))
            lab.insert(0, "vid", v)
            rows.append(lab)
        self.index = pd.concat(rows, ignore_index=True)
        self.phase = self.index["phase"].to_numpy()
        self.tools = self.index[TOOLS].to_numpy(np.float32) if with_tools and all(t in self.index for t in TOOLS) else None

    def __len__(self):
        return len(self.index)

    def _pack(self, v):
        if v not in self.packs:
            self.packs[v] = FramePack(os.path.join(self.frames_dir, f"video{v:02d}"))
        return self.packs[v]

    def __getitem__(self, i):
        r = self.index.iloc[i]
        img = self._pack(int(r.vid)).image(int(r.t))
        if self.transform is not None:
            img = self.transform(img)
        item = {"image": img, "phase": int(self.phase[i]), "vid": int(r.vid), "t": int(r.t)}
        if self.tools is not None:
            item["tools"] = self.tools[i]
        return item

    def class_weights(self):
        return phase_class_weights(self.phase)


class FeatureSequenceDataset:
    """One item = one whole procedure: features (T, D) float32, phase (T,), vid."""

    def __init__(self, feature_dir: str, frames_dir: str, vids: list[int]):
        self.items = []
        for v in vids:
            feats = np.load(os.path.join(feature_dir, f"video{v:02d}.npy")).astype(np.float32)
            lab = pd.read_csv(os.path.join(frames_dir, f"video{v:02d}.labels.csv"))
            n = min(len(feats), len(lab))
            self.items.append((feats[:n], lab["phase"].to_numpy()[:n], v))

    def __len__(self):
        return len(self.items)

    def __getitem__(self, i):
        f, y, v = self.items[i]
        return {"features": f, "phase": y, "vid": v}


def make_splits(train, val, test):
    for a, b in ((train, val), (train, test), (val, test)):
        assert_disjoint(a, b)
    return {"train": list(train), "val": list(val), "test": list(test)}
