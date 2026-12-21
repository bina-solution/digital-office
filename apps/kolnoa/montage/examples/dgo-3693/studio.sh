#!/usr/bin/env bash
# DGO-3693 — the film's steps inside the studio (kolnoa's own container: node 22, ffmpeg, a headless Chrome).
#
#   studio.sh shots              the seven screens into project/shots/, client names and messages blurred in
#   studio.sh setup              HyperFrames 0.10.4 + GSAP into .tool/ (nothing outside the film's folder)
#   studio.sh check              lint + validate the composition
#   studio.sh snap <t> [t …]     stills of the composition at those seconds → out/snap/
#   studio.sh render [quality] [workers]   the silent picture → out/picture.mp4
#   studio.sh mix                bed ducked under the voice, two passes to −14 LUFS, muxed → out/reel.mp4
#   studio.sh sheet              a contact sheet of the finished reel → out/sheet.png
#   studio.sh clean              .tool/, the npm cache and the home the tools wrote — the film stays
#
# Everything the tools write (npm's cache, a browser they fetch) lands under the film's folder, so `clean`
# leaves the studio as it was found.
set -euo pipefail
P="${FILM_DIR:-/work/projects/dgo-3693}"
TOOL="$P/.tool"
export HOME="$P/.home" npm_config_cache="$P/.npm" npm_config_update_notifier=false PUPPETEER_SKIP_DOWNLOAD=1
HF="$TOOL/node_modules/.bin/hyperframes"
mkdir -p "$P/out" "$HOME"
# The studio already carries a headless Chrome (Playwright's); HyperFrames is pointed at it instead of fetching
# its own — the container has no unzip to unpack that download with (doctor: «Archive extractor Not found»).
shell="$(ls /opt/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell 2>/dev/null | head -1 || true)"
[ -n "$shell" ] && export PRODUCER_HEADLESS_SHELL_PATH="$shell"

measure() {   # integrated loudness of a file, as loudnorm's first pass reads it → JSON on stdout
  ffmpeg -hide_banner -nostats -i "$1" -af "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json" -f null - 2>&1 |
    python3 -c 'import sys, json; t = sys.stdin.read(); print(json.dumps(json.loads(t[t.rindex("{"):t.rindex("}") + 1])))'
}
field() { python3 -c 'import sys, json; print(json.loads(sys.argv[1])[sys.argv[2]])' "$1" "$2"; }

case "${1:-}" in
shots)
  mkdir -p "$P/project/shots"; cd "$P"
  # Azaria: the five places that carry a client's name; the mail list: every subject and preview
  bash prep_shots.sh raw/azaria.png project/shots/azaria.png \
    52:598:232:46 412:726:64:46 52:852:250:42 518:868:154:46 412:1008:82:46
  bash prep_shots.sh raw/mail.png project/shots/mail.png \
    130:208:535:80 130:352:535:80 130:552:535:80 130:696:535:80 130:840:535:80 \
    130:984:535:80 130:1128:535:80 130:1272:535:80 130:1416:535:80 130:1560:535:80
  for n in drive openwebui kolnoa computers home; do bash prep_shots.sh "raw/$n.png" "project/shots/$n.png"; done
  ls -la project/shots
  ;;
setup)
  mkdir -p "$TOOL"; cd "$TOOL"
  [ -f package.json ] || echo '{"private": true}' > package.json
  npm install --no-audit --no-fund hyperframes@0.10.4 gsap@3
  cp node_modules/gsap/dist/gsap.min.js "$P/project/gsap.min.js"
  # the highlighted word's serif is the studio's own Frank Ruehl (Culmus); the composition names it by file
  cp /usr/share/fonts/truetype/culmus/FrankRuehlCLM-BoldOblique.ttf "$P/project/fonts/"
  node -e 'for (const n of ["hyperframes", "gsap"]) console.log(n, require("./node_modules/" + n + "/package.json").version)'
  "$HF" telemetry disable || true      # the tool reports its usage to its maker unless told not to
  "$HF" doctor || true
  ;;
check)
  cd "$P/project"
  "$HF" lint
  "$HF" validate
  ;;
snap)
  shift; rm -rf -- "$P/out/snap"; mkdir -p "$P/out/snap"; cd "$P/project"
  "$HF" snapshot --at "$(IFS=,; echo "$*")" --no-end --output "$P/out/snap"
  cd "$P/out/snap"
  ls -1v -- *.png | while read -r f; do printf "file '%s'\nduration 1\n" "$f"; done > list.txt
  n="$(ls -1 -- *.png | wc -l)"; cols=6; rows=$(((n + cols - 1) / cols))
  ffmpeg -hide_banner -loglevel error -y -f concat -safe 0 -i list.txt -vf "scale=360:640,tile=${cols}x${rows}" \
    -frames:v 1 -q:v 5 "$P/out/snap-sheet.jpg"
  ls -1v -- *.png | tr '\n' ' '; ls -la "$P/out/snap-sheet.jpg"
  ;;
render)
  cd "$P/project"
  "$HF" render --quality "${2:-high}" --fps 30 --workers "${3:-2}" --output "$P/out/picture.mp4"
  ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate,duration -of csv=p=0 "$P/out/picture.mp4"
  ;;
mix)
  cd "$P"
  v="$(measure audio/narration.flac)"; b="$(measure audio/bed.flac)"
  # the bed sits 15 LU under the voice before the voice ducks it further
  gain="$(python3 -c 'import sys; print(round(float(sys.argv[1]) - 15 - float(sys.argv[2]), 2))' "$(field "$v" input_i)" "$(field "$b" input_i)")"
  echo "voice $(field "$v" input_i) LUFS, bed $(field "$b" input_i) LUFS, bed gain ${gain} dB"
  ffmpeg -hide_banner -loglevel error -y -i audio/narration.flac -i audio/bed.flac -filter_complex \
    "[0:a]aformat=channel_layouts=stereo,asplit=2[v][sc];[1:a]aformat=channel_layouts=stereo,volume=${gain}dB[b];[b][sc]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[duck];[v][duck]amix=inputs=2:normalize=0:duration=first[m]" \
    -map "[m]" -ar 48000 out/premix.wav
  m="$(measure out/premix.wav)"
  ffmpeg -hide_banner -loglevel error -y -i out/premix.wav -af \
    "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=$(field "$m" input_i):measured_TP=$(field "$m" input_tp):measured_LRA=$(field "$m" input_lra):measured_thresh=$(field "$m" input_thresh):offset=$(field "$m" target_offset):linear=true" \
    -ar 48000 out/mix.wav
  ffmpeg -hide_banner -loglevel error -y -i out/picture.mp4 -i out/mix.wav -map 0:v:0 -map 1:a:0 -c:v copy \
    -c:a aac -b:a 192k -movflags +faststart -shortest out/reel.mp4
  ffmpeg -hide_banner -nostats -i out/reel.mp4 -af ebur128=peak=true -f null - 2>&1 | tail -12
  ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate,sample_rate,channels:format=duration,size -of default=nw=1 out/reel.mp4
  ;;
sheet)
  cd "$P"
  ffmpeg -hide_banner -loglevel error -y -i out/reel.mp4 -vf "fps=1/2,scale=216:384,tile=10x2" -frames:v 1 out/sheet.png
  ls -la out/sheet.png
  ;;
clean)
  rm -rf -- "$TOOL" "$P/.npm" "$P/.home"
  ls -la "$P"
  ;;
*)
  sed -n '2,13p' "$0"; exit 2
  ;;
esac
