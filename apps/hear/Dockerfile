# hear — «שמע», the office's speech-to-text service (asr/app.py) and its screen (static/).
#
# It was apitools' second container (its transcriber part) until DGO-3808 made it an app of its own. The split
# was a memory decision and still is (same reasoning as sites/sites-render): the model is ~1 GB resident,
# peaks at ~2.5 GB while it loads, and holds a whole core while it transcribes. Beside OCR it would fight
# the document pipeline for the same cgroup; apart, it is capped, idled and unloaded on its own.
#
# No ffmpeg on purpose: PyAV (faster-whisper's decoder) ships the FFmpeg libraries and already
# resamples to the 16 kHz mono that Whisper's mel front end is defined on. The main apitools image
# dropped ffmpeg for the same reason.
# …and whisper.cpp's own Vulkan build, for a machine with a graphics card (asr/card.py): two programs and their libraries
# are taken from it, nothing is compiled here. Pinned 2026-12-29 (tag main-vulkan).
FROM ghcr.io/ggml-org/whisper.cpp@sha256:7d563ca11c0ac8f87b0bd04873feb039b8dc9a996ebc693f79bf816b9344eeb2 AS card

# …and TinyASR, the engine of Telegram's own app (asr/tiny.py): a Rust library with no dependencies, published as source
# only, so it is compiled here — from a pinned commit, whose id is the check of its bytes. Only its source is fetched: the
# repository also carries every language's model (1.3 GB), and hear takes the ones it is asked for from Hugging Face.
FROM rust:1-slim-bookworm@sha256:caa025454039d15b7ee1b7b546feda744fd691614fb9a9299c92b33459e0d7de AS tinyasr
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git init -q && git remote add origin https://github.com/dkaraush/tinyasr.git \
 && git fetch -q --depth 1 --filter=blob:none origin c2e03f26442ab2e4b9e14c3919a85eede2f86d84 \
 && git checkout -q FETCH_HEAD -- Cargo.toml src \
 && cargo rustc --release --lib --features c-api --crate-type cdylib

FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8987 \
    LOG_LEVEL=INFO

# libgomp1: CTranslate2 (faster-whisper's backend) links OpenMP, and the manylinux wheel does not
# bundle it — without this the import fails with "libgomp.so.1: cannot open shared object file".
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY asr/requirements.txt ./asr/requirements.txt
# The diarizer's runtime (DGO-1627). torch comes from the CPU index on purpose: PyPI's default
# `torch` wheel is the CUDA build (some 2 GB) for a box that has no GPU. The ECAPA model is fetched
# HERE, once, at a pinned revision, into /opt/diarize — the same discipline as the pinned ASR model,
# and the reason a job needs no network and no account at run time (the repo is public and ungated).
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch torchaudio
RUN pip install --no-cache-dir -r asr/requirements.txt
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('speechbrain/spkrec-ecapa-voxceleb', revision='0f99f2d0ebe89ac095bcc5903c4dd8f72b367286', local_dir='/opt/diarize')"
# …and point the model at its own files, so loading it never asks the Hub anything: the pretrainer's
# `pretrained_path` is a repo id in the published hyperparams, and speechbrain would fetch each of the
# four files over the network even when the directory is right there (measured 2026-11-09: offline
# mode then fails with LocalEntryNotFoundError). A path, and the office's inference is offline.
RUN sed -i 's#^pretrained_path: .*#pretrained_path: /opt/diarize#' /opt/diarize/hyperparams.yaml \
 && grep -q '^pretrained_path: /opt/diarize$' /opt/diarize/hyperparams.yaml
# English's model, Parakeet (DGO-3808), runs on sherpa-onnx: one wheel with its own ONNX Runtime, no torch, no
# NeMo. Its own layer, pinned, after the heavy ones, so adding it re-downloads no torch on an office that built
# hear before. The weights themselves come like Whisper's: once, at a pinned revision, into /cache/models.
RUN pip install --no-cache-dir "sherpa-onnx==2.0.4"
# What the DGO's own learning needs (DGO-4187, asr/learn_model.py): onnx to write a taught model for sherpa, and the
# streaming zipformer's own code — seven files of icefall (k2-fsa, Apache-2.0) at a pinned commit, each one's bytes
# checked. Its other half, the checkpoint that can be trained, is a model: fetched into the cache when first needed.
RUN pip install --no-cache-dir "onnx==1.19.1" sentencepiece soundfile
COPY asr/fetch_icefall.py /tmp/fetch_icefall.py
RUN python /tmp/fetch_icefall.py /opt/icefall && rm /tmp/fetch_icefall.py

# The card's: Mesa's Vulkan driver (RADV for AMD, ANV for Intel) and the loader, then whisper.cpp's server and the tool that
# makes its model smaller. After the heavy layers, so an office that built hear before downloads no torch again. The
# last line is the proof that the two find their libraries in this image too.
RUN apt-get update && apt-get install -y --no-install-recommends libvulkan1 mesa-vulkan-drivers \
    && rm -rf /var/lib/apt/lists/*
COPY --from=card /usr/local/bin/whisper-server /usr/local/bin/whisper-quantize /usr/local/bin/
COPY --from=card /usr/local/lib/libwhisper.so* /usr/local/lib/libggml*.so* /usr/local/lib/
RUN ldconfig && ! ldd /usr/local/bin/whisper-server /usr/local/bin/whisper-quantize | grep "not found"

COPY --from=tinyasr /src/target/release/libtinyasr.so /usr/local/lib/
COPY asr ./asr
# …and the library is the one the code was written against (its API's version), or the image is not built
RUN python -c "from asr.tiny import library; library()"
# the tile «שמע»: three files the service serves itself (asr/app.py, «the screen»)
COPY static ./static

# /data holds the pinned model, the uploads and the job records. The model is fetched once from
# Hugging Face at the pinned revision and then never again; inference itself needs no network.
VOLUME ["/data"]
EXPOSE 8987

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://localhost:8987/healthz',timeout=8).status==200 else 1)"

CMD ["python", "-m", "asr.app"]
