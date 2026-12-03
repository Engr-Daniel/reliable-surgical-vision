"""Module 4 tests: tuning, ablations, ONNX export, INT8 quantisation, latency (CPU, synthetic)."""
import json
import os

import numpy as np
import pytest
import torch

from src.data.extract import extract_video
from src.data.synthetic_cholec80 import make_procedure
from src.data.synthetic_features import write_dataset
from src.deploy.benchmark import latency
from src.deploy.onnx_export import (OnnxStreamingTCN, export_backbone, export_tcn_step, max_abs_diff,
                                    ort_session)
from src.deploy.quantize import FrameCalibrationReader, compare, quantize_backbone
from src.models.backbone import PhaseToolNet
from src.models.tcn import CausalMSTCN, StreamingMSTCN
from src.models.train_tcn import TCNConfig
from src.tuning.ablations import run as run_ablations
from src.tuning.optuna_tcn import inner_folds, refit_best, run_study

SMALL = (64, 112)


@pytest.fixture(scope="module")
def feats(tmp_path_factory):
    d = tmp_path_factory.mktemp("feat")
    write_dataset(str(d / "f"), str(d / "l"), range(1, 11), dim=16, mean_len=100)
    return str(d / "f"), str(d / "l")


@pytest.fixture(scope="module")
def frames(tmp_path_factory):
    root, out = tmp_path_factory.mktemp("c80"), tmp_path_factory.mktemp("frames")
    for v in (1, 2):
        make_procedure(str(root), v, seconds=16)
        extract_video(str(root), v, str(out))
    return str(out)


def test_inner_folds_partition():
    f = inner_folds(range(1, 33), 4)
    flat = sorted(v for x in f for v in x)
    assert flat == list(range(1, 33)) and all(len(x) == 8 for x in f)
    assert not set(range(33, 41)) & set(flat)


def test_optuna_study_resumes_and_refits(feats, tmp_path):
    fd, ld = feats
    base = TCNConfig(epochs=4, patience=4)
    study = run_study(fd, ld, str(tmp_path), n_trials=3, base=base, tune_vids=range(1, 9), k=2)
    assert len(study.trials) == 3
    again = run_study(fd, ld, str(tmp_path), n_trials=3, base=base, tune_vids=range(1, 9), k=2)
    assert len(again.trials) == 3  # loaded from SQLite, no extra trials
    s = refit_best(again, fd, ld, str(tmp_path), base=base, train_vids=range(1, 9), val_vids=[9, 10])
    assert 0 <= s["heldout_33_40"]["frame_accuracy"] <= 1
    assert json.load(open(tmp_path / "best.json"))["best_params"] == study.best_params


def test_ablations_paired_summary(feats, tmp_path):
    fd, ld = feats
    base = TCNConfig(train_vids=list(range(1, 9)), val_vids=[9, 10], epochs=3, patience=3, n_layers=5, ch=16)
    agg = run_ablations(fd, ld, str(tmp_path), seeds=(0, 1), base=base,
                        variants={"ref": {}, "1 stage": {"n_stages": 1}})
    assert list(agg.index) == ["ref", "1 stage"]
    assert agg.loc["ref", "delta_macro_f1_vs_ref"] == 0.0
    assert os.path.exists(tmp_path / "ablations_raw.csv")


def test_onnx_tcn_step_matches_pytorch(tmp_path):
    torch.manual_seed(0)
    m = CausalMSTCN(in_dim=16, ch=8, n_layers=5, n_stages=2).eval()
    x = torch.randn(1, 16, 60)
    full = m(x)[-1][0].T.detach().numpy()
    ot = OnnxStreamingTCN(export_tcn_step(m, str(tmp_path / "tcn.onnx")), m)
    st = StreamingMSTCN(m)
    onnx_out = np.stack([ot.step(x[0, :, t].numpy()) for t in range(60)])
    torch_out = np.stack([st.step(x[0, :, t])[-1].numpy() for t in range(60)])
    assert max_abs_diff(onnx_out, full) < 1e-4 and max_abs_diff(torch_out, full) < 1e-5


def test_backbone_export_and_int8(frames, tmp_path):
    torch.manual_seed(0)
    bb = PhaseToolNet("resnet18", pretrained=False).eval()
    p32 = export_backbone(bb, str(tmp_path / "bb.onnx"), SMALL)
    s32 = ort_session(p32)
    x = torch.randn(3, 3, *SMALL)
    with torch.no_grad():
        ref = bb(x)["phase_logits"].numpy()
    assert max_abs_diff(s32.run(["phase_logits"], {"image": x.numpy()})[0], ref) < 1e-3  # dynamic batch works
    reader = FrameCalibrationReader(frames, [1], n=32, batch=8, size=SMALL)
    p8 = quantize_backbone(p32, str(tmp_path / "bb8.onnx"), reader)
    assert os.path.getsize(p8) < 0.4 * os.path.getsize(p32)
    r = compare(s32, ort_session(p8), frames, [2], SMALL)
    assert r["n_frames"] > 10 and 0 <= r["top1_agreement"] <= 1 and r["ece_int8"] >= 0


def test_latency_stats():
    r = latency(lambda: sum(range(1000)), n=20, warmup=2)
    assert r["p50_ms"] <= r["p95_ms"] <= r["p99_ms"] and r["n"] == 20
