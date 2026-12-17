# kolnoa-audio — «קולנוע»'s sound room (x4435 §4; approved downloads msg 4507 = x4435 §5 path 1, items 4-6, 8, 9).
#   Chatterbox Multilingual 0.1.7 on CPU torch 2.6.0, phonikud niqqud, FluidSynth + FluidR3_GM (MIT), whisper.cpp
#   v1.9.6, ffmpeg (mp3 + loudness). The model WEIGHTS are not in the image: they live in the models volume
#   (/models, see apps/kolnoa/DOWNLOADS.md). The container is run on demand only (2 CPUs, ≤ 6 GB).
# Sources: deb.debian.org (apt), github.com/ggml-org (the whisper.cpp tag tarball, sha256-pinned),
#   download.pytorch.org/whl/cpu (torch), pypi.org (the rest). No install script is piped from curl.

# ── whisper.cpp, built from its pinned release tag ───────────────────────────────────────────────────
FROM python:3.12-slim AS whisper
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake \
    && rm -rf /var/lib/apt/lists/*
# v1.9.6 = commit 96ec4d9823e9d0211944172da35f9f29134af990
ADD --checksum=sha256:7ab15dc88022d2425ad94dcffd8abbf1b6d7018089b4e48d6b40780738e0b445 \
    https://github.com/ggml-org/whisper.cpp/archive/refs/tags/v1.9.6.tar.gz /src/whisper.tgz
RUN mkdir -p /src/w && tar -xzf /src/whisper.tgz -C /src/w --strip-components=1 \
    && cmake -S /src/w -B /src/b -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DGGML_NATIVE=OFF \
       -DGGML_AVX=ON -DGGML_AVX2=ON -DGGML_FMA=ON -DGGML_F16C=ON -DWHISPER_BUILD_TESTS=OFF -DWHISPER_BUILD_SERVER=OFF \
    && cmake --build /src/b -j 2 --target whisper-cli whisper-quantize \
    && mkdir -p /out && cp /src/b/bin/whisper-cli /src/b/bin/whisper-quantize /out/ && cp /src/w/LICENSE /out/whisper.cpp-LICENSE

# ── the runtime ──────────────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        fluidsynth fluid-soundfont-gm ffmpeg libsndfile1 libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=whisper /out/whisper-cli /out/whisper-quantize /usr/local/bin/
COPY --from=whisper /out/whisper.cpp-LICENSE /usr/share/doc/whisper.cpp/LICENSE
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
