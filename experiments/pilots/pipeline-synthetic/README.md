# Pilot P2.2: Media-pipeline validation on synthetic video

**Runs:** 2026-12-05 (RTX implemented; supersedes the 2026-11-12 RTX-off pilot) · **Data:** synthetic barcoded video only (no clinical data, no AI model) · **Script:** [`scripts/run_pipeline_pilot.py`](../../../scripts/run_pipeline_pilot.py) · **Results:** [`summary.csv`](summary.csv) (T0–T5, RTX on and off), [`summary_jb_sensitivity.csv`](summary_jb_sensitivity.csv) (larger jitter buffers at T3/T5), [`summary-2026-11-12-legacy-no-rtcp.csv`](summary-2026-11-12-legacy-no-rtcp.csv) (first pilot, kept for the record)

![Pilot results](../../../figures/fig5-pipeline-pilot.svg)

## Setup
Real GStreamer 1.24.2 RTP/H.264 over localhost UDP:
- **Sender:** x264 (zerolatency, GOP 25, CBR at the tier rate) → `rtpbin` (RTP/AVPF profile) with an `rtprtxsend` aux sender (RFC 4588, SSRC-multiplexed, payload type 97, 2 s history).
- **Forward path:** a seeded user-space impairment relay (pre-registered conditions T0–T5). Retransmissions travel the same forward path, so they can be lost or delayed too.
- **Reverse path:** RTCP receiver reports and NACKs go straight to the sender, unimpaired (pipeline-spec §2, as in VISTA).
- **Receiver:** `rtpbin` with jitter buffer 100 ms and `do-retransmission`, an `rtprtxreceive` aux receiver, then `avdec_h264`.
- **Display:** reconstructed offline as a timestamp-scheduled 25 Hz player with playout delay = jitter-buffer latency + 40 ms (§ "Display model" below).

40 s (1,000 frames) per run; each condition run with RTX on (pre-registered primary) and RTX off (sensitivity), same impairment seed.

## Validation checks (pipeline-spec §6)
| Check | Result |
|---|---|
| (a) T0 passthrough reproduces the source up to codec quantisation | **Pass**: PSNR 37.3 dB, 1,000/1,000 frames, no freezes, in both RTX modes |
| (b) Realised loss ≈ configured | **Pass (directionally)**: T2 0.43–0.45 vs 0.5 %, T3 2.13–2.19 vs 2.0 %, T4 1.37–1.38 vs 1.5 %, T5 0.60–0.62 vs 0.5 %. With ~100 loss bursts per 40 s run the sampling error is about ±10 %; the tolerance must be judged on full-length procedures |
| (c) Frame-index alignment 100 % at T0 | **Pass**: barcode = RTP-derived index for every frame |
| (d) No loss before the emulator | **Pass**: sender-counted RTP packets (media + retransmissions) = relay-received packets in every run |
| (e) RTX works end to end *(new)* | **Pass**: NACKs reach the sender, retransmissions arrive with their original sequence number, the jitter buffer uses them; residual loss falls below network loss (also an automated test, `tests/test_rtx_pipeline.py`) |

## What the pilot found

**1. Retransmission helps exactly where the round trip fits inside the jitter buffer.**

| Condition | RTX round trip | Residual loss, RTX on / off | Stale content, on / off | Freeze ticks, on / off |
|---|---|---|---|---|
| T2 5G urban | 54 ms | 0.15 / 0.45 % | 1.6 / 8.6 % | 0.1 / 1.4 % |
| T4 LEO | 40 ms | 0.30 / 1.37 % | 1.5 / 16.5 % | 1.1 / 4.8 % |
| T3 4G rural | 180 ms | 3.50 / 2.19 % | 12.6 / 24.0 % | 10.2 / 10.8 % |
| T5 GEO | 649 ms | 1.90 / 0.62 % | 19.8 / 17.9 % | 11.7 / 17.0 % |

At T2 and T4 (round trip 40–55 ms, jitter buffer 100 ms), RTX recovers most lost packets: residual loss drops 3–5×, stale content and freezes drop sharply, at a cost of about 13 ms extra delay. At T3 and T5 the round trip exceeds the 100 ms jitter buffer, so almost no retransmission arrives in time (7 and 0 used). Residual loss is then *higher* with RTX on: with retransmission enabled, the jitter buffer declares packets lost on its retransmission timers, earlier than its latency deadline, so packets that were only delayed by jitter count as lost and arrive late (316 late packets at T3, none without RTX). Freezes and stale content still differ between modes, for reasons not yet separated.

**2. A bigger jitter buffer is not a simple fix** (`summary_jb_sensitivity.csv`). With 400 ms at T3, RTX recovers some packets (111 used; residual loss 1.60 vs 2.19 % without RTX), at about +330 ms delay. With 1,300 ms at T5, the jitter buffer issues about 23,000 retransmission requests for roughly 200 lost packets; the resulting 14,555 retransmissions overload the 10 Mbps link, and residual loss rises to 7.8 % with 26 % freeze ticks. This is a retransmission storm caused by default jitter-buffer timers at long round trips. **This is a decision for the author** (pipeline-spec §9, "Open decision: RTX at high round-trip times").

**3. Three silent pipeline faults were caught and fixed** (pipeline-spec §9):
- `rtprtxsend` keeps only 100 packets by default, about 0.1 s of video at 8 Mbps. Requests for anything older were silently ignored, which disabled RTX at T3/T5 even with large jitter buffers. History is now time-based (2 s).
- The receiver's packet-logging probe raised an exception on retransmitted packets, which made GStreamer drop them. Logging is now isolated and can never drop a packet.
- The display model inherited the start-up delay of frame 0 and showed the newest available frame, even one ahead of schedule. Arrival jitter then produced hold/skip pairs counted as freezes (14 % of ticks at T0 with RTX on). It is now a timestamp-scheduled player anchored on the fastest of the first 25 frames, with playout delay = jitter-buffer latency + 40 ms.

**4. Receiver features see retransmission.** New N2 features `rtx_req_W`, `rtx_ok_frac_W` and `rtx_rtt_ms` come from the jitter buffer. N1 loss now counts media packets only, so it measures network loss before recovery; retransmitted bytes still count in the received bitrate.

## Display model (changed 2026-12-05)
A live GStreamer sink with `sync=true` renders each frame at its timestamp plus the pipeline latency, and the jitter buffer contributes its full latency to that. The offline display therefore schedules tick *k* at anchor + *k*/25 s, with the anchor set by the fastest of the first 25 frames plus playout delay (jitter-buffer latency + 40 ms for decoding). It shows the newest decoded frame that has arrived *and is due*; otherwise it holds the previous frame (a freeze). The first pilot's fixed 80 ms margin with a newest-frame display overstated freezes, so its freeze numbers (19–38 % at T2–T5) are superseded by the table above.

## Limits
- 40 s runs are too short for tight loss-rate validation; full procedures (~38 min) will be.
- The reverse RTCP path is unimpaired, so the RTX round trip is roughly the one-way forward delay. A real network would roughly double it, making RTX even less effective at T3/T5.
- Jitter-buffer retransmission timers are GStreamer defaults. Tuning them (retry timeout, maximum retries) could reduce the late-loss and storm effects; that is part of the open decision.
- The freeze definition (display holds at 25 Hz) differs from VISTA's (decode-failure events), so freeze rates are not comparable with VISTA's.
- Synthetic video (moving texture) compresses differently from surgical video.

## Reproduce
```bash
python scripts/run_pipeline_pilot.py --conds T0,T1,T2,T3,T4,T5 --seconds 40 --raw /tmp/pilot_raw             # RTX on and off
python scripts/run_pipeline_pilot.py --conds T3 --seconds 40 --raw /tmp/pilot_raw --jb-latency 400 --out /tmp/s400
python scripts/run_pipeline_pilot.py --conds T5 --seconds 40 --raw /tmp/pilot_raw --jb-latency 1300 --out /tmp/s1300
python scripts/run_pipeline_pilot.py --conds T0,T1,T2,T3,T4,T5 --raw /tmp/pilot_raw --reanalyse             # re-analyse logs only
```
About 12 minutes for the main pilot. Raw logs (~60 MB) are not committed; the summaries are.
