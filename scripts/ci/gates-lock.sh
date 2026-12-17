# gates-lock.sh — ONE GATE RUN AT A TIME on this machine (DGO-3095). Sourced by scripts/ci/gates.sh; the same rule, in
# python, is scripts/refactor/run-gates.py's gate_lock() — keep the two alike.
#
# Measured on the HP, 2026-12-09: two `run-gates.py --all` side by side took Windows' free memory 1,947 → 438 MB in 15
# minutes (14:30 → 14:45), and two `gates.sh --fast` at 14:50 took it to 350 MB, commit 22.35 of 23.70 GB — the band the
# office froze in on 12-07 for 11 h 44 min. «One build at a time» was a written rule that five writers, each in its own
# session, did not see. Now a run waits for the one before it instead of doubling the load, and says whose it is.
#
# Two lock files, taken in this order (the same order everywhere: no two runs can each hold one and want the other):
#   /run/lock/dgo-gates/lock — every session on this host, whatever copy it runs from (a probe from `git archive` in a
#                              home folder has a REPO_ROOT of its own and would share nothing else). In a directory of
#                              its own, open to all and not sticky: in /run/lock itself (sticky) the kernel refuses an
#                              open that may create — and flock(1) always asks that — of a file another user made, root
#                              included (fs.protected_regular; the second reader);
#   <the office's checkout>/data/.locks/gates — found through git's common dir, so a worktree of the office (ci-artifacts/…)
#                              and every container that mounts the checkout (the agents' sessions) share it.
# The lock is held by a process of its own (`flock -o`), never by this shell: a descriptor this shell held would be
# inherited by every gate's children, and one left behind (a test server, a stray `git gc`) would keep the lock after the
# run and make every later run wait its full DGO_GATES_WAIT (the second reader). The holder lets go within two seconds of
# the run's end, however it ends; it is not this shell's child (a `wait` never waits for it) and holds none of its output.
# A file that cannot be made or opened, a flock that cannot lock it (some network filesystems), a flock without -o/-w/-E
# (busybox): no lock, never a failure and never a stall. Nested runs pass through (DGO_GATES_LOCK_HELD); DGO_GATES_LOCK=off
# turns it off for one run (CI runners own their machine; it costs them nothing either way); DGO_GATES_WAIT (whole
# seconds, 7200) is how long a run waits before it runs anyway, saying so — a holder that hangs that long is a bug of its
# own; DGO_GATES_POLL (seconds, 5) is how often a waiting run looks. A value that is not such a number is the default.

_GATES_HOLD=': > "$1/held" || exit 1; while kill -0 "$2" 2>/dev/null; do sleep 2; done'

# _gates_holder <file> <signal dir> <run pid> <limit> <poll>: the holder, in the background. It says its pid first; then
# it tries the lock every <poll> seconds — never a blocking wait, so a run that died while it waited (SIGKILL, a Ctrl-C
# the background ignores) is noticed within one poll, not after DGO_GATES_WAIT — and holds it while the run lives.
# What it could not do is said in `rc` (75: still held at the limit); a run that is gone leaves it to clear the folder.
_gates_holder() {
  local f="$1" sig="$2" run="$3" limit="$4" poll="$5" rc start
  trap 'rm -f "${sig}/held" "${sig}/busy" "${sig}/pid" "${sig}/rc"; rmdir "${sig}" 2>/dev/null; exit 1' TERM HUP
  echo "${BASHPID}" > "${sig}/pid" || return 1
  start="$(date +%s)"
  while :; do
    if flock -o -n -E 75 "${f}" sh -c "${_GATES_HOLD}" sh "${sig}" "${run}"; then rc=0; else rc=$?; fi
    [ "${rc}" = 75 ] || break
    : > "${sig}/busy"
    kill -0 "${run}" 2>/dev/null || break
    [ $(( $(date +%s) - start )) -ge "${limit}" ] && break
    sleep "${poll}"
  done
  if [ -e "${sig}/held" ] || ! kill -0 "${run}" 2>/dev/null; then
    rm -f "${sig}/held" "${sig}/busy" "${sig}/pid" "${sig}/rc"; rmdir "${sig}" 2>/dev/null
  else
    echo "${rc}" > "${sig}/rc"
  fi
}

# _gates_holder_line <file>: who holds it, for the next run's «waiting for …» — written aside and renamed into place,
# never through a link someone else put there (the directory is open to all; the second reader)
_gates_holder_line() {
  local tmp
  tmp="$(umask 022; mktemp "${1}.holder.XXXXXX" 2>/dev/null)" || return 0
  chmod 644 "${tmp}" 2>/dev/null
  printf '%s in %s, started %s (pid %s)\n' "$(id -un 2>/dev/null)" "${PWD}" "$(date '+%H:%M')" "$$" > "${tmp}" \
    && mv -f "${tmp}" "${1}.holder" 2>/dev/null || rm -f "${tmp}"
}

# _gates_num <value> <default> [frac]: the value when it is a whole number (with frac: or a fraction, above zero), else
# the default — never a wait without end, never a look without pause
_gates_num() {
  if [ -n "${3:-}" ]; then
    [[ "${1}" =~ ^[0-9]+([.][0-9]+)?$ ]] && ! [[ "${1}" =~ ^0+([.]0+)?$ ]] && { echo "${1}"; return; }
  else
    [[ "${1}" =~ ^[0-9]+$ ]] && { echo "${1}"; return; }
  fi
  echo "${2}"
}

gates_lock_files() {
  if [ -n "${DGO_GATES_LOCK_FILES:-}" ]; then printf '%s\n' ${DGO_GATES_LOCK_FILES}; return 0; fi   # a seam for the test
  if [ -d /run/lock ] && [ -w /run/lock ]; then
    [ -d /run/lock/dgo-gates ] || mkdir -m 0777 /run/lock/dgo-gates 2>/dev/null
    [ -d /run/lock/dgo-gates ] && [ -w /run/lock/dgo-gates ] && echo /run/lock/dgo-gates/lock
  fi
  local common office
  common="$(git -C "${REPO_ROOT:-.}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || return 0
  office="$(dirname "${common}")"
  [ -d "${office}/data" ] && ( umask 0; mkdir -p "${office}/data/.locks" ) 2>/dev/null && echo "${office}/data/.locks/gates"
  return 0
}

# A gate run is heavy work, so before the lock it takes the office's ONE heavy slot, the one builds take
# (scripts/ops/heavy-hold.sh; DGO-3146, folded in DGO-3095 cell 5.6). The lock keeps gate runs one at a time, but not a
# gate run beside a build: load 68 on 2026-12-10 01:37 was p3149's gates.sh beside the forward-auth build. What held a
# run before was a load number (≥ 1.5 × the processors), a second rule beside the slot's measured one (heavy-ready.sh:
# LOAD IS NOT A HOLD — 15–35 is a busy office's normal); at that normal load every run waited its full 3600 s. Now:
#   - the slot is the office checkout's (data/.locks of the git common dir, as the lock's own file): a worktree's own
#     data/.locks would be a second slot; HEAVY_LOCKS, when set, is used as it is (the test's seam);
#   - its holder lives while this run does (HEAVY_HOLD_WHILE=$$) and keeps no pidfile: the default one is the caller's
#     whose `start` ends the holder it names — a build's;
#   - held, it exports DGO_HEAVY_HELD=1: a build inside the run passes heavy_admit instead of waiting for itself;
#   - still busy after DGO_GATES_HEAVY_WAIT (whole seconds, 3600) the run goes anyway, saying so; no flock or no slot
#     here (heavy-hold says why) goes at once.
# Never waits: a caller that holds the slot (DGO_HEAVY_HELD=1), a CI runner (CI=true: its job holds it), «off» in
# DGO_GATES_HEAVY. run-gates.py gates_heavy_slot is the same rule, in the same words. A number is a whole number of up
# to 9 digits, base 10 («08» is 8, never an octal error); anything else is the default.
_gates_whole() {   # <value> <default>
  [[ "${1}" =~ ^[0-9]{1,9}$ ]] && { echo "$(( 10#${1} ))"; return; }
  echo "${2}"
}

_gates_heavy_slot() {
  [ "${DGO_HEAVY_HELD:-}" = 1 ] && return 0
  [ "${CI:-}" = true ] && return 0
  [ "${DGO_GATES_HEAVY:-}" = off ] && return 0
  local hold locks common cap rc
  hold="$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../ops" 2>/dev/null && pwd)/heavy-hold.sh"
  [ -r "${hold}" ] || return 0
  locks="${HEAVY_LOCKS:-}"
  if [ -z "${locks}" ] && common="$(git -C "${REPO_ROOT:-.}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" \
      && [ -d "$(dirname "${common}")/data" ]; then
    locks="$(dirname "${common}")/data/.locks"
  fi
  cap="$(_gates_whole "${DGO_GATES_HEAVY_WAIT:-}" 3600)"
  env HEAVY_HOLD_WHILE="$$" HEAVY_HOLD_PIDFILE=/dev/null ${locks:+"HEAVY_LOCKS=${locks}"} \
    bash "${hold}" start "gates: $(id -un 2>/dev/null) in ${PWD} (pid $$)" "${cap}" </dev/null >/dev/null
  rc=$?
  if [ "${rc}" = 0 ]; then
    export DGO_HEAVY_HELD=1
  elif [ "${rc}" = 1 ]; then
    echo "gates: the office's heavy slot is still busy after ${cap} s — this gate run goes anyway (DGO-3146)" >&2
  fi
  return 0
}

gates_lock() {
  [ "${DGO_GATES_LOCK_HELD:-}" = 1 ] && return 0
  [ "${DGO_GATES_LOCK:-on}" = off ] && return 0
  _gates_heavy_slot
  flock -V >/dev/null 2>&1 || return 0
  local f sig hp start waited said limit poll
  limit="$(_gates_num "${DGO_GATES_WAIT:-}" 7200)"
  poll="$(_gates_num "${DGO_GATES_POLL:-}" 5 frac)"
  for f in $(gates_lock_files); do
    sig="$(mktemp -d "${TMPDIR:-/tmp}/dgo-gates.XXXXXX" 2>/dev/null)" || continue
    ( _gates_holder "${f}" "${sig}" "$$" "${limit}" "${poll}" </dev/null >/dev/null 2>&1 & )
    # This run waits for the holder's word — and never longer than the holder lives, nor past the limit and a minute:
    # a holder that died unheard of (killed, or no fork under the very memory pressure this lock is for) is no lock.
    start="$(date +%s)"; said=-60
    until [ -e "${sig}/held" ] || [ -s "${sig}/rc" ]; do
      waited=$(( $(date +%s) - start ))
      hp="$(cat "${sig}/pid" 2>/dev/null)"
      if { [ -n "${hp}" ] && ! kill -0 "${hp}" 2>/dev/null; } || { [ -z "${hp}" ] && [ "${waited}" -ge 10 ]; } \
          || [ "${waited}" -ge $(( limit + 60 )) ]; then
        [ -e "${sig}/held" ] || [ -s "${sig}/rc" ] || break
      fi
      if [ -e "${sig}/busy" ]; then
        if [ $(( waited - said )) -ge 60 ]; then
          echo "gates: waiting for the gate run of $(cat "${f}.holder" 2>/dev/null || echo 'another session') — one at a time on this machine (${f})" >&2
          said="${waited}"
        fi
        sleep "${poll}"
      else
        sleep 0.05
      fi
    done
    if [ -e "${sig}/held" ]; then
      _gates_holder_line "${f}"
    else
      [ "$(cat "${sig}/rc" 2>/dev/null)" = 75 ] \
        && echo "gates: the gate run before this one still holds ${f} after ${limit} s — this one runs anyway" >&2
      rm -f "${sig}/rc" "${sig}/busy" "${sig}/pid"; rmdir "${sig}" 2>/dev/null || true
    fi
  done
  export DGO_GATES_LOCK_HELD=1
}
