#!/usr/bin/env bash
# test_stop_off_apps.sh — `dgo apps disable <app>` stops what it switched off (DGO-995): lib.sh stop_off_apps, read
# out of lib.sh itself, with docker and the compiler's answer (off_services) stubbed. No docker, no office.
#     bash scripts/test_stop_off_apps.sh
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
fn=""
for f in off_running stop_off_services stop_off_one stop_off_apps; do
  one="$(awk -v f="${f}" 'index($0, f "() {") == 1 {on=1} on {print} on && /^}/ {exit}' "${HERE}/scripts/lib.sh")"
  [ -n "${one}" ] || { echo "FAIL  lib.sh no longer defines ${f}"; exit 1; }
  fn="${fn}${one}"$'\n'
done
bad=0
# run <off_services answer|FAIL> <running "svc=id …"> <stop rc> <apps…> — prints the function's lines, then the
# docker calls it made (one per line, "docker …"), then "[rc] N"
run() {
  local off="$1" running="$2" stoprc="$3"; shift 3
  OFF="${off}" RUNNING="${running}" STOPRC="${stoprc}" PN="${PROJECT-proj}" CFG="${CONFIG_NAME-}" bash -c '
    say() { printf "%s\n" "$*"; }; cy=""; cr=""; c0=""; COMPOSE_PROJECT_NAME="${PN}"
    # compose'"'"'s own name for the project, as `dcx config --format json` answers it
    # UPNEW: the up replaced the container of n8n
    dcx() { if [ "$1" = up ]; then echo "dcx $* [held ${DGO_HEAVY_HELD:-0}]" >> /tmp/stopoff.calls.$$; [ -z "${UPNEW}" ] || RUNNING="${RUNNING/n8n=m/n8n=new}"; return "${UPRC:-0}"; fi
            [ -n "${CFG}" ] && printf "{\"name\": \"%s\"}\n" "${CFG}"; return 0; }
    cli_name() { echo dgo; }; REPO_ROOT=/nonexistent
    # BUSY: a turn that never comes, as the real one ends it — die, so the command stops there
    heavy_admit() { echo "turn taken" >> /tmp/stopoff.calls.$$; [ -z "${BUSY:-}" ] || { cat /tmp/stopoff.calls.$$; rm -f /tmp/stopoff.calls.$$; echo "[rc] 1"; exit 1; }; }; heavy_release() { echo "turn given back" >> /tmp/stopoff.calls.$$; }
    # who does an off part'"'"'s work, as the compiler answers it (part_answerer): "<part>=<service> <dir>;<every off service>"
    part_answerer() { [ "${ANSWERS}" != FAIL ] || return 1; [ "${ANSWERS%%=*}" = "$1" ] && printf "%s\n" "${ANSWERS#*=}" | tr ";" "\n"; return 0; }
    off_services() { [ "${OFF}" = FAIL ] && return 1; printf "%b\n" "${OFF}"; }
    docker() { echo "docker $*" >> /tmp/stopoff.calls.$$
      case "$1" in
        ps) local svc=""; for a in "$@"; do case "$a" in label=com.docker.compose.service=*) svc="${a#*service=}";; esac; done
            for p in ${RUNNING}; do [ "${p%%=*}" = "${svc}" ] && echo "${p#*=}"; done; return 0 ;;
        stop) return "${STOPRC}" ;;
      esac; }
    eval "$1"; shift; stop_off_apps "$@"; rc=$?
    cat /tmp/stopoff.calls.$$ 2>/dev/null; rm -f /tmp/stopoff.calls.$$; echo "[rc] ${rc}"' _ "${fn}" "$@" 2>&1
}
check() { if grep -qF -- "$2" <<<"$3"; then echo "PASS  $1"; else echo "FAIL  $1 — wanted «$2» in:"; sed 's/^/        /' <<<"$3"; bad=1; fi; }
nope()  { if grep -qF -- "$2" <<<"$3"; then echo "FAIL  $1 — «$2» in:"; sed 's/^/        /' <<<"$3"; bad=1; else echo "PASS  $1"; fi; }

o="$(run 'forge\tgit\tdisabled\ngit\tgit\tdisabled\nother\tx\tdisabled' 'forge=c1 other=c9' 0 git)"
check "the app's running service is stopped, volumes kept" "git: switched off — stopped: forge (volumes kept)" "$o"
check "…by its compose project's label" "docker stop -t 20 c1" "$o"
check "…looked up in THIS project" "label=com.docker.compose.project=proj" "$o"
nope  "another switched-off app's container is left alone" "docker stop -t 20 c9" "$o"
check "…and it answers 0" "[rc] 0" "$o"

o="$(run 'other\tx\tdisabled' 'supabase=c3' 0 supabase)"
check "a switched-off app an enabled app requires keeps its containers" "supabase: switched off — its containers stay up while an enabled app requires it" "$o"
nope  "…and nothing is stopped" "docker stop" "$o"

o="$(run 'forge\tgit\tdisabled' '' 0 git)"
check "nothing running: said, nothing stopped" "git: switched off — nothing of it was running" "$o"

o="$(run 'forge\tgit\tdisabled' 'forge=c1' 1 git)"
check "a stop that fails is said" "git: could not stop forge" "$o"
check "…and answers non-zero" "[rc] 1" "$o"

o="$(run FAIL 'forge=c1' 0 git)"
check "the compiler does not answer: nothing stopped, said" "nothing stopped" "$o"
nope  "…no docker call at all" "docker " "$o"
check "…non-zero" "[rc] 1" "$o"

o="$(run 'a1\tdgo-extend\tdisabled\na2\tdgo-extend\tdisabled\nb1\tcomputers\tdisabled' 'a1=i1 a2=i2 b1=i3' 0 dgo-extend computers)"
check "every app named is stopped (the item's case: several at once)" "dgo-extend: switched off — stopped: a1 a2 (volumes kept)" "$o"
check "…the second one too" "computers: switched off — stopped: b1 (volumes kept)" "$o"

# a Latin-named checkout (vps1's digital-office): lib.sh leaves COMPOSE_PROJECT_NAME empty — compose's own name
o="$(PROJECT= CONFIG_NAME=digital-office run 'forge\tgit\tdisabled' 'forge=c1' 0 git)"
check "no COMPOSE_PROJECT_NAME: the project compose names is used" "label=com.docker.compose.project=digital-office" "$o"
check "…and the app is stopped" "git: switched off — stopped: forge (volumes kept)" "$o"
o="$(PROJECT= CONFIG_NAME= run 'forge\tgit\tdisabled' 'forge=c1' 0 git)"
check "no name at all: refused, said" "could not tell this office's compose project — nothing stopped" "$o"
nope  "…no docker call" "docker " "$o"
check "…non-zero" "[rc] 1" "$o"

# a part whose work the app's own service does from now on (DGO-4038, n8n's queue): every worker stops, the second
# part's too, and only then n8n starts in its new mode; what the part left behind is the app's hook's
export UPRC ANSWERS UPNEW=
tmp="$(mktemp -d)"; trap 'rm -rf "${tmp}"' EXIT; mkdir "${tmp}/hooks"
printf '#!/bin/sh\necho "part-off hook $*"\n' > "${tmp}/hooks/part-off"; chmod +x "${tmp}/hooks/part-off"
q='hook\tn8n-queue\tdisabled\nw1\tn8n-queue\tdisabled\nw2\tn8n-worker-2\tdisabled'
UPRC=0 ANSWERS="n8n-queue=n8n ${tmp};hook w1 w2"
o="$(run "${q}" 'n8n=m hook=h w1=w w2=x' 0 n8n-queue n8n-worker-2)"
seq="$(grep -E '^(docker stop|dcx up|turn)' <<<"${o}" | sed 's/ -d .* \([^ ]*\) \[held.*/ … \1/' | awk '!seen[$0]++' | tr '\n' '|')"
if [ "${seq}" = "turn taken|docker stop -t 20 h|docker stop -t 20 w|docker stop -t 20 x|dcx up … n8n|turn given back|" ]; then echo "PASS  the turn first; every worker stops, the second part's too; then n8n starts in its new mode"
else echo "FAIL  the order was «${seq}»"; bad=1; fi
check "…n8n waited for until it answers" "dcx up -d --no-deps --no-build --wait" "$o"
check "…on the turn it already has: it never queues again with the workers down" "[held 1]" "$o"
check "…all said as stopped" "n8n-queue: switched off — stopped: hook w1 w2 (volumes kept)" "$o"
check "…and the hook told which part" "part-off hook n8n-queue" "$o"
o="$(run "${q}" 'n8n=m' 0 n8n-queue)"
check "the part's containers already down: n8n is still moved to its new mode" "dcx up" "$o"
check "…and what was left is cleared" "part-off hook n8n-queue" "$o"
o="$(BUSY=1 run "${q}" 'n8n=m hook=h w1=w' 0 n8n-queue)"
nope  "no turn on this engine: nothing stops" "docker stop" "$o"
check "…non-zero" "[rc] 1" "$o"
keep="${ANSWERS}"; ANSWERS=FAIL
o="$(run "${q}" 'n8n=m hook=h w1=w' 0 n8n-queue)"
nope  "who takes the work over is not known: nothing stops" "docker stop" "$o"
check "…said" "the compiler did not say what does its work from now on" "$o"
check "…non-zero" "[rc] 1" "$o"
ANSWERS="${keep}"
UPRC=1
o="$(run "${q}" 'n8n=m hook=h w1=w' 0 n8n-queue)"
check "n8n not replaced: the part is given back" "docker start h w" "$o"
nope  "…no hook" "part-off hook" "$o"
nope  "…and never said as switched off" "switched off" "$o"
check "…non-zero" "[rc] 1" "$o"
UPNEW=1
o="$(run "${q}" 'n8n=m hook=h w1=w' 0 n8n-queue)"
nope  "n8n replaced and not answering yet: no worker beside it" "docker start" "$o"
check "…said, with how to finish" "the same command again finishes it" "$o"
nope  "…no hook yet" "part-off hook" "$o"
UPRC=0 UPNEW=
o="$(run "${q}" 'n8n=m hook=h w1=w' 1 n8n-queue)"
nope  "a worker that does not stop: n8n is left as it is" "dcx up" "$o"
nope  "…and the queue is not cleared under it" "part-off hook" "$o"
o="$(run "${q}" 'hook=h w1=w' 0 n8n-queue)"
check "n8n itself not running: the part stops" "n8n-queue: switched off — stopped: hook w1 (volumes kept)" "$o"
nope  "…and nothing is started" "dcx up" "$o"
exit ${bad}
