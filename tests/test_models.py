"""Module 2 tests: run on CPU against synthetic Cholec80-format data (no GPU, no real data)."""
import json
import os

import numpy as np
import pytest
import torch

from src.data.datasets import FrameDataset
from src.data.extract import extract_video
from src.data.synthetic_cholec80 import make_procedure
from src.evaluation.phase_metrics import average_precision, phase_report, tool_map
from src.models.backbone import PhaseToolNet
from src.models.export_features import export
from src.models.train_backbone import Config, Trainer, epoch_order, lr_lambda, overfit_one_batch
from src.models.transforms import eval_transform, train_transform

SMALL = (64, 112)  # tiny 16:9 images keep CPU tests fast


@pytest.fixture(scope="module")
def frames(tmp_path_factory):
    root = tmp_path_factory.mktemp("c80")
    out = tmp_path_factory.mktemp("frames")
    for v in (1, 2, 3):
        make_procedure(str(root), v, seconds=24)
        extract_video(str(root), v, str(out))
    return str(out)


def small_cfg(**kw):
    base = dict(arch="resnet18", pretrained=False, train_vids=[1, 2], val_vids=[3], epochs=2, batch_size=8,
                warmup_steps=2, num_workers=0, amp=False, ckpt_every=1000, eval_batch_size=16,
                image_size=SMALL, seed=7)
    base.update(kw)
    return Config(**base)


# ------------------------------------------------------------------ metrics
def test_phase_report_known_values():
    per_video = {1: (np.array([0, 0, 1, 1]), np.array([0, 1, 1, 1])),
                 2: (np.array([2, 2]), np.array([2, 2]))}
    r = phase_report(per_video)
    assert r["frame_accuracy"] == pytest.approx(5 / 6)
    assert r["video_accuracy_mean"] == pytest.approx((0.75 + 1.0) / 2)
    # phase 0: P=1, R=0.5 -> F1=2/3; phase 1: P=2/3, R=1 -> 0.8; phase 2: 1.0; others absent -> excluded
    assert r["frame_macro_f1"] == pytest.approx(np.mean([2 / 3, 0.8, 1.0]))
    assert r["per_phase_f1"]["GallbladderDissection"] is None


def test_average_precision():
    assert average_precision(np.array([1, 0, 1, 0]), np.array([0.9, 0.8, 0.7, 0.1])) == pytest.approx((1 + 2 / 3) / 2)
    y = np.array([[1, 0], [0, 1], [1, 1]])
    assert tool_map(y, y.astype(float)) == pytest.approx(1.0)


# ------------------------------------------------------------------ pieces
def test_transforms_shape_and_normalisation():
    img = np.full((252, 448, 3), 128, np.uint8)
    x = eval_transform(SMALL)(img)
    assert x.shape == (3, *SMALL) and x.dtype == torch.float32
    assert abs(float(x[0].mean()) - (128 / 255 - 0.485) / 0.229) < 1e-3
    assert train_transform(SMALL)(img).shape == (3, *SMALL)


def test_model_outputs_and_param_groups():
    m = PhaseToolNet("resnet18", pretrained=False)
    out = m(torch.randn(2, 3, *SMALL))
    assert out["features"].shape == (2, 512) and out["phase_logits"].shape == (2, 7)
    groups = m.param_groups(1e-4)
    assert sum(len(g["params"]) for g in groups) == len(list(m.parameters()))
    assert groups[2]["lr"] == pytest.approx(1e-3)


def test_lr_schedule_and_epoch_order():
    assert lr_lambda(0, 10, 100) == pytest.approx(0.1)
    assert lr_lambda(10, 10, 100) == pytest.approx(1.0)
    assert lr_lambda(100, 10, 100) == pytest.approx(0.0)
    assert np.array_equal(epoch_order(50, 1, 3), epoch_order(50, 1, 3))
    assert not np.array_equal(epoch_order(50, 1, 3), epoch_order(50, 1, 4))


# ------------------------------------------------------------------ behaviour
def test_overfit_one_batch(frames):
    """The pipeline can memorise 8 frames: labels, loss and optimiser are wired correctly."""
    torch.manual_seed(0)
    ds = FrameDataset(frames, [1], transform=eval_transform(SMALL))
    batch = next(iter(torch.utils.data.DataLoader(ds, batch_size=8, shuffle=True)))
    losses = overfit_one_batch(PhaseToolNet("resnet18", pretrained=False), batch, steps=40)
    assert losses[-1] < 0.1 * losses[0]


def test_resume_is_exact(frames, tmp_path):
    """Interrupt after 3 steps, resume in a fresh Trainer: final weights equal an uninterrupted run."""
    full = Trainer(small_cfg(), frames, str(tmp_path / "full"), device="cpu")
    full.fit(log_every=0)
    part = Trainer(small_cfg(), frames, str(tmp_path / "part"), device="cpu")
    r = part.fit(max_steps=3, log_every=0)
    assert r["interrupted"]
    resumed = Trainer(small_cfg(), frames, str(tmp_path / "part"), device="cpu")
    assert resumed.try_resume() and resumed.state["global_step"] == 3
    resumed.fit(log_every=0)
    for (k, a), b in zip(full.model.state_dict().items(), resumed.model.state_dict().values()):
        assert torch.allclose(a.float(), b.float(), atol=1e-6), k
    hist = open(tmp_path / "full" / "history.csv").read().splitlines()
    assert len(hist) == 1 + 2 and os.path.exists(tmp_path / "full" / "best.pt")


def test_export_alignment(frames, tmp_path):
    m = PhaseToolNet("resnet18", pretrained=False)
    out = str(tmp_path / "feat")
    res = export(m, frames, [1, 3], out, batch_size=16, num_workers=0, device="cpu", image_size=SMALL)
    for v, shape in res:
        n = len(FrameDataset(frames, [v]))
        f = np.load(os.path.join(out, f"video{v:02d}.npy"))
        assert f.shape == (n, 512) and f.dtype == np.float16
        p = np.load(os.path.join(out, f"video{v:02d}.probs.npz"))
        assert p["phase"].shape == (n, 7) and np.allclose(p["phase"].sum(1), 1, atol=1e-4)
    assert export(m, frames, [1], out, num_workers=0, device="cpu", image_size=SMALL)[0][1] == "skipped"
    json.dumps([str(r) for r in res])
