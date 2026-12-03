"""Phase-recognition and tool-presence metrics (Module 2; reused in M3).

Cholec80 papers report metrics in inconsistent ways (SV32, "Metrics Matter"). We compute
and label both conventions explicitly:

- **frame-level** (pooled): every frame of every video in one pool;
- **video-level** (Cholec80 convention): compute per video, then mean ± SD across videos.

Precision/recall/F1 are per phase, then macro-averaged. A phase absent from a video's
ground truth is excluded from that video's per-phase average (rather than counted as 0),
and the convention is recorded in the output.
"""
from __future__ import annotations

import numpy as np

from ..data.cholec80 import PHASES


def confusion(y_true, y_pred, k=len(PHASES)) -> np.ndarray:
    m = np.zeros((k, k), int)
    np.add.at(m, (np.asarray(y_true), np.asarray(y_pred)), 1)
    return m


def prf_from_confusion(m: np.ndarray):
    tp = np.diag(m).astype(float)
    pred = m.sum(0).astype(float)
    true = m.sum(1).astype(float)
    with np.errstate(invalid="ignore", divide="ignore"):
        p = np.where(pred > 0, tp / pred, 0.0)
        r = np.where(true > 0, tp / true, np.nan)
        f1 = np.where((p + np.nan_to_num(r)) > 0, 2 * p * r / (p + r), 0.0)
    f1 = np.where(true > 0, f1, np.nan)
    p = np.where(true > 0, p, np.nan)
    return p, r, f1


def phase_report(per_video: dict) -> dict:
    """per_video: {vid: (y_true array, y_pred array)} -> metrics dict."""
    yt = np.concatenate([v[0] for v in per_video.values()])
    yp = np.concatenate([v[1] for v in per_video.values()])
    m = confusion(yt, yp)
    p, r, f1 = prf_from_confusion(m)
    vid_acc, vid_f1 = [], []
    for t, q in per_video.values():
        vid_acc.append(float(np.mean(np.asarray(t) == np.asarray(q))))
        vid_f1.append(float(np.nanmean(prf_from_confusion(confusion(t, q))[2])))
    return {
        "frame_accuracy": float(np.mean(yt == yp)),
        "frame_macro_f1": float(np.nanmean(f1)),
        "per_phase_f1": {PHASES[i]: (None if np.isnan(f1[i]) else round(float(f1[i]), 4)) for i in range(len(PHASES))},
        "per_phase_recall": {PHASES[i]: (None if np.isnan(r[i]) else round(float(r[i]), 4)) for i in range(len(PHASES))},
        "video_accuracy_mean": float(np.mean(vid_acc)),
        "video_accuracy_sd": float(np.std(vid_acc)),
        "video_macro_f1_mean": float(np.mean(vid_f1)),
        "n_videos": len(per_video),
        "confusion": m.tolist(),
        "convention": "macro over phases present in ground truth; video-level = per-video then mean",
    }


def average_precision(y_true: np.ndarray, score: np.ndarray) -> float:
    """AP for one binary label (area under the precision-recall step curve)."""
    y = np.asarray(y_true).astype(bool)
    if y.sum() == 0:
        return float("nan")
    order = np.argsort(-np.asarray(score), kind="mergesort")
    y = y[order]
    tp = np.cumsum(y)
    precision = tp / np.arange(1, len(y) + 1)
    return float(np.sum(precision[y]) / y.sum())


def tool_map(y_true: np.ndarray, scores: np.ndarray) -> float:
    aps = [average_precision(y_true[:, j], scores[:, j]) for j in range(y_true.shape[1])]
    return float(np.nanmean(aps))


# ---------------------------------------------------------------- temporal quality (M3)
def segments(y) -> list:
    """Run-length encode a label sequence: [(label, start, end_exclusive), ...]."""
    y = np.asarray(y)
    if len(y) == 0:
        return []
    cut = np.flatnonzero(np.diff(y)) + 1
    starts = np.r_[0, cut]
    ends = np.r_[cut, len(y)]
    return [(int(y[s]), int(s), int(e)) for s, e in zip(starts, ends)]


def edit_score(y_true, y_pred) -> float:
    """Segmental edit score (MS-TCN): 100 * (1 - normalised Levenshtein distance between the
    ordered segment labels). Penalises over-segmentation (flicker) that frame accuracy hides."""
    a = [s[0] for s in segments(y_true)]
    b = [s[0] for s in segments(y_pred)]
    d = np.zeros((len(a) + 1, len(b) + 1), int)
    d[:, 0] = np.arange(len(a) + 1)
    d[0, :] = np.arange(len(b) + 1)
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i, j] = min(d[i - 1, j] + 1, d[i, j - 1] + 1, d[i - 1, j - 1] + (a[i - 1] != b[j - 1]))
    return float(100 * (1 - d[-1, -1] / max(len(a), len(b), 1)))


def switches_per_hour(y, fps: float = 1.0) -> float:
    """Number of predicted phase changes per hour of video (ground truth has ~6-10 per procedure)."""
    y = np.asarray(y)
    return float(np.count_nonzero(np.diff(y)) / (len(y) / fps / 3600)) if len(y) > 1 else 0.0


def temporal_report(per_video: dict) -> dict:
    r = phase_report(per_video)
    r["edit_score_mean"] = float(np.mean([edit_score(t, p) for t, p in per_video.values()]))
    r["pred_switches_per_hour"] = float(np.mean([switches_per_hour(p) for _, p in per_video.values()]))
    r["true_switches_per_hour"] = float(np.mean([switches_per_hour(t) for t, _ in per_video.values()]))
    return r
