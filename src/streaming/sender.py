"""RTP/H.264 sender with RTCP and NACK/RTX (pipeline-spec §3).

Frames are pushed into ``appsrc`` with PTS = idx / 25 s. ``rtph264pay`` uses
timestamp-offset=0, so the RTP timestamp of frame ``idx`` is ``idx * 3600`` (90 kHz clock).
This is the in-band frame identity the receiver uses to align decoded frames to labels.

Transport (both modes use ``rtpbin`` with the RTP/AVPF profile, so the only difference
between the RTX-on and RTX-off conditions is retransmission itself):

    payloader -> rtpbin[session 0 (+ rtprtxsend aux sender if RTX)] -> UDP :port  (forward, impaired)
    rtpbin RTCP sender reports           -> UDP :rtcp_out                         (unimpaired)
    receiver RTCP (RR, NACK)  -> UDP :rtcp_in -> rtpbin                           (reverse, unimpaired)

RTX follows RFC 4588 in SSRC-multiplexed mode: a retransmission travels on the same
forward path (so it can be lost or delayed again), with payload type 97 and its own SSRC;
its payload starts with the original sequence number (OSN).

Sources: ``synthetic`` (barcoded test video) or a video file (decoded by OpenCV, resized
to 854x480; the dataset's native 25 fps is required).
"""
from __future__ import annotations

import argparse
import json
import os
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from .synthetic import H, W, make_frame  # noqa: E402

FPS = 25
PT, RTX_PT, FEC_PT = 96, 97, 100
# How long sent packets stay available for retransmission. Must exceed the longest RTT
# studied (T5 GEO: ~0.7 s). The packet-count limit is switched off: its default (100 packets)
# holds only ~0.1 s of video at 8 Mbps, which silently disabled RTX on high-RTT tiers.
RTX_HISTORY_MS = 2000


def frames(source: str, n: int | None):
    if source == "synthetic":
        for i in range(n):
            yield i, make_frame(i)
        return
    cap = cv2.VideoCapture(source)
    if abs(cap.get(cv2.CAP_PROP_FPS) - FPS) > 0.5:
        raise ValueError(f"{source}: expected native {FPS} fps")
    i = 0
    while n is None or i < n:
        ok, f = cap.read()
        if not ok:
            break
        yield i, cv2.resize(f, (W, H), interpolation=cv2.INTER_AREA)
        i += 1


def _bin(desc: str) -> Gst.Bin:
    return Gst.parse_bin_from_description(desc, True)  # ghost pads for unlinked ends


def make_rtx_sender(rtx: bool):
    state = {"elem": None}

    def request_aux_sender(rtpbin, session_id):
        if not rtx:
            return None
        b = Gst.Bin.new(f"rtx_send_{session_id}")
        e = Gst.ElementFactory.make("rtprtxsend", "rtxsend")
        e.set_property("payload-type-map", Gst.Structure.new_from_string(f"application/x-rtp-pt-map, {PT}=(uint){RTX_PT}"))
        e.set_property("max-size-time", RTX_HISTORY_MS)
        e.set_property("max-size-packets", 0)
        b.add(e)
        b.add_pad(Gst.GhostPad.new(f"src_{session_id}", e.get_static_pad("src")))
        b.add_pad(Gst.GhostPad.new(f"sink_{session_id}", e.get_static_pad("sink")))
        state["elem"] = e
        return b

    return request_aux_sender, state


def build(port: int, kbps: int, gop: int, rtcp_out: int, rtcp_in: int, rtx: bool, fec_pct: int = 0,
          host: str = "127.0.0.1"):
    pipe = Gst.Pipeline.new("sender")
    rb = Gst.ElementFactory.make("rtpbin", "rb")
    Gst.util_set_object_arg(rb, "rtp-profile", "avpf")
    # RTCP sender reports map RTP timestamps to the sender's NTP wall clock at *capture* time,
    # so the receiver can compute end-to-end delay without any sender-side log
    rb.set_property("rtcp-sync-send-time", False)
    aux, rtx_state = make_rtx_sender(rtx)
    rb.connect("request-aux-sender", aux)
    if fec_pct > 0:  # ULP-FEC (RFC 5109), secondary factor: parity packets on the same forward path
        rb.set_property("fec-encoders", Gst.Structure.new_from_string(
            f'fec,0="rtpulpfecenc\\ pt\\={FEC_PT}\\ percentage\\={fec_pct}\\ multipacket\\=true";'))
    pipe.add(rb)
    enc = _bin(
        f"appsrc name=src is-live=true format=time do-timestamp=false "
        f"caps=video/x-raw,format=BGRx,width={W},height={H},framerate={FPS}/1 ! "
        f"videoconvert ! video/x-raw,format=I420 ! "
        f"x264enc tune=zerolatency speed-preset=veryfast bitrate={kbps} key-int-max={gop} bframes=0 "
        f"option-string=\"nal-hrd=cbr:vbv-maxrate={kbps}:vbv-bufsize={kbps // 2}\" ! "
        f"video/x-h264,profile=constrained-baseline ! "
        f"rtph264pay mtu=1200 config-interval=1 pt={PT} timestamp-offset=0 seqnum-offset=0")
    rtp_out = _bin(f"identity name=count ! udpsink host={host} port={port} sync=false async=false buffer-size=8388608")
    rtcp_tx = _bin(f"udpsink host={host} port={rtcp_out} sync=false async=false")
    rtcp_rx = _bin(f"udpsrc port={rtcp_in}")
    for b in (enc, rtp_out, rtcp_tx, rtcp_rx):
        pipe.add(b)
    assert enc.link_pads("src", rb, "send_rtp_sink_0")
    assert rb.link_pads("send_rtp_src_0", rtp_out, "sink")
    assert rb.link_pads("send_rtcp_src_0", rtcp_tx, "sink")
    assert rtcp_rx.link_pads("src", rb, "recv_rtcp_sink_0")
    return pipe, rtx_state


def run(source: str, port: int, kbps: int, n: int | None, manifest: str, gop: int = 25,
        rtcp_out: int | None = None, rtcp_in: int | None = None, rtx: bool = True, fec_pct: int = 0,
        host: str = "127.0.0.1"):
    Gst.init(None)
    rtcp_out = rtcp_out or port + 3  # receiver's RTCP port (RTP port + 2 + 1 by convention here)
    rtcp_in = rtcp_in or port + 1
    pipe, rtx_state = build(port, kbps, gop, rtcp_out, rtcp_in, rtx, fec_pct, host)
    src = pipe.get_by_name("src")
    n_rtp = [0]

    def _count(pad, info):
        if info.type & Gst.PadProbeType.BUFFER_LIST:
            n_rtp[0] += info.get_buffer_list().length()
        else:
            n_rtp[0] += 1
        return Gst.PadProbeReturn.OK

    pipe.get_by_name("count").get_static_pad("src").add_probe(
        Gst.PadProbeType.BUFFER | Gst.PadProbeType.BUFFER_LIST, _count)
    pipe.set_state(Gst.State.PLAYING)
    t0 = time.monotonic()
    sent = 0
    for i, f in frames(source, n):
        target = t0 + i / FPS
        delay = target - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        # BGRx (4 bytes/pixel): rows are never padded, unlike 3-byte BGR at odd widths
        bgrx = np.empty((H, W, 4), np.uint8)
        bgrx[..., :3] = f
        bgrx[..., 3] = 255
        buf = Gst.Buffer.new_wrapped(bgrx.tobytes())
        buf.pts = i * Gst.SECOND // FPS
        buf.duration = Gst.SECOND // FPS
        src.emit("push-buffer", buf)
        sent += 1
    # keep serving retransmission requests for the last frames before shutting down
    time.sleep(1.0 if rtx else 0.2)
    src.emit("end-of-stream")
    pipe.get_bus().timed_pop_filtered(5 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    e = rtx_state["elem"]
    rtx_stats = {"rtx_requests_received": e.get_property("num-rtx-requests") if e else 0,
                 "rtx_packets_sent": e.get_property("num-rtx-packets") if e else 0}
    pipe.set_state(Gst.State.NULL)
    os.makedirs(os.path.dirname(os.path.abspath(manifest)), exist_ok=True)
    with open(manifest, "w") as fh:
        json.dump({"sender_t0_monotonic": t0, "frames_sent": sent, "rtp_packets_sent": n_rtp[0],
                   "rtx": rtx, "fec_pct": fec_pct, **rtx_stats, "fps": FPS, "kbps": kbps, "gop": gop,
                   "source": source, "gst": Gst.version_string()}, fh, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="synthetic")
    ap.add_argument("--port", type=int, required=True, help="forward RTP destination (relay or receiver)")
    ap.add_argument("--host", default="127.0.0.1", help="destination address (receiver namespace for NetEm runs)")
    ap.add_argument("--rtcp-out", type=int, default=None, help="receiver RTCP port (default port+3)")
    ap.add_argument("--rtcp-in", type=int, default=None, help="local port for receiver RTCP/NACK (default port+1)")
    ap.add_argument("--kbps", type=int, required=True)
    ap.add_argument("--frames", type=int, default=None)
    ap.add_argument("--gop", type=int, default=25)
    ap.add_argument("--no-rtx", action="store_true", help="disable retransmission (sensitivity condition)")
    ap.add_argument("--fec", type=int, default=0, metavar="PCT", help="ULP-FEC overhead percentage (0 = off; secondary factor)")
    ap.add_argument("--manifest", required=True)
    a = ap.parse_args()
    run(a.source, a.port, a.kbps, a.frames, a.manifest, a.gop, a.rtcp_out, a.rtcp_in, rtx=not a.no_rtx, fec_pct=a.fec,
        host=a.host)


if __name__ == "__main__":
    main()
