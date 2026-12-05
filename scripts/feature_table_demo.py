#!/usr/bin/env python3
"""End-to-end demo: live stream -> receiver logs -> display -> 1-fps model taps -> feature table.

Synthetic barcoded video only (no clinical data, no phase model, so no V0 or q2err).
Streams T0 (clean; its decoded frames fit the NIQE pristine model) and T4 (LEO) with RTX on,
then writes one feature table per run and a short per-group summary.

    python scripts/feature_table_demo.py --seconds 30 --raw /tmp/ft_raw
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import cv2
import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from run_pipeline_pilot import DECODE_MARGIN_MS, run_condition  # noqa: E402
from src.data.framepack import FramePack  # noqa: E402
from src.features.assemble import MONITOR_INPUTS, feature_columns, step_table  # noqa: E402
from src.features.model_tap import model_taps, tap_images  # noqa: E402
from src.features.niqe import NIQEModel  # noqa: E402
from src.streaming.display import display_ticks  # noqa: E402

OUT = os.path.join(ROOT, "experiments", "pilots", "feature-table-synthetic")


def load_run(d):
    rx = os.path.join(d, "rx")
    frames = pd.read_csv(os.path.join(rx, "frames.csv"))
    ticks = display_ticks(frames, playout_ms=100 + DECODE_MARGIN_MS)
    thumbs = np.load(os.path.join(rx, "thumbs.npy"))[np.maximum(ticks["decoded_row"].to_numpy(), 0)]
    return dict(frames=frames, ticks=ticks, thumbs=thumbs, pack=FramePack(os.path.join(rx, "decoded")),
                packets=pd.read_csv(os.path.join(rx, "packets.csv")), jb=pd.read_csv(os.path.join(rx, "jb.csv")),
                events=pd.read_csv(os.path.join(rx, "decoder_events.csv")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--raw", default="/tmp/ft_raw")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    os.makedirs(OUT, exist_ok=True)
    runs = {}
    for j, cid in enumerate(["T0", "T4"]):
        d = os.path.join(a.raw, cid) if a.reuse else run_condition(cid, a.seconds, a.raw, 20261112 + j, 7600 + 20 * j)
        runs[cid] = load_run(d)
    # NIQE pristine model from clean decoded frames (in the study: clean training procedures only)
    t0 = runs["T0"]
    clean = [cv2.cvtColor(t0["pack"].image(i), cv2.COLOR_RGB2GRAY) for i in range(0, len(t0["pack"]), 50)]
    niqe = NIQEModel(patch=32).fit(clean)
    summary = {}
    for cid, r in runs.items():
        taps = model_taps(r["ticks"])
        table = step_table(taps, r["ticks"], r["frames"], r["packets"], r["jb"], r["events"], r["thumbs"],
                           tap_images=tap_images(r["pack"], taps), niqe_model=niqe)
        table.round(5).to_csv(os.path.join(OUT, f"{cid}_steps.csv"), index=False)
        summary[cid] = {"steps": len(table), "frames_decoded": len(r["frames"]),
                        "columns": {m: len(feature_columns(table, m)) for m in MONITOR_INPUTS},
                        "mean": {c: round(float(table[c].mean()), 4) for c in
                                 ["v1_freeze_px_W", "v1_flow_residual", "v1_blockiness_full", "v1_niqe",
                                  "n1_loss_frac_W", "n2_jb_lost_W", "n2_rtx_req_W", "n2_rtx_ok_frac_W",
                                  "n2_freeze_frac_W_decoder"]}}
    with open(os.path.join(OUT, "summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
