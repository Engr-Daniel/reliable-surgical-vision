"""Pixel-only quality measures used by V1 (feature-spec §2).

``blockiness`` and ``laplacian_var`` are cheap enough to run on every decoded frame at full
resolution inside the receiver (they are logged to frames.csv). NIQE, optical flow and the
learned predictor run offline on the 1-fps model taps or the 25 Hz thumbnails.
"""
from __future__ import annotations

import cv2
import numpy as np


def blockiness(grey: np.ndarray, block: int = 8) -> float:
    """H.264 blocking measure: mean absolute luminance step across block boundaries divided by
    the mean step inside blocks, horizontally and vertically. About 1 for natural images;
    above 1 when 8x8 (or macroblock) edges are visible. Must be computed at the decoded
    resolution, where the codec's block grid is aligned with the pixel grid."""
    g = grey.astype(np.float32)
    dh = np.abs(np.diff(g, axis=1))  # steps between column j and j+1
    dv = np.abs(np.diff(g, axis=0))
    jh = np.arange(dh.shape[1])
    jv = np.arange(dv.shape[0])
    on_h, on_v = (jh % block) == block - 1, (jv % block) == block - 1
    inner = (dh[:, ~on_h].mean() + dv[~on_v, :].mean()) / 2
    edge = (dh[:, on_h].mean() + dv[on_v, :].mean()) / 2
    return float(edge / max(inner, 1e-6))


def laplacian_var(grey: np.ndarray) -> float:
    """Variance of the Laplacian: falls when detail is lost (blur, low bitrate)."""
    return float(cv2.Laplacian(grey, cv2.CV_32F).var())
