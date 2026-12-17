# «קולנוע»'s studio — OpenMontage (github.com/OpenMontageInc/OpenMontage, AGPL-3.0) as the office's video studio (DGO-2629).
# Upstream is taken whole at one pinned commit and never mixed into the office's code: it lives in /opt/openmontage
# exactly as published (its LICENSE beside it), and the office's own files — the screen, the driver — are in /opt/dgo.
# Everything a render needs is in the image (python 3.11 + node 22 + ffmpeg + the Remotion and Playwright browsers),
# because the Dell (the herd's heavy work) has none of them on its host. No provider key is baked in or read from a
# file: every paid engine is off until the owner switches it on (DGO-1407, providers.json).
FROM node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb

ARG OPENMONTAGE_REF=2e003e65fa99a0f329478a2c1cdcf26bc481933a
ARG PLAYWRIGHT_VERSION=1.65.1

# python 3.11 (bookworm's, the version upstream pins), ffmpeg, the Hebrew fonts a caption needs, and the libraries
# Chrome Headless Shell loads (Remotion's list for Debian)
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv python3-pip git ca-certificates ffmpeg \
      fonts-noto-core fonts-noto-ui-core fonts-dejavu-core culmus \
      libnss3 libdbus-1-3 libatk1.0-0 libgbm1 libasound2 libxrandr2 libxkbcommon0 libxfixes3 libxcomposite1 \
      libxdamage1 libatk-bridge2.0-0 libpango-1.0-0 libcairo2 libcups2 \
    && rm -rf /var/lib/apt/lists/*

# upstream, at its pinned commit (one commit's tree, no history)
RUN git init -q /opt/openmontage && cd /opt/openmontage \
    && git remote add origin https://github.com/OpenMontageInc/OpenMontage.git \
    && git fetch -q --depth 1 origin "${OPENMONTAGE_REF}" && git checkout -q FETCH_HEAD \
    && echo "${OPENMONTAGE_REF}" > /opt/openmontage/.upstream-ref && rm -rf .git

RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir 'pip>=26.2.2' \
    && /opt/venv/bin/pip install --no-cache-dir -r /opt/openmontage/requirements.txt piper-tts

ENV PATH=/opt/venv/bin:$PATH \
    REMOTION_CONCURRENCY=2 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright \
    npm_config_update_notifier=false

# Remotion and its browser; Playwright (the screen recorder of upstream's playwright-recording skill) and its own
RUN cd /opt/openmontage/remotion-composer && npm ci --no-audit --no-fund && npx remotion browser ensure \
    && mkdir -p /opt/capture && cd /opt/capture && npm init -y >/dev/null \
    && npm i --no-audit --no-fund "playwright@${PLAYWRIGHT_VERSION}" && npx playwright install chromium \
    && npm cache clean --force

# Where upstream writes its work, sent to the app's store (/work, data/kolnoa/work): a project, its pipeline
# state, its renders and its library survive the container
RUN cd /opt/openmontage && for d in projects pipeline output library; do rm -rf "$d"; ln -s "/work/$d" "$d"; done \
    && mkdir -p /work && chown -R node:node /work /opt/openmontage/remotion-composer

COPY --chown=node:node server.py om.py capture.mjs providers.json /opt/dgo/
COPY --chown=node:node static/ /opt/dgo/static/
RUN ln -s /opt/capture/node_modules /opt/dgo/node_modules

USER node
WORKDIR /opt/openmontage
EXPOSE 8770
CMD ["python3", "-u", "/opt/dgo/server.py"]
