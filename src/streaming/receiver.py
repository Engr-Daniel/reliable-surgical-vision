"""RTP/H.264 receiver with RTCP feedback, NACK/RTX and receiver-side logging (pipeline-spec §4–5).

Transport mirrors the sender: ``rtpbin`` with the RTP/AVPF profile. With RTX on, the
jitter buffer (``do-retransmission``) asks for missing packets; ``rtpbin`` turns those
requests into RTCP NACKs sent to the sender on the unimpaired reverse path, and an
``rtprtxreceive`` aux receiver turns arriving RTX packets (pt 97) back into the original
packets before the jitter buffer.

Writes receiver-observable logs (no emulator ground truth is available here):
  packets.csv  one row per UDP datagram arriving from the network, before RTX restoration:
               arrival_s (receiver monotonic), seq, rtp_ts, bytes, pt, ssrc,
               osn (original sequence number for RTX packets; -1 otherwise)
  frames.csv   one row per decoded frame: arrival_s, pts_ns, rtp_ts, src_idx (= rtp_ts / 3600),
               barcode_idx (synthetic source only; -1 otherwise), and full-resolution pixel
               measures blockiness and lap_var (V1), arrival_unix_ns (receiver wall clock) and
               capture_ntp_ns (the frame's capture time on the sender's NTP clock, recovered
               from RTCP sender reports; empty until the first report arrives). Their difference
               is the end-to-end delay, given synchronised clocks (NTP/PTP; same host here)
  decoded.pack/.idx.npy  every decoded frame as a 448x252 JPEG (FramePack; row i = frames.csv
               row i). This is the model tap: the phase model reads the frame each 1-fps
               display tick shows (src/features/model_tap.py)
  jb.csv       jitter-buffer stats sampled every 40 ms (incl. RTX requests and successes)
  decoder_events.csv  decoder warnings/errors with time
  rx_summary.json     end-of-run RTX counters
Optionally saves 160x90 grey thumbnails of decoded frames (thumbs.npy) for V1 features.
"""
from __future__ import annotations

import argparse
import csv
import os
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstRtp", "1.0")
from gi.repository import GLib, Gst, GstRtp  # noqa: E402

import numpy as np  # noqa: E402
import cv2  # noqa: E402

from ..data.framepack import FramePackWriter  # noqa: E402
from ..features.pixel_quality import blockiness, laplacian_var  # noqa: E402
from .synthetic import H, W, read_barcode  # noqa: E402

TAP_SIZE = (448, 252)  # (W, H): same as the M1 training frames

RTP_PER_FRAME = 90000 // 25
PT, RTX_PT, FEC_PT = 96, 97, 100
FEC_STORAGE_MS = 250  # how long media packets are kept for FEC recovery
H264_CAPS = "application/x-rtp,media=video,clock-rate=90000,encoding-name=H264,payload=96"
RTX_CAPS = f"application/x-rtp,media=video,clock-rate=90000,encoding-name=RTX,payload={RTX_PT},apt={PT}"
FEC_CAPS = f"application/x-rtp,media=video,clock-rate=90000,encoding-name=ULPFEC,payload={FEC_PT}"


def _find(bin_: Gst.Bin, factory: str):
    """First element made by ``factory`` anywhere inside ``bin_``."""
    it = bin_.iterate_recurse()
    while True:
        res, el = it.next()
        if res != Gst.IteratorResult.OK:
            return None
        f = el.get_factory()
        if f is not None and f.get_name() == factory:
            return el


def run(port: int, outdir: str, duration: float, jb_latency_ms: int = 100, synthetic: bool = True,
        thumbs: bool = True, rtx: bool = True, rtcp_in: int | None = None, rtcp_out: int | None = None,
        save_frames: bool = True, jpeg_quality: int = 90, fec: bool = False, save_video: str | None = None,
        rtcp_host: str = "127.0.0.1"):
    Gst.init(None)
    os.makedirs(outdir, exist_ok=True)
    rtcp_in = rtcp_in or port + 1
    rtcp_out = rtcp_out or port - 1  # sender's RTCP port when the sender's RTP port is port-2

    pipe = Gst.Pipeline.new("receiver")
    rb = Gst.ElementFactory.make("rtpbin", "rb")
    Gst.util_set_object_arg(rb, "rtp-profile", "avpf")
    rb.set_property("latency", jb_latency_ms)
    rb.set_property("do-retransmission", rtx)
    rb.set_property("drop-on-latency", False)
    rb.set_property("add-reference-timestamp-meta", True)  # sender NTP capture time per buffer (via RTCP SR)
    pipe.add(rb)
    state = {"jbs": {}, "rtxrecv": None, "fecdec": None}

    def request_pt_map(_rb, _session, pt):
        return Gst.Caps.from_string(RTX_CAPS if pt == RTX_PT else FEC_CAPS if pt == FEC_PT else H264_CAPS)

    def request_aux_receiver(_rb, session_id):
        if not rtx:
            return None
        b = Gst.Bin.new(f"rtx_recv_{session_id}")
        e = Gst.ElementFactory.make("rtprtxreceive", "rtxrecv")
        e.set_property("payload-type-map", Gst.Structure.new_from_string(f"application/x-rtp-pt-map, {PT}=(uint){RTX_PT}"))
        b.add(e)
        b.add_pad(Gst.GhostPad.new(f"src_{session_id}", e.get_static_pad("src")))
        b.add_pad(Gst.GhostPad.new(f"sink_{session_id}", e.get_static_pad("sink")))
        state["rtxrecv"] = e
        return b

    def new_jitterbuffer(_rb, jb, _session, ssrc):
        state["jbs"][ssrc] = jb

    rb.connect("request-pt-map", request_pt_map)
    rb.connect("request-aux-receiver", request_aux_receiver)
    rb.connect("new-jitterbuffer", new_jitterbuffer)
    if fec:
        # Declared through rtpbin's fec-decoders property: rtpbin then wires its own packet storage
        # into the decoder. (Creating the decoder in a Python signal handler and passing it the
        # storage object crashed GStreamer at teardown.) The storage keeps FEC_STORAGE_MS of packets.
        rb.set_property("fec-decoders", Gst.Structure.new_from_string(f'fec,0="rtpulpfecdec\\ pt\\={FEC_PT}";'))

        def new_storage(_rb, storage, _session):
            storage.set_property("size-time", FEC_STORAGE_MS * Gst.MSECOND)

        rb.connect("new-storage", new_storage)

    rtp_in = Gst.parse_bin_from_description(
        f"udpsrc name=udp port={port} caps=\"application/x-rtp,media=video,clock-rate=90000\" buffer-size=4194304", True)
    rtcp_rx = Gst.parse_bin_from_description(f"udpsrc port={rtcp_in}", True)
    rtcp_tx = Gst.parse_bin_from_description(f"udpsink host={rtcp_host} port={rtcp_out} sync=false async=false", True)
    # RQ3 runs also keep the decoded video losslessly (x264, constant quantiser 0) for VMAF; one frame per decoded
    # frame, in the same order as frames.csv. Deleted after VMAF is computed.
    tee_video = (f"t. ! queue max-size-buffers=0 max-size-time=0 max-size-bytes=0 ! videoconvert ! video/x-raw,format=I420 ! "
                 f"x264enc pass=quant quantizer=0 speed-preset=ultrafast tune=zerolatency key-int-max=250 ! matroskamux ! "
                 f"filesink location={save_video} sync=false async=false") if save_video else ""
    dec = Gst.parse_bin_from_description(
        f"rtph264depay name=depay ! h264parse ! avdec_h264 name=dec ! tee name=t "
        f"t. ! queue ! videoconvert ! video/x-raw,format=BGRx,width={W},height={H} ! "
        f"appsink name=sink emit-signals=true sync=false max-buffers=200 drop=false {tee_video}", True)
    for b in (rtp_in, rtcp_rx, rtcp_tx, dec):
        pipe.add(b)
    assert rtp_in.link_pads("src", rb, "recv_rtp_sink_0")
    assert rtcp_rx.link_pads("src", rb, "recv_rtcp_sink_0")
    assert rb.link_pads("send_rtcp_src_0", rtcp_tx, "sink")

    def on_pad_added(_rb, pad):
        name = pad.get_name()
        if name.startswith(f"recv_rtp_src_0_") and name.endswith(f"_{PT}") and not dec.get_static_pad("sink").is_linked():
            pad.link(dec.get_static_pad("sink"))
        elif name.startswith("recv_rtp_src_"):
            # any other payload (e.g. FEC packets passed through): an unlinked pad returns
            # NOT_LINKED upstream, which stops udpsrc and silently ends the whole stream
            sink = Gst.ElementFactory.make("fakesink")
            sink.set_property("sync", False)
            pipe.add(sink)
            sink.sync_state_with_parent()
            pad.link(sink.get_static_pad("sink"))

    rb.connect("pad-added", on_pad_added)

    t_ref = time.monotonic()
    pk_f = open(os.path.join(outdir, "packets.csv"), "w", newline="")
    fr_f = open(os.path.join(outdir, "frames.csv"), "w", newline="")
    jb_f = open(os.path.join(outdir, "jb.csv"), "w", newline="")
    ev_f = open(os.path.join(outdir, "decoder_events.csv"), "w", newline="")
    pk, fr, jbw, ev = csv.writer(pk_f), csv.writer(fr_f), csv.writer(jb_f), csv.writer(ev_f)
    pk.writerow(["arrival_s", "seq", "rtp_ts", "bytes", "pt", "ssrc", "osn"])
    fr.writerow(["arrival_s", "pts_ns", "rtp_ts", "src_idx", "barcode_idx", "blockiness", "lap_var",
                 "arrival_unix_ns", "capture_ntp_ns"])
    ntp_caps = Gst.Caps.from_string("timestamp/x-ntp")
    pts_to_ntp: dict[int, int] = {}
    packw = FramePackWriter(os.path.join(outdir, "decoded")) if save_frames else None
    jbw.writerow(["t_s", "num_pushed", "num_lost", "num_late", "num_duplicates", "avg_jitter_ns",
                  "rtx_count", "rtx_success_count", "rtx_per_packet", "rtx_rtt_ns"])
    ev.writerow(["t_s", "type", "source", "message"])
    pts_to_rtp: dict[int, int] = {}
    thumbs_list = []

    def on_packet(pad, info):
        # logging must never drop a packet: any error here is recorded, and the packet passes
        try:
            _log_packet(info.get_buffer())
        except Exception as exc:  # noqa: BLE001
            ev.writerow([f"{time.monotonic() - t_ref:.6f}", "logger-error", "packets.csv", repr(exc)])
        return Gst.PadProbeReturn.OK

    def _log_packet(buf):
        ok, rtp = GstRtp.RTPBuffer.map(buf, Gst.MapFlags.READ)
        if not ok:
            return
        try:
            pt = rtp.get_payload_type()
            osn = -1
            if pt == RTX_PT:  # RFC 4588: payload starts with the original sequence number
                data = rtp.get_payload().get_data()
                if len(data) >= 2:
                    osn = (data[0] << 8) | data[1]
            pk.writerow([f"{time.monotonic() - t_ref:.6f}", rtp.get_seq(), rtp.get_timestamp(), buf.get_size(),
                         pt, rtp.get_ssrc(), osn])
        finally:
            rtp.unmap()

    def on_depay(pad, info):
        buf = info.get_buffer()
        ok, rtp = GstRtp.RTPBuffer.map(buf, Gst.MapFlags.READ)
        if ok:
            pts_to_rtp[buf.pts] = rtp.get_timestamp()
            rtp.unmap()
            meta = buf.get_reference_timestamp_meta(ntp_caps)
            if meta is not None:
                pts_to_ntp[buf.pts] = meta.timestamp
        return Gst.PadProbeReturn.OK

    pipe.get_by_name("udp").get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, on_packet)
    pipe.get_by_name("depay").get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, on_depay)

    def on_sample(sink):
        s = sink.emit("pull-sample")
        buf = s.get_buffer()
        now = time.monotonic() - t_ref
        now_unix = time.time_ns()
        rtp_ts = pts_to_rtp.pop(buf.pts, -1)
        ntp = pts_to_ntp.pop(buf.pts, None)
        ok, m = buf.map(Gst.MapFlags.READ)
        bc, blk, lap = -1, np.nan, np.nan
        if ok:
            stride = len(m.data) // H
            img = np.ndarray((H, W, 4), np.uint8, m.data, strides=(stride, 4, 1))[..., :3]
            if synthetic:
                bc = read_barcode(img)
            grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            blk, lap = blockiness(grey), laplacian_var(grey)
            if thumbs:
                thumbs_list.append(cv2.resize(grey, (160, 90), interpolation=cv2.INTER_AREA))
            if packw is not None:
                small = cv2.resize(img, TAP_SIZE, interpolation=cv2.INTER_AREA)
                okj, enc = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality])
                packw.add(enc.tobytes())
            buf.unmap(m)
        elif packw is not None:  # keep decoded.pack row-aligned with frames.csv even if mapping fails
            okj, enc = cv2.imencode(".jpg", np.full((TAP_SIZE[1], TAP_SIZE[0], 3), 128, np.uint8))
            packw.add(enc.tobytes())
        fr.writerow([f"{now:.6f}", buf.pts, rtp_ts, rtp_ts // RTP_PER_FRAME if rtp_ts >= 0 else -1, bc,
                     f"{blk:.4f}", f"{lap:.2f}", now_unix, "" if ntp is None else ntp])
        return Gst.FlowReturn.OK

    pipe.get_by_name("sink").connect("new-sample", on_sample)

    def sample_jb():
        if not state["jbs"]:
            return True
        # one jitter buffer per SSRC; the media stream's is the one that has received packets
        st = max((j.get_property("stats") for j in list(state["jbs"].values())),
                 key=lambda x: x.get_value("num-pushed") if x.has_field("num-pushed") else -1)
        get = lambda k: st.get_value(k) if st.has_field(k) else -1
        jbw.writerow([f"{time.monotonic() - t_ref:.6f}", get("num-pushed"), get("num-lost"), get("num-late"),
                      get("num-duplicates"), get("avg-jitter"), get("rtx-count"), get("rtx-success-count"),
                      get("rtx-per-packet"), get("rtx-rtt")])
        return True

    def on_msg(bus, msg):
        if msg.type in (Gst.MessageType.WARNING, Gst.MessageType.ERROR):
            err, _ = msg.parse_warning() if msg.type == Gst.MessageType.WARNING else msg.parse_error()
            ev.writerow([f"{time.monotonic() - t_ref:.6f}", msg.type.first_value_nick, msg.src.get_name(), err.message])
        return True

    bus = pipe.get_bus()
    bus.add_signal_watch()
    bus.connect("message", on_msg)
    loop = GLib.MainLoop()
    GLib.timeout_add(40, sample_jb)
    GLib.timeout_add(int(duration * 1000), loop.quit)
    pipe.set_state(Gst.State.PLAYING)
    with open(os.path.join(outdir, "receiver_t_ref.txt"), "w") as fh:
        fh.write(f"{t_ref:.9f}\n")
    loop.run()
    if save_video:  # finalise the Matroska file (index, duration) before tearing down
        pipe.send_event(Gst.Event.new_eos())
        pipe.get_bus().timed_pop_filtered(10 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    e = state["rtxrecv"]
    summary = {"rtx": rtx, "jb_latency_ms": jb_latency_ms,
               "rtx_requests": e.get_property("num-rtx-requests") if e else 0,
               "rtx_packets_received": e.get_property("num-rtx-packets") if e else 0,
               "rtx_packets_associated": e.get_property("num-rtx-assoc-packets") if e else 0,
               "fec": fec, "fec_decoder_found": False}
    fd = _find(rb, "rtpulpfecdec") if fec else None
    if fd is not None:
        summary["fec_decoder_found"] = True
        summary.update({"fec_recovered": fd.get_property("recovered"), "fec_unrecovered": fd.get_property("unrecovered")})
    pipe.set_state(Gst.State.NULL)
    for f in (pk_f, fr_f, jb_f, ev_f):
        f.close()
    if packw is not None:
        packw.close()
    import json
    with open(os.path.join(outdir, "rx_summary.json"), "w") as fh:
        json.dump(summary, fh, indent=1)
    if thumbs and thumbs_list:
        np.save(os.path.join(outdir, "thumbs.npy"), np.stack(thumbs_list))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--jb-latency", type=int, default=100)
    ap.add_argument("--real-source", action="store_true", help="disable barcode readout")
    ap.add_argument("--no-rtx", action="store_true", help="disable NACK/retransmission (sensitivity condition)")
    ap.add_argument("--fec", action="store_true", help="enable the ULP-FEC decoder (sender must use --fec)")
    ap.add_argument("--save-video", default=None, help="also write the decoded video losslessly (RQ3 VMAF)")
    ap.add_argument("--rtcp-host", default="127.0.0.1", help="sender address for RR/NACK (NetEm runs)")
    ap.add_argument("--rtcp-in", type=int, default=None, help="local RTCP port (default port+1)")
    ap.add_argument("--rtcp-out", type=int, default=None, help="sender's RTCP port for RR/NACK (default port-1)")
    a = ap.parse_args()
    run(a.port, a.out, a.duration, a.jb_latency, synthetic=not a.real_source, rtx=not a.no_rtx,
        rtcp_in=a.rtcp_in, rtcp_out=a.rtcp_out, fec=a.fec, save_video=a.save_video,
        rtcp_host=a.rtcp_host)


if __name__ == "__main__":
    main()
