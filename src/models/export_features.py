"""Export per-second backbone features for all videos (Module 2 -> Module 3).

For each video writes ``videoNN.npy`` (T, D) float16 features plus ``videoNN.probs.npz``
(phase and tool probabilities). The temporal model in M3 trains on these files on a CPU.

Note on videos 1–32: the backbone was trained on them, so their features are
"in-sample" (cleaner and more confident than features of unseen videos). TeCNO trains its
temporal stage the same way. M4 measures what this costs by comparing with
cross-fitted backbones. Features for videos 33–80 are out-of-sample.

Usage:
    python -m src.models.export_features --frames /content/frames --ckpt .../best.pt --out .../features
"""
from __future__ import annotations

import argparse
import os

import numpy as np
import torch

from ..data.datasets import FrameDataset
from .backbone import PhaseToolNet
from .transforms import eval_transform


@torch.no_grad()
def export(model: PhaseToolNet, frames_dir: str, vids, out_dir: str, batch_size: int = 128, num_workers: int = 2,
           device: str | None = None, amp: bool = True, image_size=(224, 400)) -> list:
    dev = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
    model = model.to(dev).eval()
    use_amp = amp and dev.type == "cuda"
    os.makedirs(out_dir, exist_ok=True)
    done = []
    for v in vids:
        path = os.path.join(out_dir, f"video{v:02d}.npy")
        ds = FrameDataset(frames_dir, [v], transform=eval_transform(tuple(image_size)))
        if os.path.exists(path) and len(np.load(path, mmap_mode="r")) == len(ds):
            done.append((v, "skipped"))
            continue
        dl = torch.utils.data.DataLoader(ds, batch_size=batch_size, shuffle=False, num_workers=num_workers)
        feats, pp, tp = [], [], []
        for b in dl:
            x = b["image"].to(dev)
            with torch.autocast(dev.type, dtype=torch.float16, enabled=use_amp):
                out = model(x)
            feats.append(out["features"].float().cpu().numpy().astype(np.float16))
            pp.append(out["phase_logits"].float().softmax(-1).cpu().numpy())
            tp.append(out["tool_logits"].float().sigmoid().cpu().numpy())
        f = np.concatenate(feats)
        assert len(f) == len(ds), "feature/label count mismatch"
        np.savez_compressed(os.path.join(out_dir, f"video{v:02d}.probs.npz"), phase=np.concatenate(pp),
                            tools=np.concatenate(tp))
        np.save(path + ".tmp.npy", f)
        os.replace(path + ".tmp.npy", path)
        done.append((v, f.shape))
    return done


def main():
    from ..data.extract import parse_range

    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", required=True)
    ap.add_argument("--ckpt", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--videos", default="1-80")
    a = ap.parse_args()
    ck = torch.load(a.ckpt, map_location="cpu", weights_only=False)
    model = PhaseToolNet(ck["config"]["arch"], pretrained=False)
    model.load_state_dict(ck["model"])
    size = ck["config"].get("image_size", (224, 400))
    for v, s in export(model, a.frames, parse_range(a.videos), a.out, image_size=size):
        print(f"video{v:02d}: {s}", flush=True)


if __name__ == "__main__":
    main()
