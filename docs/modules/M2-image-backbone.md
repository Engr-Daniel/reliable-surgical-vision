# M2: Image Backbone (Stage 1)

**Goal:** fine-tune an ImageNet ResNet-50 on single 1-fps Cholec80 frames to recognise the surgical phase and the visible tools. Then export one 2048-number feature vector per second of every video. These features are the input of the temporal model in M3.

**Code:** `src/models/backbone.py`, `transforms.py`, `train_backbone.py`, `export_features.py`; `src/evaluation/phase_metrics.py`
**Tests:** `tests/test_models.py` (8 tests, CPU, synthetic data). They include an exact-resume test and an overfit-one-batch test.
**Notebook:** `notebooks/M2_train_backbone.ipynb` (Colab T4)

---

## 1. Where this fits
Phase recognition needs two things: *what is visible now* (instruments, tissue, smoke, the specimen bag) and *what happened before* (you can't be cleaning before clipping). We split these into two models, as TeCNO does:

1. **Stage 1 (this module):** a frame classifier learns visual appearance. It sees one image and knows nothing about time.
2. **Stage 2 (M3):** a causal temporal network reads the sequence of stage-1 features and adds temporal context.

The split is also a compute decision. Stage 1 needs a GPU, for a few hours. Stage 2 runs on a CPU once features exist. So every later experiment (tuning, ablations, analysis) can run on your own machine.

## 2. Why ResNet-50?
- It is the backbone of TeCNO and most Cholec80 phase-recognition baselines. Using it makes our numbers comparable with the literature, which matters more here than squeezing out the last point of accuracy.
- It is small enough to fine-tune on a free T4 at batch 64 with mixed precision.
- Its 2048-d pooled feature is a well-understood representation. M5 looks inside it (Grad-CAM, representation drift under network damage).

A newer backbone (ConvNeXt, ViT) is a legitimate M4 ablation, not the default.

## 3. Transfer learning, done properly
ImageNet has no surgery in it. But its early layers learn edges, textures and colour blobs that transfer to any natural image. We therefore start from pre-trained weights and fine-tune **all** layers, with three refinements (`PhaseToolNet.param_groups`):

| Choice | Why |
|---|---|
| **Discriminative learning rates:** trunk 1e-4, new heads 1e-3 | The heads start random and must move far; the trunk is already good and should move gently, or it forgets what made it useful |
| **No weight decay on biases and BatchNorm parameters** | Decay pulls weights towards zero to limit complexity. For BN scale/shift and biases that makes no sense and slightly hurts accuracy |
| **Dropout 0.2 before the heads** | Mild regularisation where the network is most likely to memorise |

**BatchNorm** keeps running statistics of activations. In training mode it normalises with the current batch; in `eval()` mode it uses the running averages. Forgetting `model.eval()` at validation or export time is a classic silent bug: predictions then depend on what else is in the batch. `predict()` and `export()` both call `eval()`.

## 4. Inputs and augmentation (`transforms.py`)
- **224 × 400, not 224 × 224.** Laparoscopic frames are 16:9, and instruments enter from the left and right edges. A centre square crop throws away exactly the regions where tools appear. ResNet ends with global average pooling, so it accepts any input size.
- **Augmentations:** random resized crop (80–100 % of the area), rotation up to 8°, mild colour jitter. They imitate camera movement and the white-balance and lighting differences between operating rooms.
- **No horizontal flip by default.** Instrument ports sit in consistent positions, so a mirrored scene is one the model would never meet. Whether flipping helps anyway is an empirical question: a Your turn exercise.
- **No synthetic blur, blocking or freezes.** The network experiments must measure a model *trained on clean video*, as the pre-registration says (§4). Training with damage augmentation is M6, and is labelled exploratory.
- **ImageNet normalisation** (mean/std per channel), because the pre-trained weights expect inputs on that scale.

## 5. The loss
```
loss = CE_weighted,smoothed(phase) + 1.0 × BCE(tools)
```
- **Median-frequency class weights** (from M1). Without them, the network can reach high accuracy while rarely predicting the short phases (clipping & cutting, cleaning & coagulation).
- **Label smoothing 0.05.** Targets become 0.95 / 0.0083 instead of 1 / 0. This stops the network driving logits to extremes. It usually improves calibration, which matters because RQ2 is about uncertainty.
- **Tool head (multi-task).** Tool presence is strongly tied to phase: the clipper means clipping, the specimen bag means packaging. Predicting tools forces the backbone to look at the instruments. The tool head is discarded after training; only the shared features go to M3.

## 6. Optimiser and schedule
**AdamW** decouples weight decay from the adaptive gradient step (plain Adam with L2 effectively decays less for parameters with large gradients). **Warm-up for 500 steps** then **cosine decay** to zero:
- warm-up because the heads start random and Adam's moment estimates are unreliable in the first steps. A full learning rate at step 0 can push the pre-trained trunk into a bad region;
- cosine because it decays smoothly and needs no hand-picked milestones.

**Gradient clipping at norm 2.0** guards against a single bad batch causing a huge update.

## 7. Making a T4 fast: mixed precision and channels-last
- **Mixed precision (`torch.autocast` fp16).** Convolutions and matrix multiplies run in half precision on the T4's tensor cores; numerically sensitive operations (softmax, losses, reductions) stay in fp32. Our losses are computed on `.float()` logits for that reason.
- **Gradient scaling (`GradScaler`).** Small fp16 gradients underflow to zero. The scaler multiplies the loss before `backward()`, divides the gradients afterwards, and skips steps whose gradients overflowed.
- **Unscale before clipping.** Clipping must see the *true* gradient norm, so we call `scaler.unscale_(opt)` before `clip_grad_norm_`. Clipping scaled gradients would clip against a meaningless threshold.
- **Channels-last memory layout** lets cuDNN pick faster tensor-core kernels for convolutions.

Notebook cell 5 *measures* the effect of each on your T4 (images/s and peak memory). Record the numbers in the decision log. Don't trust claims from blog posts, including this one.

## 8. Training on a machine that disappears (`train_backbone.py`)
Free Colab disconnects after idle time or about 12 hours. The trainer is built so that this costs minutes, not the run:
- **Checkpoints to Drive** every 500 steps and at each epoch end. They hold the model, optimiser, scheduler, AMP scaler, **random-number-generator states**, and the position inside the epoch.
- **Atomic writes:** the checkpoint is written to `.tmp` and renamed. A disconnect mid-write can't corrupt `last.pt`.
- **Deterministic batch order:** the order of epoch *e* is a pure function of (seed, *e*). After a resume, training continues with the exact batches it would have seen.
- **The proof is a test.** `test_resume_is_exact` trains once without interruption, and once interrupted after 3 steps and resumed in a fresh `Trainer`. The final weights match to 1e-6. (Bit-exactness holds with `num_workers=0`. With background workers, batch order is still identical but random augmentations differ after the resume point.)
- **Data is copied from Drive to local disk first.** Training reads frames in random order; random reads through the Drive mount are slow, and one sequential copy of the FramePacks is fast. This is why M1 packs frames into a few large files.

## 9. Validation and early stopping
- Validation uses **videos 33–40 only**; test videos 41–80 are never used here.
- Early stopping monitors **macro-F1** (the mean F1 over phases), not accuracy. Accuracy is dominated by the two long phases; macro-F1 drops sharply if a short phase is missed. Patience is 4 epochs, and `best.pt` keeps the best epoch.
- **Validation NLL is logged too.** A common pattern is that F1 keeps improving while NLL starts rising: the model is becoming *over-confident*. Watch for this; it is a calibration story for RQ2.

### Metric conventions (`phase_metrics.py`)
Cholec80 papers compute "accuracy" and "F1" in different ways, and the differences change the numbers by several points. We report both conventions, labelled:
- **frame-level:** all validation frames pooled;
- **video-level:** metric per video, then mean ± SD across videos (the usual Cholec80 convention).

A phase that does not occur in a video is excluded from that video's macro-average rather than counted as F1 = 0. Tool presence is scored as mean average precision (mAP). `test_phase_report_known_values` checks these by hand-computed examples.

## 10. Two sanity checks before any long run
1. **Look at the data the model sees** (notebook cell 3): an augmented batch, de-normalised, with its labels. This catches wrong normalisation, swapped colour channels, wrong labels and too-aggressive crops in seconds.
2. **Overfit one batch** (`overfit_one_batch`, cell 4): a correct pipeline can drive the loss on 16 fixed images close to zero. If it can't, something is broken, and a 2-hour run would only have hidden it. The CPU test does the same on synthetic frames.

## 11. Feature export (`export_features.py`)
For each video: `videoNN.npy`, a (T × 2048) float16 array, one row per second, aligned with `videoNN.labels.csv`; plus `videoNN.probs.npz` with the frame model's phase and tool probabilities. Writing is atomic and skips finished videos. `test_export_alignment` checks row counts against the labels.

**Important caveat: in-sample features.** The backbone was trained on videos 1–32, so their features are cleaner and more confident than features of unseen videos. M3 trains its temporal model on these features, as TeCNO does, so the temporal model learns from slightly *too good* inputs. This is a known limitation of two-stage training. M4 measures its cost by comparing against cross-fitted backbones (features for each training video produced by a backbone that did not see it).

## 12. What to look at in your results
- **Learning curves:** is the train–validation gap widening (over-fitting)? Did early stopping fire? Does NLL rise while F1 improves?
- **Confusion matrix:** frame models typically confuse phases that look alike but differ in *time*: e.g. gallbladder dissection vs cleaning & coagulation, both with the hook and bleeding tissue. These confusions are exactly what M3 should fix. Note them now so you can check later.
- **Per-phase F1:** the shortest phases will be weakest.
- **Throughput:** if images/s is far below the AMP benchmark of cell 5, the GPU is waiting for data (JPEG decoding on Colab's 2 CPU cores). Try `num_workers=4` or smaller images.

## 13. Questions to check your understanding
1. Why does fine-tuning use a 10× lower learning rate for the trunk than for the heads?
2. What goes wrong if you clip gradients *before* `scaler.unscale_()`?
3. Accuracy on validation is 85 % but macro-F1 is 60 %. What does that tell you?
4. Why would features for video 5 be "better" than features for video 50, and why does that matter for M3?
5. Your loss on one fixed batch stays flat at ~2.0 (≈ ln 7 + tool term). Name three possible causes.
6. Why don't we add blur and compression artefacts as augmentation, when the whole project is about degraded video?

<details><summary>Answers</summary>

1. The trunk already contains useful features; large updates destroy them (catastrophic forgetting). The heads are random and must learn from scratch.
2. Clipping sees gradients multiplied by the loss scale (e.g. 65,536×), so nearly every step is clipped hard, and the effective learning rate shrinks by orders of magnitude.
3. The model is good on the long phases and poor on at least one short phase. Look at per-phase F1 and the confusion matrix.
4. Video 5 was in the backbone's training set. The temporal model learns from features that are cleaner than those it will see at test time, so it may over-trust the frame model.
5. Labels not matching images (misalignment, wrong column), learning rate far too small or too large, the model stuck in `eval()` with frozen weights, `zero_grad` missing or in the wrong place, inputs not normalised (e.g. raw 0–255).
6. The experiments ask how a model trained on clean video behaves when the network degrades the video (pre-registration §4). Training on damage would change the model under test. M6 studies it separately, as exploratory work.
</details>

## 14. Your turn
Record each result in the [decision log](decision-log.md), with the run name and the validation numbers.

1. **Read the AMP benchmark.** Run notebook cell 5. What speed-up does fp16 give on your T4, and what does channels-last add? Is it close to 2×?
2. **Flip or not?** Train a second run with `Config(hflip=0.5, epochs=6)` and compare validation macro-F1 with an equally short run without flip. Was the intuition in §4 right?
3. **Is the tool head worth it?** Run with `tool_loss_weight=0.0`. Compare validation macro-F1 and the confusion matrix.
4. **Find the confusions.** From your best run's confusion matrix, write down the two most-confused phase pairs. You'll check in M3 whether temporal context fixes them.
5. **(CPU, no data needed)** Break the pipeline on purpose: in `tests/test_models.py::test_overfit_one_batch`, shuffle the labels within the batch before training. Does the test still pass? What does that tell you about what this sanity check can and cannot detect?
