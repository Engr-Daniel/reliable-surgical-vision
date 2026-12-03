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


M5 = [
    md("""
# M5 — Inside the black box (validation videos 33–40 only; exploratory)

Explainer: `docs/modules/M5-inside-the-black-box.md`. Runs on Colab (CPU is enough; a GPU makes the representation sweep faster) or on your own computer with the same paths.

**Needs:** `MyDrive/rsv/frames/` (M1), the backbone `MyDrive/rsv/m2/<RUN>/best.pt` (M2), features `MyDrive/rsv/features/<RUN>/` (M2) and a temporal model `best.pt` from M3 uploaded to `MyDrive/rsv/m3/`.
**Writes:** `MyDrive/rsv/m5/` (figures and CSVs).
"""),
    code("""
from google.colab import drive
drive.mount('/content/drive')
import os, sys, json
RSV = '/content/drive/MyDrive/rsv'; RUN = 'r50_run1'
FRAMES = f'{RSV}/frames'; FEAT = f'{RSV}/features/{RUN}'; OUT = f'{RSV}/m5'; os.makedirs(OUT, exist_ok=True)
TCN_CKPT = f'{RSV}/m3/tcn_default/best.pt'
!rm -rf /content/rsv && git clone -q -b p2-modelling-track https://github.com/Engr-Daniel/reliable-surgical-vision.git /content/rsv
sys.path.insert(0, '/content/rsv'); os.chdir('/content/rsv')
import numpy as np, pandas as pd, torch, matplotlib.pyplot as plt
from src.models.backbone import PhaseToolNet
from src.models.transforms import eval_transform
from src.data.framepack import FramePack
from src.data.cholec80 import PHASES
dev = 'cuda' if torch.cuda.is_available() else 'cpu'
ck = torch.load(f'{RSV}/m2/{RUN}/best.pt', map_location='cpu', weights_only=False)
net = PhaseToolNet(ck['config']['arch'], pretrained=False); net.load_state_dict(ck['model']); net.eval().to(dev)
tf = eval_transform(tuple(ck['config'].get('image_size', (224, 400))))
"""),
    md("""
## 1. A fixed analysis sample
50 evenly spaced frames from each validation video (400 frames). The same frames are used for every analysis, clean and damaged.
"""),
    code("""
rows = []
for v in range(33, 41):
    lab = pd.read_csv(f'{FRAMES}/video{v:02d}.labels.csv')
    for t in np.linspace(5, len(lab) - 1, 50).astype(int):
        rows.append((v, int(t), int(lab.phase[t])))
sample = pd.DataFrame(rows, columns=['vid', 't', 'phase'])
packs = {v: FramePack(f'{FRAMES}/video{v:02d}') for v in range(33, 41)}
imgs = [packs[v].image(t) for v, t in zip(sample.vid, sample.t)]
prevs = [packs[v].image(max(t - 1, 0)) for v, t in zip(sample.vid, sample.t)]   # previous second, for concealment
def batch(images): return torch.stack([tf(i) for i in images])
"""),
    md("""
## 2. Grad-CAM: where does the model look, and does damage move it?
Top row clean, bottom row with concealment bands (severity 3). Then the randomisation sanity check: if maps barely change when layer4 is re-initialised, they are not explaining the model.
"""),
    code("""
from src.interpret.gradcam import GradCAM, overlay, randomisation_check, cam_shift
from src.interpret import degrade
gc = GradCAM(net)
idx = sample.groupby('phase').head(1).index[:6]
clean = [imgs[i] for i in idx]; dmg = [degrade.apply(imgs[i], 'conceal', 3, prevs[i]) for i in idx]
cam_c, tgt, _ = gc(batch(clean).to(dev)); cam_d, tgt_d, _ = gc(batch(dmg).to(dev))
fig, ax = plt.subplots(2, len(idx), figsize=(4 * len(idx), 5.5))
for j in range(len(idx)):
    ax[0, j].imshow(overlay(clean[j], cam_c[j])); ax[0, j].set_title(f'true {PHASES[sample.phase[idx[j]]][:14]}\\npred {PHASES[tgt[j]][:14]}', fontsize=9)
    ax[1, j].imshow(overlay(dmg[j], cam_d[j])); ax[1, j].set_title(f'damaged: pred {PHASES[tgt_d[j]][:14]}', fontsize=9)
for a in ax.flat: a.axis('off')
plt.tight_layout(); plt.savefig(f'{OUT}/gradcam_clean_vs_conceal.png', dpi=110); plt.show()
print('randomisation check:', randomisation_check(net.cpu(), batch(clean))); net.to(dev)
"""),
    md("""
## 3. Representation drift: where inside the network does damage arrive?
For each damage type and severity: linear CKA between clean and damaged activations of the same 400 frames, per layer. Also prediction flips, confidence change and attention shift.
"""),
    code("""
from src.interpret.representations import layer_activations, cka_drift
def acts(images, bs=50):
    parts = [layer_activations(net, batch(images[i:i + bs]).to(dev)) for i in range(0, len(images), bs)]
    return {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
@torch.no_grad()
def probs(images, bs=50):
    return np.concatenate([net(batch(images[i:i + bs]).to(dev))['phase_logits'].softmax(-1).cpu().numpy() for i in range(0, len(images), bs)])
A0, P0 = acts(imgs), probs(imgs)
res = []
for kind in degrade.KINDS:
    for sev in range(1, 5):
        D = [degrade.apply(im, kind, sev, pv, seed=i) for i, (im, pv) in enumerate(zip(imgs, prevs))]
        A, P = acts(D), probs(D)
        row = {'kind': kind, 'severity': sev, 'psnr': degrade.psnr_pooled(imgs, D),
               'flip_rate': float(np.mean(P.argmax(1) != P0.argmax(1))), 'conf_change': float(np.mean(P.max(1) - P0.max(1))),
               'acc': float(np.mean(P.argmax(1) == sample.phase.values))}
        row.update({f'cka_{k}': v for k, v in cka_drift(A0, A).items()})
        res.append(row); print(kind, sev, {k: round(v, 3) for k, v in row.items() if k not in ('kind', 'severity')})
drift = pd.DataFrame(res); drift.to_csv(f'{OUT}/cka_drift.csv', index=False)
print('clean accuracy on the sample:', float(np.mean(P0.argmax(1) == sample.phase.values)))
layers = ['layer1', 'layer2', 'layer3', 'layer4', 'pool']
fig, ax = plt.subplots(1, 4, figsize=(18, 3.8), sharey=True)
for a, kind in zip(ax, degrade.KINDS):
    d = drift[drift.kind == kind]
    for _, r in d.iterrows(): a.plot(layers, [r[f'cka_{l}'] for l in layers], 'o-', label=f"sev {r.severity}")
    a.set_title(kind); a.set_ylim(0, 1.02)
ax[0].set_ylabel('CKA(clean, damaged)'); ax[-1].legend(); plt.savefig(f'{OUT}/cka_drift.png', dpi=110); plt.show()
"""),
    md("""
## 4. Probes: what can be read from each layer?
(a) phase, (b) *is this frame damaged?* (clean vs concealment severity 2; half the frames damaged). Procedure-grouped CV; the control task permutes labels within each video. Report selectivity = score − control.
"""),
    code("""
from src.interpret.representations import probe
groups = sample.vid.values
rng = np.random.default_rng(0); is_dmg = (rng.random(len(imgs)) < 0.5).astype(int)
mixed = [degrade.apply(im, 'conceal', 2, pv, seed=i) if d else im for i, (im, pv, d) in enumerate(zip(imgs, prevs, is_dmg))]
AM = acts(mixed)
pr = []
for l in layers:
    pr.append({'layer': l, 'target': 'phase', **probe(A0[l], sample.phase.values, groups)})
    pr.append({'layer': l, 'target': 'damaged', **probe(AM[l], is_dmg, groups)})
probes = pd.DataFrame(pr); probes.to_csv(f'{OUT}/probes.csv', index=False); probes
"""),
    md("""
## 5. The temporal model: freezes and effective receptive field on real features
A 30 s and a 120 s freeze injected 60 s into the longest phase of each validation video.
"""),
    code("""
from src.models.train_tcn import load
from src.interpret.temporal import freeze_response, effective_receptive_field, lag_quantile
from src.data.datasets import FeatureSequenceDataset
tcn = load(TCN_CKPT); va = FeatureSequenceDataset(FEAT, FRAMES, range(33, 41))
rows = []
for it in va:
    y = it['phase']; st = np.r_[0, np.flatnonzero(np.diff(y)) + 1]; ln = np.diff(np.r_[st, len(y)])
    t0 = int(st[ln.argmax()] + 60)
    for L in (30, 120):
        if t0 + L + 1 >= len(y): continue   # freeze must end inside the video
        for s, r in enumerate(freeze_response(tcn, it['features'], t0, L)['stages']): rows.append({'vid': it['vid'], 'freeze_s': L, 'stage': s + 1, **r})
fr = pd.DataFrame(rows); fr.to_csv(f'{OUT}/freeze_response.csv', index=False)
print(fr.groupby(['freeze_s', 'stage'])[['mean_tv_during', 'pred_changed_frac_during', 'recovery_s']].mean())
erf = effective_receptive_field(tcn, va[0]['features'])
print('theoretical RF', tcn.receptive_field(), 's; 50% / 90% of gradient mass within', lag_quantile(erf, .5), '/', lag_quantile(erf, .9), 's')
plt.plot(np.cumsum(erf)); plt.xlabel('lag (s)'); plt.ylabel('cumulative gradient share'); plt.savefig(f'{OUT}/erf.png', dpi=110); plt.show()
"""),
    md("""
## What to write in the decision log
- Which layer first shows large CKA drift for each damage type, and whether `pool` (what M3 sees) drifts more or less than layer4.
- Which damage type flips the most predictions *per dB of PSNR lost*. Is PSNR a good predictor of harm? (This is RQ3's question in miniature.)
- Whether the damage probe works from the pooled feature. If it does, a monitor reading internal features could detect damage without looking at network telemetry: an important baseline for RQ1.
- The freeze response on real features versus the synthetic demo.
"""),
]


M6 = [
    md("""
# M6 — Robustness fine-tuning (exploratory) on a Colab T4

Explainer: `docs/modules/M6-robustness.md`. **Exploratory:** the robust models are *not* the model of the pre-registered study, and everything here uses validation videos 33–40 only.

Starts from the M2 backbone and fine-tunes it twice: (A) damage augmentation only, (B) damage augmentation + consistency loss. Then scores the M2 model, A and B on the same grid of damage types and severities.
"""),
    code("""
!nvidia-smi --query-gpu=name,memory.total --format=csv
from google.colab import drive
drive.mount('/content/drive')
import os, sys, json
RSV = '/content/drive/MyDrive/rsv'; RUN = 'r50_run1'; FRAMES = '/content/frames'
M2_BEST = f'{RSV}/m2/{RUN}/best.pt'; OUT = f'{RSV}/m6'; os.makedirs(OUT, exist_ok=True)
!rm -rf /content/rsv && git clone -q -b p2-modelling-track https://github.com/Engr-Daniel/reliable-surgical-vision.git /content/rsv
sys.path.insert(0, '/content/rsv'); os.chdir('/content/rsv')
!mkdir -p $FRAMES && rsync -a $RSV/frames/ $FRAMES/
"""),
    md("""
## 1. Look at the training views
Clean and damaged views of the same frames, with identical crop and colour augmentation: the only difference is the damage.
"""),
    code("""
import numpy as np, torch, matplotlib.pyplot as plt, pandas as pd
from src.models.robust import DamageFrameDataset
from src.models.transforms import denormalise
ds = DamageFrameDataset(FRAMES, list(range(1, 33)), (224, 400), paired=True)
fig, ax = plt.subplots(2, 4, figsize=(20, 6))
for j, i in enumerate(np.random.default_rng(1).choice(len(ds), 4, replace=False)):
    it = ds[int(i)]
    ax[0, j].imshow(denormalise(it['image'])); ax[0, j].set_title('clean view')
    ax[1, j].imshow(denormalise(it['image_damaged'])); ax[1, j].set_title(f"damaged view (severity {it['severity']})")
for a in ax.flat: a.axis('off')
plt.show()
"""),
    md("""
## 2. Fine-tune: (A) augmentation only, (B) augmentation + consistency
Both: 4 epochs from the M2 weights, trunk LR 3e-5, short warm-up, resumable as in M2. Model B sees every frame twice (clean and damaged), so it uses batches of 32 pairs (64 images) and its epochs take about twice as long.
"""),
    code("""
from src.models.train_backbone import Config, Trainer
common = dict(init_from=M2_BEST, epochs=4, lr=3e-5, warmup_steps=200, patience=4, num_workers=2)
runs = {'A_augment': Config(**common, damage_p=0.5),
        'B_augment_consistency': Config(**common, damage_p=0.5, consistency_weight=1.0, batch_size=32)}
for name, cfg in runs.items():
    tr = Trainer(cfg, FRAMES, f'{OUT}/{name}')
    print(name, 'resumed' if tr.try_resume() else 'fresh start')
    tr.fit(log_every=200)
"""),
    md("""
## 3. Score all three models on the damage grid (validation videos 33–40)
400 frames (50 per video), each damage type at severities 1–4, plus clean.
"""),
    code("""
from src.models.backbone import PhaseToolNet
from src.evaluation.robustness import evaluate_grid, compare
def load(path):
    ck = torch.load(path, map_location='cpu', weights_only=False)
    m = PhaseToolNet(ck['config']['arch'], pretrained=False); m.load_state_dict(ck['model']); return m
models = {'M2 (clean-trained)': load(M2_BEST), 'A augment': load(f'{OUT}/A_augment/best.pt'),
          'B augment+consistency': load(f'{OUT}/B_augment_consistency/best.pt')}
grid = evaluate_grid(models, FRAMES, list(range(33, 41)))
grid.to_csv(f'{OUT}/robustness_grid.csv', index=False)
grid[grid.kind == 'clean']
"""),
    code("""
fig, ax = plt.subplots(2, 4, figsize=(20, 8), sharex=True)
for j, kind in enumerate(['jpeg', 'blur', 'conceal', 'noise']):
    for name in models:
        g = grid[(grid.model == name) & ((grid.kind == kind) | (grid.kind == 'clean'))].sort_values('severity')
        ax[0, j].plot(g.severity, g.accuracy, 'o-', label=name)
        ax[1, j].plot(g.severity, g.overconfidence, 'o-', label=name)
    ax[0, j].set_title(kind + (' (not a training damage: transfer test)' if kind == 'noise' else ''))
    ax[1, j].axhline(0, color='grey', lw=0.8); ax[1, j].set_xlabel('severity')
ax[0, 0].set_ylabel('accuracy'); ax[1, 0].set_ylabel('overconfidence (conf - acc)'); ax[0, 0].legend()
plt.tight_layout(); plt.savefig(f'{OUT}/robustness_curves.png', dpi=110); plt.show()
for other in ['A augment', 'B augment+consistency']:
    print(other, 'minus M2'); print(compare(grid, 'M2 (clean-trained)', other))
"""),
    md("""
## What to write in the decision log
- **Clean cost:** change in clean accuracy, macro-F1 and ECE of A and B versus M2.
- **Damaged gain:** change at severity 3–4 for each damage type. Is the gain larger than the clean cost?
- **Calibration under damage:** does consistency (B) reduce overconfidence more than augmentation alone (A)?
- **Transfer:** noise was never a training damage. Did robustness transfer to it?
- **For the study:** none of these models replaces the pre-registered one. If B is clearly better, it is a candidate for a *future*, separately pre-registered study.
"""),
]


def main():
    for name, cells in [("M1_prepare_cholec80.ipynb", M1), ("M2_train_backbone.ipynb", M2),
                        ("M5_inside_the_black_box.ipynb", M5),
                        ("M6_robustness.ipynb", M6)]:
        path = os.path.join(HERE, name)
        with open(path, "w") as fh:
            json.dump(notebook(cells), fh, indent=1)
        print("wrote", path)


if __name__ == "__main__":
    main()
