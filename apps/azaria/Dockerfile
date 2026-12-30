# azaria — a customized DeepSeek Harness (MIT), served as one container. See docker-compose.yml.
#
# TWO STAGES (DGO-2542, decision C.7 of DGO-2520). The first builds the profile — the harness and the office's
# plugins — and leaves behind what nothing runs: the pnpm store its install fills (59 MB beyond node_modules),
# the source maps (124 MB) and the TypeScript declarations (45 MB) its packages ship. The second is the container:
# the office's hands below, and /opt/bina copied from the first. Markdown is kept: a harness reads prompts from it.
# The Docker client is the static binaries of the pinned docker:28.5.2-cli (decision C.6), not apt's — its compose
# replaced by the host's own version, last, wherever the host runs another (gate G74).
FROM docker:28.5.2-cli@sha256:625d9431a9f54c5a2bc90f24f0e1c3d55b1349fd857dd85035f98c2c9acbdd4d AS dockercli

FROM node:24-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530 AS profile
# pnpm pinned: the version that wrote and checks harness/profile/pnpm-lock.yaml (DGO-2126)
RUN corepack enable && corepack prepare pnpm@10.34.9 --activate

# The profile project: stock dsh pinned from npm + the Bina plugins from this tree.
# Same layout as the repo (harness/profile next to plugins/), so the profile's `file:../../plugins/*`
# dependencies resolve identically in the image and in a checkout.
WORKDIR /opt/bina
COPY plugins ./plugins
# The install layer depends on the manifest and its lockfile alone (and on the plugins it links by `file:`). The
# rest of the profile — cordis.patch.yml, agent-presets — lands AFTER the install, so editing a row or a preset never
# re-runs `pnpm install`, the heaviest step of this image (a full harness install; on the 5 GB engine it is what
# wedged the daemon on 2026-09-30). The lockfile is the tree that was tested, installed FROZEN: an office builds
# exactly it, never what npm published minutes before. On 2026-11-20 a `^` range let @earendil-works/pi-ai 1.6.0 in
# three minutes after its publish, npm did not serve its pi-schema 1.6.0 yet, and a client office's take of 0.3.3
# failed here (DGO-2126). The profile's manifest changed without its lockfile now fails this build instead of
# drifting; a plugin's own package.json is NOT compared by a frozen install — change one, regenerate the lockfile.
COPY harness/profile/package.json harness/profile/pnpm-lock.yaml ./harness/profile/
# The Hebrew bundle is generated from its JSON dictionaries; the build refuses key-set drift.
RUN cd plugins/locale-he && node build-client.mjs
# What was downloaded outlives the build (a cache mount), and a download that broke goes on from there: on 2026-12-29 one
# package of 613 did not come down in fifty minutes, every other was thrown away with it, and no change of the day went
# live (DGO-3360). The store is no part of the image; a plugin's change installs from it, not from the network.
RUN --mount=type=cache,id=dgo-azaria-pnpm,target=/pnpm-store cd harness/profile \
 && { for n in 1 2 3 4; do pnpm install --prod --frozen-lockfile --store-dir /pnpm-store --network-concurrency 8 --config.fetch-retries=5 && break; \
      [ "$n" -lt 4 ] || exit 1; echo "pnpm install: attempt $n broke, going on from what came down"; sleep 10; done; } \
 && test -x node_modules/.bin/dsh \
 # what no process of the harness reads at run time: source maps and TypeScript declarations
 && find node_modules/.pnpm -type f \( -name '*.map' -o -name '*.d.ts' -o -name '*.d.mts' -o -name '*.d.cts' \) -delete
COPY harness/profile ./harness/profile
# The one node-side customization (see harness/customize.sh): trust the edge's identity header.
COPY harness/customize.sh ./harness/customize.sh
RUN sh harness/customize.sh harness/profile
# The screen's Markdown parser, pinned and taken from npm at build (integrity-checked by npm; never a CDN at
# run time): markdown-it 14.1.0, MIT, its licence beside it.
RUN mkdir -p /opt/bina/web/vendor && cd /tmp && npm pack markdown-it@14.1.0 --silent \
 && tar xzf markdown-it-14.1.0.tgz package/dist/markdown-it.min.js package/LICENSE \
 && mv package/dist/markdown-it.min.js /opt/bina/web/vendor/markdown-it.min.js \
 && mv package/LICENSE /opt/bina/web/vendor/markdown-it.LICENSE \
 && rm -rf /tmp/package /tmp/markdown-it-14.1.0.tgz

# ── the container ──────────────────────────────────────────────────────────────────────────────
FROM node:24-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530

# pnpm is what the harness uses to manage a profile's plugins (`dsh plugin` shells out to it), so it runs
# here too — the same pinned version (DGO-2126).
RUN corepack enable && corepack prepare pnpm@10.34.9 --activate

# ── the office's hands ─────────────────────────────────────────────────────────────────────────
# The agent that lives here (עזריה, see harness/profile/agents/) operates the office itself: it runs
# `./dgo`, `./scripts/dc`, reconcile.py and git against the checkout that docker-compose.yml
# mounts at its HOST path, over the engine's socket. So the container carries exactly what dgo
# needs on a Linux host — the Docker CLI, its compose and buildx plugins at the engine's own release
# (docker:28.5.2-cli: 28.5.2 / compose 2.40.3 / buildx 0.29.1, copied below; Docker 29 breaks traefik
# v3.3, context/dgo/running-the-stack.md; the compose replaced by the host's own at the end of this file), python3 + PyYAML for the
# compiler, git, ssh for the machines it manages, jq/curl.
# Owner decision 2026-09-17: the agent has full access to the deployment — this is that access.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl git openssh-client python3 python3-yaml jq bash procps less \
      rsync unzip \
 && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-compose /usr/libexec/docker/cli-plugins/docker-compose
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/libexec/docker/cli-plugins/docker-buildx
RUN docker --version && docker buildx version

WORKDIR /opt/bina
COPY --from=profile /opt/bina /opt/bina
# The agent.v1 adapter (context/dgo/agent-contract.md): a sibling process started by the entrypoint.
COPY adapter /opt/bina/adapter
# עזריה's own screen (EXU-64): one list of Azaria's and Claude's conversations, served by the adapter.
COPY web /opt/bina/web
COPY harness/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh
# `dgo` from ANY directory (DGO-977): the agent's shell is wherever its last task left it, and a bare `dgo …`
# outside the checkout was "command not found" — the one failure of the local benchmark (gemma4:e2b, 15/16). An
# exec wrapper, not a symlink: dgo finds its checkout from its own path (BASH_SOURCE), and /workspace/office is
# the checkout, mounted there or linked there by the entrypoint. The alias's wrapper beside it, as long as the alias.
RUN printf '#!/bin/sh\nexec /workspace/office/dgo "$@"\n' > /usr/local/bin/dgo && chmod 0755 /usr/local/bin/dgo \
 && printf '#!/bin/sh\nexec /workspace/office/bbox "$@"\n' > /usr/local/bin/bbox && chmod 0755 /usr/local/bin/bbox   # until cli-108

# THE COMPOSE IN THIS IMAGE IS THE HOST'S. The agent's `./dgo run` brings containers up, and a
# container is the hash of what compose made of its service — another version than the host's makes
# another container of the same file, so the agent and `dgo run` on the host each re-created what
# the other had made. Whoever builds hands in the version its own compose has (docker-compose.yml
# `build.args`); the default is the one copied above, which is what the installers install (gate
# G74). LAST, and a no-op when they already agree: a host that runs another compose (vps1's 2.38.2;
# hp-laptop's was 5.3.1 when G74 measured it) costs one small layer here, not a rebuild of everything
# above — Docker's own apt package of that version, its signing key trusted only as the one primary key
# docs.docker.com publishes (DGO-2540), gnupg gone again after the check.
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

ENV DSH_HOME=/data/dsh DSH_PROFILE=bina DSH_PORT=3080 NODE_ENV=production
VOLUME ["/data/dsh"]
EXPOSE 3080
ENTRYPOINT ["/entrypoint.sh"]
