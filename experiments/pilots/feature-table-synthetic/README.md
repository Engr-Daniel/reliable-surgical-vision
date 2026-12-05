# Feature-table demo (P2.4): from live stream to monitor features

**Date:** 2026-12-05 · **Data:** synthetic barcoded video only (no clinical data, no phase model) · **Script:** [`scripts/feature_table_demo.py`](../../../scripts/feature_table_demo.py)

Streams 30 s of synthetic video through T0 (clean) and T4 (LEO, RTX on), then runs the whole receiver-side chain: receiver logs → timestamp-scheduled 25 Hz display → 1-fps model taps (the frames the phase model would see, read from the receiver's `decoded.pack`) → one feature row per step.

| File | Content |
|---|---|
| `T0_steps.csv`, `T4_steps.csv` | 30 steps each: keys (`step`, `tick`, `t_s`, `src_idx_shown`, `src_idx_due`) and V1, N1, N2 features |
| `summary.json` | frames decoded, number of feature columns per monitor input set, means of selected features |

What it shows:
- **The chain runs end to end** on real GStreamer output: 750/750 frames decoded at T0, 747/750 at T4.
- **Monitor input sets are separated by prefix:** the video-only monitor A gets 10 V1 columns here (V0 needs the phase model); the full monitor B gets 25 (V1 + N1 + N2). No key column is ever a feature (tested).
- **Network features respond to T4 and stay quiet at T0:** loss fraction 0 vs 1.6 %, jitter-buffer losses 0 vs 1.4 per second, about 35 retransmission requests per second with 38 % used in time.
- **Pixel features barely move at T4 with RTX on.** Mean NIQE (fitted on T0's decoded frames) is 5.66 vs 5.68; blockiness and freeze fractions are similar. With retransmission working, little damage reaches the pixels. This is the situation where telemetry could add information that pixels lack, the core of RQ1.

V0, `feat_drift` and `q2err` need the trained phase model; their code and tests are in place (`src/features/model_features.py`, `temporal_pixel.py`, `q2err.py`).
