# M6: Robustness Fine-Tuning (Exploratory)

**Goal:** find out whether training can make the image model tolerate network damage, and report honestly what that costs on clean video and in calibration.

**Code:** `src/models/robust.py`, new options in `src/models/train_backbone.py` (`init_from`, `damage_p`, `consistency_weight`), `src/evaluation/robustness.py`
**Tests:** `tests/test_robust.py` (4 tests, CPU)
**Notebook:** `notebooks/M6_robustness.ipynb` (Colab T4)

**Status of the results:** exploratory. The robust models are **not** the model of the pre-registered study, which deliberately measures a model trained on clean video (pre-registration §4). Everything here uses validation videos 33–40 only.

---

## 1. Why this is a separate question
The pre-registered study asks: *given today's clean-trained models, can network telemetry tell us when they fail?* M6 asks the engineering follow-up: *could we make the model fail less in the first place?* Both are worth knowing, but mixing them would muddle the first. A model trained on damage would change the thing under test, and the effect of telemetry would become impossible to interpret. So M6 lives beside the study, not inside it.

## 2. Two ways to train for damage (`robust.py`)
**A: Damage augmentation.** With probability 0.5, a training frame is replaced by a damaged version: JPEG blocking, blur, or concealment bands copied from the *real previous second* of the same video. Severity is drawn from 1–4. Noise is left out on purpose: it is not a network effect, which makes it a useful **transfer test** at evaluation.

What it teaches: "a damaged frame of clipping is still clipping."

**B: Augmentation + consistency loss** (AugMix-style; Hendrycks et al., 2020). Every frame is seen twice, clean and damaged, and the loss adds

λ · JSD(p_clean, p_damaged)

the Jensen-Shannon divergence between the two predicted distributions (symmetric, bounded by ln 2; `jsd` is tested for both).

What it adds: "...and be equally sure about it." Plain augmentation can leave the model confidently wrong on damaged frames; consistency targets the probabilities themselves, which is what calibration and the monitor depend on.

**One implementation detail that matters.** The two views must differ *only by the damage*. If each view got its own random crop and colour jitter, the consistency loss would also punish the model for answering differently to different crops, which is not what we want. `paired_train_transform` applies identical crop, rotation and colour parameters to both views (torchvision v2 shares random parameters across inputs passed together). `test_paired_views_share_geometry` checks it.

**Fine-tuning, not training from scratch.** Both start from the M2 weights (`init_from`) with a lower learning rate (3e-5) and 4 epochs. The model already knows surgery; it only has to learn to ignore damage. With `init_from` set, the ImageNet weights are not downloaded at all, since they would be overwritten anyway.

## 3. Evaluating robustness (`robustness.py`)
`evaluate_grid` scores any number of models on **the same 400 validation frames** (50 per video), clean and under each damage type at severities 1–4. Per condition it reports:

| Metric | Why |
|---|---|
| accuracy, macro-F1 | Does it still recognise the phase? |
| PSNR (pooled) | How strong the damage is, in the usual image-quality unit |
| ECE, NLL | Are its probabilities still calibrated? |
| mean confidence, **overconfidence** = confidence − accuracy | Is it wrong *and sure*? That is the dangerous case for a live system |
| flips vs clean | How many predictions this damage changes |

`compare(grid, baseline, other)` gives the per-condition differences.

## 4. How to read the results honestly
- **Clean cost first.** Robust training usually costs a little clean accuracy. Report it, even if small, next to the gains.
- **Gain where it matters.** Look at severities 3–4, where the clean-trained model actually fails. A gain at severity 1 that the clean model barely noticed is not useful.
- **Calibration, not only accuracy.** A model whose accuracy improves under damage but whose overconfidence also rises has become *harder* to monitor.
- **Transfer.** Noise was never a training damage. If robustness transfers to it, the model learned something general; if only the trained damage types improve, it learned those specific artefacts.
- **Small validation set.** Eight videos. Before saying "B beats A", put a procedure-level bootstrap interval on the difference (`src/evaluation/bootstrap.py`).
- **Expect trade-offs, and say so.** A result like "robust training gains 6 points at severity 4 and costs 1 point clean" is a finding, and so is "no gain beyond noise". Both get reported the same way.

## 5. Where this connects to the study
- If damage-trained models are much more robust, the RQ1 monitor's job becomes harder: there are fewer and subtler failures to detect. That is a question for a *future*, separately pre-registered study.
- If consistency training reduces overconfidence under damage, it is relevant to RQ2 (calibration and conformal coverage under shift).
- Neither changes the current pre-registered analysis.

## 6. Questions to check your understanding
1. Why is the robust model not used as the model of the pre-registered study?
2. Why must the clean and damaged views share the same crop and colour jitter when using the consistency loss?
3. Model A gains 5 points of accuracy at severity 4, and its overconfidence there rises from 0.10 to 0.18. Is A better for a live system?
4. Why is noise excluded from training but kept in the evaluation?
5. Why fine-tune from M2 with a low learning rate instead of training a new model from ImageNet?

<details><summary>Answers</summary>

1. The study measures how a clean-trained model fails under network damage, and whether telemetry detects that. Training on damage changes the model under test and its failure pattern, so the comparison the study was designed for would no longer hold.
2. Otherwise the consistency loss also penalises the model for disagreeing between two different crops or colourings, which is ordinary augmentation noise, not damage. The loss would then pull towards general invariance rather than damage invariance, and its effect could not be attributed.
3. Not clearly. It is right more often, but when it is wrong it is more confident, so confidence-based monitoring and conformal sets become less reliable. Report both, and prefer a model that improves accuracy *without* raising overconfidence (which is what consistency aims at).
4. Noise is not a network effect, so it doesn't belong in training. Keeping it in evaluation tests whether robustness generalises beyond the trained artefacts.
5. The M2 model already contains the surgical knowledge; only damage tolerance has to be added. A low learning rate keeps that knowledge (avoids catastrophic forgetting) and needs a fraction of the GPU time.
</details>

## 7. Your turn
Record results in the [decision log](decision-log.md).

1. **(No data)** Run `pytest tests/test_robust.py -v`. Then break the shared geometry on purpose: in `DamageFrameDataset.__getitem__`, transform the damaged view with a separate call. Which test fails, and why?
2. **(Real data)** Run the notebook. Fill in a table: clean accuracy and ECE, and accuracy and overconfidence at severity 4 for each damage type, for M2, A and B.
3. **(Real data)** Did robustness transfer to noise?
4. **(Real data)** Train B again with `consistency_weight=3.0`. What happens to clean accuracy and to overconfidence under damage?
5. **(Real data)** Write one paragraph for the thesis: what robust training achieved, what it cost, and why it is not part of the pre-registered analysis.
