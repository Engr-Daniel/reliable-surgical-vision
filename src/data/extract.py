"""Resumable 1-fps frame extraction for Cholec80 (Module 1).

For each video:
  1. ffprobe reads the container's frame count and frame rate (fast, no decoding).
  2. ffmpeg decodes the video once and keeps frames n = 0, 25, 50, ... by **frame number**
     (`select=not(mod(n,25))`), resizes them, and streams raw RGB through a pipe.
  3. Each frame is JPEG-encoded and appended to a FramePack; labels are aligned by frame
     number and written next to it.
  4. A per-video manifest records counts, sizes and tool versions. A video whose manifest
     exists and validates is skipped, so a disconnected Colab session simply re-runs.

Usage:
    python -m src.data.extract --root /content/cholec80 --out /content/drive/MyDrive/rsv/frames \
        --videos 1-80 --workers 2
"""
from __future__ import annotations

import argparse
import functools
import json
import os
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor

import cv2
import numpy as np

from .cholec80 import SRC_FPS, parse_phase_annotation, parse_tool_annotation, sample_labels, video_paths
from .framepack import FramePack, FramePackWriter

DEFAULT_SIZE = (448, 252)  # (W, H): keeps Cholec80's 16:9 aspect, leaves room for 224 crops


def probe(video: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=nb_frames,r_frame_rate,width,height,codec_name", "-of", "json", video],
                         capture_output=True, text=True, check=True)
    s = json.loads(out.stdout)["streams"][0]
    num, den = (int(x) for x in s["r_frame_rate"].split("/"))
    nb = int(s["nb_frames"]) if s.get("nb_frames", "N/A") not in ("N/A", None) else None
    return {"nb_frames": nb, "fps": num / den, "width": s["width"], "height": s["height"], "codec": s["codec_name"]}


@functools.lru_cache(maxsize=1)
def vfr_args() -> list[str]:
    """Variable-frame-rate output flag: ``-fps_mode vfr`` (ffmpeg >= 5.1) or ``-vsync vfr`` (older,
    e.g. ffmpeg 4.4 on Ubuntu 22.04 / Colab)."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-h", "long"], capture_output=True, text=True).stdout
    return ["-fps_mode", "vfr"] if "-fps_mode" in out else ["-vsync", "vfr"]


def iter_sampled_frames(video: str, step: int, size: tuple[int, int]):
    """Yield RGB uint8 frames for n = 0, step, 2*step, ... (decoded by ffmpeg, resized)."""
    w, h = size
    cmd = ["ffmpeg", "-v", "error", "-i", video,
           "-vf", f"select=not(mod(n\\,{step})),scale={w}:{h}:flags=area",
           *vfr_args(), "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    nbytes = w * h * 3
    try:
        while True:
            buf = proc.stdout.read(nbytes)
            if len(buf) < nbytes:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, w, 3)
    finally:
        proc.stdout.close()
        err = proc.stderr.read().decode()
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed on {video}: {err[-500:]}")


def _valid(out_dir: str, name: str) -> bool:
    m = os.path.join(out_dir, f"{name}.json")
    if not (os.path.exists(m) and os.path.exists(os.path.join(out_dir, f"{name}.pack"))):
        return False
    meta = json.load(open(m))
    return len(FramePack(os.path.join(out_dir, name))) == meta["n_sampled"]


def extract_video(root: str, vid: int, out_dir: str, step: int = SRC_FPS, size=DEFAULT_SIZE,
                  quality: int = 90, force: bool = False) -> dict:
    p = video_paths(root, vid)
    name = f"video{vid:02d}"
    os.makedirs(out_dir, exist_ok=True)
    if not force and _valid(out_dir, name):
        return {**json.load(open(os.path.join(out_dir, f"{name}.json"))), "skipped": True}
    t0 = time.time()
    info = probe(p.video)
    if abs(info["fps"] - SRC_FPS) > 0.01:
        raise ValueError(f"{name}: expected {SRC_FPS} fps, container reports {info['fps']}")
    phase = parse_phase_annotation(p.phase)
    tool = parse_tool_annotation(p.tool) if os.path.exists(p.tool) else None
    stem = os.path.join(out_dir, name)
    n = 0
    jpeg_bytes = 0
    with FramePackWriter(stem) as w:
        for rgb in iter_sampled_frames(p.video, step, size):
            ok, enc = cv2.imencode(".jpg", rgb[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, quality])
            if not ok:
                raise RuntimeError("JPEG encode failed")
            w.add(enc.tobytes())
            jpeg_bytes += enc.nbytes
            n += 1
    n_video = info["nb_frames"] if info["nb_frames"] is not None else n * step
    labels = sample_labels(phase, n_video, step, tool)
    # Integrity: label row t belongs to stored frame t (both are frame number t*step).
    # If decoder and annotation disagree on length, keep only the common prefix and record it.
    n_keep = min(n, len(labels))
    labels = labels.iloc[:n_keep]
    labels.to_csv(stem + ".labels.csv", index=False)
    meta = {
        "video": name, "n_sampled": n, "n_labelled": n_keep, "step": step, "size_wh": list(size),
        "jpeg_quality": quality, "mean_jpeg_kb": round(jpeg_bytes / max(n, 1) / 1024, 2),
        "container_frames": info["nb_frames"], "annotation_frames": int(len(phase)),
        "annotation_minus_video_frames": (int(len(phase)) - info["nb_frames"]) if info["nb_frames"] else None,
        "source_wh": [info["width"], info["height"]], "codec": info["codec"], "seconds": round(time.time() - t0, 1),
        "ffmpeg": subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout.split("\n")[0],
    }
    with open(stem + ".json", "w") as fh:
        json.dump(meta, fh, indent=2)
    return meta


def parse_range(s: str) -> list[int]:
    out = []
    for part in s.split(","):
        if "-" in part:
            a, b = part.split("-")
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--videos", default="1-80")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    vids = parse_range(a.videos)
    with ProcessPoolExecutor(a.workers) as ex:
        for meta in ex.map(extract_video, [a.root] * len(vids), vids, [a.out] * len(vids),
                           [SRC_FPS] * len(vids), [DEFAULT_SIZE] * len(vids), [90] * len(vids), [a.force] * len(vids)):
            tag = "skip" if meta.get("skipped") else f"{meta['seconds']}s"
            print(f"{meta['video']}: {meta['n_sampled']} frames, {meta['mean_jpeg_kb']} KB/frame [{tag}]", flush=True)


if __name__ == "__main__":
    main()
