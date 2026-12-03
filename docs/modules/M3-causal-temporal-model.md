# M3: Causal Temporal Model (Stage 2)

**Goal:** turn the per-second backbone features from M2 into phase predictions that use *what happened before*, without ever looking at the future. We write a causal multi-stage temporal convolutional network (MS-TCN) from the papers, prove it is causal, run it frame by frame as a live system would, and train it on a CPU.

**Code:** `src/models/tcn.py`, `src/models/train_tcn.py`; temporal metrics in `src/evaluation/phase_metrics.py`
**Tests:** `tests/test_tcn.py` (6 tests, CPU, seconds)
**Demo (no data needed):** `python scripts/m3_synthetic_demo.py` → `experiments/pilots/m3-synthetic/summary.csv` and Figure 6
**Runs on:** your own computer. No GPU.

---

## 1. What a frame model cannot know
A frame classifier sees one image. Two problems follow:
1. **Flicker.** Smoke, a camera turn or an instrument leaving the view changes one second's prediction, so the output jumps between phases many times per minute. A real procedure has only 6–10 phase changes in total.
2. **Look-alike phases.** Gallbladder dissection and cleaning & coagulation both show the hook and bleeding tissue. What separates them is mostly *order*: cleaning comes after packaging. A single frame cannot know that.

A temporal model fixes both by reading the sequence of features up to now.

![Temporal context on synthetic data](../../figures/fig6-m3-temporal-context.svg)

*Synthetic features (no clinical data), built so that a frame classifier flickers and confuses two look-alike phases.* Results on 8 synthetic validation videos (`summary.csv`):

| Model | Frame accuracy | F1, gallbladder dissection | F1, cleaning & coagulation | Edit score | Predicted switches / h (truth ≈ 21) |
|---|---|---|---|---|---|
| Frame classifier | 0.79 | 0.60 | 0.62 | 3.7 | 664 |
| Causal MS-TCN, stage 1 | 0.98 | 0.96 | 0.98 | 43.1 | 55 |
| Causal MS-TCN, stage 2 | 0.98 | 0.96 | 0.97 | 58.6 | 40 |

Read it carefully. Accuracy hardly changes from stage 1 to stage 2, but the **edit score** (§6) rises and the number of switches falls: the second stage mainly removes short false segments. That is what the refinement stage is for. These numbers say the code works as designed; they say nothing yet about Cholec80.

## 2. Causal dilated convolutions
A 1-D convolution with kernel 3 looks at times t−1, t, t+1. That uses the future, which a live system doesn't have. Two changes make it usable online:

- **Causal padding.** Pad only on the left by (k−1)·d zeros, so output t sees inputs t−2d, t−d, t. (`CausalConv1d`)
- **Dilation.** Layer i uses dilation d = 2ⁱ: it looks 1, 2, 4, 8, … seconds back. The reach doubles with each layer, while each layer still has only 3 taps.

With kernel 3 and L layers, one stage sees **1 + 2·(2ᴸ − 1)** seconds. With L = 8 that is 511 s (8.5 minutes). Two stages chain: **1 + 2·510 = 1,021 s ≈ 17 minutes** of history for the final output. Cholec80 procedures last about 38 minutes on average, so the model sees a large part of the procedure, not all of it. Whether more history helps is an M4 ablation.

**Each layer** is a residual block: `x + Dropout(Conv1x1(ReLU(CausalDilatedConv(x))))`. The residual connection lets a layer learn a small correction instead of re-learning the whole representation, which keeps deep stacks trainable.

## 3. Proving causality instead of assuming it
A single wrong padding argument makes the model peek at the future. Offline accuracy then goes *up*, the bug looks like a success, and every number about online recognition is wrong. Two tests prevent this:

- `test_causality_future_cannot_change_the_past`: change the inputs after t = 69, and outputs 0–69 must stay identical (to 1e-6) while later outputs change.
- `test_receptive_field_matches_formula_and_reality`: change the input at one second, and record which outputs move. Nothing before it may move, nothing beyond the computed receptive field may move, and the second stage must reach further than the first.

## 4. Why several stages?
Stage 1 maps features to phase probabilities. Stage 2 receives **only stage 1's probabilities**, never the image features, and outputs refined probabilities. Because it can't re-read the image, it has to learn *temporal* structure: "a 3-second burst of clipping in the middle of dissection is noise", "packaging comes after dissection". Each stage gets its own loss (deep supervision), so every stage is pushed to be a good predictor.

## 5. The loss
Per stage, summed over stages:

```
weighted cross-entropy  +  λ · mean( min( (log p_t − log p_{t−1})², τ² ) )
```

- **Weighted cross-entropy:** median-frequency class weights (M1), as in TeCNO.
- **Smoothing term (from MS-TCN), λ = 0.15, τ = 4:** penalises the log-probabilities jumping between consecutive seconds. It is **truncated at τ²**, so a genuine phase change is penalised by a bounded amount rather than without limit. The t−1 term is detached, so the term pulls the present towards the past and not the reverse. It uses only t and t−1, so it is causal.
- `TCNConfig.tecno()` turns the smoothing term off (λ = 0). The TeCNO paper describes training with weighted cross-entropy alone, Adam at 5e-4. Use this preset for the reproduction run (§8), and the default for our own model. The difference is an M4 ablation.

## 6. Metrics that see flicker
Frame accuracy barely notices flicker: 30 one-second errors spread over an hour cost under 1 % accuracy, yet they produce 60 false phase changes. Two metrics expose this (`phase_metrics.py`):
- **Edit score** (MS-TCN): turn each sequence into its ordered list of segments, and compute 100 × (1 − normalised edit distance) between predicted and true segment lists. 100 means the same segments in the same order.
- **Predicted switches per hour**, compared with the ground truth's.

This matters for the study. A monitor that flags failures (RQ1) sees a flickering model as constantly failing; a smooth model fails in fewer, longer episodes.

## 7. Streaming: the same weights, one frame at a time
`model(x)` processes a whole recorded video at once, which is how we train and evaluate. A live system receives one feature vector per second. `StreamingMSTCN` keeps, for each dilated layer, a buffer of only its last (k−1)·d inputs. Each new frame costs the same, however long the surgery has run.

- Buffers start at zero, which reproduces the zero left-padding used in training. `test_streaming_equals_full_sequence` checks the outputs are identical (to 1e-5).
- On the synthetic demo, streaming matches the full-sequence output to 7e-7 and takes about **1.4 ms per frame** on the sandbox CPU (2 stages, 8 layers, 64 channels). The real-time budget at 1 fps is 1,000 ms, so the temporal model is not the bottleneck. M4 measures the whole chain (backbone + TCN, ONNX, INT8) against the budget.

## 8. Training on your computer
```bash
# after M2 has written features to Drive and you've downloaded them (~0.75 GB):
python -m src.models.train_tcn --features features/r50_run1 --frames frames --out runs/m3/tcn_default
python -m src.models.train_tcn --features features/r50_run1 --frames frames --out runs/m3/tcn_tecno --preset tecno
```
One sample is a whole procedure, so an epoch is 32 forward and backward passes. On a laptop CPU, expect seconds per epoch. Training stops early when validation macro-F1 (videos 33–40) has not improved for 15 epochs. The run writes `best.pt`, `history.csv`, `config.json` (including the receptive field) and per-video probabilities for videos 1–40 in `predictions/`. These probabilities become the V0 monitor features in P2.4.

Only `labels.csv` from M1 is needed next to the features; the FramePacks are not.

### The reproduction target, and why it's not a simple comparison
The TeCNO paper reports **88.56 ± 0.27 % accuracy** on Cholec80. Before comparing, note three differences:
1. **Split.** TeCNO used 40 training, 8 validation and 32 test videos. Our pre-registered split is 32 / 8 / 40. Less training data usually means slightly lower accuracy.
2. **What ± means.** TeCNO's ± is across training runs. Our video-level report gives the SD across videos, which is much larger. Report both: run 3 seeds and give the mean ± SD across seeds of the video-level mean accuracy.
3. **Which videos.** Do the reproduction check on validation videos 33–40 during development. Test videos 41–80 are evaluated once, with the frozen pipeline.

Expect to land within a few points of the paper, not on it. A large gap means a bug or a real difference (backbone quality, split), and finding which is part of the job. Record the comparison in the decision log.

## 9. Questions to check your understanding
1. Why does the 2-stage model with 8 layers per stage see 1,021 seconds and not 2 × 511 = 1,022?
2. A colleague's "online" TCN gets 95 % on Cholec80, well above TeCNO. What is the first thing you check?
3. Why does stage 2 receive probabilities rather than the 2048-d features?
4. Why is the smoothing loss truncated at τ? What would happen without the truncation?
5. Frame accuracy is unchanged between two models, but one has an edit score of 40 and the other 80. Which would you deploy, and why might the answer depend on how its output is used?
6. Why do the streaming buffers start at zero rather than holding the first frame's features?

<details><summary>Answers</summary>

1. Each stage's window includes the current second. Chaining two windows of 511 shares that second: 511 + 511 − 1 = 1,021.
2. Causality: padding on both sides (`padding='same'`), a bidirectional component, or normalisation using statistics of the whole video. Run the future-perturbation test on their model.
3. If it could see the features, it could simply redo stage 1's job. With only probabilities, its only useful input is how predictions evolve over time, so it learns temporal structure.
4. A real phase change produces one large jump in log-probability. Without truncation the squared penalty is unbounded, so the model learns to delay or blur transitions. With truncation, the cost of a real transition is capped.
5. Usually the edit-80 model: fewer false phase changes, so fewer false alarms for anything downstream that reacts to phase changes (a monitor, a display, a decision-support trigger). If only per-second labels were used, the difference would matter less.
6. Training pads with zeros on the left, so the trained weights expect zeros "before the start". Starting buffers with anything else makes streaming outputs differ from what was validated.
</details>

## 10. Your turn
Record results in the [decision log](decision-log.md).

1. **(No data needed)** Run `python scripts/m3_synthetic_demo.py`. Then change `lookalike` in `src/data/synthetic_features.py` from 0.9 to 0.99. How do the frame classifier's and the TCN's F1 on the two look-alike phases change? Explain why one degrades and the other mostly doesn't.
2. **(No data needed)** Break causality on purpose: in `CausalConv1d.forward`, pad `(self.left // 2, self.left - self.left // 2)` instead of `(self.left, 0)`. Which tests fail? Rerun the demo: does accuracy go *up*? Why is that the dangerous part? Revert afterwards.
3. **(Real data)** Train the default and the `tecno` preset with 3 seeds each. Compare validation accuracy, macro-F1, edit score and switches per hour. Does the smoothing term earn its place?
4. **(Real data)** Look at the two phase pairs you wrote down in M2 as most confused by the frame model. Does the TCN fix them? Plot one validation video as in Figure 6 (the plotting code is in the demo script).
5. **(Real data)** Measure the receptive field you actually need: train with `n_layers` = 6, 8 and 10 (127, 511 and 2,047 s per stage). Where does validation macro-F1 stop improving?
