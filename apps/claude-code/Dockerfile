# claude-code — «קלוד קוד» (DGO-4336): Claude Code, Anthropic's CLI, unmodified, behind the agent.v1 adapter. No
# terminal is offered and no screen is streamed: the CLI runs headless (`claude -p --input-format stream-json`), and the
# app's screen is the adapter's own page (static/). See docker-compose.yml.
FROM node:24-bookworm-slim@sha256:873f586f3794f52281bd039bf02c048a0be08fde619338f9941bad1eb6b34530

# ── the office's hands ─────────────────────────────────────────────────────────────────────────
# The same hands bina-claude and azaria have (their Dockerfiles say why, line by line): the sessions operate the office
# through `./dgo` against the checkout mounted at its HOST path, over the engine's socket — the Docker CLI + compose
# plugin PINNED to the engine's versions (28.5.2 / 2.40.3), python3 + PyYAML for the compiler and `dgo agent`, git, ssh,
# jq/curl, ripgrep (Claude Code's search). util-linux's setpriv drops the adapter to the app's user (entrypoint.sh).
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl gnupg git openssh-client python3 python3-yaml jq bash procps less \
      rsync unzip ripgrep locales util-linux \
 && sed -i 's/^# *\(en_US.UTF-8\)/\1/' /etc/locale.gen && locale-gen \
 && install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
 # Docker's signing key, trusted only as the one primary key docs.docker.com publishes (DGO-2540)
 && [ "$(gpg --show-keys --with-colons /etc/apt/keyrings/docker.asc | awk -F: '$1 == "pub" { p = 1; next } p && $1 == "fpr" { print $10; p = 0 }')" = 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ] \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" \
      > /etc/apt/sources.list.d/docker.list \
 && apt-get update && apt-get install -y --no-install-recommends \
      docker-ce-cli=5:28.5.2-1~debian.12~bookworm \
      docker-compose-plugin=2.40.3-1~debian.12~bookworm \
      docker-buildx-plugin \
 && rm -rf /var/lib/apt/lists/*

# THE COMPOSE IN THIS IMAGE IS THE HOST'S — azaria's Dockerfile says why (gate G74).
ARG COMPOSE_VERSION=2.40.3
RUN [ "$(docker compose version --short)" = "${COMPOSE_VERSION}" ] || { \
      apt-get update \
   && apt-get install -y --no-install-recommends --allow-downgrades "docker-compose-plugin=${COMPOSE_VERSION}-1~debian.12~bookworm" \
   && rm -rf /var/lib/apt/lists/* \
   && test "$(docker compose version --short)" = "${COMPOSE_VERSION}"; }

# ── Claude Code, pinned ────────────────────────────────────────────────────────────────────────
# Anthropic's own npm package (its native binary comes as the platform's optional dependency). Pinned, never «latest»:
# the version is part of the app, and the CLI's own updater is off (DISABLE_AUTOUPDATER in the adapter's env), so a new
# version reaches the DGO only as a commit here, which is a rebuild. 2.1.355 is the CLI the HP's Claude Desktop runs, the
# one every measurement of DGO-4336 was taken on, and the first that runs Opus 5.6 («Update to 2.1.354+ to use Opus 5.6»,
# the CLI's own words in bina-claude's catalog, 2026-12-22).
ARG CLAUDE_CODE_VERSION=2.1.355
RUN npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
 && npm cache clean --force \
 && claude --version | grep -qF "${CLAUDE_CODE_VERSION}"

COPY adapter /opt/claude-code/adapter
COPY static /opt/claude-code/static
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENV HOME=/data/home CLAUDE_CONFIG_DIR=/data/home/.claude CLAUDE_CODE_STATE=/data/state \
    LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 NODE_ENV=production
VOLUME ["/data"]
EXPOSE 3091 8080
ENTRYPOINT ["/entrypoint.sh"]
