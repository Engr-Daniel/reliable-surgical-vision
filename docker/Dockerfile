# Reproducible environment for the media pipeline, features and analysis (pipeline-spec §6).
# Ubuntu 24.04 gives GStreamer 1.24.2, the version used in development.
#
#   docker build -t rsv -f docker/Dockerfile .
#   docker run --rm -it -v $PWD:/work -v /data:/data rsv pytest -q          # tests
#   docker run --rm -it --cap-add NET_ADMIN -v $PWD:/work rsv \
#       python scripts/netem_crosscheck.py --conds T1,T2,T3,T4,T5           # needs sch_netem on the host kernel
#
# Not built in the development sandbox (no Docker there). Its components were used there
# (same GStreamer, the same static ffmpeg build, the pinned Python packages), but the image
# itself is untested. Pin the base image digest when the study runs start.
FROM ubuntu:24.04

ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        python3 python3-venv python3-dev build-essential pkg-config ca-certificates curl xz-utils \
        gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-bad \
        gstreamer1.0-plugins-ugly gstreamer1.0-libav gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
        libgirepository-2.0-dev libcairo2-dev ffmpeg iproute2 \
    && rm -rf /var/lib/apt/lists/*

# ffmpeg with libvmaf for RQ3 (the distribution build may lack it). Static GPL build by BtbN;
# record the exact build string (ffmpeg -version) in each run manifest.
RUN mkdir -p /opt/ffmpeg-vmaf && \
    curl -fsSL https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-linux64-gpl.tar.xz \
      | tar -xJ -C /opt/ffmpeg-vmaf --strip-components=1 && \
    /opt/ffmpeg-vmaf/bin/ffmpeg -hide_banner -filters | grep -q libvmaf
ENV RSV_FFMPEG=/opt/ffmpeg-vmaf/bin/ffmpeg

# Clean venv (not --system-site-packages: the distro 'gi' module shadows PyGObject)
COPY requirements.txt requirements-ml.txt /tmp/
RUN python3 -m venv /opt/venv && /opt/venv/bin/pip install --no-cache-dir -U pip && \
    /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements.txt && \
    /opt/venv/bin/pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu "torch>=2.4" "torchvision>=0.19" && \
    /opt/venv/bin/pip install --no-cache-dir -r /tmp/requirements-ml.txt
ENV PATH=/opt/venv/bin:$PATH PYTHONPATH=/work
WORKDIR /work
