"""V1 completion (blockiness, NIQE, flow, feat_drift, q2err) and the assembled step table."""
import inspect

import cv2
import numpy as np
import pandas as pd
import pytest

from src.features import assemble, q2err
from src.features.assemble import MONITOR_INPUTS, Standardiser, feature_columns, step_table
from src.features.model_features import v0_features
from src.features.model_tap import model_taps
from src.features.niqe import NIQEModel
from src.features.pixel_quality import blockiness, laplacian_var
from src.features.temporal_pixel import feat_drift, flow_features
from src.interpret import degrade
from src.streaming.display import display_ticks


def _natural(seed, h=126, w=224):
    g = np.random.default_rng(seed)
    f = np.fft.fft2(g.normal(size=(h, w)))
    r = np.sqrt(np.fft.fftfreq(h)[:, None] ** 2 + np.fft.fftfreq(w)[None, :] ** 2)
    r[0, 0] = 1
    im = np.real(np.fft.ifft2(f / r))
    return ((im - im.min()) / (im.max() - im.min()) * 255).astype(np.uint8)


def test_blockiness_and_blur_measures():
    img = _natural(0, 240, 432)
    rgb = np.repeat(img[..., None], 3, 2)
    jpg = degrade.apply(rgb, "jpeg", 4)[..., 0]
    assert blockiness(jpg) > blockiness(img) + 0.2
    assert laplacian_var(cv2.GaussianBlur(img, (0, 0), 3)) < 0.2 * laplacian_var(img)


def test_niqe_fitted_on_clean_frames_ranks_damage():
    m = NIQEModel(patch=32).fit([_natural(i) for i in range(12)])
    clean = _natural(99)
    rgb = np.repeat(clean[..., None], 3, 2)
    s0 = m.score(clean)
    for kind in ("blur", "jpeg", "noise"):
        s = [m.score(degrade.apply(rgb, kind, k)[..., 0]) for k in (2, 4)]
        assert s0 < s[0] < s[1], (kind, s0, s)
    assert NIQEModel.from_state(m.state()).score(clean) == pytest.approx(s0)


def test_flow_features_freeze_and_jump():
    base = _natural(1, 90, 160)
    th = np.stack([np.roll(base, i, axis=1) for i in range(20)])  # smooth pan, 1 px per tick
    th[10] = th[9]                                                 # held frame
    th[15:] = _natural(2, 90, 160)                                 # scene jump at tick 15
    f = flow_features(th)
    assert f.flow_mag[10] == 0 and f.flow_residual[10] == 0
    assert f.flow_mag[5] == pytest.approx(1.0, abs=0.3)
    assert f.flow_residual[15] > 5 * f.flow_residual[1:9].mean()


def test_feat_drift():
    e = np.array([[1, 0], [1, 0], [0, 1]], float)
    assert feat_drift(e).tolist() == pytest.approx([0, 0, 1], abs=1e-9)


def test_q2err_crossfit_learns_and_never_sees_its_own_procedure():
    import torch

    torch.set_num_threads(1)  # tiny model: extra threads only add contention (seen: 10 s -> 10 min under load)
    g = np.random.default_rng(0)
    n, groups = 160, np.repeat(np.arange(8), 20)
    cur = g.integers(60, 200, (n, 32, 48, 3)).astype(np.uint8)
    prev = cur.copy()
    y = g.random(n) < 0.3
    cur[y, :, :, :] = cur[y] // 8 * 8 + 0  # "damaged" frames: posterised, plus a dark band
    cur[y, 10:20] = 0
    folds = {p: p % 4 for p in range(8)}
    oof = q2err.crossfit_predict(cur, prev, y.astype(int), groups, folds, epochs=8, batch=16, lr=3e-3)
    from src.evaluation.metrics import auroc

    assert not np.isnan(oof).any() and auroc(oof, y.astype(int)) > 0.8


def _logs(n=250, lost=()):
    rows, seq = [], 0
    for f in range(n):
        for k in range(4):
            if seq not in lost:
                rows.append((f / 25 + k * 1e-4 + 0.05, seq, f * 3600, 1200, 96))
            seq += 1
    packets = pd.DataFrame(rows, columns=["arrival_s", "seq", "rtp_ts", "bytes", "pt"])
    frames = pd.DataFrame({"arrival_s": np.arange(n) / 25 + 0.06, "src_idx": np.arange(n),
                           "blockiness": 1.0, "lap_var": 50.0})
    ticks = display_ticks(frames, playout_ms=40)
    jb = pd.DataFrame({"t_s": np.arange(0, 12, 0.04), "num_lost": 0, "num_late": 0, "rtx_count": 0,
                       "rtx_success_count": 0, "rtx_rtt_ns": 0})
    ev = pd.DataFrame({"t_s": []})
    g = np.random.default_rng(0)
    thumbs = g.integers(0, 255, (len(ticks), 90, 160)).astype(np.uint8)
    return ticks, frames, packets, jb, ev, thumbs


def test_step_table_groups_and_monitor_inputs():
    ticks, frames, packets, jb, ev, thumbs = _logs(lost=set(range(400, 410)))
    taps = model_taps(ticks)
    probs = np.random.default_rng(1).dirichlet(np.ones(7), len(taps))
    t = step_table(taps, ticks, frames, packets, jb, ev, thumbs, v0=v0_features(probs),
                   embeddings=np.random.default_rng(2).normal(size=(len(taps), 16)))
    assert len(t) == len(taps) and not t.filter(regex="^(v1|n1|n2)_").isna().any().any()
    a, b = feature_columns(t, "A_video_only"), feature_columns(t, "B_full")
    assert all(c.startswith(("v0_", "v1_")) for c in a) and set(a) < set(b)
    assert not set(feature_columns(t, "N1_N2_only")) & set(a)
    for m in MONITOR_INPUTS:
        assert not set(feature_columns(t, m)) & set(assemble.KEYS)  # rule 5: keys are never features
    assert t["n1_loss_frac_W"].max() > 0


def test_assembly_takes_no_manifest_or_condition():
    banned = {"fate", "manifest", "cond", "condition", "tier", "netem", "lost_ge", "sender"}
    for fn in (step_table, model_taps, v0_features, flow_features, feat_drift, NIQEModel.score):
        assert not set(inspect.signature(fn).parameters) & banned, fn.__name__


def test_step_table_is_causal():
    ticks, frames, packets, jb, ev, thumbs = _logs(lost=set(range(300, 320)))
    taps = model_taps(ticks)
    full = step_table(taps, ticks, frames, packets, jb, ev, thumbs)
    s = 5
    tk, tick = taps.t_s.iloc[s], taps.tick.iloc[s]
    cut = step_table(taps.iloc[:s + 1], ticks.iloc[:tick + 1], frames[frames.arrival_s <= tk],
                     packets[packets.arrival_s <= tk], jb[jb.t_s <= tk], ev, thumbs[:tick + 1])
    cols = [c for c in full.columns if c != "n2_since_keyframe_s"]  # keyframe proxy uses a trailing median
    pd.testing.assert_series_equal(full.loc[s, cols], cut.loc[s, cols], check_names=False)


def test_standardiser_uses_training_statistics_and_flags_missing():
    tr = pd.DataFrame({"run": [0, 0, 0], "x": [1.0, 2.0, 3.0]})
    te = pd.DataFrame({"run": [1, 1, 1], "x": [np.nan, 10.0, np.nan]})
    s = Standardiser().fit(tr, ["x"])
    z = s.transform(te, run_col="run")
    assert z["x"].tolist() == pytest.approx([0.0, 8.0, 8.0])  # leading gap -> train mean; then carried forward
    assert z["x_missing"].tolist() == [1.0, 0.0, 1.0]


def test_e2e_delay_from_rtcp_ntp_mapping():
    from src.features.receiver_features import NTP_UNIX_OFFSET_S, e2e_delay_ntp

    n = 100
    wall0 = 1.7e9  # receiver wall clock at monotonic 0
    arr = np.arange(n) / 25 + 0.150  # each frame arrives 150 ms after capture
    cap_unix = np.arange(n) / 25 + wall0
    frames = pd.DataFrame({"arrival_s": arr, "src_idx": np.arange(n),
                           "arrival_unix_ns": ((arr + wall0) * 1e9).astype(np.int64),
                           "capture_ntp_ns": ((cap_unix + NTP_UNIX_OFFSET_S) * 1e9)})
    frames.loc[:9, "capture_ntp_ns"] = np.nan  # no sender report yet
    ticks = display_ticks(frames, playout_ms=40)
    e = e2e_delay_ntp(ticks, frames)
    shown = ticks["decoded_row"].to_numpy() >= 10
    assert np.allclose(e[shown], 190.0, atol=1.0)  # 150 ms network + 40 ms playout
    assert np.isnan(e[~shown & (ticks["decoded_row"].to_numpy() >= 0)]).all()
