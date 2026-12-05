"""RQ3 VMAF of the displayed sequence (skipped unless an ffmpeg with libvmaf is available;
set RSV_FFMPEG to a static build, or use the project container)."""
import subprocess

import numpy as np
import pandas as pd
import pytest

from src.analysis import rq3
from src.data.synthetic_cholec80 import make_procedure
from src.streaming.display import display_ticks

pytestmark = pytest.mark.skipif(not rq3.has_libvmaf(), reason="ffmpeg with libvmaf not available")


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    root = tmp_path_factory.mktemp("c80")
    make_procedure(str(root), 1, seconds=8)
    src = str(root / "videos" / "video01.mp4")
    rec = str(root / "received.mkv")  # a perfect "received" stream: lossless copy at the study size
    subprocess.run([rq3.ffmpeg_bin(), "-v", "error", "-y", "-i", src, "-vf", "scale=854:480", "-c:v", "ffv1", rec], check=True)
    return src, rec, root


def test_display_vmaf_drops_with_freezes(video):
    src, rec, root = video
    n = 200
    frames = pd.DataFrame({"arrival_s": np.arange(n) / 25 + 0.05, "src_idx": np.arange(n)})
    clean = rq3.display_vmaf(rec, display_ticks(frames, playout_ms=20), src, str(root / "a"))
    held = frames.copy()
    held.loc[60:110, "arrival_s"] = held.loc[111, "arrival_s"]  # 2 s freeze, then catch-up
    frozen = rq3.display_vmaf(rec, display_ticks(held, playout_ms=20), src, str(root / "b"))
    assert clean["vmaf_mean"] > 90
    assert frozen["vmaf_mean"] < clean["vmaf_mean"] - 3
