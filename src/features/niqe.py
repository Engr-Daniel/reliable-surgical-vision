"""NIQE, fitted on clean surgical frames (V1 `niqe`, feature-spec §2).

NIQE (Mittal, Soundararajan & Bovik, IEEE SPL 2013) is a "completely blind" quality score.
It describes local image statistics with a natural-scene-statistics model, and measures how
far a test image's statistics are from those of *pristine* images:

1. MSCN coefficients: (I − local mean) / (local std + 1), with a 7×7 Gaussian window. In
   undistorted natural images these are close to unit-variance Gaussian; blur, blocking and
   noise change their shape in characteristic ways.
2. Per patch, at two scales: a generalised Gaussian fit to the MSCN values (shape, variance)
   and asymmetric generalised Gaussian fits to products of neighbouring coefficients in four
   orientations (shape, mean, left and right variances): 18 numbers per scale, 36 per patch.
3. A multivariate Gaussian (mean, covariance) is fitted to the patch features of pristine
   images. A test image gets its own multivariate Gaussian; NIQE is the Mahalanobis-like
   distance between the two. Larger = further from pristine.

The published NIQE model was fitted on everyday photographs. Laparoscopic video is not an
everyday photograph (specular highlights, smoke, a narrow colour range), so here the
pristine model is **fitted on clean decoded training frames (videos 1–32)**. This is
leakage-free (training data only) and makes the score mean "how far from clean
*laparoscopic* video", which is what the monitor needs.
"""
from __future__ import annotations

import cv2
import numpy as np
from scipy.special import gamma

_ALPHAS = np.arange(0.2, 10.0, 0.001)
_R_GGD = gamma(1 / _ALPHAS) * gamma(3 / _ALPHAS) / gamma(2 / _ALPHAS) ** 2
_R_AGGD = gamma(2 / _ALPHAS) ** 2 / (gamma(1 / _ALPHAS) * gamma(3 / _ALPHAS))


def mscn(grey: np.ndarray, sigma: float = 7 / 6) -> np.ndarray:
    g = grey.astype(np.float64)
    mu = cv2.GaussianBlur(g, (7, 7), sigma, borderType=cv2.BORDER_REPLICATE)
    var = cv2.GaussianBlur(g * g, (7, 7), sigma, borderType=cv2.BORDER_REPLICATE) - mu * mu
    return (g - mu) / (np.sqrt(np.abs(var)) + 1.0)


def ggd_fit(x: np.ndarray):
    """Generalised Gaussian: (shape alpha, variance) by moment matching."""
    x = x.ravel()
    var = np.mean(x ** 2)
    rho = var / (np.mean(np.abs(x)) ** 2 + 1e-12)
    return float(_ALPHAS[np.argmin(np.abs(_R_GGD - rho))]), float(var)


def aggd_fit(x: np.ndarray):
    """Asymmetric generalised Gaussian: (shape, mean, left variance, right variance)."""
    x = x.ravel()
    left, right = x[x < 0], x[x >= 0]
    sl = np.sqrt(np.mean(left ** 2)) if len(left) else 1e-6
    sr = np.sqrt(np.mean(right ** 2)) if len(right) else 1e-6
    g = sl / sr
    rhat = np.mean(np.abs(x)) ** 2 / (np.mean(x ** 2) + 1e-12)
    rn = rhat * (g ** 3 + 1) * (g + 1) / (g ** 2 + 1) ** 2
    alpha = float(_ALPHAS[np.argmin(np.abs(_R_AGGD - rn))])
    mean = (sr - sl) * gamma(2 / alpha) / gamma(1 / alpha) * np.sqrt(gamma(1 / alpha) / gamma(3 / alpha))
    return alpha, float(mean), float(sl ** 2), float(sr ** 2)


def _patch_features(m: np.ndarray) -> list:
    f = list(ggd_fit(m))
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        shifted = np.roll(np.roll(m, -dy, axis=0), -dx, axis=1)
        f += list(aggd_fit(m * shifted))
    return f


def image_features(grey: np.ndarray, patch: int = 32, sharp_only: bool = False, sharp_frac: float = 0.75) -> np.ndarray:
    """(n_patches, 36) features at the native scale and at half scale."""
    h, w = grey.shape
    h, w = h - h % patch, w - w % patch
    g = grey[:h, :w].astype(np.float64)
    feats = []
    for scale in (1, 2):
        img = g if scale == 1 else cv2.resize(g, (w // 2, h // 2), interpolation=cv2.INTER_CUBIC)
        m = mscn(img)
        p = patch // scale
        rows = []
        sharp = []
        for y in range(0, m.shape[0] - p + 1, p):
            for x in range(0, m.shape[1] - p + 1, p):
                rows.append(_patch_features(m[y:y + p, x:x + p]))
                sharp.append(np.std(img[y:y + p, x:x + p]))
        feats.append((np.asarray(rows), np.asarray(sharp)))
    f = np.hstack([feats[0][0], feats[1][0]])
    if sharp_only:  # pristine model: keep only patches with real content (NIQE paper, §III)
        s = feats[0][1]
        f = f[s > sharp_frac * s.max()]
    return f


class NIQEModel:
    def __init__(self, patch: int = 32):
        self.patch = patch
        self.mu = self.cov = None

    def fit(self, grey_images) -> "NIQEModel":
        f = np.vstack([image_features(g, self.patch, sharp_only=True) for g in grey_images])
        self.mu = f.mean(0)
        self.cov = np.cov(f, rowvar=False)
        return self

    def score(self, grey: np.ndarray) -> float:
        f = image_features(grey, self.patch)
        mu2 = f.mean(0)
        cov2 = np.cov(f, rowvar=False)
        d = self.mu - mu2
        return float(np.sqrt(max(d @ np.linalg.pinv((self.cov + cov2) / 2) @ d, 0.0)))

    def state(self) -> dict:
        return {"patch": self.patch, "mu": self.mu.tolist(), "cov": self.cov.tolist()}

    @classmethod
    def from_state(cls, s: dict) -> "NIQEModel":
        m = cls(s["patch"])
        m.mu, m.cov = np.asarray(s["mu"]), np.asarray(s["cov"])
        return m
