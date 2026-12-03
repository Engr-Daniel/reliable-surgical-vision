# M4: Tuning and Optimisation

**Goal:** make the models as good as the data allows *without fooling ourselves*, then make them fast enough to run live, and check what speed costs in accuracy and in the reliability of their probabilities.

**Code:** `src/tuning/optuna_tcn.py`, `src/tuning/ablations.py`, `src/deploy/onnx_export.py`, `src/deploy/quantize.py`, `src/deploy/benchmark.py`
**Tests:** `tests/test_m4.py` (6 tests, CPU, ~20 s)
**Result so far:** `experiments/m4-latency/` (latency on the sandbox CPU)
**Runs on:** your computer (tuning, ablations, ONNX, INT8, latency). Colab only for the cross-fitted backbones (§8).
**Extra packages:** `pip install optuna onnx onnxruntime` (listed in `requirements-ml.txt`)

---

## 1. The one rule
**Data used to choose something cannot also be used to report how good the choice is.** Every hyperparameter, every ablation decision and every early stop is a choice. If you try 100 configurations on videos 33–40 and report the best score on 33–40, part of that score is luck: you picked the configuration that happened to suit those 8 videos. This is the *winner's curse*, and it is the most common way tuning inflates published numbers.

## 2. The tuning protocol (`optuna_tcn.py`)
1. **Search on videos 1–32 only**, scoring each configuration by **inner 4-fold cross-validation**: train on 24 videos, validate on the other 8, rotate four times, average. Folds are by procedure, never by frame.
2. **Refit** the best configuration once on 1–32 with early stopping on 33–40.
3. **Report** its 33–40 score as the held-out estimate. The search never saw these videos, so the estimate is honest, apart from early stopping, which picks one epoch rather than one of hundreds of configurations.
4. Test videos 41–80 are never used.

**A caveat you must state:** the features of videos 1–32 come from a backbone trained on them (M2 §11), so inside the search every fold sees "too good" features. The search may favour configurations that trust stage-1 features too much. §8 measures this.

### How Optuna searches
- **TPE sampler.** After 10 random start-up trials, it models which regions of the search space produced good scores and samples more from those. It typically needs far fewer trials than a grid. The seed is fixed, so the search is reproducible.
- **Log scales** for learning rate and weight decay: the difference between 1e-4 and 2e-4 matters as much as between 1e-3 and 2e-3.
- **Median pruning.** After each inner fold, a trial reports its running mean. If it is below the median of earlier trials at the same fold, it is stopped. Bad configurations cost one fold instead of four.
- **Resumable.** The study lives in `study.db` (SQLite). Run the same command again after an interruption and it continues; finished trials are not repeated (tested).
- **Parameter importance** (fANOVA) at the end says which hyperparameters actually mattered. Often only 2–3 do, which tells you where to spend effort next time.

The search space (`SEARCH_SPACE_DOC`): stages 1–4, layers 6–11 (receptive field 127–4,095 s per stage), channels 32/64/128, dropout, input dropout, learning rate, weight decay and the smoothing weight λ.

```bash
python -m src.tuning.optuna_tcn --features features/r50_run1 --frames frames --out runs/m4/optuna --trials 40
```
On a laptop, expect a few minutes per trial (4 folds × up to 60 epochs on 24 videos). 40 trials is an overnight run. Pruning shortens it.

## 3. Ablations (`ablations.py`)
Tuning finds a good configuration; ablations explain *why* it is good. Each variant changes **one** thing relative to the reference (1, 3 or 4 stages; 6 or 10 layers; no smoothing loss; no class weighting; input dropout) and is trained with **3 seeds**.

How to read `ablations_summary.csv`:
- `*_mean` and `*_std` are across seeds. If a difference is smaller than the seed-to-seed spread, it is not a finding.
- `delta_macro_f1_vs_ref` is **paired by seed**: the same seed gives the same initialisation stream and video order in both variants, so pairing removes part of the noise.
- Eight validation videos is a small sample. Before claiming an effect matters, put a procedure-level bootstrap interval on it (`src/evaluation/bootstrap.py`, the same procedure as the pre-registered analysis).

```bash
python -m src.tuning.ablations --features features/r50_run1 --frames frames --out runs/m4/ablations --seeds 3
```

## 4. ONNX: one portable graph (`onnx_export.py`)
PyTorch runs your model through Python, one operation at a time. ONNX exports the model as a static graph that a runtime (ONNX Runtime here) can optimise as a whole: it fuses convolution + BatchNorm + ReLU into one kernel, plans memory once, and runs without Python overhead. The same file also runs in C++, C#, on mobile or on an edge device, which is how a model would ship in an operating-room system.

**Exporting a streaming model.** ONNX graphs have no hidden state, so the per-layer history buffers of `StreamingMSTCN` become explicit inputs and outputs: `(feat, buf_0 … buf_n) → (logits, new_buf_0 … new_buf_n)`. The caller feeds the new buffers back in at the next second. This is the standard pattern for deploying any streaming model through ONNX.

**Always verify an export numerically.** `test_onnx_tcn_step_matches_pytorch` runs 60 seconds through the ONNX step and compares with the offline PyTorch output (≤ 1e-4). `test_backbone_export_and_int8` checks the backbone export, including a batch size different from the one used at export time.

## 5. INT8 quantisation (`quantize.py`)
Quantisation stores numbers as 8-bit integers instead of 32-bit floats: `x ≈ scale · (q − zero_point)`. Four times smaller, and integer arithmetic is faster on CPUs that have integer dot-product instructions.

- **Weights** are quantised **per output channel**: each filter gets its own scale, because filter magnitudes differ a lot. One scale for a whole layer would crush the small filters to a few integer levels.
- **Activations** depend on the input, so their ranges are measured by running a **calibration set** of real frames through the model (*static* quantisation). We use 256 frames from **training videos only**; calibrating on validation frames would leak them into the model.
- **QDQ format:** the graph keeps explicit Quantize/DeQuantize nodes, and ONNX Runtime replaces the patterns with integer kernels.
- **MinMax calibration** is the simplest choice; one extreme activation stretches the range and wastes precision for everything else. Percentile or entropy calibration are the usual fixes (Your turn 5).

### Judge quantisation on probabilities, not only accuracy
The study does not only use the predicted phase. The monitor (RQ1) reads confidence features, and conformal prediction (RQ2) builds prediction sets from the probabilities. Quantisation can keep top-1 accuracy while shifting confidence, which silently changes both. `compare()` therefore reports, on the same frames:
- accuracy FP32 vs INT8, and **top-1 agreement** between them;
- **ECE and NLL** before and after (calibration);
- mean and maximum shift in the probabilities.

**Consequence for deployment:** conformal thresholds calibrated on the FP32 model are not guaranteed for the INT8 model. If the deployed model is INT8, calibrate on INT8 outputs.

## 6. Latency against the real-time budget (`benchmark.py`)
A live system needs every frame on time, not frames on time *on average*. So we report the latency distribution after warm-up (p50, **p95**, p99) at batch size 1 with a fixed number of threads, and compare p95 with the budget.

Measured on the development sandbox (Intel Xeon 2.3 GHz, 2 threads; `experiments/m4-latency/`):

| Path (one 224 × 400 frame) | p50 ms | p95 ms |
|---|---|---|
| ResNet-50, PyTorch FP32 | 100.8 | 127.3 |
| ResNet-50, ONNX Runtime FP32 | 62.3 | 68.2 |
| ResNet-50, ONNX Runtime INT8 | 22.6 | 29.0 |
| Causal MS-TCN step, PyTorch | 1.2 | 1.7 |
| Causal MS-TCN step, ONNX Runtime | 0.19 | 0.28 |

- The backbone is the cost. The temporal model is negligible in every form.
- ONNX Runtime alone gives about 1.6× at FP32; INT8 about another 2.8×. The model file shrinks from 94 MB to 24 MB.
- The best path (29 ms p95) fits the 1 fps budget (1,000 ms) with a wide margin, and even a 25 fps budget (40 ms). At 1 fps, the model could therefore run comfortably on an ordinary CPU, without a GPU.
- **These are one machine's numbers.** The INT8 speed-up depends on the CPU's integer instructions (AVX-512 VNNI / AVX-VNNI), and can be much smaller elsewhere. Run the benchmark on your own machine (Your turn 3).

## 7. What tuning does *not* change
The pre-registered study fixes the model before the test set is touched. M4 produces a frozen configuration and a decision about the deployed precision (FP32 or INT8). Both must be recorded in the pre-registration amendment log *before* any analysis of videos 41–80. Results that depend on looking at test data are exploratory, and labelled so.

## 8. How much do in-sample features cost? (Colab)
Two-stage training trains the temporal model on features the backbone has already seen. To measure the cost, build **cross-fitted** features for videos 1–32: train 4 backbones, each on 24 of the 32 videos, and export features only for the 8 it did not see. Every training video then has features from a backbone that never saw it, as test videos will.

On Colab, in the M2 notebook after steps 1–6 have run once, so that `Trainer`, `Config` and `PhaseToolNet` are imported (about 4× the M2 GPU time; use `epochs=6` to keep it within a session or two):
```python
from src.tuning.optuna_tcn import inner_folds
from src.models.export_features import export
folds = inner_folds(range(1, 33), 4)
for i, held in enumerate(folds):
    trn = [v for f in folds if f is not held for v in f]
    tr = Trainer(Config(train_vids=trn, val_vids=list(range(33, 41)), epochs=6), FRAMES, f'{RSV}/m2/crossfit{i}')
    tr.try_resume(); tr.fit(log_every=200)
    best = torch.load(f'{RSV}/m2/crossfit{i}/best.pt', map_location='cpu', weights_only=False)
    m = PhaseToolNet('resnet50', pretrained=False); m.load_state_dict(best['model'])
    export(m, FRAMES, held, f'{RSV}/features/crossfit')
# videos 33-40: copy from the main run (out-of-sample for every backbone)
```
Then train the TCN on `features/crossfit` and on the normal features, and compare on 33–40.

## 9. Questions to check your understanding
1. You tune 200 configurations on videos 33–40 and report the best: 91 %. Your colleague refits the same configuration and gets 88 % on new videos. Who made a mistake, and what is the effect called?
2. Why is the learning rate searched on a log scale?
3. An ablation shows "no smoothing loss" at −0.4 macro-F1 points, with a seed SD of 0.9. What do you conclude?
4. Why must the calibration set for INT8 come from training videos?
5. INT8 keeps top-1 accuracy within 0.2 %, but ECE doubles. Why does that matter for this project specifically?
6. Why report p95 latency rather than the mean?
7. Why does the ONNX streaming model need the buffers as inputs and outputs?

<details><summary>Answers</summary>

1. The first: the 91 % includes selection luck on the 8 videos used for choosing (winner's curse / selection bias). Tuning and reporting need different data.
2. Its effect is multiplicative: halving or doubling matters about equally at any scale, so a log scale spreads trials evenly over what matters.
3. Nothing: the difference is well inside seed noise. Either run more seeds or call it "no detectable effect".
4. Calibration fits the activation ranges to the data. Using validation or test frames would tune part of the model on them, which is leakage.
5. RQ1's monitor reads confidence, and RQ2's conformal sets are built from probabilities. A model with the same accuracy but different calibration changes both the monitor's inputs and the conformal coverage.
6. Frames arrive continuously: if 1 in 20 frames is late, the display stalls every 20 seconds, even if the mean is fine. The budget has to hold for nearly every frame.
7. ONNX graphs are stateless functions. The history the model needs must be passed in explicitly and returned, so the caller carries the state between calls.
</details>

## 10. Your turn
Record results in the [decision log](decision-log.md).

1. **(No data)** Run `pytest tests/test_m4.py -v` and read `test_optuna_study_resumes_and_refits`. Kill a real search half-way (Ctrl-C) and restart it: check in `trials.csv` that nothing was repeated.
2. **(Real data)** Run the Optuna search (40 trials) and the ablations (3 seeds). Which 2–3 hyperparameters matter most? Does the tuned configuration beat the M3 default on 33–40 by more than the seed spread?
3. **(No data)** Run `python -m src.deploy.benchmark --threads 2` and then `--threads 4` on your own computer. How do your numbers compare with the sandbox table? What does your CPU's INT8 speed-up suggest about its integer instructions?
4. **(Real data)** Quantise your trained backbone with a `FrameCalibrationReader` on training videos and run `compare` on 33–40. Report accuracy, top-1 agreement, ECE and NLL before and after. Would you deploy INT8?
5. **(Real data)** Repeat exercise 4 with `quantize_backbone(..., method='percentile')`. Did ECE or agreement improve?
6. **(Colab, real data)** Do §8. How much lower is the TCN's validation macro-F1 with in-sample features than with cross-fitted ones, or is it higher? Which should the final model use?
