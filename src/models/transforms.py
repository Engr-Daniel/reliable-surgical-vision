"""Image transforms for stage-1 training (Module 2).

Input: RGB uint8 (252, 448) frames from FramePack. Output: normalised float tensors.

Choices (explained in docs/modules/M2-image-backbone.md §4):
- Resolution 224 x 400: keeps the 16:9 field of view. Instruments enter from the image
  edges, and a centre square crop would cut them off. ResNet's global average pooling
  accepts non-square inputs.
- Train-time: mild random-resized crop (scale 0.8–1), small rotation, mild colour jitter.
  These mimic camera motion and lighting/white-balance variation between procedures.
- No horizontal flip by default: in laparoscopy the surgeon's instruments enter from
  consistent sides. Flipping creates scenes that never occur (it can be tested in M4).
- No synthetic smoke/blur/compression here: the network-impairment experiments must
  measure the model *as trained on clean video* (pre-registration §4). Robust training is M6.
"""
from __future__ import annotations

import numpy as np
import torch
import torchvision.transforms.v2 as T

MEAN = (0.485, 0.456, 0.406)  # ImageNet statistics: the pre-trained weights expect these
STD = (0.229, 0.224, 0.225)
SIZE = (224, 400)  # (H, W)


def _to_tensor(img: np.ndarray) -> torch.Tensor:
    return torch.from_numpy(np.ascontiguousarray(img)).permute(2, 0, 1)  # uint8 (3, H, W)


def train_transform(size=SIZE, hflip: float = 0.0):
    ops = [
        T.Lambda(_to_tensor),
        T.RandomResizedCrop(size, scale=(0.8, 1.0), ratio=(size[1] / size[0] * 0.9, size[1] / size[0] * 1.1),
                            antialias=True),
        T.RandomRotation(8),
        T.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.15, hue=0.02),
    ]
    if hflip > 0:
        ops.append(T.RandomHorizontalFlip(hflip))
    ops += [T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)]
    return T.Compose(ops)


def eval_transform(size=SIZE):
    return T.Compose([T.Lambda(_to_tensor), T.Resize(size, antialias=True),
                      T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)])


def denormalise(x: torch.Tensor) -> np.ndarray:
    """(3, H, W) normalised tensor -> RGB uint8 image, for visualising what the model saw."""
    m = torch.tensor(MEAN).view(3, 1, 1)
    s = torch.tensor(STD).view(3, 1, 1)
    return (x.detach().cpu() * s + m).clamp(0, 1).mul(255).byte().permute(1, 2, 0).numpy()


def paired_train_transform(size=SIZE, hflip: float = 0.0):
    """Train augmentation applied with the SAME random crop, rotation and colour jitter to
    two versions of one frame (clean and damaged), so that the only difference between
    the two views is the damage itself. Call as ``tf(a_uint8_hwc, b_uint8_hwc)``."""
    from torchvision import tv_tensors

    ops = [
        T.RandomResizedCrop(size, scale=(0.8, 1.0), ratio=(size[1] / size[0] * 0.9, size[1] / size[0] * 1.1),
                            antialias=True),
        T.RandomRotation(8),
        T.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.15, hue=0.02),
    ]
    if hflip > 0:
        ops.append(T.RandomHorizontalFlip(hflip))
    tf = T.Compose(ops + [T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)])

    def apply(a: np.ndarray, b: np.ndarray):
        x, y = tf(tv_tensors.Image(_to_tensor(a)), tv_tensors.Image(_to_tensor(b)))
        return x.as_subclass(torch.Tensor), y.as_subclass(torch.Tensor)

    return apply
