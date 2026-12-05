# TASK.md — Active Research Tasks

## Phase 0 — Research Foundation

### P0.1 Toumai architecture reconnaissance — COMPLETE
**Milestone:** `v0.0.1 — Toumai Architecture Reconnaissance`

### P0.2 Surgical computer-vision landscape — COMPLETE
**Milestone:** `v0.0.2 — Surgical Computer-Vision Landscape`

### P0.3 Dataset reconnaissance — COMPLETE
**Milestone:** `v0.0.3 — Dataset Feasibility Map`

### P0.4 Distribution-shift literature — COMPLETE
**Milestone:** `v0.0.4 — Distribution-Shift Evidence Map`

### P0.5 Reliable-inference literature — COMPLETE
**Milestone:** `v0.0.5 — Reliable-Inference Evidence Map`

### P0.6 Telesurgery / network literature — COMPLETE
- [x] Map network architecture and traffic classes.
- [x] Distinguish RTT, processing/display delay, jitter, packet loss, frame loss, capacity and bitrate.
- [x] Compare guideline/experimental threshold evidence.
- [x] Map transport/codec/recovery/buffering mechanisms.
- [x] Map redundancy/failover/QoS.
- [x] Map fiber, 5G, best-effort and satellite evidence.
- [x] Audit direct downstream surgical-AI evidence.
- [x] Produce candidate network/codec impairment protocol.
- [x] Produce `literature/telesurgery-networking/rq-answer-matrix.md`.
- [x] Produce `task-completion-report/P0.6_COMPLETION_REPORT.md`.

**Suggested milestone after commit/review:** `v0.0.6 — Telesurgery / Network Evidence Map`

### P0.7 Intersection Analysis & Novelty Stress-Test — COMPLETE
- [x] Integrate P0.1–P0.6 into one evidence matrix.
- [x] Build task × dataset × shift × reliability × network intersection map.
- [x] Stress-test Tracks A–C against the complete literature base.
- [x] Identify saturated, partially occupied and defensible intersections.
- [x] Decide whether tracks remain separate, merge, narrow or are dropped. → **Merged** (C primary; B narrowed; A absorbed).
- [x] Revise final candidate research questions.
- [x] Define the evidence-backed Phase 1 experimental direction.
- [x] Remove unsupported novelty/“first” claims. → None present; prohibitions recorded.
- [x] Produce `literature/intersection-analysis/rq-answer-matrix.md`.
- [x] Produce `task-completion-report/P0.7_COMPLETION_REPORT.md`.

**Suggested milestone after commit/review:** `v0.0.7 — Intersection Analysis & Novelty Stress-Test`

## Phase milestone
**M0 — Evidence-backed Research Map** — **reached 2026-11-12.**

---

## Phase 1 — Gap Validation

Plan: `literature/intersection-analysis/phase1-direction.md`. No data acquisition or training until Phase 1 exits.

### P1.1 Targeted gap-validation search — COMPLETE (2026-11-12)
- [x] Search networking/video-analytics venues (SIGCOMM, NSDI, MobiCom, MobiSys, MMSys, INFOCOM, ICC/Globecom; 2018–2026) for telemetry → AI-failure prediction (cells X22/X23).
- [x] Search MICCAI 2026 proceedings/workshops, IPCAI, IJCARS, MedIA, TMI (2024–2026) for phase-recognition conformal/selective reliability under corruption or network delivery (X16/X19).
- [x] Check related work and citing papers of Endo-C6, TCSR-Monitor and VISTA.
- [~] Locate deferred record EX12; verify bibliographic fields marked "verify" (IX07 confirmed; others still open).
- [ ] Read full text of deferred MICCAI 2026 titles (EX18) before Phase 2.

**Outcome:** no occupying study; X22/X23 residual risk high → medium; V1 baseline strengthened with a learned pixel→error predictor.
- [x] Record results in `literature/gap-validation/` and update C4/C5/B6/B7/A6 verdicts.

### P1.2 Pre-registration — COMPLETE (2026-11-12)
- [x] `research/integrated-study/preregistration.md` v1.1 (H1a amended before any data; see amendment log).

### P1.3 Media-pipeline specification — COMPLETE
- [x] `research/integrated-study/pipeline-spec.md`: GStreamer/x264/RTP/NetEm/jitter buffer/decoder, receiver log schema, "capture once, decode deterministically", compute/storage.
- [x] Reuse decision: VISTA repository (MIT) contains no pipeline code, so tier parameters are reused and the pipeline is built independently.

### P1.4 Feature-tier and leakage specification — COMPLETE
- [x] `research/integrated-study/feature-spec.md`: V0/V1 (incl. learned pixel→error predictor)/N1/N2; six leakage controls with tests.

### P1.5 Dataset desk checks — COMPLETE
- [x] `research/integrated-study/dataset-desk-checks.md`: Cholec80 / PhaKIR (same 7 phases) / AutoLaparo (gated).

### P1.6 Feasibility and power — COMPLETE
- [x] `research/integrated-study/feasibility/`: 40 procedures × 5 tiers adequate under stated (optimistic) assumptions; v1.0 joint criterion had 0.33 power, so it was amended.

### P1.7 Baseline model selection — COMPLETE
- [x] `research/integrated-study/baseline-selection.md`: TeCNO @0c4313f (GPL-3.0), Surgformer @5d57e46 (CC BY-NC 4.0); LoViT and Trans-SVNet excluded.

### Phase 1 open items (non-blocking)
- [ ] **Author review and sign-off** of the pre-registration and specs (marks M1).
- [ ] Choose a LICENSE for this repository compatible with GPL-3.0 / CC BY-NC dependencies (not vendored).
- [ ] Read full text of deferred MICCAI 2026 titles (P1.1 EX18).
- [ ] Verify remaining "to verify" bibliographic fields (IX02, IX08, IX09, IX11, GV02–GV10, GV13–GV14).

## Phase milestone
**M1 — Validated, pre-registered study design** — deliverables complete 2026-11-12; **pending author sign-off.**

---

## Phase 2 — Dataset & Task Feasibility (engineering started; no data)
- [ ] P2.1 Request Cholec80, PhaKIR (and AutoLaparo if gated in); re-verify terms at download. **Needs the author.**
- [~] P2.2 Build and validate the media pipeline. **Built and validated on synthetic video** (`experiments/pilots/pipeline-synthetic/`): checks (a)–(e) pass. **NACK/RTX implemented (2026-12-05)** with `rtpbin`/AVPF, RTCP feedback and RFC 4588 retransmission; pilot rerun with RTX on and off; integration test. Display model revised (timestamp-scheduled, playout = jitter-buffer latency + 40 ms). Open: ULP-FEC, NetEm cross-check on a host with `sch_netem`.
- [x] Receiver-side end-to-end delay from RTCP sender reports (no sender log needed); network-namespace topology for NetEm with a cross-check script (`scripts/netem_crosscheck.py`, plumbing verified; needs a host with `sch_netem`); study orchestrator with re-stream-once rule and CPU contention check (`scripts/run_study_streams.py`); received-video capture and display-sequence VMAF for RQ3; container definition (`docker/`, not yet built).
- [ ] ULP-FEC receiver-side recovery (sender side works; see pipeline-spec §9).
- [ ] **Author decision:** RTX at high round-trip times (T3, T5): keep the pre-registered 100 ms jitter buffer, or amend. Evidence and options: pipeline-spec §9.
- [ ] P2.3 Reproduce TeCNO and Surgformer Cholec80 baselines on the pinned split. Needs data and a GPU.
- [x] P2.4 Feature extraction and leakage tests (2026-12-05): model tap (receiver stores decoded frames; 1-fps steps), V0 with temperature scaling, V1 complete (full-resolution blockiness and Laplacian variance, NIQE fitted on clean surgical frames, optical flow, feat_drift, cross-fitted q2err), N1/N2 with RTX, assembled step table with prefix-separated monitor inputs and train-fold standardisation; leakage rules 1–5 tested; live end-to-end demo (`experiments/pilots/feature-table-synthetic/`). Not available receiver-side yet: `e2e_delay_ms` (needs RTCP SR clock mapping), `concealed_frac`, RTCP `rtt_ms`.
- [x] P2.6 Analysis code (not in the original list): metrics, procedure-level BCa bootstrap, Holm, interpretation bands, APS/RAPS/Mondrian conformal, cross-fitting folds, with tests (`src/evaluation/`, `src/uncertainty/`).
- [x] P2.7 Full analysis pipeline (2026-12-05): cross-fitted monitors with inner selection of hyperparameters and window; H1a/H1b (BCa, Holm, bands), H1c, H1d, nominal-quality subgroup, transition-relaxed sensitivity; H2a/H2b; H3 at matched VMAF; simulated dry run with effect, null and null-calibration scenarios (`research/integrated-study/analysis-code.md`, `experiments/dry-run/`).
- [ ] **Author:** confirm the 10 implementation choices in `analysis-code.md` §3 (where the pre-registration is silent).
- [ ] P2.5 Pilot: stream 2 calibration videos (33–34) through all tiers; check logs, alignment and realised loss. Needs data.

### Modelling track (docs/modules/) — supports P2.3, P2.4 and RQ3
Compute: author's CPU machine + free Colab T4 (two-stage training: backbone on GPU, temporal model on CPU).
- [x] M0 Foundations: module roadmap, decision log, `requirements-ml.txt`, notebook generator.
- [x] M1 Video data engineering: frame-number-accurate 1-fps extraction (ffmpeg `fps=1` shown to misalign labels by 12 frames), FramePack storage, resumable extraction, zip staging, datasets, class weights, dataset card, Colab notebook; 13 tests. **Runs on real data once Cholec80 is approved.**
- [x] M2 Image backbone: ResNet-50 phase+tool multi-task, discriminative LRs, warm-up+cosine, AMP + channels-last, exact resume (tested), early stopping on val macro-F1, feature export, metrics with both Cholec80 conventions, Colab notebook with AMP benchmark; 8 tests. **Runs on Colab once Cholec80 is approved.**
- [x] M3 Causal multi-stage TCN from scratch: causal dilated residual stages, truncated-MSE smoothing loss, TeCNO preset, causality and receptive-field tests, streaming inference identical to offline (~1.4 ms/frame CPU), edit score and switch-rate metrics, synthetic demo + Figure 6; 6 tests.
- [ ] M3 Cholec80 reproduction (3 seeds, default vs TeCNO preset) on validation videos. Needs M2 features.
- [x] M4 Tuning and optimisation: Optuna (TPE, median pruning, SQLite resume) scored by inner 4-fold CV on 1–32 with 33–40 held out; seeded paired ablations; ONNX export of backbone and a stateful streaming TCN step (verified vs PyTorch); static INT8 (per-channel, QDQ, train-video calibration) with accuracy/ECE/NLL comparison; latency benchmark (sandbox: ResNet-50 127 → 29 ms p95); cross-fitted backbone recipe; 6 tests.
- [ ] M4 on real data: search, ablations, INT8 calibration check, cross-fitted features. Needs M2 features.
- [x] M5 Inside the black box (exploratory, validation videos only): Grad-CAM with randomisation sanity check and attention shift; controlled damage (jpeg, blur, concealment, noise control); layer-wise linear CKA drift; grouped linear probes with control tasks (phase, "is damaged"); freeze propagation and effective receptive field; synthetic demo + Figure 7; notebook for real data; 8 tests.
- [ ] M5 on real data (notebook). Needs M2/M3 outputs.
- [x] M6 Robustness fine-tuning (exploratory): damage augmentation with real previous-frame concealment, AugMix-style JSD consistency over paired views with shared geometry, `init_from` fine-tuning, robustness grid (accuracy, macro-F1, ECE, NLL, overconfidence, flips; noise as transfer test), Colab notebook; 4 tests.
- [ ] M6 on real data. Needs M2.
- Modelling track code complete (M0–M6, 83 tests). Running order with data: `docs/modules/README.md`.
