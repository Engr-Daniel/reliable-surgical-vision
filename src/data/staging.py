"""Stage Cholec80 files out of the release zip one video at a time (Module 1, Colab route).

The zip's internal folder names are not assumed: members are found by file name
(video01.mp4, video01-phase.txt, video01-tool.txt) and copied into the layout that
``cholec80.video_paths`` expects. Staging and deleting one video at a time keeps local
disk use at (zip size + one video) instead of (zip size + all 80 videos).
"""
from __future__ import annotations

import os
import re
import shutil
import zipfile

PATTERNS = {
    "video": (re.compile(r"(?:^|/)video(\d{2})\.mp4$"), "videos", "video{:02d}.mp4"),
    "phase": (re.compile(r"(?:^|/)video(\d{2})-phase\.txt$"), "phase_annotations", "video{:02d}-phase.txt"),
    "tool": (re.compile(r"(?:^|/)video(\d{2})-tool\.txt$"), "tool_annotations", "video{:02d}-tool.txt"),
}


def index_zip(zip_path: str) -> dict:
    """Map (kind, vid) -> member name."""
    idx = {}
    with zipfile.ZipFile(zip_path) as z:
        for name in z.namelist():
            for kind, (rx, _, _) in PATTERNS.items():
                m = rx.search(name)
                if m:
                    idx[(kind, int(m.group(1)))] = name
    return idx


def stage_video(zip_path: str, vid: int, dest_root: str, idx: dict | None = None) -> dict:
    idx = idx or index_zip(zip_path)
    out = {}
    with zipfile.ZipFile(zip_path) as z:
        for kind, (_, sub, fname) in PATTERNS.items():
            member = idx.get((kind, vid))
            if member is None:
                if kind == "tool":
                    continue
                raise KeyError(f"{kind} for video {vid:02d} not found in {zip_path}")
            dst = os.path.join(dest_root, sub, fname.format(vid))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with z.open(member) as src, open(dst, "wb") as fh:
                shutil.copyfileobj(src, fh, length=16 * 1024 * 1024)
            out[kind] = dst
    return out


def unstage_video(staged: dict):
    """Delete the staged video file (annotations are tiny and kept)."""
    if "video" in staged and os.path.exists(staged["video"]):
        os.remove(staged["video"])
