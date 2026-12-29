#!/usr/bin/env bash
# app-update.sh — apply ONE app's rebuilt image to the running office, and prove it landed.
#
#     ./dgo update <app|service> […]        [--force] [--timeout S]
#
# WHY THIS EXISTS. `./scripts/dc up -d --build <app>` is the documented way to deploy an app, and on
# 2026-10-12 it failed twice in the same hour, silently, while updating drive:
#
#   * THE BUILD SUCCEEDED AND NOTHING WAS REPLACED. Compose printed `Container drive-staging
#     Running`, and the container kept the image it had been started from — even though a new image
#     had just been built and tagged under the very name the service uses (`pull_policy: missing` +
#     `image:` means compose resolves the tag once and compares the CONFIGURATION, where the image
#     name is unchanged). A deploy that did nothing read exactly like a deploy that worked; the only
#     way to tell was to grep the served asset for the change (which is how it was caught). `--force
#     -recreate` is what the first case needs, unconditionally.
#   * NOBODY ASKED ABOUT HEALTH. An image that comes up unhealthy, or crash-loops, was reported by no
#     one: compose exits 0 as soon as the container is started.
#
# So: build, compare the image the CONTAINER runs against the one just built, replace only when they
# differ (or when --force), wait for the container's own healthcheck, and put the previous image back
# if it never gets healthy. One line per app, and it either says what changed or says why not.
#
# AN APP IS MORE THAN THE SERVICE OF ITS NAME, and some services run no image of their own (DGO-4206, 2026-12-24).
# `dgo update browser42` waited 1800 s for memory to build a service called browser42, which there is not; `dgo update
# dashboard` waited as long to «build» stock images, said «nothing to apply», and left dashboard-feed, which runs
# apps/dashboard/feed.py from the checkout, on the code it had read 26 hours before. So: an app with no service of its
# name is updated through all of its services; a service that builds nothing is not built, nor waited for; one whose
# process started before the program it runs from the checkout was written is recreated, and so are the app's other
# services in that state, unless the app says it is at work; the app's other services that have an image to build are
# named, not passed over in silence.
#
# BEFORE ANY OF THAT, the compile follows the checkout and a provider the checkout newly requires is brought
# up (DGO-1583, below the helpers): an update of an app that now needs an app this office never ran used to
# leave it without that provider until a whole `dgo run`.
#
# bina-ds IS LEFT TO ITS OWN DOOR and this verb says so: recreating it kills the agent that is
# running the command, so the recreate is handed to apps/azaria/self-update.sh through the guard in
# scripts/lib.sh (which waits for the asking conversation's turn to end and then continues it). This
# verb detects the hand-off and does not wait for a container it just asked to die.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "${HERE}/.." && pwd)"
# `--force` may arrive twice over: as this script's own flag, or as dgo's global one, which dgo
# consumes before dispatch and hands over in APP_UPDATE_FORCE (its own --force never reaches a verb).
FORCE="${APP_UPDATE_FORCE:-0}"
TIMEOUT="${APP_UPDATE_TIMEOUT:-240}"
ARGS=()
# a while loop, not `for arg in "$@"`: a `shift` inside a for loop never reached the S of `--timeout S`, which
# was then updated as if it named a service (the form `--timeout=S` was the only one that worked)
while [ "$#" -gt 0 ]; do
  case "$1" in
    --force)   FORCE=1 ;;
    --timeout) [ "$#" -gt 1 ] || { echo "usage: dgo update <app|service> […] [--force] [--timeout S]" >&2; exit 2; }
               TIMEOUT="$2"; shift ;;
    --timeout=*) TIMEOUT="${1#*=}" ;;
    # asking for the usage never deploys: `dgo update --help` compiled the checkout and queued `dc build --help`, and
    # `dgo update <app> --help` deployed the app (2026-12-13, issues/dgo-update-takes-help-*.yaml)
    -h|--help|help)
      echo "usage: dgo update <app|service> […] [--force] [--timeout S] — build, replace only what changed, prove it healthy"
      exit 0 ;;
    -*) echo "dgo update: no flag ${1} (it takes --force and --timeout S); nothing was built" >&2; exit 2 ;;
    *) ARGS+=("$1") ;;
  esac
  shift
done
set -- ${ARGS[@]+"${ARGS[@]}"}
[ "$#" -gt 0 ] || { echo "usage: dgo update <app|service> […] [--force] [--timeout S]" >&2; exit 2; }
case "${TIMEOUT}" in ''|*[!0-9]*) echo "usage: --timeout takes whole seconds (got '${TIMEOUT}')" >&2; exit 2 ;; esac
# what the compiler, the plan and the frame check print is Hebrew too: UTF-8 io everywhere, or Windows dies (G10)
export PYTHONIOENCODING=utf-8

dc() { "${REPO}/scripts/dc" "$@"; }
say() { printf '%s\n' "$*"; }
bad=0

# The image a container was STARTED from (by id) — the only thing that answers "did this deploy
# change anything", because the tag it was started from may since point at a different build.
running_image() { docker inspect -f '{{.Image}}' "$1" 2>/dev/null; }
container_image_name() { docker inspect -f '{{.Config.Image}}' "$1" 2>/dev/null; }

health_of() {
  local cid="$1"
  docker inspect -f '{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{end}}' "${cid}" 2>/dev/null
}

# code_behind <cid…> — the services among these running containers whose process started before the PROGRAM it runs from
# this checkout was written, one per line. The program: a file its entrypoint or command names (`python3 /app/feed.py`,
# `gunicorn app:app` in /app), read through a read-only mount of the checkout, with the files of its kind beside it, which
# it loads at its start. Nothing else that is mounted counts: a page is read at every request, and a script somebody keeps
# in a mounted folder of notes is not this service's (the reader: it recreated azaria's model routes for one).
code_behind() {
  [ "$#" -gt 0 ] || return 0
  docker inspect "$@" 2>/dev/null | python3 -c '
import datetime, json, os, posixpath, re, sys
KINDS = (".py", ".mjs", ".cjs", ".js", ".sh")
root = os.path.realpath(sys.argv[1])
def on_host(path, mounts):
    """The file of this checkout a path of the container is, or None: the deepest mount that holds it decides."""
    held = [m for m in mounts if path == m["Destination"] or path.startswith(m["Destination"].rstrip("/") + "/")]
    if not held:
        return None
    m = max(held, key=lambda m: len(m["Destination"]))
    src = os.path.realpath(m.get("Source") or "/")
    if m.get("Type") != "bind" or m.get("RW") or not (src + os.sep).startswith(root + os.sep):
        return None
    return os.path.join(src, path[len(m["Destination"].rstrip("/")):].lstrip("/")).rstrip("/")
def written(f):
    try:
        return os.path.getmtime(f)
    except OSError:
        return 0.0
def beside(f):
    kind = os.path.splitext(f)[1]
    if kind not in KINDS:
        return [f]
    d = os.path.dirname(f)
    return [f] + [os.path.join(d, n) for n in os.listdir(d) if n.endswith(kind) and not n.startswith("test_")]
try:
    rows = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for c in rows:
    st, conf = c.get("State") or {}, c.get("Config") or {}
    if not st.get("Running"):
        continue
    try:
        started = datetime.datetime.fromisoformat(st.get("StartedAt", "")[:19]).replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        continue
    at = conf.get("WorkingDir") or "/"
    mounts = [m for m in c.get("Mounts") or [] if m.get("Destination")]
    program = set()
    for word in (conf.get("Entrypoint") or []) + (conf.get("Cmd") or []):
        names = re.findall(r"(?<![\w./-])/[\w./@+-]+", word) if " " in word or word.startswith("/") else [
            posixpath.join(at, word), posixpath.join(at, word.split(":")[0] + ".py")]
        for n in names:
            f = on_host(posixpath.normpath(n), mounts)
            if f and os.path.isfile(f):
                program.update(beside(f))
    if program and max(map(written, program)) > started + 1:
        print((conf.get("Labels") or {}).get("com.docker.compose.service", ""))' "${REPO}" 2>/dev/null
}

# at_work <root> <app> — the app's own hooks/busy says it is in use right now (a call), as follow.sh's busy_apps asks it
at_work() {
  local hook="${REPO}/$1/$2/hooks/busy" cap=""
  [ -x "${hook}" ] || return 1
  command -v timeout >/dev/null 2>&1 && cap="timeout -k 5 30"
  ${cap} bash "${hook}" </dev/null >/dev/null 2>&1
}

# service_facts <svc…> — what compose's config says of each, a line per service: its name, «build» or «-» (it builds an
# image, or runs one it did not make), and the name of its image. Fails, with compose's words on stderr, when compose has
# no such service.
service_facts() {
  local out
  out="$(dc config --format json "$@")" || return 1
  printf '%s' "${out}" | python3 -c '
import json, sys
d = json.load(sys.stdin)
for svc in sys.argv[1:]:
    s = (d.get("services") or {}).get(svc) or {}
    b = s.get("build") is not None
    print(svc, "build" if b else "-", s.get("image") or ("%s-%s" % (d.get("name"), svc) if b and d.get("name") else ""))' "$@" 2>/dev/null
}

# build_is_the_same <svc> <image> — true only when a build can give nothing but the image it already gave: its Dockerfile
# has one stage and takes nothing from the checkout (no COPY, ADD, ARG or mount) nor from the network (no RUN), the service names no build option of its
# own, and the image was made after the Dockerfile was last written, on the base image this machine holds. Such an app's
# code is mounted, so its update is a recreate — and its build waited half an hour for 1500 MB of the host's memory that the
# HP had free in 52 minutes of a day (DGO-4517). Anything unread or unsure is false: it builds, as before.
build_is_the_same() {
  local conf img base
  conf="$(dc config --format json "$1" 2>/dev/null)" && img="$(docker image inspect "$2" 2>/dev/null)" || return 1
  base="$(printf '%s' "${conf}" | python3 -c '
import json, os, re, sys
b = json.load(sys.stdin)["services"][sys.argv[1]]["build"]
if set(b) - {"context", "dockerfile"}:
    sys.exit(1)
f = os.path.join(b["context"], b.get("dockerfile") or "Dockerfile")
lines = [ln for ln in open(f, encoding="utf-8").read().splitlines() if not ln.lstrip().startswith("#")]
stages = [ln.split() for ln in lines if re.match(r"\s*FROM\s", ln, re.I)]
if len(stages) != 1 or len(stages[0]) != 2 or any(re.match(r"\s*(COPY|ADD|ARG|RUN|ONBUILD)\b", ln, re.I) for ln in lines):
    sys.exit(1)
print(os.path.getmtime(f), stages[0][1])' "$1" 2>/dev/null)" || return 1
  { printf '%s\n' "${img}"; docker image inspect "${base#* }" 2>/dev/null; } | python3 -c '
import datetime, json, sys
dec, text = json.JSONDecoder(), sys.stdin.read().strip()
rows, at = dec.raw_decode(text)
rest = text[at:].strip()
made = datetime.datetime.fromisoformat(rows[0]["Created"][:19] + "+00:00")
off = rows[0]["Created"][-6:]                     # «Z», or the machine own offset («+02:00»), as docker prints it
if off[0] in "+-":
    made -= datetime.timedelta(hours=int(off[0] + off[1:3]), minutes=int(off[0] + off[4:6]))
layers = rows[0]["RootFS"]["Layers"]
held = json.loads(rest)[0]["RootFS"]["Layers"]   # not held here: a build would fetch one, maybe newer
sys.exit(0 if made.timestamp() > float(sys.argv[1]) and layers[:len(held)] == held else 1)' "${base%% *}" 2>/dev/null
}

wait_healthy() {   # → 0 healthy (or running with no healthcheck), 1 unhealthy/gone
  local svc="$1" waited=0 st cid
  while [ "${waited}" -lt "${TIMEOUT}" ]; do
    cid="$(dc ps -a -q "${svc}" 2>/dev/null | head -n1)"
    if [ -n "${cid}" ]; then
      st="$(health_of "${cid}")"
      case "${st}" in
        "running healthy"|"running ") return 0 ;;
        *unhealthy*|exited*|dead*|restarting*) say "  ${svc}: ${st}"; return 1 ;;
      esac
    fi
    sleep 5; waited=$(( waited + 5 ))
  done
  say "  ${svc}: not healthy after ${TIMEOUT}s (last: ${st:-no container})"
  return 1
}

# #63 — may the console still show the app inside itself? Returns 1 only when FRAME_GATE=refuse (.env) and the
# app forbids the console's frame (platform/manager/framecheck.py exits 3); a checker that cannot run keeps the
# update. Asked from inside app-management when it runs — it mounts this checkout at the same path and sits on
# the office network, so an embedded app's internal address answers too — else from here.
frame_gate() {
  local svc="$1" am rc=0
  am="$(dc ps -q app-management 2>/dev/null | head -n1)"
  if [ -n "${am}" ] && docker exec "${am}" test -f "${REPO}/platform/manager/framecheck.py" 2>/dev/null; then
    docker exec "${am}" python3 "${REPO}/platform/manager/framecheck.py" check "${svc}" --phase update 2>&1 \
      | sed 's/^/  /'; rc="${PIPESTATUS[0]}"
  else
    python3 "${REPO}/platform/manager/framecheck.py" check "${svc}" --phase update 2>&1 | sed 's/^/  /'
    rc="${PIPESTATUS[0]}"
  fi
  [ "${rc}" -ne 3 ]
}

# ── THE COMPILE FOLLOWS THE CHECKOUT, AND A PROVIDER IT NEWLY REQUIRES COMES UP FIRST (DGO-1583) ──────────
# `.generated/` is compiled from the checkout and gitignored, so moving the checkout does not move it: an
# update built the new image and recreated the container from the compile of the LAST bring-up. When the
# checkout made an app require a provider this office has never run (DGO-1500 split «קבצים» into drive-local
# and drive-google), that provider was not in the compile at all: `dgo update drive` recreated drive without
# its engines, `dgo update drive-local` answered «no such service», and only a whole `dgo run` brought them.
#
# So the update does first what a bring-up does before it touches anything, in `dgo run`'s order: the deploy
# ledger's check (G90: never a checkout that drops what this office runs — asked before the compile, which
# writes the edge's and the sign-in's files too), the keys a new app needs in .env (scripts/env-secrets.py
# --if-fresh, `dgo run`'s ensure_secrets), and the compile, which compose must then accept (`dc config -q`).
# An update compiles as `dgo run` does, so it also ends a `dgo rollback` (and says so), and each one archives a
# generation. A compile that fails as `dgo run`'s would is answered as `dgo run` answers it: no app is updated
# — when it had begun to write (it archives the compile it replaces first, so a new generation says it had), and
# when compose refuses what it wrote; then .generated/ and the edge's files may hold the new compile, and the
# update names the generation that puts back the one it replaced. One that failed before it wrote anything
# leaves the office's last compile whole: the update goes on with it as it did before, brings up no provider,
# and exits 1.
#
# Then the named apps' hard closure (scripts/app-update-plan.py, the compiler's own resolution), in dependency
# order. What the CHECKOUT newly requires is remembered until it is up: every app a compile adds — compiled now,
# absent from the compile this update found (.generated/resolved.json's `order`) — goes into
# data/.deploy/update-pending, and leaves it only once it is UP (a first start that crashed leaves a container
# behind, and that is not up) or once it was updated by name. So a retry after a provider failed, or an update of
# another app first (whose compile already holds the new provider), still knows it is new. Another path that
# compiles the moved checkout first (the apps screen, `dgo apps enable`) records nothing here: a provider absent
# for that reason is named, and the update exits 1 rather than report success without it. A pending provider
# that runs HERE and is not up is brought up as a bring-up brings up an app: its `prepare` hook,
# its images, its containers alone (`--no-deps`: what it depends on is up already, or named below, and never
# recreated by this), a wait as long as its own first start may take (its `progress_deadline_seconds`, as
# app-management waits) that counts a run-once service that finished as done and an exit, or a container
# restarting again and again, as failed, its `onboard` hook. Its sign-in refresh and its automations are not an
# update's, and are said. A hook that fails is said and fails the update, as a bring-up says it, and stops
# nothing. Every other provider is never touched: one that has no container and is not pending was taken down
# (`dgo stop` removes containers) or left out by somebody's choice (named, and the update exits 1), and one that
# is stopped is somebody's decision or an on-demand app asleep (named). Two updates at once are not serialised:
# the pending file's last writer wins (an entry lost there is the «exits 1» case above). No provider is brought
# up when the containers could not be listed, nothing of the office runs, the compile it found cannot be read,
# or a named app is not compiled here at all. A provider that does not come up leaves every named app on the
# image it runs. A named app that has no container at all is created by its own update below, as before; its
# `prepare` and `onboard` hooks are the enable path's (`dgo apps enable`), not an update's.
POLL="${APP_UPDATE_POLL:-5}"

# provider_hook, wait_up and bring_up: the ONE bring-up of a provider, which the apps screen's enable runs too
# (DGO-1496) — so the two doors bring a provider up the same way
. "${HERE}/provider-up.sh" || { echo "scripts/provider-up.sh could not be read — this checkout is incomplete; nothing updated" >&2; exit 1; }

newest_generation() { ls -1 "${REPO}/.generated/generations" 2>/dev/null | grep -E '^[0-9]+$' | sort -n | tail -n1; }
compiled_order() {   # the apps a compile ran, from its resolved.json; nothing when it cannot be read
  python3 -c 'import json, sys; print(" ".join(json.load(open(sys.argv[1])).get("order") or []))' \
    "${REPO}/.generated/resolved.json" 2>/dev/null
}
said_by() {   # log — the lines that say what went wrong (the compiler prints its info lines too), else the last ones
  grep -E 'ERROR|FAILED|REFUSED|FATAL|[Ee]rror' "$1" | tail -5 | sed 's/^/    /' | grep . || tail -5 "$1" | sed 's/^/    /'
}
undo_hint() {   # the generation the compiler archived before it wrote: the compile it replaced
  local g; g="$(newest_generation)"
  [ -n "${g}" ] && [ "${g}" != "${gen0}" ] \
    && say "  .generated/ may now hold the new compile; generation ${g} is the .generated/ it replaced (python3 platform/manager/reconcile.py rollback --for ${g}). The edge's zz-serve.yaml and the sign-in blueprint are outside it: the next compile that succeeds writes them again"
}
PENDING="${REPO}/data/.deploy/update-pending"
pending=""
add_pending() { case " ${pending} " in *" $1 "*) ;; *) pending="${pending} $1" ;; esac; }
drop_pending() {
  case " ${pending} " in *" $1 "*) ;; *) return 0 ;; esac
  pending="$(printf '%s\n' ${pending} | grep -vxF "$1" | tr '\n' ' ')"; save_pending
}
save_pending() {
  # the host user and the agent's container (root) both update from one checkout, so the folder is anyone's to
  # write, as the deploy ledger's is (deploy_ledger_record): a rename needs the folder, not the file
  local dir; dir="$(dirname "${PENDING}")"
  { mkdir -p "${dir}" && chmod a+rwx "${dir}"; } 2>/dev/null
  if ! { printf '%s\n' ${pending} | grep . > "${PENDING}.tmp.$$"; [ -f "${PENDING}.tmp.$$" ] && mv -f "${PENDING}.tmp.$$" "${PENDING}"; } 2>/dev/null; then
    rm -f "${PENDING}.tmp.$$" 2>/dev/null
    say "  (what the checkout added could not be written to ${PENDING#"${REPO}"/} — a later update may not know it is new)"
  fi
}

# G90 first: a checkout that drops what this office runs is refused before anything is compiled or built
if [ -f "${REPO}/scripts/lib.sh" ] && ! ( cd "${REPO}" && . scripts/lib.sh && deploy_ledger_gate build ); then
  say "nothing updated — the deploy ledger refuses this checkout (above)"
  exit 1
fi
[ ! -f "${REPO}/.env" ] || ( cd "${REPO}" && python3 scripts/env-secrets.py --env .env --if-fresh ) \
  || say "the keys of .env could not be checked (scripts/env-secrets.py, above) — the update goes on"
compiled=1
gen0="$(newest_generation)"
# the apps the compile this update found ran: an app compiled now and absent there is what the checkout added
had="$(compiled_order)" || had=""
log="$(mktemp)"
if ! ( cd "${REPO}" && python3 platform/manager/reconcile.py render ) >"${log}" 2>&1; then
  say "the compile FAILED:"; said_by "${log}"
  if [ "$(newest_generation)" != "${gen0}" ]; then
    # it archives the compile it replaces before it writes: it had begun to write, as a failed `dgo run` would have
    say "no app updated — the compile stopped after it began to write; \`dgo run\` refuses this checkout too: fix what it says above, and update again"
    undo_hint; rm -f "${log}"; exit 1
  fi
  compiled=0; bad=1
  say "  it wrote nothing: this update runs on the office's last compile, brings up no provider, and exits 1"
elif ! dc config -q >"${log}" 2>&1; then
  say "no app updated — compose refuses the new compile, as \`dgo run\` would:"; said_by "${log}"
  undo_hint; rm -f "${log}"; exit 1
else
  say "compiled the checkout, as \`dgo run\` does (a \`dgo rollback\` in force ends here)"
  # what this compile added stays pending until it is up — across a failed bring-up, and across updates
  pending="$( { tr '\n' ' ' < "${PENDING}"; } 2>/dev/null)"
  if [ -n "${had}" ]; then
    before="${pending}"
    for a in $(compiled_order); do case " ${had} " in *" ${a} "*) ;; *) add_pending "${a}" ;; esac; done
    [ "${pending}" = "${before}" ] || save_pending
  fi
fi
rm -f "${log}"

# the named arguments in the closure's dependency order (a named provider before the app that needs it)
order=("$@")
held=""             # a provider that did not come up: the apps named here are not touched
if [ "${compiled}" -eq 1 ]; then
  if ! plan="$(cd "${REPO}" && python3 scripts/app-update-plan.py "$@")"; then
    say "the providers of $* could not be resolved (above) — none is brought up"
    plan=""
  fi
  named_apps="$(printf '%s\n' "${plan}" | awk '$1 == "named" && $3 != "-" {print $3}' | awk '!seen[$0]++' | tr '\n' ' ')"
  named_apps="${named_apps% }"
  if [ -n "${plan}" ]; then
    order=()
    while read -r kind arg _; do [ "${kind}" = named ] && order+=("${arg}"); done <<<"${plan}"
  fi
  declared=" $(dc config --services 2>/dev/null | tr '\n' ' ') "
  if ! present="$(dc ps -a --format '{{.Service}} {{.State}}' 2>/dev/null)"; then
    [ -z "${plan}" ] || say "the office's containers could not be listed — no provider is brought up"
    plan=""
  elif [ -n "${plan}" ] && ! printf '%s\n' "${present}" | awk '$2 == "running" {found = 1} END {exit !found}'; then
    say "nothing of this office is running — no provider is brought up (\`dgo run\` brings the office up)"
    plan=""
  elif [ -n "${plan}" ] && [ -z "${had}" ]; then
    say "the compile this update found could not be read (.generated/resolved.json) — no provider is brought up"
    plan=""
  fi
  # a named app none of whose services is compiled here runs elsewhere, or not at all: its providers are not this
  # office's to bring up (its own update below says «no such service», as it always did)
  while read -r kind f1 f2 f3 svcs; do
    [ "${kind}" = named ] && [ "${f2}" != "-" ] || continue
    here=()
    for s in ${svcs}; do [[ "${declared}" == *" ${s} "* ]] && here+=("${s}"); done
    if [ "${#here[@]}" -eq 0 ]; then
      say "${f2} is not compiled on this office — no provider is brought up"
      plan="$(printf '%s\n' "${plan}" | awk '$1 != "provider"')"
      break
    fi
  done <<<"${plan}"
  while read -r kind f1 f2 f3 svcs; do
    [ "${kind}" = provider ] || continue
    # `provider <root> <app> <seconds of its first start> <service>…`
    root="${f1}"; aid="${f2}"; limit="${f3}"
    here=()
    for s in ${svcs}; do [[ "${declared}" == *" ${s} "* ]] && here+=("${s}"); done
    # none of its services is compiled here: it runs on another office, or not at all
    [ "${#here[@]}" -gt 0 ] || continue
    states="$(printf '%s\n' "${present}" | awk -v want=" ${here[*]} " 'index(want, " " $1 " ") {print $2}')"
    case " ${pending} " in
      *" ${aid} "*)
        # new in the checkout: it stays pending until it is UP — a first start that crashed leaves a container behind,
        # and that container is no reason to update the app without it
        if [ -n "${states}" ] && POLL=0 wait_up 0 "${here[@]}" >/dev/null; then drop_pending "${aid}"; continue; fi ;;
      *)
        if [ -n "${states}" ]; then
          case $'\n'"${states}"$'\n' in
            *$'\n'running$'\n'*) ;;
            *) say "== ${aid} — required by ${named_apps} and not running (${here[*]}); an update starts no provider: \`dgo run\` or the apps screen does" ;;
          esac
        else
          # compiled here, required, and absent — but not what this update's compiles added (another path compiled
          # the checkout first, or it was taken down: `dgo stop` removes containers). Not touched, and not a success.
          say "== ${aid} — required by ${named_apps}, has no container here, and is not pending from an update (another compile came first, or it was taken down): ${named_apps} is updated without it, and the update exits 1 — \`dgo run\` or the apps screen brings it up"
          bad=1
        fi
        continue ;;
    esac
    say "== ${aid} — the checkout makes ${named_apps} require it, and it is not up here: bringing it up first"
    if ! bring_up "${root}" "${aid}" "${limit}" "${here[@]}"; then held="${held} ${aid}"; bad=1; break; fi
    drop_pending "${aid}"
    for later in $(printf '%s\n' "${plan}" | awk -v a="${aid}" '$1 == "later" && $2 == a {print $3}'); do
      case "${later}" in
        sign-in)     say "  the sign-in refresh of the host it gates comes with the next \`dgo run\`" ;;
        automations) say "  its automations (n8n blueprints) are not pushed by an update: \`dgo n8n push ${aid}\` does" ;;
      esac
    done
    say "  ok — ${aid} is up: ${here[*]}"
  done <<<"${plan}"
fi
if [ -n "${held}" ]; then
  say "nothing updated — ${named_apps:-$*} keeps the image it runs: the provider${held} did not come up (above)"
  exit 1
fi
set -- "${order[@]}"
named_up() {   # svc — a named app is no longer pending once EVERY service of it compiled here is up (the provider
  # loop's rule): «nothing to apply» over a crashed first start, or one service of three, is not up
  local row aid s here=()
  row="$(printf '%s\n' "${plan:-}" | awk -v s="$1" '$1 == "named" && $2 == s {print; exit}')"
  [ -n "${row}" ] || return 0
  set -- ${row}
  aid="${3:--}"; [ "${aid}" != "-" ] || return 0
  shift 4
  for s in "$@"; do [[ "${declared:-}" == *" ${s} "* ]] && here+=("${s}"); done
  [ "${#here[@]}" -gt 0 ] && POLL=0 wait_up 0 "${here[@]}" >/dev/null && drop_pending "${aid}"
  return 0
}
pinned_back() {   # svc ref before — true, and said, when the service's image is pinned by digest (gate G15, DGO-2540):
  # a tag cannot put it back — `docker tag` refuses a digest reference, and compose runs the digest its compose file
  # names whatever a tag says. Its previous image comes back by its previous pin, from the compose file's history.
  case "$2" in
    *@sha256:*) say "  $1 is pinned by digest (${2%%@*}@…): a tag cannot bring ${3:7:12} back — its previous pin, in the compose file's history, does"
                return 0 ;;
  esac
  return 1
}


# THE APP'S OTHER SERVICES (the header): what is updated is the services, in the plan's order
every=(); wholes=()
want() { case " ${every[*]-} " in *" $1 "*) ;; *) every+=("$1") ;; esac; }
for svc in "$@"; do
  row="$(printf '%s\n' "${plan:-}" | awk -v s="${svc}" '$1 == "named" && $2 == s {print; exit}')"
  read -r _ _ aid root others <<<"${row}"
  rest=()
  if [ -n "${row}" ] && [ "${aid}" = "${svc}" ]; then
    for s in ${others}; do [ "${s}" = "${svc}" ] || [[ "${declared:-}" != *" ${s} "* ]] || rest+=("${s}"); done
  fi
  # a service named by itself, an app of one service, one that is disabled here, or a plan or a list of services that
  # could not be read: that name alone, as always — the loop below says so when compose has no such service
  [ "${#rest[@]}" -gt 0 ] || { want "${svc}"; continue; }
  if [[ "${declared}" != *" ${svc} "* ]]; then
    wholes+=("${svc}"); for s in "${rest[@]}"; do want "${s}"; done; continue
  fi
  builds=""; plain=""; cids=(); mine=""; stale=""
  while read -r s kind img; do
    if [ "${s}" = "${svc}" ]; then mine="${img}"
    elif [ "${kind}" = build ] || { [ -n "${img}" ] && [ "${img}" = "${mine}" ]; }; then builds="${builds} ${s}"
    else plain="${plain} ${s}"; fi
  done < <(service_facts "${svc}" "${rest[@]}" 2>/dev/null)
  while read -r c s; do
    [ -n "${s}" ] && [[ "${plain} " == *" ${s} "* ]] && cids+=("${c}")
  done < <([ -z "${plain}" ] || dc ps -a --format '{{.ID}} {{.Service}}' 2>/dev/null)
  if [ "${#cids[@]}" -gt 0 ]; then stale="$(code_behind "${cids[@]}" | tr '\n' ' ')"; fi
  if [ -n "${stale// /}" ] && at_work "${root}" "${aid}"; then
    say "${svc} is at work: ${stale% } goes on with older code than the checkout's until an update when it is idle"
    bad=1; stale=""
  fi
  # an app with its own recreate door may take this very process down with it: the others first
  if [ -x "${REPO}/${root}/${aid}/hooks/self-update" ]; then for s in ${stale}; do want "${s}"; done; fi
  want "${svc}"
  for s in ${stale}; do want "${s}"; done
  [ -z "${builds}" ] || say "${svc} has other services with an image to build, not updated here:${builds} — each is updated by its name"
done
set -- "${every[@]}"

for svc in "$@"; do
  cid="$(dc ps -a -q "${svc}" 2>/dev/null | head -n1)"
  before=""; ref=""
  if [ -n "${cid}" ]; then
    before="$(running_image "${cid}")"
    ref="$(container_image_name "${cid}")"
  fi
  say "== ${svc}"
  log="$(mktemp)"
  facts="$(service_facts "${svc}" 2>"${log}")" || facts=""
  if [ -z "${facts}" ] && grep -qi 'no such service' "${log}"; then
    # asked before the build, which would wait half an hour for memory first
    say "  no such service: ${svc}"; bad=1; rm -f "${log}"; continue
  fi
  read -r _ kind built <<<"${facts}"; just="the build just made"
  if [ "${kind}" = "-" ]; then
    :   # it builds nothing: no build, and no wait for the memory one takes
  elif [ "${FORCE}" -eq 0 ] && [ -n "${built:-}" ] && build_is_the_same "${svc}" "${built}"; then
    just="the image a build would give"
    say "  nothing to build — its Dockerfile takes nothing from this checkout, and the image was made after it was written"
  elif ! waits_said "${log}" dc build "${svc}"; then
    say "  build FAILED — last lines:"; tail -5 "${log}" | sed 's/^/    /'; bad=1; rm -f "${log}"; continue
  fi
  rm -f "${log}"
  # COMPOSE'S OWN NAME FOR THE IMAGE, not the one the running container was started with. They can
  # differ (`my-docs-local:latest` on a container built before the image was renamed, while compose
  # now builds `ghcr.io/…/my-docs:latest`), and comparing "before" against a name the build never
  # touched reported `nothing to apply` for a change that had just been built — measured
  # 2026-10-12 on my-docs, where the running container said 1ae98ad98ce9 and the fresh build was
  # 79d0667b0b0a under compose's name.
  # And THE SERVICE'S OWN, read off compose's config of it: `config --images <svc>` lists its depends_on's images
  # too, in no fixed order, and its first line was the edge's socket proxy, or bina-claude-desktop's terminal, in
  # measured runs (issues/bbox-update-takes-a-dependency-s-image-name-for-a-service-with-depends-on.yaml). A
  # service that only builds is compose's `<project>-<service>`.
  [ -n "${built}" ] && ref="${built}"
  after="$(docker image inspect -f '{{.Id}}' "${ref}" 2>/dev/null || true)"
  if [ -n "${before}" ] && [ -n "${after}" ] && [ "${before}" = "${after}" ] && [ "${FORCE}" -eq 0 ]; then
    if [ -z "$(code_behind "${cid}")" ]; then
      if [ "${kind}" = "-" ]; then
        st="$(health_of "${cid}")"
        case "${st}" in
          running*) say "  nothing to apply — ${svc} builds no image, and its process is as new as the program it runs (${after:7:12})" ;;
          *)        say "  nothing to apply — ${svc} builds no image; it is not running (${st% })" ;;
        esac
      else
        say "  nothing to apply — ${svc} already runs ${just} (${after:7:12})"
      fi
      named_up "${svc}"
      continue
    fi
    say "  the image is the same; the program it runs from this checkout is newer than its process — recreating it"
  fi
  [ -n "${before}" ] && [ "${before}" != "${after}" ] && docker tag "${before}" "${ref%%:*}:previous" 2>/dev/null || true
  # A SERVICE THAT SHIPS ITS OWN RECREATE DOOR IS REPLACED THROUGH IT — from the host too.
  # `<root>/<id>/hooks/self-update` is that door ("recreate ME, from outside myself") and it is the
  # only path that snapshots the conversations working at that moment and sends each of them its
  # "carry on" message. The compose guard in scripts/lib.sh hands off by itself only when the CALLER
  # is inside the container being replaced (`dgo_self_service`, lib.sh:697 — `[ -f /.dockerenv ]`),
  # so a host-side `dgo update bina-ds` recreated it directly: measured 2026-10-13, twice
  # (12:37Z→12:39Z and 12:21Z→12:24Z), and the session that was mid-turn at 12:23:49Z was simply gone.
  # DGO_UPDATE_NOW says what this is — an EXPLICIT update, not a background one — so the door applies
  # at its first check instead of holding the update for a free moment it may never see, and still
  # resumes whoever it cut.
  door=""
  for root in apps platform-base; do
    [ -x "${REPO}/${root}/${svc}/hooks/self-update" ] && { door="${REPO}/${root}/${svc}/hooks/self-update"; break; }
  done
  if [ -n "${door}" ]; then
    out="$(DGO_UPDATE_NOW=1 bash "${door}" launch up --force-recreate 2>&1)" || true
    printf '%s\n' "${out}" | tail -3 | sed 's/^/  /'
    if printf '%s\n' "${out}" | grep -q "handed off"; then
      say "  handed to ${svc}'s own self-update door — it applies now, health-checks itself, rolls the"
      say "  previous image back if the new one is not healthy, and names whoever it cut mid-turn;"
      say "  the log is data/${svc}/self-update.log"
      continue
    fi
    say "  ${svc} ships a self-update door but it did not take the recreate; falling back to compose"
  fi
  # NOT --no-deps: compose starts the service's own dependencies with it — its database, its one-shot init and
  # migrate containers (glitchtip-migrate, mailserver-init), which an update must run — and recreates one whose
  # definition changed. A dependency's own compose file always reached this from the checkout; the compile
  # above adds only what the compiler lays over it (routing labels, the broker).
  urc=0; out="$(dc up -d --force-recreate "${svc}" 2>&1)" || urc=$?
  printf '%s\n' "${out}" | tail -3 | sed 's/^/  /'
  # 75: its app is at work, and the bring-up held the recreate (lib.sh compose_when_idle_up, DGO-2129). The old
  # container runs on healthy, so the health check below would read as a success: said, left pending, not ok.
  if [ "${urc}" -eq 75 ]; then
    # the promise only where a hold can be written (as lib.sh held_promise; this script does not source lib.sh)
    if [ -w "${REPO}/data/.held" ] || { [ ! -e "${REPO}/data/.held" ] && [ -w "${REPO}/data" ]; }; then
      say "  held — ${svc}'s app is at work, so it was not recreated: follow brings it up at a quiet cycle (DGO_RECREATE_BUSY=1 goes now)"
    else
      say "  held — ${svc}'s app is at work, so it was not recreated: follow will NOT bring it up — data/.held cannot be written here; run again with DGO_RECREATE_BUSY=1"
    fi
    bad=1; continue
  fi
  if printf '%s\n' "${out}" | grep -q "handed off\|handed to a helper"; then
    say "  handed to azaria's own self-update helper (its recreate is done from outside this"
    say "  container, and the conversation that asked is continued when it is back) — see"
    say "  data/azaria/self-update.log"
    continue
  fi
  # the same image: a container that was not replaced is healthy too, and nothing else would tell
  if [ "${urc}" -ne 0 ] && [ -n "${before}" ] && [ "${before}" = "${after}" ]; then
    say "  the recreate FAILED (exit ${urc}) — ${svc} was not replaced"; bad=1; continue
  fi
  if wait_healthy "${svc}"; then
    cid="$(dc ps -a -q "${svc}" | head -n1)"
    # #63: FRAME_GATE=refuse and the app forbids the console's frame -> the previous image goes back, as for
    # an update that never gets healthy; warn (the default) only says so
    if ! frame_gate "${svc}"; then
      if [ -n "${before}" ] && [ "${before}" != "${after}" ] && pinned_back "${svc}" "${ref}" "${before}"; then
        bad=1; continue
      elif [ -n "${before}" ] && [ "${before}" != "${after}" ]; then
        say "  rolling back to ${before:7:12} (FRAME_GATE=refuse)"
        docker tag "${before}" "${ref}" 2>/dev/null && dc up -d --force-recreate "${svc}" >/dev/null 2>&1
        if wait_healthy "${svc}"; then say "  rolled back — ${svc} runs the previous image"
        else say "  ${svc} did not come back on the previous image"; fi
      else
        say "  ${svc}: there is no previous image to go back to — it keeps the new one"
      fi
      bad=1; continue
    fi
    say "  ok — ${svc} healthy on ${after:7:12} (was ${before:7:12})"
    named_up "${svc}"
    continue
  fi
  if [ -z "${before}" ] || [ "${before}" = "${after}" ]; then
    say "  ${svc} did not become healthy and there is no previous image to go back to"; bad=1; continue
  fi
  if pinned_back "${svc}" "${ref}" "${before}"; then bad=1; continue; fi
  say "  rolling back to ${before:7:12}"
  docker tag "${before}" "${ref}" 2>/dev/null && dc up -d --force-recreate "${svc}" >/dev/null 2>&1
  if wait_healthy "${svc}"; then
    say "  rolled back — ${svc} healthy on the previous image"
  else
    say "  ${svc} did not come back on the previous image either — this is the environment, not the build"; bad=1
  fi
done
# an app with no service of its name was updated through its services: pending no longer once every one is up
for svc in ${wholes[@]+"${wholes[@]}"}; do named_up "${svc}"; done
exit "${bad}"
