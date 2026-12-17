#!/usr/bin/env bash
# shabbat-on-start.sh <notes> <start> <end> — the door a run comes in by (DGO-3118). `scripts/shabbat.py kick` runs it
# once for a run whose window has opened: it starts the run's MANAGER, a Claude Desktop session on this office's
# bina-claude, with the run's brief — unless a manager is already on this run, which this script is the last judge of.
#
#   exit 0      started, or already being worked: the run is handled (kick keeps its mark)
#   exit 1      nothing started (kick tries again, three times in all)
#
# It hands off and returns: `dgo agent new` opens the session in the app and comes back; nothing of this script stays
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
  recent="$(find "${notes}" -maxdepth 2 -type f ! -name '.*' ! -name log.md ! -name queue.md -mmin -10 2>/dev/null \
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
cmd=(./dgo agent --app "${via}" new -t "Run ${start%%T*} — manager" "${brief[@]}" "${text}")

if [ "${DGO_SHABBAT_HOOK_DRY:-}" = 1 ]; then
  printf 'would run:'; printf ' %q' "${cmd[@]}"; echo
  exit 0
fi
if "${cmd[@]}"; then
  echo "started the run's manager through ${via} (${start} → ${end})"
  exit 0
fi
echo "${via} did not start the manager: nothing started" >&2
exit 1
