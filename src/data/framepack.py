"""FramePack: all sampled frames of one video in two files (Module 1).

    video01.pack   concatenated JPEG bytes
    video01.idx    int64 array (n+1,) of byte offsets   (np.save format)

Why not one JPEG file per frame? Google Drive (where Colab keeps data between sessions)
is very slow with tens of thousands of small files: each open is a network round trip.
Two files per video make the whole 80-video set ~160 files, copy to the Colab VM's local
disk in seconds, and still allow random access to any frame (seek to offset, decode).
"""
from __future__ import annotations

import os

import numpy as np


class FramePackWriter:
    def __init__(self, path_stem: str):
        self.stem = path_stem
        os.makedirs(os.path.dirname(os.path.abspath(path_stem)), exist_ok=True)
        self._fh = open(path_stem + ".pack.tmp", "wb")
        self._offsets = [0]

    def add(self, jpeg_bytes: bytes):
        self._fh.write(jpeg_bytes)
        self._offsets.append(self._offsets[-1] + len(jpeg_bytes))

    def close(self):
        self._fh.close()
        np.save(self.stem + ".idx.npy", np.asarray(self._offsets, dtype=np.int64))
        os.replace(self.stem + ".pack.tmp", self.stem + ".pack")  # atomic: never a half-written pack

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if exc[0] is None:
            self.close()
        else:
            self._fh.close()
            os.remove(self.stem + ".pack.tmp")


class FramePack:
    """Random-access reader. Opens the file lazily so it is safe across DataLoader workers."""

    def __init__(self, path_stem: str):
        self.stem = path_stem
        self.offsets = np.load(path_stem + ".idx.npy")
        self._fh = None

    def __len__(self):
        return len(self.offsets) - 1

    def raw(self, i: int) -> bytes:
        if self._fh is None:
            self._fh = open(self.stem + ".pack", "rb")
        a, b = self.offsets[i], self.offsets[i + 1]
        self._fh.seek(a)
        return self._fh.read(b - a)

    def image(self, i: int) -> np.ndarray:
        """Decoded RGB uint8 image (H, W, 3)."""
        import cv2

        buf = np.frombuffer(self.raw(i), np.uint8)
        bgr = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        return bgr[..., ::-1].copy()

    def __getstate__(self):  # do not pickle open file handles into worker processes
        d = self.__dict__.copy()
        d["_fh"] = None
        return d
