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


M2 = [
    md("""
# M2 — Fine-tune the image backbone (ResNet-50, phase + tools) on a Colab T4

Explainer: `docs/modules/M2-image-backbone.md`. **Needs a GPU:** Runtime → Change runtime type → T4 GPU.

**Input:** `MyDrive/rsv/frames/` from M1. **Output (on Drive):** `MyDrive/rsv/m2/<RUN>/` with `last.pt`, `best.pt`, `history.csv`, per-epoch validation JSON, and `MyDrive/rsv/features/<RUN>/videoNN.npy` (float16, T × 2048) for all 80 videos.

**Resumable:** if Colab disconnects, reconnect and *Run all*. Training continues from the last checkpoint with the same batch order; finished feature files are skipped.
"""),
    code("""
# 1. GPU, Drive, code
!nvidia-smi --query-gpu=name,memory.total --format=csv
from google.colab import drive
drive.mount('/content/drive')
import os, sys
RSV = '/content/drive/MyDrive/rsv'
RUN = 'r50_run1'                       # new name = new experiment; same name = resume
OUT = f'{RSV}/m2/{RUN}'; FEAT = f'{RSV}/features/{RUN}'
FRAMES = '/content/frames'             # local copy (see step 2)
BRANCH = 'p2-modelling-track'
!rm -rf /content/rsv && git clone -q -b $BRANCH https://github.com/Engr-Daniel/reliable-surgical-vision.git /content/rsv
sys.path.insert(0, '/content/rsv'); os.chdir('/content/rsv')
"""),
    md("""
## 2. Copy the FramePacks from Drive to local disk
Training reads ~80,000 random frames per epoch. Reading them through the Drive mount is slow; one sequential copy (~4 GB, a few minutes) to the local disk is much faster.
"""),
    code("""
!mkdir -p $FRAMES && rsync -a --info=progress2 $RSV/frames/ $FRAMES/
!ls $FRAMES | wc -l && du -sh $FRAMES
"""),
    md("""
## 3. Look at what the model will see
A training batch *after* augmentation, de-normalised. Check: colours plausible, instruments not cropped away, labels match the scene.
"""),
    code("""
import numpy as np, torch, matplotlib.pyplot as plt
from src.data.datasets import FrameDataset
from src.data.cholec80 import PHASES, TOOLS
from src.models.transforms import train_transform, denormalise
ds = FrameDataset(FRAMES, list(range(1, 33)), transform=train_transform())
print(len(ds), 'training frames; class weights:', np.round(ds.class_weights(), 2))
idx = np.random.default_rng(0).choice(len(ds), 8, replace=False)
fig, axes = plt.subplots(2, 4, figsize=(20, 6))
for ax, i in zip(axes.flat, idx):
    it = ds[int(i)]
    ax.imshow(denormalise(it['image'])); ax.axis('off')
    tools = [TOOLS[j] for j in np.flatnonzero(it['tools'])]
    ax.set_title(f"{PHASES[it['phase']]}\\n{', '.join(tools) or '-'}", fontsize=9)
plt.show()
"""),
    md("""
## 4. Sanity check: can the model memorise one batch?
If the loss on a single fixed batch does not fall towards zero, something is wrong (labels, loss, learning rate). This takes ~30 s and saves hours.
"""),
    code("""
from src.models.backbone import PhaseToolNet
from src.models.transforms import eval_transform
from src.models.train_backbone import overfit_one_batch
b = next(iter(torch.utils.data.DataLoader(FrameDataset(FRAMES, [1, 2], transform=eval_transform()), batch_size=16, shuffle=True)))
losses = overfit_one_batch(PhaseToolNet('resnet50'), b, steps=60, lr=3e-4, device='cuda')
plt.plot(losses); plt.yscale('log'); plt.xlabel('step'); plt.ylabel('loss'); plt.title('overfit one batch'); plt.show()
print(f'first {losses[0]:.3f} -> last {losses[-1]:.4f}')
"""),
    md("""
## 5. Measure: what does mixed precision buy on a T4?
Throughput of one forward+backward pass in fp32 vs fp16 autocast with channels-last. Record the numbers in the decision log.
"""),
    code("""
import time
def bench(amp, channels_last, bs=64, n=15):
    m = PhaseToolNet('resnet50').cuda().train()
    if channels_last: m = m.to(memory_format=torch.channels_last)
    opt = torch.optim.AdamW(m.parameters(), 1e-4); sc = torch.amp.GradScaler('cuda', enabled=amp)
    x = torch.randn(bs, 3, 224, 400, device='cuda'); y = torch.randint(0, 7, (bs,), device='cuda')
    if channels_last: x = x.contiguous(memory_format=torch.channels_last)
    torch.cuda.reset_peak_memory_stats()
    for i in range(n + 3):
        if i == 3: torch.cuda.synchronize(); t = time.time()
        with torch.autocast('cuda', dtype=torch.float16, enabled=amp):
            loss = torch.nn.functional.cross_entropy(m(x)['phase_logits'].float(), y)
        opt.zero_grad(); sc.scale(loss).backward(); sc.step(opt); sc.update()
    torch.cuda.synchronize()
    return bs * n / (time.time() - t), torch.cuda.max_memory_allocated() / 1e9
for amp, cl in [(False, False), (True, False), (True, True)]:
    ips, mem = bench(amp, cl)
    print(f'amp={amp!s:5} channels_last={cl!s:5}: {ips:6.0f} img/s, peak {mem:.1f} GB')
    torch.cuda.empty_cache()
"""),
    md("""
## 6. Train
Default config (see `Config` in `src/models/train_backbone.py`): AdamW, LR 1e-4 trunk / 1e-3 heads, 500 warm-up steps then cosine, label smoothing 0.05, median-frequency class weights, batch 64, up to 12 epochs, early stopping on validation macro-F1 (videos 33–40) with patience 4. Checkpoints go to Drive every 500 steps.

If Colab disconnects: reconnect, run cells 1–2, then this cell. It prints `resumed`.
"""),
    code("""
import json
from src.models.train_backbone import Config, Trainer
cfg = Config(num_workers=2)            # override fields here, e.g. Config(epochs=8, lr=2e-4)
tr = Trainer(cfg, FRAMES, OUT)
print('resumed' if tr.try_resume() else 'fresh start', tr.state)
print(tr.steps_per_epoch, 'steps/epoch,', tr.total_steps, 'total')
result = tr.fit(log_every=100)
print(result)
"""),
    md("""
## 7. Learning curves
Read them: does validation NLL rise while validation F1 still improves (over-confidence)? Is the train–val gap growing (over-fitting)? Did early stopping fire?
"""),
    code("""
import pandas as pd
h = pd.read_csv(f'{OUT}/history.csv')
fig, ax = plt.subplots(1, 3, figsize=(18, 4))
ax[0].plot(h.epoch, h.train_phase_loss, 'o-', label='train phase CE'); ax[0].plot(h.epoch, h.val_nll, 'o-', label='val NLL'); ax[0].legend(); ax[0].set_title('loss')
ax[1].plot(h.epoch, h.val_frame_acc, 'o-', label='val accuracy'); ax[1].plot(h.epoch, h.val_macro_f1, 'o-', label='val macro-F1'); ax[1].plot(h.epoch, h.val_tool_map, 'o-', label='val tool mAP'); ax[1].legend(); ax[1].set_title('validation (videos 33-40)')
ax[2].plot(h.epoch, h.img_per_s, 'o-'); ax[2].set_title('throughput (img/s)')
for a in ax: a.set_xlabel('epoch')
plt.show(); h
"""),
    md("""
## 8. Where does the frame model fail? (validation only)
Confusion matrix and per-phase F1 of the best checkpoint. Single-frame models confuse phases that *look* alike but differ in *time*; M3 adds temporal context to fix exactly these.
"""),
    code("""
best = torch.load(f'{OUT}/best.pt', map_location='cpu', weights_only=False)
rep = best['val']; print('best epoch', best['epoch'])
print(json.dumps({k: rep[k] for k in ['frame_accuracy', 'frame_macro_f1', 'video_accuracy_mean', 'video_accuracy_sd', 'tool_map']}, indent=1))
print(json.dumps(rep['per_phase_f1'], indent=1))
cm = np.array(rep['confusion']); cmn = cm / cm.sum(1, keepdims=True).clip(min=1)
fig, ax = plt.subplots(figsize=(7, 6)); im = ax.imshow(cmn, cmap='Blues', vmin=0, vmax=1)
short = [p[:12] for p in PHASES]
ax.set_xticks(range(7), short, rotation=45, ha='right'); ax.set_yticks(range(7), short)
for i in range(7):
    for j in range(7): ax.text(j, i, f'{cmn[i, j]:.2f}', ha='center', va='center', fontsize=8, color='white' if cmn[i, j] > .5 else 'black')
ax.set_xlabel('predicted'); ax.set_ylabel('true'); plt.colorbar(im); plt.title('validation confusion (row-normalised)'); plt.show()
"""),
    md("""
## 9. Export features for all 80 videos (input of M3)
~184k frames. Written straight to Drive as float16 (~0.75 GB in total). Resumable per video.
"""),
    code("""
from src.models.export_features import export
model = PhaseToolNet(best['config']['arch'], pretrained=False); model.load_state_dict(best['model'])
for v, s in export(model, FRAMES, range(1, 81), FEAT, batch_size=256, num_workers=2):
    print(f'video{v:02d}: {s}')
!du -sh $FEAT
"""),
    md("""
## Before moving to M3
- Record in the decision log: best epoch, validation macro-F1 / accuracy, AMP speed-up, total GPU time.
- **Do not evaluate on videos 41–80.** Their features are exported for later, but test metrics are computed only once the full pipeline is frozen (pre-registration §6).
"""),
]


def main():
    for name, cells in [("M1_prepare_cholec80.ipynb", M1), ("M2_train_backbone.ipynb", M2)]:
        path = os.path.join(HERE, name)
        with open(path, "w") as fh:
            json.dump(notebook(cells), fh, indent=1)
        print("wrote", path)


if __name__ == "__main__":
    main()
