"""q2err: a learned pixel -> error predictor (V1, feature-spec §2).

A small CNN that looks only at the decoded frame the phase model sees (and the frame one
step earlier) and predicts whether the phase model is wrong at that step (F_t = 1). It
represents the best a *video-only* monitor can learn from pixels, which is why the
pre-registration includes it: the telemetry monitor must beat it, not only hand-made
quality measures.

- Architecture: MobileNetV3-Small with a 6-channel input (frame t and frame t−1 stacked),
  one logit. ImageNet weights, if used, are copied into the first convolution for both
  frames (halved), so the pre-trained filters still apply.
- Training data: model-tap frames from impaired streams of *training* procedures, with
  F_t computed from the phase model's online predictions.
- **Cross-fitting** (leakage rule 4): ``crossfit_predict`` trains one predictor per fold
  on the other folds and predicts only the held-out procedures, so every procedure's
  q2err values come from a model that never saw it.
- Class imbalance: failures are a minority, so the loss is weighted by the positive rate.
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
import torchvision

MEAN = torch.tensor([0.485, 0.456, 0.406] * 2).view(1, 6, 1, 1)
STD = torch.tensor([0.229, 0.224, 0.225] * 2).view(1, 6, 1, 1)


class Q2Err(nn.Module):
    def __init__(self, pretrained: bool = False):
        super().__init__()
        w = torchvision.models.MobileNet_V3_Small_Weights.IMAGENET1K_V1 if pretrained else None
        net = torchvision.models.mobilenet_v3_small(weights=w)
        old = net.features[0][0]
        new = nn.Conv2d(6, old.out_channels, old.kernel_size, old.stride, old.padding, bias=False)
        with torch.no_grad():
            new.weight.copy_(torch.cat([old.weight, old.weight], 1) / 2)
        net.features[0][0] = new
        net.classifier[-1] = nn.Linear(net.classifier[-1].in_features, 1)
        self.net = net

    def forward(self, x):  # x: (B, 6, H, W) in [0, 1]
        return self.net((x - MEAN.to(x.device)) / STD.to(x.device))[:, 0]


def to_input(cur: np.ndarray, prev: np.ndarray) -> torch.Tensor:
    """uint8 RGB (N, H, W, 3) pairs -> float (N, 6, H, W) in [0, 1]."""
    x = np.concatenate([cur, prev], axis=-1)
    return torch.from_numpy(x).permute(0, 3, 1, 2).float() / 255.0


def train(cur, prev, y, epochs: int = 5, batch: int = 32, lr: float = 1e-3, pretrained: bool = False,
          seed: int = 0, device: str | None = None) -> Q2Err:
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    torch.manual_seed(seed)
    g = np.random.default_rng(seed)
    m = Q2Err(pretrained).to(device)
    opt = torch.optim.AdamW(m.parameters(), lr=lr, weight_decay=1e-4)
    y = np.asarray(y, np.float32)
    pos = max(y.mean(), 1e-3)
    pw = torch.tensor((1 - pos) / pos, device=device)
    for _ in range(epochs):
        m.train()
        order = g.permutation(len(y))
        for j in range(0, len(order), batch):
            i = order[j:j + batch]
            x = to_input(cur[i], prev[i]).to(device)
            loss = F.binary_cross_entropy_with_logits(m(x), torch.from_numpy(y[i]).to(device), pos_weight=pw)
            opt.zero_grad()
            loss.backward()
            opt.step()
    _recalibrate_bn(m, cur, prev, batch, device)
    return m.eval()


@torch.no_grad()
def _recalibrate_bn(m: Q2Err, cur, prev, batch: int, device):
    """Recompute BatchNorm running statistics as an exact average over the training data.
    torchvision's MobileNetV3 uses BN momentum 0.01, so after a short training run the running
    statistics are still close to their initial values and eval-mode outputs collapse to a
    near-constant. A pass in train mode with cumulative averaging (momentum=None) fixes that."""
    bns = [x for x in m.modules() if isinstance(x, nn.modules.batchnorm._BatchNorm)]
    saved = [b.momentum for b in bns]
    for b in bns:
        b.reset_running_stats()
        b.momentum = None
    m.train()
    for j in range(0, len(cur), batch):
        m(to_input(cur[j:j + batch], prev[j:j + batch]).to(device))
    for b, mo in zip(bns, saved):
        b.momentum = mo


@torch.no_grad()
def predict(m: Q2Err, cur, prev, batch: int = 64) -> np.ndarray:
    dev = next(m.parameters()).device
    out = [torch.sigmoid(m(to_input(cur[j:j + batch], prev[j:j + batch]).to(dev))).cpu().numpy()
           for j in range(0, len(cur), batch)]
    return np.concatenate(out)


def crossfit_predict(cur, prev, y, groups, folds: dict, **train_kw) -> np.ndarray:
    """folds: {procedure_id: fold}. Returns out-of-fold failure probabilities for every sample."""
    groups = np.asarray(groups)
    fold_of = np.array([folds[g] for g in groups])
    out = np.full(len(y), np.nan)
    for f in np.unique(fold_of):
        te, tr = fold_of == f, fold_of != f
        assert not set(groups[te]) & set(groups[tr])  # leakage rule 4
        m = train(cur[tr], prev[tr], np.asarray(y)[tr], **train_kw)
        out[te] = predict(m, cur[te], prev[te])
    return out
