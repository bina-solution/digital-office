#!/usr/bin/env bash
# engine-sock.sh — this office's engine socket as a DOCKER_HOST value (`unix:///run/…`), chosen as scripts/lib.sh's
# dgo_default_sock chooses it: the former path while it is a socket (or while the project's is not one either), else
# the project's. The two paths are read from lib.sh's one definition (DGO_PROJECT_SOCK / DGO_FORMER_SOCK), so the CLI
# rename (cli-108, DGO-2484) changes lib.sh and every caller of this at once — a script that sources the whole of
# lib.sh only for the socket asks here instead:
#   export DOCKER_HOST="${DOCKER_HOST:-$("${REPO}/scripts/engine-sock.sh")}"
lib="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/lib.sh"
project="$(grep -E '^DGO_PROJECT_SOCK=/' "${lib}" 2>/dev/null | sed 's/^[^=]*=\([^ ]*\).*/\1/' | head -1)"
former="$(grep -E '^DGO_FORMER_SOCK=/' "${lib}" 2>/dev/null | sed 's/^[^=]*=\([^ ]*\).*/\1/' | head -1)"
if [ -n "${former}" ] && { [ -S "${former}" ] || [ -z "${project}" ] || [ ! -S "${project}" ]; }; then
  printf 'unix://%s\n' "${former}"
elif [ -n "${project}" ]; then
  printf 'unix://%s\n' "${project}"
else
  exit 1                                 # lib.sh unreadable: the caller's own default stands
fi
