"""RQ3 analysis (preregistration v1.1 §7.3): does the *kind* of damage matter at matched quality?

1. VMAF of each received stream against its source (``vmaf``; needs ffmpeg built with libvmaf).
2. The matched band is fixed **after measuring VMAF only** and before any model output is
   looked at: pairs of (loss-dominated, compression-dominated) conditions whose mean VMAF
   over procedures differ by at most 3 points (``matched_pairs``).
3. H3: within matched pairs, the sustained-failure rate is higher under loss than under
   compression. Differences are paired by procedure and pooled over pairs; the procedure-level
   bootstrap CI must exclude 0.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import numpy as np
import pandas as pd

from ..evaluation.bootstrap import cluster_bootstrap
from ..evaluation.metrics import sustained_events

LOSS_CONDS = ("C-loss0p5", "C-loss1", "C-loss2", "C-loss4")
COMP_CONDS = ("C-bw8", "C-bw4", "C-bw2", "C-bw1")


def ffmpeg_bin() -> str:
    """ffmpeg used for VMAF: $RSV_FFMPEG if set (e.g. a static build with libvmaf), else ffmpeg on PATH."""
    return os.environ.get("RSV_FFMPEG", "ffmpeg")


def has_libvmaf() -> bool:
    if not shutil.which(ffmpeg_bin()):
        return False
    out = subprocess.run([ffmpeg_bin(), "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return any(line.split()[1:2] == ["libvmaf"] for line in out.splitlines() if len(line.split()) > 1)


def vmaf(reference: str, distorted: str, log_json: str, width=854, height=480, fps=25, ref_start_frame: int = 0,
         n_subsample: int = 1, threads: int = 4) -> float:
    """Mean VMAF of ``distorted`` against ``reference`` from frame ``ref_start_frame`` on (both
    scaled to the study resolution). ``n_subsample`` > 1 scores every n-th frame (faster)."""
    if not has_libvmaf():
        raise RuntimeError("ffmpeg with libvmaf is required for RQ3 (set RSV_FFMPEG or see docker/Dockerfile)")
    flt = (f"[0:v]setpts=PTS-STARTPTS,scale={width}:{height}:flags=bicubic,format=yuv420p[d];"
           f"[1:v]trim=start_frame={ref_start_frame},setpts=PTS-STARTPTS,scale={width}:{height}:flags=bicubic,format=yuv420p[r];"
           f"[d][r]libvmaf=log_fmt=json:log_path={log_json}:n_threads={threads}:n_subsample={n_subsample}:shortest=1")
    subprocess.run([ffmpeg_bin(), "-v", "error", "-r", str(fps), "-i", distorted, "-r", str(fps), "-i", reference,
                    "-lavfi", flt, "-f", "null", "-"], check=True)
    return float(json.load(open(log_json))["pooled_metrics"]["vmaf"]["mean"])


def display_vmaf(received_video: str, ticks, source_video: str, workdir: str, width=854, height=480, fps=25,
                 n_subsample: int = 1) -> dict:
    """VMAF of what the viewer saw: the 25 Hz display sequence (held frames repeated during
    freezes, from the timestamp-scheduled display model) against the source frames that were
    *due* at each tick. Freezes and lateness therefore lower VMAF, not only coding artefacts.
    ``received_video``: the receiver's lossless decoded video (one frame per decoded frame,
    frames.csv order)."""
    import cv2
    import numpy as np

    os.makedirs(workdir, exist_ok=True)
    rows = ticks["decoded_row"].to_numpy()
    first = int(np.flatnonzero(rows >= 0)[0])
    src_due0 = int(ticks["src_due"].to_numpy()[first])  # reference = the frame due at the first scored tick
    disp = os.path.join(workdir, "display.mkv")
    enc = subprocess.Popen([ffmpeg_bin(), "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
                            "-r", str(fps), "-i", "-", "-c:v", "ffv1", disp], stdin=subprocess.PIPE)
    cap = cv2.VideoCapture(received_video)
    cur_row, frame = -1, None
    for r in rows[first:]:
        while cur_row < r:
            ok, f = cap.read()
            if not ok:
                break
            frame, cur_row = cv2.resize(f, (width, height)) if f.shape[:2] != (height, width) else f, cur_row + 1
        enc.stdin.write(frame.tobytes())
    enc.stdin.close()
    enc.wait()
    score = vmaf(source_video, disp, os.path.join(workdir, "vmaf.json"), width, height, fps, ref_start_frame=src_due0,
                 n_subsample=n_subsample)
    os.remove(disp)
    return {"vmaf_mean": score, "ticks_scored": int(len(rows) - first), "ref_start_frame": src_due0}


def sustained_failure_rate(table: pd.DataFrame, min_len: int = 2) -> pd.DataFrame:
    """Per (proc, cond): fraction of steps inside sustained failure events, and events per hour."""
    rows = []
    for (p, c), t in table.groupby(["proc", "cond"], sort=False):
        ev = sustained_events(t["F"].to_numpy(), min_len)
        inside = sum(e - s for s, e in ev)
        rows.append({"proc": p, "cond": c, "frac_in_events": inside / len(t), "events_per_h": len(ev) / (len(t) / 3600)})
    return pd.DataFrame(rows)


def matched_pairs(vmaf_mean: dict, tol: float = 3.0, loss=LOSS_CONDS, comp=COMP_CONDS) -> list:
    """All (loss, compression) condition pairs whose mean VMAF differ by <= tol points."""
    return [(a, b, round(vmaf_mean[a] - vmaf_mean[b], 2)) for a in loss for b in comp
            if a in vmaf_mean and b in vmaf_mean and abs(vmaf_mean[a] - vmaf_mean[b]) <= tol]


def h3(rates: pd.DataFrame, pairs: list, col: str = "frac_in_events", n_boot=2000, seed=20261112) -> dict:
    if not pairs:
        return {"pairs": [], "H3_holds": None, "note": "no condition pair inside the matched VMAF band"}
    r = rates.pivot(index="proc", columns="cond", values=col)
    diffs = np.stack([(r[a] - r[b]).to_numpy() for a, b, _ in pairs], axis=1)  # (n_proc, n_pairs)
    ok = ~np.isnan(diffs).any(1)
    d = diffs[ok]
    res = cluster_bootstrap(lambda w: float(np.sum(w[:, None] * d) / (np.sum(w) * d.shape[1])), len(d), n_boot, seed=seed)
    return {"pairs": pairs, "n_procedures": int(ok.sum()), "metric": col,
            "mean_difference_loss_minus_compression": round(res.estimate, 5),
            "ci95": [round(res.lo, 5), round(res.hi, 5)], "H3_holds": bool(res.lo > 0)}
