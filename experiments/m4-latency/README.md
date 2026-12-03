# M4 latency benchmark (sandbox CPU)

Produced by `python -m src.deploy.benchmark --out experiments/m4-latency --threads 2 --n 50` on the development sandbox (Intel Xeon @ 2.30 GHz, 2 threads, PyTorch 2.15, onnxruntime 1.32). Raw numbers: `latency.json`.

Latency does not depend on the weight values, so the untrained networks used here give valid timings. **Accuracy and calibration after INT8 can only be measured on the trained Cholec80 model** (`src/deploy/quantize.py::compare`, M4 exercise 4).

| Path (1 frame, 224 × 400) | p50 ms | p95 ms |
|---|---|---|
| ResNet-50, PyTorch FP32 | 100.8 | 127.3 |
| ResNet-50, ONNX Runtime FP32 | 62.3 | 68.2 |
| ResNet-50, ONNX Runtime INT8 (static, per-channel, QDQ) | 22.6 | 29.0 |
| Causal MS-TCN step, PyTorch | 1.2 | 1.7 |
| Causal MS-TCN step, ONNX Runtime | 0.19 | 0.28 |

Model file: 93.9 MB FP32 → 24.0 MB INT8. Best end-to-end path (INT8 backbone + ONNX TCN step): **29 ms p95**, inside both the 1 fps budget (1,000 ms) and a 25 fps budget (40 ms).

Caveats: the INT8 speed-up depends on the CPU's integer instructions (AVX-512 VNNI / AVX-VNNI); on other CPUs it can be much smaller. Two threads is a deliberately modest setting. Re-run on your own machine and record the numbers in the decision log.
