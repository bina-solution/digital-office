# comfyui — ComfyUI (GPL-3.0, Comfy-Org) with its own node editor, and in front of it this app's recipes screen
# (server.py). The CPU build of torch: no machine of the herd has a card that could hold a video or a character model
# (the Dell's is 4 GiB and «ציור» draws on it), and the two recipes here were measured on a plain processor.
#
# Everything is pinned and in the image — the source by its tag and sha256, the three model files by theirs — so a
# start downloads nothing.
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates libgomp1 \
 && rm -rf /var/lib/apt/lists/*

ARG COMFY_TAG=v0.50.0
ARG COMFY_SHA256=c191c43fdf60f40005f546c9a7c4e140a576fc6e655269049ab58264eaba80cb
RUN curl -fsSL -o /tmp/c.tgz "https://codeload.github.com/Comfy-Org/ComfyUI/tar.gz/refs/tags/${COMFY_TAG}" \
 && echo "${COMFY_SHA256}  /tmp/c.tgz" | sha256sum -c - \
 && mkdir -p /opt/comfy && tar xzf /tmp/c.tgz -C /opt/comfy --strip-components=1 && rm /tmp/c.tgz

RUN pip install --no-cache-dir torch==2.16.0+cpu torchvision==0.29.2+cpu torchaudio==2.11.1+cpu --index-url https://download.pytorch.org/whl/cpu
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# the models, each at its address and checked: Real-ESRGAN's two (BSD-3-Clause) and BiRefNet (MIT)
COPY models.txt /opt/models/models.txt
RUN cd /opt/models && while read -r sha path url; do \
      case "${sha}" in ''|'#'*) continue ;; esac; \
      mkdir -p "$(dirname "${path}")" && curl -fsSL --retry 3 -o "${path}" "${url}" \
        && echo "${sha}  ${path}" | sha256sum -c - || exit 1; \
    done < models.txt

WORKDIR /app
COPY extra_model_paths.yaml server.py recipes.py ./
COPY static/ ./static/

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
EXPOSE 8080
CMD ["python", "server.py"]
