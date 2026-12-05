#!/usr/bin/env python3
"""Cross-check the two impairment backends: kernel NetEm vs the seeded user-space relay (pipeline-spec §9).

Needs root (CAP_NET_ADMIN) on a Linux host whose kernel has ``sch_netem`` and ``sch_tbf``.
Topology for the NetEm backend (pipeline-spec §2):

    [netns rsv_tx] sender --vtx (10.77.0.1) ==veth==> vrx (10.77.0.2)-- [netns rsv_rx] receiver
                   tc tbf + netem on vtx egress only: the forward video path is impaired;
                   RTCP/NACK from the receiver leave via vrx and are not impaired.

For each condition both backends stream the same synthetic video, and the same
**receiver-side** statistics are computed for both (NetEm has no per-packet fate table):
network loss rate before recovery, mean loss-burst length, end-to-end delay (median, p95) from
RTCP-SR capture times, and display freeze fraction. The two backends draw different random
numbers, so agreement is judged on rates, not packets: loss within ±15 % relative (or ±0.05
percentage points at very low loss), median delay within 10 ms.

    sudo python scripts/netem_crosscheck.py --conds T1,T2,T3,T4,T5 --seconds 120
    sudo python scripts/netem_crosscheck.py --plumbing-only      # namespaces + veth, no qdisc (T0)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from run_pipeline_pilot import DECODE_MARGIN_MS, run_condition  # noqa: E402
from src.features.receiver_features import NTP_UNIX_OFFSET_S  # noqa: E402
from src.network.netem import tc_commands  # noqa: E402
from src.network.tiers import ALL  # noqa: E402
from src.streaming.display import display_ticks  # noqa: E402

TX, RX, A_TX, A_RX = "rsv_tx", "rsv_rx", "10.77.0.1", "10.77.0.2"
PY = sys.executable


def sh(*cmd, check=True):
    return subprocess.run(list(cmd), check=check, capture_output=True, text=True)


def setup():
    teardown()
    sh("ip", "netns", "add", TX)
    sh("ip", "netns", "add", RX)
    sh("ip", "link", "add", "vtx", "type", "veth", "peer", "name", "vrx")
    sh("ip", "link", "set", "vtx", "netns", TX)
    sh("ip", "link", "set", "vrx", "netns", RX)
    for ns, dev, addr in ((TX, "vtx", A_TX), (RX, "vrx", A_RX)):
        sh("ip", "netns", "exec", ns, "ip", "addr", "add", f"{addr}/24", "dev", dev)
        sh("ip", "netns", "exec", ns, "ip", "link", "set", dev, "up")
        sh("ip", "netns", "exec", ns, "ip", "link", "set", "lo", "up")


def teardown():
    for ns in (TX, RX):
        sh("ip", "netns", "del", ns, check=False)


def apply_netem(cid):
    cmds = tc_commands(ALL[cid], "vtx")
    applied = []
    for c in cmds:
        r = sh("ip", "netns", "exec", TX, *c, check=False)
        if c[2] == "del":
            continue  # reset may fail if no qdisc exists
        if r.returncode != 0:
            raise RuntimeError(f"tc failed ({' '.join(c)}): {r.stderr.strip()}")
        applied.append(" ".join(c))
    return applied


def run_netem(cid, seconds, out):
    d = os.path.join(out, "netem", cid)
    os.makedirs(os.path.join(d, "manifest"), exist_ok=True)
    tc = apply_netem(cid) if ALL[cid].network else []
    env = dict(os.environ, PYTHONPATH=ROOT)
    cond = ALL[cid]
    dur = seconds + 6 + (cond.delay_ms + 4 * cond.jitter_ms) / 1000
    rx = subprocess.Popen(["ip", "netns", "exec", RX, PY, "-m", "src.streaming.receiver", "--port", "5002", "--rtcp-in", "5003",
                           "--rtcp-out", "5001", "--rtcp-host", A_TX, "--out", os.path.join(d, "rx"), "--duration", f"{dur:.1f}"],
                          cwd=ROOT, env=env)
    time.sleep(1.5)
    subprocess.run(["ip", "netns", "exec", TX, PY, "-m", "src.streaming.sender", "--host", A_RX, "--port", "5002",
                    "--rtcp-in", "5001", "--rtcp-out", "5003", "--kbps", str(cond.encoder_kbps), "--frames", str(seconds * 25),
                    "--manifest", os.path.join(d, "manifest", "sender.json")], cwd=ROOT, env=env, check=True)
    rx.wait()
    json.dump({"tc": tc}, open(os.path.join(d, "manifest", "tc.json"), "w"), indent=1)
    return d


def receiver_stats(d) -> dict:
    """Receiver-side only, identical for both backends."""
    rx = os.path.join(d, "rx")
    pk = pd.read_csv(os.path.join(rx, "packets.csv"))
    pk = pk[pk["pt"] == 96].sort_values("arrival_s")
    seq = pk["seq"].to_numpy(np.int64)
    seq = np.r_[seq[0], seq[0] + np.cumsum(((np.diff(seq) + 32768) % 65536) - 32768)]
    uniq = np.unique(seq)
    expected = uniq[-1] - uniq[0] + 1
    missing = np.setdiff1d(np.arange(uniq[0], uniq[-1] + 1), uniq)
    bursts = np.split(missing, np.flatnonzero(np.diff(missing) > 1) + 1) if len(missing) else []
    fr = pd.read_csv(os.path.join(rx, "frames.csv"))
    ticks = display_ticks(fr, playout_ms=100 + DECODE_MARGIN_MS)
    ok = fr["capture_ntp_ns"].notna()
    e2e = (fr.loc[ok, "arrival_unix_ns"] - (fr.loc[ok, "capture_ntp_ns"] - NTP_UNIX_OFFSET_S * 1e9)) / 1e6
    return {"loss_pct": 100 * len(missing) / expected, "mean_burst": float(np.mean([len(b) for b in bursts])) if bursts else 0.0,
            "e2e_median_ms": float(e2e.median()) if len(e2e) else np.nan, "e2e_p95_ms": float(e2e.quantile(0.95)) if len(e2e) else np.nan,
            "freeze_pct": 100 * float(ticks["is_freeze_decoder"].mean()), "frames_decoded": len(fr)}


def agree(a, b):
    tol = max(0.15 * max(a["loss_pct"], b["loss_pct"]), 0.05)
    return {"loss_ok": abs(a["loss_pct"] - b["loss_pct"]) <= tol,
            "delay_ok": abs(a["e2e_median_ms"] - b["e2e_median_ms"]) <= 10.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conds", default="T1,T2,T3,T4,T5")
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--out", default="/tmp/netem_crosscheck")
    ap.add_argument("--plumbing-only", action="store_true", help="T0 through the namespaces, no qdisc")
    a = ap.parse_args()
    if os.geteuid() != 0:
        sys.exit("needs root (network namespaces and tc)")
    setup()
    rows = []
    try:
        conds = ["T0"] if a.plumbing_only else a.conds.split(",")
        for j, cid in enumerate(conds):
            row = {"condition": cid}
            row.update({f"netem_{k}": v for k, v in receiver_stats(run_netem(cid, a.seconds, a.out)).items()})
            if not a.plumbing_only:
                rd = run_condition(cid, a.seconds, os.path.join(a.out, "relay"), 20261112 + j, 6400 + 20 * j)
                rs = receiver_stats(rd)
                row.update({f"relay_{k}": v for k, v in rs.items()})
                row.update(agree({k[6:]: v for k, v in row.items() if k.startswith("netem_")}, rs))
            rows.append(row)
            print(json.dumps(row), flush=True)
    finally:
        teardown()
    df = pd.DataFrame(rows)
    df.to_csv(os.path.join(a.out, "crosscheck.csv"), index=False, float_format="%.4g")
    print(df.to_string())


if __name__ == "__main__":
    main()
