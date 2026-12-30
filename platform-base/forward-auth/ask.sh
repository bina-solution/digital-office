#!/usr/bin/env bash
# ask.sh <flag…> — one question to the sign-in service's own binary, for the verbs in hooks/ (DGO-3360, msg 4729).
#
# The RUNNING service answers it (`exec`): it holds the same state folder, and it is the one that will honour the link.
# A `run` makes a container, so it stood in the queue of the heavy jobs behind every build (measured 2026-12-28: a
# sign-in link, half a second of work, waited over five minutes). Only an office whose service is not up makes one.
# The service is found by its labels, not by `dc ps`: that parses the compose of the whole office first (measured
# 2026-12-30 at load 115: a link was cut at 400 s through `dc ps`, and took 7 s by `docker exec`).
# This office's project and no other: own_container's fallback to the server's one office is not taken here, because
# these verbs write (a second step forgotten, a code minted), and a stopped office would do it to its neighbour.
set -euo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=../../scripts/own-container.sh
. "${REPO_ROOT}/scripts/own-container.sh"
up="$(docker ps -q --filter status=running --filter "label=com.docker.compose.project=$(own_project)" \
        --filter label=com.docker.compose.service=forward-auth --filter label=com.docker.compose.oneoff=False \
        2>/dev/null | head -n 1 || true)"
[ -z "${up}" ] || exec docker exec -i "${up}" /forward-auth "$@"
exec "${REPO_ROOT}/scripts/dc" run --rm --no-deps -T forward-auth "$@"
