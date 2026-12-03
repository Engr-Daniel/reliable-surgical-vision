"""Dataset card statistics for extracted Cholec80 frames (Module 1).

Reads only the per-video ``*.labels.csv`` and ``*.json`` written by ``extract.py``.

    python -m src.data.stats --frames /content/drive/MyDrive/rsv/frames --out docs/dataset-card
"""
from __future__ import annotations

import argparse
import glob
import json
import os

import numpy as np
import pandas as pd

from .cholec80 import PHASES, TOOLS
from ..evaluation.crossfit import CHOLEC80_TEST, CHOLEC80_TRAIN, CHOLEC80_VAL


def load_labels(frames_dir: str) -> pd.DataFrame:
    parts = []
    for p in sorted(glob.glob(os.path.join(frames_dir, "video*.labels.csv"))):
        vid = int(os.path.basename(p)[5:7])
        df = pd.read_csv(p)
        df.insert(0, "vid", vid)
        parts.append(df)
    if not parts:
        raise FileNotFoundError(f"no *.labels.csv in {frames_dir}")
    out = pd.concat(parts, ignore_index=True)
    out["split"] = np.select([out.vid.isin(CHOLEC80_TRAIN), out.vid.isin(CHOLEC80_VAL), out.vid.isin(CHOLEC80_TEST)],
                             ["train", "val", "test"], "other")
    return out


def phase_table(lab: pd.DataFrame) -> pd.DataFrame:
    """Share of seconds per phase, by split (class imbalance)."""
    t = (lab.groupby(["split", "phase"]).size().unstack(0).fillna(0))
    t.index = [PHASES[i] for i in t.index]
    return (t / t.sum()).round(4)


def segments(lab: pd.DataFrame) -> pd.DataFrame:
    """One row per contiguous phase segment: vid, phase, start_s, dur_s."""
    rows = []
    for vid, g in lab.groupby("vid"):
        ph = g["phase"].to_numpy()
        cut = np.r_[0, np.flatnonzero(ph[1:] != ph[:-1]) + 1, len(ph)]
        for a, b in zip(cut[:-1], cut[1:]):
            rows.append((vid, int(ph[a]), int(a), int(b - a)))
    return pd.DataFrame(rows, columns=["vid", "phase", "start_s", "dur_s"])


def transition_matrix(lab: pd.DataFrame) -> pd.DataFrame:
    seg = segments(lab)
    m = np.zeros((len(PHASES), len(PHASES)), int)
    for _, g in seg.groupby("vid"):
        p = g["phase"].to_numpy()
        for a, b in zip(p[:-1], p[1:]):
            m[a, b] += 1
    return pd.DataFrame(m, index=PHASES, columns=PHASES)


def card(frames_dir: str) -> dict:
    lab = load_labels(frames_dir)
    metas = [json.load(open(p)) for p in sorted(glob.glob(os.path.join(frames_dir, "video*.json")))]
    seg = segments(lab)
    per_video = lab.groupby("vid").size()
    out = {
        "videos": int(lab.vid.nunique()),
        "sampled_frames": int(len(lab)),
        "duration_min": {"mean": round(per_video.mean() / 60, 1), "min": round(per_video.min() / 60, 1),
                         "max": round(per_video.max() / 60, 1)},
        "phase_share_by_split": phase_table(lab).to_dict(),
        "segment_duration_s_median": {PHASES[k]: float(v) for k, v in seg.groupby("phase").dur_s.median().items()},
        "segments_per_video_mean": round(seg.groupby("vid").size().mean(), 2),
        "non_canonical_transitions": int(sum(
            v for (a, b), v in np.ndenumerate(transition_matrix(lab).to_numpy()) if b != a + 1 and v > 0)),
        "annotation_minus_video_frames": {m["video"]: m["annotation_minus_video_frames"] for m in metas
                                          if m.get("annotation_minus_video_frames") not in (0, None)},
        "mean_jpeg_kb": round(float(np.mean([m["mean_jpeg_kb"] for m in metas])), 1) if metas else None,
    }
    tool_cols = [c for c in TOOLS if c in lab.columns]
    if tool_cols:
        out["tool_presence_rate"] = {c: round(float(lab[c].mean()), 4) for c in tool_cols}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    c = card(a.frames)
    with open(os.path.join(a.out, "dataset-card.json"), "w") as fh:
        json.dump(c, fh, indent=2)
    lab = load_labels(a.frames)
    transition_matrix(lab).to_csv(os.path.join(a.out, "phase-transitions.csv"))
    segments(lab).to_csv(os.path.join(a.out, "phase-segments.csv"), index=False)
    print(json.dumps(c, indent=2))


if __name__ == "__main__":
    main()
