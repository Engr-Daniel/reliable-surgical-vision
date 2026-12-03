"""M3 demo on synthetic features: what temporal context buys over a single-frame classifier.

No clinical data. Synthetic features (src/data/synthetic_features.py) are built so that a
frame classifier flickers and confuses two look-alike phases; the causal MS-TCN should
fix both. Writes:
    experiments/pilots/m3-synthetic/summary.csv
    figures/fig6-m3-temporal-context.svg

    python scripts/m3_synthetic_demo.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import torch  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

from src.data.cholec80 import PHASES  # noqa: E402
from src.data.datasets import FeatureSequenceDataset  # noqa: E402
from src.data.synthetic_features import write_dataset  # noqa: E402
from src.evaluation.phase_metrics import switches_per_hour, temporal_report  # noqa: E402
from src.models.tcn import StreamingMSTCN  # noqa: E402
from src.models.train_tcn import TCNConfig, load, predict, train  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# categorical palette, fixed order (validated: CVD + normal-vision separation pass; labels carry identity)
COLORS = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6"]
INK, INK2, MUTED, SURF = "#0b0b0b", "#52514e", "#898781", "#fcfcfb"
NICE = ["Preparation", "Calot triangle dissection", "Clipping & cutting", "Gallbladder dissection",
        "Gallbladder packaging", "Cleaning & coagulation", "Gallbladder retraction"]


def main():
    tmp = tempfile.mkdtemp()
    fd, ld = os.path.join(tmp, "f"), os.path.join(tmp, "l")
    write_dataset(fd, ld, range(1, 41), mean_len=300)
    tr = FeatureSequenceDataset(fd, ld, range(1, 33))
    va = FeatureSequenceDataset(fd, ld, range(33, 41))

    # single-frame baseline (stands in for the stage-1 backbone's own predictions)
    clf = LogisticRegression(max_iter=3000).fit(np.concatenate([i["features"] for i in tr]),
                                                np.concatenate([i["phase"] for i in tr]))
    frame_pred = {i["vid"]: (i["phase"], clf.predict(i["features"])) for i in va}

    t0 = time.time()
    train(TCNConfig(epochs=40, patience=10), fd, ld, os.path.join(tmp, "run"), verbose=False)
    train_s = time.time() - t0
    model = load(os.path.join(tmp, "run", "best.pt"))
    pred = predict(model, va)

    rows = []
    for name, per in [("frame classifier", frame_pred),
                      ("MS-TCN stage 1", {v: (t, p[0].argmax(1)) for v, (t, p) in pred.items()}),
                      ("MS-TCN stage 2 (final)", {v: (t, p[-1].argmax(1)) for v, (t, p) in pred.items()})]:
        r = temporal_report(per)
        f1 = r["per_phase_f1"]
        rows.append({"model": name, "frame_acc": r["frame_accuracy"], "macro_f1": r["frame_macro_f1"],
                     "f1_gallbladder_dissection": f1["GallbladderDissection"],
                     "f1_cleaning_coagulation": f1["CleaningCoagulation"], "edit_score": r["edit_score_mean"],
                     "pred_switches_per_hour": r["pred_switches_per_hour"],
                     "true_switches_per_hour": r["true_switches_per_hour"]})
    df = pd.DataFrame(rows).round(3)

    # streaming = full-sequence, and per-frame latency
    item = va[0]
    s = StreamingMSTCN(model)
    x = torch.from_numpy(item["features"].astype(np.float32))
    t1 = time.perf_counter()
    stream = np.stack([s.step(x[t])[-1].softmax(0).numpy() for t in range(len(x))])
    ms = (time.perf_counter() - t1) / len(x) * 1000
    max_diff = float(np.abs(stream - pred[item["vid"]][1][-1]).max())
    df["receptive_field_s"] = model.receptive_field()
    df["train_seconds_cpu"] = round(train_s, 1)
    df["streaming_ms_per_frame"] = round(ms, 3)
    df["streaming_max_abs_diff"] = max_diff
    out = os.path.join(ROOT, "experiments", "pilots", "m3-synthetic")
    os.makedirs(out, exist_ok=True)
    df.to_csv(os.path.join(out, "summary.csv"), index=False)
    print(df.to_string())

    # ------------------------------------------------------------ figure
    v = item["vid"]
    y = item["phase"]
    seqs = [("Ground truth", y), ("Frame classifier", frame_pred[v][1]),
            ("Causal MS-TCN, stage 1", pred[v][1][0].argmax(1)), ("Causal MS-TCN, stage 2", pred[v][1][-1].argmax(1))]
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 11, "svg.fonttype": "none"})
    fig, ax = plt.subplots(figsize=(11, 4.4), facecolor=SURF)
    ax.set_facecolor(SURF)
    T = len(y)
    for row, (name, s_) in enumerate(seqs):
        cut = np.r_[0, np.flatnonzero(np.diff(s_)) + 1, T]
        for a, b in zip(cut[:-1], cut[1:]):
            ax.add_patch(plt.Rectangle((a / 60, row + 0.12), (b - a) / 60, 0.76, color=COLORS[s_[a]], lw=0))
        sw = int(np.count_nonzero(np.diff(s_)))
        ax.text(T / 60 + 0.3, row + 0.5, f"{sw} switches", va="center", fontsize=10, color=INK2)
        ax.text(-0.3, row + 0.5, name, va="center", ha="right", fontsize=11, color=INK)
    ax.set_xlim(0, T / 60)
    ax.set_ylim(len(seqs), 0)
    ax.set_yticks([])
    for sp in ["top", "right", "left"]:
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(MUTED)
    ax.tick_params(colors=INK2)
    ax.set_xlabel("minutes into the procedure (synthetic validation video)", color=INK2)
    ax.set_title("Temporal context removes flicker and separates look-alike phases",
                 loc="left", fontsize=13, color=INK, fontweight="bold", pad=12)
    ax.legend(handles=[Patch(color=c, label=n) for c, n in zip(COLORS, NICE)], loc="upper center",
              bbox_to_anchor=(0.45, -0.22), ncol=4, frameon=False, fontsize=9.5, labelcolor=INK2)
    fig.text(0.01, 0.01, "Synthetic features only (no clinical data). Gallbladder dissection and cleaning & coagulation "
             "are built to look alike. Source: scripts/m3_synthetic_demo.py", fontsize=8.5, color=MUTED)
    fig.subplots_adjust(left=0.2, right=0.89, top=0.88, bottom=0.33)
    fig.savefig(os.path.join(ROOT, "figures", "fig6-m3-temporal-context.svg"), facecolor=SURF)


if __name__ == "__main__":
    main()
