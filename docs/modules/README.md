# Modelling Track — Modules

The pre-registered study needs trained online phase-recognition models, features from inside them, and evidence about how they fail. This track builds those, one module at a time. Each module also demonstrates a core AI-engineering skill, and each comes with:

- **code** in `src/` with tests that run on a CPU in seconds (synthetic data, no clinical data needed);
- a **Colab notebook** in `notebooks/` when a GPU is needed;
- an **explainer** here: what was built, why each design choice was made, what to look at in the results, and questions to check your understanding;
- **"Your turn" exercises**, small changes you make yourself and record in the [decision log](decision-log.md).

## Compute plan (free tier)
| Where | What runs there | Why |
|---|---|---|
| **Your computer (CPU)** | M1 frame extraction · M3 temporal model training · M4 tuning of the temporal model, CPU latency and INT8 benchmarks · M5 analyses on saved features | Needs no GPU once per-frame features exist. No session limits |
| **Colab free (T4 GPU)** | M2 backbone fine-tuning and feature extraction · Grad-CAM in M5 | The only GPU-heavy steps. All runs checkpoint to Drive and resume after disconnects |
| Kaggle notebooks (backup) | Same as Colab | Weekly GPU quota, more predictable than Colab free |

The key design decision is to **train in two stages**. Stage 1 fine-tunes an image backbone on single frames (GPU), then saves one 2048-number feature vector per second of video, about 0.75 GB for all of Cholec80 in float16. Stage 2 trains the causal temporal model on those features, which runs comfortably on a CPU. This is how TeCNO itself is trained. It also makes the whole temporal side of the project (training, tuning, ablations, analysis) runnable on your own machine.

## Modules
| # | Module | Builds | Demonstrates | Needs | Status |
|---|---|---|---|---|---|
| M0 | Foundations | Environments, repo layout, testing on synthetic data, resumable Colab pattern | Reproducible ML engineering | — | **Done** |
| M1 | [Video data engineering](M1-video-data-engineering.md) | Frame-accurate 1-fps extraction, label alignment, FramePack storage, datasets, dataset card | Working with video at scale; data integrity; leakage control | CPU | **Code done**; runs when Cholec80 arrives |
| M2 | [Image backbone (stage 1)](M2-image-backbone.md) | ResNet-50 fine-tuning (phase + tool multi-task), mixed precision, class balancing, augmentation, early stopping, exact resume; feature export | Transfer learning; GPU training under constraints | Colab T4 | **Code done**; runs when Cholec80 arrives |
| M3 | [Causal temporal model (stage 2)](M3-causal-temporal-model.md) | Own causal multi-stage TCN (TeCNO-style), written from scratch; reproduce published Cholec80 numbers | Sequence modelling; reading and re-implementing papers | CPU | **Code done**; streaming inference; reproduction when data arrives |
| M4 | [Tuning and optimisation](M4-tuning-and-optimisation.md) | Optuna scored by inner CV on videos 1–32 (33–40 held out); ablations (receptive field, stages, loss); ONNX export; INT8 quantisation; latency against a real-time budget; does quantisation hurt calibration? | Hyperparameter search; deployment optimisation | CPU (+ Colab) | **Code done**; latency measured; tuning when data arrives |
| M5 | [Inside the black box](M5-inside-the-black-box.md) | Grad-CAM on clean vs network-damaged frames; layer-wise representation drift (CKA); linear probes; how a frozen frame propagates through dilated temporal layers | Interpretability; mechanistic analysis (feeds RQ3) | CPU + Colab | **Code done**; synthetic demo; notebook for real data |
| M6 | [Robustness (exploratory)](M6-robustness.md) | Fine-tuning from M2 with damage augmentation, and with an AugMix-style consistency loss over paired clean/damaged views; robustness grid with calibration under damage | Robust training; honest reporting of trade-offs | Colab | **Code done**; runs when data arrives |

## Running order when Cholec80 arrives
All code is written and tested on synthetic data. With the dataset, the track runs in this order (GPU times are estimates; the notebooks measure them):

| Step | Where | What | Output |
|---|---|---|---|
| 1 | Your computer or Colab | M1: extract FramePacks, dataset card | `frames/` (~4 GB) on Drive |
| 2 | Colab T4 (~1–2 h) | M2: sanity checks, AMP benchmark, train backbone, export features | `m2/<run>/best.pt`, `features/<run>/` (~0.75 GB) |
| 3 | Your computer | M3: train temporal model (default and TeCNO preset, 3 seeds) | `m3/…/best.pt`, predictions for 1–40 |
| 4 | Your computer | M4: Optuna search, ablations, ONNX + INT8 check, latency | frozen configuration + deployed precision |
| 5 | Colab (optional, ~4× step 2) | M4 §8: cross-fitted backbones | cost of in-sample features |
| 6 | Colab or your computer | M5: interpretability on 33–40 | CKA, probes, Grad-CAM, freeze response |
| 7 | Colab T4 | M6: robustness fine-tuning (exploratory) | robustness grid |
| 8 | — | Record frozen choices in the pre-registration amendment log | then, and only then, the test set |

## Rules that keep the science clean
- Tuning, early stopping and every design choice use **Cholec80 videos 1–40 only** (train 1–32, validation 33–40). Test videos 41–80 are touched once, by the pre-registered analysis.
- Exploratory work (M5, M6) is labelled exploratory. It never feeds back into pre-registered choices without an amendment.
- Every number in a README or report traces back to a script and a saved artefact.
