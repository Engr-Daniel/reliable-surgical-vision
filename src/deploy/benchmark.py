"""Latency benchmarks against the real-time budget (Module 4).

Measure, don't assume: per-call latency distribution (p50, p95, p99) after warm-up, with a
fixed thread count. p95 matters more than the mean for a live system: the budget must hold
for nearly every frame, not on average.

Budgets: the phase model runs at 1 fps (1,000 ms per frame). A stricter 25 fps budget
(40 ms) is reported too, for the case of per-frame inference on the full video stream.

    python -m src.deploy.benchmark --out experiments/m4-latency --threads 2
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import tempfile
import time

import numpy as np
import torch

BUDGET_MS = {"1 fps": 1000.0, "25 fps": 40.0}


def latency(fn, n: int = 50, warmup: int = 5) -> dict:
    for _ in range(warmup):
        fn()
    t = []
    for _ in range(n):
        t0 = time.perf_counter()
        fn()
        t.append((time.perf_counter() - t0) * 1000)
    t = np.asarray(t)
    return {"p50_ms": float(np.percentile(t, 50)), "p95_ms": float(np.percentile(t, 95)),
            "p99_ms": float(np.percentile(t, 99)), "mean_ms": float(t.mean()), "n": n}


def run(out_dir: str, threads: int = 2, arch: str = "resnet50", size=(224, 400), n: int = 30, calib=None) -> dict:
    """Backbone (torch fp32, ONNX fp32, ONNX INT8) and TCN step (torch, ONNX) latency.
    ``calib``: an optional FrameCalibrationReader; without it, random tensors calibrate
    INT8 (fine for latency, meaningless for accuracy)."""
    from ..models.backbone import PhaseToolNet
    from ..models.tcn import CausalMSTCN, StreamingMSTCN
    from .onnx_export import export_backbone, export_tcn_step, ort_session, OnnxStreamingTCN
    from .quantize import quantize_backbone

    torch.set_num_threads(threads)
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp()
    torch.manual_seed(0)
    bb = PhaseToolNet(arch, pretrained=False).eval()
    x = torch.randn(1, 3, *size)
    res = {"machine": platform.processor() or platform.machine(), "threads": threads, "arch": arch,
           "input": list(size), "torch": torch.__version__}

    with torch.inference_mode():
        res["backbone_torch_fp32"] = latency(lambda: bb(x), n)
    p32 = export_backbone(bb, os.path.join(tmp, "bb32.onnx"), size)
    s32 = ort_session(p32, threads)
    xn = x.numpy()
    res["backbone_onnx_fp32"] = latency(lambda: s32.run(None, {"image": xn}), n)

    class _Rand:
        def __init__(self):
            g = np.random.default_rng(0)
            self.b = [g.normal(size=(4, 3, *size)).astype(np.float32) for _ in range(4)]
            self.it = iter(self.b)

        def get_next(self):
            b = next(self.it, None)
            return None if b is None else {"image": b}

    p8 = quantize_backbone(p32, os.path.join(tmp, "bb8.onnx"), calib or _Rand())
    s8 = ort_session(p8, threads)
    res["backbone_onnx_int8"] = latency(lambda: s8.run(None, {"image": xn}), n)
    res["model_size_mb"] = {"fp32": os.path.getsize(p32) / 1e6, "int8": os.path.getsize(p8) / 1e6}

    tcn = CausalMSTCN(bb.feat_dim).eval()
    st = StreamingMSTCN(tcn)
    f = torch.randn(bb.feat_dim)
    res["tcn_step_torch"] = latency(lambda: st.step(f), n * 5)
    ot = OnnxStreamingTCN(export_tcn_step(tcn, os.path.join(tmp, "tcn.onnx")), tcn, threads)
    fn = f.numpy()
    res["tcn_step_onnx"] = latency(lambda: ot.step(fn), n * 5)

    best_bb = min(res[k]["p95_ms"] for k in ["backbone_torch_fp32", "backbone_onnx_fp32", "backbone_onnx_int8"])
    total = best_bb + min(res["tcn_step_torch"]["p95_ms"], res["tcn_step_onnx"]["p95_ms"])
    res["end_to_end_p95_ms_best"] = total
    res["meets_budget"] = {k: bool(total <= v) for k, v in BUDGET_MS.items()}
    with open(os.path.join(out_dir, "latency.json"), "w") as fh:
        json.dump(res, fh, indent=1)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="experiments/m4-latency")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--arch", default="resnet50")
    ap.add_argument("--n", type=int, default=30)
    a = ap.parse_args()
    r = run(a.out, a.threads, a.arch, n=a.n)
    for k, v in r.items():
        if isinstance(v, dict) and "p50_ms" in v:
            print(f"{k:22s} p50 {v['p50_ms']:8.2f} ms   p95 {v['p95_ms']:8.2f} ms")
    print("model size MB", {k: round(v, 1) for k, v in r["model_size_mb"].items()})
    print("end-to-end p95 (best path)", round(r["end_to_end_p95_ms_best"], 1), "ms ->", r["meets_budget"])


if __name__ == "__main__":
    main()
