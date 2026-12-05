# Research Log

Use dated entries. Record questions, evidence, decisions, failed attempts, unexpected observations, and next actions.

## 2026-09-25 — Repository foundation

### Decision
Created a single research repository with three provisional research tracks rather than three long-lived paper branches.

### Rationale
The tracks share literature, datasets, reliability methods, evaluation infrastructure, and likely code. Their eventual publication boundaries should be determined by evidence rather than repository structure.

### Current state
Phase 0 — Research Foundation.

### Next action
Conduct Toumai technical-literature and architecture reconnaissance.

## 2026-09-25 — P0.2 Surgical Computer-Vision Landscape Reconnaissance completed

### Method
Focused evidence-backed field reconnaissance across peer-reviewed reviews, primary model/dataset papers, EndoVis/MICCAI challenge reports and official benchmark resources. Final audit: 45 records/categories, 33 retained and 12 excluded/deferred.

### Key findings
- The field spans workflow/phase, action/gesture/triplets, instrument presence/detection/keypoints/segmentation, anatomy/scene perception, safety state, skill and emerging video-language models.
- Public benchmarks are heavily concentrated in laparoscopic cholecystectomy; derived datasets may share source procedures.
- Workflow is intrinsically temporal; segmentation/detection provide complementary spatial failure modes.
- HeiChole and PhaKIR show important cross-centre generalisation limitations; PhaKIR reports poor cross-centre generalisability across all three of its tasks.
- ROBUST-MIS explicitly evaluates increasing domain gap and observes degradation.
- Metric implementations/protocols must be pinned; identical metric names do not ensure comparable results.
- Online/high-FPS benchmark capability is not clinical reliability.

### Decision
Phase/workflow recognition and instrument/anatomy segmentation/detection remain credible candidate task families. Final selection is deferred to P0.3–P0.7.

### Status
P0.2 passes its exit criteria. Suggested tag after commit/review: `v0.0.2`.

### Next
P0.3 — Dataset Reconnaissance.

## 2026-09-25 — P0.3 Dataset Reconnaissance completed

### Scope
Audited candidate surgical-video datasets for access, licensing, provenance, overlap, split integrity, annotation structure, temporal/network suitability, natural-shift value and operational feasibility.

### Method
Seeded candidates from P0.2 and re-verified against official dataset/project pages, institutional repositories, peer-reviewed dataset papers, official challenge documentation and live access-status information. The detailed registry contains 18 datasets supported by 36 retained evidence sources.

### Key findings
- Dataset-name diversity can hide source-video reuse. CholecT50 contains 45 Cholec80 videos; CholecSeg8k derives from 17 Cholec80 videos; CholecInstanceSeg combines multiple Cholec80-family sources.
- CAMMA explicitly warns about overlap among Cholec80, CholecT50 and Endoscapes; exact video-ID overlap must be resolved before cross-dataset evaluation.
- CaDIS derives from the CATARACTS training videos and is not an independent external domain.
- Full-video availability is required for later frame-loss/jitter/re-encoding experiments; sparse-frame segmentation sets are primarily visual-corruption resources.
- Multicentre candidates include PhaKIR, HeiChole and MultiBypass140; ROBUST-MIS/HeiCo offers explicit procedure-domain gap.
- SAR-RARP50 provides a comparatively manageable, directly accessible human robot-assisted segmentation/action benchmark.
- Current access terms vary materially: request forms, CC BY-NC-SA, challenge registration, controlled access and PhysioNet DUA.
- MultiBypass140 is scientifically attractive but has a current unresolved archive-integrity issue and a very large storage burden.
- CaDIS' official page currently does not expose a live download link.

### Working shortlist
Development/core candidates: Cholec80, SAR-RARP50, Endoscapes2023, PhaKIR.

High-value validation candidates: HeiChole, HeiCo/ROBUST-MIS, AutoLaparo, MultiBypass140 when operationally available.

### Decision
No final Phase 1 dataset is selected. P0.4–P0.7 remain mandatory gates.

### Status
P0.3 passes its exit criteria.

### Suggested milestone
`v0.0.3 — Dataset Feasibility Map`

### Next
P0.4 — Distribution-Shift Literature Reconnaissance.

## 2026-09-25 — P0.4 Distribution-Shift Literature Reconnaissance completed

### Scope
Mapped natural surgical-CV domain shift, controlled non-adversarial corruption, temporal/video robustness, compound shift, and representative UDA/DG/robustness methods.

### Method
Focused evidence reconnaissance across peer-reviewed multicentre/generalization studies, robustness challenges, surgical UDA/DG work, recent 2026 external-validation studies, and current accepted/preprint evidence where it materially changed the landscape. Final audit: 25 retained sources/resources and 10 excluded/deferred categories.

### Key findings
- Cross-centre, recording-system, instrument-version and procedure/workflow shifts are already directly demonstrated in surgical CV.
- ROBUST-MIS, MultiBypass140 and PhaKIR provide structured evidence that performance degrades as natural domain gap increases.
- SegSTRONG-C directly benchmarks surgical smoke, over-bleeding and low-brightness corruption for robot-tool segmentation.
- CaRTS/TC-CaRTS already combine visual evidence with robot kinematics for robust segmentation under counterfactual surgical visual domains.
- UDA, DG, synthetic diversification, photometric augmentation, object-centric models, video-text adaptation and foundation-model strategies are established method families.
- Adjacent GI-endoscopy work provides a strong clinically calibrated severity/compound-corruption methodology, but its numeric severity values cannot be assumed valid for surgery.
- Temporal prediction volatility/consistency is established; controlled conventional surgical-CV frame-loss/jitter benchmarks remain sparse.
- Endo-C6 (2026) materially narrows the gap by explicitly including packet-loss bursts in a temporal surgical/endoscopy VLM corruption benchmark.
- Therefore neither broad “compound shift” nor broad “packet-loss robustness” can be treated as untouched territory.

### Track implications
- Track A is narrowed from generic compound shift toward interaction-aware, mechanistically grounded visual × temporal/network reliability.
- Track B gains stronger motivation but requires P0.5 method/assumption review.
- Track C remains plausible, but multimodal robustness and packet-loss corruption precedents mean network telemetry must show added reliability value beyond received-video evidence.

### Decision
P0.4 passes its exit criteria. No final novelty claim is made.

### Suggested milestone
`v0.0.4 — Distribution-Shift Evidence Map`

### Next
P0.5 — Reliable-Inference Literature Reconnaissance.

## 2026-09-25 — P0.5 Reliable-Inference Literature Reconnaissance completed

### Scope
Mapped calibration, uncertainty quantification, OOD/open-set detection, prediction-failure monitoring, selective prediction/abstention, conformal prediction and risk control for surgical/medical visual inference.

### Method
Focused evidence reconnaissance across direct surgical reliability papers, medical-imaging UQ/segmentation literature, clinical conformal/selective work under shift, and foundational reliability methodology. Final audit: 36 retained sources/resources and 12 excluded/deferred categories.

### Key findings
- Calibration, uncertainty, OOD detection, failure prediction, selective prediction and conformal coverage are distinct reliability questions.
- In-distribution calibration cannot be assumed to survive the P0.4 distribution shifts.
- Direct surgical UQ/calibration already includes FGRM scene-segmentation uncertainty, calibrated phase confidence, surgical VQA uncertainty decomposition and emerging phase-diffusion uncertainty.
- OpenMIBOOD includes a PhaKIR benchmark with smoke covariate shift plus near/far OOD; direct open-set surgical phase recognition also exists.
- Selective prediction is established in classification and increasingly mature in medical segmentation through post-hoc image-level confidence, Soft Dice Confidence and pixel-level learning-to-abstain.
- Direct surgical conformal evidence exists in MICCAI 2025 instrument-trajectory forecasting.
- Recent TCSR-Monitor work directly targets confident surgical segmentation failures under acquisition degradation using confidence, geometry, temporal consistency, image-quality cues and Mondrian conformal calibration.
- TCSR-Monitor's strong within-corruption failure AUROC does not eliminate operational false alarms, reinforcing the need to evaluate monitors as decision systems rather than scores.
- Vanilla split conformal coverage is marginal and depends on exchangeability; recent medical evidence shows class imbalance, distribution shift and limited calibration size can produce practically poor subgroup/conditional behavior.
- Weighted, class-conditional/Mondrian and adaptive conformal variants already exist; their assumptions and target-data access must be explicit.

### Track implications
- Track B remains motivated but broad novelty around uncertainty, calibration, OOD, abstention or surgical conformal prediction is no longer defensible.
- A narrower question remains: how reliability mechanisms themselves degrade under natural, visual and mechanistically grounded network/video shifts, and whether selective/conformal behavior remains useful.
- TCSR-Monitor creates strong overlap pressure for a generic corrupted-surgical-segmentation failure-monitor paper.
- P0.6 is now critical for determining whether network telemetry adds information beyond received-video/temporal failure signals.

### Decision
P0.5 passes its exit criteria. No final reliability method or novelty claim is fixed.

### Suggested milestone
`v0.0.5 — Reliable-Inference Evidence Map`

### Next
P0.6 — Telesurgery / Network Literature Reconnaissance.

## 2026-09-26 — P0.6 Telesurgery / Network Literature Reconnaissance completed

### Scope
Mapped network architecture, latency/jitter/loss/bandwidth, codec/transport/recovery mechanisms, redundancy/failover, access technologies and the downstream surgical-AI bridge.

### Method
Focused evidence reconnaissance using current clinical/technical guidelines, randomized and observational clinical studies, preclinical/system experiments, 2026 multidimensional network research, IETF media-transport standards, generic video-codec mechanism evidence and direct surgical-AI packet-loss corruption evidence. Final audit: 35 retained sources/resources and 12 excluded/deferred categories.

### Key findings
- No universal safe latency exists across platforms/tasks; latency definitions must remain explicit.
- Bandwidth requirement is system/codec/traffic specific; low capacity can cause queueing/loss or trigger video adaptation.
- Packet loss does not map one-to-one to frame loss; FEC/RTX, NAL dependencies, buffering and concealment mediate decoder output.
- Jitter may be hidden by playout buffering at the cost of latency.
- Redundancy/QoS can prevent a degraded path from producing visible video failure.
- 5G behavior depends on SA/NSA/QoS/congestion; satellite links require tail-variability analysis, not mean latency alone.
- The latest 2026 multidimensional telesurgery study directly demonstrates interactions among latency, bandwidth, jitter and packet loss, narrowing broad compound-network novelty.
- Endo-C6 provides direct surgical/endoscopy AI evidence for packet-loss-burst corruption, so broad packet-loss-AI novelty is unsafe.
- A mature network+codec+decoder → standard surgical-CV reliability benchmark with telemetry incremental-value analysis was not established by the retained evidence.

### Decision
P0.6 passes its exit criteria. Track C remains plausible only in a narrower form: determine whether network/system telemetry adds reliable failure-prediction or selective-inference value beyond received-video evidence.

### Suggested milestone
`v0.0.6 — Telesurgery / Network Evidence Map`

### Next
P0.7 — Intersection Analysis & Novelty Stress-Test.

## 2026-11-12 — P0.7 Intersection Analysis & Novelty Stress-Test completed

### Scope
Integrated P0.1–P0.6, refreshed the literature for overlap since the P0.6 cutoff (2026-09-26), rated 26 intersections, stress-tested Tracks A–C, decided the track structure, revised the RQs, audited novelty language and defined the Phase 1 direction.

### Method
- Built `literature/intersection-analysis/build_global_evidence_matrix.py`, which codes every retained source manually on evidence level, directness, task, shift, reliability concept, network layer, downstream-AI evaluation and telemetry use. Output: 175 rows / 165 unique sources.
- Found and fixed a records gap: 11 sources present in P0.4/P0.6 maps (SH01, SH03, SH04, SH25, NW16, NW21–NW25, NW35) were missing from `literature/literature-map.csv`; rows and BibTeX entries restored.
- Overlap refresh (12 query families, 2026-11-12): 12 retained (IX01–IX12), 12 excluded/deferred.

### Key findings
- **VISTA (May 2026)** occupies the surgical network → decoded-video benchmark layer (no AI evaluated). Matched-PSNR tiers produced very different human success rates.
- **NetFI (2026)** provides trace-informed fault injection (command path only).
- **MICCAI 2026 phase temporal-stability work** (TEC/EGTP, TFI) adds to occupancy of phase reliability without corruption/network analysis.
- **Generic video analytics** establishes network/codec → DNN accuracy; **teleoperated driving** establishes telemetry → QoS forecasting. Neither predicts AI failure from telemetry against a video-only baseline.
- Occupancy over 26 cells: 3 saturated, 11 occupied, 4 partial, 8 not found in retained evidence.

### Decision
Merge Tracks A–C into one integrated study:
- **RQ1 (primary, former C):** incremental value of receiver-observable telemetry over a strong video-only monitor for failure detection/selective deferral in online phase recognition on network-delivered video;
- **RQ2 (former B):** calibration/conformal validity under decoder-mediated and natural shift; telemetry-stratified Mondrian calibration;
- **RQ3 (former A):** mechanism-dependent degradation at matched video quality.

### Risks
The primary cell carries **high** residual risk of unretrieved work in networking venues, so Phase 1 P1.1 is a blocking targeted search. The emulated pipeline is an abstraction of, not a proxy for, any proprietary platform.

### Status
P0.7 passes its exit criteria. **Phase 0 complete (M0).** Suggested tag after commit/review: `v0.0.7`.

### Next
Phase 1 — Gap Validation, starting with P1.1 (targeted gap-validation search).


## 2026-11-12 — Phase 1 P1.1 Targeted gap-validation search completed

### Method
Targeted search of video analytics/edge inference, teleoperated driving, semantic communication, V2X cooperative perception, MICCAI 2026 main/satellite proceedings and telesurgical video transmission. 14 retained (GV01–GV14), 8 excluded/deferred.

### Findings
- Content-based prediction of DNN accuracy from received video is established (DAO, ACM MM 2022; machine-vision-aware quality metrics; NR models predicting detector accuracy).
- Network → AI accuracy is established in V2X cooperative perception (CooperScene 2026) and edge recognition, always acting through pixels/features.
- Network telemetry predicts **human-perceived** video quality (Kafetzis et al.), not AI reliability.
- The reverse direction (AI uncertainty steering transport) is common.
- VISTA's group released LiteSC (Sept 2026), telesurgical semantic communication on CholecSeg8k, with reconstruction metrics only and no downstream AI. Watch-list group.

### Decision
Kill criterion not triggered. X22/X23 residual risk lowered from high to **medium**. V1 baseline strengthened with a learned frame-quality → phase-error predictor. Two MICCAI 2026 titles (EX18) to read before Phase 2.

### Next
P1.2 — Pre-registration.

## 2026-11-12 — Phase 1 P1.2–P1.7 completed (study pre-registered and specified)

### Decisions
- **Pre-registration v1.0 frozen, then amended to v1.1 the same day, before any data.** The P1.6 simulation showed that the v1.0 H1a criterion ("point estimate ≥ 0.02 and CI > 0") had only 0.33 power at Δ ≈ 0.02. H1a is now a superiority test with 0.02 as the smallest effect of interest and four interpretation bands; BCa bootstrap replaces the percentile bootstrap (whose null false-positive rate was 3–6% vs nominal 2.5%).
- **VISTA reuse:** the public repository (MIT, commit 7029edd) contains only CAD files and a README, with no pipeline code. VISTA's published tier parameters are reused with citation, and the pipeline is built independently (GStreamer/x264/RTP/NetEm).
- **Baselines:** TeCNO (GPL-3.0, causal MS-TCN) primary; Surgformer (CC BY-NC 4.0, online) replication. LoViT excluded (code unavailable for patent reasons); Trans-SVNet excluded (no licence). Neither selected model is vendored.
- **PhaKIR** uses the same seven phases as Cholec80, so it is a direct external arm with no label mapping.
- **Splits:** Cholec80 1–32 train, 33–40 validation/clean calibration, 41–80 test, with 5-fold procedure-level cross-fitting of monitors on the test set.

### Feasibility
40 procedures × 5 impaired tiers gives CI width ≈ 0.01 at Δ ≈ 0.02 under a heterogeneous-effect simulation. This is optimistic: monitor-training error and tier shift are not modelled. Streaming is real time: ≈ 500 h of stream time, ≈ 32 h wall-clock with 16 parallel namespaces.

### Status
Phase 1 deliverables complete; **M1 pending author sign-off**. Open items: repository LICENSE choice, two MICCAI 2026 full texts, bibliographic verification.

### Next
Phase 2 — data requests, pipeline build/validation, baseline reproduction.

## 2026-11-12 — Phase 2 engineering (no data): pipeline built and validated on synthetic video

### Done
- Implemented `src/network/` (Gilbert–Elliott, pre-registered tiers, seeded impairment model, live UDP relay, NetEm command builder), `src/streaming/` (GStreamer RTP/H.264 sender/receiver with receiver-side logs, offline 25 Hz display clock, barcoded synthetic video), `src/features/` (N1, N2, V1 subsets), `src/evaluation/` and `src/uncertainty/` (metrics, BCa cluster bootstrap, Holm, conformal APS/RAPS/Mondrian, folds). 38 tests pass.
- Pilot over T0–T5 (40 s each): validation checks (a)–(d) pass.

### Faults found and fixed (would otherwise have contaminated the study)
1. Relay socket overflow during keyframe bursts dropped ~1.5% of packets **before** the emulator, invisible to its ground truth. Fixed with 8 MB buffers and a new check (d), sender count = relay count.
2. Independent per-packet jitter with FIFO ordering inflated delay (+105 ms median at T5). Replaced with time-correlated AR(1) jitter.
3. 3-byte BGR row padding produced grey video. Switched to BGRx.
4. N1 counted reordering as loss. Made reorder-robust.
5. Display clock without a playout margin produced 10.8% spurious freezes at T0. A fixed 80 ms margin removes them.

### Observations
Without RTX, each frame with a lost packet stalls the jitter buffer for up to 100 ms, so freeze ticks reach 19–38% at T2–T5. Decoder concealment leaves 12–20% of frames with stale content at a correct frame index. **RTX (the primary pre-registered condition) is not yet implemented and is the next engineering task.**

### Environment
The sandbox lacks `sch_netem`, hence the user-space relay. PyGObject needs a clean venv (the distro `gi` shadows it); dependencies are pinned in `requirements.txt`.

## 2026-12-03 — Modelling track started (M0, M1)

### Why
The repository must also demonstrate hands-on AI-engineering competence (video data, models, internals, tuning, optimisation). A modelling track was added in which each module serves the pre-registered study and is explained so the author can defend every decision; the author records his own observations in `docs/modules/decision-log.md`.

### Compute decision
The author has a CPU machine and free Colab (T4, sessions up to ~12 h, disconnects). Two-stage training: backbone fine-tuning and feature export on Colab; the temporal model, tuning and analysis on saved features on CPU. Everything on Colab checkpoints to Drive and resumes.

### M1 findings
- ffmpeg's `fps=1` filter returns frames 12, 37, 62, … on a clean 25 fps video, half a second from the annotated frames 0, 25, 50. Frames are therefore selected by frame number (`select=not(mod(n,25))`), and labels attach by frame number. A test documents this.
- Storage: FramePack (two files per video) instead of ~184k JPEGs, because Drive's per-file overhead dominates. Estimated ≈ 4 GB at 448×252, JPEG q90.
- Annotation/video length mismatches are recorded, not padded.

### Status
M1 is code-complete and tested (13 data tests; 51 in total). It runs on real data once Cholec80 access is approved; **the author still needs to request Cholec80.**

## 2026-12-03 — M2 image backbone built

- `src/models/`: ResNet-50 with phase (7-way) and tool (7 sigmoid) heads; discriminative learning rates (trunk 1e-4, heads 1e-3), no decay on BN/bias, AdamW, 500-step warm-up then cosine, label smoothing 0.05, median-frequency class weights, gradient clipping after AMP unscaling, channels-last.
- Inputs 224×400 (16:9 kept, edges where instruments enter are not cropped); no horizontal flip and no synthetic degradation by default (the model under test must be trained on clean video).
- Resumable training for free Colab: atomic checkpoints with RNG and in-epoch position, deterministic batch order per epoch. A test shows an interrupted-and-resumed run ends with weights identical (1e-6) to an uninterrupted one.
- Metrics report both Cholec80 conventions (frame-pooled and per-video mean ± SD); absent phases are excluded from a video's macro-average.
- Feature export: float16 (T × 2048) per video plus frame-model probabilities. Features of videos 1–32 are in-sample; M4 measures the cost against cross-fitted backbones.
- Recorded in baseline-selection: the own implementation becomes the primary model only if it meets the reproduction target; the choice is the author's and goes in the amendment log.
- Tests: 8 new, 59 in total. A CLI dry run (train → export) on synthetic data completes on CPU.

## 2026-12-03 — M3 causal temporal model built

- `src/models/tcn.py`: causal MS-TCN written from the MS-TCN and TeCNO papers (left-only padding, dilations 2^i, residual layers; later stages read only the previous stage's probabilities). 2 stages × 8 layers see 1,021 s of history.
- Causality is tested by perturbing the future and by measuring the empirical receptive field. `StreamingMSTCN` runs the trained weights frame by frame with per-layer buffers; it matches offline output (7e-7 on the demo) at ~1.4 ms/frame on the sandbox CPU.
- Loss: weighted CE + truncated-MSE smoothing (λ 0.15, τ 4); `TCNConfig.tecno()` drops smoothing, matching the paper's stated loss.
- Metrics added: segmental edit score and predicted switches per hour.
- Synthetic demo (no clinical data, features built with time-correlated noise and two look-alike phases): frame classifier 0.79 accuracy, 664 switches/h; causal MS-TCN 0.98 accuracy, 40 switches/h (truth ≈ 21), edit score 3.7 → 58.6. Figure 6. This validates the code, not Cholec80 performance.
- Reproduction caveat recorded: TeCNO's 88.56 ± 0.27 % uses a 40/8/32 split and ± across runs.
- Tests: 6 new, 65 in total.

## 2026-12-03 — M4 tuning and optimisation built

- Tuning protocol: Optuna scores configurations by inner 4-fold procedure-level CV on videos 1–32; the best configuration is refitted on 1–32 and reported on 33–40, which the search never saw. Test videos untouched. Caveat recorded: inner folds see in-sample backbone features; a cross-fitted backbone recipe (Colab) measures the cost.
- Ablations: one change at a time, 3 seeds, paired deltas against the reference.
- Deployment: backbone and a stateful single-step TCN graph exported to ONNX and verified against PyTorch. Static INT8 (per-channel weights, QDQ, MinMax or percentile calibration on training frames). Quantisation is judged on accuracy, top-1 agreement, ECE, NLL and probability shift, because RQ1/RQ2 consume probabilities; conformal thresholds must be calibrated on the deployed precision.
- Latency (sandbox Xeon 2.3 GHz, 2 threads, batch 1, `experiments/m4-latency/`): ResNet-50 224×400 p95 127 ms (PyTorch FP32) → 68 ms (ONNX FP32) → 29 ms (ONNX INT8); TCN step 0.3 ms (ONNX). Model 94 → 24 MB. Inside the 1 fps budget with a wide margin. Hardware-dependent.
- Tests: 6 new, 71 in total.

## 2026-12-03 — M5 inside the black box built (exploratory)

- `src/interpret/`: Grad-CAM (per-call hooks; randomisation sanity check after Adebayo et al.; attention shift), controlled damage (jpeg, blur, previous-frame concealment bands, noise as a control) with pooled PSNR, layer activations pooled to a 2×4 grid, linear CKA, linear probes with procedure-grouped CV and within-video shuffled control tasks, freeze injection and effective receptive field.
- Bugs found by tests and a simulated notebook run: gradient hooks left on the model broke later `no_grad` code and model copies (hooks now live for one call); mean per-frame PSNR was infinite when concealment copied an identical frame (now pooled MSE); freezes running past the end of a video now raise a clear error.
- Synthetic demo (no clinical data): the second stage damps 5–30 s freezes almost completely; 120 s freezes change 1.4 % of output predictions during the freeze. After a freeze ends, disturbances recur about 128 and 256 s later, when the dilated taps re-read the frozen stretch; recovery takes 109–175 s on average. Effective receptive field: 90 % of input-gradient mass within 332 s of the 1,021 s theoretical field. Figure 7.
- All M5 analyses are exploratory and restricted to videos 33–40.
- Tests: 8 new, 79 in total.

## 2026-12-03 — M6 robustness fine-tuning built (exploratory); modelling-track code complete

- `src/models/robust.py`: damage augmentation (JPEG, blur, concealment bands from the real previous second; noise excluded from training and kept as a transfer test) and an AugMix-style Jensen-Shannon consistency loss over paired clean/damaged views. Both views share crop, rotation and colour parameters, so the loss targets damage only (tested).
- Trainer: `init_from` (fine-tune from M2; skips the useless ImageNet download), `damage_p`, `consistency_weight`; paired views go through one forward pass; resume still works (tested).
- `src/evaluation/robustness.py`: the same 400 validation frames scored clean and at 4 severities per damage type; accuracy, macro-F1, pooled PSNR, ECE, NLL, overconfidence (confidence − accuracy) and prediction flips; per-condition comparison between models.
- Robust models are exploratory and are not the pre-registered model.
- The modelling track's code is complete: M0–M6, 83 tests, all on synthetic data. A running order for when Cholec80 arrives is in `docs/modules/README.md`.

## 2026-12-05 — NACK/RTX implemented; pilot rerun; display model corrected

- Sender and receiver now use `rtpbin` (RTP/AVPF) with RTCP both ways; RTX via `rtprtxsend`/`rtprtxreceive` (RFC 4588, SSRC-multiplexed, pt 97). Retransmissions travel the impaired forward path; RTCP/NACK return unimpaired. RTX-off runs use the same `rtpbin` setup, so conditions differ only in retransmission.
- Faults found and fixed: (1) `rtprtxsend` default history of 100 packets (~0.1 s at 8 Mbps) silently ignored older requests; now 2 s, time-based. (2) The receiver's logging probe raised on RTX packets, which dropped them; logging is isolated now. (3) The display model anchored on frame 0 (start-up delay) and showed the newest frame even ahead of schedule, so arrival jitter produced hold/skip "freezes" (14 % of ticks at T0 with RTX on). Now timestamp-scheduled; playout = jitter-buffer latency + 40 ms. Earlier pilot freeze rates are superseded.
- Features: N1 loss/jitter on media packets only (network loss before recovery); N2 adds `rtx_req_W`, `rtx_ok_frac_W`, `rtx_rtt_ms`.
- Pilot (synthetic, 40 s per run, jitter buffer 100 ms): RTX cuts residual loss 3–5× where the round trip fits in the buffer (T2: 0.45 → 0.15 %; T4: 1.37 → 0.30 %; stale content T4 16.5 → 1.5 %). At T3 (≈180 ms) and T5 (≈650 ms) almost nothing is recovered and residual loss rises (T3 2.19 → 3.50 %) because retransmission timers declare jitter-delayed packets lost early. Larger buffers: modest gain at T3 (400 ms); retransmission storm at T5 (1,300 ms; 14,555 retransmissions).
- Open author decision recorded in pipeline-spec §9 (recommended: keep the pre-registered configuration).
- Tests: 4 new (RTX features, scheduled display, live RTX integration), 87 in total.

## 2026-12-05 — P2.4 feature extraction completed

- Model tap: the receiver now stores every decoded frame (448×252 JPEG) and logs full-resolution blockiness and Laplacian variance per frame. `model_taps` maps 1-fps steps to display ticks and keeps both the shown and the due frame index for the label join.
- V0 (`msp`, `entropy`, `margin`, `change_rate_W`, `run_len`, `kl_prev`, `ens_disagree`) with NLL temperature scaling.
- V1 completed: NIQE with a pristine model fitted on clean decoded frames (domain-specific, training data only), Farnebäck flow magnitude and warping residual, `feat_drift`, and the cross-fitted MobileNetV3-Small `q2err` predictor. A test caught near-constant q2err outputs (BN momentum 0.01 after short training); BN statistics are now recomputed after training.
- `assemble.step_table` builds one row per step; monitor inputs are selected by prefix; standardisation is fitted on training folds with carry-forward and missing indicators. Leakage rules 1–5 have tests (signatures take no manifest or condition, causality by truncation, keys never features, folds disjoint).
- Live demo (T0 and T4, RTX on, 30 s): N1/N2 respond clearly at T4, while pixel features barely move because RTX keeps damage from reaching the pixels.
- `e2e_delay_ms` is excluded from features until the receiver can compute it without the sender manifest (RTCP SR clock mapping).
- Tests: 13 new, 100 in total.

## 2026-12-05 — Everything not blocked by the author: analysis pipeline, delay, orchestration

- **Analysis pipeline (P2.7):** cross-fitted monitors (logistic primary, GBM secondary; hyperparameters and window W by inner grouped CV on training folds), H1a/H1b with BCa, Holm and bands, H1c lead time, H1d leave-one-tier-out, nominal-quality subgroup, transition-relaxed sensitivity, H2a/H2b, H3 at matched VMAF. Mapping and 11 implementation choices for the author: `research/integrated-study/analysis-code.md`.
- **Dry run on simulated data:** effect scenario detected (ΔAUROC 0.0165 [0.0153, 0.0179]); null scenario not (−0.0003); 0/20 false positives across independent null datasets. Results: `experiments/dry-run/`.
- **Receiver-side end-to-end delay** from RTCP sender reports (capture NTP time per frame); agrees with the manifest-based delay to a constant 1.5–4 ms.
- **RQ3 VMAF:** the receiver can store the decoded video losslessly; `display_vmaf` scores the 25 Hz display sequence (held frames repeated) against the due source frames with libvmaf (static ffmpeg build). A first version used the wrong reference frame (off by one at start-up; T0 scored 69 instead of 91). Fixed by adding the scheduled `src_due` index to the display model, which also corrected the lag reported by `model_taps`.
- **Orchestrator** (`scripts/run_study_streams.py`): resumable parallel jobs, per-job validation, re-stream once then drop and log; contention check. Two parallel file-sourced streams pass on the 2-core sandbox; the synthetic generator is too CPU-heavy to use for the check.
- **NetEm topology:** sender and receiver in two network namespaces over a veth pair, with `tbf` + `netem` on the sender's egress; plumbing verified with T0; the cross-check script is ready for a host with `sch_netem`.
- **ULP-FEC:** the sender side works; receiver-side recovery is not achieved yet (a decoder created in Python crashed at teardown; the `fec-decoders` property did not instantiate one). Found on the way: an unlinked rtpbin pad (here, the FEC payload) silently stopped the whole stream; all other payloads now go to a fakesink.
- **Container:** `docker/Dockerfile` (Ubuntu 24.04, GStreamer 1.24.2, static ffmpeg with libvmaf, clean venv); not built yet.
- Tests: 12 new, 112 in total.
