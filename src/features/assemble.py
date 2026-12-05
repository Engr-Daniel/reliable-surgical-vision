"""Assemble the per-step monitor feature table (feature-spec §6).

One row per 1-fps model step of one procedure × condition run. Columns:
- keys (never features): ``step``, ``tick``, ``t_s``, ``src_idx_shown``, ``src_idx_due``;
- ``v0_*`` model-internal, ``v1_*`` pixel-only, ``n1_*`` network, ``n2_*`` transport/decoder.

Monitor input sets are selected by prefix (``MONITOR_INPUTS``), so a monitor can never be
handed a feature from a group it is not allowed to see. Everything here takes receiver logs
only: no function accepts a manifest, emulator fate table or condition label (leakage rules
1–2, tested by signature inspection).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .receiver_features import e2e_delay_ntp, n1_features, n2_features, v1_features
from .temporal_pixel import feat_drift, flow_features

KEYS = ["step", "tick", "t_s", "src_idx_shown", "src_idx_due"]
GROUPS = ("v0", "v1", "n1", "n2")
MONITOR_INPUTS = {
    "A_video_only": ("v0", "v1"),
    "B_full": ("v0", "v1", "n1", "n2"),
    "V0_only": ("v0",),
    "V0_N1": ("v0", "n1"),
    "V0_N2": ("v0", "n2"),
    "N1_N2_only": ("n1", "n2"),
}


def step_table(taps: pd.DataFrame, ticks: pd.DataFrame, frames: pd.DataFrame, packets: pd.DataFrame,
               jb: pd.DataFrame, events: pd.DataFrame, thumbs_per_tick: np.ndarray,
               v0: pd.DataFrame | None = None, embeddings: np.ndarray | None = None,
               tap_images: list | None = None, niqe_model=None, q2err: np.ndarray | None = None,
               window_s: float = 1.0) -> pd.DataFrame:
    """taps: ``model_taps(ticks)``; frames: receiver frames.csv; thumbs_per_tick: (n_ticks, h, w)
    grey thumbnails of the displayed frame at each tick. Optional inputs add V0 (model outputs
    per step), ``feat_drift`` (backbone embeddings per step), ``niqe`` (tap images + a fitted
    NIQEModel) and ``q2err`` (cross-fitted predictor outputs per step)."""
    out = taps[KEYS].reset_index(drop=True).copy()
    k = taps["tick"].to_numpy()

    def add(prefix, df, rows=None):
        d = df.iloc[rows].reset_index(drop=True) if rows is not None else df.reset_index(drop=True)
        for c in d.columns:
            out[f"{prefix}_{c}"] = d[c].to_numpy()

    # V1: pixels only
    v1 = v1_features(thumbs_per_tick, window_s)
    add("v1", v1, k)
    add("v1", flow_features(thumbs_per_tick), k)
    rows = np.maximum(taps["decoded_row"].to_numpy(), 0)
    for c in ("blockiness", "lap_var"):
        if c in frames:
            out[f"v1_{c}_full"] = frames[c].to_numpy(float)[rows]
    if tap_images is not None and niqe_model is not None:
        import cv2

        out["v1_niqe"] = [niqe_model.score(cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)) for im in tap_images]
    if embeddings is not None:
        out["v1_feat_drift"] = feat_drift(embeddings)
    if q2err is not None:
        out["v1_q2err"] = np.asarray(q2err, float)
    # N1 / N2: receiver transport logs
    add("n1", n1_features(packets, taps["t_s"].to_numpy(), window_s))
    n2 = n2_features(ticks, jb, events, packets, window_s)
    # e2e delay from display_ticks uses the sender manifest clock, so it is dropped; the feature
    # comes from the receiver-side RTCP-SR mapping instead (NaN before the first report)
    add("n2", n2.drop(columns=[c for c in ("e2e_delay_ms",) if c in n2]), k)
    if "capture_ntp_ns" in frames:
        out["n2_e2e_delay_ms"] = e2e_delay_ntp(ticks, frames)[k]
    # V0: model outputs
    if v0 is not None:
        add("v0", v0)
    return out


def feature_columns(table: pd.DataFrame, monitor: str) -> list:
    allowed = MONITOR_INPUTS[monitor]
    return [c for c in table.columns if c.split("_", 1)[0] in allowed and c not in KEYS]


class Standardiser:
    """Standardise on training folds only. Missing values are carried forward within a run;
    leading gaps are filled with the training mean, and an ``*_missing`` indicator is added."""

    def fit(self, table: pd.DataFrame, cols: list) -> "Standardiser":
        x = table[cols].astype(float)
        self.cols = cols
        self.mean = x.mean()
        self.std = x.std().replace(0, 1.0).fillna(1.0)
        return self

    def transform(self, table: pd.DataFrame, run_col: str | None = None) -> pd.DataFrame:
        x = table[self.cols].astype(float)
        miss = x.isna()
        x = x.groupby(table[run_col]).ffill() if run_col else x.ffill()
        x = x.fillna(self.mean)
        z = (x - self.mean) / self.std
        for c in self.cols:
            if miss[c].any():
                z[f"{c}_missing"] = miss[c].astype(float).to_numpy()
        return z
