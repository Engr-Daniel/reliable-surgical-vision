"""Controlled frame degradations for interpretability probes (Module 5).

These are *analysis instruments*, not the study's impairment model. The pre-registered
experiments use frames decoded from the real impaired stream (src/network, src/streaming).
Here we need damage we can dial up step by step, to see where inside the network it starts
to matter. Each type imitates one visible effect of network impairment:

- ``jpeg``:   compression blocking and ringing (low bitrate after congestion control reacts);
- ``blur``:   loss of fine detail (low bitrate, upscaled low-resolution layers);
- ``conceal``: horizontal bands copied from the previous frame (slice loss + copy concealment,
               the "smeared stripes" of a decoder hiding lost packets);
- ``noise``:  sensor-like noise (control condition: not a network effect).

Severity is an integer 0..4; 0 returns the frame unchanged.
"""
from __future__ import annotations

import cv2
import numpy as np

JPEG_Q = [None, 50, 25, 12, 6]
BLUR_SIGMA = [0, 1.0, 2.0, 3.5, 5.0]
CONCEAL_FRAC = [0, 0.1, 0.25, 0.45, 0.7]
NOISE_SD = [0, 6, 12, 24, 40]
KINDS = ("jpeg", "blur", "conceal", "noise")


def jpeg(img, s):
    if s == 0:
        return img
    ok, buf = cv2.imencode(".jpg", img[:, :, ::-1], [cv2.IMWRITE_JPEG_QUALITY, JPEG_Q[s]])
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)[:, :, ::-1].copy()


def blur(img, s):
    return img if s == 0 else cv2.GaussianBlur(img, (0, 0), BLUR_SIGMA[s])


def conceal(img, s, prev=None, rng=None, band=16):
    """Replace a fraction of 16-pixel-high bands with the previous frame (or a shifted copy
    of this frame if no previous frame is given, so stale content is still misaligned)."""
    if s == 0:
        return img
    rng = rng or np.random.default_rng(0)
    if prev is None:
        prev = np.roll(img, (6, 10), axis=(0, 1))
    out = img.copy()
    n = img.shape[0] // band
    for b in rng.choice(n, size=max(1, int(round(CONCEAL_FRAC[s] * n))), replace=False):
        out[b * band:(b + 1) * band] = prev[b * band:(b + 1) * band]
    return out


def noise(img, s, rng=None):
    if s == 0:
        return img
    rng = rng or np.random.default_rng(0)
    return np.clip(img + rng.normal(0, NOISE_SD[s], img.shape), 0, 255).astype(np.uint8)


def apply(img: np.ndarray, kind: str, severity: int, prev=None, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    if kind == "jpeg":
        return jpeg(img, severity)
    if kind == "blur":
        return blur(img, severity)
    if kind == "conceal":
        return conceal(img, severity, prev, rng)
    if kind == "noise":
        return noise(img, severity, rng)
    raise ValueError(kind)


def psnr_pooled(clean: list, damaged: list) -> float:
    """PSNR of the pooled MSE over many frames. Averaging per-frame PSNR breaks when some
    frames are unchanged (PSNR = inf), e.g. concealment copying an identical previous frame."""
    mse = np.mean([np.mean((a.astype(float) - b.astype(float)) ** 2) for a, b in zip(clean, damaged)])
    return float("inf") if mse == 0 else float(10 * np.log10(255 ** 2 / mse))


def psnr(a: np.ndarray, b: np.ndarray) -> float:
    mse = np.mean((a.astype(float) - b.astype(float)) ** 2)
    return float("inf") if mse == 0 else float(10 * np.log10(255 ** 2 / mse))
