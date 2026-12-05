# Media-Pipeline Specification (P1.3)

**Status:** specification v1.0 (2026-11-12). Not yet implemented; implementation is a Phase 2 task.  
**Principle:** expose the full network → transport → codec → decoder pathway (P0.6 "Level B"), and log at the **receiver** only what a deployed system could observe.

## 1. Reuse decision
| Candidate | Finding (2026-11-12) | Decision |
|---|---|---|
| VISTA (IX01) | Repository `Dzxx623/VISTA` (MIT, commit `7029edd`, 2026-04-16) contains only a README and CAD files for a tool mount. **The streaming pipeline is not released**, although the paper says it is | Reuse VISTA's **published tier parameters and design choices** (forward-path-only impairment, Gilbert–Elliott loss, per-frame IDs/timestamps, freeze logging) with citation. Build the pipeline independently |
| NetFI (IX02) | Command-path fault injector; video not impaired | Borrow trace-informed loss/delay model ideas for a sensitivity factor only |
| Generic WebRTC stacks | Congestion control and adaptive bitrate add confounds; harder to instrument | Not used in the primary analysis |

## 2. Topology
```
[sender ns]                        [netem link]                   [receiver ns]
file → decode → x264enc → RTP pay → veth0 ──tc netem (fwd)──► veth1 → rtpbin/jitterbuffer → RTP depay → avdec_h264 → frame clock → logger/model tap
                     ▲  RTCP/NACK ◄──────── reverse path (unimpaired) ◄─────────┘
```
- Two Linux network namespaces joined by a veth pair. `tc qdisc ... netem` is applied on the **sender-side egress** only (forward video path). The reverse RTCP/NACK path is unimpaired, matching VISTA's control-path isolation.
- Bandwidth: `tc tbf` (or netem `rate`) chained before netem delay/loss.
- Loss: netem `loss gemodel p r [1-h [1-k]]`, with p and r derived from (pE, mean burst) via the Gilbert–Elliott relations, as in VISTA.
- Delay/jitter: netem `delay D J distribution normal`. Reordering is disabled unless explicitly a factor.

## 3. Sender
| Item | Setting (primary) | Notes |
|---|---|---|
| Source | Original dataset video, native 25 fps; resolution normalised to 854×480 for Cholec80 (its common release size), PhaKIR downscaled from 1080p to 854×480 | Resolution fixed so that bitrate tiers mean the same thing across datasets |
| Encoder | GStreamer `x264enc` (libx264), `tune=zerolatency`, `speed-preset=veryfast`, CBR at min(tier bandwidth × 0.8, 8 Mbps) | Encoder rate follows the bandwidth cap. ABR is **disabled** (fixed per tier) to avoid controller confounds |
| GOP | `key-int-max=25` (1 s), no B-frames | Primary. GOP 50 is a sensitivity factor (P0.6 OQ3) |
| Packetisation | `rtph264pay mtu=1200 config-interval=1` (RFC 6184) | Matches VISTA's 1,200-byte payload |
| Frame identity | RTP header extension carrying a 32-bit source frame index + 64-bit capture timestamp (`rtphdrext`) | Lets each decoded frame be mapped to its source frame and ground-truth label |
| Recovery | NACK/RTX on (`rtprtxsend`, RFC 4588); FEC off (primary); ULP-FEC on (secondary factor) | |

## 4. Receiver
| Item | Setting |
|---|---|
| Jitter buffer | `rtpjitterbuffer latency=100 ms do-retransmission=true` (primary); latency 50/200 ms as sensitivity |
| Depay/decode | `rtph264depay ! avdec_h264` (FFmpeg/libavcodec), error concealment default |
| Display clock | Fixed 25 fps output clock. If no new decoded frame is ready at a tick, the **last frame is held** and the tick is flagged as a freeze |
| Model tap | Every 25th display tick (1 fps) goes to the phase model. All ticks go to the V1 feature extractor |

## 5. Per-frame log schema (receiver side)
One row per **display tick** (25 Hz), Parquet, one file per procedure × condition.

| Column | Type | Source | Feature tier |
|---|---|---|---|
| `proc_id`, `condition_id`, `tick` | str/int | run metadata | key (never a feature) |
| `src_frame_idx` | int | RTP header extension of the displayed frame | key / label alignment |
| `capture_ts_ns`, `display_ts_ns` | int | header ext / receiver clock | derives `e2e_delay_ms` (N2) |
| `is_freeze` | bool | display clock: frame repeated | V1 (pixel-detectable) **and** N2 (decoder-reported); see feature-spec |
| `frames_since_new` | int | display clock | N2 |
| `decode_error`, `concealed_mb_frac` | bool/float | decoder callbacks (libavcodec error flags; concealment if exposed) | N2 |
| `jb_latency_ms`, `jb_lost`, `jb_late`, `jb_rtx_requests`, `jb_rtx_success` | float/int | `rtpjitterbuffer` stats (sampled per tick) | N2 |
| `rtp_loss_frac_win`, `rtp_jitter_ms`, `rtt_ms`, `recv_bitrate_kbps` | float | RTCP receiver reports / `rtpbin` session stats (≥ 1 Hz) | N1 |
| `burst_len_cur`, `burst_count_win` | int | receiver sequence-number gaps | N1 |
| `netem_*` | — | emulator configuration | **never logged in this table**. Kept in a separate run manifest that features cannot read |

Ground-truth labels are joined offline on `(proc_id, src_frame_idx)`, never on `tick`.

## 6. Reproducibility
- **Capture once, decode deterministically.** For every run the received RTP packet stream is archived (pcap at the receiver veth). Re-decoding the pcap with pinned decoder versions reproduces the decoded frames bit-exactly. NetEm's random draws are therefore not a reproducibility risk for any analysis downstream of the receiver.
- Each run manifest stores: tier parameters, `tc` command lines, kernel, GStreamer/FFmpeg/x264 versions, git commit, seed, start/end time and the realised loss/burst statistics.
- Container: pinned base image (Phase 2) with GStreamer 1.24.x, FFmpeg 7.x, x264 stable. Exact versions are recorded at implementation.
- Validation checks before any model run: (a) T0 passthrough reproduces source frames up to codec quantisation; (b) realised loss and burst length are within 10% of configured values per tier; (c) frame-index alignment is 100% for non-freeze ticks.

## 7. Compute and storage (estimate)
| Item | Estimate | Basis |
|---|---|---|
| Streaming is real time | 40 test procedures (~38 min mean, ~25 h) × 6 tiers ≈ 150 h stream time | Cholec80 mean duration |
| RQ3 one-factor conditions | 11 conditions × 25 h ≈ 275 h | §7.3 of pre-registration |
| Phase 1 dev / calibration videos 33–40 (clean + tiers for CP) | ≈ 30 h | |
| PhaKIR (8 videos) × 6 tiers | ≈ 40–60 h | |
| **Total stream time** | **≈ 500 h** | |
| Wall-clock with 16 parallel namespace pairs | ≈ 32 h | x264 veryfast at 854×480 ≈ 0.3 core per stream |
| Archived received streams | ≈ 500 h × ≤ 8 Mbps ≈ ≤ 1.8 TB (much less for low tiers) | pcap; decoded frames are not stored |
| Model inference at 1 fps | ≈ 1.8 M frames per model | ResNet-50 / Surgformer; GPU-hours modest |

Real-time streaming is the binding constraint, not GPU compute. Parallel namespaces must be checked for CPU contention, since contention could itself cause late frames. The check: run T0 in parallel and require zero freezes.

## 8. Out of scope
Adaptive bitrate controllers, congestion control (GCC/SCReAM), multipath/failover, command-path impairment, haptics.

---

## 9. Implementation notes (Phase 2, P2.2 — 2026-11-12)
Code: `src/network/`, `src/streaming/`, `src/features/`, `scripts/run_pipeline_pilot.py`; tests in `tests/`.

| Spec item | As implemented | Reason / status |
|---|---|---|
| NetEm backend (§2) | Kept as the production backend (`src/network/netem.py` builds the `tc` commands). **Added a seeded user-space UDP relay** (`src/network/relay.py`), the default for development and CI | The development sandbox has no `sch_netem` kernel module. The relay is bit-reproducible from its seed. The two backends must be cross-checked on one machine with NetEm before production runs |
| Jitter model | Time-correlated: AR(1) per 20 ms slot (φ = 0.8) with the configured SD; FIFO order kept | Independent per-packet jitter with FIFO ordering inflated median delay by about +105 ms at T5 (caught by `tests/test_network.py`) |
| Frame identity (§3) | RTP timestamp with `timestamp-offset=0`: frame *i* ↔ RTP ts *i* × 3600. The RTP header extension is not needed | Simpler and standard. Verified with a pixel barcode: 100% alignment at T0 |
| Raw frame format | `BGRx` into `appsrc` / out of `appsink` | 3-byte BGR rows at 854 px are padded by GStreamer; unpadded pushes produced flat grey video |
| Pre-emulator loss | Sender counts RTP packets (buffer-list aware); the relay socket uses 8 MB buffers; **new validation (d): relay-received = sender-sent** | Python relay socket overflow during keyframe bursts silently dropped about 1.5% of packets *before* the emulator, corrupting the ground-truth fate table |
| N1 loss | Reorder-robust: late packets close earlier gaps | Gap counting alone treated reordering as loss |
| Display clock (§4) | Reconstructed offline from the decode log (`src/streaming/display.py`) as a **timestamp-scheduled player** (revised 2026-12-05): tick *k* shows the newest decoded frame that has arrived and is due (frame index ≤ first + *k*); anchor = fastest of the first 25 frames; **playout delay = jitter-buffer latency + 40 ms**; analysis window ends at the last decoded frame | First version (2026-11-12): newest available frame, anchored on frame 0, fixed 80 ms margin. With RTX on, frame 0's start-up delay and normal arrival jitter produced hold/skip pairs counted as freezes (14 % of ticks at T0). A live sink with `sync=true` renders at timestamp + pipeline latency, which includes the full jitter-buffer latency |
| NACK/RTX (§3, §4) *(2026-12-05)* | `rtpbin` with the RTP/AVPF profile on both ends (also when RTX is off, so the conditions differ only in retransmission). Sender: `rtprtxsend` aux sender, pt 96 → 97, SSRC-multiplexed, **history 2 s, packet limit off**. Receiver: `do-retransmission=true`, `rtprtxreceive` aux receiver. RTCP to the receiver and RR/NACK back to the sender bypass the relay (unimpaired). Receiver logs every datagram before RTX restoration (pt, SSRC, original sequence number) and the jitter buffer's RTX counters and round-trip estimate | `rtprtxsend` keeps 100 packets by default (~0.1 s at 8 Mbps): older requests were silently ignored. A logging probe raising on RTX packets made GStreamer drop them; logging is now isolated. Validated by `tests/test_rtx_pipeline.py` and the pilot (check (e)) |
| Model tap (§4) *(2026-12-05)* | The receiver stores every decoded frame as a 448×252 JPEG (`decoded.pack`, row-aligned with `frames.csv`, ~15–20 kB per frame) and logs full-resolution blockiness and Laplacian variance per frame. Step *t* reads the frame shown at display tick 25·*t* (`src/features/model_tap.py`) | Display ticks are only known after the run, so all decoded frames are kept; storage is transient (delete after inference). Replaces the pcap re-decode plan of §6 for the relay backend |
| End-to-end delay *(2026-12-05)* | Sender `rtpbin rtcp-sync-send-time=false` (SR maps RTP time to the sender's NTP clock at capture); receiver `add-reference-timestamp-meta=true` records each frame's capture NTP time (`capture_ntp_ns`) next to its wall-clock arrival. N2 `e2e_delay_ms` = display time − capture time | Receiver-side, no sender log needed. Agrees with the manifest-based delay to a constant 1.5–4 ms; requires synchronised clocks (NTP/PTP) between machines |
| Received video for VMAF (RQ3) *(2026-12-05)* | `--save-video`: the receiver tees decoded frames into a lossless x264 (constant quantiser 0) Matroska file; `analysis.rq3.display_vmaf` rebuilds the 25 Hz display sequence and scores it against the due source frames with libvmaf | RQ3 runs only; deleted after scoring. A 15 s, 854×480 synthetic stream gives ~2.5 MB |
| Unknown payloads | Any `rtpbin` source pad other than the H.264 one is linked to a `fakesink` | An unlinked pad returned NOT_LINKED upstream, which stopped `udpsrc` and silently ended the stream (found when FEC packets arrived) |
| Namespaces for NetEm | Sender `--host`, receiver `--rtcp-host`; `scripts/netem_crosscheck.py` builds two network namespaces joined by a veth pair, with `tbf` + `netem` on the sender's egress only | Plumbing verified in the sandbox (T0 through the namespaces: 375/375 frames, RTCP-SR delay 27 ms median); `sch_netem` itself is missing there |
| Study orchestration | `scripts/run_study_streams.py`: resumable, parallel jobs on separate ports; validation per job (no pre-emulator loss, ≥ 90 % frames decoded); re-stream once, then drop and log; per-step table written next to the logs | Verified on two synthetic procedures × T0/T2 × RTX on/off (8/8 jobs, resume skips all) |
| CPU contention check (§7) | `--contention-check N` streams T0 in N parallel slots and requires zero freezes | Sandbox (2 cores): 2 parallel file-sourced streams pass. With the synthetic generator as source, 2 streams fail (relay pre-emulator loss, 74–81 % frames decoded), so the check must use real videos (`--contention-source`) |
| N1 with RTX | Loss and jitter from media packets (pt 96) only; bitrate from all bytes | RTX packets have their own SSRC and sequence space. N1 loss is network loss *before* recovery; recovery is in N2 (`rtx_req_W`, `rtx_ok_frac_W`, `rtx_rtt_ms`) |
| Stale content | Measured on synthetic video as the fraction of decoded frames whose barcode ≠ their RTP index | Decoder concealment shows older pixels under loss. This is a pipeline property to report, not an alignment failure |

### Open decision: RTX at high round-trip times (author; pre-registration amendment if changed)
Pilot evidence (`experiments/pilots/pipeline-synthetic/`, 2026-12-05): with the pre-registered jitter buffer of 100 ms, RTX recovers most loss at T1, T2 and T4 (RTX round trip 9–54 ms). At T3 (≈ 180 ms) and T5 (≈ 650 ms) almost no retransmission arrives in time, and residual loss is *higher* than with RTX off, because the jitter buffer's retransmission timers declare jitter-delayed packets lost early. A larger jitter buffer helps a little at T3 (400 ms: residual loss 1.60 vs 2.19 %, +330 ms delay). At T5 (1,300 ms) default timers cause a retransmission storm (14,555 retransmissions for ~200 lost packets) that makes everything worse. Options:
1. **Keep the pre-registered configuration** (fixed 100 ms buffer, RTX on). RTX then works on low-RTT tiers only, as it would in a latency-capped teleoperation system. The telemetry includes RTX success, so the monitor can see this. *Recommended: no amendment, and the behaviour is realistic.*
2. RTT-adaptive jitter-buffer latency with tuned retransmission timers (retry timeout, maximum retries, request limits). Closer to WebRTC behaviour, but it changes the delay profile of T3/T5 substantially and needs its own validation. Requires an amendment.
3. RTX off at T3/T5 only. Not recommended: the condition would no longer differ from the others in one factor only.

### Not yet implemented (open P2.2 items)
- **ULP-FEC secondary factor: sender works, receiver recovery does not yet.** The sender adds RFC 5109 parity packets (`rtpbin fec-encoders`, pt 100, `--fec PCT`). On the receiver, creating `rtpulpfecdec` in a Python signal handler crashed GStreamer at teardown, and declaring it through `rtpbin fec-decoders` does not instantiate it in 1.24.2: FEC packets reach the jitter buffer and nothing is recovered (T4, 20 % FEC: residual loss = network loss). Next step: a C-level check with `gst-launch-1.0`, or the `request-fec-decoder-full` signal.
- Jitter-buffer retransmission timers are GStreamer 1.24 defaults (relevant to the decision above).
- V1: NIQE, optical flow, backbone `feat_drift` and the learned `q2err` predictor (needs the phase model). Implemented so far: `freeze_px`, frame difference, Laplacian variance, gradient energy.
- V0 (needs the phase models, P2.3). N2 decoder concealment fraction (libavcodec does not expose it through `avdec_h264`; decoder warnings are logged instead).
- NetEm cross-check on a host with `sch_netem`.
