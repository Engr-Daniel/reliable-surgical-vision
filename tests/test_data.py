import json
import os

import numpy as np
import pandas as pd
import pytest

from src.data.cholec80 import PHASES, TOOLS, parse_phase_annotation, parse_tool_annotation, sample_labels
from src.data.datasets import FrameDataset, make_splits, phase_class_weights
from src.data.extract import DEFAULT_SIZE, extract_video
from src.data.framepack import FramePack, FramePackWriter
from src.data.stats import card, segments, transition_matrix
from src.data.synthetic_cholec80 import make_procedure, read_barcode


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return str(p)


def test_parse_phase_annotation_validates(tmp_path):
    ok = _write(tmp_path, "a.txt", "Frame\tPhase\n0\tPreparation\n1\tPreparation\n2\tCalotTriangleDissection\n")
    df = parse_phase_annotation(ok)
    assert df.phase.tolist() == [0, 0, 1]
    with pytest.raises(ValueError, match="unknown phase"):
        parse_phase_annotation(_write(tmp_path, "b.txt", "Frame\tPhase\n0\tPrep\n"))
    with pytest.raises(ValueError, match="contiguously"):
        parse_phase_annotation(_write(tmp_path, "c.txt", "Frame\tPhase\n0\tPreparation\n2\tPreparation\n"))


def test_parse_tool_annotation(tmp_path):
    p = _write(tmp_path, "t.txt", "Frame\t" + "\t".join(TOOLS) + "\n0\t1\t0\t0\t0\t0\t0\t0\n25\t1\t0\t1\t0\t0\t0\t0\n")
    df = parse_tool_annotation(p)
    assert df["Hook"].tolist() == [0, 1]
    with pytest.raises(ValueError):
        parse_tool_annotation(_write(tmp_path, "u.txt", "Frame\t" + "\t".join(TOOLS) + "\n13\t1\t0\t0\t0\t0\t0\t0\n"))


def test_sample_labels_uses_frame_numbers():
    phase = pd.DataFrame({"frame": np.arange(100), "phase": np.repeat([0, 1, 2, 3], 25)})
    s = sample_labels(phase, n_video_frames=90, step=25)
    assert s.frame.tolist() == [0, 25, 50, 75] and s.phase.tolist() == [0, 1, 2, 3]
    s2 = sample_labels(phase, n_video_frames=60, step=25)  # video shorter than annotation
    assert s2.frame.tolist() == [0, 25, 50]


def test_framepack_roundtrip(tmp_path):
    import cv2
    imgs = [np.full((20, 30, 3), i * 40, np.uint8) for i in range(5)]
    with FramePackWriter(str(tmp_path / "v")) as w:
        for im in imgs:
            w.add(cv2.imencode(".png", im)[1].tobytes())
    fp = FramePack(str(tmp_path / "v"))
    assert len(fp) == 5 and np.array_equal(fp.image(3), imgs[3])
    assert not os.path.exists(str(tmp_path / "v.pack.tmp"))


@pytest.fixture(scope="module")
def synth(tmp_path_factory):
    root = tmp_path_factory.mktemp("cholec80")
    out = tmp_path_factory.mktemp("frames")
    truth = {}
    for vid, extra in ((1, 0), (2, 0), (3, 7)):  # video 3: annotation 7 frames longer than video
        truth[vid] = make_procedure(str(root), vid, seconds=30, annotation_extra_frames=extra)
    metas = {vid: extract_video(str(root), vid, str(out)) for vid in truth}
    return str(root), str(out), truth, metas


def test_extraction_alignment_by_barcode(synth):
    root, out, truth, metas = synth
    sx, sy = DEFAULT_SIZE[0] / 426, DEFAULT_SIZE[1] / 240
    for vid, (n, phase_of) in truth.items():
        fp = FramePack(os.path.join(out, f"video{vid:02d}"))
        lab = pd.read_csv(os.path.join(out, f"video{vid:02d}.labels.csv"))
        assert len(fp) == len(lab) == int(np.ceil(n / 25))
        for t in range(len(lab)):
            img = fp.image(t)
            assert img.shape == (DEFAULT_SIZE[1], DEFAULT_SIZE[0], 3)
            assert read_barcode(img, scale_x=sx, scale_y=sy) == lab.frame[t] == 25 * t
            assert lab.phase[t] == phase_of[25 * t]


def test_extraction_records_mismatch_and_resumes(synth):
    root, out, truth, metas = synth
    assert metas[3]["annotation_minus_video_frames"] == 7
    again = extract_video(root, 1, out)
    assert again.get("skipped") is True


def test_dataset_card_and_stats(synth):
    _, out, truth, _ = synth
    c = card(out)
    assert c["videos"] == 3 and c["non_canonical_transitions"] == 0
    tm = transition_matrix(pd.concat([pd.read_csv(os.path.join(out, f"video{v:02d}.labels.csv")).assign(vid=v) for v in truth]))
    assert np.trace(tm.to_numpy()) == 0 and tm.to_numpy().sum() == 3 * 6


def test_frame_dataset(synth):
    _, out, truth, _ = synth
    ds = FrameDataset(out, [1, 2])
    item = ds[5]
    assert item["image"].dtype == np.uint8 and item["tools"].shape == (7,)
    assert 0 <= item["phase"] < len(PHASES)
    w = ds.class_weights()
    assert w.shape == (7,) and np.all(w > 0)


def test_class_weights_median_frequency():
    y = np.r_[np.zeros(70), np.ones(20), np.full(10, 2)].astype(int)
    w = phase_class_weights(y, 3)
    assert w[1] == pytest.approx(1.0) and w[2] > w[1] > w[0]


def test_splits_disjoint():
    make_splits(range(1, 33), range(33, 41), range(41, 81))
    with pytest.raises(AssertionError):
        make_splits([1, 2], [2, 3], [4])


def test_fps_filter_would_misalign_labels(tmp_path):
    """Documents the pitfall from M1 §3: ffmpeg's fps=1 picks frames 12, 37, 62, ...
    (mid-interval), not the annotated frames 0, 25, 50, ..."""
    import subprocess
    make_procedure(str(tmp_path), 1, seconds=8)
    v = str(tmp_path / "videos" / "video01.mp4")

    def grab(vf):
        from src.data.extract import vfr_args
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", v, "-vf", vf, *vfr_args(), "-f", "rawvideo",
                              "-pix_fmt", "rgb24", "pipe:1"], capture_output=True, check=True).stdout
        n = len(raw) // (426 * 240 * 3)
        frames = np.frombuffer(raw, np.uint8)[: n * 426 * 240 * 3].reshape(n, 240, 426, 3)
        return [read_barcode(f) for f in frames[:4]]

    assert grab("select=not(mod(n\\,25))") == [0, 25, 50, 75]
    assert grab("fps=1") != [0, 25, 50, 75]


def test_frame_dataset_with_multiprocess_dataloader(synth):
    """FramePack drops open file handles when pickled, so DataLoader workers can each open their own."""
    torch = pytest.importorskip("torch")
    _, out, _, _ = synth
    ds = FrameDataset(out, [1, 2], transform=lambda im: torch.from_numpy(im).permute(2, 0, 1).float() / 255)
    ds[0]  # open a handle in the parent first: the failure case for naive implementations
    dl = torch.utils.data.DataLoader(ds, batch_size=8, shuffle=True, num_workers=2)
    batch = next(iter(dl))
    assert batch["image"].shape == (8, 3, 252, 448)
    assert batch["phase"].shape == (8,) and batch["tools"].shape == (8, 7)


def test_stage_from_zip_with_unknown_layout(tmp_path):
    import zipfile
    from src.data.extract import extract_video
    from src.data.staging import index_zip, stage_video, unstage_video
    src_root = tmp_path / "src"
    n, _ = make_procedure(str(src_root), 4, seconds=6)
    zpath = tmp_path / "release.zip"
    with zipfile.ZipFile(zpath, "w") as z:  # a different internal layout than ours
        z.write(src_root / "videos" / "video04.mp4", "cholec80_release/vids/video04.mp4")
        z.write(src_root / "phase_annotations" / "video04-phase.txt", "cholec80_release/ann/phase/video04-phase.txt")
        z.write(src_root / "tool_annotations" / "video04-tool.txt", "cholec80_release/ann/tool/video04-tool.txt")
    idx = index_zip(str(zpath))
    assert ("video", 4) in idx and ("phase", 4) in idx
    staged = stage_video(str(zpath), 4, str(tmp_path / "local"), idx)
    meta = extract_video(str(tmp_path / "local"), 4, str(tmp_path / "frames"))
    unstage_video(staged)
    assert meta["n_sampled"] == int(np.ceil(n / 25)) and not os.path.exists(staged["video"])
