"""V0 model features and the model tap."""
import numpy as np
import pandas as pd
import pytest

from src.features.model_features import apply_temperature, fit_temperature, v0_features
from src.features.model_tap import join_labels, model_taps
from src.streaming.display import display_ticks


def test_temperature_recovers_overconfidence():
    g = np.random.default_rng(0)
    n, c = 6000, 7
    true_p = g.dirichlet(np.full(c, 0.5), n)             # a perfectly calibrated model...
    y = np.array([g.choice(c, p=q) for q in true_p])     # ...labels drawn from its own probabilities
    over = apply_temperature(true_p, 0.4)                # sharpened = over-confident model
    t = fit_temperature(over, y)
    assert t == pytest.approx(1 / 0.4, rel=0.1)
    assert (apply_temperature(over, t).argmax(1) == over.argmax(1)).all()  # argmax unchanged


def test_v0_definitions_and_causality():
    p = np.array([[0.7, 0.2, 0.1], [0.6, 0.3, 0.1], [0.2, 0.7, 0.1], [0.2, 0.7, 0.1], [0.1, 0.1, 0.8]])
    f = v0_features(p, window_steps=2)
    assert f.msp.tolist() == pytest.approx([0.7, 0.6, 0.7, 0.7, 0.8])
    assert f.margin.iloc[0] == pytest.approx(0.5)
    assert f.run_len.tolist() == [0, 1, 0, 1, 0]
    assert f.change_rate_W.tolist() == pytest.approx([0, 0, 0.5, 0.5, 0.5])
    assert f.kl_prev.iloc[0] == 0 and f.kl_prev.iloc[3] == pytest.approx(0, abs=1e-9)
    assert f.entropy.iloc[4] < f.entropy.iloc[1]
    # causality: features at t do not change when the future is altered
    p2 = p.copy()
    p2[4] = [0.98, 0.01, 0.01]
    pd.testing.assert_frame_equal(f.iloc[:4], v0_features(p2, window_steps=2).iloc[:4])


def test_ensemble_disagreement():
    a = np.eye(3)[[0, 0, 1]]
    b = np.eye(3)[[0, 1, 1]]
    c = np.eye(3)[[0, 2, 1]]
    f = v0_features(a, ensemble=[a, b, c])
    assert f.ens_disagree.tolist() == pytest.approx([0, 1, 0])


def test_model_taps_shown_vs_due():
    n = 200
    arr = np.arange(n) / 25 + 0.05
    arr[72:81] = arr[81]  # frames 72-80 held up, then released together (a freeze around tick 75)
    fr = pd.DataFrame({"arrival_s": arr, "src_idx": np.arange(n)})
    ticks = display_ticks(fr, playout_ms=10)
    taps = model_taps(ticks)
    assert taps.step.tolist()[:3] == [0, 1, 2] and (np.diff(taps.tick) == 25).all()
    assert (taps.src_idx_due == taps.step * 25).all()
    lagged = taps[taps.lag_frames > 0]
    assert len(lagged) == 1 and lagged.src_idx_due.iloc[0] == 75  # step 3 still shows an old frame
    assert lagged.src_idx_shown.iloc[0] == 71
    phase = np.r_[np.zeros(73, int), np.ones(n - 73, int)]  # phase changes at frame 73
    assert join_labels(taps, phase, "src_idx_due")[3] == 1
    assert join_labels(taps, phase, "src_idx_shown")[3] == 0  # shown frame is from the previous phase
