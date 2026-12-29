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

COPY asr ./asr
# the tile «שמע»: three files the service serves itself (asr/app.py, «the screen»)
COPY static ./static

# /data holds the pinned model, the uploads and the job records. The model is fetched once from
# Hugging Face at the pinned revision and then never again; inference itself needs no network.
VOLUME ["/data"]
EXPOSE 8987

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://localhost:8987/healthz',timeout=8).status==200 else 1)"

CMD ["python", "-m", "asr.app"]
