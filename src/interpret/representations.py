"""Layer-wise representations, CKA drift and linear probes (Module 5).

Questions this answers (on validation frames only; exploratory):
1. **Where** inside the backbone does network damage change the representation?
   Compare activations of clean and damaged versions of the *same* frames, layer by layer,
   with linear CKA. Early layers react to pixels; if layer4 barely changes, the damage is
   "absorbed" before it reaches the decision; if it changes a lot, predictions are at risk.
2. **What** information is linearly readable at each layer? Linear probes for phase,
   tools, and *whether the frame is damaged*. A damage probe that works on internal
   features means the model "knows" its input is bad, which is evidence for the V0/V1
   monitor features of RQ1.

Probes follow two rules from the probing literature (Hewitt & Liang, EMNLP 2019):
procedure-grouped cross-validation (no frames of one video on both sides), and a
**control task** with shuffled labels, so we report *selectivity* (real minus control)
rather than an accuracy that a large probe could reach by memorisation.
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn.functional as F
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import balanced_accuracy_score, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from ..models.backbone import PhaseToolNet

LAYERS = ("layer1", "layer2", "layer3", "layer4", "pool")


@torch.no_grad()
def layer_activations(model: PhaseToolNet, x: torch.Tensor, layers=LAYERS, grid=(2, 4)) -> dict:
    """Activations of each ResNet stage, average-pooled to a coarse spatial grid
    (keeps rough 'where' information while making dimensions manageable), flattened to (B, d).
    'pool' is the 2048-d (or 512-d) global feature that M3 consumes."""
    model.eval()
    acts, hooks = {}, []
    for name in layers:
        if name == "pool":
            continue
        hooks.append(getattr(model.trunk, name).register_forward_hook(
            lambda m, i, o, n=name: acts.__setitem__(n, F.adaptive_avg_pool2d(o, grid).flatten(1))))
    feat = model.features(x)
    for h in hooks:
        h.remove()
    if "pool" in layers:
        acts["pool"] = feat
    return {k: acts[k].cpu().numpy() for k in layers}


def linear_cka(x: np.ndarray, y: np.ndarray) -> float:
    """Linear centred kernel alignment (Kornblith et al., ICML 2019) between two
    representations of the same n inputs: 1 = identical up to rotation and isotropic
    scaling, near 0 = unrelated. Works across different dimensionalities."""
    x = np.asarray(x, np.float64)
    y = np.asarray(y, np.float64)
    x = x - x.mean(0)
    y = y - y.mean(0)
    hsic = np.linalg.norm(y.T @ x, "fro") ** 2
    return float(hsic / (np.linalg.norm(x.T @ x, "fro") * np.linalg.norm(y.T @ y, "fro") + 1e-12))


def cka_drift(clean: dict, degraded: dict) -> dict:
    """Per layer: CKA between activations of clean and degraded versions of the same frames."""
    return {k: linear_cka(clean[k], degraded[k]) for k in clean}


def probe(features: np.ndarray, labels: np.ndarray, groups: np.ndarray, n_splits: int = 4, control: bool = True,
          seed: int = 0, C: float = 0.1) -> dict:
    """Linear probe with procedure-grouped CV. Binary labels -> AUROC; multiclass -> balanced accuracy.
    Control task: labels permuted *within each procedure*, which keeps label frequencies
    per video but destroys the link to the input."""
    labels = np.asarray(labels)
    groups = np.asarray(groups)
    binary = len(np.unique(labels)) == 2
    k = min(n_splits, len(np.unique(groups)))

    def cv(y):
        scores = []
        for tr, te in GroupKFold(k).split(features, y, groups):
            if len(np.unique(y[tr])) < 2:
                continue
            clf = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=2000))
            clf.fit(features[tr], y[tr])
            if binary:
                if len(np.unique(y[te])) < 2:
                    continue
                scores.append(roc_auc_score(y[te], clf.predict_proba(features[te])[:, 1]))
            else:
                scores.append(balanced_accuracy_score(y[te], clf.predict(features[te])))
        return float(np.mean(scores)) if scores else float("nan")

    out = {"metric": "auroc" if binary else "balanced_accuracy", "score": cv(labels),
           "chance": 0.5 if binary else 1.0 / len(np.unique(labels))}
    if control:
        rng = np.random.default_rng(seed)
        ctrl = labels.copy()
        for g in np.unique(groups):
            m = groups == g
            ctrl[m] = rng.permutation(ctrl[m])
        out["control"] = cv(ctrl)
        out["selectivity"] = out["score"] - out["control"]
    return out
