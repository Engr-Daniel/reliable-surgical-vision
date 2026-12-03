#!/usr/bin/env python3
"""Generate the module notebooks from source so they stay reviewable in git diffs.

    python notebooks/build_notebooks.py
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = "https://github.com/Engr-Daniel/reliable-surgical-vision.git"


def md(s):
    return {"cell_type": "markdown", "metadata": {}, "source": s.strip("\n").splitlines(keepends=True)}


def code(s):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": s.strip("\n").splitlines(keepends=True)}


def notebook(cells):
    return {"cells": cells, "nbformat": 4, "nbformat_minor": 5,
            "metadata": {"kernelspec": {"name": "python3", "display_name": "Python 3"},
                         "language_info": {"name": "python"}, "colab": {"provenance": []}}}


M1 = [
    md("""
# M1 — Prepare Cholec80 (frame-accurate 1-fps FramePacks)

Explainer: `docs/modules/M1-video-data-engineering.md`. **No GPU needed.** If your own computer has room for the raw videos, run the same commands there instead (see the explainer); then upload the `frames/` folder (~4 GB) to Drive.

**Output (on Drive):** `MyDrive/rsv/frames/videoNN.{pack,idx.npy,labels.csv,json}` for 80 videos + `MyDrive/rsv/dataset-card/`.

This notebook is **resumable**: if Colab disconnects, run all cells again; finished videos are skipped.
"""),
    code("""
# 1. Mount Drive and set paths
from google.colab import drive
drive.mount('/content/drive')
import os
RSV = '/content/drive/MyDrive/rsv'
FRAMES = f'{RSV}/frames'
LOCAL = '/content/cholec80_local'      # fast local disk, wiped on disconnect
os.makedirs(FRAMES, exist_ok=True); os.makedirs(LOCAL, exist_ok=True)
"""),
    code(f"""
# 2. Get the code (no extra installs: Colab already has numpy, pandas, opencv, ffmpeg)
BRANCH = 'p2-modelling-track'   # change to 'main' once merged
!rm -rf /content/rsv && git clone -q -b $BRANCH {REPO} /content/rsv
%cd /content/rsv
!ffmpeg -version | head -1
"""),
    md("""
## 3. Get the Cholec80 release zip onto the local disk
Paste the download link CAMMA sends you after approval. The zip is downloaded to the Colab machine's **local** disk (not Drive: the free Drive has 15 GB). `wget -c` resumes an interrupted download.
"""),
    code("""
CHOLEC80_URL = ''          # <- paste the link from CAMMA's approval email
ZIP = '/content/cholec80.zip'
import shutil, subprocess
free_gb = shutil.disk_usage('/content').free / 1e9
print(f'free local disk: {free_gb:.0f} GB')
if CHOLEC80_URL:
    size = subprocess.run(['bash', '-c', f"curl -sIL '{CHOLEC80_URL}' | grep -i content-length | tail -1"],
                          capture_output=True, text=True).stdout
    print('reported size:', size.strip() or 'unknown')
    !wget -c -q --show-progress -O $ZIP "$CHOLEC80_URL"
else:
    print('Set CHOLEC80_URL first (or put the zip at', ZIP, ')')
"""),
    md("""
## 4. Extract, one video at a time
For each video: stage it out of the zip → decode frames n = 0, 25, 50, … → write a FramePack to Drive → delete the staged video. Expect roughly 30–60 s per video on Colab's CPU.
"""),
    code("""
import sys; sys.path.insert(0, '/content/rsv')
from src.data.staging import index_zip, stage_video, unstage_video
from src.data.extract import extract_video
idx = index_zip(ZIP)
vids = sorted({v for (k, v) in idx if k == 'video'})
print(len(vids), 'videos found in zip')
for v in vids:
    staged = stage_video(ZIP, v, LOCAL, idx) if not os.path.exists(f'{FRAMES}/video{v:02d}.json') else {}
    meta = extract_video(LOCAL, v, FRAMES) if staged else {'video': f'video{v:02d}', 'skipped': True}
    unstage_video(staged)
    print(meta['video'], 'skipped' if meta.get('skipped') else f"{meta['n_sampled']} frames, {meta['mean_jpeg_kb']} KB/frame, mismatch={meta['annotation_minus_video_frames']}")
"""),
    md("""
## 5. Dataset card
"""),
    code("""
!python -m src.data.stats --frames $FRAMES --out $RSV/dataset-card | head -60
"""),
    md("""
## 6. Look at the data (always look before you train)
One frame per phase from a training video, and the phase timeline of the first ten training videos.
"""),
    code("""
import numpy as np, pandas as pd, matplotlib.pyplot as plt
from src.data.framepack import FramePack
from src.data.cholec80 import PHASES
v = 1
fp = FramePack(f'{FRAMES}/video{v:02d}'); lab = pd.read_csv(f'{FRAMES}/video{v:02d}.labels.csv')
fig, axes = plt.subplots(1, 7, figsize=(21, 3))
for p, ax in enumerate(axes):
    ts = lab.index[lab.phase == p]
    if len(ts):
        ax.imshow(fp.image(int(ts[len(ts) // 2])))
    ax.set_title(PHASES[p], fontsize=9); ax.axis('off')
plt.show()

fig, ax = plt.subplots(figsize=(14, 4))
for row, v in enumerate(range(1, 11)):
    ph = pd.read_csv(f'{FRAMES}/video{v:02d}.labels.csv').phase.to_numpy()
    ax.imshow(ph[None, :], aspect='auto', cmap='tab10', vmin=0, vmax=9, extent=(0, len(ph) / 60, row + 0.9, row + 0.1))
ax.set_ylim(10, 0); ax.set_yticks([r + 0.5 for r in range(10)], [f'video{v:02d}' for v in range(1, 11)])
ax.set_xlabel('minutes'); ax.set_title('Phase timelines (colour = phase)')
plt.show()
"""),
    md("""
## What to check before moving to M2
- Every video shows `mismatch` of 0 or a few frames. Note any large values in the decision log.
- The rarest training phase and the number of non-canonical transitions (in the dataset card): you'll need both in M2.
- The sample frames look right: correct colours, no black frames, the phases look plausibly different.
"""),
]


def main():
    path = os.path.join(HERE, "M1_prepare_cholec80.ipynb")
    with open(path, "w") as fh:
        json.dump(notebook(M1), fh, indent=1)
    print("wrote", path)


if __name__ == "__main__":
    main()
