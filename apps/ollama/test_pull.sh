#!/usr/bin/env bash
# test_pull.sh — `./dgo ollama pull <model>` (hooks/pull, DGO-3099), with lib.sh's REAL .env reader and writer.
#
#     bash apps/ollama/test_pull.sh
#
# The verb is OLLAMA_PULL's writer. Refused, nothing written: a tag that is not one or a second argument (exit 2);
# a list on two lines, or one that refers to another key (exit 1); under 10 GB free where the models go (exit 1) —
# measured inside a running engine, else at OLLAMA_MODELS_DIR (relative to the checkout, or the disk it will be made
# on) or docker's root. A new model is appended to one comma-separated list, the line's quotes and comment dropped,
# no word of it globbed; a model already declared — however written (case, `library/`, `:latest`) — is said, the
# .env not rewritten, the disk not asked, and a running engine that holds it does not pull it again (a pull could
# swap its weights). A running engine fetches a new or missing model at once; a pull that fails keeps the line
# (exit 1); a stopped engine is told the next run pulls it. The hook runs from a temporary tree whose scripts/lib.sh
# holds lib.sh's own _env_raw, read_env, read_env_value, env_set and _env_write, and stand-ins for running and dcx;
# df and docker are stand-ins on PATH. No docker, no .env of this office.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIB="${HERE}/../../scripts/lib.sh"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
fails=0
say() { printf '%s  %s\n' "$1" "$2"; }
check() { if eval "$1"; then say PASS "$2"; else say FAIL "$2"; fails=$((fails + 1)); fi; }

mkdir -p "${T}/repo/apps/ollama/hooks" "${T}/repo/scripts" "${T}/bin" "${T}/models"
cp "${HERE}/hooks/pull" "${T}/repo/apps/ollama/hooks/pull"
{
  echo 'DN=test'
  echo 'npath() { printf "%s" "$1"; }'
  sed -n -e '/^_env_raw() {/,/^}/p' -e '/^read_env() {/,/^}/p' -e '/^read_env_value() {/,/^}/p' \
         -e '/^env_set() {/,/^}/p' "${LIB}"
  cat <<'STUB'
running() { [ "${STUB_RUNNING:-}" = "$1" ]; }
dcx() {                                         # exec -T ollama-engine <cmd…>, as the engine would answer
  echo "$*" >> "${REPO_ROOT}/dcx.log"
  case "$4 $5" in
    "ollama show") [ -n "${STUB_PRESENT:-}" ] ;;
    "ollama pull") return "${STUB_PULL_RC:-0}" ;;
    "df -Pk") printf 'Filesystem 1024-blocks Used Available Capacity Mounted\n/dev/e 1 1 %s 1%% /root/.ollama\n' \
                     "${STUB_ENGINE_FREE_KB:-200000305}" ;;
  esac
}
STUB
} > "${T}/repo/scripts/lib.sh"
for f in _env_raw read_env read_env_value env_set _env_write; do
  grep -q "^${f}() {" "${T}/repo/scripts/lib.sh" || { echo "FAIL  lib.sh has no ${f}() any more — this test lifts it"; exit 1; }
done
cat > "${T}/bin/df" <<'STUB'
#!/bin/sh
echo "$2" >> "${STUB_DF_LOG}"
echo "Filesystem 1024-blocks Used Available Capacity Mounted on"
echo "/dev/x 1 1 ${STUB_FREE_KB:-104857600} 1% /"
STUB
printf '#!/bin/sh\n[ "$1" = info ] && echo /var/lib/docker\n' > "${T}/bin/docker"
chmod +x "${T}/bin/df" "${T}/bin/docker"

# pull <.env text> [VAR=value…] -- <args…>: the hook against a fresh .env, from the checkout's root; rc, out, err
pull() {
  printf '%s\n' "$1" > "${T}/repo/.env"; shift
  rm -f "${T}/repo/dcx.log" "${T}/df.log"
  inode_before="$(stat -c %i "${T}/repo/.env")"
  local vars=()
  while [ "$1" != -- ]; do vars+=("$1"); shift; done; shift
  ( cd "${T}/repo" && env PATH="${T}/bin:${PATH}" STUB_DF_LOG="${T}/df.log" "${vars[@]}" \
      bash apps/ollama/hooks/pull "$@" > "${T}/out" 2> "${T}/err" )
  rc=$?
}
line() { sed -n 's/^OLLAMA_PULL=//p' "${T}/repo/.env"; }
untouched() { [ "$(stat -c %i "${T}/repo/.env")" = "${inode_before}" ]; }
dcx_log() { cat "${T}/repo/dcx.log" 2>/dev/null; }

# refused, nothing written
pull "OLLAMA_PULL=a:1" -- "Bad Tag!"
check '[ "${rc}" = 2 ] && untouched && grep -q usage "${T}/err"' "a tag that is not one: exit 2, nothing written (${rc})"
for bad in "qwen:..x" "qwen:-x" "a/b/c/d" "b:2 c:3"; do
  pull "OLLAMA_PULL=a:1" -- ${bad}
  check '[ "${rc}" = 2 ] && untouched' "«${bad}»: exit 2, nothing written (${rc})"
done
pull "OLLAMA_PULL=
OLLAMA_PULL=qwen3.5:4b" -- c:3
check '[ "${rc}" = 1 ] && untouched && grep -q "on 2 lines" "${T}/err"' "the list on two lines: said, nothing written (${rc})"
pull 'BASE=x:1
OLLAMA_PULL=${BASE},y:1' -- c:3
check '[ "${rc}" = 1 ] && untouched && grep -q "refers to another key" "${T}/err"' "a list that refers to another key: said, nothing written (${rc})"
pull "OLLAMA_PULL=a:1" STUB_FREE_KB=2097152 -- c:3
check '[ "${rc}" = 1 ] && untouched && grep -q "2 GB free.*under 10 GB" "${T}/err"' "under 10 GB free: exit 1, nothing written (${rc})"
pull "OLLAMA_PULL=a:1" STUB_RUNNING=ollama-engine-test STUB_ENGINE_FREE_KB=1048576 -- c:3
check '[ "${rc}" = 1 ] && untouched && grep -q "the engine.s /root/.ollama" "${T}/err" && ! grep -q "ollama pull" "${T}/repo/dcx.log"' "a running engine's disk is measured inside it, and 1 GB refuses (${rc})"

# a new model
pull "OLLAMA_PULL=a:1, b:2 x" -- c:3
check '[ "${rc}" = 0 ] && [ "$(line)" = "a:1,b:2,x,c:3" ]' "appended to one comma-separated list ($(line))"
check 'grep -q "the next ./dgo run pulls it" "${T}/out" && [ -z "$(dcx_log)" ] && [ "$(cat "${T}/df.log")" = /var/lib/docker ]' "a stopped engine: docker's root measured, the next run told to pull, nothing exec'd"
pull 'OLLAMA_PULL="a:1,b:2" # the small ones' -- c:3
check '[ "${rc}" = 0 ] && [ "$(line)" = "a:1,b:2,c:3" ]' "the line's quotes and comment are not the value ($(line))"
pull "OLLAMA_PULL=a:1,*" -- c:3
check '[ "$(line)" = "a:1,*,c:3" ]' "no word of the list is globbed against the checkout's files ($(line))"
pull "OLLAMA_PULL=a:1" -- hf.co/Some-User/Repo-GGUF:Q4_K_M
check '[ "${rc}" = 0 ] && [ "$(line)" = "a:1,hf.co/Some-User/Repo-GGUF:Q4_K_M" ]' "a hub's tag keeps its case ($(line))"
pull "OTHER=1" -- _x
check '[ "${rc}" = 0 ] && [ "$(line)" = _x ]' "no OLLAMA_PULL line: the model alone ($(line))"
pull "OLLAMA_PULL=a:1
OLLAMA_MODELS_DIR=data/models/new" -- c:3
check '[ "$(cat "${T}/df.log")" = "${T}/repo" ]' "a relative OLLAMA_MODELS_DIR not made yet: the disk of its nearest folder in the checkout ($(cat "${T}/df.log"))"
pull "OLLAMA_PULL=a:1" STUB_RUNNING=ollama-engine-test -- c:3
check '[ "${rc}" = 0 ] && [ "$(dcx_log | tail -1)" = "exec -T ollama-engine ollama pull c:3" ] && grep -q "c:3: pulled" "${T}/out"' "a running engine fetches it at once"
pull "OLLAMA_PULL=a:1" STUB_RUNNING=ollama-engine-test STUB_PULL_RC=1 -- c:3
check '[ "${rc}" = 1 ] && [ "$(line)" = a:1,c:3 ] && grep -q "the next start tries again" "${T}/err"' "a pull that fails: exit 1, the line stays for the next start (${rc})"

# a model already declared, however written
pull "OLLAMA_PULL=Qwen3.5,b:2" STUB_FREE_KB=1 -- library/qwen3.5:latest
check '[ "${rc}" = 0 ] && untouched && grep -q "already declared, as Qwen3.5" "${T}/out" && [ ! -e "${T}/df.log" ]' "declared under another spelling: said, .env not rewritten, no disk asked (${rc})"
pull "OLLAMA_PULL=a:1,b:2" STUB_RUNNING=ollama-engine-test STUB_PRESENT=1 -- b:2
check '[ "${rc}" = 0 ] && untouched && [ "$(dcx_log)" = "exec -T ollama-engine ollama show b:2" ] && grep -q "not pulled again" "${T}/out"' "declared and held by the engine: not pulled again"
pull "OLLAMA_PULL=a:1,B:2" STUB_RUNNING=ollama-engine-test -- b:2
check '[ "${rc}" = 0 ] && untouched && [ "$(dcx_log | tail -1)" = "exec -T ollama-engine ollama pull B:2" ]' "declared and missing from the engine: fetched as declared"

bash "${T}/repo/apps/ollama/hooks/pull" --help > "${T}/out" 2>&1; rc=$?
check '[ "${rc}" = 0 ] && grep -q "^pull — keep one more model" "${T}/out"' "--help says the verb (${rc})"

[ "${fails}" -eq 0 ] && echo "ollama pull: all checks pass" || echo "ollama pull: ${fails} check(s) failed"
exit "$(( fails > 0 ))"
