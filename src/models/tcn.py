"""Stage-2 temporal model: causal multi-stage temporal convolutional network (Module 3).

Written from the papers (MS-TCN, Farha & Gall, CVPR 2019; its causal online variant TeCNO,
Czempiel et al., MICCAI 2020), not adapted from their code.

Shapes: features (B, D, T) -> list of per-stage logits, each (B, C, T).

Causality is the point: the prediction at second t may use frames 0..t only, because the
model runs live during surgery. Every temporal convolution is padded on the *left* only, so
output t never sees input t+1. ``test_causality`` checks this by perturbing the future.

``StreamingMSTCN`` runs the same trained weights one frame at a time with a small buffer
per layer (what a real deployment does). Its outputs equal the full-sequence outputs.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class CausalConv1d(nn.Conv1d):
    def __init__(self, cin, cout, kernel_size=3, dilation=1):
        super().__init__(cin, cout, kernel_size, dilation=dilation)
        self.left = (kernel_size - 1) * dilation

    def forward(self, x):
        return super().forward(F.pad(x, (self.left, 0)))


class DilatedResidualLayer(nn.Module):
    """x + Dropout(Conv1x1(ReLU(CausalDilatedConv(x))))"""

    def __init__(self, ch, dilation, kernel_size=3, dropout=0.5):
        super().__init__()
        self.conv = CausalConv1d(ch, ch, kernel_size, dilation)
        self.pw = nn.Conv1d(ch, ch, 1)
        self.drop = nn.Dropout(dropout)

    def forward(self, x):
        return x + self.drop(self.pw(F.relu(self.conv(x))))


class SingleStage(nn.Module):
    def __init__(self, in_dim, ch, n_classes, n_layers, kernel_size=3, dropout=0.5):
        super().__init__()
        self.inp = nn.Conv1d(in_dim, ch, 1)
        self.layers = nn.ModuleList(DilatedResidualLayer(ch, 2 ** i, kernel_size, dropout) for i in range(n_layers))
        self.out = nn.Conv1d(ch, n_classes, 1)

    def forward(self, x):
        h = self.inp(x)
        for layer in self.layers:
            h = layer(h)
        return self.out(h)

    def receptive_field(self) -> int:
        return 1 + sum(l.conv.left for l in self.layers)


class CausalMSTCN(nn.Module):
    """Stage 1 reads backbone features; each later stage refines the previous stage's
    softmax probabilities (it sees only class probabilities, which forces it to learn
    temporal structure rather than re-reading the image features)."""

    def __init__(self, in_dim=2048, n_classes=7, ch=64, n_layers=8, n_stages=2, kernel_size=3,
                 dropout=0.5, input_dropout=0.0):
        super().__init__()
        self.in_drop = nn.Dropout(input_dropout)
        self.stages = nn.ModuleList(
            [SingleStage(in_dim, ch, n_classes, n_layers, kernel_size, dropout)]
            + [SingleStage(n_classes, ch, n_classes, n_layers, kernel_size, dropout) for _ in range(n_stages - 1)])

    def forward(self, x):
        outs = []
        h = self.stages[0](self.in_drop(x))
        outs.append(h)
        for s in self.stages[1:]:
            h = s(F.softmax(h, dim=1))
            outs.append(h)
        return outs

    def receptive_field(self) -> int:
        """How many past seconds (including now) can influence the final output."""
        return 1 + sum(s.receptive_field() - 1 for s in self.stages)


class StreamingMSTCN:
    """Frame-by-frame inference with per-layer buffers (online deployment form).

    Each dilated causal conv with kernel k and dilation d needs only its last (k-1)*d
    inputs. Buffers start at zero, which reproduces the zero left-padding of training.
    Cost per frame is constant, independent of how long the surgery has run.
    """

    def __init__(self, model: CausalMSTCN):
        self.m = model.eval()
        self.reset()

    def reset(self):
        self.buf = [[None] * len(s.layers) for s in self.m.stages]

    @torch.no_grad()
    def step(self, feat: torch.Tensor) -> list:
        """feat: (D,) features of the newest frame -> list of per-stage logits (C,)."""
        h_in = feat.view(1, -1, 1)
        outs = []
        for si, stage in enumerate(self.m.stages):
            if si > 0:
                h_in = F.softmax(outs[-1].view(1, -1, 1), dim=1)
            h = stage.inp(h_in)
            for li, layer in enumerate(stage.layers):
                c = layer.conv
                b = self.buf[si][li]
                if b is None:
                    b = h.new_zeros(1, h.shape[1], c.left)
                window = torch.cat([b, h], dim=2)  # (1, ch, left + 1)
                self.buf[si][li] = window[:, :, 1:]
                y = F.conv1d(window, c.weight, c.bias, dilation=c.dilation)
                h = h + layer.pw(F.relu(y))
            outs.append(stage.out(h).view(-1))
        return outs
