"""Module 6 tests: damage-augmented fine-tuning and robustness evaluation (CPU, synthetic)."""
import numpy as np
import pytest
import torch

from src.data.extract import extract_video
from src.data.synthetic_cholec80 import make_procedure
from src.evaluation.robustness import compare, evaluate_grid
from src.models.backbone import PhaseToolNet
from src.models.robust import DamageFrameDataset, jsd
from src.models.train_backbone import Config, Trainer

SMALL = (64, 112)


@pytest.fixture(scope="module")
def frames(tmp_path_factory):
    root, out = tmp_path_factory.mktemp("c80"), tmp_path_factory.mktemp("frames")
    for v in (1, 2, 3):
        make_procedure(str(root), v, seconds=20)
        extract_video(str(root), v, str(out))
    return str(out)


def test_jsd_properties():
    a = torch.randn(4, 7)
    assert float(jsd(a, a)) == pytest.approx(0.0, abs=1e-6)
    b = torch.randn(4, 7) * 5
    assert float(jsd(a, b)) == pytest.approx(float(jsd(b, a)), rel=1e-5)
    assert 0 < float(jsd(a, b)) <= np.log(2) + 1e-6


def test_paired_views_share_geometry(frames):
    torch.manual_seed(0)
    ds = DamageFrameDataset(frames, [1], SMALL, paired=True, kinds=("blur",), max_severity=1)
    it = ds[5]
    assert it["image"].shape == it["image_damaged"].shape == (3, *SMALL) and it["damaged"] == 1
    # same crop/colour: views differ only by a mild blur, so they stay highly correlated
    c = np.corrcoef(it["image"].flatten().numpy(), it["image_damaged"].flatten().numpy())[0, 1]
    assert c > 0.9
    plain = DamageFrameDataset(frames, [1], SMALL, damage_p=0.0)
    assert all(plain[i]["damaged"] == 0 for i in range(5))


def test_finetune_with_consistency_runs_and_resumes(frames, tmp_path):
    base = dict(arch="resnet18", pretrained=False, train_vids=[1, 2], val_vids=[3], epochs=1, batch_size=8,
                warmup_steps=1, num_workers=0, amp=False, image_size=SMALL, seed=3, eval_batch_size=16)
    m2 = Trainer(Config(**base), frames, str(tmp_path / "m2"), device="cpu")
    m2.fit(log_every=0)
    cfg = Config(**{**base, "init_from": str(tmp_path / "m2" / "best.pt"), "damage_p": 0.5,
                    "consistency_weight": 1.0, "lr": 1e-5})
    tr = Trainer(cfg, frames, str(tmp_path / "m6"), device="cpu")
    assert all(torch.equal(a, b) for a, b in zip(tr.model.state_dict().values(), m2.model.state_dict().values()))
    m = tr.train_step(next(iter(tr._loader(0, 0))))
    assert np.isfinite(m["loss"]) and m["consistency"] >= 0
    tr2 = Trainer(cfg, frames, str(tmp_path / "m6b"), device="cpu")
    r = tr2.fit(max_steps=1, log_every=0)
    assert r["interrupted"]
    tr3 = Trainer(cfg, frames, str(tmp_path / "m6b"), device="cpu")
    assert tr3.try_resume()
    tr3.fit(log_every=0)
    assert "train_consistency" in open(tmp_path / "m6b" / "history.csv").readline()


def test_robustness_grid_and_compare(frames):
    torch.manual_seed(0)
    a, b = PhaseToolNet("resnet18", pretrained=False), PhaseToolNet("resnet18", pretrained=False)
    g = evaluate_grid({"base": a, "robust": b}, frames, [3], kinds=("jpeg", "conceal"), severities=(0, 2, 4),
                      per_video=12, size=SMALL, device="cpu")
    assert len(g) == 2 * (1 + 2 * 2)
    clean = g[(g.model == "base") & (g.kind == "clean")].iloc[0]
    assert clean.flip_vs_clean == 0 and clean.overconfidence == pytest.approx(clean.mean_conf - clean.accuracy)
    assert g[g.kind == "jpeg"].psnr_db.min() < 60
    d = compare(g, "base", "robust")
    assert list(d.columns) == ["delta_accuracy", "delta_macro_f1", "delta_ece", "delta_overconfidence"]
