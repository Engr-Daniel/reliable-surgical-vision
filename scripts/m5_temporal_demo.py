"""M5 demo on synthetic features: how a frozen display propagates through the causal MS-TCN,
and how far back the model actually looks (effective receptive field).

No clinical data. Writes:
    experiments/pilots/m5-synthetic/freeze_response.csv
    experiments/pilots/m5-synthetic/erf.csv
    figures/fig7-m5-freeze-propagation.svg

    python scripts/m5_temporal_demo.py
"""
from __future__ import annotations

import os
import sys
import tempfile

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from src.data.datasets import FeatureSequenceDataset  # noqa: E402
from src.data.synthetic_features import write_dataset  # noqa: E402
from src.interpret.temporal import effective_receptive_field, freeze_response, lag_quantile  # noqa: E402
from src.models.train_tcn import TCNConfig, load, train  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLUE, ORANGE = "#2a78d6", "#eb6834"
INK, INK2, MUTED, GRID, SURF = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#fcfcfb"


def main():
    tmp = tempfile.mkdtemp()
    fd, ld = os.path.join(tmp, "f"), os.path.join(tmp, "l")
    write_dataset(fd, ld, range(1, 41), mean_len=300)
    ck = train(TCNConfig(epochs=40, patience=10), fd, ld, None, verbose=False)
    model = load(ck)
    va = FeatureSequenceDataset(fd, ld, range(33, 41))

    rows, curves = [], {}
    for item in va:
        f, y = item["features"], item["phase"]
        # freeze starts 60 s into the longest phase, so the clean prediction is stable there
        seg_starts = np.r_[0, np.flatnonzero(np.diff(y)) + 1]
        seg_lens = np.diff(np.r_[seg_starts, len(y)])
        t0 = int(seg_starts[seg_lens.argmax()] + 60)
        for L in (5, 30, 120):
            if t0 + L >= len(y):
                continue
            r = freeze_response(model, f, t0, L)
            for s, st in enumerate(r["stages"]):
                rows.append({"vid": item["vid"], "freeze_s": L, "stage": s + 1, **st})
            if item["vid"] == 33:
                curves[L] = r
    df = pd.DataFrame(rows)
    agg = df.groupby(["freeze_s", "stage"])[["mean_tv_during", "max_tv", "pred_changed_frac_during",
                                              "recovery_s"]].agg(["mean", "max"]).round(3)
    out = os.path.join(ROOT, "experiments", "pilots", "m5-synthetic")
    os.makedirs(out, exist_ok=True)
    df.round(4).to_csv(os.path.join(out, "freeze_response.csv"), index=False)
    print(agg.to_string())

    erf = {s: effective_receptive_field(model, va[0]["features"], stage=s) for s in (0, -1)}
    rf = model.receptive_field()
    pd.DataFrame({"lag_s": np.arange(len(erf[-1])), "stage1": np.r_[erf[0], np.zeros(len(erf[-1]) - len(erf[0]))]
                  if len(erf[0]) < len(erf[-1]) else erf[0][:len(erf[-1])], "final": erf[-1]}).to_csv(
        os.path.join(out, "erf.csv"), index=False)
    q = {s: (lag_quantile(erf[s], 0.5), lag_quantile(erf[s], 0.9)) for s in erf}
    print("theoretical RF", rf, "s; ERF 50%/90% lag: stage1", q[0], "final", q[-1])

    # ------------------------------------------------------------ figure
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10.5, "svg.fonttype": "none"})
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.0), facecolor=SURF, gridspec_kw={"width_ratios": [1, 1, 1.1]})
    for ax, L in zip(axes[:2], (30, 120)):
        r = curves[L]
        t0 = r["t0"]
        lo, hi = t0 - 40, t0 + L + 160
        t = np.arange(lo, min(hi, r["tv"].shape[1]))
        ax.axvspan(0, L, color=GRID, lw=0)
        ax.text(L / 2, 1.02, f"{L} s freeze", ha="center", va="bottom", fontsize=9.5, color=INK2,
                transform=ax.get_xaxis_transform())
        ax.plot(t - t0, r["tv"][0, t], color=BLUE, lw=2, label="stage 1")
        ax.plot(t - t0, r["tv"][-1, t], color=ORANGE, lw=2, label="stage 2 (output)")
        ax.set_ylim(0, 1.0)
        ax.set_xlabel("seconds from freeze start", color=INK2)
        ax.set_ylabel("distance from clean prediction (TV)", color=INK2)
    axes[0].legend(frameon=False, loc="upper right", fontsize=9.5, labelcolor=INK2)
    ax = axes[2]
    lags = np.arange(len(erf[-1]))
    ax.plot(lags, np.cumsum(erf[0]) if len(erf[0]) == len(lags) else np.cumsum(np.r_[erf[0], np.zeros(len(lags) - len(erf[0]))]),
            color=BLUE, lw=2, label="stage 1")
    ax.plot(lags, np.cumsum(erf[-1]), color=ORANGE, lw=2, label="stage 2 (output)")
    ax.axvline(rf - 1, color=MUTED, lw=1, ls="--")
    ax.text(rf - 12, 0.08, f"theoretical\nreceptive field\n{rf} s", ha="right", fontsize=9, color=INK2)
    ax.axhline(0.9, color=GRID, lw=1)
    ax.text(q[-1][1] + 15, 0.86, f"90% of gradient mass\nwithin {q[-1][1]} s", va="top", fontsize=9, color=INK2)
    ax.set_xlabel("lag (seconds into the past)", color=INK2)
    ax.set_ylabel("cumulative share of input gradient", color=INK2)
    ax.set_ylim(0, 1.02)
    for a in axes:
        a.set_facecolor(SURF)
        for sp in ("top", "right"):
            a.spines[sp].set_visible(False)
        for sp in ("left", "bottom"):
            a.spines[sp].set_color(MUTED)
        a.tick_params(colors=INK2)
    fig.suptitle("A frozen display in the causal MS-TCN: error during the freeze, recovery after it, and how far back the "
                 "model looks", x=0.01, ha="left", fontsize=12.5, fontweight="bold", color=INK)
    fig.text(0.01, 0.01, "Synthetic features only (no clinical data); one validation video. Source: scripts/m5_temporal_demo.py",
             fontsize=8.5, color=MUTED)
    fig.subplots_adjust(left=0.06, right=0.985, top=0.84, bottom=0.17, wspace=0.3)
    fig.savefig(os.path.join(ROOT, "figures", "fig7-m5-freeze-propagation.svg"), facecolor=SURF)
    if os.environ.get("PREVIEW"):
        fig.savefig(os.environ["PREVIEW"], facecolor=SURF, dpi=100)


if __name__ == "__main__":
    main()
