#!/bin/bash
# make-patch.sh — the switch as two patches, made from HEAD in a throwaway copy (DGO-2994). The live tree is only read.
#
#   bash make-patch.sh OUT_DIR          → OUT_DIR/logo-switch-office.patch, logo-switch-azaria.patch, switch-plan.json,
#                                         switch-lints.txt (G27 + G82 before and after, compared as a difference)
#   BASE=<commit> bash make-patch.sh …  → from that commit instead of HEAD
#
# OUT_DIR is the run's notes folder (context/private/daily/…/logo), never this tracked folder. The four files are
# written there only at the end, all together, so a run that fails leaves the previous ones untouched.
# The office patch: today's i0 → the new logo in every file that draws it (apply.py finds them, mechanically).
# The Azaria patch: the bot's picture and the Azaria app's header «ע» → Azaria's line. It goes on top of the office one.
set -euo pipefail
export LC_ALL=C.UTF-8 LANG=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
REPO=${REPO:-/home/owner/MyDGO}
TOOL=$(cd "$(dirname "$0")" && pwd)
[ -n "${1:-}" ] || { echo "usage: make-patch.sh OUT_DIR   (the run's notes, e.g. context/private/daily/2026-12-09-wed/shabbat/logo)"; exit 2; }
OUT=$(mkdir -p "$1" && cd "$1" && pwd)
[ "$OUT" != "$TOOL" ] || { echo "OUT_DIR is this tool's own tracked folder — give the run's notes folder"; exit 2; }
BASE=$(git -C "$REPO" rev-parse --short "${BASE:-HEAD}")   # read once: the patches apply to it
W=$(mktemp -d /tmp/logo-switch.XXXXXX)
# remove ONLY the throwaway folder made here under /tmp (never the office tree), however the run ends
cleanup() { cd /; case "$W" in /tmp/logo-switch.*) rm -rf -- "$W" ;; esac; }
trap cleanup EXIT
T="$W/tree"; R="$W/out"; mkdir -p "$T" "$R"
echo "throwaway copy of $BASE: $T"
git -C "$REPO" archive "$BASE" | tar -x -C "$T"
cd "$T"
git init -q && git add -A && git -c user.name=probe -c user.email=probe@invalid commit -qm "HEAD"
lints() {
  echo "== $1"
  python3 scripts/refactor/theme-token-lint.py > "$W/g27.txt" 2>&1 && echo "G27 ok" || { echo "G27 FAIL"; grep -v '^ok ' "$W/g27.txt" | head -12 || true; }
  python3 scripts/refactor/palette-lint.py > "$W/g82.txt" 2>&1 && echo "G82 ok" || { echo "G82 FAIL"; grep -v '^ok ' "$W/g82.txt" | head -12 || true; }
}
{
  lints "HEAD, before"
  python3 "$TOOL/apply.py" --write "$T" --plan "$R/switch-plan.json"
  # the plan names the office's commit (apply.py, run in the copy, saw the copy's own first commit)
  python3 -c "import json,sys;p=sys.argv[1];d=json.load(open(p));d['head']=sys.argv[2];d.pop('root',None);json.dump(d,open(p,'w'),indent=1,ensure_ascii=False)" "$R/switch-plan.json" "$BASE"
  # --full-index: every file's result hash in full (git shortens text hunks' by default); apply-logo.sh checks them
  git add -A && git diff --cached --binary --full-index HEAD > "$R/logo-switch-office.patch"
  git -c user.name=probe -c user.email=probe@invalid commit -qm office
  lints "after the office patch"
  python3 "$TOOL/apply.py" --write "$T" --azaria-only
  git add -A && git diff --cached --binary --full-index HEAD > "$R/logo-switch-azaria.patch"
  git -c user.name=probe -c user.email=probe@invalid commit -qm azaria
  lints "after the Azaria patch"
} 2>&1 | tee "$R/switch-lints.txt"
[ -s "$R/logo-switch-office.patch" ] && [ -s "$R/logo-switch-azaria.patch" ] || { echo "a patch came out empty — nothing written to $OUT"; exit 1; }
git diff --stat HEAD~2 HEAD | tail -1
mv -f -- "$R/logo-switch-office.patch" "$R/logo-switch-azaria.patch" "$R/switch-plan.json" "$R/switch-lints.txt" "$OUT/"
ls -la "$OUT"/logo-switch-*.patch
