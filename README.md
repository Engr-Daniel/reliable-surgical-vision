# Reliable Surgical Vision

**Reliable Visual Inference Under Distribution Shift for Robot-Assisted and Tele-Robotic Surgery**

When surgical video crosses a network to reach a remote surgeon (or an AI model), it can arrive compressed, frozen, late or damaged. This programme studies how computer-vision models used in robot-assisted and tele-robotic surgery can **stay reliable, or know when to step back**, when the conditions they see at deployment differ from those they were trained on.

> **Core question:** How can computer-vision systems used in robot-assisted and tele-robotic surgery maintain reliable inference, or safely abstain, when deployment conditions differ from those encountered during development?

| | |
|---|---|
| **Status** | Phase 0 complete (M0). Phase 1 deliverables complete: gap validated, study pre-registered and specified (M1 pending author sign-off). Phase 2 next. |
| **Evidence base** | 179 coded sources across surgical CV, datasets, distribution shift, reliable inference, telesurgery networking and adjacent fields |
| **Primary question** | Does network-side information improve failure detection for surgical AI beyond what is visible in the received video? |
| **Experiments** | No clinical data yet. The study is [pre-registered](research/integrated-study/preregistration.md); the media pipeline is built and [validated on synthetic video](experiments/pilots/pipeline-synthetic/), and the complete pre-registered analysis has been [dry-run on simulated data](experiments/dry-run/) (planted effect found, null stays null, 0/20 false positives). |

---

## The research question in one picture

![Pipeline of the primary research question](figures/fig1-research-question.svg)

An online surgical **phase-recognition** model watches video that has passed through a real encoder, an emulated network and a decoder. A **reliability monitor** decides, frame by frame, whether to trust the model or defer to the surgeon. The decisive test compares two monitors:

- **video-only:** model outputs (V0) + decoded-frame evidence (V1);
- **video + network:** the same, plus receiver-side network (N1) and transport/decoder (N2) telemetry.

If telemetry adds no detectable value (pre-registered: an AUROC gain whose confidence interval excludes 0; 0.02 is the smallest gain of interest), the study reports a **negative result**: *monitor the video, not the network.* That answer is useful either way.

Two secondary questions use the same pipeline:
- **RQ2:** do calibration and conformal prediction sets tuned on clean video stay valid under network-delivered and cross-centre video?
- **RQ3:** does the *kind* of damage (freezes and frame loss versus compression) matter when overall video quality is the same?

Full statement and hypotheses: [`revised-research-questions.md`](literature/intersection-analysis/revised-research-questions.md).

---

## What the evidence says

![Evidence landscape](figures/fig2-evidence-landscape.svg)

Phase 0 mapped the field and rated 26 intersections of *task × shift × reliability method × network layer*:

- **Already well studied (blue):** surgical models failing across hospitals; smoke, blood and low-light robustness; surgical uncertainty, OOD detection and conformal prediction; how networks affect *human* telesurgeons and video quality; and, outside medicine, how networks affect AI accuracy.
- **Not found in the evidence base (dashed):** using network-side telemetry to predict when a surgical AI model is wrong, tested against a strong video-only monitor. A targeted follow-up search (P1.1) across video analytics, teleoperated driving, semantic communication, V2X and MICCAI 2026 still found no occupying study.

"Not found" is **not** a novelty claim. Each such cell carries a residual-risk rating; see the [intersection map](literature/intersection-analysis/intersection-map.csv) and the [gap-validation report](literature/gap-validation/gap-validation-report.md).

Notable neighbouring work the programme builds on rather than repeats: **VISTA** (surgical video-streaming benchmark under network impairment, human outcomes), **Endo-C6** (packet-loss bursts degrade surgical video-language models) and **TCSR-Monitor** (video-only failure monitoring for surgical segmentation).

---

## How the research tracks evolved

![Track merge decision](figures/fig3-track-merge.svg)

The programme started with three provisional tracks. A claim-by-claim [novelty stress-test](literature/intersection-analysis/novelty-stress-test.md) showed that each overlapped heavily with existing work on its own, but that together they point to one open question. They now form **one integrated study** ([decision record](literature/intersection-analysis/track-decision.md)).

---

## Roadmap

![Roadmap](figures/fig4-roadmap.svg)

| Phase | Purpose | Status |
|---|---|---|
| 0 — Research foundation | Map architecture, field, datasets, shift, reliability, networking; stress-test novelty | **Complete** (`v0.0.1`–`v0.0.6`; P0.7 suggested `v0.0.7`) |
| 1 — Gap validation | Confirm the gap, pre-register, specify pipeline/features/datasets/power/baselines | **Deliverables complete**, pending sign-off ([integrated study](research/integrated-study/)) |
| 2 — Dataset & task feasibility | Acquire permitted data, verify licences, reproduce a baseline | Planned |
| 3–7 | Baselines → shift benchmarking → reliability → network-aware reliability → validation | Planned |

### Latest: pipeline validated on synthetic video

![Pipeline pilot](figures/fig5-pipeline-pilot.svg)

The media pipeline (real RTP/H.264 streaming with RTCP feedback and NACK/RTX retransmission, through a seeded network-impairment relay) has been built and validated on synthetic video. Building it surfaced, and fixed, several silent faults that would have corrupted the study, including hidden packet loss *before* the emulator and a retransmission history too short for high-latency links. The pilot also shows that retransmission only helps when the round trip fits inside the jitter buffer. Details: [pilot report](experiments/pilots/pipeline-synthetic/).

---

## Modelling track: what this project demonstrates

The study needs trained online phase-recognition models and evidence about how they fail, so the project includes a hands-on modelling track, built and explained module by module ([docs/modules](docs/modules/)):

| Skill | Where it is shown | Status |
|---|---|---|
| Working with surgical **video** at scale: frame-accurate sampling, label alignment, storage for a 184k-frame dataset, leakage-free splits | [M1 video data engineering](docs/modules/M1-video-data-engineering.md) · `src/data/` | **Built and tested**; runs when Cholec80 access arrives |
| **Training** an image backbone with transfer learning on a free GPU (mixed precision, class balancing, resumable checkpoints) | [M2 image backbone](docs/modules/M2-image-backbone.md) · `src/models/` | **Built and tested** (exact resume proven by a test); runs on Colab when data arrives |
| **Implementing a published architecture** from scratch: causal multi-stage TCN with causality proven by tests and frame-by-frame streaming inference identical to offline | [M3 causal temporal model](docs/modules/M3-causal-temporal-model.md) · `src/models/tcn.py` | **Built and tested** on synthetic features; Cholec80 reproduction when data arrives |
| **Tuning and optimisation**: Optuna with leakage-free inner cross-validation, seeded ablations, ONNX export (including a stateful streaming graph), INT8 quantisation, latency against the real-time budget, calibration after quantisation | [M4 tuning and optimisation](docs/modules/M4-tuning-and-optimisation.md) · `src/tuning/`, `src/deploy/` | **Built and tested**; measured: ResNet-50 frame 127 → 29 ms p95 on a 2-thread CPU (ONNX + INT8) |
| **Inside the black box**: Grad-CAM with a randomisation sanity check, layer-wise CKA drift under controlled damage, linear probes with control tasks, freeze propagation and effective receptive field of the temporal model | [M5 inside the black box](docs/modules/M5-inside-the-black-box.md) · `src/interpret/` | **Built and tested**; synthetic demo found dilation "echoes" after a freeze (Figure 7); real-data notebook ready |
| **Robust training** and honest trade-offs: damage-augmented fine-tuning, consistency loss over paired views, robustness grid with calibration under damage | [M6 robustness](docs/modules/M6-robustness.md) · `src/models/robust.py`, `src/evaluation/robustness.py` | **Built and tested** (exploratory; kept out of the pre-registered study) |

![Temporal context on synthetic features](figures/fig6-m3-temporal-context.svg)

*M3 on synthetic features (no clinical data): the causal MS-TCN removes the frame classifier's flicker and separates two phases built to look alike.*

Each module includes "check your understanding" questions and exercises. The author records what he observed and decided, in his own words, in the [decision log](docs/modules/decision-log.md).

---

## Repository guide

| Path | What's there |
|---|---|
| [`literature/`](literature/) | Evidence base: one folder per reconnaissance task, plus the global map and bibliography |
| [`literature/intersection-analysis/`](literature/intersection-analysis/) | **Start here.** P0.7 integration, intersection map, stress-test, revised questions, Phase 1 plan |
| [`literature/gap-validation/`](literature/gap-validation/) | Phase 1 targeted search (P1.1) |
| [`datasets/`](datasets/) | Dataset registry, licences, provenance/overlap, splits, shortlist |
| [`research/`](research/) | The integrated study: pre-registration, pipeline/feature specs, feasibility, and the three work packages (former tracks A–C) |
| [`docs/architecture/`](docs/architecture/) | Toumai tele-robotic system architecture (public evidence) |
| [`figures/`](figures/) | Programme figures and the script that generates them |
| [`task-completion-report/`](task-completion-report/) | Formal closure record for every completed task |
| [`phase-task-files/`](phase-task-files/) | Task specifications |
| [`src/`](src/) · [`tests/`](tests/) | Pipeline (network emulation, RTP streaming, display clock), video data engineering, monitor features, statistics and conformal code; 51 tests |
| [`docs/modules/`](docs/modules/) · [`notebooks/`](notebooks/) | Modelling track: module explainers, decision log, Colab notebooks |
| [`experiments/pilots/`](experiments/pilots/) | Validation pilots (synthetic data only so far) |

Programme files: [`EXECUTION_BRIEF.md`](EXECUTION_BRIEF.md) (standards), [`ROADMAP.md`](ROADMAP.md), [`TASK.md`](TASK.md) (active tasks), [`RESEARCH_LOG.md`](RESEARCH_LOG.md) (dated decisions), [`MEMORY.md`](MEMORY.md) (durable context), [`AGENT.md`](AGENT.md) (rules for AI-assisted sessions).

## Reproducing the generated artefacts
```bash
python3 literature/intersection-analysis/build_global_evidence_matrix.py   # coded evidence matrix + coverage summary
python3 figures/make_figures.py                                            # README figures
```
Both scripts use only the Python standard library. Pipeline code and tests need the pinned environment in [`requirements.txt`](requirements.txt):
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q tests/
.venv/bin/python scripts/run_pipeline_pilot.py --seconds 40      # synthetic pipeline pilot (~12 min, RTX on and off)
```

## Research principles
1. Evidence before novelty claims.
2. Reproducibility by design.
3. Clear separation of observation, hypothesis, experiment and conclusion.
4. Reliability evaluation beyond headline predictive performance.
5. Transparent reporting of negative and inconclusive results.
6. Safety-aware interpretation of medical-AI research.
7. Version-controlled experiments, configurations, results and decisions.

## Scope and safety
This is a research programme, not clinical decision support. Emulated network experiments do not establish clinical safety thresholds, and they do not describe the behaviour of any proprietary platform. No novelty or "first" claims are made ([claim audit](literature/intersection-analysis/claim-audit.md)).

## Author
Oyewale Daniel ([@Engr-Daniel](https://github.com/Engr-Daniel))
