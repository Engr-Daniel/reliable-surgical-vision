"""Module 3 tests: causal MS-TCN (CPU, synthetic features)."""
import os

import numpy as np
import pytest
import torch

from src.data.synthetic_features import write_dataset
from src.evaluation.phase_metrics import edit_score, segments, switches_per_hour
from src.models.tcn import CausalMSTCN, StreamingMSTCN
from src.models.train_tcn import TCNConfig, export_predictions, load, mstcn_loss, smoothing_loss, train


def _model(**kw):
    torch.manual_seed(0)
    return CausalMSTCN(in_dim=16, n_classes=7, ch=8, **kw).eval()


def test_causality_future_cannot_change_the_past():
    m = _model(n_layers=5, n_stages=3)
    x = torch.randn(1, 16, 120)
    y1 = m(x)[-1]
    x2 = x.clone()
    x2[:, :, 70:] = torch.randn(1, 16, 50) * 10  # change only the future of t=69
    y2 = m(x2)[-1]
    assert torch.allclose(y1[..., :70], y2[..., :70], atol=1e-6)
    assert not torch.allclose(y1[..., 70:], y2[..., 70:])


def test_receptive_field_matches_formula_and_reality():
    m = _model(n_layers=4, n_stages=2)
    assert m.stages[0].receptive_field() == 1 + 2 * (2 ** 4 - 1)  # 31
    rf = m.receptive_field()
    assert rf == 61
    # empirical: an input change at time s affects output t only if t - s < rf
    x = torch.randn(1, 16, 200)
    base = m(x)[-1]
    x2 = x.clone()
    x2[:, :, 50] += 5.0
    diff = (m(x2)[-1] - base).abs().amax(1)[0]
    affected = torch.nonzero(diff > 1e-7).flatten()
    assert affected.min() == 50                      # nothing before the change (causal)
    assert affected.max() <= 50 + rf - 1             # nothing beyond the receptive field
    assert affected.max() > 50 + m.stages[0].receptive_field() - 1  # stage 2 extends the reach


def test_streaming_equals_full_sequence():
    m = _model(n_layers=5, n_stages=2)
    x = torch.randn(1, 16, 90)
    full = [o[0].T for o in m(x)]
    s = StreamingMSTCN(m)
    steps = [s.step(x[0, :, t]) for t in range(90)]
    for k in range(2):
        stream = torch.stack([st[k] for st in steps])
        assert torch.allclose(stream, full[k], atol=1e-5)


def test_smoothing_loss_behaviour():
    flat = torch.zeros(1, 7, 10)
    assert float(smoothing_loss(flat, 4.0)) == 0.0
    jumpy = torch.randn(1, 7, 10) * 50
    assert float(smoothing_loss(jumpy, 4.0)) <= 16.0 + 1e-6  # truncated at tau^2
    y = torch.zeros(1, 10, dtype=torch.long)
    assert float(mstcn_loss([flat, flat], y, None, 0.15, 4.0)) == pytest.approx(2 * np.log(7), rel=1e-5)


def test_temporal_metrics():
    assert segments([0, 0, 1, 1, 1, 0]) == [(0, 0, 2), (1, 2, 5), (0, 5, 6)]
    assert edit_score([0, 0, 1, 1], [0, 0, 1, 1]) == 100.0
    assert edit_score([0, 0, 1, 1], [0, 1, 0, 1]) == pytest.approx(50.0)
    assert switches_per_hour([0] * 1800 + [1] * 1800) == pytest.approx(1.0)


def test_training_learns_and_beats_chance(tmp_path):
    fd, ld = str(tmp_path / "f"), str(tmp_path / "l")
    write_dataset(fd, ld, range(1, 9), dim=16, mean_len=150)
    cfg = TCNConfig(train_vids=[1, 2, 3, 4, 5, 6], val_vids=[7, 8], n_layers=6, ch=16, epochs=30, patience=30)
    best = train(cfg, fd, ld, str(tmp_path / "run"), verbose=False)
    assert best["val"]["frame_accuracy"] > 0.6
    assert os.path.exists(tmp_path / "run" / "history.csv")
    vids = export_predictions(load(str(tmp_path / "run" / "best.pt")), fd, ld, [7, 8], str(tmp_path / "pred"))
    p = np.load(tmp_path / "pred" / "video07.tcn.npz")
    assert vids == [7, 8] and p["probs"].shape[0] == 2 and p["probs"].shape[1] == len(p["phase"])
    assert np.allclose(p["probs"].sum(-1), 1, atol=1e-5)
