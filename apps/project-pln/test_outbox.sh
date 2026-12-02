#!/usr/bin/env bash
# test_outbox.sh — the outbox of DGO-1100 / any-201, against stand-ins for docker and for Plane.
#
# What is proved here, with the REAL hooks/tasks, hooks/plan, where.sh and outbox.py in a scratch copy of
# the repo's layout (no Docker, no Plane, no Mac, no HP):
#   1. a write with NO path is kept, and the reply says «בתור, N ממתין» (never a failure);
#   2. a write that dies on the NETWORK is kept the same way;
#   3. when a path is back, the queue goes out once, in the order it was written;
#   4. a read with no path answers «לא מחובר מאז …» and no data at all;
#   5. a send that fails keeps its entry, in its place (order is the contract).
#
#   bash apps/project-pln/test_outbox.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
mkdir -p "${T}/scripts" "${T}/apps/project-pln/hooks" "${T}/apps/project-pln/plans" \
         "${T}/apps/computers" "${T}/.generated/registry"
for f in hooks/tasks hooks/plan where.sh outbox.py; do
  tr -d '\r' < "${HERE}/${f}" > "${T}/apps/project-pln/${f}"
done
printf 'workspace:\n  slug: bina\n' > "${T}/apps/project-pln/bootstrap.yaml"
: > "${T}/apps/project-pln/tasks.py"          # the applier's body is never reached: dcx is a stand-in
printf 'apps:\n  project-pln: hp-laptop\n' > "${T}/apps/computers/herd.yaml"
printf 'plan: {}\n' > "${T}/apps/project-pln/plans/x.yaml"
: > "${T}/apps/project-pln/plan.py"      # idem: the plan applier is never reached
LOG="${T}/calls.log"; : > "${LOG}"
# ── the stand-ins ────────────────────────────────────────────────────────────────────────────────
cat > "${T}/scripts/lib.sh" <<'EOF'
say()  { echo "[bbox] $*"; }
c0=""; c1=""; cr=""; cg=""; cy=""; DN=vps1
npath() { printf '%s' "$1"; }
read_env() { grep -E "^$1=" "${REPO_ROOT}/.env" 2>/dev/null | head -1 | cut -d= -f2-; }
running() { [ "${STUB_RUNNING:-0}" = 1 ]; }            # a local project-pln container?
dcx() {                                                # every call is answered, from STUB_*_RC
  echo "dcx $*" >> "${STUB_LOG}"
  case " $* " in *"python3 -c"*) return "${STUB_PROBE_RC:-0}" ;; esac   # where.sh's reachability probe
  case " $* " in *" sh -c "*) return 0 ;; esac                          # an attach's file streamed in
  case " $* " in *"python3 - "*) [ -z "${STUB_DCX_SAY:-}" ] || echo "${STUB_DCX_SAY}" ;; esac   # the applier's words
  return "${STUB_DCX_RC:-0}"                                            # the applier in the container
}
EOF
cat > "${T}/dgo" <<'EOF'
#!/usr/bin/env bash
echo "dgo $*" >> "${STUB_LOG}"
[ "${STUB_BBOX_RC:-0}" = 0 ] || { echo "  [project-pln] Plane refused (HTTP 500)" >&2; exit "${STUB_BBOX_RC}"; }
case " $* " in *" attach "*)                           # an attach Plane answers by refusing part of it
  [ -z "${STUB_ATTACH_RC:-}" ] || { echo "  [project-pln] mock.html: NOT attached — Plane refused it (HTTP 400)" >&2; exit "${STUB_ATTACH_RC}"; } ;;
esac
echo "  [project-pln] did $*"
EOF
chmod +x "${T}/dgo"
FAILS=0
UNSET_SESSION=()
while IFS= read -r v; do
  case "${v}" in DSH_*) UNSET_SESSION+=(-u "${v}") ;; esac
done < <(env | cut -d= -f1)
clean() { "${T}/apps/project-pln/hooks/tasks" flush >/dev/null 2>&1; rm -rf "${T}/.state"; : > "${LOG}"; }
run() {   # run <name> <want exit> <want in output> <must not be in output|-> -- <hook args…>
  local name="$1" want="$2" must="$3" mustnot="$4"; shift 5
  out="$(cd "${T}" && env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR \
         -u PLN_OUTBOX_REPLAY STUB_LOG="${LOG}" STUB_RUNNING="${RUNNING:-0}" \
         STUB_PROBE_RC="${PROBE_RC:-0}" STUB_DCX_RC="${DCX_RC:-0}" STUB_BBOX_RC="${BBOX_RC:-0}" \
         STUB_DCX_SAY="${DCX_SAY:-}" STUB_ATTACH_RC="${ATTACH_RC:-}" bash "${T}/apps/project-pln/hooks/tasks" "$@" 2>&1)"; rc=$?
  if [ "${rc}" = "${want}" ] && { [ -z "${must}" ] || printf '%s' "${out}" | grep -qF -- "${must}"; } \
     && { [ "${mustnot}" = "-" ] || ! printf '%s' "${out}" | grep -qF -- "${mustnot}"; }; then
    echo "PASS  ${name}"
  else
    echo "FAIL  ${name}: exit ${rc} (want ${want}), wanted «${must}»${mustnot:+ and not «${mustnot}»} in:"
    printf '%s\n' "${out}" | sed 's/^/        /'
    FAILS=$((FAILS + 1))
  fi
}
entries() { ls "${T}/.state/outbox/project-pln/pending" 2>/dev/null | wc -l | tr -d ' '; }

# ── 1. no path at all: the writes are kept, in order, and the reply says how many wait ─────────────
clean
run "no path: comment kept, «בתור, 1 ממתין», exit 0" 0 "בתור, 1 ממתין" - -- comment DGO-1 "first"
run "no path: a second write, «בתור, 2 ממתין»"       0 "בתור, 2 ממתין" - -- comment DGO-1 "second"
run "no path: start kept too"                        0 "בתור, 3 ממתין" - -- start DGO-1
[ "$(entries)" = 3 ] && echo "PASS  no path: three entries in the outbox" \
  || { echo "FAIL  no path: $(entries) entries, wanted 3"; FAILS=$((FAILS + 1)); }

# ── 4. a read with no path: «offline since …», and no data at all ───────────────────────────────────
run "no path: a read says «לא מחובר מאז», not a failure of its own" 1 "לא מחובר מאז" "the title" -- show DGO-1
run "no path: a read never answers from a stale copy" 1 "אין תשובה חיה" - -- list --project DGO

# ── 3. the path is back: the queue goes out once, in order — and nothing is sent twice ──────────────
RUNNING=1 run "path back: the write itself succeeds" 0 "" - -- comment DGO-1 "live"
grep -c '^dgo project-pln tasks' "${LOG}" | grep -qx 3 && echo "PASS  path back: three queued writes replayed" \
  || { echo "FAIL  path back: $(grep -c '^dgo project-pln tasks' "${LOG}") replayed, wanted 3"; FAILS=$((FAILS + 1)); }
order="$(grep '^dgo project-pln tasks' "${LOG}" | sed 's/.*tasks //' | tr '\n' '|')"
[ "${order}" = "comment DGO-1 first|comment DGO-1 second|start DGO-1|" ] \
  && echo "PASS  path back: in the order it was written, before this run's own write" \
  || { echo "FAIL  path back: order was «${order}»"; FAILS=$((FAILS + 1)); }
[ "$(entries)" = 0 ] && echo "PASS  path back: the outbox is empty" \
  || { echo "FAIL  path back: $(entries) still waiting"; FAILS=$((FAILS + 1)); }
: > "${LOG}"
RUNNING=1 run "path back: a second run sends nothing again" 0 "" "did project-pln tasks comment" -- show DGO-1
[ "$(grep -c '^dgo' "${LOG}")" = 0 ] && echo "PASS  exactly once: an empty queue sends nothing" \
  || { echo "FAIL  exactly once: $(grep -c '^dgo' "${LOG}") calls on an empty queue"; FAILS=$((FAILS + 1)); }
[ -s "${T}/.state/outbox/project-pln/last-seen" ] && echo "PASS  «offline since» is measured: last-seen is written" \
  || { echo "FAIL  last-seen was not written"; FAILS=$((FAILS + 1)); }

# ── 5. a send that fails keeps its entry, first in line (order is the contract) ─────────────────────
clean
run "queue while offline (1)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "a"
run "and one more"            0 "בתור, 2 ממתין" - -- comment DGO-1 "b"
BBOX_RC=1 RUNNING=1 run "a failing send is reported, not lost" 0 "נשאר בתור, 2 ממתין" - -- show DGO-1
[ "$(entries)" = 2 ] && echo "PASS  a failed replay keeps both entries" \
  || { echo "FAIL  a failed replay left $(entries)"; FAILS=$((FAILS + 1)); }

# ── 2. a write that dies on the NETWORK (the door answered, then dropped) is kept as well ───────────
clean
DCX_RC=0 run "dead door mid-write: the applier's network error is caught" 0 "" - -- comment DGO-1 "x"
rm -rf "${T}/.state"
printf '' > "${T}/apps/project-pln/stub.env"
# the applier's own words when the network died (tasks.py: `{"error": "URLError: …"}`, code -1)
cat > "${T}/apps/project-pln/tasks.py" <<'EOF'
import sys
sys.stderr.write("[project-pln] URLError: <urlopen error [Errno 111] Connection refused>\n")
EOF
DCX_RC=1 run "network death mid-write: kept, not failed" 0 "בתור, 1 ממתין" - -- comment DGO-1 "y"

# ── 7. an ATTACH that Plane did not answer is kept by the caller's own path, so its replay finds the copy.
#       Queuing the staged path (/tmp/plane-attach-<pid>/…, removed after the run) failed every replay and
#       held the office's whole queue behind it (vps1, 2026-11-08 → 11-09).
clean
printf 'model\n' > "${T}/loans-model.md"
RUNNING=1 DCX_RC=1 DCX_SAY="URLError: <urlopen error timed out>" \
  run "attach, Plane did not answer: kept, not failed" 0 "בתור, 1 ממתין" - -- attach DGO-1 "${T}/loans-model.md"
entry="$(ls -d "${T}/.state/outbox/project-pln/pending/"*/ 2>/dev/null | head -1)"
args="$(python3 -c 'import json,sys; print("|".join(json.load(open(sys.argv[1]))["args"]))' "${entry}entry.json" 2>/dev/null)"
# the copy keeps the file's OWN name (files/<i>/<name>): the replay lands as «loans-model.md», not «0-loans-model.md»,
# and so it can see the files that landed before the line went down (DGO-1628's second reader)
case "${args}" in
  "attach|DGO-1|${entry}files/0/loans-model.md")
    echo "PASS  attach: kept with its copy's path, not the staged one, under its own name" ;;
  *) echo "FAIL  attach: queued args «${args:-no entry}»"; FAILS=$((FAILS + 1)) ;;
esac
: > "${LOG}"
RUNNING=1 run "attach: the replay names the copy" 0 "" - -- flush
grep -q "^dgo project-pln tasks attach DGO-1 .*/files/0/loans-model.md" "${LOG}" \
  && ! grep -q 'plane-attach-' "${LOG}" \
  && echo "PASS  attach: the replay attaches the kept copy" \
  || { echo "FAIL  attach: replay line «$(grep '^dgo' "${LOG}" | head -1)»"; FAILS=$((FAILS + 1)); }

# ── 8. a replayed attach that Plane ANSWERED and refused in part (exit 4: a file of a type it takes not) is
#       said and leaves the queue — kept, it would fail at every replay and hold the office's every later write
#       behind it for good — and the next write still goes out (DGO-1628's second reader).
clean
printf '<!doctype html>\n' > "${T}/mock.html"
run "offline: an attach is kept" 0 "בתור, 1 ממתין" - -- attach DGO-1 "${T}/mock.html"
run "offline: a comment after it" 0 "בתור, 2 ממתין" - -- comment DGO-1 "after"
: > "${LOG}"
ATTACH_RC=4 RUNNING=1 run "a replay Plane refused in part is said, and leaves the queue" 0 "ולא יישלח שוב" - -- flush
[ "$(entries)" = 0 ] && grep -q '^dgo project-pln tasks comment DGO-1 after' "${LOG}" \
  && echo "PASS  a refused attach does not hold the queue: the comment behind it went out" \
  || { echo "FAIL  after a refused attach: $(entries) waiting, replayed «$(grep '^dgo' "${LOG}" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
# …and only an ATTACH may say so: a 4 from any other verb keeps its entry, as every other failure does
clean
run "offline: a comment is kept" 0 "בתור, 1 ממתין" - -- comment DGO-1 "kept"
BBOX_RC=4 RUNNING=1 run "a 4 from a comment is a failure: kept (flush exits 3, as for any failure)" 3 "נשאר בתור, 1 ממתין" - -- flush
[ "$(entries)" = 1 ] && echo "PASS  a 4 from another verb does not drop its write" \
  || { echo "FAIL  a 4 from a comment left $(entries) entries, wanted 1"; FAILS=$((FAILS + 1)); }

# ── a queued PLAN carries a copy of the plan file, and replays as `plan` ────────────────────────────
clean
out="$(cd "${T}" && env -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY STUB_LOG="${LOG}" \
      bash "${T}/apps/project-pln/hooks/plan" 'apps/project-pln/plans/x.yaml' --dry-run 2>&1)"; rc=$?
if [ "${rc}" = 0 ] && printf '%s' "${out}" | grep -qF "בתור, 1 ממתין"; then
  entry="$(ls -d "${T}/.state/outbox/project-pln/pending/"*/ | head -1)"
  if [ -n "${entry}" ] && [ -f "${entry}files/0/x.yaml" ]; then
    echo "PASS  plan: kept with a copy of the plan file"
  else
    echo "FAIL  plan: no copy of the plan file in ${entry:-the entry}"; FAILS=$((FAILS + 1))
  fi
else
  echo "FAIL  plan: exit ${rc}, output:"; printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
: > "${LOG}"
RUNNING=1 PROBE_RC=0 run "plan: replayed as a plan, once" 0 "" - -- flush
grep -q '^dgo project-pln plan .*/0/x.yaml --dry-run' "${LOG}" \
  && echo "PASS  plan: replay is «plan <the copy> --dry-run»" \
  || { echo "FAIL  plan: replay line «$(grep '^dgo' "${LOG}" | head -1)»"; FAILS=$((FAILS + 1)); }

# ── 6. a queued PLAN replayed through the REAL hook finishes: its own flush does not wait on the lock its
#       replay holds. The stand-in dgo above never runs the hook, so this hung only in production
#       (vps1, 2026-11-05: 75 minutes, every later write of the office behind it).
limited() {   # limited <seconds> <command…>: run in a group of its own, ended whole at the limit (exit 124)
  python3 -c '
import os, signal, subprocess, sys
p = subprocess.Popen(sys.argv[2:], start_new_session=True)
try:
    sys.exit(p.wait(timeout=float(sys.argv[1])))
except subprocess.TimeoutExpired:
    os.killpg(p.pid, signal.SIGKILL)
    sys.exit(124)' "$@"
}
clean
cp "${T}/dgo" "${T}/bbox.stand-in"            # put back after this case: the next one may want it
cat > "${T}/dgo" <<'EOF'
#!/usr/bin/env bash
echo "dgo $*" >> "${STUB_LOG}"
case "$1 ${2:-}" in
  "project-pln plan") shift 2; exec bash "$(dirname "$0")/apps/project-pln/hooks/plan" "$@" ;;
esac
echo "  [project-pln] did $*"
EOF
setup="$(cd "${T}" && env -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY -u PLN_BBOX STUB_LOG="${LOG}" \
         bash "${T}/apps/project-pln/hooks/plan" 'apps/project-pln/plans/x.yaml' --dry-run 2>&1)"
if ! printf '%s' "${setup}" | grep -qF "בתור, 1 ממתין"; then
  echo "FAIL  plan: the plan to replay was not queued:"; printf '%s\n' "${setup}" | sed 's/^/        /'
  FAILS=$((FAILS + 1))
else
  : > "${LOG}"
  # 120 s: a pass takes under a second, and a loaded office must not read as this hang
  out="$(cd "${T}" && limited 120 env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR \
         -u PLN_OUTBOX_REPLAY -u PLN_BBOX STUB_LOG="${LOG}" STUB_RUNNING=1 \
         bash "${T}/apps/project-pln/hooks/tasks" flush 2>&1)"; rc=$?
  if [ "${rc}" != 124 ] && grep -q '^dcx exec .*PLANE_PLAN_DRY_RUN' "${LOG}"; then
    echo "PASS  plan: a replay through the real hook reaches its applier (its own flush does not wait on the lock)"
  else
    echo "FAIL  plan: the replay through the real hook did not reach its applier (exit ${rc}; 124 = still waiting after 120 s):"
    printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
  fi
fi
mv "${T}/bbox.stand-in" "${T}/dgo"

# ── 9–11. nothing waits on the queue without end (DGO-2578): one replayed attach that never ended held every Plane
#          write of the HP for half an hour, because every verb flushes first and the replay had no time limit
slow_bbox() {   # slow_bbox <seconds>: a Plane that answers after <seconds>, its own child logged (it must die with it)
  cp "${T}/dgo" "${T}/bbox.stand-in"
  cat > "${T}/dgo" <<EOF
#!/usr/bin/env bash
echo "dgo \$*" >> "\${STUB_LOG}"
sleep $1 & echo "child \$!" >> "\${STUB_LOG}"; wait
echo "  [project-pln] did \$*"
EOF
  chmod +x "${T}/dgo"
}
flush_now() {   # flush_now [VAR=value…]: one `tasks flush` with a path to Plane, at most 90 s
  (cd "${T}" && limited 90 env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR \
     -u PLN_OUTBOX_REPLAY -u PLN_BBOX STUB_LOG="${LOG}" STUB_RUNNING=1 "$@" \
     bash "${T}/apps/project-pln/hooks/tasks" flush 2>&1)
}
alive() {   # alive <pid>: a process that runs — not gone, not a zombie waiting to be reaped
  local s; s="$(ps -o stat= -p "$1" 2>/dev/null | tr -d ' ')"; [ -n "${s}" ] && [ "${s#Z}" = "${s}" ]
}
child_of_log() { sed -n 's/^child //p' "${LOG}" | head -1; }
seen_child() {   # seen_child: wait until the slow Plane's child is logged (a replay is running), else say so
  for _ in $(seq 1 150); do [ -n "$(child_of_log)" ] && return 0; sleep 0.1; done
  echo "FAIL  $1: no replay started within 15 s"; FAILS=$((FAILS + 1)); return 1
}
# 9. a replay past its limit is ended with its whole group; its write stays first in line and is not tried again by
#    every next verb (each flushes first) before its retry time
clean
run "offline: a comment is kept (to be replayed slowly)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "slow"
slow_bbox 30
: > "${LOG}"; s=$(date +%s)
out="$(flush_now PLN_OUTBOX_REPLAY_S=2)"; rc=$?; took=$(( $(date +%s) - s ))
child="$(child_of_log)"
if [ "${rc}" = 3 ] && [ "${took}" -lt 20 ] && printf '%s' "${out}" | grep -qF "הופסק; נשאר ראשון בתור" \
   && [ "$(entries)" = 1 ] && [ -n "${child}" ] && ! alive "${child}"; then
  echo "PASS  a replay past its limit: ended with its group after ${took} s, kept first in line, flush exits 3"
else
  echo "FAIL  a replay past its limit: exit ${rc} after ${took} s, $(entries) waiting, its child ${child:-not seen}" \
       "$(alive "${child:-0}" && echo 'still alive' || echo gone):"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
: > "${LOG}"
out="$(flush_now)"; rc=$?
if [ "${rc}" = 3 ] && printf '%s' "${out}" | grep -qF "נקטע בניסיון הקודם" && ! grep -q '^dgo ' "${LOG}"; then
  echo "PASS  …the next flush does not pay its limit again before its retry time"
else
  echo "FAIL  …the next flush, before the retry time: exit ${rc}, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
mv "${T}/bbox.stand-in" "${T}/dgo"
# 10. another run is sending: a flush says so at once (BUSY, 5); a WRITE is kept behind it and goes out with that run,
#     after what was before it (order is the contract)
clean
run "offline: a comment is kept (to be sent slowly)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "first"
RELEASE="${T}/release"; rm -f "${RELEASE}"
cp "${T}/dgo" "${T}/bbox.stand-in"
cat > "${T}/dgo" <<EOF
#!/usr/bin/env bash
echo "dgo \$*" >> "\${STUB_LOG}"
sleep 60 & echo "child \$!" >> "\${STUB_LOG}"
for _ in \$(seq 1 600); do [ -e "${RELEASE}" ] && break; sleep 0.1; done   # answers once the test lets it, not by a clock
kill \$! 2>/dev/null
echo "  [project-pln] did \$*"
EOF
chmod +x "${T}/dgo"
: > "${LOG}"
(cd "${T}" && env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY \
   -u PLN_BBOX STUB_LOG="${LOG}" STUB_RUNNING=1 PLN_OUTBOX_REPLAY_S=60 \
   bash "${T}/apps/project-pln/hooks/tasks" flush >/dev/null 2>&1) &
first=$!                        # it ends by itself when its slow Plane answers: waited for below, never killed
if seen_child "another run sending"; then
  s=$(date +%s); out="$(flush_now)"; rc=$?; took=$(( $(date +%s) - s ))
  if [ "${rc}" = 5 ] && [ "${took}" -lt 15 ] && printf '%s' "${out}" | grep -qF "נשלח עכשיו בריצה אחרת"; then
    echo "PASS  a flush while another sends: says so after ${took} s (BUSY), not when the other ends"
  else
    echo "FAIL  a flush while another sends: exit ${rc} after ${took} s:"; printf '%s\n' "${out}" | sed 's/^/        /'
    FAILS=$((FAILS + 1))
  fi
  RUNNING=1 run "a write while another run sends: kept behind it, in its place, exit 0" 0 "במקומה בסדר: בתור, 2 ממתין" - \
    -- comment DGO-1 "behind"
fi
touch "${RELEASE}"
wait "${first}" 2>/dev/null
order="$(grep '^dgo ' "${LOG}" | tr '\n' '|')"
if [ "$(entries)" = 0 ] && [ "${order}" = "dgo project-pln tasks comment DGO-1 first|dgo project-pln tasks comment DGO-1 behind|" ]; then
  echo "PASS  …and the write kept behind went out with that run, after the one before it"
else
  echo "FAIL  …the write kept behind: $(entries) waiting, sent in the order «${order}»"; FAILS=$((FAILS + 1))
fi
mv "${T}/bbox.stand-in" "${T}/dgo"
# 11. one flush has a budget for all it sends: past it, what is left stays in line, in order
clean
run "offline: a first comment is kept" 0 "בתור, 1 ממתין" - -- comment DGO-1 "one"
run "offline: a second comment is kept" 0 "בתור, 2 ממתין" - -- comment DGO-1 "two"
slow_bbox 2
: > "${LOG}"
out="$(flush_now PLN_OUTBOX_FLUSH_S=1)"; rc=$?
if [ "${rc}" = 3 ] && printf '%s' "${out}" | grep -qF "נשלחו 1, 1 נשארו בתור" && [ "$(entries)" = 1 ] \
   && [ "$(grep -c '^dgo ' "${LOG}")" = 1 ] && grep -q '^dgo project-pln tasks comment DGO-1 one' "${LOG}"; then
  echo "PASS  a flush past its budget: the first went out, the second waits in its place, exit 3"
else
  echo "FAIL  a flush past its budget: exit ${rc}, $(entries) waiting, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
mv "${T}/bbox.stand-in" "${T}/dgo"
# 12. a write kept after a partial flush comes AFTER what still waits — never into the gap the sent ones left
clean
for w in one two three; do run "offline: «${w}» kept" 0 "ממתין" - -- comment DGO-1 "${w}"; done
rm -rf "${T}/.state/outbox/project-pln/pending/000001" "${T}/.state/outbox/project-pln/pending/000002"   # as if sent
run "offline: «four» kept after a partial flush" 0 "בתור, 2 ממתין" - -- comment DGO-1 "four"
first_waiting="$(ls "${T}/.state/outbox/project-pln/pending" | head -1)"
if grep -q '"three"' "${T}/.state/outbox/project-pln/pending/${first_waiting}/entry.json" 2>/dev/null; then
  echo "PASS  a new write is numbered after the last that waits (${first_waiting} is still «three»)"
else
  echo "FAIL  a new write took a place before what waited: first is ${first_waiting}"; FAILS=$((FAILS + 1))
fi
# 13. a flush told to stop (TERM, as a caller's `timeout` sends) ends its replay's group too; a flush KILLED outright
#     leaves its replay running, and the next flush ends that orphan before it sends anything
OB="${T}/.state/outbox/project-pln"
flush_bg() {   # the outbox's own flush in the background, its pid in FPID (env execs python: the same pid)
  (cd "${T}" && exec env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLN_OUTBOX_REPLAY -u PLN_BBOX STUB_LOG="${LOG}" \
     PLN_OUTBOX_REPLAY_S=60 python3 "${T}/apps/project-pln/outbox.py" --dir "${OB}" flush >/dev/null 2>&1) &
  FPID=$!
}
clean
run "offline: a comment is kept (for a flush that is stopped)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "stopped"
slow_bbox 30
: > "${LOG}"; flush_bg
if seen_child "a flush told to stop"; then
  child="$(child_of_log)"; kill -TERM "${FPID}"; wait "${FPID}" 2>/dev/null
  if ! alive "${child}" && [ ! -e "${OB}/replaying" ] && [ "$(entries)" = 1 ]; then
    echo "PASS  a flush told to stop: its replay's group ended with it, the write still waits"
  else
    echo "FAIL  a flush told to stop: its replay's child $(alive "${child}" && echo 'still alive' || echo gone)," \
         "mark $([ -e "${OB}/replaying" ] && echo left || echo gone), $(entries) waiting"; FAILS=$((FAILS + 1))
  fi
  # its write may still land (the applier in the container goes on): not sent again before its retry time
  : > "${LOG}"; out="$(flush_now)"; rc=$?
  if [ "${rc}" = 3 ] && printf '%s' "${out}" | grep -qF "נקטע בניסיון הקודם" && ! grep -q '^dgo ' "${LOG}"; then
    echo "PASS  …and its write is not sent again before its retry time"
  else
    echo "FAIL  …after a flush told to stop: exit ${rc}, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
    printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
  fi
fi
mv "${T}/bbox.stand-in" "${T}/dgo"
clean
run "offline: a comment is kept (for a flush that is killed)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "killed"
slow_bbox 30
: > "${LOG}"; flush_bg
if seen_child "a flush killed outright"; then
  child="$(child_of_log)"; kill -KILL "${FPID}"; wait "${FPID}" 2>/dev/null
  alive "${child}" && echo "PASS  a flush killed outright leaves its replay running (what the next flush must end)" \
    || { echo "FAIL  the killed flush's replay did not outlive it — this case proves nothing"; FAILS=$((FAILS + 1)); }
  mv "${T}/bbox.stand-in" "${T}/dgo"
  out="$(flush_now)"; rc=$?
  if [ "${rc}" = 3 ] && ! alive "${child}" && printf '%s' "${out}" | grep -qF "שליחה של ריצה שנקטעה עוד רצה" \
     && printf '%s' "${out}" | grep -qF "נקטע בניסיון הקודם" && [ "$(entries)" = 1 ] \
     && [ "$(grep -c '^dgo ' "${LOG}")" = 1 ]; then
    echo "PASS  …the next flush ends that orphan first, and does not send its write again before its retry time"
  else
    echo "FAIL  …the next flush: exit ${rc}, the orphan's child $(alive "${child}" && echo 'still alive' || echo gone)," \
         "$(entries) waiting, $(grep -c '^dgo ' "${LOG}") sends:"
    printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
  fi
else
  mv "${T}/bbox.stand-in" "${T}/dgo"
fi
# 14. a replay named by a run in ANOTHER PID namespace (the HP's root in bina-ds shares this outbox): it cannot be seen
#     from here, so the queue waits for it — but not longer than ORPHAN_S after it began
clean
run "offline: a comment is kept (behind another namespace's replay)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "ns"
printf '999999 12345 pid:[1]\n' > "${OB}/replaying"
: > "${LOG}"; out="$(flush_now)"; rc=$?
if [ "${rc}" = 3 ] && printf '%s' "${out}" | grep -qF "אולי עוד רצה" && ! grep -q '^dgo ' "${LOG}" && [ -e "${OB}/replaying" ]; then
  echo "PASS  another namespace's replay, just begun: the queue waits for it, nothing sent"
else
  echo "FAIL  another namespace's replay, just begun: exit ${rc}, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
touch -d '-30 minutes' "${OB}/replaying"
: > "${LOG}"; out="$(flush_now)"; rc=$?
if [ "${rc}" = 0 ] && [ "$(entries)" = 0 ] && [ ! -e "${OB}/replaying" ] && grep -q '^dgo project-pln tasks comment DGO-1 ns' "${LOG}"; then
  echo "PASS  …and one that began 30 minutes ago no longer holds the queue"
else
  echo "FAIL  …a replay of 30 minutes ago: exit ${rc}, $(entries) waiting:"; printf '%s\n' "${out}" | sed 's/^/        /'
  FAILS=$((FAILS + 1))
fi

echo
[ "${FAILS}" = 0 ] && { echo "outbox: all cases passed"; exit 0; }
echo "outbox: ${FAILS} case(s) failed"; exit 1
