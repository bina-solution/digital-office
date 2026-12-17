# where.sh — WHERE «קולנוע»'s film CLI runs, for its hooks. Sourced by hooks/*; defines kolnoa_cli. The CLI runs on
# this machine with python3 (standard library), and its browser, synthesizer and ffmpeg steps run in local images,
# capped at 2 CPUs and 2 GB (apps/kolnoa/kolnoa/tools.py). Nothing is pulled. The studio's verbs (capture, render,
# stitch, renders, pipelines, run) run inside the app's service instead (docker-compose.yml, montage/).
KOLNOA_DIR="$(npath "${REPO_ROOT}")/apps/kolnoa"
export KOLNOA_HOME="${KOLNOA_HOME:-$(npath "${REPO_ROOT}")/data/kolnoa/projects}"
# the brand a film is drawn in (kolnoa/paper.py), as the office's .env names it; unset is the office's own palette
export KOLNOA_BRAND_CSS="${KOLNOA_BRAND_CSS:-$(read_env_value KOLNOA_BRAND_CSS)}"
export KOLNOA_BRAND_FONT="${KOLNOA_BRAND_FONT:-$(read_env_value KOLNOA_BRAND_FONT)}"
# the local images the film CLI runs its steps in (kolnoa/tools.py), as the office's .env names them: an office whose
# images carry other tags (the Dell: the browser + numpy in digital-office-kolnoa-render, ffmpeg in the studio's own
# image) says so once, not on every call (DGO-2629). Unset keeps tools.py's defaults.
for _k in KOLNOA_RENDER_IMAGE KOLNOA_FFMPEG_IMAGE KOLNOA_RENDER2_IMAGE KOLNOA_AUDIO_IMAGE; do
  [ -n "${!_k:-}" ] || { _v="$(read_env_value "${_k}")"; [ -z "${_v}" ] || export "${_k}=${_v}"; }
done
# the studio's store (docker-compose.yml's /work) as the compose resolves it: KOLNOA_WORK_DIR, relative to this app's
# folder, else data/kolnoa/work — `master` puts a film beside the studio's renders, and reads its /work/… paths
_kw="${KOLNOA_WORK_DIR:-$(read_env_value KOLNOA_WORK_DIR)}"
case "${_kw}" in "") _kw="$(npath "${REPO_ROOT}")/data/kolnoa/work" ;; /*) ;; *) _kw="${KOLNOA_DIR}/${_kw}" ;; esac
export KOLNOA_WORK_DIR="${_kw}"
kolnoa_cli() {
  python3 "${KOLNOA_DIR}/cli.py" "$@"
}
# Where to go when the studio's service is not running here: on one of the herd's offices that is not the one the
# herd runs kolnoa on (apps/computers/herd.yaml `apps:`), that office through the link — never `apps enable` here,
# which would build the 4.8 GB studio on a machine the herd keeps light (DGO-2629). Prints the way, for a message.
kolnoa_way() {
  local home
  home="$(python3 - "${REPO_ROOT}/scripts" "${REPO_ROOT}/apps/computers/herd.yaml" "$(read_env_value DGO_OFFICE_ID)" \
    2>/dev/null <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import herd_home
offices, apps = herd_home.herd(sys.argv[2])
names = lambda k: [str(a) for a in (offices.get(k) or {}).get("aliases") or []] + [k]
home, me = str(apps.get("kolnoa") or ""), sys.argv[3].lower()
ours = {n.lower() for k in offices for n in names(k)}
print(names(home)[0] if home and me in ours and me not in {n.lower() for n in names(home)} else "")
PY
)"
  if [ -n "${home}" ]; then echo "the herd runs it on ${home}: ./dgo via ${home} kolnoa $*"
  else echo "./dgo apps enable kolnoa"; fi
}
