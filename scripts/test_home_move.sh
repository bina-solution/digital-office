#!/usr/bin/env bash
# test_home_move — scripts/home-move.sh on a throwaway office folder (DGO-2019). Needs root (the move keeps every
# owner); anywhere else it runs itself in a throwaway container:   bash scripts/test_home_move.sh
# The engine is a stub (DGO_HOME_MOVE_DC) that writes what it was asked into a log, and fails a run where told to.
# What it holds:
#   * a folder that holds databases is not moved; a non-empty target, a target or a C: without room are refused;
#   * a dry run stops, copies and writes nothing;
#   * the move stops the office, copies every file with its owner and mode, pins the old compose project in the new
#     .env, repairs only the new folder's worktrees, carries Claude Desktop's memory, runs the office from the new
#     folder — and only then marks the old one (MOVED-TO.txt) and makes the Desktop shortcut;
#   * a copy that differs, or a run in the new folder that fails, brings the office back where it was: exactly the
#     containers that ran, the partial copy removed, nothing marked.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$(id -u)" != 0 ]; then
  # the follow runner's image: bash, python3, git and GNU tar, as the host the move runs on has
  # …with platform/manager beside the scripts, where the fixture copies datahome.py from (${SRC_SCRIPTS}/..): without
  # it this re-run failed every case after the copy on «No module named 'datahome'» (the line, batch 222)
  exec docker run --rm --network none -v "${HERE}:/src-scripts:ro" -v "${HERE}/../dgo.cmd:/src-dgo.cmd:ro" \
    -v "${HERE}/../platform/manager:/platform/manager:ro" \
    --entrypoint bash "${DGO_TEST_IMAGE:-mydgo-follow-runner:latest}" /src-scripts/test_home_move.sh
fi
SRC_SCRIPTS="${HERE}"
DGO_CMD="${DGO_TEST_BBOX_CMD:-/src-dgo.cmd}"
T="$(mktemp -d)"; fail=0
ok()  { echo "  ok  $*"; }
bad() { echo "  FAIL $*"; fail=1; }
cat > "${T}/stub.sh" <<EOF
#!/bin/sh
# the engine, stubbed: every verb is logged; \`running\` names two containers; a run fails where STUB_FAIL_IN says
echo "\$*" >> "${T}/log"
rc=0
case "\$1" in
  running) [ -z "\${STUB_KEEP_RUNNING:-}" ] && [ -f "${T}/stopped" ] || echo "c1 c2" ;;
  stop|stop-these) : > "${T}/stopped" ;;
  run-in)  echo "  hold=\${DGO_DATA_HOLD:-} admitted=\${DGO_DISK_ADMITTED:-}" >> "${T}/log"
           [ "\$2" != "\${STUB_FAIL_IN:-}" ] || rc=1
           [ -z "\${STUB_FAIL_ALL:-}" ] || rc=1 ;;
  follow-busy) [ -n "\${STUB_FOLLOW_BUSY:-}" ] || rc=1 ;;
esac
# a cut (a reboot's TERM) at the verb STUB_TERM_AT names: the move itself is signalled
[ "\$1" != "\${STUB_TERM_AT:-}" ] || kill -TERM "\${PPID}"
exit \${rc}
EOF
chmod +x "${T}/stub.sh"
export DGO_HOME_MOVE_DC="${T}/stub.sh"
office_tree() {   # a throwaway office: the move's scripts, a git repository with a worktree, .env, data/ of another owner
  local d="$1"; mkdir -p "$d/scripts" "$d/data/app"
  cp "${SRC_SCRIPTS}/home-move.sh" "${SRC_SCRIPTS}/lib.sh" "$d/scripts/"
  # the move compares the stores' extended attributes through platform/manager/datahome.py: a throwaway office without
  # it failed at that step for its own fixture's sake, not the move's (2026-12-03, DGO-2778). A real folder always has it.
  mkdir -p "$d/platform"; cp -r "${SRC_SCRIPTS}/../platform/manager" "$d/platform/" 2>/dev/null || true
  printf '#!/bin/sh\nexit 0\n' > "$d/dgo"; chmod +x "$d/dgo"
  printf 'DEPLOYMENT_NAME=test\nBUSINESS_NAME=t\n' > "$d/.env"
  echo state > "$d/data/app/db"; chown -R 999:999 "$d/data/app"; chmod 700 "$d/data/app"
  ln -s data/app "$d/link"
  rm -f "${T}/stopped"                       # a fresh office: its containers run again, whatever the last case stopped
  ( cd "$d" && git init -q && git -c user.name=t -c user.email=t@t commit -q --allow-empty -m init \
      && git worktree add -q "$d/wt1" -b wt1 \
      && git config --local core.hooksPath "$d/scripts/git-hooks" ) >/dev/null 2>&1
}
mv_() { ( cd "${T}/old" && bash scripts/home-move.sh "$@" ) > "${T}/out" 2>&1; }
office_tree "${T}/old"
oldproj="$(basename "${T}" | tr '[:upper:]' '[:lower:]')"

DGO_HOME_MOVE_TEST_FS=ext4 mv_ move --to "${T}/new" && bad "a folder on ext4 moved" || ok "a folder that holds databases is not moved"
export DGO_HOME_MOVE_TEST_FS=9p
mkdir -p "${T}/full"; touch "${T}/full/x"
mv_ move --to "${T}/full" && bad "moved over a non-empty folder" || ok "a non-empty target is refused"
DGO_HOME_MOVE_CFREE_KB=100 mv_ move --to "${T}/new" && bad "moved with C: full" || true
grep -q "C: has" "${T}/out" && [ ! -e "${T}/new" ] && ok "a C: without room is refused (WSL's disk grows on it)" \
  || bad "C: full: $(tail -2 "${T}/out")"
: > "${T}/log"
mv_ move --to "${T}/new" --dry-run && [ ! -e "${T}/new" ] && ! grep -q stop "${T}/log" \
  && ok "a dry run stops, copies and writes nothing" || bad "dry run: $(cat "${T}/out")"
# the folder is measured once, and a drive that does not answer the measure is asked again (DGO-2818): a `du` that
# fails STUB_DU_FAILS times and then is the real one, and counts how often it was asked
REAL_DU="$(command -v du)"; mkdir -p "${T}/bin"
cat > "${T}/bin/du" <<EOF
#!/bin/sh
n=\$(cat "${T}/du.n" 2>/dev/null || echo 0); n=\$((n + 1)); echo "\$n" > "${T}/du.n"
[ -z "\${STUB_DU_PARTIAL:-}" ] || { printf '4096\t.\n'; exit 1; }      # a total printed, and an error: part was not read
[ "\$n" -gt "\${STUB_DU_FAILS:-0}" ] || exit 1
exec "${REAL_DU}" "\$@"
EOF
chmod +x "${T}/bin/du"
rm -f "${T}/du.n"
STUB_DU_FAILS=2 DGO_HOME_MOVE_MEASURE_WAIT_S=0 PATH="${T}/bin:${PATH}" mv_ move --to "${T}/new" --dry-run \
  && [ "$(cat "${T}/du.n")" = 3 ] && grep -q "moving the office" "${T}/out" \
  && ok "a drive that does not answer the measure is asked again, and the third answer is taken" \
  || bad "measure, asked again: asked $(cat "${T}/du.n" 2>/dev/null) time(s); $(tail -2 "${T}/out")"
rm -f "${T}/du.n"
STUB_DU_FAILS=9 DGO_HOME_MOVE_MEASURE_WAIT_S=0 PATH="${T}/bin:${PATH}" mv_ move --to "${T}/new" --dry-run \
  && bad "a folder that could not be measured was taken" || true
grep -q "could not be measured in three tries" "${T}/out" && [ "$(cat "${T}/du.n")" = 3 ] && [ ! -e "${T}/new" ] \
  && ok "…and after three tries nothing moves, and it says so" || bad "measure, never: $(tail -2 "${T}/out")"
rm -f "${T}/du.n"
STUB_DU_FAILS=9 DGO_HOME_MOVE_NEED_KB=2048 PATH="${T}/bin:${PATH}" mv_ move --to "${T}/new" --dry-run \
  && [ ! -f "${T}/du.n" ] && grep -q "(9p, 2 MB)" "${T}/out" \
  && ok "a run that is handed the figure does not measure the folder again" \
  || bad "measure, handed over: asked $(cat "${T}/du.n" 2>/dev/null || echo 0) time(s); $(tail -2 "${T}/out")"
rm -f "${T}/du.n"
for handed in 0 08 12x; do                 # no figure at all: zero, an octal-looking one, a word — the folder is measured
  DGO_HOME_MOVE_NEED_KB="${handed}" PATH="${T}/bin:${PATH}" mv_ move --to "${T}/new" --dry-run \
    && [ "$(cat "${T}/du.n" 2>/dev/null)" = 1 ] || bad "measure: the handed figure «${handed}» was taken: $(tail -2 "${T}/out")"
  rm -f "${T}/du.n"
done
ok "a handed figure that is no count of kilobytes (0, 08, a word) is not taken: the folder is measured"
STUB_DU_PARTIAL=1 DGO_HOME_MOVE_MEASURE_WAIT_S=0 PATH="${T}/bin:${PATH}" mv_ move --to "${T}/new" --dry-run \
  && bad "a measure that ended in an error was believed" || true
grep -q "could not be measured in three tries" "${T}/out" && [ "$(cat "${T}/du.n")" = 3 ] \
  && ok "a measure that printed a total and ended in an error is not believed" || bad "measure, partial: $(tail -2 "${T}/out")"
rm -f "${T}/du.n"
STUB_FOLLOW_BUSY=1 mv_ move --to "${T}/new" && bad "moved during a follow cycle" || true
grep -q "follow cycle is running" "${T}/out" && ! grep -q '^stop' "${T}/log" \
  && ok "a follow cycle under way: the move waits for it, nothing stopped" || bad "follow busy: $(tail -2 "${T}/out")"
mv_ move --to "${T}/n!ew" && bad "a target cmd.exe would mangle was taken" || true
grep -q "letters, digits" "${T}/out" && ok "a target name cmd.exe would mangle is refused" || bad "ascii: $(tail -1 "${T}/out")"

: > "${T}/log"
mv_ move --to "${T}/new"; rc=$?
[ "${rc}" = 0 ] && ok "the move ran" || bad "the move: rc=${rc} $(tail -3 "${T}/out")"
[ "$(grep -vE '^(follow-busy|timers)' "${T}/log" | head -2 | tr '\n' ' ')" = "running stop " ] \
  && [ "$(grep -nE '^(timers stop|stop)$' "${T}/log" | head -1 | cut -d: -f2)" = "timers stop" ] \
  && ok "the office was listed, the follow timers stopped, then the office" \
  || bad "order: $(cat "${T}/log")"
[ "$(stat -c '%u %a' "${T}/new/data/app")" = "999 700" ] && [ "$(cat "${T}/new/data/app/db")" = state ] \
  && ok "data/ copied with its owner and mode" || bad "owner/mode: $(stat -c '%u %a' "${T}/new/data/app")"
[ -L "${T}/new/link" ] && [ -d "${T}/new/.git" ] && ok ".git, .env and links copied" || bad "copy incomplete"
grep -qx "COMPOSE_PROJECT_NAME=old" "${T}/new/.env" && ! grep -q COMPOSE_PROJECT_NAME "${T}/old/.env" \
  && ok "the new folder's .env pins the project the old folder ran under (old)" || bad "project: $(cat "${T}/new/.env")"
[ "$(cat "${T}/new/.git/worktrees/wt1/gitdir")" = "${T}/new/wt1/.git" ] \
  && [ "$(cat "${T}/new/wt1/.git")" = "gitdir: ${T}/new/.git/worktrees/wt1" ] \
  && [ "$(cat "${T}/old/.git/worktrees/wt1/gitdir")" = "${T}/old/wt1/.git" ] \
  && [ "$(cat "${T}/old/wt1/.git")" = "gitdir: ${T}/old/.git/worktrees/wt1" ] \
  && [ "$(git -C "${T}/new/wt1" rev-parse --git-common-dir)" = "${T}/new/.git" ] \
  && ok "the new folder's worktree is the new repository's, both ways; the old folder's is untouched" \
  || bad "worktrees: new=$(cat "${T}/new/.git/worktrees/wt1/gitdir") / $(cat "${T}/new/wt1/.git") old=$(cat "${T}/old/.git/worktrees/wt1/gitdir")"
# …and its git hooks are its own (DGO-2818): the copy's .git/config named the old folder's by an absolute path
# (read from the FILE, as the move writes it: on a real office root moves a folder its user owns, and git would refuse
# to open that repository — here root owns both, so the ownership itself is not what this case holds)
[ "$(git config --file "${T}/new/.git/config" core.hooksPath)" = "${T}/new/scripts/git-hooks" ] \
  && [ "$(git config --file "${T}/old/.git/config" core.hooksPath)" = "${T}/old/scripts/git-hooks" ] \
  && ok "the new folder runs its own git hooks; the old folder's path is untouched" \
  || bad "hooks: new=$(git config --file "${T}/new/.git/config" core.hooksPath 2>&1) old=$(git config --file "${T}/old/.git/config" core.hooksPath 2>&1)"
grep -qF "claude-memory $(printf '%s' "${T}/old" | sed 's/[^A-Za-z0-9]/-/g') $(printf '%s' "${T}/new" | sed 's/[^A-Za-z0-9]/-/g')" "${T}/log" \
  && ok "Claude Desktop's memory of the folder follows it (its key: every non-alphanumeric a -)" \
  || bad "memory: $(grep claude "${T}/log")"
grep -A1 "^run-in ${T}/new" "${T}/log" | grep -q "hold=1" \
  && ok "the move's own run keeps every store on its volume (DGO_DATA_HOLD)" || bad "hold: $(cat "${T}/log")"
! grep -q "^keepalive" "${T}/log" \
  && ok "the Windows keepalive stays with its script on C: (never read from the disk it watches)" \
  || bad "keepalive re-installed: $(cat "${T}/log")"
[ ! -e "${T}/new/.dgo-home-move-partial" ] && ok "a finished move leaves no partial mark" || bad "partial mark left"
n_run="$(grep -n "^run-in ${T}/new" "${T}/log" | cut -d: -f1)"; n_lnk="$(grep -n '^desktop-shortcut' "${T}/log" | cut -d: -f1)"
[ -n "${n_run}" ] && [ -n "${n_lnk}" ] && [ "${n_run}" -lt "${n_lnk}" ] \
  && ok "the office ran from the new folder, and only then came the Desktop shortcut" || bad "run/shortcut: $(cat "${T}/log")"
# …and Windows is told where the office is, with the Windows Claude app's memory of the old folder (DGO-2818)
n_rec="$(grep -n "^windows-record ${T}/new " "${T}/log" | cut -d: -f1)"
[ -n "${n_run}" ] && [ -n "${n_rec}" ] && [ "${n_run}" -lt "${n_rec}" ] \
  && ok "…and then Windows is told where the office is, with the Claude app's memory of the old folder" \
  || bad "windows-record: $(cat "${T}/log")"
head -1 "${T}/old/MOVED-TO.txt" | grep -qx "${T}/new" && ok "the old folder says where the office went" \
  || bad "old folder not marked"
grep -q 'MOVED-TO.txt' "${DGO_CMD}" && grep -q 'if exist' "${DGO_CMD}" \
  && ok "dgo.cmd hands over by reading MOVED-TO.txt, to a folder that is there" || bad "dgo.cmd: no MOVED-TO.txt hand-over in ${DGO_CMD}"
[ -f "${T}/old/data/app/db" ] && ok "the old folder is kept as it was" || bad "old data gone"
mv_ move --to "${T}/again" && bad "a moved folder moved again" || true
grep -q "was moved already" "${T}/out" && [ ! -e "${T}/again" ] && ok "a folder already moved is never moved again" \
  || bad "moved twice: $(tail -2 "${T}/out")"

# a move cut by a reboot's TERM after the stop: what ran starts again, the copy is removed, nothing marked
rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"
STUB_TERM_AT=claude-memory mv_ move --to "${T}/new" && bad "a cut move went on" || true
grep -qx "start-these c1 c2" "${T}/log" && [ ! -e "${T}/new" ] && [ ! -f "${T}/old/MOVED-TO.txt" ] \
  && ok "a move cut after the stop: exactly what ran starts again, the copy removed, nothing marked" \
  || bad "cut: $(cat "${T}/log") $(tail -3 "${T}/out")"
# …and a copy a cut left behind (its partial mark) is set aside by the next move, never moved over
mkdir -p "${T}/new"; touch "${T}/new/.dgo-home-move-partial" "${T}/new/x"; : > "${T}/log"
mv_ move --to "${T}/new"
ls -d "${T}"/new.failed-* >/dev/null 2>&1 && head -1 "${T}/old/MOVED-TO.txt" | grep -qx "${T}/new" \
  && ok "a partial copy left by a cut move is set aside, and the move goes on" || bad "partial: $(tail -3 "${T}/out")"

# C: will not take the mark — nothing written, or a truncated file left: the office goes back to the old folder,
# which ends unmarked (a half mark would refuse that very run and send every later command nowhere)
for how in fail truncate; do
  rm -rf "${T}/old" "${T}/new" "${T}"/new.failed-*; office_tree "${T}/old"; : > "${T}/log"
  DGO_HOME_MOVE_TEST_MARK="${how}" DGO_HOME_MOVE_TEST_SLEEP=0 mv_ move --to "${T}/new" && bad "an unmarked move was accepted" || true
  grep -q "^run-in ${T}/old" "${T}/log" && grep -A1 "^run-in ${T}/old" "${T}/log" | grep -q "admitted=1" \
    && [ ! -e "${T}/old/MOVED-TO.txt" ] && ! grep -q '^desktop-shortcut\|^windows-record' "${T}/log" \
    && ok "a mark C: will not take (${how}): the office runs from the old folder again, unmarked, no shortcut, no record" \
    || bad "mark (${how}): $(cat "${T}/log") $(tail -3 "${T}/out")"
done
# a moved folder runs no compose at all (scripts/dc reads lib.sh, not dgo's guard)
printf '%s\n%s\n' "${T}/new" 'x' > "${T}/old/MOVED-TO.txt"
( cd "${T}/old" && . scripts/lib.sh && compose_args 2>&1 ) | grep -q "MOVED-TO.txt-this-folder-was-moved.yml" \
  && ok "compose in a moved folder is handed a file that does not exist: it refuses" || bad "compose in a moved folder"
rm -f "${T}/old/MOVED-TO.txt"

# the run in the new folder fails: back where it was, from the old folder; nothing marked; the copy kept for a look
rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"
STUB_FAIL_IN="${T}/new" mv_ move --to "${T}/new" && bad "a failed run was accepted" || true
grep -q "^run-in ${T}/old" "${T}/log" && [ ! -f "${T}/old/MOVED-TO.txt" ] && ! grep -q desktop-shortcut "${T}/log" \
  && ok "a run that fails in the new folder: the office runs again from the old one, nothing marked" \
  || bad "failed run: $(cat "${T}/log") $(tail -3 "${T}/out")"

# both runs fail (the new folder's, then the old one's): the old folder's run is tried ONCE — never again by the error
# trap — the copy is set aside, and the branch's own message is the last word
rm -rf "${T}/old" "${T}/new" "${T}"/new.failed-*; office_tree "${T}/old"; : > "${T}/log"
STUB_FAIL_ALL=1 mv_ move --to "${T}/new" && bad "a move whose runs all failed was accepted" || true
[ "$(grep -c "^run-in ${T}/old" "${T}/log")" = 1 ] && ls -d "${T}"/new.failed-* >/dev/null 2>&1 \
  && grep -q "the copy is set aside" "${T}/out" && ! grep -q "was cut" "${T}/out" \
  && ok "both runs fail: the old folder's run once, the copy set aside, no second recovery" \
  || bad "double recovery: $(cat "${T}/log") $(tail -4 "${T}/out")"

# a container that comes back after the stop (the desktop's own `unless-stopped` and its supervisor) writes during the
# copy and rewrites what the compare reads (DGO-2778: the 01:20:32Z run died on ./.git/index): refused, nothing copied
rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"; rm -f "${T}/stopped"
STUB_KEEP_RUNNING=1 mv_ move --to "${T}/new" && bad "the move ran beside a container that came back" || true
grep -q "did not stay stopped" "${T}/out" && [ ! -e "${T}/new" ] && [ ! -f "${T}/old/MOVED-TO.txt" ] \
  && ok "a container that comes back after the stop: the copy is refused, nothing written" \
  || bad "kept running: $(cat "${T}/log") $(tail -3 "${T}/out")"
rm -f "${T}/stopped"

# a copy that differs: exactly the containers that ran come back, the partial copy is removed, nothing marked
mkdir -p "${T}/fakebin"
cat > "${T}/fakebin/tar" <<'EOF'
#!/bin/sh
case " $* " in *" -xpf "*) /bin/tar "$@"; rc=$?; rm -f "$(echo "$@" | sed -n 's/.*-C \([^ ]*\).*/\1/p')/data/app/db"; exit $rc ;; esac
exec /bin/tar "$@"
EOF
chmod +x "${T}/fakebin/tar"; rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fakebin:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1 \
  && bad "a differing copy was accepted" || true
grep -qx "start-these c1 c2" "${T}/log" && [ ! -e "${T}/new" ] && [ ! -f "${T}/old/MOVED-TO.txt" ] \
  && ok "a copy that differs: exactly the containers that ran start again, the partial copy removed" \
  || bad "differing copy: $(cat "${T}/log") $(tail -3 "${T}/out")"
grep -q "after three more copies" "${T}/out" && [ "$(grep -c "copied and compared again" "${T}/out")" = 3 ] \
  && ok "…after the file was copied again three times, and differed each time" \
  || bad "differing copy, rounds: $(grep -c "copied and compared again" "${T}/out") $(tail -3 "${T}/out")"

# THE OLD FOLDER IS WRITTEN WHILE IT MOVES (the first real move, the HP, 2026-12-03: Windows' own task rewrote
# data/power every minute, a git client rewrote .git/index — and the copy «differed»). A file that changed, one that
# came and one that left, and the index with something newly staged in it, all after the copy was made: copied
# again, compared again, and the move goes on with the newest of each.
cat > "${T}/fakebin/tar" <<EOF
#!/bin/sh
case " \$* " in *" -xpf "*)
  /bin/tar "\$@"; rc=\$?
  if [ ! -e "${T}/wrote.once" ]; then
    : > "${T}/wrote.once"
    echo later >> "${T}/old/data/app/db"; echo new > "${T}/old/came.txt"; rm -f "${T}/old/left.txt"
    mkdir -p "${T}/old/data/app/wal/seg"; echo w > "${T}/old/data/app/wal/seg/0001"
    chown -R 999:999 "${T}/old/data/app/wal"; chmod 700 "${T}/old/data/app/wal"; chmod 750 "${T}/old/data/app/wal/seg"
    ( cd "${T}/old" && git add came.txt ) >/dev/null 2>&1
  fi
  exit \$rc ;;
esac
exec /bin/tar "\$@"
EOF
chmod +x "${T}/fakebin/tar"; rm -rf "${T}/old" "${T}/new" "${T}/wrote.once"; office_tree "${T}/old"; : > "${T}/log"
echo x > "${T}/old/left.txt"
( cd "${T}/old" && PATH="${T}/fakebin:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1; rc=$?
[ "${rc}" = 0 ] && head -1 "${T}/old/MOVED-TO.txt" 2>/dev/null | grep -qx "${T}/new" \
  && [ "$(cat "${T}/new/data/app/db")" = "$(printf 'state\nlater')" ] && [ "$(stat -c '%u %a' "${T}/new/data/app/db")" = "$(stat -c '%u %a' "${T}/old/data/app/db")" ] \
  && [ "$(cat "${T}/new/came.txt" 2>/dev/null)" = new ] && [ ! -e "${T}/new/left.txt" ] \
  && [ "$(grep -c "copied and compared again" "${T}/out")" = 2 ] && grep -q "identical (2 more round" "${T}/out" \
  && ok "a folder written while it moved: what changed and came is copied again, what left is seen gone twice and leaves — and the move goes on" \
  || bad "written while moving: rc=${rc} $(tail -4 "${T}/out")"
[ "$(git -C "${T}/new" diff --cached --name-only 2>/dev/null)" = came.txt ] && cmp -s "${T}/old/.git/index" "${T}/new/.git/index" \
  && ok "…and what was staged meanwhile is staged in the new folder: .git/index is copied again, never left out" \
  || bad "the index: staged in new=[$(git -C "${T}/new" diff --cached --name-only 2>&1 | tr '\n' ' ')]"
[ "$(cat "${T}/new/data/app/wal/seg/0001" 2>/dev/null)" = w ] \
  && [ "$(stat -c '%u %a' "${T}/new/data/app/wal")" = "999 700" ] && [ "$(stat -c '%u %a' "${T}/new/data/app/wal/seg")" = "999 750" ] \
  && ok "…and a folder that came with its files is copied as a folder: its owner and mode, not tar's defaults" \
  || bad "a new folder: $(stat -c '%u %a' "${T}/new/data/app/wal" "${T}/new/data/app/wal/seg" 2>&1 | tr '\n' ' ')"

# A file that came and left while the folder was read (git's tmp_pack_* during a fetch): summed in the old folder,
# gone by the next round, never in the copy — both sides agree, and the move goes on.
mkdir -p "${T}/fb2"
cat > "${T}/fb2/tar" <<EOF
#!/bin/sh
case " \$* " in *" -xpf "*)
  /bin/tar "\$@"; rc=\$?
  [ -e "${T}/wrote.once" ] || { : > "${T}/wrote.once"; echo pack > "${T}/old/tmp_pack_x"; }
  exit \$rc ;;
esac
exec /bin/tar "\$@"
EOF
cat > "${T}/fb2/sha256sum" <<EOF
#!/bin/sh
/usr/bin/sha256sum "\$@"; rc=\$?
# …and it leaves the moment it was read
case " \$* " in *" ./tmp_pack_x "*) [ "\$(pwd)" != "${T}/old" ] || rm -f ./tmp_pack_x ;; esac
exit \$rc
EOF
chmod +x "${T}/fb2/tar" "${T}/fb2/sha256sum"; rm -rf "${T}/old" "${T}/new" "${T}/wrote.once"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fb2:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1; rc=$?
[ "${rc}" = 0 ] && head -1 "${T}/old/MOVED-TO.txt" 2>/dev/null | grep -qx "${T}/new" && [ ! -e "${T}/new/tmp_pack_x" ] \
  && grep -q "first: ./tmp_pack_x" "${T}/out" && grep -q "identical (2 more round" "${T}/out" \
  && ok "a file that came and left while the folder was read: on neither side, both agree, the move goes on" \
  || bad "came and left: rc=${rc} $(tail -4 "${T}/out")"

# «It left» is believed only when seen twice, a round apart. Windows replaces a file by delete-and-rename: for an
# instant there is no file. One look at that instant must not take the file out of the copy.
mkdir -p "${T}/fb6"
cat > "${T}/fb6/tar" <<EOF
#!/bin/sh
case " \$* " in *" -xpf "*)
  /bin/tar "\$@"; rc=\$?
  [ -e "${T}/wrote.once" ] || { : > "${T}/wrote.once"; echo later >> "${T}/old/data/app/db"; }
  exit \$rc ;;
esac
exec /bin/tar "\$@"
EOF
cat > "${T}/fb6/stat" <<EOF
#!/bin/sh
case " \$* " in *" ${T}/old/./data/app/db "*)
  [ -e "${T}/blinked.once" ] || { : > "${T}/blinked.once"; echo "stat: cannot statx '${T}/old/./data/app/db': No such file or directory" >&2; exit 1; } ;;
esac
exec /usr/bin/stat "\$@"
EOF
chmod +x "${T}/fb6/tar" "${T}/fb6/stat"; rm -rf "${T}/old" "${T}/new" "${T}/wrote.once" "${T}/blinked.once"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fb6:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1; rc=$?
[ "${rc}" = 0 ] && [ -e "${T}/blinked.once" ] && [ "$(cat "${T}/new/data/app/db" 2>/dev/null)" = "$(printf 'state\nlater')" ] \
  && grep -q "identical (2 more round" "${T}/out" \
  && ok "a file that is not there for one look (replaced by delete-and-rename): not taken out of the copy — looked at again, copied" \
  || bad "blinked: rc=${rc} db=[$(cat "${T}/new/data/app/db" 2>&1 | tr '\n' ' ')] $(tail -3 "${T}/out")"
# …and when the old folder itself stops answering, nothing «has left»: the move goes back
cat > "${T}/fb6/stat" <<EOF
#!/bin/sh
case " \$* " in *" ${T}/old/scripts/home-move.sh "*|*" ${T}/old/./"*) echo "stat: cannot statx 'x': No such file or directory" >&2; exit 1 ;; esac
exec /usr/bin/stat "\$@"
EOF
rm -rf "${T}/old" "${T}/new" "${T}/wrote.once"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fb6:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1 \
  && bad "a folder that stopped answering was read as files that left" || true
grep -q "stopped answering" "${T}/out" && ! grep -q "identical" "${T}/out" && [ ! -e "${T}/new" ] && [ ! -f "${T}/old/MOVED-TO.txt" ] \
  && [ "$(cat "${T}/old/data/app/db")" = "$(printf 'state\nlater')" ] \
  && ok "the old folder stops answering during the compare: nothing leaves the copy for it — the move goes back" \
  || bad "stopped answering: $(tail -3 "${T}/out")"

# THE COMPARE'S OWN REASON, kept: a file the old folder will not give. Its sum fails every time (a read of C: that
# answers an I/O error, DGO-1999): copied again or not, a file summed on neither side is no agreement — refused.
mkdir -p "${T}/fb3"
cat > "${T}/fb3/sha256sum" <<EOF
#!/bin/sh
rc=0
for f in "\$@"; do
  if [ "\$(pwd)" = "${T}/old" ] && [ "\$f" = ./data/app/db ]; then echo "sha256sum: \$f: Input/output error" >&2; rc=1
  else /usr/bin/sha256sum "\$f" || rc=1; fi
done
exit \$rc
EOF
chmod +x "${T}/fb3/sha256sum"; rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fb3:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1 \
  && bad "a file the old folder could not be read for was called identical" || true
grep -q "after three more copies" "${T}/out" && grep -qx "start-these c1 c2" "${T}/log" && [ ! -e "${T}/new" ] \
  && [ ! -f "${T}/old/MOVED-TO.txt" ] && [ "$(cat "${T}/old/data/app/db")" = state ] \
  && ok "a file the old folder will not give (its sum fails every time): never called identical — the move goes back" \
  || bad "unreadable file: $(tail -3 "${T}/out")"
# …and when even its stat fails that way, it is not read as «it left»: nothing is taken out of the copy for it
cat > "${T}/fb3/stat" <<EOF
#!/bin/sh
case " \$* " in *" ${T}/old/./data/app/db "*) echo "stat: cannot statx '${T}/old/./data/app/db': Input/output error" >&2; exit 1 ;; esac
exec /usr/bin/stat "\$@"
EOF
chmod +x "${T}/fb3/stat"; rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fb3:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1 \
  && bad "a file whose stat failed was read as gone, and the copy called identical" || true
grep -q "after three more copies" "${T}/out" && ! grep -q "identical" "${T}/out" && [ ! -f "${T}/old/MOVED-TO.txt" ] \
  && ok "…nor is a file whose stat answers an I/O error read as «it left»: the move goes back" \
  || bad "stat EIO: $(tail -3 "${T}/out")"
# …and a file that CAME after the copy and will not be read: on the first pass it has no line on either side (never
# summed there, never copied here), and in a round it is copied again by nobody and summed by nobody — two missing
# lines are no agreement, either time
mkdir -p "${T}/fb5"
cat > "${T}/fb5/tar" <<EOF
#!/bin/sh
case " \$* " in
  *" -xpf "*) /bin/tar "\$@"; rc=\$?; [ -e "${T}/wrote.once" ] || { : > "${T}/wrote.once"; echo late > "${T}/old/late.txt"; }; exit \$rc ;;
  *" -T - "*) tr '\0' '\n' | grep -vx './late.txt' | tr '\n' '\0' | /bin/tar "\$@"; exit \$? ;;   # it cannot be read: not in the archive
esac
exec /bin/tar "\$@"
EOF
for when in always later; do
  cat > "${T}/fb5/sha256sum" <<EOF
#!/bin/sh
rc=0
for f in "\$@"; do
  if [ "\$(pwd)" = "${T}/old" ] && [ "\$f" = ./late.txt ] && { [ "${when}" = always ] || [ -e "${T}/summed.once" ]; }; then
    echo "sha256sum: \$f: Input/output error" >&2; rc=1
  else
    /usr/bin/sha256sum "\$f" || rc=1
    [ "\$(pwd)" != "${T}/old" ] || [ "\$f" != ./late.txt ] || : > "${T}/summed.once"
  fi
done
exit \$rc
EOF
  chmod +x "${T}/fb5/tar" "${T}/fb5/sha256sum"; rm -rf "${T}/old" "${T}/new" "${T}/wrote.once" "${T}/summed.once"; office_tree "${T}/old"; : > "${T}/log"
  ( cd "${T}/old" && PATH="${T}/fb5:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1 \
    && bad "a file that came and could not be read (${when}) was left out, and the copy called identical" || true
  grep -q "after three more copies" "${T}/out" && ! grep -q "identical" "${T}/out" && [ ! -e "${T}/new" ] && [ ! -f "${T}/old/MOVED-TO.txt" ] \
    && ok "a file that came after the copy and cannot be read (${when}): summed on neither side is no agreement — the move goes back" \
    || bad "came unreadable (${when}): $(tail -3 "${T}/out")"
done
# …and a folder of which nothing can be summed is not «0 files, identical»
mkdir -p "${T}/fb4"
printf '#!/bin/sh\n[ "$(pwd)" != "%s" ] || { echo "sha256sum: Input/output error" >&2; exit 1; }\nexec /usr/bin/sha256sum "$@"\n' "${T}/old" > "${T}/fb4/sha256sum"
chmod +x "${T}/fb4/sha256sum"; rm -rf "${T}/old" "${T}/new"; office_tree "${T}/old"; : > "${T}/log"
( cd "${T}/old" && PATH="${T}/fb4:${PATH}" bash scripts/home-move.sh move --to "${T}/new" ) > "${T}/out" 2>&1 \
  && bad "a folder nothing could be summed of was called identical" || true
grep -q "no file summed" "${T}/out" && ! grep -q "identical" "${T}/out" && [ ! -e "${T}/new" ] && [ ! -f "${T}/old/MOVED-TO.txt" ] \
  && ok "a folder of which nothing could be summed: never «0 files, identical» — the move goes back" \
  || bad "nothing summed: $(tail -3 "${T}/out")"
rm -rf "${T}"
[ "${fail}" = 0 ] && echo "test_home_move: PASS" || echo "test_home_move: FAIL"
exit "${fail}"
