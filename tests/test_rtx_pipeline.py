"""Integration test: NACK/RTX through the real GStreamer pipeline and the impairment relay.

Runs sender -> relay (T4, LEO: 1.5 % bursty loss, 30 ms delay) -> receiver for a few
seconds on localhost. Skipped where GStreamer's Python bindings are unavailable.
"""
import importlib.util
import json
import os
import subprocess
import sys

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _has_gst():
    if importlib.util.find_spec("gi") is None:
        return False
    try:
        import gi

        gi.require_version("Gst", "1.0")
        from gi.repository import Gst

        Gst.init(None)
        return Gst.ElementFactory.find("rtprtxsend") is not None and Gst.ElementFactory.find("x264enc") is not None
    except Exception:
        return False


@pytest.mark.skipif(not _has_gst(), reason="GStreamer with rtpmanager and x264 not available")
def test_rtx_recovers_lost_packets(tmp_path):
    sys.path.insert(0, os.path.join(ROOT, "scripts"))
    import run_pipeline_pilot as pilot

    d = pilot.run_condition("T4", 8, str(tmp_path), seed=11, base_port=7300, rtx=True)
    sender = json.load(open(os.path.join(d, "manifest", "sender.json")))
    rx = json.load(open(os.path.join(d, "rx", "rx_summary.json")))
    fate = pd.read_csv(os.path.join(d, "manifest", "fate.csv"))
    packets = pd.read_csv(os.path.join(d, "rx", "packets.csv"))
    jb = pd.read_csv(os.path.join(d, "rx", "jb.csv"))
    assert sender["rtp_packets_sent"] == len(fate)                 # (d) no loss before the emulator
    assert sender["rtx_requests_received"] > 0                     # NACKs reached the sender
    assert rx["rtx_packets_received"] > 0                          # retransmissions came back
    assert (packets.pt == 97).sum() == rx["rtx_packets_received"]  # logged on the wire, with their OSN
    assert (packets.loc[packets.pt == 97, "osn"] >= 0).all()
    assert jb.rtx_success_count.iloc[-1] > 0                       # some arrived in time to be used
    lost_original = int(fate.lost_ge.sum())
    assert jb.num_lost.iloc[-1] < lost_original                    # residual loss below network loss
