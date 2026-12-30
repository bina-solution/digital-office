# The runner of «אבטחת איכות» (DGO-4197): what the checks of a DGO are written in — python with pytest, node, bash, git —
# and the docker CLI, for a check that runs in the image its app is built into. The docker CLI is the static binary of
# the image the platform pins (platform-base/app-management/Dockerfile says why). Node is the binary of the newest
# image a node app of the DGO is built from, never the distribution's: an app's tests run here, and on a node older
# than its own they fail a call the app is right to make (DGO-4625; test_qa.py holds it no older). libatomic1 is for
# that binary where it links it: this base no longer carries it (apps/sites/Dockerfile.render, DGO-2026). No code of
# the DGO is copied in: the checkout is mounted, read-only.
FROM docker:28.5.2-cli@sha256:625d9431a9f54c5a2bc90f24f0e1c3d55b1349fd857dd85035f98c2c9acbdd4d AS dockercli
FROM node:24-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530 AS nodebin
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
RUN apt-get update \
 && apt-get install -y --no-install-recommends bash git libatomic1 procps \
 && rm -rf /var/lib/apt/lists/* \
 && git --version
COPY --from=nodebin /usr/local/bin/node /usr/local/bin/node
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
# …and compose, which a check of the compiler asks what it refuses (platform/manager/test_instances.py): without it that
# check was called a failure of the DGO on 2026-12-24, and it was this image's.
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/libexec/docker/cli-plugins/docker-compose
RUN pip install --no-cache-dir pytest==9.2.0 PyYAML==6.0.2 && node --version && docker --version && docker compose version
