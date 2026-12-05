"""Temporal pixel features (V1): optical flow and feature drift (feature-spec §2).

- ``flow_features``: Farnebäck dense optical flow between consecutive display ticks (25 Hz
  thumbnails). ``flow_mag`` is the mean motion; ``flow_residual`` is the error left after
  warping the previous tick by the flow. Smooth camera or tool motion is explained by the
  flow (small residual); a jump after a freeze, a scene cut or a concealment smear is not
  (large residual). A held frame gives zero motion and zero residual.
- ``feat_drift``: cosine distance between the phase model's backbone embeddings at
  consecutive 1-fps steps. It measures how much the *model's* view of the scene changes,
  which can differ from how much the pixels change.
"""
from __future__ import annotations

import cv2
import numpy as np
import pandas as pd


def flow_features(thumbs: np.ndarray) -> pd.DataFrame:
    """thumbs (N, h, w) uint8 grey, one per display tick. Causal: tick k uses ticks k-1 and k."""
    n = len(thumbs)
    mag = np.zeros(n)
    res = np.zeros(n)
    h, w = thumbs.shape[1:]
    gy, gx = np.mgrid[0:h, 0:w].astype(np.float32)
    for k in range(1, n):
        a, b = thumbs[k - 1], thumbs[k]
        if np.array_equal(a, b):
            continue  # held frame: no motion, nothing to explain
        f = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 2, 9, 3, 5, 1.1, 0)
        mag[k] = float(np.mean(np.hypot(f[..., 0], f[..., 1])))
        # backward warp: sample the previous frame where each pixel of b came from
        warped = cv2.remap(a, gx - f[..., 0], gy - f[..., 1], cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        res[k] = float(np.mean(np.abs(warped.astype(np.float32) - b.astype(np.float32))))
    return pd.DataFrame({"flow_mag": mag, "flow_residual": res})


def feat_drift(embeddings: np.ndarray) -> np.ndarray:
    """embeddings (T, D) at 1-fps steps -> cosine distance to the previous step (0 at t=0)."""
    e = np.asarray(embeddings, np.float64)
    e = e / (np.linalg.norm(e, axis=1, keepdims=True) + 1e-12)
    return np.r_[0.0, 1.0 - np.sum(e[1:] * e[:-1], axis=1)]
