"""The model tap: which decoded frame the phase model sees at each 1-fps step (pipeline-spec §4).

The display runs at 25 Hz (``src/streaming/display.py``). Every 25th display tick goes to the
phase model. Step *t* therefore sees whatever the display shows at tick 25·t: normally the
frame due at that moment, but during a freeze an older one.

Two frame indices are kept per step:
- ``src_idx_shown``: the frame actually displayed (and given to the model). Ground-truth labels
  are joined on this index (pipeline-spec §5).
- ``src_idx_due``: the frame that *should* be displayed at that moment. The label at this
  index is the true phase in clinical time. The two differ only when the display lags, and
  their difference is reported as a sensitivity analysis.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

FPS = 25


def model_taps(ticks: pd.DataFrame, every: int = FPS) -> pd.DataFrame:
    """One row per model step: step, tick, t_s, decoded_row, src_idx_shown, src_idx_due, lag_frames."""
    first = ticks.loc[ticks["src_idx"] >= 0, "tick"]
    if first.empty:
        raise ValueError("no frame was ever displayed")
    k0 = int(first.iloc[0])
    if "src_due" in ticks and (ticks["src_due"] >= 0).all():
        due = ticks["src_due"].to_numpy()
    else:  # older tick tables: assume the first shown frame was due at its tick
        due = int(ticks.loc[k0, "src_idx"]) - k0 + ticks["tick"].to_numpy()
    sel = ticks[(ticks["tick"] >= k0) & ((ticks["tick"] - k0) % every == 0)].copy()
    out = pd.DataFrame({
        "step": np.arange(len(sel)),
        "tick": sel["tick"].to_numpy(),
        "t_s": sel["t_s"].to_numpy(),
        "decoded_row": sel["decoded_row"].to_numpy(),
        "src_idx_shown": sel["src_idx"].to_numpy(),
        "src_idx_due": due[sel.index.to_numpy()],
    })
    out["lag_frames"] = out["src_idx_due"] - out["src_idx_shown"]
    return out


def tap_images(pack, taps: pd.DataFrame) -> list:
    """RGB images (448x252) the model sees, read from the receiver's decoded.pack."""
    return [pack.image(int(r)) for r in taps["decoded_row"]]


def join_labels(taps: pd.DataFrame, frame_phase: np.ndarray, on: str = "src_idx_shown") -> np.ndarray:
    """Ground-truth phase per step from a per-source-frame phase array (25 fps annotation)."""
    idx = np.clip(taps[on].to_numpy(), 0, len(frame_phase) - 1)
    return np.asarray(frame_phase)[idx]
