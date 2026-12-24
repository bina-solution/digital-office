#!/bin/sh
# carry-home.sh ask|carry — runs in a throwaway container with /src = bina-ds' home (read-only) and /dst = azaria's
# (hooks/migrate). A file of its own, so no quoting nests: a run of the HP's cut-over lost this step to an apostrophe.
#   ask    none (nothing to carry) | kept (carried, and nothing written there since) | needed |
#          short <need> KB, <free> KB free
#   carry  copies, and says how many conversations azaria's home holds after
# What goes: what a person accumulated. What stays in the old volume, which is kept: the profile's code (links into the
# image, made at every start), logs, the app's own token, and any folder the agent does not read (an archive).
#
# The copy is made ASIDE, checked whole, and only then put in place: a copy that broke in the middle leaves azaria's
# home as it was. Then:
#   - azaria's home holds no conversation: everything goes in, over what a first start wrote there;
#   - it holds some (azaria ran, or an update was rolled back and the old agent went on): what is missing there, and
#     what was written later in the old home. After one carry only what was written since it is looked at, so a
#     conversation deleted in azaria does not come back.
# A file that gives way is kept under /dst/.before-carry/<when>, and a settings file of azaria's own that stays in place
# of the old one is named.
set -eu
umask 077
DIRS="sessions attachments timeline storages llm-deepseek"
FILES=".anonymous-user-id .credentials.yaml settings.yaml settings.yaml.imported .settings-reimported default-engine.json seder.json model-scores.json cloud-prices.json llm-routes.live.json llm-routes-warm.json profiles/bina/cordis.patch.yml"
PLAIN="( -type f -o -type l )" KINDS="( -type f -o -type l -o -type d )"   # find's words: a socket is nobody's
MARK=/dst/.carried-from-bina-ds ASIDE=/dst/.carrying-from-bina-ds KEEP=/dst/.before-carry/$(date -u +%Y%m%dT%H%M%SZ)
count() { find "$1/sessions" -mindepth 2 -maxdepth 2 2>/dev/null | wc -l | tr -d ' '; }
# list <find's own tests…> — what goes, NUL-separated, relative to /src
list() {
  cd /src
  test_="$*"; set --
  for d in $DIRS; do if [ -d "$d" ] && [ ! -L "$d" ]; then set -- "$@" "./$d"; fi; done
  for f in $FILES; do if [ -f "$f" ] && [ ! -L "$f" ]; then set -- "$@" "./$f"; fi; done
  [ $# -gt 0 ] || return 0
  if [ -e "$MARK" ]; then set -- "$@" -newer "$MARK"; else set -- "$@" -true; fi
  # shellcheck disable=SC2086  # find's words, split on purpose
  find "$@" $test_ -print0
}
total() { ( cd "$1" && xargs -0 -r stat -c %s ) | awk '{n++; b += $1} END {print n + 0 " files, " b + 0 " bytes"}'; }

case "${1:-}" in
  ask)
    if [ -z "$(list "$PLAIN" | tr '\000' '\n' | head -n 1)" ]; then
      if [ -e "$MARK" ]; then echo kept; else echo none; fi
      exit 0
    fi
    if [ ! -e "$MARK" ] && [ "$(count /src)" = 0 ] && [ ! -e /src/.credentials.yaml ]; then echo none; exit 0; fi
    need=$(list "$PLAIN" | ( cd /src && du -ck --files0-from=- ) | awk 'END {print $1}')
    free=$(df -Pk /dst | awk 'NR==2 {print $4}')
    # a fifth over the copy, and 200 MB for whatever else writes meanwhile
    if [ "$free" -lt $((need + need / 5 + 204800)) ]; then echo "short $need KB, $free KB free"; exit 0; fi
    echo needed ;;
  carry)
    rm -rf "$ASIDE"; mkdir "$ASIDE"
    there=$(list "$PLAIN" | total /src)
    list "$KINDS" | tar -C /src --null --no-recursion -T - -cf - | tar -C "$ASIDE" --numeric-owner -xpf -
    here=$(cd "$ASIDE" && find . $PLAIN -print0 | total "$ASIDE")
    if [ "$there" != "$here" ]; then rm -rf "$ASIDE"; echo "$there there and $here copied"; exit 1; fi
    later=""; if [ -e "$MARK" ] || [ "$(count /dst)" -gt 0 ]; then later=-u; fi
    ( cd "$ASIDE" && find . $PLAIN ) | while IFS= read -r f; do
      [ -e "/dst/$f" ] || continue
      if [ -n "$later" ] && [ ! "$ASIDE/$f" -nt "/dst/$f" ]; then continue; fi
      if cmp -s "$ASIDE/$f" "/dst/$f" || [ -e "$KEEP/$f" ]; then continue; fi
      mkdir -p "$KEEP/$(dirname "$f")"; cp -a "/dst/$f" "$KEEP/$f"
    done
    # the same disk: a link and not a second copy, and each file whole at once. The single files first: a run killed
    # here finds no conversation in azaria's home and starts over
    own=""
    for f in $FILES; do
      [ -f "$ASIDE/$f" ] || continue
      mkdir -p "$(dirname "/dst/$f")"
      # shellcheck disable=SC2086
      cp -a --link --remove-destination $later "$ASIDE/$f" "/dst/$f"
      cmp -s "$ASIDE/$f" "/dst/$f" || own="$own $f"
    done
    # shellcheck disable=SC2086
    for d in $DIRS; do if [ -d "$ASIDE/$d" ]; then mkdir -p "/dst/$d"; cp -a --link --remove-destination $later "$ASIDE/$d/." "/dst/$d/"; fi; done
    date -u '+%FT%TZ' > "$MARK"
    rm -rf "$ASIDE"
    echo "$(count /dst) here, $(count /src) in the old home ($there)${own:+; azaria's own stay, being newer:$own}" ;;
  *) echo "usage: carry-home.sh ask|carry" >&2; exit 2 ;;
esac
