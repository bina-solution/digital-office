#!/usr/bin/env bash
# follow.sh — an office FOLLOWS dgo-stable by itself (r030-201).
#
#     ./dgo follow [--dry-run]    one cycle: what the host timer runs (--dry-run says what it would do)
#     ./dgo follow heal           only the heal a cycle starts with: what the boot timer runs, 3 and 8 minutes in
#     ./dgo follow status        what is declared, where this office stands, the last cycle
#     ./dgo follow install        install or remove the host timer from the declaration (`dgo run` does this)
#     ./dgo follow clear          after a session repaired a stopped take by hand: forget it, follow again
#     ./dgo follow clear services after a session put the services right by hand: the next cycle closes their row
#     ./dgo follow hold "<reason>" [--until <UTC ISO time>]   declare a hold (.env DGO_FOLLOW_HOLD): no cycle takes anything
#     ./dgo follow release        end it: the next cycle follows again
#
# WHY. Nothing kept an office current: it took dgo-stable only when a person or a session merged it by hand. The
# HP drifted 761 commits in ten days, and every door that would have let another office update it was itself new
# code the HP did not have — so the only way left was the owner, at the machine (rep-local-261102-201500).
#
# THE DECLARATION is .env: DGO_FOLLOW=dgo-stable (empty: this office does not follow). DGO_BRANCH is the office's
# own branch, the only one ever written (the branch rule, AGENTS.md). DGO_FOLLOW_GATES names the workflow whose
# success makes a commit takeable (default gates-hosted.yml). The MacBook leaves DGO_FOLLOW empty: live sessions
# commit in its checkout, and a merge under them is the one thing this must never do. An office with no GitHub
# credential of its own (the HP) declares DGO_FOLLOW_VIA=<a linked office> and DGO_FOLLOW_VIA_PATH (its git proxy's
# path for the repository, /git/gh/<account>/<owner>/<repo>.git): each cycle then fetches and pushes through that
# office's git app, at the address `dgo remote` gives NOW — a port written into a remote goes stale (the HP's
# macbook-git pointed at 9004 after the Mac's door moved to 9005). DGO_FOLLOW_VIA may name several offices, in order
# (`macbook vps1`): the cycle fetches from, and pushes to, the first whose git app ANSWERS this cycle. Published is not
# enough. On 2026-11-13 from 02:12Z the MacBook was out of memory, its door answered 502 and timeouts, and the HP's
# and the Dell's follows, both through it, took nothing (DGO-1863). Each office's git app names its account itself, so
# an entry may carry its own path (`vps1:/git/gh/<account>/<owner>/<repo>.git`); DGO_FOLLOW_VIA_PATH is the path of
# the entries that carry none.
#
# A HOLD is declared beside it: DGO_FOLLOW_HOLD=<the reason, in words>[ until <UTC ISO time>] (DGO-2126). While it
# holds, a cycle heals and takes nothing; `status` names it (hold()).
#
# THE OFFICE'S OWN COMMITS leave with a take. DGO_FOLLOW_DELIVER_H=<whole hours> declares that they also leave without
# one, at most once in that many hours, when there is nothing to take (deliver_own, DGO-4146). Empty: only said.
#
# ONE CYCLE (the timer's, every 30 minutes) makes at most ONE change, and every change is a TAKE:
#   1. One at a time (flock, held by flock(1) itself so nothing the cycle starts inherits it); never beside another
#      heavy job (the dgo heavy slot), or while an app says it is in use (its own hooks/busy: Meet, a call in
#      progress); only on DGO_BRANCH, with no git command in flight. The host's load is no reason (C2): an office whose
#      agents work all day is loaded all day, and a cycle put off on it waited for a quiet that never came. What a take
#      cannot do without is room — the disk floor (room) and, for what it builds, the heavy slot's memory floor (lib.sh).
#   2. A take an earlier cycle did not finish is settled first (TAKING in the state): rolled back if it was never
#      verified, and the cycle stops — sticky — when the checkout moved on top of it. Nothing is ever called current
#      while one is open.
#   3. The office's own branch, if origin is ahead of the checkout (pushed from elsewhere), is a take of its own. An
#      office whose DGO_FOLLOW IS its DGO_BRANCH — a client office on the public release (both `main`), which may not
#      push — takes only this: each public commit is a version already cut after its gates, and nothing is pushed back.
#   4. Otherwise the target is the newest first-parent commit of origin/DGO_FOLLOW whose gates run SUCCEEDED: GitHub's
#      API, with the checkout's own git credential (in memory, handed to curl on stdin, never in argv) — a run that
#      succeeded, or one still in progress whose `green` job already did (only re-ask is left, DGO-2123); where that
#      cannot be read, the ref refs/green/DGO_FOLLOW that gates-hosted moves forward on every green run (git data, so
#      any path that brings the code brings it).
#   A TAKE: refused before anything moves when the index holds staged changes (once their writer had
#   DGO_FOLLOW_WRITER_WAIT_S to commit them), a modified file is one the target changes (renames counted as both
#   paths), a file the target adds is already on disk untracked, or the merge, made first in git's object store alone,
#   would meet a conflict that nothing settles (predict_take: never a merge left in the checkout). platform.state.yaml
#   is the office's own state (the console and the link write it): committed on the office branch first, when the
#   target touches it — but a dgo-stable take that would change which apps it DECLARES enabled (another office's
#   decision, merged into dgo-stable) is undone before anything runs. A file the target stops tracking that .gitignore
#   names — the state itself, once the line untracks it (C18) — stays as it was, byte for byte, out of the office's
#   index (KEPT). Then `dgo run`, and every service that was running and healthy before must be running and healthy
#   after (one that vanished counts, unless the take retired it
#   from the compiled model; services that cannot be read count). An app switched in the checkout (the owner on his
#   console, a session's proof) is «switched», never «lost»: a service of an app the checkout declares off in so many
#   words, which the compiled model no longer declares, is spared and named, and the take's line names a switch made
#   while it ran (the king's decision, 2026-11-20). Healthy, and
#   HEAD still the merge → push (never forced). Not → `git reset --keep` to the commit before (never pushed, so no
#   published history changes), `dgo run` again, and the target is not taken again until a newer one is green.
# The owner hears what failed: ONE row in the notice centre (source `follow`), written once per distinct text,
# updated in place, and closed with «back to normal» by the next good take or current cycle. And a good take of
# dgo-stable, once, in a row of its own (told_took) — with a row open, its «back to normal» says the take instead.
# And the line itself, where the checkout reads GitHub's API: a gates job of DGO_FOLLOW queued longer than
# DGO_FOLLOW_LINE_WAIT_MIN (60) for a runner is told, in a row of its own (line_waits), and closed when none waits.
set -uo pipefail

# The merge below may replace this very file, and bash reads a script as it runs: run from a private copy.
HERE="${DGO_FOLLOW_HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)}"
REPO_ROOT="${REPO_ROOT:-$(cd "${HERE}/.." && pwd -P)}"
if [ -z "${DGO_FOLLOW_COPY:-}" ]; then
  _copy="$(mktemp "${TMPDIR:-/tmp}/dgo-follow.XXXXXX")" || exit 1
  cp "${BASH_SOURCE[0]}" "${_copy}" || exit 1
  DGO_FOLLOW_COPY="${_copy}" DGO_FOLLOW_HERE="${HERE}" REPO_ROOT="${REPO_ROOT}" exec bash "${_copy}" "$@"
fi
_COPY="${DGO_FOLLOW_COPY}"; unset DGO_FOLLOW_COPY      # a nested follow.sh (`dgo run` → install) makes its own
trap 'span_end 2>/dev/null; heavy_first_end 2>/dev/null; rm -f "${_COPY}"' EXIT   # …and a cycle first in line for the slot is no longer (DGO-1887); the take's span closed (span)
export REPO_ROOT
LOG_TAG=follow
. "${HERE}/lib.sh"

FOLLOW="$(read_env DGO_FOLLOW)"
BRANCH="$(read_env DGO_BRANCH)"
GATES="$(read_env DGO_FOLLOW_GATES)"; GATES="${GATES:-gates-hosted.yml}"
# read_env_value: a quoted list (`"macbook vps1"`) or a trailing ` # comment` is not part of the value
VIA="$(read_env_value DGO_FOLLOW_VIA)"
read -r -a _VIA_LIST <<<"${VIA//,/ }"; VIA="${_VIA_LIST[*]-}"   # the ordered list, one space between entries
VIA_PATH="$(read_env_value DGO_FOLLOW_VIA_PATH)"
HOLD_DECL="$(read_env_value DGO_FOLLOW_HOLD)"   # the declared hold, as written (hold_parse reads it)
# how long one office's git app may take to answer, in seconds; the environment wins, as for SLOT_WAIT below.
# 1–99999, or 20, said: a typo must never abort the cycle unsaid — a leading 0 is octal to bash's arithmetic (`08`
# aborts the script), and git refuses a lowSpeedTime above 2^31 (the second reader of DGO-1863)
VIA_PROBE="${DGO_FOLLOW_VIA_PROBE_S:-$(read_env_value DGO_FOLLOW_VIA_PROBE_S)}"
VIA_PROBE="${VIA_PROBE#"${VIA_PROBE%%[![:space:]]*}"}"; VIA_PROBE="${VIA_PROBE%"${VIA_PROBE##*[![:space:]]}"}"   # the ends only: «1 5» is no number
case "${VIA_PROBE}" in ''|*[!0-9]*|0*|??????*) [ -z "${VIA_PROBE}" ] || warn "DGO_FOLLOW_VIA_PROBE_S=${VIA_PROBE} is not 1–99999 seconds — 20 applies"; VIA_PROBE=20 ;; esac
# Seconds a cycle waits for the heavy-job slot before it is put off (0, the default: not at all). An office where a
# dozen agents recreate and build all day finds the slot held at most of its half-hourly looks, for a few minutes each
# time — the HP, 2026-11-26/27: skipped on the slot at 11:08, 11:44, 13:21, 15:06, 08:33, 11:23, 11:57, 12:30, two days
# behind with nothing wrong (DGO-1887). 0–3600, or 0, said; a CI job on the slot is want_gap's, never waited here.
SLOT_WAIT="${DGO_FOLLOW_SLOT_WAIT:-$(read_env_value DGO_FOLLOW_SLOT_WAIT)}"
case "${SLOT_WAIT}" in ''|*[!0-9]*|0?*|?????*) [ -z "${SLOT_WAIT}" ] || warn "DGO_FOLLOW_SLOT_WAIT=${SLOT_WAIT} is not 0–3600 seconds — 0 applies"; SLOT_WAIT=0 ;; esac
[ "${SLOT_WAIT}" -le 3600 ] || { warn "DGO_FOLLOW_SLOT_WAIT=${SLOT_WAIT} is over 3600 seconds — 3600 applies"; SLOT_WAIT=3600; }
# Seconds a take waits for the writer of staged changes before it refuses on them (C2), looking again every
# DGO_FOLLOW_WRITER_POLL_S. A staged file that someone touched lately is a writer at work, its commit most often
# minutes away; refused at once, the take lost the whole half hour to the next cycle for it. Each 1–99999 s, or its
# default (900, 30), said — as the GAP_* values below: a 0 poll would spin.
WRITER_WAIT="${DGO_FOLLOW_WRITER_WAIT_S:-$(read_env_value DGO_FOLLOW_WRITER_WAIT_S)}"; WRITER_WAIT="${WRITER_WAIT:-900}"
WRITER_POLL="${DGO_FOLLOW_WRITER_POLL_S:-30}"
# …and the age at which a git lock in the checkout is a dead writer's, removed (stale_locks): 1–99999 s, or 3600, said
STALE_LOCK="${DGO_FOLLOW_STALE_LOCK_S:-$(read_env_value DGO_FOLLOW_STALE_LOCK_S)}"; STALE_LOCK="${STALE_LOCK:-3600}"
# …and how long an abort waits for another writer's .git/index.lock to go before it is «abort failed» (merge_abort)
LOCK_WAIT="${DGO_FOLLOW_LOCK_WAIT_S:-60}"
for _w in WRITER_WAIT WRITER_POLL STALE_LOCK LOCK_WAIT; do
  # as VIA_PROBE: the ends only — `3   # seconds` in .env reads as «3  », which is no number (the Dell's run, 12w)
  _v="${!_w}"; _v="${_v#"${_v%%[![:space:]]*}"}"; _v="${_v%"${_v##*[![:space:]]}"}"; printf -v "${_w}" '%s' "${_v}"
  case "${!_w}" in ''|*[!0-9]*|0*|??????*)
    warn "DGO_FOLLOW_${_w}_S=${!_w} is not 1–99999 seconds — the default applies"
    case "${_w}" in WRITER_WAIT) WRITER_WAIT=900 ;; WRITER_POLL) WRITER_POLL=30 ;; STALE_LOCK) STALE_LOCK=3600 ;; LOCK_WAIT) LOCK_WAIT=60 ;; esac ;;
  esac
done
# minutes a gates run of DGO_FOLLOW may wait for a runner before the owner is told (line_waits): 1–99999, or 60, said
LINE_WAIT_MIN="${DGO_FOLLOW_LINE_WAIT_MIN:-$(read_env_value DGO_FOLLOW_LINE_WAIT_MIN)}"
LINE_WAIT_MIN="${LINE_WAIT_MIN#"${LINE_WAIT_MIN%%[![:space:]]*}"}"; LINE_WAIT_MIN="${LINE_WAIT_MIN%"${LINE_WAIT_MIN##*[![:space:]]}"}"   # as VIA_PROBE: the ends only
case "${LINE_WAIT_MIN}" in ''|*[!0-9]*|0*|??????*) [ -z "${LINE_WAIT_MIN}" ] || warn "DGO_FOLLOW_LINE_WAIT_MIN=${LINE_WAIT_MIN} is not 1–99999 minutes — 60 applies"; LINE_WAIT_MIN=60 ;; esac
SRC=origin                              # where a cycle fetches and pushes: origin, or the URL resolve_src() makes
VIA_USED=""                             # …and the office of DGO_FOLLOW_VIA whose git app answered this cycle
HERE_PATH=""                            # …and, when that was «here», its path: the push asks here_url again (DGO-3131)
UPDATES_DUE=""                          # 1 once a cycle's fetch answered: `finish` runs the Updates check (DGO-3844)
VIA_WHY=""                              # …or, when none did, what each one said
NO_BRANCH=""                            # push_branch: origin answered that it has no DGO_BRANCH — nothing pushed (DGO-3540)
OFFICE="$(read_env DGO_OFFICE_ID)"; OFFICE="${OFFICE:-${DN}}"
STATE_DIR="${REPO_ROOT}/data/follow"
STATE="${STATE_DIR}/state"
SETTLE="${DGO_FOLLOW_SETTLE:-600}"      # seconds a service may still be "starting" after `dgo run`
# seconds a file changed here must be untouched before it is LEFT WORK (take: kept in a commit, or unstaged)
KEEP_AFTER="${DGO_FOLLOW_KEEP_AFTER:-21600}"
# the host timer's name: dgo-follow, or dgo-follow-<project> beside another office's on the same server (DGO-3588,
# scripts/office_unit.py): with one fixed name, the second office's run rewrote the first's units with its own checkout
UNIT="$(python3 "$(npath "${REPO_ROOT}")/scripts/office_unit.py" dgo-follow 2>/dev/null)" || UNIT=""
UNIT="${UNIT:-dgo-follow}"
DRY=0
HEAL=0                                  # `dgo follow heal`: office_heal, and nothing after it
APPS_START="?" MODEL_START="" SWITCHED=""   # a take's start, and its switches (note_switched): none, never inherited
export GIT_TERMINAL_PROMPT=0            # a timer has no terminal: a missing credential fails, never waits
# Every compose command a cycle runs (`dgo run`, a folder's or a held service's `up`) waits for a quiet moment of an app
# at work, even one it names: nobody pressed anything (lib.sh compose_when_idle_split, DGO-2129)
export DGO_RECREATE_WHEN_IDLE=1
# Every HTTP transfer a cycle makes is bounded like its probe (DGO-1876). A door that answered the probe and then goes
# silent mid-pack fails the fetch or the push in a minute, and the cycle says so. The MacBook's door did exactly that
# from 10:09Z on 2026-11-13, its engine's share hung; without the bound the cycle, and every later one, waited for its
# 6 h. The bound is three probes long, since a pack takes longer than a list of refs, and the server's own work before
# its first byte counts too. Never under 15 s: a server working silently sends a keepalive every 5 s, and a shorter
# bound would cut a real pack (the second reader). http.* is read only by an HTTP transfer: no local command changes,
# and an ssh remote is not bounded by it.
NET_SLOW=$((VIA_PROBE * 3 > 15 ? VIA_PROBE * 3 : 15))
# no auto gc from a cycle: its container exits under the detached gc and leaves .git/HEAD.lock (the HP, 2026-11-28)
git() { command git -c core.quotePath=false -c http.lowSpeedLimit=1 -c "http.lowSpeedTime=${NET_SLOW}" -c gc.auto=0 -c maintenance.auto=false -C "${REPO_ROOT}" "$@"; }   # paths as they are on disk
short() { git rev-parse --short "$1" 2>/dev/null || printf '%.8s' "$1"; }

# ── state: key=value lines, rewritten whole (only the locked cycle and `clear` write it) ───────────
st_get() { { grep -E "^$1=" "${STATE}" 2>/dev/null || true; } | tail -1 | cut -d= -f2-; }
st_set() {   # st_set KEY VALUE [KEY VALUE…] — a dry run writes nothing
  [ "${DRY}" = 1 ] && return 0
  mkdir -p "${STATE_DIR}" || return 1
  local keys="" a i=0 tmp="${STATE}.new.$$"
  for a in "$@"; do [ $((i % 2)) = 0 ] && keys="${keys}${keys:+|}${a}"; i=$((i + 1)); done
  { grep -vE "^(${keys})=" "${STATE}" 2>/dev/null || true
    while [ $# -ge 2 ]; do printf '%s=%s\n' "$1" "$(printf '%s' "$2" | tr '\n' ' ')"; shift 2; done
  } > "${tmp}" && { chmod 644 "${tmp}" 2>/dev/null || :; } && mv -f "${tmp}" "${STATE}"   # readable by every runner (DGO-3124)
}
logline() {
  [ "${DRY}" = 1 ] && return 0
  mkdir -p "${STATE_DIR}" && printf '%s %s\n' "$(date -u '+%F %T UTC')" "$*" >> "${STATE_DIR}/log"
}
# state_dir_to_owner — a cycle run as root leaves the cycle's own folder its checkout owner's (DGO-3124). The timer runs
# every cycle as the owner (install_timer: User=), the follow-runner and `dgo.cmd` as root. A root cycle that left
# data/follow, its state and its log root's made every later timer cycle lose its state and its log line, and with them
# the keys that keep a notice from being said twice (the HP, from 2026-12-07 to 12-09: «Permission denied» on
# state.new and log in 2–4 cycles an hour, said only in the journal). The folder, its log and what is in it go back to
# the owner, and in a folder of its own the owner's rename over a root-written state is allowed (st_set writes it 644,
# so a root umask of 077 never hides it). Nothing changes on a checkout root owns, on a dry run, or when the folder is a
# link or lies outside the checkout; a refused chown never fails the cycle. (Not `own_state`: that name is taken below,
# by whether platform.state.yaml is untracked, and in bash the later definition wins.)
state_dir_to_owner() {
  [ "$(id -u)" = 0 ] && [ "${DRY}" != 1 ] || return 0
  local o top dir
  o="$(stat -c %u:%g "${REPO_ROOT}" 2>/dev/null)" || return 0
  [ "${o%%:*}" != 0 ] || return 0
  mkdir -p "${STATE_DIR}" || return 0
  top="$(CDPATH='' cd -- "${REPO_ROOT}" 2>/dev/null && pwd -P)" && dir="$(CDPATH='' cd -- "${STATE_DIR}" 2>/dev/null && pwd -P)" \
    || return 0
  case "${dir}/" in "${top}/"?*) ;; *) return 0 ;; esac
  touch "${dir}/log" && chown -R -- "${o}" "${dir}" 2>/dev/null   # the physical folder: a link's target, never the link
  return 0
}

# lock_ready <lock file> — the cycle's lock opens for every runner of the cycle (DGO-3129). The timer runs cycles as the
# checkout's owner, the follow-runner and `dgo.cmd` as root, and flock(1) opens its file read-only (O_CREAT, 0666 minus
# the umask): a lock root made under umask 022 opens for the owner, but under a root umask of 077 a data/.locks is 700
# and a lock 600, and every later timer cycle would exit before it starts, said only in the journal. data/.locks is made
# by `dgo run` too (lib.sh's heavy_admit and others), before any cycle, so making it right here is not enough: the folder
# and the lock are made under umask 022, and a folder or lock that is there gets read (and the folder search) for every
# runner — only ever added, never taken away; a runner that may not change them (the owner, on root's) changes nothing.
# Read is all flock needs, so the lock is never writable by others. A link is never followed: a dangling one is left to
# flock as before, and neither is chmodded through. A folder that cannot be made stops the cycle (as `mkdir -p … ||
# exit 1` did); a lock that cannot be made is left to flock, as before.
lock_ready() {
  local d; d="$(dirname -- "$1")"
  ( umask 022 && mkdir -p -- "${d}" ) || return 1
  [ -L "${d}" ] || chmod a+rx -- "${d}" 2>/dev/null
  if [ ! -e "$1" ] && [ ! -L "$1" ]; then
    ( umask 022 && : >> "$1" ) 2>/dev/null
  elif [ -f "$1" ] && [ ! -L "$1" ]; then
    chmod a+r -- "$1" 2>/dev/null
  fi
  return 0
}

# ── the owner's one row in the notice centre ─────────────────────────────────────────────────────
post_notice() {   # level title body [id] — the office's one row (follow:<office>), or a row of its own (follow:<id>)
  # [title_en] [body_en] after [id]: the English twin (DGO-3313), sent only when given ("" for the id: the office's row)
  if [ -n "${DGO_FOLLOW_NOTIFY_CMD:-}" ]; then "${DGO_FOLLOW_NOTIFY_CMD}" "$@"; return; fi
  local cid
  cid="$("${REPO_ROOT}/scripts/dc" ps -q notifications 2>/dev/null | head -1)"
  [ -n "${cid}" ] || { say "the notice centre is not running here — not told: $2"; return 1; }
  python3 -c 'import json, sys
here = sys.argv.pop()
sid = "follow:" + (sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] else sys.argv[1])
n = {"source": "follow", "source_id": sid, "level": sys.argv[2],
     "title": sys.argv[3][:200], "body": sys.argv[4], "meta": {"office": sys.argv[1]}}
for i, k, cut in ((6, "title_en", 200), (7, "body_en", 2000)):   # the English twin (DGO-3313)
    if len(sys.argv) > i and sys.argv[i]:
        n[k] = sys.argv[i][:cut]
try:   # the Hebrew of the body (DGO-4762); without the file the notice goes out as it always did
    sys.path.insert(0, here); import follow_he; n = follow_he.notice(n)
except Exception: pass
n.update({k: n[k][:2000] for k in ("body", "body_en") if k in n})   # cut last: a cut sentence has no Hebrew
print(json.dumps(n, ensure_ascii=False))' "${OFFICE}" "$@" "$(npath "${REPO_ROOT}/scripts")" \
    | docker exec -i "${cid}" python3 -c 'import sys, urllib.request
r = urllib.request.Request("http://127.0.0.1:8977/api/notifications", data=sys.stdin.buffer.read(),
                           method="POST", headers={"Content-Type": "application/json"})
sys.exit(0 if urllib.request.urlopen(r, timeout=15).status in (200, 201) else 1)' >/dev/null 2>&1
}
tell() {   # title body — told once per distinct text; the row is updated, never duplicated
  # [title_en] [body_en]: the English twin (DGO-3313); the key stays the Hebrew's, so a twin never re-tells a row
  local key; key="$(printf '%s\n%s' "$1" "$2" | cksum | cut -d' ' -f1)"
  say "$1 — $2"
  [ "${DRY}" = 1 ] && return 0
  [ "$(st_get NOTICE)" = "${key}" ] && return 0
  post_notice error "$1" "$2" "" "${3:-}" "${4:-}" && st_set NOTICE "${key}"
}
all_clear() {   # close the open row, if there is one
  [ "${DRY}" = 1 ] && return 0
  [ -n "$(st_get NOTICE)" ] || return 0
  post_notice info "המשרד מעודכן שוב — ${OFFICE}" "back to normal: $1" "" "The office is up to date again — ${OFFICE}" \
    && st_set NOTICE "" TOLD_PENDING ""
}   # (a take line still waiting is old news once the office is back to normal: never said after it)

# THE SERVICES' OWN ROW (DGO-2123; the king's second reader, 2026-11-20). An alarm about services after a take — on the
# code from before it, or fallen — is no reason a take is blocked: the green commit IS in the branch, so the «current»
# path's all_clear closed the office's row while they still ran the old code (a failed rebuild, the next cycle), or in
# the very cycle that said it (folders_retry failing again). Such an alarm has a row of its own (follow:svc:<office>),
# which all_clear never touches: only a cycle that finds its cause gone closes it (svc_clear).
#
# The row holds CAUSES (SVC_CAUSES, «kind:name» each), and each closes by its own proof alone (its second reader):
#   images:<svc>     a rebuild of it that worked (svc_drop, in a take) — never stale_images' file times, which call a
#                    cache-hit image old for ever (issues/stale-images-reads-file-times-…)
#   folders:<svc>    no recreate waits for it any more (FOLDERS_PENDING)
#   fell:<svc>       fallen, or added by the take and never up (never_up): good in two cycles in a row, after the one that said it (fell → settling → gone): one reading of a
#                    service that restarts and restarts can say «running» between two crashes (the third reader)
#   unchecked:<sha>  nothing the follow runs: a later take's check reads only ITS diff, never the one that could not be
#                    read (the third reader) — a session that looked says so: `dgo follow clear services`
# A service the office no longer declares holds nothing. The row closes when no cause is left; `follow clear services`
# drops them all, and the next cycle closes it (and posts again until it could).
svc_name() { [[ "$1" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]]; }   # a service's name — never a word of a sentence
tell_svc() {   # title body kind [name…] — told once per distinct text on the services' row; its causes kept once told
  # The English twin (DGO-3313) rides in the call's own environment, the names being open-ended:
  # TWIN_TITLE="…" [TWIN_BODY="…"] tell_svc … (a prefix assignment: it ends with the call).
  local key t="$1" b="$2" kind="$3" n causes
  shift 3
  key="$(printf '%s\n%s' "${t}" "${b}" | cksum | cut -d' ' -f1)"
  say "${t} — ${b}"
  [ "${DRY}" = 1 ] && return 0
  causes="$(st_get SVC_CAUSES)"
  for n in "$@"; do
    svc_name "${n}" || continue
    [[ " ${causes} " == *" ${kind}:${n} "* ]] || causes="${causes:+${causes} }${kind}:${n}"
  done
  if [ "$(st_get SVC_NOTICE)" != "${key}" ]; then
    if ! post_notice error "${t}" "${b}" "svc:${OFFICE}" "${TWIN_TITLE:-}" "${TWIN_BODY:-}"; then
      # not told: nothing kept for it, as tell() keeps nothing — but a fallen service, which no other path tries again: its
      # cause is kept, and the next cycle's svc_clear says it (DGO-4092)
      [ "${kind}" != fell ] || st_set SVC_NOTICE "$(st_get SVC_NOTICE | grep . || echo untold)" SVC_CAUSES "${causes}"
      return 1
    fi
    st_set SVC_NOTICE "${key}" SVC_TOLD "${causes}"                # SVC_TOLD: what the row's text speaks for
  fi
  st_set SVC_CAUSES "${causes}"
}
svc_drop() {   # kind name… — causes the calling path proved gone; with no name, none (never «all of the kind»)
  [ "${DRY}" = 1 ] && return 0
  local kind="$1" c n gone out=""
  shift
  [ $# -gt 0 ] || return 0
  for c in $(st_get SVC_CAUSES); do
    gone=""
    if [ "${c%%:*}" = "${kind}" ]; then for n in "$@"; do [ "${c#*:}" != "${n}" ] || gone=1; done; fi
    [ -n "${gone}" ] || out="${out:+${out} }${c}"
  done
  st_set SVC_CAUSES "${out}"
}
svc_clear() {   # a cycle, before anything it tells: drop the causes found gone; close the row when none is left
  [ "${DRY}" = 1 ] && return 0
  [ -n "$(st_get SVC_NOTICE)" ] || return 0
  local causes c kind name out="" declared="" good="" pending
  causes="$(st_get SVC_CAUSES)"
  if [ -n "${causes}" ]; then
    # cannot tell — unreadable, or EMPTY (a model with no service is a compose that read no file: G7) — the row stays
    declared="$(model_services 2>/dev/null)" && [ -n "${declared}" ] || return 0
    good="$(services 2>/dev/null | good_names)" || return 0
    pending=" $(st_get FOLDERS_PENDING | cut -s -d' ' -f2-) "
    for c in ${causes}; do
      kind="${c%%:*}" name="${c#*:}"
      if [ "${kind}" != unchecked ]; then
        grep -qxF -- "${name}" <<<"${declared}" || continue      # retired, renamed: nothing left to wait for
        case "${kind}" in
          folders)  [[ "${pending}" == *" ${name}:"* ]] || continue ;;
          fell)     grep -qxF -- "${name}" <<<"${good}" && c="settling:${name}" ;;   # good once: once more to go
          settling) if grep -qxF -- "${name}" <<<"${good}"; then continue; else c="fell:${name}"; fi ;;
        esac
      fi
      out="${out:+${out} }${c}"
    done
    st_set SVC_CAUSES "${out}"
    if [ -n "${out}" ]; then
      # some went — here, or in a take (svc_drop) — and some stay: the row says what holds it now, not the last alarm
      # (the third reader); a cause between its two good readings is still the same cause
      [ "$(sed 's/settling:/fell:/g' <<<"${out}")" = "$(st_get SVC_TOLD | sed 's/settling:/fell:/g')" ] \
        || { post_notice error "עדיין פתוח: שירותים אחרי עדכון — ${OFFICE}" "Still open: ${out} (dgo follow status; once put right by hand: dgo follow clear services)." "svc:${OFFICE}" \
               "Still open: services after an update — ${OFFICE}" \
             && st_set SVC_TOLD "${out}"; } || true
      return 0
    fi
  fi
  post_notice info "השירותים רצים שוב על הקוד העדכני — ${OFFICE}" "back to normal: every service ${BRANCH} $(short HEAD) runs is on its code" "svc:${OFFICE}" \
    "The services run on the latest code again — ${OFFICE}" \
    && st_set SVC_NOTICE "" SVC_CAUSES "" SVC_TOLD ""
}
told_took() {   # what tgt — a good take of dgo-stable is news too (DGO-1329: «every important event», a take first
  # among them): said in a row of its own (follow:took:<office>:<sha>, the kind first so a rule can match every
  # office's), so the office's open row is never overwritten by good news; its body is the taken commit's subject
  # (the notice centre cuts it, never a byte cut inside a letter). With a row open, its «back to normal» says the take
  # instead. A take of the office's own branch is a push from elsewhere, told by whoever pushed it: not said. A line
  # that could not be posted waits in TOLD_PENDING and is said by a later cycle.
  local sha; sha="$(short "$2")"
  [ "${DRY}" = 1 ] && return 0
  if [ -n "$(st_get NOTICE)" ]; then all_clear "$1 ${sha} taken"; return 0; fi
  # …except where the own branch IS what the office follows (a client office on the public release): there a take of
  # it is the new version, and nobody else tells it (DGO-1819)
  [ "$1" = "${FOLLOW}" ] || { [ "${FOLLOW}" = "${BRANCH}" ] && [ "$1" = "origin/${FOLLOW}" ]; } || return 0
  if post_notice info "המשרד התעדכן ל־${1#origin/} ${sha}" "$(git log -1 --format=%s "$2" 2>/dev/null)" "took:${OFFICE}:${sha}" \
       "The office was updated to ${1#origin/} ${sha}"
  then say "told: took $1 ${sha}"; st_set TOLD_PENDING ""
  else say "the take of $1 ${sha} could not be told — the next cycle tells it"; st_set TOLD_PENDING "$1 $2"
  fi
}

# ── where a cycle fetches and pushes ──────────────────────────────────────────────────────────────
via_bare() {   # 0 when an office of DGO_FOLLOW_VIA carries no path of its own (it then needs DGO_FOLLOW_VIA_PATH)
  local e
  for e in ${_VIA_LIST[@]+"${_VIA_LIST[@]}"}; do case "${e}" in *:/*) ;; *) return 0 ;; esac; done
  return 1
}
via_names() {   # the offices DGO_FOLLOW_VIA names, in order, without their paths: «macbook, vps1»
  local e out=""
  for e in ${_VIA_LIST[@]+"${_VIA_LIST[@]}"}; do out="${out:+${out}, }${e%%:*}"; done
  printf '%s' "${out}"
}
git_said() {   # what git printed → its verdict in one line: its first fatal:/error: (not a warning printed before it),
  # else its last line (-a: a line git's proxy wrote in another encoding is still text), without the URL git repeats
  local line
  line="$(grep -a -m1 -E '^(fatal|error):' <<<"$1" || tail -n 1 <<<"$1")"
  sed -E "s/^fatal: unable to access '[^']*': /fatal: /" <<<"${line}"
}
# here_url <path> — the address of THIS office's own git app for this cycle (DGO-3131). Inside the office's network (the
# follow-runner) the service's name answers, `git:8978`. On the host (dgo-follow.timer, User=) that name resolves to
# nothing, and every timer cycle ended «Could not resolve host: git» (the HP: 40 in 24 h until 2026-12-09, said only in
# the journal while the cycle's log was root's, DGO-3124). There the address is the one the engine gives the git
# service's running container of this office's compose project (office_project), on its network. With neither, the
# name is kept, and the probe after it says why.
here_url() {
  local id="" ip=""
  if ! getent hosts git >/dev/null 2>&1; then
    id="$(docker ps -q --filter "label=com.docker.compose.project=$(office_project)" \
            --filter label=com.docker.compose.service=git --filter status=running 2>/dev/null | head -n 1)"
    [ -z "${id}" ] || ip="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}' "${id}" \
                             2>/dev/null | awk '{print $1}')"
  fi
  printf 'http://%s:8978%s' "${ip:-git}" "$1"
}

resolve_src() {   # SRC = origin, or the first git app of DGO_FOLLOW_VIA that ANSWERS now, in order; fails, said
  SRC=origin; VIA_USED=""; VIA_WHY=""; HERE_PATH=""
  [ -n "${VIA}" ] || return 0
  local entry office path port url err rc probe="${VIA_PROBE}" cap="" why line   # VIA_PROBE: checked where it is read
  # git's low-speed bound stops a door that accepts and goes silent; timeout(1) also bounds a connect to an address that
  # never replies and a name that never resolves, which no git setting does (where there is no timeout, git's bound alone)
  command -v timeout >/dev/null 2>&1 && cap="timeout -k 5 $((probe + 10))"
  for entry in ${_VIA_LIST[@]+"${_VIA_LIST[@]}"}; do
    office="${entry%%:*}"
    case "${entry}" in *:/*) path="/${entry#*:/}" ;; *) path="${VIA_PATH}" ;; esac   # office:/path, or the shared one
    [ -n "${path}" ] || continue      # never here: the cycle blocks on a missing path before it asks (via_bare)
    if [ "${office}" = here ]; then
      # THIS office's own git app — no link, no other machine (DGO-2623: the HP's since 2026-11-27, the owner: «שה-HP
      # יוכל להיות המרכז העבודה … לא דרך מכשיר אחר»). Its service answers on the office's own network, where the
      # follow-runner runs (measured: ls-remote of dgo-stable through git:8978 from follow-runner-hp).
      port=8978; url="$(here_url "${path}")"; HERE_PATH="${path}"
    else
    # the DOOR the link publishes for it (registry.link_port), which is what `dgo remote` itself calls — not the app's
    # own port, which only the serving office's network answers on (that one is only the last resort, for a record the
    # compiler has not rendered yet: then the probe below fails, and the next office is asked)
    port="$("${DGO_FOLLOW_BBOX:-$(office_cmd)}" remote "${office}" git-accounts --json 2>/dev/null \
            | python3 -c 'import json, sys
d = json.load(sys.stdin)
print(int((d.get("registry") or {}).get("link_port") or d["app"]["port"]))' 2>/dev/null)" || port=""
    if [ -z "${port}" ]; then
      say "${office}'s git app (DGO_FOLLOW_VIA) is not published to this office"
      VIA_WHY="${VIA_WHY:+${VIA_WHY}; }${office}: not published"; continue
    fi
    url="http://git-accounts.${office}:${port}${path}"
    fi
    # it must ANSWER, with the branch this office follows (exit 2, the branch absent, is no answer either: the fetch would
    # fail the same). What git said is kept — on this line and in the cycle's own (LAST_DETAIL, data/follow/log) — so
    # the root is named: a 502, a timeout (124), a wrong path.
    # -C explicitly: timeout(1) runs the git BINARY, not the git() function above, and from this cycle's own directory
    # the checkout's config (its insteadOf, its remotes) would not be read
    err="$( { ${cap} git -C "${REPO_ROOT}" -c http.lowSpeedLimit=1 -c "http.lowSpeedTime=${probe}" \
                ls-remote -q --exit-code "${url}" "refs/heads/${FOLLOW}" >/dev/null; } 2>&1 )"; rc=$?
    if [ "${rc}" != 0 ]; then
      # git's own verdict (git_said). Without the URL git repeats — it is on the line above — so the cause fits
      # («… returned error: 502»), and cut by characters, not bytes: the git proxy's errors are Hebrew
      line="$(git_said "${err}")"
      why="exit ${rc}${line:+: ${line:0:120}}"
      say "${office}'s git app, at its door :${port}, does not answer (${why})"
      VIA_WHY="${VIA_WHY:+${VIA_WHY}; }${office}: ${why}"; continue
    fi
    say "through the git app of ${office}, at its door :${port}"
    SRC="${url}"; VIA_USED="${office}"
    return 0
  done
  return 1
}
push_branch() {   # sha → DGO_BRANCH where this cycle fetched from (never forced); origin/DGO_BRANCH then says so, as a
  # push to a NAMED remote would have set it — recover() reads it to tell "pushed" from "never verified". Nothing to
  # push when origin's branch, as this cycle fetched it, already IS that commit (a take of the office's own branch is a
  # fast-forward to it): an office with no right to push — a client office on the public release — would otherwise be
  # refused every cycle and told so every cycle (DGO-1819).
  NO_BRANCH="" NO_PUSH=""
  [ "$(git rev-parse -q --verify "refs/remotes/origin/${BRANCH}")" = "$1" ] && return 0
  # …nor when origin's branch already CONTAINS it: a session pushed HEAD on top of a verified take before its pending push
  # ran (the HP pushes its branch all day), and pushing the older merge would be refused as a non-fast-forward every
  # cycle, its row never cleared (the second reader of DGO-2145)
  git merge-base --is-ancestor "$1" "refs/remotes/origin/${BRANCH}" 2>/dev/null && return 0
  # …nor ever where the office follows its OWN branch (a main that follows the public main): what is here and not there is
  # this office's own (a release taken in part, release_build), and the public release takes no push (DGO-3510 step 5b)
  if [ "${FOLLOW}" = "${BRANCH}" ]; then NO_PUSH=1; return 0; fi
  # «here» on the host is an address, and a take that recreated the git app gave it a new one: asked again (DGO-3131)
  [ "${VIA_USED}" != here ] || SRC="$(here_url "${HERE_PATH}")"
  # …nor when origin has no such branch: a client office on a branch of its own (office/examplen) that follows the public
  # release, whose origin IS that release — it holds no office/examplen and takes no push. A take never makes a branch on
  # the remote (the branch rule, AGENTS.md); the push was refused every cycle and its row never closed (DGO-3540).
  # Origin's own answer decides (ls-remote's exit 2: no such ref), never a tracking ref a failed fetch left unmade.
  if ! git rev-parse -q --verify "refs/remotes/origin/${BRANCH}" >/dev/null; then
    local rc=0; git ls-remote --exit-code "${SRC}" "refs/heads/${BRANCH}" >/dev/null 2>&1 || rc=$?
    [ "${rc}" != 2 ] || { NO_BRANCH=1; return 0; }
  fi
  git push -q "${SRC}" "$1:refs/heads/${BRANCH}" 2>/dev/null || return 1
  git update-ref "refs/remotes/origin/${BRANCH}" "$1"
}

deliver_own() {   # the office's own commits to origin's DGO_BRANCH, at most once in DGO_FOLLOW_DELIVER_H hours (DGO-4146)
  # A take was the only thing that pushed: while the line stood, nothing left the office — and the line itself waits for
  # the office's commits (hp-dgo, 2026-12-28…30: over 300 of them, and no CI run on any). An office that declares the
  # hours delivers by itself; without them, or with no whole number above 0, a cycle only says what origin lacks. Hours
  # and not every cycle, because each push asks the machine's one runner for a go-test. A hold ends the cycle before
  # this; push_branch never forces, and pushes nothing for an office that follows its own branch or has none on origin.
  # The commit is read once: what a session adds while it is being pushed waits for the next time. Sets `delivered`.
  local h tip now last
  h="$(read_env_value DGO_FOLLOW_DELIVER_H)"
  case "${h}" in '' | *[!0-9]* | ????*) return 0 ;; esac
  h=$(( 10#${h} )); [ "${h}" -gt 0 ] || return 0
  tip="$(git rev-parse -q --verify "refs/heads/${BRANCH}")" || return 0
  git rev-parse -q --verify "refs/remotes/origin/${BRANCH}" >/dev/null || return 0
  [ "$(git rev-list --count "origin/${BRANCH}..${tip}" 2>/dev/null || echo 0)" -gt 0 ] || return 0
  now="$(date +%s)"; last="$(st_get DELIVERED_AT)"; case "${last}" in *[!0-9]*) last="" ;; esac
  [ -z "${last}" ] || [ "${last}" -gt "${now}" ] || [ $(( now - last )) -ge $(( h * 3600 )) ] || return 0
  if push_branch "${tip}"; then
    if [ "$(git rev-parse -q --verify "refs/remotes/origin/${BRANCH}")" = "${tip}" ]; then
      st_set DELIVERED_AT "${now}"; delivered="; the office's own commits delivered, to $(short "${tip}")"
    fi
  else
    delivered="; the push of the office's own commits was refused — the next cycle tries again"
  fi
}

# ── the gates ─────────────────────────────────────────────────────────────────────────────────────
app_runs() {   # → a git app's /listRuns JSON for DGO_FOLLOW, when this cycle's source IS one; fails otherwise
  # The source is SRC — origin, or the office of DGO_FOLLOW_VIA it fetches through (the Dell reads the HP's app) — as
  # `http(s)://<app>/git/gh/<account>/<owner>/<repo>.git`, the way every office of the herd clones (DGO-3101)
  if [ -n "${DGO_FOLLOW_APP_CMD:-}" ]; then "${DGO_FOLLOW_APP_CMD}"; return; fi
  local url="${SRC:-origin}" base acct slug
  case "${url}" in http://*|https://*) ;; *) url="$(git remote get-url "${url}" 2>/dev/null)" || return 1 ;; esac
  [[ "${url}" =~ ^(https?://[^/]+)/git/gh/([^/]+)/(.+)$ ]] || return 1
  base="${BASH_REMATCH[1]}" acct="${BASH_REMATCH[2]}" slug="${BASH_REMATCH[3]%.git}"
  printf '{"account":"%s","repo":"%s","branch":"%s","limit":100,"workflow":"%s"}' "${acct}" "${slug}" "${FOLLOW}" "${GATES}" \
    | curl -sf --connect-timeout 5 --max-time 30 -H 'Content-Type: application/json' --data-binary @- "${base}/listRuns"
}
gh_api() {   # <path under repos/<owner>/<repo>/> → GitHub's JSON for it, with the checkout's own git credential; fails
  # when origin is not on GitHub or the call does not answer (5 s to connect: a host whose packets to GitHub are dropped
  # loses seconds, not a minute, per call). Never print the URL: it may carry a credential.
  if [ -n "${DGO_FOLLOW_GH_CMD:-}" ]; then "${DGO_FOLLOW_GH_CMD}" "$1"; return; fi
  local url slug tok
  url="$(git remote get-url origin 2>/dev/null)" || return 1
  case "${url}" in *github.com[:/]*) ;; *) return 1 ;; esac
  slug="$(printf '%s' "${url}" | sed -E 's#\.git$##; s#^.*github\.com[:/]##')"
  tok="$(printf 'protocol=https\nhost=github.com\n\n' | git credential fill 2>/dev/null | sed -n 's/^password=//p')"
  { [ -z "${tok}" ] || printf 'header = "Authorization: Bearer %s"\n' "${tok}"; } \
    | curl -sf --connect-timeout 5 --max-time 30 -K - -H 'Accept: application/vnd.github+json' "https://api.github.com/repos/${slug}/$1"
}
release_shas() {   # the commits of origin/DGO_FOLLOW's first parents that a release tag vX.Y.Z names, one per line
  # --prune: a tag withdrawn on the remote is no release here either; a fetch that fails reads none (not the last ones)
  git fetch -q --prune "${SRC}" "+refs/tags/v*:refs/follow/tags/v*" 2>/dev/null || return 0
  local fp name obj peeled
  fp="$(git rev-list --first-parent "origin/${FOLLOW}" 2>/dev/null)" || return 0
  git for-each-ref --format='%(refname:strip=3) %(objectname) %(*objectname)' 'refs/follow/tags/v*' 2>/dev/null \
    | while read -r name obj peeled; do
        [[ "${name}" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] || continue      # v0.4.0-rc.1 is no release
        grep -qx "${peeled:-${obj}}" <<<"${fp}" && printf '%s\n' "${peeled:-${obj}}"
      done
}
green_shas() {   # the commits of DGO_FOLLOW whose ${GATES} run succeeded, one per line; fails when none can be read
  if [ -n "${DGO_FOLLOW_GREEN_CMD:-}" ]; then "${DGO_FOLLOW_GREEN_CMD}"; return; fi
  local ref="" api="" going="" id sha
  # Every green run, where the checkout can read GitHub's API.
  api="$(gh_api "actions/workflows/${GATES}/runs?branch=${FOLLOW}&status=success&per_page=100" \
    | python3 -c 'import json, sys
for r in json.load(sys.stdin).get("workflow_runs", []):
    print(r["head_sha"])' 2>/dev/null)" || api=""
  # …and a run still IN PROGRESS whose verdict is in: its `green` job succeeded (the gates and the carrier passed and
  # refs/green moved), and what is left — re-ask, continue-on-error — cannot change it. re-ask waits for the one runner
  # behind the very runs it asks again, and until it ends the run is not «success»: batch 88 was green, refs/green had
  # moved, and every office that reads the API kept the version before (DGO-2123, measured 2026-11-20 on vps1).
  going="$(gh_api "actions/workflows/${GATES}/runs?branch=${FOLLOW}&per_page=20" | python3 -c 'import json, sys
for r in json.load(sys.stdin).get("workflow_runs", []):
    if r.get("status") != "completed":
        print(r["id"], r["head_sha"])' 2>/dev/null)" || going=""
  while read -r id sha; do
    [ -n "${id}" ] || continue
    gh_api "actions/runs/${id}/jobs?filter=latest&per_page=100" | python3 -c 'import json, sys
sys.exit(0 if any(j.get("name") == "green" and j.get("conclusion") == "success"
                  for j in json.load(sys.stdin).get("jobs", [])) else 1)' 2>/dev/null \
      && api="${api:+${api}$'\n'}${sha}"
  done <<EOF
${going}
EOF
  # each answer opens with «#src <what was read>» (DGO-3101: a «none green» names its source, never only a NO)
  [ -z "${api}" ] || { printf '#src %s\n%s\n' "GitHub's API" "${api}"; return 0; }
  # …or through the office's own git app, when origin IS that app (DGO-3101): gh_api reads only a github.com origin,
  # so an office whose origin is its app read refs/green alone — and refs/green sat off the line from 2026-12-05 to
  # 12-09, so every cycle said «none green» while the line's gates were green. The app's /listRuns names each run's
  # workflow FILE and its whole commit.
  local app
  app="$(app_runs | GATES="${GATES}" python3 -c 'import json, os, sys
g = os.environ["GATES"]
for r in (json.load(sys.stdin).get("data") or {}).get("runs", []):
    if str(r.get("path", "")).endswith("/" + g) and r.get("conclusion") == "success" and r.get("head_sha"):
        print(r["head_sha"])' 2>/dev/null)" || app=""
  # Where the API cannot be read: gates-hosted's own record as git data (its green job moves refs/green/<branch> to
  # each green commit), from wherever this cycle fetches. Only then — a ref is a weaker word than the API: refs/green
  # cannot be protected the way a branch is, and anyone who may push to the repository may move it.
  if git fetch -q "${SRC}" "+refs/green/${FOLLOW}:refs/follow/green/${FOLLOW}" 2>/dev/null; then
    ref="$(git rev-parse -q --verify "refs/follow/green/${FOLLOW}^{commit}")" || ref=""
  fi
  # The app lists COMPLETED runs only; refs/green moves at a run's green job, before its re-ask ends (DGO-2123) — so
  # beside the app's answer refs/green is read too, never instead of it (the second reader): the newest of either.
  if [ -n "${app}" ]; then
    printf '#src %s\n%s\n%s\n' "the office's git app (/listRuns)${ref:+ and refs/green/${FOLLOW} = $(short "${ref}")}" "${app}" "${ref}"
    return 0
  fi
  # …and last, a RELEASE (DGO-2784): the public repository receives only released versions — each cut after its gates,
  # step 3's own premise — and runs no gates of its own, so neither the API nor refs/green has anything there. A client
  # on its own office/<name> branch that follows public main then followed nothing (4 of 5 clients, measured 2026-12-12).
  # A release tag vX.Y.Z (never a pre-release, never another family such as android-*) on origin/DGO_FOLLOW's first
  # parents is its green. Read only when no green record exists at all, and only where the followed branch is the public
  # release's `main` (.env.ex): on the line a tag is no proof of its gates, and an API that blinks while refs/green cannot
  # be fetched must not make one green (the second reader).
  if [ -z "${ref}" ] && [ "${FOLLOW}" = main ]; then
    local tags
    tags="$(release_shas)"
    if [ -n "${tags}" ]; then
      printf '#src %s\n%s\n' "the release tags on ${FOLLOW} (no gates run there)" "${tags}"
      return 0
    fi
  fi
  [ -n "${ref}" ] || { say "neither GitHub's API, refs/green/${FOLLOW} nor a release tag on ${FOLLOW} could be read — no gates" >&2; return 1; }
  local where="refs/green/${FOLLOW} = $(short "${ref}")"
  git merge-base --is-ancestor "${ref}" "origin/${FOLLOW}" 2>/dev/null || where="${where}, which is not on ${FOLLOW}"
  printf '#src %s\n%s\n' "${where}" "${ref}"
}
line_wait() {   # [runners|runners-required] — the ${GATES} runs of DGO_FOLLOW with a job no runner has taken yet, one line
  # of fields split by | (an empty one stays empty): "<minutes the oldest job waited>|<how many runs>|<the oldest's
  # commit>|<since, UTC>|<the runners, when NONE is online, comma-separated; «none registered» when the list is empty>".
  # No line when none waits — unless `runners` is asked, then "0|0|||<runners>": a row that is open closes only once no
  # runner is listed offline. Fails when GitHub's API cannot be read, and with `runners-required` (the open row named
  # runners) also when the runners cannot be listed this time: one failed lookup must not read as «a runner is back». A
  # run is read by its JOBS: one in progress may wait too (decide done, gates queued behind the one runner), and a re-run
  # keeps its run's first created_at but its jobs are new. Runners are listed only where the credential may (an admin's),
  # and only when none is online: an old registration left offline beside a working runner is no outage.
  if [ -n "${DGO_FOLLOW_LINE_CMD:-}" ]; then "${DGO_FOLLOW_LINE_CMD}" "$@"; return; fi
  local runs id sha j waits="" q="0|0||" off
  runs="$(gh_api "actions/workflows/${GATES}/runs?branch=${FOLLOW}&per_page=100" | python3 -c 'import json, sys
for r in json.load(sys.stdin)["workflow_runs"]:
    if r["status"] != "completed":
        print(r["id"], r["head_sha"])' 2>/dev/null)" || return 1
  while read -r id sha; do
    [ -n "${id}" ] || continue
    j="$(gh_api "actions/runs/${id}/jobs?filter=latest&per_page=100" | python3 -c 'import json, sys
q = [j["created_at"] for j in json.load(sys.stdin)["jobs"] if j["status"] == "queued"]
if q:
    print(min(q))' 2>/dev/null)" || return 1
    [ -z "${j}" ] || waits="${waits}${j} ${sha}"$'\n'
  done <<<"${runs}"
  [ -n "${waits}" ] || [ -n "${1:-}" ] || return 0
  if [ -n "${waits}" ]; then
    q="$(printf '%s' "${waits}" | python3 -c 'import datetime, sys, time
w = sorted(l.split() for l in sys.stdin if l.strip())
t = datetime.datetime.strptime(w[0][0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
print("%d|%d|%s|%s" % ((time.time() - t.timestamp()) // 60, len(w), w[0][1], t.strftime("%Y-%m-%d %H:%M")))')" || return 1
  fi
  off="$(gh_api "actions/runners" 2>/dev/null | python3 -c 'import json, sys
r = json.load(sys.stdin)["runners"]
if not r:
    print("none registered")
elif not any(x.get("status") == "online" for x in r):
    print(",".join(x["name"].replace("|", "/") for x in r))' 2>/dev/null)" \
    || { [ "${1:-}" != runners-required ] || return 1; off=""; }
  printf '%s|%s\n' "${q}" "${off}"
}
line_waits() {   # the line itself: a gates job of DGO_FOLLOW queued over LINE_WAIT_MIN for a runner is told, in a row of its
  # own (follow:line:<office>), and closed («back to normal», same row) once none waits that long. On 2026-11-13–15
  # batches 66–68 waited 37 h and more behind the Dell's one runner, offline, and only a coordinator's notes said so
  # (DGO-1895). It rings (error) when a runner is listed offline, or after 3 × LINE_WAIT_MIN — longer than a busy
  # runner's drain (gates-hosted.yml: up to ~2 h behind a mac-dgo proof); before that, a wait behind a runner that may
  # only be busy is shown, not rung (warning), and told again once if it turns into a ring. It closes only once no job
  # waits that long AND no runner is listed offline: GitHub ends a job after 24 h in the queue, and a re-ask job then
  # queues fresh, so «none waits» alone would close it while the runner is still off. Where the API cannot be read (an
  # office fetching through another's git app), nothing is said or closed: a row told stays until a cycle reads it.
  local w mins n sha since off told level title mode="" title_en=""   # title_en: the English twin (DGO-3313)
  told="$(st_get LINE_TOLD)"   # "<level>[-off] <commit>": -off when the row named runners offline
  case "${told}" in *-off\ *) mode=runners-required ;; ?*) mode=runners ;; esac
  w="$(line_wait "${mode}")" || return 0
  IFS='|' read -r mins n sha since off <<<"${w}"
  case "${mins}" in ''|*[!0-9]*) mins=0 ;; esac   # none waits — or a field that is no number, never read as a wait
  if [ "${mins}" -lt "${LINE_WAIT_MIN}" ]; then
    [ -n "${told}" ] && [ -z "${off}" ] || return 0
    post_notice info "קו השחרור זז שוב — ${OFFICE}" "No ${GATES} job of ${FOLLOW} has waited for a runner longer than ${LINE_WAIT_MIN} min any more." "line:${OFFICE}" \
      "The release line moves again — ${OFFICE}" \
      && st_set LINE_TOLD ""
    return 0
  fi
  level=warning; title="קו השחרור ממתין לשרת בדיקות — ${OFFICE}"
  title_en="The release line is waiting for a test server — ${OFFICE}"
  [ -z "${off}" ] || title="קו השחרור עומד: שרת הבדיקות כבוי (${off}) — ${OFFICE}"
  [ -z "${off}" ] || title_en="The release line is stuck: the test server is off (${off}) — ${OFFICE}"
  if [ -n "${off}" ] || [ "${mins}" -ge $((LINE_WAIT_MIN * 3)) ]; then level=error; fi
  case "${told}" in error*) return 0 ;; warning*) [ "${level}" = error ] || return 0 ;; esac
  post_notice "${level}" "${title}" "${n} ${GATES} run(s) of ${FOLLOW} have a job waiting for a runner, the oldest ($(short "${sha}")) since ${since} UTC${off:+; offline: ${off}}. Until a runner takes them, no office can take anything newer than ${FOLLOW}'s last green commit." "line:${OFFICE}" \
    "${title_en}" \
    && st_set LINE_TOLD "${level}${off:+-off} ${sha}"
}

# ── health: "<service> <state> <health>" for every service; fails when they cannot be read ─────────
services() {
  local out
  if [ -n "${DGO_FOLLOW_HEALTH_CMD:-}" ]; then out="$("${DGO_FOLLOW_HEALTH_CMD}")" || return 1
  else
    out="$("${REPO_ROOT}/scripts/dc" ps -a --format '{{.Service}}|{{.State}}|{{.Health}}|{{.ExitCode}}' 2>/dev/null)" || return 1
    out="$(printf '%s\n' "${out}" | awk -F'|' 'NF >= 2 {s = $2; if (s == "exited" && $4 == "0") s = "done"   # a one-shot that finished
                                                         print $1, s, ($3 == "" ? "-" : $3)}' | sort -u)"
  fi
  out="$(printf '%s\n' "${out}" | sed '/^$/d')"
  [ -n "${out}" ] || return 1          # zero services is a compile that resolved nothing (gate G7's shape), not health
  printf '%s\n' "${out}"
}
good_names() { awk '($2 == "running" && $3 != "unhealthy" && $3 != "starting") || $2 == "done" {print $1}'; }
settle() {   # the services, once none is still starting (or SETTLE ran out); fails when they cannot be read
  local waited=0 out
  while :; do
    out="$(services)" || return 1
    printf '%s\n' "${out}" | awk '$3 == "starting" {f = 1} END {exit !f}' && [ "${waited}" -lt "${SETTLE}" ] || break
    sleep 15; waited=$((waited + 15))
  done
  printf '%s\n' "${out}"
}
model_services() {   # the services the compiled model now declares (after `dgo run` compiled it); fails when unreadable
  if [ -n "${DGO_FOLLOW_MODEL_CMD:-}" ]; then "${DGO_FOLLOW_MODEL_CMD}"; return; fi
  "${REPO_ROOT}/scripts/dc" config --services 2>/dev/null
}
names_gone() {   # <prev> <merged> <the apps declared on> → 0, naming each app that uses what this take removed
  # An office's own app mounted `bina_ds_home`, which v0.4.6 calls azaria_home: the merge met no conflict, every compose
  # call of the take failed, and the office was back 50 minutes later (Examplen, 2026-12-28, DGO-4626). So a volume, network,
  # config, secret or service that some app's compose declared at <prev> and none declares at <merged>, while an app that
  # is on still uses it. Read from the two commits alone: nothing is compiled or written, and any other fault is the
  # run's to meet. A file that cannot be read is no answer (1), as a python with no yaml.
  python3 - "$@" "$(npath "${REPO_ROOT}")" <<'PY' 2>/dev/null
import re, subprocess, sys
import yaml
KINDS = ("volumes", "networks", "configs", "secrets", "services")
class Compose(getattr(yaml, "CSafeLoader", yaml.SafeLoader)): pass    # libyaml's: 2 s for the 101 files, not 150
Compose.add_multi_constructor("!", lambda loader, tag, node: None)      # compose's own !reset and !override
def git(*a, **k): return subprocess.run(["git", *a], capture_output=True, check=True, cwd=sys.argv[4], **k).stdout
def composes(rev):
    rows = [r.split("\t", 1) for r in git("ls-tree", "-r", "-z", rev, "apps", "platform-base").decode("utf-8").split("\0") if r]
    ids = {p.split("/")[1]: head.split()[2] for head, p in rows
           if re.fullmatch(r"(apps|platform-base)/[^/]+/docker-compose\.yml", p)}
    raw, at, out = git("cat-file", "--batch", input="".join(i + "\n" for i in ids.values()).encode()), 0, {}
    for app in ids:                                                     # «<id> blob <size>\n<the file>\n», in the order asked
        end = raw.index(b"\n", at); size = int(raw[at:end].split()[2])
        out[app] = yaml.load(raw[end + 1:end + 1 + size].decode("utf-8"), Compose) or {}
        at = end + size + 2
    return out
def declared(files): return {(k, n) for doc in files.values() for k in KINDS for n in doc.get(k) or {}}
def uses(service):
    for m in service.get("volumes") or []:
        if isinstance(m, dict): yield "volumes", m.get("source")
        elif ":" in str(m): yield "volumes", str(m).split(":")[0]       # a host's path is a name no app ever declared
    for n in service.get("networks") or []: yield "networks", n
    for k in ("configs", "secrets"):
        for c in service.get(k) or []: yield k, c.get("source") if isinstance(c, dict) else c
    needs = service.get("depends_on") or []
    for n in needs:
        if not (isinstance(needs, dict) and (needs[n] or {}).get("required") is False): yield "services", n
after, on = composes(sys.argv[2]), set(sys.argv[3].split())
gone = declared(composes(sys.argv[1])) - declared(after)
said = sorted({f"{app} uses the {k[:-1]} {n}" for app, doc in after.items() if app in on
               for s in (doc.get("services") or {}).values() for k, n in uses(s or {}) if (k, n) in gone})
print(", ".join(said))
sys.exit(0 if said else 1)
PY
}
retired() {   # service — did THIS take retire it on purpose? (TAKE_PREV/TAKE_MERGED/TAKE_APPS_MOVED, set by take)
  # Only when the take's own diff removes its key from a compose file, or the office's own branch changed which apps it
  # declares. A service that merely dropped out of the compiled model (an app.json that stopped resolving) is not.
  [ -n "${TAKE_PREV:-}" ] && [ -n "${TAKE_MERGED:-}" ] || return 1
  [ "${TAKE_APPS_MOVED:-0}" = 1 ] && return 0
  # a here-string, never `git diff | grep -q`: under pipefail the grep that leaves early fails the diff (SIGPIPE)
  grep -qE "^-  ${1//./\\.}:[[:space:]]*(#.*)?\$" <<<"$(git diff -U0 "${TAKE_PREV}" "${TAKE_MERGED}" -- \
    ':(glob)**/docker-compose*.yml' ':(glob)**/compose*.yml')"
}
model_deps() {   # "<service> <dependency>" for every depends_on edge of the compiled model; empty when unreadable
  if [ -n "${DGO_FOLLOW_DEPS_CMD:-}" ]; then "${DGO_FOLLOW_DEPS_CMD}"; return; fi
  "${REPO_ROOT}/scripts/dc" config --format json 2>/dev/null | python3 -c 'import json, sys
for n, s in (json.load(sys.stdin).get("services") or {}).items():
    for d in (s.get("depends_on") or {}):
        print(n, d)' 2>/dev/null
}
leaning() {   # before after → "<service> <dependency>" for each service good before that leans (depends_on, transitively,
  # through services present before) on one that was NOT good before AND is not good after either.
  # Their «good» was not the office working: the Dell's n8n-task-runners and worker runners ran healthy beside an n8n
  # that had exited and an n8n-postgres in a 12-hour livelock (2026-11-11), exited within seconds of the take's
  # recreate, and the take was rolled back for three services nothing it changed had broken. A dependency the take
  # put right (good after) spares nothing — then a dependent's fall is the take's; so does one absent or a finished
  # one-shot before. When the model's edges cannot be read, none is spared. The edges are the model AFTER the take:
  # a take that adds a depends_on onto an already-bad service spares its dependent — named, never silent (lost()).
  local deps; deps="$(model_deps)" || deps=""
  [ -n "${deps}" ] || return 0
  python3 -c 'import sys
def health(text):
    good, seen = set(), set()
    for ln in text.splitlines():
        p = ln.split()
        if len(p) < 3:
            continue
        seen.add(p[0])
        if (p[1] == "running" and p[2] not in ("unhealthy", "starting")) or p[1] == "done":
            good.add(p[0])
    return good, seen
good, seen = health(sys.argv[1])
good_after, _ = health(sys.argv[2])
bad = (seen - good) - good_after             # not good before, and not put right by the take
edges = {}
for ln in sys.argv[3].splitlines():
    p = ln.split()
    if len(p) == 2:
        edges.setdefault(p[0], set()).add(p[1])
def leans(n, path):                          # the bad dependency it leans on, or None
    for d in sorted(edges.get(n, ())):
        if d in bad:
            return d
        if d in seen and d not in good_after and d not in path:   # through what ran here before and is not good now
            hit = leans(d, path | {d})
            if hit:
                return hit
    return None
for n in sorted(good):
    hit = leans(n, {n})
    if hit:
        print(n, hit)' "$1" "$2" "${deps}"
}
lost() {   # before after → every service that was good before and is not good now ("<name> gone" when it vanished)
  # A service gone from the running office AND from the compiled model, that the take itself retired, is a release.
  # When the model cannot be read, every vanished service counts. A service PRESENT after but not good, that was good
  # before only by leaning on one that is bad before and after (leaning), is not the take's to answer for — and is
  # said, on stderr, so the cycle's log names it. A service that VANISHED is judged as ever: a dead dependency leaves
  # its dependent created or exited, never gone.
  local n line model spared="" by off_pairs="" sw_off="" app
  model="$(model_services)" || model=""
  [ "${LOST_SPARE:-1}" = 0 ] || spared="$(leaning "$1" "$2")" || spared=""
  # OFF BY THE OWNER'S WORD (above the take): asked only when something good before is not good now, and only of a model
  # that can be read. It is spared in a rollback's report too, whatever LOST_SPARE says: «still not healthy» over an app
  # its owner switched off would be false.
  # (outside a take, recover's or a retry's, neither SWITCHED nor MODEL_START is set, so nothing can be spared: not asked)
  if [ -n "${model}" ] && [ -n "${SWITCHED:-}${MODEL_START:-}" ] \
     && [ -n "$(comm -23 <(good_names <<<"$1" | sort) <(good_names <<<"$2" | sort))" ]; then
    off_pairs="$(declared_off_services || true)"
    sw_off="$(awk '$2 == "off" {print $1}' <<<"${SWITCHED:-}")"
  fi
  printf '%s\n' "$1" | good_names | while read -r n; do
    line="$(printf '%s\n' "$2" | awk -v n="${n}" '$1 == n')"
    grep -qxF -- "${n}" <<<"$(good_names <<<"${line}")" && continue   # good now: nothing lost
    # …and switched by the OWNER, never by the take: switched off while the take ran, or already out of the compiled model
    # when it began (its render done, its containers still stopping). An app the state named off all along, which the
    # take's own change dropped from the model (a required provider: resolve()), is the take's (the third reading).
    app="$(awk -v n="${n}" '$2 == n {print $1; exit}' <<<"${off_pairs}")"
    if [ -n "${app}" ] && ! grep -qxF -- "${n}" <<<"${model}" \
       && { grep -qxF -- "${app}" <<<"${sw_off}" \
            || { [ -n "${MODEL_START:-}" ] && ! grep -qxF -- "${n}" <<<"${MODEL_START}"; }; }; then
      say "${n} — its app ${app} is declared off and the compiled model no longer declares it: not the take's to answer for" >&2
      logline "spared: ${n} — its app ${app} is declared off, and the compiled model no longer declares it"
      continue
    fi
    if [ -z "${line}" ]; then
      [ -n "${model}" ] && ! grep -qxF -- "${n}" <<<"${model}" && retired "${n}" && continue
      echo "${n} gone"
    elif ! grep -qxF -- "${n}" <<<"$(good_names <<<"${line}")"; then
      by="$(awk -v n="${n}" '$1 == n {print $2; exit}' <<<"${spared}")"
      if [ -n "${by}" ]; then
        say "${line} — not the take's: it leaned on ${by}, which was not good before and is not now" >&2
        logline "spared: ${line} — leaned on ${by}, not good before and not now"   # the file every notice points at
        continue
      fi
      echo "${line}"
    fi
  done
}
# WHAT THE TAKE ADDED AND NEVER CAME UP (DGO-4092). lost() judges only what ran before, so a service that came WITH the
# take was judged by nobody: on 2026-12-23 three offices took 0.4.5, their azaria was created and never started («port
# is already allocated»), and each cycle said «healthy» while the office's agent answered no one for two hours. Such a
# service is no reason to go back — what worked before still works, and the version may be right where the machine is
# not — but it is named, with the engine's own reason, and the take is not called healthy.
never_up() {   # before after → "<service> <state> <health>" for each service that was not there before and is not good now
  # …and "<service> missing -" for one the take brought into the model and that has no container at all: an image that
  # could not be built or fetched leaves nothing for `ps -a` to list. (MODEL_START: the model before the take; not set in
  # recover, which then judges what has a container.)
  local n line model=""
  [ -z "${MODEL_START:-}" ] || model="$(comm -13 <(sort -u <<<"${MODEL_START}") <(model_services | sort -u))" || model=""
  comm -13 <(awk 'NF {print $1}' <<<"$1" | sort -u) <(awk 'NF {print $1}' <<<"$2"$'\n'"${model}" | sort -u) | while read -r n; do
    line="$(awk -v n="${n}" '$1 == n' <<<"$2")"
    [ -n "$(good_names <<<"${line}")" ] || echo "${line:-${n} missing -}"
  done
}
why_down() {   # service → why the engine says it is not running, in one line; empty when it says nothing
  if [ -n "${DGO_FOLLOW_WHY_CMD:-}" ]; then "${DGO_FOLLOW_WHY_CMD}" "$1"; return; fi
  local id
  id="$("${REPO_ROOT}/scripts/dc" ps -a -q "$1" 2>/dev/null | sed -n 1p)" || return 0
  [ -n "${id}" ] || return 0
  docker inspect -f '{{if .State.Error}}{{.State.Error}}{{else if .State.ExitCode}}exit code {{.State.ExitCode}}{{end}}' \
    "${id}" 2>/dev/null | tr '\n|' '  ' | sed 's/ *$//'   # (never a byte cut: post_notice trims by the letter)
}
ADDED_DOWN=""
added_down() {   # before now what target [what else fell] → 1 when something the take added is not up: its names in
  # ADDED_DOWN, and said on the services' row. An app the owner switched on while the take ran is his, not the
  # version's: the take's line names the switch (SWITCHED).
  local svc state health why down="" his=""
  ADDED_DOWN=""
  # shellcheck disable=SC2046 — the apps, one word each
  [[ "${SWITCHED:-}" != *" on"* ]] || his="$(app_services $(awk '$2 == "on" {print $1}' <<<"${SWITCHED}") | awk '{print $2}')"
  while read -r svc state health; do
    [ -n "${svc}" ] && ! grep -qxF -- "${svc}" <<<"${his}" || continue
    why="$(why_down "${svc}")" || why=""
    down="${down:+${down}; }${svc} (${state}$([ "${health}" = - ] || echo " ${health}")${why:+: ${why}})"
    ADDED_DOWN="${ADDED_DOWN:+${ADDED_DOWN} }${svc}"
  done <<<"$(never_up "$1" "$2")"
  [ -n "${down}" ] || return 0
  # shellcheck disable=SC2086 — the names, one word each
  TWIN_TITLE="A new service did not come up after an update — ${OFFICE}" \
  tell_svc "שירות חדש לא עלה אחרי עדכון — ${OFFICE}" "After taking $3 $(short "$4"), what the version added is not up: ${down}.${5:+ Fallen too: ${5//$'\n'/, }.} The take is merged; a session must look." fell ${ADDED_DOWN} || true
  return 1
}
# The apps platform.state.yaml at <rev> DECLARES enabled, by reconcile.py's own rule (disposition(): `state:` when it is
# one of its words, else `enabled: true|false`, else disabled) — the office's own decisions, not the resolved set (a
# release that adds a base app changes that for every office, and is exactly what following is for). Fails when the
# file cannot be read or parsed. An office of the public line keeps platform.state.yaml as its own file, out of git (the
# public copy tracks only platform.state.default.yaml): no merge can change it — a target that adds it is refused before
# the merge (the `present` check) — so it is read from the checkout at either revision (DGO-2126 on the line; the same
# root on Examplex's office, DGO-2015, on hp-dgo — the two fixes met in «dgo-stable takes hp-dgo», and this is hp-dgo's,
# which also fails closed when git cannot read the index). A failed `git show` still fails the read (pipefail).
# own_state — 0 when platform.state.yaml is the office's own (not in the index: untracked), 1 when it is tracked, 2 when
# git cannot say (an index it cannot read): a caller fails closed on 2, as a read from the commit would.
own_state() {
  local t
  t="$(git -C "${REPO_ROOT}" ls-files -- platform.state.yaml)" || return 2
  [ -z "${t}" ]
}
declared_apps() {
  # The apps declared on as of commit $1. An office whose platform.state.yaml is untracked keeps it as its own (a
  # client's office on the public copy: the copy ignores the file and ships none), so no commit holds it and no merge
  # can change it: the office's own file is the answer for every revision, and none at all is no apps. Read from the
  # commit alone, it failed for both sides, and every take of main on Examplex's office ended «skipped» (38 cycles,
  # 2026-11-17 → 11-18; DGO-2015).
  local own; own_state; own=$?
  [ "${own}" = 2 ] && return 1
  { if [ "${own}" = 1 ]; then
      git show "$1:platform.state.yaml" 2>/dev/null
    elif [ -e "${REPO_ROOT}/platform.state.yaml" ]; then
      cat "${REPO_ROOT}/platform.state.yaml" 2>/dev/null
    else
      false   # no state file at all is no answer, never «no apps»: the line's own rule and test (DGO-2126)
    fi; } | enabled_apps
}
enabled_apps() { state_apps enabled; }   # a platform.state.yaml on stdin → the apps it declares on, one per line
off_apps() { state_apps off; }           # …→ the apps it declares OFF in so many words, never one it does not name
state_apps() {   # enabled|off — reconcile.py's disposition() on a platform.state.yaml on stdin; fails when it cannot be parsed
  # `state:` when it is one of its words, else `enabled: true|false`, else disabled by default. OFF is only what the
  # file SAYS (disabled, archived, enabled: false): an app it does not name may be a base app that runs by default.
  python3 -c 'import sys, yaml
mode = sys.argv[1]
apps =(yaml.safe_load(sys.stdin.read()) or {}).get("apps") or {}
for aid, e in sorted(apps.items()):
    e = e if isinstance(e, dict) else {}
    st = str(e.get("state") or "").strip().lower()
    said = st in ("enabled", "disabled", "archived")
    if not said:
        said = "enabled" in e
        st = ("enabled" if e.get("enabled") else "disabled") if said else "disabled"
    if (mode == "enabled" and st == "enabled") or (mode == "off" and said and st != "enabled"):
        print(aid)' "$1" 2>/dev/null
}
# SWITCHED DURING THE TAKE (the king's decision, 2026-11-20: issues/an-app-switched-during-a-take-is-counted-as-lost-…).
# A take snapshots its services when it starts and judges them after its run, and `dgo run` compiles the CHECKOUT's
# platform.state.yaml, while declared_apps reads git's. An app switched in the checkout in between was invisible: on
# vps1 a proof switched image-store off while the take of 113 ran, its two services counted as lost, and a good version
# was rolled back with a failure row for the owner. The owner's own switch on his console would do the same.
# - OFF BY THE OWNER'S WORD (lost(): declared_off_services). A lost service that the compiled model no longer declares,
#   of an app the checkout declares off in so many words NOW, is spared and named when the OWNER made it so:
#   - switched off while the take ran, or
#   - already out of the model when the take began (MODEL_START). `dgo apps disable` writes the state and renders,
#     then stops the containers one by one, so a baseline read in between sees them good (the second reader).
#   It is judged by what runs: a provider another enabled app requires stays compiled in and running (resolve()), and
#   one the state named off all along that the take's own change drops from the model is the take's (its third
#   reading). An app the file does not name is never «off»: a base app runs by default.
# - SWITCHED (the take's line): the checkout's apps when the take began (APPS_START) against each later read. An app
#   switched ON needs no spare: its services were in no baseline, and one that ran before for another reason is judged.
checkout_apps() {   # the apps the checkout's platform.state.yaml declares on now; fails when it is missing or unparsable
  [ -e "${REPO_ROOT}/platform.state.yaml" ] || return 1
  enabled_apps < "${REPO_ROOT}/platform.state.yaml"
}
switched_apps() {   # the apps declared on when the take began → "<app> on|off" for each switched since; fails unread
  local now; now="$(checkout_apps)" || return 1
  comm -13 <(sed '/^$/d' <<<"$1" | sort) <(sed '/^$/d' <<<"${now}" | sort) | sed 's/$/ on/'
  comm -23 <(sed '/^$/d' <<<"$1" | sort) <(sed '/^$/d' <<<"${now}" | sort) | sed 's/$/ off/'
}
app_services() {   # app… → "<app> <service>" for each service each declares, as the compiler reads them
  # The compiler's own `compose-services`: the compose file its app.json names, in any catalog root (apps/,
  # platform-base/, instances/), never a glob. A standalone quick-start file beside it (any-concurrency's) declares
  # n8n's own services, and a glob would have spared a broken n8n (the second reader). An app the catalog does not know
  # (a retired one its state still names) answers nothing, and never silences the others (its third reading).
  if [ -n "${DGO_FOLLOW_APP_SERVICES_CMD:-}" ]; then "${DGO_FOLLOW_APP_SERVICES_CMD}" "$@" || true; return 0; fi
  local a
  for a in "$@"; do
    ( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py compose-services --app "${a}" 2>/dev/null ) \
      | sed "s/^/${a} /" || true
  done
  return 0
}
declared_off_services() {   # → "<app> <service>" for each app the checkout declares OFF now; fails when it cannot be read
  # (not lib.sh's off_services, which reads the resolved set for stop_off_apps: this one is the take's)
  local off
  [ -e "${REPO_ROOT}/platform.state.yaml" ] || return 1
  off="$(off_apps < "${REPO_ROOT}/platform.state.yaml")" || return 1
  [ -n "${off}" ] || return 0
  # shellcheck disable=SC2086 — one app id per word
  app_services ${off}
}
note_switched() {   # SWITCHED: "<app> on|off" for each app the checkout switched since APPS_START — the take's line
  # Added up: a later read that cannot be made, or that finds the switch undone, takes nothing back from an earlier one.
  local s
  [ "${APPS_START-?}" != "?" ] || return 0          # not in a take, or the checkout could not be read when it began
  s="$(switched_apps "${APPS_START}")" || return 0   # unreadable now: what an earlier read found stands
  SWITCHED="$(printf '%s\n%s\n' "${SWITCHED}" "${s}" | sed '/^$/d' | awk '!seen[$0]++')"
  [ -z "${SWITCHED}" ] || say "switched during the take: ${SWITCHED//$'\n'/, }"
}
busy_apps() {   # "<app>: <what it said>" for every enabled app whose own hooks/busy says it is in use right now
  # An app knows when recreating it would hurt someone (Meet: a call in progress) — dgo names none of them. A hook
  # that cannot answer is not busy.
  if [ -n "${DGO_FOLLOW_BUSY_CMD:-}" ]; then "${DGO_FOLLOW_BUSY_CMD}"; return; fi
  local root aid hook said cap=""
  command -v timeout >/dev/null 2>&1 && cap="timeout -k 5 30"   # a hook that hangs (an engine that does) answers "not busy"
  ( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py enabled-apps 2>/dev/null ) | while read -r root aid; do
    hook="${REPO_ROOT}/${root}/${aid}/hooks/busy"
    [ -n "${aid}" ] && [ -x "${hook}" ] || continue
    said="$(${cap} bash "${hook}" </dev/null 2>/dev/null)" && printf '%s: %s\n' "${aid}" "$(printf '%s' "${said}" | head -1)"
  done
}
when_idle_apps() {   # the enabled apps recreated only while idle (app.json "recreate": "when-idle"), as when_idle.py
  # lists them: id, own, deps, hooks, of, key, ships — tab-separated, one app per line
  if [ -n "${DGO_FOLLOW_WHEN_IDLE_CMD:-}" ]; then "${DGO_FOLLOW_WHEN_IDLE_CMD}"; return; fi
  ( cd "${REPO_ROOT}" && python3 platform/manager/when_idle.py apps 2>/dev/null )
}
when_idle_ids() { when_idle_apps | cut -f1; }   # …one id per line
take_busy() {   # the busy apps that hold a WHOLE take back (Meet: a call). A «when-idle» app holds only its own running
  # containers, which the bring-up leaves alone while it is at work (lib.sh compose_when_idle_split, DGO-2129). Holding
  # the whole take for it would never take anything: the HP's agents work all day.
  local busy idle
  busy="$(busy_apps)"; [ -n "${busy}" ] || return 0
  idle="$(when_idle_ids)"
  if [ -z "${idle}" ]; then printf '%s\n' "${busy}"; return 0; fi
  awk -F': ' 'NR == FNR { w[$1] = 1; next } !($1 in w)' <(printf '%s\n' "${idle}") <(printf '%s\n' "${busy}")
}
held_age() {   # <note> <now epoch> — the seconds since a hold's first time (its note's first field); 0 when unreadable
  # the note's own time, read the same way on GNU and BSD userlands (`date -d` is GNU's only)
  python3 -c 'import datetime, sys
t = datetime.datetime.strptime(sys.argv[1], "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=datetime.timezone.utc)
print(int(float(sys.argv[2]) - t.timestamp()))' "$(cut -f1 "$1" 2>/dev/null)" "$2" 2>/dev/null || echo 0
}
service_host() {   # the host name inside a service's running container: it need not be the service's own (a desktop's is the
  # office's branch); empty when none runs
  if [ -n "${DGO_FOLLOW_HOST_CMD:-}" ]; then "${DGO_FOLLOW_HOST_CMD}" "$1"; return; fi
  local id
  id="$(docker ps -q --filter "label=com.docker.compose.project=$(office_project)" \
        --filter "label=com.docker.compose.service=$1" 2>/dev/null | head -1)"
  [ -z "${id}" ] || docker inspect -f '{{.Config.Hostname}}' "${id}" 2>/dev/null
}
declared_images() {   # <service><tab><the image the office declares for it>, a line each: one read of the model, which is slow
  [ -z "${DGO_FOLLOW_GONE_CMD:-}" ] || return 0
  local cap=""; command -v timeout >/dev/null 2>&1 && cap="timeout -k 5 300"   # over 230 s at load 97; none in time: they wait
  ${cap} "${REPO_ROOT}/scripts/dc" config --format json 2>/dev/null | python3 -c 'import json, sys
for name, s in json.load(sys.stdin)["services"].items(): print(name, s.get("image", ""), sep="\t")' 2>/dev/null
}
image_gone() {   # <service> <declared_images> — is its image not on the engine? `up` then pulls or builds it, though nobody asked a
  # build (claude-code on the HP, 2026-12-28 14:40Z: pull refused, 40 minutes of build). Unreadable is gone: it waits.
  if [ -n "${DGO_FOLLOW_GONE_CMD:-}" ]; then "${DGO_FOLLOW_GONE_CMD}" "$1"; return; fi
  local image
  image="$(awk -F'\t' -v s="$1" '$1 == s { print $2; exit }' <<<"$2")"
  [ -n "${image}" ] || return 0
  ! docker image inspect "${image}" >/dev/null 2>&1
}
held_retry() {   # what an `up` held because its app was at work (data/.held/<service>, lib.sh when_idle_held): brought up
  # again each cycle. dcx asks the app again and holds it once more while it is busy. When it is idle: the build the held
  # command had asked (the note says so), the app's backup, the recreate, then the sessions it cut are resumed (its
  # before/after-recreate hooks). A note is removed only by an `up` of it that succeeded.
  # held_retry <holder line>: beside a GATE run that holds the heavy slot (DGO-4567) — only what is over its bound goes,
  # and only a recreate: lib.sh heavy_admit lets one pass beside a gate run, a build would queue behind it.
  local d="${REPO_ROOT}/data/.held" f s declared list="" beside="${1:-}" bound builds=" " inside=" "
  [ -d "${d}" ] || [ -n "$(st_get HELD_TOLD)" ] || return 0
  if [ -d "${d}" ]; then
    declared="$(model_services 2>/dev/null)" || { logline "held: the declared services cannot be read — the retry waits"; return 0; }
    for f in "${d}"/*; do
      [ -f "${f}" ] || continue
      s="$(basename "${f}")"
      if grep -qFx -- "${s}" <<<"${declared}"; then list="${list}${list:+ }${s}"; else rm -f "${f}"; fi   # retired since
    done
  fi
  # (nothing held now: only the rows of holds that ended are closed, below)
  local now since said key told keep="" age
  now="$(date -u +%s)"; told="$(st_get HELD_TOLD)"
  # A HOLD HAS AN END (DGO-3822). An office's agents work all day, so «a quiet cycle» may never come: Examplen's take of
  # v0.4.2 (2026-12-19 21:23Z) held bina-claude at four cycles in a row (1–3 sessions at work each time), its group
  # moved to the Claude door at 23:32Z, and that door ran a two-week-old app until a session recreated it by hand at
  # 00:24Z. An app held longer than DGO_FOLLOW_HELD_GO_S (2 h: four cycles at work in a row) is brought up with the
  # go, DGO_RECREATE_BUSY=1 — its own backup first (one that fails, and it stays held), then the recreate, then every
  # session it cut resumed (its before/after-recreate hooks, built for exactly this cut). Only an app that ships BOTH
  # goes: lib.sh's go recreates one that ships neither with no backup at all, and what runs there is simply cut (a
  # queue's job ends «interrupted»), so such an app waits for its quiet cycle and is told at DGO_FOLLOW_HELD_TELL_S.
  # All of an app's held services go together: the desktop that holds the sessions is never left behind its adapter.
  # Said in the service's own row.
  local go="" wait="" go_apps=" " a notes="" safe="" gone=" " go_s="${DGO_FOLLOW_HELD_GO_S:-7200}" span
  case "${go_s}" in ''|*[!0-9]*) logline "held: DGO_FOLLOW_HELD_GO_S «${go_s}» is no count of seconds — 7200 holds"; go_s=7200 ;; esac
  go_s=$(( 10#${go_s} ))   # base 10: a padded «08» would be octal to bash, refused, and the cycle stopped
  span="$(( go_s / 60 )) min"; [ $(( go_s % 3600 )) -ne 0 ] || span="$(( go_s / 3600 )) h"
  if [ -n "${beside}" ]; then   # an app goes whole or not at all, so what is true of one of its held services is the app's:
    local images; images="$(declared_images)"
    for s in ${list}; do
      a="$(cut -f2 "${d}/${s}" 2>/dev/null)"; a="${a:-${s}}"
      # one that asks a build, or will get one because its image is gone, keeps the app for a free slot
      if [ "$(cut -f4 "${d}/${s}" 2>/dev/null)" = build ] || image_gone "${s}" "${images}"; then builds="${builds}${a} "; fi
      # a gate run INSIDE it is cut by its recreate, and an hour of it is lost: it gets one bound more
      case "${beside}" in *" on ${s} |"* | *" on $(service_host "${s}") |"*) inside="${inside}${a} " ;; esac
    done
  fi
  for s in ${list}; do
    a="$(cut -f2 "${d}/${s}" 2>/dev/null)"
    bound="${go_s}"; case "${inside}" in *" ${a:-${s}} "*) bound=$(( go_s * 2 )) ;; esac
    [ "$(held_age "${d}/${s}" "${now}")" -ge "${bound}" ] || continue
    # read once, and only when a hold is over the bound; unreadable is none (fails closed: every hold waits)
    [ -n "${safe}" ] || safe=" $(when_idle_apps 2>/dev/null | awk -F'\t' \
      '$7 ~ /(^|,)before-recreate(,|$)/ && $7 ~ /(^|,)after-recreate(,|$)/ { printf "%s ", $1 }' || true)"
    case "${safe}" in *" ${a:-${s}} "*) go_apps="${go_apps}${a:-${s}} " ;; esac
  done
  for s in ${list}; do
    a="$(cut -f2 "${d}/${s}" 2>/dev/null)"
    case "${builds}" in *" ${a:-${s}} "*) continue ;; esac
    case "${go_apps}" in *" ${a:-${s}} "*) go="${go}${go:+ }${s}" ;; *) wait="${wait}${wait:+ }${s}" ;; esac
  done
  [ -z "${beside}" ] || wait=""
  if [ -n "${wait}" ]; then
    say "held while their app was at work: ${wait} — asked again"
    if [ -n "${DGO_FOLLOW_RUN_CMD:-}" ]; then
      "${DGO_FOLLOW_RUN_CMD}" held ${wait}
    else
      # --wait: a recreate here is health-checked as a take's is; one that never gets healthy keeps its note, and says so
      # shellcheck disable=SC2086 — a list of service names
      taken "${REPO_ROOT}/scripts/dc" up -d --no-deps --wait --wait-timeout 300 ${wait} \
        > "${STATE_DIR}/run-$(date -u '+%Y%m%dT%H%M%S')-held.log" 2>&1 \
        || logline "held: bringing up ${wait} failed or did not get healthy (data/follow/run-*-held.log)"
    fi
  fi
  if [ -n "${go}" ]; then
    for s in ${go}; do notes="${notes}${s}"$'\t'"$(cut -f1,3 "${d}/${s}" 2>/dev/null)"$'\n'; done   # the up removes them
    say "held over ${span} while their app was at work: ${go} — brought up now, its sessions backed up and resumed"
    logline "held: over ${span}, brought up though at work: ${go}"
    if [ -n "${DGO_FOLLOW_RUN_CMD:-}" ]; then
      DGO_RECREATE_BUSY=1 "${DGO_FOLLOW_RUN_CMD}" held ${go}
    else
      # shellcheck disable=SC2086 — a list of service names
      DGO_RECREATE_BUSY=1 taken "${REPO_ROOT}/scripts/dc" up -d --no-deps --wait --wait-timeout 300 ${go} \
        > "${STATE_DIR}/run-$(date -u '+%Y%m%dT%H%M%S')-held-go.log" 2>&1 \
        || logline "held: bringing up ${go} though at work failed or did not get healthy (data/follow/run-*-held-go.log)"
    fi
    for s in ${go}; do
      [ ! -f "${d}/${s}" ] || continue   # still held (no backup, or not healthy): the row below tells it once it is old
      since="$(awk -F'\t' -v s="${s}" '$1 == s { print $2; exit }' <<<"${notes}")"
      said="$(awk -F'\t' -v s="${s}" '$1 == s { print $3; exit }' <<<"${notes}")"
      # the same row as a told hold's (held:<office>:<service>): this closes it, so the generic closing below skips it
      post_notice info "שירות עודכן אחרי המתנה ארוכה — ${OFFICE}" \
        "${s} was held from ${since} for a quiet moment that never came (${said}). After ${span} it was brought up on its new code though its app was at work: backed up first, and every session it cut was resumed." \
        "held:${OFFICE}:${s}" "A service was updated after a long wait — ${OFFICE}" && gone="${gone}${s} "
    done
  fi
  # Still held after hours means its app was never idle at a cycle and its go above did not bring it up (no backup, or
  # never healthy), so the office is told, once per hold, with what its app says; whoever knows decides. DGO-2129's
  # third reader. In a row of its own (held:<office>:<service>): the office's one row is the take's, and the cycle's own
  # «back to normal» would close it.
  for s in ${list}; do
    f="${d}/${s}"
    [ -f "${f}" ] || continue
    since="$(cut -f1 "${f}")"; said="$(cut -f3 "${f}")"; key="${s}@${since// /_}"
    case " ${told} " in *" ${key} "*) keep="${keep} ${key}"; continue ;; esac
    age="$(held_age "${f}" "${now}")"
    [ "${age:-0}" -ge "${DGO_FOLLOW_HELD_TELL_S:-21600}" ] || continue
    post_notice warning "שירות ממתין שעות לרגע שקט — ${OFFICE}" \
      "${s} has been held since ${since}: its app is at work (${said}). follow brings it up at the first quiet cycle (an app that backs up and resumes its own sessions goes after ${span}: this one ships no such hooks, or that go did not bring it up); DGO_RECREATE_BUSY=1 brings it up now, and cuts what runs there." \
      "held:${OFFICE}:${s}" "A service has waited hours for a quiet moment — ${OFFICE}" || continue
    keep="${keep} ${key}"
  done
  # a told hold that ended closes its own row; one whose closing could not be posted is tried again next cycle
  local k
  for k in ${told}; do
    case " ${keep} " in *" ${k} "*) continue ;; esac
    s="${k%%@*}"
    if [ -f "${d}/${s}" ]; then keep="${keep} ${k}"; continue; fi   # held again since: its row closes when that hold ends
    case "${gone}" in *" ${s} "*) continue ;; esac                  # closed above, by its go's own words
    post_notice info "שירות חזר לפעול — ${OFFICE}" "${s} is held no more: it was brought up on its new code." \
      "held:${OFFICE}:${s}" "A service is running again — ${OFFICE}" || keep="${keep} ${k}"
  done
  [ "${keep# }" = "${told}" ] || st_set HELD_TOLD "${keep# }"
}

office_disk() {   # admit | reclaim | free | volume — the disk floor of a take (lib.sh disk_admit, disk_reclaim, disk_free_gb, wsl_volume)
  if [ -n "${DGO_FOLLOW_DISK_CMD:-}" ]; then "${DGO_FOLLOW_DISK_CMD}" "$1"; return; fi
  case "$1" in
    # a take never starts on a short disk — nor, under WSL, on a short Windows drive under the distro's disk (DGO-2318)
    admit)   DGO_DISK_ENFORCE=1 DGO_DISK_WSL_ENFORCE=1 disk_admit "follow ${FOLLOW}" 2>/dev/null ;;
    reclaim) disk_reclaim ;;
    free)    disk_free_gb ;;
    volume)  wsl_volume ;;
  esac
}

volume_short() {   # <floor> — 0 when, under WSL, the Windows drive under the distro's disk is what holds a take back:
  # under the floor, and no fuller than the disk office_disk free reads (DGO-2318). VOLUME is set to wsl_volume's line.
  local vg free
  VOLUME="$(office_disk volume)"; vg="$(wsl_volume_gib "${VOLUME}")"
  [ -n "${vg}" ] && [ "${vg}" -lt "$1" ] || return 1
  free="$(office_disk free)"
  [ -z "${free}" ] || [ "${vg}" -le "${free}" ]
}

room_dry() {   # a dry run says what room() would say of the Windows drive under WSL — read only, nothing given back
  local floor; floor="$(disk_floor_gb)"
  if volume_short "${floor}"; then
    say "a take would be refused, unless giving back the rebuildable frees it: $(wsl_volume_said "${VOLUME}" "${floor}"). What frees it: $(wsl_volume_frees "${VOLUME}")"
  elif [ -n "$(wsl_volume_gib "${VOLUME}")" ]; then
    say "disk: $(wsl_volume_said "${VOLUME}" "${floor}")"
  fi
  return 0
}

office_heal() {   # a container left behind in a network namespace is recreated (lib.sh netns_rejoin), one with no nameserver restarted (dns_rejoin) — never a stop
  # After a reboot the engine restores containers in parallel, and a `network_mode: container:<x>` start that comes
  # before x is up fails and is never retried: the HP's door (dgo-link) and dgo-carry stayed shut for 43 minutes after
  # the WSL restart of 2026-11-05, and nothing on any office ran netns_rejoin outside a `dcx up`. It reads state and
  # does nothing when nothing is stale, so it runs at the start of every cycle — following or not (DGO-1393).
  if [ -n "${DGO_FOLLOW_HEAL_CMD:-}" ]; then "${DGO_FOLLOW_HEAL_CMD}" || true; return 0; fi
  # first, a tracked executable that lost its mode gets it back (lib.sh mode_heal, DGO-3121): an edit over the WSL share
  # left `dgo` 644 and every `./dgo` answered «Permission denied» while git showed a clean tree (2026-12-09 18:48)
  local gave; gave="$(mode_heal | tr '\n' ' ')"
  [ -z "${gave}" ] || say "gave the mode git records (100755) back to: ${gave% }"
  netns_rejoin || say "${cy}recreating a container left out of its network namespace failed — the next cycle tries again${c0}"
  # …and one started before the host had a nameserver resolves nothing outside for its whole life (lib.sh dns_rejoin):
  # after the door's own heal above, so its restarts never keep the door shut, and before a second netns_rejoin, which
  # recreates whatever lived in a restarted container's namespace (it reads state: nothing stale, nothing done)
  dns_rejoin || say "${cy}restarting a container that has no nameserver failed — the next cycle tries again${c0}"
  netns_rejoin || say "${cy}recreating a container left out of its network namespace failed — the next cycle tries again${c0}"
  return 0
}

room() {   # 0 when a take may build here; otherwise the cycle is put off, and the owner told once (DGO-1393: the HP's C:
  # at 100% on 2026-11-05) — asked inside take(), once nothing else holds the take back, so the `dgo run` of a take is
  # never the one refused half-way; and never told over a notice already open about something else (a conflict keeps
  # its row until it is cleared)
  office_disk admit && return 0
  no_room; return 1
}

no_room() {   # the floor refused the take: the owner told once, the cycle put off
  # …under WSL the Windows drive under the distro's disk, named with what frees it (DGO-2318); its free space only in
  # the cycle's line, so that the owner's row is not told again each time the number moves
  local floor; floor="$(disk_floor_gb)"
  if volume_short "${floor}"; then
    [ -n "$(st_get NOTICE)" ] || tell "לא ניתן לעדכן: כונן ${VOLUME%% *}: של Windows כמעט מלא — ${OFFICE}" "The Windows drive ${VOLUME%% *}: holds this distro's disk (ext4.vhdx), and its free space is under the floor of ${floor} GiB (DGO_DISK_MIN_GB) even after the dangling images and the build cache were given back: no take builds here until it is freed. What frees it: $(wsl_volume_frees "${VOLUME}")." \
      "Cannot update: Windows drive ${VOLUME%% *}: is almost full — ${OFFICE}"
    finish skipped "disk: $(wsl_volume_said "${VOLUME}" "${floor}")"
    return 0
  fi
  [ -n "$(st_get NOTICE)" ] || tell "לא ניתן לעדכן: הדיסק כמעט מלא — ${OFFICE}" "Free space is under the floor of $(disk_floor_gb) GiB (DGO_DISK_MIN_GB) even after the dangling images and the build cache were given back: no take builds here until space is freed. What holds it: ./dgo machine storage." \
    "Cannot update: the disk is almost full — ${OFFICE}"
  finish skipped "disk: $(office_disk free) GiB free, under the floor of $(disk_floor_gb) GiB"
}

# READY-MADE IMAGES (DGO-2123; the design: context/private/research/CICD 2026-11/images.md). A take BUILDS what changed: vps1
# built batch 98 for ~8 minutes at load 26 on its two cores. Where this office runs the image store's mirror
# (apps/image-store) AND opted in — DGO_FOLLOW_IMAGES=1 in its .env: one office first, measured, then the rest — the
# take PULLS the images the line's proof named for its very target (refs/images/<line>), tags each under the name its
# compose file gives it, builds the other first-party images itself (an unchanged one is a cache hit), and runs `dgo
# run` without --build (DGO_PREBUILT): `--build` would build again what was just pulled. Any step that fails, and the
# take builds as it always did — never half pulled: a build overwrites whatever tag a pull had set.
# AN IMAGE STANDS IN FOR THIS OFFICE'S OWN BUILD ONLY WHERE IT IS THAT BUILD (images_choose; the reader, DGO-2123):
# a service of this office runs it; that service builds from the image's own directory with its own Dockerfile and
# declares nothing else (build args, a target or a second context make another image: project-pln's Hebrew build,
# app-management's compose version); and this office's tree there is the target's — its own commits or edits in that
# directory are what it runs, not the line's. Every other image is built here, with the rest.
IMAGES_ENGINE="${DGO_FOLLOW_ENGINE_CMD:-docker}"
images_config() {   # the office's compiled compose config as JSON: what each service runs and builds, and from what
  if [ -n "${DGO_FOLLOW_CONFIG_CMD:-}" ]; then "${DGO_FOLLOW_CONFIG_CMD}"; return; fi
  ( cd "${REPO_ROOT}" && dcx config --format json 2>/dev/null )
}
images_choose() {   # stdin: «id digest name dir» per named image; $1 the target, $2 the config's file, $3 the tag →
  # «PULL id digest name», «WHY id <why it is built here>», then «OTHERS <every service that builds here>»; exit 3 when
  # the config cannot be read
  TGT="$1" CFG="$2" TAG="$3" ROOT="${REPO_ROOT}" python3 -c '
import json, os, subprocess, sys
try:
    with open(os.environ["CFG"], encoding="utf-8") as f:
        services = json.load(f).get("services") or {}
except (OSError, ValueError, AttributeError):
    sys.exit(3)
root, tgt, tag = os.environ["ROOT"], os.environ["TGT"], os.environ["TAG"]
builds = {s: v for s, v in services.items() if isinstance(v, dict) and v.get("build")}

def plain(build, d):
    if isinstance(build, str):
        build = {"context": build}
    if not isinstance(build, dict):
        return "its build here cannot be read"
    extra = sorted(k for k in build if k not in ("context", "dockerfile"))
    if extra:
        return "its build here declares " + ", ".join(extra)
    if os.path.realpath(os.path.join(root, str(build.get("context") or "."))) != os.path.realpath(os.path.join(root, d)):
        return "it builds here from %s, not %s" % (build.get("context"), d)
    if str(build.get("dockerfile") or "Dockerfile") not in ("Dockerfile", "./Dockerfile"):
        return "it builds here %s, not its Dockerfile" % build.get("dockerfile")
    return None

def git(*args):
    return subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)

pulled = set()
for line in sys.stdin.read().splitlines():
    parts = line.split()
    if len(parts) != 4:
        continue
    i, digest, name, d = parts
    users = sorted(s for s, v in builds.items() if v.get("image") == "%s:%s" % (name, tag))
    why = "no service of this office runs %s:%s" % (name, tag) if not users else \
        next((w for w in (plain(builds[s]["build"], d) for s in users) if w), None)
    if not why and (git("diff", "--quiet", tgt, "--", d).returncode != 0
                    or git("ls-files", "--others", "--exclude-standard", "--", d).stdout.strip()):
        why = "this office holds %s other than the target does (its own commits or edits there)" % d
    if why:
        print("WHY", i, why)
        continue
    print("PULL", i, digest, name)
    pulled.update(users)
print("OTHERS", " ".join(sorted(s for s in builds if s not in pulled)))'
}
images_build() {   # the services that were not pulled, built as compose builds them
  if [ -n "${DGO_FOLLOW_BUILD_CMD:-}" ]; then "${DGO_FOLLOW_BUILD_CMD}" "$@"; return; fi
  # one at a time where the machine has no room for a bake, the disk read before each and the replaced one kept (lib.sh
  # build_in_turn): the pulls came first and took room of their own (DGO-4655). The named alone: what one of them depends
  # on may be an image pulled a moment ago
  local why; why="$(build_turn_why)"
  if [ -n "${why}" ]; then ( cd "${REPO_ROOT}" && export BUILD_TURN_NAMED=1 && build_in_turn "${why}" "$@" ); return; fi
  ( cd "${REPO_ROOT}" && dcx build "$@" )
}
images_pull() {   # $1 the target → 0: its images pulled and the rest built, so the take runs with DGO_PREBUILT; 1: as today
  local tgt="$1" lines port tag id digest name pulled="" others t0 cfg choice pulls whys w was held=""
  [ "$(read_env DGO_FOLLOW_IMAGES)" = 1 ] || return 1
  t0="$(date +%s)"
  if ! "${IMAGES_ENGINE}" ps -q --filter "name=^image-store-${DN}\$" --filter status=running 2>/dev/null | grep -q .; then
    say "images: this office runs no image store — the take builds"; return 1
  fi
  if ! git -C "${REPO_ROOT}" fetch -q "${SRC}" "+refs/images/${FOLLOW}:refs/follow/images/${FOLLOW}" 2>/dev/null; then
    say "images: refs/images/${FOLLOW} could not be read — the take builds"; return 1
  fi
  # only the images the proof named for THIS target: a list of another version's is no answer for this one
  if ! lines="$(git -C "${REPO_ROOT}" show "refs/follow/images/${FOLLOW}:images.json" 2>/dev/null | TGT="${tgt}" python3 -c '
import json, os, sys
d = json.load(sys.stdin)
if d.get("green") != os.environ["TGT"]:
    sys.exit(3)
for i, e in sorted((d.get("images") or {}).items()):
    if isinstance(e, dict) and str(e.get("digest") or "").startswith("sha256:") and e.get("name") and e.get("dir"):
        print(i, e["digest"], e["name"], e["dir"])')" || [ -z "${lines}" ]; then
    say "images: the line named no images for $(short "${tgt}") — the take builds"; return 1
  fi
  port="$(read_env REGISTRY_HOST_PORT)"; port="${port:-5055}"
  tag="$(read_env IMAGE_TAG)"; tag="${tag:-latest}"
  cfg="$(mktemp)" || { say "images: no temporary file for this office's compose config — the take builds"; return 1; }
  if ! images_config > "${cfg}" 2>/dev/null || ! choice="$(printf '%s\n' "${lines}" | images_choose "${tgt}" "${cfg}" "${tag}")"; then
    rm -f "${cfg}"; say "images: this office's compose config could not be read — the take builds"; return 1
  fi
  rm -f "${cfg}"
  whys="$(sed -n 's/^WHY \([^ ]*\) /\1: /p' <<< "${choice}")"
  [ -z "${whys}" ] || while IFS= read -r w; do say "images: built here, not pulled — ${w}"; done <<< "${whys}"
  pulls="$(sed -n 's/^PULL //p' <<< "${choice}")"
  others="$(sed -n 's/^OTHERS *//p' <<< "${choice}")"
  if [ -z "${pulls}" ]; then
    say "images: none of the line's images stands in for this office's own build — the take builds"; return 1
  fi
  while read -r id digest name; do
    [ -n "${id}" ] || continue
    # through the mirror on this machine's loopback: the engine fetches only the layers it lacks, the mirror only the
    # blobs IT lacks, over the link. The image it replaces keeps a name until the office is judged (build_turn_hold)
    was="$("${IMAGES_ENGINE}" image inspect -f '{{.Id}}' "${name}:${tag}" 2>/dev/null </dev/null)" || was=""
    if ! "${IMAGES_ENGINE}" pull -q "127.0.0.1:${port}/${id}@${digest}" >/dev/null 2>&1 \
       || ! { [ -z "${was}" ] || build_turn_hold "${was}" "${name}:${tag}"; } \
       || ! "${IMAGES_ENGINE}" tag "127.0.0.1:${port}/${id}@${digest}" "${name}:${tag}" >/dev/null 2>&1; then
      say "images: ${id} (${digest:0:19}…) could not be pulled through the mirror — the take builds"; return 1
    fi
    pulled="${pulled}${pulled:+ }${id}"
  done <<< "${pulls}"
  # shellcheck disable=SC2086 — service names
  if [ -n "${others}" ] && ! images_build ${others}; then
    say "images: what was not pulled did not build — the take builds"; return 1
  fi
  say "images: pulled ${pulled}; built ${others:-nothing else}; $(( $(date +%s) - t0 ))s — the take runs without --build"
  return 0
}

# The checkout's command as the checkout is NOW: ./dgo since 0.4, or only the alias where a rollback has just put back a
# release from before it (until cli-108) — so going back can bring that office up again (the second reader, cli-107).
office_cmd() { if [ -f "${REPO_ROOT}/dgo" ]; then printf '%s' "${REPO_ROOT}/dgo"; else printf '%s' "${REPO_ROOT}/bbox"; fi; }   # until cli-108
# taken <command…> — run the checkout's own code (its dgo, its scripts/dc), whose tree may be one from before cli-105c
# that reads the settings' former names (a build's heavy.first word, the disk admitted): both go, in this subshell only
# (lib.sh dgo_former_names), so this process never keeps a former-name copy an unset would miss
taken() { ( dgo_former_names; exec "$@" ); }

office_run() {   # dgo run, logged; the exit code is the run's
  # A rollback goes back ON PURPOSE: the deploy ledger (scripts/lib.sh, deploy_ledger_gate) refuses a bring-up that
  # drops what runs here unless the command says so — without it the checkout was back at the commit before while the
  # containers stayed on the failed take, and the owner was told the office was back (the second reader, r030-205).
  local back=0; [ "$1" = rollback ] && back=1
  # …and is never refused for the disk (disk_admit): going back is how the office stays what it was
  local admitted="${DGO_DISK_ADMITTED:-}"; [ "${back}" = 1 ] && admitted=1
  # the tree it runs may be one from before cli-105c, which reads the settings' former names: both go, in this
  # subshell only (lib.sh dgo_former_names)
  if [ -n "${DGO_FOLLOW_RUN_CMD:-}" ]; then
    ( export DGO_DISK_ADMITTED="${admitted}" DGO_ALLOW_ROLLBACK="${back}"; dgo_former_names
      exec "${DGO_FOLLOW_RUN_CMD}" "$1" ); return
  fi
  # A take is judged by what follows it (settle, lost: the services this office runs), never by the run's fatal
  # exit (DGO-995): a take whose image did not build stays and is rebuilt below (DGO-1356) — so the old exit
  # (exported before dgo_former_names, which hands on only what is exported: an older tree gets both names)
  ( export DGO_DISK_ADMITTED="${admitted}" DGO_ALLOW_ROLLBACK="${back}" DGO_RUN_FATAL_EXIT=0; dgo_former_names
    exec "$(office_cmd)" run ) > "${STATE_DIR}/run-$(date -u '+%Y%m%dT%H%M%S')-$1.log" 2>&1
}

# ── A SCOPED BACKUP BEFORE THE OFFICE IS RECREATED (DGO-3006) ────────────────────────────────────
# The owner, bs115: «גיבוי לפני עדכון — לא לגבות את כל השרת כל פעם, ולנקות גיבויים ישנים». `dgo export` IS the whole server
# (measured 2026-11-28 on vps1: about 15 GB staged against 9.7 GB free, with the file stores — 7.4 GB of recordings,
# 3.6 GB of n8n storage, 3.4 GB of ASR cache — dwarfing everything an update can damage), and this cycle never called it:
# a take had no copy behind it at all. scripts/pre-update-backup.py takes what the update can damage — the compiled
# .generated/, platform.state.yaml, .env, every database's logical dump (by the app that owns it), and the stores of the
# apps whose OWN files the merge changes — and prunes the old copies by the retention it declares. It fails CLOSED: a copy
# that could not be taken means the take does not run (AGENTS.md, «no recreate without its backup»). An office whose
# backups are off — every office whose .env does not say DGO_BACKUPS=on, the product's default (DGO-4083) — takes no
# copy: the script says so and exits 2, and the take goes on.
pre_update_backup() {   # prev merged → 0 with a copy taken (or this commit's already taken), 1 when there is none
  local prev="$1" merged="$2" rc=0 log; local -a t=()
  if [ -n "${DGO_FOLLOW_BACKUP_CMD:-}" ]; then "${DGO_FOLLOW_BACKUP_CMD}" "${prev}" "${merged}"; return; fi
  command -v timeout >/dev/null 2>&1 && t=(timeout 1800)
  log="${STATE_DIR}/backup-$(date -u '+%Y%m%dT%H%M%S')-$(short "${merged}").log"
  mkdir -p "${STATE_DIR}"
  span "backing up what the update can damage"
  ( cd "${REPO_ROOT}" && "${t[@]}" python3 scripts/pre-update-backup.py take --commit "${prev}" --ref "${merged}" ) \
    > "${log}" 2>&1 || rc=$?
  case "${rc}" in
    0|2) say "backup: $(sed -n 's/^\[pre-update\] //p' "${log}" | tail -1)"
         sed -n 's/^\[pre-update\] //p' "${log}" | tail -n 30 | while read -r l; do logline "backup: ${l}"; done ;;
    *)   say "backup: NOT TAKEN (exit ${rc}) — ${log}"
         tail -n 5 "${log}" | while read -r l; do say "  ${l}"; done ;;
  esac
  [ "${rc}" = 2 ] && rc=0
  return "${rc}"
}

old_images() {   # the services running an image older than their own build files (lib.sh stale_images), names only
  if [ -n "${DGO_FOLLOW_OLD_IMAGES_CMD:-}" ]; then "${DGO_FOLLOW_OLD_IMAGES_CMD}"; return; fi
  # Asked of the checkout's lib.sh in a shell of its own: after a take that is the MERGED code, while the lib.sh this
  # cycle sourced at its start is the one from before the merge. vps1's take of 55 (2026-11-13, DGO-1838) ran 45's
  # stale_images, which still listed a service the office no longer declares (chat), and «no such service» failed the
  # whole rebuild — the fix was already in 55 (DGO-1848). The rebuild itself is a fresh `dgo run`, so it already ran
  # the new code. A follow.sh therefore reads a NEWER lib.sh's stale_image_services: its output (service names, space
  # separated) is a contract across versions. A merged lib.sh that cannot answer (it fails to source, or lost the
  # function) is logged, and the cycle's own one answers — never a silent «nothing is stale» (the second reader).
  if [ -f "${REPO_ROOT}/scripts/lib.sh" ]; then
    local out rc=0
    out="$(cd "${REPO_ROOT}" && bash -c '. scripts/lib.sh >/dev/null 2>&1
      declare -F stale_image_services >/dev/null || exit 3
      stale_image_services')" || rc=$?
    if [ "${rc}" = 0 ]; then
      [ -z "${out}" ] || printf '%s\n' "${out}"
      return 0
    fi
    logline "old_images: the merged scripts/lib.sh could not list stale images (exit ${rc}); the cycle's own lib.sh answered"
  fi
  stale_image_services
}

office_rebuild() {   # dgo run of exactly these services, logged: it builds what it brings up (--build, or the serial build)
  # its exit is the run's, fatal included (DGO-995): a build that fails here is now told, as the caller always meant
  if [ -n "${DGO_FOLLOW_RUN_CMD:-}" ]; then "${DGO_FOLLOW_RUN_CMD}" rebuild "$@"; return; fi
  taken "$(office_cmd)" run "$@" > "${STATE_DIR}/run-$(date -u '+%Y%m%dT%H%M%S')-rebuild.log" 2>&1
}

images_refresh() {   # <the take, in words> → 0; 1 when building them again failed and it was said
  # WHAT WAS MERGED IS WHAT RUNS (DGO-1356). A service whose image is older than its own build files runs the code
  # from before the take: measured 2026-11-05 on the Dell, dgo-extend and dgo-carry ran images from before the relay
  # its checkout had held for three days, so the relay line in its .env did nothing. Exactly those are built again;
  # a build that fails is said. The take stands either way: its code is merged and the office is healthy.
  local old s; old="$(old_images 2>/dev/null)" || old=""
  # …but not one the bring-up held while its app was at work: its note carries the build, and held_retry makes it at a
  # quiet cycle (DGO-2129). Built here, it would only be held once more, after a build that waits on nobody.
  if [ -n "${old}" ] && [ -d "${REPO_ROOT}/data/.held" ]; then
    old="$(for s in ${old}; do [ -e "${REPO_ROOT}/data/.held/${s}" ] || printf '%s ' "${s}"; done)"; old="${old% }"
  fi
  [ -n "${old}" ] || return 0
  say "images older than their sources after the take: ${old} — building exactly these"
  # shellcheck disable=SC2086
  if office_rebuild ${old}; then
    svc_drop images ${old}   # a rebuild that worked: what an earlier one left on the old code is current now
    return 0
  fi
  # shellcheck disable=SC2086 — the names, one word each
  TWIN_TITLE="Services run old code after an update — ${OFFICE}" \
  tell_svc "שירותים רצים על קוד ישן אחרי עדכון — ${OFFICE}" "After taking $1, ${old} run images older than their sources and building them again failed (data/follow/run-*-rebuild.log): the code is merged, and those services run the code from before it. A later take that rebuilds them closes this; once put right by hand: dgo follow clear services." images ${old} && return 1
  return 0
}

# ── code mounted as a FOLDER (issues/a-service-that-mounts-its-code-as-a-folder-keeps-running-the-old-code-…) ──────
# A service that mounts its code as a read-only folder keeps running what it loaded at start: the folder shows the
# take's files, nothing in its build or definition moved, so the bring-up leaves it be (lib.sh filemount_refresh
# follows FILE mounts only). Measured 2026-11-13 (DGO-1865): android-emulator mounts ./server:/app:ro, its 0.2.1
# changed only governor.py, which server.py imports once — and the Dell's phone would have kept the old one. Matched on
# the MERGE's own diff, never on mtimes: a merge rewrites files whose text did not change. Read-only only: a service
# writes a read-write folder itself, and its code is not read from there.
folder_mounts() {   # "<service> <started epoch> <path under the checkout>" per read-only folder bind of a RUNNING container
  # of this office — listed as filemount_refresh lists them (`dc ps -q`: COMPOSE_PROJECT_NAME is empty on a checkout with a
  # Latin folder name, the Dell's, and a label filter on it matched nothing — the first version's reader, F1)
  local json ids
  if [ -n "${DGO_FOLLOW_INSPECT_CMD:-}" ]; then json="$("${DGO_FOLLOW_INSPECT_CMD}")" || return 1
  else
    ids="$(_dcx_run ps -q 2>/dev/null)" || return 1
    [ -n "${ids}" ] || return 0
    # shellcheck disable=SC2086 — a list of container ids
    json="$(docker inspect ${ids} 2>/dev/null)" || return 1
  fi
  printf '%s' "${json}" | python3 -c '
import datetime, json, os, sys
roots = {os.path.realpath(r) for r in sys.argv[1:] if r}
rows = json.load(sys.stdin)
for c in rows:
    st = c.get("State") or {}
    if not st.get("Running"):
        continue
    svc = ((c.get("Config") or {}).get("Labels") or {}).get("com.docker.compose.service", "")
    try:
        started = int(datetime.datetime.fromisoformat(st.get("StartedAt", "")[:19]).replace(
            tzinfo=datetime.timezone.utc).timestamp())
    except ValueError:
        continue
    for m in c.get("Mounts") or []:
        src = m.get("Source") or ""
        if not svc or m.get("Type") != "bind" or m.get("RW") or not os.path.isdir(src):
            continue
        real = os.path.realpath(src)
        for r in roots:
            if real.startswith(r + os.sep):
                print(svc, started, real[len(r) + 1:])
                break' "${REPO_ROOT}" "$(cd "${REPO_ROOT}" 2>/dev/null && pwd -P)"
}
folder_app() {   # <path under the checkout> → the app it belongs to (<layer dir>/<app>/…), or nothing
  case "$1" in apps/?*|platform-base/?*) printf '%s' "$1" | cut -d/ -f2 ;; esac   # the app's own dir too (`.:/app:ro`)
}
folders_changed() {   # <before> <merged> <since epoch> → "<service> <app>" per declared service, not this cycle's own
  # container, running since before <since>, whose read-only folder mount holds a file the merge changed. Fails (logged)
  # when the merge's diff or the containers cannot be read: never a silent «nothing changed» (F6).
  local changed mounts declared self s started rel p out=""
  changed="$(git diff --no-renames --name-only "$1" "$2" 2>/dev/null)" \
    || { logline "folders: git diff $(short "$1")..$(short "$2") failed — no folder-mounted service checked"; return 1; }
  [ -n "${changed}" ] || return 0
  mounts="$(folder_mounts 2>/dev/null)" || { logline "folders: the containers' mounts cannot be read — none checked"; return 1; }
  [ -n "${mounts}" ] || return 0
  declared="$(model_services 2>/dev/null)" || { logline "folders: the declared services cannot be read — none checked"; return 1; }
  self="$(dgo_self_service 2>/dev/null || true)"
  while read -r s started rel; do
    [ -n "${rel}" ] || continue
    grep -qFx -- "${s}" <<<"${declared}" || continue     # a retired service's container: `up <it>` fails them all (F2)
    [ "${s}" != "${self}" ] || continue
    [ "${started:-0}" -lt "$3" ] || continue             # started after the bring-up: it already runs the take's code
    case " ${out} " in *" ${s} "*) continue ;; esac
    while IFS= read -r p; do
      case "${p}" in "${rel}"/*) out="${out:+${out} }${s}"; printf '%s %s\n' "${s}" "$(folder_app "${rel}")"; break ;; esac
    done <<<"${changed}"
  done <<<"${mounts}"
}
office_recreate() {   # recreate exactly these services: no build, no dependency
  if [ -n "${DGO_FOLLOW_RUN_CMD:-}" ]; then "${DGO_FOLLOW_RUN_CMD}" recreate "$@"; return; fi
  taken "${REPO_ROOT}/scripts/dc" up -d --no-deps --force-recreate "$@" > "${STATE_DIR}/run-$(date -u '+%Y%m%dT%H%M%S')-recreate.log" 2>&1
}
busy_holds() {   # <service> <folder's app> <busy apps, one per line> → 0 when one of them is this service's
  local b
  while IFS= read -r b; do
    [ -n "${b}" ] || continue
    [ "${b}" = "$2" ] || [ "${b}" = "$1" ] || [ "${1#"${b}"-}" != "$1" ] && return 0
  done <<<"$3"
  return 1
}
folders_refresh() {   # <since epoch> "<service> <app>"… → recreates them, a busy app's left for later (F4); what is left
  # or failed waits in FOLDERS_PENDING for the next cycle (F5), which finds HEAD at the target and would never ask again.
  # 0: nothing failed (some may wait for a busy app); 1: a recreate failed (said).
  # An entry is "<service>:<app>" in FOLDERS_PENDING, so a retry asks the same app whether it is busy.
  local since="$1" busy go="" names="" held="" s a pending rc=0; shift
  busy="$(busy_apps | cut -d: -f1)"
  for s in "$@"; do
    a="${s#* }"; s="${s%% *}"; [ "${a}" != "${s}" ] || a=""
    # busy when the app the folder belongs to is, or the service's own app: no container carries its app, so it is the
    # service's name or its prefix (vps1, 2026-11-13: dgo-extend mounts apps/computers; meet-jibri, meet-start are meet's)
    if busy_holds "${s}" "${a}" "${busy}"; then held="${held}${held:+ }${s}:${a}"
    else go="${go}${go:+ }${s}:${a}"; names="${names}${names:+ }${s}"; fi
  done
  [ -z "${held}" ] || say "code mounted as a folder changed under ${held} — its app is busy, recreated by a later cycle"
  pending="${held}"
  if [ -n "${names}" ]; then
    say "code mounted as a folder changed under ${names} — recreating exactly these"
    # shellcheck disable=SC2086 — a list of service names
    if ! office_recreate ${names}; then rc=1; logline "folders: recreating ${names} failed"; pending="${pending}${pending:+ }${go}"; fi
  fi
  # …added to what an EARLIER take left, never over it (a newer take's diff rarely touches that folder again): the older
  # `since` kept, an entry this call handled replaced by its outcome
  local old old_since e
  old="$(st_get FOLDERS_PENDING)"
  if [ -n "${old}" ]; then
    old_since="${old%% *}"; [ "${old_since}" -lt "${since}" ] 2>/dev/null && since="${old_since}"
    for e in ${old#* }; do
      # this call saw it (recreated, failed or held): its outcome is already in pending, or it is done
      case " ${names} ${held} " in *" ${e%%:*} "*|*" ${e%%:*}:"*) continue ;; esac
      pending="${pending}${pending:+ }${e}"
    done
  fi
  if [ -n "${pending}" ]; then st_set FOLDERS_PENDING "${since} ${pending}"; else st_set FOLDERS_PENDING ""; fi
  return "${rc}"
}
folders_retry() {   # a cycle after a take: what folders_refresh left (busy, or failed) — the ones still running from before
  local p since s started mounts names=""
  local -a live=()
  p="$(st_get FOLDERS_PENDING)"; [ -n "${p}" ] || return 0
  since="${p%% *}"
  mounts="$(folder_mounts 2>/dev/null)" || { logline "folders: the containers' mounts cannot be read — the retry waits"; return 0; }
  for s in ${p#* }; do
    started="$(awk -v s="${s%%:*}" '$1 == s {print $2; exit}' <<<"${mounts}")"
    [ -n "${started}" ] && [ "${started}" -lt "${since}" ] || continue   # gone, or recreated since: it has the new code
    live+=("${s%%:*} ${s#*:}"); names="${names}${names:+ }${s%%:*}"
  done
  if [ "${#live[@]}" = 0 ]; then st_set FOLDERS_PENDING ""; return 0; fi
  # the first time the merged code runs in them, so judged as the take judged its own (F3): the services before and after
  local before after bad=""
  before="$(settle)" || { logline "folders: the services cannot be read — the retry waits"; return 0; }
  folders_refresh "${since}" "${live[@]}" \
    || { TWIN_TITLE="A service runs old code after an update — ${OFFICE}" \
       tell_svc "שירות רץ על קוד ישן אחרי עדכון — ${OFFICE}" "${names} mount their code as a folder the last take changed, and recreating them failed again (data/follow/run-*-recreate.log): they run the code from before it until recreated." folders ${names} && after_failed; }
  if after="$(settle)"; then bad="$(lost "${before}" "${after}")"; else bad="the services cannot be read"; fi
  # the services the loss names — or, when the services could not be read at all, the ones just recreated (never the
  # first word of that sentence: its second reader)
  local fell="${names}"; [ "${bad}" = "the services cannot be read" ] || fell="$(awk '{print $1}' <<<"${bad}")"
  # shellcheck disable=SC2086 — the names, one word each
  [ -z "${bad}" ] || { TWIN_TITLE="A service fell after an update — ${OFFICE}" \
    tell_svc "שירות נפל אחרי עדכון — ${OFFICE}" "Recreating ${names}, whose code is mounted as a folder the last take changed, left: ${bad//$'\n'/, }. A session must look." fell ${fell} && after_failed; }
  return 0
}

folders_unchecked() {   # <the take, in words> → said: folders_changed could not tell (tell_svc's own exit)
  TWIN_TITLE="Services whose code is mounted as a folder were not checked — ${OFFICE}" \
  tell_svc "לא נבדקו שירותים שהקוד שלהם מותקן כתיקייה — ${OFFICE}" "After taking $1, the services whose code is mounted as a folder could not be checked (data/follow/log): one may run the code from before the take. A session must look, and then: dgo follow clear services." unchecked "${1##* }"
}
# what an open take still owed was tried and failed: its row stands, and recover() tells no good news over it — kept by
# that take's merge, for the fetch between the two may fail and leave recover() to a later cycle
after_failed() { st_set AFTER_FAILED "$(st_get MERGED)"; }
after_retry() {   # what a take stopped behind its health check still owes → 1 when this cycle must stop here
  # The two steps a take does once it is VERIFIED (images_refresh, folders_changed), when its cycle was stopped in them
  # (AFTER_PENDING). The HP's take of 12-24 met the cycle's 6 h limit there; the next cycle closed it as «took», and 38
  # services stayed on the images from before it with no line said (DGO-4199). Before recover(), as the take does them
  # before its push: an open take is closed only after them. Twice at most — a build that never ends in a cycle's time
  # must not hold the take open, and its push back, for ever: then it is said, and a session looks.
  local prev merged since tries words folded s pend old rc=0
  read -r prev merged since tries words <<<"$(st_get AFTER_PENDING)"
  [ -n "${words}" ] || return 0
  git merge-base --is-ancestor "${merged}" HEAD 2>/dev/null || rc=$?
  # git could not read: put off, or recover() would close the take before its steps were asked about
  [ "${rc}" -le 1 ] || { finish skipped "git could not read whether ${words} is still in ${BRANCH} (exit ${rc})"; return 1; }
  if [ "${rc}" = 1 ]; then st_set AFTER_PENDING ""; return 0; fi     # that take was undone: nothing of it is owed
  if [ "${tries}" -ge 2 ]; then
    after_failed
    TWIN_TITLE="An update's last steps never finished — ${OFFICE}" \
    tell_svc "הצעדים האחרונים של עדכון לא הסתיימו — ${OFFICE}" "After taking ${words}, building the old images again and recreating the services whose code is mounted as a folder were stopped three times (data/follow/log): some may run the code from before the take. A session must look, and then: dgo follow clear services." unchecked "${words##* }" \
      && st_set AFTER_PENDING ""   # not told (the notice centre is down): still owed, said by a later cycle, never built again
    return 0
  fi
  room || return 1                                                   # as a take asks it: put off, never half-way
  st_set AFTER_PENDING "${prev} ${merged} ${since} $((tries + 1)) ${words}"   # counted first: a stop in here counts
  say "the cycle that took ${words} was stopped before its last steps — doing them now"
  logline "the cycle that took ${words} was stopped before its last steps: doing them now (time $((tries + 1)) of 2)"
  heavy_first_begin "follow ${OFFICE:-} last steps of ${words}"      # first in line for the slot, as its take was
  images_refresh "${words}" || after_failed
  # …and the folders: left to folders_retry, which runs next and judges what it recreates (F3)
  if ! folded="$(folders_changed "${prev}" "${merged}" "${since}")"; then
    folders_unchecked "${words}" && after_failed
  elif [ -n "${folded}" ]; then
    pend=""; while read -r s old; do pend="${pend}${pend:+ }${s}:${old}"; done <<<"${folded}"
    old="$(st_get FOLDERS_PENDING)"
    if [ -n "${old}" ]; then
      [ "${old%% *}" -le "${since}" ] 2>/dev/null || since="${old%% *}"   # the later one: at worst one recreate too many
      for s in ${old#* }; do case " ${pend} " in *" ${s%%:*}:"*) ;; *) pend="${pend} ${s}" ;; esac; done
    fi
    st_set FOLDERS_PENDING "${since} ${pend}"
  fi
  st_set AFTER_PENDING ""
  return 0
}

# ── the host timer ────────────────────────────────────────────────────────────────────────────────
install_timer() {
  local sudo="" dir=/etc/systemd/system owner svc tim hsvc htim t
  # Inside a container (an agent's `./dgo run`, a follow cycle) the host's timer is not this run's to install: an
  # office operated only from containers enables the `follow-runner` app instead (platform-base/follow-runner, r030-205).
  if [ -f /.dockerenv ]; then
    # …said, though, when that means nothing follows here at all
    if [ -n "${FOLLOW}" ] && ! grep -q . <<<"$(docker ps -q --filter "name=^follow-runner-${DN}\$" 2>/dev/null)"; then
      say "${cy}DGO_FOLLOW=${FOLLOW} is declared, but this dgo runs in a container and no follow-runner app runs here — nothing follows it: \`dgo apps enable follow-runner\` (platform-base/follow-runner)${c0}"
    fi
    return 0
  fi
  if ! { command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; }; then
    [ -z "${FOLLOW}" ] || say "${cy}DGO_FOLLOW=${FOLLOW} is declared, but this host has no systemd — this office does not follow it${c0}"
    return 0
  fi
  if [ "$(id -u)" != 0 ]; then
    if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then sudo="sudo -n"
    else
      [ -z "${FOLLOW}" ] || say "${cy}DGO_FOLLOW=${FOLLOW} is declared, but installing its timer needs root or passwordless sudo — this office does not follow it${c0}"
      return 0
    fi
  fi
  # Installed whether or not the office follows: every cycle first recreates what a reboot left out of a shared network
  # namespace (office_heal), and only then, where DGO_FOLLOW is declared, follows (DGO-1393).
  owner="$(stat -c %U "${REPO_ROOT}" 2>/dev/null)" || owner=root
  # TimeoutStartSec above the heavy slot's own 3-hour wait, so a run that queued behind a build is not killed mid-take.
  # WorkingDirectory=-: systemd strips a value's trailing space, and a checkout's path may end in one (the MacBook's
  # does, and its engine's guest runs this): a directory it then cannot find is not fatal — dgo finds its own root.
  # ExecStart runs the checkout's command as it is when the timer fires: ./dgo, or the alias where a rollback put back a
  # release from before 0.4 (until cli-108). The path is written in literally, so no `$` reaches systemd's expansion.
  local fstart="/bin/sh -c '[ -f \"${REPO_ROOT}/dgo\" ] && exec \"${REPO_ROOT}/dgo\" follow; exec \"${REPO_ROOT}/bbox\" follow'"   # until cli-108
  local hstart="/bin/sh -c '[ -f \"${REPO_ROOT}/dgo\" ] && exec \"${REPO_ROOT}/dgo\" follow heal; exec \"${REPO_ROOT}/bbox\" follow heal'"   # until cli-108
  svc="$(printf '%s\n' '[Unit]' \
    "Description=DGO follow: heal what a reboot left behind$([ -n "${FOLLOW}" ] && echo ", and take ${FOLLOW} into ${BRANCH} when its gates are green") (scripts/follow.sh)" \
    'After=docker.service network-online.target' 'Wants=network-online.target' '' \
    '[Service]' 'Type=oneshot' "User=${owner}" "WorkingDirectory=-${REPO_ROOT}" \
    "ExecStart=${fstart}" 'Nice=10' 'TimeoutStartSec=6h')"   # cli-107: each office's own run rewrites it
  tim="$(printf '%s\n' '[Unit]' "Description=DGO follow, every 30 minutes (scripts/follow.sh)" '' \
    '[Timer]' 'OnBootSec=15min' 'OnUnitInactiveSec=30min' 'RandomizedDelaySec=5min' '' \
    '[Install]' 'WantedBy=timers.target')"
  # …and the heal on its own, soon after a boot. The follow timer waits 15 minutes so that a booting host is not
  # loaded with a take, and the door waited with it: the HP's dgo-link waited 45 minutes on 2026-11-05. The heal
  # only reads state when nothing is stale, so it runs 3 and 8 minutes after a boot. At 3 minutes the engine may
  # still be restoring containers; a recreate that could not yet join its namespace's owner is put right at 8. A heal
  # gets 12 minutes, and its dns_rejoin 9 of them for restarts instead of a cycle's 90 s: on 2026-12-13 the HP booted
  # with 80 containers that had no nameserver (the drop-in's 80 s ran out before WSL wrote the file), a restart costs
  # ~7.5 s, and the 3-minute heal of before was killed at 06:58 with 71 still stale — 47 were left for the 30-minute
  # cycles, two hours of no git route, no follow and four client links down. A trigger systemd drops while the service
  # still runs (8 minutes) is the same heal; the first cycle leaves at once while a heal holds the lock.
  hsvc="$(printf '%s\n' '[Unit]' \
    'Description=DGO heal: recreate what a reboot left out of a shared network namespace (scripts/follow.sh heal)' \
    'After=docker.service' '' \
    '[Service]' 'Type=oneshot' "User=${owner}" "WorkingDirectory=-${REPO_ROOT}" \
    'Environment=DNS_REJOIN_BUDGET_S=540' "ExecStart=${hstart}" 'Nice=10' 'TimeoutStartSec=12min')"
  htim="$(printf '%s\n' '[Unit]' 'Description=DGO heal, 3 and 8 minutes after a boot (scripts/follow.sh heal)' '' \
    '[Timer]' 'OnBootSec=3min' 'OnBootSec=8min' '' \
    '[Install]' 'WantedBy=timers.target')"
  if [ "$(cat "${dir}/${UNIT}.service" 2>/dev/null)" != "${svc}" ] || [ "$(cat "${dir}/${UNIT}.timer" 2>/dev/null)" != "${tim}" ] \
     || [ "$(cat "${dir}/${UNIT}-heal.service" 2>/dev/null)" != "${hsvc}" ] || [ "$(cat "${dir}/${UNIT}-heal.timer" 2>/dev/null)" != "${htim}" ]; then
    printf '%s\n' "${svc}" | ${sudo} tee "${dir}/${UNIT}.service" >/dev/null \
      && printf '%s\n' "${tim}" | ${sudo} tee "${dir}/${UNIT}.timer" >/dev/null \
      && printf '%s\n' "${hsvc}" | ${sudo} tee "${dir}/${UNIT}-heal.service" >/dev/null \
      && printf '%s\n' "${htim}" | ${sudo} tee "${dir}/${UNIT}-heal.timer" >/dev/null \
      && ${sudo} systemctl daemon-reload || { say "${cy}could not write the follow timer into ${dir}${c0}"; return 1; }
    say "follow timer installed: $([ -n "${FOLLOW}" ] && echo "${FOLLOW} → ${BRANCH}" || echo "heal only (DGO_FOLLOW is empty)"), every 30 minutes, and the heal 3 and 8 minutes after a boot, as ${owner}"
  fi
  for t in "${UNIT}" "${UNIT}-heal"; do
    ${sudo} systemctl is-enabled --quiet "${t}.timer" 2>/dev/null && ${sudo} systemctl is-active --quiet "${t}.timer" \
      || ${sudo} systemctl enable --now "${t}.timer" >/dev/null 2>&1 \
      || { say "${cy}could not enable ${t}.timer${c0}"; return 1; }
  done
  # …and the hourly progress measure: the office judges its own last hour and writes its one correction, with no
  # session watching (scripts/progress.py, DGO-3113). Its own unit, so a follow that is not declared still measures.
  [ ! -f "${REPO_ROOT}/scripts/progress.py" ] || python3 "$(npath "${REPO_ROOT}")/scripts/progress.py" install >/dev/null 2>&1 \
    || say "${cy}could not install the hourly progress timer (scripts/progress.py install)${c0}"
  # …and the release publisher's: the owner's «אשר ופרסם» publishes by itself where the release page is (DGO-3510)
  [ ! -f "${REPO_ROOT}/scripts/release/publish-approved.py" ] \
    || python3 "$(npath "${REPO_ROOT}")/scripts/release/publish-approved.py" install >/dev/null 2>&1 \
    || say "${cy}could not install the release publisher's timer (scripts/release/publish-approved.py install)${c0}"
  # …and the run clock's: a run whose window opened is started by the office itself (scripts/shabbat.py, DGO-3118)
  [ ! -f "${REPO_ROOT}/scripts/shabbat.py" ] || python3 "$(npath "${REPO_ROOT}")/scripts/shabbat.py" install >/dev/null 2>&1 \
    || say "${cy}could not install the run clock's timer (scripts/shabbat.py install)${c0}"
  # …and, in a WSL guest, its disk's: what the guest frees goes back to C: from inside, with no wsl.exe — the one thing
  # that cannot get in when memory is short, which is when C: filled (scripts/wsl/guest-trim.sh, DGO-3991)
  if grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null && [ -f "${REPO_ROOT}/scripts/wsl/guest-trim.sh" ]; then
    ${sudo} bash "${REPO_ROOT}/scripts/wsl/guest-trim.sh" install --office "${REPO_ROOT}" \
      || say "${cy}could not install the guest's disk trim (scripts/wsl/guest-trim.sh install)${c0}"
  fi
  install_dns_wait "${sudo}" || return 0   # said when it fails; the follow timer stands on its own
  install_engine_heal "${sudo}" || return 0
  install_engine_keep "${sudo}" || return 0
}

# The apps outlive their engine (DGO-4520). An engine without `live-restore` that crashes takes every container down on
# its way back up: 80 on the HP on 2026-12-28, 11 hours dark. With it they go on running while systemd brings the engine
# back, and there is nothing to heal. Reloaded, never restarted: the engine takes this one on a reload. The file's other
# keys stay; a file that says `false` is a person's choice and stays too; a swarm refuses it. An engine that did not take
# it gets its file back.
install_engine_keep() {
  local sudo="$1" conf="${DGO_ENGINE_CONF:-/etc/docker/daemon.json}" text="" want rc=0 i had="" back
  [ -n "$(systemctl list-unit-files docker.service --no-legend 2>/dev/null)" ] || return 0   # no engine unit on this host
  # on already, a swarm, or an engine that does not answer now (the next run asks again)
  [ "$(docker info -f '{{.LiveRestoreEnabled}} {{.Swarm.LocalNodeState}}' 2>/dev/null)" = "false inactive" ] || return 0
  conf="$(${sudo} readlink -f "${conf}" 2>/dev/null || printf '%s' "${conf}")"
  # one that is there and cannot be read is never written over
  if ${sudo} test -e "${conf}"; then had=1; text="$(${sudo} cat "${conf}")" || return 1; fi
  want="$(printf '%s' "${text}" | python3 -c '
import json, sys
text = sys.stdin.read()
conf = json.loads(text) if text.strip() else {}
if conf.get("live-restore") is False:
    sys.exit(3)
conf["live-restore"] = True
print(json.dumps(conf, indent=2, ensure_ascii=False))' 2>/dev/null)" || rc=$?
  [ "${rc}" != 3 ] || return 0
  [ "${rc}" = 0 ] || { say "${cy}${conf} is not JSON the engine can read — the apps would still fall with it${c0}"; return 1; }
  [ -z "${had}" ] || ${sudo} cp -p "${conf}" "${conf}.before-live-restore" || return 1
  # written beside it and moved over it: a full disk leaves the engine its own whole file, never half of one, which an
  # engine refuses to start on
  ${sudo} mkdir -p "$(dirname "${conf}")" && { [ -z "${had}" ] || ${sudo} cp -p "${conf}" "${conf}.new"; } \
    && printf '%s\n' "${want}" | ${sudo} tee "${conf}.new" >/dev/null && ${sudo} mv -f "${conf}.new" "${conf}" \
    || { ${sudo} rm -f "${conf}.new"; say "${cy}could not write ${conf} — it is as it was, and the apps would still fall with the engine${c0}"; return 1; }
  ${sudo} systemctl reload docker.service >/dev/null 2>&1 || true
  for i in 1 2 3 4 5 6 7 8 9 10; do
    [ "$(docker info -f '{{.LiveRestoreEnabled}}' 2>/dev/null)" = true ] \
      && { say "the apps now go on running when the engine crashes or restarts (live-restore, ${conf})"; return 0; }
    sleep 1
  done
  back="is as it was"
  if [ -n "${had}" ]; then
    ${sudo} cp -p "${conf}.before-live-restore" "${conf}.new" && ${sudo} mv -f "${conf}.new" "${conf}" \
      || { ${sudo} rm -f "${conf}.new"; back="still asks for it"; }
  else ${sudo} rm -f "${conf}"; fi
  ${sudo} systemctl reload docker.service >/dev/null 2>&1 || true
  say "${cy}the engine did not take live-restore — ${conf} ${back}, and the apps would still fall with it${c0}"
  return 1
}

# The heal follows every START of the engine, not only a boot (DGO-4520): systemd brings a crashed engine back in half a
# minute, and the heal's timer counts from the boot. --no-block: the heal is ordered after docker.service, so a start
# that waited for it here would wait for itself. A drop-in, read by the engine's next start; nothing is restarted for it.
install_engine_heal() {
  local sudo="$1" d="${DGO_DNS_WAIT_DIR:-/etc/systemd/system/docker.service.d}" want
  [ -n "$(systemctl list-unit-files docker.service --no-legend 2>/dev/null)" ] || return 0   # no engine unit on this host
  want="$(printf '%s\n' '# Written by scripts/follow.sh (install_engine_heal, DGO-4520): each start of the engine is followed by the' \
    '# heal, which starts again what the engine stopped on its way up (lib.sh engine_rejoin).' \
    '[Service]' "ExecStartPost=-/bin/systemctl --no-block start ${UNIT}-heal.service")"
  [ "$(cat "${d}/30-${UNIT}-heal.conf" 2>/dev/null)" = "${want}" ] && return 0
  ${sudo} mkdir -p "${d}" && printf '%s\n' "${want}" | ${sudo} tee "${d}/30-${UNIT}-heal.conf" >/dev/null \
    && ${sudo} systemctl daemon-reload \
    || { say "${cy}could not write the heal after the engine's start into ${d}${c0}"; return 1; }
  say "the heal now follows every start of the engine: ${d}/30-${UNIT}-heal.conf"
}

# The engine starts after the host has a nameserver (DGO-3095). The engine hands each container the host's
# /etc/resolv.conf as it is when the container STARTS (lib.sh dns_rejoin), and it restores every container the moment
# it starts. On WSL the file is written by WSL's own init, not by a unit docker.service can be ordered after: on
# 2026-12-08 the HP's engine brought 77 containers back 12 s after the boot, before the file existed, and every one of
# them resolved no name outside the office for 32 hours. So the engine waits for a `nameserver` line — 80 seconds at
# most, then it starts anyway (a host whose network is down for a day still gets its office; dns_rejoin restarts what
# started without one, 3 and 8 minutes after the boot and in every cycle). 80, under systemd's default 90 s start
# timeout: the `-` forgives a failed wait, not a timed-out one, and a distribution's unit may not set TimeoutStartSec=0
# as docker-ce's does. Where the host's resolver is local (systemd-resolved's stub, a server's static file) the line is
# there from the start and the wait costs nothing. A drop-in, so the package's own unit is never edited.
install_dns_wait() {
  local sudo="$1" d="${DGO_DNS_WAIT_DIR:-/etc/systemd/system/docker.service.d}" want   # a seam for test_dns_rejoin.py
  [ -n "$(systemctl list-unit-files docker.service --no-legend 2>/dev/null)" ] || return 0   # no engine unit on this host
  want="$(printf '%s\n' '# Written by scripts/follow.sh (install_dns_wait, DGO-3095): the engine waits up to 80 s for a nameserver,' \
    '# so the containers it restores at boot get an upstream (lib.sh dns_rejoin heals any that did not).' \
    '[Service]' \
    "ExecStartPre=-/bin/sh -c 'timeout 80 sh -c \"until grep -qs ^nameserver /etc/resolv.conf; do sleep 1; done\" || echo \"no nameserver in /etc/resolv.conf after 80 s: the engine starts anyway\"'")"
  [ "$(cat "${d}/20-dgo-nameserver.conf" 2>/dev/null)" = "${want}" ] && return 0
  ${sudo} mkdir -p "${d}" && printf '%s\n' "${want}" | ${sudo} tee "${d}/20-dgo-nameserver.conf" >/dev/null \
    && ${sudo} systemctl daemon-reload \
    || { say "${cy}could not write the engine's wait for a nameserver into ${d}${c0}"; return 1; }
  say "the engine now waits for a nameserver before it starts (up to 80 s, from the next boot): ${d}/20-dgo-nameserver.conf"
}

# ── A DECLARED HOLD (DGO-2126; the owner's #1949, «ניהול עדכונים מאורגן») ──────────────────────────────────────────
# A client office was held only by emptying DGO_FOLLOW, and `status` then said «not following»: nobody could tell a hold
# from an office never set up, and a release had every client's timer stopped by hand. .env declares one now:
# DGO_FOLLOW_HOLD=<the reason, in words>[ until <UTC ISO time>]. With `until` it ends by itself at that time; without,
# it lasts until it is released — «by hand». `dgo follow hold "<reason>" [--until <time>]` and `dgo follow release`
# write it through lib.sh's .env writer, so it survives every restart. While it holds, a cycle heals and closes the
# services' row it can, and takes NOTHING: no fetch, no merge, no take, no settling of an open take, no rebuild or
# recreate an earlier take left (each of those moves the office). It says «held: <reason> (until … | by hand)» once in
# the log and once in a row of its own (follow:hold:<office>), which the first cycle that finds the hold over closes;
# each held cycle's state line is LAST_RESULT=held, with HOLD and HOLD_UNTIL for the herd. An `until` that is no time
# holds by hand, said: holding is the safe side of a typo.
hold_time() {   # <ISO time> → «<the UTC time, canonical> <seconds left>»; fails when it is no time (a naive one is UTC)
  python3 -c 'import datetime, sys
s = sys.argv[1]
if s[-1:] in ("Z", "z"):
    s = s[:-1] + "+00:00"
try:
    t = datetime.datetime.fromisoformat(s)
except ValueError:
    sys.exit(1)
if t.tzinfo is None:
    t = t.replace(tzinfo=datetime.timezone.utc)
t = t.astimezone(datetime.timezone.utc)
print(t.strftime("%Y-%m-%dT%H:%M:%SZ" if t.second else "%Y-%m-%dT%H:%MZ"), int(t.timestamp()) - int(sys.argv[2]))' \
    "$1" "$(date -u +%s)" 2>/dev/null
}
hold_parse() {   # <the declared value> → H_REASON, and H_UNTIL (UTC) with H_LEFT (seconds), or H_BAD (an `until` that is
  # no time); 0 while it holds, 1 when none is declared or its time has passed
  local v="$1" p tok out
  H_REASON="" H_UNTIL="" H_LEFT="" H_BAD=""
  v="${v#"${v%%[![:space:]]*}"}"; v="${v%"${v##*[![:space:]]}"}"   # the ends only, as VIA_PROBE
  [ -n "${v}" ] || return 1
  H_REASON="${v}" p=" ${v}"
  case "${p}" in
    *" until "*)
      tok="${p##* until }"
      case "${tok}" in
        ''|*[[:space:]]*) ;;   # «until the client says»: words of the reason, not its end
        *) H_REASON="${p% until *}"; H_REASON="${H_REASON# }"; H_REASON="${H_REASON%"${H_REASON##*[![:space:]]}"}"
           [ -n "${H_REASON}" ] || H_REASON="no reason given"
           if out="$(hold_time "${tok}")"; then H_UNTIL="${out% *}"; H_LEFT="${out##* }"; else H_BAD="${tok}"; fi ;;
      esac ;;
  esac
  [ -z "${H_UNTIL}" ] || [ "${H_LEFT}" -gt 0 ] || return 1
  return 0
}
hold_says() {   # the parsed hold in one line: «<reason> (until <time> | by hand)»
  if [ -n "${H_UNTIL}" ]; then printf '%s (until %s)' "${H_REASON}" "${H_UNTIL}"
  elif [ -n "${H_BAD}" ]; then printf '%s (by hand: its until «%s» is no UTC ISO time)' "${H_REASON}" "${H_BAD}"
  else printf '%s (by hand)' "${H_REASON}"; fi
}
hold_left() {   # H_LEFT → «5 h», or «40 min» under an hour
  if [ "${H_LEFT}" -ge 3600 ]; then printf '%s h' $((H_LEFT / 3600)); else printf '%s min' $(((H_LEFT + 59) / 60)); fi
}
held() {   # the cycle of a held office: nothing taken — said once in the log and in its row, and in every cycle's line
  local says; says="$(hold_says)"
  say "held: ${says} — nothing is fetched, merged, taken or rebuilt (\`dgo follow release\` ends it)"
  [ "${DRY}" = 1 ] && return 0
  if [ "$(st_get HOLD_SAID)" != "${says}" ]; then logline "held: ${says}"; st_set HOLD_SAID "${says}"; fi
  if [ "$(st_get HOLD_TOLD)" != "${says}" ]; then
    post_notice info "העדכון העצמי מושהה — ${OFFICE}" \
      "held: ${says}. While it holds, no follow cycle fetches, merges, takes or rebuilds anything of ${FOLLOW}; the heal goes on. \`dgo follow status\` shows it, and \`dgo follow release\` ends it$([ -z "${H_UNTIL}" ] || printf ' before its time')." \
      "hold:${OFFICE}" "The self-update is on hold — ${OFFICE}" && st_set HOLD_TOLD "${says}"
  fi
  st_set LAST_AT "$(date -u '+%F %T UTC')" LAST_RESULT held LAST_DETAIL "${says}" HOLD "${H_REASON}" HOLD_UNTIL "${H_UNTIL}"
}
hold_over() {   # a cycle the hold no longer stops: a hold it said has ended — said once, and its row closed
  [ "${DRY}" = 1 ] && return 0
  local said told why
  said="$(st_get HOLD_SAID)"; told="$(st_get HOLD_TOLD)"
  [ -n "${said}${told}" ] || return 0
  if [ -n "${H_UNTIL}" ]; then why="its time passed (until ${H_UNTIL})"; else why="released"; fi
  if [ -n "${said}" ]; then
    logline "hold ended: ${said} — ${why}"
    # the days it held were no cycles «put off»: finish() counts those from here (HOLD_ENDED)
    st_set HOLD_SAID "" HOLD "" HOLD_UNTIL "" HOLD_ENDED "$(date +%s)"
  fi
  if [ -n "${told}" ]; then
    post_notice info "המשרד מתעדכן שוב לבד — ${OFFICE}" "hold ended: ${told} — ${why}. The follow cycles take ${FOLLOW} again." \
      "hold:${OFFICE}" "The office updates by itself again — ${OFFICE}" && st_set HOLD_TOLD ""
  fi
  return 0
}
hold_verb() {   # "<reason>" [--until <UTC ISO time>] — the hold declared in .env (lib.sh env_set), read back, and said
  local reason="" until="" value was out rc
  local use='usage: dgo follow hold "<the reason, in words>" [--until <UTC ISO time, e.g. 2026-11-29T18:00Z>]'
  while [ $# -gt 0 ]; do
    case "$1" in
      --until) [ $# -ge 2 ] || die "${use}"; until="$2"; shift 2 ;;
      --until=*) until="${1#--until=}"; shift ;;
      -*) die "${use}" ;;
      *) [ -z "${reason}" ] || die "${use} — the reason is ONE argument: quote it"; reason="$1"; shift ;;
    esac
  done
  reason="${reason#"${reason%%[![:space:]]*}"}"; reason="${reason%"${reason##*[![:space:]]}"}"
  [ -n "${reason}" ] || die "${use}"
  # written in single quotes: a shell that sources .env reads one value, compose takes it as it is, and read_env would
  # resolve a ${…} in it
  case "${reason}" in *\'*|*$'\n'*|*$'\r'*|*'${'*) die "follow: NOTHING was held — a reason is words on one line, without ' or \${: «${reason}»" ;; esac
  value="${reason}"
  if [ -n "${until}" ]; then
    out="$(hold_time "${until}")" || die "follow: NOTHING was held — «${until}» is no UTC ISO time (e.g. 2026-11-29T18:00Z)"
    value="${reason} until ${out% *}"
  fi
  hold_parse "${value}"; rc=$?
  [ -z "${H_BAD}" ] || die "follow: NOTHING was held — «${value}» ends in «until ${H_BAD}», which is no UTC ISO time: give the end with --until"
  [ "${rc}" = 0 ] || die "follow: NOTHING was held — its end, ${H_UNTIL}, has passed"
  was="$(read_env_value DGO_FOLLOW_HOLD)"
  env_set DGO_FOLLOW_HOLD "'${value}'" || die "follow: NOTHING was held — ${REPO_ROOT}/.env could not be written (above)"
  [ "$(read_env_value DGO_FOLLOW_HOLD)" = "${value}" ] \
    || die "follow: .env now reads DGO_FOLLOW_HOLD as «$(read_env_value DGO_FOLLOW_HOLD)», not «${value}» — look at it"
  say "follow: held — $(hold_says), written to .env as DGO_FOLLOW_HOLD${was:+ in place of «${was}»}. From the next cycle none fetches, merges, takes or rebuilds anything$([ -z "${H_UNTIL}" ] || printf ' until %s' "${H_UNTIL}"); the heal goes on. \`dgo follow release\` ends it."
  [ -n "${FOLLOW}" ] || say "(DGO_FOLLOW is empty: this office does not follow anyway)"
}
release_verb() {   # the hold's line removed from .env (lib.sh env_unset), and said; with none declared, nothing changes
  local was rc
  if [ -z "${HOLD_DECL//[[:space:]]/}" ]; then
    say "follow: no hold is declared$(grep -q '^DGO_FOLLOW_HOLD=' "${REPO_ROOT}/.env" 2>/dev/null && printf ' (DGO_FOLLOW_HOLD is empty)') — nothing changed"
    return 0
  fi
  hold_parse "${HOLD_DECL}"; rc=$?
  was="$(hold_says)"
  env_unset DGO_FOLLOW_HOLD || die "follow: NOTHING was released — ${REPO_ROOT}/.env could not be written (above)"
  ! grep -q '^DGO_FOLLOW_HOLD=' "${REPO_ROOT}/.env" || die "follow: .env still declares DGO_FOLLOW_HOLD — look at it"
  if [ "${rc}" = 0 ]; then
    say "follow: released — the hold «${was}» is removed from .env; the next cycle follows ${FOLLOW:-nothing (DGO_FOLLOW is empty)} again"
  else
    say "follow: the hold «${was}» had already ended — its line is removed from .env"
  fi
}

status() {
  local behind="?" timer="not installed"
  say "declared: DGO_FOLLOW=${FOLLOW:-<empty: not following>}  DGO_BRANCH=${BRANCH:-<empty>}  gates: ${GATES}${VIA:+  via: the git app of $(via_names)}"
  # …and a hold beside it: a held office is visibly not one that does not follow
  if hold_parse "${HOLD_DECL}"; then
    if [ -n "${H_UNTIL}" ]; then say "hold: ${H_REASON} — until ${H_UNTIL} ($(hold_left) left)"
    else say "hold: ${H_REASON} — by hand${H_BAD:+ (its until «${H_BAD}» is no UTC ISO time)}"; fi
  elif [ -n "${H_UNTIL}" ]; then
    say "hold: ended at ${H_UNTIL} — «${H_REASON}» holds no more (\`dgo follow release\` removes its line from .env)"
  fi
  if [ -n "${FOLLOW}" ] && git rev-parse -q --verify "refs/remotes/origin/${FOLLOW}" >/dev/null; then
    behind="$(git rev-list --count "HEAD..origin/${FOLLOW}")"
  fi
  if [ -n "${FOLLOW}" ]; then
    say "HEAD $(short HEAD) on $(git rev-parse --abbrev-ref HEAD) — ${behind} commit(s) of origin/${FOLLOW} not in it (as of the last fetch)"
  else
    say "HEAD $(short HEAD) on $(git rev-parse --abbrev-ref HEAD) — it follows nothing, so there is no branch to be behind"
  fi
  # The timer is monotonic (OnUnitInactiveSec), and a monotonic timer's NextElapseUSecRealtime is EMPTY: Exampleu said
  # «active, next: » on 2026-12-12. list-timers prints the next elapse as a date for either kind («-» when none, «n/a»
  # on an older systemd, Debian 12's 252).
  command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet "${UNIT}.timer" 2>/dev/null \
    && timer="active, next: $(systemctl list-timers --all --no-legend "${UNIT}.timer" 2>/dev/null \
      | awk '$1 == "-" || $1 == "n/a" { print "none"; exit } { print $1, $2, $3, $4; exit }')"
  # an office operated from containers runs its cycles from the `follow-runner` app instead (r030-205)
  docker ps -q --filter "name=^follow-runner-${DN}\$" 2>/dev/null | grep -q . \
    && timer="${timer}; the follow-runner app runs (follow-runner-${DN})"
  say "timer: ${timer}"
  say "last cycle: $(st_get LAST_AT) $(st_get LAST_RESULT) — $(st_get LAST_DETAIL)"
  [ -z "$(st_get LAST_VIA)" ] || say "last fetched through the git app of $(st_get LAST_VIA)"
  [ -z "$(st_get TAKING)" ] || say "a take is open: $(st_get TAKING) (merged: $(st_get MERGED))"
  if [ -n "$(st_get FAILED_TARGET)" ]; then
    # The sentence must be the rule the take actually keeps (take(), below): the same target is tried again as soon
    # as the office's HEAD moves, and only a HEAD that has not moved waits for a newer green. Measured 2026-12-10: the
    # HP's HEAD was 80bf79ffc while the refusal recorded 3cd6656ff, so the next cycle would retry — and `follow status`
    # still said «not taken again until … hp-dgo moves past 3cd6656ff (a conflict)», a rule that commitment is not on
    # the line at all (it is a pre-rewrite commit). The line lied about the guard; the night's manager chased it.
    # …and an UNHEALTHY take has its own rule (one retry after DGO_FOLLOW_RETRY_H, DGO-2159), and no FAILED_HEAD: it
    # fell into «on a conflict … tries it again» below, which take() never does for it (2026-12-13).
    local fh ft; fh="$(st_get FAILED_HEAD)"; ft="$(st_get FAILED_TARGET)"
    if [ "$(st_get FAILED_KIND)" = unhealthy ]; then
      if [ "$(st_get FAILED_RETRIED)" = "${ft}" ]; then
        say "$(short "${ft}") left the office unhealthy ($(st_get FAILED_AT)) and its one retry did too — not taken again until a newer one is green"
      else
        say "$(short "${ft}") left the office unhealthy ($(st_get FAILED_AT)) — tried again once, ${DGO_FOLLOW_RETRY_H:-6} h after that"
      fi
    elif [ "$(st_get FAILED_KIND)" = names ] && [ "${fh}" = "$(git rev-parse HEAD)" ]; then
      say "$(short "${ft}") removes a name an app here uses (refused $(st_get FAILED_AT)), and $(git rev-parse --abbrev-ref HEAD) has not moved since: a session must mend the app on it, then the next cycle tries again"
    elif [ -n "${fh}" ] && [ "${fh}" = "$(git rev-parse HEAD)" ]; then
      say "$(short "${ft}") conflicts with $(git rev-parse --abbrev-ref HEAD) (refused $(st_get FAILED_AT)), which has not moved since: a session must merge it by hand — a newer one conflicts again while the branch keeps its side (DGO-4109)"
    elif [ -z "${fh}" ]; then
      say "not taken again until a newer one is green: $(short "${ft}") was refused ($(st_get FAILED_AT))"
    else
      say "$(short "$(st_get FAILED_TARGET)") was refused ($(st_get FAILED_AT)) $([ "$(st_get FAILED_KIND)" = names ] && echo "over a name an app here uses" || echo "on a conflict"), and $(git rev-parse --abbrev-ref HEAD) has moved since ($(short "${fh}") → $(short HEAD)) — the next cycle tries it again"
    fi
  fi
}

# THE TAKE ON «כל מקביל» (C25, the manager's 8.6). The office's concurrency view names every heavy thing that runs and
# why — all but the take, which showed there only as a docker span of follow-cycle-* with no reason, and the take is what
# broke ./dgo twice. So a take pushes ONE span of its own, upserted by its id (follow:<office>), to any-concurrency's
# ingest — the URL and shape of browser42's reaper (apps/browser42/reaper.py span_push): its stage and why, closed by
# the cycle's own line (finish), or when the cycle ends. A span never fails or slows a take: 1.5 s at most, every error
# swallowed (a host-run cycle, where the name does not resolve, included), and none on a dry run.
SPAN_URL="${ANY_CONCURRENCY_SPANS_URL:-http://any-concurrency:8080/ingest/span}"
SPAN_S="" SPAN_OPEN=0 SPAN_LABEL=""   # the take's span: its start (unix ms), whether it is open, and its last stage
span_ms() { local t; t="$(date +%s%3N 2>/dev/null)"; case "${t}" in ''|*[!0-9]*) echo "$(( $(date +%s) * 1000 ))" ;; *) echo "${t}" ;; esac; }
span_str() { local s="$1"; s="${s//\\/\\\\}"; s="${s//\"/\\\"}"; s="${s//[$'\n\r\t']/ }"; printf '"%s"' "${s}"; }
span() {   # stage [status] — the take's span, the stage its label and reason: running, or how it ended
  [ "${DRY}" = 1 ] && return 0
  [ -n "${SPAN_S}" ] || return 0
  local now st="${2:-running}" end=""
  now="$(span_ms)"
  [ "${st}" = running ] && SPAN_OPEN=1 || { SPAN_OPEN=0; end=",\"e\":${now}"; }
  SPAN_LABEL="$1"
  printf '{"id":%s,"src":"follow","svc":"follow-take","svcid":"follow-take","label":%s,"status":"%s","s":%s%s,"d":%s,"meta":{"kind":"take","office":%s,"reason":%s}}\n' \
    "$(span_str "follow:${OFFICE}")" "$(span_str "🔀 follow ${OFFICE}: ${1}")" "${st}" "${SPAN_S}" "${end}" "$((now - SPAN_S))" \
    "$(span_str "${OFFICE}")" "$(span_str "$1")" | span_send
  return 0
}
span_send() {   # the span on stdin → the ingest (DGO_FOLLOW_SPAN_CMD: a test's stub); never fails, 1.5 s at most
  if [ -n "${DGO_FOLLOW_SPAN_CMD:-}" ]; then "${DGO_FOLLOW_SPAN_CMD}" >/dev/null 2>&1 || true; return 0; fi
  command -v curl >/dev/null 2>&1 || { cat >/dev/null; return 0; }
  curl -sS -o /dev/null -m 1.5 --connect-timeout 1 -H 'Content-Type: application/json' --data-binary @- "${SPAN_URL}" \
    >/dev/null 2>&1 || true
}
span_end() {   # the EXIT trap: a span still open when the cycle ends is closed with the stage it reached
  [ "${SPAN_OPEN}" = 1 ] || return 0
  span "the cycle ended at: ${SPAN_LABEL}" canceled
}

finish() {   # result detail — the cycle's one line, in the state and the log
  local now since ended; now="$(date +%s)"
  [ "${DRY}" = 1 ] && { say "$1: $2"; return 0; }
  # …and the line closes the take's span, if one is open (span)
  if [ "${SPAN_OPEN}" = 1 ]; then
    case "$1" in took|current) span "$1 — $2" success ;; skipped|waiting) span "$1 — $2" canceled ;; *) span "$1 — $2" error ;; esac
  fi
  st_set LAST_AT "$(date -u '+%F %T UTC')" LAST_RESULT "$1" LAST_DETAIL "$2"
  logline "$1 $2"
  case "$1" in skipped|current|waiting) ;; *) say "$1: $2" ;; esac
  case "$1" in
    current|took) st_set CURRENT_EPOCH "${now}" ;;
    skipped)
      # A cycle that is only ever put off (the slot, the disk, a fetch or a gate run that cannot be read) is how an
      # office falls behind without a word: after a day of it the owner is told — unless a row about a real failure
      # is already open (it stays the one he reads), and in a text that does not change per cycle.
      since="$(st_get CURRENT_EPOCH)"
      [ -n "${since}" ] || { st_set CURRENT_EPOCH "${now}"; since="${now}"; }
      # …never across a declared hold: the days it held were no cycle put off (HOLD_ENDED, hold_over)
      ended="$(st_get HOLD_ENDED)"; [ -z "${ended}" ] || [ "${ended}" -le "${since}" ] || since="${ended}"
      [ $((now - since)) -lt "${DGO_FOLLOW_STALE_S:-86400}" ] || [ -n "$(st_get NOTICE)" ] \
        || tell "המשרד לא התעדכן מ-${FOLLOW} יותר מיממה — ${OFFICE}" "Since $(date -u -d "@${since}" '+%F %T UTC' 2>/dev/null || echo "${since}"), every follow cycle was put off. The last reason is in \`dgo follow status\` and data/follow/log." \
             "The office has not updated from ${FOLLOW} for more than a day — ${OFFICE}" ;;
  esac
  # the Updates check this cycle owes (UPDATES_DUE), once, after its one line: what it reads is what the cycle left
  [ "${UPDATES_DUE:-}" != 1 ] || { UPDATES_DUE=""; updates_check; }
}

# ── a take: one ref into the office branch, verified or undone ─────────────────────────────────────
moved_on_top() {   # target — the take stays open (sticky) until a session clears it; ONE text wherever it is found
  tell "עדכון נעצר: הענף זז בזמן העדכון — ${OFFICE}" "The take of $(short "$1") into ${BRANCH} was not finished: a commit landed on top of it meanwhile, which nothing checked, so nothing was pushed or rolled back. A session must check ${BRANCH}, then run \`dgo follow clear\`." \
    "Update stopped: the branch moved during the update — ${OFFICE}"
  finish blocked "HEAD moved on top of the open take of $(short "$1")"
}
reset_keep() {   # <commit> — `git reset --keep`, and what it rewrote stays the checkout owner's (no git hook runs on a
  # reset, and this cycle runs as root: scripts/checkout-owner.sh, DGO-1324)
  local before; before="$(git rev-parse HEAD)" || return 1
  state_kept "$1" git reset -q --keep "$1" || return 1   # back from a take that untracked the office's state (C18)
  git diff --name-only --no-renames -z "$1" "${before}" 2>/dev/null \
    | bash "${REPO_ROOT}/scripts/checkout-owner.sh" restore 2>/dev/null || true
}
merge_abort() {   # `git merge --abort`, and what the merge and the abort wrote stays the owner's (no hook runs on either:
  # the merge failed, and an abort is a reset). HEAD..MERGE_HEAD is a superset of what they touched.
  # ANOTHER WRITER'S INDEX LOCK (DGO-2637). git refuses an abort while .git/index.lock exists, and on 2026-11-28 at
  # 10:27 a session's `git add` held it the moment the HP's cycle aborted: the checkout stayed mid-merge, conflict markers
  # in dgo and follow.sh, until a session aborted it by hand at ~10:31. That lock is its writer's, held for seconds: the
  # abort waits for it to go, looking every second up to LOCK_WAIT, and tries again. It never removes it — a writer at
  # work holds it; a dead writer's is stale_locks', at the next cycle.
  local touched gd err waited=0; touched="$(git diff --name-only --no-renames -z HEAD MERGE_HEAD 2>/dev/null | base64 -w0)"
  gd="$(git rev-parse --absolute-git-dir)" || return 1
  # its conflict on the office's state settled, untracked (C18); git's own words kept (stderr only), to know a lock's
  until { err="$(state_kept HEAD git merge --abort 2>&1 >&3 3>&-)"; } 3>&1; do
    { [ -e "${gd}/index.lock" ] || grep -q 'index\.lock' <<<"${err}"; } && [ "${waited}" -lt "${LOCK_WAIT}" ] \
      || { [ -z "${err}" ] || printf '%s\n' "${err}" >&2; [ "${waited}" = 0 ] || logline "the merge's abort waited ${waited}s for .git/index.lock, and failed"; return 1; }
    sleep 1; waited=$((waited + 1))
  done
  if [ "${waited}" -gt 0 ]; then
    say "the merge's abort waited ${waited}s for another writer's .git/index.lock — aborted"
    logline "the merge's abort waited ${waited}s for another writer's .git/index.lock — aborted"
  fi
  printf '%s' "${touched}" | base64 -d | bash "${REPO_ROOT}/scripts/checkout-owner.sh" restore 2>/dev/null || true
}
rollback() {   # prev merged target why — back to the commit before the take, which was never pushed
  local prev="$1" merged="$2" tgt="$3" why="$4" rc=0 still
  st_set WHY "${why}"              # a refused rollback is retried by the next cycle, and says the same
  if [ "$(git rev-parse HEAD)" != "${merged}" ]; then moved_on_top "${tgt}"; return 1; fi
  if ! reset_keep "${prev}" 2>/dev/null; then
    # which local changes stopped it — a path changed here that the take also moved — named, so the writer is known (C5:
    # the HP, 2026-11-27 23:43Z, said only «refused», and nobody could tell whose edit held it on an unhealthy take)
    local held; held="$(comm -12 <(git diff --name-only HEAD 2>/dev/null | sort -u) <(git diff --name-only "${prev}" HEAD 2>/dev/null | sort -u) | head -5 | paste -sd, - | sed 's/,/, /g')"
    tell "עדכון נכשל ולא חזר אחורה — ${OFFICE}" "Taking $(short "${tgt}") into ${BRANCH} left the office unhealthy (${why}), and going back to $(short "${prev}") was refused by git (local changes in the files it moves${held:+: ${held}}). Each cycle tries again; a session can look at \`git status\`." \
      "Update failed and was not rolled back — ${OFFICE}"
    finish failed "$(short "${tgt}") unhealthy, and the rollback was refused${held:+ — local changes in ${held}}"; return 1
  fi
  # FAILED_KIND unhealthy: a take that RAN and left the office unhealthy (a build deadline, a slow start) — the one kind
  # take() tries again, once (DGO-2159). FAILED_RETRIED holds the target already retried (take() clears FAILED_TARGET
  # when it retries, so the target itself is the mark): this same target failing again keeps it, and waits.
  local retried=""; [ "$(st_get FAILED_RETRIED)" = "${tgt}" ] && retried="${tgt}"
  st_set FAILED_TARGET "${tgt}" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD "" FAILED_KIND unhealthy FAILED_RETRIED "${retried}"
  office_run rollback || rc=$?
  # a RELEASE that failed is said in the group too, once (release_gate named it): the owner chose it there
  if [ -n "${REL_VER}" ]; then
    local was; was="$(version_at "${prev}")"; was="${was:-$(short "${prev}")}"
    group_say "העדכון ל-${REL_VER} נכשל, והלשכה חזרה ל-${was}: ${why}. הוא ינוסה שוב פעם אחת בעוד ${DGO_FOLLOW_RETRY_H:-6} שעות, ואחר כך מחכה לגרסה חדשה יותר או לבחירה אחרת ביישום «עדכונים»." \
      "The update to ${REL_VER} failed, and this DGO is back on ${was}: ${why}. It is tried once more in ${DGO_FOLLOW_RETRY_H:-6} hours, then it waits for a newer version or another choice in the app «Updates»."
  fi
  # the copy this take took is the one nobody can re-create: the retention keeps it BROKEN_DAYS, not RETENTION_DAYS
  # (DGO-3006 — `mark` writes it into the copy's own manifest, and a failure here costs that window and nothing else)
  # npath: python.exe is a native binary and cannot open an MSYS-form /c/Users/... path, so on Windows this line
  # never recorded the marker (G10 DGO-3095)
  python3 "$(npath "${REPO_ROOT}")/scripts/pre-update-backup.py" mark --commit "${merged}" >>"$(npath "${STATE_DIR}")/log" 2>&1 \
    || logline "mark: could not record that $(short "${merged}") was unhealthy"
  TAKE_PREV="" TAKE_MERGED=""   # back on prev: nothing the take did is "retired" any more
  # a REPORT of what is still down, not a verdict: nothing is spared here — «healthy again» must never be said over a
  # service that ran before and is down now, whatever it leans on (the second reader, 2026-11-11)
  still="$(settle)" && still="$(LOST_SPARE=0 lost "$(st_get BEFORE | tr ';' '\n')" "${still}")" || still="the services cannot be read"
  st_set TAKING "" MERGED "" BEFORE "" WHY ""
  tell "עדכון ${FOLLOW} נכשל והוחזר — ${OFFICE}" "$(short "${tgt}") left the office unhealthy (${why}), so ${BRANCH} is back at $(short "${prev}")$( [ -z "${still}" ] && [ "${rc}" = 0 ] && echo ', healthy again' || echo "; still not healthy: ${still//$'\n'/, }${still:+ }(dgo run exit ${rc})"). It is not taken again until a newer one is green. Logs: data/follow/." \
    "Update of ${FOLLOW} failed and was rolled back — ${OFFICE}"
  # the log's line says what the notice says: whole again or what is still down (C5: data/follow/log read alone could not
  # tell the Dell's rollback of 11-11, «up, with problems», from the HP's of 11-14, «up»)
  finish failed "$(short "${tgt}") unhealthy, rolled back to $(short "${prev}")$( [ -z "${still}" ] && [ "${rc}" = 0 ] && echo ', healthy again' || echo "; still not healthy: ${still//$'\n'/, }${still:+ }(dgo run exit ${rc})")"
  return 1
}

# A conflicted path the office never changed itself. Its version HERE is a version origin/DGO_FOLLOW itself had at some
# point: it came in by CONTENT (a cherry-pick, the release line carrying an office's branch), not by a merge, so the merge
# base never moved and every later change to that file conflicts again (vps1-dgo, 2026-11-03: carried into dgo-stable by
# content, then add/add on scripts/follow.sh at the next take). Such a path holds no change of the office's own, so
# DGO_FOLLOW's version wins; a path the office DID change — a blob dgo-stable never had — stops the take as before.
carried() {   # path target → 0 when HEAD's version of the path (mode and blob) is one the target's side had SINCE the base
  # Since the merge base, and up to the target only: content carried FROM an office lands on DGO_FOLLOW after the base,
  # while an office that reverted a file to an OLD dgo-stable version on purpose holds a version from before it — its
  # own change, which must stop the take (the second reader). The office's desired state is never "carried": dgo-stable
  # has held other offices' platform.state.yaml, and this office's own must not be swapped for one.
  local ours base c
  [ "$1" = platform.state.yaml ] && return 1
  ours="$(git --literal-pathspecs ls-tree HEAD -- "$1" | cut -f1 | awk '{print $1, $3}')"
  [ -n "${ours}" ] || return 1                           # gone here: the office deleted it — its own change
  base="$(git merge-base HEAD "$2")" || return 1          # no shared history: nothing was carried
  # --full-history: every commit since the base that touched the path, on every side of every merge. git's default
  # simplification follows only the parent a merge equals for the path, so the commit that held the office's version
  # vanishes when dgo-stable takes a batch through another line's merge of it — vps1-dgo against batch 34, whose
  # first parent is the Mac's merge of c89acf4f, stopped on two files dgo-stable had carried (2026-11-10).
  # HEAD..target, not base..target: it leaves out what is behind EVERY merge base, so in a criss-cross history the
  # office's own past behind a second base is still its own (the second reader).
  for c in $(git --literal-pathspecs log --full-history --format=%H -n 500 "HEAD..$2" -- "$1"); do
    [ "$(git --literal-pathspecs ls-tree "${c}" -- "$1" | cut -f1 | awk '{print $1, $3}')" = "${ours}" ] && return 0
  done
  return 1
}
# …and its mirror: a conflicted path whose version ON THE TARGET is one this office's branch itself held since the base.
# The line carried it FROM here (a cherry-pick of this office's own commit), and the office has written the file again
# since: the target holds nothing of its own for that path, only an older copy of ours — so OURS wins. Measured
# 2026-11-28 (C2): the HP's take of batch 156 met six conflicts, five of them dgo-stable's copies of hp-dgo's own
# versions (20561f693, 9333957ad, b5faabbf9 ×2, f5e4c4576) while hp-dgo went on writing the same files; every take of a
# cherry-picking line conflicts that way while the office keeps working. A path the target changed on its own — a blob
# this branch never had (that night: dgo) — still stops the take.
newer_here() {   # path target → 0 when the TARGET's version of the path (mode and blob) is one HEAD's side had SINCE the base
  local theirs c
  [ "$1" = platform.state.yaml ] && return 1
  theirs="$(git --literal-pathspecs ls-tree "$2" -- "$1" | cut -f1 | awk '{print $1, $3}')"
  [ -n "${theirs}" ] || return 1                         # gone there: the target removed it — not a copy of ours
  for c in $(git --literal-pathspecs log --full-history --format=%H -n 500 "$2..HEAD" -- "$1"); do
    [ "$(git --literal-pathspecs ls-tree "${c}" -- "$1" | cut -f1 | awk '{print $1, $3}')" = "${theirs}" ] && return 0
  done
  return 1
}
untouched_for() {   # path → seconds since the file here last changed (a file that is gone: as long as can be)
  local m; m="$(stat -c %Y -- "${REPO_ROOT}/$1" 2>/dev/null || stat -f %m -- "${REPO_ROOT}/$1" 2>/dev/null || echo 0)"
  echo $(( $(date +%s) - m ))
}
here_carried() {   # path target → 0 when the file's text HERE (not HEAD's) is the target's own text for it
  # The target's CURRENT text only: an earlier version it held, kept here and merged three ways, could bring back
  # what the target has since removed, with no conflict to stop it (second reader).
  local blob
  [ "$1" = platform.state.yaml ] && return 1
  [ -f "${REPO_ROOT}/$1" ] || return 1
  blob="$(git hash-object -- "$1" 2>/dev/null)" || return 1
  [ "$(git rev-parse -q --verify "$2:$1" 2>/dev/null)" = "${blob}" ]
}
left_work() {   # path target → 0 when the change here is left work: a file that is here (a deletion is a session's call
  # to make) and named plainly (git quotes a name with a quote, a backslash or a control character), untouched
  # for KEEP_AFTER — the cheap look first — or holding the target's own text
  case "$1" in \"*) return 1 ;; esac
  [ -e "${REPO_ROOT}/$1" ] || [ -L "${REPO_ROOT}/$1" ] || return 1
  [ "$(untouched_for "$1")" -ge "${KEEP_AFTER}" ] || here_carried "$1" "$2"
}
settle_kind() {   # path target → how settle_carried settles a conflict on the path: kept, state, carried or mine; 1 when it
  # does not. One answer for a conflict in the checkout (settle_carried) and for one predicted in git's object store
  # alone (predict_take): each rule reads the blobs and modes of HEAD and the target, never the working tree or the index.
  if grep -qFx -- "$1" <<<"${KEPT}"; then echo kept              # the target stops tracking it, this office keeps it
  elif [ "$1" = platform.state.yaml ]; then
    git cat-file -e HEAD:platform.state.yaml 2>/dev/null || return 1   # removed HERE: not keep_own_state's to settle
    echo state
  elif carried "$1" "$2"; then echo carried
  elif newer_here "$1" "$2"; then echo mine
  else return 1; fi
}
settle_carried() {   # target conflicts(newline list) → 0 when every conflict was carried content — or this office's own
  # platform.state.yaml (keep_own_state), or a file the target stops tracking that this office keeps (KEPT, below) —
  # resolved and committed
  local tgt="$1" p state="" kept="" mine="" rest
  while IFS= read -r p; do
    [ -n "${p}" ] || continue
    case "$(settle_kind "${p}" "${tgt}")" in
      kept) kept+="${p}"$'\n' ;;
      state) state=1 ;;
      carried) ;;
      mine) mine+="${p}"$'\n' ;;
      *) return 1 ;;
    esac
  done <<<"$2"
  kept="$(sed '/^$/d' <<<"${kept}")"
  mine="$(sed '/^$/d' <<<"${mine}")"
  rest="$(grep -vFx platform.state.yaml <<<"$2" | grep -vFx -f <(printf '%s\n' "${kept}") \
          | grep -vFx -f <(printf '%s\n' "${mine}") | sed '/^$/d' || true)"
  while IFS= read -r p; do
    [ -n "${p}" ] || continue
    if git cat-file -e "${tgt}:${p}" 2>/dev/null; then git --literal-pathspecs checkout -q "${tgt}" -- "${p}" || return 1
    else git --literal-pathspecs rm -q -- "${p}" || return 1; fi   # DGO_FOLLOW removed it; the office's copy was carried
  done <<<"${rest}"
  while IFS= read -r p; do                                # this office's newer version, the target's an older copy of it
    [ -n "${p}" ] || continue
    git --literal-pathspecs checkout -q HEAD -- "${p}" || return 1
  done <<<"${mine}"
  [ -z "${kept}" ] || keep_untracked "${kept}" || return 1
  [ -z "${state}" ] || keep_own_state || return 1
  # the message in steps: an apostrophe inside "${x:+…}" opens a quote in bash, and broke the whole file once
  local msg="follow: take ${FOLLOW} $(short "${tgt}") into ${BRANCH} (${GATES} green)"
  [ -z "${rest}" ] || msg="${msg}; content ${FOLLOW} itself carried, its versions taken: $(tr '\n' ' ' <<<"${rest}")"
  [ -z "${mine}" ] || msg="${msg}; ${FOLLOW} held an older copy of this office's own, this office's newer versions kept: $(tr '\n' ' ' <<<"${mine}")"
  [ -z "${kept}" ] || msg="${msg}; no longer tracked, this office's own copies kept untracked: $(tr '\n' ' ' <<<"${kept}")"
  [ -z "${state}" ] || msg="${msg}; platform.state.yaml conflicted, this office's own kept"
  git commit -q -m "${msg}" || return 1
  # …and what was resolved stays the checkout owner's: the post-commit hook gives back only what differs from the first
  # parent, and a path resolved to this office's own version does not (the second reader: a root-owned
  # platform.state.yaml refused the next `dgo apps enable` on the HP and the Dell)
  printf '%s\n' "$2" | sed '/^$/d' | tr '\n' '\0' | bash "${REPO_ROOT}/scripts/checkout-owner.sh" restore 2>/dev/null || true
  [ -z "${rest}" ] || say "the take's conflicts were content ${FOLLOW} itself had carried: $(tr '\n' ' ' <<<"${rest}")— its versions taken"
  if [ -n "${state}" ]; then
    say "platform.state.yaml conflicted with ${FOLLOW}: this office's own kept, whole"
    # told, in a row of its own: a version whose code needs a change of its state would run on the state before it
    post_notice warning "platform.state.yaml של ${FOLLOW} לא נלקח — ${OFFICE}" "Taking ${FOLLOW} $(short "${tgt}") into ${BRANCH}, platform.state.yaml conflicted: this office's own was kept, whole, and ${FOLLOW}'s changes to it were not taken (git diff ${BRANCH} $(short "${tgt}") -- platform.state.yaml). A session looks when the version needs them." "state:${OFFICE}:$(short "${tgt}")" \
      "${FOLLOW}'s platform.state.yaml was not taken — ${OFFICE}" || true
  fi
}

# THIS OFFICE'S OWN STATE, ON A CONFLICT (the king, 2026-11-20, DGO-2123). dgo-stable has held other offices'
# platform.state.yaml (carried(), above), and the take by hand that met a conflict there kept the office's own, the
# whole file: vps1's cycle of 10:37Z stopped on batch 91 for it until the king took it by hand (ee8a0239f, whose
# platform.state.yaml is its first parent's). So in a take of DGO_FOLLOW a conflicted platform.state.yaml is this
# office's own, whole — no three-way merge, which let another office's lines that do not overlap (its sign-in binding,
# its peers, its instances) in through the conflict (this rule's second reader). What it does NOT do: a clean merge
# still brings the target's lines in, as before, guarded by the apps check alone; and the target's changes to the file
# that this conflict drops are told (settle_carried), never silent. git writes the file (G33's one writer aside).
keep_own_state() {   # mid-merge: platform.state.yaml, this office's version staged → 0; removed here → 1
  git cat-file -e :2:platform.state.yaml 2>/dev/null || return 1   # removed HERE: not this rule's to settle
  git checkout -q --ours -- platform.state.yaml && git add -- platform.state.yaml
}

# THE LINE STOPS TRACKING A FILE (C18, v040-919; C19). platform.state.yaml leaves git (issues/one-offices-desired-state-
# is-what-every-clone-starts-from.yaml), and a tracked platform.state.default.yaml stays as a new office's template; C19
# untracks the other files git tracks while .gitignore names them (`git ls-files -ci --exclude-standard`), generated
# ones among them — platform-base/traefik/config/zz-https.yaml, which every render writes again, the n8n nodes' dist/.
# The take of such a commit meets each office that still tracks the file in one of three shapes, and each one lost the
# office's copy or tracked it again:
#   (a) unmodified here (HEAD's copy is the merge base's): git deletes it, cleanly — the office's apps with its state,
#       and the `hsts` middleware traefik's routers name, until the take's render writes zz-https.yaml again;
#   (b) modified here (each office's state is its own, so nearly every office): a modify/delete conflict, which
#       keep_own_state settled with `git add` — tracking the state again on the office's branch, the opposite of the
#       decision; on any other file it stopped the take;
#   (c) tracked, but missing on disk: the state's deletion was committed first, as «the office's own platform state».
# So the files a target stops tracking while .gitignore names them — and platform.state.yaml, the office's own state,
# whatever names it — are KEPT (untracked_by). Before the merge each is copied aside, byte for byte (its mode and time
# too), a missing platform.state.yaml from HEAD (ensure_state's own rule: the copy git last had for this checkout); after
# it each is put back, whatever the merge did, and a conflict on one is settled by `git rm --cached`. The merge's commit
# tracks them no more, the working files are what they were, and the state is the office's own as on the public line
# (own_state), read once by the apps check. A copy changed here is no obstacle either: never committed, never left
# work — git's text stands in for it during the merge. An office with no state at all is not this rule's: its take is
# skipped by the line's rule (declared_apps, 14c), and its own `dgo run` (ensure_state) makes one — from the default on
# a first run, refused on a checkout that has compiled before. A cycle killed holding the copies leaves them in
# data/follow/kept.*, and the next one rolls the take back to the commit that still tracks the files.
# And back again: a reset or an abort to a commit from before the untrack writes git's copy over the office's own
# state, untracked (git overwrites an ignored file), or refuses (one that is not ignored) — state_kept sets it aside
# around them, so a rolled-back take leaves the office's state as it found it. A generated file goes back to that
# commit's copy with the rest of the tree, and the rollback's render writes it again.
KEPT="" KEPT_DIR=""   # the take's kept files (one per line), and the folder of their copies while it merges
untracked_by() {   # target → the files it stops tracking that this office keeps, one per line
  # In HEAD and not in the target, and deleted BY the target (since the merge base: a file the office added is not the
  # target's to untrack); named by .gitignore — the tree's (git check-ignore), or the target's own top one, which may
  # name it first in the same commit — or the office's own state, whatever names it.
  local gone ex
  gone="$(comm -12 <(git diff --name-only --no-renames --diff-filter=D "HEAD...$1" 2>/dev/null | sort) \
                   <(git diff --name-only --no-renames --diff-filter=A "$1" HEAD 2>/dev/null | sort))"
  [ -n "${gone}" ] || return 0
  grep -Fx platform.state.yaml <<<"${gone}" || true
  ex="$(mktemp "${TMPDIR:-/tmp}/dgo-follow-ignore.XXXXXX")" || return 0
  git show "$1:.gitignore" > "${ex}" 2>/dev/null || : > "${ex}"
  { grep -vFx platform.state.yaml <<<"${gone}" || true; } \
    | git -c core.excludesFile="${ex}" check-ignore --no-index --stdin 2>/dev/null || true
  rm -f -- "${ex}"
  return 0
}
keep_aside() {   # → KEPT_DIR: a copy of each KEPT file on disk (bytes, mode, time; a link as a link), and of HEAD's
  # platform.state.yaml where none is on disk. One changed here is given HEAD's text meanwhile, index and file: git
  # refuses to delete, or to conflict, a file with changes of its own.
  local p
  KEPT_DIR=""
  [ -n "${KEPT}" ] || return 0
  mkdir -p "${STATE_DIR}" && KEPT_DIR="$(mktemp -d "${STATE_DIR}/kept.XXXXXX")" || { KEPT_DIR=""; return 1; }
  while IFS= read -r p; do
    [ -n "${p}" ] || continue
    mkdir -p -- "$(dirname -- "${KEPT_DIR}/${p}")" || return 1
    if [ -e "${REPO_ROOT}/${p}" ] || [ -L "${REPO_ROOT}/${p}" ]; then
      cp -pP -- "${REPO_ROOT}/${p}" "${KEPT_DIR}/${p}" || return 1
      git --literal-pathspecs diff --quiet HEAD -- "${p}" 2>/dev/null \
        || git --literal-pathspecs checkout -q HEAD -- "${p}" || return 1
    elif [ "${p}" = platform.state.yaml ]; then
      { git cat-file blob "HEAD:${p}" > "${KEPT_DIR}/${p}" && chmod 644 "${KEPT_DIR}/${p}"; } || return 1
    fi
  done <<<"${KEPT}"
}
keep_put() {   # path → this office's copy of it back in place (none was kept: nothing to do)
  local c="${KEPT_DIR}/$1" f="${REPO_ROOT}/$1"
  [ -n "${KEPT_DIR}" ] && { [ -e "${c}" ] || [ -L "${c}" ]; } || return 0
  mkdir -p -- "$(dirname -- "${f}")" || return 1
  if [ -L "${c}" ] || [ -L "${f}" ]; then rm -f -- "${f}"; fi
  cp -pP -- "${c}" "${f}"
}
keep_untracked() {   # files(newline list), mid-merge → each this office's own copy again, out of the index
  local p
  while IFS= read -r p; do
    [ -n "${p}" ] || continue
    keep_put "${p}" && git --literal-pathspecs rm -q --cached -- "${p}" || return 1
  done <<<"$1"
}
keep_back() {   # the kept files back in place after the merge (or its abort), whatever it did — the checkout owner's, as
  # what a reset rewrites is (reset_keep): HEAD's state, put where there was none, was root's. Then the copies go; any
  # that cannot be put back stay, and are said.
  local p bad=""
  [ -n "${KEPT_DIR}" ] || return 0
  while IFS= read -r p; do
    [ -n "${p}" ] || continue
    keep_put "${p}" || bad+="${p} "
  done <<<"${KEPT}"
  printf '%s\n' "${KEPT}" | sed '/^$/d' | tr '\n' '\0' | bash "${REPO_ROOT}/scripts/checkout-owner.sh" restore 2>/dev/null || true
  if [ -n "${bad}" ]; then
    say "putting this office's own copies back failed for ${bad}— they are kept in ${KEPT_DIR}"
    logline "kept files: putting back failed for ${bad}— the copies are in ${KEPT_DIR}"
  else
    rm -rf -- "${KEPT_DIR}"
  fi
  KEPT_DIR=""
}
state_kept() {   # rev cmd… — a git command that moves the tree to rev, with the office's own untracked
  # platform.state.yaml set aside around it when rev tracks one, and put back after it, whatever the command did
  local rev="$1" a="" rc=0 f="${REPO_ROOT}/platform.state.yaml"; shift
  if [ -f "${f}" ] && own_state && git cat-file -e "${rev}:platform.state.yaml" 2>/dev/null; then
    mkdir -p "${STATE_DIR}" && a="$(mktemp "${STATE_DIR}/own-state.XXXXXX")" && cp -p -- "${f}" "${a}" \
      || { [ -z "${a}" ] || rm -f -- "${a}"; return 1; }
    git check-ignore -q -- platform.state.yaml 2>/dev/null || rm -f -- "${f}"
  fi
  "$@" || rc=$?
  if [ -n "${a}" ]; then
    if cp -p -- "${a}" "${f}"; then rm -f -- "${a}"
    else
      say "platform.state.yaml: putting this office's own back failed — it is kept in ${a}"
      logline "platform.state.yaml: putting this office's own back failed — it is kept in ${a}"
    fi
  fi
  return "${rc}"
}

# THE TAKE, PREDICTED (DGO-2637). A take whose conflicts do not settle used to be found out by merging it in the live
# checkout: on 2026-11-28 at 10:27 the HP's cycle merged dgo-stable 44f22a9c9 into hp-dgo, met seven conflicts that
# settle_carried could not settle (dgo settles only once batch 157 is green), and its abort failed (merge_abort) — the
# checkout stayed mid-merge, conflict markers in dgo and follow.sh, and every `./dgo` on the HP failed on a syntax error
# until a session aborted the merge by hand. Each cycle that tried such a take again opened that window again. So the
# merge is made first in git's object store alone (`git merge-tree --write-tree`, git 2.38+: no working tree, no index),
# and each conflict it names is asked settle_kind's question. A take that would leave one unsettled is refused before
# anything moves, told and failed as a conflicted take is; one whose conflicts all settle is merged as before. No
# prediction (an older git, whose merge-tree has no --write-tree; any other error) is no verdict: the merge goes on as
# before. That day the follow-runner's image and the offices ran git 2.47 to 2.53.
PREDICTED="" UNSETTLED=""   # the predicted take's conflicts, and those of them nothing settles (one per line each)
predict_take() {   # target what → PREDICTED and UNSETTLED for a merge of the target into HEAD; 1 when none can be read
  local out rc p
  PREDICTED="" UNSETTLED=""
  out="$(git merge-tree --write-tree --name-only --no-messages HEAD "$1" 2>/dev/null)"; rc=$?
  case "${rc}" in 0) return 0 ;; 1) ;; *) return 1 ;; esac
  # the merged tree's id, then each conflicted path once — named as the checkout's `git diff --diff-filter=U` names it
  PREDICTED="$(sed '1d;/^$/d' <<<"${out}")"
  [ -n "${PREDICTED}" ] || return 1
  while IFS= read -r p; do
    # settled only in a take of DGO_FOLLOW, as in the checkout: a take of the office's own branch settles nothing
    [ "$2" = "${FOLLOW}" ] && settle_kind "${p}" "$1" >/dev/null && continue
    UNSETTLED+="${p}"$'\n'
  done <<<"${PREDICTED}"
  UNSETTLED="$(sed '/^$/d' <<<"${UNSETTLED}")"
  return 0
}
tell_conflict() {   # what target files — the one text of a conflicted take, whether merged and aborted or refused unmerged
  # no HEAD in the text: tell() says a text once, and a retry after an unrelated commit is the same conflict
  tell "לא ניתן לעדכן: התנגשות במיזוג — ${OFFICE}" "Merging $1 $(short "$2") into ${BRANCH} conflicts in $3— aborted; ${BRANCH} is unchanged. A session must merge it by hand." \
    "Cannot update: merge conflict — ${OFFICE}"
}
refuse_predicted() {   # target what — the predicted take refused, the checkout untouched: failed and told as a conflict is
  local files; files="$(tr '\n' ' ' <<<"${PREDICTED}")"
  st_set FAILED_TARGET "$1" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD "$(git rev-parse HEAD)" FAILED_KIND "" FAILED_RETRIED ""
  tell_conflict "$2" "$1" "${files}"
  span "not attempted — would conflict in ${files}" error
  finish failed "the take of $(short "$1") would conflict in ${files}— not attempted"
}

# ── a RELEASE: a patch by itself, a new version by the owner's choice (DGO-3510 step 5b, DGO-3540) ──────────────
# Where the office follows the public release (DGO_FOLLOW=main: a client's office/<name> taking its tags, or a main
# that follows itself), two of the owner's words meet (lane-1's decision on DGO-3510, 2026-12-17 13:55Z): «כל לשכה
# לוקחת תיקון בעצמה» (msg 4823) and «בקבלת גרסה חדשה … יציע לעדכן הכל או מה שרוצים בעזריה בקבוצה › עדכונים» (msg 4989).
# So a PATCH inside the office's version (0.4.0 → 0.4.1) is taken as every release was. A new MINOR (0.4 → 0.5, or a
# major) waits for the choice recorded in the app «עדכונים» (platform-base/updates: data/updates/choice.json — the one
# app of every update since DGO-4559, asked through its own hook, `choice --json`): «all» takes the tag as any take
# does; «chosen» takes the core and the chosen apps only (release_build); «later», or no choice yet, stays. An office
# that switched «לעדכן בלי לשאול» on there takes a minor by itself; one with no azaria-group, where nobody set that
# switch, has nobody to offer it to, and takes as before. The line (dgo-stable) never comes here. The design, written
# before it was built: DGO-3540, 2026-12-18.
REL_HOW="" REL_VER="" REL_APPS="" REL_AT="" REL_WHY="" REL_FINAL=""
declare -a REL_STAGES=() TAKE_STAGES=()
on_release() { [ "${FOLLOW}" = main ]; }   # the public release's branch (.env.ex), as green_shas reads it
rel_minor() { [[ "$1" =~ ^v?([0-9]+)\.([0-9]+)\.[0-9]+$ ]] && echo "${BASH_REMATCH[1]}.${BASH_REMATCH[2]}"; }
rel_newer() {   # a b → 0 when release a is newer than release b
  [ "${1#v}" != "${2#v}" ] && [ "$(printf '%s\n%s\n' "${1#v}" "${2#v}" | sort -V | tail -1)" = "${1#v}" ]
}
version_at() {   # commit → the newest release vX.Y.Z whose tag is in its history; nothing when none is (a pre-release is none)
  git for-each-ref --merged "$1" --format='%(refname:lstrip=-1)' 'refs/follow/tags/v*' 'refs/tags/v*' 2>/dev/null \
    | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -uV | tail -1
}
tag_at() {   # commit → the release vX.Y.Z whose tag IS this commit (lightweight or annotated); nothing when none is
  local c; c="$(git rev-parse -q --verify "$1^{commit}")" || return 0
  git for-each-ref --points-at "${c}" --format='%(refname:lstrip=-1)' 'refs/follow/tags/v*' 'refs/tags/v*' 2>/dev/null \
    | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | sort -uV | tail -1
}
chosen_here() {   # → «vX.Y.Z app…»: the release this office took IN PART (release_build's one commit on its first-parent
  # line), when it is newer than every release tag in HEAD's history — a whole take of a later version ends it
  local c body v apps tag
  c="$(git log --first-parent -n 1 --format=%H --grep='^Release-Chosen: v' HEAD 2>/dev/null)"
  [ -n "${c}" ] || return 0
  body="$(git log -1 --format=%B "${c}")"
  v="$(sed -n 's/^Release-Chosen: //p' <<<"${body}" | head -1)"; apps="$(sed -n 's/^Release-Apps: //p' <<<"${body}" | head -1)"
  [ -n "$(rel_minor "${v}")" ] || return 0
  tag="$(version_at HEAD)"
  [ -z "${tag}" ] || rel_newer "${v}" "${tag}" || return 0
  printf '%s %s\n' "${v}" "${apps}"
}
app_on() { checkout_apps 2>/dev/null | grep -qxF -- "$1"; }   # the checkout declares this app on
group_on() { app_on azaria-group; }                             # …the app that offers a version to the owner
has_updates() { [ -n "${DGO_FOLLOW_UPDATES_CMD:-}" ] || [ -e "${REPO_ROOT}/platform-base/updates/hooks/choice" ]; }
updates_choice() {   # → five lines: «לעדכן בלי לשאול» (1 · 0 · - where nobody set it), the choice's version, its kind, its
  # time (epoch), its apps (`dgo updates choice --json`, DGO-3844, DGO-4559); fails when Updates gives no answer
  local out
  out="$("${DGO_FOLLOW_UPDATES_CMD:-${REPO_ROOT}/platform-base/updates/hooks/choice}" --json </dev/null 2>/dev/null)" || return 1
  choice_lines "${out}"
}
group_auto() {   # 0 when azaria-group itself still holds «לעדכן בלי לשאול» on (settings.json's release.auto): one from before
  # DGO-4559, left as it was when this office took a version in part without it, never handed the switch to Updates
  if [ -n "${DGO_FOLLOW_GROUP_CMD:-}" ]; then "${DGO_FOLLOW_GROUP_CMD}" >/dev/null 2>&1; return; fi
  ( cd "${REPO_ROOT}" && dcx exec -T azaria-group python -c 'import json, sys
with open("/data/settings.json", encoding="utf-8") as f:
    old = json.load(f).get("release")
sys.exit(0 if isinstance(old, dict) and old.get("auto") is True else 1)' </dev/null >/dev/null 2>&1 )
}
updates_check() {   # the Updates app reads the public repository once a cycle, through THIS cycle's source (DGO-3844
  # step 3): its facts are what the screen «עדכונים» shows and a choice is decided on, and facts nobody refreshes for 3 h
  # are no answer. Its failure is its own (kept in its state, said on the screen): the cycle goes on with its own tags.
  # It runs from `finish` (UPDATES_DUE, set once the cycle's fetch answered): after the take or the decision, so its
  # facts say what runs NOW — and not at all while a take is still open (moved_on_top, an undo refused: TAKING stays
  # for `recover`), whose version is not yet what runs here. The cycle's heavy work is over: its first place in line
  # for the slot goes now (the EXIT trap would drop it only after this read, and a build waited for nothing)
  [ -z "$(st_get TAKING)" ] || return 0
  heavy_first_end 2>/dev/null
  local t=()
  command -v timeout >/dev/null 2>&1 && t=(timeout 300)
  # DGO_UPDATES_FOLLOW_SOURCE: a name only this cycle sets, so a shell's own export never stands in for it. The line's
  # source is no public repository (it follows dgo-stable), so there it is empty: Updates reads the public one itself
  local from=""; on_release && from="${SRC}"
  DGO_UPDATES_FOLLOW_SOURCE="${from}" ${t[@]+"${t[@]}"} \
    "${DGO_FOLLOW_UPDATES_CHECK_CMD:-${REPO_ROOT}/platform-base/updates/hooks/check}" </dev/null >/dev/null 2>&1 || true
  updates_to_owner
}
updates_to_owner() {   # a root cycle (the follow-runner) leaves what the check made its checkout owner's, as
  # state_dir_to_owner does for follow's own folder: the owner's `dgo updates check|choose` writes its state there and
  # fetches into its namespace, and a folder root made refuses both («Permission denied», «cannot lock ref»). Only a
  # folder of the checkout's own (a link, or one outside it, is left as it is); a refused chown never fails the cycle
  [ "$(id -u)" = 0 ] && [ "${DRY}" != 1 ] || return 0
  local o top p dir
  o="$(stat -c %u:%g "${REPO_ROOT}" 2>/dev/null)" && [ "${o%%:*}" != 0 ] || return 0
  top="$(CDPATH='' cd -- "${REPO_ROOT}" 2>/dev/null && pwd -P)" || return 0
  for p in "${REPO_ROOT}/data/updates" "${REPO_ROOT}/.git/refs/dgo-updates"; do
    [ -d "${p}" ] && [ ! -L "${p}" ] || continue
    dir="$(CDPATH='' cd -- "${p}" 2>/dev/null && pwd -P)" || continue
    case "${dir}/" in "${top}/"?*) chown -R -- "${o}" "${dir}" 2>/dev/null ;; esac
  done
  return 0
}
choice_lines() {   # {"auto", "choice": {version, choice, apps, at}} → updates_choice's five lines; fails unread
  python3 -c 'import json, re, sys
d = json.loads(sys.argv[1])
c = d.get("choice") if isinstance(d.get("choice"), dict) else {}
apps = c.get("apps") if isinstance(c.get("apps"), list) else []
ok = [a for a in apps if isinstance(a, str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}", a)]
at = c.get("at")
print({True: 1, False: 0}.get(d.get("auto"), "-") if isinstance(d.get("auto"), (bool, type(None))) else "-")
print(str(c.get("version") or "").lstrip("v"))
# an app name that is no app id makes the whole choice none: it is never taken as a path
print(c.get("choice") if c.get("choice") in ("all", "chosen", "later") and len(ok) == len(apps) else "")
print(int(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and at > 0 else 0)
print(" ".join(ok))' "$1" 2>/dev/null
}
release_gate() {   # target → REL_HOW (take · chosen, with REL_APPS and REL_AT · wait), REL_VER and REL_WHY: what this
  # office does with a target of the public release. Anything but a release on the public branch: take, as before.
  local tgt="$1" here part pv="" papps="" ans="" auto=- cver="" ckind="" cat=0 capps="" mine=""
  REL_HOW=take REL_VER="" REL_APPS="" REL_AT="" REL_WHY=""
  on_release || return 0
  git fetch -q --prune "${SRC}" "+refs/tags/v*:refs/follow/tags/v*" 2>/dev/null || true
  # the release IS the target's own tag. push-public moves main and refs/green/main first, and the GitHub release tags
  # it after: until then the newest tag in its history is the version before it, and a new minor would pass for a
  # patch of it (the second reader). So a target with no tag of its own — or tags that could not be read — waits.
  REL_VER="$(tag_at "${tgt}")"
  if [ -z "${REL_VER}" ]; then
    REL_HOW=wait REL_WHY="$(short "${tgt}") on ${FOLLOW} has no release tag of its own yet: it waits for its tag, which names its version"
    return 0
  fi
  here="$(version_at HEAD)"; part="$(chosen_here)"
  [ -z "${part}" ] || { pv="${part%% *}"; papps="${part#* }"; [ "${papps}" != "${part}" ] || papps=""; here="${pv}"; }
  if ans="$(updates_choice)"; then
    { read -r auto; read -r cver; read -r ckind; read -r cat; read -r capps; } <<<"${ans}"
    [ "${cver}" = "${REL_VER#v}" ] && mine=1
  else
    ans=""
  fi
  if [ -n "${here}" ] && [ "$(rel_minor "${here}")" = "$(rel_minor "${REL_VER}")" ]; then
    # a patch inside the office's own version: taken by itself (msg 4823) — in part, with the same apps, where the
    # office took that version in part, unless the owner has since chosen again for this very release
    [ -n "${part}" ] || { REL_WHY="a patch of ${here}: taken by itself"; return 0; }
    if [ -n "${mine}" ] && [ "${ckind}" = all ]; then REL_WHY="the owner chose «all» for ${REL_VER}"; return 0; fi
    if [ -n "${mine}" ] && [ "${ckind}" = chosen ] && [ -n "${capps}" ]; then
      REL_HOW=chosen REL_APPS="${capps}" REL_AT="${cat}" REL_WHY="the owner chose these apps of ${REL_VER}"; return 0
    fi
    REL_HOW=chosen REL_APPS="${papps}" REL_AT="$(git log -1 --format=%ct "${tgt}")"
    REL_WHY="a patch of ${pv}, which this office took in part: the same apps"; return 0
  fi
  # a new version: the choice made for it, else «לעדכן בלי לשאול» — a choice named for this version is more than that
  # (an answer that did not come is no «nobody set it»: it may be «off», or a «later», that was not read. A checkout
  # with no Updates in it at all, and no azaria-group, has nobody to ask, and takes as it always did)
  if [ -z "${ans}" ] && { group_on || has_updates; }; then
    REL_HOW=wait REL_WHY="${REL_VER} is a new version, and Updates did not answer what the owner chose (\`dgo updates choice\`)"; return 0
  fi
  if [ -z "${mine}" ] || [ -z "${ckind}" ]; then
    if [ "${auto}" = - ] && ! group_on; then
      REL_WHY="${REL_VER} is a new version, and this office has no azaria-group to offer it in: taken as before"; return 0
    fi
    [ "${auto}" != - ] || ! group_auto || auto=1
    if [ "${auto}" = 1 ]; then REL_WHY="${REL_VER} is a new version, taken by itself: «update without asking» is on"; return 0; fi
  fi
  case "${mine}:${ckind}" in
    1:all) REL_WHY="the owner chose «all» for ${REL_VER}" ;;
    1:chosen)
      if [ -n "${capps}" ]; then REL_HOW=chosen REL_APPS="${capps}" REL_AT="${cat}" REL_WHY="the owner chose these apps of ${REL_VER}"
      else REL_HOW=wait REL_WHY="${REL_VER}: the owner's choice names no app"; fi ;;
    1:later) REL_HOW=wait REL_WHY="${REL_VER} waits: the owner chose «later»" ;;
    *) REL_HOW=wait REL_WHY="${REL_VER} is a new version: it waits for the owner's choice in «עדכונים»" ;;
  esac
}
rel_index_from() {   # index rev path… — these paths in the index as rev has them (gone where rev has none)
  # (-f: a private index never matches the checkout, and --cached leaves every file on disk as it is)
  local idx="$1" rev="$2"; shift 2
  GIT_INDEX_FILE="${idx}" git --literal-pathspecs rm -r -q -f --cached --ignore-unmatch -- "$@" >/dev/null || return 1
  git --literal-pathspecs ls-tree -r "${rev}" -- "$@" | GIT_INDEX_FILE="${idx}" git update-index --index-info
}
release_build() {   # target version apps when → REL_STAGES («<label> <commit>»: the core, then app by app, each stage a
  # commit on the one before it) and REL_FINAL, the ONE commit they become; 1 with REL_WHY when it cannot be built.
  # The release IN PART (DGO-3540's design): the merge of HEAD and the target, with every apps/<x>/ not chosen as HEAD
  # has it. One commit on HEAD, never a merge: a merge would mark the apps left out as taken and reverted, and the
  # next version would never bring them; as a plain commit, the next whole take merges over it and its conflicts on
  # what was taken settle as content the line itself carried (carried()). Its dates are the choice's, so the same
  # choice is the same commit: a failed one waits (FAILED_TARGET), a new choice is a new try. A stage that changes
  # nothing is left out; no stage at all is a release already in.
  local tgt="$1" ver="$2" apps="$3" when="$4" out rc merged p app bad="" idx left=() a tree prev_tree prev_c c
  REL_STAGES=() REL_FINAL="" REL_WHY=""
  out="$(git merge-tree --write-tree --name-only --no-messages HEAD "${tgt}" 2>/dev/null)"; rc=$?
  case "${rc}" in 0|1) ;; *) REL_WHY="git could not merge ${ver} into ${BRANCH} in its object store (merge-tree exit ${rc})"; return 1 ;; esac
  merged="$(head -1 <<<"${out}")"
  idx="$(mktemp "${TMPDIR:-/tmp}/follow-release-index.XXXXXX")" || return 1
  GIT_INDEX_FILE="${idx}" git read-tree "${merged}" || { rm -f "${idx}"; REL_WHY="its merged tree cannot be read"; return 1; }
  # each conflict as a take settles it: the line's own content (carried) is the target's, this office's own is HEAD's,
  # a file the target stops tracking that this office keeps (kept) leaves the index as the target has it — the file on
  # disk is take()'s to keep; in an app left out it is HEAD's anyway, below. Anything else stops it, as a take's does.
  KEPT="$(untracked_by "${tgt}")"
  while IFS= read -r p; do
    [ -n "${p}" ] || continue
    app=""; case "${p}" in apps/*/*) app="${p#apps/}"; app="${app%%/*}" ;; esac
    [ -n "${app}" ] && ! grep -qxF -- "${app}" <<<"${apps// /$'\n'}" && continue
    case "$(settle_kind "${p}" "${tgt}")" in
      carried|kept) rel_index_from "${idx}" "${tgt}" "${p}" || bad+="${p} " ;;
      mine|state) rel_index_from "${idx}" HEAD "${p}" || bad+="${p} " ;;
      *) bad+="${p} " ;;
    esac
  done < <(sed '1d;/^$/d' <<<"${out}")
  KEPT=""
  if [ -n "${bad}" ]; then rm -f "${idx}"; REL_WHY="${ver} conflicts here in ${bad}"; return 1; fi
  merged="$(GIT_INDEX_FILE="${idx}" git write-tree)" || { rm -f "${idx}"; REL_WHY="its tree cannot be written"; return 1; }
  # the core: every app as HEAD has it
  while IFS= read -r a; do [ -n "${a}" ] && left+=("${a}"); done < <({ git ls-tree -d --name-only HEAD apps/; git ls-tree -d --name-only "${tgt}" apps/; } 2>/dev/null | sort -u)
  [ "${#left[@]}" = 0 ] || rel_index_from "${idx}" HEAD "${left[@]}" || { rm -f "${idx}"; REL_WHY="its core cannot be put together"; return 1; }
  local -x GIT_AUTHOR_NAME="dgo-follow (${OFFICE})" GIT_COMMITTER_NAME="dgo-follow (${OFFICE})"
  local -x GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-$(git config user.email || echo "follow@${OFFICE}.invalid")}"
  local -x GIT_COMMITTER_EMAIL="${GIT_AUTHOR_EMAIL}" GIT_AUTHOR_DATE="@${when} +0000" GIT_COMMITTER_DATE="@${when} +0000"
  prev_tree="$(git rev-parse "HEAD^{tree}")"; prev_c="$(git rev-parse HEAD)"
  for a in core ${apps}; do
    [ "${a}" = core ] || rel_index_from "${idx}" "${merged}" "apps/${a}" || { rm -f "${idx}"; REL_WHY="apps/${a} cannot be taken"; return 1; }
    tree="$(GIT_INDEX_FILE="${idx}" git write-tree)" || { rm -f "${idx}"; REL_WHY="a stage's tree cannot be written"; return 1; }
    [ "${tree}" != "${prev_tree}" ] || continue
    c="$(printf 'follow: %s in part, stage %s\n\nRelease-Stage: %s %s\n' "${ver}" "${a}" "${ver}" "${a}" | git commit-tree "${tree}" -p "${prev_c}")" \
      || { rm -f "${idx}"; REL_WHY="a stage's commit cannot be made"; return 1; }
    REL_STAGES+=("${a} ${c}"); prev_tree="${tree}"; prev_c="${c}"
  done
  rm -f "${idx}"
  [ "${#REL_STAGES[@]}" -gt 0 ] || return 0
  REL_FINAL="$(printf 'follow: take %s in part, the core and %s; the other apps stay until the next version\n\nRelease-Chosen: %s\nRelease-Apps: %s\n' \
    "${ver}" "${apps}" "${ver}" "${apps}" | git commit-tree "${prev_tree}" -p HEAD)" || { REL_WHY="its commit cannot be made"; return 1; }
}
group_say() {   # text_he text_en — one message in the office's group, in its language (`dgo azaria-group say`), once per
  # distinct text; never fails the cycle: on Shabbat, or with the group down, the notice row still says it
  local text="$1" key
  [ "$(python3 -c 'import json, sys
try:
    print(str(json.load(open(sys.argv[1], encoding="utf-8")).get("active") or "he")[:2])
except Exception:
    print("he")' "${REPO_ROOT}/.generated/registry/locale.json" 2>/dev/null)" = en ] && text="$2"
  [ "${DRY}" = 1 ] && { say "would say in the group: ${text}"; return 0; }
  group_on || return 0
  key="$(printf '%s' "${text}" | cksum | cut -d' ' -f1)"
  [ "$(st_get GROUP_SAID)" = "${key}" ] && return 0
  if [ -n "${DGO_FOLLOW_SAY_CMD:-}" ]; then "${DGO_FOLLOW_SAY_CMD}" "${text}" || return 0
  elif ! taken "$(office_cmd)" azaria-group say "${text}" </dev/null >/dev/null 2>>"${STATE_DIR}/log"; then
    logline "the group was not told (its say refused: Shabbat, or the group is down): ${text}"; return 0
  fi
  st_set GROUP_SAID "${key}"
}
release_take() {   # target what — the chosen apps of a release (release_gate said «chosen»): built, then taken in stages
  local tgt="$1" here rc=0
  here="$(version_at HEAD)"; here="${here:-$(short HEAD)}"
  if ! release_build "${tgt}" "${REL_VER}" "${REL_APPS}" "${REL_AT:-$(git log -1 --format=%ct "${tgt}")}"; then
    tell "לא ניתן לעדכן את הנבחרים של ${REL_VER} — ${OFFICE}" "Taking the core and ${REL_APPS} of ${REL_VER} into ${BRANCH}: ${REL_WHY}. Nothing moved; ${BRANCH} is unchanged. «עדכן הכל» takes it as a merge, where a session can settle it." \
      "Cannot take the chosen apps of ${REL_VER} — ${OFFICE}"
    group_say "לא הצלחתי לעדכן את הנבחרים מ-${REL_VER}: ${REL_WHY}. הלשכה נשארת על ${here}, ושום דבר לא זז." \
      "I could not update the chosen apps of ${REL_VER}: ${REL_WHY}. This DGO stays on ${here}; nothing moved."
    finish failed "the chosen apps of ${REL_VER}: ${REL_WHY}"; return 1
  fi
  if [ "${#REL_STAGES[@]}" = 0 ]; then
    finish current "${REL_VER} in part: the core and ${REL_APPS} are in ${BRANCH}; the other apps wait for the next version"
    [ "${DRY}" = 1 ] || all_clear "${REL_VER}: the core and ${REL_APPS} are in ${BRANCH}"
    return 0
  fi
  say "${REL_VER} in part (${REL_WHY}): $(printf '%s\n' "${REL_STAGES[@]}" | awk '{print $1}' | paste -sd' ' -), as $(short "${REL_FINAL}")"
  TAKE_STAGES=("${REL_STAGES[@]}")
  take "${REL_FINAL}" "$2" || rc=$?
  TAKE_STAGES=()
  if [ "${DRY}" != 1 ] && [ "$(st_get LAST_RESULT)" = took ]; then
    group_say "הלשכה עודכנה ל-${REL_VER} בחלקה: הליבה ו-${REL_APPS}. שאר היישומים נשארים כמו שהם עד הגרסה הבאה." \
      "This DGO took ${REL_VER} in part: the core and ${REL_APPS}. The other apps stay as they are until the next version."
  fi
  return "${rc}"
}
own_releases_only() {   # → 0 when every commit HEAD holds that origin/BRANCH lacks is follow's own for a release: a part
  # (release_build's Release-Chosen commit) or follow's merge of a later release over one (its other parents on origin's
  # line) — a main that follows itself and took a part, then a whole later version (the second reader). A session's
  # commit, or a merge of anything else, is none: that is a real divergence.
  local c n=0 p
  local -a ps
  while IFS= read -r c; do
    [ -n "${c}" ] || continue
    read -r -a ps <<<"$(git rev-list --parents -n 1 "${c}")"
    if [ "${#ps[@]}" -gt 2 ]; then
      git log -1 --format=%s "${c}" | grep -q '^follow: take ' || return 1
      for p in "${ps[@]:2}"; do git merge-base --is-ancestor "${p}" "origin/${BRANCH}" || return 1; done
    else
      git log -1 --format=%B "${c}" | grep -q '^Release-Chosen: v' || return 1
    fi
    n=$((n + 1))
  done < <(git rev-list "origin/${BRANCH}..HEAD")
  [ "${n}" -gt 0 ]
}
release_or_take() {   # target what — a release's target through release_gate, anything else (and «all») as a take
  release_gate "$1"
  case "${REL_HOW}" in
    wait) finish waiting "${REL_WHY}"; return 0 ;;
    chosen) release_take "$1" "$2"; return ;;
  esac
  [ -z "${REL_WHY}" ] || say "${REL_VER}: ${REL_WHY}"
  take "$1" "$2"
}

take() {   # ref what — merge ref into BRANCH, run, verify, push or roll back
  local tgt what="$2" changed dirty overlap rest added present apps_before apps_after before after bad prev merged out rc conflicts
  tgt="$(git rev-parse "$1")" || return 1
  if [ "$(st_get FAILED_TARGET)" = "${tgt}" ]; then
    # A take that ran and left the office UNHEALTHY may have failed on something passing — the Dell's console build hit
    # «context deadline exceeded» on 2026-12-12 14:22 and the Dell then waited 29 h for a newer green that did not come
    # (DGO-2159). So that kind, and only that kind, is tried again ONCE, DGO_FOLLOW_RETRY_H (6) hours after it failed;
    # failing again, it waits for a newer one as before. A conflict and a broken state file keep their own rules below.
    local at=""
    [ "$(st_get FAILED_KIND)" = unhealthy ] && [ "$(st_get FAILED_RETRIED)" != "${tgt}" ] \
      && at="$(date -u -d "$(st_get FAILED_AT | sed 's/ UTC$//')" +%s 2>/dev/null)"
    if [ -n "${at}" ] && [ $(( $(date -u +%s) - at )) -ge $(( ${DGO_FOLLOW_RETRY_H:-6} * 3600 )) ]; then
      say "${what} $(short "${tgt}") left the office unhealthy at $(st_get FAILED_AT): trying it again, once"
      st_set FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" FAILED_KIND "" FAILED_RETRIED "${tgt}"
    # A CONFLICT is the two sides together: once the office's branch has moved (someone resolved it there), the
    # same target is tried again. The HP waited for a newer dgo-stable after its own .env.ex was fixed (DGO-1299).
    elif [ "$(st_get FAILED_KIND)" = names ] && [ "$(st_get FAILED_HEAD)" = "$(git rev-parse HEAD)" ]; then
      finish waiting "${what} $(short "${tgt}") removes a name an app here uses (refused $(st_get FAILED_AT)): a session must mend the app on ${BRANCH}"; return 0
    elif [ -n "$(st_get FAILED_HEAD)" ] && [ "$(st_get FAILED_HEAD)" = "$(git rev-parse HEAD)" ]; then
      # of the rest only a conflict keeps FAILED_HEAD: «waiting for a newer one» held vps1 (12-23 20:46 → 12-24) and Examplex on a
      # conflict nobody merged, each cycle saying a newer version would come — it meets the same files (DGO-4109)
      finish waiting "${what} $(short "${tgt}") conflicts with ${BRANCH} (refused $(st_get FAILED_AT)): a session must merge it by hand on ${BRANCH} — a newer one is tried as it comes, and conflicts again while ${BRANCH} keeps its side"; return 0
    elif [ -z "$(st_get FAILED_HEAD)" ]; then
      finish waiting "${what} $(short "${tgt}") failed at $(st_get FAILED_AT); waiting for a newer one"; return 0
    else
      say "${BRANCH} moved since ${what} $(short "${tgt}") $([ "$(st_get FAILED_KIND)" = names ] && echo "removed a name an app here uses" || echo "conflicted with it"): trying it again"
      st_set FAILED_TARGET "" FAILED_AT "" FAILED_HEAD ""
    fi
  fi
  # a take is first in line for the slot from here on, though the slot was free when the cycle looked: a build that
  # takes it during the merge would have the take's own `dgo run` poll behind it like everybody (DGO-1887)
  heavy_first_begin "follow ${OFFICE:-} take $(short "${tgt}")"
  SPAN_S="$(span_ms)" SPAN_OPEN=0   # the take's span starts here; pushed at its first stage (span)
  # LEFT WORK (DGO-1782). A merge refuses on any staged change and on a change here in a file the target changes too,
  # and this used to stop the take until a session cleared it — measured 2026-11-10: the HP had not updated itself
  # since 11-04, behind four files staged on 11-03 and 31 changed by sessions that had since died, told once and
  # silent after. Now each such file is looked at: one whose text here the target's side already holds (carried) or
  # that nobody touched for KEEP_AFTER is left work — a staged one the target does not touch is unstaged (its text
  # stays), the rest are kept in a commit of their own on BRANCH before the merge (a conflict then goes the way every
  # conflict goes, carried content settled). A file touched more recently may be a session at work: refused, as before.
  # Only for a take of FOLLOW: a take of the office's own branch is a fast-forward, and a commit of ours under it
  # would split the branch for good (second reader). An index left mid-conflict is never kept: its markers would be.
  # THE WRITER (C2). A fresh staged change is a writer at work, its commit most often minutes away: the take waits for
  # it, up to WRITER_WAIT, and looks again every WRITER_POLL — all of the sorting below asked again each time, since a
  # commit moves HEAD. Said once. Meanwhile the take is not first in line for the slot: a wait on a writer holds no build back.
  local keep="" unstage="" fresh_staged="" fresh_rest="" p mine writer_waited=0
  while :; do
    changed="$(git diff --name-only --no-renames "HEAD...${tgt}")"
    dirty="$(git diff --name-only --no-renames HEAD)"
    overlap="$(printf '%s\n' "${dirty}" | grep -Fx -f <(printf '%s\n' "${changed}" | sed '/^$/d') || true)"
    # …and a file the target stops tracking that this office keeps is no change in the target's way (KEPT)
    KEPT="$(untracked_by "${tgt}")"
    rest="$(printf '%s\n' "${overlap}" | grep -vFx platform.state.yaml | grep -vFx -f <(printf '%s\n' "${KEPT}") \
            | sed '/^$/d' || true)"
    keep="" unstage="" fresh_staged="" fresh_rest="" mine=1
    [ "${what}" = "${FOLLOW}" ] && [ -z "$(git ls-files -u | head -1)" ] || mine=0
    while IFS= read -r p; do
      [ -n "${p}" ] || continue
      if [ "${mine}" = 1 ] && left_work "${p}" "${tgt}"; then keep+="${p}"$'\n'; else fresh_rest+="${p}"$'\n'; fi
    done <<<"${rest}"
    while IFS= read -r p; do
      [ -n "${p}" ] || continue
      grep -qFx -- "${p}" <<<"${rest}" && continue                       # in the commit above
      [ "${p}" = platform.state.yaml ] && grep -qFx platform.state.yaml <<<"${overlap}" && continue   # its own commit below
      if [ "${mine}" = 1 ] && left_work "${p}" "${tgt}"; then unstage+="${p}"$'\n'; else fresh_staged+="${p}"$'\n'; fi
    done <<<"$(git diff --cached --name-only --no-renames)"
    [ -n "${fresh_staged}" ] && [ "${DRY}" != 1 ] && [ "${writer_waited}" -lt "${WRITER_WAIT}" ] || break
    if [ "${writer_waited}" = 0 ]; then
      say "the index holds staged changes ($(head -5 <<<"${fresh_staged}" | tr '\n' ' ')): waiting up to ${WRITER_WAIT}s for their writer"
      logline "waiting up to ${WRITER_WAIT}s for the writer of staged changes: $(head -5 <<<"${fresh_staged}" | tr '\n' ' ')"
      span "held — a session at work in $(head -5 <<<"${fresh_staged}" | tr '\n' ' ')"
      heavy_first_end
    fi
    sleep "${WRITER_POLL}"; writer_waited=$((writer_waited + WRITER_POLL))
  done
  if [ "${writer_waited}" -gt 0 ]; then
    heavy_first_begin "follow ${OFFICE:-} take $(short "${tgt}")"
    [ -n "${fresh_staged}" ] || say "the staged changes are committed or gone after ${writer_waited}s — the take goes on"
  fi
  # refused before anything moves: these are the office's side, never the target's fault (no FAILED_TARGET)
  if [ -n "${fresh_staged}" ]; then
    [ "${DRY}" = 1 ] && say "a cycle would first wait up to ${WRITER_WAIT}s for their writer"
    tell "לא ניתן לעדכן: שינויים מוכנים לקומיט — ${OFFICE}" "The index of ${BRANCH} holds staged changes ($(head -5 <<<"${fresh_staged}" | tr '\n' ' ')), touched within $((KEEP_AFTER / 3600)) h; a merge would refuse. Commit or unstage them; nothing was merged." \
      "Cannot update: changes staged for commit — ${OFFICE}"
    finish blocked "staged changes in the checkout"; return 1
  fi
  if [ -n "${fresh_rest}" ]; then
    fresh_rest="$(sed '/^$/d' <<<"${fresh_rest}")"
    tell "לא ניתן לעדכן: שינויים מקומיים בקבצים שהעדכון משנה — ${OFFICE}" "Uncommitted changes here in: ${fresh_rest//$'\n'/ } — ${what} $(short "${tgt}") changes them too, and they were touched within $((KEEP_AFTER / 3600)) h. Commit or drop them on ${BRANCH}; nothing was merged." \
      "Cannot update: local changes in files the update changes — ${OFFICE}"
    finish blocked "local changes in ${fresh_rest//$'\n'/ }"; return 1
  fi
  keep="$(sed '/^$/d' <<<"${keep}")"; unstage="$(sed '/^$/d' <<<"${unstage}")"
  added="$(git diff --name-only --no-renames --diff-filter=A "HEAD...${tgt}")"
  # on disk and NOT tracked here (a file the office already has through a cherry-pick merges cleanly). One that holds
  # the VERY bytes and mode the take adds is nobody's other work: it is kept as left work in the commit below, and the
  # merge then adds nothing over it — measured 2026-11-12, the Dell refused 45 for 21 such files (an app copied in by
  # hand before the line carried it); a file that differs, a link or an ignored one still refuses (DGO-1838).
  local same="" f mode want filemode
  filemode="$(git config --type=bool core.fileMode 2>/dev/null || echo true)"
  present=""
  while IFS= read -r f; do
    [ -n "${f}" ] || continue
    git cat-file -e "HEAD:${f}" 2>/dev/null && continue
    [ -e "${REPO_ROOT}/${f}" ] || [ -L "${REPO_ROOT}/${f}" ] || continue
    # git's own word that it is a plain untracked file by that exact name: not ignored, not under a symlinked
    # directory, not another case of the name on a case-insensitive disk (second reader)
    if [ "${mine}" = 1 ] && [ ! -L "${REPO_ROOT}/${f}" ] \
       && [ "$(git --literal-pathspecs ls-files -o --exclude-standard -- "${f}")" = "${f}" ] \
       && here_carried "${f}" "${tgt}"; then
      # the mode git will STAGE: 100755 only where it keeps modes and the owner may execute (WSL/9p: always 100644)
      want=100644
      [ "${filemode}" != false ] && [ -n "$(find "${REPO_ROOT}/${f}" -maxdepth 0 -perm -u+x 2>/dev/null)" ] && want=100755
      mode="$(git ls-tree "${tgt}" -- "${f}" | cut -d' ' -f1)"
      if [ "${mode}" = "${want}" ]; then same+="${f}"$'\n'; continue; fi
    fi
    present+="${f} "
  done <<<"${added}"
  keep="$(printf '%s\n%s' "${keep}" "${same}" | sed '/^$/d' | awk '!s[$0]++')"
  if [ -n "${present}" ]; then
    tell "לא ניתן לעדכן: קבצים מקומיים במקום שהעדכון מוסיף — ${OFFICE}" "${what} $(short "${tgt}") adds ${present}which already exist here, untracked or ignored. Move them away; nothing was merged." \
      "Cannot update: local files where the update adds files — ${OFFICE}"
    finish blocked "files already where the take adds them: ${present}"; return 1
  fi
  # an app in use right now (a meeting) is not recreated under its people: the next cycle tries again
  local busy; busy="$(take_busy)"
  if [ -n "${busy}" ]; then finish skipped "busy — ${busy//$'\n'/; }"; return 0; fi
  if [ "${DRY}" = 1 ]; then
    say "would take ${what} $(short "${tgt}") into ${BRANCH} at $(short HEAD): $(git rev-list --count "HEAD..${tgt}") commit(s), $(printf '%s\n' "${changed}" | sed '/^$/d' | wc -l | tr -d ' ') file(s)"
    grep -qFx platform.state.yaml <<<"${overlap}" && [ -e "${REPO_ROOT}/platform.state.yaml" ] \
      && say "would first commit this office's own platform.state.yaml on ${BRANCH}"
    [ -n "${KEPT}" ] && say "would keep this office's own copies, out of the index and unchanged, of what ${what} $(short "${tgt}") stops tracking: ${KEPT//$'\n'/ }"
    [ -n "${unstage}" ] && say "would unstage left work the take does not touch (its text stays): ${unstage//$'\n'/ }"
    [ -n "${keep}" ] && say "would keep left work in a commit on ${BRANCH} first: ${keep//$'\n'/ }"
    say "then: dgo run, every healthy service compared ($(services | good_names | wc -l | tr -d ' ') healthy now), push or roll back"
    predict_take "${tgt}" "${what}" && [ -n "${UNSETTLED}" ] \
      && say "…unless it is refused first: it would conflict in ${PREDICTED//$'\n'/ } — ${UNSETTLED//$'\n'/ } would not settle (predict_take)"
    return 0
  fi
  room || return 0
  # THE TAKE, PREDICTED (predict_take): one whose conflicts would not all settle is refused here, before anything moves
  # — no slot asked of a CI job, no services read. What the take commits first (the office's state, the left work) is
  # not in HEAD yet, so a conflict on one of those paths is judged again once it is, just before the merge.
  local predicted_at="" first
  if predict_take "${tgt}" "${what}"; then
    predicted_at="$(git rev-parse HEAD)"
    first="$(printf '%s\n' "${keep}" "$(grep -Fx platform.state.yaml <<<"${overlap}")" | sed '/^$/d')"
    if [ -n "$(grep -vFx -f <(printf '%s\n' "${first}" | sed '/^$/d') <<<"${UNSETTLED}" | sed '/^$/d')" ]; then
      refuse_predicted "${tgt}" "${what}"; return 1
    fi
  fi
  if [ -z "${predicted_at}" ]; then span "taking $(short "${tgt}") — not predicted (this git's merge-tree has no --write-tree)"
  elif [ -z "${PREDICTED}" ]; then span "taking $(short "${tgt}") — predicted clean"
  elif [ -z "${UNSETTLED}" ]; then span "taking $(short "${tgt}") — predicted: its conflicts settle (${PREDICTED//$'\n'/ })"
  else span "taking $(short "${tgt}") — predicted: conflicts in ${UNSETTLED//$'\n'/ }, judged again once its own commits are in"; fi
  # every check above has passed, so this take will run: a CI job on the slot is asked to make room now (want_gap)
  if [ -n "${CI_ON_SLOT}" ]; then
    want_gap || { finish skipped "a heavy job holds the slot: ${CI_ON_SLOT%% |*} — ${GAP_WHY}"; return 0; }
  fi
  before="$(settle)" || { finish skipped "the services cannot be read before the take"; return 0; }
  # with the services: the take's line names what the checkout switched from here (an app switched off just before,
  # its containers still being stopped, is lost()'s: off by the owner's word)
  APPS_START="$(checkout_apps)" || APPS_START="?"
  MODEL_START="$(model_services)" || MODEL_START=""   # what an app switched off just before had already left
  SWITCHED=""
  # asked again: the baseline may have waited minutes, and a meeting may have begun in them — seconds before the merge
  busy="$(take_busy)"
  if [ -n "${busy}" ]; then finish skipped "busy — ${busy//$'\n'/; }"; return 0; fi
  export GIT_AUTHOR_NAME="dgo-follow (${OFFICE})" GIT_COMMITTER_NAME="dgo-follow (${OFFICE})"
  export GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL:-$(git config user.email || echo "follow@${OFFICE}.invalid")}"
  export GIT_COMMITTER_EMAIL="${GIT_AUTHOR_EMAIL}"
  # …never its deletion, when the target stops tracking it: a file missing here is put back from HEAD (KEPT)
  if grep -qFx platform.state.yaml <<<"${overlap}" \
     && { [ -e "${REPO_ROOT}/platform.state.yaml" ] || ! grep -qFx platform.state.yaml <<<"${KEPT}"; }; then
    git commit -q -m "follow: ${OFFICE}'s own platform state, before taking ${what} $(short "${tgt}")" \
      -- platform.state.yaml || { finish blocked "could not commit platform.state.yaml"; return 1; }
  fi
  if [ -n "${unstage}${keep}" ]; then
    # asked again: the services may have taken minutes to settle, and a session may have come back to one of them
    while IFS= read -r p; do
      [ -n "${p}" ] || continue
      left_work "${p}" "${tgt}" || { finish skipped "${p} was touched again while the take waited"; return 0; }
    done <<<"${unstage}"$'\n'"${keep}"
    local -a paths
    if [ -n "${unstage}" ]; then
      mapfile -t paths <<<"${unstage}"
      git --literal-pathspecs reset -q -- "${paths[@]}" 2>/dev/null \
        || { finish blocked "could not unstage the left work: ${unstage//$'\n'/ }"; return 1; }
      say "unstaged left work the take does not touch (its text stays): ${unstage//$'\n'/ }"
    fi
    if [ -n "${keep}" ]; then
      mapfile -t paths <<<"${keep}"
      # the commit names its paths: whatever else a session staged meanwhile stays out of it (second reader)
      git --literal-pathspecs add -A -- "${paths[@]}" \
        && git --literal-pathspecs commit -q -o -m "follow: the work left uncommitted on ${OFFICE} — carried by ${FOLLOW} or untouched for $((KEEP_AFTER / 3600)) h or more — kept before taking ${what} $(short "${tgt}"): ${keep//$'\n'/ }" -- "${paths[@]}" \
        || { finish blocked "could not keep the left work in a commit: ${keep//$'\n'/ }"; return 1; }
      say "kept left work in $(short HEAD) on ${BRANCH}: ${keep//$'\n'/ }"
      post_notice warning "שמרתי עבודה שנשארה לא מקומטת — ${OFFICE}" \
        "$(wc -l <<<"${keep}" | tr -d ' ') file(s) changed here and left (carried by ${FOLLOW}, or untouched for $((KEEP_AFTER / 3600)) h or more) were kept in commit $(short HEAD) on ${BRANCH} before taking ${what} $(short "${tgt}"): ${keep//$'\n'/ }. Nothing was lost; a session can look at them there." \
        "kept:${OFFICE}:$(short HEAD)" "Kept work that was left uncommitted — ${OFFICE}" || true
    fi
  fi
  # A RELEASE IN STAGES was built on the HEAD of its moment (release_build: every stage and the one commit on it). A
  # commit this take just made above (the left work, the office's state) moves HEAD off it: the core is then no
  # fast-forward, and the one commit would drop that commit (the second reader). Not taken now: the next cycle builds
  # it again on the new HEAD — no failure, nothing said in the group.
  if [ "${#TAKE_STAGES[@]}" -gt 0 ] && [ "$(git rev-parse HEAD)" != "$(git rev-parse -q --verify "${tgt}^1")" ]; then
    finish skipped "${BRANCH} moved to $(short HEAD) after ${REL_VER:-the release} was built in part on its parent: built again on it next cycle"
    return 0
  fi
  # THE FILES THE TARGET STOPS TRACKING that this office keeps: copied aside now, put back after the merge (KEPT)
  KEPT="$(untracked_by "${tgt}")"
  # …and the take predicted again where HEAD moved since (its own commits above, or a session's): the very merge below
  if [ -n "${predicted_at}" ] && [ "$(git rev-parse HEAD)" != "${predicted_at}" ] && predict_take "${tgt}" "${what}" \
     && [ -n "${UNSETTLED}" ]; then
    refuse_predicted "${tgt}" "${what}"; return 1
  fi
  if ! keep_aside; then
    keep_back
    finish blocked "could not set aside this office's own copies of what $(short "${tgt}") stops tracking: ${KEPT//$'\n'/ }"
    KEPT=""; return 1
  fi
  prev="$(git rev-parse HEAD)"
  # recorded BEFORE the merge: a cycle killed from here on is settled by the next one (recover)
  st_set TAKING "${prev} ${tgt}" TAKING_WHAT "${what}" MERGED "" VERIFIED "" BEFORE "$(printf '%s' "${before}" | tr '\n' ';')"
  span "merging $(short "${tgt}") into ${BRANCH}"
  # a release taken in part (release_take) lands its first stage, the core, here: a fast-forward of HEAD
  local into="${tgt}"; [ "${#TAKE_STAGES[@]}" = 0 ] || into="${TAKE_STAGES[0]#* }"
  if ! out="$(git merge -q --no-edit -m "follow: take ${what} $(short "${tgt}") into ${BRANCH} (${GATES} green)" "${into}" 2>&1)" \
     && ! { conflicts="$(git diff --name-only --diff-filter=U)"; [ -n "${conflicts}" ] && [ "${what}" = "${FOLLOW}" ] \
            && settle_carried "${tgt}" "${conflicts}"; }; then
    local files gd; files="$(git diff --name-only --diff-filter=U | tr '\n' ' ')"; gd="$(git rev-parse --absolute-git-dir)"
    # every path resolved and then the commit failed: still the conflicts, not "refused before it started"
    [ -n "${files}" ] || files="$(tr '\n' ' ' <<<"${conflicts:-}" | sed 's/^ *$//')"
    if [ -e "${gd}/MERGE_HEAD" ] && ! merge_abort 2>/dev/null; then
      keep_back; KEPT=""
      tell "עדכון נתקע באמצע מיזוג — ${OFFICE}" "Merging ${what} $(short "${tgt}") into ${BRANCH} conflicted${files:+ in ${files}}, and \`git merge --abort\` failed: the checkout is mid-merge. A session must finish or abort it, then run \`dgo follow clear\`." \
        "Update stuck mid-merge — ${OFFICE}"
      finish blocked "mid-merge, abort failed"; return 1
    fi
    keep_back; KEPT=""   # aborted or refused: the kept files as they were, still tracked
    st_set TAKING "" MERGED "" BEFORE ""
    if [ -n "${files}" ]; then
      st_set FAILED_TARGET "${tgt}" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD "${prev}" FAILED_KIND "" FAILED_RETRIED ""
      tell_conflict "${what}" "${tgt}" "${files}"
      finish failed "merge of $(short "${tgt}") conflicts in ${files}"; return 1
    fi
    tell "לא ניתן לעדכן: git סירב למיזוג — ${OFFICE}" "Merging ${what} $(short "${tgt}") into ${BRANCH} was refused before it started: $(printf '%s' "${out}" | head -3 | tr '\n' ' ') Nothing was merged." \
      "Cannot update: git refused the merge — ${OFFICE}"
    finish blocked "merge refused: $(printf '%s' "${out}" | head -1)"; return 1
  fi
  merged="$(git rev-parse HEAD)"; st_set MERGED "${merged}"
  # the files the target stopped tracking: this office's own copies back, before anything reads them (the apps check)
  if [ -n "${KEPT}" ]; then
    keep_back
    say "${what} $(short "${tgt}") stops tracking ${KEPT//$'\n'/ } — this office's own copies kept, byte for byte, out of the index"
    logline "kept, untracked: ${KEPT//$'\n'/ } — ${what} $(short "${tgt}") stops tracking them; this office's copies, byte for byte"
    KEPT=""
  fi
  # Another office's state, merged into dgo-stable, must not decide which apps run HERE. (The office's own branch, taken
  # from origin, IS this office's decision: not checked.)
  TAKE_PREV="${prev}" TAKE_MERGED="${merged}" TAKE_APPS_MOVED=0
  # An office's own state file (untracked) is one file, not two revisions: it is read once, so a write between two
  # reads is never taken for a move (DGO-2015's second reader).
  local read_ok
  if own_state; then
    apps_before="$(declared_apps "${merged}")"; read_ok=$?; apps_after="${apps_before}"
  else
    apps_before="$(declared_apps "${prev}")" && apps_after="$(declared_apps "${merged}")"; read_ok=$?
  fi
  if [ "${read_ok}" != 0 ]; then
    reset_keep "${prev}" 2>/dev/null || { finish failed "the declared apps cannot be read, and undoing the merge was refused"; return 1; }
    st_set TAKING "" MERGED "" BEFORE ""
    if [ -n "$(declared_apps "${prev}")" ]; then   # ours reads, the merged one does not: the target's fault, not retried
      st_set FAILED_TARGET "${tgt}" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD "" FAILED_KIND "" FAILED_RETRIED ""
      tell "לא ניתן לעדכן: platform.state.yaml שבור אחרי המיזוג — ${OFFICE}" "Merged with ${what} $(short "${tgt}"), platform.state.yaml cannot be parsed. Nothing ran; ${BRANCH} is back at $(short "${prev}"). A session must merge it by hand." \
        "Cannot update: platform.state.yaml is broken after the merge — ${OFFICE}"
      finish failed "platform.state.yaml unreadable after merging $(short "${tgt}")"; return 1
    fi
    finish skipped "the apps platform.state.yaml declares cannot be read (the file, or python3 + yaml) — nothing ran"; return 0
  fi
  [ "${apps_after}" = "${apps_before}" ] || TAKE_APPS_MOVED=1
  if [ "${what}" = "${FOLLOW}" ] && [ "${TAKE_APPS_MOVED}" = 1 ]; then
    local plus minus
    plus="$(comm -13 <(printf '%s\n' "${apps_before}") <(printf '%s\n' "${apps_after}") | tr '\n' ' ')"
    minus="$(comm -23 <(printf '%s\n' "${apps_before}") <(printf '%s\n' "${apps_after}") | tr '\n' ' ')"
    reset_keep "${prev}" 2>/dev/null || { finish failed "the apps would change, and undoing the merge was refused"; return 1; }
    st_set TAKING "" MERGED "" BEFORE "" FAILED_TARGET "${tgt}" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD ""
    tell "לא ניתן לעדכן: העדכון משנה אילו יישומים רצים כאן — ${OFFICE}" "${what} $(short "${tgt}") would change which apps this office runs (${plus:+on: ${plus}}${minus:+off: ${minus}}). That is this office's decision, not a merge's: nothing ran, ${BRANCH} is back at $(short "${prev}"). A session must take it by hand." \
      "Cannot update: the update changes which apps run here — ${OFFICE}"
    finish blocked "the take would change the enabled apps (${plus:+on: ${plus}}${minus:+off: ${minus}})"; return 1
  fi
  # …nor may an app of this office be left using a name the target removed (names_gone). Like a conflict: a session mends
  # it on the branch, and once ${BRANCH} moved the same target is tried again (FAILED_HEAD).
  # (a release in stages merged its core alone: the apps' folders are still the old ones, and nothing is said of them)
  local names
  if [ "${#TAKE_STAGES[@]}" = 0 ] && names="$(names_gone "${prev}" "${merged}" "${apps_after}")"; then
    reset_keep "${prev}" 2>/dev/null || { finish failed "${names}, which the target removed, and undoing the merge was refused"; return 1; }
    st_set TAKING "" MERGED "" BEFORE "" FAILED_TARGET "${tgt}" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD "${prev}" FAILED_KIND names FAILED_RETRIED ""
    tell "לא ניתן לעדכן: יישום של הלשכה נשען על שם שהגרסה הסירה — ${OFFICE}" "${what} $(short "${tgt}") no longer declares what an app here uses: ${names}. Nothing ran; ${BRANCH} is back at $(short "${prev}"). A session must mend that app on ${BRANCH} so that it is whole on this version and on the new one (declare the name in its own compose), and once the version is in, move it to the name that replaced this one: a store under a new name holds the data from then on. The next cycle tries again." \
      "Cannot update: an app of this DGO uses a name the version removed — ${OFFICE}"
    finish failed "${names}, which $(short "${tgt}") removed — nothing ran, ${BRANCH} back at $(short "${prev}")"; return 1
  fi
  # BEFORE ANYTHING IS RECREATED: the scoped copy of what this take can damage, and the old copies pruned by their
  # retention (DGO-3006). Nothing has run yet at this point, so a copy that cannot be taken is undone by bringing
  # ${BRANCH} back to where it was — never by a recreate on a copy-less take.
  # (a release in stages: the copy covers all it will move, the one commit the stages become — not the core alone)
  local scope="${merged}"; [ "${#TAKE_STAGES[@]}" = 0 ] || scope="${tgt}"
  if ! pre_update_backup "${prev}" "${scope}"; then
    if reset_keep "${prev}" 2>/dev/null; then
      st_set TAKING "" MERGED "" BEFORE ""
      tell "עדכון לא בוצע — לא נלקח גיבוי — ${OFFICE}" "The take of ${what} $(short "${tgt}") was NOT run: the scoped backup before it could not be taken (data/follow/backup-*.log says where). Nothing was recreated, and ${BRANCH} is back at $(short "${prev}"). The next cycle tries again." \
        "Update not done — no backup was taken — ${OFFICE}"
      finish failed "no backup before the take — nothing ran, ${BRANCH} back at $(short "${prev}")"
    else
      tell "עדכון נתקע — לא נלקח גיבוי ולא ניתן לחזור — ${OFFICE}" "The scoped backup before taking $(short "${tgt}") could not be taken, and going back to $(short "${prev}") was refused by git. Nothing was recreated. A session must look at \`git status\` and \`dgo follow clear\`." \
        "Update stuck — no backup was taken and it cannot go back — ${OFFICE}"
      finish failed "the backup before the take failed, and undoing the merge was refused"
    fi
    return 1
  fi
  # THE COPY TOOK ROOM ITSELF (DGO-4061): the floor above was read before it, and at Exampleu on 2026-12-23 a copy of
  # 10.9 GB left 2 of the 13 GiB it had admitted — the builds then took the rest, and two databases restarted in a loop
  # for three minutes on a full disk. So the floor is asked again (DGO_DISK_ADMITTED: not the first answer), before
  # anything is built. The copy stays: the next cycle finds it taken, and starts once there is room for what follows it.
  if ! DGO_DISK_ADMITTED="" office_disk admit; then
    if reset_keep "${prev}" 2>/dev/null; then
      st_set TAKING "" MERGED "" BEFORE ""
      no_room; return 0
    fi
    finish failed "the backup before the take left too little room, and undoing the merge was refused"; return 1
  fi
  say "took ${what} $(short "${tgt}") into ${BRANCH} — bringing the office up on it"
  local took_at; took_at="$(date +%s)"   # a container started from here on runs the take's code (folders_changed)
  # ready-made images (images_pull): pulled, and the rest built — then the run builds nothing again; else as always
  rc=0
  span "bringing the office up on $(short "${tgt}")"
  # (a release in stages names no commit the line proved, so nothing is pulled for it)
  if [ "${#TAKE_STAGES[@]}" = 0 ] && images_pull "${tgt}"; then DGO_PREBUILT=1 office_run take || rc=$?; else office_run take || rc=$?; fi
  if after="$(settle)"; then note_switched; bad="$(lost "${before}" "${after}")"; else bad="the services cannot be read"; fi
  [ "${rc}" = 0 ] || bad="${bad:+${bad}$'\n'}dgo run exited ${rc}"
  if [ -n "${bad}" ]; then
    rollback "${prev}" "${merged}" "${tgt}" "${bad//$'\n'/, }${SWITCHED:+; switched during the take: ${SWITCHED//$'\n'/, }}"
    return 1
  fi
  # A RELEASE IN STAGES (release_take): the core is up and healthy; now app by app — its folder, a run of its own
  # services, and every service healthy before the next. Any stage that fails rolls the WHOLE take back to prev: the
  # stages become one commit, or none of them stays. Then the stages become that one commit (same tree: no file moves).
  local stage s_app s_commit s_svcs
  for stage in "${TAKE_STAGES[@]:1}"; do
    s_app="${stage%% *}" s_commit="${stage#* }"
    span "bringing ${s_app} up on $(short "${s_commit}")"
    # the files this stage stops tracking that the office keeps: aside and back around it, as around the merge above
    KEPT="$(untracked_by "${s_commit}")"
    if ! keep_aside; then
      keep_back; KEPT=""
      rollback "${prev}" "${merged}" "${tgt}" "${s_app}: this office's own copies of what it stops tracking could not be set aside"; return 1
    fi
    if ! git merge -q --ff-only "${s_commit}" >/dev/null 2>&1; then
      keep_back; KEPT=""
      rollback "${prev}" "${merged}" "${tgt}" "${s_app}: git could not move ${BRANCH} to its stage"; return 1
    fi
    keep_back; KEPT=""
    merged="${s_commit}"; st_set MERGED "${merged}"
    s_svcs=""; app_on "${s_app}" && s_svcs="$(app_services "${s_app}" | awk '{print $2}' | paste -sd' ' -)"
    rc=0
    # shellcheck disable=SC2086 — service names, one word each
    [ -z "${s_svcs}" ] || office_rebuild ${s_svcs} || rc=$?
    if after="$(settle)"; then note_switched; bad="$(lost "${before}" "${after}")"; else bad="the services cannot be read"; fi
    [ "${rc}" = 0 ] || bad="${bad:+${bad}$'\n'}dgo run of ${s_app} exited ${rc}"
    if [ -n "${bad}" ]; then
      rollback "${prev}" "${merged}" "${tgt}" "${s_app}: ${bad//$'\n'/, }${SWITCHED:+; switched during the take: ${SWITCHED//$'\n'/, }}"
      return 1
    fi
  done
  if [ "${#TAKE_STAGES[@]}" -gt 0 ] && [ "${merged}" != "${tgt}" ]; then
    # a session's commit on top of the last stage is its own: never reset away (rollback() holds the same rule)
    if [ "$(git rev-parse HEAD)" != "${merged}" ]; then moved_on_top "${tgt}"; return 1; fi
    reset_keep "${tgt}" 2>/dev/null || { rollback "${prev}" "${merged}" "${tgt}" "its stages could not become one commit"; return 1; }
    merged="${tgt}"; st_set MERGED "${merged}"
  fi
  # healthy: what recover() trusts, origin's ref being no proof for an own-branch take. With it, what the take still owes
  # (AFTER_PENDING, DGO-4199): a cycle stopped in the two steps below leaves them to the next one (after_retry)
  st_set VERIFIED "${merged}" AFTER_PENDING "${prev} ${merged} ${took_at} 0 ${what} $(short "${tgt}")"
  build_turn_drop   # …and the images it replaced need no name any more (lib.sh build_turn_hold, DGO-4655)
  local rebuilt=1
  images_refresh "${what} $(short "${tgt}")" || rebuilt=0
  # …and a service whose read-only FOLDER mount holds a file the merge changed, still running what it loaded before the
  # take (folders_changed). Its recreate is the first time the merged code runs, so it is judged like the bring-up (F3):
  # settle + lost against the services before the take — a loss or a failed recreate is said, and the take's own line
  # waits, as for a failed rebuild. The take stands: its code is merged, and going back would not undo a recreate.
  local folded fl_svc bad_after
  local -a fl=()
  if ! folded="$(folders_changed "${prev}" "${merged}" "${took_at}")"; then
    # nothing to keep for a retry (the services are unknown), and the next cycle finds HEAD at the target: said, once
    # …on the services' row: the «green is in the branch» path re-checks nothing, so it must not close it (its reader)
    folders_unchecked "${what} $(short "${tgt}")" && rebuilt=0
    folded=""   # whatever a failed check printed is no list to recreate (as before: this branch recreated nothing)
  fi   # (a later take's check that runs is no answer to this one: it reads its own diff — the third reader)
  if [ -n "${folded}" ]; then
    while IFS= read -r fl_svc; do [ -n "${fl_svc}" ] && fl+=("${fl_svc}"); done <<<"${folded}"
    folders_refresh "${took_at}" "${fl[@]}" \
      || { TWIN_TITLE="A service runs old code after an update — ${OFFICE}" \
           tell_svc "שירות רץ על קוד ישן אחרי עדכון — ${OFFICE}" "After taking ${what} $(short "${tgt}"), recreating the services whose code is mounted as a folder the take changed failed (data/follow/run-*-recreate.log): they run the code from before it; the next cycle tries again." folders $(printf '%s\n' "${fl[@]}" | awk '{print $1}') && rebuilt=0; }
    if after="$(settle)"; then note_switched; bad_after="$(lost "${before}" "${after}")"; else bad_after="the services cannot be read"; fi
    local fell_after; fell_after="$(printf '%s\n' "${fl[@]}" | awk '{print $1}')"
    [ "${bad_after}" = "the services cannot be read" ] || fell_after="$(awk '{print $1}' <<<"${bad_after}")"
    # shellcheck disable=SC2086 — the names, one word each
    [ -z "${bad_after}" ] \
      || { TWIN_TITLE="A service fell after an update — ${OFFICE}" \
           tell_svc "שירות נפל אחרי עדכון — ${OFFICE}" "After taking ${what} $(short "${tgt}"), recreating the services whose code is mounted as a folder the take changed left: ${bad_after//$'\n'/, }. The take is merged; a session must look." fell ${fell_after} && rebuilt=0; }
  fi
  st_set AFTER_PENDING ""   # both steps are done, or said: nothing is owed to a later cycle
  # what came with the take and is not up (added_down): read again here, after the rebuilds and the recreates above; one
  # still starting has had its time twice over. It has a row, open until it is good twice, and no good news is told.
  local well=healthy now fell_names=""
  now="$(settle)" || now="${after}"
  note_switched
  added_down "${before}" "${now}" "${what}" "${tgt}" "${bad_after:-}" || rebuilt=0
  if [ -n "${bad_after:-}" ]; then
    fell_names="${bad_after}"
    [ "${bad_after}" = "the services cannot be read" ] || fell_names="$(awk '{print $1}' <<<"${bad_after}" | paste -sd' ' -)"
  fi
  [ -z "${fell_names}${ADDED_DOWN}" ] || well="not healthy: ${fell_names}${fell_names:+${ADDED_DOWN:+ }}${ADDED_DOWN}"
  if [ "$(git rev-parse HEAD)" != "${merged}" ]; then moved_on_top "${tgt}"; return 1; fi
  local held=""; [ "$(git rev-parse -q --verify "refs/remotes/origin/${BRANCH}")" = "${merged}" ] && held="origin's own commit (nothing to push)"
  # the merge itself, not HEAD: a commit landing between the check above and the push is never pushed unchecked
  if push_branch "${merged}"; then
    [ -z "${NO_BRANCH}" ] || held="origin has no ${BRANCH} (this office's own: nothing to push)"
    [ -z "${NO_PUSH}" ] || held="this office follows its own ${BRANCH}: what it took is its own, never pushed"
    st_set TAKING "" MERGED "" BEFORE "" FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" PUSH_PENDING ""
    finish took "${what} $(short "${tgt}") into ${BRANCH} at $(short HEAD), ${well}, ${held:-pushed}${VIA_USED:+, through ${VIA_USED}}${SWITCHED:+; switched during the take: ${SWITCHED//$'\n'/, }}"
    [ "${rebuilt}" = 0 ] || told_took "${what}" "${tgt}"   # a failed rebuild's row names the take, and stays open
  else
    st_set TAKING "" MERGED "" BEFORE "" FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" PUSH_PENDING "${merged}"
    finish took "${what} $(short "${tgt}") into ${BRANCH}, ${well} — the push${VIA_USED:+ through ${VIA_USED}} was refused, the next cycle pushes again${SWITCHED:+; switched during the take: ${SWITCHED//$'\n'/, }}"
    tell "המשרד עודכן אבל הענף לא נדחף — ${OFFICE}" "${BRANCH} took ${what} $(short "${tgt}") (${well}), but pushing it${VIA_USED:+ through ${VIA_USED}} was refused; the next cycle pushes again." \
      "The office was updated but the branch was not pushed — ${OFFICE}"
  fi
  # What the take's builds replaced is given back now, not the day the disk is full (DGO-1393): the dangling images —
  # never a tagged image, a volume or a container; the build cache keeps its weekly prune (scripts/dc). After the push
  # and the bookkeeping, so a cycle stopped in the middle of it leaves no open take for the next one to roll back.
  office_disk reclaim
  return 0
}

recover_added() {   # target — what the take a stopped cycle verified had added, looked at now: ADDED_DOWN (and its row)
  local now
  ADDED_DOWN=""
  now="$(settle)" || return 0
  added_down "$(st_get BEFORE | tr ';' '\n')" "${now}" "$(st_get TAKING_WHAT)" "$1" || true
}
recover() {   # an open take from a cycle that did not finish → 0 to go on, 1 when this cycle must stop here
  local taking prev tgt merged head
  # no take is open: a second name an earlier one left (it went back, or was stopped after VERIFIED) is needed no more,
  # and the next take must not find it standing for an image of before (lib.sh build_turn_hold, DGO-4655)
  taking="$(st_get TAKING)"; [ -n "${taking}" ] || { build_turn_drop; return 0; }
  prev="${taking%% *}"; tgt="${taking#* }"; merged="$(st_get MERGED)"; head="$(git rev-parse HEAD)"
  # killed in the instant between the merge landing and MERGED being written: HEAD is the fast-forward to tgt, or a
  # merge whose parents are prev and tgt (never just "a commit on prev": that may be a session's, and is not ours)
  if [ -z "${merged}" ] && [ "${head}" != "${prev}" ] \
     && { [ "${head}" = "${tgt}" ] || { [ "$(git rev-parse -q --verify "${head}^1")" = "${prev}" ] \
                                         && [ "$(git rev-parse -q --verify "${head}^2")" = "${tgt}" ]; }; }; then
    merged="${head}"
  fi
  # …and a release taken in stages (release_take), stopped on one of its stage commits or on the one commit they become:
  # that is the take's, never verified (VERIFIED is written only after the last stage) — so it is rolled back below
  if [ "${head}" != "${prev}" ] && [ "${head}" != "${merged}" ] && git merge-base --is-ancestor "${prev}" "${head}" 2>/dev/null \
     && { [ "${head}" = "${tgt}" ] || git log -1 --format=%B "${head}" | grep -q '^Release-Stage: v'; }; then
    merged="${head}"
  fi
  if [ -n "${merged}" ] && [ "${head}" = "${merged}" ]; then
    # verified by an earlier cycle — unless that take had already failed. Origin's branch at the merge proves it only
    # for a take of FOLLOW (that merge reaches origin only by the push of a verified take); a take of the office's own
    # branch IS origin's commit from the start (a fast-forward), so a cycle killed in its `dgo run` would read as
    # verified — the client office on the public release takes nothing else (DGO-1819): VERIFIED, written once healthy.
    if [ -z "$(st_get WHY)" ] && { [ "$(st_get VERIFIED)" = "${merged}" ] \
         || { [ "$(st_get TAKING_WHAT)" = "${FOLLOW}" ] && [ "$(git rev-parse -q --verify "refs/remotes/origin/${BRANCH}")" = "${merged}" ]; }; }; then
      # verified; only the bookkeeping was lost — and the push too, when the cycle was killed in it: then it is
      # pending, and the next cycle pushes it (the second reader of DGO-1819)
      local pend=""; [ "$(git rev-parse -q --verify "refs/remotes/origin/${BRANCH}")" = "${merged}" ] || pend="${merged}"
      recover_added "${tgt}"
      st_set TAKING "" MERGED "" BEFORE "" FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" PUSH_PENDING "${pend}"
      finish took "$(short "${tgt}") into ${BRANCH} (verified by an earlier cycle$([ -n "${pend}" ] && echo ", its push pending")${ADDED_DOWN:+, not up: ${ADDED_DOWN}})"
      # …and so was its line: told now, by what the take was (an own-branch take never is)
      [ -n "${ADDED_DOWN}" ] || [ "$(st_get AFTER_FAILED)" = "${merged}" ] || told_took "$(st_get TAKING_WHAT)" "${tgt}"
      return 1
    fi
    local why; why="$(st_get WHY)"
    rollback "${prev}" "${merged}" "${tgt}" "${why:-the cycle that took it was stopped before its health check finished}"
    return 1
  fi
  if [ "${head}" = "${prev}" ]; then
    if [ -n "${merged}" ]; then   # rolled back, then stopped before the run: run it, so the office matches its files
      local why rc=0; why="$(st_get WHY)"
      st_set FAILED_TARGET "${tgt}" FAILED_AT "$(date -u '+%F %T UTC')" FAILED_HEAD "" FAILED_KIND "" FAILED_RETRIED ""
      office_run rollback || rc=$?
      st_set TAKING "" MERGED "" BEFORE "" WHY ""
      tell "עדכון ${FOLLOW} נכשל והוחזר — ${OFFICE}" "$(short "${tgt}") left the office unhealthy (${why:-its take was stopped before it was verified}), so ${BRANCH} is back at $(short "${prev}") (dgo run exit ${rc}). It is not taken again until a newer one is green. Logs: data/follow/." \
        "Update of ${FOLLOW} failed and was rolled back — ${OFFICE}"
      finish failed "$(short "${tgt}") rolled back by an earlier cycle; the office was brought up on $(short "${prev}") again"
      return 1
    fi
    st_set TAKING "" MERGED "" BEFORE "" WHY ""
    return 0                      # stopped before the merge landed: nothing to settle
  fi
  if [ -n "${merged}" ] && git merge-base --is-ancestor "${merged}" HEAD; then
    # A take VERIFIED healthy, with commits on top: the sessions' own, committed while it ran. On the HP, where a dozen
    # sessions commit all day, every take parked here until a session cleared it by hand (11-25, then 11-27 16:08Z;
    # DGO-1887, DGO-2145) and the office fell days behind. The take is done; what landed on top is the sessions', as any
    # commit of theirs is. The merge itself is what is pushed, when origin lacks it — never HEAD (as for a refused
    # push). A take never verified stays sticky: nothing checked it.
    if [ -z "$(st_get WHY)" ] && [ "$(st_get VERIFIED)" = "${merged}" ]; then
      local pend=""; git merge-base --is-ancestor "${merged}" "refs/remotes/origin/${BRANCH}" 2>/dev/null || pend="${merged}"
      recover_added "${tgt}"
      st_set TAKING "" MERGED "" BEFORE "" FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" PUSH_PENDING "${pend}"
      finish took "$(short "${tgt}") into ${BRANCH} (verified by an earlier cycle; $(git rev-list --count "${merged}..HEAD") commit(s) of the office's own on top$([ -n "${pend}" ] && echo ", its push pending")${ADDED_DOWN:+, not up: ${ADDED_DOWN}})"
      [ -n "${ADDED_DOWN}" ] || [ "$(st_get AFTER_FAILED)" = "${merged}" ] || told_took "$(st_get TAKING_WHAT)" "${tgt}"
      return 1
    fi
    moved_on_top "${tgt}"; return 1
  fi
  st_set TAKING "" MERGED "" BEFORE "" WHY ""   # someone reset it away by hand: nothing of it is left to settle
  return 0
}

# ── a take gets its gap (DGO-2164) ───────────────────────────────────────────────────────────────
# One heavy job at a time on a machine (lib.sh heavy_admit). On an office that runs the CI runner, its jobs hold that
# slot one after another while the line moves, and a cycle that only skipped on a held slot took only when its minute
# fell between two jobs. The Dell's one take by itself since 11-13 needed its runner paused by hand (04:01–04:45Z), and
# on 11-22 four of its cycles in a row met a job there. So a cycle that finds a CI job on the slot still reads the line
# (CI_ON_SLOT). take(), once every check of its own has passed, asks the runner to stand aside: it holds the lock
# heavy.want, which the runner's agent honours between jobs (apps/ci-runner/agent.sh). The job running finishes, the
# next ones wait on GitHub, and the owner's own pause is never touched. take() waits, bounded, until the runner says
# its listener stopped and the slot is free — not for the load the job leaves behind, which is no reason to put a take
# off (C2; the heavy slot's memory floor is what a build needs). ONE process holds the lock and ends with this cycle
# (`tail --pid`), so the kernel lets go of it however the cycle ends, a kill included, and nothing the take starts
# inherits it. The second reader of a first version found the flaws this one is built against (on DGO-2164).
GAP_WAIT="${DGO_FOLLOW_GAP_WAIT_S:-3600}"     # the longest wait for the running job: a proof takes ~15 min, a leg ~8
GAP_POLL="${DGO_FOLLOW_GAP_POLL_S:-15}"
for _g in GAP_WAIT GAP_POLL; do               # 1–99999 s, or the default, said: a 0 poll would spin
  case "${!_g}" in ''|*[!0-9]*|0*|??????*)
    warn "DGO_FOLLOW_${_g}_S=${!_g} is not 1–99999 seconds — the default applies"
    case "${_g}" in GAP_WAIT) GAP_WAIT=3600 ;; GAP_POLL) GAP_POLL=15 ;; esac ;;
  esac
done
CI_ON_SLOT=""                                 # the CI job's holder line, when this cycle met one on the slot
WANT_LOCK="${REPO_ROOT}/data/.locks/heavy.want"
WANT_HOLDER="" GAP_WHY=""
runner_listening() {   # «false» once the runner's listener is stopped (no job can start); «true»; or «» unread
  "${DGO_FOLLOW_BBOX:-$(office_cmd)}" ci-runner status --json 2>/dev/null | python3 -c 'import json, sys
d = json.load(sys.stdin).get("data") or {}
print("true" if d.get("listener") else "false")' 2>/dev/null
}
want_release() { [ -z "${WANT_HOLDER}" ] || kill "${WANT_HOLDER}" 2>/dev/null; WANT_HOLDER=""; }
want_gap() {   # → 0 once the runner stands aside and the slot is free; 1 to skip (GAP_WHY)
  local waited=0 heard unread=0
  mkdir -p "${REPO_ROOT}/data/.locks" || { GAP_WHY="no locks folder"; return 1; }
  # created writable by anyone (umask 0): a cycle as root must not leave a lock a cycle as the office's user cannot open
  bash -c 'umask 0; exec 9>>"$1" || exit 1; flock -w 5 9 || exit 1; exec tail --pid="$2" -f /dev/null' _ "${WANT_LOCK}" "$$" &
  WANT_HOLDER=$!
  say "a take is due and a CI job holds the slot (${CI_ON_SLOT%% |*}): the runner is asked to stand aside"
  while :; do
    kill -0 "${WANT_HOLDER}" 2>/dev/null || { WANT_HOLDER=""; GAP_WHY="the want lock could not be held"; return 1; }
    heard="$(runner_listening)"
    # a runner whose status cannot be read four times running (its app restarting, an answer that is not its JSON)
    # is not waited on for the hour: the lock is let go at once, and the next cycle asks again (the second reader)
    if [ -z "${heard}" ]; then unread=$((unread + 1)); else unread=0; fi
    [ "${unread}" -lt 4 ] || { want_release; GAP_WHY="the runner's status could not be read"; return 1; }
    [ "${heard}" = false ] && [ "$(heavy_slot_status)" = free ] && break
    [ "${waited}" -lt "${GAP_WAIT}" ] || { want_release; GAP_WHY="no gap within ${GAP_WAIT}s"; return 1; }
    sleep "${GAP_POLL}"; waited=$((waited + GAP_POLL))
  done
  say "the runner stands aside and the slot is free after ${waited}s — the take goes on"
  return 0
}

# STALE GIT LOCKS (C2). git never clears a lock its killed writer left. data/follow/log said «a merge, rebase or git
# command is in flight» on every cycle from 11-18 17:06Z to 11-19 10:03Z, about 17 h behind one lock; and on 2026-11-28
# a gc killed with the cycle's container left .git/HEAD.lock and logs/HEAD.lock (0 bytes), which held every commit on
# the HP for 19 minutes until a session removed them. A session's git holds its lock for seconds, minutes at most: one
# untouched for STALE_LOCK is a writer that died, and the cycle removes it, saying each with its age. MERGE_HEAD and a
# rebase's folder are states, not locks — they stay recover()'s and the in-flight check's.
stale_locks() {   # <git dir> — removes (a dry run: names) each git lock in it older than STALE_LOCK seconds
  local gd="$1" f m age now rel
  now="$(date +%s)"
  while IFS= read -r f; do
    [ -n "${f}" ] && [ -f "${f}" ] || continue
    m="$(stat -c %Y -- "${f}" 2>/dev/null || stat -f %m -- "${f}" 2>/dev/null)" || continue
    age=$((now - m)); [ "${age}" -ge "${STALE_LOCK}" ] || continue
    rel="${f#"${REPO_ROOT}/"}"
    if [ "${DRY}" = 1 ]; then say "would remove a stale git lock: ${rel}, $((age / 60)) min old"; continue; fi
    if rm -f -- "${f}" 2>/dev/null && [ ! -e "${f}" ]; then
      say "removed a stale git lock: ${rel}, $((age / 60)) min old"; logline "removed a stale git lock: ${rel}, $((age / 60)) min old"
    else
      say "a stale git lock could not be removed: ${rel}, $((age / 60)) min old"; logline "a stale git lock could not be removed: ${rel}, $((age / 60)) min old"
    fi
  done < <(printf '%s\n' "${gd}/index.lock" "${gd}/HEAD.lock" "${gd}/logs/HEAD.lock" "${gd}/packed-refs.lock"
           find "${gd}/refs" -type f -name '*.lock' 2>/dev/null)
}

# ── one cycle ─────────────────────────────────────────────────────────────────────────────────────
cycle() {
  local gd green target slot
  state_dir_to_owner              # first: a root cycle's writes must never lock the owner's cycles out (DGO-3124)
  if [ "${DRY}" != 1 ]; then
    # under a heavy job the heal waits for the next trigger or cycle — said, since not every heavy job runs an `up`
    if [ "$(heavy_slot_status)" = free ]; then office_heal; else say "the heal is put off: a heavy job holds the slot"; fi
  fi
  [ "${HEAL}" = 0 ] || return 0
  # The services' row (tell_svc) closes only when a cycle finds its causes gone — never by all_clear. Asked FIRST, so it
  # judges what earlier cycles said, never what this one is about to say (a service that fell this minute reads
  # «running» between two restarts); and before «DGO_FOLLOW is empty», so an office that stopped following can close it.
  [ "${DRY}" = 1 ] || svc_clear
  [ -n "${FOLLOW}" ] || { say "DGO_FOLLOW is empty — this office does not follow"; return 0; }
  # A DECLARED HOLD (hold_parse): the cycle stops here, before anything that moves the office — the slot's wait, the
  # fetch, the settling of an open take, an earlier take's recreates, a take. Once it is over, said once, and on.
  if hold_parse "${HOLD_DECL}"; then held; return 0; fi
  hold_over
  [ "${DRY}" != 1 ] || room_dry   # first, since a dry run blocked further on never reaches the take's own room()
  [ -n "${BRANCH}" ] || { tell "לא ניתן לעקוב: DGO_BRANCH ריק — ${OFFICE}" "DGO_FOLLOW=${FOLLOW} is declared, but the office's own branch (DGO_BRANCH) is not: nothing is merged without it." \
    "Cannot follow: DGO_BRANCH is empty — ${OFFICE}"; return 1; }
  mkdir -p "${REPO_ROOT}/data/.locks" "${STATE_DIR}" || return 1
  # A CI job on the slot: the cycle still reads the line, and a take asks the runner to stand aside (want_gap) —
  # unless a take is open (recover() may need the slot). Anything else on the slot (a build, a recreate, a take) is
  # waited out, as before.
  local gates_on_slot=""   # the gate run's holder line, when this cycle does nothing but held_retry beside it
  slot="$(heavy_slot_status)"
  # …a build or a recreate on it is waited for, up to SLOT_WAIT, before the cycle gives its turn away (DGO-1887)
  if [ "${slot}" != free ] && [ "${SLOT_WAIT}" -gt 0 ] && [ "${DRY}" != 1 ]; then
    case "${slot}" in
      "ci "*) ;;
      *) local waited=0
         say "a heavy job holds the slot (${slot%% |*}) — waiting up to ${SLOT_WAIT}s for it, first in line"
         # …first in line: another build that finds the slot free lets this cycle go first, until it ends (lib.sh
         # heavy_first_begin; the EXIT trap above ends it). It lost every release to the agents' builds (DGO-1887).
         heavy_first_begin "follow ${OFFICE:-}"
         while [ "${waited}" -lt "${SLOT_WAIT}" ] && [ "$(heavy_slot_status)" != free ]; do sleep 5; waited=$((waited + 5)); done
         slot="$(heavy_slot_status)"
         [ "${slot}" = free ] && say "the slot is free after ${waited}s" ;;
    esac
  fi
  if [ "${slot}" != free ]; then
    case "${slot}" in "ci "*) [ "${DRY}" = 1 ] || [ -n "$(st_get TAKING)$(st_get AFTER_PENDING)" ] || CI_ON_SLOT="${slot}" ;; esac
    # …and under a GATE run, only what waited over its bound for a quiet moment is still brought up (held_retry, below):
    # one session's gates after another held the HP's slot at every cycle for two hours past that bound (DGO-4567).
    case "${slot}" in "gates:"*) [ "${DRY}" = 1 ] || [ -n "$(st_get TAKING)$(st_get AFTER_PENDING)" ] || gates_on_slot="${slot}" ;; esac
    [ -n "${CI_ON_SLOT}${gates_on_slot}" ] || { finish skipped "a heavy job holds the slot: ${slot}"; return 0; }
  fi
  [ "$(git rev-parse --abbrev-ref HEAD)" = "${BRANCH}" ] \
    || { tell "לא ניתן לעקוב: המשרד לא על הענף שלו — ${OFFICE}" "The checkout is on $(git rev-parse --abbrev-ref HEAD), not ${BRANCH} (DGO_BRANCH). Nothing was merged." \
         "Cannot follow: the office is not on its own branch — ${OFFICE}"; finish blocked "not on ${BRANCH}"; return 1; }
  gd="$(git rev-parse --absolute-git-dir)"
  stale_locks "${gd}"   # first: a dead writer's lock would read as «in flight» below, and refuse every commit meanwhile
  # a merge OUR open take left mid-way (the cycle killed between its conflicted merge and the carried commit) is ours to
  # abort, so recover() can settle the take; any other merge in flight is someone else's
  if [ "${DRY}" != 1 ] && [ -e "${gd}/MERGE_HEAD" ] && [ -n "$(st_get TAKING)" ] \
     && [ "$(head -1 "${gd}/MERGE_HEAD")" = "$(st_get TAKING | cut -d' ' -f2)" ]; then
    merge_abort 2>/dev/null && say "aborted the merge an earlier cycle left mid-way (its open take)"
  fi
  if [ -e "${gd}/MERGE_HEAD" ] || [ -d "${gd}/rebase-merge" ] || [ -d "${gd}/rebase-apply" ] || [ -e "${gd}/index.lock" ]; then
    finish skipped "a merge, rebase or git command is in flight in the checkout"; return 0
  fi
  [ -z "${gates_on_slot}" ] || { held_retry "${gates_on_slot}"; finish skipped "a heavy job holds the slot: ${slot}"; return 0; }
  # a folder-mounted service an earlier take could not recreate (its app was busy, or the recreate failed): again now —
  # before the fetch, which it does not need (a fetch that fails would otherwise hold it back too)
  # (not under a CI job: their recreates would wait behind it for the slot; a later cycle retries them)
  # …after what a take stopped behind its health check still owes: its folders are handed to folders_retry
  [ "${DRY}" = 1 ] || [ -n "${CI_ON_SLOT}" ] || after_retry || return 0
  [ "${DRY}" = 1 ] || [ -n "${CI_ON_SLOT}" ] || folders_retry
  [ "${DRY}" = 1 ] || [ -n "${CI_ON_SLOT}" ] || held_retry
  # a declaration to fix: an office whose own path does not start with / (`vps1:git/gh/…`) — said as that, first, so it
  # is never read as «no path of its own» below
  local e bad=""
  for e in ${_VIA_LIST[@]+"${_VIA_LIST[@]}"}; do case "${e}" in *:/*) ;; *:*) bad="${e}"; break ;; esac; done
  if [ -n "${bad}" ]; then
    tell "לא ניתן לעקוב: נתיב לא תקין ב-DGO_FOLLOW_VIA — ${OFFICE}" "DGO_FOLLOW_VIA names «${bad}»: an office's own path is <office>:/git/gh/<account>/<owner>/<repo>.git, starting with /. Nothing was fetched." \
      "Cannot follow: an invalid path in DGO_FOLLOW_VIA — ${OFFICE}"
    finish blocked "DGO_FOLLOW_VIA entry ${bad}: its path must start with /"; return 1
  fi
  # …and a declaration missing (an office named without a path of its own, and no DGO_FOLLOW_VIA_PATH): no cycle fixes that
  if [ -z "${VIA_PATH}" ] && via_bare; then
    tell "לא ניתן לעקוב: DGO_FOLLOW_VIA_PATH ריק — ${OFFICE}" "DGO_FOLLOW_VIA=${VIA} is declared, but not the path of the repository on its git app (DGO_FOLLOW_VIA_PATH=/git/gh/<account>/<owner>/<repo>.git, or <office>:/git/gh/… for one office). Nothing was fetched." \
      "Cannot follow: DGO_FOLLOW_VIA_PATH is empty — ${OFFICE}"
    finish blocked "DGO_FOLLOW_VIA=${VIA} without DGO_FOLLOW_VIA_PATH"; return 1
  fi
  resolve_src || { finish skipped "the git app of $(via_names) cannot be reached (DGO_FOLLOW_VIA)${VIA_WHY:+ — ${VIA_WHY:0:300}}"; return 0; }
  # A fetch that fails says git's own verdict and how long it took. Without them the Dell said «fetch of dgo-stable
  # failed (through macbook)» on every cycle for nine days, and nobody could tell a pack that stopped on its way (git's
  # low-speed bound, NET_SLOW) from a refusal in its own checkout (a ref it could not lock): 11-22, its git app's door
  # handed the whole pack over (5.2 MB in 2.6 s) and the cycle still failed a minute later (DGO-2164).
  local fetch_t0 fetch_err
  fetch_t0="$(date +%s)"
  if ! fetch_err="$(git fetch -q "${SRC}" "+refs/heads/${FOLLOW}:refs/remotes/origin/${FOLLOW}" 2>&1 >/dev/null)"; then
    fetch_err="$(git_said "${fetch_err}")"
    # git 2.53 says «reference already exists» of a ref another process holds, and never the lock (measured on the Dell,
    # 2026-12-29): where the ref's lock file is there, the line names it, whatever git's wording is
    local ref_lock; ref_lock="$(git rev-parse --path-format=absolute --git-path "refs/remotes/origin/${FOLLOW}.lock" 2>/dev/null)"
    [ -z "${ref_lock}" ] || [ ! -e "${ref_lock}" ] || grep -q '\.lock' <<<"${fetch_err}" \
      || fetch_err="${fetch_err:-error: git said nothing} (cannot lock ref: ${ref_lock} exists)"
    finish skipped "fetch of ${FOLLOW} failed${VIA_USED:+ (through ${VIA_USED})} after $(( $(date +%s) - fetch_t0 )) s${fetch_err:+: ${fetch_err:0:200}}"
    return 0
  fi
  st_set LAST_VIA "${VIA_USED}"   # which office's git app served it (empty: origin itself) — `status` says, a take's line too
  # the office's own branch as origin holds it, read for this cycle: only a fetch that worked may count what origin
  # lacks — a stale ref would give a wrong number (DGO-4146)
  local own_fetched=0
  git fetch -q "${SRC}" "+refs/heads/${BRANCH}:refs/remotes/origin/${BRANCH}" 2>/dev/null && own_fetched=1
  [ "${DRY}" = 1 ] || UPDATES_DUE=1       # the facts «עדכונים» shows, read at this cycle's `finish` (DGO-3844, DGO-4559)
  [ "${DRY}" = 1 ] || recover || return 0
  # a take whose line could not be posted is told now — or, while a row is open, once that row is closed
  local waiting; waiting="$(st_get TOLD_PENDING)"
  # shellcheck disable=SC2086
  [ "${DRY}" = 1 ] || [ -z "${waiting}" ] || [ -n "$(st_get NOTICE)" ] || told_took ${waiting}

  # the office's own branch, pushed from elsewhere: a take of its own
  if git rev-parse -q --verify "refs/remotes/origin/${BRANCH}" >/dev/null && ! git merge-base --is-ancestor "origin/${BRANCH}" HEAD; then
    # Exit 1 is «not an ancestor»; above 1 is git failing to read. On the HP, C: answers I/O errors in bursts, and
    # 2026-11-29 12:19Z said «diverged» while hp-dgo was 30 ahead and 0 behind (msg 1887): a failed read is no divergence.
    local up=0 down=0
    git merge-base --is-ancestor "origin/${BRANCH}" HEAD || up=$?
    git merge-base --is-ancestor HEAD "origin/${BRANCH}" || down=$?
    if [ "${up}" = 0 ] || [ "${up}" -gt 1 ] || [ "${down}" -gt 1 ]; then
      finish skipped "git could not read ${BRANCH} against origin/${BRANCH} (exit ${up}/${down}) — not a divergence"; return 0
    fi
    # a main that follows the public main: its new commit is a release — a patch by itself, a new version by the
    # owner's choice (release_gate)
    if [ "${down}" = 0 ]; then
      if [ "${FOLLOW}" = "${BRANCH}" ]; then release_or_take "origin/${BRANCH}" "origin/${BRANCH}"; else take "origin/${BRANCH}" "origin/${BRANCH}"; fi
      return
    fi
    # …and one that took a release IN PART holds follow's own commit for it on top of origin's line (release_build):
    # the next release merges over it, as a take of the line does, never «diverged» — only when every commit here that
    # origin lacks is such a commit, or follow's own merge of a later release over it (own_releases_only)
    if [ "${FOLLOW}" = "${BRANCH}" ] && on_release && own_releases_only; then
      release_or_take "origin/${BRANCH}" "${FOLLOW}"; return
    fi
    tell "לא ניתן לעקוב: הענף של המשרד התפצל — ${OFFICE}" "${BRANCH} here and origin/${BRANCH} have each moved since they last met. A session must join them; nothing was merged." \
      "Cannot follow: the office's branch has diverged — ${OFFICE}"
    finish blocked "${BRANCH} diverged from origin/${BRANCH}"; return 1
  fi
  # An office that follows its OWN branch (DGO_FOLLOW = DGO_BRANCH: a client office on the public release, whose every
  # commit is a version cut after its gates) has nothing more to take than the block above took: no gates to read
  # here — or it would be «skipped» every cycle and, after a day of that, told it fell behind (DGO-1819).
  if [ "${FOLLOW}" = "${BRANCH}" ]; then
    finish current "${BRANCH} at $(short HEAD) holds origin's $(short "origin/${BRANCH}")"
    # PUSH_PENDING too: one left by a cycle from before this rule is never pushed (the office may not push)
    [ "${DRY}" = 1 ] || { st_set FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" FAILED_KIND "" FAILED_RETRIED "" PUSH_PENDING ""; all_clear "${BRANCH} $(short HEAD) holds origin's"; }
    return 0
  fi

  green="$(green_shas)" || green=""
  local src; src="$(sed -n 's/^#src //p' <<<"${green}")"; green="$(sed '/^#src /d;/^$/d' <<<"${green}")"
  [ "${DRY}" = 1 ] || line_waits
  [ -n "${green}" ] || { finish skipped "no green ${GATES} run on ${FOLLOW} could be read"; return 0; }
  target="$(git rev-list --first-parent -n 300 "origin/${FOLLOW}" | grep -Fx -f <(printf '%s\n' "${green}") | head -1)"
  [ -n "${target}" ] || { finish skipped "none of the last 300 commits of ${FOLLOW} has a green ${GATES} run${src:+ (read: ${src})}"; return 0; }
  if git merge-base --is-ancestor "${target}" HEAD; then
    # a verified take whose push was refused: that merge is pushed, never HEAD (a session may have added to it since)
    local pending; pending="$(st_get PUSH_PENDING)"
    if [ -n "${pending}" ] && [ "${DRY}" != 1 ] && git merge-base --is-ancestor "${pending}" HEAD; then
      push_branch "${pending}" && st_set PUSH_PENDING ""
    fi
    # «current» said alone hid 275 commits of hp-dgo that origin never got (12-21 → 12-24, DGO-4146): what HEAD has and
    # origin lacks is said with it — only from this cycle's own fetch of the branch, never a stale ref
    local ahead=0 unpushed="" delivered=""
    [ "${DRY}" = 1 ] || [ "${own_fetched}" != 1 ] || deliver_own
    [ "${own_fetched}" = 1 ] && ahead="$(git rev-list --count "origin/${BRANCH}..HEAD" 2>/dev/null || echo 0)"
    [ "${ahead:-0}" -gt 0 ] && unpushed="; ${ahead} commit(s) of ${BRANCH} not on origin, whose tip is $(short "origin/${BRANCH}") of $(TZ=UTC0 git log -1 --format=%cd --date=format-local:'%Y-%m-%d %H:%M UTC' "origin/${BRANCH}")"
    finish current "${FOLLOW} green at $(short "${target}") is in ${BRANCH}${delivered}${unpushed}"
    [ "${DRY}" = 1 ] || [ -n "$(st_get PUSH_PENDING)" ] \
      || { st_set FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" FAILED_KIND "" FAILED_RETRIED ""; all_clear "${FOLLOW} $(short "${target}") is in ${BRANCH}"; }
    return 0
  fi
  if on_release; then release_or_take "${target}" "${FOLLOW}"; else take "${target}" "${FOLLOW}"; fi
}

case "${1:-}" in
  ""|--dry-run|heal)
    [ "${1:-}" = --dry-run ] && DRY=1
    [ "${1:-}" = heal ] && HEAL=1
    # What an engine that crashed stopped on its way back up is started before anything is waited for (DGO-4520): it only
    # starts containers that are there, and the crash of 2026-12-28 came out of a build — whose slot, or a cycle that began
    # a moment earlier, would have put the heal off for half an hour
    if [ "${DRY}" != 1 ] && [ -z "${DGO_FOLLOW_LOCKED:-}" ] && [ -z "${DGO_FOLLOW_HEAL_CMD:-}" ]; then
      engine_rejoin || say "${cy}starting what the engine stopped failed — the next cycle tries again${c0}"
    fi
    # One at a time. flock(1) holds the lock itself (-o: the cycle and everything it starts do not inherit it), so a
    # process a `dgo run` leaves behind cannot put off every later cycle (the reason heavy_detach exists, lib.sh).
    if [ -z "${DGO_FOLLOW_LOCKED:-}" ] && command -v flock >/dev/null 2>&1; then
      lock_ready "${REPO_ROOT}/data/.locks/follow" || exit 1
      DGO_FOLLOW_LOCKED=1 DGO_FOLLOW_COPY="${_COPY}" DGO_FOLLOW_HERE="${HERE}" \
        flock -n -o -E 75 "${REPO_ROOT}/data/.locks/follow" bash "${_COPY}" "$@"
      rc=$?
      # said in the log too: a cycle locked out used to leave no line there, so the log read alone could not tell a quiet
      # follow from one held off by a holder of the lock (the HP, 2026-11-28: 06:08 → 06:36Z showed nothing)
      [ "${rc}" = 75 ] && { say "another follow cycle is running"; logline "skipped another follow cycle (or a holder of data/.locks/follow) is running"; exit 0; }
      exit "${rc}"
    fi
    cycle ;;
  status)  status ;;
  install) install_timer ;;
  clear)
    # Said only once it is written. The state is the cycle's, and the cycle may run as another user (the follow-runner
    # runs it as root): a session's `clear` there was refused by the file system and still said «forgotten», so the take
    # stayed open behind a sentence saying it was not (the HP, 2026-11-27, DGO-1887).
    unwritten="follow: NOTHING was forgotten — ${STATE} cannot be written by $(id -un 2>/dev/null || id -u) (its folder is $(stat -c %U "${STATE_DIR}" 2>/dev/null || echo '?')'s): run this verb as the cycle runs (the follow-runner's image, as its user)"
    # …and the cause it names must be the cause: inside follow-runner-<office> the checkout is mounted READ-ONLY, so
    # root there could write nothing while this said «cannot be written by root» over a root-owned file (the Dell,
    # 2026-12-13, DGO-2159). When no file can be created in the folder and the checkout ITSELF is a read-only mount
    # point (/proc/mounts, matched exactly, its \040 spaces undone), that is what is said, with the way that works.
    if ! ( : > "${STATE_DIR}/.clear-probe.$$" ) 2>/dev/null \
       && awk -v d="${REPO_ROOT}" '{ m = $2; gsub(/\\040/, " ", m); if (m == d && $4 ~ /^ro(,|$)/) f = 1 } END { exit !f }' /proc/mounts 2>/dev/null; then
      unwritten="follow: NOTHING was forgotten — ${REPO_ROOT} is mounted read-only here (a follow-runner's own mount): run this verb as a cycle runs (the follow-runner's image, with the checkout mounted read-write at its own path)"
    fi
    rm -f "${STATE_DIR}/.clear-probe.$$" 2>/dev/null
    if [ "${2:-}" = services ]; then
      # the services' row (tell_svc), after a session put it right by hand: its causes go, and the next cycle's
      # svc_clear closes the row — and posts again until it could (a close posted here and lost would never return)
      causes="$(st_get SVC_CAUSES)"
      st_set SVC_CAUSES "" 2>/dev/null || die "${unwritten}"
      say "follow: the services' row's causes are dropped (${causes}) — the next cycle closes it"
    else
      owed="$(st_get AFTER_PENDING | cut -s -d' ' -f5-)"   # …and what a stopped take still owed goes too: said, never silent
      st_set TAKING "" MERGED "" VERIFIED "" BEFORE "" WHY "" AFTER_PENDING "" FAILED_TARGET "" FAILED_AT "" FAILED_HEAD "" FAILED_KIND "" FAILED_RETRIED "" 2>/dev/null \
        || die "${unwritten}"
      # a follow-runner office asks for this by a file (platform-base/follow-runner/runner.sh, DGO-2159): answered, gone
      rm -f "${STATE_DIR}/clear.request" 2>/dev/null
      say "follow: the open take and the failed target are forgotten — the next cycle follows ${FOLLOW:-<nothing>} again"
      [ -z "${owed}" ] || say "follow: the last steps of the take of ${owed} are forgotten with it — services whose image is older than its code, or whose code is a folder that take changed, may run the code from before it: dgo run"
    fi ;;
  hold)    shift; hold_verb "$@" ;;
  release) release_verb ;;
  -h|--help) sed -n '2,12p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//' ;;
  *) die "usage: dgo follow [--dry-run] | heal | status | install | clear [services] | hold \"<reason>\" [--until <UTC ISO time>] | release" ;;
esac
