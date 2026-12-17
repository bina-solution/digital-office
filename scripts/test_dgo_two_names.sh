#!/usr/bin/env bash
# test_dgo_two_names.sh — a setting's two names for one release (cli-105c, DGO-2484): lib.sh MOVES every name of
# DGO_TWO_NAMES from BBOX_<S> to DGO_<S> when it is sourced, the .env's key is found under either name, and a hand-off
# to a tree that may be older passes both from its own subshell only. Run where G72 runs tests by test_dgo_two_names.py.
#
#     bash scripts/test_dgo_two_names.sh
#
# Every case runs in `env -i` against a .env in a temp dir (the repo's own .env is never read). It names the former
# names on purpose — each such line says so, and cli-108 deletes this file with the bridge.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; ROOT="$(cd "${HERE}/.." && pwd)"
fails=0
ok() { printf 'PASS  %s\n' "$1"; }
no() { printf 'FAIL  %s\n' "$1"; fails=$((fails + 1)); }
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT
printf 'BBOX_DISK_MIN_GB=7\nDGO_HEAVY_MIN_MB=900\nBBOX_NEVER_MOVED=1\n' > "${TMP}/.env"   # the former key, until cli-108

# say <env…> -- <script>: the script's output in a clean shell that sourced lib.sh, with REPO_ROOT on the temp .env
say() {
  local -a e=()
  while [ "$1" != -- ]; do e+=("$1"); shift; done; shift
  env -i PATH="${PATH}" HOME="${TMP}" REPO_ROOT="${TMP}" ${e[@]+"${e[@]}"} \
    bash -c "set -euo pipefail; . '${ROOT}/scripts/lib.sh'; $1" 2>&1
}
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 — got [$2], want [$3]"; fi; }

got="$(say BBOX_HEAVY_HELD=1 -- 'echo "${DGO_HEAVY_HELD:-} ${BBOX_HEAVY_HELD-gone}"')"   # until cli-108
check "a moved setting arrives under its new name only" "${got}" "1 gone"
got="$(say BBOX_DISK_ADMITTED=a DGO_DISK_ADMITTED=b -- 'echo "${DGO_DISK_ADMITTED} ${BBOX_DISK_ADMITTED-gone}"')"   # until cli-108
check "the new name wins when both are set, and the former one is gone" "${got}" "b gone"
got="$(say BBOX_HEAVY= -- 'echo "[${DGO_HEAVY-unset}]"')"   # until cli-108
check "a set but empty former name moves as empty" "${got}" "[]"
got="$(say BBOX_NEVER_MOVED=1 -- 'echo "${BBOX_NEVER_MOVED} ${DGO_NEVER_MOVED-none}"')"   # a made-up name no batch moves
check "a setting not yet moved is left as it is, and gets no twin" "${got}" "1 none"
got="$(say BBOX_HEAVY_FD=9 -- 'bash -c "echo \${DGO_HEAVY_FD:-} \${BBOX_HEAVY_FD-gone}"')"   # until cli-108
check "a child sees the new name only" "${got}" "9 gone"
got="$(say BBOX_HEAVY_HELD=1 -- "unset DGO_HEAVY_HELD; bash -c '. ${ROOT}/scripts/lib.sh; echo \${DGO_HEAVY_HELD-released}'")"   # until cli-108
check "a released setting stays released in the next child (no copy left behind to come back)" "${got}" "released"
got="$(say DGO_DISK_ADMITTED=1 -- '( dgo_former_names; bash -c "echo \${BBOX_DISK_ADMITTED:-} \${DGO_DISK_ADMITTED:-}" ); echo "${BBOX_DISK_ADMITTED-new-only}"')"   # until cli-108
check "a hand-off passes both names from its own subshell, and the caller keeps only the new one" "${got}" \
  "$(printf '1 1\nnew-only')"
got="$(say -- 'DGO_RENAME_LOCK_FD=9; ( dgo_former_names; bash -c "echo \${BBOX_RENAME_LOCK_FD-kept} \${DGO_RENAME_LOCK_FD-kept}" )')"   # until cli-108
check "a hand-off never passes on a name this shell keeps to itself (a lock's descriptor, dgo's run state)" "${got}" "kept kept"
got="$(say -- 'IFS=$'"'"'\n\t'"'"'; . '"'${ROOT}/scripts/lib.sh'"'; echo "[$(read_env_value DGO_DISK_MIN_GB)]"')"
check "a caller's own IFS neither breaks the move nor the .env's twin" "${got}" "[7]"
check ".env: a moved setting asked by its new name is found under the former key" \
  "$(say -- 'read_env_value DGO_DISK_MIN_GB')" "7"
got="$(say -- 'read_env_value BBOX_HEAVY_MIN_MB')"   # until cli-108
check ".env: …and asked by the former name, under the new key" "${got}" "900"
check ".env: a setting not moved has no twin, and a missing key is empty" \
  "$(say -- 'echo "[$(read_env_value DGO_NEVER_MOVED)][$(read_env_value DGO_NOT_THERE)]"')" "[][]"
check "gate G127 reads the same moved names as lib.sh" \
  "$(python3 - "${ROOT}" <<'PY'
import importlib.util, pathlib, sys
root = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("g", root / "scripts/refactor/dgo-caller-lint.py")
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)
print(" ".join(sorted(n[5:] for n in g.moved_names(root))))
PY
)" "$(say -- 'printf "%s\n" ${DGO_TWO_NAMES} | sort | paste -sd" " -')"

[ "${fails}" = 0 ] && echo "test_dgo_two_names: PASS" || echo "test_dgo_two_names: ${fails} FAILED"
exit $((fails > 0))
