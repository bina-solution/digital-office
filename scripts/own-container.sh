# own-container.sh — own_container <service>: the running container of THIS office's <service>, by name; nothing when it has
# none. Sourced by the hooks that talk to an app by `docker exec` (REPO_ROOT is set by the caller, or read from this file).
#
# Two offices may share one server (context/dgo/offices-on-one-server.md): `docker ps --filter name=^dgo-extend- | head -1`
# took whichever came first, so `./dgo link status` in Exampler's office read Examplen's, and `link down` would have cut it
# (2026-12-29, DGO-4735). The compose project tells them apart. Its name: COMPOSE_PROJECT_NAME, from the environment or the
# office's .env, else the folder's — as compose and lib.sh's office_project. lib.sh itself is not sourced: `link status`
# answers within ten seconds on a loaded machine (DGO-1784).
# A checkout opened under another name (a container's mount, a worktree) finds no project of its own: then the one office
# of the server is taken, and with two of them nothing is — never a guess between two offices.
own_project() {
  local root pn
  root="${REPO_ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
  pn="${COMPOSE_PROJECT_NAME:-}"
  [ -n "${pn}" ] || pn="$({ sed -n 's/^COMPOSE_PROJECT_NAME=//p' "${root}/.env" 2>/dev/null || true; } | tail -1 | tr -d "\"'\r")"
  [ -n "${pn}" ] || pn="$(basename "$(cd "${root}" && pwd -P)" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9_-]//g; s/^[^a-z0-9]*//')"
  printf '%s' "${pn}"
}
own_container() {
  local pn all mine
  pn="$(own_project)"
  all="$(docker ps --filter "name=^$1-" --filter "label=com.docker.compose.service=$1" \
           --format '{{.Label "com.docker.compose.project"}} {{.Names}}' 2>/dev/null)" || return 0
  mine="$(printf '%s\n' "${all}" | awk -v p="${pn}" '$1 == p { print $2; exit }')"
  if [ -z "${mine}" ]; then
    # this office is on the engine, and its own <service> is down or not installed: nothing — never the neighbour's
    [ -z "$(docker ps -aq --filter "label=com.docker.compose.project=${pn}" 2>/dev/null)" ] || return 0
    if [ "$(printf '%s\n' "${all}" | awk 'NF { print $1 }' | sort -u | wc -l)" -le 1 ]; then
      mine="$(printf '%s\n' "${all}" | awk 'NF { print $2; exit }')"
    else
      echo "own-container: more than one office runs $1 here, and none is of the project «${pn}» — none taken" >&2
    fi
  fi
  [ -z "${mine}" ] || printf '%s\n' "${mine}"
}
