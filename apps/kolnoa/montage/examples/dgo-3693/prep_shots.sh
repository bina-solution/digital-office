#!/usr/bin/env bash
# DGO-3693 — a screen for the film, with what must not be filmed blurred INTO the picture (kolnoa's rule:
# never film business data — client names, messages). The names are gone from the file itself, not covered
# by a layer of the composition.
#
#   prep_shots.sh <in.png> <out.png> [x:y:w:h ...]      regions in the picture's own pixels
#
# Runs where ffmpeg is: the studio (kolnoa). With no region the picture is copied as it is.
set -euo pipefail
in="${1:?in.png}"; out="${2:?out.png}"; shift 2
if [ "$#" -eq 0 ]; then cp -- "$in" "$out"; exit 0; fi

n=$#
graph="[0:v]format=gbrp,split=$((n + 1))[base]"
for i in $(seq 1 "$n"); do graph+="[c$i]"; done
last="base"; i=0
for r in "$@"; do
  i=$((i + 1))
  IFS=: read -r x y w h <<<"$r"
  case "$x$y$w$h" in *[!0-9]*|"") echo "prep_shots: bad region '$r' (want x:y:w:h)" >&2; exit 2 ;; esac
  graph+=";[c$i]crop=$w:$h:$x:$y,gblur=sigma=14[b$i];[$last][b$i]overlay=$x:$y[o$i]"
  last="o$i"
done
ffmpeg -hide_banner -loglevel error -y -i "$in" -filter_complex "$graph" -map "[$last]" -frames:v 1 -pix_fmt rgb24 "$out"
