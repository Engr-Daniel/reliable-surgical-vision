# M1 — Video Data Engineering

**Goal:** turn 80 surgical videos (25 fps) plus their annotation files into a training-ready dataset that is **frame-accurate, compact, resumable to build, and leak-free**, and produce a dataset card describing it.

**Code:** `src/data/` · **Tests:** `tests/test_data.py` (13 tests, ~10 s, synthetic data) · **Notebook:** `notebooks/M1_prepare_cholec80.ipynb`

---

## 1. What Cholec80 actually is
- 80 laparoscopic cholecystectomy videos from 13 surgeons, recorded at **25 frames per second**, mostly 854×480.
- **Phase annotation:** one row *per video frame* (`Frame  Phase`) with one of 7 phases: Preparation → Calot triangle dissection → Clipping & cutting → Gallbladder dissection → Gallbladder packaging → Cleaning & coagulation → Gallbladder retraction.
- **Tool annotation:** one row *per second* (every 25th frame) with 7 binary tool-presence flags.
- At 1 frame per second the whole dataset is about **184,500 images**. That's the scale we design for.

## 2. Why sample 1 frame per second?
Phases last minutes; consecutive frames 40 ms apart are near-duplicates. Training on all 25 fps adds 25× the compute and data for almost no new information, and makes the training set *look* bigger than it is (highly correlated samples). 1 fps is also the convention in the phase-recognition literature (TeCNO, Trans-SVNet, LoViT), so our numbers are comparable with published ones.

*But note:* the **network experiments still stream full 25 fps video**. Sampling happens *after* the network, at the model's input. The 1-fps sampling is a modelling choice, not a reduction of what the network sees.

## 3. The most important design decision: align by frame number, not by time
The naive way to get 1 fps is `ffmpeg -vf fps=1`. That filter picks frames by **timestamp**, rounding to the nearest frame. Depending on the container's start time and rounding, the frame it returns for "second 7" might be frame 174 or 176 instead of 175. That's a silent off-by-a-few error between image and label. Near phase boundaries it gives the model a wrong label, and nothing crashes.

**Measured, not assumed:** on a clean 25-fps synthetic video, `-vf fps=1` returned frames **12, 37, 62, 87, …**, half a second away from the annotated frames 0, 25, 50, 75. Every training image would carry the label of a frame 12 frames earlier. `test_fps_filter_would_misalign_labels` keeps this documented.

We instead select frames by **frame number**: `select=not(mod(n,25))` keeps decoded frames n = 0, 25, 50, …. These are exactly the frames the tool annotations refer to, and the phase label is looked up at the same n. The rule in code (`cholec80.py`) is that *labels attach to frames by frame number, never by timestamp arithmetic*.

**How we know it works:** the synthetic test videos have each frame's number burned into the pixels as a barcode. `test_extraction_alignment_by_barcode` decodes every stored frame, reads the barcode, and checks it equals the label row's frame number (= 25·t). That tests alignment directly instead of trusting it.

## 4. When the video and the annotation disagree
Real datasets are messy. An annotation file can list a few more or fewer frames than the decoder actually returns, because of container quirks or trimming. `sample_labels` keeps only frames present in both, and `extract.py` records the difference in each video's manifest (`annotation_minus_video_frames`). We never pad or stretch labels to fit. The dataset card lists every video with a mismatch, so it is visible rather than hidden. (A test covers a video whose annotation is 7 frames longer than its video.)

## 5. Storage: why FramePack instead of 184,000 JPEG files
Colab loses everything on disconnect, so data must live on Google Drive. Drive is a network file system: opening a file costs a network round trip. 184,000 small files means very slow copying and slow training input, the classic "GPU waiting for data" problem.

`FramePack` (`framepack.py`) stores each video as **two files**: one with all the JPEG bytes back to back, and an index of byte offsets. Reading frame *t* is one seek plus one read. The whole dataset becomes ~160 files that copy to the Colab machine's fast local disk in seconds. Details that matter:
- **atomic writes:** the pack is written to `.tmp` and renamed only when complete, so a disconnect never leaves a half-written file that later looks valid;
- **lazy file handles:** the reader opens the file on first use, and `__getstate__` drops open handles, so it is safe with PyTorch's multi-process `DataLoader` (open file handles cannot be shared across forked workers).

Frames are stored at 448×252 (Cholec80's 16:9 aspect kept), JPEG quality 90: about 20 KB each, **≈ 4 GB in total**, which fits the free 15 GB Drive.

## 6. Resumability
`extract_video` writes a manifest per video and skips any video whose manifest and pack already validate (frame count matches). If Colab disconnects at video 37, re-running the same cell continues from video 37. The same pattern (check what's done, do the rest, write atomically) is used for training checkpoints in M2.

## 7. Datasets for the two training stages
- `FrameDataset`: single frames + phase + 7 tool labels, for fine-tuning the image backbone (M2).
- `FeatureSequenceDataset`: a whole procedure as a (T × 2048) feature matrix, for the temporal model (M3).
- Splits are lists of **procedures**, and `make_splits` refuses any overlap. Frames from one surgery must never appear in both training and evaluation: neighbouring frames are nearly identical, so frame-level splitting would massively inflate accuracy. This is the most common leakage bug in surgical video papers.

## 8. Class imbalance
Phases have very different lengths: Calot triangle dissection and gallbladder dissection dominate, while clipping & cutting is short. A model trained naïvely can score high accuracy while almost never predicting the short phases. `phase_class_weights` computes **median-frequency balancing** (w_c = median frequency / frequency of c), which TeCNO uses. Rare phases get proportionally more weight in the loss. The dataset card reports the phase shares per split so you can see the imbalance before training.

## 9. The dataset card
`python -m src.data.stats --frames <dir> --out docs/dataset-card` produces:
- videos, sampled frames, duration (mean/min/max);
- phase share per split (imbalance);
- median segment duration per phase, and segments per video;
- the phase **transition matrix**, including how many transitions are *not* the canonical next phase (Cholec80 procedures sometimes go back and forth);
- tool presence rates;
- annotation/video length mismatches.

---

## Check your understanding
<details><summary>1. Why is <code>fps=1</code> in ffmpeg risky for this dataset, and what do we do instead?</summary>
It samples by timestamp with rounding, so the chosen frame can be a few frames away from the one the annotation refers to, a silent label shift near boundaries. We select by decoded frame number (<code>select=not(mod(n,25))</code>) and attach labels by the same frame number.</details>

<details><summary>2. If you split Cholec80 randomly by frame instead of by procedure, what happens to validation accuracy, and why?</summary>
It rises artificially. Frames one second apart in the same surgery look almost identical, so the model has effectively seen the validation frames. The score measures memorisation, not generalisation to a new surgery.</details>

<details><summary>3. Why store frames as FramePacks on Drive rather than as individual JPEGs?</summary>
Drive is a network file system; per-file overhead dominates with ~184k small files. Two files per video give fast bulk copies and random access, and they make atomic, resumable writes easy.</details>

<details><summary>4. What does median-frequency balancing do to the loss, and what can go wrong?</summary>
It scales each class's loss by median frequency divided by class frequency, so rare phases count more. It can over-weight very rare classes and make training noisier or over-predict them. In M4 we'll compare it with focal loss on the validation videos.</details>

<details><summary>5. The network experiments stream 25 fps, but the model sees 1 fps. Is that a contradiction?</summary>
No. The network and decoder operate on the full stream, so freezes and stale content arise at 25 fps. The model then samples one displayed frame per second, so it can land on a frozen or concealed frame, which is exactly what RQ3 studies.</details>

## Your turn
1. Run `python -m pytest -q tests/test_data.py` on your own computer. Then deliberately break alignment: in `extract.py` replace `select=not(mod(n\,{step}))` with `fps=1`. Which test fails, and what barcode values does its message show? Revert, and write in the decision log why a 12-frame shift matters most near phase boundaries.
2. When Cholec80 arrives, open `docs/dataset-card/dataset-card.json`. Which phase is rarest in the training split, and how many non-canonical transitions are there? Record both in the decision log; you'll need them in M2.
3. In a short paragraph of your own words: why do we keep the annotation/video length mismatch instead of padding labels?
