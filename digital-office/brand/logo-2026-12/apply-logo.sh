#!/bin/bash
# apply-logo.sh — the owner said yes: land the new logo in one step (DGO-2994). Run as owner in /home/owner/MyDGO.
#
#   bash apply-logo.sh office            the office's new logo everywhere it is drawn (24 files + 9 pictures)
#   bash apply-logo.sh all               the office's logo, then Azaria's mark (the bot's picture, the app's header)
#   bash apply-logo.sh azaria            Azaria's mark only, on top of an office logo that already landed
#   … --no-commit                        apply and check, leave the commit to you
#
# It applies the patches make-patch.sh made from HEAD, next to this script. If HEAD moved under the same files,
# `git apply --check` says so before anything is written; then make them again from the new HEAD (one minute):
#   bash digital-office/brand/logo-2026-12/make-patch.sh context/private/daily/2026-12-09-wed/shabbat/logo
# Other writers share this checkout. Nothing of theirs is committed or overwritten:
#   * a file of the patches with uncommitted changes refuses the run;
#   * the patches go in as ONE all-or-nothing `git apply`;
#   * before the commit every file must hold exactly the patch's result (its blob hash);
#   * any failure after the apply undoes it with `git apply -R` (only the patch's own hunks).
# After it: push hp-dgo (the office deploys by git). The console, the site and the apps then serve the new files,
# and the Telegram bot's picture follows on look.py's next cycle (it uploads when dgo-mark.jpg changes).
set -uo pipefail
export LC_ALL=C.UTF-8 LANG=C.UTF-8 GIT_LITERAL_PATHSPECS=1
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=${REPO:-/home/owner/MyDGO}
WHAT=${1:-}; COMMIT=1
case "$WHAT" in office) P=(office) ;; all) P=(office azaria) ;; azaria) P=(azaria) ;; *) echo "usage: apply-logo.sh office|all|azaria [--no-commit]"; exit 2 ;; esac
case "${2:-}" in "") ;; --no-commit) COMMIT=0 ;; *) echo "unknown argument: $2 (only --no-commit)"; exit 2 ;; esac
cd "$REPO" || exit 1
[ "$(git rev-parse --abbrev-ref HEAD)" = "hp-dgo" ] || { echo "not on hp-dgo — refusing"; exit 1; }
FILES=()
for p in "${P[@]}"; do
  f="$HERE/logo-switch-$p.patch"
  [ -s "$f" ] || { echo "missing: $f"; exit 1; }
  FILES+=("$f")
done
# the files the patches write, and the blob each must hold afterwards (make-patch.sh writes them in full;
# a hash git shortened still has to be its prefix, at least 7 characters)
mapfile -t PATHS < <(cat "${FILES[@]}" | git apply --numstat | cut -f3 | sort -u)
declare -A WANT
while read -r path hash; do WANT[$path]=$hash; done < <(cat "${FILES[@]}" | awk '
  /^diff --git /{ p=$4; sub(/^b\//, "", p) }
  /^index [0-9a-f]+\.\.[0-9a-f]+/{ split($2, h, /\.\./); print p, h[2] }')
[ "${#PATHS[@]}" -gt 0 ] && [ "${#WANT[@]}" -eq "${#PATHS[@]}" ] || { echo "the patches name ${#PATHS[@]} files but give ${#WANT[@]} results — refusing"; exit 1; }
dirty=$(git status --porcelain -- "${PATHS[@]}")
[ -z "$dirty" ] || { echo "uncommitted changes in files the patches write — refusing:"; echo "$dirty"; exit 1; }
cat "${FILES[@]}" | git apply --check || { echo "the patches do not apply to this HEAD — make them again (see the top of this file)"; exit 1; }

# G27 (the mark's copies) and G82 (the palette), as a difference: what fails before is someone else's.
lints() { { python3 scripts/refactor/theme-token-lint.py && echo "G27 rc=0" || echo "G27 rc=$?"
            python3 scripts/refactor/palette-lint.py && echo "G82 rc=0" || echo "G82 rc=$?"; } 2>&1 | grep -v '^ok ' || true; }
undo() {   # the patches' own hunks only, last patch first; each `git apply -R` is all-or-nothing
  echo "undoing: $1"
  git restore --staged -- "${PATHS[@]}" 2>/dev/null
  local ok=1 i
  for ((i = ${#FILES[@]} - 1; i >= 0; i--)); do git apply -R "${FILES[$i]}" || ok=0; done
  if [ "$ok" = 1 ]; then echo "undone: the files are as HEAD has them"
  else echo "the undo did not apply cleanly (someone changed a file meanwhile) — these need a look: ${PATHS[*]}"; fi
  exit 1
}
before=$(lints)
cat "${FILES[@]}" | git apply || { echo "git apply failed — nothing was written (it is all-or-nothing)"; exit 1; }
echo "applied: ${P[*]} (${#PATHS[@]} files)"
after=$(lints)
[ "$before" = "$after" ] || { diff <(echo "$before") <(echo "$after"); undo "the lints changed"; }
echo "G27, G82: nothing new ($(echo "$after" | grep -c 'rc=0') of 2 clean, as before)"
# a copy of today's mark that HEAD gained after the patches were made would be left behind
left=$(git grep -l -F 'M429.06 276.79' | grep -v -e '^digital-office/brand/io/' -e '^digital-office/brand/logo-2026-12/' \
       -e '^legacy/' -e '^ci-artifacts/' -e '^context/' || true)
if [ -n "$left" ] && [ "$WHAT" != azaria ]; then echo "$left"; undo "these still draw today's mark: make the patches again"; fi
check() { local path want
          for path in "${PATHS[@]}"; do
            want=${WANT[$path]}
            [ "${#want}" -ge 7 ] && [[ "$(git hash-object -- "$path")" == "$want"* ]] || { echo "changed by someone else meanwhile: $path"; return 1; }
          done; }
check || undo "a file is not the patch's result"
git diff --stat -- "${PATHS[@]}" | tail -1
[ "$COMMIT" = 1 ] || { echo "applied, not committed (--no-commit): git commit --only -- <the ${#PATHS[@]} files>"; exit 0; }
M=$(mktemp)
EXTRA=""
[ "$WHAT" = all ] && EXTRA=", and Azaria's mark: the line standing"
{
  if [ "$WHAT" = azaria ]; then echo "brand: Azaria's mark — the office logo's line, standing (DGO-2994)"
  else echo "brand: the new logo — the i0 turned 90°, the i one white line («נראה כמו לפטופ»)$EXTRA (DGO-2994)"; fi
  echo
  echo "The owner's yes on the examples (digital-office/brand/logo-2026-12/). Made by make-patch.sh from HEAD,"
  echo "applied by apply-logo.sh $WHAT."
  echo
  echo "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
} > "$M"
git add -- "${PATHS[@]}" && check || { rm -f -- "$M"; undo "staging found a changed file"; }
git -c user.name="Bina Claude (hp-laptop)" -c user.email="claude@hp-laptop.invalid" commit -q --only --file="$M" -- "${PATHS[@]}" \
  || { rm -f -- "$M"; undo "the commit failed"; }
rm -f -- "$M"
git log --oneline -1
