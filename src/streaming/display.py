"""Offline display-clock reconstruction (pipeline-spec §4).

The receiver logs when each decoded frame became available. A display running at a fixed
25 Hz shows, at tick k, the newest decoded frame available by the tick time. If no new
frame arrived since the previous tick, the previous frame is held (a freeze).

Doing this offline from the decode log is deterministic and testable.

Two modes:
- ``scheduled`` (default since 2026-12-05): a timestamp-scheduled player, like a GStreamer
  sink with sync=true. Tick k is meant to show frame src0 + k; it shows the newest decoded
  frame that has arrived *and* is not ahead of schedule. It never runs ahead of the stream.
- ``newest`` (the P2.2 pilot behaviour): show the newest decoded frame available, even one
  ahead of schedule. With a generous margin, normal arrival jitter then produces hold/skip
  pairs (a frame early, the next tick nothing new), which this mode counts as freezes.

Ticks before the first decoded frame is available (start-up) show nothing (src_idx = −1)
and are not counted as freezes.

Anchor: tick 0 = min over the first ``anchor_frames`` decoded frames of
(arrival − (src_idx − src0)/25) + ``playout_ms``. Anchoring on frame 0 alone made the
whole run inherit frame 0's start-up delay (encoder and jitter-buffer warm-up), which was
up to 170 ms larger than the steady state when RTX was enabled.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FPS = 25


def display_ticks(frames: pd.DataFrame, n_ticks: int | None = None, playout_ms: float = 0.0,
                  sender_t0: float | None = None, receiver_t_ref: float | None = None,
                  mode: str = "scheduled", anchor_frames: int = 25) -> pd.DataFrame:
    """Return one row per display tick.

    Columns: tick, t_s, src_idx (displayed frame; -1 before first frame), new_frame,
    is_freeze_decoder, frames_since_new, e2e_delay_ms (if clocks given), decoded_row
    (row index into ``frames``, -1 if none).
    """
    f = frames.reset_index(drop=True)
    arr = f["arrival_s"].to_numpy(float)
    if len(arr) == 0:
        raise ValueError("no decoded frames")
    sidx = f["src_idx"].to_numpy()
    if mode == "newest":
        t0 = arr[0] + playout_ms / 1000.0
    elif mode == "scheduled":
        m = min(anchor_frames, len(arr))
        # +1 ns: a frame arriving exactly on its tick counts as available despite float rounding
        t0 = float(np.min(arr[:m] - (sidx[:m] - sidx[0]) / FPS)) + playout_ms / 1000.0 + 1e-9
    else:
        raise ValueError(mode)
    if n_ticks is None:
        n_ticks = int(np.floor((arr[-1] - t0) * FPS)) + 1
    t = t0 + np.arange(n_ticks) / FPS
    hi = np.searchsorted(arr, t, side="right")  # rows [0, hi) have arrived by each tick
    if mode == "newest":
        row = hi - 1
    else:
        due = sidx[0] + np.arange(n_ticks)  # frame each tick is scheduled to show
        if np.all(np.diff(sidx) > 0):  # decode order = frame order (normal case): binary search
            row = np.minimum(hi, np.searchsorted(sidx, due, side="right")) - 1
        else:
            row = np.array([(np.flatnonzero(sidx[:h] <= d)[-1] if h and (sidx[:h] <= d).any() else -1)
                            for h, d in zip(hi, due)])
    src = np.where(row >= 0, sidx[np.maximum(row, 0)], -1)
    # frame each tick is due to show (scheduled mode); the newest-frame mode has no schedule
    due_col = sidx[0] + np.arange(n_ticks) if mode == "scheduled" else np.full(n_ticks, -1)
    new = np.r_[row[0] >= 0, row[1:] != row[:-1]]
    since = np.zeros(n_ticks, int)
    for k in range(1, n_ticks):
        since[k] = 0 if new[k] else since[k - 1] + 1
    out = pd.DataFrame({"tick": np.arange(n_ticks), "t_s": t, "src_idx": src, "new_frame": new,
                        # start-up ticks before the first frame hold nothing, so they are not freezes
                        "is_freeze_decoder": ~new & (row >= 0), "frames_since_new": since, "decoded_row": row,
                        "src_due": due_col})
    if sender_t0 is not None and receiver_t_ref is not None:
        capture_abs = sender_t0 + out["src_idx"].to_numpy() / FPS
        display_abs = receiver_t_ref + t
        out["e2e_delay_ms"] = np.where(src >= 0, (display_abs - capture_abs) * 1000.0, np.nan)
    return out
