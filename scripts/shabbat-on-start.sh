#!/usr/bin/env bash
# shabbat-on-start.sh <notes> <start> <end> — the door a run comes in by (DGO-3118). `scripts/shabbat.py kick` runs it
# once for a run whose window has opened: it starts the run's MANAGER, a Claude Desktop session on this office's
# bina-claude, with the run's brief — unless a manager is already on this run, which this script is the last judge of.
#
#   exit 0      started, queued in the door's line (said as QUEUED), or already being worked: the run is handled
#               (kick keeps its mark)
#   exit 1      nothing started (kick tries again, three times in all)
#
# It hands off and returns: `dgo azaria new` opens the session in the app and comes back; nothing of this script stays
# running (kick gives it DGO_SHABBAT_HOOK_S, 120 s). DGO_SHABBAT_HOOK_DRY=1 says what it would do and starts nothing.
set -uo pipefail
notes="${1:?usage: shabbat-on-start.sh <notes> <start> <end>}"
start="${2:?usage: shabbat-on-start.sh <notes> <start> <end>}"
end="${3:?usage: shabbat-on-start.sh <notes> <start> <end>}"
cd "$(dirname "$0")/.." || exit 1

# A manager is already on this run when its heartbeat is fresh, or when anything of the run was written in the last
# ten minutes (a manager started by hand, in prep, writes there before the window opens). Ten minutes: the manager's
# clock beats every five, so one missed beat is not «nobody».
if [ -d "${notes}" ]; then
  if [ -f "${notes}/heartbeat" ] && [ $(( $(date +%s) - $(stat -c %Y "${notes}/heartbeat") )) -lt 600 ]; then
    echo "already being worked: heartbeat $(date -r "${notes}/heartbeat" +%H:%M)"
    exit 0
  fi
  # log.md and queue.md are not a manager's proof: the office's own hourly progress writes both whether anyone works
  # or not (the 12-10 run: 22 hours of «closed 0» lines in a folder nobody worked, DGO-3244; the 12-16 run: its
  # manager died at 23:09 and queue.md's hourly line kept it «worked» for 16 hours) — shabbat.py's OFFICE_WRITES
  recent="$(find "${notes}" -maxdepth 2 -type f ! -name '.*' ! -name log.md ! -name queue.md ! -name live.md -mmin -10 2>/dev/null \
    | head -1)"
  if [ -n "${recent}" ]; then
    echo "already being worked: ${recent#"${notes}"/} written $(date -r "${recent}" +%H:%M)"
    exit 0
  fi
fi

brief=()
[ -f "${notes}/HANDOFF.md" ] && brief=(-f "${notes}/HANDOFF.md")
text="The run ${start} → ${end} has opened: become its manager, now, from this session. Use the skill «shabbat»: \
\`python3 scripts/shabbat.py --now\` (its duty and notes), read ${notes}/HANDOFF.md if it is attached or there, \
then do the duty until the report is out. Never ask the owner anything."
# DGO_SHABBAT_VIA: the app the manager is opened in — bina-claude, or bina-ds (Azaria) when kick revives a run whose
# manager went silent: one provider's quota never holds a whole run (12-10: bina-claude out until 15 Dec, DGO-3244)
via="${DGO_SHABBAT_VIA:-bina-claude}"
# The Claude door's owner lane: the run's manager never waits behind workers' turns for the cap. 12-18 and 12-20 its
# start sat «queued … 4 turn(s) run, the cap is 4» for 1–2 h and 42 min while this script said «started» (DGO-3703).
lane=()
[ "${via}" = bina-claude ] && lane=(--lane owner)
# «office»: the office's own agent, found by its capability (office-agent) — no app named, so the revive reaches
# azaria on the HP and bina-ds where it still runs (DGO-3933)
app=(--app "${via}")
[ "${via}" = office ] && app=()
# Azaria's door opens a session on the office's default model unless one is named — GLM on the HP, so a revived
# manager ran a whole run on it (DGO-3931). The run's model is pinned: DGO_SHABBAT_MODEL, else Opus. The Claude
# door has one model, its own: nothing to name there.
model=()
[ "${via}" != bina-claude ] && model=(--model "${DGO_SHABBAT_MODEL:-anthropic/claude-opus-5-6}")
# Azaria Live is on: the model chosen for Live in her settings (DGO-4344), unless kick named the door itself
if [ -z "${DGO_SHABBAT_VIA:-}" ]; then
  mapfile -t live < <(python3 scripts/azaria-live.py new-args 2>/dev/null)
  if [ -n "${live[0]:-}" ]; then
    via="${live[0]}" app=(--app "${live[0]}"); [ "${live[0]}" = office ] && app=()
    lane=() model=("${live[@]:1}")
  fi
fi
cmd=(./dgo azaria "${app[@]}" new --json "${lane[@]}" "${model[@]}" -t "Run ${start%%T*} — manager" "${brief[@]}" "${text}")

if [ "${DGO_SHABBAT_HOOK_DRY:-}" = 1 ]; then
  printf 'would run:'; printf ' %q' "${cmd[@]}"; echo
  exit 0
fi
# The driver's own words (stderr) are kept: a start that fails says WHY on the one line kick logs, its last. The
# 12-25 Shabbat's three tries logged «nothing started» alone while the driver had said why (DGO-4334). The file is
# unlinked at once and read through its own descriptor: nothing is left behind, also when kick's timeout kills us.
err="$(mktemp)"
exec 4>"${err}" 5<"${err}"
rm -f "${err}"
if said="$("${cmd[@]}" 2>&4)"; then
  cat <&5 >&2
  # The door's answer, not the exit code: a start still in its line is «queued», never «started» (rule 12). Still
  # exit 0 — the line runs it, and a retry would open a second manager of one run.
  queue="$(printf '%s' "${said}" | python3 -c 'import json,sys
j = json.load(sys.stdin)
if j.get("queued"): print(j.get("queue") or "?", j.get("id"))' 2>/dev/null)"
  if [ -n "${queue}" ]; then
    echo "QUEUED the run's manager in ${via}'s line, #${queue% *} (${queue#* }) — not started (${start} → ${end})"
    exit 0
  fi
  echo "started the run's manager through ${via} (${start} → ${end})"
  exit 0
fi
driver="$(cat <&5)"
[ -n "${driver}" ] && printf '%s\n' "${driver}" >&2
# its last line is the reason, stdout only when stderr said nothing; kick caps the line in characters, not here
why="$(printf '%s\n' "${driver}" | grep -v '^[[:space:]]*$' | tail -n 1)"
[ -n "${why}" ] || why="$(printf '%s\n' "${said:-}" | grep -v '^[[:space:]]*$' | tail -n 1)"
echo "${via} did not start the manager: nothing started${why:+ — ${why}}" >&2
exit 1
