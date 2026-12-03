"""Grad-CAM for the phase backbone (Module 5).

Grad-CAM (Selvaraju et al., ICCV 2017) asks: which spatial regions of the last
convolutional block raised the score of class c? For each feature channel k of layer4,
weight alpha_k = spatial mean of d(score_c)/d(A_k); map = ReLU(sum_k alpha_k A_k), upsampled
to the image. It is cheap (one forward + one backward) and needs no retraining.

Grad-CAM is an *explanation method*, and explanation methods can look convincing while
explaining nothing. ``randomisation_check`` applies the model-parameter randomisation
test (Adebayo et al., NeurIPS 2018): if maps barely change when the trained weights of
layer4 are replaced with random ones, the maps reflect the image, not what the model learned.
"""
from __future__ import annotations

import copy

import numpy as np
import torch
import torch.nn.functional as F
from scipy.stats import spearmanr

from ..models.backbone import PhaseToolNet


class GradCAM:
    def __init__(self, model: PhaseToolNet, layer: str = "layer4"):
        self.model = model.eval()
        self.layer = getattr(model.trunk, layer)

    def _hook(self, module, inp, out):
        self._act = out
        if out.requires_grad:
            out.register_hook(lambda g: setattr(self, "_grad", g))

    def __call__(self, x: torch.Tensor, target: int | list | None = None, head: str = "phase_logits"):
        """x: (B, 3, H, W). target: class index (or per-sample list); None = predicted class.
        Returns (maps (B, H, W) in [0, 1], target classes, scores)."""
        h = self.layer.register_forward_hook(self._hook)  # hooks live only for this call
        try:
            with torch.enable_grad():
                out = self.model(x)[head]
                if target is None:
                    tgt = out.argmax(1)
                else:
                    tgt = torch.as_tensor([target] * len(x) if isinstance(target, int) else target)
                self.model.zero_grad(set_to_none=True)
                out.gather(1, tgt.view(-1, 1)).sum().backward()
        finally:
            h.remove()
        a, g = self._act.detach(), self._grad.detach()
        self._act = self._grad = None
        self.model.zero_grad(set_to_none=True)
        w = g.mean(dim=(2, 3), keepdim=True)
        cam = F.relu((w * a).sum(1, keepdim=True))
        cam = F.interpolate(cam, size=x.shape[-2:], mode="bilinear", align_corners=False)[:, 0]
        flat = cam.flatten(1)
        lo, hi = flat.min(1)[0].view(-1, 1, 1), flat.max(1)[0].view(-1, 1, 1)
        cam = (cam - lo) / (hi - lo).clamp_min(1e-8)
        return cam.numpy(), tgt.numpy(), out.detach().gather(1, tgt.view(-1, 1))[:, 0].numpy()


def overlay(img_rgb: np.ndarray, cam: np.ndarray, alpha: float = 0.45) -> np.ndarray:
    """Blend a [0,1] map (resized to the image) onto an RGB uint8 image."""
    import cv2

    cam = cv2.resize(cam.astype(np.float32), (img_rgb.shape[1], img_rgb.shape[0]))
    heat = cv2.applyColorMap((cam * 255).astype(np.uint8), cv2.COLORMAP_VIRIDIS)[:, :, ::-1]
    return (img_rgb * (1 - alpha) + heat * alpha).astype(np.uint8)


def randomisation_check(model: PhaseToolNet, x: torch.Tensor, layer: str = "layer4", seed: int = 0) -> dict:
    """Spearman rank correlation between maps of the trained model and of a copy whose
    ``layer`` (and heads) are re-initialised. High correlation (> ~0.8) is a warning sign."""
    cam_a, tgt, _ = GradCAM(model, layer)(x)
    rnd = copy.deepcopy(model)
    torch.manual_seed(seed)
    for m in list(getattr(rnd.trunk, layer).modules()) + [rnd.phase_head]:
        if hasattr(m, "reset_parameters"):
            m.reset_parameters()
    cam_b, _, _ = GradCAM(rnd, layer)(x, target=tgt.tolist())
    rho = [spearmanr(a.ravel(), b.ravel())[0] if a.std() > 0 and b.std() > 0 else np.nan
           for a, b in zip(cam_a, cam_b)]
    ok = [r for r in rho if not np.isnan(r)]
    # an all-zero map (ReLU removed every positive contribution) has no ranking: counted, not scored
    return {"spearman_mean": float(np.mean(ok)) if ok else float("nan"), "per_image": [float(r) for r in rho],
            "n_degenerate": int(len(rho) - len(ok))}


def cam_shift(cam_clean: np.ndarray, cam_degraded: np.ndarray) -> dict:
    """How much does the model's attention move when the frame is damaged?
    Returns rank correlation and the overlap (IoU) of the top-20% regions."""
    out = []
    for a, b in zip(cam_clean, cam_degraded):
        ta, tb = a >= np.quantile(a, 0.8), b >= np.quantile(b, 0.8)
        out.append((spearmanr(a.ravel(), b.ravel())[0], (ta & tb).sum() / max((ta | tb).sum(), 1)))
    out = np.asarray(out)
    return {"spearman_mean": float(np.nanmean(out[:, 0])), "top20_iou_mean": float(out[:, 1].mean())}
