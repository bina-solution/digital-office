#!/bin/sh
# The Ollama app's own start: serve, then make sure every model the OFFICE declares is present.
#
# OLLAMA_PULL (.env, a space- or comma-separated list of library tags, e.g. `lfm2.5:8b`) is the
# declaration; nobody runs `ollama pull` by hand. Only a MISSING model is pulled: a model that is
# there is left exactly as it is, so a restart never swaps it for a newer upload under the same tag.
# A pull that fails (no internet, an unknown tag) is said and tried again on the next start, and an
# office that is offline serves what it has (DGO-825). The pulls run beside the server, so a stop is
# answered at once even in the middle of a download of gigabytes.
set -u
# The runner's threads are the CPUs this container may use (DGO-3099). Ollama starts llama-server with no --threads
# unless a request names num_thread, and llama-server then takes every core of the HOST: on examplen, 8 lock-step threads
# under OLLAMA_CPUS=6.0 were throttled to 3.41 tokens/s of qwen3.5:4b, and 6 threads gave 13.19. LLAMA_ARG_THREADS is
# llama-server's own name for --threads in its environment, which it inherits from `ollama serve`; a request's
# num_thread still wins, and an office that sets LLAMA_ARG_THREADS keeps its own. The limit is the cgroup's quota
# (v2 cpu.max, v1 cfs_quota_us) in whole CPUs, at least one, and only when it is below the cores the host shows.
if [ -z "${LLAMA_ARG_THREADS:-}" ]; then
  cg="${OLLAMA_CGROUP:-/sys/fs/cgroup}"
  quota=""; period=""
  if [ -r "${cg}/cpu.max" ]; then
    read -r quota period < "${cg}/cpu.max"
  else
    quota="$(cat "${cg}/cpu/cpu.cfs_quota_us" 2>/dev/null)"; period="$(cat "${cg}/cpu/cpu.cfs_period_us" 2>/dev/null)"
  fi
  case "${quota}:${period}" in
    *[!0-9:]*|:*|*:|0*|*:0*) ;;                 # no limit (max, -1), nothing to read, no period, not a kernel's number
    *) # in a subshell: an arithmetic error is fatal to dash, and nothing here may keep the server from starting
       threads="$( (echo $((quota / period))) 2>/dev/null )"
       case "${threads}" in
         ''|*[!0-9]*) ;;                        # no number after all: llama-server chooses
         *) [ "${threads}" -ge 1 ] || threads=1
            if [ "${threads}" -lt "$(nproc)" ]; then
              export LLAMA_ARG_THREADS="${threads}"
              echo "[ollama] ${threads} threads: the CPUs this container may use, not the host's $(nproc)"
            fi ;;
       esac ;;
  esac
fi
ollama serve &
serve=$!
pulls=""
trap 'kill -TERM "$serve" $pulls 2>/dev/null; wait "$serve"; exit 0' TERM INT
(
  i=0
  until ollama list >/dev/null 2>&1; do
    i=$((i + 1)); [ "$i" -lt 120 ] || { echo "[ollama] the server did not answer in 120 s — not pulling" >&2; exit 0; }
    sleep 1
  done
  for m in $(printf '%s' "${OLLAMA_PULL:-}" | tr ',' ' '); do
    if ollama show "${m}" >/dev/null 2>&1; then echo "[ollama] declared model ${m}: present"; continue; fi
    echo "[ollama] declared model ${m}: pulling"
    # the pull draws a progress spinner; the log gets one line per model, and the error when it fails
    # (the container has no TMPDIR, so it is /tmp there; its test gives each run a directory of its own)
    log="${TMPDIR:-/tmp}/ollama-pull.log"
    if ollama pull "${m}" >"${log}" 2>&1; then
      echo "[ollama] declared model ${m}: pulled"
    else
      echo "[ollama] ${m} could not be pulled now (offline, or no such tag) — tried again on the next start: $(tail -c 300 "${log}" | sed 's/\x1b\[[0-9;?]*[A-Za-z]//g' | tr -d '\r' | tail -1)" >&2
    fi
  done
) &
pulls=$!
wait "$serve"
