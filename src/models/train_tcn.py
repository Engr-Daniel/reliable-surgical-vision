"""Stage-2 training: causal MS-TCN on exported backbone features, on a CPU (Module 3).

One training sample = one whole procedure (T x 2048), so a "batch" is one video and an
epoch is 32 videos. On a laptop CPU an epoch takes seconds, not minutes.

Loss per stage (summed over stages, MS-TCN):
    weighted cross-entropy  +  lambda * truncated-MSE smoothing on log-probabilities
The smoothing term penalises the log-probability jumping between consecutive seconds
(clamped at tau so that genuine phase transitions are not punished without limit). It
is causal: it compares t with t-1 only.

Usage:
    python -m src.models.train_tcn --features .../features/r50_run1 --frames .../frames --out runs/m3/tcn1
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import time
from dataclasses import asdict, dataclass, field

import numpy as np
import torch
import torch.nn.functional as F

from ..data.datasets import FeatureSequenceDataset, phase_class_weights
from ..evaluation.crossfit import CHOLEC80_TRAIN, CHOLEC80_VAL
from ..evaluation.phase_metrics import temporal_report
from .tcn import CausalMSTCN


@dataclass
class TCNConfig:
    train_vids: list = field(default_factory=lambda: list(CHOLEC80_TRAIN))
    val_vids: list = field(default_factory=lambda: list(CHOLEC80_VAL))
    n_stages: int = 2
    n_layers: int = 8          # receptive field per stage = 1 + 2*(2^L - 1) seconds (k=3)
    ch: int = 64
    kernel_size: int = 3
    dropout: float = 0.5
    input_dropout: float = 0.0
    lr: float = 5e-4
    weight_decay: float = 1e-4
    epochs: int = 100
    patience: int = 15
    smooth_lambda: float = 0.15
    smooth_tau: float = 4.0
    class_weighting: bool = True
    seed: int = 20261112

    @classmethod
    def tecno(cls, **kw):
        """Closest to the TeCNO paper's stated recipe: 2 stages, weighted CE only (no
        smoothing term), Adam 5e-4. Layer count stays configurable: check it against the
        pinned TeCNO commit before a reproduction run."""
        return cls(**{"n_stages": 2, "smooth_lambda": 0.0, "lr": 5e-4, **kw})


def smoothing_loss(logits: torch.Tensor, tau: float) -> torch.Tensor:
    """logits (B, C, T). Truncated MSE between log-probs at t and t-1 (t-1 detached)."""
    lp = F.log_softmax(logits, dim=1)
    d = (lp[:, :, 1:] - lp[:, :, :-1].detach()) ** 2
    return torch.clamp(d, max=tau * tau).mean()


def mstcn_loss(outs, y, weight, lam, tau):
    total = 0.0
    for o in outs:
        total = total + F.cross_entropy(o, y, weight=weight) + lam * smoothing_loss(o, tau)
    return total


def _tensor(item):
    x = torch.from_numpy(item["features"]).T.unsqueeze(0)  # (1, D, T)
    y = torch.from_numpy(np.array(item["phase"], dtype=np.int64)).unsqueeze(0)  # (1, T)
    return x, y


@torch.no_grad()
def predict(model: CausalMSTCN, ds: FeatureSequenceDataset) -> dict:
    """{vid: (y_true (T,), probs (S, T, C))} for every stage."""
    model.eval()
    res = {}
    for item in ds:
        x, _ = _tensor(item)
        outs = model(x)
        res[item["vid"]] = (np.asarray(item["phase"]),
                            np.stack([o[0].softmax(0).T.numpy() for o in outs]))
    return res


def evaluate(pred: dict, stage: int = -1) -> dict:
    return temporal_report({v: (t, p[stage].argmax(1)) for v, (t, p) in pred.items()})


def train(cfg: TCNConfig, feature_dir: str, frames_dir: str, out_dir: str | None, verbose: bool = True,
          datasets: tuple | None = None, epoch_callback=None) -> dict:
    """Train with early stopping on ``cfg.val_vids``. Returns the best checkpoint dict.

    out_dir=None keeps everything in memory (used by tuning). ``datasets`` lets callers pass
    pre-loaded (train, val) datasets; ``epoch_callback(epoch, report)`` is called after
    each validation (Optuna uses it for pruning)."""
    torch.manual_seed(cfg.seed)
    rng = np.random.default_rng(cfg.seed)
    if datasets is None:
        tr = FeatureSequenceDataset(feature_dir, frames_dir, cfg.train_vids)
        va = FeatureSequenceDataset(feature_dir, frames_dir, cfg.val_vids)
    else:
        tr, va = datasets
    in_dim = tr[0]["features"].shape[1]
    model = CausalMSTCN(in_dim, 7, cfg.ch, cfg.n_layers, cfg.n_stages, cfg.kernel_size, cfg.dropout, cfg.input_dropout)
    w = None
    if cfg.class_weighting:
        w = torch.tensor(phase_class_weights(np.concatenate([it["phase"] for it in tr])), dtype=torch.float32)
    opt = torch.optim.Adam(model.parameters(), lr=cfg.lr, weight_decay=cfg.weight_decay)
    hist_path = None
    if out_dir is not None:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "config.json"), "w") as fh:
            json.dump({**asdict(cfg), "in_dim": in_dim, "receptive_field_s": model.receptive_field()}, fh, indent=1)
        hist_path = os.path.join(out_dir, "history.csv")
        if os.path.exists(hist_path):
            os.remove(hist_path)
    best, bad, best_ck = -1.0, 0, None
    for ep in range(cfg.epochs):
        model.train()
        t0, losses = time.time(), []
        for i in rng.permutation(len(tr)):
            x, y = _tensor(tr[int(i)])
            loss = mstcn_loss(model(x), y, w, cfg.smooth_lambda, cfg.smooth_tau)
            opt.zero_grad()
            loss.backward()
            opt.step()
            losses.append(float(loss.detach()))
        rep = evaluate(predict(model, va))
        score = rep["frame_macro_f1"]
        improved = score > best
        if improved:
            best, bad = score, 0
            best_ck = {"model": {k: v.detach().clone() for k, v in model.state_dict().items()},
                       "config": {**asdict(cfg), "in_dim": in_dim}, "epoch": ep, "val": rep}
            if out_dir is not None:
                torch.save(best_ck, os.path.join(out_dir, "best.pt"))
        else:
            bad += 1
        row = {"epoch": ep, "train_loss": round(float(np.mean(losses)), 5), "val_acc": round(rep["frame_accuracy"], 4),
               "val_macro_f1": round(score, 4), "val_edit": round(rep["edit_score_mean"], 2),
               "val_switches_per_hour": round(rep["pred_switches_per_hour"], 1), "sec": round(time.time() - t0, 2),
               "best": improved}
        if hist_path is not None:
            with open(hist_path, "a", newline="") as fh:
                wr = csv.DictWriter(fh, fieldnames=list(row))
                if ep == 0:
                    wr.writeheader()
                wr.writerow(row)
        if epoch_callback is not None:
            epoch_callback(ep, rep)
        if verbose and (improved or ep % 10 == 0):
            print(row, flush=True)
        if bad >= cfg.patience:
            break
    return best_ck


def load(ckpt) -> CausalMSTCN:
    """ckpt: path to best.pt or an in-memory checkpoint dict."""
    ck = torch.load(ckpt, map_location="cpu", weights_only=False) if isinstance(ckpt, str) else ckpt
    c = ck["config"]
    m = CausalMSTCN(c["in_dim"], 7, c["ch"], c["n_layers"], c["n_stages"], c["kernel_size"], c["dropout"],
                    c.get("input_dropout", 0.0))
    m.load_state_dict(ck["model"])
    return m.eval()


def export_predictions(model: CausalMSTCN, feature_dir: str, frames_dir: str, vids, out_dir: str):
    """Per video: probs (S, T, C) of every stage. These feed the V0 monitor features (P2.4)."""
    os.makedirs(out_dir, exist_ok=True)
    pred = predict(model, FeatureSequenceDataset(feature_dir, frames_dir, list(vids)))
    for v, (y, p) in pred.items():
        np.savez_compressed(os.path.join(out_dir, f"video{v:02d}.tcn.npz"), probs=p.astype(np.float32), phase=y)
    return sorted(pred)


def main():
    from ..data.extract import parse_range

    ap = argparse.ArgumentParser()
    ap.add_argument("--features", required=True)
    ap.add_argument("--frames", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default=None)
    ap.add_argument("--preset", choices=["default", "tecno"], default="default")
    ap.add_argument("--export-videos", default="1-40", help="videos to write predictions for (test only when frozen)")
    a = ap.parse_args()
    over = json.load(open(a.config)) if a.config else {}
    cfg = TCNConfig.tecno(**over) if a.preset == "tecno" else TCNConfig(**over)
    best = train(cfg, a.features, a.frames, a.out)
    print("best epoch", best["epoch"], json.dumps({k: best["val"][k] for k in
          ["frame_accuracy", "frame_macro_f1", "video_accuracy_mean", "edit_score_mean"]}))
    export_predictions(load(os.path.join(a.out, "best.pt")), a.features, a.frames, parse_range(a.export_videos),
                       os.path.join(a.out, "predictions"))


if __name__ == "__main__":
    main()
