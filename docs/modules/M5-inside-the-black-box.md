# M5: Inside the Black Box

**Goal:** look inside the trained models to see *how* network damage turns into wrong predictions: where the image model looks, at which layer damage changes its internal representation, what information each layer carries, and how a frozen display travels through the temporal model. This is the mechanistic side of RQ3.

**Code:** `src/interpret/` (`gradcam.py`, `degrade.py`, `representations.py`, `temporal.py`)
**Tests:** `tests/test_interpret.py` (7 tests, CPU, ~5 s)
**Demo (no data needed):** `python scripts/m5_temporal_demo.py` → Figure 7 and `experiments/pilots/m5-synthetic/`
**Notebook (real data):** `notebooks/M5_inside_the_black_box.ipynb` (Colab or your computer; a GPU is optional)

**Status of the results:** all M5 analyses are **exploratory** and use **validation videos 33–40 only**. They generate explanations and hypotheses; they do not test the pre-registered hypotheses, and they never feed back into pre-registered choices without an amendment.

---

## 1. Four questions, four tools
| Question | Tool | What a useful answer looks like |
|---|---|---|
| Where in the image does the model look, and does damage move its attention? | Grad-CAM + attention shift | Attention on instruments and the target tissue; damage moves it to artefacts (band edges, blocks) |
| At which layer does damage change the internal representation? | Linear CKA, clean vs damaged, per layer | A curve over layers 1 → 4 → pooled feature for each damage type and severity |
| What can each layer "tell"? Does the model *know* its input is damaged? | Linear probes with control tasks | Phase readable late; damage readable early, and perhaps still from the pooled feature |
| How does a frozen display propagate through time? How far back does the model really look? | Freeze injection, effective receptive field | Error during the freeze, recovery after it, and the lags that carry the weight |

## 2. Grad-CAM, and why you must test an explanation (`gradcam.py`)
Grad-CAM weights each feature map of the last convolutional block (layer4) by how much it raises the class score: weight = spatial mean of the gradient, map = ReLU(weighted sum of feature maps), upsampled to the image. One forward and one backward pass; no retraining.

**Explanations can look convincing and explain nothing.** Adebayo et al. (2018) showed some saliency methods produce nearly the same maps for a trained network and a network with random weights: the map then reflects edges in the image, not what the model learned. `randomisation_check` re-initialises layer4 and the phase head and measures the rank correlation between old and new maps. A high correlation (above ~0.8) means: don't trust these maps. Grad-CAM usually passes this test; *checking* is the point.

Two implementation details that matter:
- **Hooks are registered for one call only** and removed afterwards. Leaving a gradient hook on a model breaks later `no_grad` code and model copying. This was a real bug found by the tests.
- **An all-zero map** (the ReLU removed every positive contribution) has no ranking. It is counted as degenerate, not scored as correlation 0.

`cam_shift` compares maps of the same frame clean and damaged: rank correlation, and the overlap (IoU) of the top-20 % regions.

## 3. Controlled damage (`degrade.py`)
The pre-registered study uses frames decoded from the real impaired stream. For looking inside the model we need damage we can **dial up step by step**, so M5 uses four analysis instruments, each at severities 1–4:

| Kind | Imitates | Control? |
|---|---|---|
| `jpeg` | Blocking and ringing at low bitrate | |
| `blur` | Lost fine detail (low bitrate, low-resolution layers) | |
| `conceal` | Bands copied from the previous frame: what a decoder shows when it hides lost packets | |
| `noise` | Sensor-like noise | Yes: not a network effect |

Each severity step lowers PSNR (tested). But equal PSNR does not mean equal harm, and the notebook checks exactly that: which damage flips the most predictions *per dB lost*? That is RQ3's question ("does the mechanism matter at matched quality?") in miniature.

## 4. Representation drift with linear CKA (`representations.py`)
Run the same 400 validation frames through the backbone clean and damaged, record each stage's activations (layer1–4, pooled to a coarse 2 × 4 grid, plus the 2048-d pooled feature), and compare them per layer with **linear CKA** (centred kernel alignment):

CKA(X, Y) = ‖YᵀX‖²_F / (‖XᵀX‖_F · ‖YᵀY‖_F), with columns centred.

- 1 = the same representation up to rotation and uniform scaling; near 0 = unrelated. It also compares representations of different widths. All three properties are tested.
- Why not just correlate the numbers? A network can rotate information among its channels without changing what it means. CKA ignores that and measures whether the *geometry* (which frames are similar to which) is preserved.

How to read the curves: early layers react to pixels, so blur and noise should drop CKA early. Concealment bands are large structured changes, so they may survive into deep layers. The most important point is the **pooled feature**, since that is all the temporal model sees. If it barely drifts, M3 is protected; if it drifts a lot, predictions are at risk.

## 5. Linear probes, done properly
A linear probe is a logistic regression trained on a layer's activations to predict some property. If it succeeds, the property is *linearly readable* there. Two rules keep probes honest:
1. **Procedure-grouped cross-validation.** Frames from one video are never on both sides of a split; otherwise the probe can recognise the *video* rather than the property.
2. **A control task** (Hewitt & Liang, 2019). Train the same probe on labels shuffled *within each video*. A probe that scores well on the control is memorising. Report **selectivity** = real score − control score.

Two probes in the notebook:
- **Phase**, per layer: where does phase information appear?
- **"Is this frame damaged?"**, per layer, on a 50/50 mix of clean and concealment-damaged frames. If the pooled feature still carries a readable damage signal, the model "knows" when its input is bad, and a monitor could read that from inside the model without any network telemetry. That would be a strong video-only baseline that RQ1's telemetry has to beat.

## 6. A frozen display in the temporal model (`temporal.py`)
When the display freezes, the backbone sees the same frame again and again, so its feature is constant. `freeze_response` injects such a freeze (seconds t₀ … t₀+L−1 repeat the feature at t₀−1) and measures, per stage and second, the total-variation distance between the frozen-run and clean-run predictions.

![Freeze propagation on synthetic features](../../figures/fig7-m5-freeze-propagation.svg)

*Synthetic features (no clinical data). Left and centre: one validation video, freeze starting 60 s into its longest phase. Right: cumulative share of the input gradient by lag.*

What the synthetic demo shows (8 validation videos; `experiments/pilots/m5-synthetic/freeze_response.csv`):

| Freeze | Stage | Mean distance during freeze | Predictions changed during freeze | Mean recovery after freeze |
|---|---|---|---|---|
| 5 s | 1 | 0.017 | 0 % | 34 s |
| 5 s | 2 (output) | 0.001 | 0 % | 16 s |
| 30 s | 1 | 0.035 | 0 % | 133 s |
| 30 s | 2 (output) | 0.001 | 0 % | 109 s |
| 120 s | 1 | 0.075 | 5.0 % | 174 s |
| 120 s | 2 (output) | 0.021 | 1.4 % | 175 s |

Four observations to look for again on real data:
1. **Causality, visible.** Nothing changes before the freeze starts (also a test).
2. **The second stage damps short freezes.** For 5–30 s freezes the output barely moves, because stage 2 has learned that phases don't change abruptly. Long freezes eventually get through.
3. **Echoes at powers of two.** After the freeze ends, the distance rises again roughly 128 and 256 s later. Those are the dilated taps (dilations 64, 128, …) re-reading the frozen stretch as it passes their position. The recovery times (often just over 128 or 256 s) follow the same pattern. This is a property of the architecture, not of the data, and a concrete example of mechanistic understanding.
4. **Effective vs theoretical receptive field.** The output can in principle depend on 1,021 s of history, but 90 % of the gradient mass lies within the last **332 s** (stage 1 alone: 280 s), and half within 104 s. The staircase steps in the right panel are the dilation lags again.

The *effective* receptive field (Luo et al., 2016) is measured, not computed: average |∂ logit_t / ∂ x_{t−k}| over time points, normalised over lags k. It tells you what history actually matters. It also suggests an M4 experiment: if 90 % of the weight is within ~5 minutes, does a 10-layer model really help?

## 7. Questions to check your understanding
1. Grad-CAM maps for your model correlate 0.92 with the maps of a randomised copy. What do you conclude, and what do you do?
2. Why use CKA instead of the mean absolute difference between clean and damaged activations?
3. Your damage probe on the pooled feature reaches AUROC 0.95, and the control task 0.50. What does that mean for RQ1?
4. Why must probe cross-validation be grouped by video?
5. Why does a 30 s freeze barely move the stage-2 output while it moves stage 1?
6. Where do the "echoes" about 128 and 256 s after a freeze come from?
7. Why are these analyses labelled exploratory, and why only on 33–40?

<details><summary>Answers</summary>

1. The maps mostly reflect the image (edges, contrast), not what the model learned. Don't interpret them. Try a different layer or method, and run the check again before showing any map.
2. Activations can change in ways that don't change their meaning (channel rotations, rescaling). CKA compares the similarity structure between frames, which is what downstream layers use, and works across layer widths.
3. The backbone's own features carry a strong, linearly readable signal that the frame is damaged. A video-only monitor using internal features could detect damage well, so telemetry has to add information beyond this to show value: a stronger, fairer baseline.
4. Frames of the same video share appearance (patient, lighting, camera). Without grouping, the probe can identify the video and its label distribution instead of the property: leakage that inflates probe scores.
5. Stage 2 sees only stage-1 probabilities and learned that phases don't flip back and forth within seconds. A short constant input looks like the noise it learned to smooth away. A long freeze looks like a real change.
6. The dilated convolutions read inputs at fixed offsets (64, 128, 256 s, …). When the frozen stretch passes one of these offsets, that layer reads the frozen features again, so the prediction is disturbed again.
7. They were not pre-registered, so their results generate hypotheses rather than test them. Using only validation videos keeps the test set untouched for the confirmatory analysis.
</details>

## 8. Your turn
Record results in the [decision log](decision-log.md).

1. **(No data)** Run `python scripts/m5_temporal_demo.py`. Change `n_layers` in its `TCNConfig` to 6 (receptive field 127 s per stage). Do the echoes move? Does recovery get faster? Explain with the dilation sizes.
2. **(No data)** In `tests/test_interpret.py`, make the damage signal in `test_probe_is_grouped_and_selective` weaker (2.0 → 0.2). At what strength does the probe stop working?
3. **(Real data)** Run the notebook. For each damage type, which layer shows the first large CKA drop? Does the pooled feature drift more or less than layer4?
4. **(Real data)** Which damage type flips the most predictions per dB of PSNR lost? What does that suggest for RQ3?
5. **(Real data)** Is "damaged" readable from the pooled feature? Write down the AUROC and selectivity: this is a candidate V0 monitor feature for RQ1, and the pre-registered monitor should be compared against it.
6. **(Real data)** Compare the freeze response on real features with the synthetic one. Are the echoes there? Is the effective receptive field shorter or longer?
