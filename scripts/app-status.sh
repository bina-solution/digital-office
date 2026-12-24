#!/usr/bin/env bash
# app-status.sh — `dgo <app> status` for an app that has no hooks/status of its own: its containers and their health.
#
#     dgo <app> status          (dispatched by dgo; an app's own hooks/status always wins)
#
# WHY. On 2026-12-13 `dgo <app> status` answered for 24 of 78 apps (queue A23 of the daily run): the rest said
# «unknown: dgo <app> status», so «is it up?» meant reading compose by hand. This answers it the same way for every
# app, from what the app itself declares (the services of its docker-compose.yml) and what the engine runs.
# Exit 0 when every declared service runs (healthy, or with no healthcheck); 1 when one does not; 2 on usage.
set -uo pipefail

root="${1:-}"; aid="${2:-}"
[ -n "${root}" ] && [ -n "${aid}" ] || { echo "usage: app-status.sh <apps|platform-base> <app>" >&2; exit 2; }
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
compose="${REPO}/${root}/${aid}/docker-compose.yml"

# both forms the file holds: `{ state: enabled, by: cli }` and the older `{ enabled: false }`
state="$(awk -v a="${aid}" '$1 == a":" {for (i=2;i<=NF;i++) {v=$(i+1); gsub(/[,}]/,"",v)
           if ($i ~ /^state:/) {print v; exit}
           if ($i ~ /^enabled:/) {print (v == "true" ? "enabled" : "disabled"); exit}}}' \
         "${REPO}/platform.state.yaml" 2>/dev/null)"
echo "${aid} — ${state:-not in platform.state.yaml} (${root}/${aid})"
[ -f "${compose}" ] || { echo "  no docker-compose.yml: nothing of its own runs"; exit 0; }

# the services the app declares: the keys one level under `services:`, each with «profile» when it runs only under a
# compose profile (never started by default) and «once» when it is a one-shot (`restart: "no"`, an init or a seed)
services="$(awk '
  /^services:/ {s=1; next}
  s && /^[^[:space:]#]/ {s=0}
  s && /^  [A-Za-z0-9_.-]+:[[:space:]]*(#.*)?$/ {if (n) print n, p, o; n=$1; sub(/:$/, "", n); p="-"; o="-"; next}
  s && n && /^    profiles:/ {p="profile"}
  s && n && /^    restart:[[:space:]]*["\x27]?no["\x27]?[[:space:]]*$/ {o="once"}
  END {if (n) print n, p, o}' "${compose}")"
[ -n "${services}" ] || { echo "  no services declared"; exit 0; }

# THIS office's containers only: another compose project on the same engine (platform-os-net's redis, connections, db)
# shares service names, and its stopped ones failed a healthy app (the second reader)
project="${COMPOSE_PROJECT_NAME:-$(sed -n 's/^COMPOSE_PROJECT_NAME=//p' "${REPO}/.env" 2>/dev/null | tail -1)}"
bad=0
while read -r svc prof once; do
  [ -n "${svc}" ] || continue
  rows="$(docker ps -a --filter "label=com.docker.compose.service=${svc}" \
            ${project:+--filter "label=com.docker.compose.project=${project}"} \
            --format '{{.Names}}\t{{.Status}}' 2>/dev/null)" \
    || { echo "  ${svc}: the engine did not answer"; bad=1; continue; }
  if [ -z "${rows}" ]; then
    if [ "${prof}" = profile ]; then echo "  ${svc}: no container (runs only under its compose profile)"; continue; fi
    echo "  ${svc}: no container"
    [ "${state}" = "enabled" ] && bad=1
    continue
  fi
  while IFS=$'\t' read -r name st; do
    echo "  ${svc}: ${name} — ${st}"
    [ "${state}" = "enabled" ] || continue               # a disabled app's leftovers are said, never a failure
    # asleep on demand, not down (DGO-3792): autoheal's label (binaos.on-demand.idle) and a stop's exit — 0, 143, or
    # 137 at the end of the grace — never the OOM killer's (lib.sh asleep_containers, app-management _asleep). `dgo
    # archify status` failed on «Exited (137) 11 hours ago» while autoheal's log said «ASLEEP archify-hp: on demand».
    case "${st}" in Exited*)
      z="$(docker inspect -f '{{index .Config.Labels "binaos.on-demand.idle"}}|{{.State.ExitCode}}|{{.State.OOMKilled}}' \
             "${name}" 2>/dev/null)" || z=""
      case "${z}" in
        ?*'|0|false'|?*'|137|false'|?*'|143|false')
          echo "    asleep on demand: stopped, not crashed — opening it starts it, unless the apps screen holds it"
          continue ;;
      esac ;;
    esac
    case "${st}" in
      "Exited (0)"*) [ "${once}" = once ] || bad=1 ;;    # a one-shot that finished is done, not down
      Up*unhealthy*|Exited*|Restarting*|Dead*|Created*) bad=1 ;;
    esac
  done <<<"${rows}"
done <<<"${services}"
exit "${bad}"
