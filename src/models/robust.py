"""Module 6 (exploratory): fine-tuning the backbone to tolerate network damage.

The pre-registered study measures a model trained on clean video. This module asks a
different, practical question: if we *expect* a degraded network, can training make the
model tolerate it, and what does that cost on clean video and in calibration?

Two ingredients:
- **Damage augmentation.** With probability ``damage_p`` a training frame is replaced by a
  damaged version (JPEG blocking, blur, or previous-frame concealment bands; severity
  1..max). Concealment uses the real previous second of the same video.
- **Consistency loss** (AugMix-style, Hendrycks et al., ICLR 2020). Each frame is seen twice,
  clean and damaged, with identical geometry and colour augmentation; the loss adds
  lambda * JSD(p_clean, p_damaged), pushing the model to give the same answer for both.
  Plain augmentation teaches "damaged frames are also phase c"; consistency also teaches
  "and be as sure about it as on the clean frame", which targets calibration under damage.

Randomness comes from torch's global RNG, so runs remain seeded and resumable.
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn.functional as F

from ..data.datasets import FrameDataset
from ..interpret import degrade
from .transforms import paired_train_transform

NETWORK_KINDS = ("jpeg", "blur", "conceal")  # noise is not a network effect


class DamageFrameDataset(FrameDataset):
    def __init__(self, frames_dir, vids, size, damage_p=0.5, kinds=NETWORK_KINDS, max_severity=4,
                 paired=False, hflip=0.0):
        super().__init__(frames_dir, vids, transform=None)
        self.tf = paired_train_transform(size, hflip)
        self.damage_p, self.kinds, self.max_sev, self.paired = damage_p, tuple(kinds), max_severity, paired

    def _damage(self, img, prev):
        if not self.paired and float(torch.rand(1)) >= self.damage_p:
            return img, None
        kind = self.kinds[int(torch.randint(len(self.kinds), (1,)))]
        sev = int(torch.randint(1, self.max_sev + 1, (1,)))
        seed = int(torch.randint(2 ** 31 - 1, (1,)))
        return degrade.apply(img, kind, sev, prev, seed=seed), (kind, sev)

    def __getitem__(self, i):
        r = self.index.iloc[i]
        pack, t = self._pack(int(r.vid)), int(r.t)
        img = pack.image(t)
        prev = pack.image(t - 1) if t > 0 else img
        dmg, info = self._damage(img, prev)
        clean_x, dmg_x = self.tf(img, dmg)
        item = {"phase": int(self.phase[i]), "vid": int(r.vid), "t": t,
                "damaged": int(info is not None), "severity": info[1] if info else 0}
        if self.paired:
            item["image"], item["image_damaged"] = clean_x, dmg_x
        else:
            item["image"] = dmg_x  # damaged with probability damage_p, otherwise the clean frame
        if self.tools is not None:
            item["tools"] = self.tools[i]
        return item


def jsd(logits_a: torch.Tensor, logits_b: torch.Tensor) -> torch.Tensor:
    """Jensen-Shannon divergence between two predicted distributions (batch mean).
    Symmetric and bounded by ln 2, unlike KL."""
    pa, pb = logits_a.float().softmax(-1), logits_b.float().softmax(-1)
    m = (0.5 * (pa + pb)).clamp_min(1e-7).log()
    return 0.5 * (F.kl_div(m, pa, reduction="batchmean") + F.kl_div(m, pb, reduction="batchmean"))
