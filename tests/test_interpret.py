"""Module 5 tests: interpretability tools (CPU, synthetic)."""
import numpy as np
import pytest
import torch

from src.data.synthetic_features import make_sequence, prototypes
from src.interpret import degrade
from src.interpret.gradcam import GradCAM, cam_shift, randomisation_check
from src.interpret.representations import cka_drift, layer_activations, linear_cka, probe
from src.interpret.temporal import effective_receptive_field, freeze_response, inject_freeze, lag_quantile
from src.models.backbone import PhaseToolNet
from src.models.tcn import CausalMSTCN

SMALL = (64, 112)


@pytest.fixture(scope="module")
def net():
    torch.manual_seed(0)
    return PhaseToolNet("resnet18", pretrained=False).eval()


def test_gradcam_maps(net):
    x = torch.randn(3, 3, *SMALL)
    cam, tgt, _ = GradCAM(net)(x)
    assert cam.shape == (3, *SMALL) and cam.min() >= 0 and cam.max() <= 1 + 1e-6
    cam2, _, _ = GradCAM(net)(x)
    assert np.allclose(cam, cam2)  # deterministic in eval mode
    other = [(int(t) + 3) % 7 for t in tgt]
    cam3, _, _ = GradCAM(net)(x, target=other)
    assert not np.allclose(cam, cam3)  # explanation depends on the class asked about
    r = randomisation_check(net, x)
    assert np.isnan(r["spearman_mean"]) or -1 <= r["spearman_mean"] <= 1
    assert r["n_degenerate"] <= 3
    s = cam_shift(cam, cam)
    assert s["spearman_mean"] == pytest.approx(1.0) and s["top20_iou_mean"] == pytest.approx(1.0)


def test_degradations_get_worse_with_severity():
    g = np.random.default_rng(0)
    img = (g.random((252, 448, 3)) * 60 + np.linspace(0, 180, 448)[None, :, None]).astype(np.uint8)
    for kind in degrade.KINDS:
        assert np.array_equal(degrade.apply(img, kind, 0), img)
        p = [degrade.psnr(img, degrade.apply(img, kind, s)) for s in range(1, 5)]
        assert all(a >= b - 0.5 for a, b in zip(p, p[1:])), (kind, p)  # monotone (small tolerance)
        assert degrade.apply(img, kind, 4).shape == img.shape


def test_cka_properties():
    g = np.random.default_rng(0)
    x = g.normal(size=(300, 40))
    q, _ = np.linalg.qr(g.normal(size=(40, 40)))
    assert linear_cka(x, x) == pytest.approx(1.0)
    assert linear_cka(x, 3.0 * x @ q) == pytest.approx(1.0)  # rotation + isotropic scale invariant
    assert linear_cka(x, g.normal(size=(300, 25))) < 0.2  # unrelated, different width


def test_layer_activations_and_drift(net):
    x = torch.randn(6, 3, *SMALL)
    a = layer_activations(net, x)
    assert set(a) == {"layer1", "layer2", "layer3", "layer4", "pool"}
    assert a["layer1"].shape == (6, 64 * 8) and a["pool"].shape == (6, 512)
    d = cka_drift(a, a)
    assert all(v == pytest.approx(1.0) for v in d.values())


def test_probe_is_grouped_and_selective():
    protos = prototypes(16, 0)
    X, Y, G = [], [], []
    for v in range(1, 9):
        x, y = make_sequence(v, protos, mean_len=60)
        X.append(x.astype(np.float32))
        Y.append(y)
        G.append(np.full(len(y), v))
    X, Y, G = np.concatenate(X), np.concatenate(Y), np.concatenate(G)
    r = probe(X, Y, G)
    assert r["metric"] == "balanced_accuracy" and r["score"] > 0.5 > r["control"]
    assert r["selectivity"] > 0.3
    damaged = (np.random.default_rng(1).random(len(Y)) < 0.5).astype(int)
    Xd = X + damaged[:, None] * 2.0  # a damage signal that is linearly readable
    rb = probe(Xd, damaged, G)
    assert rb["metric"] == "auroc" and rb["score"] > 0.9


def test_freeze_is_causal_and_recovers_within_receptive_field():
    torch.manual_seed(0)
    m = CausalMSTCN(in_dim=16, ch=8, n_layers=4, n_stages=2).eval()
    feats = np.random.default_rng(0).normal(size=(300, 16)).astype(np.float32)
    fr = inject_freeze(feats, 100, 20)
    assert np.all(fr[100:120] == feats[99]) and np.array_equal(fr[120:], feats[120:])
    r = freeze_response(m, feats, 100, 20, tol=1e-4)
    for s in r["stages"]:
        assert s["max_tv_before"] < 1e-6  # nothing changes before the freeze
        assert s["recovery_s"] <= m.receptive_field() - 1  # memory bounded by the receptive field
    assert r["stages"][0]["mean_tv_during"] > 0


def test_effective_receptive_field():
    torch.manual_seed(0)
    m = CausalMSTCN(in_dim=16, ch=8, n_layers=4, n_stages=1).eval()
    feats = np.random.default_rng(0).normal(size=(120, 16)).astype(np.float32)
    erf = effective_receptive_field(m, feats)
    assert len(erf) == m.receptive_field() and erf.sum() == pytest.approx(1.0)
    assert 0 <= lag_quantile(erf, 0.9) < m.receptive_field()


def test_freeze_bounds_and_pooled_psnr():
    with pytest.raises(ValueError):
        inject_freeze(np.zeros((50, 4)), 40, 20)
    img = np.full((32, 32, 3), 100, np.uint8)
    assert degrade.psnr_pooled([img, img], [img, img]) == float("inf")
    assert np.isfinite(degrade.psnr_pooled([img, img], [img, img + 5]))
