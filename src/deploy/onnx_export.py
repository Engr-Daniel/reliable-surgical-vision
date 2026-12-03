"""Export the two models to ONNX for deployment (Module 4).

- Backbone: (B, 3, H, W) normalised image -> (features, phase_logits). Batch axis dynamic.
- Temporal model: exported as a **stateful single-step graph**. ONNX has no hidden state,
  so the per-layer buffers of ``StreamingMSTCN`` become explicit inputs and outputs:
      (feat, buf_0, ..., buf_n) -> (logits, new_buf_0, ..., new_buf_n)
  The caller feeds the returned buffers back in at the next second. This is the standard
  way to deploy any streaming model (RNNs, streaming speech models) through ONNX.

Every export is verified against PyTorch on the same inputs (``max_abs_diff``).
"""
from __future__ import annotations

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

from ..models.backbone import PhaseToolNet
from ..models.tcn import CausalMSTCN

OPSET = 17


def _export(module, args, path, input_names, output_names, dynamic_axes=None):
    module.eval()
    kw = dict(input_names=input_names, output_names=output_names, opset_version=OPSET, dynamic_axes=dynamic_axes)
    try:  # classic TorchScript-based exporter: mature, handles these models cleanly
        torch.onnx.export(module, args, path, dynamo=False, **kw)
    except TypeError:  # older torch without the ``dynamo`` argument
        torch.onnx.export(module, args, path, **kw)
    return path


class _BackboneOut(nn.Module):
    def __init__(self, m: PhaseToolNet):
        super().__init__()
        self.m = m

    def forward(self, x):
        o = self.m(x)
        return o["features"], o["phase_logits"]


def export_backbone(model: PhaseToolNet, path: str, size=(224, 400)) -> str:
    x = torch.randn(1, 3, *size)
    return _export(_BackboneOut(model), (x,), path, ["image"], ["features", "phase_logits"],
                   {"image": {0: "batch"}, "features": {0: "batch"}, "phase_logits": {0: "batch"}})


class StreamingStep(nn.Module):
    """One second of causal MS-TCN inference with explicit buffers (exportable)."""

    def __init__(self, model: CausalMSTCN):
        super().__init__()
        self.m = model.eval()
        self.shapes = [(1, l.conv.in_channels, l.conv.left) for s in self.m.stages for l in s.layers]

    def init_buffers(self) -> list:
        return [torch.zeros(s) for s in self.shapes]

    def forward(self, feat, *bufs):
        new, k = [], 0
        h_in = feat.unsqueeze(-1)  # (1, D, 1)
        out = None
        for si, stage in enumerate(self.m.stages):
            if si > 0:
                h_in = F.softmax(out, dim=1)
            h = stage.inp(h_in)
            for layer in stage.layers:
                c = layer.conv
                window = torch.cat([bufs[k], h], dim=2)
                new.append(window[:, :, 1:])
                y = F.conv1d(window, c.weight, c.bias, dilation=c.dilation)
                h = h + layer.pw(F.relu(y))
                k += 1
            out = stage.out(h)
        return (out.squeeze(-1), *new)


def export_tcn_step(model: CausalMSTCN, path: str) -> str:
    step = StreamingStep(model)
    d = model.stages[0].inp.in_channels
    bufs = step.init_buffers()
    names = [f"buf_{i}" for i in range(len(bufs))]
    return _export(step, (torch.zeros(1, d), *bufs), path, ["feat", *names], ["logits", *[f"new_{n}" for n in names]])


def ort_session(path: str, threads: int | None = None):
    import onnxruntime as ort

    so = ort.SessionOptions()
    if threads:
        so.intra_op_num_threads = threads
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])


class OnnxStreamingTCN:
    """Drop-in replacement for StreamingMSTCN backed by onnxruntime."""

    def __init__(self, path: str, model_for_shapes: CausalMSTCN, threads: int | None = None):
        self.sess = ort_session(path, threads)
        self.shapes = StreamingStep(model_for_shapes).shapes
        self.reset()

    def reset(self):
        self.bufs = [np.zeros(s, np.float32) for s in self.shapes]

    def step(self, feat: np.ndarray) -> np.ndarray:
        feeds = {"feat": feat.reshape(1, -1).astype(np.float32), **{f"buf_{i}": b for i, b in enumerate(self.bufs)}}
        out = self.sess.run(None, feeds)
        self.bufs = out[1:]
        return out[0][0]


def max_abs_diff(a, b) -> float:
    return float(np.max(np.abs(np.asarray(a, np.float64) - np.asarray(b, np.float64))))
