# kolnoa-audio — «קולנוע»'s sound room (x4435 §4; approved downloads msg 4507 = x4435 §5 path 1, items 4-6, 8).
#   Chatterbox Multilingual 0.1.7 on CPU torch 2.6.0, phonikud niqqud, FluidSynth + FluidR3_GM (MIT), ffmpeg
#   (mp3 + loudness). It transcribes nothing: `kolnoa hear` asks «שמע» (DGO-3808). The model WEIGHTS are not in the
#   image: they live in the models volume (/models, see apps/kolnoa/DOWNLOADS.md). The container is run on demand only
#   (2 CPUs, ≤ 6 GB).
# Sources: deb.debian.org (apt), download.pytorch.org/whl/cpu (torch), pypi.org (the rest). No install script is piped
#   from curl.

# ── the runtime ──────────────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        fluidsynth fluid-soundfont-gm ffmpeg libsndfile1 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PYTHONDONTWRITEBYTECODE=1
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch==2.6.0+cpu torchaudio==2.6.0+cpu
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt \
    && pip install --no-deps chatterbox-tts==0.1.7 \
    && pip freeze > /usr/share/doc/kolnoa-audio-freeze.txt
# offline at run time: the weights are read from /models, nothing is fetched
ENV HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HOME=/models/hf KOLNOA_MODELS=/models \
    KOLNOA_SOUNDFONT=/usr/share/sounds/sf2/FluidR3_GM.sf2 OMP_NUM_THREADS=2 MKL_NUM_THREADS=2
WORKDIR /app
ENTRYPOINT ["python3"]
