"""INT8 post-training static quantisation of the backbone, and what it costs (Module 4).

Static quantisation maps fp32 weights *and activations* to 8-bit integers. Weights are easy
(their range is known). Activation ranges depend on the data, so a **calibration set** of
real frames is run through the model to record them. We calibrate on training-video frames
(never validation or test) and quantise weights per output channel, in the QDQ format
that onnxruntime executes with integer kernels.

Quantisation is judged on more than accuracy. The study uses the model's *probabilities*
(monitor features, conformal sets: RQ2), so ``compare`` also reports calibration (ECE, NLL)
and how far the probabilities move, before and after.
"""
from __future__ import annotations

import os

import numpy as np

from ..data.datasets import FrameDataset
from ..evaluation.metrics import ece, nll
from ..models.transforms import eval_transform


class FrameCalibrationReader:
    """onnxruntime CalibrationDataReader over FramePack frames."""

    def __init__(self, frames_dir, vids, n=256, batch=16, size=(224, 400), seed=0, input_name="image"):
        ds = FrameDataset(frames_dir, vids, transform=eval_transform(size))
        idx = np.random.default_rng(seed).choice(len(ds), size=min(n, len(ds)), replace=False)
        self.batches = [np.stack([ds[int(i)]["image"].numpy() for i in idx[j:j + batch]])
                        for j in range(0, len(idx), batch)]
        self.input_name = input_name
        self.it = iter(self.batches)

    def get_next(self):
        b = next(self.it, None)
        return None if b is None else {self.input_name: b.astype(np.float32)}

    def rewind(self):
        self.it = iter(self.batches)


def quantize_backbone(fp32_path: str, int8_path: str, reader: FrameCalibrationReader, per_channel=True,
                      method: str = "minmax") -> str:
    """method: 'minmax' (full observed range) or 'percentile' (clips rare extreme activations)."""
    from onnxruntime.quantization import CalibrationMethod, QuantFormat, QuantType, quantize_static
    from onnxruntime.quantization.shape_inference import quant_pre_process

    pre = int8_path + ".pre.onnx"
    quant_pre_process(fp32_path, pre)  # shape inference + graph clean-up, recommended before quantising
    quantize_static(pre, int8_path, reader, quant_format=QuantFormat.QDQ, per_channel=per_channel,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8,
                    calibrate_method={"minmax": CalibrationMethod.MinMax,
                                      "percentile": CalibrationMethod.Percentile}[method])
    os.remove(pre)
    return int8_path


def _softmax(z):
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def predict_probs(sess, frames_dir, vids, size=(224, 400), batch=32):
    ds = FrameDataset(frames_dir, vids, transform=eval_transform(size))
    probs, y = [], []
    for j in range(0, len(ds), batch):
        items = [ds[i] for i in range(j, min(j + batch, len(ds)))]
        x = np.stack([it["image"].numpy() for it in items]).astype(np.float32)
        probs.append(_softmax(sess.run(["phase_logits"], {"image": x})[0]))
        y += [it["phase"] for it in items]
    return np.concatenate(probs), np.asarray(y)


def compare(sess_fp32, sess_int8, frames_dir, vids, size=(224, 400)) -> dict:
    """Accuracy, calibration and probability shift of INT8 vs FP32 on the same frames."""
    p32, y = predict_probs(sess_fp32, frames_dir, vids, size)
    p8, _ = predict_probs(sess_int8, frames_dir, vids, size)
    return {
        "n_frames": int(len(y)),
        "acc_fp32": float(np.mean(p32.argmax(1) == y)), "acc_int8": float(np.mean(p8.argmax(1) == y)),
        "top1_agreement": float(np.mean(p32.argmax(1) == p8.argmax(1))),
        "ece_fp32": ece(p32, y), "ece_int8": ece(p8, y),
        "nll_fp32": nll(p32, y), "nll_int8": nll(p8, y),
        "mean_abs_prob_shift": float(np.mean(np.abs(p32 - p8))),
        "max_conf_shift": float(np.max(np.abs(p32.max(1) - p8.max(1)))),
    }
