#!/usr/bin/env bash
# test_follow.sh — scripts/follow.sh takes only a green dgo-stable, keeps it only when the office stays
# healthy, never loses an office's own changes, and settles a take it was stopped in the middle of.
#
#     bash scripts/test_follow.sh                  every part, in one process (as this file always ran)
#     FOLLOW_SUITE_PART=1 bash scripts/test_follow.sh   part 1 alone; =2 … =6 the others
#
# The parts are the gate's: scripts/test_follow_suite.py runs parts 1 and 2 beside each other, test_follow_suite_2.py
# parts 3 and 4, test_follow_suite_3.py parts 5 and 6, each under its own budget (scripts/ci/follow_suite.py says why).
# Every case keeps its temp dir, its stubs and its locks either way — a part is the same suite with fewer blocks in it,
# never a case weakened.
#
# A throwaway origin (bare) with dgo-stable and the office branch o-dgo, and the office's checkout cloned from it.
# Everything follow.sh would ask of a live office is played by a stub: the gates (a file of green shas), `dgo run`
# (an exit code, what it does to the services, and optionally something worse), the services (a file; a marker makes
# reading them fail), the enabled apps (read from platform.state.yaml) and the notice centre (a file of rows). Each
# case states the shape it reproduces. Needs bash 4, git, flock and pkill; no engine, no network.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
T="$(mktemp -d)"
trap 'rm -rf "${T}"' EXIT
# The office's checkout: fresh() makes it, always here. It is named before any case as well, so a part that begins with
# a case naming ${O} before that case calls fresh (3d's folder_case arguments) runs alone exactly as in the whole suite.
# Under set -u an unset O ended part 2 in its first second, with no line (the Dell, 2026-12-20, DGO-3836).
O="${T}/office"
# follow.sh runs from a copy it makes in $TMPDIR, and the killed-cycle cases below kill by that copy's name. The
# test's own TMPDIR keeps the kill to the test's cycles: with /tmp, a run on vps1 killed vps1's live cycle in the
# middle of its take's `dgo run` and left 16 apps Created (2026-11-03 02:35:52).
mkdir -p "${T}/tmp"; export TMPDIR="${T}/tmp"
# a cycle drops the second names of the images its office replaced (lib.sh build_turn_drop): on a machine with an engine,
# this suite's office must not be a real one by its project's name
export COMPOSE_PROJECT_NAME="follow-suite-$$"
fails=0
say() { printf '%s  %s\n' "$1" "$2"; }
# a check is read WITHOUT pipefail: `git log … | grep -q x` stops reading at the first match, git takes a SIGPIPE, and under
# pipefail the check failed at random — and a negated one (`! … | grep -q`) PASSED wrongly (DGO-1848, measured on vps1)
ok() {
  local r=0
  set +o pipefail; eval "$2" || r=1; set -o pipefail
  if [ "${r}" = 0 ]; then say PASS "$1"; else say FAIL "$1"; sed 's/^/      | /' "${T}/out" | tail -6; fails=$((fails + 1)); fi
}

export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t.invalid GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t.invalid
export GIT_CONFIG_GLOBAL="${T}/gitconfig" GIT_CONFIG_NOSYSTEM=1
# the cases grep Hebrew notices: UTF-8 io for any Python they reach, as lib.sh exports it (gate G10, portability-lint)
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1
printf '[init]\n\tdefaultBranch = main\n' > "${GIT_CONFIG_GLOBAL}"
mkdir -p "${T}/bin"
cat > "${T}/bin/green" <<'EOF'
#!/bin/sh
cat "${STUB}/green" 2>/dev/null
EOF
cat > "${T}/bin/run" <<'EOF'
#!/bin/sh
# dgo run: records itself, leaves the services as health.<take|rollback> says, does what do.<take> says
echo "$1" >> "${STUB}/runs"
echo "$1:${DGO_PREBUILT:-unset}" >> "${STUB}/prebuilt"
echo "$1:${DGO_DISK_ADMITTED:-unset}" >> "${STUB}/admitted"
echo "$1:${DGO_ALLOW_ROLLBACK:-unset}" >> "${STUB}/allow"
echo "$1:${BBOX_ALLOW_ROLLBACK:-unset}:${BBOX_DISK_ADMITTED:-unset}" >> "${STUB}/former"   # what an older tree reads: until cli-108
echo "$1:${DGO_RECREATE_WHEN_IDLE:-unset}" >> "${STUB}/whenidle-env"
echo "$1:${DGO_RECREATE_BUSY:-unset}" >> "${STUB}/busy-env"
[ "$1" = rebuild ] && echo "$*" >> "${STUB}/rebuilt"
[ "$1" = recreate ] && echo "$*" >> "${STUB}/recreated"
[ "$1" = held ] && echo "$*" >> "${STUB}/held"
[ -f "${STUB}/health.$1" ] && cp "${STUB}/health.$1" "${STUB}/health"
[ -f "${STUB}/do.$1" ] && . "${STUB}/do.$1"
exit "$(cat "${STUB}/rc.$1" 2>/dev/null || echo 0)"
EOF
cat > "${T}/bin/health" <<'EOF'
#!/bin/sh
[ -e "${STUB}/health.unreadable" ] && exit 1
cat "${STUB}/health"
EOF
cat > "${T}/bin/appsvc" <<'EOF'
#!/bin/sh
# the compiler's `compose-services --app <id>` for each app named, as "<id> <service>": STUB/appsvc.<id>. An app the
# catalog does not know fails as the compiler's call does (exit 1), after the others answered: 7b's `zz`, a retired app
rc=0
for a in "$@"; do
  if [ -f "${STUB}/appsvc.${a}" ]; then sed "s/^/${a} /" "${STUB}/appsvc.${a}"; else echo "unknown app '${a}'" >&2; rc=1; fi
done
exit "${rc}"
EOF
cat > "${T}/bin/model" <<'EOF'
#!/bin/sh
cat "${STUB}/model"
EOF
cat > "${T}/bin/deps" <<'EOF'
#!/bin/sh
# the compiled model's depends_on edges, "<service> <dependency>" (none unless a case writes deps)
cat "${STUB}/deps" 2>/dev/null
EOF
cat > "${T}/bin/why" <<'EOF'
#!/bin/sh
# why the engine says a service is not running (nothing unless a case writes why.<service>)
cat "${STUB}/why.$1" 2>/dev/null
EOF
cat > "${T}/bin/old" <<'EOF'
#!/bin/sh
cat "${STUB}/old" 2>/dev/null
EOF
cat > "${T}/bin/inspect" <<'EOF'
#!/bin/sh
# `docker inspect` of the office's containers, as JSON — the REAL folder_mounts reads it (an empty list unless a case writes it)
cat "${STUB}/inspect.json" 2>/dev/null || echo '[]'
EOF
cat > "${T}/bin/backup" <<'EOF'
#!/bin/sh
# the scoped backup a take takes before it recreates anything (pre_update_backup, DGO-3006): <prev> <merged> to the log,
# and a failure while backup.fail exists (exit 3, as the program refuses a copy it could not complete)
printf '%s %s\n' "$1" "$2" >> "${STUB}/backups"
[ -e "${STUB}/backup.fail" ] && exit 3
[ -e "${STUB}/backup.fills" ] && { touch "${STUB}/disk.low"; echo 2 > "${STUB}/disk.free"; }   # the copy took the room the floor had read
exit 0
EOF
cat > "${T}/bin/busy" <<'EOF'
#!/bin/sh
cat "${STUB}/busy" 2>/dev/null
EOF
cat > "${T}/bin/whenidle" <<'EOF'
#!/bin/sh
# the apps recreated only while idle (app.json "recreate": "when-idle"), one id per line (none unless a case writes them)
cat "${STUB}/whenidle" 2>/dev/null
EOF
cat > "${T}/bin/notify" <<'EOF'
#!/bin/sh
[ -e "${STUB}/notify.fail" ] && exit 1   # the notice centre down
printf '%s | %s | %s | %s\n' "$1" "$2" "$3" "$4" >> "${STUB}/notices"
# the English twin (DGO-3313), one row per notice: "<level> | <title_en> | <body_en> | <id>"
printf '%s | %s | %s | %s\n' "$1" "${5:-}" "${6:-}" "$4" >> "${STUB}/notices_en"
EOF
cat > "${T}/bin/disk" <<'EOF'
#!/bin/sh
# the disk floor (lib.sh disk_admit / disk_reclaim / disk_free_gb): under the floor while disk.low exists
case "$1" in
  admit)   [ ! -e "${STUB}/disk.low" ] ;;
  reclaim) echo reclaim >> "${STUB}/reclaims" ;;
  free)    cat "${STUB}/disk.free" 2>/dev/null || echo 99 ;;
  volume)  cat "${STUB}/disk.drive" 2>/dev/null ;;   # lib.sh wsl_volume, the Windows drive: none = not WSL
esac
EOF
cat > "${T}/bin/heal" <<'EOF'
#!/bin/sh
# lib.sh netns_rejoin: what a reboot left out of a shared network namespace, recreated — here only counted
echo heal >> "${STUB}/heals"
EOF
cat > "${T}/bin/disk" <<'EOF'
#!/bin/sh
# the disk floor (lib.sh disk_admit / disk_reclaim / disk_free_gb): under the floor while disk.low exists
case "$1" in
  admit)   [ ! -e "${STUB}/disk.low" ] ;;
  reclaim) echo reclaim >> "${STUB}/reclaims" ;;
  free)    cat "${STUB}/disk.free" 2>/dev/null || echo 99 ;;
  volume)  cat "${STUB}/disk.drive" 2>/dev/null ;;   # lib.sh wsl_volume, the Windows drive: none = not WSL
esac
EOF
cat > "${T}/bin/line" <<'EOF'
#!/bin/sh
# GitHub's queue of dgo-stable's gates runs (line_wait): no file = the API cannot be read; an empty one = none waits
[ -f "${STUB}/line" ] || exit 1
cat "${STUB}/line"
EOF
cat > "${T}/bin/gh" <<'EOF'
#!/bin/sh
# GitHub's API (gh_api) for the REAL line_wait: <path> → the canned reply in $STUB/gh/<name>; none = cannot be read
case "$1" in
  actions/workflows/*/runs*status=success*) f=runs-success ;;   # green_shas' list of runs that succeeded
  actions/workflows/*/runs*) f=runs ;;
  actions/runs/*/jobs*) f="jobs-$(printf '%s' "$1" | sed 's#^actions/runs/\([0-9]*\)/.*#\1#')" ;;
  actions/runners) f=runners ;;
  *) exit 1 ;;
esac
[ -f "${STUB}/gh/${f}" ] || exit 1
cat "${STUB}/gh/${f}"
EOF
cat > "${T}/bin/app" <<'EOF'
#!/bin/sh
# the office's git app (app_runs): its /listRuns answer in $STUB/app/runs; none = it does not answer
[ -f "${STUB}/app/runs" ] || exit 1
cat "${STUB}/app/runs"
EOF
cat > "${T}/bin/engine" <<'EOF'
#!/bin/sh
# the engine's CLI for ready-made images (images_pull): the store runs while store.up exists; a pull or a tag fails
# while pull.fail exists; every call is logged
echo "$*" >> "${STUB}/engine"
case "$1" in
  ps)   [ -f "${STUB}/store.up" ] && echo 3f2a9c ;;
  pull) [ ! -f "${STUB}/pull.fail" ] ;;
  tag)  [ ! -f "${STUB}/pull.fail" ] ;;
esac
EOF
cat > "${T}/bin/config" <<'EOF'
#!/bin/sh
# the office's compiled compose config (images_config): STUB/config.json, its @ROOT@ the office's own checkout
[ -f "${STUB}/config.json" ] || exit 1
sed "s#@ROOT@#${REPO_ROOT}#g" "${STUB}/config.json"
EOF
cat > "${T}/bin/build" <<'EOF'
#!/bin/sh
echo "$*" >> "${STUB}/built"; [ ! -f "${STUB}/build.fail" ]
EOF
cat > "${T}/bin/span" <<'EOF'
#!/bin/sh
# any-concurrency's ingest (span_send): each span a take pushes, one JSON per line
cat >> "${STUB}/spans"
EOF
chmod +x "${T}/bin/"*
export DGO_FOLLOW_ENGINE_CMD="${T}/bin/engine" DGO_FOLLOW_CONFIG_CMD="${T}/bin/config" \
       DGO_FOLLOW_BUILD_CMD="${T}/bin/build" DGO_FOLLOW_SPAN_CMD="${T}/bin/span"
export STUB="${T}/stub"
export DGO_FOLLOW_LINE_CMD="${T}/bin/line"
unset DGO_FOLLOW_LINE_WAIT_MIN
export DGO_FOLLOW_GREEN_CMD="${T}/bin/green" DGO_FOLLOW_RUN_CMD="${T}/bin/run" DGO_FOLLOW_HEALTH_CMD="${T}/bin/health" \
       DGO_FOLLOW_BACKUP_CMD="${T}/bin/backup" \
       DGO_FOLLOW_MODEL_CMD="${T}/bin/model" DGO_FOLLOW_NOTIFY_CMD="${T}/bin/notify" DGO_FOLLOW_BUSY_CMD="${T}/bin/busy" \
       DGO_FOLLOW_OLD_IMAGES_CMD="${T}/bin/old" DGO_FOLLOW_DEPS_CMD="${T}/bin/deps" DGO_FOLLOW_INSPECT_CMD="${T}/bin/inspect" \
       DGO_FOLLOW_WHEN_IDLE_CMD="${T}/bin/whenidle" DGO_FOLLOW_WHY_CMD="${T}/bin/why" DGO_FOLLOW_SETTLE=0
# the machine's own load is no reason to put a cycle off (C2), so no case lifts a ceiling; a writer is waited for 1 s,
# looked at every 1 s, unless a case says otherwise (28)
export DGO_FOLLOW_WRITER_WAIT_S=1 DGO_FOLLOW_WRITER_POLL_S=1
unset DGO_FOLLOW_MAX_LOAD
unset DGO_FOLLOW_COPY DGO_FOLLOW_LOCKED DGO_FOLLOW_VIA_PROBE_S   # a runner's own bound would hide .env's (5d)
export PYTHONIOENCODING=utf-8   # this file runs python (5d's doors) and holds Hebrew: UTF-8 io on Windows too (G10)
export DGO_FOLLOW_DISK_CMD="${T}/bin/disk"
export DGO_FOLLOW_HEAL_CMD="${T}/bin/heal"
export DGO_FOLLOW_APP_SERVICES_CMD="${T}/bin/appsvc"

# fresh — origin with dgo-stable and o-dgo at one commit, the office cloned on o-dgo, two healthy services, nothing green
fresh() {
  rm -rf "${T}/origin.git" "${T}/via.git" "${T}/office" "${T}/seed" "${T}/side" "${T}/peer" "${STUB}"; mkdir -p "${STUB}"
  git init -q --bare "${T}/origin.git"
  git init -q "${T}/seed" && cd "${T}/seed" || exit 1
  printf 'apps:\n  a: { state: enabled }\n  e: { enabled: false }\n\n\n\nremote:\n  fetched: 1\n' > platform.state.yaml
  printf 'one\n' > code.txt; printf 'x\n' > other.txt
  mkdir -p apps/x && printf 'services:\n  web:\n    image: w\n  db:\n    image: d\n  init:\n    image: i\n' > apps/x/docker-compose.yml
  printf '.env\ndata/\n*.local\n' > .gitignore
  git add -A && git commit -qm base && git branch dgo-stable && git branch o-dgo
  git push -q "${T}/origin.git" dgo-stable o-dgo
  cd "${T}" && git clone -q -b o-dgo "${T}/origin.git" office
  printf 'DEPLOYMENT_NAME=t\nDGO_OFFICE_ID=test\nDGO_BRANCH=o-dgo\nDGO_FOLLOW=dgo-stable\n' > "${T}/office/.env"
  printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health"
  printf 'web\ndb\ninit\n' > "${STUB}/model"
  O="${T}/office"
}
# stable <file> <text> [green] — a commit on origin's dgo-stable (green when asked), from a side clone; prints its sha
stable() {
  [ -d "${T}/side" ] || git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"
  ( cd "${T}/side" && git pull -q origin dgo-stable && printf '%s\n' "$2" > "$1" && git add "$1" && git commit -qm "stable: $1" && git push -q origin dgo-stable )
  [ "${3:-}" = green ] && git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"
  git -C "${T}/side" rev-parse HEAD
}
follow() { REPO_ROOT="${O}" bash "${HERE}/follow.sh" "$@" > "${T}/out" 2>&1; }
head_of() { git -C "${O}" rev-parse HEAD; }
origin_of() { git -C "${T}/origin.git" rev-parse "$1"; }
has() { git -C "${O}" merge-base --is-ancestor "$1" HEAD; }
notices() { if [ -f "${STUB}/notices" ]; then wc -l < "${STUB}/notices" | tr -d ' '; else echo 0; fi; }
# the English twin (DGO-3313): every notice told so far carried an English title, and no Hebrew letter is in it
twinned() {
  [ -s "${STUB}/notices_en" ] && python3 -c 'import re, sys
rows = [r.split(" | ") for r in open(sys.argv[1], encoding="utf-8").read().splitlines()]
sys.exit(0 if all(len(r) > 1 and r[1].strip() and not re.search("[א-ת]", r[1]) for r in rows) else 1)' "${STUB}/notices_en"
}
runs() { if [ -f "${STUB}/runs" ]; then tr '\n' ' ' < "${STUB}/runs"; fi; }
st() { grep -E "^$1=" "${O}/data/follow/state" 2>/dev/null | tail -1 | cut -d= -f2-; }
# old <path in the office> — a file untouched for two hours (DGO_FOLLOW_KEEP_AFTER's «left work»). Here, not beside the
# case that first needed it: cases on both sides of the suite's two halves age a file (12a, 16c, 21d, 26, 27d, 29d)
old() { touch -d "@$(( $(date +%s) - 7200 ))" "${O}/$1"; }
# a good take of dgo-stable is told, once, in a row of its own (follow:took:<office>:<sha>) — DGO-1329: «every
# important event»; the line is the taken commit's subject
took_told() { local s; s="$(git -C "${O}" rev-parse --short "$1")"; [ "$(notices)" = 1 ] && grep -q "^info | המשרד התעדכן ל־dgo-stable ${s} | .* | took:test:${s}$" "${STUB}/notices"; }
# stable_said <file> <text> <message> — a green commit on dgo-stable with this commit message; prints its sha
stable_said() {
  [ -d "${T}/side" ] || git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"
  ( cd "${T}/side" && git pull -q origin dgo-stable && printf '%s\n' "$2" > "$1" && git add "$1" && git commit -qm "$3" && git push -q origin dgo-stable )
  git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"
  git -C "${T}/side" rev-parse HEAD
}

# ── the suite runs in six parts ────────────────────────────────────────────────────────────────────
# The take's checks are whole cycles of follow.sh (~1.1 s of CPU each), and they outgrew one gate file's budget:
# 900 s on a 2-core runner (2026-12-07), then G72's ceiling of 1800 s on the loaded Dell, where two halves of 227 and
# 167 checks shared it and the first was cut with every check passing (2026-12-20, DGO-3836). FOLLOW_SUITE_PART=<n>
# runs part n, cut where each part takes about the same time on the Dell (each case's seconds, measured there at load
# ~25 on 4 cores: 3d alone is 476 s, 5r 417 s); the three G72 files run two parts each, BESIDE each other — each in
# its own temp dir, stubs and locks, so neither can see the other — and sum their checks (scripts/ci/follow_suite.py).
# Unset (a run by hand, as above) runs every part, in one process, exactly as before. A part is cut only where a
# numbered case begins — each calls `fresh` itself — and never between a case and the cases after it that call its
# helpers (14a's public_office in 14b and 14c, 14g's untrack_line in 14h); the parts are found by their `if in_part
# <n>` lines.
PART="${FOLLOW_SUITE_PART:-all}"
case "${PART}" in
  all|1|2|3|4|5|6) ;;
  *) echo "FAIL  FOLLOW_SUITE_PART=${PART}: there is no such part (1 to 6, or unset for all)"; exit 2 ;;
esac
in_part() { [ "${PART}" = all ] || [ "${PART}" = "$1" ]; }
if in_part 1; then

# ── taking ─────────────────────────────────────────────────────────────────────────────────────────
# 1. DGO_FOLLOW empty: nothing at all
fresh; sed -i 's/^DGO_FOLLOW=.*/DGO_FOLLOW=/' "${O}/.env"; h="$(head_of)"; stable code.txt two green >/dev/null; follow
ok "not following: nothing merged" '[ "$(head_of)" = "${h}" ] && grep -q "does not follow" "${T}/out"'
ok "not following: what a reboot left out of a shared network namespace is still healed (DGO-1393)" '[ "$(cat "${STUB}/heals" 2>/dev/null)" = heal ]'

# 2. dgo-stable moved but nothing is green: the office stays where it is
fresh; h="$(head_of)"; stable code.txt two >/dev/null; follow
ok "nothing green: not taken" '[ "$(head_of)" = "${h}" ] && [ "$(notices)" = 0 ]'

# 2b. the checkout itself refuses the fetch (a ref lock that a killed fetch left behind): skipped, and its line says
# git's own verdict and the seconds — never «fetch … failed» alone, all the Dell said for nine days (DGO-2164). Once
# the lock is gone, the next cycle takes.
fresh; h="$(head_of)"; g="$(stable code.txt two green)"
mkdir -p "${O}/.git/refs/remotes/origin" && : > "${O}/.git/refs/remotes/origin/dgo-stable.lock"; follow
ok "a ref the checkout cannot lock: not taken, skipped with git's own words and the seconds" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = skipped ] && grep -Eq "^fetch of dgo-stable failed after [0-9]+ s: (error|fatal): .*dgo-stable" <<<"$(st LAST_DETAIL)" && grep -q "lock" <<<"$(st LAST_DETAIL)"'
rm -f "${O}/.git/refs/remotes/origin/dgo-stable.lock"; follow
ok "…and with the lock gone, the next cycle takes" 'has "${g}" && [ "$(runs)" = "take " ]'

# 3. a green commit: taken, one run, pushed to the office's own branch, the take told once; then current
fresh; g="$(stable code.txt two green)"; follow
ok "green: taken, one run, pushed, the take told" 'has "${g}" && [ "$(runs)" = "take " ] && [ "$(origin_of o-dgo)" = "$(head_of)" ] && took_told "${g}"'
ok "green: the take says what came in" 'grep -q "| stable: code.txt | took:test:" "${STUB}/notices"'
ok "green: the take's English twin rides beside it (DGO-3313)" \
   'twinned && grep -q "^info | The office was updated to dgo-stable $(git -C "${O}" rev-parse --short "${g}") |  | took:test:" "${STUB}/notices_en"'
ok "green: dgo-stable itself untouched" '[ "$(origin_of dgo-stable)" = "${g}" ]'
follow
ok "then current: no second run, the take not told again" '[ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = current ] && took_told "${g}"'

# 3c. the scoped backup a take takes before it recreates anything (DGO-3006): a copy that cannot be taken means the
#     take does not run. Nothing is recreated, the merge is undone, and the owner hears why — the one case where the
#     backup is mentioned at all; a take that runs says nothing about it.
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; touch "${STUB}/backup.fail"; follow
ok "no backup: the take does not run" '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ]'
ok "no backup: the merge is undone and nothing is left mid-take" '! has "${g}" && [ -z "$(st TAKING)" ] && [ "$(st LAST_RESULT)" = failed ]'
ok "no backup: the owner is told what happened" 'grep -q "לא נלקח גיבוי" "${STUB}/notices"'
ok "no backup: …and in English, through tell (DGO-3313)" 'twinned && grep -q "^error | Update not done — no backup was taken — test | " "${STUB}/notices_en"'
ok "no backup: it was asked for the commit being replaced and the one being applied" 'tail -1 "${STUB}/backups" | grep -qx "${h} ${g}"'
rm -f "${STUB}/backup.fail"; follow
ok "…and with its copy taken, the next cycle takes and runs once" 'has "${g}" && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ]'

# 3s. a client's office on the public copy: platform.state.yaml is its own, ignored, in no commit (DGO-2015: Examplex's
#     follow «skipped» every take, 38 cycles, reading the declared apps out of commits that hold no such file)
fresh; ( cd "${O}" && git rm -q --cached platform.state.yaml && echo /platform.state.yaml >> .gitignore \
  && git commit -qam "the state is the office's own" && git push -q origin HEAD:o-dgo HEAD:dgo-stable )
g="$(stable code.txt two green)"; follow
ok "the office's own state file: a green commit is taken, one run" 'has "${g}" && [ "$(runs)" = "take " ] && ! grep -q skipped "${T}/out"'
ok "…and the file is still the office's, untouched" 'grep -q "a: { state: enabled }" "${O}/platform.state.yaml" && ! git -C "${O}" ls-files --error-unmatch platform.state.yaml >/dev/null 2>&1'
# 3s'. …and an office with no state file at all: NOT «no apps» — a read that fails is no answer, so nothing is taken.
#      (Changed in «dgo-stable takes hp-dgo», 2026-11-20: hp-dgo said «the take goes on» (DGO-2015) and the line said
#      «nothing taken» (14c, DGO-2126) for the same office. The line's rule is kept: «no apps declared» would read as every
#      app removed, and an office with no state file is a broken office, not an empty one. A test change, said apart.)
fresh; ( cd "${O}" && git rm -q --cached platform.state.yaml && rm -f platform.state.yaml && echo /platform.state.yaml >> .gitignore \
  && git commit -qam "no state file" && git push -q origin HEAD:o-dgo HEAD:dgo-stable )
h="$(head_of)"; g="$(stable code.txt two green)"; follow
ok "no state file of its own: nothing taken, nothing ran (the line's rule, 14c)" '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ]'

# 3a. the notice centre is down when the take is told: the line waits, and the next cycle tells it — once
fresh; g="$(stable code.txt two green)"; touch "${STUB}/notify.fail"; follow
ok "a take line that cannot be posted waits" 'has "${g}" && [ "$(notices)" = 0 ] && [ "$(st TOLD_PENDING)" = "dgo-stable ${g}" ]'
rm -f "${STUB}/notify.fail"; follow
ok "…and the next cycle tells it, once" 'took_told "${g}" && [ -z "$(st TOLD_PENDING)" ]'
follow
ok "…and never again" 'took_told "${g}"'

# 3b'. a subject is data: quotes, $( ), backticks, a leading dash and long Hebrew reach the line as they are
fresh; said='-n it'"'"'s "quoted" $(touch '"${T}"'/pwned) `touch '"${T}"'/pwned2` — עדכון ארוך מאוד שעובר את המאתיים בתים של שורת הנושא, עם «מירכאות» ומקפים — ועוד קצת עברית כדי שהחיתוך באמצע אות היה נופל כאן בדיוק'
g="$(stable_said code.txt two "${said}")"; follow
ok "a subject with quotes, \$( ), backticks and long Hebrew: told as it is" 'took_told "${g}" && grep -qF -- "| ${said} |" "${STUB}/notices" && [ ! -e "${T}/pwned" ] && [ ! -e "${T}/pwned2" ]'

# 3a'. a take line that waits while a row is open is old news once the row is closed: never said after it
fresh; g="$(stable code.txt two green)"; touch "${STUB}/notify.fail"; follow
printf 'NOTICE=12345\n' >> "${O}/data/follow/state"; rm -f "${STUB}/notify.fail"; follow
ok "a waiting line while a row is open: the row is closed, the line is not said after it" '[ "$(notices)" = 1 ] && grep -q "back to normal" "${STUB}/notices" && [ -z "$(st TOLD_PENDING)" ]'
follow
ok "…nor by a later cycle" '[ "$(notices)" = 1 ] && ! grep -q "המשרד התעדכן" "${STUB}/notices"'

# 3b. an app says it is in use (a meeting): nothing merged, nothing run, nobody told; taken once it is over
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; echo "meet: 1 meeting(s) in progress on the video bridge" > "${STUB}/busy"; follow
ok "busy: not taken, no run, nobody told" '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && [ "$(notices)" = 0 ] && grep -q "meeting" <<<"$(st LAST_DETAIL)"'
rm -f "${STUB}/busy"; follow
ok "busy: taken once the meeting is over" 'has "${g}"'

# 3w. an app recreated only while idle (app.json "recreate": "when-idle", DGO-2129) holds back its own running containers
#     (the bring-up's hold, lib.sh compose_when_idle_split), never the whole take: Claude Desktop's sessions work all
#     day, and the HP would never have taken anything again. The take's bring-up runs with DGO_RECREATE_WHEN_IDLE=1,
#     so even a service a cycle names waits for its quiet moment (nobody pressed anything)
fresh; g="$(stable code.txt two green)"; echo "bina-claude: 9 Claude session(s) at work" > "${STUB}/busy"
echo bina-claude > "${STUB}/whenidle"; follow
ok "a «when-idle» app at work: the take goes on, its containers left to the bring-up's hold" \
  'has "${g}" && [ "$(runs)" = "take " ] && grep -qx "take:1" "${STUB}/whenidle-env"'
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; printf 'bina-claude: 9 at work\nmeet: a call in progress\n' > "${STUB}/busy"
echo bina-claude > "${STUB}/whenidle"; follow
ok "…a meeting still holds the whole take, and the «when-idle» app is not named for it" \
  '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && grep -q "meet: a call" <<<"$(st LAST_DETAIL)" && ! grep -q bina-claude <<<"$(st LAST_DETAIL)"'
# 3h. what a bring-up held while its app was at work (data/.held/<service>) is brought up again every cycle: the bring-up
#     asks the app again (DGO_RECREATE_WHEN_IDLE=1: it names the service, and still waits for a quiet moment), holds it
#     once more while it is busy, and builds first when the note says so; a service the office no longer declares is
#     forgotten
fresh; mkdir -p "${O}/data/.held"; : > "${O}/data/.held/web"; : > "${O}/data/.held/gone"; follow
ok "held: a held service is brought up again, as a cycle's (when idle), and a retired one forgotten" \
  'grep -qx "held web" "${STUB}/held" 2>/dev/null && grep -qx "held:1" "${STUB}/whenidle-env" && [ ! -e "${O}/data/.held/gone" ]'
# 3h'. still held after hours (its app never idle at a cycle: a job that never ends) — the office is told, once per hold,
#      with what its app says; a fresh hold is not told
fresh; mkdir -p "${O}/data/.held"
printf '%s\tx\t9 Claude session(s) at work\t-\t-\n' "$(date -u -d '-7 hours' '+%F %T UTC')" > "${O}/data/.held/web"
printf '%s\tx\t2 at work\t-\t-\n' "$(date -u '+%F %T UTC')" > "${O}/data/.held/db"; follow
ok "held for hours: the office is told, with what its app says; a fresh hold is not" \
  '[ "$(grep -c "שירות ממתין שעות" "${STUB}/notices" 2>/dev/null)" = 1 ] && grep -q "web has been held since .*9 Claude session" "${STUB}/notices" && ! grep -q "db has been held" "${STUB}/notices"'
follow
ok "…and told once: the next cycle says nothing more" '[ "$(grep -c "שירות ממתין שעות" "${STUB}/notices" 2>/dev/null)" = 1 ]'
rm -f "${O}/data/.held/web" "${O}/data/.held/db"; follow
ok "…and the hold that ended closes its own row" \
  'grep -q "^info | שירות חזר לפעול .* | held:test:web$" "${STUB}/notices" && [ -z "$(st HELD_TOLD)" ]'
# 3h''. a hold has an end (DGO-3822: Examplen's bina-claude was held from 21:23Z at four cycles in a row, and its group's
#       door ran a two-week-old app): an app held longer than DGO_FOLLOW_HELD_GO_S goes with DGO_RECREATE_BUSY=1, all its
#       held services together (the desktop held later than its adapter goes with it), and each one brought up is said
#       in its own row; another app's fresh hold is asked again as before, without the go — and so is an app over the
#       bound that ships no backup and resume of its own (hear: `busy` alone), which the go would simply cut
fresh; mkdir -p "${O}/data/.held"; printf 'web\ndb\ninit\nbina-claude\nbina-claude-desktop\nhear\n' > "${STUB}/model"
printf 'bina-claude\tbina-claude bina-claude-desktop\t-\tapps/bina-claude/hooks\t-\t-\tbusy,before-recreate,after-recreate\nhear\thear\t-\tapps/hear/hooks\t-\t-\tbusy\n' > "${STUB}/whenidle"
was="$(date -u -d '-3 hours' '+%F %T UTC')"
printf '%s\tbina-claude\t3 Claude session(s) at work\tbuild\t-\n' "${was}" > "${O}/data/.held/bina-claude"
printf '%s\tbina-claude\t1 Claude session(s) at work\t-\t-\n' "$(date -u '+%F %T UTC')" > "${O}/data/.held/bina-claude-desktop"
printf '%s\tx\ta job at work\t-\t-\n' "$(date -u '+%F %T UTC')" > "${O}/data/.held/web"
printf '%s\thear\t1 job in its queue\t-\t-\n' "${was}" > "${O}/data/.held/hear"
printf '[ "${DGO_RECREATE_BUSY:-}" = 1 ] && for s in "$@"; do rm -f "%s/data/.held/$s"; done\n' "${O}" > "${STUB}/do.held"
follow; rm -f "${STUB}/do.held"
ok "held over 2 h: its app goes with the go, both its services; a fresh hold, and an app with no backup of its own, are asked as before" \
  'grep -qx "held hear web" "${STUB}/held" && grep -qx "held bina-claude bina-claude-desktop" "${STUB}/held" && [ "$(grep -c "^held:1$" "${STUB}/busy-env")" = 1 ] && grep -qx "held:unset" "${STUB}/busy-env" && [ -e "${O}/data/.held/web" ] && [ -e "${O}/data/.held/hear" ] && [ ! -e "${O}/data/.held/bina-claude" ] && [ ! -e "${O}/data/.held/bina-claude-desktop" ]'
ok "…each one it brought up said in its own row, with since when and what its app said; the others not told" \
  '[ "$(grep -c "^info | שירות עודכן אחרי המתנה ארוכה" "${STUB}/notices")" = 2 ] && grep -q "^info | .* | bina-claude was held from ${was} for a quiet moment that never came (3 Claude session(s) at work)\. After 2 h it .* | held:test:bina-claude$" "${STUB}/notices" && ! grep -q "held:test:web$" "${STUB}/notices" && ! grep -q "held:test:hear$" "${STUB}/notices"'
printf '%s\tbina-claude\t3 Claude session(s) at work\t-\t-\n' "${was}" > "${O}/data/.held/bina-claude"; : > "${STUB}/held"
DGO_FOLLOW_HELD_GO_S=36000 follow
ok "…a bound the office sets is kept: under it, the same hold is asked again without the go" \
  'grep -qx "held bina-claude hear web" "${STUB}/held" && [ "$(grep -c "^held:1$" "${STUB}/busy-env")" = 1 ]'
# a hold told at 6 h (its go did not bring it up then) whose go brings it up later: its row is closed by the go's own
# words, never overwritten by the generic «back to normal» on the same row
rm -f "${O}/data/.held/"*; : > "${STUB}/notices"
printf '%s\tbina-claude\t2 Claude session(s) at work\t-\t-\n' "$(date -u -d '-7 hours' '+%F %T UTC')" > "${O}/data/.held/bina-claude"
follow
printf '[ "${DGO_RECREATE_BUSY:-}" = 1 ] && for s in "$@"; do rm -f "%s/data/.held/$s"; done\n' "${O}" > "${STUB}/do.held"
follow; rm -f "${STUB}/do.held"
ok "…a told hold that its go brings up later: that row ends on the go's words, and nothing is told after them" \
  '[ "$(grep -c "| held:test:bina-claude$" "${STUB}/notices")" = 2 ] && grep "| held:test:bina-claude$" "${STUB}/notices" | head -1 | grep -q "^warning | שירות ממתין שעות" && grep "| held:test:bina-claude$" "${STUB}/notices" | tail -1 | grep -q "^info | שירות עודכן אחרי המתנה ארוכה" && [ -z "$(st HELD_TOLD)" ]'

# 3c. what was merged is what runs (DGO-1356): a service whose image is older than its own build files after the take is
# built again — exactly that one; a build that fails is said, and the take stands (merged, healthy, pushed)
fresh; g="$(stable code.txt two green)"; echo web > "${STUB}/old"; follow
ok "old image after a take: built again, exactly that service" 'has "${g}" && [ "$(runs)" = "take rebuild " ] && [ "$(cat "${STUB}/rebuilt")" = "rebuild web" ] && took_told "${g}"'
fresh; g="$(stable code.txt two green)"; echo web > "${STUB}/old"; echo 1 > "${STUB}/rc.rebuild"; follow
ok "a rebuild that fails: said, and the take stands" 'has "${g}" && [ "$(origin_of o-dgo)" = "$(head_of)" ] && grep -q "קוד ישן" "${STUB}/notices"'
ok "a rebuild that fails: its row stays open, no take line closes it" '[ "$(notices)" = 1 ] && grep -q "קוד ישן" <<<"$(tail -1 "${STUB}/notices")"'
# …nor the next cycle, whose «green is in the branch» closed it while web still ran the image from before (the king's
#    second reader, 2026-11-20): the services have a row of their own, which only a cycle that finds the cause gone closes
ok "…said on the services' own row (follow:svc:<office>)" 'grep -q "קוד ישן .* | svc:test$" "${STUB}/notices"'
ok "…with its English twin, through tell_svc's TWIN_TITLE (DGO-3313)" \
   'twinned && grep -q "^error | Services run old code after an update — test |  | svc:test$" "${STUB}/notices_en"'
follow
ok "the next cycle, web still on the old image: the row stays open" '[ "$(st LAST_RESULT)" = current ] && [ -n "$(st SVC_NOTICE)" ] && ! grep -qE "מעודכן שוב|הקוד העדכני" "${STUB}/notices"'
# …only a rebuild of web that WORKS answers it — a later take's (stale_images' file times are no proof: a cache-hit image
#    stays «old» for ever); the cycle after it closes the row
rm -f "${STUB}/rc.rebuild"; g2="$(stable code.txt three green)"; follow; follow
ok "…a later take whose rebuild of web works: the next cycle closes the row, on its own id" 'has "${g2}" && grep -q "הקוד העדכני — test | .* | svc:test$" "${STUB}/notices" && [ -z "$(st SVC_NOTICE)" ] && [ -z "$(st SVC_CAUSES)" ]'
# …two causes of one kind: a later rebuild of web alone drops web's, and the row says what still holds it (api's)
fresh; printf 'web\napi\ndb\ninit\n' > "${STUB}/model"; printf 'web running healthy\napi running healthy\ndb running -\ninit done -\n' > "${STUB}/health"
g="$(stable code.txt two green)"; printf 'web\napi\n' > "${STUB}/old"; echo 1 > "${STUB}/rc.rebuild"; follow
rm -f "${STUB}/rc.rebuild"; echo web > "${STUB}/old"; g2="$(stable code.txt three green)"; follow; follow
ok "two causes of one kind: web rebuilt drops only web's; the row now names what holds it" '[ "$(st SVC_CAUSES)" = "images:api" ] && grep -q "Still open: images:api" "${STUB}/notices"'
# …the services' model unreadable or EMPTY (a compose that read no file) is «cannot tell», never «every service retired»
: > "${STUB}/model"; follow
ok "…an empty model: the row stays as it is" '[ "$(st SVC_CAUSES)" = "images:api" ] && [ -n "$(st SVC_NOTICE)" ]'
# …a service the office no longer declares holds nothing — and a close the notice centre missed is posted by a later cycle
printf 'web\ndb\ninit\n' > "${STUB}/model"; touch "${STUB}/notify.fail"; follow
ok "…api no longer declared, the notice centre down: not closed, kept for the next cycle" '[ -n "$(st SVC_NOTICE)" ] && [ -z "$(st SVC_CAUSES)" ]'
rm -f "${STUB}/notify.fail"; follow
ok "…the next cycle posts the close" '[ -z "$(st SVC_NOTICE)" ] && [ "$(grep -c "הקוד העדכני — test" "${STUB}/notices")" = 1 ]'
fresh; g="$(stable code.txt two green)"; follow
ok "nothing old: no rebuild" '[ "$(runs)" = "take " ] && [ ! -e "${STUB}/rebuilt" ]'
# …and listed by the MERGED lib.sh, not the one the cycle sourced before the merge: vps1's take of 55 (2026-11-13) ran
# 45's stale_images, which named a service the office no longer declares, and the whole rebuild failed (DGO-1838)
fresh; git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"; mkdir -p "${T}/side/scripts"
g="$(stable scripts/lib.sh 'stale_image_services() { echo merged-lib; }' green)"; DGO_FOLLOW_OLD_IMAGES_CMD= follow
ok "after a take, the old images are listed by the merged lib.sh" 'has "${g}" && [ "$(cat "${STUB}/rebuilt" 2>/dev/null)" = "rebuild merged-lib" ]'
# …and a merged lib.sh that cannot answer (the function renamed away) is logged, never a silent «nothing is stale»
fresh; git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"; mkdir -p "${T}/side/scripts"
g="$(stable scripts/lib.sh 'renamed_away() { echo x; }' green)"; DGO_FOLLOW_OLD_IMAGES_CMD= follow
ok "a merged lib.sh without stale_image_services: logged, the cycle's own answers" 'has "${g}" && grep -q "could not list stale images (exit 3)" "${O}/data/follow/log"'

fi
if in_part 2; then

# 3d. code mounted as a read-only FOLDER (DGO-1865): android-emulator mounts ./server:/app:ro, its 0.2.1 changed only
# server/governor.py, which server.py imports once — nothing recreated it. The REAL folder_mounts reads `docker inspect`
# JSON (the stub only hands it over): <service> <StartedAt> <source> [rw] per mount, all containers running.
inspect_of() {   # "<service> <StartedAt> <source> [rw|ro]"… → the JSON docker inspect gives for them
  python3 -c 'import json, sys
rows = []
for a in sys.argv[1:]:
    s, t, src, *mode = a.split()
    rows.append({"State": {"Running": True, "StartedAt": t}, "Config": {"Labels": {"com.docker.compose.service": s}},
                 "Mounts": [{"Type": "bind", "Source": src, "RW": (mode or ["ro"])[0] == "rw"}]})
print(json.dumps(rows))' "$@" > "${STUB}/inspect.json"
}
OLD=2020-01-01T00:00:00Z NEW=2099-01-01T00:00:00Z
folder_case() {   # <changed path> <inspect rows…> — a green commit changing that path; apps/x/server exists in the office
  fresh; mkdir -p "${O}/apps/x/server" "${O}/apps/x/server2"; local p="$1"; shift
  git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"; mkdir -p "${T}/side/apps/x/server" "${T}/side/apps/x/server2"
  inspect_of "$@"; g="$(stable "${p}" v2 green)"
}
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"; follow
ok "a file changed in a service's ro code folder: that service recreated, exactly, the take told" 'has "${g}" && [ "$(cat "${STUB}/recreated" 2>/dev/null)" = "recreate web" ] && took_told "${g}" && [ -z "$(st FOLDERS_PENDING)" ]'
folder_case apps/x/other.py "web ${OLD} ${O}/apps/x/server"; follow
ok "a change outside the folder: no recreate" 'has "${g}" && [ ! -e "${STUB}/recreated" ]'
folder_case apps/x/server2/a.py "web ${OLD} ${O}/apps/x/server"; follow
ok "a sibling folder with the same prefix (server2): no recreate" 'has "${g}" && [ ! -e "${STUB}/recreated" ]'
folder_case apps/x/server/governor.py "web ${NEW} ${O}/apps/x/server"; follow
ok "a container started after the bring-up already runs the take: no recreate" 'has "${g}" && [ ! -e "${STUB}/recreated" ]'
folder_case apps/x/server/governor.py "ghost ${OLD} ${O}/apps/x/server" "web ${OLD} ${O}/apps/x/server"; follow
ok "a service the compiled config no longer declares (a retired container): left out, the others recreated" '[ "$(cat "${STUB}/recreated" 2>/dev/null)" = "recreate web" ]'
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server rw"; follow
ok "a read-write folder mount: the service writes it itself — no recreate" 'has "${g}" && [ ! -e "${STUB}/recreated" ]'
fresh; mkdir -p "${O}/apps/x"; inspect_of "web ${OLD} ${O}/apps/x/docker-compose.yml"; g="$(stable apps/x/docker-compose.yml "services: {}" green)"; follow
ok "a FILE mount is lib.sh filemount_refresh's, not this: no recreate here" 'has "${g}" && [ ! -e "${STUB}/recreated" ]'
# …a recreate that fails is said, the take stands, its line waits — and the next cycle tries again (F5)
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"; echo 1 > "${STUB}/rc.recreate"; follow
ok "a recreate that fails: said, the take stands and is pushed, the service kept for the next cycle" 'has "${g}" && [ "$(origin_of o-dgo)" = "$(head_of)" ] && grep -q "קוד ישן" "${STUB}/notices" && ! grep -q "המשרד התעדכן" "${STUB}/notices" && [ "$(st FOLDERS_PENDING | cut -d" " -f2-)" = "web:x" ]'
rm -f "${STUB}/rc.recreate"; follow
ok "…and the next cycle recreates it, and forgets it" '[ "$(grep -c "recreate web" "${STUB}/recreated")" = 2 ] && [ -z "$(st FOLDERS_PENDING)" ]'
# …a retry that fails AGAIN is said on the services' row, and the same cycle's «green is in the branch» leaves it open
#    (it rewrote the office's one row as «המשרד מעודכן שוב» before — the king's second reader); a retry that works closes it
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"; echo 1 > "${STUB}/rc.recreate"; follow; follow
ok "a retry that fails again: said on the services' row, the same cycle leaves it open" '[ -n "$(st FOLDERS_PENDING)" ] && [ -n "$(st SVC_NOTICE)" ] && grep -q "failed again .* | svc:test$" "${STUB}/notices" && ! grep -qE "מעודכן שוב|הקוד העדכני" "${STUB}/notices"'
rm -f "${STUB}/rc.recreate"; follow
ok "…a retry that recreates it: no recreate waits; the row is judged by the NEXT cycle" '[ -z "$(st FOLDERS_PENDING)" ] && [ -n "$(st SVC_NOTICE)" ]'
follow
ok "…which closes the services' row, on its own id" 'grep -q "הקוד העדכני — test | .* | svc:test$" "${STUB}/notices" && [ -z "$(st SVC_NOTICE)" ] && [ -z "$(st SVC_CAUSES)" ]'
# …an app that is busy by the time of the recreate (a meeting started during the take's bring-up) is left alone (F4)
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"
echo 'echo "x: a session in progress" > "${STUB}/busy"' > "${STUB}/do.take"; follow
ok "the service's app turned busy during the take: not recreated, kept for later" 'has "${g}" && [ ! -e "${STUB}/recreated" ] && [ "$(st FOLDERS_PENDING | cut -d" " -f2-)" = "web:x" ]'
rm -f "${STUB}/do.take"; follow
ok "…still busy: still not recreated" '[ ! -e "${STUB}/recreated" ] && [ -n "$(st FOLDERS_PENDING)" ]'
p1="$(st FOLDERS_PENDING)"
rm -f "${STUB}/busy"; follow
ok "…no longer busy: recreated, and forgotten" '[ "$(cat "${STUB}/recreated" 2>/dev/null)" = "recreate web" ] && [ -z "$(st FOLDERS_PENDING)" ]'
# …the service's OWN app counts too, by name or prefix (vps1: dgo-extend mounts apps/computers; meet-jibri is meet's)
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"
echo 'echo "web: an agent session in progress" > "${STUB}/busy"' > "${STUB}/do.take"; follow
ok "the service's own app busy (by its name), the folder's app not: not recreated" '[ ! -e "${STUB}/recreated" ] && [ -n "$(st FOLDERS_PENDING)" ]'
rm -f "${STUB}/do.take" "${STUB}/busy"; printf 'we: busy\n' > "${STUB}/busy"; follow
ok "…an app whose name only starts like it (we ≠ web): not its own — recreated" '[ "$(cat "${STUB}/recreated" 2>/dev/null)" = "recreate web" ]'
# …a recreate that leaves a service unhealthy is judged like the bring-up (F3): said, the take line withheld
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"; printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.recreate"; follow
ok "a recreate that leaves a service unhealthy: said, the take stands, no «took» line" 'has "${g}" && grep -q "שירות נפל" "${STUB}/notices" && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
# …what an earlier take left is never written over by a newer take that recreates OTHER services (web keeps failing;
# the newer take changes api's folder and recreates api — web must still be pending)
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server" "api ${OLD} ${O}/apps/x/server2"
printf 'web\napi\ndb\ninit\n' > "${STUB}/model"
echo 'case " $* " in *" web "*) exit 1 ;; esac' > "${STUB}/do.recreate"; follow
g2="$(stable apps/x/server2/a.py v3 green)"; follow
ok "a newer take recreates api, and web (still failing) stays pending" 'has "${g2}" && grep -q "recreate api" "${STUB}/recreated" && [[ " $(st FOLDERS_PENDING) " == *" web:x "* ]] && [[ " $(st FOLDERS_PENDING) " != *" api:"* ]]'
rm -f "${STUB}/do.recreate"
# …and a RETRIED recreate is judged the same way (the first time the merged code runs in it)
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"; echo 1 > "${STUB}/rc.recreate"; follow
rm -f "${STUB}/rc.recreate"; printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.recreate"; follow
ok "a retried recreate that leaves a service unhealthy: said" 'grep -q "שירות נפל" "${STUB}/notices" && [ -z "$(st FOLDERS_PENDING)" ]'
# …the fallen service holds the services' row while it stays unhealthy; good in two cycles in a row closes it (one reading
#    of a service that restarts and restarts says «running» between two crashes — the third reader)
follow
ok "…a fallen service holds the services' row open while unhealthy" '[ -n "$(st SVC_NOTICE)" ] && [[ " $(st SVC_CAUSES) " == *" fell:web "* ]] && ! grep -q "הקוד העדכני" "${STUB}/notices"'
rm -f "${STUB}/health.recreate"; printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health"; follow
ok "…good once: not yet" '[ -n "$(st SVC_NOTICE)" ] && [[ " $(st SVC_CAUSES) " == *" settling:web "* ]] && ! grep -q "הקוד העדכני" "${STUB}/notices"'
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health"; follow
ok "…down again before the second reading: back to fallen" '[[ " $(st SVC_CAUSES) " == *" fell:web "* ]]'
printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health"; follow; follow
ok "…good twice in a row: the row closes" 'grep -q "הקוד העדכני — test | .* | svc:test$" "${STUB}/notices" && [ -z "$(st SVC_NOTICE)" ]'
# …a folder that cannot be checked during a take (the containers unreadable) is said, never a silent «nothing changed»
folder_case apps/x/server/governor.py "web ${OLD} ${O}/apps/x/server"; echo 'not json' > "${STUB}/inspect.json"; follow
ok "the containers cannot be read after a take: said, no «took» line" 'has "${g}" && grep -q "לא נבדקו" "${STUB}/notices" && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
# …on the services' row: the next cycle re-checks nothing, so it must not close it (the «green is in the branch» path
#    did, as «המשרד מעודכן שוב» — its second reader); nor a later take, whose own check reads only ITS diff (web still
#    started before the first take — the third reader); a session that looked says so, and the next cycle closes it
follow
ok "…the next cycle, nothing re-checked: the row stays open" '[[ "$(st SVC_CAUSES)" == unchecked:* ]] && ! grep -qE "מעודכן שוב|הקוד העדכני" "${STUB}/notices"'
inspect_of "web ${OLD} ${O}/apps/x/server"; g2="$(stable code.txt three green)"; follow; follow
ok "…a later take that does not touch the folder: still open" 'has "${g2}" && [[ "$(st SVC_CAUSES)" == unchecked:* ]] && ! grep -q "הקוד העדכני" "${STUB}/notices"'
REPO_ROOT="${O}" bash "${HERE}/follow.sh" clear >/dev/null 2>&1; follow
ok "…a plain \`follow clear\` (a take's) leaves the services' row alone" '[[ "$(st SVC_CAUSES)" == unchecked:* ]] && ! grep -q "הקוד העדכני" "${STUB}/notices"'
REPO_ROOT="${O}" bash "${HERE}/follow.sh" clear services >/dev/null 2>&1
ok "…\`follow clear services\` drops its causes; the row waits for the next cycle" '[ -z "$(st SVC_CAUSES)" ] && [ -n "$(st SVC_NOTICE)" ]'
follow
ok "…which closes it" 'grep -q "הקוד העדכני — test | .* | svc:test$" "${STUB}/notices" && [ -z "$(st SVC_NOTICE)" ]'

# 3e. a service the take ADDED that never comes up (DGO-4092: on 2026-12-23 azaria was created on three offices and never
# started, «port is already allocated», and every cycle said «healthy»): named, with the engine's reason, on the
# services' row; the take stands, since what ran before still runs, and is never called healthy
WAS='web running healthy\ndb running -\ninit done -\n'
fresh; printf 'web\ndb\ninit\nagent\n' > "${STUB}/model"; printf "${WAS}agent created -\n" > "${STUB}/health.take"
echo 'Bind for 0.0.0.0:8950 failed: port is already allocated' > "${STUB}/why.agent"; g="$(stable code.txt two green)"; follow
ok "a new service that never comes up: the take stands, no rollback" 'has "${g}" && [ "$(runs)" = "take " ] && [ "$(origin_of o-dgo)" = "$(head_of)" ]'
ok "…it is named, with the engine's own reason, on the services' row" \
   'grep -q "^error | שירות חדש לא עלה .*agent (created: Bind for 0.0.0.0:8950 failed: port is already allocated).* | svc:test$" "${STUB}/notices" && [ "$(st SVC_CAUSES)" = fell:agent ]'
ok "…the take's line does not call it healthy, and no «המשרד התעדכן» is said" \
   'grep -q ", not healthy: agent, pushed$" <<<"$(st LAST_DETAIL)" && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
ok "…and in English (DGO-3313)" 'twinned && grep -q "^error | A new service did not come up after an update — test |  | svc:test$" "${STUB}/notices_en"'
follow
ok "…the next cycle, still down: the row stays open, said once" '[ "$(st LAST_RESULT)" = current ] && [ "$(notices)" = 1 ] && [ -n "$(st SVC_NOTICE)" ]'
printf "${WAS}agent running healthy\n" > "${STUB}/health"; follow; follow
ok "…up, twice in a row: the row closes" 'grep -q "הקוד העדכני — test | .* | svc:test$" "${STUB}/notices" && [ -z "$(st SVC_NOTICE)" ]'
# …one whose image could not be made has no container at all: missing, not healthy
fresh; printf 'printf "agent\\n" >> "${STUB}/model"\n' > "${STUB}/do.take"; g="$(stable code.txt two green)"; follow
ok "a new service with no container at all: named as missing, the take stands" \
   'has "${g}" && [ "$(runs)" = "take " ] && grep -q "^error | שירות חדש לא עלה .*agent (missing).* | svc:test$" "${STUB}/notices" && grep -q ", not healthy: agent, pushed$" <<<"$(st LAST_DETAIL)"'
rm -f "${STUB}/do.take"
# …one still starting when its time is out (settle) is not up either
fresh; printf 'web\ndb\ninit\nagent\n' > "${STUB}/model"; printf "${WAS}agent running starting\n" > "${STUB}/health.take"; g="$(stable code.txt two green)"; follow
ok "a new service still starting when its time is out: named, no good news" \
   'has "${g}" && [ "$(runs)" = "take " ] && grep -q "agent (running starting)" "${STUB}/notices" && ! grep -q "המשרד התעדכן" "${STUB}/notices" && [ "$(st SVC_CAUSES)" = fell:agent ]'
# …the notice centre down when it is found: no good news now, and the next cycle says it
fresh; printf 'web\ndb\ninit\nagent\n' > "${STUB}/model"; printf "${WAS}agent created -\n" > "${STUB}/health.take"
g="$(stable code.txt two green)"; touch "${STUB}/notify.fail"; follow
ok "a new service down and the notice centre too: its cause is kept" 'has "${g}" && [ "$(notices)" = 0 ] && [ "$(st SVC_CAUSES)" = fell:agent ] && [ -z "$(st TOLD_PENDING)" ]'
rm -f "${STUB}/notify.fail"; follow
ok "…and the next cycle says it" '[ "$(notices)" = 1 ] && grep -q "^error | עדיין פתוח: .*fell:agent.* | svc:test$" "${STUB}/notices"'
# …a cycle stopped after the take was found healthy and before that look: the next one looks
fresh; printf 'web\ndb\ninit\nagent\n' > "${STUB}/model"; printf "${WAS}agent created -\n" > "${STUB}/health.take"
printf '( cd "${REPO_ROOT}" && printf "s\\n" > s.txt && git add s.txt && git commit -qm session )\n' > "${STUB}/do.take"
g="$(stable code.txt two green)"; follow; rm -f "${STUB}/do.take"
sed -i 's/^SVC_NOTICE=.*/SVC_NOTICE=/; s/^SVC_CAUSES=.*/SVC_CAUSES=/; s/^SVC_TOLD=.*/SVC_TOLD=/' "${O}/data/follow/state"; : > "${STUB}/notices"; follow
ok "a take a stopped cycle verified: what it added is looked at by the next one, and named" \
   '[ "$(st LAST_RESULT)" = took ] && grep -q "verified by an earlier cycle.*, not up: agent)$" <<<"$(st LAST_DETAIL)" && grep -q "שירות חדש לא עלה" "${STUB}/notices" && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
# …a new one that is up, and one that was down before the take too: nothing to say
fresh; printf 'web\ndb\ninit\nagent\nsick\n' > "${STUB}/model"; printf "${WAS}sick exited -\n" > "${STUB}/health"
printf "${WAS}sick exited -\nagent running healthy\n" > "${STUB}/health.take"; g="$(stable code.txt two green)"; follow
ok "a new service that is up, and an old one that was down before: healthy, nothing said" 'has "${g}" && took_told "${g}" && grep -q ", healthy, pushed$" <<<"$(st LAST_DETAIL)"'

# 4. a newer commit that is NOT green after a green one: only the green one is taken
fresh; g="$(stable code.txt two green)"; n="$(stable other.txt y)"; follow
ok "the newest green, not the newest" 'has "${g}" && ! has "${n}"'

# 4b. the disk floor (DGO-1393: the HP's C: at 100% stopped every build): under the floor nothing is merged and nothing
# runs, and the owner is told once; once there is room the green commit is taken, and what its builds replaced is given back
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; touch "${STUB}/disk.low"; echo 3 > "${STUB}/disk.free"; follow
ok "disk under the floor: not taken, no run, told" \
   '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && grep -q "הדיסק כמעט מלא" "${STUB}/notices" && grep -q "3 GiB free" <<<"$(st LAST_DETAIL)"'
follow
ok "disk under the floor: told once" '[ "$(notices)" = 1 ] && [ "$(runs)" = "" ]'
rm -f "${STUB}/disk.low"; follow
ok "room again: taken, and its builds given back" 'has "${g}" && [ "$(runs)" = "take " ] && [ "$(cat "${STUB}/reclaims" 2>/dev/null)" = reclaim ]'
# 4b2. …and the copy a take makes is the biggest thing it writes (DGO-4061: Exampleu, 13 GiB free, a copy of 10.9): the floor
# is asked again after it — nothing is built or recreated, the merge is undone, the owner told once — and once there is
# room the same commit is taken
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; touch "${STUB}/backup.fills"; follow
ok "the backup filled the disk: no run, the merge undone, nothing left mid-take" \
   '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && [ -z "$(st TAKING)" ] && [ -s "${STUB}/backups" ] && [ "$(st LAST_RESULT)" = skipped ]'
ok "the backup filled the disk: told, with what is free" \
   'grep -q "הדיסק כמעט מלא" "${STUB}/notices" && grep -q "2 GiB free" <<<"$(st LAST_DETAIL)"'
follow
ok "the backup filled the disk: told once" '[ "$(notices)" = 1 ] && [ -z "$(runs)" ]'
rm -f "${STUB}/disk.low" "${STUB}/backup.fills"; follow
ok "…and with room: taken" 'has "${g}" && [ "$(runs)" = "take " ]'
# 4c. …and the disk is never told over a notice already open about something else: the conflict keeps its row
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo ); h="$(head_of)"
stable code.txt stable green >/dev/null; follow; touch "${STUB}/disk.low"; stable other.txt y green >/dev/null; follow
ok "disk under the floor, a conflict open: its row kept, nothing new told, nothing run" \
   '[ "$(head_of)" = "${h}" ] && [ "$(notices)" = 1 ] && grep -q code.txt "${STUB}/notices" && ! grep -q "הדיסק" "${STUB}/notices" && grep -q "^disk" <<<"$(st LAST_DETAIL)" && [ "$(runs)" = "" ]'
# 4d. …under WSL, the Windows drive under the distro's disk (DGO-2318: the HP's C: at 97 % while the follow's container
# read ext4's 896 GB free): the take is refused with the drive named, its free space and what frees it — the free space
# only in the cycle's line, so the row is told once; a dry run says it first; with room the take goes on. (3 and 2 GiB:
# under the floor whether the machine running this is WSL, 20, or not, 5.)
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; touch "${STUB}/disk.low"; echo 865 > "${STUB}/disk.free"
echo "C $((3 * 1073741824)) 510888243200 1" > "${STUB}/disk.drive"; follow --dry-run
ok "dry run, C: under the floor: the refusal said first, naming C: and its use, nothing done" \
   'grep -q "a take would be refused, unless giving back the rebuildable frees it: C: 3 GiB free (99 % used)" "${T}/out" && [ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && [ "$(notices)" = 0 ]'
follow
ok "C: under the floor: not taken, no run, told of C: and what frees it, its free space in the cycle's line" \
   '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && grep -q "כונן C: של Windows כמעט מלא" "${STUB}/notices" && grep -q "the .vhdx is sparse" "${STUB}/notices" && grep -q "^disk: C: 3 GiB free (99 % used)" <<<"$(st LAST_DETAIL)"'
echo "C $((2 * 1073741824)) 510888243200 1" > "${STUB}/disk.drive"; follow
ok "…told once while its free space moves" '[ "$(notices)" = 1 ] && grep -q "^disk: C: 2 GiB" <<<"$(st LAST_DETAIL)"'
rm -f "${STUB}/disk.low"; follow
ok "…and admitted (DGO_DISK_MIN_GB=0, or room): taken though C: still reads short — room() never refuses on its own" \
   'has "${g}" && [ "$(runs)" = "take " ]'
fresh; touch "${STUB}/disk.low"; echo 3 > "${STUB}/disk.free"; stable code.txt two green >/dev/null; follow --dry-run
ok "not WSL: a dry run says nothing of a drive" '! grep -q "Windows drive\|would be refused" "${T}/out"'

# 5. origin's o-dgo is ahead (pushed from elsewhere): a take of its own, run and checked; dgo-stable the next cycle
fresh; git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && printf 'p\n' > peer.txt && git add peer.txt && git commit -qm peer && git push -q origin o-dgo ); p="$(git -C "${T}/peer" rev-parse HEAD)"
g="$(stable code.txt two green)"; follow
ok "own branch ahead: taken alone, with a run" 'has "${p}" && ! has "${g}" && [ "$(runs)" = "take " ]'
follow
ok "own branch ahead: dgo-stable the cycle after" 'has "${g}" && [ "$(origin_of o-dgo)" = "$(head_of)" ]'

# 5a. a client office on the public release (DGO-1819): DGO_FOLLOW IS DGO_BRANCH, and it may not push (its push URL
# answers nothing, as GitHub answers a checkout with no credential). origin's new commit is taken, run and checked;
# nothing is pushed back and no «refused push» row is written, cycle after cycle; the owner is told the new version
# (one row of its own — nobody else tells it); with nothing new it is current — no gates to read (none is green
# anywhere here), so never «skipped» into a «fell behind» row; and the next version is taken the same way.
fresh; sed -i 's/^DGO_FOLLOW=.*/DGO_FOLLOW=o-dgo/' "${O}/.env"; git -C "${O}" remote set-url --push origin "${T}/no-right.git"
git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && printf 'v\n' > version.txt && git add version.txt && git commit -qm "version one" && git push -q origin o-dgo ); p="$(git -C "${T}/peer" rev-parse HEAD)"
follow
ok "public release: origin's new commit taken, with one run" '[ "$(head_of)" = "${p}" ] && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ]'
ok "public release: nothing pushed back, no refused-push row; the version told" \
   '[ -z "$(st PUSH_PENDING)" ] && [ "$(notices)" = 1 ] && grep -q "^info | המשרד התעדכן ל־o-dgo $(git -C "${O}" rev-parse --short "${p}") | version one | took:test:" "${STUB}/notices"'
follow
ok "public release: then current, with no gates to read" '[ "$(st LAST_RESULT)" = current ] && [ "$(runs)" = "take " ] && [ "$(notices)" = 1 ]'
( cd "${T}/peer" && printf 'w\n' > version.txt && git commit -qam "version two" && git push -q origin o-dgo ); p2="$(git -C "${T}/peer" rev-parse HEAD)"
follow
ok "public release: the next version, the same way" '[ "$(head_of)" = "${p2}" ] && [ "$(runs)" = "take take " ] && [ "$(notices)" = 2 ] && [ -z "$(st PUSH_PENDING)" ]'

# 5b. green as git data (gates-hosted's green job): no API to ask, refs/green/dgo-stable on the remote names the commit
fresh; h="$(head_of)"; g="$(stable code.txt two)"; n="$(stable other.txt y)"
DGO_FOLLOW_GREEN_CMD= follow
ok "no green ref and no API: nothing taken, and said" '[ "$(head_of)" = "${h}" ] && grep -q "no green" <<<"$(st LAST_DETAIL)"'
git -C "${T}/origin.git" update-ref refs/green/dgo-stable "${g}"; DGO_FOLLOW_GREEN_CMD= follow
ok "refs/green/dgo-stable read from the remote: its commit taken, the newer one not" 'has "${g}" && ! has "${n}" && [ "$(runs)" = "take " ]'

# 5b-tag. a RELEASE is green where no gates run (DGO-2784): the public repository has no green run and no refs/green, and
#         a client on its own branch that follows it followed nothing. A tag vX.Y.Z on the followed branch is taken; a
#         pre-release (-rc.1) is not, nor a tag of another family, nor a tag off the branch's first parents.
fresh; h="$(head_of)"; g="$(stable code.txt two)"; n="$(stable other.txt y)"
off="$(git -C "${T}/origin.git" commit-tree "$(git -C "${T}/origin.git" rev-parse "${h}^{tree}")" -m "a commit off the line" </dev/null)"
git -C "${T}/origin.git" tag v9.9.10 "${off}"; git -C "${T}/origin.git" tag android-9.9.11 "${n}"
git -C "${T}/origin.git" tag v9.9.12-rc.1 "${n}"; git -C "${T}/origin.git" tag v9.9.9 "${g}"
DGO_FOLLOW_GREEN_CMD= follow
ok "release tags: on the line (dgo-stable) a tag is no proof of its gates — nothing taken" '[ "$(head_of)" = "${h}" ]'
git -C "${T}/origin.git" update-ref refs/heads/main "${n}"; sed -i 's/^DGO_FOLLOW=.*/DGO_FOLLOW=main/' "${O}/.env"
DGO_FOLLOW_GREEN_CMD= follow
ok "release tags: following public main, v9.9.9 (lightweight) is green — its commit taken; -rc, android-* are not" \
   'has "${g}" && ! has "${n}" && [ "$(runs)" = "take " ]'
git -C "${T}/origin.git" tag -a -m "the release" v9.9.13 "${n}"; DGO_FOLLOW_GREEN_CMD= follow
ok "release tags: an annotated v9.9.13 is green too — the newer commit taken" 'has "${n}" && [ "$(runs)" = "take take " ]'

# 5b-own. a client office on a branch of its OWN that follows the public release (Examplen, measured 2026-12-17: office/examplen,
#         origin the public repository, which has no office/examplen and takes no push). The release is taken; nothing is
#         pushed, no branch is made on origin, no «refused push» row, and the line says why (DGO-3540).
fresh; g="$(stable code.txt two)"
git -C "${O}" checkout -q -b office/c; sed -i 's|^DGO_BRANCH=.*|DGO_BRANCH=office/c|; s|^DGO_FOLLOW=.*|DGO_FOLLOW=main|' "${O}/.env"
git -C "${O}" remote set-url --push origin "${T}/no-right.git"
git -C "${T}/origin.git" update-ref refs/heads/main "${g}"; git -C "${T}/origin.git" tag v9.9.9 "${g}"
DGO_FOLLOW_GREEN_CMD= follow
ok "own branch on the public release: taken, nothing pushed, no branch made on origin, no refused-push row" \
   'has "${g}" && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ] && [ -z "$(st PUSH_PENDING)" ] \
    && ! git -C "${T}/origin.git" rev-parse -q --verify refs/heads/office/c >/dev/null \
    && ! grep -q "לא נדחף" "${STUB}/notices" 2>/dev/null && grep -q "origin has no office/c" "${O}/data/follow/log"'
DGO_FOLLOW_GREEN_CMD= follow
ok "…then current, still no refused-push row" '[ "$(st LAST_RESULT)" = current ] && [ "$(runs)" = "take " ] && ! grep -q "לא נדחף" "${STUB}/notices" 2>/dev/null'
# …and where origin WOULD take the push, a take still makes no branch there (the second reader): only a session does
fresh; g="$(stable code.txt two)"
git -C "${O}" checkout -q -b office/c; sed -i 's|^DGO_BRANCH=.*|DGO_BRANCH=office/c|; s|^DGO_FOLLOW=.*|DGO_FOLLOW=main|' "${O}/.env"
git -C "${T}/origin.git" update-ref refs/heads/main "${g}"; git -C "${T}/origin.git" tag v9.9.9 "${g}"
DGO_FOLLOW_GREEN_CMD= follow
ok "own branch, origin that takes pushes: taken, and no branch made on origin" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ -z "$(st PUSH_PENDING)" ] \
    && ! git -C "${T}/origin.git" rev-parse -q --verify refs/heads/office/c >/dev/null'

fi
if in_part 3; then

# 5r. A RELEASE ON THE PUBLIC MAIN (DGO-3510 step 5b, DGO-3540; msgs 4823, 4989): a patch inside the office's version is
#     taken by itself; a new minor waits for the choice in the app «עדכונים» (DGO-4559) — asked of its `choice --json` (a
#     stub here: the choice, and «לעדכן בלי לשאול») — «all» the tag, «chosen» the core and those apps as ONE commit, taken
#     core first and then app by app, «later» or none stays. One answer in the group (a stub) for a part taken and for
#     a failure. The line (dgo-stable) never asks.
cat > "${T}/bin/said" <<'EOF'
#!/bin/sh
printf '%s\n' "$1" >> "${STUB}/said"
EOF
cat > "${T}/bin/updates" <<'EOF'
#!/bin/sh
# the Updates app's `choice --json` (updates_choice): STUB/updates, or none recorded; updates.down = it gave no answer
echo asked >> "${STUB}/asked"
[ -e "${STUB}/updates.down" ] && exit 1
cat "${STUB}/updates" 2>/dev/null || echo '{"auto": null, "choice": {}}'
EOF
cat > "${T}/bin/group" <<'EOF'
#!/bin/sh
# an azaria-group from before DGO-4559 (group_auto): 0 when it still holds «לעדכן בלי לשאול» on (STUB/group.auto)
[ -e "${STUB}/group.auto" ]
EOF
cat > "${T}/bin/updates-check" <<'EOF'
#!/bin/sh
# the Updates app's `check` (updates_check, DGO-3844 step 3): the source it was handed, one line a call; STUB/check.rc
printf '%s %s\n' "${DGO_UPDATES_FOLLOW_SOURCE:-}" "$(git -C "${REPO_ROOT:-.}" rev-parse HEAD 2>/dev/null)" >> "${STUB}/checked"
exit "$(cat "${STUB}/check.rc" 2>/dev/null || echo 0)"
EOF
chmod +x "${T}/bin/group" "${T}/bin/said" "${T}/bin/updates" "${T}/bin/updates-check"
export DGO_FOLLOW_GROUP_CMD="${T}/bin/group" DGO_FOLLOW_SAY_CMD="${T}/bin/said" DGO_FOLLOW_UPDATES_CMD="${T}/bin/updates" \
       DGO_FOLLOW_UPDATES_CHECK_CMD="${T}/bin/updates-check"
# rel_office [main] — a client office at v0.4.0 of the public release: azaria-group and mail declared on, apps/mail and
# apps/drive in the tree; its own office/c following main (or, with «main», main following itself). Origin's push is
# refused, as the public repository refuses a client's: a push attempted would leave PUSH_PENDING.
rel_office() {
  fresh
  ( cd "${O}" && printf 'apps:\n  a: { state: enabled }\n  e: { enabled: false }\n  azaria-group: { state: enabled }\n  mail: { state: enabled }\n' > platform.state.yaml \
    && mkdir -p apps/mail apps/drive && printf 'm0\n' > apps/mail/m.txt && printf 'd0\n' > apps/drive/d.txt \
    && git add -A && git commit -qm "v0.4.0" && git push -q origin HEAD:o-dgo HEAD:dgo-stable HEAD:main \
    && git tag v0.4.0 && git push -q origin v0.4.0 )
  if [ "${1:-}" = main ]; then
    git -C "${O}" checkout -q -B main origin/main; sed -i 's|^DGO_BRANCH=.*|DGO_BRANCH=main|; s|^DGO_FOLLOW=.*|DGO_FOLLOW=main|' "${O}/.env"
  else
    git -C "${O}" checkout -q -b office/c; sed -i 's|^DGO_BRANCH=.*|DGO_BRANCH=office/c|; s|^DGO_FOLLOW=.*|DGO_FOLLOW=main|' "${O}/.env"
  fi
  git -C "${O}" remote set-url --push origin "${T}/no-right.git"
  printf 'mail-web\n' > "${STUB}/appsvc.mail"
}
# rel <tag> <path=text | -path>… — a release on origin's main: one commit with these files (a -path removed), tagged
# (tag «-»: pushed untagged, as push-public leaves main until the GitHub release tags it); prints its sha
rel() {
  local tag="$1" kv; shift
  [ -d "${T}/side" ] || git clone -q -b main "${T}/origin.git" "${T}/side"
  ( cd "${T}/side" && git fetch -q origin && git checkout -q -B main origin/main \
    && for kv in "$@"; do
         case "${kv}" in -*) git rm -q -- "${kv#-}" ;; *) mkdir -p "$(dirname "${kv%%=*}")"; printf '%s\n' "${kv#*=}" > "${kv%%=*}" ;; esac
       done \
    && git add -A && git commit -qm "release ${tag}" && git push -q origin main \
    && { [ "${tag}" = - ] || { git tag "${tag}" && git push -q origin "${tag}"; }; } )
  git -C "${T}/side" rev-parse HEAD
}
choice() { printf '{"auto": %s, "choice": %s}\n' "${2:-null}" "$1" > "${STUB}/updates"; }
said() { if [ -f "${STUB}/said" ]; then grep -c . "${STUB}/said"; else echo 0; fi; }
msg() { git -C "${O}" log -1 --format=%B; }

rel_office; touch "${STUB}/updates.down"; p="$(rel v0.4.1 code.txt=patch)"
DGO_FOLLOW_GREEN_CMD= follow
ok "release, a patch of the office's version: taken by itself, one run — even with no answer from Updates" \
   'has "${p}" && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ] && [ "$(said)" = 0 ] && [ -z "$(st PUSH_PENDING)" ]'
ok "…and Updates read the public repository once in that cycle, through the cycle's own source, AFTER the take (facts of what runs now)" \
   '[ "$(cat "${STUB}/checked" 2>/dev/null)" = "origin $(head_of)" ]'
rel_office; printf '2\n' > "${STUB}/check.rc"; p="$(rel v0.4.1 code.txt=patch)"
DGO_FOLLOW_GREEN_CMD= follow
ok "…an Updates check that fails is its own: the cycle still takes the patch" \
   '[ "$(grep -c . "${STUB}/checked")" = 1 ] && has "${p}" && [ "$(st LAST_RESULT)" = took ]'
fresh; DGO_FOLLOW_GREEN_CMD= follow
ok "…and on the line (dgo-stable) it runs with no source of the cycle's: Updates reads the public repository itself (DGO-4559)" \
   '[ "$(cat "${STUB}/checked" 2>/dev/null)" = " $(head_of)" ]'

rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5 apps/drive/d.txt=d5)"
mkdir -p "${O}/data/follow"; printf 'CURRENT_EPOCH=%s\n' "$(( $(date +%s) - 3 * 86400 ))" > "${O}/data/follow/state"
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_STALE_S=60 follow
ok "release, a new minor and no choice yet: it waits — nothing merged or run, the line says why" \
   '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && [ "$(st LAST_RESULT)" = waiting ] && grep -q "v0.5.0 is a new version: it waits for the owner.s choice" <<<"$(st LAST_DETAIL)"'
ok "…waiting for the owner is never «the office has not updated for a day»" '[ "$(notices)" = 0 ]'
choice '{"version": "0.5.0", "choice": "later", "apps": [], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…«later»: it stays, and says so" '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && grep -q "the owner chose «later»" <<<"$(st LAST_DETAIL)"'
choice '{"version": "0.4.9", "choice": "all", "apps": [], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…a choice made for another version is no choice for this one" '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = waiting ]'
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["../../etc"], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…a choice naming something that is no app id is none: nothing is taken as a path" '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = waiting ]'
touch "${STUB}/updates.down"; DGO_FOLLOW_GREEN_CMD= follow
ok "…Updates gives no answer: it waits, and says so" '[ "$(head_of)" = "${h}" ] && grep -q "Updates did not answer" <<<"$(st LAST_DETAIL)"'
rm -f "${STUB}/updates.down"; choice '{"version": "0.5.0", "choice": "all", "apps": [], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…«all»: the tag taken whole, one run, nothing pushed" \
   'has "${n}" && [ "$(runs)" = "take " ] && [ "$(cat "${O}/apps/drive/d.txt")" = d5 ] && [ "$(st LAST_RESULT)" = took ] && [ -z "$(st PUSH_PENDING)" ]'

rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5 apps/drive/d.txt=d5)"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "release, «chosen»: ONE commit of the office on its own branch, never a merge" \
   '[ "$(git -C "${O}" rev-parse HEAD^)" = "${h}" ] && ! git -C "${O}" rev-parse -q --verify HEAD^2 >/dev/null && [ "$(st LAST_RESULT)" = took ]'
ok "…the core and the chosen app from the tag; the app left out stays as it was" \
   '[ "$(cat "${O}/code.txt")" = five ] && [ "$(cat "${O}/apps/mail/m.txt")" = m5 ] && [ "$(cat "${O}/apps/drive/d.txt")" = d0 ] && [ -z "$(git -C "${O}" status --porcelain -- code.txt apps)" ]'
ok "…the core first with a run, then the app with a run of its own services" '[ "$(runs)" = "take rebuild " ] && grep -qx "rebuild mail-web" "${STUB}/rebuilt"'
ok "…its message names the release and the apps; nothing pushed, no branch made; said once in the group" \
   'msg | grep -qx "Release-Chosen: v0.5.0" && msg | grep -qx "Release-Apps: mail" && [ -z "$(st PUSH_PENDING)" ] \
    && ! git -C "${T}/origin.git" rev-parse -q --verify refs/heads/office/c >/dev/null && [ "$(said)" = 1 ] && grep -q "בחלקה" "${STUB}/said"'
c="$(head_of)"; DGO_FOLLOW_GREEN_CMD= follow
ok "…then current: nothing built, run or said again" \
   '[ "$(head_of)" = "${c}" ] && [ "$(runs)" = "take rebuild " ] && [ "$(st LAST_RESULT)" = current ] && [ "$(said)" = 1 ]'
p="$(rel v0.5.1 code.txt=five-one apps/mail/m.txt=m51 apps/drive/d.txt=d51)"; DGO_FOLLOW_GREEN_CMD= follow
ok "…a patch of the version it took in part: taken by itself, in part, with the same app" \
   '[ "$(cat "${O}/code.txt")" = five-one ] && [ "$(cat "${O}/apps/mail/m.txt")" = m51 ] && [ "$(cat "${O}/apps/drive/d.txt")" = d0 ] \
    && msg | grep -qx "Release-Chosen: v0.5.1" && [ "$(git -C "${O}" rev-parse HEAD^)" = "${c}" ] && [ "$(st LAST_RESULT)" = took ]'
s="$(rel v0.6.0 code.txt=six apps/mail/m.txt=m6 apps/drive/d.txt=d6)"
choice '{"version": "0.6.0", "choice": "all", "apps": [], "at": 1797600000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…then «all» of the next version: merged over the part — what was taken settles as the line's own, the app left out comes in" \
   'has "${s}" && [ "$(cat "${O}/code.txt")" = six ] && [ "$(cat "${O}/apps/mail/m.txt")" = m6 ] && [ "$(cat "${O}/apps/drive/d.txt")" = d6 ] && [ "$(st LAST_RESULT)" = took ]'
DGO_FOLLOW_GREEN_CMD= follow
ok "…and current after it: no part is left to take (the part, its patch in part, the whole — three takes in all)" \
   '[ "$(st LAST_RESULT)" = current ] && [ "$(runs)" = "take rebuild take rebuild take " ]'

rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5 apps/drive/d.txt=d5)"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.rebuild"; cp "${STUB}/health" "${STUB}/health.rollback"
DGO_FOLLOW_GREEN_CMD= follow
ok "release, «chosen», the app's stage leaves the office unhealthy: ALL of it rolled back to before, and run again" \
   '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "take rebuild rollback " ] && [ "$(st LAST_RESULT)" = failed ] && [ "$(cat "${O}/code.txt")" = one ] && [ -z "$(st TAKING)" ]'
ok "…one answer in the group, naming the app, beside the row" \
   '[ "$(said)" = 1 ] && grep -q "העדכון ל-v0.5.0 נכשל" "${STUB}/said" && grep -q "mail" "${STUB}/said" && grep -q "נכשל והוחזר" "${STUB}/notices"'
DGO_FOLLOW_GREEN_CMD= follow
ok "…the same choice is not tried again at once, nor said again" \
   '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "take rebuild rollback " ] && [ "$(st LAST_RESULT)" = waiting ] && [ "$(said)" = 1 ]'

# …a cycle killed in the middle of the app's stage: the next cycle finds HEAD on a stage commit, never verified, and
# rolls the whole take back to before — never «verified by an earlier cycle», never a stage left as the office's state
rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5)"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'
printf 'pkill -KILL -f "%s/dgo-follow\\\\."\n' "${TMPDIR}" > "${STUB}/do.rebuild"; DGO_FOLLOW_GREEN_CMD= follow; rm -f "${STUB}/do.rebuild"
ok "release, «chosen», killed in the app's stage: left on that stage" \
   'git -C "${O}" log -1 --format=%B | grep -qx "Release-Stage: v0.5.0 mail" && [ -n "$(st TAKING)" ]'
DGO_FOLLOW_GREEN_CMD= follow
ok "…the next cycle rolls ALL of it back to before, and says why" \
   '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/code.txt")" = one ] && [ -z "$(st TAKING)" ] && grep -q "stopped before its health check" "${STUB}/notices"'

# …a session's commit landing during the last stage is its own: never reset away — the take stops there, as any take
# a commit lands on does (moved_on_top), and nothing is rolled back over it
rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5)"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'
printf 'git -C "%s" commit -q --allow-empty -m "a session at work"\n' "${O}" > "${STUB}/do.rebuild"; DGO_FOLLOW_GREEN_CMD= follow; rm -f "${STUB}/do.rebuild"
ok "release, «chosen», a session commits during the app's stage: its commit stays on top, the take stops and says why" \
   '[ "$(git -C "${O}" log -1 --format=%s)" = "a session at work" ] && [ "$(st LAST_RESULT)" = blocked ] && grep -q "הענף זז" "${STUB}/notices"'
ok "…and Updates reads nothing while that take is open: its version is not yet what runs here (DGO-3844)" \
   '[ -n "$(st TAKING)" ] && [ ! -e "${STUB}/checked" ]'

# …a file a chosen app's folder stops tracking, which .gitignore names: this office's own copy stays on disk, out of
# the index — as a whole take keeps one (KEPT); the app's own stage used to delete it, or refuse over its changes
rel_office; p="$(rel v0.4.1 apps/mail/local.conf=conf41)"; DGO_FOLLOW_GREEN_CMD= follow
printf 'mine\n' > "${O}/apps/mail/local.conf"
n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5 -apps/mail/local.conf ".gitignore=$(printf '.env\ndata/\n*.local\napps/mail/local.conf')")"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "release, «chosen», the app stops tracking a file .gitignore names: taken, and this office's copy stays, untracked" \
   'has "${p}" && [ "$(st LAST_RESULT)" = took ] && [ "$(cat "${O}/apps/mail/m.txt")" = m5 ] && [ "$(cat "${O}/apps/mail/local.conf" 2>/dev/null)" = mine ] \
    && ! git -C "${O}" cat-file -e HEAD:apps/mail/local.conf 2>/dev/null && msg | grep -qx "Release-Apps: mail"'

# …work left uncommitted, which the take keeps in a commit of its own just before it merges: the part was built on the
# HEAD before that commit, so this cycle stops there (no failure, nothing said) and the next builds it on the new HEAD —
# the left work stays in the branch, never reset away (the second reader)
rel_office; p="$(rel v0.4.1 lines.txt="$(printf 'a\nb\nc')")"; DGO_FOLLOW_GREEN_CMD= follow
printf 'a\nb\nC\n' > "${O}/lines.txt"; old lines.txt
n="$(rel v0.5.0 lines.txt="$(printf 'A\nb\nc')" apps/mail/m.txt=m5)"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_KEEP_AFTER=3600 follow
k="$(git -C "${O}" log -1 --format=%H --grep='work left uncommitted')"
ok "release, «chosen», with left work: kept in its own commit, and this cycle stops there — skipped, nothing failed or said" \
   'has "${p}" && [ -n "${k}" ] && [ "$(head_of)" = "${k}" ] && [ "$(st LAST_RESULT)" = skipped ] && [ -z "$(st FAILED_TARGET)" ] && [ "$(said)" = 0 ]'
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_KEEP_AFTER=3600 follow
ok "…the next cycle builds it on that commit and takes it: both changes in, the left work still in the branch" \
   '[ "$(st LAST_RESULT)" = took ] && [ "$(git -C "${O}" rev-parse HEAD^)" = "${k}" ] && [ "$(tr "\n" " " < "${O}/lines.txt")" = "A b C " ] \
    && [ "$(cat "${O}/apps/mail/m.txt")" = m5 ] && msg | grep -qx "Release-Chosen: v0.5.0"'

# …a commit of the public main with no release tag of its own yet: push-public moves main and refs/green/main, and the
# GitHub release tags it after — until then the tag in its history is the version before, and a new minor would pass
# for a patch of it (the second reader). It waits for its tag.
rel_office; h="$(head_of)"; n="$(rel - code.txt=five apps/mail/m.txt=m5)"; git -C "${T}/origin.git" update-ref refs/green/main "${n}"
DGO_FOLLOW_GREEN_CMD= follow
ok "release, main not tagged yet and refs/green/main at it: it waits for its tag — never taken as a patch of v0.4.0" \
   '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && [ "$(st LAST_RESULT)" = waiting ] && grep -q "no release tag of its own yet" <<<"$(st LAST_DETAIL)"'
git -C "${T}/origin.git" tag v0.5.0 "${n}"; DGO_FOLLOW_GREEN_CMD= follow
ok "…its tag v0.5.0 comes: a new version, which waits for the owner's choice" \
   '[ "$(head_of)" = "${h}" ] && grep -q "v0.5.0 is a new version: it waits for the owner.s choice" <<<"$(st LAST_DETAIL)"'

rel_office; n="$(rel v0.5.0 code.txt=five)"; choice '{}' true; DGO_FOLLOW_GREEN_CMD= follow
ok "release, a new minor where «לעדכן בלי לשאול» is on: taken by itself" 'has "${n}" && [ "$(runs)" = "take " ]'
rel_office; sed -i '/azaria-group/d' "${O}/platform.state.yaml"; n="$(rel v0.5.0 code.txt=five)"; DGO_FOLLOW_GREEN_CMD= follow
ok "release, a new minor where no azaria-group is declared and nobody set «לעדכן בלי לשאול»: nobody to offer it to — taken as before" \
   'has "${n}" && [ "$(runs)" = "take " ]'
rel_office; sed -i '/azaria-group/d' "${O}/platform.state.yaml"; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five)"; choice '{}' false
DGO_FOLLOW_GREEN_CMD= follow
ok "…but where somebody switched «לעדכן בלי לשאול» off there, it waits for the choice (DGO-4559)" \
   '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && [ "$(st LAST_RESULT)" = waiting ]'
rm -f "${STUB}/updates"; touch "${STUB}/updates.down"; DGO_FOLLOW_GREEN_CMD= follow
ok "…and where Updates gives no answer there, it waits too: «off» or «later» may be what was not read" \
   '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && grep -q "Updates did not answer" <<<"$(st LAST_DETAIL)"'
rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five)"; touch "${STUB}/group.auto"; choice '{}' false; DGO_FOLLOW_GREEN_CMD= follow
ok "release, an azaria-group from before the move holds the switch on, and it is off in Updates: Updates' stands — it waits" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = waiting ]'
choice '{}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…nobody set it in Updates (the version was taken in part, without azaria-group): the old switch still takes it" \
   'has "${n}" && [ "$(runs)" = "take " ]'

# …the line itself (the HP's own shape, dgo-stable): a green commit tagged as a new minor is taken as it always was —
# no choice is read, nothing is said in the group
fresh; ( cd "${O}" && printf 'apps:\n  a: { state: enabled }\n  azaria-group: { state: enabled }\n' > platform.state.yaml \
  && git commit -qam "the group on" && git push -q origin HEAD:o-dgo HEAD:dgo-stable && git tag v0.4.0 && git push -q origin v0.4.0 )
g="$(stable code.txt two green)"; git -C "${T}/origin.git" tag v0.5.0 "${g}"; follow
ok "the line (dgo-stable): a green commit that is a new minor is taken as always — no choice read, nothing said" \
   'has "${g}" && [ "$(runs)" = "take " ] && [ ! -e "${STUB}/asked" ] && [ "$(said)" = 0 ] && [ "$(origin_of o-dgo)" = "$(head_of)" ]'

# …and a main that follows the public main itself (installed from a release, DGO-3540): «chosen» is its own commit on
# top of origin's main — never pushed — and the next version merges over it, never «diverged»
rel_office main; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five apps/mail/m.txt=m5 apps/drive/d.txt=d5)"
choice '{"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "main following itself, «chosen»: one commit on origin's previous main, never pushed" \
   '[ "$(git -C "${O}" rev-parse HEAD^)" = "${h}" ] && [ "$(cat "${O}/apps/drive/d.txt")" = d0 ] && [ "$(cat "${O}/apps/mail/m.txt")" = m5 ] \
    && [ "$(st LAST_RESULT)" = took ] && [ -z "$(st PUSH_PENDING)" ] && [ "$(origin_of main)" = "${n}" ] && grep -q "never pushed" "${O}/data/follow/log"'
DGO_FOLLOW_GREEN_CMD= follow
ok "…then current" '[ "$(st LAST_RESULT)" = current ] && [ "$(runs)" = "take rebuild " ]'
s="$(rel v0.6.0 code.txt=six apps/mail/m.txt=m6 apps/drive/d.txt=d6)"
choice '{"version": "0.6.0", "choice": "all", "apps": [], "at": 1797600000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…the next version with «all»: merged over its own commit, not «diverged»; nothing pushed" \
   'has "${s}" && [ "$(cat "${O}/apps/drive/d.txt")" = d6 ] && [ "$(cat "${O}/code.txt")" = six ] && [ "$(st LAST_RESULT)" = took ] \
    && [ -z "$(st PUSH_PENDING)" ] && [ "$(origin_of main)" = "${s}" ] && ! grep -q "התפצל" "${STUB}/notices" 2>/dev/null'
DGO_FOLLOW_GREEN_CMD= follow
ok "…and current after it" '[ "$(st LAST_RESULT)" = current ]'
p="$(rel v0.6.1 code.txt=six-one)"; DGO_FOLLOW_GREEN_CMD= follow
ok "…a patch after that: taken over follow's own merge and part, never «diverged» (the second reader)" \
   'has "${p}" && [ "$(cat "${O}/code.txt")" = six-one ] && [ "$(st LAST_RESULT)" = took ] && ! grep -q "התפצל" "${STUB}/notices" 2>/dev/null'
git -C "${O}" commit -q --allow-empty -m "a session's own commit"; p="$(rel v0.6.2 code.txt=six-two)"; DGO_FOLLOW_GREEN_CMD= follow
ok "…but a session's own commit there is a real divergence: nothing merged, and said" \
   '! has "${p}" && [ "$(st LAST_RESULT)" = blocked ] && grep -q "התפצל" "${STUB}/notices"'

# …a choice named for this very version stands over «לעדכן בלי לשאול», and over «no azaria-group: taken as before»; one
# for another version, or a record that is no choice, is none (DGO-3844, DGO-4559)
rel_office; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five)"
choice '{"version": "0.5.0", "choice": "later", "apps": [], "at": 1797500000}' true; DGO_FOLLOW_GREEN_CMD= follow
ok "release, «לעדכן בלי לשאול» on and «later» for this version: the named choice stands — it waits" \
   '[ "$(head_of)" = "${h}" ] && [ -z "$(runs)" ] && [ "$(st LAST_RESULT)" = waiting ] && grep -q "the owner chose «later»" <<<"$(st LAST_DETAIL)"'
choice '{"version": "0.5.0", "choice": "soon", "apps": [], "at": 1797600000}' true; DGO_FOLLOW_GREEN_CMD= follow
ok "…a record that is no choice is none: the switch takes it" 'has "${n}" && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ]'

rel_office; sed -i '/azaria-group/d' "${O}/platform.state.yaml"; h="$(head_of)"; n="$(rel v0.5.0 code.txt=five)"
choice '{"version": "0.5.0", "choice": "later", "apps": [], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…no azaria-group declared and «later» in Updates: it waits — not «taken as before»" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = waiting ]'
choice '{"version": "0.4.9", "choice": "later", "apps": [], "at": 1797500000}'; DGO_FOLLOW_GREEN_CMD= follow
ok "…a choice for another version is none: taken as before" 'has "${n}" && [ "$(runs)" = "take " ]'
unset DGO_FOLLOW_GROUP_CMD DGO_FOLLOW_SAY_CMD DGO_FOLLOW_UPDATES_CMD DGO_FOLLOW_UPDATES_CHECK_CMD

# 5b'. the REAL green_shas on GitHub's replies (DGO-2123): a proof run still IN PROGRESS — its re-ask job queued behind
#      the one runner — whose `green` job succeeded is green, as refs/green already says; one whose green has not run
#      is not. Batch 88 was green with refs/green moved, and every office that reads the API kept the version before.
fresh; h="$(head_of)"; g="$(stable code.txt two)"; mkdir -p "${STUB}/gh"
printf '{"workflow_runs":[]}' > "${STUB}/gh/runs-success"
printf '{"workflow_runs":[{"id":21,"status":"in_progress","head_sha":"%s"}]}' "${g}" > "${STUB}/gh/runs"
printf '{"jobs":[{"name":"gates","status":"completed","conclusion":"success"},{"name":"green","status":"queued","conclusion":null},{"name":"re-ask","status":"queued","conclusion":null}]}' > "${STUB}/gh/jobs-21"
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_GH_CMD="${T}/bin/gh" follow
ok "the real green_shas: a proof in progress whose green job has not run is no green" '[ "$(head_of)" = "${h}" ]'
printf '{"jobs":[{"name":"gates","status":"completed","conclusion":"success"},{"name":"green","status":"completed","conclusion":"success"},{"name":"re-ask","status":"queued","conclusion":null}]}' > "${STUB}/gh/jobs-21"
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_GH_CMD="${T}/bin/gh" follow
ok "…its green job succeeded and only re-ask waits for the runner: green, and taken" 'has "${g}" && [ "$(runs)" = "take " ]'
rm -rf "${STUB}/gh"

# 5b''. through the office's git app (DGO-3101): an origin that IS the office's app reads GitHub through its /listRuns —
#       the run's workflow FILE and its WHOLE commit. refs/green off the line (where it sat 12-05 → 12-09, after the
#       history rewrite) no longer decides: «none green» on every cycle while the line was green.
fresh; h="$(head_of)"; g="$(stable code.txt two)"; mkdir -p "${STUB}/app"
off="$(git -C "${T}/origin.git" commit-tree "$(git -C "${T}/origin.git" rev-parse "${h}^{tree}")" -m "a commit off the line" </dev/null)"
git -C "${T}/origin.git" update-ref refs/green/dgo-stable "${off}"
DGO_FOLLOW_GREEN_CMD= follow
ok "no API and no app: «none green» names what it read — a refs/green that is not on dgo-stable" \
  '[ "$(head_of)" = "${h}" ] && grep -q "which is not on dgo-stable" <<<"$(st LAST_DETAIL)"'
printf '{"ok":true,"data":{"runs":[{"workflow":"go-test","path":".github/workflows/go-test.yml","head_sha":"%s","status":"completed","conclusion":"success"},{"workflow":"gates-hosted","path":".github/workflows/gates-hosted.yml","head_sha":"%s","status":"completed","conclusion":"success"}]}}' "${h}" "${g}" > "${STUB}/app/runs"
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_APP_CMD="${T}/bin/app" follow
ok "the git app's runs: the gates run's commit is taken, refs/green off the line is not what decides" 'has "${g}" && [ "$(runs)" = "take " ]'
#   …the workflow FILE decides (the second reader: the case above could not fail on it) — a go-test run on the tip and
#   the gates run on the head take nothing
fresh; h="$(head_of)"; g="$(stable code.txt two)"
printf '{"ok":true,"data":{"runs":[{"workflow":"go-test","path":".github/workflows/go-test.yml","head_sha":"%s","status":"completed","conclusion":"success"},{"workflow":"gates-hosted","path":".github/workflows/gates-hosted.yml","head_sha":"%s","status":"completed","conclusion":"success"}]}}' "${g}" "${h}" > "${STUB}/app/runs"
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_APP_CMD="${T}/bin/app" follow
ok "…the gates FILE decides: a go-test run on the tip takes nothing" '[ "$(head_of)" = "${h}" ]'
#   …and refs/green is read BESIDE the app (DGO-2123): the app lists only completed runs (an older gates success); the
#   newer commit's green job passed while its re-ask waits, so refs/green names it — the newer is taken
fresh; m="$(stable code.txt two)"; n="$(stable other.txt y)"
printf '{"ok":true,"data":{"runs":[{"workflow":"gates-hosted","path":".github/workflows/gates-hosted.yml","head_sha":"%s","status":"completed","conclusion":"success"}]}}' "${m}" > "${STUB}/app/runs"
git -C "${T}/origin.git" update-ref refs/green/dgo-stable "${n}"
DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_APP_CMD="${T}/bin/app" follow
ok "…refs/green beside the app: the newer green (its re-ask still waiting) is taken" 'has "${n}"'
rm -rf "${STUB}/app"

# 5c. an office with no credential of its own follows THROUGH a linked office's git app (DGO_FOLLOW_VIA): fetched from
# and pushed to the address resolved this cycle; origin itself is never reached. `dgo remote` is played by a stub
# that answers as the real one does — the link's DOOR (registry.link_port 9005) apart from the app's own port (8978) —
# and git's insteadOf maps exactly the door's URL to a local repository, so a URL built from the wrong port fetches
# nothing.
printf '#!/bin/sh\n[ -e "%s/via.down" ] && exit 1\n[ "$1 $2 $3 $4" = "remote peer git-accounts --json" ] || exit 2\necho '"'"'{"office": "peer", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9005}}'"'"'\n' \
  "${STUB}" > "${T}/bin/dgo"; chmod +x "${T}/bin/dgo"
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config "url.${T}/via.git.insteadOf" "http://git-accounts.peer:9005/git/gh/acc/o/r.git"
printf 'DGO_FOLLOW_VIA=peer\n' >> "${O}/.env"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via, without DGO_FOLLOW_VIA_PATH: blocked, nothing fetched, the owner told" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = blocked ] && grep -q "DGO_FOLLOW_VIA_PATH" "${STUB}/notices"'
printf 'DGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\n' >> "${O}/.env"; touch "${STUB}/via.down"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via, its git app not published: nothing fetched, and said" '[ "$(head_of)" = "${h}" ] && grep -q "cannot be reached" <<<"$(st LAST_DETAIL)"'
rm -f "${STUB}/via.down"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via: taken from the linked office, at its door, and pushed there" \
   'has "${g}" && [ "$(git -C "${T}/via.git" rev-parse o-dgo)" = "$(head_of)" ] && grep -q "door :9005" "${T}/out"'
ok "via: origin/o-dgo says it was pushed" '[ "$(git -C "${O}" rev-parse origin/o-dgo)" = "$(head_of)" ]'
DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via: then current" '[ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = current ]'
g2="$(stable other.txt z)"; git -C "${T}/via.git" fetch -q "${T}/origin.git" "+refs/heads/dgo-stable:refs/heads/dgo-stable"
git -C "${T}/via.git" update-ref refs/green/dgo-stable "${g2}"; DGO_FOLLOW_GREEN_CMD= DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via: refs/green/dgo-stable comes through the linked office too" 'has "${g2}" && [ "$(git -C "${T}/via.git" rev-parse o-dgo)" = "$(head_of)" ]'
ok "via: the ref is kept in the follower's own namespace, not as a remote branch" \
   'git -C "${O}" rev-parse -q --verify refs/follow/green/dgo-stable >/dev/null && ! git -C "${O}" rev-parse -q --verify refs/remotes/origin/green/dgo-stable >/dev/null'

# 5d. DGO_FOLLOW_VIA as an ordered list (DGO-1863). Measured 2026-11-13 from 02:12Z: the MacBook out of memory, its
# door still published and answering 502, and the HP's and the Dell's follows (both through it) took nothing. The
# first office whose git app ANSWERS is fetched from and pushed to; one only published is passed over; none
# answering is one skipped cycle that names them, and nobody is told. «dead» is published at its door :9006, but that
# door's URL maps to a repository that does not exist, so it never answers; «peer» is the live one, as in 5c, and
# «peer2» (door :9007) a second live one, for the order.
printf '#!/bin/sh\ncase "$1 $2 $3 $4" in\n  "remote dead git-accounts --json") echo '"'"'{"office": "dead", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9006}}'"'"' ;;\n  "remote peer git-accounts --json") [ -e "%s/via.down" ] && exit 1; echo '"'"'{"office": "peer", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9005}}'"'"' ;;\n  "remote peer2 git-accounts --json") echo '"'"'{"office": "peer2", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9007}}'"'"' ;;\n  *) exit 2 ;;\nesac\n' \
  "${STUB}" > "${T}/bin/dgo"; chmod +x "${T}/bin/dgo"
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config "url.${T}/via.git.insteadOf" "http://git-accounts.peer:9005/git/gh/acc/o/r.git"
git -C "${O}" config "url.${T}/nowhere.git.insteadOf" "http://git-accounts.dead:9006/git/gh/acc/o/r.git"
# …with a trailing comment on the declaration, and a probe bound that is not a number (the default applies)
printf 'DGO_FOLLOW_VIA=dead peer   # the dead one first\nDGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\n' >> "${O}/.env"
DGO_FOLLOW_VIA_PROBE_S=20s DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: the first office is published but does not answer — taken from the second, at its door, pushed there" \
   'has "${g}" && [ "$(git -C "${T}/via.git" rev-parse o-dgo)" = "$(head_of)" ] && grep -q "dead.s git app, at its door :9006, does not answer" "${T}/out" && grep -q "through the git app of peer, at its door :9005" "${T}/out" && grep -q "DGO_FOLLOW_VIA_PROBE_S=20s is not" "${T}/out"'
ok "via list: the office that served is recorded — the state, the take's own line, and \`status\`" \
   '[ "$(st LAST_VIA)" = peer ] && grep -q "took .*, through peer" "${O}/data/follow/log" && follow status && grep -q "last fetched through the git app of peer" "${T}/out"'
touch "${STUB}/via.down"; n0="$(notices)"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: none answers — one skipped cycle that names them both and what each said, nobody told" \
   '[ "$(st LAST_RESULT)" = skipped ] && grep -q "the git app of dead, peer cannot be reached" <<<"$(st LAST_DETAIL)" && grep -q "dead: exit" <<<"$(st LAST_DETAIL)" && grep -q "peer: not published" <<<"$(st LAST_DETAIL)" && [ "$(notices)" = "${n0}" ]'
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config "url.${T}/via.git.insteadOf" "http://git-accounts.peer:9005/git/gh/acc/o/r.git"
git -C "${O}" config "url.${T}/nowhere.git.insteadOf" "http://git-accounts.dead:9006/git/gh/acc/o/none.git"
printf 'DGO_FOLLOW_VIA=dead,peer:/git/gh/acc/o/r.git\n' >> "${O}/.env"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: an office with no path of its own and no DGO_FOLLOW_VIA_PATH is a declaration missing — blocked, told" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = blocked ] && grep -q "<office>:/git/gh/" "${STUB}/notices"'
# the first DGO_FOLLOW_VIA line of .env is the one read (lib.sh _env_raw), so the declaration is rewritten, not appended
{ grep -v '^DGO_FOLLOW_VIA=' "${O}/.env"; printf 'DGO_FOLLOW_VIA="dead:/git/gh/acc/o/none.git peer:/git/gh/acc/o/r.git"\n'; } > "${T}/env.next"
mv "${T}/env.next" "${O}/.env"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: each office's own path, the list quoted in .env — the one that answers at its own path is taken" \
   'has "${g}" && [ "$(git -C "${T}/via.git" rev-parse o-dgo)" = "$(head_of)" ]'
# both answer: the order decides (peer2's door maps to the same live repository as peer's)
fresh; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config --add "url.${T}/via.git.insteadOf" "http://git-accounts.peer:9005/git/gh/acc/o/r.git"
git -C "${O}" config --add "url.${T}/via.git.insteadOf" "http://git-accounts.peer2:9007/git/gh/acc/o/r.git"
printf 'DGO_FOLLOW_VIA=peer2 peer\nDGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\n' >> "${O}/.env"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: when both answer, the first is the one used" \
   'has "${g}" && [ "$(st LAST_VIA)" = peer2 ] && grep -q "through the git app of peer2, at its door :9007" "${T}/out" && ! grep -q "through the git app of peer," "${T}/out"'
# an office's own path that does not start with / is a declaration to fix, not «no path of its own»
fresh; h="$(head_of)"; printf 'DGO_FOLLOW_VIA=peer:git/gh/acc/o/r.git\nDGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\n' >> "${O}/.env"
DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: «office:git/…» (no leading /) is blocked and told, never read as the shared path" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = blocked ] && grep -q "must start with /" <<<"$(st LAST_DETAIL)" && grep -q "נתיב לא תקין" "${STUB}/notices"'
# …and with no DGO_FOLLOW_VIA_PATH beside it, it is still THAT (not «no path of its own»): the bad entry is asked first
fresh; h="$(head_of)"; printf 'DGO_FOLLOW_VIA=peer:git/gh/acc/o/r.git\n' >> "${O}/.env"; DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: «office:git/…» with no DGO_FOLLOW_VIA_PATH is still named as a bad path" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = blocked ] && grep -q "must start with /" <<<"$(st LAST_DETAIL)"'
# a door that accepts and never answers — the MacBook's at 02:12Z, out of memory — is passed over within its bound
# (DGO_FOLLOW_VIA_PROBE_S), never waited on for the cycle's 6 h: a listener on 127.0.0.1 that accepts and says nothing.
# The run itself is bounded (120 s), so a probe without its bound fails this check instead of hanging the suite; the
# listener is bounded too (150 s), so a suite stopped in this case leaves nothing running. «the last 1 seconds» is curl's
# own sentence for the bound it was given: .env's 1, not the default 20, whatever the load makes of the clock.
fresh; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
timeout 150 python3 -c 'import socket
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 0)); s.listen(16)
print(s.getsockname()[1], flush=True)
held = []
while True:
    held.append(s.accept()[0])' > "${T}/mute.port" 2>/dev/null & mute=$!
for _ in $(seq 1 300); do [ -s "${T}/mute.port" ] && break; sleep 0.1; done
mport="$(head -1 "${T}/mute.port" 2>/dev/null)"   # empty: the listener never started, and the case fails below
printf '#!/bin/sh\ncase "$1 $2 $3 $4" in\n  "remote mute git-accounts --json") echo '"'"'{"office": "mute", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9008}}'"'"' ;;\n  "remote peer git-accounts --json") echo '"'"'{"office": "peer", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9005}}'"'"' ;;\n  *) exit 2 ;;\nesac\n' \
  > "${T}/bin/dgo-mute"; chmod +x "${T}/bin/dgo-mute"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config "url.${T}/via.git.insteadOf" "http://git-accounts.peer:9005/git/gh/acc/o/r.git"
git -C "${O}" config "url.http://127.0.0.1:${mport:-9}/r.git.insteadOf" "http://git-accounts.mute:9008/git/gh/acc/o/r.git"
printf 'DGO_FOLLOW_VIA=mute,peer\nDGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\nDGO_FOLLOW_VIA_PROBE_S=1\n' >> "${O}/.env"
# (no proxy: a runner's http_proxy would answer for the silent door, and curl's sentence would never come)
t0="$(date +%s)"; env -u http_proxy -u HTTP_PROXY -u all_proxy -u ALL_PROXY DGO_FOLLOW_BBOX="${T}/bin/dgo-mute" \
  REPO_ROOT="${O}" timeout -k 5 120 bash "${HERE}/follow.sh" > "${T}/out" 2>&1
t1="$(date +%s)"; kill "${mute}" 2>/dev/null; wait "${mute}" 2>/dev/null
ok "via list: a door that accepts and never answers is passed over within the bound (.env's probe of 1 s), the next taken" \
   '[ -n "${mport}" ] && has "${g}" && [ "$(st LAST_VIA)" = peer ] && grep -q "mute.s git app, at its door :9008, does not answer (exit .*the last 1 seconds" "${T}/out" && [ $((t1 - t0)) -lt 110 ]'
# a probe bound with a leading 0 is octal to bash's arithmetic (`08` aborted the whole script): the default applies
fresh; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config "url.${T}/via.git.insteadOf" "http://git-accounts.peer:9005/git/gh/acc/o/r.git"
printf 'DGO_FOLLOW_VIA=peer\nDGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\n' >> "${O}/.env"
DGO_FOLLOW_VIA_PROBE_S=08 DGO_FOLLOW_BBOX="${T}/bin/dgo" follow
ok "via list: a probe bound of 08 is not a number to it — the default applies and the cycle takes" \
   'has "${g}" && [ "$(st LAST_VIA)" = peer ]'
# a door that ANSWERS the probe (its list of refs) and then goes silent on the pack — the MacBook's from 10:09Z on
# 2026-11-13 — fails the fetch within the cycle's transfer bound (its floor, 15 s, here) and the cycle is skipped,
# said; without the bound it waited out its 6 h (DGO-1876). The server answers info/refs from via.git and never the
# POST, and leaves a mark when the POST comes: the cut is proven the bound's (it waited for it), not any quick failure.
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; git clone -q --mirror "${T}/origin.git" "${T}/via.git"
timeout 150 python3 - "${T}/via.git" "${T}/half.post" > "${T}/half.port" 2>/dev/null <<'PY' &
import http.server, socketserver, subprocess, sys, time
repo, mark = sys.argv[1], sys.argv[2]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):          # the list of refs, as a smart-HTTP server gives it
        adv = subprocess.run(["git", "upload-pack", "--stateless-rpc", "--advertise-refs", repo], capture_output=True).stdout
        body = b"001e# service=git-upload-pack\n0000" + adv
        self.send_response(200)
        self.send_header("Content-Type", "application/x-git-upload-pack-advertisement")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_POST(self):         # …and the pack never comes; the mark says when it was asked for
        with open(mark, "w") as f: f.write(str(int(time.time())))
        time.sleep(140)
srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
print(srv.server_address[1], flush=True); srv.serve_forever()
PY
half=$!
for _ in $(seq 1 300); do [ -s "${T}/half.port" ] && break; sleep 0.1; done
hport="$(head -1 "${T}/half.port" 2>/dev/null)"   # empty: the server never started, and the case fails below
printf '#!/bin/sh\ncase "$1 $2 $3 $4" in\n  "remote half git-accounts --json") echo '"'"'{"office": "half", "app": {"alias": "git-accounts", "port": 8978}, "registry": {"link_port": 9009}}'"'"' ;;\n  *) exit 2 ;;\nesac\n' \
  > "${T}/bin/dgo-half"; chmod +x "${T}/bin/dgo-half"
git -C "${O}" remote set-url origin "${T}/nowhere.git"
git -C "${O}" config "url.http://127.0.0.1:${hport:-9}/r.git.insteadOf" "http://git-accounts.half:9009/git/gh/acc/o/r.git"
# a probe of 3 s: the info/refs answer (python, then git upload-pack) has room at the HP's load of 20–40, and three
# probes (9 s) are still under the floor, so the 15 s measured from the POST is the floor's
printf 'DGO_FOLLOW_VIA=half\nDGO_FOLLOW_VIA_PATH=/git/gh/acc/o/r.git\nDGO_FOLLOW_VIA_PROBE_S=3\n' >> "${O}/.env"
t0="$(date +%s)"; env -u http_proxy -u HTTP_PROXY -u all_proxy -u ALL_PROXY DGO_FOLLOW_BBOX="${T}/bin/dgo-half" \
  REPO_ROOT="${O}" timeout -k 5 120 bash "${HERE}/follow.sh" > "${T}/out" 2>&1
t1="$(date +%s)"; kill "${half}" 2>/dev/null; wait "${half}" 2>/dev/null
ok "via list: a door that answers the probe and goes silent on the pack — the fetch is cut within its bound, skipped, said" \
   '[ -n "${hport}" ] && [ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = skipped ] && grep -q "fetch of dgo-stable failed (through half)" <<<"$(st LAST_DETAIL)" && grep -q "through the git app of half" "${T}/out" && [ -s "${T}/half.post" ] && [ $((t1 - $(cat "${T}/half.post"))) -ge 14 ] && [ $((t1 - t0)) -lt 90 ]'
# …and the cycle's line says git's own verdict and the seconds the fetch took, so a pack that stopped on its way is told
# apart from a refusal in the checkout (DGO-2164: the Dell said «fetch … failed (through macbook)» alone for nine days)
ok "via list: the silent door's cut fetch — its line has the seconds it took and git's own error" \
   'grep -Eq "^fetch of dgo-stable failed \(through half\) after (1[4-9]|[2-8][0-9]) s: (error|fatal): " <<<"$(st LAST_DETAIL)"'

# ── health ─────────────────────────────────────────────────────────────────────────────────────────
# 6. a service turns unhealthy: rolled back, run again, never pushed, told once, not retried; a newer green is
fresh; h="$(head_of)"; g="$(stable code.txt two green)"
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.take"; cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "unhealthy: rolled back and run again" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/code.txt")" = one ] && [ "$(runs)" = "take rollback " ]'
ok "unhealthy: only the rollback runs as going back on purpose (the deploy ledger lets it)" '[ "$(tr "\n" " " < "${STUB}/allow")" = "take:0 rollback:1 " ]'
ok "unhealthy: the rollback is never refused for the disk (admitted), the take asked like any job" '[ "$(tr "\n" " " < "${STUB}/admitted")" = "take:unset rollback:1 " ]'
ok "unhealthy: the tree it runs gets the former names too, as one before cli-105e reads them (dgo_former_names)" '[ "$(tr "\n" " " < "${STUB}/former")" = "take:0:unset rollback:1:1 " ]'
ok "unhealthy: origin/o-dgo untouched" '[ "$(origin_of o-dgo)" = "${h}" ]'
ok "unhealthy: told once, with the service, healthy again" '[ "$(notices)" = 1 ] && grep -q "web running unhealthy" "${STUB}/notices" && grep -q "healthy again" "${STUB}/notices"'
ok "unhealthy: the log's line says it is whole again, as the notice does" 'grep -Eq "unhealthy, rolled back to [0-9a-f]+, healthy again$" <<<"$(st LAST_DETAIL)"'
DGO_FOLLOW_STALE_S=0 follow
ok "unhealthy: the same commit waits, no new run or notice, no stale alarm" '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "take rollback " ] && [ "$(notices)" = 1 ] && [ "$(st LAST_RESULT)" = waiting ]'
rm -f "${STUB}/health.take"; g2="$(stable code.txt three green)"; follow
ok "a newer green after a failure: taken, the row closed" 'has "${g2}" && grep -q "^info" <<<"$(tail -1 "${STUB}/notices")"'
ok "a take that closes the row: its «back to normal» says it, nothing more" '! grep -q "המשרד התעדכן" "${STUB}/notices" && grep -q "back to normal: dgo-stable [0-9a-f]* taken" <<<"$(tail -1 "${STUB}/notices")"'

# 7. a service vanishes (the merge removed or disabled it): rolled back
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; printf 'web running healthy\ninit done -\n' > "${STUB}/health.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "a vanished service: rolled back, named" '[ "$(head_of)" = "${h}" ] && grep -q "db gone" "${STUB}/notices"'
# …but one the take RETIRED (its compose key removed by the take, and gone from the compiled model) is a release
fresh; git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"
( cd "${T}/side" && sed -i '/^  db:$/,+1d' apps/x/docker-compose.yml && git commit -qam "stable: retire db" && git push -q origin dgo-stable )
g="$(git -C "${T}/side" rev-parse HEAD)"; echo "${g}" >> "${STUB}/green"
printf 'web running healthy\ninit done -\n' > "${STUB}/health.take"; printf 'printf "web\\\\ninit\\\\n" > "${STUB}/model"\n' > "${STUB}/do.take"; follow
ok "a retired service: taken" 'has "${g}" && took_told "${g}"'
# …while one that only dropped out of the model (the take did not remove it: a compiler or app.json gone wrong) is not
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; printf 'web running healthy\ninit done -\n' > "${STUB}/health.take"
printf 'printf "web\\\\ninit\\\\n" > "${STUB}/model"\n' > "${STUB}/do.take"; cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "dropped from the model by accident: rolled back" '[ "$(head_of)" = "${h}" ] && grep -q "db gone" "${STUB}/notices"'
# …a service that was good before only by leaning on one that was not (depends_on: the Dell's n8n sidecars beside an
# exited n8n, 2026-11-11) falls after the take: not the take's — taken, and its fall is not a rollback
fresh; g="$(stable code.txt two green)"
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside running healthy\nside2 running healthy\n' > "${STUB}/health"
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside exited -\nside2 exited -\n' > "${STUB}/health.take"
printf 'web\ndb\ninit\nbroker\nside\nside2\n' > "${STUB}/model"; printf 'side broker\nside2 side\n' > "${STUB}/deps"; follow
ok "a service good before only on a dead dependency (and one on IT): its fall is not the take's — taken" 'has "${g}" && took_told "${g}"'
ok "…and each spared fall is named in the cycle's log, with what it leaned on" \
   'grep -q "side exited - — not the take.s: it leaned on broker" "${T}/out" && grep -q "side2 exited - — not the take.s: it leaned on broker" "${T}/out"'
ok "…and in the follow's own log, the file every notice points at" 'grep -q "spared: side exited - — leaned on broker" "${O}/data/follow/log"'
# …but a dependency the take PUT RIGHT spares nothing: the dependent's fall is then the take's — rolled back
fresh; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside running healthy\n' > "${STUB}/health"
printf 'web running healthy\ndb running -\ninit done -\nbroker running healthy\nside exited -\n' > "${STUB}/health.take"
printf 'web\ndb\ninit\nbroker\nside\n' > "${STUB}/model"; printf 'side broker\n' > "${STUB}/deps"; cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "the dependency good after, the dependent fallen: rolled back" '[ "$(head_of)" = "${h}" ] && grep -q "side exited" "${STUB}/notices"'
# …and a leaning service that VANISHED is judged as ever (a dead dependency never makes one gone) — rolled back
fresh; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside running healthy\n' > "${STUB}/health"
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\n' > "${STUB}/health.take"
printf 'web\ndb\ninit\nbroker\nside\n' > "${STUB}/model"; printf 'side broker\n' > "${STUB}/deps"; cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "a leaning service that vanished: rolled back, named gone" '[ "$(head_of)" = "${h}" ] && grep -q "side gone" "${STUB}/notices"'
# …and after a rollback (for another service), the report of what is still down spares nothing: a leaning sidecar
# that is down is said, never «healthy again» over it
fresh; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside running healthy\n' > "${STUB}/health"
printf 'web running unhealthy\ndb running -\ninit done -\nbroker exited -\nside exited -\n' > "${STUB}/health.take"
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside exited -\n' > "${STUB}/health.rollback"
printf 'web\ndb\ninit\nbroker\nside\n' > "${STUB}/model"; printf 'side broker\n' > "${STUB}/deps"; follow
ok "rolled back for web: the report names the leaning sidecar still down, not «healthy again»" \
   '[ "$(head_of)" = "${h}" ] && grep -q "side exited" "${STUB}/notices" && ! grep -q "healthy again" "${STUB}/notices"'
ok "rolled back for web: the log's line names what is still down too" \
   'grep -q "rolled back to [0-9a-f]*; still not healthy: side exited" <<<"$(st LAST_DETAIL)" && ! grep -q "healthy again" <<<"$(st LAST_DETAIL)"'
# …while the very same fall with no broken dependency under it is the take's: rolled back
fresh; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside running healthy\n' > "${STUB}/health"
printf 'web running healthy\ndb running -\ninit done -\nbroker exited -\nside exited -\n' > "${STUB}/health.take"
printf 'web\ndb\ninit\nbroker\nside\n' > "${STUB}/model"; printf 'side web\n' > "${STUB}/deps"; cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "the same fall on a dependency that was good: rolled back, named" '[ "$(head_of)" = "${h}" ] && grep -q "side exited" "${STUB}/notices"'

fi
if in_part 4; then

# 7b. AN APP SWITCHED DURING THE TAKE is «switched», never «lost» (the king's decision, 2026-11-20). `dgo run` compiles
# the CHECKOUT's platform.state.yaml; DGO-2123's proof on vps1 switched image-store off in it while the take of 113
# ran, the take counted its two services as lost, and a good version was rolled back with a failure row for the owner.
# The owner's own switch on his console is the same act. App `s` (two services) is committed on the office branch; the
# checkout declares it on or off, uncommitted, as `dgo apps` and the console leave it; `do.take` switches it mid-take.
switched_app() {   # [on|off] — app s on the office branch; the checkout declares it so when asked (else: does not name it)
  mkdir -p "${O}/apps/s" && printf 'services:\n  s-web:\n    image: s\n  s-side:\n    image: t\n' > "${O}/apps/s/docker-compose.yml"
  git -C "${O}" add apps/s && git -C "${O}" commit -qm "app s" && git -C "${O}" push -q origin o-dgo
  # the two states as `dgo apps enable|disable` writes them: OFF is said in so many words. `zz`, off too and sorting
  # after s, is an app the catalog no longer knows (retired): its unknown answer must never silence s's (third reading)
  printf 'apps:\n  a: { state: enabled }\n  e: { enabled: false }\n  s: { state: disabled, by: cli }\n  zz: { state: disabled }\n\nremote:\n  fetched: 1\n' > "${STUB}/state.off"
  printf 'apps:\n  a: { state: enabled }\n  e: { enabled: false }\n  s: { state: enabled, by: cli }\n  zz: { state: disabled }\n\nremote:\n  fetched: 1\n' > "${STUB}/state.on"
  printf 's-web\ns-side\n' > "${STUB}/appsvc.s"   # what the compiler says app s declares
  case "${1:-}" in on|off) cp "${STUB}/state.$1" "${O}/platform.state.yaml" ;; esac
  return 0
}
fresh; switched_app on; g="$(stable code.txt two green)"
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\ns-web\ns-side\n' > "${STUB}/model"
printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health.take"
printf 'cp "${STUB}/state.off" "${REPO_ROOT}/platform.state.yaml"; printf "web\\\\ndb\\\\ninit\\\\n" > "${STUB}/model"\n' > "${STUB}/do.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "an app switched OFF during the take: taken, nothing rolled back" 'has "${g}" && [ "$(runs)" = "take " ] && took_told "${g}"'
ok "…the take's line names the switch" 'grep -q "took dgo-stable .*, healthy, pushed; switched during the take: s off$" "${O}/data/follow/log"'
ok "…and each of its services is spared by name in the follow's log" \
   'grep -q "spared: s-web — its app s is declared off, and the compiled model no longer declares it" "${O}/data/follow/log" && grep -q "spared: s-side — its app s is declared off" "${O}/data/follow/log"'
# …switched ON during the take: its services were in no baseline and nothing of theirs is lost — taken, and said
fresh; switched_app; g="$(stable code.txt two green)"
printf 'web running healthy\ndb running -\ninit done -\ns-web running unhealthy\ns-side running -\n' > "${STUB}/health.take"
printf 'cp "${STUB}/state.on" "${REPO_ROOT}/platform.state.yaml"; printf "web\\\\ndb\\\\ninit\\\\ns-web\\\\ns-side\\\\n" > "${STUB}/model"\n' > "${STUB}/do.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "an app switched ON during the take: taken, nothing rolled back, the switch in its line" \
   'has "${g}" && [ "$(runs)" = "take " ] && grep -q "healthy, pushed; switched during the take: s on$" "${O}/data/follow/log"'
# …a switch spares its OWN services only: another service lost in the same take still rolls it back, named alone
fresh; switched_app on; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\ns-web\ns-side\n' > "${STUB}/model"
printf 'web running healthy\ninit done -\n' > "${STUB}/health.take"
printf 'cp "${STUB}/state.off" "${REPO_ROOT}/platform.state.yaml"; printf "web\\\\ndb\\\\ninit\\\\n" > "${STUB}/model"\n' > "${STUB}/do.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "switched off AND another service lost: rolled back for db alone, the switch said" \
   '[ "$(head_of)" = "${h}" ] && grep -q "db gone; switched during the take: s off" "${STUB}/notices" && ! grep -q "s-web" "${STUB}/notices"'
# …switched off but STILL in the compiled model (a provider another enabled app requires runs on: resolve()), and
# broken by the take: judged as ever — rolled back, named (the second reader: spare by what runs, not by what is declared)
fresh; switched_app on; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\ns-web\ns-side\n' > "${STUB}/model"
printf 'web running healthy\ndb running -\ninit done -\ns-web running unhealthy\ns-side running -\n' > "${STUB}/health.take"
printf 'cp "${STUB}/state.off" "${REPO_ROOT}/platform.state.yaml"\n' > "${STUB}/do.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "switched off but still compiled in, and broken: rolled back, named — no spare" \
   '[ "$(head_of)" = "${h}" ] && grep -q "s-web running unhealthy" "${STUB}/notices"'
# …switched off just BEFORE the take, its containers still being stopped when the baseline is read (`dgo apps disable`
# writes the state and renders, then stops them one by one: the second reader's window): off by the owner's word, so
# its services are spared and the take kept — and nothing was switched WHILE it ran, so its line names no switch
fresh; switched_app off; g="$(stable code.txt two green)"
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\n' > "${STUB}/model"; printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "switched off just before the take, its containers still stopping at the baseline: taken, spared by name" \
   'has "${g}" && [ "$(runs)" = "take " ] && grep -q "spared: s-web — its app s is declared off" "${O}/data/follow/log" && ! grep -q "switched during the take" "${O}/data/follow/log"'
# …but an app the state named off ALL ALONG, still compiled in when the take began (a provider another enabled app
# requires runs on: resolve()), that the take's OWN change drops from the model: the take's, never the owner's — rolled
# back, named (the third reading)
fresh; switched_app off; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\ns-web\ns-side\n' > "${STUB}/model"; printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health.take"
printf 'printf "web\\\\ndb\\\\ninit\\\\n" > "${STUB}/model"\n' > "${STUB}/do.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "off all along, still compiled in at the start, dropped by the take itself: rolled back, named — no spare" \
   '[ "$(head_of)" = "${h}" ] && grep -q "s-web gone" "${STUB}/notices" && ! grep -q "spared: s-web" "${O}/data/follow/log"'
# …and an app the state does not NAME is never «off» (a base app runs by default): out of the model before the take and
# gone after, it is lost as ever — rolled back, named
fresh; switched_app; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\n' > "${STUB}/model"; printf 'web running healthy\ndb running -\ninit done -\n' > "${STUB}/health.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "an app the state does not name, gone with the model: rolled back, named — never «off»" \
   '[ "$(head_of)" = "${h}" ] && grep -q "s-web gone" "${STUB}/notices" && ! grep -q "spared: s-web" "${O}/data/follow/log"'
# …and an app NOT switched has no spare: its own service gone is lost as ever — rolled back, named
fresh; switched_app on; h="$(head_of)"; stable code.txt two green >/dev/null
printf 'web running healthy\ndb running -\ninit done -\ns-web running healthy\ns-side running -\n' > "${STUB}/health"
printf 'web\ndb\ninit\ns-web\ns-side\n' > "${STUB}/model"
printf 'web running healthy\ndb running -\ninit done -\ns-side running -\n' > "${STUB}/health.take"
cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "an app left on, its service gone: rolled back, named — no switch, no spare" \
   '[ "$(head_of)" = "${h}" ] && grep -q "s-web gone" "${STUB}/notices" && ! grep -q "switched during the take" "${O}/data/follow/log"'

# 8. the services cannot be read after the take (dc broken by the merge): rolled back, never called healthy
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; printf 'touch "${STUB}/health.unreadable"\n' > "${STUB}/do.take"
printf 'rm -f "${STUB}/health.unreadable"\n' > "${STUB}/do.rollback"; follow
ok "unreadable services: rolled back" '[ "$(head_of)" = "${h}" ] && [ "$(origin_of o-dgo)" = "${h}" ] && grep -q "cannot be read" "${STUB}/notices"'

# …and zero services BEFORE (a compile that resolved nothing, gate G7's shape) is no baseline: nothing is taken
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; : > "${STUB}/health"; follow
ok "zero services before: not taken, no run" '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && [ "$(st LAST_RESULT)" = skipped ]'

# 9. dgo run itself fails: rolled back the same way
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; echo 1 > "${STUB}/rc.take"; follow
ok "dgo run exit 1: rolled back and told" '[ "$(head_of)" = "${h}" ] && grep -q "dgo run exited 1" "${STUB}/notices"'

# ── the office's own work ──────────────────────────────────────────────────────────────────────────
# 10. an uncommitted change in a file the target changes: nothing merged, the change intact, told once over two cycles
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; printf 'mine\n' > "${O}/code.txt"; follow; follow
ok "local change: not merged, kept, told once" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/code.txt")" = mine ] && [ "$(runs)" = "" ] && [ "$(notices)" = 1 ] && grep -q code.txt "${STUB}/notices"'
# …a change in a file the target does not touch is no obstacle, and stays uncommitted
fresh; g="$(stable code.txt two green)"; printf 'mine\n' > "${O}/other.txt"; follow
ok "unrelated local change: taken, still uncommitted" 'has "${g}" && [ "$(cat "${O}/other.txt")" = mine ] && [ -n "$(git -C "${O}" diff --name-only HEAD -- other.txt)" ]'

# 11. the target renames a file that is modified here: refused (renames count as both paths)
fresh; h="$(head_of)"
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side && git mv other.txt other2.txt && git commit -qm "stable: rename" && git push -q origin dgo-stable )
git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"; printf 'mine\n' > "${O}/other.txt"; follow
ok "renamed under a local change: not merged, kept" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/other.txt")" = mine ] && grep -q other.txt "${STUB}/notices"'

# 12. staged changes: refused, not blamed on the target; taken once unstaged
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; printf 'z\n' > "${O}/staged.txt"; git -C "${O}" add staged.txt; follow
ok "staged changes: not merged, not a failed target" '[ "$(head_of)" = "${h}" ] && [ -z "$(st FAILED_TARGET)" ] && grep -q staged "${STUB}/notices"'
git -C "${O}" reset -q staged.txt; follow
ok "staged changes: taken once unstaged" 'has "${g}"'

# 12w. THE WRITER (C2): a fresh staged change is a writer at work, its commit most often minutes away, and the take waits
#      for it instead of losing its half hour. Committed during the wait: the take goes on, the writer's commit under it,
#      nothing told, the wait said once in the log. Still staged once the wait is over (declared in .env, with a
#      comment): refused, told and blocked as before. A dry run never waits.
fresh; g="$(stable code.txt two green)"; printf 'z\n' > "${O}/staged.txt"; git -C "${O}" add staged.txt
DGO_FOLLOW_WRITER_WAIT_S=60 follow & fp=$!
for _ in $(seq 1 150); do grep -q "waiting up to 60s for the writer" "${O}/data/follow/log" 2>/dev/null && break; sleep 0.2; done
# …the cycle reads the index every second: a commit that meets its index.lock tries again
for _ in 1 2 3 4 5; do git -C "${O}" commit -qm "a session's own commit" 2>/dev/null && break; sleep 0.3; done
c="$(head_of)"; wait "${fp}"
ok "a writer commits during the wait: the take goes on, its commit under it, nothing told, the wait said once" \
   'has "${g}" && has "${c}" && [ "$(git -C "${O}" log -1 --format=%s "${c}")" = "a session'"'"'s own commit" ] && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ] && ! grep -q "שינויים מוכנים לקומיט" "${STUB}/notices" && [ "$(grep -c "for the writer" "${O}/data/follow/log")" = 1 ] && grep -q "committed or gone after [0-9]*s — the take goes on" "${T}/out"'
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; printf 'z\n' > "${O}/staged.txt"; git -C "${O}" add staged.txt
printf 'DGO_FOLLOW_WRITER_WAIT_S=3   # seconds\n' >> "${O}/.env"; t0="$(date +%s)"; DGO_FOLLOW_WRITER_WAIT_S= follow; t1="$(date +%s)"
ok "still staged after the wait (3 s, from .env): refused as before — told, blocked, nothing merged, not a failed target" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = blocked ] && [ "$(st LAST_DETAIL)" = "staged changes in the checkout" ] && [ -z "$(st FAILED_TARGET)" ] && grep -q "שינויים מוכנים לקומיט" "${STUB}/notices" && [ "$(grep -c "waiting up to 3s for the writer" "${O}/data/follow/log")" = 1 ] && [ $((t1 - t0)) -ge 3 ] && [ "$(runs)" = "" ]'
fresh; g="$(stable code.txt two green)"; printf 'z\n' > "${O}/staged.txt"; git -C "${O}" add staged.txt
t0="$(date +%s)"; DGO_FOLLOW_WRITER_WAIT_S=60 follow --dry-run; t1="$(date +%s)"
ok "…a dry run does not wait: it says it would, and writes nothing" \
   '[ $((t1 - t0)) -lt 30 ] && grep -q "would first wait up to 60s for their writer" "${T}/out" && [ ! -e "${O}/data/follow/state" ] && ! has "${g}"'
fresh; g="$(stable code.txt two green)"; DGO_FOLLOW_WRITER_WAIT_S=08 follow
ok "…a writer wait that is no 1–99999 s: said, the default applies; nothing staged, so taken at once" \
   'has "${g}" && grep -q "DGO_FOLLOW_WRITER_WAIT_S=08 is not 1–99999 seconds — the default applies" "${T}/out"'

# 12s. STALE GIT LOCKS (C2): git never clears a dead writer's lock — 17 h of «in flight» on 11-18/19, and 19 minutes of
#      no commits on the HP on 11-28 behind HEAD.lock and logs/HEAD.lock left by a killed gc. One older than
#      DGO_FOLLOW_STALE_LOCK_S (3600) is removed, said in the log with its age, and the cycle goes on; a fresh one is a
#      writer at work: kept, «in flight» as before. MERGE_HEAD is a state, never a lock: kept however old. A dry run
#      only says it.
aged() { touch -d "@$(( $(date +%s) - 7200 ))" "$@"; }
fresh; g="$(stable code.txt two green)"; gd="${O}/.git"; mkdir -p "${gd}/logs" "${gd}/refs/heads"
: > "${gd}/index.lock"; : > "${gd}/HEAD.lock"; : > "${gd}/logs/HEAD.lock"; : > "${gd}/refs/heads/o-dgo.lock"
aged "${gd}/index.lock" "${gd}/HEAD.lock" "${gd}/logs/HEAD.lock" "${gd}/refs/heads/o-dgo.lock"; follow
ok "stale git locks (2 h old): each removed, said in the log with its age, and the cycle goes on — taken" \
   '[ ! -e "${gd}/index.lock" ] && [ ! -e "${gd}/HEAD.lock" ] && [ ! -e "${gd}/logs/HEAD.lock" ] && [ ! -e "${gd}/refs/heads/o-dgo.lock" ] && has "${g}" && [ "$(grep -c "removed a stale git lock: .*, 120 min old" "${O}/data/follow/log")" = 4 ] && grep -q "removed a stale git lock: .*\.git/index.lock, 120 min old" "${O}/data/follow/log"'
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; : > "${O}/.git/index.lock"; follow
ok "…a fresh index.lock: kept, the cycle skipped «in flight» as before" \
   '[ -e "${O}/.git/index.lock" ] && [ "$(head_of)" = "${h}" ] && grep -q "in flight" <<<"$(st LAST_DETAIL)" && ! grep -q "stale git lock" "${O}/data/follow/log"'
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; git -C "${O}" rev-parse HEAD > "${O}/.git/MERGE_HEAD"; aged "${O}/.git/MERGE_HEAD"; follow
ok "…an old MERGE_HEAD is a state, not a lock: kept, skipped «in flight»" \
   '[ -e "${O}/.git/MERGE_HEAD" ] && [ "$(head_of)" = "${h}" ] && grep -q "in flight" <<<"$(st LAST_DETAIL)"'
fresh; g="$(stable code.txt two green)"; : > "${O}/.git/index.lock"; aged "${O}/.git/index.lock"; follow --dry-run
ok "…a dry run only says it would remove a stale lock" \
   '[ -e "${O}/.git/index.lock" ] && grep -q "would remove a stale git lock: .*\.git/index.lock, 120 min old" "${T}/out" && [ ! -e "${O}/data/follow/state" ]'
fresh; : > "${O}/.git/index.lock"; aged "${O}/.git/index.lock"; printf 'DGO_FOLLOW_STALE_LOCK_S=86400  # a day\n' >> "${O}/.env"; follow
ok "…the age is declared in .env (a day, with a comment): a 2 h lock is kept" '[ -e "${O}/.git/index.lock" ] && grep -q "in flight" <<<"$(st LAST_DETAIL)"'
rm -f "${O}/.git/index.lock"

# 12a. LEFT WORK (DGO-1782: the HP stopped updating itself on 11-04, behind files staged on 11-03 and changed by sessions
# that died). A file untouched for DGO_FOLLOW_KEEP_AFTER is left work; a recent one is still refused (10, 12).
# (old <path>, the two-hour touch, is the helper region's: cases in both halves age a file)
# …staged, and the target does not touch it: unstaged, its text stays, taken
fresh; g="$(stable code.txt two green)"; printf 'z\n' > "${O}/staged.txt"; git -C "${O}" add staged.txt; old staged.txt
DGO_FOLLOW_KEEP_AFTER=3600 follow
ok "left staged work: unstaged, its text kept, taken" 'has "${g}" && [ "$(cat "${O}/staged.txt")" = z ] && git -C "${O}" diff --cached --quiet && ! git -C "${O}" log --format=%s | grep -q "work left"'
# …changed in a file the target changes too, merging cleanly: kept in a commit of its own, taken, both changes there, told
fresh; stable lines.txt "$(printf 'a\nb\nc')" green >/dev/null; follow
g="$(stable lines.txt "$(printf 'A\nb\nc')" green)"; printf 'a\nb\nC\n' > "${O}/lines.txt"; old lines.txt
DGO_FOLLOW_KEEP_AFTER=3600 follow
ok "left work in a file the target changes: kept in a commit, taken, both changes in" 'has "${g}" && [ "$(tr "\n" " " < "${O}/lines.txt")" = "A b C " ] && git -C "${O}" log --format=%s | grep -q "work left uncommitted on test" && [ -z "$(git -C "${O}" diff --name-only HEAD)" ]'
ok "…and the owner told where it was kept" 'grep -q "שמרתי עבודה שנשארה לא מקומטת" "${STUB}/notices" && grep -q "kept:test:" "${STUB}/notices"'
ok "…and the kept commit reached the office branch with the take" '[ "$(origin_of o-dgo)" = "$(head_of)" ] && git -C "${T}/origin.git" log --format=%s o-dgo | grep -q "work left uncommitted"'
# …conflicting with the target: kept, the take refused as any conflict, the work intact in the commit, told
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; printf 'mine\n' > "${O}/code.txt"; old code.txt
DGO_FOLLOW_KEEP_AFTER=3600 follow
ok "left work that conflicts: kept in a commit, not merged, a failed target, told" '! has "${g}" && [ "$(git -C "${O}" show HEAD:code.txt)" = mine ] && [ "$(cat "${O}/code.txt")" = mine ] && [ "$(st FAILED_TARGET)" = "${g}" ] && [ ! -e "$(git -C "${O}" rev-parse --absolute-git-dir)/MERGE_HEAD" ]'
# …a recent change whose text the target already holds (carried by content): not a session's work — kept and taken
fresh; g="$(stable code.txt two green)"; printf 'two\n' > "${O}/code.txt"
DGO_FOLLOW_KEEP_AFTER=3600 follow
ok "a recent change the target already carries: kept, taken" 'has "${g}" && [ "$(cat "${O}/code.txt")" = two ] && [ -z "$(git -C "${O}" diff --name-only HEAD)" ]'
# …a recent change holding an EARLIER text of the target is not carried: refused, as a session's work (second reader)
fresh; stable code.txt v1 green >/dev/null; follow; g="$(stable code.txt v2 green)"; printf 'one\n' > "${O}/code.txt"; h="$(head_of)"
DGO_FOLLOW_KEEP_AFTER=3600 follow
ok "a recent change holding an earlier text of the target: refused, not kept" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/code.txt")" = one ] && ! git -C "${O}" log --format=%s | grep -q "work left"'
# …a file a session staged while the take waited stays out of the kept commit, and stays staged
fresh; g="$(stable code.txt two green)"; printf 'mine\n' > "${O}/code.txt"; old code.txt
printf '#!/bin/sh\nprintf "late\\n" > "%s/late.txt"; git -C "%s" add late.txt; exec "%s" "$@"\n' "${O}" "${O}" "${T}/bin/health" > "${T}/bin/health-late"
chmod +x "${T}/bin/health-late"
DGO_FOLLOW_KEEP_AFTER=3600 DGO_FOLLOW_HEALTH_CMD="${T}/bin/health-late" follow
ok "something staged during the wait is not in the kept commit" 'k="$(git -C "${O}" log --format=%H --grep="work left" -n 1)" && [ -n "${k}" ] && ! git -C "${O}" show --name-only --format= "${k}" | grep -q late.txt'
# …a deleted file is a session's call: refused, not kept
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; rm -f "${O}/code.txt"
DGO_FOLLOW_KEEP_AFTER=0 follow
ok "a deleted file the target changes: refused, not kept" '[ "$(head_of)" = "${h}" ] && [ ! -e "${O}/code.txt" ] && grep -q "code.txt" "${STUB}/notices"'
# …a dry run says what it would keep, and keeps nothing
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; printf 'mine\n' > "${O}/code.txt"; old code.txt
DGO_FOLLOW_KEEP_AFTER=3600 follow --dry-run
ok "dry run: says it would keep, keeps nothing" '[ "$(head_of)" = "${h}" ] && grep -q "would keep left work" "${T}/out" && [ -n "$(git -C "${O}" diff --name-only HEAD)" ]'

# 13. a file the target adds is already here (an ignored file the office keeps): refused, the file intact
fresh; h="$(head_of)"; stable keep.local tracked green >/dev/null; printf 'office data\n' > "${O}/keep.local"; follow
ok "an existing file where the target adds one: kept, not merged" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/keep.local")" = "office data" ] && [ -z "$(st FAILED_TARGET)" ]'
# …an untracked file holding the VERY bytes the target adds (an app copied in by hand before the line carried it — the
# Dell, 2026-11-12, DGO-1838): kept as left work, taken, the file as it was
fresh; g="$(stable new-app.json new green)"; printf 'new\n' > "${O}/new-app.json"
follow
ok "an untracked file with the very bytes the target adds: kept, taken" 'has "${g}" && [ "$(cat "${O}/new-app.json")" = new ] && [ "$(git -C "${O}" log --format=%s | grep -c "work left uncommitted on test")" -ge 1 ] && [ -z "$(git -C "${O}" status --porcelain -- new-app.json)" ]'
# …the same path with OTHER bytes is someone's work: refused, the file intact
fresh; h="$(head_of)"; stable new-app.json new green >/dev/null; printf 'mine\n' > "${O}/new-app.json"
follow
ok "an untracked file with other bytes where the target adds one: refused, intact" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/new-app.json")" = mine ] && [ "$(st LAST_RESULT)" = blocked ]'
# …the mode counts as git stages it: the target's executable tool.sh here as a plain file is refused, as +x is taken
exec_target() {   # a green commit on dgo-stable adding an EXECUTABLE tool.sh; prints its sha
  [ -d "${T}/side" ] || git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"
  ( cd "${T}/side" && git pull -q origin dgo-stable && printf 'run\n' > tool.sh && chmod +x tool.sh && git add tool.sh \
    && git commit -qm "stable: tool.sh" && git push -q origin dgo-stable )
  git -C "${T}/side" rev-parse HEAD | tee -a "${STUB}/green"
}
fresh; h="$(head_of)"; exec_target >/dev/null; printf 'run\n' > "${O}/tool.sh"; chmod 644 "${O}/tool.sh"
follow
ok "the target's executable as a plain file here: refused (git would stage 100644)" '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = blocked ]'
fresh; g="$(exec_target)"; printf 'run\n' > "${O}/tool.sh"; chmod 755 "${O}/tool.sh"
follow
ok "…and executable here too: kept, taken" 'has "${g}" && [ -x "${O}/tool.sh" ] && [ -z "$(git -C "${O}" status --porcelain -- tool.sh)" ]'
# …an IGNORED file with the very bytes is still the office's own (case 13's kind): refused
fresh; h="$(head_of)"; [ -d "${T}/side" ] || git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"
( cd "${T}/side" && git pull -q origin dgo-stable && printf 'tracked\n' > same.local && git add -f same.local \
  && git commit -qm "stable: same.local" && git push -q origin dgo-stable ) && git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"
printf 'tracked\n' > "${O}/same.local"; follow
ok "an ignored file with the very bytes the target adds: refused, intact" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/same.local")" = tracked ] && [ "$(st LAST_RESULT)" = blocked ]'
# …but a file the office already TRACKS (a cherry-pick of the same commit) is no obstacle
fresh; g="$(stable added.txt same green)"
( cd "${O}" && git fetch -q origin dgo-stable && git cherry-pick -x "${g}" >/dev/null && git push -q origin o-dgo ); follow
ok "a file already tracked through a cherry-pick: taken" 'has "${g}" && took_told "${g}"'

# ── the office's own state ──────────────────────────────────────────────────────────────────────────
# 14. the office's own platform.state.yaml, which dgo-stable also changes: committed first, both kept
fresh; sed -i 's/fetched: 1/fetched: 2/' "${O}/platform.state.yaml"
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side \
  && sed -i 's/  a: { state: enabled }/  a: { state: enabled }\n  b: { state: disabled }/' platform.state.yaml \
  && git commit -qam "stable: app b, off" && git push -q origin dgo-stable )
git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"; follow
ok "platform state: dgo-stable's line and the office's own both kept" 'grep -q "b: { state: disabled }" "${O}/platform.state.yaml" && grep -q "fetched: 2" "${O}/platform.state.yaml"'
ok "platform state: committed on o-dgo, nothing left uncommitted" '[ -z "$(git -C "${O}" diff --name-only HEAD)" ] && grep -q "own platform state" <<<"$(git -C "${O}" log --format=%s)"'

# 14a. an office of the public line keeps platform.state.yaml as its own file, ignored and never tracked (the public
#      copy tracks only platform.state.default.yaml): the apps it declares are read from the checkout, and a green
#      commit is taken. Read from git, every cycle there said «skipped … cannot be read» and no such office ever took a
#      release (Examplek, 2026-11-20, DGO-2126).
public_office() {   # fresh, but on the public line: platform.state.yaml ignored and never tracked, the office's own copy
  fresh
  rm -rf "${T}/origin.git" "${O}"; git init -q --bare "${T}/origin.git"
  ( cd "${T}/seed" && git rm -q --cached platform.state.yaml && printf '/platform.state.yaml\n' >> .gitignore \
    && git add .gitignore && git commit -q --amend -m base && git branch -f dgo-stable && git branch -f o-dgo \
    && git push -q "${T}/origin.git" dgo-stable o-dgo )
  git clone -q -b o-dgo "${T}/origin.git" "${O}" && cp "${T}/seed/platform.state.yaml" "${O}/platform.state.yaml"
  printf 'DEPLOYMENT_NAME=t\nDGO_OFFICE_ID=test\nDGO_BRANCH=o-dgo\nDGO_FOLLOW=dgo-stable\n' > "${O}/.env"
}
public_office; g="$(stable code.txt two green)"; follow
ok "the public line: the office's own untracked state is read, and a green commit is taken" 'has "${g}" && took_told "${g}" && [ "$(st LAST_RESULT)" = took ]'
ok "…its state file stays the office's own: untracked, unchanged" '[ -z "$(git -C "${O}" ls-files platform.state.yaml)" ] && grep -q "fetched: 1" "${O}/platform.state.yaml"'
# 14b. …in a client office's own shape (5a): it follows its own branch and may not push — origin's new commit is taken
public_office; sed -i 's/^DGO_FOLLOW=.*/DGO_FOLLOW=o-dgo/' "${O}/.env"; git -C "${O}" remote set-url --push origin "${T}/no-right.git"
git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && printf 'v\n' > version.txt && git add version.txt && git commit -qm "version one" && git push -q origin o-dgo ); p="$(git -C "${T}/peer" rev-parse HEAD)"
follow
ok "the public line, its own branch: origin's new commit taken, with one run, nothing to push" '[ "$(head_of)" = "${p}" ] && [ "$(runs)" = "take " ] && [ "$(st LAST_RESULT)" = took ] && [ -z "$(st PUSH_PENDING)" ]'
# 14c. …and with no state file at all, nothing is taken and nothing runs: a read that fails is never «no apps declared»
public_office; rm "${O}/platform.state.yaml"; h="$(head_of)"; g="$(stable code.txt two green)"; follow
ok "the public line, no state file: nothing taken, nothing ran, the target not blamed" '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = skipped ] && [ -z "$(st FAILED_TARGET)" ] && [ -z "$(runs)" ]'

# 14d. a CONFLICT in platform.state.yaml (the king, 2026-11-20): the office's branch and dgo-stable changed the same
#      line. vps1's cycle stopped there on batch 91 until a take by hand kept the office's own, whole (ee8a0239f); so
#      does the follow now — and none of the target's other lines comes in through the conflict (another office's
#      binding, peers or instances: the second reader of a three-way merge)
fresh; ( cd "${O}" && sed -i 's/fetched: 1/fetched: 2/' platform.state.yaml && git commit -qam "office: fetched 2" && git push -q origin o-dgo )
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side \
  && sed -i 's/fetched: 1/fetched: 3/' platform.state.yaml && sed -i '1i # a note of the line' platform.state.yaml \
  && git commit -qam "stable: fetched 3, a note" && git push -q origin dgo-stable )
g="$(git -C "${T}/side" rev-parse HEAD)"; echo "${g}" >> "${STUB}/green"; follow
ok "platform state conflict: taken, the office's own file kept whole" 'has "${g}" && grep -q "fetched: 2" "${O}/platform.state.yaml" && ! grep -q "a note of the line" "${O}/platform.state.yaml" && ! grep -q "<<<<<<<" "${O}/platform.state.yaml" && [ "$(st LAST_RESULT)" = took ]'
ok "…said in the merge's own commit" 'grep -q "platform.state.yaml conflicted, this office.s own kept" <<<"$(git -C "${O}" log --format=%s)"'
# 14e. …and a change of the target's that would enable an app here does not come in through the conflict either: taken,
#      with this office's apps as they were (without a conflict, case 15 refuses such a take and tells it)
fresh; ( cd "${O}" && sed -i 's/fetched: 1/fetched: 2/' platform.state.yaml && git commit -qam "office: fetched 2" && git push -q origin o-dgo ); h="$(head_of)"
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side \
  && sed -i 's/fetched: 1/fetched: 3/' platform.state.yaml \
  && sed -i 's/  a: { state: enabled }/  a: { state: enabled }\n  c: { state: enabled }/' platform.state.yaml \
  && git commit -qam "stable: fetched 3, app c on" && git push -q origin dgo-stable )
g="$(git -C "${T}/side" rev-parse HEAD)"; echo "${g}" >> "${STUB}/green"; follow
ok "platform state conflict, the line enabling an app: taken, c not enabled here" 'has "${g}" && [ "$(st LAST_RESULT)" = took ] && ! grep -q "  c: { state: enabled }" "${O}/platform.state.yaml" && grep -q "fetched: 2" "${O}/platform.state.yaml"'
# 14f. …and a platform.state.yaml conflict beside one in the office's own code still stops the take
fresh; ( cd "${O}" && sed -i 's/fetched: 1/fetched: 2/' platform.state.yaml && printf 'office\n' > code.txt \
  && git commit -qam "office: state and code" && git push -q origin o-dgo ); h="$(head_of)"
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side \
  && sed -i 's/fetched: 1/fetched: 3/' platform.state.yaml && printf 'stable\n' > code.txt \
  && git commit -qam "stable: state and code" && git push -q origin dgo-stable )
git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"; follow
ok "platform state and the office's code both conflict: aborted, unchanged, the code told" '[ "$(head_of)" = "${h}" ] && [ ! -e "${O}/.git/MERGE_HEAD" ] && [ -z "$(git -C "${O}" diff --name-only HEAD)" ] && grep -q code.txt "${STUB}/notices"'

# 14g. THE LINE STOPS TRACKING platform.state.yaml (C18, v040-919): its commit removes the file from the index, and
#      .gitignore names it, as the line's does. Every office still tracks it, and each keeps its own file, byte for
#      byte, out of its index: (a) unmodified here, git deleted it; (b) modified here, the modify/delete conflict tracked
#      it again (keep_own_state's `git add`); (c) missing here, its deletion was committed first. Real git throughout.
untrack_line() {   # path… — a green commit on dgo-stable that stops tracking the paths (git rm --cached), .gitignore
  # naming platform.state.yaml as the line's does; prints its sha
  [ -d "${T}/side" ] || git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"
  ( cd "${T}/side" && git pull -q origin dgo-stable && git rm -q --cached -- "$@" \
    && { grep -qx /platform.state.yaml .gitignore || printf '/platform.state.yaml\n' >> .gitignore; } \
    && git add .gitignore && git commit -qm "stable: $* leave git" && git push -q origin dgo-stable )
  git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"
  git -C "${T}/side" rev-parse HEAD
}
untracked_here() { [ -z "$(git -C "${O}" ls-files -- "$1")" ] && ! git -C "${O}" cat-file -e "HEAD:$1" 2>/dev/null; }
# (a) unmodified here
fresh; touch -d '2026-01-02 03:04:05' "${O}/platform.state.yaml"; cp -p "${O}/platform.state.yaml" "${T}/own"
printf 'cp "${REPO_ROOT}/platform.state.yaml" "${STUB}/state-at-run"\n' > "${STUB}/do.take"
g="$(untrack_line platform.state.yaml)"; follow
ok "the line untracks the state, unmodified here: taken, one run, the office's file kept byte for byte, its time too" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ "$(runs)" = "take " ] && cmp -s "${T}/own" "${O}/platform.state.yaml" && [ "$(stat -c %Y "${O}/platform.state.yaml")" = "$(stat -c %Y "${T}/own")" ]'
ok "…out of the office's index, its pushed branch tracks it no more, nothing left over" \
   'untracked_here platform.state.yaml && [ "$(origin_of o-dgo)" = "$(head_of)" ] && ! git -C "${T}/origin.git" cat-file -e o-dgo:platform.state.yaml 2>/dev/null && [ -z "$(git -C "${O}" status --porcelain)" ] && [ -z "$(ls -A "${O}/data/follow" | grep "^kept\.")" ]'
ok "…there when the take's render ran, and said in the log" 'cmp -s "${T}/own" "${STUB}/state-at-run" && grep -q "kept, untracked: platform.state.yaml" "${O}/data/follow/log"'
# (b) modified here: committed on the office's branch, and changed again since (the console's write)
fresh; ( cd "${O}" && sed -i 's/fetched: 1/fetched: 2/' platform.state.yaml && git commit -qam "office: fetched 2" && git push -q origin o-dgo )
sed -i 's/fetched: 2/fetched: 5/' "${O}/platform.state.yaml"; cp -p "${O}/platform.state.yaml" "${T}/own"
g="$(untrack_line platform.state.yaml)"; follow
ok "…modified here (the modify/delete conflict): taken, one run, the office's own file kept byte for byte" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ "$(runs)" = "take " ] && cmp -s "${T}/own" "${O}/platform.state.yaml"'
ok "…and never tracked again: out of the index and of the merge, said in its commit, no warning row" \
   'untracked_here platform.state.yaml && [ -z "$(git -C "${O}" status --porcelain)" ] && grep -q "no longer tracked, this office.s own copies kept untracked: platform.state.yaml" <<<"$(git -C "${O}" log -1 --format=%s)" && took_told "${g}"'
# (c) missing here (tracked, gone from disk)
fresh; git -C "${O}" show HEAD:platform.state.yaml > "${T}/own"; rm "${O}/platform.state.yaml"
g="$(untrack_line platform.state.yaml)"; follow
ok "…missing here: taken, HEAD's copy put back (ensure_state's own rule), out of the index, its deletion never committed" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ "$(runs)" = "take " ] && cmp -s "${T}/own" "${O}/platform.state.yaml" && untracked_here platform.state.yaml && ! grep -q "own platform state" <<<"$(git -C "${O}" log --format=%s)"'
# …and an office with no copy anywhere (its branch removed the file too): the line's rule (14c) — nothing taken, nothing
#    ran, none made up. Its own `dgo run` makes one (ensure_state: the default on a first run).
fresh; ( cd "${O}" && git rm -q platform.state.yaml && git commit -qm "office: no state" && git push -q origin o-dgo ); h="$(head_of)"
g="$(untrack_line platform.state.yaml)"; follow
ok "…no copy anywhere: nothing taken, nothing ran, the target not blamed, none made up" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st LAST_RESULT)" = skipped ] && [ -z "$(st FAILED_TARGET)" ] && [ -z "$(runs)" ] && [ ! -e "${O}/platform.state.yaml" ]'
# …and a take of it that is rolled back leaves the office's state as it found it: tracked again (the commit before
#    tracks it), with what was written to it while the take ran — git's copy never put over it (state_kept)
fresh; sed -i 's/fetched: 1/fetched: 2/' "${O}/platform.state.yaml"
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.take"; cp "${STUB}/health" "${STUB}/health.rollback"
{ cat "${O}/platform.state.yaml"; printf '# switched while the take ran\n'; } > "${STUB}/state.switched"
printf 'cp "${STUB}/state.switched" "${REPO_ROOT}/platform.state.yaml"\n' > "${STUB}/do.take"
g="$(untrack_line platform.state.yaml)"; follow
ok "…rolled back: tracked again, the office's file as it was, with the write made during the take" \
   '! has "${g}" && [ "$(runs)" = "take rollback " ] && git -C "${O}" ls-files --error-unmatch platform.state.yaml >/dev/null 2>&1 && grep -q "fetched: 2" "${O}/platform.state.yaml" && grep -q "switched while the take ran" "${O}/platform.state.yaml"'

# 14h. …and ANY file the target stops tracking that .gitignore names (C19: 13 tracked-but-ignored files, generated ones
#      among them — traefik's zz-https.yaml, which every render writes again, and whose `hsts` the routers name): kept
#      byte for byte through the take, out of the index, and the take goes on. Here the render has just written it
#      again (changed here, minutes ago): no obstacle. A file the target deletes that .gitignore does not name: deleted.
fresh; ( cd "${O}" && mkdir -p cfg && printf 'hsts: v1\n' > cfg/zz-https.yaml && printf '/cfg/zz-https.yaml\n' >> .gitignore \
  && git add -f cfg/zz-https.yaml .gitignore && git commit -qm "office: a generated file, tracked though ignored" \
  && git push -q origin HEAD:o-dgo HEAD:dgo-stable )
printf 'hsts: v2, rendered here\n' > "${O}/cfg/zz-https.yaml"; cp -p "${O}/cfg/zz-https.yaml" "${T}/gen"
printf '[ -e "${REPO_ROOT}/cfg/zz-https.yaml" ] && cp "${REPO_ROOT}/cfg/zz-https.yaml" "${STUB}/gen-at-run"\n' > "${STUB}/do.take"
g="$(untrack_line cfg/zz-https.yaml other.txt)"; follow
ok "an ignored generated file the target untracks: taken, one run, kept byte for byte, out of the index" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ "$(runs)" = "take " ] && cmp -s "${T}/gen" "${O}/cfg/zz-https.yaml" && untracked_here cfg/zz-https.yaml'
ok "…there when the take's render ran; the deleted file .gitignore does not name: gone, as ever" \
   'cmp -s "${T}/gen" "${STUB}/gen-at-run" && [ ! -e "${O}/other.txt" ] && [ -z "$(git -C "${O}" status --porcelain)" ]'

fi
if in_part 5; then

# 15. dgo-stable would change WHICH apps run here (another office's state): undone before anything runs, told
fresh; h="$(head_of)"
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side \
  && sed -i 's/  a: { state: enabled }/  a: { state: enabled }\n  c: { state: enabled }/' platform.state.yaml \
  && git commit -qam "stable: app c, on" && git push -q origin dgo-stable )
git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"; follow
ok "apps would change: nothing ran, back where it was, told +c" '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && grep -q "on: c" "${STUB}/notices"'
# …and in the older `enabled: true` form too (most of the real file is written that way)
fresh; h="$(head_of)"
( cd "${T}" && git clone -q -b dgo-stable "${T}/origin.git" side && cd side \
  && sed -i 's/  e: { enabled: false }/  e: { enabled: true }/' platform.state.yaml && git commit -qam "stable: app e, on" && git push -q origin dgo-stable )
git -C "${T}/side" rev-parse HEAD >> "${STUB}/green"; follow
ok "apps would change (enabled: true form): nothing ran, told +e" '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && grep -q "on: e" "${STUB}/notices"'
# …while the office's OWN branch enabling an app (pushed from elsewhere) is its own decision: taken
fresh; git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && sed -i 's/  a: { state: enabled }/  a: { state: enabled }\n  d: { state: enabled }/' platform.state.yaml \
  && git commit -qam "office: app d, on" && git push -q origin o-dgo ); p="$(git -C "${T}/peer" rev-parse HEAD)"; follow
ok "own branch enabling an app: taken" 'has "${p}" && [ "$(notices)" = 0 ]'

# 16. a conflict with the office's own commit: aborted, unchanged, no merge left in flight, told
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo ); h="$(head_of)"
stable code.txt stable green >/dev/null; follow
ok "conflict: aborted, unchanged, told the file" '[ "$(head_of)" = "${h}" ] && [ ! -e "${O}/.git/MERGE_HEAD" ] && [ -z "$(git -C "${O}" diff --name-only HEAD)" ] && grep -q code.txt "${STUB}/notices"'
# 16a. …the same target again with the branch unchanged: waits. Once the office resolves it on its branch: taken (DGO-1299)
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo ); h="$(head_of)"
g="$(stable code.txt stable green)"; follow; follow
ok "conflict, branch unchanged: waits, saying it waits for a hand merge, not a newer one (DGO-4109)" '[ "$(head_of)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "conflicts with o-dgo (refused .*): a session must merge it by hand on o-dgo" && ! tail -1 "${O}/data/follow/log" | grep -q "waiting for a newer one"'
follow status
ok "status, a conflict with the branch unmoved: a hand merge, not a newer green (DGO-4109)" 'grep -q "conflicts with o-dgo (refused .*), which has not moved since: a session must merge it by hand" "${T}/out" && ! grep -q "not taken again until a newer one is green" "${T}/out"'
( cd "${O}" && printf 'stable\n' > code.txt && git commit -qam "office: take stable's code" ); follow
ok "conflict, branch moved: tried again and taken" 'grep -q "trying it again" "${T}/out" && has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ "$(origin_of o-dgo)" = "$(head_of)" ]'
# …and an old state (a failed target, no FAILED_HEAD: not known to be a conflict) still waits when the branch moves
printf 'FAILED_TARGET=%s\nFAILED_AT=x\n' "$(stable code.txt newer green)" > "${O}/data/follow/state"
( cd "${O}" && printf 'y\n' > other.txt && git commit -qam "office: other" ); h="$(head_of)"; follow
ok "failed without FAILED_HEAD, branch moved: still waits" '[ "$(head_of)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "waiting for a newer one"'
# 16a''. an app of the office uses a volume the target removes: no conflict, yet no compose call of the take would work —
#        refused before anything runs, and tried again once the branch moved (Examplen's take of v0.4.6, DGO-4626)
x_with() { printf 'services:\n  web:\n    image: w\n  db:\n    image: d\n  init:\n    image: i\nvolumes:\n  %s:\n' "$1"; }
own_app() {   # <the volume's line at the end, or nothing> — the office's own app «a», which is on, mounting old_home
  ( cd "${O}" && mkdir -p apps/a && printf 'services:\n  ask:\n    image: a\n    volumes: [ "old_home:/d:ro", "./x:/x" ]\n%b' "$1" > apps/a/docker-compose.yml \
    && git add apps/a && git commit -qm "office: its own app a" ); }
fresh; stable apps/x/docker-compose.yml "$(x_with old_home)" green >/dev/null; follow; own_app ""; h="$(head_of)"
g="$(stable apps/x/docker-compose.yml "$(x_with new_home)" green)"; rm -f "${STUB}/runs" "${STUB}/backups"; follow
ok "an app here uses a volume the target removes: nothing ran, no copy was taken, the branch is back" \
   '[ "$(head_of)" = "${h}" ] && [ ! -e "${STUB}/runs" ] && [ ! -e "${STUB}/backups" ] && [ -z "$(git -C "${O}" diff --name-only HEAD)" ] && [ -z "$(st TAKING)" ]'
ok "…failed naming the app and the volume, and told once" \
   '[ "$(st LAST_RESULT)" = failed ] && [ "$(st FAILED_HEAD)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "a uses the volume old_home, which .* removed — nothing ran" && [ "$(grep -c "a uses the volume old_home" "${STUB}/notices")" = 1 ]'
follow; follow status
ok "…waits for the app, and never calls it a conflict" \
   '[ "$(head_of)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "a session must mend the app on o-dgo" && grep -q "removes a name an app here uses" "${T}/out" && ! grep -q "conflicts" "${T}/out"'
own_app 'volumes:\n  old_home:\n'; follow status; cp "${T}/out" "${T}/status.out"; follow
ok "…mended on the branch: status says it is tried again, and it is taken" \
   'grep -q "over a name an app here uses, and o-dgo has moved" "${T}/status.out" && grep -q "removed a name an app here uses: trying it again" "${T}/out" && has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ -s "${STUB}/runs" ]'
# …while the same app switched off holds back nothing
fresh; stable apps/x/docker-compose.yml "$(x_with old_home)" green >/dev/null; follow; own_app ""
( cd "${O}" && git mv apps/a apps/e && git commit -qm "office: the app is e, which is off" ); g="$(stable apps/x/docker-compose.yml "$(x_with new_home)" green)"; follow
ok "an app that is off uses it: taken as before" 'has "${g}" && [ "$(st LAST_RESULT)" = took ]'
# 16a'. a take that RAN and left the office unhealthy (the Dell's console build, «context deadline exceeded», 12-12):
#       tried again ONCE after DGO_FOLLOW_RETRY_H; already retried, it waits for a newer one (DGO-2159)
fresh; h="$(head_of)"; g="$(stable code.txt retried green)"; mkdir -p "${O}/data/follow"   # a new office has none yet
printf 'FAILED_TARGET=%s\nFAILED_AT=%s\nFAILED_HEAD=\nFAILED_KIND=unhealthy\n' "${g}" "$(date -u -d '7 hours ago' '+%F %T UTC')" > "${O}/data/follow/state"
follow
ok "unhealthy, 7 h ago, not yet retried: tried again once and taken" 'grep -q "trying it again, once" "${T}/out" && has "${g}" && [ "$(st LAST_RESULT)" = took ]'
fresh; h="$(head_of)"; g="$(stable code.txt retried-twice green)"; mkdir -p "${O}/data/follow"
printf 'FAILED_TARGET=%s\nFAILED_AT=%s\nFAILED_HEAD=\nFAILED_KIND=unhealthy\nFAILED_RETRIED=%s\n' "${g}" "$(date -u -d '7 hours ago' '+%F %T UTC')" "${g}" > "${O}/data/follow/state"
follow
ok "unhealthy, already retried once: waits" '[ "$(head_of)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "waiting for a newer one"'
# …and the retry itself failing: marked as retried, so six hours later it still waits — never a build every 6 h
fresh; h="$(head_of)"; g="$(stable code.txt retry-fails green)"; mkdir -p "${O}/data/follow"
printf 'FAILED_TARGET=%s\nFAILED_AT=%s\nFAILED_HEAD=\nFAILED_KIND=unhealthy\n' "${g}" "$(date -u -d '7 hours ago' '+%F %T UTC')" > "${O}/data/follow/state"
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.take"; cp "${STUB}/health" "${STUB}/health.rollback"; follow
ok "the retry fails too: rolled back, marked retried" 'grep -q "trying it again, once" "${T}/out" && [ "$(head_of)" = "${h}" ] && [ "$(st FAILED_RETRIED)" = "${g}" ] && [ "$(st FAILED_KIND)" = unhealthy ]'
sed -i "s/^FAILED_AT=.*/FAILED_AT=$(date -u -d '7 hours ago' '+%F %T UTC')/" "${O}/data/follow/state"; rm -f "${STUB}/health.take"; follow
ok "…and six hours on it waits (no second retry)" '[ "$(head_of)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "waiting for a newer one"'
# `follow status` says the rule take() keeps — not «on a conflict … tries it again» for an unhealthy take (2026-12-13)
follow status
ok "status, retry used: «its one retry did too — not taken again until a newer one»" 'grep -q "its one retry did too" "${T}/out" && ! grep -q "on a conflict" "${T}/out"'
sed -i "s/^FAILED_RETRIED=.*/FAILED_RETRIED=/" "${O}/data/follow/state"; follow status
ok "status, retry pending: «tried again once, 6 h after that»" 'grep -q "tried again once, 6 h after that" "${T}/out" && ! grep -q "on a conflict" "${T}/out"'
sed -i "s/^FAILED_KIND=.*/FAILED_KIND=/; s/^FAILED_HEAD=.*/FAILED_HEAD=/" "${O}/data/follow/state"; follow status
ok "status, refused with no head recorded: waits, never «tries it again»" 'grep -q "not taken again until a newer one is green" "${T}/out" && ! grep -q "tries it again" "${T}/out"'
fresh; h="$(head_of)"; g="$(stable code.txt too-soon green)"; mkdir -p "${O}/data/follow"
printf 'FAILED_TARGET=%s\nFAILED_AT=%s\nFAILED_HEAD=\nFAILED_KIND=unhealthy\n' "${g}" "$(date -u -d '1 hour ago' '+%F %T UTC')" > "${O}/data/follow/state"
follow
ok "unhealthy, 1 h ago: waits (the retry comes after DGO_FOLLOW_RETRY_H)" '[ "$(head_of)" = "${h}" ] && tail -1 "${O}/data/follow/log" | grep -q "waiting for a newer one"'

# 16b. content dgo-stable itself carried into the office BY CONTENT (a cherry-pick, the release line carrying a branch),
#      then changed again on dgo-stable: the merge base never moved, so the files conflict (add/add, modify/modify) —
#      but the office's versions are ones dgo-stable had, so dgo-stable's are taken (vps1-dgo, 2026-11-03)
fresh; c1="$(stable carried.txt v1)"; c2="$(stable code.txt two)"
( cd "${O}" && git fetch -q origin dgo-stable && git show "${c1}:carried.txt" > carried.txt && git show "${c2}:code.txt" > code.txt \
  && git add carried.txt code.txt && git commit -qm "office: dgo-stable's files, by content" && git push -q origin o-dgo )
stable code.txt three >/dev/null; g="$(stable carried.txt v2 green)"; follow
ok "carried content: taken, dgo-stable's versions win, the take told" 'has "${g}" && [ "$(cat "${O}/carried.txt")" = v2 ] && [ "$(cat "${O}/code.txt")" = three ] && took_told "${g}" && [ "$(origin_of o-dgo)" = "$(head_of)" ]'
ok "carried content: the merge says what it took" 'grep -q "carried, its versions taken: carried.txt code.txt" <<<"$(git -C "${O}" log -1 --format=%s)"'
# …but a path among them that the office DID change itself (a version dgo-stable never had) stops the take, as before
fresh; c1="$(stable carried.txt v1)"
( cd "${O}" && git fetch -q origin dgo-stable && git show "${c1}:carried.txt" > carried.txt && printf 'office\n' > other.txt \
  && git add carried.txt other.txt && git commit -qm "office: carried + its own" && git push -q origin o-dgo ); h="$(head_of)"
stable other.txt stable >/dev/null; stable carried.txt v2 green >/dev/null; follow
ok "carried and own together: stopped, nothing taken, told the files" '[ "$(head_of)" = "${h}" ] && [ ! -e "${O}/.git/MERGE_HEAD" ] && [ "$(cat "${O}/other.txt")" = office ] && grep -q other.txt "${STUB}/notices"'
# 16c. the mirror: dgo-stable carried the OFFICE's file by content (a cherry-pick of the office's commit), and the office
#      wrote it again since — dgo-stable's version is an older copy of the office's own, so the office's newer one is
#      kept (the HP and batch 156, 2026-11-28: five such conflicts while hp-dgo went on writing the same files)
fresh
( cd "${O}" && printf 'mine v1\n' > mine.txt && git add mine.txt && git commit -qm "office: its file" && git push -q origin o-dgo )
stable mine.txt 'mine v1' >/dev/null
( cd "${O}" && printf 'mine v2\n' > mine.txt && git commit -qam "office: its file again" && git push -q origin o-dgo )
g="$(stable code.txt two green)"; follow
ok "the office's newer copy: taken, its own version kept, the rest of the target in" 'has "${g}" && [ "$(cat "${O}/mine.txt")" = "mine v2" ] && [ "$(cat "${O}/code.txt")" = two ] && [ "$(origin_of o-dgo)" = "$(head_of)" ]'
ok "the office's newer copy: the merge says it kept it" 'grep -q "an older copy of this office.s own, this office.s newer versions kept: mine.txt" <<<"$(git -C "${O}" log -1 --format=%s)"'
# …while a file the target changed ON ITS OWN beside it still stops the take
fresh
( cd "${O}" && printf 'mine v1\n' > mine.txt && git add mine.txt && git commit -qm "office: its file" && git push -q origin o-dgo ); h0="$(head_of)"
stable mine.txt 'line v1' green >/dev/null; follow
ok "the target's own different text: stopped, nothing taken" '[ "$(head_of)" = "${h0}" ] && [ ! -e "${O}/.git/MERGE_HEAD" ] && [ "$(cat "${O}/mine.txt")" = "mine v1" ]'
# …and when the commit that holds the office's version sits on a MERGE's second side: the release line puts a batch on
# dgo-stable through another line's merge of it (batch 34: first parent the Mac's merge of c89acf4f), and that merge
# equals its first parent for the path, so git's default history drops the side that carried it — vps1-dgo stopped on
# two files dgo-stable had carried (2026-11-10)
fresh
( cd "${O}" && printf 'o1\n' > carried.txt && git add carried.txt && git commit -qm "office: its own text" && git push -q origin o-dgo )
stable carried.txt o1 >/dev/null; s2="$(stable carried.txt v2)"
( cd "${T}/side" && git checkout -q -b mac "$(git rev-list --max-parents=0 HEAD)" && printf 'v2\n' > carried.txt \
  && git add carried.txt && git commit -qm "mac: the merged text" && git merge -q --no-ff --no-edit "${s2}" \
  && git push -q origin mac:dgo-stable )
g="$(git -C "${T}/side" rev-parse mac)"; printf '%s\n' "${g}" >> "${STUB}/green"
holder() { ( cd "${O}" && git fetch -q origin dgo-stable && git log "$@" --format=%H "HEAD..origin/dgo-stable" -- carried.txt \
  | while read -r c; do [ "$(git show "${c}:carried.txt")" = o1 ] && echo "${c}"; done ); }
ok "carried behind a merge: git's default history hides the holder, the full history finds it" '[ -z "$(holder)" ] && [ -n "$(holder --full-history)" ]'
follow
ok "carried behind a merge: taken, dgo-stable's version wins, pushed and told" 'has "${g}" && [ "$(cat "${O}/carried.txt")" = v2 ] && grep -q "carried, its versions taken: carried.txt" <<<"$(git -C "${O}" log -1 --format=%s)" && [ "$(origin_of o-dgo)" = "$(head_of)" ] && took_told "${g}"'
# …and an office that put a file back to an OLD dgo-stable version on purpose (one from before the merge base) changed
# it itself: not carried, the take stops (the second reader's case)
fresh; stable code.txt old green >/dev/null; follow
( cd "${O}" && printf 'one\n' > code.txt && git commit -qam "office: the seed's code back, on purpose" && git push -q origin o-dgo ); h="$(head_of)"
stable code.txt new green >/dev/null; follow
ok "a deliberate revert to an old dgo-stable version: stopped, kept" '[ "$(head_of)" = "${h}" ] && [ "$(cat "${O}/code.txt")" = one ] && grep -q code.txt "${STUB}/notices"'

# 16d. THE TAKE, PREDICTED FIRST (DGO-2637). On 2026-11-28 at 10:27 the HP's cycle merged a take that could not settle IN
#      ITS LIVE CHECKOUT, its abort failed, and the conflict markers in dgo and follow.sh broke every `./dgo` there
#      until a session aborted the merge by hand. A conflict that nothing settles is now found by `git merge-tree`, in
#      git's object store alone: the take is refused with no merge ever started — every file as it was, bytes, mode
#      and time (the office's own unsaved change and an untracked file beside it too), the index too, no MERGE_HEAD, no
#      ORIG_HEAD — and failed, told and waited on as a conflicted take is.
#      A git on PATH that writes down the cycle's calls; with STUB/old-git it is a git before 2.38 (its merge-tree knows
#      no --write-tree); with STUB/lock.hold, another writer's .git/index.lock appears as the cycle aborts its merge, and
#      goes after the seconds the file holds — or never («keep»).
mkdir -p "${T}/gitwrap"
real_git="$(command -v git)"   # the real git, baked in now: the wrapper is first on PATH and must not find itself
cat > "${T}/gitwrap/git" <<EOF
#!/bin/sh
printf '%s\n' "\$*" >> "${T}/gitargs"
case " \$* " in
  *" merge-tree "*) [ -e "\${STUB}/old-git" ] && { echo "usage: git merge-tree <base-tree> <branch1> <branch2>" >&2; exit 129; } ;;
  *" merge --abort "*)
    if [ -e "\${STUB}/lock.hold" ] && [ ! -e "\${STUB}/lock.done" ]; then
      : > "\${STUB}/lock.done"; : > "${T}/office/.git/index.lock"; w="\$(cat "\${STUB}/lock.hold")"
      [ "\${w}" = keep ] || ( sleep "\${w}"; rm -f "${T}/office/.git/index.lock" ) >/dev/null 2>&1 &
    fi ;;
esac
exec "${real_git}" "\$@"
EOF
chmod +x "${T}/gitwrap/git"
snap() { ( cd "${O}" && find . -path ./.git -prune -o -path ./data -prune -o -type f -printf '%p %m %T@\n' | LC_ALL=C sort \
           && find . -path ./.git -prune -o -path ./data -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum \
           && git ls-files -s && git rev-parse HEAD ) | sha256sum; }
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo ); h="$(head_of)"
printf 'mine, unsaved\n' > "${O}/other.txt"; printf 'scratch\n' > "${O}/scratch.txt"; s="$(snap)"
g="$(stable code.txt stable green)"; rm -f "${T}/gitargs"; PATH="${T}/gitwrap:${PATH}" follow
ok "a take nothing settles, predicted: refused, every file as it was, no merge ever started" \
   '[ "$(head_of)" = "${h}" ] && [ "$(snap)" = "${s}" ] && [ ! -e "${O}/.git/MERGE_HEAD" ] && [ ! -e "${O}/.git/ORIG_HEAD" ] && grep -q -- " merge-tree --write-tree " "${T}/gitargs" && ! grep -Eq -- " merge (-q|--abort)" "${T}/gitargs"'
ok "…failed as a conflicted take: its one log line, the failed target, today's notice" \
   '[ "$(st LAST_RESULT)" = failed ] && [ "$(st FAILED_TARGET)" = "${g}" ] && [ "$(st FAILED_HEAD)" = "${h}" ] && [ -z "$(st TAKING)" ] && [ "$(grep -c "would conflict" "${O}/data/follow/log")" = 1 ] && tail -1 "${O}/data/follow/log" | grep -q "failed the take of $(git -C "${O}" rev-parse --short "${g}") would conflict in code.txt — not attempted$" && [ "$(notices)" = 1 ] && grep -q "conflicts in code.txt — aborted; o-dgo is unchanged" "${STUB}/notices"'
PATH="${T}/gitwrap:${PATH}" follow
ok "…and waited on, the branch unchanged: still nothing touched" '[ "$(snap)" = "${s}" ] && tail -1 "${O}/data/follow/log" | grep -q "a session must merge it by hand on o-dgo" && [ "$(notices)" = 1 ]'
# 16e. …while a take whose every predicted conflict settles (here: the line's older copy of this office's own file,
#      newer_here) is merged as before: predicted, then merged in the checkout, settled and taken
fresh
( cd "${O}" && printf 'mine v1\n' > mine.txt && git add mine.txt && git commit -qm "office: its file" && git push -q origin o-dgo )
stable mine.txt 'mine v1' >/dev/null
( cd "${O}" && printf 'mine v2\n' > mine.txt && git commit -qam "office: its file again" && git push -q origin o-dgo )
g="$(stable code.txt two green)"; rm -f "${T}/gitargs"; PATH="${T}/gitwrap:${PATH}" follow
ok "a take whose predicted conflicts all settle: merged as before, the office's newer copy kept" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ "$(cat "${O}/mine.txt")" = "mine v2" ] && grep -q "this office.s newer versions kept: mine.txt" <<<"$(git -C "${O}" log -1 --format=%s)" && grep -q -- " merge-tree --write-tree " "${T}/gitargs" && grep -q -- " merge -q " "${T}/gitargs" && ! grep -q "not attempted" "${O}/data/follow/log"'
# 16f. AN ABORT THAT MEETS ANOTHER WRITER'S LOCK (DGO-2637). Where no prediction can be read (a git before 2.38) the take
#      merges in the checkout as before, and its conflict is aborted. A session's `git add` that holds .git/index.lock at
#      that moment failed the HP's abort on 2026-11-28; the abort now waits for the lock to go and tries again
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo ); h="$(head_of)"
g="$(stable code.txt stable green)"; touch "${STUB}/old-git"; echo 2 > "${STUB}/lock.hold"; rm -f "${T}/gitargs"
PATH="${T}/gitwrap:${PATH}" follow
ok "no prediction (an older git): merged in the checkout as before, the conflict aborted, the branch whole" \
   '[ "$(head_of)" = "${h}" ] && [ ! -e "${O}/.git/MERGE_HEAD" ] && [ -z "$(git -C "${O}" diff --name-only HEAD)" ] && [ "$(cat "${O}/code.txt")" = office ] && grep -q -- " merge -q " "${T}/gitargs" && [ "$(st LAST_RESULT)" = failed ] && grep -q "^merge of .* conflicts in code.txt" <<<"$(st LAST_DETAIL)" && [ "$(st FAILED_TARGET)" = "${g}" ]'
ok "…its abort met another writer's index.lock: waited for it to go, tried again, aborted" \
   '[ -e "${STUB}/lock.done" ] && [ ! -e "${O}/.git/index.lock" ] && [ "$(grep -c -- " merge --abort" "${T}/gitargs")" -ge 2 ] && grep -Eq "the merge.s abort waited [0-9]+s for another writer.s .git/index.lock — aborted$" "${O}/data/follow/log"'
# …and a lock that does not go within DGO_FOLLOW_LOCK_WAIT_S: «abort failed», mid-merge as before — and the lock is
# still there: the cycle never removes another writer's lock
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo )
stable code.txt stable green >/dev/null; touch "${STUB}/old-git"; echo keep > "${STUB}/lock.hold"
DGO_FOLLOW_LOCK_WAIT_S=2 PATH="${T}/gitwrap:${PATH}" follow
ok "…a lock that stays past the wait: «abort failed» as before, and the lock left to its writer" \
   '[ "$(st LAST_RESULT)" = blocked ] && [ "$(st LAST_DETAIL)" = "mid-merge, abort failed" ] && [ -e "${O}/.git/index.lock" ] && [ -e "${O}/.git/MERGE_HEAD" ] && grep -q "abort waited 2s for .git/index.lock, and failed$" "${O}/data/follow/log"'
# 16h. THE TAKE ON «כל מקביל» (C25): every heavy thing there is named with its reason, and the take showed only as a
#      docker span of follow-cycle-* — so a take pushes ONE span of its own (id follow:<office>), its stage and why,
#      closed by the cycle's line. A good take: predicted, merging, bringing the office up, then closed as a success
spans_one() { [ -s "${STUB}/spans" ] && ! grep -qv '^{"id":"follow:test","src":"follow",' "${STUB}/spans"; }
span_last() { tail -1 "${STUB}/spans"; }
fresh; g="$(stable code.txt two green)"; follow; s="$(git -C "${O}" rev-parse --short "${g}")"
ok "a take's span: one id, its stages with their reasons, closed as a success by the take's line" \
   'has "${g}" && spans_one && grep -qF "taking ${s} — predicted clean\"" "${STUB}/spans" && grep -qF "merging ${s} into o-dgo\"" "${STUB}/spans" && grep -qF "bringing the office up on ${s}\"" "${STUB}/spans" && span_last | grep -qF "\"status\":\"success\"" && span_last | grep -qF "took — dgo-stable ${s} into o-dgo" && span_last | grep -q "\"e\":[0-9]"'
# …a take refused unmerged: «not attempted — would conflict in …», closed as an error; no stage after it
fresh; ( cd "${O}" && printf 'office\n' > code.txt && git commit -qam "office: code" && git push -q origin o-dgo )
stable code.txt stable green >/dev/null; follow
ok "…a take predicted not to settle: «not attempted — would conflict in code.txt», closed as an error" \
   'spans_one && [ "$(wc -l < "${STUB}/spans")" = 1 ] && span_last | grep -qF "not attempted — would conflict in code.txt \"" && span_last | grep -qF "\"status\":\"error\""'
# …a take that waits for the writer of staged changes: «held — a session at work in …», then closed with its line
fresh; stable code.txt two green >/dev/null; printf 'z\n' > "${O}/staged.txt"; git -C "${O}" add staged.txt; follow
ok "…a take held for a session at work: said, then closed with the cycle's line" \
   'spans_one && grep -qF "held — a session at work in staged.txt " "${STUB}/spans" && span_last | grep -qF "blocked — staged changes in the checkout" && span_last | grep -qF "\"status\":\"error\""'
# …and an ingest that cannot be reached (the real push, to a closed port) fails nothing: the take is taken
fresh; g="$(stable code.txt two green)"
DGO_FOLLOW_SPAN_CMD="" ANY_CONCURRENCY_SPANS_URL="http://127.0.0.1:9/ingest/span" follow
ok "…an ingest that cannot be reached: the take is taken all the same" 'has "${g}" && [ "$(st LAST_RESULT)" = took ] && [ ! -e "${STUB}/spans" ]'

# ── a take that did not end cleanly ────────────────────────────────────────────────────────────────
# 17. the rollback is refused (a file the take moved was changed meanwhile): never "current", retried, then settled
fresh; h="$(head_of)"; g="$(stable code.txt two green)"
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.take"; cp "${STUB}/health" "${STUB}/health.rollback"
printf 'printf "edited\\n" > "${REPO_ROOT}/code.txt"\n' > "${STUB}/do.take"; follow
ok "refused rollback: told, the take stays open" '[ "$(head_of)" != "${h}" ] && grep -q "refused by git" "${STUB}/notices" && [ -n "$(st TAKING)" ]'
ok "refused rollback: the notice and the log's line name the file that holds it" \
   'grep -q "files it moves: code.txt)" "${STUB}/notices" && grep -q "rollback was refused — local changes in code.txt$" <<<"$(st LAST_DETAIL)"'
n1="$(notices)"; follow
ok "refused rollback: the next cycle is not current, no all-clear, no second row" '[ "$(st LAST_RESULT)" != current ] && [ "$(notices)" = "${n1}" ] && ! grep -q "^info" "${STUB}/notices"'
git -C "${O}" checkout -q -- code.txt; follow
ok "refused rollback: once the file is back, rolled back and run" '[ "$(head_of)" = "${h}" ] && [ -z "$(st TAKING)" ] && [ "$(st FAILED_TARGET)" = "${g}" ]'

# 18. the cycle is killed after the merge (a reboot, the unit's timeout): the next cycle rolls the unverified take back
fresh; h="$(head_of)"; g="$(stable code.txt two green)"; printf 'pkill -KILL -f "%s/dgo-follow\\\\."\n' "${TMPDIR}" > "${STUB}/do.take"; follow
ok "killed mid-take: left merged, unpushed" 'has "${g}" && [ "$(origin_of o-dgo)" = "${h}" ]'
rm -f "${STUB}/do.take"; follow
ok "killed mid-take: the next cycle rolls it back, never current" '[ "$(head_of)" = "${h}" ] && [ "$(st FAILED_TARGET)" = "${g}" ] && grep -q "stopped before its health check" "${STUB}/notices"'
# …and killed during the ROLLBACK's run: the next cycle runs it again and tells the owner, with the reason
fresh; h="$(head_of)"; g="$(stable code.txt two green)"
printf 'web running unhealthy\ndb running -\ninit done -\n' > "${STUB}/health.take"; cp "${STUB}/health" "${STUB}/health.rollback"
printf 'pkill -KILL -f "%s/dgo-follow\\\\."\n' "${TMPDIR}" > "${STUB}/do.rollback"; follow; rm -f "${STUB}/do.rollback"
ok "killed mid-rollback: back at the commit before, nobody told yet" '[ "$(head_of)" = "${h}" ] && [ "$(notices)" = 0 ]'
follow
ok "killed mid-rollback: the next cycle runs it and tells why" '[ "$(runs)" = "take rollback rollback " ] && grep -q "web running unhealthy" "${STUB}/notices" && [ -z "$(st TAKING)" ]'

# 18a. …a take of the office's OWN branch killed the same way (all a client office on the public release ever takes,
# DGO-1819): origin already holds that commit — no proof it was verified — so it is rolled back the same way, never
# «pushed by an earlier cycle»
fresh; sed -i 's/^DGO_FOLLOW=.*/DGO_FOLLOW=o-dgo/' "${O}/.env"; git -C "${O}" remote set-url --push origin "${T}/no-right.git"; h="$(head_of)"
git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && printf 'v\n' > version.txt && git add version.txt && git commit -qm version && git push -q origin o-dgo ); p="$(git -C "${T}/peer" rev-parse HEAD)"
printf 'pkill -KILL -f "%s/dgo-follow\\\\."\n' "${TMPDIR}" > "${STUB}/do.take"; follow; rm -f "${STUB}/do.take"
ok "own branch killed mid-take: left merged" '[ "$(head_of)" = "${p}" ]'
follow
ok "own branch killed mid-take: the next cycle rolls it back, never «verified by an earlier cycle»" \
   '[ "$(head_of)" = "${h}" ] && [ "$(st FAILED_TARGET)" = "${p}" ] && grep -q "stopped before its health check" "${STUB}/notices"'
# 18b. a VERIFIED dgo-stable take killed in its push (the hook kills the cycle and refuses): the next cycle keeps the
# take and marks its push pending — never «pushed» while origin lacks it — and the cycle after pushes it
fresh; h="$(head_of)"; g="$(stable code.txt two green)"
printf '#!/bin/sh\npkill -KILL -f "%s/dgo-follow\\\\."\nexit 1\n' "${TMPDIR}" > "${T}/origin.git/hooks/pre-receive"
chmod +x "${T}/origin.git/hooks/pre-receive"; follow; rm -f "${T}/origin.git/hooks/pre-receive"
ok "killed in the push: merged, healthy, not on origin" 'has "${g}" && [ "$(origin_of o-dgo)" = "${h}" ] && [ -n "$(st TAKING)" ]'
follow
ok "killed in the push: the next cycle keeps it, its push pending" \
   'has "${g}" && [ -z "$(st TAKING)" ] && [ "$(st PUSH_PENDING)" = "$(head_of)" ] && [ "$(st LAST_RESULT)" = took ]'
follow
ok "killed in the push: the cycle after pushes it" '[ "$(origin_of o-dgo)" = "$(head_of)" ] && [ -z "$(st PUSH_PENDING)" ]'

# 18c. a VERIFIED take stopped in its last two steps (DGO-4199: the HP's take of 12-24 met the cycle's 6 h limit while it
# built the old images again; the next cycle closed it as «took», and 38 services stayed on the images from before it):
# the next cycle does both steps, closes the take after them, and tells it. The kill is in the rebuild itself.
owes() {   # a green change in apps/x/server (web mounts it read-only, running since long ago), web's image old; killed there
  fresh; mkdir -p "${O}/apps/x/server"; git clone -q -b dgo-stable "${T}/origin.git" "${T}/side"; mkdir -p "${T}/side/apps/x/server"
  printf '[{"State": {"Running": true, "StartedAt": "2020-01-01T00:00:00Z"}, "Config": {"Labels": {"com.docker.compose.service": "web"}}, "Mounts": [{"Type": "bind", "Source": "%s/apps/x/server", "RW": false}]}]\n' "${O}" > "${STUB}/inspect.json"
  h="$(head_of)"; g="$(stable apps/x/server/a.py v2 green)"; echo web > "${STUB}/old"
  printf 'pkill -KILL -f "%s/dgo-follow\\\\."\n' "${TMPDIR}" > "${STUB}/do.rebuild"; follow
}
owes
ok "stopped in the rebuild: merged, verified, still open, nothing recreated, nothing told" \
   'has "${g}" && [ -n "$(st TAKING)" ] && [ "$(st VERIFIED)" = "$(head_of)" ] && [ ! -e "${STUB}/recreated" ] && [ "$(notices)" = 0 ]'
rm -f "${STUB}/do.rebuild"; follow
ok "…the next cycle builds the old image again and recreates the folder's service, then closes the take and tells it" \
   '[ "$(runs)" = "take rebuild rebuild recreate " ] && [ "$(tail -1 "${STUB}/recreated")" = "recreate web" ] && [ "$(st LAST_RESULT)" = took ] && [ -z "$(st TAKING)" ] && [ -z "$(st AFTER_PENDING)" ] && [ -z "$(st FOLDERS_PENDING)" ] && took_told "${g}"'
follow
ok "…once: the cycle after it pushes the take and builds nothing" \
   '[ "$(runs)" = "take rebuild rebuild recreate " ] && [ "$(origin_of o-dgo)" = "$(head_of)" ] && [ "$(st LAST_RESULT)" = current ]'
# …a rebuild that fails there is said on the services' row, the take is closed, and no good news is told over it
owes; rm -f "${STUB}/do.rebuild"; echo 1 > "${STUB}/rc.rebuild"; follow
ok "…a rebuild that fails in the next cycle: said, the take closed, no good news" \
   '[ "$(st LAST_RESULT)" = took ] && [ -z "$(st TAKING)" ] && [ "$(st SVC_CAUSES)" = "images:web" ] && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
# …nor by a LATER cycle, when the fetch failed between the failed rebuild and the take's closing (its second reader)
owes; rm -f "${STUB}/do.rebuild"; echo 1 > "${STUB}/rc.rebuild"; mv "${T}/origin.git" "${T}/origin.away"; follow
ok "…a rebuild that fails, then a fetch that fails: said, the take still open" \
   '[ "$(st LAST_RESULT)" = skipped ] && [ -n "$(st TAKING)" ] && [ "$(st SVC_CAUSES)" = "images:web" ] && [ -z "$(st AFTER_PENDING)" ]'
mv "${T}/origin.away" "${T}/origin.git"; follow
ok "…the next cycle closes the take, and tells no good news over it" \
   '[ "$(st LAST_RESULT)" = took ] && [ -z "$(st TAKING)" ] && [ "$(runs)" = "take rebuild rebuild recreate " ] && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
# …and one that is stopped every time holds the take open twice, no longer: then it is said, and the take is closed
owes; follow; follow
ok "…stopped again and again: still open after two more cycles" '[ -n "$(st TAKING)" ] && [ "$(runs)" = "take rebuild rebuild rebuild " ] && [ "$(notices)" = 0 ]'
touch "${STUB}/notify.fail"; follow
ok "…the third time, the notice centre down: closed, no fourth build, and still owed a word" \
   '[ -z "$(st TAKING)" ] && [ "$(st LAST_RESULT)" = took ] && [ "$(runs)" = "take rebuild rebuild rebuild " ] && [ "$(notices)" = 0 ] && [ -n "$(st AFTER_PENDING)" ]'
rm -f "${STUB}/notify.fail"; follow
ok "…then said, once it can be: still no fourth build" \
   '[ "$(runs)" = "take rebuild rebuild rebuild " ] && [ -z "$(st AFTER_PENDING)" ] && grep -q "הצעדים האחרונים של עדכון לא הסתיימו .* | svc:test$" "${STUB}/notices" && twinned && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
ok "…and that same cycle pushed the take" '[ "$(origin_of o-dgo)" = "$(head_of)" ]'
# …`follow clear` forgets those steps with the take, and says so: nothing holds the next cycle
owes; rm -f "${STUB}/do.rebuild"; follow clear
ok "…\`follow clear\`: the steps are forgotten with the take, and it says so" \
   '[ -z "$(st TAKING)" ] && [ -z "$(st AFTER_PENDING)" ] && grep -q "last steps of the take of dgo-stable .* are forgotten" "${T}/out"'
follow
ok "…the cycle after it builds nothing for that take" '[ "$(runs)" = "take rebuild " ] && [ "$(st LAST_RESULT)" = current ]'
# …a take undone by hand since then owes nothing
owes; rm -f "${STUB}/do.rebuild"; git -C "${O}" reset -q --hard "${h}"; rm -f "${STUB}/green"; follow
ok "…a take someone reset away: nothing is built or recreated for it" \
   '[ "$(runs)" = "take rebuild rollback " ] && [ ! -e "${STUB}/recreated" ] && [ -z "$(st AFTER_PENDING)" ] && [ -z "$(st TAKING)" ]'

# 19. a commit lands on top during the take: nothing pushed and told by that cycle. A take never VERIFIED stays sticky
#     until a session clears it; one verified healthy is finished by the next cycle — the commits on top are the
#     sessions' own (the HP, where a dozen sessions commit all day, parked every take here: DGO-1887, DGO-2145)
fresh; h="$(head_of)"; g="$(stable code.txt two green)"
printf '( cd "${REPO_ROOT}" && printf "agent\\n" > agent.txt && git add agent.txt && git commit -qm agent )\n' > "${STUB}/do.take"; follow
ok "HEAD moved during the take: not pushed, told" '[ "$(origin_of o-dgo)" = "${h}" ] && grep -q "landed on top" "${STUB}/notices"'
m="$(st MERGED)"; v="$(st VERIFIED)"
ok "HEAD moved: the take was verified healthy before HEAD was read" '[ -n "${m}" ] && [ "${v}" = "${m}" ]'
sed -i 's/^VERIFIED=.*/VERIFIED=/' "${O}/data/follow/state"   # …as a take stopped before its health check would be
rm -f "${STUB}/do.take"; n1="$(notices)"; follow
ok "HEAD moved, never verified: the next cycle stays stopped, no second row" '[ "$(st LAST_RESULT)" = blocked ] && [ "$(notices)" = "${n1}" ] && [ "$(runs)" = "take " ]'
# …a `clear` that cannot write the cycle's state (the cycle runs as root, the session does not — the HP, DGO-1887) says
# so and fails; it never says «forgotten» over a take that is still open
if [ "$(id -u)" != 0 ]; then
  chmod a-w "${O}/data/follow"
  REPO_ROOT="${O}" bash "${HERE}/follow.sh" clear > "${T}/out" 2>&1; rc=$?
  chmod u+w "${O}/data/follow"
  ok "HEAD moved: a \`follow clear\` that cannot write fails and says so" '[ "${rc}" != 0 ] && grep -q "NOTHING was forgotten" "${T}/out" && ! grep -q "are forgotten" "${T}/out" && [ -n "$(st TAKING)" ]'
fi
# …verified (as the take wrote it): the next cycle finishes it — taken, the merge (never HEAD) pending its push, and the
# one after pushes it and is current
sed -i "s/^VERIFIED=.*/VERIFIED=${v}/" "${O}/data/follow/state"; follow
ok "HEAD moved, verified: the next cycle finishes the take, its merge pending" \
   '[ "$(st LAST_RESULT)" = took ] && grep -q "verified by an earlier cycle; 1 commit(s) of the office.s own on top, its push pending" <<<"$(st LAST_DETAIL)" && [ -z "$(st TAKING)" ] && [ "$(st PUSH_PENDING)" = "${m}" ] && [ "$(runs)" = "take " ]'
follow
ok "HEAD moved, verified: the cycle after pushes the merge, not HEAD, and is current" \
   '[ "$(st LAST_RESULT)" = current ] && [ "$(origin_of o-dgo)" = "${m}" ] && [ "$(head_of)" != "${m}" ] && [ -z "$(st PUSH_PENDING)" ]'
# …and when a session pushed HEAD (which holds the merge) before that cycle, the pending merge counts as pushed: it is
# never pushed over the newer tip (refused, every cycle, the row never cleared — the second reader of DGO-2145)
git -C "${O}" push -q origin HEAD:refs/heads/o-dgo; t1="$(head_of)"
printf 'PUSH_PENDING=%s\n' "${m}" >> "${O}/data/follow/state"; follow
ok "a pending merge origin already holds under a session's newer push: counted as pushed, nothing forced" \
   '[ "$(st LAST_RESULT)" = current ] && [ -z "$(st PUSH_PENDING)" ] && [ "$(origin_of o-dgo)" = "${t1}" ]'
: > "${O}/data/follow/clear.request"   # a follow-runner office asks for the clear by this file (DGO-2159)
REPO_ROOT="${O}" bash "${HERE}/follow.sh" clear >/dev/null 2>&1; follow
ok "HEAD moved: after \`follow clear\`, following again" '[ "$(st LAST_RESULT)" = current ]'
ok "…and the runner's clear.request is answered: gone" '[ ! -e "${O}/data/follow/clear.request" ]'
# …«current» says what HEAD has that origin lacks, read from this cycle's own fetch (DGO-4146: 275 commits of hp-dgo
# were never on origin while every cycle said «current»), and nothing when there is nothing, or when it could not read
ok "current, every commit on origin: no count said" '[ "$(st LAST_RESULT)" = current ] && ! grep -q "not on origin" <<<"$(st LAST_DETAIL)"'
( cd "${O}" && printf 'own\n' > own.txt && git add own.txt && git commit -qm "office: own, not pushed" ); follow
ok "current, one own commit not pushed: said with origin's tip, in UTC" \
   '[ "$(st LAST_RESULT)" = current ] && grep -q "is in o-dgo; 1 commit(s) of o-dgo not on origin, whose tip is $(git -C "${O}" rev-parse --short "${t1}") of [0-9-]* [0-9:]* UTC$" <<<"$(st LAST_DETAIL)"'
git -C "${T}/origin.git" update-ref -d refs/heads/o-dgo; follow   # origin cannot give the branch: the old ref is stale
ok "current, the branch's fetch failed: no count from the stale ref" '[ "$(st LAST_RESULT)" = current ] && ! grep -q "not on origin" <<<"$(st LAST_DETAIL)"'
# …and an office that declares the hours delivers its own commits by itself, once in them (DGO-4146)
own_commit() { ( cd "${O}" && printf '%s\n' "$1" > mine.txt && git add mine.txt && git commit -qm "office: $1" ); }
fresh; head_of >> "${STUB}/green"      # the line is green and taken: every cycle here says «current»
own_commit a; h0="$(origin_of o-dgo)"; follow
ok "own commits, no hours declared: said, never pushed" '[ "$(origin_of o-dgo)" = "${h0}" ] && grep -q "1 commit(s) of o-dgo not on origin" <<<"$(st LAST_DETAIL)"'
printf 'DGO_FOLLOW_DELIVER_H=3\n' >> "${O}/.env"; follow --dry-run
ok "own commits, a dry run: nothing pushed" '[ "$(origin_of o-dgo)" = "${h0}" ]'
printf "DGO_FOLLOW_HOLD='not yet'\n" >> "${O}/.env"; follow
ok "own commits under a hold: nothing pushed" '[ "$(st LAST_RESULT)" = held ] && [ "$(origin_of o-dgo)" = "${h0}" ]'
sed -i '/^DGO_FOLLOW_HOLD=/d' "${O}/.env"; follow
ok "own commits, the hours declared: delivered, and said" '[ "$(origin_of o-dgo)" = "$(head_of)" ] && [ "$(origin_of o-dgo)" != "${h0}" ] && grep -q "own commits delivered" <<<"$(st LAST_DETAIL)" && ! grep -q "not on origin" <<<"$(st LAST_DETAIL)"'
h1="$(head_of)"; own_commit b; follow
ok "own commits again inside the hours: they wait" '[ "$(origin_of o-dgo)" = "${h1}" ] && grep -q "1 commit(s) of o-dgo not on origin" <<<"$(st LAST_DETAIL)"'
printf 'DELIVERED_AT=%s\n' "$(( $(date +%s) - 10801 ))" >> "${O}/data/follow/state"; follow
ok "own commits, the hours passed: delivered" '[ "$(origin_of o-dgo)" = "$(head_of)" ] && [ "$(head_of)" != "${h1}" ]'
h2="$(head_of)"; own_commit c; printf 'DELIVERED_AT=\n' >> "${O}/data/follow/state"
printf '#!/bin/sh\nexit 1\n' > "${T}/origin.git/hooks/pre-receive"; chmod +x "${T}/origin.git/hooks/pre-receive"; follow
ok "own commits, the push refused: said, and not counted as delivered" '[ "$(origin_of o-dgo)" = "${h2}" ] && grep -q "was refused" <<<"$(st LAST_DETAIL)" && [ -z "$(st DELIVERED_AT)" ]'
rm -f "${T}/origin.git/hooks/pre-receive"; follow
ok "own commits, refused once: the next cycle delivers" '[ "$(origin_of o-dgo)" = "$(head_of)" ]'

# 20. the push is refused: healthy, kept, retried by the next cycle, then the row is closed
fresh; g="$(stable code.txt two green)"; printf '#!/bin/sh\n[ -e "%s/reject" ] && exit 1\nexit 0\n' "${STUB}" > "${T}/origin.git/hooks/pre-receive"
chmod +x "${T}/origin.git/hooks/pre-receive"; touch "${STUB}/reject"; follow
ok "push refused: taken, told, pending" 'has "${g}" && [ "$(origin_of o-dgo)" != "$(head_of)" ] && [ "$(st PUSH_PENDING)" = "$(head_of)" ] && [ "$(notices)" = 1 ] && ! grep -q "המשרד התעדכן" "${STUB}/notices"'
rm -f "${STUB}/reject"; follow
ok "push refused: pushed by the next cycle, the row closed" '[ "$(origin_of o-dgo)" = "$(head_of)" ] && grep -q "^info" <<<"$(tail -1 "${STUB}/notices")" && ! grep -q "המשרד התעדכן" "${STUB}/notices"'

# ── ready-made images (DGO-2123: context/private/research/CICD 2026-11/images.md) ───────────────────────────────
# named_images <sha> [<more entries>] — the line's proof named images for this commit: refs/images/dgo-stable on
# origin, images.json — x, built from apps/x, and whatever more entries are given (`,"y":{…}`)
named_images() {
  local blob tree commit
  blob="$(printf '{"green":"%s","built":["x"],"images":{"x":{"digest":"sha256:%s","name":"ghcr.io/bina-solution/digital-office/x","built_from":"%s","dir":"apps/x"}%s}}\n' "$1" "$(printf 'a%.0s' $(seq 64))" "$1" "${2:-}" | git -C "${T}/origin.git" hash-object -w --stdin)"
  tree="$(printf '100644 blob %s\timages.json\n' "${blob}" | git -C "${T}/origin.git" mktree)"
  commit="$(git -C "${T}/origin.git" -c user.name=t -c user.email=t@t commit-tree "${tree}" -m images)"
  git -C "${T}/origin.git" update-ref refs/images/dgo-stable "${commit}"
}
# config_of [<x's build>] [<more services>] — this office's compiled config: the service xs runs x, built plainly from
# apps/x (or as given); web builds from source; db is pulled from elsewhere, as compose names it
config_of() {
  local xb='{"context":"@ROOT@/apps/x","dockerfile":"Dockerfile"}'
  [ -z "${1:-}" ] || xb="$1"
  printf '{"services":{"xs":{"image":"ghcr.io/bina-solution/digital-office/x:latest","build":%s},"web":{"image":"w","build":{"context":"@ROOT@/apps/web","dockerfile":"Dockerfile"}},"db":{"image":"d"}%s}}\n' "${xb}" "${2:-}" > "${STUB}/config.json"
}
opt_in() { printf 'DGO_FOLLOW_IMAGES=1\n' >> "${O}/.env"; }
prebuilt() { tr '\n' ' ' < "${STUB}/prebuilt" 2>/dev/null; }

# i1. opted in, the store running, the target's images named: pulled through the mirror, tagged as compose names them,
# the rest built, and the run builds nothing again
fresh; opt_in; config_of; touch "${STUB}/store.up"; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: pulled through the mirror on the loopback, by digest" 'grep -q "^pull -q 127.0.0.1:5055/x@sha256:a\{64\}$" "${STUB}/engine"'
ok "images: tagged under the name its compose file gives it" 'grep -q "^tag 127.0.0.1:5055/x@sha256:a\{64\} ghcr.io/bina-solution/digital-office/x:latest$" "${STUB}/engine"'
ok "images: what was not pulled is built, and the run builds nothing again (DGO_PREBUILT)" '[ "$(cat "${STUB}/built")" = web ] && [ "$(prebuilt)" = "take:1 " ] && has "${g}" && grep -q "images: pulled x; built web" "${T}/out"'

# i2. not opted in: the take as always — no question to the engine, the run builds
fresh; touch "${STUB}/store.up"; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: an office that did not opt in builds as always, asking the engine nothing" '[ ! -f "${STUB}/engine" ] && [ "$(prebuilt)" = "take:unset " ] && has "${g}"'

# i3. opted in, no store on this office: the take builds
fresh; opt_in; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: no image store here — the take builds" '[ "$(prebuilt)" = "take:unset " ] && grep -q "images: this office runs no image store — the take builds" "${T}/out" && ! grep -q "^pull" "${STUB}/engine"'

# i4. the images named are another version's: no answer for this one
fresh; opt_in; touch "${STUB}/store.up"; g="$(stable code.txt two green)"; named_images "$(printf 'b%.0s' $(seq 40))"; follow
ok "images: another version's list is no answer for this target — the take builds" '[ "$(prebuilt)" = "take:unset " ] && grep -q "images: the line named no images for" "${T}/out" && ! grep -q "^pull" "${STUB}/engine"'

# i5. a pull that fails, and a build of the rest that fails: never half pulled, the take builds as always
fresh; opt_in; config_of; touch "${STUB}/store.up" "${STUB}/pull.fail"; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: a pull that fails — the take builds" '[ "$(prebuilt)" = "take:unset " ] && grep -q "images: x (sha256:aaaaaaaaaaaa…) could not be pulled through the mirror — the take builds" "${T}/out"'
fresh; opt_in; config_of; touch "${STUB}/store.up" "${STUB}/build.fail"; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: the rest did not build — the take builds" '[ "$(prebuilt)" = "take:unset " ] && grep -q "images: what was not pulled did not build — the take builds" "${T}/out"'
fresh; opt_in; touch "${STUB}/store.up"; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: this office's compose config cannot be read — the take builds" '[ "$(prebuilt)" = "take:unset " ] && grep -q "images: this office.s compose config could not be read — the take builds" "${T}/out" && ! grep -q "^pull" "${STUB}/engine"'

# i6. this office's own tree in the image's directory is not the target's (the reader, DGO-2123): the image was built
# from the target's tree alone, so it would run the line's x and drop this office's own commits or edits there
fresh; opt_in; config_of; touch "${STUB}/store.up"; printf 'mine\n' > "${O}/apps/x/mine.txt"; g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: an edit of this office's own in apps/x — x is built here, and nothing else stands in: the take builds" '[ "$(prebuilt)" = "take:unset " ] && ! grep -q "^pull" "${STUB}/engine" && grep -q "images: built here, not pulled — x: this office holds apps/x other than the target does" "${T}/out" && grep -q "images: none of the line.s images stands in for this office.s own build — the take builds" "${T}/out" && has "${g}"'
fresh; opt_in; config_of; touch "${STUB}/store.up"
( cd "${O}" && printf 'own\n' > apps/x/own.txt && git add apps/x/own.txt && git -c user.name=t -c user.email=t@t commit -qm "own: apps/x" )
g="$(stable code.txt two green)"; named_images "${g}"; follow
ok "images: a commit of this office's own in apps/x — x is built here" '[ "$(prebuilt)" = "take:unset " ] && ! grep -q "^pull" "${STUB}/engine" && grep -q "images: built here, not pulled — x: this office holds apps/x other than the target does" "${T}/out" && has "${g}"'

# i7. named, and no service of this office runs it (the reader: android-emulator, ollama… an office does not run, and
# names no service uses): never pulled
fresh; opt_in; config_of; touch "${STUB}/store.up"; g="$(stable code.txt two green)"
named_images "${g}" ',"far":{"digest":"sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc","name":"ghcr.io/bina-solution/digital-office/far","built_from":"x","dir":"apps/far"}'; follow
ok "images: an image no service here runs is never pulled, and what is run is" '! grep -q "^pull -q 127.0.0.1:5055/far@" "${STUB}/engine" && grep -q "^pull -q 127.0.0.1:5055/x@" "${STUB}/engine" && grep -q "images: built here, not pulled — far: no service of this office runs ghcr.io/bina-solution/digital-office/far:latest" "${T}/out" && [ "$(prebuilt)" = "take:1 " ]'

# i8. a build that declares more than its own directory and Dockerfile is another image (the reader: project-pln's
# Hebrew build args): it is built here with the rest, while the plain one is pulled
fresh; opt_in; touch "${STUB}/store.up"
config_of '{"context":"@ROOT@/apps/x","dockerfile":"Dockerfile","args":{"PLANE_HE_WEB_URL":"u"}}' ',"ys":{"image":"ghcr.io/bina-solution/digital-office/y:latest","build":{"context":"@ROOT@/apps/y","dockerfile":"Dockerfile"}}'
g="$(stable code.txt two green)"
named_images "${g}" ',"y":{"digest":"sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd","name":"ghcr.io/bina-solution/digital-office/y","built_from":"x","dir":"apps/y"}'; follow
ok "images: a build with args is built here, the plain one pulled" '! grep -q "^pull -q 127.0.0.1:5055/x@" "${STUB}/engine" && grep -q "^pull -q 127.0.0.1:5055/y@" "${STUB}/engine" && [ "$(cat "${STUB}/built")" = "web xs" ] && grep -q "images: built here, not pulled — x: its build here declares args" "${T}/out" && [ "$(prebuilt)" = "take:1 " ]'

# i9. the image a pulled one replaces keeps a name until the office is judged on the new one (DGO-4655): Docker 29 deletes
# an image once its last name moves. Held BEFORE the pulled one takes its name, and let go once the take is judged
fresh; opt_in; config_of; touch "${STUB}/store.up"; mkdir -p "${T}/dockerwrap"
cat > "${T}/dockerwrap/docker" <<'EOF'
#!/bin/sh
echo "docker $*" >> "${STUB}/engine"
case "$1 $2" in
  "image inspect") for a in "$@"; do case "${a}" in *:rollback-turn-*) exit 1 ;; esac; done; echo sha256:before ;;
  "image ls") sed -n 's/^docker tag sha256:before //p' "${STUB}/engine" ;;
esac
EOF
cat > "${T}/dockerwrap/engine" <<'EOF'
#!/bin/sh
[ "$1 $2" != "image inspect" ] || echo sha256:before
exec "${T_ENGINE}" "$@"
EOF
chmod +x "${T}/dockerwrap/docker" "${T}/dockerwrap/engine"
g="$(stable code.txt two green)"; named_images "${g}"
T_ENGINE="${T}/bin/engine" DGO_FOLLOW_ENGINE_CMD="${T}/dockerwrap/engine" PATH="${T}/dockerwrap:${PATH}" follow
line_of() { grep -n "$1" "${STUB}/engine" | head -1 | cut -d: -f1; }
kept="ghcr.io/bina-solution/digital-office/x:rollback-turn-${COMPOSE_PROJECT_NAME}"
ok "images: the one a pulled image replaces is given a name first" \
  'has "${g}" && [ "$(line_of "^docker tag sha256:before ${kept}\$")" -lt "$(line_of "^tag 127.0.0.1:5055/x@")" ]'
ok "images: …and the name goes once the office was judged on the new one" \
  '[ "$(line_of "^docker rmi ${kept}\$")" -gt "$(line_of "^tag 127.0.0.1:5055/x@")" ]'
# …and on a small machine the rest is built one at a time, the disk read before each (lib.sh build_in_turn), never in a bake
ok "images: what was not pulled is built in turn where there is no room for a bake" '[ "$(REPO_ROOT="${T}" bash -c "
  build_turn_why() { echo \"2 cores\"; }; build_in_turn() { echo \"turn: \$* named \${BUILD_TURN_NAMED:-}\"; return 28; }; dcx() { echo bake; }
  $(sed -n "/^images_build()/,/^}/p" "${HERE}/follow.sh")
  unset DGO_FOLLOW_BUILD_CMD; images_build web api; echo \"rc \$?\"" | tr "\n" " ")" = "turn: 2 cores web api named 1 rc 28 " ]'

fi
if in_part 6; then

# ── the rest ───────────────────────────────────────────────────────────────────────────────────────
# 21. --dry-run: says what it would do, writes nothing
fresh; h="$(head_of)"; stable code.txt two green >/dev/null; follow --dry-run
ok "dry run: nothing merged, run, written or told" '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && [ ! -e "${O}/data/follow/state" ] && [ "$(notices)" = 0 ] && grep -q "would take" "${T}/out"'
ok "dry run: nothing healed" '[ ! -e "${STUB}/heals" ]'
# 21b. a heavy job holds the slot: the cycle is put off, and nothing is healed under it (that job's own `up` rejoins)
fresh; mkdir -p "${O}/data/.locks"; ( flock "${O}/data/.locks/heavy" sleep 20 ) & hp=$!; sleep 1; follow
ok "a heavy job holds the slot: put off, nothing healed under it" '[ ! -e "${STUB}/heals" ] && grep -q "heavy job holds the slot" <<<"$(st LAST_DETAIL)"'
wait "${hp}" 2>/dev/null
# …but a GATE run on it does not starve a hold that is over its bound (DGO-4567): that one is brought up beside it, and
# nothing else of the cycle runs. Kept for a free slot: a hold under the bound, an app that asks a build, one with no
# backup of its own; and gates that run inside the held service itself, which its recreate would cut, get twice the bound
gates_hold() {   # <where the gates run> <seconds since the hold> [build] — one cycle under a gate run that holds the slot
  fresh; g="$(stable code.txt two green)"; mkdir -p "${O}/data/.locks" "${O}/data/.held"
  printf 'web\nhear\nbina-claude\nbina-claude-desktop\n' > "${STUB}/model"
  printf 'bina-claude\tbina-claude bina-claude-desktop\t-\tapps/bina-claude/hooks\t-\t-\tbusy,before-recreate,after-recreate\nhear\thear\t-\tapps/hear/hooks\t-\t-\tbusy\n' > "${STUB}/whenidle"
  printf '%s\tbina-claude\t3 at work\t-\trestart\n' "$(date -u -d "-$2 seconds" '+%F %T UTC')" > "${O}/data/.held/bina-claude"
  printf '%s\tbina-claude\t1 at work\t%s\t-\n' "$(date -u -d "-$2 seconds" '+%F %T UTC')" "${3:--}" > "${O}/data/.held/bina-claude-desktop"
  printf '%s\thear\t1 in its queue\t-\t-\n' "$(date -u -d "-$2 seconds" '+%F %T UTC')" > "${O}/data/.held/hear"
  printf 'gates: node in /tmp/x/tree (pid 1) | pid 2 on %s | since 2026-12-28 12:41:17 UTC\n' "$1" > "${O}/data/.locks/heavy.holder"
  flock "${O}/data/.locks/heavy" sleep 60 & hp=$!
  for _ in $(seq 100); do flock -n "${O}/data/.locks/heavy" true || break; sleep 0.1; done
  printf '#!/bin/sh\n[ "$1" != bina-claude-desktop ] || echo o-dgo\n' > "${STUB}/hosts"; chmod +x "${STUB}/hosts"
  printf '#!/bin/sh\n[ "$1" = "%s" ]\n' "${GONE:-none}" > "${STUB}/gone"; chmod +x "${STUB}/gone"
  DGO_FOLLOW_GONE_CMD="${STUB}/gone" DGO_FOLLOW_HOST_CMD="${STUB}/hosts" follow; kill "${hp}" 2>/dev/null; wait "${hp}" 2>/dev/null
}
put_off() { ! has "${g}" 2>/dev/null && [ "$(runs)" = "${1:-}" ] && grep -q "heavy job holds the slot: gates" <<<"$(st LAST_DETAIL)"; }
gates_hold elsewhere 10800
ok "gates hold the slot: a hold over its bound goes beside them, its app whole; the cycle is still put off" \
  '[ "$(cat "${STUB}/held")" = "held bina-claude bina-claude-desktop" ] && grep -qx "held:1" "${STUB}/busy-env" && put_off "held "'
gates_hold elsewhere 3600
ok "…a hold under the bound waits for a free slot, as before" '[ ! -s "${STUB}/held" ] && put_off'
gates_hold elsewhere 10800 build
ok "…an app one of whose services asks a build waits too, all of it" '[ ! -s "${STUB}/held" ] && put_off'
GONE=bina-claude-desktop gates_hold elsewhere 10800
ok "…so does an app whose image is gone from the engine: its recreate would build it" '[ ! -s "${STUB}/held" ] && put_off'
gates_hold bina-claude 10800
ok "…gates that run inside the held service are not cut at the bound" '[ ! -s "${STUB}/held" ] && put_off'
gates_hold o-dgo 10800
ok "…nor inside its app's other service, whose host name is not its own (the desktop's is the office's branch)" '[ ! -s "${STUB}/held" ] && put_off'
gates_hold bina-claude 15000
ok "…and at twice the bound they are" '[ "$(cat "${STUB}/held")" = "held bina-claude bina-claude-desktop" ] && put_off "held "'
# …and an office that declares a wait (DGO_FOLLOW_SLOT_WAIT, the HP: DGO-1887) waits for a short job and then takes; a
# job longer than the wait still puts the cycle off, said as before
# The short job ends 2 s after the cycle SAYS it waits (60 s at most), and the cycle starts once the job HOLDS the slot:
# a fixed `sleep 4` after a fixed `sleep 1` ended before a loaded runner's cycle reached the slot, and the cycle then
# took with nothing to wait for — 1 run in 3 on the HP at load 33, and the Dell's on 2026-12-10.
fresh; g="$(stable code.txt two green)"; mkdir -p "${O}/data/.locks"; rm -f "${T}/out"
( flock "${O}/data/.locks/heavy" bash -c 'for _ in $(seq 600); do grep -q "waiting up to 30s for it" "$1" 2>/dev/null && break; sleep 0.1; done; sleep 2' _ "${T}/out" ) & hp=$!
for _ in $(seq 100); do flock -n "${O}/data/.locks/heavy" true || break; sleep 0.1; done
DGO_FOLLOW_SLOT_WAIT=30 follow; wait "${hp}" 2>/dev/null
ok "a declared slot wait: a short job is waited out, then the take" 'has "${g}" && [ "$(st LAST_RESULT)" = took ] && grep -q "waiting up to 30s" "${T}/out"'
fresh; g="$(stable code.txt two green)"; mkdir -p "${O}/data/.locks"; ( flock "${O}/data/.locks/heavy" sleep 20 ) & hp=$!; sleep 1
DGO_FOLLOW_SLOT_WAIT=5 follow
ok "a declared slot wait: a longer job still puts the cycle off" '! has "${g}" && grep -q "heavy job holds the slot" <<<"$(st LAST_DETAIL)"'
kill "${hp}" 2>/dev/null; wait "${hp}" 2>/dev/null
# 21c. `dgo follow heal` (the boot timer at 3 and 8 minutes; the runner's first minutes): the heal and nothing after
#      it, never under a heavy job, never beside a cycle (DGO-1393)
fresh; b="$(git -C "${O}" rev-parse refs/remotes/origin/dgo-stable)"; h="$(head_of)"; stable code.txt two green >/dev/null; follow heal
ok "follow heal: healed; nothing fetched, merged, run or recorded" \
   '[ "$(cat "${STUB}/heals" 2>/dev/null)" = heal ] && [ "$(git -C "${O}" rev-parse refs/remotes/origin/dgo-stable)" = "${b}" ] && [ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && [ ! -e "${O}/data/follow/state" ]'
fresh; mkdir -p "${O}/data/.locks"; ( flock "${O}/data/.locks/heavy" sleep 20 ) & hp=$!; sleep 1; follow heal; rc=$?
ok "follow heal under a heavy job: nothing healed, and it says so (not every heavy job runs an up)" \
   '[ "${rc}" = 0 ] && [ ! -e "${STUB}/heals" ] && grep -q "the heal is put off" "${T}/out"'
kill "${hp}" 2>/dev/null; wait "${hp}" 2>/dev/null
fresh; mkdir -p "${O}/data/.locks"; flock "${O}/data/.locks/follow" sleep 60 & hp=$!; sleep 0.5; follow heal   # 60: follow.sh alone took 6–10 s to reach the lock at load 41
kill "${hp}" 2>/dev/null; wait "${hp}" 2>/dev/null
ok "follow heal beside a cycle: leaves at once, nothing healed (the cycle healed first)" 'grep -q "another follow cycle is running" "${T}/out" && [ ! -e "${STUB}/heals" ]'

# 21d. A TAKE GETS ITS GAP (DGO-2164). A CI job holds the slot one job after another; a cycle that only skipped on it
# took only when its minute fell between two jobs. Now take(), once its own checks pass, holds heavy.want, which the
# runner's agent honours between jobs. `dgo ci-runner status` is played by a stub whose listener stops exactly while
# that lock is held (unless STUB/runner.busy), and the CI job lets the slot go the moment a take holds it (as a job
# ends) — no timing races. A wrapper around the run stub records whether the lock was held when `dgo run` ran.
cat > "${T}/bin/dgo-want" <<'EOF'
#!/bin/sh
[ "$1 $2" = "ci-runner status" ] || exit 2
[ -e "${STUB}/runner.unread" ] && { echo "[ci-runner] the app did not answer" >&2; exit 3; }
w="${REPO_ROOT}/data/.locks/heavy.want"
if [ ! -e "${STUB}/runner.busy" ] && [ -e "$w" ] && ! flock -n "$w" true; then l=false; else l=true; fi
echo "status $l" >> "${STUB}/runner"
echo "{\"ok\": true, \"op\": \"status\", \"data\": {\"agent\": \"paused\", \"listener\": $l, \"paused\": false, \"now\": null}}"
EOF
cat > "${T}/bin/run-want" <<'EOF'
#!/bin/sh
w="${REPO_ROOT}/data/.locks/heavy.want"
if [ -e "$w" ] && ! flock -n "$w" true; then echo "$1 held" >> "${STUB}/want-at-run"; else echo "$1 free" >> "${STUB}/want-at-run"; fi
exec "${RUN_REAL}" "$@"
EOF
chmod +x "${T}/bin/dgo-want" "${T}/bin/run-want"
ci_job() {   # a CI job holds the slot — with prejob.sh's holder line — until a take holds heavy.want (or 60 s)
  mkdir -p "${O}/data/.locks"
  printf 'ci gates-hosted · abc1234 · run 1 | pid 1 on h | since 2026-11-22 12:00:00 UTC\n' > "${O}/data/.locks/heavy.holder"
  ( flock "${O}/data/.locks/heavy" sh -c 'n=0; until [ -e "$1" ] && ! flock -n "$1" true; do sleep 0.2; n=$((n + 1)); [ "$n" -lt 300 ] || exit 0; done' _ "${O}/data/.locks/heavy.want" ) & hp=$!
  sleep 0.5
}
want_follow() { RUN_REAL="${T}/bin/run" DGO_FOLLOW_RUN_CMD="${T}/bin/run-want" DGO_FOLLOW_BBOX="${T}/bin/dgo-want" \
                DGO_FOLLOW_GAP_POLL_S=1 DGO_FOLLOW_GAP_WAIT_S="${GAPW:-30}" follow "$@"; }
want_free() {   # heavy.want held by nobody, within 3 s (its holder notices the cycle's end within a second)
  local i; for i in $(seq 1 15); do
    { [ ! -e "${O}/data/.locks/heavy.want" ] || flock -n "${O}/data/.locks/heavy.want" true; } && return 0; sleep 0.2
  done; return 1
}
done_job() { kill "${hp}" 2>/dev/null; wait "${hp}" 2>/dev/null; }
fresh; g="$(stable code.txt two green)"; ci_job; want_follow; done_job
ok "a CI job on the slot and a take due: the runner stands aside, the job ends, taken with the lock held, and let go after" \
   'has "${g}" && [ "$(runs)" = "take " ] && [ "$(head -1 "${STUB}/want-at-run")" = "take held" ] && want_free && grep -q "the runner is asked to stand aside" "${T}/out" && grep -q "status false" "${STUB}/runner"'
fresh; git -C "${T}/origin.git" rev-parse dgo-stable >> "${STUB}/green"; ci_job; want_follow; done_job
ok "a CI job on the slot and nothing new to take: read as current, the runner never asked" \
   '[ "$(st LAST_RESULT)" = current ] && [ ! -e "${O}/data/.locks/heavy.want" ] && [ ! -e "${STUB}/runner" ]'
fresh; g="$(stable code.txt two green)"; mkdir -p "${O}/data/follow"
printf 'FAILED_TARGET=%s\nFAILED_AT=x\n' "${g}" > "${O}/data/follow/state"; ci_job; want_follow; done_job
ok "…a take that would wait on its failed target: «waiting» before any gap is asked" \
   '[ "$(st LAST_RESULT)" = waiting ] && ! has "${g}" && [ ! -e "${O}/data/.locks/heavy.want" ] && [ ! -e "${STUB}/runner" ]'
fresh; g="$(stable code.txt two green)"; touch "${STUB}/runner.busy"; ci_job; GAPW=3 want_follow; done_job
ok "…the runner never stands aside within the bound: no take, the lock let go, said" \
   '! has "${g}" && [ "$(runs)" = "" ] && want_free && grep -q "no gap within 3s" <<<"$(st LAST_DETAIL)"'
fresh; g="$(stable code.txt two green)"; ci_job; DGO_FOLLOW_MAX_LOAD=0 want_follow; done_job
ok "…the load the job leaves behind holds nothing (C2): the old ceiling of 0, every load over it, is unread — taken, no settling" \
   'has "${g}" && [ "$(runs)" = "take " ] && want_free && grep -q "the slot is free after [0-9]*s — the take goes on" "${T}/out" && ! grep -q "load settled\|load stayed" "${T}/out"'
fresh; g="$(stable code.txt two green)"; touch "${STUB}/runner.busy"; ci_job; GAPW=60 want_follow & fp=$!
cp=""   # the cycle the holder watches — only one whose command line is THIS test's copy of follow.sh, never another's: a
# suite beside this one has a `tail --pid` too, and waiting for just any was over before this test's own had begun
for _ in $(seq 1 150); do   # past its exec, not the bash -c
  for p in $(pgrep -af "tail --pid=" | sed -nE 's/.*tail --pid=([0-9]+).*/\1/p'); do
    tr '\0' ' ' < "/proc/${p}/cmdline" 2>/dev/null | grep -qF "${T}/tmp/dgo-follow" && { cp="${p}"; break 2; }
  done; sleep 0.2
done
[ -n "${cp}" ] && kill -9 "${cp}" 2>/dev/null; wait "${fp}" 2>/dev/null; done_job
ok "…the cycle killed while it waits (kill -9): the lock goes with it, nothing taken" '[ -n "${cp}" ] && want_free && ! has "${g}"'
fresh; g="$(stable code.txt two green)"; mkdir -p "${O}/data/.locks"
printf 'dgo run take | pid 1 on h | since 2026-11-22 12:00:00 UTC\n' > "${O}/data/.locks/heavy.holder"
( flock "${O}/data/.locks/heavy" sleep 60 ) & hp=$!; sleep 0.5; want_follow; done_job
ok "a heavy job that is not CI on the slot: put off as before, nothing asked of the runner" \
   '! has "${g}" && grep -q "heavy job holds the slot: dgo run take" <<<"$(st LAST_DETAIL)" && [ ! -e "${O}/data/.locks/heavy.want" ] && [ ! -e "${STUB}/runner" ]'
fresh; g="$(stable code.txt two green)"; mkdir -p "${O}/data/follow"
printf 'TAKING=%s %s\n' "$(head_of)" "${g}" > "${O}/data/follow/state"; ci_job; want_follow; done_job
ok "…a CI job on the slot while a take is open: put off as before (its settling may need the slot), nothing asked" \
   '! has "${g}" && grep -q "heavy job holds the slot: ci gates-hosted" <<<"$(st LAST_DETAIL)" && [ ! -e "${O}/data/.locks/heavy.want" ] && [ ! -e "${STUB}/runner" ]'
fresh; g="$(stable code.txt two green)"; touch "${STUB}/runner.unread"; ci_job; GAPW=60 want_follow; done_job
ok "…the runner's status cannot be read: the lock let go after four tries, not held the whole bound" \
   '! has "${g}" && want_free && grep -q "the runner.s status could not be read" <<<"$(st LAST_DETAIL)"'

# 22. the checkout and origin's o-dgo diverged: nothing merged, told
fresh; git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && printf 'p\n' > peer.txt && git add peer.txt && git commit -qm peer && git push -q origin o-dgo )
( cd "${O}" && printf 'l\n' > local.txt && git add local.txt && git commit -qm local ); h="$(head_of)"
stable code.txt two green >/dev/null; follow
ok "diverged own branch: nothing merged, told" '[ "$(head_of)" = "${h}" ] && grep -q "have each moved" "${STUB}/notices"'

# 23. not on its own branch: nothing merged, told
fresh; git -C "${O}" checkout -q -b elsewhere; h="$(head_of)"; stable code.txt two green >/dev/null; follow
ok "wrong branch: nothing merged, told" '[ "$(head_of)" = "${h}" ] && grep -q "not o-dgo" "${STUB}/notices"'

# 24. another cycle holds the lock: this one leaves at once and writes nothing
fresh; stable code.txt two green >/dev/null; mkdir -p "${O}/data/.locks"
flock "${O}/data/.locks/follow" sleep 60 & hp=$!; sleep 0.5; follow; done_job
ok "locked: leaves at once, nothing written" 'grep -q "another follow cycle is running" "${T}/out" && [ ! -e "${O}/data/follow/state" ]'

# 25. a day of cycles put off (here: no gate readable), with no failure open: the owner is told once
fresh; stable code.txt two >/dev/null; follow; DGO_FOLLOW_STALE_S=0 follow; DGO_FOLLOW_STALE_S=0 follow
ok "put off for a day: told once" '[ "$(notices)" = 1 ] && grep -q "יותר מיממה" "${STUB}/notices"'

# 26. the load is no ceiling (C2). It used to be one (DGO-1299: the HP sat above its 6 CPUs all day and never took a
# green dgo-stable), and each office then declared its own, until the HP's 24 was itself under its working load. An
# office's old declaration is unread: 0 in .env and in the environment — every load over it — still takes, unsaid.
fresh; g="$(stable code.txt two green)"
printf 'DGO_FOLLOW_MAX_LOAD=0\n' >> "${O}/.env"; DGO_FOLLOW_MAX_LOAD=0 follow
ok "a high load never skips: an old ceiling of 0, in .env and the environment, is unread — taken" \
   'has "${g}" && [ "$(runs)" = "take " ] && ! grep -q "skipped load" "${O}/data/follow/log" && ! grep -q MAX_LOAD "${T}/out"'
fresh; printf 'DGO_FOLLOW_MAX_LOAD=abc\n' >> "${O}/.env"; DGO_FOLLOW_MAX_LOAD= follow
ok "…and nothing is said of it, not even when it is no number" '! grep -q "is not a number" "${T}/out"'

# 27. the line itself (DGO-1895: batches 66–68 queued 37 h and more behind the Dell's one runner, offline, said only in a
#     coordinator's notes): a gates run of dgo-stable queued over an hour is told ONCE, in a row of its own, and closed
#     once none waits that long; an API that cannot be read tells and closes nothing
fresh; stable code.txt two >/dev/null; q="$(origin_of dgo-stable)"
printf '30|1|%s|2026-11-15 09:30|portable-ssd\n' "${q}" > "${STUB}/line"; follow
ok "the line: a run queued 30 min is not told" '[ "$(notices)" = 0 ] && [ -z "$(st LINE_TOLD)" ]'
printf '2245|3|%s|2026-11-13 19:31|portable-ssd\n' "${q}" > "${STUB}/line"; follow
ok "the line: queued 37 h behind an offline runner — rung once, in a row of its own, naming it" \
   '[ "$(notices)" = 1 ] && grep -q "^error | קו השחרור עומד: שרת הבדיקות כבוי (portable-ssd) — test | 3 gates-hosted.yml run(s) of dgo-stable have a job waiting for a runner, the oldest (.*) since 2026-11-13 19:31 UTC; offline: portable-ssd\. .* | line:test$" "${STUB}/notices" && [ "$(st LINE_TOLD)" = "error-off ${q}" ]'
ok "…its English twin names the runner too (DGO-3313)" \
   'twinned && grep -q "^error | The release line is stuck: the test server is off (portable-ssd) — test |  | line:test$" "${STUB}/notices_en"'
follow
ok "…not told again while it waits" '[ "$(notices)" = 1 ]'
rm -f "${STUB}/line"; follow
ok "…an API that cannot be read neither tells nor closes" '[ "$(notices)" = 1 ] && [ "$(st LINE_TOLD)" = "error-off ${q}" ]'
printf '0|0|||portable-ssd\n' > "${STUB}/line"; follow
ok "…none waits but the runner is still listed offline (GitHub ends a job after 24 h): not closed" '[ "$(notices)" = 1 ] && [ "$(st LINE_TOLD)" = "error-off ${q}" ]'
: > "${STUB}/line"; follow
ok "…closed once none waits: info, the same row" '[ "$(notices)" = 2 ] && tail -1 "${STUB}/notices" | grep -q "^info | קו השחרור זז שוב — test | .* | line:test$" && [ -z "$(st LINE_TOLD)" ]'
follow
ok "…and closed once" '[ "$(notices)" = 2 ]'
# 27b. the notice centre down: not marked told, so the next cycle tells it. No runner listed offline (it may only be busy:
#      gates-hosted.yml drains a mac-dgo proof first) → shown, not rung, until 3 × the ceiling; then rung, once
fresh; stable code.txt two >/dev/null; q="$(origin_of dgo-stable)"; printf '90|1|%s|2026-11-15 08:30|\n' "${q}" > "${STUB}/line"
touch "${STUB}/notify.fail"; follow
ok "the line, the notice centre down: not marked told" '[ "$(notices)" = 0 ] && [ -z "$(st LINE_TOLD)" ]'
rm -f "${STUB}/notify.fail"; follow
ok "…told by the next cycle; no runner known offline at 90 min: shown, not rung" \
   '[ "$(notices)" = 1 ] && grep -q "^warning | קו השחרור ממתין לשרת בדיקות — test | .* since 2026-11-15 08:30 UTC\. Until .* | line:test$" "${STUB}/notices" && [ "$(st LINE_TOLD)" = "warning ${q}" ]'
printf '150|1|%s|2026-11-15 08:30|\n' "${q}" > "${STUB}/line"; follow
ok "…still under 3 × 60 min: not told again" '[ "$(notices)" = 1 ]'
printf '180|1|%s|2026-11-15 08:30|\n' "${q}" > "${STUB}/line"; follow; follow
ok "…at 3 × 60 min: rung, once" '[ "$(notices)" = 2 ] && tail -1 "${STUB}/notices" | grep -q "^error | קו השחרור ממתין לשרת בדיקות — test | " && [ "$(st LINE_TOLD)" = "error ${q}" ]'
printf '200|1||2026-11-15 08:30|\n' > "${STUB}/line"; printf 'LINE_TOLD=\n' >> "${O}/data/follow/state"; follow; follow
ok "…a reply with no commit (an empty field stays empty) is still marked told: rung once, not every cycle" \
   '[ "$(notices)" = 3 ] && tail -1 "${STUB}/notices" | grep -q "the oldest () since 2026-11-15 08:30 UTC\. " && [ "$(st LINE_TOLD)" = "error " ]'
# 27c. a dry run tells nothing; a minutes field that is no number is no wait; the ceiling is declared, a typo said
fresh; stable code.txt two >/dev/null; printf '90|1|%s|2026-11-15 08:30|\n' "$(origin_of dgo-stable)" > "${STUB}/line"; follow --dry-run
ok "the line, dry run: nothing told or written" '[ "$(notices)" = 0 ] && [ ! -e "${O}/data/follow/state" ]'
printf 'x|1|%s|2026-11-15 08:30|\n' "$(origin_of dgo-stable)" > "${STUB}/line"; follow
ok "the line, minutes not a number: not told" '[ "$(notices)" = 0 ]'
printf '90|1|%s|2026-11-15 08:30|\n' "$(origin_of dgo-stable)" > "${STUB}/line"
printf 'DGO_FOLLOW_LINE_WAIT_MIN=120\n' >> "${O}/.env"; follow
ok "the line, a ceiling of 120 min in .env: 90 min not told" '[ "$(notices)" = 0 ]'
DGO_FOLLOW_LINE_WAIT_MIN=09 follow
ok "the line, a ceiling that is no 1–99999: said, and 60 applies" '[ "$(notices)" = 1 ] && grep -q "is not 1–99999 minutes — 60 applies" "${T}/out"'
fresh; stable code.txt two >/dev/null; printf '90|1|%s|2026-11-15 08:30|\n' "$(origin_of dgo-stable)" > "${STUB}/line"
printf 'DGO_FOLLOW_LINE_WAIT_MIN=120   # two hours\n' >> "${O}/.env"; follow
ok "the line, a ceiling with a trailing comment in .env: held, not said" '[ "$(notices)" = 0 ] && ! grep -q "is not 1–99999" "${T}/out"'

# 27d. the REAL line_wait, on GitHub's replies (gh_api's DGO_FOLLOW_GH_CMD): a run is read by its JOBS — one in progress
#      whose decide finished waits too (its gates job queued behind the one runner), and a re-run counts from its new
#      job, not its run's first created_at; an old registration offline beside a working runner is no outage; a job list
#      that cannot be read tells and closes nothing; the row closes only once nothing waits AND no runner is off
ago() { date -u -d "-$1 min" +%Y-%m-%dT%H:%M:%SZ; }
B=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb; C=cccccccccccccccccccccccccccccccccccccccc
runners() { printf '{"runners":[{"name":"portable-ssd","status":"%s"},{"name":"old-mac","status":"offline"}]}' "$1" > "${STUB}/gh/runners"; }
gh_case() {   # <portable-ssd: online|offline> — run 11 done, run 12 in progress (gates queued 100 min), run 13 a re-run (job 10 min)
  mkdir -p "${STUB}/gh"
  printf '{"workflow_runs":[{"id":13,"status":"queued","head_sha":"%s","created_at":"%s"},{"id":12,"status":"in_progress","head_sha":"%s","created_at":"%s"},{"id":11,"status":"completed","head_sha":"aaaa","created_at":"%s"}]}' \
    "${C}" "$(ago 2880)" "${B}" "$(ago 105)" "$(ago 300)" > "${STUB}/gh/runs"
  printf '{"jobs":[{"name":"decide","status":"completed","created_at":"%s"},{"name":"gates","status":"queued","created_at":"%s"}]}' "$(ago 105)" "$(ago 100)" > "${STUB}/gh/jobs-12"
  printf '{"jobs":[{"name":"decide","status":"queued","created_at":"%s"}]}' "$(ago 10)" > "${STUB}/gh/jobs-13"
  runners "$1"
}
gh_follow() { DGO_FOLLOW_LINE_CMD= DGO_FOLLOW_GH_CMD="${T}/bin/gh" follow; }
fresh; stable code.txt two >/dev/null; gh_case online; gh_follow
ok "the real line_wait: an in-progress run's queued job counts, a re-run from its new job — the oldest is 100 min; an old registration offline beside a working runner: shown, not rung" \
   '[ "$(notices)" = 1 ] && grep -q "^warning | קו השחרור ממתין לשרת בדיקות — test | 2 gates-hosted.yml run(s) of dgo-stable have a job waiting for a runner, the oldest (bbbbbbbb*) since " "${STUB}/notices" && ! grep -q "offline:" "${STUB}/notices"'
gh_case offline; gh_follow
ok "…no runner online: rung, naming them" '[ "$(notices)" = 2 ] && tail -1 "${STUB}/notices" | grep -q "^error | קו השחרור עומד: שרת הבדיקות כבוי (portable-ssd,old-mac) — test | .*; offline: portable-ssd,old-mac\. "'
gh_case online; rm -f "${STUB}/gh/jobs-12"; gh_follow
ok "…a job list that cannot be read: nothing told or closed (not read as «only the 10-min job waits»)" '[ "$(notices)" = 2 ] && [ "$(st LINE_TOLD)" = "error-off ${B}" ]'
printf '{"workflow_runs":[{"id":11,"status":"completed","head_sha":"aaaa","created_at":"%s"}]}' "$(ago 300)" > "${STUB}/gh/runs"; runners offline; gh_follow
ok "…every run done but no runner online (GitHub ended the waiting jobs): not closed" '[ "$(notices)" = 2 ] && [ "$(st LINE_TOLD)" = "error-off ${B}" ]'
rm -f "${STUB}/gh/runners"; gh_follow
ok "…the row named runners and this time they cannot be listed: not closed (one failed lookup is no runner back)" '[ "$(notices)" = 2 ] && [ "$(st LINE_TOLD)" = "error-off ${B}" ]'
runners online; gh_follow
ok "…a runner online again and nothing waits: closed, the same row" '[ "$(notices)" = 3 ] && tail -1 "${STUB}/notices" | grep -q "^info | קו השחרור זז שוב — test | .* | line:test$" && [ -z "$(st LINE_TOLD)" ]'
gh_follow
ok "…and nothing listed once closed and none waits" '[ "$(notices)" = 3 ]'
fresh; stable code.txt two >/dev/null; gh_case online; printf '{"runners":[]}' > "${STUB}/gh/runners"; gh_follow
ok "…no runner registered at all (GitHub removes one offline 14 days): rung, said as that" '[ "$(notices)" = 1 ] && grep -q "^error | קו השחרור עומד: שרת הבדיקות כבוי (none registered) — test | .*; offline: none registered\. " "${STUB}/notices"'

# 28. the cycle's own git never starts git's gc or maintenance (C2): on 2026-11-28 the HP's fetch started a detached
#     `git gc --auto`, the cycle's container exited under it, and .git/HEAD.lock stayed — no commit there for 19 minutes.
#     A git on PATH that writes down its arguments: every call on the checkout carries both, the fetch and the merge too.
mkdir -p "${T}/gitlog"
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\nexec "%s" "$@"\n' "${T}/gitargs" "$(command -v git)" > "${T}/gitlog/git"
chmod +x "${T}/gitlog/git"
fresh; g="$(stable code.txt two green)"; rm -f "${T}/gitargs"; PATH="${T}/gitlog:${PATH}" follow
ok "the cycle's git runs with gc.auto=0 and maintenance.auto=false: every call on the checkout, its fetch and merge too" \
   'has "${g}" && w="$(grep -F -- "-C ${O} " "${T}/gitargs")" && grep -q -- "-C ${O} fetch " <<<"${w}" && grep -q -- "-C ${O} merge " <<<"${w}" && ! grep -vF -- "-c gc.auto=0 -c maintenance.auto=false" <<<"${w}" | grep -q .'

# ── a declared hold (DGO-2126) ─────────────────────────────────────────────────────────────────────
# 29. A HELD OFFICE TAKES NOTHING. A client office was held only by emptying DGO_FOLLOW, and `status` then said «not
#     following», as for an office never set up. .env DGO_FOLLOW_HOLD=<reason>[ until <UTC ISO>] holds it now: a green
#     target ahead is not fetched, merged, run or rebuilt; the heal goes on; the cycle's line says held; the log and a
#     row of its own in the notice centre are told once, not every cycle — again only when the hold says something new.
fresh; b="$(git -C "${O}" rev-parse refs/remotes/origin/dgo-stable)"; h="$(head_of)"; g="$(stable code.txt two green)"
printf "DGO_FOLLOW_HOLD='release 0.3.4 window'\n" >> "${O}/.env"; follow
ok "held: a green target ahead is not fetched, merged or run; the heal goes on" \
   '[ "$(head_of)" = "${h}" ] && [ "$(git -C "${O}" rev-parse refs/remotes/origin/dgo-stable)" = "${b}" ] && [ "$(runs)" = "" ] && [ "$(cat "${STUB}/heals" 2>/dev/null)" = heal ]'
ok "held: the cycle says it, and its line is «held», with the hold for the herd" \
   'grep -q "held: release 0.3.4 window (by hand)" "${T}/out" && [ "$(st LAST_RESULT)" = held ] && [ "$(st LAST_DETAIL)" = "release 0.3.4 window (by hand)" ] && [ "$(st HOLD)" = "release 0.3.4 window" ] && [ -z "$(st HOLD_UNTIL)" ]'
ok "held: told once, in a row of its own, and once in the log" \
   '[ "$(notices)" = 1 ] && grep -q "^info | העדכון העצמי מושהה — test | held: release 0.3.4 window (by hand)\. .* | hold:test$" "${STUB}/notices" && [ "$(grep -c "held: release 0.3.4 window (by hand)$" "${O}/data/follow/log")" = 1 ]'
follow; follow
ok "held: two more cycles — nothing taken, nothing said again" \
   '[ "$(head_of)" = "${h}" ] && [ "$(runs)" = "" ] && [ "$(notices)" = 1 ] && [ "$(grep -c "held:" "${O}/data/follow/log")" = 1 ] && [ "$(st LAST_RESULT)" = held ]'
sed -i "s/^DGO_FOLLOW_HOLD=.*/DGO_FOLLOW_HOLD='release 0.3.5 window'/" "${O}/.env"; follow
ok "held, its reason changed: said again, once, in the same row" \
   '[ "$(notices)" = 2 ] && tail -1 "${STUB}/notices" | grep -q "held: release 0.3.5 window (by hand)\. .* | hold:test$" && [ "$(grep -c "held:" "${O}/data/follow/log")" = 2 ] && [ "$(head_of)" = "${h}" ]'
# 29a. …the notice centre down: not marked told, so the next cycle tells it; the log said it once
fresh; printf "DGO_FOLLOW_HOLD='quiet week'\n" >> "${O}/.env"; : > "${STUB}/notify.fail"; follow; rm -f "${STUB}/notify.fail"; follow
ok "held, the notice centre down: told by the next cycle, the log said it once" \
   '[ "$(notices)" = 1 ] && grep -q "| hold:test$" "${STUB}/notices" && [ "$(grep -c "held: quiet week (by hand)$" "${O}/data/follow/log")" = 1 ]'
# 29b. a client office on the public release (5a's shape: DGO_FOLLOW IS DGO_BRANCH): origin's new version is not taken
fresh; sed -i 's/^DGO_FOLLOW=.*/DGO_FOLLOW=o-dgo/' "${O}/.env"; git -C "${O}" remote set-url --push origin "${T}/no-right.git"
git clone -q -b o-dgo "${T}/origin.git" "${T}/peer"
( cd "${T}/peer" && printf 'v\n' > version.txt && git add version.txt && git commit -qm "version one" && git push -q origin o-dgo )
h="$(head_of)"; printf "DGO_FOLLOW_HOLD='the client deploys by hand'\n" >> "${O}/.env"; follow
ok "held, a client office on the public release: its new version is not fetched or taken" \
   '[ "$(head_of)" = "${h}" ] && [ "$(git -C "${O}" rev-parse refs/remotes/origin/o-dgo)" = "${h}" ] && [ "$(runs)" = "" ] && [ "$(st LAST_RESULT)" = held ]'
# 29c. `until`: a time to come holds, said with its end; a time that passed holds no more, and the green target is taken;
#      a hold said before whose time then passed is said ended once, its row closed, and the take is in that same cycle
fresh; g="$(stable code.txt two green)"; printf "DGO_FOLLOW_HOLD='release window until 2099-01-01T00:00Z'\n" >> "${O}/.env"; follow
ok "until a time to come: held, its end said" \
   '[ "$(head_of)" = "$(origin_of o-dgo)" ] && [ "$(runs)" = "" ] && [ "$(st LAST_DETAIL)" = "release window (until 2099-01-01T00:00Z)" ] && [ "$(st HOLD_UNTIL)" = 2099-01-01T00:00Z ]'
sed -i 's/2099-01-01/2020-01-01/' "${O}/.env"; follow
ok "…its time passed: ended in the log once, its row closed, and the green target taken in the same cycle" \
   'has "${g}" && [ "$(runs)" = "take " ] && [ "$(grep -c "hold ended: release window (until 2099-01-01T00:00Z) — its time passed (until 2020-01-01T00:00Z)$" "${O}/data/follow/log")" = 1 ] && grep -q "^info | המשרד מתעדכן שוב לבד — test | hold ended: release window (until 2099-01-01T00:00Z) — its time passed .* | hold:test$" "${STUB}/notices" && [ -z "$(st HOLD)" ] && [ -z "$(st HOLD_TOLD)" ]'
fresh; g="$(stable code.txt two green)"; printf "DGO_FOLLOW_HOLD='release window until 2020-01-01T00:00Z'\n" >> "${O}/.env"; follow
ok "until a time that passed, never said: no hold — taken, nothing said of it" \
   'has "${g}" && [ "$(st LAST_RESULT)" = took ] && ! grep -q "hold" "${O}/data/follow/log" && ! grep -q "| hold:test$" "${STUB}/notices"'
fresh; g="$(stable code.txt two green)"; printf "DGO_FOLLOW_HOLD='release until tomorrow'\n" >> "${O}/.env"; follow
ok "an until that is no time: held by hand, and said" \
   '[ "$(head_of)" = "$(origin_of o-dgo)" ] && [ "$(runs)" = "" ] && grep -q "held: release (by hand: its until «tomorrow» is no UTC ISO time)" "${T}/out"'
# 29d. `status` names the hold beside DGO_FOLLOW: a held office is visibly not one that does not follow
fresh; u="$(date -u -d '+5 hours 30 minutes' '+%Y-%m-%dT%H:%MZ')"
printf "DGO_FOLLOW_HOLD='release 0.3.4 window until %s'\n" "${u}" >> "${O}/.env"; follow status
ok "status: a hold with an end — its reason, its end, the hours left, on the line after DGO_FOLLOW" \
   'grep -A1 "declared: DGO_FOLLOW=dgo-stable " "${T}/out" | grep -q "^\[follow\] hold: release 0.3.4 window — until ${u} (5 h left)$"'
sed -i '/^DGO_FOLLOW_HOLD=/d' "${O}/.env"; printf 'DGO_FOLLOW_HOLD=the client deploys by hand # DGO-2126\n' >> "${O}/.env"; follow status
ok "status: a hold by hand (written bare, with a comment)" 'grep -q "^\[follow\] hold: the client deploys by hand — by hand$" "${T}/out"'
sed -i '/^DGO_FOLLOW_HOLD=/d' "${O}/.env"; printf "DGO_FOLLOW_HOLD='old window until 2020-01-01T00:00Z'\n" >> "${O}/.env"; follow status
ok "status: a hold whose time passed is said ended, not held" \
   'grep -q "hold: ended at 2020-01-01T00:00Z — «old window» holds no more" "${T}/out" && ! grep -q "— until\|— by hand" "${T}/out"'
sed -i '/^DGO_FOLLOW_HOLD=/d' "${O}/.env"; follow status
ok "status: no hold, no hold line" '! grep -q "hold" "${T}/out"'
# 29e. the verbs. `hold` writes the key through lib.sh's .env writer (quoted, so a shell that sources .env reads one
#      value) and reads it back; the cycle then holds; `release` removes it, .env byte for byte as it was, and the next
#      cycle says the hold ended and takes. `release` with no hold says so and changes nothing; a hold that could not be
#      read back as written (an end that passed or is no time, a quote in the reason) is refused before .env is written.
fresh; chmod 600 "${O}/.env"; cp -p "${O}/.env" "${T}/env.before"; u="$(date -u -d '+3 hours' '+%Y-%m-%dT%H:%MZ')"
want="DGO_FOLLOW_HOLD='release 0.3.4 window until ${u}'"
follow hold "release 0.3.4 window" --until "${u}"
ok "hold: the key written once, quoted; the rest of .env as it was, its mode kept; said" \
   '[ "$(grep -c "^DGO_FOLLOW_HOLD=" "${O}/.env")" = 1 ] && grep -qxF "${want}" "${O}/.env" && [ "$(grep -v "^DGO_FOLLOW_HOLD=" "${O}/.env")" = "$(cat "${T}/env.before")" ] && [ "$(stat -c %a "${O}/.env")" = 600 ] && grep -q "follow: held — release 0.3.4 window (until ${u}), written to .env as DGO_FOLLOW_HOLD\." "${T}/out"'
g="$(stable code.txt two green)"; follow
ok "hold: the cycle reads what the verb wrote — held, nothing taken" '[ "$(head_of)" = "$(origin_of o-dgo)" ] && [ "$(runs)" = "" ] && [ "$(st LAST_DETAIL)" = "release 0.3.4 window (until ${u})" ]'
follow release
ok "release: the key removed, .env byte for byte as before, its mode kept; said" \
   'cmp -s "${O}/.env" "${T}/env.before" && [ "$(stat -c %a "${O}/.env")" = 600 ] && grep -q "follow: released — the hold «release 0.3.4 window (until ${u})» is removed from .env" "${T}/out"'
follow
ok "release: the next cycle says the hold ended, once, closes its row, and takes" \
   'has "${g}" && [ "$(grep -c "hold ended: release 0.3.4 window (until ${u}) — released$" "${O}/data/follow/log")" = 1 ] && grep -q "^info | המשרד מתעדכן שוב לבד — test | hold ended: release 0.3.4 window (until ${u}) — released\. .* | hold:test$" "${STUB}/notices"'
cp -p "${O}/.env" "${T}/env.after"; touch -d '2020-01-01' "${O}/.env"; m="$(stat -c %Y "${O}/.env")"; follow release
ok "release with no hold: says so, changes nothing" \
   'grep -q "follow: no hold is declared — nothing changed" "${T}/out" && cmp -s "${O}/.env" "${T}/env.after" && [ "$(stat -c %Y "${O}/.env")" = "${m}" ]'
follow hold "x" --until 2020-01-01T00:00Z; rc=$?
ok "hold with an end that passed: refused, .env unchanged" \
   '[ "${rc}" != 0 ] && grep -q "NOTHING was held — its end, 2020-01-01T00:00Z, has passed" "${T}/out" && cmp -s "${O}/.env" "${T}/env.after"'
follow hold "y" --until tomorrow; rc=$?
ok "hold with an end that is no time: refused, .env unchanged" \
   '[ "${rc}" != 0 ] && grep -q "«tomorrow» is no UTC ISO time" "${T}/out" && cmp -s "${O}/.env" "${T}/env.after"'
follow hold "the client's request"; rc=$?
ok "hold with a quote in its reason: refused, .env unchanged" \
   '[ "${rc}" != 0 ] && grep -q "NOTHING was held — a reason is words on one line" "${T}/out" && cmp -s "${O}/.env" "${T}/env.after"'
# 29f. a dry run of a held office says it and writes nothing
fresh; printf "DGO_FOLLOW_HOLD='quiet'\n" >> "${O}/.env"; follow --dry-run
ok "held, dry run: said, nothing written or told" 'grep -q "held: quiet (by hand)" "${T}/out" && [ ! -e "${O}/data/follow/state" ] && [ "$(notices)" = 0 ]'
# 29g. the days a hold held are no cycles «put off» (25's row): a cycle put off after it counts from the hold's end
fresh; stable code.txt two >/dev/null; mkdir -p "${O}/data/follow"
printf 'CURRENT_EPOCH=%s\n' "$(( $(date +%s) - 3 * 86400 ))" > "${O}/data/follow/state"
printf "DGO_FOLLOW_HOLD='three days'\n" >> "${O}/.env"; follow; sed -i '/^DGO_FOLLOW_HOLD=/d' "${O}/.env"; DGO_FOLLOW_STALE_S=3600 follow
ok "after a hold: a cycle put off is not told the office fell behind across the hold" \
   '[ "$(st LAST_RESULT)" = skipped ] && ! grep -q "יותר מיממה" "${STUB}/notices"'

fi
# (each part says its own count below; the gate's file sums its two and fails on either)
echo
[ "${fails}" = 0 ] && echo "test_follow: all passed" || echo "test_follow: ${fails} FAILED"
exit $((fails > 0))
