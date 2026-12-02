#!/usr/bin/env bash
# scripts/ops/host-memory-guard.sh — a Linux office's host never starves as a whole: when its memory runs out, the
# LARGEST process is ended at once and everything else goes on (DGO-2198: Exampleu's server, 2026-11-24).
#
#   scripts/ops/host-memory-guard.sh check     # the host against this file, one line per fact; exit 0 ok · 1 drift
#   scripts/ops/host-memory-guard.sh apply     # install earlyoom when it is missing, write its arguments, start it
#   scripts/ops/host-memory-guard.sh would     # the process the guard would end right now — no signal is sent
#   scripts/ops/host-memory-guard.sh render    # print what apply would write
#   scripts/ops/host-memory-guard.sh remove    # stop and disable the guard; its arguments file goes back to what
#                                              #   was there before the first apply, or away when nothing was
#
# Why. An office packs many containers on one host, and the sum of their memory limits is several times the host's
# memory (Exampleu: 55.8 GiB of limits on 16 GiB). A limit is therefore no promise: a container stays inside its own
# and still takes the host's last free page. With no swap the kernel then drops the only pages it can — the programs
# themselves — and reads them back from disk for ever. The host answers ping and nothing else, and the kernel's own
# killer does not fire, because there is always one more page to drop. Measured: Exampleu 2026-11-24 (two hours: a
# 2.7 GB model loaded into 3.3 GiB free), the Dell 2026-11-10 (two hours), vps1 2026-11-18 (four).
# The guard is earlyoom. It reads MemAvailable, keeps its own memory locked, and acts while the host can still
# answer. It is a service of the host, not a container: what guards the engine must not need it.
#
# Which process. The largest by resident memory (`--sort-by-rss`), never one of the protected names. Not the kernel's
# own score, and not a list of names to end first — both were measured on Exampleu with `--dryrun` and both end the
# wrong thing. By score, a browser's renderer (oom_score_adj 300) outranks a 3 GB model runner: the kernel killed
# two Claude Desktop renderers of 190–390 MB on 2026-11-24 and the runner that had taken the memory lived on. By
# name, the guard ends the model SERVER, 38 MB, when no runner is loaded, frees nothing, and does it again when the
# container restarts. What took the memory is what is large.
#
# What it declares — each value from the office's .env (OFFICE_ENV), each with a default:
# 1. HOST_MEMORY_GUARD_PERCENT (5): the guard acts when MemAvailable is at or under this share of the memory programs
#    can use (earlyoom's own base: MemAvailable + AnonPages) — SIGTERM, and SIGKILL at half of it. On a host with
#    swap earlyoom also waits until swap is nearly full (its own 10 %): there the kernel still has somewhere to put
#    a cold page.
# 2. HOST_MEMORY_GUARD_NEVER (sshd dockerd containerd containerd-shim systemd systemd-journal traefik postgres): the
#    names it never ends — the way in, the engine, the edge and the databases.
# Names are process names as `ps -o comm` prints them (15 characters at most), space- or comma-separated.
#
# `apply` writes the arguments BEFORE it installs the package: the package's unit starts at once, and on its own
# arguments (10 %, by score) it would act on a host that idles near that. It then asks earlyoom itself to take the
# arguments (`--dryrun`, no signal) before the unit runs on them. An earlyoom that refuses them (`--sort-by-rss`
# came with 1.8: Debian 12's 1.7 has none) is never left running on arguments nobody declared: the file that was
# there comes back and the guard goes on as it was, or — when there was none — the guard is stopped AND disabled.
set -euo pipefail
set -f   # no pathname expansion: a declared name of `*` is refused as a name, never read as the files beside us
export LC_ALL=C   # one sort order and one number format on every machine

SELF="$(readlink -f "$0")"
UNIT=earlyoom.service
# Two seams for scripts/test_host_memory_guard.py, which runs this file on a machine that is no Linux server: a
# folder that stands for /proc, and one that stands for / under everything this file writes.
PROC="${HOST_MEMORY_GUARD_PROC:-/proc}"
SYSROOT="${HOST_MEMORY_GUARD_SYSROOT:-}"
INSTALLED="${SYSROOT}/usr/local/sbin/dgo-host-memory-guard"
CONF_DIR="${SYSROOT}/etc/dgo"
CONF_ENV="${CONF_DIR}/host-memory-guard.env"
ARGS_FILE="${SYSROOT}/etc/default/earlyoom"
BACKUP_ROOT="${SYSROOT}/root/dgo-backup"
SYSTEMD_RUNS="${SYSROOT}/run/systemd/system"   # there when systemd is this host's init: a `systemctl` binary is no proof

die() { echo "host-memory-guard: $*" >&2; exit 2; }
say() { echo "host-memory-guard: $*"; }
MODE="${1:-check}"

# The office's .env: OFFICE_ENV (made absolute: it is recorded for the installed copy, which runs from anywhere),
# else the checkout this script sits in, else what `apply` recorded. (The same two helpers as
# scripts/ops/host-baseline.sh: each script is installed alone under /usr/local/sbin.)
office_env() {
  if [ -n "${OFFICE_ENV:-}" ]; then
    case "${OFFICE_ENV}" in /*) echo "${OFFICE_ENV}" ;; *) echo "$(pwd)/${OFFICE_ENV}" ;; esac
    return
  fi
  local here; here="$(cd "$(dirname "${SELF}")/../.." 2>/dev/null && pwd || true)"
  if [ -n "${here}" ] && [ -f "${here}/.env" ] && [ -f "${here}/platform.state.yaml" ]; then echo "${here}/.env"; return; fi
  if [ -f "${CONF_ENV}" ]; then sed -n 's/^OFFICE_ENV=//p' "${CONF_ENV}" | tail -1; return; fi
  echo ""
}
ENV_FILE="$(office_env)"
env_value() {
  [ -n "${ENV_FILE}" ] || return 0
  sed -n "s/^$1=//p" "${ENV_FILE}" 2>/dev/null | tail -1 | sed -E 's/[[:space:]]+#.*$//' | tr -d '"'"'"'\r' || true
}
words() { tr ',' ' ' <<<"$1"; }

# ── the declaration ────────────────────────────────────────────────────────────────────────────────────────────
# One anchored alternation of literal names. A name is letters, digits, _ and - only: it is written into a regular
# expression and into a file systemd reads, and neither may be handed a character that means something there.
name_regex() {
  local n out=""
  for n in "$@"; do
    [[ "${n}" =~ ^[A-Za-z0-9_-]{1,15}$ ]] || die "'${n}' is not a process name (letters, digits, _ and -, 15 at most)"
    out="${out:+${out}|}${n}"
  done
  echo "(^|/)(${out})\$"
}
PERCENT=""; NEVER=""; IGNORE=""
declared() {   # read and judge the declaration — every mode but `remove`, which must work on a bad one too
  PERCENT="$(env_value HOST_MEMORY_GUARD_PERCENT)"; PERCENT="${PERCENT:-5}"
  [[ "${PERCENT}" =~ ^[0-9]{1,2}$ ]] && (( 10#${PERCENT} >= 1 && 10#${PERCENT} <= 50 )) \
    || die "HOST_MEMORY_GUARD_PERCENT='${PERCENT}' is not a share of the memory between 1 and 50"
  PERCENT="$((10#${PERCENT}))"
  NEVER="$(words "$(env_value HOST_MEMORY_GUARD_NEVER)")"
  [ -n "${NEVER// /}" ] || NEVER="sshd dockerd containerd containerd-shim systemd systemd-journal traefik postgres"
  # shellcheck disable=SC2086   # NEVER is a list of names
  IGNORE="$(name_regex ${NEVER})"
}

choice_args() { printf '%s\n' --sort-by-rss --ignore "${IGNORE}"; }   # which process, one argument per line
guard_args() {   # earlyoom's arguments, one per line: -p keeps the guard itself the last thing the kernel ends
  printf '%s\n' -m "${PERCENT}" -r 3600 -p; choice_args
}
render_args_file() {
  echo "# Written by scripts/ops/host-memory-guard.sh (DGO-2198). Change the office's .env (HOST_MEMORY_GUARD_PERCENT,"
  echo "# HOST_MEMORY_GUARD_NEVER) and re-apply; never edit this by hand."
  echo "EARLYOOM_ARGS=\"-m ${PERCENT} -r 3600 -p --sort-by-rss --ignore '${IGNORE}'\""
}

# ── facts ──────────────────────────────────────────────────────────────────────────────────────────────────────
mem_kb() { awk -v k="$1:" '$1 == k { print $2; exit }' "${PROC}/meminfo" 2>/dev/null || true; }
unit_state() { systemctl "$1" "${UNIT}" 2>/dev/null || true; }
running_args() {   # the arguments the running guard was started with, one per line (empty when it does not run)
  local pid; pid="$(systemctl show -p MainPID --value "${UNIT}" 2>/dev/null || true)"
  [[ "${pid}" =~ ^[1-9][0-9]*$ ]] && [ -r "${PROC}/${pid}/cmdline" ] || return 0
  tr '\0' '\n' < "${PROC}/${pid}/cmdline" | tail -n +2
}

DRIFT=0
fact() { if [ "$1" = ok ]; then echo "ok     $2"; else echo "DRIFT  $2"; DRIFT=1; fi; }

check() {
  local total avail anon swap usable last
  total="$(mem_kb MemTotal)"; avail="$(mem_kb MemAvailable)"; anon="$(mem_kb AnonPages)"; swap="$(mem_kb SwapTotal)"
  if [ -z "${total}" ] || [ -z "${avail}" ]; then fact drift "${PROC}/meminfo names no MemTotal and MemAvailable: the guard is for a Linux host"; return; fi
  # readable, not merely there: an .env this user cannot read would be judged as the defaults
  [ -n "${ENV_FILE}" ] && [ -r "${ENV_FILE}" ] && fact ok "office .env: ${ENV_FILE}" || fact drift "office .env not found or not readable (OFFICE_ENV: '${ENV_FILE}')"
  command -v earlyoom >/dev/null 2>&1 && fact ok "earlyoom is installed" || fact drift "earlyoom is not installed"
  cmp -s <(render_args_file) "${ARGS_FILE}" 2>/dev/null && fact ok "${ARGS_FILE} matches the declaration" \
    || fact drift "${ARGS_FILE} differs from the declaration — re-apply"
  [ "$(unit_state is-enabled)" = enabled ] && [ "$(unit_state is-active)" = active ] \
    && fact ok "${UNIT} is enabled and running" || fact drift "${UNIT} is not enabled and running"
  [ "$(running_args)" = "$(guard_args)" ] \
    && fact ok "the running guard ends the largest process at ${PERCENT} % available; never: ${NEVER}" \
    || fact drift "the running guard was not started with the declared arguments — re-apply"
  usable=$(( avail + ${anon:-0} ))   # earlyoom's own base: what programs hold and what they could still get
  echo "       memory $((total / 1024)) MiB, available now $((avail / 1024)) MiB; the guard acts at or under about $((usable * PERCENT / 100 / 1024)) MiB; swap $(( ${swap:-0} / 1024 )) MiB"
  # «sending SIGTERM to process …» is an action; «sending SIGTERM when mem avail <= …» is the banner of every start
  last="$(journalctl -u "${UNIT}" --no-pager -o short-iso 2>/dev/null | grep -E 'sending SIG(TERM|KILL) to process' | tail -1 || true)"
  echo "       its last action: ${last:-none in the journal}"
}

# ── apply / would / remove ─────────────────────────────────────────────────────────────────────────────────────
need_root() { [ "$(id -u)" = 0 ] || die "run as root"; }
apt_install() { DEBIAN_FRONTEND=noninteractive apt-get install -y -o Dpkg::Options::=--force-confold earlyoom >/dev/null; }
ARGS=()
load_args() { local a; ARGS=(); while IFS= read -r a; do ARGS+=("${a}"); done < <("$1"); }
accepted() {   # earlyoom takes the declared arguments: it runs until the timeout ends it (124), sending nothing
  local rc=0; load_args guard_args
  timeout 3 earlyoom "${ARGS[@]}" --dryrun >/dev/null 2>&1 || rc=$?
  [ "${rc}" = 124 ]
}

apply() {
  local ts bk i was_active
  need_root
  [ -n "$(mem_kb MemTotal)" ] || die "no ${PROC}/meminfo: the guard is for a Linux host"
  [ -n "${ENV_FILE}" ] && [ -r "${ENV_FILE}" ] || die "the office's .env was not found or cannot be read — set OFFICE_ENV"
  command -v systemctl >/dev/null 2>&1 && [ -d "${SYSTEMD_RUNS}" ] || die "systemd does not run this host (no ${SYSTEMD_RUNS}): nothing written"
  command -v timeout >/dev/null 2>&1 || die "needs timeout: nothing written"
  ts="$(date -u +%Y%m%dT%H%M%SZ)"; bk="${BACKUP_ROOT}/host-memory-guard-${ts}"
  mkdir -p "${bk}" && chmod 700 "${bk}"
  if [ -e "${ARGS_FILE}" ]; then cp -a "${ARGS_FILE}" "${bk}/earlyoom.default"; fi
  was_active="$(unit_state is-active)"
  echo "enabled=$(unit_state is-enabled) active=${was_active}" > "${bk}/unit.before"
  say "backup: ${bk}"

  mkdir -p "$(dirname "${ARGS_FILE}")"
  render_args_file > "${ARGS_FILE}.dgo-new"; chmod 0644 "${ARGS_FILE}.dgo-new"; mv -f "${ARGS_FILE}.dgo-new" "${ARGS_FILE}"
  if ! command -v earlyoom >/dev/null 2>&1; then
    command -v apt-get >/dev/null 2>&1 || die "earlyoom is not installed and this host has no apt-get: install earlyoom, then apply again"
    apt_install || { DEBIAN_FRONTEND=noninteractive apt-get update >/dev/null && apt_install; } || die "apt-get could not install earlyoom"
    say "earlyoom installed"
  fi
  if ! accepted; then
    # Never leave a guard running, or coming back at the next boot, on arguments nobody declared.
    if [ -e "${bk}/earlyoom.default" ]; then
      cp -a "${bk}/earlyoom.default" "${ARGS_FILE}"
      if [ "${was_active}" = active ]; then
        systemctl restart "${UNIT}" >/dev/null 2>&1 || true
        die "this earlyoom ($(earlyoom -v 2>&1 | head -1)) refused the declared arguments: the previous ${ARGS_FILE} is back and the guard runs on it again"
      fi
      systemctl disable --now "${UNIT}" >/dev/null 2>&1 || true
      die "this earlyoom ($(earlyoom -v 2>&1 | head -1)) refused the declared arguments: the previous ${ARGS_FILE} is back and the guard stays stopped and disabled, as it was"
    fi
    systemctl disable --now "${UNIT}" >/dev/null 2>&1 || true
    rm -f "${ARGS_FILE}"
    die "this earlyoom ($(earlyoom -v 2>&1 | head -1)) refused the declared arguments (--sort-by-rss needs 1.8): the guard is stopped and disabled, ${ARGS_FILE} is removed, the package stays installed"
  fi
  systemctl enable "${UNIT}" >/dev/null 2>&1 || true
  systemctl restart "${UNIT}"
  # systemd says «started» before the new process has become earlyoom: until then its arguments read as systemd's
  for i in 1 2 3 4 5 6 7 8 9 10; do [ "$(running_args)" = "$(guard_args)" ] && break; sleep 0.5; done
  [ "${SELF}" = "${INSTALLED}" ] || { mkdir -p "$(dirname "${INSTALLED}")"; install -m 0755 "${SELF}" "${INSTALLED}"; }
  mkdir -p "${CONF_DIR}"; printf 'OFFICE_ENV=%s\n' "${ENV_FILE}" > "${CONF_ENV}"
  say "the guard runs: at ${PERCENT} % available it ends the largest process — never ${NEVER}"
  echo; check
  [ "${DRIFT}" = 0 ] || { say "DRIFT after apply"; exit 1; }
}

would() {   # the declared choice with the limits raised to all of the memory: «low» is true at once, nothing is sent
  local total line
  command -v earlyoom >/dev/null 2>&1 || die "earlyoom is not installed — apply first"
  total="$(mem_kb MemTotal)"; [ -n "${total}" ] || die "no ${PROC}/meminfo: the guard is for a Linux host"
  load_args choice_args
  line="$({ timeout 4 earlyoom "${ARGS[@]}" -M "${total},$((total / 2))" -s 100 --dryrun 2>&1 || true; } | grep -m1 -E 'sending SIG(TERM|KILL) to process' || true)"
  [ -n "${line}" ] && echo "would end: ${line#*to process }" || say "earlyoom named no process within 4 s"
}

remove() {   # reads no declaration: a guard must be removable while the office's .env is wrong
  local bk
  need_root
  systemctl disable --now "${UNIT}" >/dev/null 2>&1 || true
  # the OLDEST backup holds what was there before the first apply (find, not a glob: this file runs with `set -f`)
  bk="$(find "${BACKUP_ROOT}" -maxdepth 1 -type d -name 'host-memory-guard-*' 2>/dev/null | sort | head -1 || true)"
  if [ -n "${bk}" ] && [ -e "${bk}/earlyoom.default" ]; then
    cp -a "${bk}/earlyoom.default" "${ARGS_FILE}"; say "${ARGS_FILE} is back as it was before the first apply (${bk})"
  else
    rm -f "${ARGS_FILE}"; say "${ARGS_FILE} is removed: there was none before the first apply"
  fi
  rm -f "${CONF_ENV}"
  say "the guard is stopped and disabled; the earlyoom package stays installed"
}

case "${MODE}" in
  check)  declared; check; [ "${DRIFT}" = 0 ] || exit 1 ;;
  apply)  declared; apply ;;
  would)  declared; would ;;
  render) declared; echo "--- ${ARGS_FILE}"; render_args_file ;;
  remove) remove ;;
  *) die "usage: $0 check|apply|would|render|remove" ;;
esac
