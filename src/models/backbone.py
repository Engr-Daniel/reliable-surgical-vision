"""Stage-1 image model: ResNet with a phase head and a tool head (Module 2).

TeCNO-style multi-task backbone: a ResNet-50 pre-trained on ImageNet, fine-tuned on single
1-fps frames to predict the surgical phase (7-way softmax) and tool presence (7 independent
sigmoids). After training, the 2048-d pooled feature of every frame is exported and becomes
the input of the causal temporal model (Module 3).

Why a tool head? Tool presence is strongly tied to phase (e.g. the clipper appears almost
only in clipping & cutting), so predicting tools forces the backbone to attend to
instruments, which improves phase features. The tool head is used only during training.
"""
from __future__ import annotations

import torch
import torch.nn as nn
import torchvision

N_PHASES = 7
N_TOOLS = 7


class PhaseToolNet(nn.Module):
    def __init__(self, arch: str = "resnet50", pretrained: bool = True, dropout: float = 0.2):
        super().__init__()
        if arch == "resnet50":
            weights = torchvision.models.ResNet50_Weights.IMAGENET1K_V2 if pretrained else None
            net = torchvision.models.resnet50(weights=weights)
        elif arch == "resnet18":  # small variant for tests / CPU dry runs
            weights = torchvision.models.ResNet18_Weights.IMAGENET1K_V1 if pretrained else None
            net = torchvision.models.resnet18(weights=weights)
        else:
            raise ValueError(arch)
        self.feat_dim = net.fc.in_features
        net.fc = nn.Identity()  # keep conv trunk + global average pool
        self.trunk = net
        self.drop = nn.Dropout(dropout)
        self.phase_head = nn.Linear(self.feat_dim, N_PHASES)
        self.tool_head = nn.Linear(self.feat_dim, N_TOOLS)

    def features(self, x: torch.Tensor) -> torch.Tensor:
        """(B, 3, H, W) normalised images -> (B, feat_dim) pooled features."""
        return self.trunk(x)

    def forward(self, x: torch.Tensor) -> dict:
        f = self.features(x)
        h = self.drop(f)
        return {"features": f, "phase_logits": self.phase_head(h), "tool_logits": self.tool_head(h)}

    def param_groups(self, lr: float, head_lr_mult: float = 10.0, weight_decay: float = 1e-4):
        """Discriminative learning rates: pre-trained trunk learns slowly, new heads faster.
        No weight decay on biases and BatchNorm parameters (standard practice)."""
        decay, no_decay = [], []
        for n, p in self.trunk.named_parameters():
            (no_decay if p.ndim == 1 else decay).append(p)
        heads = list(self.phase_head.parameters()) + list(self.tool_head.parameters())
        return [
            {"params": decay, "lr": lr, "weight_decay": weight_decay},
            {"params": no_decay, "lr": lr, "weight_decay": 0.0},
            {"params": heads, "lr": lr * head_lr_mult, "weight_decay": weight_decay},
        ]
