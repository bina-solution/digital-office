# voice — «קול», the DGO's text-to-speech service (DGO-3809).
# The engine's code, its models and its voices are in the image, pinned and checked (voice/fetch.py): a start downloads
# nothing, and the container speaks with no network at all.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/opt/engine \
    VOICE_MODELS=/opt/models \
    HF_HUB_OFFLINE=1 \
    PORT=8080

WORKDIR /app
# the models first (575 MB): a change of a package or of our code downloads none of them again
COPY voice/fetch.py /tmp/fetch.py
RUN python /tmp/fetch.py /opt/engine /opt/models
COPY requirements.txt ./
RUN pip install -r requirements.txt && pip check
COPY voice ./voice
COPY static ./static

# ONNX Runtime's official builds report to Microsoft unless this is set before they load (its docs/Privacy.md)
ENV ORT_DISABLE_TELEMETRY=1
# …and it takes a thread per core of the MACHINE, whatever the container may use: six threads on one core made the first
# sound 15 s late (the HP, 2026-12-27). Two fit the compose's cap.
ENV ORT_NUM_THREADS=2
USER 65534:65534
EXPOSE 8080
CMD ["python", "-m", "voice.app"]
