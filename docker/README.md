# Container

`docker/Dockerfile` pins the environment the pipeline was developed in: Ubuntu 24.04 (GStreamer 1.24.2), a clean Python venv with `requirements.txt` and `requirements-ml.txt`, CPU PyTorch, and a static ffmpeg with **libvmaf** for RQ3 (`RSV_FFMPEG`).

```bash
docker build -t rsv -f docker/Dockerfile .
docker run --rm -v $PWD:/work rsv pytest -q
```

Network emulation with kernel NetEm needs `--cap-add NET_ADMIN` and a host kernel with `sch_netem` (`sudo modprobe sch_netem`). The cross-check of the NetEm and relay backends is `scripts/netem_crosscheck.py` (pipeline-spec §9).

Status: the image has **not** been built yet (no Docker in the development sandbox). Its components were used there: GStreamer 1.24.2, the same static ffmpeg build with libvmaf, and the pinned Python packages. Build it once on the study machine and run the tests inside it before any study run.
