# The docker CLI: the static binary of the docker:28.5.2-cli image — the engine release debian-install.sh installs,
# pinned by digest — copied in (DGO-2542, decision C.6 of DGO-2520), as data-management does; Debian's docker-cli
# package was 26.1.5, a major the platform does not run. Its compose plugin is NOT that image's: it is the host's own
# version (below, gate G74), which no one CLI image carries.
FROM docker:28.5.2-cli@sha256:625d9431a9f54c5a2bc90f24f0e1c3d55b1349fd857dd85035f98c2c9acbdd4d AS dockercli
FROM python:3.12-slim@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b
WORKDIR /app
# docker CLI: installing an app must also install its AUTOMATIONS, and the tested logic for that
# lives in apps/n8n/hooks/{push,unpush}, which drive `docker exec` against the n8n
# container. Without the CLI this service could flip enabled=true in platform.state.yaml and start
# containers, but an automation-only app (kind: blueprint) would appear "installed" with nothing
# imported into n8n. Reusing the hooks beats reimplementing them here in docker-py.
# NOTE: `docker.io` on Debian trixie ships only the DAEMON (dockerd/docker-proxy/docker-init) —
# the client moved to `docker-cli`. Installing docker.io here silently produced an image with no
# /usr/bin/docker at all. Verify the binary exists at build time so this can never regress.
# compose plugin: _install brings an app up through /repo/scripts/dc — the SAME canonical
# invocation `dgo run` uses — instead of reimplementing compose semantics in docker-py. That needs
# `docker compose` to exist in this image.
#
# The plugin sits at /usr/libexec/docker/cli-plugins/docker-compose, which is what ${DGO_COMPOSE} names (see
# scripts/lib.sh: `docker compose` is a plugin SEARCH and resolves to Docker Desktop's binary wherever Desktop is
# installed).
#
# THE SAME VERSION AS THE HOST'S, said out loud. Unpinned, this image once took whatever was newest on the day it was
# built (5.5.1 on the MacBook, 5.6.0 on hp-laptop), and two versions of compose normalise one short-syntax bind
# differently (`bind.create_host_path`): 18 of 25 services had one identity for the apps screen and another for
# `dgo run`, and each re-created what the other had made (measured 2026-10-06). The version is handed in by whoever
# builds (docker-compose.yml `build.args`, from the compose that host runs: 2.38.2 on vps1, and 5.3.1 on hp-laptop
# when G74 measured it); the default is what debian-install.sh installs, and gate G74 holds the two equal. It comes
# from Docker's own apt repository, its signing key trusted only as the one primary key docs.docker.com publishes
# (DGO-2540); gnupg, which checked it, is gone again in the same layer.
#
# buildx beside it: an app whose image is not on this machine yet is BUILT by that same `up`. Compose 2 carries a builder
# of its own; compose 5 (the host's on hp-laptop) hands the build to buildx, and with none it falls to the classic builder,
# which refuses `additional_contexts`: such an app could not be started from the apps screen (DGO-4573; gate G74 holds it
# for every image that brings containers up). It is the CLI image's own, as in apps/azaria.
#
# curl and ca-certificates stay: the apps' own hooks run in this container (a verb from the apps screen), and several
# call curl (git's prepare, dgo-extend's, project-pln's onboard). Verified at build time, so a silently CLI-less or
# plugin-less image can never regress.
ARG COMPOSE_VERSION=2.40.3
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl gnupg \
 && install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc \
 && [ "$(gpg --show-keys --with-colons /etc/apt/keyrings/docker.asc | awk -F: '$1 == "pub" { p = 1; next } p && $1 == "fpr" { print $10; p = 0 }')" = 9DC858229FC7DD38854AE2D88D81803C0EBFCD88 ] \
 && chmod a+r /etc/apt/keyrings/docker.asc \
 && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian bookworm stable" \
      > /etc/apt/sources.list.d/docker.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends "docker-compose-plugin=${COMPOSE_VERSION}-1~debian.12~bookworm" \
 && apt-get purge -y --auto-remove gnupg \
 && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins/docker-buildx /usr/libexec/docker/cli-plugins/docker-buildx
RUN docker --version && docker buildx version && test "$(docker compose version --short)" = "${COMPOSE_VERSION}"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py admission.py english.py said.py signed_act.py ./
COPY static ./static
EXPOSE 8080
# ONE worker, many threads. This service holds state that must be the same for every request: the
# lifecycle lock, the bring-up jobs a caller follows (`/api/apps/<id>/job`) and the staged-install
# tokens. With two workers each had its own: "one lifecycle op at a time" held per worker, not per
# office, and a previewed install's token existed only in the worker that had staged it.
CMD ["gunicorn","-w","1","-k","gthread","--threads","16","-b","0.0.0.0:8080","--timeout","120","--access-logfile","-","app:app"]
