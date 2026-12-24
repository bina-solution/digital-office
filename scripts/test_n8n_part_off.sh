#!/usr/bin/env bash
# test_n8n_part_off.sh — what n8n's queue leaves when it goes off (apps/n8n/hooks/part-off, DGO-4038): every waiting
# execution is handed to n8n before its job is cleared, and nothing is cleared while n8n cannot take it. The hook
# itself, in a copy of the few files it reads, with `docker` a stub. No docker, no office.
#     bash scripts/test_n8n_part_off.sh
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
t="$(mktemp -d)"; trap 'rm -rf "${t}"' EXIT
mkdir -p "${t}/apps/n8n/hooks" "${t}/scripts" "${t}/.generated" "${t}/bin"
cp "${HERE}/apps/n8n/hooks/part-off" "${t}/apps/n8n/hooks/"
cat > "${t}/scripts/lib.sh" <<'LIB'
DN=t; N8N_CONTAINER=n8n-t; PG_CONTAINER=pg-t; cli_name() { echo dgo; }; read_env() { echo "x-$1"; }
LIB
# the queue: jobs 1–2 wait, 3 is delayed, 4 is one a worker was cut in; UP/MODE/WORKER say how n8n stands
cat > "${t}/bin/docker" <<'STUB'
#!/usr/bin/env bash
case "$1" in
  ps) printf 'n8n-t\n%s' "${WORKER:-}" ;;
  inspect) case "$*" in *Running*) echo "${UP:-true} 2026-12-23T12:00:00Z" ;; *) printf 'A=1\nEXECUTIONS_MODE=%s\n' "${MODE:-regular}" ;; esac ;;
  exec) shift; while [ "${1:-}" = -e ]; do shift 2; done; shift
        case "$1" in
          psql) echo "SQL ${*: -1}" | tr '\n' ' ' >> "${CALLS}"; echo >> "${CALLS}"; echo 1 ;;
          *) "$@" ;;
        esac ;;
esac
STUB
cat > "${t}/bin/redis-cli" <<'STUB'
#!/usr/bin/env bash
case "$1 ${2:-}" in
  ping*) echo "${PONG:-PONG}" ;;
  "lrange bull:jobs:wait")   [ -n "${EMPTY:-}" ] || printf '1\n2\n' ;;
  "zrange bull:jobs:delayed") [ -n "${EMPTY:-}" ] || echo 3 ;;
  "lrange bull:jobs:active") [ -n "${EMPTY:-}" ] || echo 4 ;;
  "lrange "*) ;;
  "hget "*) echo "{\"workflowId\":\"w\",\"executionId\":\"10${2##*:}\"}" ;;
  "--scan "*) printf 'bull:jobs:1\nbull:jobs:wait\n' ;;
  "unlink "*) echo "UNLINK $*" >> "${CALLS}"; echo 2 ;;
esac
STUB
chmod +x "${t}/bin/docker" "${t}/bin/redis-cli"
export CALLS="${t}/calls" PATH="${t}/bin:${PATH}"
echo n8n-queue > "${t}/.generated/parts.off"
bad=0
run() { : > "${CALLS}"; out="$(env "$@" "${t}/apps/n8n/hooks/part-off" n8n-queue 2>&1)"; rc=$?; calls="$(cat "${CALLS}")"; }
ok() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1 — rc ${rc}"; printf '%s\n%s\n' "${out}" "${calls}" | sed 's/^/        /'; bad=1; fi; }

run A=1
ok "every execution the queue names is handed over, whenever it was made" '[ "${rc}" = 0 ] && grep -q "= .waiting.*OR id IN (101,102,103,104)" <<<"${calls}"'
ok "…the one a worker was cut in is closed" 'grep -q "= .crashed.*id IN (104)" <<<"${calls}"'
ok "…and only then the jobs are cleared" '[ "$(tail -1 <<<"${calls}" | cut -c1-6)" = UNLINK ]'
run EMPTY=1
ok "an empty queue: the ones from before n8n started, by their time alone" '[ "${rc}" = 0 ] && grep -q "OR id IN (0)" <<<"${calls}"'
for no in "UP=false|n8n does not run" "MODE=queue|n8n still works from the queue" "WORKER=n8n-worker-2-t|a worker still runs" "PONG=NOAUTH|redis did not answer"; do
  run "${no%%|*}"
  ok "${no#*|}: nothing handed over, nothing cleared, said" '[ "${rc}" != 0 ] && [ -z "${calls}" ] && grep -q "${no#*|}" <<<"${out}"'
done
exit ${bad}
