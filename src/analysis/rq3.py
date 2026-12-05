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
import shutil
import subprocess

import numpy as np
import pandas as pd

from ..evaluation.bootstrap import cluster_bootstrap
from ..evaluation.metrics import sustained_events

LOSS_CONDS = ("C-loss0p5", "C-loss1", "C-loss2", "C-loss4")
COMP_CONDS = ("C-bw8", "C-bw4", "C-bw2", "C-bw1")


def has_libvmaf() -> bool:
    if not shutil.which("ffmpeg"):
        return False
    out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    return any(line.split()[1:2] == ["libvmaf"] for line in out.splitlines() if len(line.split()) > 1)


def vmaf(reference: str, distorted: str, log_json: str, width=854, height=480, fps=25) -> float:
    """Mean VMAF of ``distorted`` against ``reference`` (both scaled to the study resolution)."""
    if not has_libvmaf():
        raise RuntimeError("ffmpeg with libvmaf is required for RQ3 (see docker/Dockerfile)")
    flt = (f"[0:v]fps={fps},scale={width}:{height}:flags=bicubic[d];[1:v]fps={fps},scale={width}:{height}:flags=bicubic[r];"
           f"[d][r]libvmaf=log_fmt=json:log_path={log_json}:n_threads=4")
    subprocess.run(["ffmpeg", "-v", "error", "-i", distorted, "-i", reference, "-lavfi", flt, "-f", "null", "-"], check=True)
    return float(json.load(open(log_json))["pooled_metrics"]["vmaf"]["mean"])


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
