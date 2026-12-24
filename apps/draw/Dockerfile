# draw — the DGO's own image model. stable-diffusion.cpp's VULKAN build (leejet/stable-diffusion.cpp, pinned
# to one release and checked by sha256) around FLUX.3 Image Klein in GGUF: a 4-step distilled model that
# draws and edits. The Vulkan build also carries the CPU backends, so the same image draws on a GPU where the
# machine has one (the Dell's AMD Radeon, measured 2026-12-23, DGO-3811) and on the CPU where it has none
# (examplen). Nothing here talks to the internet at run time — the weights come once, through fetch_models.py.
#
# The ONE Python base across every first-party service (platform-base/machine/Dockerfile says why 3.12).
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

# libgomp1 is what the CPU backends link against (it is not in the slim base); mesa-vulkan-drivers +
# libvulkan1 are the GPU's driver and loader (RADV for AMD, ANV/HASVK for Intel); ca-certificates is for the
# weights' own download at first start, from fetch_models.py.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 mesa-vulkan-drivers libvulkan1 ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

# The engine, pinned: a release tag, a file, and its sha256 — a build that downloads "latest" is a build
# nobody can reproduce (AGENTS.md rule 4). The zip carries sd-cli and its ggml libraries.
ARG SD_RELEASE=master-1288-addada6
ARG SD_SHA256=c2eec01e4a797e1c1d07d6cf14f020d012c68f7ecfa1211835f2eb4050bae503
RUN curl -fsSL -o /tmp/sd.zip \
      "https://github.com/leejet/stable-diffusion.cpp/releases/download/${SD_RELEASE}/sd-master-${SD_RELEASE##*-}-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip" \
 && echo "${SD_SHA256}  /tmp/sd.zip" | sha256sum -c - \
 && mkdir -p /opt/sd \
 && python3 -c "import zipfile; zipfile.ZipFile('/tmp/sd.zip').extractall('/opt/sd')" \
 && chmod +x /opt/sd/sd-cli \
 && rm -f /tmp/sd.zip \
 && test -x /opt/sd/sd-cli

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY *.py ./
COPY models.yaml ./
COPY static/ ./static/
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# the engine finds its ggml backends beside the binary
ENV LD_LIBRARY_PATH=/opt/sd \
    DRAW_MODELS=/data/models \
    DRAW_IMAGES=/data/images \
    DRAW_THREADS=3

EXPOSE 8080
ENTRYPOINT ["/entrypoint.sh"]
