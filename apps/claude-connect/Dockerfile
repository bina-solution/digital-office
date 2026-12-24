# claude-connect — «the door to Claude» (DGO-4062). One small Python server (stdlib only) that runs `./dgo <argv>` in
# the DGO's checkout for mcp's `dgo` tool. So the image carries exactly what `./dgo` needs on a Linux host, the same
# hands azaria carries: bash, git, curl, jq, PyYAML for the compiler, and the Docker CLI with its compose and buildx
# plugins at the engine's own release (docker:28.5.2-cli: 28.5.2 / compose 2.40.3 / buildx 0.29.1), the compose
# replaced by the host's own at the end (gate G74).
FROM docker:28.5.2-cli@sha256:625d9431a9f54c5a2bc90f24f0e1c3d55b1349fd857dd85035f98c2c9acbdd4d AS dockercli

# ONE Python base across every first-party service (platform-base/machine/Dockerfile says why 3.12)
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git openssh-client jq bash procps \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir PyYAML==6.0.2
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/libexec/docker/cli-plugins/docker-compose
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/libexec/docker/cli-plugins/docker-buildx

# THE COMPOSE IN THIS IMAGE IS THE HOST'S (G74): a container is the hash of what compose made of its service, so a
# `dgo apps up` run from here must normalise a file exactly as the host's `dgo run` does. The default is the copied
# one; the compose file hands in the host's (`DGO_COMPOSE_VERSION`). A no-op when they agree.
ARG COMPOSE_VERSION=2.40.3
RUN [ "$(docker compose version --short)" = "${COMPOSE_VERSION}" ] || { \
      apt-get update \
   && apt-get install -y --no-install-recommends gnupg \
   && install -m 0755 -d /etc/apt/keyrings \
   && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
   && [ "$(gpg --show-keys --with-colons /etc/apt/keyrings/docker.asc | awk -F: '$1 == "pub" { p = 1; next } p && $1 == "fpr" { print $10; p = 0 }')" = 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ] \
   && chmod a+r /etc/apt/keyrings/docker.asc \
   && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" \
        > /etc/apt/sources.list.d/docker.list \
   && apt-get update \
   && apt-get install -y --no-install-recommends "docker-compose-plugin=${COMPOSE_VERSION}-1~debian.12~bookworm" \
   && apt-get purge -y --auto-remove gnupg \
   && rm -rf /var/lib/apt/lists/*; } \
 && test "$(docker compose version --short)" = "${COMPOSE_VERSION}"

# The checkout belongs to the host's user and this container runs as root: without this every `./dgo` verb that asks
# git stops at «dubious ownership» (azaria and bina-claude say the same in their own start scripts)
RUN git config --system --add safe.directory '*'

WORKDIR /app
COPY *.py ./
COPY static/ ./static/
EXPOSE 8080
CMD ["python3", "-u", "server.py"]
