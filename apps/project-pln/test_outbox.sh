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
for f in hooks/tasks hooks/plan where.sh outbox.py plan_office.py report.py; do
  tr -d '\r' < "${HERE}/${f}" > "${T}/apps/project-pln/${f}"
done
for f in herd_enable_guard.py herd_home.py; do                # hooks/plan asks whose the plan is (DGO-3565)
  tr -d '\r' < "${HERE}/../../scripts/${f}" > "${T}/scripts/${f}"
done
printf 'workspace:\n  slug: bina\n' > "${T}/apps/project-pln/bootstrap.yaml"
: > "${T}/apps/project-pln/tasks.py"          # the applier's body is never reached: dcx is a stand-in
# this office is the herd's vps1 (DN below), so hooks/plan applies the herd's plans here, as on the real one
printf 'offices:\n  vps1: {}\napps:\n  project-pln: hp-laptop\n' > "${T}/apps/computers/herd.yaml"
printf 'DGO_OFFICE_ID=vps1\n' > "${T}/.env"
printf 'plan: {}\n' > "${T}/apps/project-pln/plans/x.yaml"
: > "${T}/apps/project-pln/plan.py"      # idem: the plan applier is never reached
LOG="${T}/calls.log"; : > "${LOG}"
# ── the stand-ins ────────────────────────────────────────────────────────────────────────────────
cat > "${T}/scripts/lib.sh" <<'EOF'
say()  { echo "[dgo] $*"; }
c0=""; c1=""; cr=""; cg=""; cy=""; DN=vps1
npath() { printf '%s' "$1"; }
read_env() { grep -E "^$1=" "${REPO_ROOT}/.env" 2>/dev/null | head -1 | cut -d= -f2-; }
read_env_value() { read_env "$1"; }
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
[ "${STUB_DGO_RC:-0}" = 0 ] || { echo "  [project-pln] Plane refused (HTTP 500)" >&2; exit "${STUB_DGO_RC}"; }
case " $* " in *" ${STUB_MISSING_REF:-<none>} "*)        # an item Plane answers does not exist (tasks.py `find`)
  echo "  [project-pln] no work item ${STUB_MISSING_REF} in DGO — Plane answered «The requested resource does not exist.»" >&2
  exit 4 ;;
esac
case " $* " in *" ${STUB_FOREIGN_REF:-<none>} "*)        # the hub refuses a replay for its language (DGO-3486)
  echo "  [project-pln] Refused (tasks comment ${STUB_FOREIGN_REF} — the comment): not in the DGO's language" >&2
  exit 6 ;;
esac
case " $* " in *" --no-such-flag "*)                     # tasks.py refuses the command's own words (DGO-4511)
  echo "[project-pln] tasks: unknown flag --no-such-flag" >&2; exit 7 ;;
esac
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
         STUB_PROBE_RC="${PROBE_RC:-0}" STUB_DCX_RC="${DCX_RC:-0}" STUB_DGO_RC="${DGO_RC:-0}" \
         STUB_DCX_SAY="${DCX_SAY:-}" ${PLN_OUTBOX_READ_WAIT_S:+PLN_OUTBOX_READ_WAIT_S="${PLN_OUTBOX_READ_WAIT_S}"} STUB_ATTACH_RC="${ATTACH_RC:-}" STUB_MISSING_REF="${MISSING_REF:-}" \
         STUB_FOREIGN_REF="${FOREIGN_REF:-}" \
         bash "${T}/apps/project-pln/hooks/tasks" "$@" 2>&1)"; rc=$?
  if [ "${rc}" = "${want}" ] && { [ -z "${must}" ] || grep -qF -- "${must}" <<<"${out}"; } \
     && { [ "${mustnot}" = "-" ] || ! grep -qF -- "${mustnot}" <<<"${out}"; }; then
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
DGO_RC=1 RUNNING=1 run "a failing send is reported, not lost" 0 "נשאר בתור, 2 ממתין" - -- show DGO-1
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

# ── 7b. an exit 4 is an ANSWER whatever words it carries: `new --module` whose item was made and whose placement timed
#       out says «timed out» and exits 4 — kept, its replay would have made a twin of the item (DGO-3753's second reader)
clean
RUNNING=1 DCX_RC=4 DCX_SAY="DGO-77 was made, but is in no module: POST /m/module-issues/ → HTTP -1: URLError: <urlopen error timed out>" \
  run "made, its placement timed out (exit 4): answered, never kept to be sent again" 4 "DGO-77 was made" "ממתין" \
  -- new DGO "שם הפריט" --module "דיווח"
[ "$(entries)" = 0 ] && echo "PASS  exit 4: nothing in the outbox" \
  || { echo "FAIL  exit 4: $(entries) kept in the outbox"; FAILS=$((FAILS + 1)); }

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
# …a 4 from any other verb is Plane's answer that the item it names does not exist (tasks.py `find`): nothing landed
#   and no replay can change it, so the write is set aside in held/, KEPT, and the next write still goes out. Kept
#   first in line, one comment on «DGO-3581» (a msg id taken for a ref) held every Plane write of the HP from 08:01 UTC
#   on 2026-12-07 (21 of them; DGO-3094).
clean
run "offline: a comment on a ref that does not exist is kept" 0 "בתור, 1 ממתין" - -- comment DGO-3581 "lost"
run "offline: a comment after it" 0 "בתור, 2 ממתין" - -- comment DGO-1 "after"
: > "${LOG}"
MISSING_REF=DGO-3581 RUNNING=1 run "Plane: no such item — set aside in held/, said" 0 "held/000001-comment-DGO-3581" - -- flush
[ "$(entries)" = 0 ] && grep -q '^dgo project-pln tasks comment DGO-1 after' "${LOG}" \
  && grep -q 'lost' "${T}/.state/outbox/project-pln/held/000001-comment-DGO-3581/entry.json" \
  && echo "PASS  a write on a missing item does not hold the queue, and its words are kept in held/" \
  || { echo "FAIL  a write on a missing item: $(entries) waiting, replayed «$(grep '^dgo' "${LOG}" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
#   …the queue emptied, so the next write is 000001 again: a second one on the same missing item is held beside the
#   first, under a name of its own — a rename onto the held one would fail and hold the line (the second reader)
run "offline: the same missing ref again, numbered 000001 again" 0 "בתור, 1 ממתין" - -- comment DGO-3581 "lost again"
run "offline: and a comment after it" 0 "בתור, 2 ממתין" - -- comment DGO-1 "after again"
: > "${LOG}"
MISSING_REF=DGO-3581 RUNNING=1 run "Plane: no such item, a second time — held under its own name" 0 "held/000001-comment-DGO-3581-" - -- flush
[ "$(entries)" = 0 ] && grep -q '^dgo project-pln tasks comment DGO-1 after again' "${LOG}" \
  && [ "$(ls "${T}/.state/outbox/project-pln/held" | grep -c '^000001-comment-DGO-3581')" = 2 ] \
  && echo "PASS  a second write on the same missing item is held beside the first, and the queue goes on" \
  || { echo "FAIL  a second missing-item write: $(entries) waiting, held «$(ls "${T}/.state/outbox/project-pln/held" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
# …an ATTACH on an item that does not exist landed nothing: it is set aside in held/ with its copy, never deleted
clean
printf 'receipt\n' > "${T}/receipt.txt"
run "offline: an attach on a ref that does not exist is kept" 0 "בתור, 1 ממתין" - -- attach DGO-3581 "${T}/receipt.txt"
: > "${LOG}"
MISSING_REF=DGO-3581 RUNNING=1 run "Plane: no such item for an attach — kept in held/" 0 "held/000001-attach-DGO-3581" - -- flush
[ "$(entries)" = 0 ] && [ -f "${T}/.state/outbox/project-pln/held/000001-attach-DGO-3581/files/0/receipt.txt" ] \
  && echo "PASS  an attach on a missing item keeps its copy in held/" \
  || { echo "FAIL  an attach on a missing item: $(entries) waiting, held «$(ls -R "${T}/.state/outbox/project-pln/held" 2>/dev/null | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
# …a 1 is still a failure that may pass: kept first in line, as before
clean
run "offline: a comment is kept" 0 "בתור, 1 ממתין" - -- comment DGO-1 "kept"
DGO_RC=1 RUNNING=1 run "a 1 from a comment is a failure: kept (flush exits 3)" 3 "נשאר בתור, 1 ממתין" - -- flush
[ "$(entries)" = 1 ] && echo "PASS  a failure that may pass does not drop its write" \
  || { echo "FAIL  a 1 from a comment left $(entries) entries, wanted 1"; FAILS=$((FAILS + 1)); }
# …a kept write whose words are no command (desk.to_items queued `[DGO-3086, --comment, …]`, 2026-12-07) is never
#   sent — `tasks DGO-3086 …` cannot succeed — but set aside, kept; and `queue` refuses such a write at the door
clean
mkdir -p "${T}/.state/outbox/project-pln/pending/000001/files"
printf '{"seq": 1, "verb": "comment", "args": ["DGO-3086", "--comment", "x"], "files": {}}' \
  > "${T}/.state/outbox/project-pln/pending/000001/entry.json"
: > "${LOG}"
RUNNING=1 run "a kept write that is no command is set aside, not sent" 0 "held/000001-comment-DGO-3086" - -- flush
[ "$(entries)" = 0 ] && ! grep -q '^dgo ' "${LOG}" && echo "PASS  a write that is no command is never replayed" \
  || { echo "FAIL  a write that is no command: $(entries) waiting, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
out="$(python3 "${T}/apps/project-pln/outbox.py" --dir "${T}/.state/outbox/project-pln" queue --verb comment \
       -- DGO-3086 --comment x 2>&1)"; rc=$?
[ "${rc}" = 2 ] && grep -qF "verb first" <<<"${out}" && [ "$(entries)" = 0 ] \
  && echo "PASS  queue refuses a tasks write without its verb, and says why" \
  || { echo "FAIL  queue without the verb: exit ${rc}, $(entries) kept: ${out}"; FAILS=$((FAILS + 1)); }
# …an entry this run could send but not take out of the queue (another user's: the HP's root in bina-ds shares it) is
#   not sent from here — it would stay first in line, and its owner's run would send it again
if [ "$(id -u)" != 0 ]; then
  clean
  run "offline: a comment is kept (another user's, below)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "theirs"
  chmod a-w "${T}/.state/outbox/project-pln/pending/000001"
  : > "${LOG}"
  RUNNING=1 run "another user's entry waits for its owner's run" 3 "משתמש אחר" - -- flush
  [ "$(entries)" = 1 ] && ! grep -q '^dgo ' "${LOG}" && echo "PASS  another user's entry is not sent from here" \
    || { echo "FAIL  another user's entry: $(entries) waiting, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
  chmod u+w "${T}/.state/outbox/project-pln/pending/000001"
fi
# …and root (Azaria in bina-ds) keeps its writes as the OUTBOX's owner's: the owner's run can send them and take them
#   out, and set aside in a held/ root made. Root-owned, 15 writes waited 2026-12-07 14:02 → 12-09 for a root run with
#   a path to Plane (DGO-3094). Proved only where the test runs as root.
if [ "$(id -u)" = 0 ]; then
  clean
  mkdir -p "${T}/.state/outbox/project-pln" && chown -R 1000:1000 "${T}/.state/outbox/project-pln"
  run "offline: root keeps a comment" 0 "בתור, 1 ממתין" - -- comment DGO-1 "root's"
  run "offline: root keeps a comment on a missing ref" 0 "בתור, 2 ממתין" - -- comment DGO-3581 "root's lost"
  bad="$(find "${T}/.state/outbox/project-pln/pending" ! -uid 1000 | head -3)"
  [ -z "${bad}" ] && [ "$(entries)" = 2 ] && echo "PASS  what root keeps is the outbox owner's" \
    || { echo "FAIL  root kept its own: ${bad}"; FAILS=$((FAILS + 1)); }
  MISSING_REF=DGO-3581 RUNNING=1 run "root sends one and sets one aside" 0 "held/000002-comment-DGO-3581" - -- flush
  bad="$(find "${T}/.state/outbox/project-pln/held" ! -uid 1000 | head -3)"
  [ -z "${bad}" ] && [ "$(entries)" = 0 ] && echo "PASS  what root sets aside is the outbox owner's" \
    || { echo "FAIL  root set aside its own: ${bad}"; FAILS=$((FAILS + 1)); }
fi

# ── a queued PLAN carries a copy of the plan file, and replays as `plan` ────────────────────────────
clean
out="$(cd "${T}" && env -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY STUB_LOG="${LOG}" \
      bash "${T}/apps/project-pln/hooks/plan" 'apps/project-pln/plans/x.yaml' --dry-run 2>&1)"; rc=$?
if [ "${rc}" = 0 ] && grep -qF "בתור, 1 ממתין" <<<"${out}"; then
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
cp "${T}/dgo" "${T}/dgo.stand-in"            # put back after this case: the next one may want it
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
if ! grep -qF "בתור, 1 ממתין" <<<"${setup}"; then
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
mv "${T}/dgo.stand-in" "${T}/dgo"

# ── 9–11. nothing waits on the queue without end (DGO-2578): one replayed attach that never ended held every Plane
#          write of the HP for half an hour, because every verb flushes first and the replay had no time limit
slow_dgo() {   # slow_dgo <seconds>: a Plane that answers after <seconds>, its own child logged (it must die with it)
  cp "${T}/dgo" "${T}/dgo.stand-in"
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
slow_dgo 30
: > "${LOG}"; s=$(date +%s)
out="$(flush_now PLN_OUTBOX_REPLAY_S=2)"; rc=$?; took=$(( $(date +%s) - s ))
child="$(child_of_log)"
if [ "${rc}" = 3 ] && [ "${took}" -lt 20 ] && grep -qF "הופסק; נשאר ראשון בתור" <<<"${out}" \
   && [ "$(entries)" = 1 ] && [ -n "${child}" ] && ! alive "${child}"; then
  echo "PASS  a replay past its limit: ended with its group after ${took} s, kept first in line, flush exits 3"
else
  echo "FAIL  a replay past its limit: exit ${rc} after ${took} s, $(entries) waiting, its child ${child:-not seen}" \
       "$(alive "${child:-0}" && echo 'still alive' || echo gone):"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
: > "${LOG}"
out="$(flush_now)"; rc=$?
if [ "${rc}" = 3 ] && grep -qF "נקטע בניסיון הקודם" <<<"${out}" && ! grep -q '^dgo ' "${LOG}"; then
  echo "PASS  …the next flush does not pay its limit again before its retry time"
else
  echo "FAIL  …the next flush, before the retry time: exit ${rc}, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
mv "${T}/dgo.stand-in" "${T}/dgo"
# 10. another run is sending: a flush says so at once (BUSY, 5); a WRITE is kept behind it and goes out with that run,
#     after what was before it (order is the contract)
clean
run "offline: a comment is kept (to be sent slowly)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "first"
RELEASE="${T}/release"; rm -f "${RELEASE}"
cp "${T}/dgo" "${T}/dgo.stand-in"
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
  if [ "${rc}" = 5 ] && [ "${took}" -lt 15 ] && grep -qF "נשלח עכשיו בריצה אחרת" <<<"${out}"; then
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
mv "${T}/dgo.stand-in" "${T}/dgo"
# 11. one flush has a budget for all it sends: past it, what is left stays in line, in order
clean
run "offline: a first comment is kept" 0 "בתור, 1 ממתין" - -- comment DGO-1 "one"
run "offline: a second comment is kept" 0 "בתור, 2 ממתין" - -- comment DGO-1 "two"
slow_dgo 2
: > "${LOG}"
out="$(flush_now PLN_OUTBOX_FLUSH_S=1)"; rc=$?
if [ "${rc}" = 3 ] && grep -qF "נשלחו 1, 1 נשארו בתור" <<<"${out}" && [ "$(entries)" = 1 ] \
   && [ "$(grep -c '^dgo ' "${LOG}")" = 1 ] && grep -q '^dgo project-pln tasks comment DGO-1 one' "${LOG}"; then
  echo "PASS  a flush past its budget: the first went out, the second waits in its place, exit 3"
else
  echo "FAIL  a flush past its budget: exit ${rc}, $(entries) waiting, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
  printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
fi
mv "${T}/dgo.stand-in" "${T}/dgo"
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
slow_dgo 30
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
  if [ "${rc}" = 3 ] && grep -qF "נקטע בניסיון הקודם" <<<"${out}" && ! grep -q '^dgo ' "${LOG}"; then
    echo "PASS  …and its write is not sent again before its retry time"
  else
    echo "FAIL  …after a flush told to stop: exit ${rc}, sent «$(grep '^dgo' "${LOG}" | tr '\n' '|')»:"
    printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
  fi
fi
mv "${T}/dgo.stand-in" "${T}/dgo"
clean
run "offline: a comment is kept (for a flush that is killed)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "killed"
slow_dgo 30
: > "${LOG}"; flush_bg
if seen_child "a flush killed outright"; then
  child="$(child_of_log)"; kill -KILL "${FPID}"; wait "${FPID}" 2>/dev/null
  alive "${child}" && echo "PASS  a flush killed outright leaves its replay running (what the next flush must end)" \
    || { echo "FAIL  the killed flush's replay did not outlive it — this case proves nothing"; FAILS=$((FAILS + 1)); }
  mv "${T}/dgo.stand-in" "${T}/dgo"
  out="$(flush_now)"; rc=$?
  if [ "${rc}" = 3 ] && ! alive "${child}" && grep -qF "שליחה של ריצה שנקטעה עוד רצה" <<<"${out}" \
     && grep -qF "נקטע בניסיון הקודם" <<<"${out}" && [ "$(entries)" = 1 ] \
     && [ "$(grep -c '^dgo ' "${LOG}")" = 1 ]; then
    echo "PASS  …the next flush ends that orphan first, and does not send its write again before its retry time"
  else
    echo "FAIL  …the next flush: exit ${rc}, the orphan's child $(alive "${child}" && echo 'still alive' || echo gone)," \
         "$(entries) waiting, $(grep -c '^dgo ' "${LOG}") sends:"
    printf '%s\n' "${out}" | sed 's/^/        /'; FAILS=$((FAILS + 1))
  fi
else
  mv "${T}/dgo.stand-in" "${T}/dgo"
fi
# 14. a replay named by a run in ANOTHER PID namespace (the HP's root in bina-ds shares this outbox): it cannot be seen
#     from here, so the queue waits for it — but not longer than ORPHAN_S after it began
clean
run "offline: a comment is kept (behind another namespace's replay)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "ns"
printf '999999 12345 pid:[1]\n' > "${OB}/replaying"
: > "${LOG}"; out="$(flush_now)"; rc=$?
if [ "${rc}" = 3 ] && grep -qF "אולי עוד רצה" <<<"${out}" && ! grep -q '^dgo ' "${LOG}" && [ -e "${OB}/replaying" ]; then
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

# 15. what the DGO keeps is in its language (DGO-3486): refused on THIS machine before any path, the hub or the outbox —
#     the real tasks.py (its own reading of the words, PLN_CHECK_ONLY) and the rule beside it, the DGO's language «he»
tr -d '\r' < "${HERE}/tasks.py" > "${T}/apps/project-pln/tasks.py"
tr -d '\r' < "${HERE}/kept_language.py" > "${T}/apps/project-pln/kept_language.py"
printf '{"active": "he"}\n' > "${T}/.generated/registry/locale.json"
export OFFICE_LOCALE_FILE="${T}/.generated/registry/locale.json"
EN="Reproduced: the session fails without effort; the fix is already committed and the helper started"
clean
run "offline: an English comment is refused with its own exit, in both languages" 6 "Write it again in Hebrew" \
  "בתור" -- comment DGO-1 "${EN}"
[ "$(entries)" = 0 ] && echo "PASS  offline: the refused comment is not kept (no replay lands it later)" \
  || { echo "FAIL  offline: a refused comment left $(entries) in the outbox"; FAILS=$((FAILS + 1)); }
run "offline: a Hebrew comment is kept as before" 0 "בתור, 1 ממתין" - -- comment DGO-1 "שוחזר: הסשן נכשל בלי effort, והתיקון כבר ב-commit"
: > "${LOG}"
RUNNING=1 run "path: an English closing comment is refused" 6 "כתוב אותו מחדש בעברית" - -- done DGO-1 --comment "${EN}"
! grep -q 'python3 - ' "${LOG}" && ! grep -q '^dgo ' "${LOG}" \
  && echo "PASS  path: the refused write reached neither the applier nor the queue's replay" \
  || { echo "FAIL  path: a refused write was sent: $(tr '\n' '|' < "${LOG}")"; FAILS=$((FAILS + 1)); }
RUNNING=1 run "--json: the refusal is JSON on stdout too" 6 '"refused": "language"' - -- comment DGO-1 "${EN}" --json
RUNNING=1 run "batch: one English line refuses the batch, named by its number" 6 "batch #2: tasks comment DGO-2" - -- \
  batch "$(printf '%s\n%s\n' '{"verb":"comment","ref":"DGO-1","comment":"הערה בעברית"}' \
                            "{\"verb\":\"comment\",\"ref\":\"DGO-2\",\"comment\":\"${EN}\"}")"
RUNNING=1 run "a short English word is no text: start with «done» goes on" 0 "" "Refused" -- start DGO-1 --comment "done"
: > "${LOG}"
out="$(cd "${T}" && env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR PLN_OUTBOX_REPLAY=1 \
       STUB_LOG="${LOG}" STUB_RUNNING=1 bash "${T}/apps/project-pln/hooks/tasks" comment DGO-1 "${EN}" 2>&1)"; rc=$?
if [ "${rc}" = 0 ] && grep -qF "WARNING — kept before the rule" <<<"${out}" && grep -q 'python3 - ' "${LOG}"; then
  echo "PASS  replay: a write kept before the rule only warns, and is sent (the queue never jams on it)"
else
  echo "FAIL  replay: exit ${rc}, sent: $(grep -c 'python3 - ' "${LOG}")"; printf '%s\n' "${out}" | sed 's/^/        /'
  FAILS=$((FAILS + 1))
fi
#   …but a replay that goes through the HUB is refused there (the hub does not know it is one), and so is one where the
#   rule or the language differs: exit 6 is set aside in held/, kept and said — never first in line for good (the
#   second reader)
clean
python3 "${T}/apps/project-pln/outbox.py" --dir "${T}/.state/outbox/project-pln" queue --verb comment -- \
  comment DGO-7 "${EN}" >/dev/null
run "offline: a Hebrew comment behind a write kept before the rule" 0 "בתור, 2 ממתין" - -- comment DGO-1 "הערה אחריו"
: > "${LOG}"
FOREIGN_REF=DGO-7 RUNNING=1 run "a replay refused for its language (6) is set aside in held/, said" 0 \
  "held/000001-comment-DGO-7" - -- flush
[ "$(entries)" = 0 ] && grep -q '^dgo project-pln tasks comment DGO-1 הערה אחריו' "${LOG}" \
  && grep -q 'helper started' "${T}/.state/outbox/project-pln/held/000001-comment-DGO-7/entry.json" \
  && echo "PASS  a write refused for its language does not hold the queue, and its words are kept in held/" \
  || { echo "FAIL  a refused replay: $(entries) waiting, replayed «$(grep '^dgo' "${LOG}" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }
unset OFFICE_LOCALE_FILE

# 16. a write kept with a flag tasks.py does not know (exit 7, DGO-4511) leaves the line, and the next one goes out
clean
python3 "${T}/apps/project-pln/outbox.py" --dir "${T}/.state/outbox/project-pln" queue --verb done -- done DGO-9 --no-such-flag x >/dev/null
python3 "${T}/apps/project-pln/outbox.py" --dir "${T}/.state/outbox/project-pln" queue --verb comment -- comment DGO-1 "הערה אחריו" >/dev/null
: > "${LOG}"
RUNNING=1 run "a replay whose own words are wrong (7) is set aside in held/, said" 0 "held/000001-done-DGO-9" - -- flush
[ "$(entries)" = 0 ] && grep -q '^dgo project-pln tasks comment DGO-1 הערה אחריו' "${LOG}" \
  && [ -f "${T}/.state/outbox/project-pln/held/000001-done-DGO-9/entry.json" ] \
  && echo "PASS  a wrong flag does not hold the queue, and its write is kept in held/" \
  || { echo "FAIL  a wrong flag: $(entries) waiting, replayed «$(grep '^dgo' "${LOG}" | tr '\n' '|')»"; FAILS=$((FAILS + 1)); }

# 17. a caller that is cut does not cut the write that is going out (DGO-4716): every verb sends the queue
#     first, and inside the caller a `timeout 40 … show` ended the send, put RETRY_S on the head and held the queue —
#     and what had been cut HAD landed, so it was sent again: six items out of one `new` (the HP, 2026-12-29)
sent_once() {   # sent_once <name>: within 20 s the one kept write is out, sent once, and nothing was postponed
  for _ in $(seq 1 200); do [ "$(entries)" = 0 ] && break; sleep 0.1; done
  if [ "$(entries)" = 0 ] && [ "$(grep -c '^dgo ' "${LOG}")" = 1 ] && [ ! -e "${OB}/replaying" ]; then
    echo "PASS  $1: its write went out, once"
  else
    echo "FAIL  $1: $(entries) waiting, sent $(grep -c '^dgo ' "${LOG}") times," \
         "$(grep -ho '"next_try"[^,}]*' "${OB}"/pending/*/entry.json 2>/dev/null || echo 'not postponed')"; FAILS=$((FAILS + 1))
  fi
}
caller() {   # caller <verb…>: the real hook with a path to Plane, in the background, its pid in CPID
  (cd "${T}" && exec env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY \
     -u PLN_BBOX STUB_LOG="${LOG}" STUB_RUNNING=1 bash "${T}/apps/project-pln/hooks/tasks" "$@" >"${T}/caller.out" 2>&1) &
  CPID=$!
}
held_dgo() {   # held_dgo: a Plane that answers once the test lets it (`touch ${RELEASE}`), never by a clock
  RELEASE="${T}/release"; rm -f "${RELEASE}"; cp "${T}/dgo" "${T}/dgo.stand-in"
  cat > "${T}/dgo" <<EOF
#!/usr/bin/env bash
echo "dgo \$*" >> "\${STUB_LOG}"; echo "child \$\$" >> "\${STUB_LOG}"
for _ in \$(seq 1 900); do [ -e "${RELEASE}" ] && break; sleep 0.1; done
echo "  [project-pln] did \$*"
EOF
  chmod +x "${T}/dgo"
}
tree() { local c; for c in $(ps -eo pid=,ppid= | awk -v p="$1" '$2 == p {print $1}'); do tree "${c}"; done; echo "$1"; }
for how in TERM KILL; do
  clean
  run "offline: a comment is kept (for a caller cut by ${how})" 0 "בתור, 1 ממתין" - -- comment DGO-1 "cut ${how}"
  held_dgo
  : > "${LOG}"; caller flush
  if seen_child "a caller cut by ${how}"; then
    # what an agent's tool does when its time is up: the caller and every process under it
    # shellcheck disable=SC2046
    kill "-${how}" $(tree "${CPID}") 2>/dev/null; wait "${CPID}" 2>/dev/null; touch "${RELEASE}"
    sent_once "a caller cut by ${how}, with all that runs under it"
  fi
  mv "${T}/dgo.stand-in" "${T}/dgo"
done
clean
run "offline: a comment is kept (for a caller with a time limit)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "limit"
held_dgo
: > "${LOG}"
# `timeout` told to stop does to what it runs exactly what it does when its time is up (TERM to its whole group)
(cd "${T}" && exec env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY \
   -u PLN_BBOX STUB_LOG="${LOG}" STUB_RUNNING=1 timeout 600 bash "${T}/apps/project-pln/hooks/tasks" comment DGO-1 "mine" \
   >/dev/null 2>&1) &
CPID=$!
if seen_child "a caller with a time limit"; then kill -TERM "${CPID}"; wait "${CPID}" 2>/dev/null; fi
touch "${RELEASE}"
sent_once "a caller whose own \`timeout\` ran out"
mv "${T}/dgo.stand-in" "${T}/dgo"
# 18. a READ does not wait for the whole queue: it starts the sender, waits a few seconds, says so and answers
clean
run "offline: a comment is kept (for a read)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "for a read"
held_dgo
: > "${LOG}"; s=$(date +%s)
PLN_OUTBOX_READ_WAIT_S=1 RUNNING=1 DCX_SAY="the title" run "a read while the queue goes out: says what waits, and answers" 0 "the title" - -- show DGO-1
took=$(( $(date +%s) - s ))
if grep -qF "1 כתיבות ממתינות ונשלחות עכשיו ברקע" <<<"${out}" && [ "$(entries)" = 1 ] && [ "$(grep -c '^dgo ' "${LOG}")" = 1 ]; then
  echo "PASS  …after ${took} s, with the write still going out behind it"
else
  echo "FAIL  …after ${took} s: $(entries) waiting, sent $(grep -c '^dgo ' "${LOG}") times:"; printf '%s\n' "${out}" | sed 's/^/        /'
  FAILS=$((FAILS + 1))
fi
touch "${RELEASE}"
sent_once "the write a read started"
mv "${T}/dgo.stand-in" "${T}/dgo"
# …but `park`, `module`, `batch` write too, though none is ever kept: they wait for what was asked before them
clean
run "offline: a start is kept (before a park)" 0 "בתור, 1 ממתין" - -- start DGO-1
held_dgo
: > "${LOG}"
(cd "${T}" && exec env ${UNSET_SESSION[@]+"${UNSET_SESSION[@]}"} -u PLANE_API_URL -u PLN_OUTBOX_DIR -u PLN_OUTBOX_REPLAY \
   -u PLN_BBOX STUB_LOG="${LOG}" STUB_RUNNING=1 PLN_OUTBOX_READ_WAIT_S=1 \
   bash "${T}/apps/project-pln/hooks/tasks" park DGO-1 --comment "later" >/dev/null 2>&1) &
CPID=$!
if seen_child "a park behind a kept start"; then
  sleep 5; early="$(grep -c 'dcx .*python3 - park' "${LOG}")"; touch "${RELEASE}"; wait "${CPID}" 2>/dev/null
  if [ "${early}" = 0 ] && [ "$(grep -c 'dcx .*python3 - park' "${LOG}")" = 1 ] && [ "$(entries)" = 0 ]; then
    echo "PASS  a park waits for the start that was asked before it"
  else
    echo "FAIL  a park went out ${early} times before the start kept before it; $(entries) waiting"; FAILS=$((FAILS + 1))
  fi
fi
mv "${T}/dgo.stand-in" "${T}/dgo"
# …and on a machine at rest the write is out before the read answers, as it always was
clean
run "offline: a comment is kept (for a read at rest)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "at rest"
: > "${LOG}"
PLN_OUTBOX_READ_WAIT_S=30 RUNNING=1 DCX_SAY="the title" run "a read at rest: the kept write first, then the answer" 0 "did project-pln tasks comment DGO-1 at rest" "ברקע" -- show DGO-1
[ "$(entries)" = 0 ] && grep -qF "the title" <<<"${out}" && echo "PASS  …and nothing waits" \
  || { echo "FAIL  …$(entries) still waiting"; FAILS=$((FAILS + 1)); }
# 19. the sender keeps nothing of the caller's open: a lock his shell holds on a descriptor is free the moment he is gone
if command -v flock >/dev/null 2>&1; then
  clean
  run "offline: a comment is kept (for a caller that holds a lock)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "lock"
  held_dgo
  : > "${LOG}"; exec 9>"${T}/his.lock"; flock 9; caller flush; exec 9>&-
  if seen_child "a caller that holds a lock"; then
    # shellcheck disable=SC2046
    kill -KILL $(tree "${CPID}") 2>/dev/null; wait "${CPID}" 2>/dev/null
    if flock -n "${T}/his.lock" true; then echo "PASS  the caller's lock is free while the sender goes on"
    else echo "FAIL  the sender holds the lock of a caller that is gone"; FAILS=$((FAILS + 1)); fi
    touch "${RELEASE}"
    sent_once "…and the sender did go on"
  fi
  mv "${T}/dgo.stand-in" "${T}/dgo"
fi

# 20. one write has one key for its whole life: the try that died on the network, the entry kept of it and every send of
#     that entry carry the same — what landed unseen is answered by Plane, not made again (tasks.py, test_write_key.py)
key_of() { sed -n 's/.*"key": *"\([0-9a-f]*\)".*/\1/p' "${OB}/pending/$1/entry.json" 2>/dev/null; }
sends() { grep '^dgo ' "${LOG}" | sed -n 's/.* key=//p' | sort -u | tr '\n' ' '; }
clean
: > "${LOG}"
RUNNING=1 DCX_RC=1 DCX_SAY='[project-pln] Plane is not answering (URLError: timed out)' \
  run "a write that died on the network is kept" 0 "ממתין" - -- comment DGO-1 "one key"
live="$(sed -n 's/^dcx .*PLN_WRITE_KEY=\([0-9a-f]*\).*/\1/p' "${LOG}" | head -1)"; kept="$(key_of 000001)"
run "offline: another write is kept behind it" 0 "ממתין" - -- comment DGO-1 "another"
other="$(key_of 000002)"
cp "${T}/dgo" "${T}/dgo.stand-in"
printf '#!/usr/bin/env bash\necho "dgo $* key=${PLN_WRITE_KEY:-none}" >> "${STUB_LOG}"\n[ -e "%s" ] || exit 1\n' "${T}/up" > "${T}/dgo"
: > "${LOG}"; flush_now >/dev/null; flush_now >/dev/null; twice="$(grep -c '^dgo ' "${LOG}")"; first="$(sends)"
touch "${T}/up"; : > "${LOG}"; flush_now >/dev/null; both="$(grep '^dgo ' "${LOG}" | sed -n 's/.* key=//p' | tr '\n' ' ')"
if [ "${#live}" = 24 ] && [ "${live}" = "${kept}" ] && [ "${twice}" = 2 ] && [ "${first}" = "${live} " ] \
   && [ -n "${other}" ] && [ "${other}" != "${live}" ] && [ "${both}" = "${live} ${other} " ]; then
  echo "PASS  …and is sent again under the key of its first try; the write behind it has its own"
else
  echo "FAIL  …keys: live «${live}», kept «${kept}», sent ${twice} times under «${first}», then «${both}», the other «${other}»"
  FAILS=$((FAILS + 1))
fi
# …an entry kept by the code before keys is given one at its first send, and keeps it
clean
run "offline: a comment is kept (without a key, as before)" 0 "בתור, 1 ממתין" - -- comment DGO-1 "old"
python3 -c 'import json,sys; p=sys.argv[1]; e=json.load(open(p)); e.pop("key"); json.dump(e, open(p,"w"))' "${OB}/pending/000001/entry.json"
rm -f "${T}/up"; : > "${LOG}"; flush_now >/dev/null; flush_now >/dev/null
if [ "$(grep -c '^dgo ' "${LOG}")" = 2 ] && [ "$(sends)" = "$(key_of 000001) " ] && [ "$(sends)" != "none " ]; then
  echo "PASS  …an entry kept before keys is given one, and keeps it"
else
  echo "FAIL  …an entry kept before keys: sent under «$(sends)», the entry says «$(key_of 000001)»"; FAILS=$((FAILS + 1))
fi
mv "${T}/dgo.stand-in" "${T}/dgo"

echo
[ "${FAILS}" = 0 ] && { echo "outbox: all cases passed"; exit 0; }
echo "outbox: ${FAILS} case(s) failed"; exit 1
