#!/usr/bin/env python3
"""Study orchestrator: stream every procedure through every condition, resumably (P2.5 / study runs).

For each job (procedure × condition × RTX mode) it streams the original video through the
impairment relay, then post-processes the receiver logs into the per-step table without the
phase model (V1, N1, N2 and keys; V0 and the model-dependent V1 features are added after
inference). Jobs run in parallel on separate port ranges.

Rules implemented from the pre-registration (§8) and pipeline-spec (§6–7):
- **Resumable:** a job with ``done.json`` is skipped.
- **Re-stream once:** a job that fails a validation check is re-streamed once; if it fails again
  it is logged in ``dropped.csv`` and left out (the drop count is reported).
- **Validation per job:** no loss before the emulator (sender count = relay count) and decoded
  frames ≥ 90 % of sent frames (an incomplete stream counts as a failure).
- **CPU contention check:** ``--contention-check N`` streams T0 in N parallel slots and requires
  zero display freezes, before parallel study runs are trusted (pipeline-spec §7).

Examples:
    python scripts/run_study_streams.py --cholec80 /data/cholec80 --procs 33-34 --conds T0,T1,T2,T3,T4,T5 \
        --out /data/runs --workers 4                                # P2.5 pilot on two calibration videos
    python scripts/run_study_streams.py --contention-check 4 --out /tmp/cc
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from run_pipeline_pilot import DECODE_MARGIN_MS, run_condition  # noqa: E402
from src.data.cholec80 import video_paths  # noqa: E402
from src.data.extract import parse_range  # noqa: E402
from src.features.assemble import step_table  # noqa: E402
from src.features.model_tap import model_taps  # noqa: E402
from src.streaming.display import display_ticks  # noqa: E402

FPS = 25


def video_seconds(path: str) -> int:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
                          "stream=nb_read_packets", "-of", "csv=p=0", path], capture_output=True, text=True, check=True)
    return int(out.stdout.strip()) // FPS


def validate(d: str) -> dict:
    sender = json.load(open(os.path.join(d, "manifest", "sender.json")))
    fate = pd.read_csv(os.path.join(d, "manifest", "fate.csv"))
    frames = pd.read_csv(os.path.join(d, "rx", "frames.csv"))
    v = {"rtp_sent": sender["rtp_packets_sent"], "relay_received": len(fate),
         "frames_sent": sender["frames_sent"], "frames_decoded": len(frames)}
    v["pre_emulator_loss"] = v["rtp_sent"] - v["relay_received"]
    v["decoded_frac"] = v["frames_decoded"] / max(v["frames_sent"], 1)
    v["ok"] = bool(v["pre_emulator_loss"] == 0 and v["decoded_frac"] >= 0.9)
    return v


def postprocess(d: str, jb_latency_ms: int = 100) -> str:
    """Receiver logs -> per-step table (keys, V1, N1, N2). Written next to the logs."""
    rx = os.path.join(d, "rx")
    frames = pd.read_csv(os.path.join(rx, "frames.csv"))
    ticks = display_ticks(frames, playout_ms=jb_latency_ms + DECODE_MARGIN_MS)
    thumbs = np.load(os.path.join(rx, "thumbs.npy"))[np.maximum(ticks["decoded_row"].to_numpy(), 0)]
    taps = model_taps(ticks)
    t = step_table(taps, ticks, frames, pd.read_csv(os.path.join(rx, "packets.csv")), pd.read_csv(os.path.join(rx, "jb.csv")),
                   pd.read_csv(os.path.join(rx, "decoder_events.csv")), thumbs)
    out = os.path.join(d, "steps.csv")
    t.to_csv(out, index=False, float_format="%.6g")
    ticks.drop(columns=[c for c in ("e2e_delay_ms",) if c in ticks]).to_csv(os.path.join(d, "ticks.csv"), index=False)
    return out


def job_dir(out, proc, cond, rtx, fec):
    tag = ("rtx" if rtx else "nortx") + (f"_fec{fec}" if fec else "")
    return os.path.join(out, "runs", f"video{proc:02d}", f"{cond}_{tag}")


def run_job(job: dict, slot: int) -> dict:
    d = job_dir(job["out"], job["proc"], job["cond"], job["rtx"], job["fec"])
    if os.path.exists(os.path.join(d, "done.json")):
        return {**job, "status": "skipped"}
    attempts = []
    for attempt in (1, 2):
        scratch = d + ".tmp"  # private per job: RTX on/off of one procedure-condition may run in parallel
        for x in (d, scratch):
            if os.path.isdir(x):
                shutil.rmtree(x)
        t0 = time.time()
        try:
            produced = run_condition(job["cond"], job["seconds"], scratch, job["seed"], 9000 + 40 * slot + 20 * (attempt - 1),
                                     rtx=job["rtx"], fec_pct=job["fec"], source=job["source"])
            os.replace(produced, d)
            shutil.rmtree(scratch, ignore_errors=True)
            v = validate(d)
        except Exception:  # noqa: BLE001
            v = {"ok": False, "error": traceback.format_exc(limit=3)}
        v["attempt"], v["wall_s"] = attempt, round(time.time() - t0, 1)
        attempts.append(v)
        if v["ok"]:
            postprocess(d)
            with open(os.path.join(d, "done.json"), "w") as fh:
                json.dump({**{k: job[k] for k in ("proc", "cond", "rtx", "fec", "seed")}, "attempts": attempts}, fh, indent=1)
            return {**job, "status": "done", "attempts": attempt}
    return {**job, "status": "dropped", "attempts": attempts}


def contention_check(n: int, out: str, seconds: int = 20, source: str = "synthetic") -> dict:
    """Use a real study video as ``source``: the synthetic generator costs more CPU per frame than
    decoding a file, so it overstates the sender's load."""
    jobs = [dict(out=out, proc=i, cond="T0", rtx=True, fec=0, seed=1, seconds=seconds, source=source) for i in range(n)]
    with ThreadPoolExecutor(n) as ex:
        res = list(ex.map(lambda a: run_job(*a), [(j, k) for k, j in enumerate(jobs)]))
    freezes = []
    for j in jobs:
        d = job_dir(out, j["proc"], "T0", True, 0)
        ticks = pd.read_csv(os.path.join(d, "ticks.csv")) if os.path.exists(os.path.join(d, "ticks.csv")) else None
        freezes.append(float(ticks["is_freeze_decoder"].mean()) if ticks is not None else float("nan"))
    r = {"parallel_streams": n, "freeze_frac_per_stream": freezes, "statuses": [x["status"] for x in res],
         "failed_checks": [x["attempts"][-1] for x in res if x["status"] == "dropped"],
         "passed": bool(all(f == 0 for f in freezes))}
    print(json.dumps(r, indent=1))
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cholec80", help="dataset root with videos/videoNN.mp4")
    ap.add_argument("--procs", default="33-34")
    ap.add_argument("--conds", default="T0,T1,T2,T3,T4,T5")
    ap.add_argument("--rtx-modes", default="on", help="on (primary) and/or off (sensitivity)")
    ap.add_argument("--fec", type=int, default=0, help="ULP-FEC percentage (secondary factor; 0 = off)")
    ap.add_argument("--seconds", type=int, default=0, help="limit stream length (0 = whole video)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--seed", type=int, default=20261112)
    ap.add_argument("--contention-check", type=int, default=0, metavar="N")
    ap.add_argument("--contention-source", default="synthetic", help="video file for the contention check")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    if a.contention_check:
        contention_check(a.contention_check, a.out, a.seconds or 20, a.contention_source)
        return
    jobs = []
    for p in parse_range(a.procs):
        src = video_paths(a.cholec80, p).video
        secs = a.seconds or video_seconds(src)
        for c in a.conds.split(","):
            for m in a.rtx_modes.split(","):
                # one seed per (procedure, condition): RTX on/off see the same impairment draws
                seed = a.seed + 1000 * p + sum(map(ord, c))
                jobs.append(dict(out=a.out, proc=p, cond=c, rtx=(m == "on"), fec=a.fec, seed=seed, seconds=secs, source=src))
    slots = list(range(a.workers))
    results = []
    with ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(run_job, j, slots[i % a.workers]) for i, j in enumerate(jobs)]
        for f in futs:
            results.append(f.result())
            r = results[-1]
            print(f"video{r['proc']:02d} {r['cond']} rtx={r['rtx']}: {r['status']}", flush=True)
    dropped = [r for r in results if r["status"] == "dropped"]
    if dropped:
        pd.DataFrame([{k: r[k] for k in ("proc", "cond", "rtx", "fec")} | {"attempts": json.dumps(r["attempts"])}
                      for r in dropped]).to_csv(os.path.join(a.out, "dropped.csv"), index=False)
    print(json.dumps({"jobs": len(results), "done": sum(r["status"] == "done" for r in results),
                      "skipped": sum(r["status"] == "skipped" for r in results), "dropped": len(dropped)}))


if __name__ == "__main__":
    main()
