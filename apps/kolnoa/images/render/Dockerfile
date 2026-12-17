# kolnoa-render — «קולנוע»'s editing room (x4435 §4; approved downloads msg 4507 = x4435 §5 path 1, items 2, 3, 10).
#   Node 22 (the official node:22-slim image), HyperFrames 0.10.4 (npm, Apache-2.0), ffmpeg and melt (MLT, LGPL)
#   and Chromium for HyperFrames' renderer — all from deb.debian.org. Run on demand: 2 CPUs, 2 GB.
# npm packages are installed with --ignore-scripts: no postinstall runs, and puppeteer never fetches a browser —
# HyperFrames is pointed at Debian's chromium (PUPPETEER_EXECUTABLE_PATH).
FROM node:22-slim
RUN apt-get update && apt-get install -y --no-install-recommends \
        ffmpeg melt chromium fonts-dejavu-core ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV NPM_CONFIG_UPDATE_NOTIFIER=false NPM_CONFIG_FUND=false NPM_CONFIG_AUDIT=false \
    PUPPETEER_SKIP_DOWNLOAD=1 PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium CHROME_PATH=/usr/bin/chromium \
    HYPERFRAMES_CHROME_PATH=/usr/bin/chromium
RUN npm install -g --ignore-scripts hyperframes@0.10.4 \
    && npm ls -g --all --json > /usr/share/doc/kolnoa-render-npm.json
WORKDIR /work
ENTRYPOINT ["bash", "-lc"]
CMD ["ffmpeg -version | head -1; melt -version 2>&1 | head -1; hyperframes --version"]
