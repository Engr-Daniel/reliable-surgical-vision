"""Cholec80 layout, annotation parsing and label alignment (Module 1).

Expected layout after unzipping the official release:

    cholec80/
      videos/video01.mp4 ... video80.mp4             (25 fps)
      phase_annotations/video01-phase.txt ...        one row per video frame: "Frame<TAB>Phase"
      tool_annotations/video01-tool.txt ...          one row per second (every 25th frame):
                                                    "Frame Grasper Bipolar Hook Scissors Clipper Irrigator SpecimenBag"

Design rule: labels are attached to frames by **frame number**, never by timestamp
arithmetic on decoded video. The 1-fps samples used everywhere in this project are
frames n = 0, 25, 50, ... of the original 25-fps video, which are exactly the frames
the tool annotations refer to. See docs/modules/M1-video-data-engineering.md §3.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import numpy as np
import pandas as pd

SRC_FPS = 25
PHASES = [
    "Preparation",
    "CalotTriangleDissection",
    "ClippingCutting",
    "GallbladderDissection",
    "GallbladderPackaging",
    "CleaningCoagulation",
    "GallbladderRetraction",
]
PHASE_TO_ID = {p: i for i, p in enumerate(PHASES)}
TOOLS = ["Grasper", "Bipolar", "Hook", "Scissors", "Clipper", "Irrigator", "SpecimenBag"]


@dataclass(frozen=True)
class VideoPaths:
    vid: int
    video: str
    phase: str
    tool: str


def video_paths(root: str, vid: int) -> VideoPaths:
    name = f"video{vid:02d}"
    return VideoPaths(vid,
                      os.path.join(root, "videos", f"{name}.mp4"),
                      os.path.join(root, "phase_annotations", f"{name}-phase.txt"),
                      os.path.join(root, "tool_annotations", f"{name}-tool.txt"))


def _rows(path: str):
    with open(path) as fh:
        for line in fh:
            parts = re.split(r"\s+", line.strip())
            if parts and parts[0]:
                yield parts


def parse_phase_annotation(path: str) -> pd.DataFrame:
    """Return DataFrame(frame:int, phase:int), one row per source frame, validated."""
    rows = list(_rows(path))
    if rows and not rows[0][0].isdigit():
        rows = rows[1:]  # header "Frame Phase"
    frames = np.array([int(r[0]) for r in rows])
    names = [r[1] for r in rows]
    unknown = sorted(set(names) - set(PHASES))
    if unknown:
        raise ValueError(f"{path}: unknown phase names {unknown}")
    if len(frames) == 0 or frames[0] != 0 or np.any(np.diff(frames) != 1):
        raise ValueError(f"{path}: phase annotation must list every frame from 0 contiguously")
    return pd.DataFrame({"frame": frames, "phase": [PHASE_TO_ID[n] for n in names]})


def parse_tool_annotation(path: str) -> pd.DataFrame:
    """Return DataFrame(frame, <7 tool columns as 0/1>), one row per annotated (1-fps) frame."""
    rows = list(_rows(path))
    header = None
    if rows and not rows[0][0].isdigit():
        header, rows = rows[0], rows[1:]
        if header[1:] != TOOLS:
            raise ValueError(f"{path}: unexpected tool header {header}")
    data = np.array([[int(x) for x in r] for r in rows])
    df = pd.DataFrame(data, columns=["frame"] + TOOLS)
    if np.any(df["frame"].to_numpy() % SRC_FPS != 0):
        raise ValueError(f"{path}: tool annotations expected every {SRC_FPS} frames")
    return df


def sample_labels(phase_df: pd.DataFrame, n_video_frames: int, step: int = SRC_FPS,
                  tool_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """Labels for the sampled frames n = 0, step, 2*step, ... < n_video_frames.

    The phase annotation sometimes has a few more/fewer rows than the decoded video has
    frames (container/annotation mismatch). We keep only frames present in **both** and
    report the mismatch rather than silently padding.
    """
    n_ann = len(phase_df)
    n = min(n_ann, n_video_frames)
    frames = np.arange(0, n, step)
    out = pd.DataFrame({"t": np.arange(len(frames)), "frame": frames,
                        "phase": phase_df["phase"].to_numpy()[frames]})
    if tool_df is not None:
        tools = tool_df.set_index("frame")
        missing = np.setdiff1d(frames, tools.index.to_numpy())
        if len(missing) > 0.01 * len(frames):
            raise ValueError(f"tool labels missing for {len(missing)} sampled frames")
        out = out.join(tools.reindex(frames).reset_index(drop=True))
    out.attrs["annotation_frames"] = n_ann
    out.attrs["video_frames"] = n_video_frames
    return out
