"""Ablations of the causal MS-TCN (Module 4).

An ablation changes ONE thing relative to a reference configuration and measures the
effect over several seeds. A difference smaller than the seed-to-seed spread is not a
finding. Every variant is trained on 1–32 and scored on 33–40; test videos are never used.

    python -m src.tuning.ablations --features ... --frames ... --out runs/m4/ablations --seeds 3
"""
from __future__ import annotations

import argparse
import os
from dataclasses import asdict

import numpy as np
import pandas as pd

from ..data.datasets import FeatureSequenceDataset
from ..models.train_tcn import TCNConfig, train

# name -> overrides relative to the reference (TCNConfig defaults)
VARIANTS = {
    "reference (2 stages, 8 layers, smoothing)": {},
    "1 stage": {"n_stages": 1},
    "3 stages": {"n_stages": 3},
    "4 stages": {"n_stages": 4},
    "6 layers (RF 127 s/stage)": {"n_layers": 6},
    "10 layers (RF 2047 s/stage)": {"n_layers": 10},
    "no smoothing loss (TeCNO)": {"smooth_lambda": 0.0},
    "no class weighting": {"class_weighting": False},
    "input dropout 0.3": {"input_dropout": 0.3},
}

METRICS = ["frame_accuracy", "frame_macro_f1", "video_accuracy_mean", "edit_score_mean", "pred_switches_per_hour"]


def run(feature_dir, frames_dir, out_dir, seeds=(0, 1, 2), variants=None, base: TCNConfig | None = None) -> pd.DataFrame:
    base = base or TCNConfig()
    variants = variants or VARIANTS
    os.makedirs(out_dir, exist_ok=True)
    tr = FeatureSequenceDataset(feature_dir, frames_dir, base.train_vids)
    va = FeatureSequenceDataset(feature_dir, frames_dir, base.val_vids)
    rows = []
    for name, over in variants.items():
        for s in seeds:
            cfg = TCNConfig(**{**asdict(base), **over, "seed": base.seed + s})
            ck = train(cfg, feature_dir, frames_dir, None, verbose=False, datasets=(tr, va))
            rows.append({"variant": name, "seed": s, "best_epoch": ck["epoch"], **{m: ck["val"][m] for m in METRICS}})
    raw = pd.DataFrame(rows)
    raw.to_csv(os.path.join(out_dir, "ablations_raw.csv"), index=False)
    agg = raw.groupby("variant", sort=False)[METRICS].agg(["mean", "std"])
    agg.columns = [f"{m}_{s}" for m, s in agg.columns]
    ref = raw[raw.variant == next(iter(variants))].set_index("seed")["frame_macro_f1"]
    # paired by seed: same seed -> same initialisation stream and video order
    agg["delta_macro_f1_vs_ref"] = [
        float(np.mean(raw[raw.variant == v].set_index("seed")["frame_macro_f1"] - ref)) for v in agg.index]
    agg = agg.round(4)
    agg.to_csv(os.path.join(out_dir, "ablations_summary.csv"))
    return agg


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, default=3)
    a = ap.parse_args()
    print(run(a.features, a.frames, a.out, seeds=tuple(range(a.seeds))).to_string())


if __name__ == "__main__":
    main()
