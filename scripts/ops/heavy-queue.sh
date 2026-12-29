# shellcheck shell=bash
# heavy-queue.sh — the line for the office's ONE heavy-work slot: a freed slot goes to the oldest live waiter (DGO-3666).
#
#   . scripts/ops/heavy-queue.sh
#   heavy_queue_join  <locks dir> <pid> <label>   # take a place in line: prints the ticket; 1 = no line can be kept here
#   heavy_queue_beat  <ticket> <pid> <label>      # «still waiting» — at every poll; a ticket nobody beats goes stale
#   heavy_queue_ahead <locks dir> [<ticket>]      # the live waiters ahead of this one: «<n> <label of the oldest>», 0;
#                                                 #   none, 1. With no ticket (a job that has not joined), every one
#   heavy_queue_leave <ticket>                    # out of the line: admitted, or gave up
#
# WHY. The slot is an flock on data/.locks/heavy (scripts/lib.sh heavy_admit, scripts/ops/heavy-hold.sh), and an flock
# has no line: whoever takes it first after a release wins. heavy_admit polls every 10 s; heavy-hold's holder (a gate
# run, a CI job) waited in the kernel. On the HP, 2026-12-18: `dgo update console` waited behind a gate run from
# 04:52Z; the run ended at ~05:16Z and the same session's next gate run took the slot in the same second; the update
# was still waiting at 05:20Z, behind a second 25–40 min run. So each door keeps one line: a job that must wait takes a
# ticket, and a job that finds an older live ticket in line does not even try the lock — the slot is that waiter's.
#
# A TICKET is <locks dir>/heavy.queue/<arrival ns>.<pid>, one line «<beat> <pid namespace> <pid> <label>», rewritten
# (whole, by rename) at every poll of its waiter. Its place is its name: a waiter whose beat came late on a loaded box
# keeps its place when it beats again. It is LIVE while its beat is younger than HEAVY_QUEUE_FRESH_S and — when it was
# written in THIS pid namespace — its pid is alive. The office's waiters run on the host and in containers that mount
# the checkout (an agent's, the control plane's, the CI runner's): a pid from another namespace proves nothing, the
# beat does (heavy.first's rule, lib.sh); a namespace, not a hostname, because a host-network container shares the
# hostname but not the pids. A dead ticket is removed by whoever reads it; one nobody beat for ten windows, too.
#
# HEAVY_QUEUE_FIRST=1 in the caller's environment: the ticket's arrival is written a day earlier, so it stands ahead of
# every ordinary waiter and behind an earlier one of its own kind. Readers need to know nothing of it. It is for the one
# job a whole line of work waits for — the CI runner's proof of a version (DGO-4016: on 2026-12-22 a candidate's proof
# lost the slot to a disk cleanup, and stood 43 minutes behind another item's tests). It never takes the slot from a
# job that holds it.
#
# HEAVY_QUEUE_AHEAD_S=<seconds>: the same, by that much and no more: ahead of who came within those seconds, behind who
# has waited longer, so nobody is passed for ever. It is for a waiter that holds something others need WHILE it waits —
# a CI job at its door holds the machine's only runner (DGO-3654).
#
# The directory is made world-writable, as the lock and the holder line are (heavy-hold.sh): a root container that made
# it 0755 would leave the office's own user no place in line. No line can be kept (a read-only directory): the caller
# waits as it did before there was one. Generic: it names no app (G31). Linux and macOS (no /proc: the beat alone).

HEAVY_QUEUE_FRESH_S="${HEAVY_QUEUE_FRESH_S:-45}"

_hq_here() {   # this shell's pid namespace into _HQ_NS («-» where there is none to read)
  [ -n "${_HQ_NS:-}" ] && return 0
  _HQ_NS="$(readlink /proc/self/ns/pid 2>/dev/null)"
  case "${_HQ_NS}" in '' | *[[:space:]]*) _HQ_NS=- ;; esac
}

heavy_queue_beat() {
  [ -n "${1:-}" ] || return 1
  local tmp="${1%/*}/.${1##*/}.w"
  _hq_here
  { ( umask 022
      printf '%s %s %s %s\n' "$(date +%s)" "${_HQ_NS}" "${2:-}" \
        "$(printf '%s' "${3:-heavy job}" | tr -d '\000-\037\177' | head -c 200)" > "${tmp}" ) \
      && mv -f "${tmp}" "$1"; } 2>/dev/null
}

heavy_queue_join() {
  local q="$1/heavy.queue" a t
  [ -d "${q}" ] || ( umask 000; mkdir -p "${q}" ) 2>/dev/null || return 1
  a="$(date +%s%N 2>/dev/null)"
  case "${a}" in '' | *[!0-9]*) a="$(date +%s)000000000" ;; esac     # no %N (macOS): the second, then the pid
  case "${HEAVY_QUEUE_AHEAD_S:-}" in
    '' | *[!0-9]* | ??????*) ;;                 # nothing, no number, or more than a day: its own arrival
    *) [ "$(( 10#${HEAVY_QUEUE_AHEAD_S} ))" -gt 86399 ] || a=$(( a - 10#${HEAVY_QUEUE_AHEAD_S} * 1000000000 )) ;;
  esac
  [ "${HEAVY_QUEUE_FIRST:-}" != 1 ] || a=$(( a - 86400000000000 ))
  t="${q}/${a}.${2:-}"
  heavy_queue_beat "${t}" "${2:-}" "${3:-}" || return 1
  printf '%s\n' "${t}"
}

heavy_queue_leave() {
  [ -z "${1:-}" ] || rm -f "$1" 2>/dev/null
  return 0
}

heavy_queue_ahead() {
  local q="$1/heavy.queue" me="" mine="" f n a beat ns pid label now age count=0 fa="" first=""
  [ -d "${q}" ] || return 1
  if [ -n "${2:-}" ]; then me="${2##*/}"; mine="${me%%.*}"; fi
  _hq_here
  now="$(date +%s)"
  for f in "${q}"/*; do
    n="${f##*/}"
    [ "${n}" != "${me}" ] && [ -f "${f}" ] || continue
    a="${n%%.*}"
    case "${a}" in '' | *[!0-9]*) continue ;; esac
    [ "${#a}" -le 19 ] || continue
    beat="" ns="" pid="" label=""
    { read -r beat ns pid label < "${f}"; } 2>/dev/null || :     # braces: a ticket gone since -f says nothing
    case "${beat}" in '' | *[!0-9]*) continue ;; esac
    case "${pid}" in '' | *[!0-9]*) continue ;; esac
    if [ "${ns}" != - ] && [ "${ns}" = "${_HQ_NS}" ] && [ -d /proc/self ] && [ ! -d "/proc/${pid}" ]; then
      rm -f "${f}" 2>/dev/null; continue                       # its waiter is gone
    fi
    age=$(( now - beat ))
    if [ "${age}" -gt "${HEAVY_QUEUE_FRESH_S}" ]; then
      [ "${age}" -le $(( 10 * HEAVY_QUEUE_FRESH_S )) ] || rm -f "${f}" 2>/dev/null
      continue
    fi
    if [ -n "${mine}" ]; then                                  # ahead = came earlier (the same nanosecond: by name)
      [ "$(( 10#${a} ))" -lt "$(( 10#${mine} ))" ] || { [ "${a}" = "${mine}" ] && [[ "${n}" < "${me}" ]]; } || continue
    fi
    count=$(( count + 1 ))
    if [ -z "${fa}" ] || [ "$(( 10#${a} ))" -lt "$(( 10#${fa} ))" ]; then fa="${a}"; first="${label}"; fi
  done
  [ "${count}" -gt 0 ] || return 1
  printf '%s %s\n' "${count}" "${first}"
}
