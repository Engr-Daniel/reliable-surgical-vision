"""Tiny synthetic dataset in the exact Cholec80 layout (for tests and dry runs; no clinical data).

Each "procedure" runs through the 7 phases in order with random durations. Frame colour
encodes the phase (so a model *can* learn it), a moving blob adds texture, and the frame
number is burned in as a barcode so alignment errors are detectable.
"""
from __future__ import annotations

import os
import subprocess

import numpy as np

from .cholec80 import PHASES, SRC_FPS, TOOLS

PHASE_RGB = np.array([[200, 60, 60], [60, 200, 60], [60, 60, 200], [200, 200, 60],
                      [60, 200, 200], [200, 60, 200], [120, 120, 120]], np.uint8)


def barcode(frame: np.ndarray, n: int, bits: int = 16, block: int = 16):
    for b in range(bits):
        frame[4:4 + block, 4 + b * block:4 + (b + 1) * block] = 255 if (n >> (bits - 1 - b)) & 1 else 0


def read_barcode(frame_rgb: np.ndarray, bits: int = 16, block: int = 16, scale_x: float = 1.0, scale_y: float = 1.0) -> int:
    v = 0
    for b in range(bits):
        x0 = int((4 + b * block + 4) * scale_x)
        x1 = int((4 + (b + 1) * block - 4) * scale_x)
        cell = frame_rgb[int(8 * scale_y):int((4 + block - 4) * scale_y), x0:x1]
        v = (v << 1) | int(cell.mean() > 128)
    return v


def make_procedure(root: str, vid: int, seconds: int = 40, seed: int = 0, w: int = 426, h: int = 240,
                   annotation_extra_frames: int = 0):
    rng = np.random.default_rng(seed + vid)
    dur = rng.dirichlet(np.ones(len(PHASES)) * 2) * seconds * SRC_FPS
    bounds = np.r_[0, np.cumsum(np.maximum(dur.astype(int), SRC_FPS))]
    n = int(bounds[-1])
    phase_of = np.searchsorted(bounds[1:], np.arange(n), side="right")
    for d in ("videos", "phase_annotations", "tool_annotations"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    name = f"video{vid:02d}"
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-r", str(SRC_FPS), "-i", "pipe:0", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "18",
           "-pix_fmt", "yuv420p", os.path.join(root, "videos", f"{name}.mp4")]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    yy, xx = np.mgrid[0:h, 0:w]
    for i in range(n):
        f = np.empty((h, w, 3), np.uint8)
        f[:] = PHASE_RGB[phase_of[i]]
        cx, cy = w / 2 + 0.35 * w * np.sin(i / 37), h / 2 + 0.3 * h * np.cos(i / 29)
        blob = np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * 20.0 ** 2))
        f = np.clip(f + (blob[..., None] * 90), 0, 255).astype(np.uint8)
        barcode(f, i)
        proc.stdin.write(f.tobytes())
    proc.stdin.close()
    proc.wait()
    with open(os.path.join(root, "phase_annotations", f"{name}-phase.txt"), "w") as fh:
        fh.write("Frame\tPhase\n")
        for i in range(n + annotation_extra_frames):
            fh.write(f"{i}\t{PHASES[phase_of[min(i, n - 1)]]}\n")
    with open(os.path.join(root, "tool_annotations", f"{name}-tool.txt"), "w") as fh:
        fh.write("Frame\t" + "\t".join(TOOLS) + "\n")
        for i in range(0, n, SRC_FPS):
            tools = (rng.random(len(TOOLS)) < 0.3).astype(int)
            fh.write(f"{i}\t" + "\t".join(map(str, tools)) + "\n")
    return n, phase_of
