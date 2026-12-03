"""Stage-1 training: fine-tune the phase/tool backbone on 1-fps frames (Module 2).

Built for free Colab (T4, sessions that disconnect):
- **Exact resume.** Checkpoints are written atomically every ``ckpt_every`` steps and at
  each epoch end. They hold model, optimiser, scheduler, AMP scaler, RNG states and the
  position inside the epoch. The batch order of epoch e is a pure function of
  (seed, e), so an interrupted run continues with the same batches it would have seen.
  With num_workers=0 the resumed run is bit-identical (tested); with workers, batch order
  is identical but random augmentations differ after the resume point.
- **Mixed precision** (fp16 autocast + gradient scaling) and channels-last on CUDA:
  roughly 2x throughput on a T4's tensor cores. Off on CPU.
- **Validation** on Cholec80 33–40 only; early stopping on frame-level macro F1, which
  is sensitive to the short, rare phases.

Usage:
    python -m src.models.train_backbone --frames /content/frames --out /content/drive/MyDrive/rsv/m2/run1
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import time
from dataclasses import asdict, dataclass, field

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from ..data.cholec80 import PHASES
from ..data.datasets import FrameDataset
from ..evaluation.crossfit import CHOLEC80_TRAIN, CHOLEC80_VAL
from ..evaluation.phase_metrics import phase_report, tool_map
from .backbone import PhaseToolNet
from .robust import NETWORK_KINDS, DamageFrameDataset, jsd
from .transforms import eval_transform, train_transform


@dataclass
class Config:
    arch: str = "resnet50"
    pretrained: bool = True
    train_vids: list = field(default_factory=lambda: list(CHOLEC80_TRAIN))
    val_vids: list = field(default_factory=lambda: list(CHOLEC80_VAL))
    epochs: int = 12
    batch_size: int = 64
    lr: float = 1e-4             # trunk LR; heads use lr * head_lr_mult
    head_lr_mult: float = 10.0
    weight_decay: float = 1e-4
    warmup_steps: int = 500
    label_smoothing: float = 0.05
    tool_loss_weight: float = 1.0
    class_weighting: bool = True  # median-frequency balancing
    frames_per_epoch: int = 0     # 0 = all training frames; else a random subset per epoch
    grad_clip: float = 2.0
    amp: bool = True
    num_workers: int = 2
    seed: int = 20261112
    ckpt_every: int = 500
    patience: int = 4
    hflip: float = 0.0
    eval_batch_size: int = 128
    image_size: tuple = (224, 400)  # (H, W); 16:9
    # Module 6 (exploratory robustness fine-tuning); defaults leave M2 behaviour unchanged
    init_from: str = ""            # start from this checkpoint's weights (e.g. the M2 best.pt)
    damage_p: float = 0.0          # probability a training frame is damaged (plain augmentation)
    damage_kinds: list = field(default_factory=lambda: list(NETWORK_KINDS))
    damage_max_severity: int = 4
    consistency_weight: float = 0.0  # > 0: paired clean/damaged views + JSD consistency loss


# ---------------------------------------------------------------- utilities
def seed_everything(seed: int):
    random.seed(seed)
    np.random.seed(seed % 2**32)
    torch.manual_seed(seed)


def rng_state():
    s = {"python": random.getstate(), "numpy": np.random.get_state(), "torch": torch.get_rng_state()}
    if torch.cuda.is_available():
        s["cuda"] = torch.cuda.get_rng_state_all()
    return s


def set_rng_state(s):
    random.setstate(s["python"])
    np.random.set_state(s["numpy"])
    torch.set_rng_state(s["torch"])
    if "cuda" in s and torch.cuda.is_available():
        torch.cuda.set_rng_state_all(s["cuda"])


def atomic_save(obj, path: str):
    tmp = path + ".tmp"
    torch.save(obj, tmp)
    os.replace(tmp, path)


def epoch_order(n: int, seed: int, epoch: int, subset: int = 0) -> np.ndarray:
    """Deterministic batch order for an epoch (a pure function of seed and epoch)."""
    g = np.random.default_rng([seed, epoch])
    order = g.permutation(n)
    return order[:subset] if subset and subset < n else order


def lr_lambda(step: int, warmup: int, total: int) -> float:
    """Linear warm-up then cosine decay to 0 (multiplier on the base LR)."""
    if step < warmup:
        return (step + 1) / warmup
    prog = min(1.0, (step - warmup) / max(1, total - warmup))
    return 0.5 * (1 + math.cos(math.pi * prog))


class _Subset(torch.utils.data.Dataset):
    def __init__(self, ds, idx):
        self.ds, self.idx = ds, idx

    def __len__(self):
        return len(self.idx)

    def __getitem__(self, i):
        return self.ds[int(self.idx[i])]


def _worker_init(worker_id):
    s = torch.initial_seed() % 2**32
    np.random.seed(s)
    random.seed(s)


# ---------------------------------------------------------------- training
class Trainer:
    def __init__(self, cfg: Config, frames_dir: str, out_dir: str, device: str | None = None):
        self.cfg, self.frames_dir, self.out = cfg, frames_dir, out_dir
        os.makedirs(out_dir, exist_ok=True)
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.use_amp = cfg.amp and self.device.type == "cuda"
        seed_everything(cfg.seed)
        if cfg.damage_p > 0 or cfg.consistency_weight > 0:
            self.train_ds = DamageFrameDataset(frames_dir, cfg.train_vids, tuple(cfg.image_size), cfg.damage_p,
                                               cfg.damage_kinds, cfg.damage_max_severity,
                                               paired=cfg.consistency_weight > 0, hflip=cfg.hflip)
        else:
            self.train_ds = FrameDataset(frames_dir, cfg.train_vids,
                                         transform=train_transform(tuple(cfg.image_size), hflip=cfg.hflip))
        self.val_ds = FrameDataset(frames_dir, cfg.val_vids, transform=eval_transform(tuple(cfg.image_size)))
        # with init_from, the ImageNet download is pointless: the weights are overwritten next
        self.model = PhaseToolNet(cfg.arch, cfg.pretrained and not cfg.init_from)
        if cfg.init_from:
            self.model.load_state_dict(torch.load(cfg.init_from, map_location="cpu", weights_only=False)["model"])
        self.model = self.model.to(self.device)
        if self.device.type == "cuda":
            self.model = self.model.to(memory_format=torch.channels_last)
        w = torch.tensor(self.train_ds.class_weights(), dtype=torch.float32) if cfg.class_weighting else None
        self.phase_loss = nn.CrossEntropyLoss(weight=w.to(self.device) if w is not None else None,
                                              label_smoothing=cfg.label_smoothing)
        self.opt = torch.optim.AdamW(self.model.param_groups(cfg.lr, cfg.head_lr_mult, cfg.weight_decay))
        n = cfg.frames_per_epoch or len(self.train_ds)
        self.steps_per_epoch = max(1, min(n, len(self.train_ds)) // cfg.batch_size)
        self.total_steps = self.steps_per_epoch * cfg.epochs
        self.sched = torch.optim.lr_scheduler.LambdaLR(
            self.opt, lambda s: lr_lambda(s, cfg.warmup_steps, self.total_steps))
        self.scaler = torch.amp.GradScaler("cuda", enabled=self.use_amp)
        self.state = {"epoch": 0, "batch_in_epoch": 0, "global_step": 0, "best_score": -1.0,
                      "best_epoch": -1, "bad_epochs": 0, "done": False}
        self.history_path = os.path.join(out_dir, "history.csv")
        with open(os.path.join(out_dir, "config.json"), "w") as fh:
            json.dump(asdict(cfg), fh, indent=2)

    # ---- checkpointing
    @property
    def last_path(self):
        return os.path.join(self.out, "last.pt")

    def save(self):
        atomic_save({"model": self.model.state_dict(), "opt": self.opt.state_dict(),
                     "sched": self.sched.state_dict(), "scaler": self.scaler.state_dict(),
                     "state": dict(self.state), "rng": rng_state(), "config": asdict(self.cfg)}, self.last_path)

    def try_resume(self) -> bool:
        if not os.path.exists(self.last_path):
            return False
        ck = torch.load(self.last_path, map_location=self.device, weights_only=False)
        self.model.load_state_dict(ck["model"])
        self.opt.load_state_dict(ck["opt"])
        self.sched.load_state_dict(ck["sched"])
        self.scaler.load_state_dict(ck["scaler"])
        self.state = ck["state"]
        set_rng_state(ck["rng"])
        return True

    # ---- loops
    def _loader(self, epoch: int, start_batch: int):
        cfg = self.cfg
        order = epoch_order(len(self.train_ds), cfg.seed, epoch, cfg.frames_per_epoch)
        order = order[: self.steps_per_epoch * cfg.batch_size][start_batch * cfg.batch_size:]
        g = torch.Generator()
        g.manual_seed(cfg.seed * 1000 + epoch * 100 + start_batch)  # worker augmentation seeds
        return torch.utils.data.DataLoader(
            _Subset(self.train_ds, order), batch_size=cfg.batch_size, shuffle=False, drop_last=True,
            num_workers=cfg.num_workers, pin_memory=self.device.type == "cuda", worker_init_fn=_worker_init,
            generator=g, persistent_workers=False)

    def _loss(self, out, batch):
        lp = self.phase_loss(out["phase_logits"].float(), batch["phase"].to(self.device))
        lt = F.binary_cross_entropy_with_logits(out["tool_logits"].float(), batch["tools"].to(self.device))
        return lp + self.cfg.tool_loss_weight * lt, lp.detach(), lt.detach()

    def train_step(self, batch) -> dict:
        self.model.train()
        paired = "image_damaged" in batch
        x = batch["image"]
        if paired:  # one forward pass over [clean views; damaged views]
            x = torch.cat([x, batch["image_damaged"]])
            batch = {**batch, "phase": batch["phase"].repeat(2), "tools": batch["tools"].repeat(2, 1)}
        x = x.to(self.device, non_blocking=True)
        if self.device.type == "cuda":
            x = x.contiguous(memory_format=torch.channels_last)
        with torch.autocast(self.device.type, dtype=torch.float16, enabled=self.use_amp):
            out = self.model(x)
        loss, lp, lt = self._loss(out, batch)
        cons = torch.zeros(())
        if paired:
            a, b = out["phase_logits"].chunk(2)
            cons = jsd(a, b)
            loss = loss + self.cfg.consistency_weight * cons
        self.opt.zero_grad(set_to_none=True)
        self.scaler.scale(loss).backward()
        self.scaler.unscale_(self.opt)  # clip true gradients, not scaled ones
        gnorm = torch.nn.utils.clip_grad_norm_(self.model.parameters(), self.cfg.grad_clip)
        self.scaler.step(self.opt)
        self.scaler.update()
        self.sched.step()
        return {"loss": float(loss.detach()), "phase_loss": float(lp), "tool_loss": float(lt), "grad_norm": float(gnorm),
                "consistency": float(cons.detach())}

    @torch.no_grad()
    def predict(self, ds: FrameDataset, batch_size: int | None = None):
        """Returns per-video dict of (phase_true, phase_prob, tool_true, tool_prob)."""
        self.model.eval()
        dl = torch.utils.data.DataLoader(ds, batch_size=batch_size or self.cfg.eval_batch_size, shuffle=False,
                                         num_workers=self.cfg.num_workers, pin_memory=self.device.type == "cuda")
        res: dict = {}
        for b in dl:
            x = b["image"].to(self.device, non_blocking=True)
            if self.device.type == "cuda":
                x = x.contiguous(memory_format=torch.channels_last)
            with torch.autocast(self.device.type, dtype=torch.float16, enabled=self.use_amp):
                out = self.model(x)
            pp = out["phase_logits"].float().softmax(-1).cpu().numpy()
            tp = out["tool_logits"].float().sigmoid().cpu().numpy()
            for i, v in enumerate(b["vid"].tolist()):
                r = res.setdefault(v, ([], [], [], []))
                r[0].append(int(b["phase"][i]))
                r[1].append(pp[i])
                r[2].append(b["tools"][i].numpy())
                r[3].append(tp[i])
        return {v: tuple(np.asarray(a) for a in r) for v, r in res.items()}

    def validate(self) -> dict:
        pred = self.predict(self.val_ds)
        rep = phase_report({v: (r[0], r[1].argmax(1)) for v, r in pred.items()})
        yt = np.concatenate([r[0] for r in pred.values()])
        pp = np.concatenate([r[1] for r in pred.values()])
        rep["val_nll"] = float(-np.mean(np.log(np.clip(pp[np.arange(len(yt)), yt], 1e-12, 1))))
        rep["tool_map"] = tool_map(np.concatenate([r[2] for r in pred.values()]),
                                   np.concatenate([r[3] for r in pred.values()]))
        return rep

    def _log(self, row: dict):
        new = not os.path.exists(self.history_path)
        with open(self.history_path, "a", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(row))
            if new:
                w.writeheader()
            w.writerow(row)

    def fit(self, max_steps: int | None = None, log_every: int = 50) -> dict:
        """Train until done (or until ``max_steps`` more steps, to simulate an interruption)."""
        cfg, st = self.cfg, self.state
        steps_this_call = 0
        while st["epoch"] < cfg.epochs and not st["done"]:
            t0, n_img, run = time.time(), 0, []
            for batch in self._loader(st["epoch"], st["batch_in_epoch"]):
                m = self.train_step(batch)
                run.append(m)
                n_img += len(batch["phase"]) * (2 if "image_damaged" in batch else 1)
                st["batch_in_epoch"] += 1
                st["global_step"] += 1
                steps_this_call += 1
                if st["global_step"] % cfg.ckpt_every == 0:
                    self.save()
                if log_every and st["global_step"] % log_every == 0:
                    print(f"ep {st['epoch']} step {st['global_step']} loss {np.mean([r['loss'] for r in run[-log_every:]]):.4f} "
                          f"lr {self.sched.get_last_lr()[0]:.2e} {n_img / (time.time() - t0):.0f} img/s", flush=True)
                if max_steps is not None and steps_this_call >= max_steps:
                    self.save()
                    return {"interrupted": True, **st}
            rep = self.validate()
            score = rep["frame_macro_f1"]
            improved = score > st["best_score"]
            if improved:
                st.update(best_score=score, best_epoch=st["epoch"], bad_epochs=0)
                atomic_save({"model": self.model.state_dict(), "config": asdict(cfg), "val": rep,
                             "epoch": st["epoch"]}, os.path.join(self.out, "best.pt"))
            else:
                st["bad_epochs"] += 1
            self._log({"epoch": st["epoch"], "step": st["global_step"],
                       "train_loss": round(float(np.mean([r["loss"] for r in run])), 5),
                       "train_phase_loss": round(float(np.mean([r["phase_loss"] for r in run])), 5),
                       "train_tool_loss": round(float(np.mean([r["tool_loss"] for r in run])), 5),
                       "train_consistency": round(float(np.mean([r["consistency"] for r in run])), 5),
                       "val_nll": round(rep["val_nll"], 5), "val_frame_acc": round(rep["frame_accuracy"], 4),
                       "val_macro_f1": round(score, 4), "val_video_acc": round(rep["video_accuracy_mean"], 4),
                       "val_tool_map": round(rep["tool_map"], 4), "lr": self.sched.get_last_lr()[0],
                       "img_per_s": round(n_img / (time.time() - t0), 1), "best": improved})
            with open(os.path.join(self.out, f"val_epoch{st['epoch']:02d}.json"), "w") as fh:
                json.dump(rep, fh, indent=1)
            print(f"== epoch {st['epoch']} val macroF1 {score:.4f} acc {rep['frame_accuracy']:.4f} "
                  f"toolmAP {rep['tool_map']:.4f} {'*best*' if improved else ''}", flush=True)
            st["epoch"] += 1
            st["batch_in_epoch"] = 0
            if st["bad_epochs"] >= cfg.patience:
                st["done"] = True
            self.save()
        st["done"] = True
        self.save()
        return dict(st)


# ---------------------------------------------------------------- sanity check
def overfit_one_batch(model: PhaseToolNet, batch: dict, steps: int = 60, lr: float = 1e-3, device="cpu") -> list:
    """Classic sanity check: a correct pipeline drives the loss on one fixed batch towards zero.
    If it cannot, something is broken (labels, loss, optimiser, data) before any long run."""
    model.train().to(device)
    opt = torch.optim.Adam(model.parameters(), lr=lr)
    x, y, t = batch["image"].to(device), batch["phase"].to(device), batch["tools"].to(device)
    losses = []
    for _ in range(steps):
        out = model(x)
        loss = F.cross_entropy(out["phase_logits"], y) + F.binary_cross_entropy_with_logits(out["tool_logits"], t)
        opt.zero_grad()
        loss.backward()
        opt.step()
        losses.append(float(loss.detach()))
    return losses


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default=None, help="JSON with Config overrides")
    a = ap.parse_args()
    cfg = Config(**(json.load(open(a.config)) if a.config else {}))
    tr = Trainer(cfg, a.frames, a.out)
    print("resumed" if tr.try_resume() else "fresh start", tr.state, flush=True)
    print(json.dumps(tr.fit(), default=str))


if __name__ == "__main__":
    main()
