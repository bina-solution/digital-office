#!/usr/bin/env bash
# lib.sh — shared helpers for the deployment scripts and the dgo CLI.
# Source it AFTER `set -euo pipefail`:   . "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
# Provides: REPO_ROOT, read_env, DN, N8N_CONTAINER/PG_CONTAINER, colors, ok/warn/bad/log, running, pgq.
# Honors N8N_CONTAINER / PG_CONTAINER / REPO_ROOT overrides from the environment.

export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'   # don't let Git-Bash mangle container paths
# This estate is Hebrew-first, and python defaults stdout to the ANSI codepage on Windows
# (cp1255 here). Printing any Hebrew or bidi character then dies with
#   UnicodeEncodeError: 'charmap' codec can't encode character '⁦'
# — which killed the ui-map seed step. On Linux/macOS stdout is already UTF-8, so this is a
# no-op there. Set it once for every script rather than prefixing call sites by hand.
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1
_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="${REPO_ROOT:-$(cd "${_LIB_DIR}/.." && pwd)}"
# The PHYSICAL path, never the spelling the caller arrived by. Compose runs with
# `--project-directory .` from here, so every relative bind source (`../../.generated/registry`)
# resolves against this string — and the string is sent to the Docker HOST, which may not have it.
# Measured 2026-10-02: inside bina-ds the checkout is reached through the symlink /workspace/office;
# a `./scripts/dc up` from the agent's shell mounted `/workspace/office/.generated/registry`, a path
# the engine does not have, so Docker created it EMPTY and console, app-management and connections
# came up healthy with no registry (the console rail showed 2 rows instead of 13). The physical path
# is the host's own (bina-ds mounts the checkout at its real path), so both shells now agree.
REPO_ROOT="$(cd "${REPO_ROOT}" 2>/dev/null && pwd -P || printf '%s' "${REPO_ROOT}")"

# THE SETTINGS' NAMES (cli-105c, DGO-2484, msg 2207). A setting is DGO_<S>; until cli-108 it is still READ under its
# former name BBOX_<S>, because a systemd unit, a container, an agent's shell or a person's habit made before the rename
# hands that one. DGO_TWO_NAMES are the settings every reader in this tree already asks for by the new name (gate G127
# fails on a use of one under the former name), moved group by group. Sourcing lib.sh MOVES each: BBOX_<S> becomes
# DGO_<S> (DGO_<S> wins when both are set) and the former one is unset — a copy left behind would outlive an `unset
# DGO_<S>` (the heavy slot's release) and come back in the next child. A hand-off to a tree that may be OLDER (follow's
# run of the taken tree, or of the one it goes back to) passes both names: dgo_former_names, in the hand-off's own
# subshell. In .env the key stays as each office wrote it: _env_raw asks for the other name when the asked one is not
# there. cli-108 deletes this block, the twin lookup and dgo_former_names.
DGO_TWO_NAMES="HEAVY HEAVY_HELD HEAVY_FD HEAVY_PID HEAVY_WAIT HEAVY_FIRST HEAVY_CPUS HEAVY_MIN_MB
  DISK_MIN_GB DISK_ENFORCE DISK_WSL_ENFORCE DISK_ADMITTED BUILD_CACHE_GB
  APPARMOR_MAX_ENGINE APPARMOR_PROBE_IMAGE APPS_SNAPSHOT AS_ROOT_IMAGE AUTH_MAX CMD CREDS_SAID
  DNS_BROKEN DNS_PROBED DOCKER_CODENAME FLOWQA_MIN_MB HOST_SERVER NL NODE_RESOLVED PLANE_LOCK PLANE_LOCK_WAIT
  RECREATE_MIN_MB RENAME_LOCK_FD RUN_FATAL RUN_HELD RUN_PROBLEMS RUN_TARGETED WITH_GEMINI
  AGENT_NO_FALLBACK AGENT_PROJECT AGENT_TOKEN AGENT_URL ALLOW_PARTIAL ALLOW_ROLLBACK API_KEY BRANCH_ADMITTED DOCKERENV
  PREBUILT RECREATE_BUSY RECREATE_WHEN_IDLE REMOTE_IN_NETWORK REMOTE_LINK_URL REMOTE_RESOLVED RENAME_REPLAY_WAIT
  RUN_FATAL_EXIT UPDATE_NOW VIA VIA_DOOR WAIT_TIMEOUT WRAP_CACHE
  COMPOSE_VERSION AUTHENTIK_WEB_WORKERS AUTHENTIK_WEB_TIMEOUT
  TMP COMPOSE
  REGISTRY_MIRROR DNS_PROBE_IMAGE ENGINE_RESOLVED ASSUME_DNS_OK REPLACE_DOCKER
  DOCKER_HOST CONTROL_PLANE"
dgo_two_names() {
  local s f n IFS=$' \t\n'                         # the list's own separators, whatever IFS the caller set
  for s in ${DGO_TWO_NAMES:-}; do
    f="BBOX_${s}" n="DGO_${s}"
    [ -n "${!f+x}" ] || continue
    [ -n "${!n+x}" ] || export "${n}=${!f}"
    unset "${f}"
  done
}
dgo_two_names
# dgo_former_names — export BBOX_<S> beside every EXPORTED DGO_<S> of DGO_TWO_NAMES, for a tree that may still read the
# former names; only inside the subshell that hands over (a newer tree moves them back when it sources lib.sh). A name
# this shell keeps to itself (dgo's run state, the rename lock's descriptor) is never handed on under either name.
dgo_former_names() {
  local s n e IFS=$' \t\n'
  e=" $(compgen -e | tr '\n' ' ') "
  for s in ${DGO_TWO_NAMES:-}; do
    n="DGO_${s}"
    case "${e}" in *" ${n} "*) export "BBOX_${s}=${!n}" ;; esac
  done
}

# read a value from the repo-root .env (gitignored). `|| true` keeps set -e happy on miss. A setting of DGO_TWO_NAMES
# is found under its other name when the asked one is not there (an office's .env written before cli-105c).
_env_raw() {
  local v s o="" IFS=$' \t\n'
  v="$({ grep -E "^$1=" "${REPO_ROOT}/.env" 2>/dev/null || true; } | head -1)"
  if [ -z "${v}" ]; then
    for s in ${DGO_TWO_NAMES:-}; do                 # :- — a test may lift _env_raw out alone (Go's office_test)
      case "$1" in "DGO_${s}") o="BBOX_${s}" ;; "BBOX_${s}") o="DGO_${s}" ;; esac
    done
    [ -z "${o}" ] || v="$({ grep -E "^${o}=" "${REPO_ROOT}/.env" 2>/dev/null || true; } | head -1)"
  fi
  printf '%s\n' "${v}" | cut -d= -f2- | tr -d '\r'
}

# read_env — a .env value with `${VAR}` / `${VAR:-default}` references RESOLVED, the way compose
# resolves them.
#
# .env is a declarative file: one identity is stated (BUSINESS_NAME -> COMPANY_SLUG) and the rest
# derives — `DEPLOYMENT_DOMAIN=${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN}`,
# `MAIL_DKIM_SELECTOR=${COMPANY_SLUG}`, `LOCALMAIL_USER=admin.${COMPANY_SLUG}`. Docker compose has
# always interpolated those. This function did not: it was grep+cut, so it handed callers the
# literal text `${COMPANY_SLUG}.${COMPANY_BASE_DOMAIN}` and every derived value became unusable in
# the shell — which is precisely the pressure that kept hosts hardcoded here in the first place.
#
# Iterative, leftmost-first, capped at 20 substitutions so a self-referential .env cannot hang a
# script. An unset name falls back to the `:-` default, or to empty — same as compose.
read_env() {
  local v L='${' pre rest sub name def val i=0
  v="$(_env_raw "$1")"
  while [ "$i" -lt 20 ]; do
    case "$v" in *"$L"*) ;; *) break ;; esac
    pre="${v%%"$L"*}"          # before the first ${
    rest="${v#*"$L"}"          # after  the first ${
    sub="${rest%%\}*}"         # the reference body: NAME or NAME:-default
    rest="${rest#*\}}"         # after the closing }
    case "$sub" in
      *:-*) name="${sub%%:-*}"; def="${sub#*:-}" ;;
      *)    name="$sub";        def="" ;;
    esac
    val="$(_env_raw "$name")"; [ -n "$val" ] || val="$def"
    v="${pre}${val}${rest}"
    i=$((i + 1))
  done
  printf '%s' "$v"
}

# read_env_value KEY — read_env, then the value as the other readers of .env take it: a trailing ` # …`
# comment and one pair of surrounding quotes dropped (the env step and compose do; read_env keeps both, so
# `KEY="admin@old"` never compared equal to admin@old — EXF-34's third reader).
read_env_value() {
  local v q
  v="$(read_env "$1")"
  case "$v" in
    \"*|\'*) q="${v:0:1}"; v="${v:1}"; v="${v%%"$q"*}" ;;   # quoted: up to its closing quote, ` #` inside kept
    *) v="${v%% #*}" ;;                                     # bare: a trailing ` # comment` is not the value
  esac
  printf '%s' "$v"
}

# rename_note <KEY> present|behind <local>[,<local>…]  |  rename_note <KEY> failed|any  |  rename_note - changed
# What one app's rename-address found, for connections in the SECOND pass of the same `dgo rename-address`
# (the file is DGO_RENAME_LEDGER), keyed by the .env key whose account it is: `present` = that app's people
# on the new domain now, `behind` = still on the old one, `failed` = the app could not be asked (down, an
# error), `any` = the key has no account behind it (a sender, a contact) and simply follows, `changed` =
# something was really written. A vault override of KEY then follows from that app's STATE, never from
# equality with .env, and never on a half-written ledger (EXF-34's third and fourth readers). A no-op when
# the verb did not start the ledger (a hook run on its own).
rename_note() {
  local key="${1:-}" what="${2:-}" list="${3:-}" one
  [ -n "${DGO_RENAME_LEDGER:-}" ] && [ -n "${key}" ] || return 0
  case "${what}" in
    failed|any|changed) printf '%s %s -\n' "${key}" "${what}" >>"${DGO_RENAME_LEDGER}"; return 0 ;;
  esac
  [ -n "${list}" ] || return 0                   # an empty list adds nothing (and bash < 4.4 trips on it)
  local -a ones=()
  IFS=',' read -ra ones <<<"${list}"
  for one in "${ones[@]}"; do
    [ -n "${one}" ] && printf '%s %s %s\n' "${key}" "${what}" "$(printf '%s' "${one}" | tr '[:upper:]' '[:lower:]')" >>"${DGO_RENAME_LEDGER}"
  done
  return 0
}

# env_set KEY VALUE — every `KEY=` line of the office's .env becomes KEY=VALUE (one appended if none).
# Written to the REAL file: a packaged office links .env to /etc/binaos/binaos.env, and `sed -i` replaced
# the link with a plain copy — the real file, which the next upgrade links back, kept the old value
# (EXF-34's second reader). Replaced whole (a temp file in the same directory, 0600 from its first byte,
# the original's mode copied, then one rename), and the value travels in the environment, never through a
# sed pattern or anybody's command line. Returns non-zero, having changed nothing, on a bad key or value.
# The new file is given the old one's owner where the writer may (root): a root writer — a session's root shell, the
# follow-runner — would otherwise leave the office user's 0600 .env root's, which that user's own runs cannot read.
# And its ACL, as env-secrets.py's write does (DGO-22, 2026-12-27): a root checkout's .env is given to the desktop
# app's user by ACL (apps/bina-claude/desktop/40-root-traverse) and a fresh inode has none — `./dgo follow hold`
# rewrote .env at 22:25Z and from then on every `./dgo` that user ran failed on «open .env: permission denied»,
# the desk's redis answering NOAUTH, until the app's next start put the ACL back.
env_set() { _env_write set "${1:-}" "${2-}"; }
# env_unset KEY — every `KEY=` line of the office's .env is removed, written the same way; with none there the file is
# not rewritten (0). Non-zero, having changed nothing, on a bad key.
env_unset() { _env_write unset "${1:-}" ""; }
_env_write() {   # set|unset KEY VALUE — env_set's and env_unset's one writer
  local mode="$1" key="$2" value="$3"
  [[ "${key}" =~ ^[A-Z][A-Z0-9_]*$ ]] || { echo "env_${mode}: not a key: ${key}" >&2; return 1; }
  case "${value}" in *$'\n'*|*$'\r'*) echo "env_${mode}: ${key}: a value is one line" >&2; return 1 ;; esac
  ENV_SET_MODE="${mode}" ENV_SET_KEY="${key}" ENV_SET_VALUE="${value}" python3 - "$(npath "${REPO_ROOT}/.env")" <<'PY'
import os, re, shutil, sys, tempfile
path = os.path.realpath(sys.argv[1])
mode, key, value = os.environ["ENV_SET_MODE"], os.environ["ENV_SET_KEY"], os.environ["ENV_SET_VALUE"]
with open(path, encoding="utf-8") as f:
    lines = f.read().split("\n")
own = re.compile("^" + re.escape(key) + "=")
if mode == "unset":
    kept = [ln for ln in lines if not own.match(ln)]
    if len(kept) == len(lines):
        sys.exit(0)
    lines = kept
else:
    hit = False
    for i, ln in enumerate(lines):
        if own.match(ln):
            lines[i] = key + "=" + value
            hit = True
    if not hit:
        lines.insert(len(lines) - 1 if lines and lines[-1] == "" else len(lines), key + "=" + value)
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".env.set-")
st = os.stat(path)
try:                                     # the old file's ACL: a fresh inode has none, and mode alone is not the grant
    acl = os.getxattr(path, "system.posix_acl_access")
except (OSError, AttributeError):
    acl = None
with os.fdopen(fd, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
    shutil.copymode(path, tmp)
    try:
        os.fchown(f.fileno(), st.st_uid, st.st_gid)
    except OSError:                      # not root (EPERM), an unmapped id: the writer owns what it wrote
        pass
    if acl:
        try:
            os.setxattr(f.fileno(), "system.posix_acl_access", acl)
        except OSError:                  # not the owner, or a filesystem without ACLs: the write still lands
            pass
os.replace(tmp, path)
PY
}

DN="$(read_env DEPLOYMENT_NAME)"; DN="${DN:-bina-deployment}"

# The command's name in what this library prints (DGO-2484): dgo — or «bbox» when the old name's alias called it (dgo
# sets CLI before it sources this file), so a tool that reads «./bbox …»'s output reads the bytes it always read. Before the
# guard below, which runs as this file is sourced and names the command in its one line.
cli_name() { if [ "${CLI:-}" = bbox ]; then echo bbox; else echo dgo; fi; }

# ── a credential helper the docker client is told to use and this machine cannot run ──────────
# `~/.docker/config.json` may name one — `"credsStore": "desktop.exe"` is what Docker Desktop's WSL
# integration leaves behind for a user who no longer runs it. Where that program does not exist,
# EVERY build that has to resolve a base image dies at its first FROM with "error getting
# credentials" — for public images, which need none — and only for images not already in the
# local store, so it reads as a flaky build rather than as configuration
# (issues/docker-credsstore-blocks-rebuilds.yaml, 2026-08-10). The file is the user's and is not
# touched: this process is pointed at an empty client config of the project's own, and says so
# once. A helper that exists is left alone, and so is a DOCKER_CONFIG somebody set.
#
# A config that names NO helper is the common case on plain Linux (`{"auths": {}}`), and there grep
# finds nothing and exits 1. This runs as the file is sourced, under the CALLER's options: `dgo`
# sets `-euo pipefail`, so a bare grep in the pipeline ended `./dgo run` with exit 1 before it had
# printed a line — every fresh clone on such a machine (measured on the Dell, 2026-10-20, DGO-823).
# The grep is braced with `|| true`, the idiom `_env_raw` uses.
docker_creds_guard() {
  [ -z "${DOCKER_CONFIG:-}" ] || return 0
  local cfg="${HOME:-/root}/.docker/config.json" helper own
  [ -f "${cfg}" ] || return 0
  helper="$({ grep -o '"credsStore"[[:space:]]*:[[:space:]]*"[^"]*"' "${cfg}" 2>/dev/null || true; } | head -1 | sed 's/.*"\([^"]*\)"$/\1/')"
  [ -n "${helper}" ] || return 0
  command -v "docker-credential-${helper}" >/dev/null 2>&1 && return 0
  own="${REPO_ROOT}/data/.docker-client"
  mkdir -p "${own}" 2>/dev/null || return 0
  [ -f "${own}/config.json" ] || printf '{}\n' > "${own}/config.json" 2>/dev/null || return 0
  export DOCKER_CONFIG="${own}"
  [ -n "${DGO_CREDS_SAID:-}" ] || echo "[$(cli_name)] ${cfg} names the credential helper '${helper}', which this machine does not have — using an empty docker client config (data/.docker-client) so pulls and builds do not die on it" >&2
  export DGO_CREDS_SAID=1
}
docker_creds_guard
N8N_CONTAINER="${N8N_CONTAINER:-n8n-${DN}}"
# n8n's database (DGO-2542): in its own Postgres where this office runs that part of n8n, and in the platform's
# sql where it does not — a new office: its own database and role there (apps/n8n/hooks/prepare). The compiler
# names every part this office does not run in .generated/parts.off; where the part this container is named for
# is one, the office's sql provider answers its name and holds the database. Either server is reached the same
# way: `docker exec "${PG_CONTAINER}" psql -h 127.0.0.1 -U <POSTGRES_USER> -d <POSTGRES_DB>` — both trust
# 127.0.0.1, and supabase-db's socket maps a root exec to `postgres` alone.
if [ -z "${PG_CONTAINER:-}" ]; then
  PG_CONTAINER="n8n-postgres-${DN}"
  if [ -f "${REPO_ROOT}/.generated/parts.off" ] \
     && grep -qxF -- "${PG_CONTAINER%-"${DN}"}" "${REPO_ROOT}/.generated/parts.off"; then
    PG_CONTAINER="supabase-db-${DN}"
  fi
fi
# n8n_db_admin — the role that drops and makes n8n's database (a restore, a dump's load): on n8n's own Postgres its
# own role (.env POSTGRES_USER, that server's superuser, and its only role); on the platform's sql `supabase_admin`,
# its superuser over 127.0.0.1 (as platform-base/postgres's own hooks reach it) — n8n's role there creates no
# database, and no other role is made a member of it (apps/n8n/hooks/prepare)
n8n_db_admin() { case "${PG_CONTAINER}" in supabase-db-*) echo supabase_admin ;; *) read_env POSTGRES_USER ;; esac; }
# compiled_services <svc>… — of the services named, the ones this office's compiled project declares, in the order
# given. A compose command that names one the project does not have refuses ALL of them ("no such service"), and an
# office need not run every service of an app: n8n's second worker is a part a new office does not run (DGO-2542).
# When compose cannot be asked, the names come back as given. An EMPTY answer is none of them: a caller never hands
# it to compose as it is — a compose verb given no service acts on every service of the office.
# dcx_config_memo <args…> — one `dcx config …` per distinct argument list, per run (a minute on disk).
# The compile itself is ~15–18 s here; `dgo status` asked for it more than once and took 4 m 29 s for one command the
# owner types in the group (msg 3130, DGO-2858). An answer that is not cached simply runs as before.
dcx_config_memo() {
  local key f age have
  key="$(printf '%s' "$*" | tr -cs 'A-Za-z0-9._-' '_' | cut -c1-60)"
  f="${REPO_ROOT:-.}/data/.locks/dcx-config-${key}.cache"
  if [ -f "${f}" ]; then
    age=$(( $(date +%s) - $(date -r "${f}" +%s 2>/dev/null || echo 0) ))
    if [ "${age}" -ge 0 ] && [ "${age}" -lt "${_COMPILED_SERVICES_TTL_S:-60}" ]; then
      cat "${f}" 2>/dev/null && return 0
    fi
  fi
  have="$(dcx config "$@" 2>/dev/null)" || return 1
  { mkdir -p "$(dirname "${f}")" 2>/dev/null && printf '%s\n' "${have}" > "${f}.tmp" 2>/dev/null \
      && mv -f "${f}.tmp" "${f}" 2>/dev/null; } || true
  printf '%s\n' "${have}"
}

# _compiled_service_list — the project's service names, read ONCE per run and kept a minute on disk.
# `dcx config --services` costs ~18 s on this office (a full compile of every app's compose), and `dgo status` asks
# for it six times: 4 m 29 s for one command the owner types in the group and expects in a fraction of a second
# (msg 3130, DGO-2858, measured 2026-12-07). The list is a function of the declarations, which do not change under a
# running command — a minute of memory is a minute of truth, and the next `dgo` run reads it again.
_COMPILED_SERVICES_CACHE="${REPO_ROOT:-.}/data/.locks/compiled-services.cache"
_COMPILED_SERVICES_TTL_S="${COMPILED_SERVICES_TTL_S:-300}"
_compiled_service_list() {
  local f="${_COMPILED_SERVICES_CACHE}" age="" have=""
  if [ -n "${_COMPILED_SERVICES_MEM:-}" ]; then printf '%s\n' "${_COMPILED_SERVICES_MEM}"; return 0; fi
  if [ -f "${f}" ]; then
    age=$(( $(date +%s) - $(date -r "${f}" +%s 2>/dev/null || echo 0) ))
    if [ "${age}" -ge 0 ] && [ "${age}" -lt "${_COMPILED_SERVICES_TTL_S}" ]; then
      have="$(cat "${f}" 2>/dev/null)"
      [ -n "${have}" ] && { _COMPILED_SERVICES_MEM="${have}"; printf '%s\n' "${have}"; return 0; }
    fi
  fi
  have="$(dcx_config_memo --services)" || return 1
  [ -n "${have}" ] || return 1
  { mkdir -p "$(dirname "${f}")" 2>/dev/null && printf '%s\n' "${have}" > "${f}.tmp" 2>/dev/null       && mv -f "${f}.tmp" "${f}" 2>/dev/null; } || true
  _COMPILED_SERVICES_MEM="${have}"
  printf '%s\n' "${have}"
}

compiled_services() {
  local have s out=""
  have="$(_compiled_service_list)" && [ -n "${have}" ] || { printf '%s\n' "$*"; return 0; }
  for s in "$@"; do _is_line "${s}" "${have}" && out="${out:+${out} }${s}"; done
  printf '%s\n' "${out}"
}

# colors (disabled when stdout is not a TTY, e.g. CI logs)
if [ -t 1 ]; then c0=$'\033[0m'; c1=$'\033[1m'; cr=$'\033[31m'; cg=$'\033[32m'; cy=$'\033[33m'
else c0=""; c1=""; cr=""; cg=""; cy=""; fi

ok()   { echo "  ${cg}✓${c0} $*"; }
warn() { echo "  ${cy}!${c0} $*"; }
bad()  { echo "  ${cr}✗${c0} $*"; }
log()  { echo "[${LOG_TAG:-$(cli_name)}] $*"; }
# say — the same trap `die` had below, hit again. `say` was defined in dgo and, separately, in
# scripts/onboarding, but never here — so the moment a shared helper in THIS file used it
# (ensure_network, run_app_hooks) it worked from those two callers and died with
# "say: command not found" from anything else that sources the library, such as an app's hook.
# Callers that want their own prefix still override it after sourcing; onboarding does.
say()  { echo "${c1}[${LOG_TAG:-$(cli_name)}]${c0} $*"; }
# die — abort loudly. ui-map.sh called `|| die "UI inventory has drift"` but nothing ever
# defined it, so bash printed "die: command not found" and CARRIED ON: a hard gate that
# could not fail. Defined here so every script that sources lib.sh gets it.
die()  { echo "${cr}[${LOG_TAG:-$(cli_name)}] error:${c0} $*" >&2; exit 1; }

# ── DGO_TMP — scratch paths that cannot collide between users ───────────────────────────────
# A FIXED path under /tmp is a trap on any host where dgo is run by more than one user, and it
# fails in the most confusing way available.
#
# Measured 2026-07-30. Someone ran dgo as `owner`, which left /tmp/bbox-glitchtip-push.log owned
# by owner, mode 644. Every later run as root then died on the REDIRECT:
#
#   «./bbox: line 268: /tmp/bbox-glitchtip-push.log: Permission denied»
#
# Root, denied write on a 644 file it does not own — because `fs.protected_regular=2` (default on
# this kernel) forbids writing to another user's file in a sticky world-writable directory, and
# /tmp is drwxrwxrwt. Root does not bypass it.
#
# The consequence was not a missing log. The redirect is part of the `if` that decides whether
# glitchtip provisioning SUCCEEDED, so a failed redirect reads as a failed provision — and the log
# a human then opens is the STALE one from the other user's run, showing success. Real failure,
# fake evidence. On the reset-and-rebuild that found this, glitchtip was never provisioned at all,
# .env kept the API token of a database that had just been destroyed, and `notifications` sat
# unhealthy on a 401 with nothing in the bring-up saying so.
#
# So: one directory per uid, created up front, private. Stable enough for a human to `cat`, and
# impossible for another user's leftovers to occupy.
DGO_TMP="${DGO_TMP:-${TMPDIR:-/tmp}/dgo-$(id -u)}"
if ! mkdir -p "${DGO_TMP}" 2>/dev/null; then DGO_TMP="${TMPDIR:-/tmp}"; fi
chmod 700 "${DGO_TMP}" 2>/dev/null || true
export DGO_TMP

# ── Git-Bash is not a way to run this stack ─────────────────────────────────────────────────
# On Windows the entry point is dgo.cmd, which forwards into the WSL distro. Running dgo directly
# from Git-Bash reaches neither engine that matters: the project engine's socket lives inside the
# distro and is not visible from Win32, so the only daemon Git-Bash can actually see is Docker
# Desktop's — which is precisely the engine this stack must never deploy into.
#
# This used to be a silent fallback ("Git-Bash has no other engine, so use Docker Desktop"). That
# made Git-Bash a second, unsupported way to run the stack that LOOKED like it worked and quietly
# built everything in the wrong engine. Nothing legitimately needs it — there is no Windows CI, and
# packaging/windows/build-rootfs.sh already says "not on Git-Bash" — so it is an error with a
# pointer, not a fallback.
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    die "running under Git-Bash. On Windows, run dgo.cmd from CMD/PowerShell in the repo directory instead (e.g. 'dgo.cmd run'). Git-Bash can only reach Docker Desktop, which this stack never uses. See context/dgo/running-on-wsl.md." ;;
esac

# ── which docker ENGINE this stack talks to ─────────────────────────────────────────────────
# Never trust a bare `docker`. Where Docker Desktop is installed with WSL integration on, Desktop
# BINDS /var/run/docker.sock *inside the Linux distro* and forwards it to Desktop's own engine. The
# distro's dockerd keeps running and keeps every image and volume this stack owns — but its socket
# file has been replaced underneath it, so `docker` answers from the other daemon and nothing says so.
#
# Measured on this laptop 2026-07-30, two engines up at once:
#   distro's dockerd   60 images  39 running  32 volumes   ← every digital-office_* volume
#                                                            (n8n_storage, supabase_db_data,
#                                                             postgres_storage, connections_vault)
#   Docker Desktop's    7 images   8 running   8 volumes   ← a half-built duplicate of
#                                                            authentik+glitchtip+redis, created by
#                                                            an earlier run that landed in the wrong
#                                                            engine and reported success
# The next `dgo run` would have deployed into Desktop's again and left the real stack dark.
#
# It is not merely confusing. Desktop's daemon is not started with DOCKER_MIN_API_VERSION=1.24, so
# traefik v3.3's docker provider discovers ZERO routers there and every *.localhost 404s while
# traefik reports healthy — the silent failure running-the-stack.md's «Docker and traefik» describes.
#
# So the project owns its own endpoint, one Docker Desktop has no reason to touch, and pins
# DOCKER_HOST to it. Desktop may be installed, running, or absent; it is simply irrelevant. dgo's
# need_docker PROVISIONS that socket; this only SELECTS it, and it lives here rather than in dgo so
# scripts/dc and every other entry point that sources lib.sh get the same engine for free.
# EXPORTED, because it is not only the CLI that needs the right engine: traefik, machine,
# connections, app-management, any-concurrency and portainer all bind-mount the docker socket, and
# compose interpolates ${BBOX_DOCKER_SOCK} into those mounts. A container handed Docker Desktop's
# socket does not fail — it succeeds against the WRONG engine. Traefik is the one that shows:
# it reads Desktop's container list, finds none of this stack's labels, and serves 404 for every
# *.localhost while reporting healthy. Measured 2026-07-30: opening Docker Desktop re-bound
# /var/run/docker.sock inside the distro, and stopping Desktop's stray containers took the whole
# site down while all 39 real containers stayed up and healthy.
#
# THE NAME (cli-105, DGO-2484): the project socket is /run/dgo-docker.sock, and for one release docker.service listens on
# /run/bbox-docker.sock beside it (ensure_project_engine's drop-in) — two sockets dockerd makes before it brings back a
# single container, never a link made after it. THE DEFAULT STAYS THE FORMER PATH THIS RELEASE, the one every office's
# containers mount: while it is a socket, or while the new one is not one either (need_docker provisions both). A
# default that moved when dockerd first listened on the new path would move the host's choice and not the one a
# container made earlier carries (BBOX_HOST_DOCKER_SOCK, for a `dc up` from inside it): each would recreate the edge
# back to its own. So nothing is recreated by the rename, and cli-108 moves every office to the new path at once.
DGO_PROJECT_SOCK=/run/dgo-docker.sock
DGO_FORMER_SOCK=/run/bbox-docker.sock   # the former path, answered until cli-108
dgo_default_sock() {
  if [ -S "${DGO_FORMER_SOCK}" ] || [ ! -S "${DGO_PROJECT_SOCK}" ]; then printf '%s' "${DGO_FORMER_SOCK}"
  else printf '%s' "${DGO_PROJECT_SOCK}"; fi
}
export BBOX_DOCKER_SOCK="${BBOX_DOCKER_SOCK:-$(dgo_default_sock)}"

# Desktop names itself: `docker info` reports OperatingSystem "Docker Desktop". One call per
# candidate — prints "desktop", "native", or nothing at all when the endpoint is dead.
dgo_endpoint_kind() {
  local os
  os="$( docker -H "$1" info --format '{{.OperatingSystem}}' 2>/dev/null )" || return 0
  [ -n "${os}" ] || return 0
  case "${os}" in *"Docker Desktop"*) printf 'desktop' ;; *) printf 'native' ;; esac
}

# Resolve once, then inherit: exported, so compose and every child script reuse the decision.
# DGO_DOCKER_HOST is the escape hatch — taken verbatim, no probing.
# dgo_engine_chosen <endpoint> — record ONE engine decision for both the CLI and the containers.
#
# DOCKER_HOST is what the CLI talks to. BBOX_DOCKER_SOCK is what compose interpolates into the
# socket bind-mount of traefik, machine, connections, app-management and any-concurrency. They
# describe the same choice and must never disagree — this used to set only the first.
#
# When they disagreed the failure was silent and misattributed. On a host where the project
# endpoint could not be provisioned, the CLI correctly fell back to /var/run/docker.sock while
# BBOX_DOCKER_SOCK kept pointing at /run/bbox-docker.sock, which did not exist. Docker creates a
# missing bind-mount source as a DIRECTORY, so traefik mounted a directory over
# /var/run/docker.sock, its docker provider could not connect, and it served 404 for every host
# while reporting healthy — the exact symptom once blamed on Docker 29 (running-the-stack.md, «Docker and
# traefik»). Measured
# 2026-08-21 on portable-ubuntu; see issues/bbox-engine-split-cli-vs-containers.yaml.
# ── node, found rather than assumed ──────────────────────────────────────────────────────────
# Blueprints are TypeScript, so every push/pull shells out to the HOST's node to run wrap.mjs
# (the in-container `docker exec ... node` calls are a different thing and always fine). A bare
# `node` resolves from an interactive login shell and NOT from a script, a hook, a cron job, or
# CI — those inherit a PATH without the userland install dirs a version manager adds via
# .bashrc. That asymmetry is a trap: `dgo n8n push indox --wf X` succeeded by hand and, minutes
# later, the identical command from a background script died with
#     apps/n8n/hooks/push-app: line 124: node: command not found
# which reads as a broken push rather than a missing PATH entry. The same bug, in the Python
# half, once blocked the entire INDOX E2E battery: G64 is a hard pre-flight, so ten findings
# were reported that were all one absent binary.
#
# $NODE_BIN wins, then PATH, then the usual install locations. Deliberately the same search
# order as _node() in scripts/refactor/n8n_blueprint.py — two languages, one rule.
dgo_node() {
  if [ -n "${DGO_NODE_RESOLVED:-}" ]; then printf '%s' "${DGO_NODE_RESOLVED}"; return 0; fi
  local _c
  for _c in "${NODE_BIN:-}" "$(command -v node 2>/dev/null || true)"             "${HOME}/.local/bin/node" "${HOME}/.local/opt/node/bin/node"             /usr/local/bin/node /usr/bin/node; do
    [ -n "${_c}" ] && [ -x "${_c}" ] || continue
    export DGO_NODE_RESOLVED="${_c}"
    printf '%s' "${_c}"
    return 0
  done
  # Fatal for every caller: without node a blueprint cannot be compiled at all. die() so the
  # failure names its own cause instead of surfacing as `"" compile: command not found`.
  die "no \`node\` on this host, and blueprints are TypeScript. Looked at \$NODE_BIN, PATH, ~/.local/bin/node, ~/.local/opt/node/bin/node, /usr/local/bin/node, /usr/bin/node. Install node, or set NODE_BIN=/path/to/node."
}

dgo_engine_chosen() {
  export DOCKER_HOST="$1" DGO_ENGINE_RESOLVED=1
  # Only a unix socket can be bind-mounted; a tcp:// engine leaves BBOX_DOCKER_SOCK alone, and
  # dgo_assert_engine_socket below is what refuses to start a socket-mounting stack against it.
  case "$1" in unix://*) export BBOX_DOCKER_SOCK="${1#unix://}" ;; esac
}

dgo_select_engine() {
  [ -n "${DGO_ENGINE_RESOLVED:-}" ] && return 0
  if [ -n "${DGO_DOCKER_HOST:-}" ]; then
    dgo_engine_chosen "${DGO_DOCKER_HOST}"; return 0
  fi
  local ep
  for ep in "unix://${BBOX_DOCKER_SOCK}" "${DOCKER_HOST:-}" "unix:///var/run/docker.sock" "unix:///run/docker.sock"; do
    [ -n "${ep}" ] || continue
    [ "$(dgo_endpoint_kind "${ep}")" = native ] || continue
    dgo_engine_chosen "${ep}"; return 0
  done
  return 1   # nothing non-Desktop reachable — need_docker provisions the project's own daemon
}

# dgo_assert_engine_socket — refuse to hand containers something that is not a socket.
#
# The whole class of bug above is invisible precisely because Docker is helpful: it creates the
# missing source rather than failing. One stat turns "the edge proxy is healthy and nothing
# routes" into a sentence naming the actual path.
dgo_assert_engine_socket() {
  [ -S "${BBOX_DOCKER_SOCK}" ] && return 0
  if [ -d "${BBOX_DOCKER_SOCK}" ]; then
    die "BBOX_DOCKER_SOCK=${BBOX_DOCKER_SOCK} is a DIRECTORY, not a socket — Docker created it
     for a bind-mount whose source was missing. Every container that mounts the docker socket
     will mount that directory instead and silently fail to reach any engine. Remove it
     (sudo rmdir '${BBOX_DOCKER_SOCK}') and re-run; the engine in use is
     \$DOCKER_HOST=${DOCKER_HOST:-<unset>}."
  fi
  die "BBOX_DOCKER_SOCK=${BBOX_DOCKER_SOCK} does not exist. The engine in use is
   \$DOCKER_HOST=${DOCKER_HOST:-<unset>}; containers cannot be handed a socket that is not there."
}
dgo_select_engine || true

# dcx — the ONLY correct way to invoke docker compose for this stack.
#
# Under the app model the services are COMPILED into .generated/ from apps/*/app.json +
# platform.state.yaml; the root compose.yml declares nothing but the shared network. A bare
# `docker compose <cmd>` at the repo root therefore sees ZERO services and exits 0 with
# "no such service: n8n" — a silent no-op that broke n8n-push's restart step without any
# error (webhooks never re-registered, and every `|| true` swallowed it).
#
# Two arguments are both required and neither can be supplied by an env var:
#   -f <compiled files>   from `reconcile.py compose-files` (the single source of that list)
#   --project-directory   include: paths resolve against it (without it they resolve against
#                         .generated/, so `- compose.yml` self-includes -> "include cycle"),
#                         and its basename is the project name that owns the volumes/network.
# ── the compose PROJECT NAME must survive a checkout directory compose cannot name ─────────────
# compose derives the project name from the project directory's basename, normalised to
# [a-z0-9_-]. A checkout named in Hebrew (or any non-Latin script), or with only spaces and
# punctuation left after normalising, yields an EMPTY name and every compose call dies with
# "project name must not be empty" — measured 2026-09-17 on a Mac whose clone was
# "הלשכה הדיגיטלית שלי ". The failure cascades: every wait loop that shells compose times out
# instantly and `dgo run` reports SSO/glitchtip/health failures that are nothing of the sort.
#
# The fix sets a name ONLY when compose's own derivation would be empty. A Latin basename keeps
# compose's derivation byte-for-byte — this must never re-point an existing deployment (the VPS's
# `digital-office_*` volumes are owned by the name compose derived from its directory), so on
# every host that worked before, nothing changes. An explicit COMPOSE_PROJECT_NAME still wins.
#
# The PHYSICAL path decides, not the spelling the caller used to get here: inside bina-ds the
# checkout is reached through the symlink /workspace/office, whose basename "office" is a perfectly
# good compose name — for a project that does not exist. Measured 2026-09-30 21:13: every
# `./scripts/dc exec` from the agent's shell answered `service "project-pln" is not running`
# (compose: "project has been loaded without an explicit name from a symlink. Using name office"),
# so the agent's own hooks (`dgo project-pln tasks`) printed nothing while the same command worked
# from the host. `pwd -P` resolves the symlink to the bind-mounted host path, and the derivation
# below then agrees with the host's byte for byte.
#
# A name PINNED in .env wins over every derivation, here as it does in compose: compose reads
# COMPOSE_PROJECT_NAME from .env by itself, and this block — which only looked at the shell's
# environment — would then export its fallback over it for a checkout compose cannot name.
if [ -z "${COMPOSE_PROJECT_NAME:-}" ]; then
  _dgo_pin="$(read_env COMPOSE_PROJECT_NAME 2>/dev/null || true)"
  [ -z "${_dgo_pin}" ] || export COMPOSE_PROJECT_NAME="${_dgo_pin}"
  unset _dgo_pin
fi
if [ -z "${COMPOSE_PROJECT_NAME:-}" ]; then
  _dgo_real="$(cd "${REPO_ROOT}" 2>/dev/null && pwd -P)" || _dgo_real="${REPO_ROOT}"
  _dgo_pn="$(basename "${_dgo_real}" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9_-]//g; s/^[^a-z0-9]*//')"
  [ -n "${_dgo_pn}" ] || export COMPOSE_PROJECT_NAME="digital-office"
  unset _dgo_pn _dgo_real
fi

# office_project — the compose project this checkout's office runs under: COMPOSE_PROJECT_NAME when .env or the
# block above set it, else the folder's own name as compose normalises it. The variable is EMPTY in the usual case
# (a folder whose name normalises to something: vps1's digital-office, a stranger's digital-office), so a check
# that reads only the variable checks nothing there.
office_project() {
  local pn="${COMPOSE_PROJECT_NAME:-}"
  [ -n "${pn}" ] || pn="$(basename "$(cd "${REPO_ROOT}" 2>/dev/null && pwd -P)" | tr '[:upper:]' '[:lower:]' \
                           | sed 's/[^a-z0-9_-]//g; s/^[^a-z0-9]*//')"
  printf '%s' "${pn:-digital-office}"
}

# ── A HOST PORT SOMEBODY ELSE HOLDS (DGO-4831) ──────────────────────────────────────────────────
# A clean install of 0.4.7 ended «not all services healthy after 49s» with every app healthy but the front door, so
# nobody could enter: something on that machine held port 443, and no line said what. The engine keeps why a container
# did not start on the container itself (State.Error), so it is read there, not out of compose's output.
#: ports_taken — "<container> <port> <tcp|udp>" per container of this office that did not start because its host port is held
ports_taken() {
  local ids
  ids="$(docker ps -aq --filter "label=com.docker.compose.project=$(office_project)" \
           --filter status=created --filter status=exited 2>/dev/null)" || return 0
  [ -n "${ids}" ] || return 0
  # the first address in the engine's sentence is the host's side, in every wording it has had (28 and 29, «Bind for …
  # failed», «listen tcp4 …», Docker Desktop's); the container's own side, when it is there, comes after it
  # shellcheck disable=SC2086
  docker inspect -f '{{.Name}} {{.State.Error}}' ${ids} 2>/dev/null | awk '
    /address already in use|port is already allocated|[Pp]orts are not available/ {
      if (!match($0, /([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+|\[[0-9a-fA-F:.]*\]):[0-9]+/)) next
      port = substr($0, RSTART, RLENGTH); sub(/.*:/, "", port); name = $1; sub(/^\//, "", name)
      print name, port, (tolower($0) ~ /\/udp|listen udp|port udp/ ? "udp" : "tcp")
    }' || true
}
#: port_holder <port> <tcp|udp> — «is held by …»: a container by its name, a program by its name and pid
port_holder() {
  local port="$1" proto="${2:-tcp}" who="" row="" flag=-ltnp ask; local -a root=()
  who="$(docker ps --filter "publish=${port}/${proto}" --format '{{.Names}}' 2>/dev/null | head -1)" || true
  if [ -n "${who}" ]; then echo "is held by the container ${who}"; return 0; fi
  [ "${proto}" = tcp ] || flag=-lunp
  ask="sudo ss ${flag} 'sport = :${port}'"
  if [ "$(uname -s)" = Darwin ]; then
    ask="sudo lsof -nP -iTCP:${port} -sTCP:LISTEN"; [ "${proto}" = tcp ] || ask="sudo lsof -nP -iUDP:${port}"
  fi
  # Inside a container `ss` reads that container's own ports, and a user reads no names: say how to ask, never a guess.
  if [ ! -e "${DGO_IN_CONTAINER_MARK:-/.dockerenv}" ] && command -v ss >/dev/null 2>&1; then
    if [ "$(id -u)" != 0 ] && command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then root=(sudo -n); fi
    row="$("${root[@]+"${root[@]}"}" ss -H "${flag}" "sport = :${port}" 2>/dev/null | head -1)" || true
    who="$(sed -n 's/.*users:(("\([^"]*\)",pid=\([0-9]*\).*/\1 (pid \2)/p' <<<"${row}")"
    if [ -n "${who}" ]; then echo "is held by ${who}"; return 0; fi
    # come free since, or held where this Linux does not see (a Windows program, under WSL)
    if [ -z "${row}" ]; then echo "was taken, and nothing seen from here listens on it now"; return 0; fi
  fi
  echo "is held by a program outside this DGO (${ask} names it)"
}
#: ports_taken_lines — one sentence for each: what did not start, on which port, and who holds it
ports_taken_lines() {
  local name port proto
  ports_taken | while read -r name port proto; do
    echo "${name} did not start: port ${port}/${proto} on this machine $(port_holder "${port}" "${proto}" </dev/null)"
  done
}
#: up_past_taken_ports <rc> <dc up arguments…> — a bring-up ended <rc>: while a port is why, say who holds it, wait, and
#: bring up again, DGO_PORT_TRIES times (3) DGO_PORT_WAIT seconds (10) apart. Ends with the last bring-up's own code.
up_past_taken_ports() {
  local rc="$1" n said="" _pt; shift
  for (( n = ${DGO_PORT_TRIES:-3}; n > 0; n-- )); do
    case "${rc}" in 0 | 75) break ;; esac      # 75: held for an app at work — an answer, not a failure
    said="$(ports_taken_lines)"
    [ -n "${said}" ] || break
    while IFS= read -r _pt; do say "${cy}${_pt}${c0}"; done <<<"${said}"
    say "trying again in ${DGO_PORT_WAIT:-10}s"
    sleep "${DGO_PORT_WAIT:-10}"
    rc=0; dc up -d "$@" || rc=$?
  done
  return "${rc}"
}

# office_holds_data — 0: this checkout's office has containers or volumes on the engine, or a store that moved to its
# data/ holds data (DGO-2019: an office whose volumes are folders now); 1: it has none; 2: the engine, or a manifest,
# did not say (a caller about to write secrets or wipe data takes 2 as «it may»).
office_holds_data() {
  local pn c v rc; pn="$(office_project)"
  c="$(docker ps -aq --filter "label=com.docker.compose.project=${pn}" 2>/dev/null)" || return 2
  v="$(docker volume ls -q --filter "label=com.docker.compose.project=${pn}" 2>/dev/null)" || return 2
  [ -n "${c}${v}" ] && return 0
  # the stores' folders, by every manifest's data.moved_from — the one reading of them (env-secrets.py moved_stores).
  # «None» is its own code, 10 (MOVED_NONE): a crash exits 1, and is «unknown» with everything else
  rc=0; python3 "$(npath "${REPO_ROOT}/scripts/env-secrets.py")" --moved-data >/dev/null 2>&1 || rc=$?
  case "${rc}" in 0) return 0 ;; 10) return 1 ;; *) return 2 ;; esac
}

# office_unnamed — 0 when .env names no office: BUSINESS_NAME is empty AND the office's domain resolves to nothing
# before its first dot (`.digital-office.co.il` — an unedited copy of .env.ex, whose name is empty on purpose since
# DGO-1802). An office that wrote its slug, or a literal domain, by hand is named, and so is a name the render has
# not turned into a slug yet. The refusal is about addresses that cannot exist, never about how an office named itself.
office_unnamed() {
  local n d
  n="$(read_env_value BUSINESS_NAME)"; n="${n//[[:space:]]/}"   # `BUSINESS_NAME=   # note` names nothing
  [ -z "${n}" ] || return 1
  # quotes out, as compose reads them: `COMPANY_SLUG=""` resolves here to `"".digital-office.co.il` (the third reader)
  d="$(read_env DEPLOYMENT_DOMAIN)"; d="${d//\"/}"; d="${d//\'/}"
  case "${d}" in .*) return 0 ;; esac
  return 1
}

# start_from_core — a NEW office's first `dgo run` brings up the core alone (platform.state.core.yaml, the state file the
# phone starts from too), so its setup link is ready in minutes; the rest of what a new office is given waits, already
# ticked, in the wizard that link opens (DGO-3804: «התקנה לשכה בחמש דק … ומקבלים קישור»). 0: this office starts from
# the core; 1: nothing done. Only where no state was ever written and the engine says there is no data here: an office
# whose state file went missing keeps the product's default, as before. DGO_FULL=1 starts from that default as well.
start_from_core() {
  local core="${REPO_ROOT}/platform.state.core.yaml" state="${REPO_ROOT}/platform.state.yaml" held=0
  [ -z "${DGO_FULL:-}" ] && [ -f "${core}" ] && [ ! -e "${state}" ] || return 1
  office_holds_data || held=$?
  [ "${held}" = 1 ] || return 1
  # `first_setup: default` is the word the wizard reads (app-management's /api/office): the rest of the product's default
  # waits for it, ticked. By one rename, so a run cut here leaves no half-written state
  { printf 'first_setup: default\n'; cat "${core}"; } > "${state}.new" && mv "${state}.new" "${state}" || return 1
}

compose_args() {
  [ -f "${REPO_ROOT}/.generated/compose.yml" ] \
    || ( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py render ) >/dev/null 2>&1 || true
  local a="" f
  while IFS= read -r f; do
    [ -n "${f}" ] && a="${a} -f ${f}"
    # tr -d '\r': Windows python prints CRLF, and a trailing CR inside the path makes docker
    # fail with "The filename, directory name, or volume label syntax is incorrect."
  done < <( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py compose-files 2>/dev/null | tr -d '\r' )
  # A folder the office MOVED out of (`dgo home move`, DGO-2019) runs no compose: it is the same project, and a `dc up`
  # here would recreate every container on this stale copy (dgo refuses there too; scripts/dc reads only this file)
  if [ -f "${REPO_ROOT}/MOVED-TO.txt" ]; then
    echo "[$(cli_name)] this folder was moved — the office runs from $(head -1 "${REPO_ROOT}/MOVED-TO.txt"): compose is not run here" >&2
    a="${a} -f MOVED-TO.txt-this-folder-was-moved.yml"
  fi
  # A store that cannot move to data/<app>/ on this office yet runs from its volume (DGO-2019): one file per app,
  # written by platform/manager/datahome.py at every dgo run, and read only while that app is compiled — a file
  # naming a service compose no longer has would fail every command of the office. A store whose move no run has
  # decided yet is added here first (`waits`: files only, no engine), so a change that lands between two runs — a
  # pull, a commit in the checkout — never starts an app on an empty folder before `dgo run` has looked at it.
  # FAILS CLOSED, narrowly: when `waits` cannot read the stores, an app whose move no run has decided (no record in
  # data/.moves/<app>/, no wait file) is given a compose file that does not exist, so compose refuses to run instead
  # of starting that app on an empty folder; the message says why. An app already decided is never held.
  # The same for an app that READS such a store (a bind into data/<that app>/): held until the store is decided.
  local moving m aid undecided="" inc raid wsaid="" wrc=0 named="" try
  moving="$(grep -ls '"moved_from"' "${REPO_ROOT}"/platform-base/*/app.json "${REPO_ROOT}"/apps/*/app.json \
              "${REPO_ROOT}"/instances/*/app.json 2>/dev/null || true)"
  if [ -n "${moving}" ]; then
    # what it SAID is kept (`2>&1 >/dev/null`): an I/O error on ONE app's file is not the same failure as not being
    # able to read the stores at all, and only the app it names is held (DGO-2771 — on a checkout over a full
    # Windows drive one unreadable app.json held eleven apps and every command of the office refused).
    # Twice: the burst it fails in is measured in seconds, and the second run is the honest reading.
    for try in 1 2; do
      wrc=0
      wsaid="$( ( cd "${REPO_ROOT}" && COMPOSE_PROJECT_NAME="$(office_project)" \
                   python3 platform/manager/datahome.py waits ) 2>&1 >/dev/null )" || wrc=$?
      [ "${wrc}" -eq 0 ] && break
      sleep 1
    done
  fi
  if [ -n "${moving}" ] && [ "${wrc}" -ne 0 ]; then
    named="$(printf '%s\n' "${wsaid}" | sed -n 's/^\[data-home\] \([A-Za-z0-9._-]*\): .*could not be read.*/\1/p' | sort -u)"
  fi
  if [ -n "${named}" ]; then
    for aid in ${named}; do
      echo "[$(cli_name)] ${aid}: a file of it could not be read (I/O error on this office's folder) — compose is not run for that app alone; the rest of the office runs" >&2
      a="${a} -f data/.moves/REFUSED-${aid}-see-dgo-data-plan.yml"
    done
  elif [ -n "${moving}" ] && [ "${wrc}" -ne 0 ]; then
    # its own last words first: the lines below name apps, and on the Dell the fault was a folder it could not write,
    # said as «data-management cannot say where its state is» about an app that was off (DGO-4057)
    [ -z "${wsaid}" ] || echo "[$(cli_name)] the data move stopped on: ${wsaid##*$'\n'}" >&2
    # one path a line: a checkout under a folder with a space («Portable DGO», the Dell) split each path in two, and the
    # refusal below named «Desktop:» instead of the app (the C5 drill, 2026-11-28)
    while IFS= read -r m; do
      [ -n "${m}" ] || continue
      aid="$(basename "$(dirname "${m}")")"
      [ -d "${REPO_ROOT}/data/.moves/${aid}" ] && continue
      undecided="${undecided} ${aid}"
      [ -f "${REPO_ROOT}/data/.moves/wait/${aid}.yml" ] && continue
      echo "[$(cli_name)] ${aid}: the data move cannot say where its state is (platform/manager/datahome.py waits failed) — compose is not run until it can: ./$(cli_name) data plan" >&2
      a="${a} -f data/.moves/REFUSED-${aid}-see-dgo-data-plan.yml"
    done <<<"${moving}"
    while IFS= read -r inc; do
      raid="$(basename "$(dirname "${inc}")")"
      [ -f "${REPO_ROOT}/data/.moves/wait/${raid}.yml" ] && continue
      for aid in ${undecided}; do
        [ "${aid}" != "${raid}" ] && grep -qE "data/${aid}([^A-Za-z0-9_.-]|\$)" "${REPO_ROOT}/${inc}" 2>/dev/null || continue
        echo "[$(cli_name)] ${raid}: it reads ${aid}'s store, which the data move cannot place yet (waits failed) — compose is not run until it can: ./$(cli_name) data plan" >&2
        a="${a} -f data/.moves/REFUSED-${raid}-see-dgo-data-plan.yml"
        break
      done
    # an app compiled without a part the office does not run is included from its own folder as
    # `- path: .generated/parts/<id>.yml` + `  project_directory: <root>/<id>` (DGO-2542): its own file is read here
    done < <(sed -n -e 's/^- \(.*\/docker-compose\.yml\)$/\1/p' -e 's/^  project_directory: \(.*\)$/\1\/docker-compose.yml/p' \
               "${REPO_ROOT}/.generated/compose.yml" 2>/dev/null)
  fi
  for f in "${REPO_ROOT}"/data/.moves/wait/*.yml; do
    [ -f "${f}" ] || continue
    { grep -qF "/$(basename "${f}" .yml)/docker-compose.yml" "${REPO_ROOT}/.generated/compose.yml" 2>/dev/null \
        || grep -qxE "  project_directory: [A-Za-z0-9._/-]+/$(basename "${f}" .yml)" "${REPO_ROOT}/.generated/compose.yml" 2>/dev/null; } \
      && a="${a} -f data/.moves/wait/$(basename "${f}")"
  done
  # OVERLAYS — extra -f files appended AFTER the compiled ones, so compose merges them on top.
  # scripts/dc has always read this; dcx (i.e. every dgo verb) did not, so an overlay applied
  # under ./scripts/dc and silently did nothing under ./dgo run. That split also meant
  # platform/profiles/ci-images.yml — the prebuilt-image overlay the indox-e2e lane depends on —
  # could never be combined with a dgo verb. One list, both entry points.
  # Each restricted to the services this office compiles (platform/manager/overlay.py, DGO-3520): compose ADDS a service an
  # override names that no other file defines, and ci-images.yml names every app's image — an office running a few
  # got a bare container for each other app (83 → 97 services on the HP). The file itself when that cannot be read.
  local o
  for f in ${OVERLAYS:-}; do
    [ -n "${f}" ] || continue
    o="$( cd "${REPO_ROOT}" && python3 platform/manager/overlay.py "${f}" 2>/dev/null | tr -d '\r' )"
    a="${a} -f ${o:-${f}}"
  done
  # cd'd to REPO_ROOT by the caller, so "." names the repo and keeps the project name stable.
  printf '%s --project-directory .' "${a}"
}
# ── THE compose binary ───────────────────────────────────────────────────────────────────────
# One path, chosen by this project. NOT `docker compose`, which is a SEARCH: the docker CLI walks a
# list of plugin directories and takes the first hit, and on any host where Docker Desktop is
# installed the first hit is Desktop's.
#
# Measured on this laptop 2026-07-30. /usr/local/lib/docker/cli-plugins/ is entirely symlinks into
# /mnt/wsl/docker-desktop/cli-tools/ — docker-compose among them — and that directory outranks the
# distro's. So `docker compose version` reported v2.34.0-desktop.1 while the package this project
# installs (docker-compose-plugin, via debian-install.sh) sat unused at the path below at v5.3.1.
# Every dgo run had been driving the project engine with Docker Desktop's compose binary, and
# uninstalling Desktop would have dangled the symlink and broken the CLI while the engine, images
# and volumes stayed perfectly healthy.
#
# Same shape as the socket fix, same remedy: name our own thing explicitly instead of competing for
# a shared lookup. No fallback chain and no machine tweak — if the plugin this project installs is
# absent, that is an install problem and says so.
DGO_COMPOSE="${DGO_COMPOSE:-/usr/libexec/docker/cli-plugins/docker-compose}"
# …and its VERSION is the one every image that brings containers up is built with (their compose
# files' `build.args`): a container is the hash of what compose made of its service, and two versions
# make two things of one file. The binary THIS machine runs is the fact — a host whose package has
# moved off the installers' number is followed, not fought (it may be shared with another stack).
export DGO_COMPOSE_VERSION="${DGO_COMPOSE_VERSION:-$("${DGO_COMPOSE}" version --short 2>/dev/null || true)}"
# A distro's package reports its own build suffix — Ubuntu's docker-compose-v2 says
# `2.40.3+ds1-0ubuntu1` — and the images ask Docker's repository for exactly that string, which it
# does not have ("Version … was not found"): app-management and bina-ds did not build on the Dell
# (2026-10-20, DGO-823). The upstream version is the part before `+`.
export DGO_COMPOSE_VERSION="${DGO_COMPOSE_VERSION%%+*}"

# ── the repo's path AS THE DAEMON SEES IT ────────────────────────────────────────────────────
# Exported so compose can mount the repo into app-management at the SAME absolute path it has on
# the host. That equality is the whole point, and without it the control plane cannot run compose:
# compose resolves a relative bind source (`./portainer_password.txt`) against the compose file's
# directory, but the DAEMON resolves the result. A control plane holding the repo at /repo therefore
# emits /repo/apps/<id>/... to a daemon that has no /repo — and docker helpfully CREATES it, as a
# directory, so portainer got a directory where its admin-password file should be and crash-looped
# on "could not get the contents of the file". Measured 2026-07-30; docker had invented a whole
# phantom /repo tree on the host.
# Same path in and out means there is nothing to translate.
export BBOX_REPO_HOST="${REPO_ROOT}"

# ── TIME: every container runs on the HOST machine's clock ───────────────────────────────────
# The stack's timestamps — n8n schedule triggers, execution start/stop, the INDOX audit trail —
# must read the same as the machine the operator is looking at. The zone is therefore READ FROM
# THE HOST at invocation time and never pinned in the repo (a committed `Asia/Jerusalem` is wrong
# the moment the repo is cloned anywhere else, and it silently shifts every cron by the delta).
#
# `.env` is the ONLY override. The export is SKIPPED when .env states the value, because compose
# interpolation ranks the shell environment ABOVE .env — exporting unconditionally would make an
# .env setting unreachable, i.e. exactly the "hardcoded somewhere else" failure this replaces.
#
# A CONTAINER THAT RUNS COMPOSE IS NOT THE HOST, and its own /etc/timezone says UTC: an n8n brought
# up from the apps screen or by an agent ran its schedule three hours off the one `dgo run` made
# (measured 2026-10-06 — 11 services compiled differently by who asked). Such a container is handed
# the host's zone when it is created (BBOX_HOST_TZ, in its own compose file) and answers with it.
host_tz() {
  if [ -n "${BBOX_HOST_TZ:-}" ]; then printf '%s' "${BBOX_HOST_TZ}"; return; fi
  if [ -f /etc/timezone ]; then tr -d '\r\n' < /etc/timezone; return; fi
  if command -v timedatectl >/dev/null 2>&1; then
    local z; z="$(timedatectl show -p Timezone --value 2>/dev/null)"
    [ -n "${z}" ] && { printf '%s' "${z}"; return; }
  fi
  if [ -L /etc/localtime ]; then readlink /etc/localtime | sed 's#.*/zoneinfo/##'; return; fi
  printf 'UTC'
}
export_host_tz() {
  local z; z="$(host_tz)"; [ -n "${z}" ] || z=UTC
  grep -qE '^TZ=.+' "${REPO_ROOT}/.env" 2>/dev/null || export TZ="${z}"
  grep -qE '^GENERIC_TIMEZONE=.+' "${REPO_ROOT}/.env" 2>/dev/null || export GENERIC_TIMEZONE="${z}"
}

# ── CERTIFICATES: Let's Encrypt only for an office that has a public name ─────────────────────
# Every TLS router names the edge's ACME resolver as ${TRAEFIK_CERTRESOLVER-myresolver}. An office
# whose DEPLOYMENT_DOMAIN has no dot (`localhost`: the Mac, WSL, a cloud sandbox) can never be issued
# a certificate for `<app>.localhost`, and its ACME account is refused outright (`admin@localhost`
# "needs at least one dot") — so its edge asked Let's Encrypt again on every configuration reload:
# 236 refusals in six hours on the Mac, found by the security app's outbound list (2026-10-21,
# DGO-901). There the resolver is EMPTY: a TLS route keeps traefik's own certificate — what it served
# all along — and nothing leaves the machine. `.env` stays the override, as for the zone above.
export_cert_resolver() {
  export_apex_host
  grep -qE '^TRAEFIK_CERTRESOLVER=' "${REPO_ROOT}/.env" 2>/dev/null && return 0
  case "$(read_env DEPLOYMENT_DOMAIN)" in
    *.*) ;;
    *) export TRAEFIK_CERTRESOLVER="" ;;
  esac
}

# ── THE CLAUDE APP NEVER RUNS AS ROOT: a 0 in .env reaches compose as 1000 ────────────────────────
# Claude refuses Bypass to root («Bypass permissions isn't available when running as root. The session
# started in Accept edits instead.»), so every session of the office's Claude app stops on «Allow» and the
# group gets its answers hours late or never. Two client offices carried BINA_CLAUDE_DESKTOP_PUID=0 in their
# .env (Examplef since 11-19, Examplex), the owner's «צריך להיות ברמת המוצר פתור» (msg 7107, EXF-46). A 0 is
# never what an office means, whatever wrote it: compose takes a shell variable over .env, so here — the one
# door every compose call passes — it is handed the default with a notice, and .env is left as it is.
export_desktop_uid() {
  local k v
  for k in BINA_CLAUDE_DESKTOP_PUID BINA_CLAUDE_DESKTOP_PGID; do
    # what compose would read: the shell's own value first (the adapter's container exports this one), else .env's
    v="${!k:-}"
    [ -n "${v}" ] || v="$(read_env_value "${k}" 2>/dev/null || true)"
    v="${v//[[:space:]]/}"                       # «0  # why» and a trailing space are a 0 to compose too
    if [ "${v}" = 0 ]; then
      export "${k}=1000"
      echo "[dgo] ${k}=0: the Claude app never runs as root (its sessions would stop on «Allow»), 1000 is used — set it to 1000 in .env (EXF-46)" >&2
    fi
  done
}

# ── THE BARE DOMAIN: an apex route, carried to compose only as its owner decided it ───────────────
# An app may route the office's bare domain (its own compose labels, ${DGO_APEX_HOST:-apex.invalid}:
# CLOSED by default). The app that owns those routers decides at bring-up, in its own hooks/prepare,
# whether the bare domain points at this office, and writes the decision to data/.locks/apex-host
# (runtime state, gitignored); layer 0 only carries it to every compose call — and only while it names
# THIS office's domain: a decision left from before a rename is no decision. `.env` stays the override.
# `unset` first: compose takes a shell variable over `.env` and over this file, so a value inherited
# from an earlier decision (another domain, or one since closed) must never outlive it. A CLOSED apex
# also gets an empty DGO_APEX_CERTRESOLVER: its router still matches `apex.invalid`, and traefik orders
# a certificate for every Host() of a router with a resolver (vps1, 2026-11-01: 37 refused a day).
export_apex_host() {
  unset DGO_APEX_HOST DGO_APEX_CERTRESOLVER
  if grep -qE '^DGO_APEX_HOST=' "${REPO_ROOT}/.env" 2>/dev/null; then
    [ -n "$(read_env_value DGO_APEX_HOST)" ] || export DGO_APEX_CERTRESOLVER=""   # `=""` and `= # …` are empty to compose too
    return 0
  fi
  local d v
  d="$(read_env DEPLOYMENT_DOMAIN)"
  v="$(cat "${REPO_ROOT}/data/.locks/apex-host" 2>/dev/null)" || true
  if [ -n "${d}" ] && [ "${v}" = "${d}" ]; then export DGO_APEX_HOST="${d}"; else export DGO_APEX_CERTRESOLVER=""; fi
  return 0
}

# ── THIS HOST: a laptop, or a door? (DGO-1556) ──────────────────────────────────────────────────
# One question, asked in one place: does this machine hold a PUBLIC address on an interface? It is
# what separates the two installs the owner named (2026-11-01) —
#   · a LAPTOP, a phone, a WSL VM, a cloud sandbox: private addresses only, the «very light» core
#     (platform.state.core.yaml), nothing exposed, nothing to lock down at the host;
#   · a SERVER: it answers on the internet, so at install it also gets the security app and
#     scripts/ops/host-baseline.sh (sshd keys-only, no LLMNR/mDNS, and on that interface only the
#     office's own doors). scripts/onboarding runs both and refuses to report a finished install
#     when the baseline script is absent — a server is not a laptop that happens to be far away.
# A container cannot answer this for its host (its /proc is its own network namespace, measured
# 2026-10-12 in apps/office-routes' brief), so this test is the HOST's to run, and only a host-side
# caller (`dgo`, `scripts/onboarding`, `debian-install.sh`) may use it.
# DGO_HOST_SERVER=1|0 is the deliberate override, and it is the answer to both edges of the test:
# a server behind a NAT that no address can show (=1), and a WSL2 VM in `networkingMode=mirrored`,
# which sees the Windows host's public address and would otherwise be judged a server (=0).
# macOS has no `ip`; there `ifconfig` is read, and a Mac is a laptop until .env says otherwise.
is_public_address() {  # is $1 a globally routable address? (the ranges that are NOT, by RFC/list)
  case "$1" in
    ''|0.*|10.*|127.*|169.254.*|192.168.*|100.6[4-9].*|100.[7-9][0-9].*|100.1[0-2][0-9].*) return 1 ;;
    172.1[6-9].*|172.2[0-9].*|172.3[01].*) return 1 ;;
    192.0.0.*|192.0.2.*|192.88.99.*|198.1[89].*|198.51.100.*|203.0.113.*|2[2-5][0-9].*|255.*) return 1 ;;
    ::1|::|fe80:*|fc*|fd*|ff*|2001:db8:*|*%*) return 1 ;;   # loopback, link-local, ULA, multicast, documentation, scoped
    *:*) return 0 ;;                                        # a global IPv6 (2000::/3) IS the internet
    *.*) return 0 ;;                                        # any other IPv4
  esac
  return 1
}

_host_all_addresses() {  # every address of THIS host, one per line (Linux: ip; macOS: ifconfig)
  if command -v ip >/dev/null 2>&1; then
    ip -o addr show 2>/dev/null \
      | awk '{for (i = 2; i < NF; i++) if ($i == "inet" || $i == "inet6") print $(i + 1)}' \
      | sed 's#/.*##'
  elif command -v ifconfig >/dev/null 2>&1; then
    ifconfig 2>/dev/null | awk '$1 == "inet" || $1 == "inet6" {print $2}' | sed 's#/.*##'
  fi
  return 0
}

host_public_addresses() {  # every PUBLIC address on this host, one per line ('' when there is none)
  local a
  while read -r a; do
    [ -n "${a}" ] || continue
    # `if`, not `cmd && printf`: a `while` body's last command decides the loop's status, and on a
    # real server the LAST address read is private (docker0, wg0 after eth0) — so the `&&` form made
    # this function exit 1 in the normal case, and `a="$(host_public_addresses)"` under `set -e`
    # then killed the caller with no message (found in review, 2026-11-10).
    if is_public_address "${a}"; then printf '%s\n' "${a}"; fi
  done < <(_host_all_addresses)
  return 0
}

host_is_server() {  # 0 = this host answers on the internet; 1 = a laptop/phone/sandbox
  case "${DGO_HOST_SERVER:-}" in
    1|yes|true|on)  return 0 ;;
    0|no|false|off) return 1 ;;
  esac
  [ -n "$(host_public_addresses)" ]
}

# _dcx_exec_direct <exec args…>: `dcx exec`, the short way (DGO-1148). `exec -T [-e K=V|--env K=V|-u U|--user U|
# -w D|--workdir D]… <service> <command…>` becomes `docker exec -i` in the ONE running container that compose's own
# labels name (this project, that service), set in DCX_DIRECT for dcx to run. Every `dcx exec` used to run
# reconcile.py compose-files and parse the whole office's compose (~60 apps) just to find that container, and a
# Plane call made two or three of them (measured 2026-11-02 on the Mac: the engine at load 60–110). Anything else
# returns 1 and dcx goes the long way, through compose, as before: a TTY (no -T), any other option, `-e KEY` with
# no value (compose reads it from .env too, docker exec only from this shell), no running container or more than
# one, a docker CLI that does not answer, or no COMPOSE_PROJECT_NAME to look the labels up by.
_dcx_exec_direct() {
  local tty=1 svc="" ids
  local -a opts=()
  while [ $# -gt 0 ]; do
    case "$1" in
      -T) tty=0; shift ;;
      -e|--env) case "${2-}" in *=*) opts+=("$1" "$2"); shift 2 ;; *) return 1 ;; esac ;;
      -u|--user|-w|--workdir) [ $# -ge 2 ] || return 1; opts+=("$1" "$2"); shift 2 ;;
      --env=*=*|--user=*|--workdir=*) opts+=("$1"); shift ;;
      -*) return 1 ;;
      *) svc="$1"; shift; break ;;
    esac
  done
  [ "${tty}" = 0 ] && [ -n "${svc}" ] && [ $# -gt 0 ] && [ -n "${COMPOSE_PROJECT_NAME:-}" ] || return 1
  ids="$(docker ps -q --filter "label=com.docker.compose.project=${COMPOSE_PROJECT_NAME}" \
           --filter "label=com.docker.compose.service=${svc}" 2>/dev/null)" || return 1
  [ -n "${ids}" ] && [ "$(printf '%s\n' "${ids}" | grep -c .)" = 1 ] || return 1
  DCX_DIRECT=(docker exec -i ${opts[@]+"${opts[@]}"} "${ids}" "$@")
}

# images_record <since epoch> <HEAD then> [<image ref>…] — after a build, which commit each image it MADE was built
# from (v040-1001, C1). scripts/version.py writes data/versions/images.json, and `dgo version` reads it. An image is
# added only when it was created since <since> and is not recorded yet: a cache hit keeps its image and its entry.
# The commit is HEAD as the build BEGAN (build_head): a long build on a checkout others commit to ends at another one.
# The commit is NEVER put in a service's compose config. A value there that moves with every commit would give every
# image a new ID and every service a new config hash, so each take would rebuild and recreate the whole office. The
# extra refs are images built outside compose (ccr_build_serial), which carry no compose project label. A record
# that cannot be written is one line on stderr: it never fails the build.
images_record() {
  ( cd "${REPO_ROOT}" && python3 "$(npath "${REPO_ROOT}/scripts/version.py")" record --since "$1" \
      --project "$(office_project)" --head "${2:-}" "${@:3}" ) \
    || echo "[$(cli_name)] the build's version record was not written (scripts/version.py record) — the build stands" >&2
  return 0
}
# build_head — HEAD as a build begins, or nothing (a container with no git: the record reads .git itself). One call.
build_head() { git -C "${REPO_ROOT}" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null || true; }

dcx() {
  if [ "${1:-}" = exec ] && _dcx_exec_direct "${@:2}"; then
    "${DCX_DIRECT[@]}"; return $?
  fi
  [ -x "${DGO_COMPOSE}" ] \
    || die "compose plugin missing at ${DGO_COMPOSE} — run: ./$(cli_name) install debian (installs docker-compose-plugin)"
  export_host_tz
  export_cert_resolver
  export_desktop_uid
  # n8n-postgres's nofile request, capped to this host's hard limit for THIS process (DGO-125): every caller
  # that creates a container gets it — app-management's `scripts/dc up`, a hook's own `dcx up` — and not only
  # `dgo run` and the baseline, which used to leave the cap in .env for the others. Only for a command that
  # creates containers: `scripts/dc config` is what packaging ships (make-runtime-compose.py), and it must
  # not depend on the build host. A no-op where the limit already meets the request; a `[dgo]` notice on
  # stderr, which a caller reading compose's own error skips (converge.py).
  if compose_is_recreate "$@"; then ccr_clamp_nofile --notice; fi
  # What must be refused is handing a CONTAINER something that is not a socket — so it is asked of
  # the commands that create one. `config` needs no engine at all, and a lane without one runs it
  # (`scripts/dc config`, which comes through here now).
  if compose_is_recreate "$@"; then dgo_assert_engine_socket; fi
  deploy_ledger_gate "$@" || return 1      # never a build or recreate that drops what runs here
  compose_admit "$@" || return 1     # a build on a disk under its floor, where the office enforces it (DGO-1393)
  local rc=0 later=0 held_rc=0 built_since="" built_head=""
  local -a asked=("$@")
  # a build is timed from here, so that what it made is recorded below by its commit (images_record, v040-1001)
  if compose_is_build "$@"; then built_since="$(date +%s)"; built_head="$(build_head)"; fi
  # an app at work is not recreated under its people (DGO-2129): its services leave the command, and come up after it
  if compose_when_idle_split _dcx_run "$@"; then
    later=1
    set -- "${DCX_MAIN_ARGS[@]}"
  fi
  if compose_is_up "${asked[@]}"; then cpu_caps_follow; fi
  if [ $# -gt 0 ]; then
    if compose_self_guard _dcx_run "$@"; then rc="${COMPOSE_GUARD_RC}"; else _dcx_run "$@" || rc=$?; fi
  fi
  if [ "${later}" = 1 ]; then
    if [ "${rc}" -eq 0 ]; then
      compose_when_idle_up _dcx_run || rc=$?
      # held (75) is no failure of what DID run: its refreshes, caps and ledger below still happen; 75 comes back last
      if [ "${rc}" -eq 75 ]; then held_rc=75; rc=0; fi
    else
      say "${cy}$(printf '%s\n' "${COMPOSE_LATER[@]}" | cut -f5 | tr '\n' ' ')not brought up: the command before them failed${c0}"
    fi
  fi
  if compose_is_up "${asked[@]}"; then cpu_caps_follow_end; fi
  # What `up` created holds its declared cap; the machine's budget is told to the kernel here
  # (never by a dry run, which is a question) — after whatever lives in a replaced container's
  # network has been put back in the one that replaced it.
  # Asked of the COMPOSE SUBCOMMAND (compose_is_up), never of the whole argument string: `dcx exec … tasks.py
  # comment EXF-1 "…backed up both files…"` used to read as an `up`, so a task comment that said "up" put every
  # container's CPU cap back to the budget and ran netns_rejoin (EXF-262, 2026-10-30).
  # filemount_refresh only for what this command ran itself: with no arguments it would read as a bare `up`, and the
  # «when-idle» services were refreshed inside their own quiet window (compose_when_idle_up). image_refresh (the line's:
  # a `--build` that left a container on its old image) over everything the command was ASKED — it touches only stale
  # containers, and the «when-idle» ones were recreated in their own window («dgo-stable takes hp-dgo», DGO-2120).
  if [ "${rc}" -eq 0 ] && compose_is_up "${asked[@]}"; then
    if [ $# -gt 0 ]; then filemount_refresh "$@"; fi
    image_refresh "${asked[@]}"
    netns_rejoin || rc=$?; cpu_caps_apply
  fi
  # what the build made, whatever its exit (a build that failed halfway made images too); it changes no exit code
  [ -z "${built_since}" ] || images_record "${built_since}" "${built_head}"
  [ "${rc}" -ne 0 ] || deploy_ledger_record "${asked[@]}"
  [ "${rc}" -ne 0 ] || rc="${held_rc}"
  return "${rc}"
}

# stale_containers — the running containers that are NOT what the files say now, one name per line.
#
# A container is created from the compose definition of its service as it stood at that moment, and
# keeps running on it whatever is edited afterwards: an `.env` value, a port, a label, an alias. The
# file on disk is right, the configuration is right, and the running system disagrees with both —
# with no error anywhere, because the old value exists only inside the container. Three unrelated
# outages were this one thing (issues/state-captured-at-creation-never-reconciles.yaml), and on
# 2026-10-06 it was a security fix: `n8n-postgres` was bound to loopback in the files and went on
# publishing its port on every interface, for the day nobody ran a bring-up.
#
# The answer is COMPOSE's own, asked the way a bring-up would decide it and changing nothing: a dry
# run names every container it would re-create. (Comparing `config --hash` with the hash a
# container is stamped with was tried first and cried wolf for six services: the two are not the
# same number for a service that reads an env_file or lives in another service's namespace.)
# `dgo status` prints it and scripts/config-by-caller.sh asks the same question; what brings them
# in line is a bring-up, which re-creates exactly these. No admission slot is taken: it is a question.
#
# The question has to be asked AS a bring-up asks it. The host's time zone is part of what dcx hands
# compose (`export_host_tz`), so the raw runner without it compiles eleven services differently and
# names all eleven — the same trap as a service brought up from a shell that never exported it. So is the Claude
# app's user (`export_desktop_uid`): without it an office with a 0 in .env reads its Claude containers stale for good.
#
# With a ceiling: on a clean machine whose base was only half up, the dry run was still waiting 300 s
# later and `dgo status` never answered (the fresh-install run, DGO-1038). Past 60 s it says so on
# stderr and RETURNS 3 — "could not tell", never a silent "nothing is stale": config-by-caller.sh (and
# so `dgo baseline`'s one-identity check) read an empty answer as "would re-create: none" (its reader).
stale_containers() {
  local out rc
  out="$( ( export_host_tz; export_cert_resolver; export_desktop_uid 2>/dev/null; ccr_clamp_nofile --notice
            _dcx_run_for 60 --dry-run up -d --no-build 2>&1; echo "__stale_rc=$?" ) )"
  rc="$(printf '%s\n' "${out}" | sed -n 's/^__stale_rc=//p' | tail -1)"
  # «Container <name> Recreate» wherever it sits in the line: compose 2.40 prefixes every dry-run line with
  # «DRY-RUN MODE -», and a parser that wanted «Container» first read EVERY dry run as nothing to recreate (measured
  # 2026-11-11 on the MacBook: 22 containers to recreate, this function said none — issues/compose-prefixes-its-…)
  printf '%s\n' "${out}" | sed 's/\x1b\[[0-9;]*[A-Za-z]//g' \
    | awk '{ for (i = 1; i < NF - 1; i++) if ($i == "Container" && $NF == "Recreate") { print $(i + 1); break } }' \
    | sort -u || true
  case "${rc}" in
    124|137)   # timeout's TERM (124), or its KILL 5 s later for a compose that ignored the TERM (137)
      echo "[$(cli_name)] stale check: compose's dry run did not answer in 60 s — what is stale is unknown" >&2
      return 3 ;;
    0|"") ;;
    *)         # compose STOPPED partway (measured 2026-11-11: «No such image» under --no-build, exit 1) — the names
               # above are what it reached, not all. SAID, rc unchanged: rule 8, stage 1 (issues/compose-prefixes-…)
      local why
      why="$(printf '%s\n' "${out}" | sed 's/\x1b\[[0-9;]*[A-Za-z]//g' | grep -v '__stale_rc=' | grep -iE 'error|no such' \
             | head -1 | cut -c1-200)"
      [ -n "${why}" ] || why="$(printf '%s\n' "${out}" | sed 's/\x1b\[[0-9;]*[A-Za-z]//g' | grep -v '__stale_rc=' \
             | grep -v '^[[:space:]]*$' | tail -1 | cut -c1-200)"
      echo "[$(cli_name)] stale check: compose's dry run exited ${rc} — the list may be partial: ${why:-(it said nothing)}" >&2 ;;
  esac
  return 0
}

# foreign_containers — containers that hold one of THIS stack's names under ANOTHER compose project,
# one `name project` per line.
#
# A container name is global to the engine; a compose project is not. A container created for this
# deployment from somewhere compose named differently — another clone, a path it derived another
# project from, a hand-run compose — is invisible to this project's `down` and immovable for its
# `up`: `dgo stop` leaves it serving, and the next bring-up dies on "container name already in
# use" PARTWAY, with whatever came after it in the order never created. Measured 2026-08-22: one
# such container, and the bring-up it broke left the gateway and the object store uncreated — seen
# by a person as a DNS error in a dashboard, three layers from the cause
# (issues/compose-project-name-follows-cwd.yaml). The names are the compiled configuration's own
# and the labels are the engine's, so nothing here is a list. `dgo status` prints what this finds
# and `dgo run` refuses to start over it — saying which project holds what — instead of colliding.
foreign_containers() {
  ( export_host_tz; export_cert_resolver; export_desktop_uid 2>/dev/null; _dcx_run config --format json 2>/dev/null ) | python3 -c '
import json, subprocess, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
mine = d.get("name") or ""
names = {s.get("container_name") for s in (d.get("services") or {}).values()} - {None}
ps = subprocess.run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Label \"com.docker.compose.project\"}}"],
                    capture_output=True, text=True).stdout
for line in ps.splitlines():
    name, _, project = line.partition("\t")
    if name in names and project != mine:
        print(name, project or "(no-compose-project)")' 2>/dev/null || true
}

# off_services — the compose services this office's DECLARED state says must NOT be running:
# `service<TAB>app<TAB>disposition`, one per line. Empty when every declared service is on.
#
# WHY THIS EXISTS. `dgo status` and `scripts/baseline.sh` called any container that was not Up a
# problem, and a container's NAME cannot tell whether its app is supposed to run at all. Measured on
# hp-laptop, 2026-11-01: `authentik` is `{state: disabled, by: cli}` (this office's identity moved to
# `forward-auth`), its four containers sit exactly where `dgo apps disable` left them, and every
# daily health read opened with two permanent `DOWN:` lines. A warning that is always there is a
# warning nobody reads — and DOWN is the one line meant to catch a real failure. `dgo baseline`'s
# P3 census had the same two containers inside its "problems" list, for the same reason.
#
# The answer is NOT a second mapping: it is the COMPILER's own, through the module that renders the
# stack. `resolve()` is the enabled closure, so a service is "declared on" when an enabled app — or
# an app an enabled app REQUIRES — names it; that is why a disabled `n8n` (held up by its dependents
# for `workflow`) is not reported as off, and it is the same rule that keeps its services compiled.
# `compose_services()` is each app's own `services:` keys, parsed from that app's compose file only,
# so nothing here is hand-kept and a new app is covered the day it is declared.
#
# SILENT WHEN IT CANNOT ANSWER (`[]`, exit non-zero): a guard that cannot read the state must never
# suppress a real DOWN, so callers fall back to counting every container.
off_services() {
  ( cd "${REPO_ROOT}" && python3 - <<'PY' 2>/dev/null
import sys
sys.path.insert(0, 'platform/manager')
try:
    import reconcile as R
    cat, state = R.load_catalog(), R.load_state()
    order, _diags = R.resolve(cat, state)
    off = R.running_parts(cat, state, order)[1]                 # (running, off, served)
    offmap = R.parts_off_services(cat, order, off)
    must = set(R.lane_services(cat, order, off=[s for d in offmap.values() for s in d]))
except Exception:
    raise SystemExit(1)
for aid in sorted(cat):
    dispo = R.disposition(state.get(aid))
    if dispo == 'enabled':
        continue
    for svc in R.compose_services(cat[aid]):
        # …an app switched off and still required keeps its off parts' services under the PART's id (below), whose
        # going may ask more than a stop (stop_off_one)
        if svc not in must and svc not in offmap.get(aid, ()):
            print(f"{svc}\t{aid}\t{dispo}")
# a part this office does not run (DGO-2542): its services under the part's own id, so `dgo apps disable
# n8n-worker-2` stops the worker and its runner
for aid in order:
    for p in R.app_parts(cat[aid]):
        if p["id"] in off:
            for svc in R.part_services(p):
                print(f"{svc}\t{p['id']}\tdisabled")
PY
  )
}

# asleep_containers — the containers put to sleep ON DEMAND, one name a line: an exited container that carries the
# label autoheal sleeps by (`binaos.on-demand.idle`: the compiler writes it on an on-demand route's own service, and
# only when the office runs the waker — reconcile ON_DEMAND_LABEL, autoheal IDLE_LABEL), ended as a stop ends it: exit
# 0, 143, or 137 at the end of the grace, and not the OOM killer's 137 (app-management _STOPPED_CODES). The label, not
# the app's services: an always-on sibling of an on-demand service (meet-zoom beside meet-zoom-desktop) is never
# asleep, and an app on an office without the waker never gets the label. WHY: `dgo status` printed them as DOWN.
# Measured on hp-laptop, 2026-12-19: archify, attendance, cameras and calculator «DOWN (Exited (137) 11 hours ago)»,
# kadima 44 h, while autoheal's log said «ASLEEP archify-hp: on demand, and its network quiet for 121 min — opening it
# starts it again»: the line meant to catch an outage, five times wrong (DGO-3792). Empty when the engine does not
# answer: every container is then counted as before, never a DOWN hidden.
asleep_containers() {
  docker ps -a --filter status=exited --filter label=binaos.on-demand.idle --format '{{.Names}}' 2>/dev/null \
    | while IFS= read -r c; do docker inspect -f '{{.Name}} {{.State.ExitCode}} {{.State.OOMKilled}}' "${c}" 2>/dev/null; done \
    | awk '{ sub(/^\//, "", $1) } ($2 == 0 || $2 == 137 || $2 == 143) && $3 == "false" { print $1 }'
}

# part_answerer <part> — where an off part's work is done by the app's own service (app.json parts[].when_off.answers,
# DGO-4038: n8n's, with its queue off), two lines: «<service> <the app's folder>», and every service of the app's off
# parts. Nothing for any other part, and nothing when the compiler does not answer.
part_answerer() {
  local off; off="$(cat "${REPO_ROOT}/.generated/parts.off" 2>/dev/null)" || return 0
  _is_line "$1" "${off}" || return 0
  ( cd "${REPO_ROOT}" && python3 - "$1" "${off}" <<'PY' 2>/dev/null
import sys
sys.path.insert(0, 'platform/manager')
import reconcile as R
part, off = sys.argv[1], set(sys.argv[2].split())
for a in R.load_catalog().values():
    for p in R.app_parts(a):
        when = p.get("when_off")
        ans = when.get("answers") if isinstance(when, dict) else None
        if p["id"] == part and isinstance(ans, dict):
            print(ans["service"], a["_dir"])
            print(*[s for q in R.app_parts(a) if q["id"] in off for s in R.part_services(q)])
PY
  )
}

# off_running <project> <service>… — the running containers of these services, one id a line.
off_running() {
  local project="$1" svc; shift
  for svc in "$@"; do
    docker ps -q --filter "label=com.docker.compose.project=${project}" \
                 --filter "label=com.docker.compose.service=${svc}" || return 1
  done
}

# stop_off_services <id> <project> <service>… — for stop_off_apps: stops what runs of these services, adds each to its
# `stopped` (and the containers to `stopped_ids`), and says one that did not stop.
stop_off_services() {
  local id="$1" project="$2" svc ids rc=0; shift 2
  for svc in "$@"; do
    ids="$(off_running "${project}" "${svc}")" || { rc=1; continue; }
    [ -n "${ids}" ] || continue
    # shellcheck disable=SC2086
    if docker stop -t 20 ${ids} >/dev/null; then stopped="${stopped:+${stopped} }${svc}"; stopped_ids="${stopped_ids} ${ids}"
    else rc=1; say "${cr}${id}: could not stop ${svc}${c0}"; fi
  done
  return "${rc}"
}

# stop_off_one <id> <project> <service>… — an app's or a part's services stopped. Where the app's own service does the
# part's work from now on (part_answerer), that service is moved to its new mode here too: left as it was, n8n would go
# on handing every automation to a queue nobody reads. First EVERY off part of the app stops, a second worker with the
# first, so no job is run by a worker and by n8n; then the service starts again and is waited for; then the app's
# `part-off` hook clears what the part left. A service that was not replaced gives the part back (exit 2: it still runs).
# The engine's turn (heavy_admit) is taken before anything stops: waited for after, behind another session's `up`, n8n
# stood 20 minutes with no worker and no webhook receiver (hp-laptop, 2026-12-23).
stop_off_one() {
  local id="$1" project="$2" ans="" keeps="" dir="" all="" before="" rc=0; shift 2
  # not told who takes the work over: the part stays, for stopping it could leave its work to nobody
  ans="$(part_answerer "${id}")" || { say "${cr}${id}: the compiler did not say what does its work from now on — it keeps running, try again${c0}"; return 2; }
  { read -r keeps dir; read -r all; } <<<"${ans}" || true
  if [ -z "${keeps}" ]; then stop_off_services "${id}" "${project}" "$@"; return; fi
  before="$(off_running "${project}" "${keeps}")" || return 1
  # (a turn that never comes ends the command here, with nothing stopped: heavy_admit dies)
  [ -z "${before}" ] || heavy_admit "${id}: ${keeps} takes over its work" "${DGO_RECREATE_MIN_MB:-400}" recreate
  # shellcheck disable=SC2086
  stop_off_services "${id}" "${project}" ${all} || rc=1
  if [ "${rc}" = 0 ] && [ -n "${before}" ]; then
    say "${id}: ${keeps} starts again, to do its work itself — what calls it waits until it answers"
    # HELD: admitted above, beside a gate run too, whose slot this is not — asked again here, a build that took the slot
    # meanwhile would keep n8n waiting behind it with its workers already stopped
    DGO_HEAVY_HELD=1 dcx up -d --no-deps --no-build --wait --wait-timeout 600 "${keeps}" || rc=1
    heavy_release
    if [ "${rc}" != 0 ] && [ "$(off_running "${project}" "${keeps}")" != "${before}" ]; then
      say "${cr}${id}: ${keeps} was started in its new mode and does not answer yet — \`$(cli_name) logs ${keeps}\` says why, and the same command again finishes it${c0}"
      return 1
    fi
  fi
  if [ "${rc}" != 0 ]; then
    # shellcheck disable=SC2086
    [ -z "${stopped_ids}" ] || docker start ${stopped_ids} >/dev/null || true
    heavy_release; stopped=""; say "${cr}${id}: not switched over (above) — it keeps running${c0}"
    return 2
  fi
  [ ! -x "${dir}/hooks/part-off" ] || "${dir}/hooks/part-off" "${id}"
}

# stop_off_apps <app>… — an app switched off stops (DGO-995): its running containers in THIS compose project,
# for the services off_services names — so never one an enabled app still requires (the apps screen's rule:
# switched off is not stopped while another app needs it). Stopped, not removed: its volumes and its container
# stay, and `dgo apps enable` + `dgo run` bring it back. Prints one line per app; non-zero when a stop failed.
stop_off_apps() {
  local off app svcs stopped stopped_ids rc failed=0 project
  # The project's name as compose itself resolves it (what `dgo status` prints): lib.sh exports COMPOSE_PROJECT_NAME
  # only when .env pins it or the folder gives compose no name — on a Latin-named checkout (vps1's
  # digital-office) it is empty, and an empty label filter matches no container (the second reader).
  project="${COMPOSE_PROJECT_NAME:-}"
  [ -n "${project}" ] || project="$(dcx config --format json 2>/dev/null | python3 -c 'import json,sys; print(json.load(sys.stdin).get("name") or "")' 2>/dev/null)"
  [ -n "${project}" ] || { say "${cr}could not tell this office's compose project — nothing stopped; \`$(cli_name) status\` says what runs${c0}"; return 1; }
  off="$(off_services)" || { say "${cy}could not read which services are off (the compiler did not answer) — nothing stopped; \`$(cli_name) run\` and \`$(cli_name) status\` say what runs${c0}"; return 1; }
  for app in "$@"; do
    svcs="$(printf '%s\n' "${off}" | awk -F'\t' -v a="${app}" '$2 == a { print $1 }')"
    if [ -z "${svcs}" ]; then
      say "${app}: switched off — its containers stay up while an enabled app requires it (or it has none)"
      continue
    fi
    stopped=""; stopped_ids=""
    # shellcheck disable=SC2086
    stop_off_one "${app}" "${project}" ${svcs} || { rc=$?; failed=1; [ "${rc}" != 2 ] || continue; }
    if [ -n "${stopped}" ]; then say "${app}: switched off — stopped: ${stopped} (volumes kept)"
    else say "${app}: switched off — nothing of it was running"; fi
  done
  # …and every PART this office does not run now (DGO-2542): one goes off with another app too — the app that used
  # what it serves switched off — and its services are in no compose project any more, so a container of one still
  # running is an orphan. Said only when something was running.
  local part
  for part in $(cat "${REPO_ROOT}/.generated/parts.off" 2>/dev/null); do
    case " $* " in *" ${part} "*) continue ;; esac
    stopped=""; stopped_ids=""
    svcs="$(printf '%s\n' "${off}" | awk -F'\t' -v a="${part}" '$2 == a { print $1 }')"
    # shellcheck disable=SC2086
    [ -n "$(off_running "${project}" ${svcs})" ] || continue
    # shellcheck disable=SC2086
    stop_off_one "${part}" "${project}" ${svcs} || failed=1
    [ -z "${stopped}" ] || say "${part}: off with it — stopped: ${stopped} (volumes kept)"
  done
  return "${failed}"
}

# netns_rejoin — a container that lives in ANOTHER's network namespace follows it when it is replaced.
#
# `network_mode: service:<x>` is resolved to x's container when the consumer is CREATED. Replace x
# alone — a rebuild, a changed setting — and the consumer goes on running in the namespace of a
# container that no longer exists: its listeners are there, `docker ps` says Up, nothing reaches
# them, and a restart cannot help because the container it would rejoin is gone. Measured
# 2026-10-04: `dgo-net` rebuilt, `dgo-link` left behind, the link between two offices dark until
# somebody remembered `--force-recreate dgo-link` (issues/the-link-goes-dark-after-every-tunnel-
# rebuild.yaml) — and again on 2026-10-06. So it is not remembered: after every `up`, whoever ran
# it and whatever it named, a consumer whose owner is gone — or was started after it — is recreated.
# It is STATE that is read, not the command: this also puts right what an earlier `up` left behind,
# and it holds for the next service that shares a namespace without anybody declaring the pair.
# Says only what it recreated.
netns_rejoin() {
  # Two questions of the engine for all of them, never one for each: this runs with the heavy-job slot held, and on the HP
  # (107 containers, load 80-110) one `docker inspect` after another held it for minutes after every `up` (DGO-4590)
  local rows ids stale
  rows="$(_dcx_run ps -a --format '{{.ID}} {{.Service}}' 2>/dev/null </dev/null)" || true
  ids="$(printf '%s\n' "${rows}" | awk '{ print $1 }')"
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086 — a list of container ids
  rows="$(docker inspect -f '{{.Id}} {{.State.Running}} {{.State.StartedAt}} {{.HostConfig.NetworkMode}} {{index .Config.Labels "com.docker.compose.service"}}' ${ids} 2>/dev/null </dev/null)" || true
  stale="$(printf '%s\n' "${rows}" | awk '$4 ~ /^container:/ { sub(/^container:/, "", $4); print $4, $3, $5 }' | while read -r owner mine svc; do
      # the line of the owner itself; one that is not of this project is asked by itself, and one that is gone answers nothing —
      # that IS the answer, as an owner that does not run
      since="$(printf '%s\n' "${rows}" | awk -v o="${owner}" 'index($1, o) == 1 { print $2, $3; exit }')"
      [ -n "${since}" ] || since="$(docker inspect -f '{{.State.Running}} {{.State.StartedAt}}' "${owner}" 2>/dev/null </dev/null || true)"
      case "${since}" in "true "*) since="${since#true }" ;; *) since="" ;; esac
      # to the second: the engine prints as many fraction digits as the instant happens to have
      if [ -z "${since}" ] || [[ "${since:0:19}" > "${mine:0:19}" ]]; then printf '%s ' "${svc}"; fi
    done || true)"
  [ -n "${stale}" ] || return 0
  say "recreating ${stale}— the container whose network it lives in was replaced"
  # shellcheck disable=SC2086 — a list of service names
  _dcx_run up -d --no-deps --force-recreate ${stale}
}

# engine_rejoin — what the ENGINE stopped while it started is started again (DGO-4520).
#
# Measured 2026-12-28 on the HP: dockerd crashed at 00:27:46 (SIGSEGV in buildkit's build history), systemd had it back
# at 00:28:16 — and on its way up it stopped each container the crash had left running («failed to exit within 10s of
# signal 15 - using the force») and started none of them, `unless-stopped` or not. The office was dark until 11:10,
# while a heal ran every half hour and saw nothing stale.
#
# The window is the whole test: between the engine's start and the moment it was ready, no one can ask it to stop
# anything — so a container of this office that FINISHED inside it was stopped by the engine, never by a person, an app
# put to sleep or `dgo stop`. Its restart policy says it should run. A host with no systemd, or with no such unit, says
# nothing here: nothing is started, as before.
engine_window() {   # → "<start> <ready>" of the running engine, in seconds since the epoch; nothing when it cannot be read
  # the wall clock's stamps, as a container's FinishedAt is: the monotonic ones move away from it over a sleep of the host.
  # Read in UTC, by TZ: `--timestamp=unix` is refused by the HP's systemd 249
  TZ=UTC systemctl show docker.service -p ActiveState -p ExecMainStartTimestamp -p ActiveEnterTimestamp 2>/dev/null | python3 -c '
import datetime, sys
d = dict(ln.strip().split("=", 1) for ln in sys.stdin if "=" in ln)
def at(k):
    day, date, clock, zone = d[k].split()
    if zone != "UTC":
        raise ValueError(zone)
    return int(datetime.datetime.fromisoformat(date + "T" + clock[:8] + "+00:00").timestamp())
a, b = at("ExecMainStartTimestamp"), at("ActiveEnterTimestamp")
if d.get("ActiveState") == "active" and a <= b:
    print(a, b)' 2>/dev/null
}
engine_rejoin() {
  local win ids down id name up="" left="" tmo=""
  command -v timeout >/dev/null 2>&1 && tmo="timeout 60"
  win="$(engine_window || true)"
  [ -n "${win}" ] || return 0
  ids="$(_dcx_run ps -a -q 2>/dev/null </dev/null)" || return 0
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086 — container ids, one word each: one inspect for them all
  down="$(docker inspect -f '{{.Id}} {{.Name}} {{.HostConfig.RestartPolicy.Name}} {{.State.Status}} {{.State.FinishedAt}} {{.HostConfig.NetworkMode}}' ${ids} 2>/dev/null </dev/null \
    | python3 -c '
import datetime, sys
a, b = (float(x) for x in sys.argv[1].split())
# one that lives in another container network comes after the ones that own theirs
for p in sorted((ln.split() for ln in sys.stdin), key=lambda p: p[-1:] and p[-1].startswith("container:")):
    if len(p) != 6 or p[2] not in ("unless-stopped", "always") or p[3] != "exited":
        continue
    t = datetime.datetime.fromisoformat(p[4][:19] + "+00:00").timestamp()
    if a - 1 <= t <= b + 1:
        print(p[0], p[1].lstrip("/"))' "${win}" 2>/dev/null || true)"
  [ -n "${down}" ] || return 0
  say "starting $(printf '%s\n' "${down}" | wc -l | tr -d ' ') that the engine stopped while it started"
  while read -r id name; do
    [ -n "${id}" ] || continue
    if ${tmo} docker start "${id}" >/dev/null 2>&1 </dev/null; then up="${up}${name} "; else left="${left}${name} "; fi
  done <<< "${down}"
  [ -z "${up}" ] || say "started again: ${up}"
  [ -z "${left}" ] || say "${cy}did not start, the next heal tries again: ${left}${c0}"
  return 0
}

# office_relight — an office that is only OFF is lit first, and built after (DGO-4533).
#
# Measured 2026-12-28 on the HP: the office was whole, its containers stopped by the engine's crash. The desktop app's
# «Start» ran `dgo run`, which checked and built 37 images one after another for 22 minutes, and only then started
# anything: the starting itself took half a minute. A run over a LIVE office leaves the old containers serving while it
# builds; a run over a stopped one now does the same: what stands and is stopped is started on what it has, and the
# run's own `up` replaces what changed, as it always did.
#
# Only this compose project's own services as compiled now (no orphan: a switched-off app stays off), only those whose
# restart policy says they should run, and never one asleep on demand. Never one still made for the volume of a store
# that now binds its folder (a data move over a stopped office, datahome.py): it would write to the copy that is left
# behind; the `up` makes it again on the folder. What others depend on comes first, eight at a time: under load one
# start took 12 s, and eighty in a row are the wait this ends. All of it is read from the engine's labels and from what
# the compiler and the mover wrote down: compose's own answer took minutes under that load. Called by a whole-stack `dgo run`
# alone, inside its heavy slot and after the data moves. A job that stops containers without that slot (`export
# --quiesce`) is not seen here, as it is not by the run's own `up`. A container that does not start is named and left
# to the `up`. Nothing stopped, or an engine or a compiler that does not answer: no word, and the run is as it was.
_relight_wait() {   # office_relight's own: the starts in hand end, and are counted (its pids, names, n and left)
  local i
  for i in ${pids[@]+"${!pids[@]}"}; do
    if wait "${pids[i]}"; then n=$((n + 1)); else left="${left}${names[i]} "; fi
  done
  pids=(); names=()
}
office_relight() {
  local ids down level id name at="" n=0 left="" tmo="" t0="${SECONDS}"
  local -a pids=() names=()
  command -v timeout >/dev/null 2>&1 && tmo="timeout 60"
  ids="$(_dcx_run ps -a -q 2>/dev/null </dev/null)" || return 0
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086 — container ids, one word each
  down="$( { asleep_containers || true; echo "--"; docker inspect ${ids} 2>/dev/null </dev/null; } | python3 -c '
import json, os, sys
import yaml
root = sys.argv[1]
def load(p):
    with open(p, encoding="utf-8") as f:
        return yaml.load(f, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader)) or {}
on = set()                                        # the services this office runs, as the compiler wrote them
for inc in load(os.path.join(root, ".generated/compose.yml"))["include"]:
    paths = inc if isinstance(inc, str) else inc["path"]
    for p in [paths] if isinstance(paths, str) else paths:
        on |= set(load(os.path.join(root, p)).get("services") or {})
moved = set()                                     # the volumes whose stores are folders now (datahome.py, its ledger)
for d, _, files in os.walk(os.path.join(root, "data/.moves")):
    for f in files:
        if f.endswith(".json"):
            with open(os.path.join(d, f), encoding="utf-8") as h:
                rec = json.load(h)
            if isinstance(rec, dict) and rec.get("volume"):
                moved.add(rec["volume"])
def left(m):                                      # a mount on what a store has left: its volume, or its old folder (apitools)
    return m.get("Name") in moved or any((m.get("Source") or "").startswith(v + "/") or m.get("Source") == v for v in moved)
nap, rows = sys.stdin.read().split("--\n", 1)
nap, stand = set(nap.split()), {}
for c in json.loads(rows):
    c["svc"] = (c["Config"]["Labels"] or {}).get("com.docker.compose.service", "")
    stand[c["svc"]] = c
def deps(c):
    d = [w.split(":")[0] for w in ((c["Config"]["Labels"] or {}).get("com.docker.compose.depends_on") or "").split(",")]
    net = c["HostConfig"]["NetworkMode"]
    return d + ([o["svc"] for o in stand.values() if net == "container:" + o["Id"]])
place = {}
def put(svc):
    if svc in stand and svc not in place:
        place[svc] = 0
        place[svc] = 1 + max([put(d) for d in deps(stand[svc])] or [0])
    return place.get(svc, 0)
out = []
for svc, c in stand.items():
    name = c["Name"].lstrip("/")
    if (c["State"]["Status"] == "exited" and c["HostConfig"]["RestartPolicy"]["Name"] in ("unless-stopped", "always")
            and svc in on and name not in nap
            and not any(left(m) for m in c.get("Mounts") or [])):
        out.append((put(svc), name, c["Id"]))
for level, name, cid in sorted(out):
    print(level, cid, name)' "${REPO_ROOT}" 2>/dev/null || true)"
  [ -n "${down}" ] || return 0
  say "this office is installed and off: starting $(printf '%s\n' "${down}" | wc -l | tr -d ' ') containers as they are, before anything is built…"
  while read -r level id name; do
    if [ "${level}" != "${at}" ] || [ "${#pids[@]}" -ge 8 ]; then _relight_wait; at="${level}"; fi
    ${tmo} docker start "${id}" >/dev/null 2>&1 </dev/null &
    pids+=("$!"); names+=("${name}")
  done <<< "${down}"
  _relight_wait
  say "started ${n} containers in $(( SECONDS - t0 ))s; what changed is built now, and replaces them after"
  [ -z "${left}" ] || say "${cy}did not start as they are, the bring-up below makes them again: ${left}${c0}"
  return 0
}

# dns_rejoin — a container that started while the host had no nameserver has none for its whole life.
#
# The engine gives a container's resolver the host's /etc/resolv.conf as it is when the container STARTS, and never
# reads it again. Measured 2026-12-09 on the HP: WSL booted 12-08 05:00:19 and the engine brought its containers back at
# 05:00:31–33, before WSL had written /mnt/wsl/resolv.conf (WSL writes it, not systemd: docker.service's After= on
# network-online and nss-lookup does not wait for it). 77 of 81 containers said «NO EXTERNAL NAMESERVERS DEFINED», and
# for 32 hours every name outside the office failed — the door to vps1, Telegram, DeepSeek, the office browser, the
# in-office Claude — while the internet answered by address. A restart reads the host file again. So a running
# container of this office whose resolv.conf has no upstream is restarted once the host's has one. It is STATE that is
# read, like netns_rejoin, so it puts right whatever left a container so. office_heal runs netns_rejoin before it (the
# door is never kept waiting behind these restarts) and after it (a restarted namespace owner leaves its consumers
# behind, and netns_rejoin recreates them).
#
# What it reads, and what it never does (the second reading, DGO-3095):
# - The file a restart would read: the host's /etc/resolv.conf — or, where that names only systemd-resolved's stub
#   127.0.0.53, /run/systemd/resolve/resolv.conf, which the engine reads in its place. Inside a container (a follow
#   cycle runs in one started afresh for each cycle) /etc/resolv.conf is that container's own: a cycle started while
#   the host had none says «NO EXTERNAL NAMESERVERS» itself, and then nothing is restarted.
# - Only a namespace OWNER is restarted (a consumer of network_mode container:<x> reads x's file). A host-network
#   container gets a plain copy of the host's file, with no such comment: it is stale when the copy has no nameserver.
# - A canary first: the first stale container is restarted alone, and when the restart gave it no upstream, the host's
#   file gives none to a container either — nothing else is restarted. A container a restart did not heal is written
#   to data/follow/dns-unhealed with the host file's digest and is tried again only once that file changed: a heal
#   never becomes a restart every 30 minutes.
# - One at a time, 10 s each to stop, and restarts only within DNS_REJOIN_BUDGET_S (90 s) of the first: the rest is
#   the next heal's (the boot heal's unit sets 540 s in a 12-minute run: a boot leaves ~80 stale at ~7.5 s a restart,
#   follow.sh install). One that did not come back is started once more, and named.
DNS_REJOIN_HOST_RESOLV="${DNS_REJOIN_HOST_RESOLV:-/etc/resolv.conf}"               # seams for scripts/test_dns_rejoin.py
DNS_REJOIN_RESOLVED="${DNS_REJOIN_RESOLVED:-/run/systemd/resolve/resolv.conf}"
dns_rejoin() {
  local f="${DNS_REJOIN_HOST_RESOLV}" seen="${REPO_ROOT}/data/follow/dns-unhealed" budget="${DNS_REJOIN_BUDGET_S:-90}"
  local sig stale id name t0 n=0 tmo="" healed="" later=""
  if grep -qs '^[[:space:]]*nameserver[[:space:]]*127\.0\.0\.53' "${f}" \
     && ! grep -s '^[[:space:]]*nameserver' "${f}" | grep -qv '127\.0\.0\.53'; then f="${DNS_REJOIN_RESOLVED}"; fi
  grep -qs '^[[:space:]]*nameserver' "${f}" || return 0          # a restart now would read nothing either
  ! grep -qs 'NO EXTERNAL NAMESERVERS' "${f}" || return 0         # in a container started while the host had none
  sig="$(grep -s '^[[:space:]]*nameserver' "${f}" | cksum | cut -d' ' -f1)"
  stale="$(_dns_rejoin_stale "${seen}" "${sig}" || true)"
  [ -n "${stale}" ] || return 0
  say "restarting $(printf '%s\n' "${stale}" | wc -l | tr -d ' ') that resolve no name outside the office (each started while the host had no nameserver), one at a time"
  command -v timeout >/dev/null 2>&1 && tmo="timeout 60"
  t0="${SECONDS}"
  while read -r id name; do
    [ -n "${id}" ] || continue
    if [ "${n}" -gt 0 ] && [ $(( SECONDS - t0 )) -ge "${budget}" ]; then later="${later}${name} "; continue; fi
    n=$((n + 1))
    ${tmo} docker restart -t 10 "${id}" >/dev/null 2>&1 </dev/null || true
    if [ "$(docker inspect -f '{{.State.Running}}' "${id}" 2>/dev/null </dev/null)" != true ]; then
      docker start "${id}" >/dev/null 2>&1 </dev/null || true
      if [ "$(docker inspect -f '{{.State.Running}}' "${id}" 2>/dev/null </dev/null)" = true ]; then
        say "${cy}${name} did not come back from its restart — started again${c0}"
      else say "${cr}${name} did not come back from its restart and is STOPPED — a session must look${c0}"; fi
    fi
    _dns_rejoin_is_stale "${id}" || { healed="${healed}${name} "; continue; }
    { mkdir -p "${seen%/*}" && printf '%s %s\n' "${id}" "${sig}" >> "${seen}"; } 2>/dev/null \
      || say "${cy}could not write ${seen}: ${name} will be restarted again by the next heal${c0}"
    if [ "${n}" -eq 1 ]; then
      say "${cy}a restart gave ${name} no upstream either: the host's file gives a container none — nothing else is restarted (tried again once the host's file changes)${c0}"
      return 0
    fi
    say "${cy}a restart gave ${name} no upstream: left as it is until the host's file changes${c0}"
  done <<< "${stale}"
  [ -z "${healed}" ] || say "restarted, and resolving outside the office again: ${healed}"
  [ -z "${later}" ] || say "${cy}$(wc -w <<< "${later}" | tr -d ' ') more for the next heal (${budget} s of restarts a heal): ${later}${c0}"
  return 0
}
# _dns_rejoin_stale <seen file> <host file digest> — "<id> <name>" per running container of this office whose
# resolv.conf has no upstream: namespace owners only, never one <seen> holds for this digest
_dns_rejoin_stale() {
  local ids
  ids="$(_dcx_run ps -q 2>/dev/null </dev/null)" || return 0
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086 — container ids, one word each: one inspect for them all
  docker inspect -f '{{.Id}} {{.Name}} {{.HostConfig.NetworkMode}}' ${ids} 2>/dev/null </dev/null | while read -r full name mode; do
    case "${mode}" in container:*) continue ;; esac
    grep -qsxF "${full} $2" "$1" && continue
    _dns_rejoin_is_stale "${full}" "${mode}" && printf '%s %s\n' "${full}" "${name#/}"
  done
}
# _dns_rejoin_is_stale <id> [<network mode>] — 0 when that container's resolv.conf gives it no upstream
_dns_rejoin_is_stale() {
  local mode="${2:-}" file
  [ -n "${mode}" ] || mode="$(docker inspect -f '{{.HostConfig.NetworkMode}}' "$1" 2>/dev/null </dev/null)"
  file="$(docker cp "$1:/etc/resolv.conf" - 2>/dev/null </dev/null | tar -xO 2>/dev/null)" || return 1
  if [ "${mode}" = host ]; then ! grep -q '^[[:space:]]*nameserver' <<< "${file}"
  else grep -q 'NO EXTERNAL NAMESERVERS' <<< "${file}"; fi
}

# mode_heal — a tracked executable whose file lost its mode is given it back (DGO-3121).
#
# On 2026-12-09 18:48 an edit of `dgo` over the WSL share wrote it 644, and every `./dgo` in the office answered
# «Permission denied» until a session ran chmod. The checkout keeps core.fileMode=false, so git showed nothing: a
# clean status over a command that could not run. The index's 100755 is the truth. Git itself, asked with fileMode on
# (`diff-files -0 --raw`), names each file the index records 100755 whose owner bit is off on disk (":100755 100644").
# That one answer already leaves out a link in its place, a path under a symlinked folder (git calls it deleted), a
# submodule, and (with -0) a conflicted path. Each of those files still inside the checkout, a regular file, gets +x
# under the umask, as git's own checkout writes it (a 644 file becomes 755), and only one whose owner bit is then on is
# named. No mode is ever taken away, so a mode git records is the only switch: never turn a tracked 100755 off by
# `chmod -x`. Prints the paths given back, one per line. A dry run (MODE_HEAL_DRY=1) prints them and changes nothing. A git that cannot
# answer, or a chmod refused (a file root owns, healed by the owner's cycle), is said on stderr and never stops the
# caller. Git is never let to look above the checkout. follow.sh's office_heal runs it at the start of every cycle:
# `bbox` runs `bash dgo`, so the cycle still runs while `dgo` is 644.
mode_heal() {
  local meta f p top errf
  top="$(CDPATH='' cd -- "${REPO_ROOT}" 2>/dev/null && pwd -P)" || return 0
  errf="$(mktemp 2>/dev/null)" || errf=/dev/null
  { GIT_CEILING_DIRECTORIES="$(dirname -- "${top}")" git -C "${top}" -c core.fileMode=true diff-files -0 -z --raw \
        2>"${errf}" \
      || echo "mode_heal: git could not compare the modes in ${top} ($(tail -n 1 "${errf}" 2>/dev/null)) — nothing given back" >&2; } |
  while IFS= read -r -d '' meta && IFS= read -r -d '' f; do
    case "${meta}" in ":100755 100644 "*) ;; *) continue ;; esac
    p="${top}/${f}"
    case "$(CDPATH='' cd -- "$(dirname -- "${p}")" 2>/dev/null && pwd -P)/" in "${top}/"*) ;; *) continue ;; esac
    [ -f "${p}" ] && [ ! -L "${p}" ] || continue
    if [ "${MODE_HEAL_DRY:-0}" = 1 ]; then printf '%s\n' "${f}"; continue; fi
    if chmod +x -- "${p}" 2>/dev/null && [ -n "$(find "${p}" -maxdepth 0 -perm -u+x 2>/dev/null)" ]; then
      printf '%s\n' "${f}"
    else
      echo "mode_heal: ${f} could not be given its mode by $(id -un 2>/dev/null || id -u)" >&2
    fi
  done || :
  [ "${errf}" = /dev/null ] || rm -f -- "${errf}"
  return 0
}

# filemount_refresh — a container that mounts a FILE read-only follows that file when it is replaced.
#
# A bind mount of one file binds the file that is there when the container STARTS. git writes a changed
# file as a new one, so after a pull the container goes on with the old file — on Linux its old
# content, through the Mac engine's shared folder no file at all — and compose sees nothing to do: the
# definition did not move. Measured 2026-10-31 (DGO-1040): the 10-30 harvest replaced browser42's
# group-manager.py and logins.py; the MacBook's task runner, up since 10-26, answered every `dgo b42
# task` with "task command emitted invalid JSON" from then on (`/group-manager.py: No such file`
# inside), the HP's the same, and the caddy in front of them still served the old Caddyfile. So after
# every `up`, a running container with a read-only file mount whose file changed after the container
# started is recreated (11 such mounts on the MacBook; that day 3 were stale, none spuriously named).
# Read-only only: a file a service writes itself changes every time and would never settle. The time
# is to the second, the engine's StartedAt is UTC. Says only what it recreated.
#
# Its bounds (the reader of 0e1abc1e): only services the `up` NAMED — every one for a bare `up` — so a
# hook's `up -d <its service>` never recreates another app's container mid-meeting; only services the
# compiled config declares (compose's `ps` lists orphans too, and `up <orphan>` is "no such service");
# never the container this runs in (its own self-update door does that); and BEFORE netns_rejoin, so
# whatever lives in a recreated container's namespace follows it. A recreate that fails is said, and
# the `up` that succeeded stays a success.
filemount_refresh() {
  local -a named=() declared=()
  local ids stale s keep self
  while [ $# -gt 0 ]; do case "$1" in up) shift; break ;; *) shift ;; esac; done
  while [ $# -gt 0 ]; do
    case "$1" in
      -t|--timeout|--wait-timeout|--scale|--pull|--exit-code-from|--attach|--no-attach) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *)  named+=("$1"); shift ;;
    esac
  done
  ids="$(_dcx_run ps -q 2>/dev/null)" || return 0
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086 — a list of container ids
  stale="$(docker inspect ${ids} 2>/dev/null | python3 -c '
import datetime, json, os, sys
try:
    rows = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for c in rows:
    st = c.get("State") or {}
    if not st.get("Running"):
        continue
    try:
        started = datetime.datetime.fromisoformat(st.get("StartedAt", "")[:19]).replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        continue
    for m in c.get("Mounts") or []:
        src = m.get("Source") or ""
        if m.get("Type") == "bind" and not m.get("RW") and os.path.isfile(src) and os.stat(src).st_mtime > started + 1:
            print((c.get("Config") or {}).get("Labels", {}).get("com.docker.compose.service", ""))
            break' 2>/dev/null | sort -u)" || true
  [ -n "${stale}" ] || return 0
  # the compiled config only now, when something IS stale, and only for a bare `up`: a service this `up` named is
  # declared (compose refuses a name that is not, and this runs after it succeeded). Asking cost 18 s on a quiet HP and
  # over 7 minutes at a load of 100, twice an `up`, with the heavy-job slot held (2026-12-29, DGO-3360)
  if [ "${#named[@]}" -gt 0 ]; then declared=("${named[@]}")
  else while IFS= read -r s; do [ -n "${s}" ] && declared+=("${s}"); done < <(_dcx_run config --services 2>/dev/null || true); fi
  [ "${#declared[@]}" -gt 0 ] || return 0
  self="$(dgo_self_service 2>/dev/null || true)"
  keep=""
  while IFS= read -r s; do
    [ -n "${s}" ] && [ "${s}" != "${self}" ] || continue
    [[ " ${declared[*]} " == *" ${s} "* ]] || continue
    [ "${#named[@]}" -eq 0 ] || [[ " ${named[*]} " == *" ${s} "* ]] || continue
    keep="${keep}${s} "
  done <<< "${stale}"
  [ -n "${keep}" ] || return 0
  say "recreating ${keep}— a file it mounts read-only was replaced after it started"
  # shellcheck disable=SC2086 — a list of service names
  _dcx_run up -d --no-deps --force-recreate ${keep} \
    || say "${cy}could not recreate ${keep}— each still runs on the file it started with (above)${c0}"
  return 0
}

# image_refresh — a container follows its image when the image is rebuilt (or pulled) under the same tag.
#
# `up -d --build <svc>` should recreate what it built. On vps1, 2026-11-20 11:12Z (compose v2.38.2), autoheal and
# apitools printed «Built» and then «Running»: the containers kept their old images while :latest moved on, the office
# ran the code before, and nothing said so — only `--force-recreate` put them on the new ones
# (issues/dc-up-build-builds-a-new-image-and-leaves-the-container-on-the-old-one.yaml). So after every `up`, a running
# container whose image is not the one its tag names NOW is recreated. It is state that is read, as by the passes
# beside it, so it also puts right what an earlier `up` or a bare `build` left behind. Its bounds are filemount_refresh's
# — the services the `up` named (every one for a bare `up`), declared ones, never the container this runs in — and a
# tag that no longer resolves is no reason (recreating would build or pull it: the container is left as it is). A
# container still on another image after the recreate is said in red; the `up` stays a success (DGO-2123).
image_refresh() {
  local -a named=() declared=()
  local ids stale s keep held self left
  while [ $# -gt 0 ]; do case "$1" in up) shift; break ;; *) shift ;; esac; done
  while [ $# -gt 0 ]; do
    case "$1" in
      -t|--timeout|--wait-timeout|--scale|--pull|--exit-code-from|--attach|--no-attach) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *)  named+=("$1"); shift ;;
    esac
  done
  ids="$(_dcx_run ps -q 2>/dev/null)" || return 0
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086 — a list of container ids
  stale="$(_image_stale ${ids})"
  [ -n "${stale}" ] || return 0
  # the compiled config only now, when something IS stale, and only for a bare `up` (as filemount_refresh)
  if [ "${#named[@]}" -gt 0 ]; then declared=("${named[@]}")
  else while IFS= read -r s; do [ -n "${s}" ] && declared+=("${s}"); done < <(_dcx_run config --services 2>/dev/null || true); fi
  [ "${#declared[@]}" -gt 0 ] || return 0
  # never the container this runs in: the self guard's own answer first (it has just built that image and handed its
  # recreate to the self-update hook, so it is ALWAYS stale here), then docker's. Inside a container whose own service
  # cannot be named, nothing is recreated at all: a recreate from inside it would stop this very command (the reader)
  self="${COMPOSE_SELF:-}"
  [ -n "${self}" ] || self="$(dgo_self_service 2>/dev/null || true)"
  # DGO_DOCKERENV: where «this runs in a container» is read — /.dockerenv, unless a test says otherwise. The test that
  # read the real one passed on the Mac and failed in the CI runner, which IS a container (batch 95, G72)
  if [ -z "${self}" ] && [ -f "${DGO_DOCKERENV:-/.dockerenv}" ]; then
    say "${cy}not recreating $(tr '\n' ' ' <<<"${stale}")— this runs in a container whose own service cannot be named${c0}"
    return 0
  fi
  keep="" held=""
  while IFS= read -r s; do
    [ -n "${s}" ] && [ "${s}" != "${self}" ] || continue
    [[ " ${declared[*]} " == *" ${s} "* ]] || continue
    [ "${#named[@]}" -eq 0 ] || [[ " ${named[*]} " == *" ${s} "* ]] || continue
    # a «when-idle» service HELD for a quiet cycle (data/.held/<service>, DGO-2129) keeps its container until then: an
    # app at work is never recreated under its people. A take whose images were built before its `up` leaves it on
    # the image before, so it reads stale here; the cycle that brings it up clears the note first, and refreshes it
    # then (the review of batch 105's merge, whose dcx hands this every service the command was asked)
    if [ -n "${REPO_ROOT:-}" ] && [ -e "${REPO_ROOT}/data/.held/${s}" ]; then held="${held}${s} "; continue; fi
    keep="${keep}${s} "
  done <<< "${stale}"
  [ -z "${held}" ] || say "${cy}not recreating ${held}— held for a quiet cycle (data/.held): its new image waits with it${c0}"
  [ -n "${keep}" ] || return 0
  say "recreating ${keep}— its image was rebuilt under the same tag, and the container still ran the one before"
  # shellcheck disable=SC2086 — a list of service names
  _dcx_run up -d --no-deps --force-recreate ${keep} || say "${cy}could not recreate ${keep}(above)${c0}"
  ids="$(_dcx_run ps -q 2>/dev/null)" || return 0
  # `if`, not `&&`: a loop whose last read is no recreated service would end non-zero, and kill a `set -e` caller
  # (dgo apply, dgo rollback) right here (the reader)
  # shellcheck disable=SC2086 — a list of container ids
  left="$(_image_stale ${ids} | while IFS= read -r s; do if [[ " ${keep}" == *" ${s} "* ]]; then printf '%s ' "${s}"; fi; done)" || left=""
  [ -z "${left}" ] || say "${cr}${left}still running an image that is not the one its tag names — this office runs the code before it (issues/dc-up-build-builds-a-new-image-and-leaves-the-container-on-the-old-one.yaml)${c0}"
  return 0
}

# _image_stale <container ids…> — the compose services whose RUNNING container's image is not the image its tag names
# now, one per line. A ref pinned to a digest or to an image ID is its own image, always; a tag that no longer resolves
# says nothing. Docker Hub's long names are read as `docker image ls` writes them (docker.io/library/nginx:x → nginx:x).
_image_stale() {
  local refs
  refs="$(docker image ls --no-trunc --format '{{.Repository}}:{{.Tag}} {{.ID}}' 2>/dev/null)" || return 0
  # the refs as a file (a process substitution), never the environment: one environment string stops at 128 KiB,
  # about 1,100 images, dangling ones counted — and then python3 would not start and nothing be said (the reader)
  docker inspect "$@" 2>/dev/null | python3 -c '
import json, os, sys
now = {}
for ln in open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines():
    ref, _, iid = ln.strip().rpartition(" ")
    if ref and "<none>" not in ref:
        now[ref] = iid
try:
    rows = json.load(sys.stdin)
except ValueError:
    sys.exit(0)
for c in rows:
    if not (c.get("State") or {}).get("Running"):
        continue
    cfg = c.get("Config") or {}
    ref = cfg.get("Image") or ""
    if not ref or "@" in ref or ref.startswith("sha256:"):
        continue
    for p in ("docker.io/library/", "docker.io/"):
        if ref.startswith(p):
            ref = ref[len(p):]
            break
    if ":" not in ref.rsplit("/", 1)[-1]:
        ref += ":latest"
    if ref in now and now[ref] != c.get("Image"):
        print((cfg.get("Labels") or {}).get("com.docker.compose.service", ""))' <(printf '%s\n' "${refs}") 2>/dev/null \
    | sort -u | grep . || true
}

# cpu_caps_apply — every running container gets the CPU quota the budget gives its service NOW.
#
# The budget (gate G65) is a scale over every ENABLED app, so it moves whenever one is switched on
# or off. It used to be merged into the compose configuration, which made that scale part of every
# container's identity: one app more, and the next bring-up re-created the edge, two databases and
# the sign-in. It is runtime state of the running SET, so it is set at runtime — `docker update`
# changes a quota in place — after every `up`, by whoever ran it. Says only what it changed.
cpu_caps_apply() {
  [ -f "${REPO_ROOT}/.generated/cpu-budget.yml" ] || return 0
  ( cd "${REPO_ROOT}" && _dcx_run ps --format '{{.ID}} {{.Service}}' 2>/dev/null \
      | python3 scripts/refactor/cpu-budget-lint.py --apply .generated/cpu-budget.yml ) || true
}

# cpu_caps_follow — the same, beside an `up` from before it creates anything: what it starts holds its cap and its weight
# from its first second, not after the `up` (which may wait for that very container's health). Ended by
# cpu_caps_follow_end; it holds neither the heavy-job slot nor the caller's input.
cpu_caps_follow() {
  CPU_FOLLOWER=""
  [ -f "${REPO_ROOT}/.generated/cpu-budget.yml" ] || return 0
  ( heavy_detach; cd "${REPO_ROOT}" \
      && exec python3 scripts/refactor/cpu-budget-lint.py --follow .generated/cpu-budget.yml "$(office_project)" ) </dev/null 2>/dev/null &
  CPU_FOLLOWER=$!
}
cpu_caps_follow_end() {
  [ -n "${CPU_FOLLOWER:-}" ] || return 0
  { kill "${CPU_FOLLOWER}"; wait "${CPU_FOLLOWER}"; } 2>/dev/null || true
  CPU_FOLLOWER=""
}

# ── HEAVY-JOB ADMISSION: one heavy job at a time on this engine, and only when memory allows ─────
# The office runs several agents at once, and each can start a heavy job: an image build, a full
# `dgo run`, a ui-map (2+ Chromium shards), a baseline. Measured 2026-09-30 on the 5 GiB macOS
# engine: a ui-map, a Plane recreate, nine `dgo-extend` rebuilds and a git rebuild overlapped — load 223,
# swap 4096/4096 MiB, 77 MiB free. bina-ds then failed its healthcheck, the office agent's page
# answered 404, and every agent's LLM stream timed out, so no agent could even stop its own job.
#
# heavy_admit <label> takes ONE engine-wide slot — an flock on data/.locks/heavy, which the host,
# the engine and every container that mounts the checkout (bina-ds does) see as the same lock —
# then waits until MemAvailable >= DGO_HEAVY_MIN_MB before returning. The slot is held by the
# calling process and released when it exits, crashes included; nested calls (dgo run → dc build,
# ui-map → dc) inherit DGO_HEAVY_HELD and pass straight through. Waiting is not failing: a caller
# that finds the slot busy says who holds it and waits (DGO_HEAVY_WAIT, default 3 h) — it does
# not error. DGO_HEAVY=off disables it for one command (CI runners own their machine).
host_free_mb() {   # Windows' free memory in MB, from the keepalive's fact data/power/host.json (os windows, ≤ 15 min
  # old); nothing at all when there is no such fresh fact — a Mac, a server, a keepalive that stopped (DGO-3095)
  local f="${REPO_ROOT}/data/power/host.json" doc at free
  [ -r "${f}" ] || return 0
  doc="$(cat "${f}" 2>/dev/null)" || return 0
  case "${doc}" in *'"os":"windows"'*) ;; *) return 0 ;; esac
  at="$(sed -n 's/.*"updated_at":\([0-9]*\).*/\1/p' <<<"${doc}")"
  free="$(sed -n 's/.*"mem_free":\([0-9]*\).*/\1/p' <<<"${doc}")"
  [ -n "${at}" ] && [ -n "${free}" ] && [ $(( $(date +%s) - at )) -le 900 ] || return 0
  echo $(( free / 1048576 ))
}
# ONE COMMAND WAITS FOR THE HOST ONCE (DGO-4206). `dgo update a b c` builds three times, and each build waited the whole
# half hour anew: on the HP, whose Windows had not had 1500 MB free for six days (717 MB at the median of 2026-12-19,
# 572–792 after it), six apps were three hours of waiting, and every one was then built in the memory it had found. So
# what a command waited is kept beside the slot under the command's own id — `$$` is the same in every subshell, and a
# script it starts inherits the id — and its next build waits only for the rest. What it waited counts for as long as a
# build may stand behind the slot and once more (DGO_HEAVY_WAIT + DGO_HEAVY_HOST_WAIT): its first build may have queued
# behind a gate run's 90 minutes. After that it waits anew: a shell that stays open for days is not one command.
export DGO_HOST_WAIT_ID="${DGO_HOST_WAIT_ID:-$$-$(date +%s)}"
host_waited_s() {   # <locks dir> <counts for, s> — the seconds this command has waited for the host, 0 when it has not lately
  local f="${1}/host-waited.${DGO_HOST_WAIT_ID}" at="" s=""
  { read -r at s < "${f}"; } 2>/dev/null || true
  case "${at}${s}" in '' | *[!0-9]*) echo 0; return 0 ;; esac
  if [ -n "${s}" ] && [ $(( $(date +%s) - at )) -le "$2" ]; then echo "${s}"; else echo 0; fi
}
host_waited_note() {   # <locks dir> <seconds> — …and when it was last here; the notes of commands long over go with it
  { printf '%s %s\n' "$(date +%s)" "$2" > "${1}/host-waited.${DGO_HOST_WAIT_ID}"; } 2>/dev/null || true
  find "$1" -maxdepth 1 -type f -name 'host-waited.*' -mmin +1440 -delete 2>/dev/null || true
}
host_met_lately() {   # <MB> — «25 of the last day's 1428 minutes»: how often Windows had that much free (data/power/history,
  # one line a minute, a file per UTC day). Nothing where fewer than an hour of it is written down
  local d="${REPO_ROOT}/data/power/history" since
  since=$(( $(date +%s) - 86400 ))
  { cat "${d}/$(date -u -d "@${since}" +%F 2>/dev/null).jsonl" "${d}/$(date -u +%F).jsonl" 2>/dev/null || true; } | awk -v since="${since}" -v need="$1" '
    match($0, /"t":[0-9]+/) { t = substr($0, RSTART + 4, RLENGTH - 4) + 0
      if (t >= since && match($0, /"host_free_mb":[0-9]+/)) { seen++; if (substr($0, RSTART + 15, RLENGTH - 15) + 0 >= need) met++ } }
    END { if (seen >= 60) printf "%d of the last day\x27s %d minutes", met, seen }' || true
}
heavy_admit() {
  [ "${DGO_HEAVY_HELD:-}" = 1 ] && return 0
  [ "${DGO_HEAVY:-on}" = off ] && return 0
  command -v flock >/dev/null 2>&1 || return 0
  local dir="${REPO_ROOT}/data/.locks" label="${1:-heavy job}" waited=0 said=-60 holder="" slot=1
  # The memory floor is per job kind: a build wants DGO_HEAVY_MIN_MB (1200); a recreate is admitted
  # with the floor its caller passes (compose_admit: 400) — otherwise a full box could never bring
  # itself up.
  local limit="${DGO_HEAVY_WAIT:-10800}" need="${2:-${DGO_HEAVY_MIN_MB:-1200}}" avail fd
  mkdir -p "${dir}" 2>/dev/null || return 0
  # THE HOST under WSL, for a build, BEFORE the slot is taken (DGO-3095, S1): MemAvailable is the VM's own view —
  # 4.3 GB on 2026-12-09 while Windows had 378–729 MB free, the band the VM froze in on 12-07/12-08. A build waits
  # for the keepalive's fresh fact (data/power/host.json) WITHOUT holding the slot, so a recreate is never queued
  # behind it (the second reader), and for at most DGO_HEAVY_HOST_WAIT (30 min, never past the slot's own limit).
  local hneed="${DGO_HEAVY_HOST_MIN_MB:-1500}" hlimit="${DGO_HEAVY_HOST_WAIT:-1800}" hfree hmet hwaited=0 hsaid=-60
  [ "${hlimit}" -le "${limit}" ] || hlimit="${limit}"
  if [ "${need}" -ge "${DGO_HEAVY_MIN_MB:-1200}" ]; then
    hwaited="$(host_waited_s "${dir}" "$(( limit + hlimit ))")"; hsaid=$(( hwaited - 60 ))
    while hfree="$(host_free_mb)"; [ -n "${hfree}" ] && [ "${hfree}" -lt "${hneed}" ]; do
      if [ "${hwaited}" -ge "${hlimit}" ]; then say "starting '${label}' with ${hfree} MB free on the host (this command waited ${hwaited}s for it)" >&2; break; fi
      if [ "${hwaited}" = 0 ]; then
        hmet="$(host_met_lately "${hneed}")"
        [ -z "${hmet}" ] || say "waiting once in this command for the host's memory, ${hlimit}s at most, and then building: Windows had ${hneed} MB free in ${hmet}" >&2
      fi
      if [ $(( hwaited - hsaid )) -ge 60 ]; then
        say "waiting for the host's memory before '${label}': Windows has ${hfree} MB free, ${hneed} MB wanted (data/power/host.json)" >&2
        hsaid="${hwaited}"
      fi
      sleep 10; hwaited=$(( hwaited + 10 ))
    done
    [ "${hwaited}" = 0 ] || host_waited_note "${dir}" "${hwaited}"
  fi
  exec {fd}>>"${dir}/heavy" || return 0
  # THE LINE (scripts/ops/heavy-queue.sh, DGO-3666): a job that has to wait takes a ticket, and a freed slot goes to the
  # oldest live waiter — a job that finds one in line does not even try the lock. Before it, whoever took the lock first
  # after a release won: on 2026-12-18 a `dgo update` lost two releases in a row to gate runs that started one after
  # another. Held back by the line is what heavy.first holds back (heavy_held_back), and never a recreate (its pass beside
  # a gate run, below, stays as it is); every waiter takes a ticket, so the builds behind a waiting recreate wait their
  # turn. DGO_HEAVY_POLL_S (whole seconds, 1–30): how often a waiter looks — under the line's freshness window
  # (HEAVY_QUEUE_FRESH_S, 45), so a waiter's own beat never goes stale between two looks.
  # The ticket names THIS shell: its pid is taken here, never inside the `$(…)` that joins (a subshell of its own).
  local poll="${DGO_HEAVY_POLL_S:-10}" ticket="" ahead="" queue=0 inline=0 self="${BASHPID:-$$}"
  case "${poll}" in '' | *[!0-9]*) poll=10 ;; *) poll=$(( 10#${poll} )) ;; esac      # «08» is 8, never an octal error
  [ "${poll}" -ge 1 ] || poll=10
  [ "${poll}" -le 30 ] || poll=30
  declare -F heavy_queue_join >/dev/null || { . "${_LIB_DIR:-}/ops/heavy-queue.sh"; } 2>/dev/null || true
  declare -F heavy_queue_join >/dev/null && queue=1
  [ "${queue}" = 1 ] && [ "${3:-}" != recreate ] && heavy_held_back "${need}" && inline=1
  while :; do
    ahead=""
    if [ "${inline}" = 1 ] && ahead="$(heavy_queue_ahead "${dir}" "${ticket}")"; then
      if [ $(( waited - said )) -ge 60 ]; then
        say "waiting for the heavy-job slot in line — ${ahead%% *} waiting before '${label}', the first: ${ahead#* } — held by: $(cat "${dir}/heavy.holder" 2>/dev/null || echo '?')" >&2
        said="${waited}"
      fi
    elif flock -n "${fd}"; then
      heavy_first_waits "${dir}" "${need}" || break
      flock -u "${fd}"                         # …a follow cycle waits for the slot: it goes first (heavy_first_begin)
      if [ $(( waited - said )) -ge 60 ]; then
        say "waiting: a follow cycle is first in line for the heavy-job slot — $(cut -d' ' -f3- "${dir}/heavy.first" 2>/dev/null)" >&2
        said="${waited}"
      fi
    elif [ "${3:-}" = recreate ] && holder="$(cat "${dir}/heavy.holder" 2>/dev/null)" \
         && [ "${holder#gates:}" != "${holder}" ]; then
      # A RECREATE never queues behind a GATE run's hold (DGO-3146): since 29cf2f501 a gate run holds the slot for its
      # whole 37–90 min, to keep builds off its box, and a seconds-long `up -d` of one container waited 17 min behind it
      # (2026-12-10). It is admitted without the slot; its memory floor is checked below, as always.
      say "a gate run holds the heavy-job slot; '${label}' is a recreate and does not wait for it" >&2
      slot=0; break
    elif [ $(( waited - said )) -ge 60 ]; then
      say "waiting for the heavy-job slot (one at a time on this engine) — held by: $(cat "${dir}/heavy.holder" 2>/dev/null || echo '?')" >&2
      said="${waited}"
    fi
    if [ "${waited}" -ge "${limit}" ]; then
      [ "${queue}" = 0 ] || heavy_queue_leave "${ticket}"
      [ -z "${ahead}" ] \
        || die "the heavy-job slot was still waited for in line after ${limit}s — ${ahead%% *} waiting before '${label}', the first: ${ahead#* } — held by: $(cat "${dir}/heavy.holder" 2>/dev/null || echo '?')"
      heavy_first_waits "${dir}" "${need}" \
        && die "the heavy-job slot went to a follow cycle first in line, still waited for after ${limit}s — $(cut -d' ' -f3- "${dir}/heavy.first" 2>/dev/null)"
      die "the heavy-job slot is still busy after ${limit}s — held by: $(cat "${dir}/heavy.holder" 2>/dev/null || echo '?')"
    fi
    if [ "${queue}" = 1 ]; then              # a place in line from the first wait, beaten at every look
      if [ -z "${ticket}" ]; then
        # a recreate is seconds of work on an image already built: it goes before the builds that came within the last
        # two hours. The HP, 2026-12-30: Azaria's new image was ready at 23:44, and its swap stood behind two builds
        ticket="$(HEAVY_QUEUE_AHEAD_S="${HEAVY_QUEUE_AHEAD_S:-$([ "${3:-}" != recreate ] || echo 7200)}" \
                  heavy_queue_join "${dir}" "${self}" "${label}")" || ticket=""
        # no place can be kept here (a directory it cannot write): out of the line, waiting as before there was one —
        # never deferring to every ticket, those that came after it too
        [ -n "${ticket}" ] || { queue=0; inline=0; }
      else heavy_queue_beat "${ticket}" "${self}" "${label}" || true; fi
    fi
    sleep "${poll}"; waited=$(( waited + poll ))
  done
  [ "${queue}" = 0 ] || heavy_queue_leave "${ticket}"
  while avail="$(awk '/MemAvailable/{print int($2/1024)}' /proc/meminfo 2>/dev/null)"; [ -n "${avail}" ] && [ "${avail}" -lt "${need}" ]; do
    if [ $(( waited - said )) -ge 60 ]; then
      say "waiting for memory before '${label}': ${avail} MB available, ${need} MB wanted" >&2
      said="${waited}"
    fi
    if [ "${waited}" -ge "${limit}" ]; then say "starting '${label}' with ${avail} MB available (waited ${limit}s)" >&2; break; fi
    sleep 10; waited=$(( waited + 10 ))
  done
  # The one readiness rule (scripts/ops/heavy-ready.sh, DGO-1797) is ASKED what it would hold this job for — the
  # desk, the heat, a fresh boot — and what it says is said. WARN ONLY (stage 2 of 3): nothing waits on it yet,
  # so each caller's answers are seen before the rule enforces (AGENTS rule 8). `need` is already an absolute
  # floor (no reserve on top); a job admitted here is not «small» unless its caller says so (DGO_HEAVY_CPUS).
  local would=""
  if [ -r "${_LIB_DIR:-}/ops/heavy-ready.sh" ]; then
    would="$( . "${_LIB_DIR}/ops/heavy-ready.sh" 2>/dev/null \
              && HEAVY_RESERVE_MB=0 heavy_ready_why "${need}" "${DGO_HEAVY_CPUS:-2}" 2>/dev/null )" || would=""
  fi
  [ -z "${would}" ] || say "'${label}' would wait under the readiness rule (warn only — it starts now): ${would}" >&2 || true
  heavy_would_note "${dir}" "${label}" "${would}"
  # Admitted BESIDE a gate run's hold (slot=0, above): the slot is still the gate run's, so its holder line and the
  # held mark stay its own. A second recreate still reads «gates:», and a build later in this shell still waits.
  if [ "${slot}" = 0 ]; then exec {fd}>&-; return 0; fi
  printf '%s | pid %s on %s | since %s\n' "${label}" "${BASHPID:-$$}" "$(hostname 2>/dev/null)" "$(date -u '+%F %T UTC')" > "${dir}/heavy.holder" 2>/dev/null || true
  # DGO_HEAVY_PID: the process that ADMITTED — the only one whose heavy_release may unlock (below)
  export DGO_HEAVY_HELD=1 DGO_HEAVY_FD="${fd}" DGO_HEAVY_PID="${BASHPID:-$$}"
  heavy_full_speed "${BASHPID:-$$}"
}

# heavy_full_speed <pid> — who holds the one slot does not run behind the rest of its container: everybody waits for it.
# The HP, 2026-12-30: a script started `nice dgo update security`; its compose, at nice 19 beside twenty sessions, got 7 s
# of processor in 48 minutes, all of them with the slot held. (apps/claude-code/adapter/low.sh leaves such a command at
# its place, but sees only the command it is handed, not what a script starts.) A nice is lowered by root alone, so the
# engine does it, for this shell and what it starts from here. Outside a container, or refused: it runs as it was.
# `|| true` on both: nothing found is a pipe that fails, and under dgo's `set -euo pipefail` it ended the run without a
# word. dgo-follow.service runs at Nice=10 on the host itself, so every office's own update died here (DGO-4866).
heavy_full_speed() {
  local n id
  n="$(ps -o ni= -p "$1" 2>/dev/null | tr -d ' ')" || true
  case "${n}" in '' | 0 | *[!0-9]*) return 0 ;; esac
  id="$(grep -oE '/containers/[0-9a-f]{64}/' /proc/self/mountinfo 2>/dev/null | head -1 | cut -d/ -f3)" || true
  [ -n "${id}" ] || return 0
  timeout 60 docker exec --privileged -u 0 "${id}" renice -n 0 -p "$1" >/dev/null 2>&1 </dev/null || true
}

# ── A FOLLOW CYCLE GOES FIRST (DGO-1887) ────────────────────────────────────────────────────────────
# The HP on 2026-11-27: most of its follow cycles that day gave their turn away because a heavy job held the slot. The
# agents' builds (`dgo run`, `compose up`) took it one after another; every waiter polls `flock -n` and whoever polls
# first after a release wins; the follow lost each release, skipped after DGO_FOLLOW_SLOT_WAIT, and the office stayed
# behind its line (49 commits at 20:0xZ, while vps1 and the Dell were current). So a cycle that finds the slot busy SAYS
# it waits — data/.locks/heavy.first, «<beat> <start> <label>», rewritten every 5 s by a beat of its own while the cycle
# lives — and another BUILD that finds the slot free while it is said gives the slot back and waits on.
#   * a smaller job (a recreate, a restore: a floor under a build's) is never held — a heal must not wait for a take;
#   * the cycle's own jobs never are (heavy_first_begin exports DGO_HEAVY_FIRST);
#   * a word nobody rewrote for HEAVY_FIRST_FRESH_S, or older than HEAVY_FIRST_MAX_S, is nobody's: the follow runs in a
#     container of its own and the agents in others, so a pid proves nothing here — the beat does.
HEAVY_FIRST_FRESH_S="${HEAVY_FIRST_FRESH_S:-30}"
HEAVY_FIRST_MAX_S="${HEAVY_FIRST_MAX_S:-7200}"

heavy_first_begin() {   # <label> — a follow cycle waits for the slot: it is first in line until heavy_first_end
  local f="${REPO_ROOT}/data/.locks/heavy.first" start parent="${BASHPID:-$$}"
  [ -z "${_HEAVY_FIRST_BEAT:-}" ] || return 0
  mkdir -p "${REPO_ROOT}/data/.locks" 2>/dev/null || return 0
  start="$(date +%s)"
  export DGO_HEAVY_FIRST=1
  # The beat lives only while the cycle does: a cycle killed past its EXIT trap (kill -9) leaves no beat behind to
  # hold every build back — it stops within 5 s and its word goes stale. It keeps none of the cycle's output open,
  # so a caller reading that output to its end is never held either (the second reader, DGO-1887). Its sleep is waited
  # for, not run in the foreground: bash runs a trap only once a foreground child ends, so heavy_first_end's kill +
  # wait sat out the rest of every `sleep 5` — every cycle up to 5 s longer, the take's suite past G72's 900 s.
  ( z=""; trap 'kill "${z}" 2>/dev/null; exit 0' TERM
    while kill -0 "${parent}" 2>/dev/null; do
      printf '%s %s %s\n' "$(date +%s)" "${start}" "$1" > "${f}" 2>/dev/null; sleep 5 & z=$!; wait "${z}"
    done ) </dev/null >/dev/null 2>&1 &
  _HEAVY_FIRST_BEAT=$!
}

heavy_first_end() {     # the cycle is over: its beat stops and its word goes
  [ -n "${_HEAVY_FIRST_BEAT:-}" ] || return 0
  kill "${_HEAVY_FIRST_BEAT}" 2>/dev/null; wait "${_HEAVY_FIRST_BEAT}" 2>/dev/null
  _HEAVY_FIRST_BEAT=""
  rm -f "${REPO_ROOT}/data/.locks/heavy.first" 2>/dev/null
  return 0
}

heavy_held_back() {     # <need MB> — may THIS job be held back for one that goes first (heavy.first, the line)? Not the
  # follow cycle's own jobs, and not a job smaller than a build: a heal must not wait for a take
  [ "${DGO_HEAVY_FIRST:-}" = 1 ] && return 1
  [ "${1:-0}" -ge "${DGO_HEAVY_MIN_MB:-1200}" ] 2>/dev/null
}

heavy_first_waits() {   # <locks dir> <need MB> — must THIS job, finding the slot free, let a waiting follow go first?
  local f="$1/heavy.first" beat start label now
  heavy_held_back "${2:-0}" || return 1
  [ -f "${f}" ] || return 1
  read -r beat start label < "${f}" 2>/dev/null || return 1
  case "${beat}${start}" in ''|*[!0-9]*) return 1 ;; esac
  now="$(date +%s)"
  [ $(( now - beat )) -le "${HEAVY_FIRST_FRESH_S}" ] && [ $(( now - start )) -le "${HEAVY_FIRST_MAX_S}" ]
}

# heavy_would_note <locks dir> <label> <would> — ONE line per admission in data/.locks/heavy.would: when, which job,
# and what the readiness rule would have held it for («-» when nothing). Stage 3 (the rule enforcing) is decided from
# a week of these lines, never from memory (AGENTS rule 8): the warning above goes to a terminal and is gone.
# Bounded: past 4000 lines the newest 2000 stay — rewritten IN PLACE (every writer holds the slot), so the file keeps
# its owner and mode whoever trims (a root container's `mv` once took it from the office's user, whose lines then
# stopped), needs no temporary file on a full disk, and works in a read-only directory. Made world-writable when
# missing, for the same reason; a regular file only (a FIFO would hang the admission). A line that cannot be written
# is not a reason to stop the job.
heavy_would_note() {
  local f="$1/heavy.would" n keep
  [ ! -e "${f}" ] || [ -f "${f}" ] || return 0
  [ -e "${f}" ] || ( umask 000; : >> "${f}" ) 2>/dev/null || true
  { printf '%s\t%s\t%s\n' "$(date -u '+%FT%TZ')" "$(printf '%s' "$2" | tr '\t\n' '  ' | head -c 120)" \
      "$(printf '%s' "${3:--}" | tr '\t\n' '  ' | head -c 300)" >> "${f}"; } 2>/dev/null || return 0
  n="$(wc -l < "${f}" 2>/dev/null)" || return 0
  [ "${n:-0}" -le 4000 ] || { keep="$(tail -n 2000 "${f}")" && [ -n "${keep}" ] && printf '%s\n' "${keep}" > "${f}"; } \
    2>/dev/null || true
  return 0
}

# heavy_detach — call this at the TOP of any child that will outlive its heavy job (a watchdog, a
# reaper, a `( sleep … ) &`): it closes this job's inherited slot fd, so the child cannot hold the
# slot after the job is gone.
#
# WHY IT EXISTS. flock(2) locks belong to the OPEN FILE DESCRIPTION, not to a process: bash does not
# set close-on-exec on `exec {fd}>>` (measured 2026-10-09: a lock taken in a shell, whose only child
# is `sleep 25`, is STILL held one second after that shell exits), so every child inherits the slot
# and the last one to die releases it. run_capture.sh's shard watchdogs are `( sleep 900; … ) &` —
# they outlive the capture on purpose, so a finished `dgo ui-map` kept the slot for up to 15 more
# minutes and the NEXT heavy job (a second profile, a build) sat in "waiting for the heavy-job slot —
# held by: ui-map --profile desktop | pid …" naming a process that no longer existed. Measured on
# both offices the same afternoon: on srv000001 `flock -n data/.locks/heavy` answered busy with only
# `sleep 900` (ppid 1) holding the fd, and `kill` of that stray sleep freed the slot and let the
# queued capture start. The rule this encodes: a child that outlives the job must not inherit its
# slot — and the job that spawns it says so, here, rather than the waiter guessing.
heavy_detach() {
  [ -n "${DGO_HEAVY_FD:-}" ] || return 0
  # The braces matter: a bare `exec … 2>/dev/null` applies EVERY redirection to this shell for good,
  # so the caller's stderr went to /dev/null with the fd — harmless in a watchdog child, but
  # heavy_release runs this in `dgo run` itself, which then failed hooks without a reason (DGO-1024).
  { exec {DGO_HEAVY_FD}>&-; } 2>/dev/null || true
}

# heavy_release — give the slot back EARLY: the job's heavy part is over, and what it waits on next
# is work ANOTHER process does under the same slot. `dgo run` → `ensure_converged` asks app-management
# to converge, and its pushes restart n8n through `dcx` → heavy_admit, in the control plane's own
# container (it mounts the checkout, so the same lock) — never a child of this run, so nothing is
# inherited. The run held the slot while it waited, the push waited on the run: 20 minutes, a timeout,
# and n8n at 0 of 4 workflows when `dgo run` said it was done (DGO-1024, the cloud proof of 5f5b995b).
# A heavy step this job takes afterwards admits again, like any other job.
#
# UNLOCKED, not only closed. The lock belongs to the open file description, and every child this job
# started under the slot holds a duplicate of it: closing the job's own copy left the slot held for
# ~2 minutes after the POST opened (the cloud proof of 2be2e327). An explicit unlock through ANY
# duplicate releases it for all of them (flock(2)) — which is also why heavy_detach, run by a child
# while its job goes on, only closes.
#
# And for the same reason only the job that ADMITTED releases. A nested caller — `dgo baseline` runs
# `dgo run` under its own slot — inherits the descriptor, and its unlock freed the PARENT's slot, so
# every heavy step the baseline took afterwards ran unguarded beside other jobs (the second reader of
# DGO-1024). A nested job's slot is its parent's: its release changes nothing, and it stays covered —
# a nested run that gave up its pass-through waited on its own parent at its next build. `exec` keeps
# the pid, so dgo's re-exec of itself still releases.
heavy_release() {
  [ -n "${DGO_HEAVY_FD:-}" ] || return 0
  [ "${DGO_HEAVY_PID:-}" = "${BASHPID:-$$}" ] || return 0
  { flock -u "${DGO_HEAVY_FD}"; } 2>/dev/null || true
  heavy_detach
  unset DGO_HEAVY_HELD DGO_HEAVY_FD DGO_HEAVY_PID
}

# heavy_slot_status — "free", or the holder line of the job that holds the slot RIGHT NOW.
# Never read data/.locks/heavy.holder on its own: it is written on admission and not cleared when
# the job exits (the lock is released by the kernel when the process dies, crashes included —
# nothing runs afterwards to erase a note). 2026-10-01 02:00–02:26 two watchers read the file,
# reported "the dgo-extend build still holds the lock" for half an hour, and held every lane back
# for a job that had finished at 02:00. Only the flock is truth; this is the one reader to use.
heavy_slot_status() {
  local f="${REPO_ROOT}/data/.locks/heavy"
  [ -e "${f}" ] || { echo free; return 0; }
  if flock -n "${f}" true 2>/dev/null; then echo free
  else cat "${REPO_ROOT}/data/.locks/heavy.holder" 2>/dev/null || echo "held (holder unknown)"; fi
}

# ── THE DISK FLOOR: no heavy job starts on a disk that is nearly full (DGO-1393) ─────────────────
# Measured 2026-11-05 on the HP: its Windows drive C: at 100% (3.2 GB free of 476 GB), and every build, image pull
# and recording of five parallel sessions stopped there. On 2026-10-15 the same drive at 2.3 GB free had the WSL VM
# stopped from outside, the whole office down for three hours (DGO-625): WSL's ext4.vhdx lives on that drive and
# grows into it, and builds are what make it grow. Nothing looked before starting one — and inside the VM the
# engine's ext4 reads 865 GB free while the drive that holds it is full.
#
# on_wsl — 0 under WSL: the kernel's release names Microsoft, inside a container of the WSL engine too (the kernel is the
# VM's). DGO_OSRELEASE_TEST stands in for the release, set even when empty (the tests, which may themselves run on WSL).
on_wsl() {
  if [ -n "${DGO_OSRELEASE_TEST+x}" ]; then grep -qi microsoft <<<"${DGO_OSRELEASE_TEST}"; return; fi
  grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null
}

# disk_free_gb — the free GiB of the emptier of the two filesystems a heavy job writes into: the checkout's
# (ci-artifacts, recordings, data/) and the engine's (images, layers, the build cache). Under WSL the checkout's is
# the Windows drive itself (/mnt/c), so it is the number that tells the truth there. Empty when neither reads.
disk_free_gb() {
  local root="" a="" b=""
  a="$(df -Pk "${REPO_ROOT}" 2>/dev/null | awk 'NR == 2 {print int($4 / 1048576)}')"
  root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)" || root=""
  # In a container the engine's directory is not there, and the container's own root is a layer on its filesystem.
  # On the Mac host neither is the guest's disk: that one is read inside the guest (machine).
  if [ -n "${root}" ] && [ -d "${root}" ]; then b="$(df -Pk "${root}" 2>/dev/null | awk 'NR == 2 {print int($4 / 1048576)}')"
  elif [ -f /.dockerenv ]; then b="$(df -Pk / 2>/dev/null | awk 'NR == 2 {print int($4 / 1048576)}')"; fi
  # …and under WSL, the Windows drive the distro's own disk is a FILE on (ext4.vhdx): once the office's folder lives on
  # that disk (`dgo home move`, DGO-2019) nothing above reads C:, while every byte written still grows C:
  # (`--engine`: without that drive — build_in_turn's stop; the drive is disk_admit's to ask about)
  if [ "${1:-}" != --engine ] && [ -d /mnt/c ] && on_wsl; then
    local c; c="$(df -Pk /mnt/c 2>/dev/null | awk 'NR == 2 {print int($4 / 1048576)}')"
    if [ -n "${c}" ]; then
      if [ -z "${a}" ] || [ "${c}" -lt "${a}" ]; then a="${c}"; fi
    fi
  fi
  if [ -n "${a}" ] && [ -n "${b}" ]; then [ "${a}" -le "${b}" ] && echo "${a}" || echo "${b}"; else echo "${a}${b}"; fi
}

# wsl_volume — under WSL, the Windows drive the distro's own disk is a file on (its ext4.vhdx, which grows into that
# drive and gives back only what is trimmed): "<letter> <free bytes> <total bytes> <sparse: 1, 0 or ?>", or nothing (not
# WSL, or it cannot be read). The engine's ext4 inside cannot see it fill — on the HP, 2026-12-05, ext4 read 836–896 GB
# free while C: sat at 97 %, 16.7 GB free (DGO-2318) — and a container (the follow's cycle, an agent's session) mounts no
# Windows drive at all. So the drive is read where it is mounted here (/mnt/<letter>, the distro's own shell), else from
# data/power/host.json, which the Windows side writes every 5 minutes (platform-disk-facts.ps1, through the keepalive's
# health check) and which counts while at most 15 minutes old. The letter is the one the .vhdx's path names there (C:
# when unknown); host.json measures C: only.
wsl_volume() {
  on_wsl || return 0
  local facts letter sparse free total m f t
  # the Windows side's facts: the .vhdx's drive, whether it is sparse, and C:'s free and total bytes while fresh
  facts="$(python3 -c 'import json, re, sys, time
try:
    d = json.load(open(sys.argv[1], encoding="utf-8-sig"))
except Exception:
    d = {}
d = d if isinstance(d, dict) else {}
m = re.match(r"(?:\\\\\?\\)?([A-Za-z]):", str(d.get("vhdx_path") or ""))
s, t = d.get("vhdx_sparse"), d.get("updated_at")
c = [d.get("c_free"), d.get("c_total")] if type(t) in (int, float) and abs(time.time() - t) <= 900 else []
c = [str(int(x)) for x in c if type(x) in (int, float) and x >= 0]
print(m.group(1).upper() if m else "C", "1" if s is True else "0" if s is False else "?", *c)' \
    "${REPO_ROOT}/data/power/host.json" 2>/dev/null)" || facts=""
  read -r letter sparse free total <<<"${facts}"
  letter="${letter:-C}"; sparse="${sparse:-?}"
  [ "${letter}" = C ] || { free=""; total=""; }   # host.json's figures are C:'s
  # the drive itself, where it is mounted here: df must name that very mount (a bare folder of that name is not it)
  m="/mnt/$(printf '%s' "${letter}" | tr 'A-Z' 'a-z')"
  read -r f t <<<"$(df -Pk "${m}" 2>/dev/null | awk -v m="${m}" 'NR == 2 && $NF == m {printf "%.0f %.0f\n", $4 * 1024, $2 * 1024}')"
  [ -n "${t}" ] && { free="${f}"; total="${t}"; }
  [ -n "${free}" ] && [ -n "${total}" ] && [ "${total}" -gt 0 ] || return 0
  printf '%s %s %s %s\n' "${letter}" "${free}" "${total}" "${sparse}"
}

# wsl_volume_gib <wsl_volume's line> — that drive's free GiB; nothing when there is no drive
wsl_volume_gib() {
  local l f t; read -r l f t _ <<<"$1"
  [ -z "${t}" ] || echo $(( f / 1073741824 ))
}

# wsl_volume_said <wsl_volume's line> <floor GiB> — the drive in a sentence: its letter, free GiB and use, the floor
wsl_volume_said() {
  local l f t g; read -r l f t _ <<<"$1"; g=$(( f / 1073741824 ))
  printf "%s: %s GiB free (%s %% used) — the Windows drive that holds this distro's disk (ext4.vhdx), %s the floor of %s GiB" \
    "${l}" "${g}" "$(( ((t - f) * 100 + t / 2) / t ))" "$( [ "${g}" -lt "$2" ] && echo under || echo above)" "$2"
}

# wsl_volume_frees <wsl_volume's line> — what gives that drive its space back
wsl_volume_frees() {
  local l s; read -r l _ _ s <<<"$1"
  if [ "${s}" = 1 ]; then
    printf "the .vhdx is sparse, so what is deleted inside comes back to %s: once trimmed (scripts/windows/platform-disk-trim.ps1) — free %s: itself, or what the office holds (\`./%s machine storage\`)" \
      "${l}" "${l}" "$(cli_name)"
  else
    printf "make the .vhdx sparse%s, so that what is deleted inside comes back to %s: — sparseVhd=true under [experimental] in %s, and \`wsl --manage %s --set-sparse true\` while WSL is shut down — and free %s: itself (\`./%s machine storage\`)" \
      "$( [ "${s}" = 0 ] || echo ' if it is not yet')" "${l}" '%UserProfile%\.wslconfig' "${WSL_DISTRO_NAME:-Ubuntu}" "${l}" "$(cli_name)"
  fi
}

# folder_on_drvfs — the DGO folder's filesystem when it is the Windows drive under WSL (drvfs, 9p underneath: `stat -f`
# says v9fs — measured on the HP's C:\ folder, 2026-12-03), else nothing. Reads there fail in bursts under load — git,
# binds, the office's own files (DGO-1999; the HP until it moved, 2026-12-03) — and `dgo.cmd home move` is the one way
# off it (DGO-2019). `dgo run` says so on every run (DGO-2778). DGO_FOLDER_FS_TEST stands in for the filesystem, set
# even when empty (scripts/test_folder_on_drvfs.py).
folder_on_drvfs() {
  local k="${DGO_FOLDER_FS_TEST-}"
  if [ -z "${DGO_FOLDER_FS_TEST+x}" ]; then
    grep -qi microsoft /proc/sys/kernel/osrelease 2>/dev/null || return 0
    k="$(stat -f -c %T "${REPO_ROOT}" 2>/dev/null)" || return 0
  fi
  case "${k}" in 9p|v9fs|drvfs|virtiofs) printf '%s\n' "${k}" ;; esac   # virtiofs: WSL's other way to mount C:
  return 0
}

# disk_reclaim [--cache] — give back what can always be built or pulled again, and nothing else: dangling images (a
# rebuild leaves the image it replaced untagged) and, with --cache, the build cache above DGO_BUILD_CACHE_GB (default
# 10) — only when the disk is short: a cache emptied after every build stops being a cache (scripts/dc prunes it
# weekly). Never a volume, a tagged image (a `:previous` is somebody's rollback) or a container. Says what came back.
disk_reclaim() {
  local before after keep="${DGO_BUILD_CACHE_GB:-$(read_env_value DGO_BUILD_CACHE_GB)}"
  case "${keep}" in ''|*[!0-9]*) keep=10 ;; esac
  before="$(disk_free_gb)"
  docker image prune -f >/dev/null 2>&1 || true
  # --keep-storage is Docker 28's word for the cap (the office's engine is 28.x, running-the-stack.md); an engine that
  # refuses it still prunes what is dangling
  if [ "${1:-}" = --cache ]; then
    docker builder prune -f --keep-storage "${keep}GB" >/dev/null 2>&1 || docker builder prune -f >/dev/null 2>&1 || true
  fi
  after="$(disk_free_gb)"
  [ -n "${before}" ] && [ -n "${after}" ] \
    && say "reclaimed $(( after - before )) GiB (dangling images$( [ "${1:-}" = --cache ] && echo ", build cache above ${keep} GB")) — ${after} GiB free" >&2
  return 0
}

# disk_floor_gb — the free GiB a heavy job needs: DGO_DISK_MIN_GB from the environment or .env; else 20 under WSL —
# the Windows drive holds the growing .vhdx whether the checkout is on it (/mnt/<drive>/…) or on the distro's own disk
# after `dgo home move` (DGO-2019), 20 GB is the rule since DGO-625 and the floor platform-keepalive.ps1's health check
# calls unhealthy — and 5 anywhere else (vps1 builds with 10 GB free of 99; a build needs a few GB, and none should
# start with less).
disk_floor_gb() {
  local floor="${DGO_DISK_MIN_GB:-$(read_env_value DGO_DISK_MIN_GB)}"
  case "${floor}" in
    ''|*[!0-9]*)
      floor=5
      case "${REPO_ROOT}" in /mnt/[a-z]/*) floor=20 ;; esac
      on_wsl && floor=20 ;;
  esac
  echo "${floor}"
}

# wsl_danger_gb — the free GiB on the Windows drive under which no heavy job starts, whoever asks: DGO_DISK_WSL_DANGER_GB
# from the environment or .env, else 8. Below the ordinary floor (disk_floor_gb), which only warns there (DGO-4814).
wsl_danger_gb() {
  local d="${DGO_DISK_WSL_DANGER_GB:-$(read_env_value DGO_DISK_WSL_DANGER_GB)}"
  case "${d}" in ''|*[!0-9]*) d=8 ;; esac
  echo "${d}"
}

# disk_prune <label> — every enabled app's hooks/make-room, for a heavy job still under its floor once disk_reclaim gave
# back what it could: the declared cleanup goes before anything waits, warns or is refused, and no session waits for
# room or asks for it (DGO-3625, msg 5676). What an app gives back is its own knowledge (G31): today the machine app's
# prune.py --apply (DGO-2874, the owner's standing yes) — every image no container uses but each app's newest rollback
# tag, the stopped containers nobody starts again, the build cache. The hooks run inside a hold of the heavy-work slot:
# the job's own (heavy_admit exported DGO_HEAVY_HELD and DGO_HEAVY_PID), or one taken now for the cleanup alone and never
# waited for — the follow asks before its take holds the slot, and a cleanup never runs beside another job's build
# (the second reader). The label goes as DGO_DISK_LABEL; a hook that made room writes its id into $DGO_ROOM_MADE.
# At most once in DGO_MAKE_ROOM_EVERY_S (1800): the machine app's takes the whole build cache, and one before every
# build of a day under the floor would make each build cold — the dangling images and the cache above its cap still go
# back every time (disk_reclaim). Everything said on stderr, as the rest of disk_admit. 0: an app made room; 1: none.
disk_prune() {
  local label="${1:-heavy job}" stamp="${REPO_ROOT}/data/.locks/make-room.stamp" every="${DGO_MAKE_ROOM_EVERY_S:-1800}"
  local at made now; now="$(date +%s)"
  at="$(cat "${stamp}" 2>/dev/null)"; case "${at}" in ''|*[!0-9]*) at=0 ;; esac
  [ "${at}" -le "${now}" ] || at=0         # a stamp from the future (a clock that jumped back) holds nothing back
  if [ $(( now - at )) -lt "${every}" ]; then
    say "${cy}room was made $(( (now - at) / 60 )) min ago (hooks/make-room) — not again before '${label}': once in ${every} s, DGO_MAKE_ROOM_EVERY_S (DGO-3625)${c0}" >&2
    return 1
  fi
  made="$(mktemp)" || return 1
  # DGO_DISK_ADMITTED: a hook that builds is never admitted (and pruned for) again inside this one (the reader)
  ( export DGO_DISK_LABEL="${label}" DGO_ROOM_MADE="${made}" DGO_DISK_ADMITTED=1
    if [ "${DGO_HEAVY_HELD:-}" != 1 ] && [ "${DGO_HEAVY:-on}" != off ] && command -v flock >/dev/null 2>&1; then
      held="$(heavy_slot_status)"
      [ "${held}" = free ] || { say "${cy}no room is made before '${label}': another job holds the heavy-work slot (${held}), and a cleanup never runs beside its build (DGO-3625)${c0}"; exit 0; }
      DGO_HEAVY_WAIT=0 heavy_admit "make room before '${label}'" 0 2>/dev/null || exit 0
    fi
    run_app_hooks make-room || true    # a hook that failed is said by run_app_hooks; the job goes on
    [ "${APP_HOOKS_RUN:-0}" -gt 0 ] \
      || say "${cy}no app on this office makes room before '${label}' (hooks/make-room) — it goes on without it (DGO-3625)${c0}"
  ) >&2
  # the stamp is written beside and renamed over, open to all: one a root process made (0644) is never «Permission
  # denied» to the office's own user, which then pruned before every build (measured live, 2026-12-18 01:12Z)
  if [ -s "${made}" ]; then
    rm -f "${made}"
    { printf '%s\n' "${now}" > "${stamp}.$$" && chmod 666 "${stamp}.$$" && mv -f "${stamp}.$$" "${stamp}"; } 2>/dev/null \
      || rm -f "${stamp}.$$" 2>/dev/null
    return 0
  fi
  rm -f "${made}"; return 1
}

# disk_admit <label> — before a heavy job: when the disk is under its floor (disk_floor_gb), the rebuildable is given
# back first (disk_reclaim --cache), and when that is not enough the declared cleanup runs (disk_prune, DGO-3625) —
# everything safe goes before anything waits, warns or refuses; still under it, the job is REFUSED (1, said) on an
# office that declares DGO_DISK_ENFORCE=1 — a build on a full disk fails half-way at best, and under WSL stops the
# whole office — and on
# any other it starts with a warning. Warn first, then refuse (AGENTS.md, «tightening a contract»): `dgo run` is
# what every office, installer and phone guest boots with, and an office already under its floor would otherwise roll
# back the very take that brings this. Once per job: a nested heavy step (dgo baseline → dgo run → its builds)
# passes on DGO_DISK_ADMITTED, as on DGO_HEAVY_HELD — a check that refused in the middle of a run would leave half
# an office. DGO_DISK_MIN_GB=0 turns it off for one command; a disk that cannot be read admits (the check is not the job).
# Under WSL the Windows drive that holds the distro's disk (wsl_volume) is held to the same floor — see below.
disk_admit() {
  [ "${DGO_DISK_ADMITTED:-}" = 1 ] && return 0
  local label="${1:-heavy job}" floor free vol dg given=0 pruned=0 was danger
  floor="$(disk_floor_gb)"
  [ "${floor}" -gt 0 ] || return 0
  free="$(disk_free_gb)"
  if [ -n "${free}" ] && [ "${free}" -lt "${floor}" ]; then
    say "${cy}only ${free} GiB free before '${label}' (the floor is ${floor} GiB) — giving back dangling images and build cache first${c0}" >&2
    disk_reclaim --cache; given=1
    free="$(disk_free_gb)"
  fi
  if [ -n "${free}" ] && [ "${free}" -lt "${floor}" ]; then
    was="${free}"; pruned=1
    if disk_prune "${label}"; then
      free="$(disk_free_gb)"
      [ -z "${free}" ] || say "free space before '${label}': ${was} → ${free} GiB after the declared cleanup (the floor is ${floor} GiB)" >&2
    fi
  fi
  if [ -n "${free}" ] && [ "${free}" -lt "${floor}" ]; then
    if [ "${DGO_DISK_ENFORCE:-$(read_env_value DGO_DISK_ENFORCE)}" = 1 ]; then
      say "${cr}'${label}' is not started: ${free} GiB free, under the floor of ${floor} GiB (DGO_DISK_MIN_GB; this office declares DGO_DISK_ENFORCE=1). What holds the space: \`./$(cli_name) machine storage\`; under WSL the distro's sparse .vhdx gives back what it trims (scripts/windows/platform-disk-trim.ps1). To run it anyway: DGO_DISK_MIN_GB=0 ./$(cli_name) … (DGO-1393).${c0}" >&2
      return 1
    fi
    say "${cy}'${label}' starts with only ${free} GiB free, under the floor of ${floor} GiB: free space (\`./$(cli_name) machine storage\`) — an office that declares DGO_DISK_ENFORCE=1 refuses it (DGO-1393).${c0}" >&2
  fi
  # …and under WSL, the Windows drive the distro's disk is a file on (wsl_volume), where disk_free_gb did not read it: a
  # container mounts no Windows drive, so the follow's cycle read the ext4's 896 GB free and would have admitted a take
  # while C: sat at 97 % (DGO-2318). For every caller the rebuildable is given back first, then the declared cleanup
  # runs (DGO-3625: every build on the HP started under the floor on 2026-12-17, and none gave anything back); still
  # under it, refused where the caller declares DGO_DISK_WSL_ENFORCE=1 (the follow's take), said and started everywhere
  # else — stage one of tightening it (AGENTS.md rule 8): every build in the HP's containers would otherwise be refused
  # at once. Deleted inside, it comes back to the drive (the .vhdx is sparse); host.json may say so up to 5 minutes later.
  vol="$(wsl_volume)"; dg="$(wsl_volume_gib "${vol}")"
  if [ -n "${dg}" ] && [ "${dg}" -lt "${floor}" ] && { [ -z "${free}" ] || [ "${dg}" -lt "${free}" ]; }; then
    if [ "${given}" = 0 ]; then
      say "${cy}$(wsl_volume_said "${vol}" "${floor}") — giving back dangling images and build cache before '${label}'${c0}" >&2
      disk_reclaim --cache; given=1; vol="$(wsl_volume)"; dg="$(wsl_volume_gib "${vol}")"
    fi
    if [ -n "${dg}" ] && [ "${dg}" -lt "${floor}" ] && [ "${pruned}" = 0 ]; then
      was="${dg}"; pruned=1
      if disk_prune "${label}"; then
        vol="$(wsl_volume)"; dg="$(wsl_volume_gib "${vol}")"
        [ -z "${dg}" ] || say "${vol%% *}: before '${label}': ${was} → ${dg} GiB free after the declared cleanup, as read now — Windows rewrites data/power/host.json every 5 minutes (the floor is ${floor} GiB)" >&2
      fi
    fi
    if [ -n "${dg}" ] && [ "${dg}" -lt "${floor}" ]; then
      if [ "${DGO_DISK_WSL_ENFORCE:-}" = 1 ]; then
        say "${cr}'${label}' is not started: $(wsl_volume_said "${vol}" "${floor}"). What frees it: $(wsl_volume_frees "${vol}"). To run it anyway: DGO_DISK_MIN_GB=0 ./$(cli_name) … (DGO-2318).${c0}" >&2
        return 1
      fi
      say "${cy}'${label}' starts while $(wsl_volume_said "${vol}" "${floor}"). What frees it: $(wsl_volume_frees "${vol}") — a take of the follow is refused there (DGO-2318).${c0}" >&2
    fi
  fi
  # …and for EVERY caller, the danger floor (DGO-4814): at zero on that drive Windows takes the distro's disk away from
  # the running VM, and the whole office is gone until the computer restarts (the HP, 2026-12-30 10:46, 19 minutes).
  # Its own step, after both blocks: where /mnt/c is mounted disk_free_gb already read that drive, and the one above is
  # passed over. Going back on purpose is let through, as the follow's own rollback is: it leaves a broken version.
  vol="$(wsl_volume)"; dg="$(wsl_volume_gib "${vol}")"; danger="$(wsl_danger_gb)"
  if [ -n "${dg}" ] && [ "${dg}" -lt "${danger}" ] && [ "${DGO_ALLOW_ROLLBACK:-}" != 1 ]; then
    if [ "${given}" = 0 ]; then disk_reclaim --cache; vol="$(wsl_volume)"; dg="$(wsl_volume_gib "${vol}")"; fi
    if [ -n "${dg}" ] && [ "${dg}" -lt "${danger}" ]; then
      say "${cr}'${label}' is not started: only ${dg} GiB free on ${vol%% *}:, under the danger floor of ${danger} GiB (DGO_DISK_WSL_DANGER_GB) — at zero Windows takes this distro's disk away and the whole office stops (DGO-4814). What frees it: $(wsl_volume_frees "${vol}"). Room just made may take 5 minutes to be read. To run it anyway: DGO_DISK_MIN_GB=0 ./$(cli_name) …${c0}" >&2
      return 1
    fi
  fi
  export DGO_DISK_ADMITTED=1
  return 0
}

# run_refused <dgo run's arguments> — a run refused for the disk still lights an office that is only OFF: that builds
# nothing, and after a restart a full drive must not be what keeps the office down (DGO-4814). As in the run itself
# (office_relight, DGO-4533): not on a targeted run, not going back.
run_refused() {
  [ $# -eq 0 ] && [ "${DGO_ALLOW_ROLLBACK:-}" != 1 ] || return 0
  office_relight || true
}

# office_branch_value <KEY> — a key of the office's branch rule as its guard reads it (scripts/claude-hooks/office-branch.py):
# the environment first, else the LAST line of .env that sets it, `export` allowed. A trailing comment, quotes and
# blanks (a tab, a CR) are not part of a branch name or a 1. Not read_env_value: that one takes the first line and
# keeps the blanks before an aligned ` # comment`.
office_branch_value() {
  local v="${!1:-}"
  if [ -z "${v}" ] && [ -f "${REPO_ROOT}/.env" ]; then
    v="$(sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?$1=//p" "${REPO_ROOT}/.env" 2>/dev/null | tail -1)"
  fi
  v="${v%%#*}"
  v=${v//[[:space:]\"\']/}
  printf '%s' "${v}"
}

# office_branch_admit <label> — before a heavy job: the checkout is on the branch this office declares (DGO_BRANCH in
# .env, AGENTS.md rule 6), or the job is said to run from another office's line. scripts/claude-hooks/office-branch.py holds
# the rule for a Claude session's git; Azaria, Copilot and a person at the shell reach `dgo run` without it, and a
# fix landed on whatever branch the checkout happened to be on (S8, S20; DGO-850). Warn first, then refuse (AGENTS.md,
# «tightening a contract»): an office that declares DGO_BRANCH_ENFORCE=1 refuses the job (1, said); every other one
# warns and starts it. An office with no DGO_BRANCH, or a folder that is not its own git checkout (no git, or a
# folder inside some other repository), admits silently. DGO_GIT_OVERRIDE=1 passes, said, as it does at the guard.
# Once per job, as disk_admit: a nested step (the sandbox's re-exec of `dgo run`, `dgo baseline` → `dgo run`)
# passes on DGO_BRANCH_ADMITTED. A detached checkout, as a converge deploys a declared commit or a rebase leaves
# one, is said and never refused.
office_branch_admit() {
  [ "${DGO_BRANCH_ADMITTED:-}" = 1 ] && return 0
  local label="${1:-heavy job}" want top head enforce
  want="$(office_branch_value DGO_BRANCH)"
  [ -n "${want}" ] || return 0
  # this folder's OWN checkout, not a repository it happens to sit inside; asked as whoever runs it (root under
  # WSL included, where git would otherwise call the checkout dubious and say nothing)
  top="$(git -c safe.directory='*' -C "${REPO_ROOT}" rev-parse --show-toplevel 2>/dev/null)" || return 0
  [ "$(cd "${top}" 2>/dev/null && pwd -P)" = "$(cd "${REPO_ROOT}" 2>/dev/null && pwd -P)" ] || return 0
  head="$(git -c safe.directory='*' -C "${REPO_ROOT}" rev-parse --abbrev-ref HEAD 2>/dev/null)" || return 0
  [ -n "${head}" ] && [ "${head}" != "${want}" ] || return 0
  if [ "${head}" = HEAD ]; then
    # detached exactly at the office branch's tip runs that branch's code: nothing to say
    [ "$(git -c safe.directory='*' -C "${REPO_ROOT}" rev-parse -q --verify HEAD 2>/dev/null)" = \
      "$(git -c safe.directory='*' -C "${REPO_ROOT}" rev-parse -q --verify "refs/heads/${want}" 2>/dev/null)" ] && return 0
    head="a detached HEAD ($(git -c safe.directory='*' -C "${REPO_ROOT}" rev-parse --short HEAD 2>/dev/null))"
    say "${cy}'${label}' runs from ${head}, and this office's branch is ${want} (DGO_BRANCH): what runs here is not ${want}'s tip (AGENTS.md rule 6, DGO-850). A detached checkout is said, never refused.${c0}" >&2
    export DGO_BRANCH_ADMITTED=1
    return 0
  fi
  if [ "${DGO_GIT_OVERRIDE:-}" = 1 ]; then
    say "${cy}'${label}' runs from ${head}, not from this office's ${want} — DGO_GIT_OVERRIDE=1 passes it (DGO-850).${c0}" >&2
    export DGO_BRANCH_ADMITTED=1
    return 0
  fi
  enforce="$(office_branch_value DGO_BRANCH_ENFORCE)"
  if [ "${enforce}" = 1 ]; then
    say "${cr}'${label}' is not started: this office runs from ${want} (DGO_BRANCH), and the checkout is on ${head}. A fix made on ${head} is not on ${want}, and the other offices take ${want}'s work (AGENTS.md rule 6). Go back with \`git switch ${want}\`, or run it anyway with DGO_GIT_OVERRIDE=1 ./dgo … and the reason (DGO-850).${c0}" >&2
    return 1
  fi
  say "${cy}'${label}' runs from ${head}, and this office's branch is ${want} (DGO_BRANCH): a fix made here is not on ${want} (AGENTS.md rule 6) — an office that declares DGO_BRANCH_ENFORCE=1 refuses it (DGO-850).${c0}" >&2
  export DGO_BRANCH_ADMITTED=1
  return 0
}

# compose_is_build ARGS… — true when a compose invocation builds images: the `build` subcommand, or
# `up`/`create`/`run` with --build. Global flags before the subcommand (-f, -p …) are skipped.
compose_is_build() {
  local a sub=""
  while [ $# -gt 0 ]; do
    case "$1" in
      -f|--file|-p|--project-name|--profile|--env-file|--project-directory|--ansi|--progress|--parallel) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *) sub="$1"; shift; break ;;
    esac
  done
  [ "${sub}" = build ] && return 0
  case "${sub}" in up|create|run) for a in "$@"; do [ "${a}" = --build ] && return 0; done ;; esac
  return 1
}

# compose_is_recreate ARGS… — true when a compose invocation can create, recreate or restart
# containers: `up`, `create`, `run`, `restart`, with or without --build (a plain `up -d` recreates
# whatever changed). Global flags before the subcommand are skipped like compose_is_build.
#
# WHY (2026-10-01 01:58): three simultaneous recreates — forge, dgo-extend+dgo-net, n8n — from
# three agent lanes pushed the 4-vCPU engine to load 105 and containerd into ttrpc timeouts. A
# recreate is a stop, a create, a start and every healthcheck of the new container at once; the
# previous day's storms were the same thing with builds. So a recreate takes the SAME one
# engine-wide slot as a build (heavy_admit): one at a time, in arrival order, with a visible
# "held by" line while waiting. `stop`, `start`, `ps`, `logs`, `exec`, `config` stay free.
compose_is_recreate() {
  local sub=""
  while [ $# -gt 0 ]; do
    case "$1" in
      -f|--file|-p|--project-name|--profile|--env-file|--project-directory|--ansi|--progress|--parallel) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *) sub="$1"; shift; break ;;
    esac
  done
  case "${sub}" in up|create|run|restart) return 0 ;; esac
  return 1
}

# compose_is_up ARGS… — true when the compose SUBCOMMAND is `up` and it is not a dry run (a global
# `--dry-run` before the subcommand, or one after it). Global flags before the subcommand are skipped like
# compose_is_build. Free text after another subcommand (`exec … "back up the files"`) is never read.
compose_is_up() {
  local a sub=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) return 1 ;;
      -f|--file|-p|--project-name|--profile|--env-file|--project-directory|--ansi|--progress|--parallel) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *) sub="$1"; shift; break ;;
    esac
  done
  [ "${sub}" = up ] || return 1
  for a in "$@"; do [ "${a}" = --dry-run ] && return 1; done
  return 0
}

# compose_is_dry_run ARGS… — true when a compose invocation starts nothing: `--dry-run` before the subcommand (the
# global flag) or among the subcommand's own flags. After `run` and `exec` the scan stops at the first word that is
# not a flag, because what follows is the container's command: `run --rm web ./migrate --dry-run` is a real run
# (DGO-3146's second reader). Unsure means NOT a dry run, so the invocation is admitted like any other.
compose_is_dry_run() {
  local a sub=""
  while [ $# -gt 0 ]; do
    case "$1" in
      --dry-run) return 0 ;;
      -f|--file|-p|--project-name|--profile|--env-file|--project-directory|--ansi|--progress|--parallel) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *) sub="$1"; shift; break ;;
    esac
  done
  for a in "$@"; do
    case "${a}" in
      --dry-run) return 0 ;;
      -*) ;;
      *) case "${sub}" in run|exec) return 1 ;; esac ;;
    esac
  done
  return 1
}

# compose_admit ARGS… — the one admission line every compose entry point uses (dcx, scripts/dc):
# a build takes the slot with the build memory floor, a recreate with the recreate floor
# (DGO_RECREATE_MIN_MB, default 400 MiB), anything else passes. Nested calls pass through on
# DGO_HEAVY_HELD, so `dgo run` (build, then up) holds the slot once for its whole life.
# A build also needs the disk floor (disk_admit, DGO-1393); a recreate writes too little to be refused for it.
compose_admit() {
  compose_is_dry_run "$@" && return 0   # a dry run starts nothing: no slot, no floor (DGO-3146)
  if compose_is_build "$@"; then heavy_admit "compose $*"; disk_admit "compose $*" || return 1
  elif compose_is_recreate "$@"; then heavy_admit "compose $*" "${DGO_RECREATE_MIN_MB:-400}" recreate
  fi
  return 0
}

# ── A DEPLOY NEVER STEPS BACK: the ledger of what this checkout already runs (DGO-1016) ───────────
# On 2026-10-16 vps1's checkout was put at a commit eight days older than the one it was running, and
# every service was rebuilt from it. 418 commits went, among them the price of a conversation in
# Azaria's sessions, which the owner then found gone. Nothing said a word. A commit cannot know what
# ran before it, so the MACHINE keeps one line: the commit of the last `up` from this checkout
# (data/.deploy/deployed, ignored, per machine). A build or a recreate from a HEAD that does not
# CONTAIN that commit would drop work this office already runs. It is refused, and the refusal names
# what would go. Going back on purpose: DGO_ALLOW_ROLLBACK=1 on the same command (the ledger follows).
# A checkout with no ledger (a fresh machine, a CI worktree) is never asked; its first `up` writes it.
# The converge's code step holds the same rule on the machine it converges (apps/dgo-extend, code_script).
DEPLOY_LEDGER="${REPO_ROOT}/data/.deploy/deployed"
deploy_ledger_gate() {
  compose_is_build "$@" || compose_is_recreate "$@" || return 0
  case " $* " in *" --dry-run "*) return 0 ;; esac
  [ -s "${DEPLOY_LEDGER}" ] || return 0
  local was head n
  was="$(head -n1 "${DEPLOY_LEDGER}" 2>/dev/null | cut -d' ' -f1)"
  head="$(git -C "${REPO_ROOT}" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null)" || return 0
  { [ -n "${was}" ] && [ "${was}" != "${head}" ]; } || return 0
  if ! git -C "${REPO_ROOT}" cat-file -e "${was}^{commit}" 2>/dev/null; then
    warn "deploy: the last deployed commit ${was:0:12} is not in this repository; cannot tell whether this build goes back" >&2
    return 0
  fi
  git -C "${REPO_ROOT}" merge-base --is-ancestor "${was}" "${head}" && return 0
  n="$(git -C "${REPO_ROOT}" rev-list --count "${head}..${was}")"
  if [ "${DGO_ALLOW_ROLLBACK:-0}" = 1 ]; then
    warn "deploy: going back on purpose (DGO_ALLOW_ROLLBACK=1): ${n} commit(s) of ${was:0:12} leave this office" >&2
    return 0
  fi
  {
    echo "${cr}deploy: REFUSED${c0} — this checkout (HEAD ${head:0:12}) does not contain ${was:0:12}, the commit this office last ran."
    echo "  ${n} commit(s) that run here now would be dropped by this command:"
    git -C "${REPO_ROOT}" log --date=short --format='    %h %ad %s' -n 15 "${head}..${was}"
    [ "${n}" -gt 15 ] && echo "    … and $(( n - 15 )) more"
    echo "  Move forward to a commit that holds both (merge), or go back on purpose:"
    echo "  DGO_ALLOW_ROLLBACK=1 <the same command>"
  } >&2
  return 1
}
# deploy_ledger_record ARGS… — after a compose command succeeded: an `up` (not a dry run) moves the
# ledger to HEAD. The gate has already passed, so HEAD contains the old line or the move was meant.
# The subcommand is parsed, as compose_is_recreate parses it: `exec svc … up` is not an `up`. The file
# is left readable and writable by anyone, because the host user and the agent's container (root) both
# deploy from one checkout, and a ledger one of them cannot move would refuse the other's next build.
# Nothing here may fail a caller that runs under `set -e`.
deploy_ledger_record() {
  local a sub="" head d
  for a in "$@"; do [ "${a}" = --dry-run ] && return 0; done
  while [ $# -gt 0 ]; do
    case "$1" in
      -f|--file|-p|--project-name|--profile|--env-file|--project-directory|--ansi|--progress|--parallel) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *) sub="$1"; break ;;
    esac
  done
  [ "${sub}" = up ] || return 0
  head="$(git -C "${REPO_ROOT}" rev-parse -q --verify 'HEAD^{commit}' 2>/dev/null)" || return 0
  d="$(dirname "${DEPLOY_LEDGER}")"
  mkdir -p "${d}" 2>/dev/null || true
  chmod a+rwx "${d}" 2>/dev/null || true          # only its owner can; the other writer's try is a no-op
  { printf '%s %s\n' "${head}" "$(date -u '+%FT%TZ')" >"${DEPLOY_LEDGER}.tmp" \
    && chmod a+rw "${DEPLOY_LEDGER}.tmp" && mv -f "${DEPLOY_LEDGER}.tmp" "${DEPLOY_LEDGER}"; } 2>/dev/null || true
  return 0
}
# BBOX_DOCKER_SOCK means two things that are one path on the host and two in a container: where the
# CLI reaches the engine, and the bind-mount SOURCE compose interpolates into every service that
# holds the socket — a path on the HOST, whoever asks. A container that runs compose was mounting
# the socket at /var/run/docker.sock and compiling THAT as the source: 8 services came out different
# from `dgo run`'s and were re-created at every alternation, and on a machine where that path is
# another engine they would have been handed it (measured 2026-10-06). Such a container is handed
# the host's path when it is created (BBOX_HOST_DOCKER_SOCK, in its own compose file), and compose
# — which talks to the engine through DOCKER_HOST — interpolates that.
_dcx_run() {
  if [ "${1:-}" = ps ] && _ps_direct "$@"; then return 0; fi
  ( cd "${REPO_ROOT}" && BBOX_DOCKER_SOCK="${BBOX_HOST_DOCKER_SOCK:-${BBOX_DOCKER_SOCK}}" "${DGO_COMPOSE}" $(compose_args) "$@" )
}
# _ps_direct ps [-a] <-q | --format '{{.ID}} {{.Service}}' | --format '{{.Service}} {{.State}}'> [service…] — which containers are this office's, asked of the ENGINE by
# compose's own labels, as _dcx_exec_direct does. Compose answers it only after it has parsed every enabled app, and an
# `up` asks four or five times while it holds the heavy-job slot: on the HP at load 60 (2026-12-24) one such question took
# over 150 s, `up search` held the slot 23 minutes for a container that was healthy in ten, and the line behind it waited.
# The labels answered in 1.5 s. Any other `ps`, an engine that does not answer, or an answer with nobody in it goes the
# long way, and so does one that lacks a service it was asked for: that a name is nobody's is compose's to say (DGO-4206).
_ps_direct() {
  local all="" fmt="" want="" pn out svc='{{.Label "com.docker.compose.service"}}'
  shift
  while [ $# -gt 0 ]; do
    case "$1" in
      -a) all="-a" ;;
      -q) fmt='{{.ID}}' ;;
      --format)
        case "${2-}" in
          '{{.ID}} {{.Service}}') fmt="{{.ID}} ${svc}" ;;
          '{{.Service}} {{.State}}') fmt="${svc} {{.State}}" ;;
          *) return 1 ;;
        esac
        shift ;;
      -*|'') return 1 ;;
      *) want="${want} $1" ;;
    esac
    shift
  done
  [ -n "${fmt}" ] || return 1
  pn="$(office_project 2>/dev/null </dev/null)" && [ -n "${pn}" ] || return 1
  out="$(docker ps ${all} --no-trunc --filter "label=com.docker.compose.project=${pn}" \
           --filter "label=com.docker.compose.oneoff=False" --format "${svc}|{{.Names}}|${fmt}" 2>/dev/null </dev/null)" || return 1
  [ -n "${out}" ] || return 1
  # by the container's name, as compose lists them (the engine's order is the newest first)
  printf '%s\n' "${out}" | LC_ALL=C sort -t'|' -k2,2 | awk -F'|' -v want="${want}" '
    BEGIN { n = split(want, w, " "); for (i = 1; i <= n; i++) asked[w[i]] = 1 }
    n == 0 || ($1 in asked) { seen[$1] = 1; rows = rows substr($0, length($1) + length($2) + 3) "\n" }
    END { for (s in asked) if (!(s in seen)) exit 1; printf "%s", rows }'
}
# _dcx_run_for <seconds> <args…>: the same, with a ceiling (exit 124 past it) — for a QUESTION asked of
# compose, which a status line must never wait on for good. Without `timeout` it is _dcx_run.
_dcx_run_for() {
  local s="$1"; shift
  command -v timeout >/dev/null 2>&1 || { _dcx_run "$@"; return; }
  # -k 5: compose takes SIGTERM as "cancel", and a hang that ignores the cancel is killed 5 s later
  ( cd "${REPO_ROOT}" && BBOX_DOCKER_SOCK="${BBOX_HOST_DOCKER_SOCK:-${BBOX_DOCKER_SOCK}}" timeout -k 5 "${s}" "${DGO_COMPOSE}" $(compose_args) "$@" )
}

# ── SELF-GUARD: a compose command that would replace the container it is running in ─────────────
# The office agent's harness runs inside a container, and its shell runs ./dgo and ./scripts/dc
# against the engine. Any command there that recreates, restarts or stops THAT container kills the
# process running compose before compose is done: the old container goes first, the client dies with
# it, and the replacement is left in `Created`. Measured 2026-09-29 05:03: one
# `./scripts/dc up -d --build bina-ds` took the harness down for 8 hours, and every agent in it.
#
# Both compose entry points (dcx here, scripts/dc) pass through this guard, and it names NO app:
# "whose container am I in" is asked of the ENGINE (`dgo_self_service`), so the same protection
# covers any app that runs compose from inside itself. What the guard then does, for the service it
# turns out to be in:
#   * up/create/restart  — runs the command for every OTHER service as usual, builds the self
#     service in the foreground if --build was asked (a build error still reaches the caller), and
#     hands the recreate to that app's OWN helper, `<root>/<id>/hooks/self-update`: a one-shot
#     process OUTSIDE the container recreates it, waits for health, and puts the previous image back
#     if the new one is not healthy. An app that ships no such hook gets the refusal below, never a
#     half-finished recreate;
#   * stop/kill/rm/down/pause — refuses for the self service (nothing would be left to bring it
#     back); every other named service is handled as usual.
# Anywhere else — the host, the engine, CI, the helper itself — it returns 1 and changes nothing.
#
# Contract: `compose_self_guard RUNNER ARGS…`. Returns 0 when it handled the command (the caller
# returns/exits with $COMPOSE_GUARD_RC), 1 when the caller should run ARGS unchanged.
COMPOSE_GUARD_RC=0
COMPOSE_SELF=""

#: The compose service of the container THIS command runs in, or empty — the one fact this guard
#: used to carry as an app's name. Asked of the engine: the running container whose `Config.Hostname`
#: is ours, and the compose service label on it. That also covers containers started before any
#: marker env var existed, and it cannot go stale when an app is renamed or its container recreated.
dgo_self_service() {
  [ -f /.dockerenv ] || return 1
  command -v docker >/dev/null 2>&1 || return 1
  local me ids
  me="$(hostname 2>/dev/null)" || return 1
  [ -n "${me}" ] || return 1
  ids="$(docker ps -q 2>/dev/null)" || return 1
  [ -n "${ids}" ] || return 1
  # shellcheck disable=SC2086  # the id list is word-split on purpose: one inspect call for all of them
  docker inspect --format \
    '{{.Config.Hostname}} {{index .Config.Labels "com.docker.compose.service"}}' ${ids} 2>/dev/null \
    | awk -v me="${me}" '$1 == me && $2 != "" { print $2; exit }'
}

#: The app's own door for "recreate ME, from outside myself", or empty when it ships none.
compose_self_helper() {
  local root
  for root in apps platform-base; do
    [ -x "${REPO_ROOT}/${root}/${COMPOSE_SELF}/hooks/self-update" ] \
      && { printf '%s' "${REPO_ROOT}/${root}/${COMPOSE_SELF}/hooks/self-update"; return 0; }
  done
  return 1
}

compose_self_guard() {
  local runner="$1"; shift
  # self-update.sh's own dry run ("would anything change?") must not be handed off again.
  [ "${COMPOSE_GUARD_OFF:-}" = 1 ] && return 1
  # Cheap first, in this order: the subcommand decides whether ANY of this matters, and asking the
  # engine who we are costs a `docker ps`+`inspect` (~250 ms). `dc ps`, `dc logs`, `dc exec` — the
  # commands an agent runs all day — must not pay for a guard that cannot apply to them.
  local -a pre=() opts=() svcs=() others=() flags=()
  local sub="" s implicit=0 self_hit=0 build=0 rc=0
  while [ $# -gt 0 ]; do case "$1" in -*) pre+=("$1"); shift ;; *) sub="$1"; shift; break ;; esac; done
  case "${sub}" in up|create|restart|stop|kill|rm|down|pause) ;; *) return 1 ;; esac
  COMPOSE_SELF="$(dgo_self_service)" || return 1
  [ -n "${COMPOSE_SELF}" ] || return 1
  while [ $# -gt 0 ]; do
    case "$1" in
      -t|--timeout|--wait-timeout|--scale|--pull|--exit-code-from|--attach|--no-attach|-s|--signal|--rmi)
        opts+=("$1"); [ $# -gt 1 ] && { opts+=("$2"); shift; }; shift ;;
      -*) opts+=("$1"); shift ;;
      *)  svcs+=("$1"); shift ;;
    esac
  done
  if [ "${#svcs[@]}" -eq 0 ]; then
    implicit=1
    while IFS= read -r s; do [ -n "${s}" ] && [ "${s}" != "${COMPOSE_SELF}" ] && others+=("${s}"); done \
      < <("${runner}" "${pre[@]}" config --services 2>/dev/null)
    self_hit=1
  else
    for s in "${svcs[@]}"; do
      if [ "${s}" = "${COMPOSE_SELF}" ]; then self_hit=1; else others+=("${s}"); fi
    done
  fi
  [ "${self_hit}" = 1 ] || return 1
  case "${sub}" in
    stop|kill|rm|down|pause)
      if [ "${implicit}" = 1 ] || [ "${sub}" = down ]; then
        echo "dc: '${sub}' of the whole stack from inside ${COMPOSE_SELF} would stop the container" \
             "this command runs in, with nothing left to bring it back. Name the services instead," \
             "or run it from the host." >&2
        COMPOSE_GUARD_RC=3; return 0
      fi
      [ "${#others[@]}" -gt 0 ] && { "${runner}" "${pre[@]}" "${sub}" "${opts[@]}" "${others[@]}" || rc=$?; }
      echo "dc: skipped '${sub}' of ${COMPOSE_SELF} — it is the container this command runs in." \
           "Stopping it belongs to the owner (the apps screen in the office UI, or ./scripts/dc on the host)." >&2
      COMPOSE_GUARD_RC=$(( rc != 0 ? rc : 3 )); return 0 ;;
  esac
  # up / create / restart
  for s in "${opts[@]}"; do
    case "${s}" in --build) build=1 ;; -d|--detach) ;; *) flags+=("${s}") ;; esac
  done
  if [ "${#others[@]}" -gt 0 ]; then
    "${runner}" "${pre[@]}" "${sub}" "${opts[@]}" "${others[@]}" || rc=$?
  fi
  if [ "${build}" = 1 ]; then
    if ! "${runner}" "${pre[@]}" build "${COMPOSE_SELF}"; then
      echo "dc: the ${COMPOSE_SELF} build failed — nothing was restarted; it keeps running as it was." >&2
      COMPOSE_GUARD_RC=1; return 0
    fi
  fi
  local helper=""
  helper="$(compose_self_helper)" || {
    echo "dc: ${COMPOSE_SELF} would have to be recreated from OUTSIDE itself, and it ships no" \
         "<id>/hooks/self-update helper to do that. Run it from the host." >&2
    COMPOSE_GUARD_RC=3; return 0
  }
  bash "${helper}" launch "${sub}" "${flags[@]}" || rc=$?
  COMPOSE_GUARD_RC="${rc}"; return 0
}

# ── WHEN IDLE: an app at work is not recreated under its people (DGO-2129) ──────────────────────────
# Claude Desktop hosts every agent session of the office. On 2026-11-19 the HP's follow took dgo-stable, and its
# `dgo run` recreated bina-claude-desktop-hp at 18:39Z mid-work: the release's gates, Examplex, BS Group and the rest
# died with it, and nobody was resumed until the morning. An app says it hosts such work in its app.json,
# `"recreate": "when-idle"` (platform/manager/when_idle.py lists them). Its own hooks/busy says when it is at work, by
# the contract of every busy hook (Meet's): exit 0 and a line when busy, exit 1 when idle. Names no app.
#   * An `up`/`create`/`restart` that touches a RUNNING «when-idle» app runs without that app's services, and brings
#     them up AFTER the rest, one app at a time (compose_when_idle_up). «Touches» means it names one of them, or names
#     none (the whole stack). The services that need one of them go with them (compose would recreate them for one).
#     So the rest of the command never waits for them, and its own refreshes (filemount_refresh) never reach them.
#   * There, just before it, the app is asked whether it is at work. A busy app is held: said, and noted in
#     data/.held/<service>; follow brings it up at a quiet cycle (follow.sh held_retry). A hook that cannot answer is
#     taken as at work: a recreate is never taken on a guess. A build (the command's --build, or one a held command had
#     asked) runs first, and the app is asked again after it, so a long build opens no window for a session to start in.
#     A held restart or --force-recreate is noted as such, and the retry does what it asked: a force as one, a restart
#     as an `up` and then a restart if nothing changed. A note is only removed by a command that did what it waits for.
#   * The go is DGO_RECREATE_BUSY=1, and only that. Naming the service is not a go: an agent's `scripts/dc up
#     bina-claude-desktop` would cut every session as surely as a take (DGO-2129's second reader). A command that names
#     the service and is held says so and exits 75, so a caller (the apps screen's update) never reports a false ok.
#     follow runs with DGO_RECREATE_WHEN_IDLE=1: what it names is held like a whole-stack `up`, and that exits 0.
#   * Before a recreate (idle, or the go): the app's hooks/before-recreate. Claude Desktop backs up its keyring and its
#     config, and notes the sessions at work. If it fails, the app is left as it runs: no recreate without its backup.
#   * After it: the services whose container changed (a new one, or a restart) go to its hooks/after-recreate. Claude
#     Desktop resumes every session the recreate cut, one message each. It runs inside the command (the heavy slot the
#     command was admitted with stays held meanwhile): a resume left to a detached process would die with follow's unit.
# An instance's hooks are its template's, run with DGO_INSTANCE_* as dgo runs them. Every probe fails closed:
#   * a catalog that cannot be read is answered from the last list read (data/when-idle.apps; hooks folders relative to
#     the checkout, so it holds from /workspace/office and from /mnt/c/… alike), said; with none ever read, the command
#     runs as it always did, said;
#   * a hook the app ships (when_idle.py says which) that cannot be read when it is needed holds the app;
#   * an engine that cannot say what runs is taken as running all of it.
# A dry run is a question, and is never split.
DCX_MAIN_ARGS=()       # the command without the «when-idle» services; empty when nothing else is left to run
DCX_LATER_PRE=()       # compose's own options, the subcommand and its options, for the step after it
DCX_LATER_SUB=""
DCX_LATER_OPTS=()
DCX_LATER_NAMED=0      # 1 when the command named its services (a held one is then its caller's to know: exit 75)
COMPOSE_LATER=()       # "<app>\t<hooks dir>\t<instance of|->\t<key|->\t<services>\t<go|idle>\t<hooks it ships>" per app

#: when_idle_hook <seconds> <hook> <app> <instance of|-> <key|-> [args…] — an app's hook, as dgo runs it: an instance's
#: is its template's, told which copy it acts for (dgo, DGO-1920).
when_idle_hook() {
  local cap="$1" h="$2" aid="$3" of="$4" key="$5"; shift 5
  local -a t=(); command -v timeout >/dev/null 2>&1 && t=(timeout -k 5 "${cap}")
  if [ "${of}" != - ]; then
    DGO_INSTANCE_ID="${aid}" DGO_INSTANCE_OF="${of}" DGO_INSTANCE_KEY="${key}" "${t[@]}" bash "${h}" "$@"
  else
    ( unset DGO_INSTANCE_ID DGO_INSTANCE_OF DGO_INSTANCE_KEY; "${t[@]}" bash "${h}" "$@" )
  fi
}

#: when_idle_busy <hooks dir> <app> <of|-> <key|-> <hooks it ships> — 0, and what it said, while the app is at work; 1
#: when it is idle. One whose hooks/busy cannot be read, or cannot answer (it hangs, or fails), is at work — and so is
#: one that declares "when-idle" and ships no hooks/busy at all: nothing can ever say it is idle (follow tells the
#: office of a hold that lasts).
when_idle_busy() {
  local out r
  case ",$5," in *,busy,*) ;; *) echo "it declares recreate: when-idle and ships no hooks/busy, so nothing can say it is idle"; return 0 ;; esac
  [ -r "$1/busy" ] || { echo "its hooks/busy cannot be read ($1), so it is taken as at work"; return 0; }
  out="$(when_idle_hook 30 "$1/busy" "$2" "$3" "$4" </dev/null 2>/dev/null)"; r=$?
  case "${r}" in
    0) out="$(head -1 <<<"${out}")"; printf '%s\n' "${out:-its hooks/busy says it is at work}"; return 0 ;;
    1) return 1 ;;
    *) printf 'its hooks/busy did not answer (exit %s), so it is taken as at work\n' "${r}"; return 0 ;;
  esac
}

#: when_idle_held <app> <why> <built 0|1> <wants force|restart|-> <service>… — said, and noted in data/.held/<service>
#: for follow's next cycle: since when, which app, why, whether the command built ("build"), and what it asked beyond
#: an up: "force" (--force-recreate) or "restart". The first time is kept, and a build or a want once asked is never
#: forgotten (force outranks restart): it is what the held service is waiting for.
when_idle_held() {
  local aid="$1" said="$2" b="$3" w="$4" s f since was lost=""; shift 4
  mkdir -p "${REPO_ROOT}/data/.held" 2>/dev/null || true
  for s in "$@"; do
    f="${REPO_ROOT}/data/.held/${s}"
    since="$(cut -f1 "${f}" 2>/dev/null)" || since=""
    [ -n "${since}" ] || since="$(date -u '+%F %T UTC')"
    was="$(cut -f4 "${f}" 2>/dev/null)" || was=""
    if [ "${was}" = build ]; then b=1; fi
    was="$(cut -f5 "${f}" 2>/dev/null)" || was=""
    case "${was}/${w}" in force/*|*/force) w=force ;; restart/*|*/restart) w=restart ;; *) w=- ;; esac
    printf '%s\t%s\t%s\t%s\t%s\n' "${since}" "${aid}" "${said}" "$( [ "${b}" = 1 ] && echo build || echo -)" "${w}" \
      > "${f}" 2>/dev/null || lost="${lost}${s} "
  done
  # the promise only for what was written down: a record that could not be written (data/.held root's, measured on
  # the HP 2026-12-11) is a hold follow never sees — said so, never «follow brings it up» (DGO-3144)
  if [ -n "${lost}" ]; then
    say "${cr}held: $* (${aid}) not recreated — ${said}; but the hold of ${lost% } could not be written in data/.held ($(stat -c '%U' "${REPO_ROOT}/data/.held" 2>/dev/null || stat -f '%Su' "${REPO_ROOT}/data/.held" 2>/dev/null || echo 'no folder')'s): follow will NOT bring it up — run again with DGO_RECREATE_BUSY=1, or give data/.held to the checkout's owner${c0}"
    return 0
  fi
  say "${cy}held: $* (${aid}) not recreated — ${said}${c0}; $(held_promise)"
}

#: held_promise — what a held recreate may promise, read from data/.held NOW: «follow brings it up» only where a hold can
#: be written there (dgo run's and app-update's own summaries said it unconditionally — the second reader, DGO-3144)
held_promise() {
  local d="${REPO_ROOT}/data/.held"
  if { [ -d "${d}" ] && [ -w "${d}" ]; } || { [ ! -e "${d}" ] && [ -w "${REPO_ROOT}/data" ]; }; then
    echo "follow brings it up at a quiet cycle (DGO_RECREATE_BUSY=1 goes now)"
  else
    echo "follow will NOT bring it up — data/.held cannot be written here; run again with DGO_RECREATE_BUSY=1"
  fi
}

#: when_idle_marks RUNNER <service>… — "<service> <container id> <started at>" per container of them, sorted: what
#: changes when one is recreated (a new id) or restarted (a new start).
when_idle_marks() {
  local runner="$1" svc id; shift
  "${runner}" "${DCX_LATER_PRE[@]}" ps -a --format '{{.Service}} {{.ID}}' "$@" 2>/dev/null | while read -r svc id; do
    if [ -n "${id}" ]; then printf '%s %s %s\n' "${svc}" "${id}" "$(docker inspect -f '{{.State.StartedAt}}' "${id}" 2>/dev/null)"; fi
  done | sort
}

#: compose_when_idle_split RUNNER ARGS… — 0 when ARGS touch a running «when-idle» app. Then DCX_MAIN_ARGS is the command
#: without its services (empty: nothing else is left to run), and COMPOSE_LATER is what compose_when_idle_up brings up
#: after it. 1 when the command stays as it is.
compose_when_idle_split() {
  local runner="$1"; shift
  DCX_MAIN_ARGS=(); DCX_LATER_PRE=(); DCX_LATER_SUB=""; DCX_LATER_OPTS=(); DCX_LATER_NAMED=0; COMPOSE_LATER=()
  local -a pre=() opts=() svcs=() keep=()
  local sub="" s apps aid own deps hooks of key ships named touched live mode later="" running="" asked=0 implicit=0
  local last="${REPO_ROOT}/data/when-idle.apps"
  while [ $# -gt 0 ]; do
    case "$1" in
      -f|--file|-p|--project-name|--profile|--env-file|--project-directory|--ansi|--progress|--parallel)
        pre+=("$1"); [ $# -gt 1 ] && { pre+=("$2"); shift; }; shift ;;
      -*) pre+=("$1"); shift ;;
      *)  sub="$1"; shift; break ;;
    esac
  done
  case "${sub}" in up|create|restart) ;; *) return 1 ;; esac
  while [ $# -gt 0 ]; do
    case "$1" in
      -t|--timeout|--wait-timeout|--scale|--pull|--exit-code-from|--attach|--no-attach|-s|--signal|--rmi)
        opts+=("$1"); [ $# -gt 1 ] && { opts+=("$2"); shift; }; shift ;;
      -*) opts+=("$1"); shift ;;
      *)  svcs+=("$1"); shift ;;
    esac
  done
  for s in "${pre[@]}" "${opts[@]}"; do [ "${s}" != --dry-run ] || return 1; done
  if apps="$(cd "${REPO_ROOT}" && python3 platform/manager/when_idle.py apps 2>/dev/null)"; then
    if [ "$(cat "${last}" 2>/dev/null)" != "${apps}" ]; then
      { mkdir -p "${REPO_ROOT}/data" && printf '%s\n' "${apps}" > "${last}.tmp" && mv -f "${last}.tmp" "${last}"; } 2>/dev/null || true
    fi
  elif [ -f "${last}" ]; then
    apps="$(cat "${last}")"
    warn "the apps recreated only while idle cannot be read now (platform/manager/when_idle.py): the last list read ($(date -u -r "${last}" '+%F %T UTC' 2>/dev/null)) holds"
  else
    warn "the apps recreated only while idle cannot be read (platform/manager/when_idle.py), and none were ever read here: nothing waits for a quiet moment"
    return 1
  fi
  [ -n "${apps}" ] || return 1
  if [ "${#svcs[@]}" -eq 0 ]; then
    implicit=1
    while IFS= read -r s; do [ -n "${s}" ] && svcs+=("${s}"); done < <("${runner}" "${pre[@]}" config --services 2>/dev/null)
    [ "${#svcs[@]}" -gt 0 ] || return 1                    # compose cannot list them: it says why when it runs
  fi
  # here-strings, never `printf | grep -q`: under pipefail a grep that leaves early fails its writer (DGO-1848)
  named="$(printf '%s\n' "${svcs[@]}")"
  while IFS=$'\t' read -r aid own deps hooks of key ships; do
    [ -n "${aid}" ] || continue
    [ "${deps}" != - ] || deps=""
    case "${hooks}" in /*) ;; *) hooks="${REPO_ROOT}/${hooks}" ;; esac   # relative to the checkout this runs from
    [ -n "${ships}" ] || ships="busy,before-recreate,after-recreate"     # a list from before it said: all, fail closed
    touched=""
    for s in ${own} ${deps}; do
      if grep -qFx -- "${s}" <<<"${named}"; then touched="${touched}${touched:+ }${s}"; fi
    done
    [ -n "${touched}" ] || continue                        # the command touches none of it: compose is not even asked
    if [ "${asked}" = 0 ]; then
      # an engine that cannot say what runs is taken as running all of it: the hold fails closed
      running="$("${runner}" "${pre[@]}" ps --services --status running 2>/dev/null)" || running="*"
      asked=1
    fi
    live=""
    for s in ${own}; do
      if [ "${running}" = "*" ] || grep -qFx -- "${s}" <<<"${running}"; then live=1; fi
    done
    [ -n "${live}" ] || continue                           # none of it runs: there is nobody to cut
    mode=idle
    if [ "${DGO_RECREATE_BUSY:-}" = 1 ]; then mode=go; fi
    COMPOSE_LATER+=("${aid}"$'\t'"${hooks}"$'\t'"${of}"$'\t'"${key}"$'\t'"${touched}"$'\t'"${mode}"$'\t'"${ships}")
    later="${later}$(tr ' ' '\n' <<<"${touched}")"$'\n'
  done <<<"${apps}"
  [ "${#COMPOSE_LATER[@]}" -gt 0 ] || return 1
  for s in "${svcs[@]}"; do
    if ! grep -qFx -- "${s}" <<<"${later}"; then keep+=("${s}"); fi
  done
  if [ "${#keep[@]}" -gt 0 ]; then DCX_MAIN_ARGS=("${pre[@]}" "${sub}" "${opts[@]}" "${keep[@]}"); fi
  DCX_LATER_PRE=("${pre[@]}"); DCX_LATER_SUB="${sub}"; DCX_LATER_OPTS=("${opts[@]}")
  if [ "${implicit}" = 0 ] && [ "${DGO_RECREATE_WHEN_IDLE:-}" != 1 ]; then DCX_LATER_NAMED=1; fi
  return 0
}

#: compose_when_idle_up RUNNER — the step after the command: each app of COMPOSE_LATER asked whether it is at work, then
#: built, backed up, brought up (through the self guard, as any command), and handed what changed. Non-zero when a
#: build, a backup on the go, or the command itself failed; 75 when a command that named the service was held. A held
#: app is otherwise no failure: it is said, and waits for follow.
compose_when_idle_up() {
  local runner="$1" line aid hooks of key touched mode ships said out r rc=0 build want asub s h before after changed held=0
  local kept noted rs again running
  local -a opts=()
  for line in "${COMPOSE_LATER[@]}"; do
    IFS=$'\t' read -r aid hooks of key touched mode ships <<<"${line}"
    build=0; want=-; asub="${DCX_LATER_SUB}"; opts=(); kept=""
    [ "${asub}" != restart ] || want=restart
    for s in "${DCX_LATER_OPTS[@]}"; do
      case "${s}" in --build) build=1 ;; --force-recreate) want=force; opts+=("${s}") ;; *) opts+=("${s}") ;; esac
    done
    noted=0; rs=""                        # rs: the services a restart is asked of (this command's, or a held one's)
    [ "${asub}" != restart ] || rs="${touched}"
    for s in ${touched}; do
      [ -f "${REPO_ROOT}/data/.held/${s}" ] || continue
      noted=1
      if [ "$(cut -f4 "${REPO_ROOT}/data/.held/${s}" 2>/dev/null)" = build ]; then build=1; fi
      case "$(cut -f5 "${REPO_ROOT}/data/.held/${s}" 2>/dev/null)" in
        force) want=force ;;
        restart) [ "${want}" = force ] || want=restart; case " ${rs} " in *" ${s} "*) ;; *) rs="${rs}${rs:+ }${s}" ;; esac ;;
      esac
    done
    # What a held command asked beyond an `up` is what the service waits for: a plain `up` would find nothing to change.
    #   * a `restart` of a service that has a note (a build, a force, a restart, or a plain `up` held — a take's under
    #     DGO_PREBUILT) runs as an `up`: a restart keeps the old container, and would remove the note undone;
    #   * a held --force-recreate comes back as one — but never beside --no-recreate, which compose refuses; a command
    #     with --no-recreate leaves any note in place, since it never does what a note waits for;
    #   * a held restart comes back as an `up` (whatever else is due converges), then as a restart of each service that
    #     asked for one and that the `up` did not replace — never as a recreate it did not ask for (DGO-2016).
    if [ "${asub}" = restart ] && { [ "${noted}" = 1 ] || [ "${build}" = 1 ] || [ "${want}" = force ]; }; then
      asub=up; opts=(-d "${opts[@]}")
    fi
    if [ "${asub}" = up ] || [ "${asub}" = create ]; then
      case " ${opts[*]} " in
        *" --no-recreate "*)
          if [ "${noted}" = 1 ]; then kept="its --no-recreate does not do what the held note waits for"; fi ;;
        *)
          if [ "${want}" = force ]; then
            case " ${opts[*]} " in *" --force-recreate "*) ;; *) opts+=(--force-recreate) ;; esac
          fi ;;
      esac
    fi
    # A hook it ships that cannot be read now (a path gone, a drive answering EIO) holds it: never a recreate without
    # its backup, nor one whose sessions nobody could resume. Its hooks/busy is asked below, the same way.
    said=""
    for h in before-recreate after-recreate; do
      case ",${ships}," in *",${h},"*) [ -r "${hooks}/${h}" ] || said="its ${h} cannot be read (${hooks})" ;; esac
    done
    if [ -n "${said}" ]; then
      if [ "${mode}" = idle ]; then when_idle_held "${aid}" "${said}" "${build}" "${want}" ${touched}; held=1
      else say "${cr}${aid}: ${touched} not recreated — ${said}${c0}"; rc=1; fi
      continue
    fi
    if [ "${mode}" = idle ] && said="$(when_idle_busy "${hooks}" "${aid}" "${of}" "${key}" "${ships}")"; then
      when_idle_held "${aid}" "${said}" "${build}" "${want}" ${touched}; held=1; continue
    fi
    if [ "${build}" = 1 ]; then
      # shellcheck disable=SC2086 — a list of service names
      if ! "${runner}" "${DCX_LATER_PRE[@]}" build ${touched}; then
        say "${cr}${aid}: the build failed — ${touched} go on running as they were${c0}"; rc=1; continue
      fi
      if [ "${mode}" = idle ] && said="$(when_idle_busy "${hooks}" "${aid}" "${of}" "${key}" "${ships}")"; then
        when_idle_held "${aid}" "${said} (after its build)" 1 "${want}" ${touched}; held=1; continue
      fi
    fi
    case ",${ships}," in
      *,before-recreate,*)
        if out="$(DGO_RECREATE_SERVICES="${touched}" when_idle_hook 600 "${hooks}/before-recreate" "${aid}" "${of}" "${key}" </dev/null 2>&1)"; then
          [ -z "${out}" ] || printf '%s\n' "${out}" | sed "s/^/[${aid}] /"
        else
          said="its before-recreate failed: $(tail -1 <<<"${out}")"
          if [ "${mode}" = idle ]; then when_idle_held "${aid}" "${said}" "${build}" "${want}" ${touched}; held=1
          else say "${cr}${aid}: ${touched} not recreated — ${said}${c0}"; rc=1; fi
          continue
        fi ;;
    esac
    before="$(when_idle_marks "${runner}" ${touched})" || before=""
    r=0
    # shellcheck disable=SC2086 — a list of service names
    if compose_self_guard "${runner}" "${DCX_LATER_PRE[@]}" "${asub}" "${opts[@]}" ${touched}; then
      r="${COMPOSE_GUARD_RC}"
    else
      "${runner}" "${DCX_LATER_PRE[@]}" "${asub}" "${opts[@]}" ${touched} || r=$?
    fi
    # shellcheck disable=SC2086 — a list of service names
    if [ "${r}" -eq 0 ] && [ "${asub}" = up ]; then filemount_refresh "${DCX_LATER_PRE[@]}" up ${touched}; fi
    after="$(when_idle_marks "${runner}" ${touched})" || after=""
    changed="$(comm -13 <(printf '%s\n' "${before}") <(printf '%s\n' "${after}") | awk 'NF { print $1 }' | sort -u | tr '\n' ' ')"
    changed="${changed% }"
    if [ "${r}" -eq 0 ] && [ -n "${rs}" ] && [ "${asub}" != restart ] && [ -z "${kept}" ]; then
      # the held restart, of each service that asked for one, runs and the `up` did not replace — per service, never
      # the app as a whole: its one-shot (a home maker) starts again at every `up`, which is no restart of the others
      running="$("${runner}" "${DCX_LATER_PRE[@]}" ps --services --status running 2>/dev/null)" || running=""
      again=""
      for s in ${rs}; do
        case " ${changed} " in *" ${s} "*) continue ;; esac
        if grep -qFx -- "${s}" <<<"${running}"; then again="${again}${again:+ }${s}"; fi
      done
      if [ -n "${again}" ]; then
        # shellcheck disable=SC2086 — a list of service names
        if compose_self_guard "${runner}" "${DCX_LATER_PRE[@]}" restart ${again}; then
          r="${COMPOSE_GUARD_RC}"
        else
          "${runner}" "${DCX_LATER_PRE[@]}" restart ${again} || r=$?
        fi
        after="$(when_idle_marks "${runner}" ${touched})" || after=""
        changed="$(comm -13 <(printf '%s\n' "${before}") <(printf '%s\n' "${after}") | awk 'NF { print $1 }' | sort -u | tr '\n' ' ')"
        changed="${changed% }"
      fi
    fi
    if [ "${r}" -eq 0 ] && [ -n "${kept}" ]; then
      say "${cy}${aid}: the note of ${touched} stays — ${kept}${c0}"
    elif [ "${r}" -eq 0 ]; then
      for s in ${touched}; do rm -f "${REPO_ROOT}/data/.held/${s}" 2>/dev/null || true; done   # it is as declared now
    else
      say "${cr}${aid}: \`${asub}\` of ${touched} failed (exit ${r})${c0}"; rc="${r}"
    fi
    case ",${ships}," in *,after-recreate,*) ;; *) continue ;; esac
    [ -n "${changed}" ] || continue
    if out="$(DGO_RECREATE_SERVICES="${changed}" when_idle_hook 1800 "${hooks}/after-recreate" "${aid}" "${of}" "${key}" </dev/null 2>&1)"; then
      [ -z "${out}" ] || printf '%s\n' "${out}" | sed "s/^/[${aid}] /"
    else
      warn "${aid}: ${changed} recreated, and its after-recreate failed: $(tail -1 <<<"${out}")"
    fi
  done
  if [ "${rc}" -eq 0 ] && [ "${held}" = 1 ] && [ "${DCX_LATER_NAMED}" = 1 ]; then
    say "${cy}this command named what was held, and did not do it (exit 75)${c0}"; rc=75
  fi
  return "${rc}"
}

# npath — a path the NATIVE binaries understand. No-op on Linux.
#
# lib.sh sets MSYS_NO_PATHCONV=1 so Git-Bash stops rewriting container-side paths (/data,
# /blueprints/...). The cost is that host-side paths stay in MSYS form (/c/Users/...), and
# python.exe / docker.exe are Windows programs that do not understand them — python resolves
# `/c/Users/x` to `C:\c\Users\x` and docker reports `path "/c/..." not found`.
#
# So convert explicitly at the boundary where a HOST path is handed to a native binary:
# `python3 "$(npath "$DIR")/x.py"`, `docker build "$(npath "$CTX")"`, `-v "$(npath "$D"):/data"`.
# cygpath -m yields C:/Users/... — forward slashes, which both python and docker accept.
npath() {
  case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) cygpath -m "$1" 2>/dev/null || printf '%s' "$1" ;;
    *) printf '%s' "$1" ;;
  esac
}

# ensure_generated_writable — self-heal root-owned .generated before anything tries to write it.
#
# THE BUG IT REMOVES. Containers that bind-mount the repo (app-management, data-management) have
# no `user:` and their images declare no USER, so they run as uid 0 — a container's uid comes from
# its IMAGE, never from whoever ran the CLI. When one of them shells `reconcile.py render`, every
# file it writes under .generated/ lands root:root at mode 0644. The next `dgo n8n push`, running
# as you, then dies with a raw Node EACCES naming a workflow you did not ask to touch (compileDir
# writes the whole app). Measured twice: 2026-08-17 (the "fix" was rm -rf .generated, which broke
# the live console) and 2026-08-26 (a hand chown, which is what this function replaces).
#
# WHY THIS IS SAFE TO DO AUTOMATICALLY. .generated/ is compiled output, gitignored, owned entirely
# by this toolchain and regenerable by `reconcile.py render`. Repairing its ownership changes no
# content and loses nothing.
#
# WHY NO sudo AND NO HARDCODED UID. dgo already talks to a root-owned docker daemon, so it can
# borrow it for one throwaway container instead of prompting for a password — which matters
# because agents and CI run with no tty and would hang forever on a sudo prompt. The uid/gid come
# from `id` at runtime, so nothing in the repo names a user and this stays correct on any host.
#
# On Docker Desktop (macOS/Windows) the file-sharing layer fakes ownership, so this is a no-op
# there — the condition only exists on native Linux and WSL, where bind-mount ownership is real.
ensure_generated_writable() {
  local dir="${1:-${REPO_ROOT}/.generated}"
  [ -d "$dir" ] || return 0
  # Root can write every file there, so there is nothing to repair — and "not mine" would be the OWNER's files,
  # which the `chown -R` below would hand to root: exactly the debris this exists to clear (DGO-121; an agent's
  # container runs `dgo n8n push` as root). The compiler hands root's files back after its commands (hand_back).
  [ "$(id -u)" = 0 ] && return 0
  # The check must look at the whole TREE, not just $dir. A write-probe on the top directory
  # passes while .generated/n8n/<app>/*.json underneath is root-owned — which is precisely the
  # failing case, since compileDir writes the per-app files, not the parent. `find -print -quit`
  # stops at the first foreign-owned entry, so the normal (clean) case costs one cheap walk and
  # the poisoned case exits immediately.
  local foreign
  foreign="$(find "$dir" ! -user "$(id -u)" -print -quit 2>/dev/null || true)"
  [ -n "$foreign" ] || return 0
  command -v docker >/dev/null 2>&1 || {
    echo "[$(cli_name)] ${foreign} is not owned by $(id -un) and docker is unavailable to repair it." >&2
    return 1; }
  echo "[$(cli_name)] ${dir} contains files owned by another user (a container render ran as root) — repairing"
  docker run --rm -v "${dir}:/g" alpine:3 chown -R "$(id -u):$(id -g)" /g >/dev/null 2>&1 || {
    echo "[$(cli_name)] could not repair ${dir}; see issues/n8n-push-cannot-recover-root-owned-generated.yaml" >&2
    return 1; }
  foreign="$(find "$dir" ! -user "$(id -u)" -print -quit 2>/dev/null || true)"
  [ -z "$foreign" ] && { echo "[$(cli_name)] ownership repaired"; return 0; }
  echo "[$(cli_name)] ${foreign} still not owned by $(id -un) after repair" >&2; return 1
}

# ncores / gtimeout — GNU coreutils are NOT in macOS base userland. `nproc` does not exist
# there and `timeout` ships as `gtimeout` (brew coreutils). Both are present on Linux and in
# Git-Bash. Without these, a 12-core Mac fell through `nproc || echo 2` and got sized to the
# 2-core ci-small performance profile, and every `timeout ...` call simply failed.
ncores() {
  if command -v nproc >/dev/null 2>&1; then nproc
  elif command -v sysctl >/dev/null 2>&1; then sysctl -n hw.ncpu 2>/dev/null || echo 2
  else echo 2; fi
}
# Echoes the timeout binary, or nothing when there is none — callers use:
#   TO="$(timeout_bin)"; ${TO:+$TO --kill-after=30 --signal=KILL 600} some-command
timeout_bin() {
  if command -v timeout  >/dev/null 2>&1; then printf 'timeout'
  elif command -v gtimeout >/dev/null 2>&1; then printf 'gtimeout'
  fi
}

running() { docker ps --format '{{.Names}}' | grep -Fxq "$1"; }            # running <container>
# cn <service> — the real container name for a compose service, whichever docker actually shows:
# bare `<svc>`, `<svc>-<DN>`, or a compose-prefixed `<svc>-<n>`. Robust to deployment-name drift
# between a laptop (…-local-dev) and CI (…-<DN>). Empty output = not running.
cn() {
  local svc="$1" names
  # this office's containers, and those of no compose project — never another office's on the same engine (DGO-3588):
  # beside one, `app-management-exampler` or a bare `apitools` is not this office's, and the fallback below took it
  names="$(docker ps --format '{{.Names}} {{.Label "com.docker.compose.project"}}' 2>/dev/null \
           | awk -v own="$(office_project)" '$2 == "" || $2 == own {print $1}')" || names=""
  local n; for n in "${svc}-${DN}" "${svc}"; do printf '%s\n' "$names" | grep -Fxq "$n" && { echo "$n"; return; }; done
  # `|| true`: empty IS the answer "not running", never a failure. Under `set -euo pipefail` the grep
  # that matched nothing made `x="$(cn …)"` end its script without a word — `dgo run` exited 1 at
  # ensure_converged, after a healthy bring-up, whenever the control plane was not in it (a targeted
  # run; the DGO-1040 drill). 32 callers in 17 files: one reads the status, and checks -n as well.
  printf '%s\n' "$names" | grep -E "^${svc}(-[a-z0-9-]+)?$" | head -1 || true
}
pgq()     { docker exec -e PGPASSWORD="$(read_env POSTGRES_PASSWORD)" "${PG_CONTAINER}" \
              psql -h 127.0.0.1 -U "$(read_env POSTGRES_USER)" -d "$(read_env POSTGRES_DB)" -tAc "$1" 2>/dev/null | tr -d '\r'; }

# ── Bring-up primitives (shared by `dgo run` and `scripts/onboarding`) ───────────────────────
# Both live here rather than in dgo because BOTH entry points need them and neither names an app.
# ensure_network was written twice — dgo had this, and onboarding open-coded the same
# inspect-or-create inline. Two implementations of "make sure the shared network exists" is one
# more than the number of ways it can be right.
# shared_network — the docker NAME of the network every service of this office joins: `traefik-network`,
# unless the office names its own (an office beside another stack on one engine: .env BBOX_SHARED_NETWORK).
# One reader, scripts/shared-network: it reads what the compiler RENDERED (.generated/shared-network.override.yml),
# never .env, and refuses (exit 1) an overlay that is there and gives no name — falling back from it is joining the
# network the office was told to avoid. Scripts that do not load this file call that reader directly.
shared_network() {
  bash "${REPO_ROOT}/scripts/shared-network" "${REPO_ROOT}"
}

ensure_network() {
  local net
  net="$(shared_network)" || return 1
  docker network inspect "${net}" >/dev/null 2>&1 \
    || { say "creating external network ${net}"; docker network create "${net}" >/dev/null; }
}

# run_app_hooks <verb> — run <root>/<id>/hooks/<verb> for every ENABLED app that has one.
#
# This is what lets the CLI stop knowing app names. dgo used to carry a bespoke function per app
# that needed something done before it could start: ensure_portainer_password (one gallery app's
# admin secret, minted on every run even though the app ships DISABLED), ensure_acme_perms
# (traefik's acme.json mode and its ACME contact address), ccr_warn_browser42 in this very library
# (one app's digest-pinned base). Five app names in the bring-up path of a tool that is supposed to
# be app-agnostic — and all of them in the WRONG PLACE besides, because installing an app from the
# apps screen never runs dgo, so none of them fired on that path.
#
# The convention already existed for on-demand tooling (`dgo app <id> <verb>`, "an app is a folder;
# its tooling belongs inside it"). This is the lifecycle-side counterpart, and it is the whole
# mechanism: an app declares what it needs by having the file, and gets it in both paths.
#
# Verbs in use:
#   prepare   before containers start                                          (`dgo run`)
#   onboard   first-run seeding, after the stack is up and n8n is restored     (`dgo run`)
#   refresh   the hosts this deployment declares changed — a server that serves a host SET is told
#             to re-read it                                                        (`dgo run`)
#
# `onboard` runs unconditionally on every `dgo run` (not just the interactive `dgo onboarding`
# flow) — each app's onboard hook is therefore responsible for being a safe no-op once its own
# first-run work is already done, the same contract `push` already has for re-runs.
#
# Enablement comes from the compiler (`reconcile.py enabled-apps`), not from a glob, so a disabled
# app's hook does not run — which is the bug ensure_portainer_password had, and the same bug
# onboarding had when it restored browser42's state dump for an app that ships disabled.
#
# RETURNS the number of hooks that failed, and never stops early. Those are two separate promises
# and both matter:
#
#   never stops early — one app's broken bootstrap must not deny every later app its own.
#   returns a status  — because `verify` exists. A verification that cannot fail is not a
#                       verification, and this function previously swallowed every exit code
#                       (`bash "${hook}" || say "… (continuing)"`), so the only way a caller could
#                       learn of a failure was to capture stdout and grep for that sentence. That
#                       is a string contract between two files, and it silently becomes a lie the
#                       first time someone rewords the message or a hook writes to stderr.
#
# Callers therefore choose. Bring-up verbs (`prepare`, `refresh`) do not fail the run: a failed bootstrap is
# loud, and `dgo run` says it again at its end. A failed `onboard` ends a whole-stack run «NOT up», exit 3
# (DGO-995: an app whose onboard refused is not up); a targeted run says it. `dgo baseline` does NOT,
# because reporting a green baseline over a failing app is the exact disease this repo is curing.
run_app_hooks() {
  local verb="${1:?usage: run_app_hooks <verb>}" root aid hook rc=0 apps="${DGO_APPS_SNAPSHOT:-}"
  APP_HOOKS_RUN=0   # how many hooks it started, for a caller that says when no app has the verb (disk_prune)
  # DGO_APPS_SNAPSHOT: a caller that runs several passes reads the enabled apps ONCE (a rename: an app
  # turned on between its passes must be neither half-run nor missed by its note)
  [ -n "${apps}" ] || apps="$( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py enabled-apps 2>/dev/null )"
  while read -r root aid; do
    [ -n "${root}" ] && [ -n "${aid}" ] || continue
    hook="${REPO_ROOT}/${root}/${aid}/hooks/${verb}"
    [ -e "${hook}" ] || continue
    # A hook that is THERE and cannot run is said, and counted: skipped in silence, seven
    # bootstraps once never executed (traefik's acme.json mode among them) and nothing said a word.
    # G31 keeps the committed mode right; this is the checkout that lost its modes on the way.
    [ -x "${hook}" ] || { say "${cy}${aid}: ${verb} hook is not executable — NOT run (chmod +x ${root}/${aid}/hooks/${verb})${c0}"; rc=$((rc + 1)); continue; }
    # </dev/null: the hook's stdin would otherwise be THIS loop's list of apps, and one hook that
    # reads stdin (git's prepare does, through docker exec -i) swallowed the rest of it — every app
    # after it was skipped in silence (measured 2026-10-20: meet and traefik never ran, DGO-824).
    APP_HOOKS_RUN=$((APP_HOOKS_RUN + 1))
    if ! bash "${hook}" </dev/null; then
      say "${cy}${aid}: ${verb} hook FAILED${c0}"
      rc=$((rc + 1))
    fi
  done <<<"${apps}"
  return "${rc}"
}

# _is_line <item> <lines> — whether one of the lines is exactly the item (no pipe: under pipefail a grep -q
# that stops reading early can fail its printf, and a member would read as absent)
_is_line() { case "
$2
" in *"
$1
"*) return 0 ;; esac; return 1; }

# rename_address_passes <old> <new> <dry 0|1> — the office's people's addresses follow it to another domain
# (EXF-34): every ENABLED app's hooks/rename-address, TWICE — every hook decides from state and is
# idempotent, and one may need another's facts (a vault override follows only a person an app moved), so
# the second pass is the one that counts. The facts go in a ledger (rename_note) that lives as long as this
# call. Returns the second pass's count of apps that failed or refused; sets RENAME_CHANGED=1 when anything
# was really written. `dgo rename-address` runs it (a replay of what waits has its own shape: _replay).
rename_address_passes() {
  local old="$1" new="$2" dry="${3:-0}" rc=0
  RENAME_CHANGED=0
  # the enabled apps, read ONCE for both passes and for the note after them (note_pending_renames)
  DGO_APPS_SNAPSHOT="$( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py enabled-apps 2>/dev/null )"
  [ -n "${DGO_APPS_SNAPSHOT}" ] || { say "${cr}rename-address: the enabled apps could not be read — nothing was moved${c0}"; return 1; }
  DGO_RENAME_LEDGER="$(mktemp)" || return 1
  export DGO_RENAME_FROM="${old}" DGO_RENAME_TO="${new}" DGO_RENAME_DRY_RUN="${dry}" DGO_RENAME_LEDGER
  say "rename-address: first pass"
  export DGO_RENAME_PASS=1
  run_app_hooks rename-address || true
  say "rename-address: second pass (what is still to do, and the verdict)"
  export DGO_RENAME_PASS=2
  run_app_hooks rename-address || rc=$?
  grep -q '^- changed' "${DGO_RENAME_LEDGER}" 2>/dev/null && RENAME_CHANGED=1
  rm -f "${DGO_RENAME_LEDGER}"
  unset DGO_RENAME_FROM DGO_RENAME_TO DGO_RENAME_DRY_RUN DGO_RENAME_LEDGER DGO_RENAME_PASS
  return "${rc}"
}

# _rename_lock <wait-seconds> / _rename_unlock — one at a time: a rename (`dgo rename-address`) and a
# replay of what waits (`dgo run`) never run their hooks together — two env_set on one .env would lose one
# write, and an account and its key would disagree. data/.locks/rename.lock, taken INSIDE dgo (DGO Extend's
# rename-address.lock is its own, held around the whole command by the caller). No flock (a Mac host, where
# dgo re-runs itself in the engine anyway) or a lock dir nobody can write runs unlocked, and says so.
_rename_lock() {
  local dir="${REPO_ROOT}/data/.locks" fd
  [ -n "${DGO_RENAME_LOCK_FD:-}" ] && return 0
  if ! command -v flock >/dev/null 2>&1; then
    say "${cy}rename-address: no flock here — running without the rename lock${c0}"
    return 0
  fi
  if ! { mkdir -p "${dir}" && exec {fd}>>"${dir}/rename.lock"; } 2>/dev/null; then
    say "${cy}rename-address: ${dir}/rename.lock cannot be opened — running without the rename lock${c0}"
    return 0
  fi
  flock -w "${1:-600}" "${fd}" || { exec {fd}>&-; return 1; }
  DGO_RENAME_LOCK_FD="${fd}"
}
_rename_unlock() {
  [ -n "${DGO_RENAME_LOCK_FD:-}" ] || return 0
  # unlocked first, then closed: a child that inherited the descriptor must not keep holding it (DGO-1024)
  flock -u "${DGO_RENAME_LOCK_FD}" 2>/dev/null || true
  exec {DGO_RENAME_LOCK_FD}>&-
  unset DGO_RENAME_LOCK_FD
}

# An app that keeps addresses but is OFF when the office changes domain cannot move its accounts then —
# its database is not running, and starting it is not the rename's to do — and its .env keys must not
# move without them: a key naming an address no account holds makes a second account when the app comes
# up (GlitchTip's push). So it is NOTED in data/.locks/rename-pending, ONE line per app:
#   <app> <the office's domain now> <every domain its people may still be on>,…
# and moved once it is on (run_pending_renames) — from each of those domains STRAIGHT to the office's
# domain, never through the ones between, so a round trip (A→B, then B→A) is simply «from B to A». The
# move is a rename's own shape, over every app that is on (the vault follows the people any app moves), so
# the other apps move anyone of theirs still on that domain too — as `dgo rename-address` would.
# note_pending_renames <old> <new> <dry 0|1>: the apps that are off, and any app that is on but still waits
# (its people are on an older domain: it now owes the move to <new>). Says each; non-zero when the note
# could not be written, or which apps are on could not be read (the caller keeps the rename as not done).
# Runs under the caller's rename lock.
note_pending_renames() {
  local old="$1" new="$2" dry="${3:-0}" note="${REPO_ROOT}/data/.locks/rename-pending" on hook aid cur lines="" a apps
  apps="${DGO_APPS_SNAPSHOT:-}"
  [ -n "${apps}" ] || apps="$( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py enabled-apps 2>/dev/null )"
  # no list is not «every app is off»: that would note the running ones too, and replay them all
  if [ -z "${apps}" ]; then
    say "${cr}rename-address: which apps are on could not be read — nothing was noted${c0}"
    return 1
  fi
  on="$(printf '%s\n' "${apps}" | awk '{print $2}')"
  # a note that is there and cannot be read is a failure — never «nothing waits», which would drop its lines
  cur=""
  if [ -e "${note}" ] && ! cur="$(cat "${note}" 2>/dev/null)"; then
    say "${cr}rename-address: ${note} cannot be read — the apps waiting in it would be forgotten; nothing was noted${c0}"
    return 1
  fi
  # EVERY waiting line owes the move to <new> now, its people possibly also on <old> — whether its app is on,
  # off, or its hook is gone for now (a line left on an older target would move them to a domain the office
  # has left)
  while read -r a _ _; do
    [ -n "${a}" ] && say "rename-address: ${a} still waits for its addresses to move — they now go to @${new}"
  done <<<"${cur}"
  lines="$(printf '%s\n' "${cur}" | awk -v n="${new}" -v o="${old}" 'NF {print $1" "n" "$3","o}')"
  for hook in "${REPO_ROOT}"/apps/*/hooks/rename-address "${REPO_ROOT}"/platform-base/*/hooks/rename-address; do
    [ -e "${hook}" ] || continue
    aid="$(basename "$(dirname "$(dirname "${hook}")")")"
    ! _is_line "${aid}" "${on}" || continue
    printf '%s\n' "${cur}" | awk -v a="${aid}" '$1 == a {f = 1} END {exit !f}' && continue   # said above
    if [ "${dry}" = 1 ]; then
      say "rename-address: ${aid} is off here — DRY RUN, its addresses would move when it is turned on"
    else
      say "rename-address: ${aid} is off here — its addresses move to @${new} when it is turned on (the next $(cli_name) run)"
    fi
    lines="${lines:+${lines}
}${aid} ${new} ${old}"
  done
  [ -n "${lines}" ] && [ "${dry}" != 1 ] || return 0
  # built whole, written whole: a write that fails (a full disk) is a failure, never a shorter note
  if ! { mkdir -p "${REPO_ROOT}/data/.locks" && printf '%s\n' "${lines}" | _merge_note >"${note}.new" \
         && mv -f "${note}.new" "${note}"; } 2>/dev/null; then
    say "${cr}rename-address: the apps that are off could not be noted (${note}) — their addresses would NOT follow${c0}"
    return 1
  fi
}

# _merge_note — note lines on stdin, one per app out: the app's LAST target, every domain it was given in
# the order first given, less the target; an app left with none is done and drops out
_merge_note() {
  awk '{ a = $1; if (!(a in t)) { o[++n] = a; l[a] = "" }; t[a] = $2
         k = split($3, f, ","); for (i = 1; i <= k; i++) if (f[i] != "" && !((a, f[i]) in s)) { s[a, f[i]] = 1; l[a] = l[a] (l[a] == "" ? "" : ",") f[i] } }
       END { for (j = 1; j <= n; j++) { a = o[j]; r = ""; k = split(l[a], f, ",")
             for (i = 1; i <= k; i++) if (f[i] != t[a]) r = r (r == "" ? "" : ",") f[i]
             if (r != "") print a " " t[a] " " r } }'
}

# _replay <from> <to> — one domain's people moved to the office's, in a rename's own shape, over every app
# that is on (DGO_APPS_SNAPSHOT): a first pass on a ledger that is then thrown away (a «failed» from a first
# try must not make the vault wait on a person moved since), then the verdict pass TWICE on one fresh
# ledger — whatever the order of the apps, the second time every app (the vault among them) reads the facts
# every other app stated in the first. (A «failed» an app states in that first verdict pass stays in the
# ledger: the vault waits on it, is noted, and the next run finishes it.) REPLAY_FAILED names the apps whose
# last verdict failed; the return is how many — or 1 with none named when it could not start at all.
_replay() {
  local pass rc root aid h l1 l2
  REPLAY_FAILED=""
  l1="$(mktemp)" || return 1
  l2="$(mktemp)" || { rm -f "${l1}"; return 1; }
  export DGO_RENAME_FROM="$1" DGO_RENAME_TO="$2" DGO_RENAME_DRY_RUN=0
  for pass in 1 2 3; do
    if [ "${pass}" = 1 ]; then export DGO_RENAME_LEDGER="${l1}" DGO_RENAME_PASS=1
    else export DGO_RENAME_LEDGER="${l2}" DGO_RENAME_PASS=2; fi
    while read -r root aid; do
      [ -n "${aid}" ] || continue
      h="${REPO_ROOT}/${root}/${aid}/hooks/rename-address"
      [ -e "${h}" ] || continue
      rc=0
      if [ -x "${h}" ]; then bash "${h}" </dev/null || rc=$?; else rc=126; fi
      [ "${pass}" = 3 ] && [ "${rc}" != 0 ] && REPLAY_FAILED="${REPLAY_FAILED} ${aid}"
    done <<<"${DGO_APPS_SNAPSHOT:-}"
  done
  rm -f "${l1}" "${l2}"
  unset DGO_RENAME_FROM DGO_RENAME_TO DGO_RENAME_DRY_RUN DGO_RENAME_LEDGER DGO_RENAME_PASS
  set -- ${REPLAY_FAILED}
  return "$#"
}

# run_pending_renames — the noted apps that are on now move, each from each of its domains to the office's.
# Each distinct move (<from> → <to>) is replayed ONCE, whichever apps wait on it, and every app's own last
# verdict decides for it: an app that moved drops that domain, one that did not keeps (or gets) a line of its
# own — its trouble never holds another back, and the next run tries it again. Under the rename lock (a
# minute's wait, then the next run). Non-zero when anything did not move.
run_pending_renames() {
  local note="${REPO_ROOT}/data/.locks/rename-pending" cur on aid to froms from hook out="" rc=0 f moves="" waits=""
  [ -s "${note}" ] || return 0
  _rename_lock "${DGO_RENAME_REPLAY_WAIT:-60}" \
    || { say "${cy}addresses wait for the office's new domain, and the rename lock could not be taken (a rename running?) — the next $(cli_name) run moves them${c0}"; return 1; }
  if ! cur="$(cat "${note}")"; then _rename_unlock; return 1; fi
  DGO_APPS_SNAPSHOT="$( cd "${REPO_ROOT}" && python3 platform/manager/reconcile.py enabled-apps 2>/dev/null )"
  on="$(printf '%s\n' "${DGO_APPS_SNAPSHOT}" | awk '{print $2}')"
  if [ -z "${on}" ]; then
    say "${cy}addresses wait for the office's new domain, and the enabled apps could not be read — not moved${c0}"
    unset DGO_APPS_SNAPSHOT; _rename_unlock; return 1
  fi
  while read -r aid to froms; do
    [ -n "${aid}" ] && [ -n "${to}" ] || continue
    hook="${REPO_ROOT}/apps/${aid}/hooks/rename-address"
    [ -e "${hook}" ] || hook="${REPO_ROOT}/platform-base/${aid}/hooks/rename-address"
    if ! _is_line "${aid}" "${on}" || ! [ -e "${hook}" ]; then
      out="${out}${aid} ${to} ${froms}"$'\n'           # still off (or its hook is gone): it keeps waiting
      continue
    fi
    if ! [ -x "${hook}" ]; then
      say "${cy}${aid}: its addresses wait for @${to}, but its rename-address hook is not executable${c0}"
      out="${out}${aid} ${to} ${froms}"$'\n'; rc=1; continue
    fi
    say "rename-address: ${aid} was off when the office moved — its addresses on @${froms} go to @${to} now"
    for from in $(printf '%s' "${froms}" | tr ',' ' '); do
      [ "${from}" != "${to}" ] || continue
      _is_line "${from} ${to}" "${moves}" || moves="${moves:+${moves}
}${from} ${to}"
      waits="${waits}${aid} ${to} ${from}"$'\n'
    done
  done <<<"${cur}"
  while read -r from to; do
    [ -n "${from}" ] || continue
    _replay "${from}" "${to}" && continue
    if [ -z "${REPLAY_FAILED}" ]; then
      # it failed before any app ran (no temporary ledger): nobody moved — every app waiting on this move
      # keeps it, never «moved» by default
      say "${cy}rename-address: the move from @${from} could not start — the next $(cli_name) run tries again${c0}"
      out="${out}$(printf '%s' "${waits}" | awk -v f="${from}" -v t="${to}" '$2 == t && $3 == f')"$'\n'; rc=1
      continue
    fi
    for f in ${REPLAY_FAILED}; do
      say "${cy}rename-address: ${f} did not finish its move from @${from} — the next $(cli_name) run tries again${c0}"
      out="${out}${f} ${to} ${from}"$'\n'; rc=1
    done
  done <<<"${moves}"
  out="$(printf '%s' "${out}" | _merge_note)"
  if [ -z "${out}" ]; then
    rm -f "${note}" || rc=1
  elif ! { printf '%s\n' "${out}" >"${note}.new" && mv -f "${note}.new" "${note}"; } 2>/dev/null; then
    say "${cy}the rename note could not be rewritten — it stays as it was, and the next run moves them again${c0}"
    rc=1
  fi
  unset DGO_APPS_SNAPSHOT
  _rename_unlock
  return "${rc}"
}

# ── Cloud-sandbox accommodations (GUARDED NO-OPS on a normal Windows/VPS host) ────────────────
# A Claude-Code-on-the-web / cloud sandbox differs from a laptop or VPS in two ways that break a
# plain `docker compose up --build`: a TLS-terminating egress proxy MITMs HTTPS (so pip/npm inside
# a build can't verify certs), and the host caps ulimits low. Each helper below detects that
# environment and adapts; when the tell-tale is absent (no proxy CA file, ample ulimits) it returns
# immediately and changes NOTHING — so behaviour on the laptop and the VPS is byte-for-byte the same
# as before. `dgo baseline` has always done the CA shadow; these lift it so `dgo run`/`dgo ui-map`
# are self-sufficient too. Override the CA path with PROXY_CA=… (or the legacy BASELINE_PROXY_CA).
PROXY_CA="${PROXY_CA:-${BASELINE_PROXY_CA:-/root/.ccr/ca-bundle.crt}}"

ccr_have_proxy_ca() { [ -f "${PROXY_CA}" ]; }   # true only inside a MITM-proxy sandbox

# ── Container DNS, which is a different failure from "no egress" ─────────────────────────────
# [2026-08-22] `dgo run` on a Debian host died ~22 services in, at
#     RUN pip install --no-cache-dir -r requirements.txt   ->   exit code 1
# and left 20 of 42 services up, so the console showed 2 apps instead of the full set. Measured on
# that host:
#     container ping 1.1.1.1   0% packet loss          <- the internet is reachable
#     container nslookup       connection timed out    <- names are not
#     container resolv.conf    8.8.8.8, 1.1.1.1        <- the same resolvers the HOST uses fine
# So egress works and only UDP/53 out of the bridge does not. That distinction matters: it was
# first misdiagnosed as ufw's DEFAULT_FORWARD_POLICY="DROP", which is Ubuntu's shipped default,
# had been set for a month, and cannot be the cause because ICMP crosses the same FORWARD chain.
#
# This is a PRE-FLIGHT, not a fallback. dgo does not paper over a host whose container DNS is
# broken -- it says so before spending five minutes discovering it inside a pip install. One
# behaviour on every machine; the operator fixes their host.
#
# Probed once per process and cached. Any failure to probe (no docker yet, image cannot be pulled,
# timeout) answers "not broken", so this can only ever ADD a fallback, never block a healthy host.
# ── no service may be given more CPUs than the host has ──────────────────────────────────────
# [2026-08-23] `docker compose up` ABORTS the whole bring-up on this, it does not warn:
#     range of CPUs is from 0.01 to 4.00, as there are only 4 CPUs available
# and the profiles themselves are the source. Measured against their OWN declared envelopes:
#     ci-small  requires 1 core  ->  APITOOLS_CPUS 2.0    over-subscribed
#     laptop    requires 4 cores ->  APITOOLS_CPUS 5.0    over-subscribed
#     vps 3/3.0   prod 6/6.0   wsl-10g 5/4.0              ok
# So a 4-core machine selects `laptop` correctly, and then cannot start apitools. Clamping here
# rather than editing two numbers means a profile added later cannot reintroduce it, and an .env
# carried over from a bigger machine is corrected on this one too.
# Only ever lowers a value. A host with MORE cores than the profile asks for keeps the profile's
# number, because that is a deliberate choice about how much of the box a service may take.
dgo_clamp_cpus_to_host() {
  local env_file="${REPO_ROOT}/.env" n
  [ -f "${env_file}" ] || return 0
  n="$(ncores 2>/dev/null || nproc 2>/dev/null || echo 0)"
  [ "${n:-0}" -gt 0 ] || return 0
  python3 - "${env_file}" "${n}" <<'PYCLAMP'
import io, re, sys
path, cores = sys.argv[1], float(sys.argv[2])
src = io.open(path, encoding="utf-8", errors="replace").readlines()
pat = re.compile(r"^([A-Z0-9_]*CPUS)=([0-9]+(?:\.[0-9]+)?)\s*$")
changed = []
for k, ln in enumerate(src):
    m = pat.match(ln.rstrip())
    if not m:
        continue
    key, val = m.group(1), float(m.group(2))
    if val > cores:
        src[k] = "%s=%g" % (key, cores) + ln[len(ln.rstrip()):]
        changed.append("%s %g -> %g" % (key, val, cores))
if changed:
    io.open(path, "w", encoding="utf-8").writelines(src)
    print("clamped to %g core(s): %s" % (cores, ", ".join(changed)))
PYCLAMP
}


dgo_container_dns_broken() {
  [ -n "${DGO_DNS_PROBED:-}" ] && return "${DGO_DNS_BROKEN:-1}"
  export DGO_DNS_PROBED=1 DGO_DNS_BROKEN=1
  [ -n "${DGO_ASSUME_DNS_OK:-}" ] && return 1
  command -v docker >/dev/null 2>&1 || return 1
  local img="${DGO_DNS_PROBE_IMAGE:-busybox:latest}"
  timeout 60 docker run --rm "${img}" nslookup deb.debian.org >/dev/null 2>&1 && return 1
  # A second look before believing it: the probe image may simply be unpullable.
  timeout 30 docker run --rm "${img}" true >/dev/null 2>&1 || return 1
  export DGO_DNS_BROKEN=0
  return 0
}


# Extra `docker build` flags for a proxied sandbox: share the HOST network (so the build can reach an
# egress proxy bound to host loopback — `docker compose build` can't do this, which is why the serial
# build shells out to `docker build`), and pass the proxy as the predefined proxy build-args that
# apt/pip/npm honour. Echoes a flag string (word-split by the caller); empty off-cloud → no change.
ccr_proxy_build_flags() {
  # [2026-08-23] --network host is needed for TWO reasons, and only one of them is a proxy.
  # The other is a host whose DEFAULT BRIDGE has no egress (docker0 pings but cannot open
  # TCP/443 or UDP/53), where the build must borrow the host's network to reach PyPI/npm at
  # all. Widening ccr_build_serial's gate alone was not enough: the flag is emitted HERE, so
  # without this the serial build ran with no --network at all and still died on
  #     ERROR: Could not find a version that satisfies the requirement fastapi==0.115.6
  # There is no proxy to pass build-args for in that case, so the flag is emitted alone.
  if ! ccr_have_proxy_ca; then
    dgo_container_dns_broken && printf -- '--network host'
    return 0
  fi
  local p="${HTTPS_PROXY:-${https_proxy:-}}"
  printf -- '--network host'
  [ -n "$p" ] && printf -- ' --build-arg https_proxy=%s --build-arg http_proxy=%s --build-arg HTTPS_PROXY=%s --build-arg HTTP_PROXY=%s' "$p" "$p" "$p" "$p"
}
# A Dockerfile RUN that flips Debian apt sources http→https. A strict egress proxy only tunnels
# HTTPS/CONNECT, so plain-HTTP apt gets 403; baked into shadowed debian/node bases so every apt in a
# build FROM them uses https (works transparently, or via the proxy build-args + host network above).
CCR_APT_HTTPS_RUN='RUN for f in /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources; do [ -f "$f" ] && sed -i "s#http://deb.debian.org#https://deb.debian.org#g; s#http://security.debian.org#https://security.debian.org#g" "$f" || true; done; true'

# Docs page describing Claude-Code-on-the-web environments + network policies.
CCR_WEB_DOCS="https://code.claude.com/docs/en/claude-code-on-the-web"
# Printed when a base image can't be pulled in the cloud sandbox — almost always the environment's
# network policy blocking container image registries / layer CDNs (Docker Hub, GHCR), which dgo
# cannot work around. `dgo run` turns this into a fast, clear failure instead of a cryptic deep-in-
# the-build CDN error. Sets CCR_REGISTRY_BLOCKED so the caller can stop before the doomed build.
ccr_egress_hint() {
  [ "${CCR_REGISTRY_BLOCKED:-0}" = 1 ] && return 0   # print once
  CCR_REGISTRY_BLOCKED=1
  bad "cannot pull base images — this environment's network policy is blocking container image"
  bad "registries / layer CDNs (Docker Hub, GHCR). dgo can't build without them."
  bad "Fix: recreate this Claude Code web environment with a network policy that ALLOWS container"
  bad "registries, then re-run. Docs: ${CCR_WEB_DOCS}   (Windows/VPS are unaffected.)"
}

# ccr_pull_base <image> — pull one base image and, when the pull fails, say WHY in docker's own words (DGO-1017).
# The pull's stderr used to go to /dev/null and every failure was read as the network policy (ccr_egress_hint), so
# «no space left on device» sent the reader to recreate a cloud environment. Now a full disk is the disk, with its
# free space and the path (and sets CCR_DISK_FULL so `dgo run` stops with that); a network or registry error is the
# egress hint, as before; anything else is docker's own last line. Returns the pull's status.
ccr_pull_base() {
  local b="$1" err rc=0 root free last
  err="$(docker pull "$b" 2>&1 >/dev/null)" || rc=$?      # `|| rc=$?`: a bare call under `set -e` must not exit here
  [ "${rc}" -eq 0 ] && return 0
  last="$(printf '%s\n' "${err}" | grep . | tail -1 | cut -c1-200)" || true
  if printf '%s' "${err}" | grep -qiE 'no space left on device|ENOSPC'; then
    CCR_DISK_FULL=1
    root="$(docker info --format '{{.DockerRootDir}}' 2>/dev/null)" || true; root="${root:-/var/lib/docker}"
    free="$(df -Ph "${root}" 2>/dev/null | awk 'NR == 2 {print $4}')" || true
    bad "cannot fetch base $b: the disk is full — ${free:-?} free at ${root} (docker: no space left on device)"
  elif printf '%s' "${err}" | grep -qiE 'repository does not exist|manifest unknown|permission denied'; then
    # neither the disk nor the network: a mistyped FROM, a missing tag, a socket this user may not use
    warn "cannot fetch base $b: ${last}"
  elif printf '%s' "${err}" | grep -qiE 'dial tcp|i/o timeout|timed? ?out|connection (refused|reset)|no such host|x509|certificate|tls|proxyconnect|unexpected EOF|net/http|toomanyrequests|unauthorized|denied|forbidden|(^|[^0-9])403([^0-9]|$)'; then
    warn "cannot fetch base $b: ${last}"
    ccr_egress_hint
  else
    warn "cannot fetch base $b: ${last:-docker pull failed (exit ${rc})}"
  fi
  return "${rc}"
}

# The base images this office builds from, one per line: every FROM of every Dockerfile the RENDERED
# compose project builds (it names each build's context and file, so no list of directories can go
# stale — the old one globbed production/ and development/, which the platform-OS refactor removed,
# and from then on only n8n was shadowed), multi-stage builder bases included, stage names and
# `scratch` not; plus the n8n image, whose FROM is an ARG and is pinned by N8N_VERSION.
# Ends with `|| true`: callers run under `set -euo pipefail` and an empty list is a legitimate answer.
ccr_bases() {
  { dcx config --format json 2>/dev/null | python3 -c '
import json, os, re, sys
for s in json.load(sys.stdin).get("services", {}).values():
    b = s.get("build") or {}
    text = b.get("dockerfile_inline") or ""
    if not text and b.get("context"):
        try: text = open(os.path.join(b["context"], b.get("dockerfile") or "Dockerfile"), encoding="utf-8").read()
        except OSError: pass
    stages = {"scratch"}
    for m in re.finditer(r"^FROM\s+(?:--\S+\s+)*(\S+)(?:\s+AS\s+(\S+))?", text, re.M | re.I):
        if m.group(1) not in stages and "$" not in m.group(1): print(m.group(1))
        if m.group(2): stages.add(m.group(2))
' 2>/dev/null; echo "n8nio/n8n:$(read_env N8N_VERSION)"; } | sort -u || true
}

# Re-tag each base image with the proxy CA injected, so every `FROM` in a build inherits trust
# (no product Dockerfile is edited). Handles debian/slim, alpine, and the hardened n8nio/n8n image.
# NO-OP when no proxy CA is present. Shared by dgo run / ui-map / baseline.
ccr_shadow_bases() {
  ccr_have_proxy_ca || return 0
  local ca="${PROXY_CA}" sdir; sdir="$(mktemp -d)"; cp "$ca" "${sdir}/ccr-ca.crt"
  local CAP=/etc/ssl/certs/ca-certificates.crt RAW=/usr/local/share/ca-certificates/ccr-proxy.crt
  local ENVS="ENV PIP_CERT=${CAP} REQUESTS_CA_BUNDLE=${CAP} SSL_CERT_FILE=${CAP} NODE_EXTRA_CA_CERTS=${CAP} GIT_SSL_CAINFO=${CAP} CURL_CA_BUNDLE=${CAP} npm_config_cafile=${CAP}"
  local bases n=0 b; bases="$(ccr_bases)"
  # n8n's base ALONE means the compose half did not answer (a render that failed, an engine not up
  # yet): every office builds first-party images. Said, because "shadowed only n8n" and "shadowed
  # everything" print the same nothing, and that is how every other build once lost the proxy CA
  # (issues/ccr-shadow-bases-lost-its-base-list-in-the-layout-refactor.yaml).
  [ "$(printf '%s\n' "${bases}" | grep -c .)" -gt 1 ] \
    || warn "could not derive the base images from the compose project — only n8n's base will trust the proxy CA, and every other build will fail on TLS"
  for b in $bases; do
    docker image inspect "$b" >/dev/null 2>&1 || ccr_pull_base "$b" || { warn "skipping the shadow of $b"; continue; }
    if printf '%s' "$b" | grep -qiE 'alpine'; then
      printf 'FROM %s\nCOPY ccr-ca.crt %s\nRUN cat %s >> %s 2>/dev/null || true\nENV NODE_EXTRA_CA_CERTS=%s npm_config_cafile=%s SSL_CERT_FILE=%s GIT_SSL_CAINFO=%s\n' "$b" "$RAW" "$RAW" "$CAP" "$RAW" "$RAW" "$RAW" "$RAW" > "${sdir}/Dockerfile"
    elif printf '%s' "$b" | grep -qiE 'n8nio/n8n'; then
      # hardened image: no shell/apk to merge the CA into the system bundle → point node/npm/git
      # straight at the copied CA file (NODE_EXTRA_CA_CERTS is additive over the built-in roots).
      printf 'FROM %s\nCOPY ccr-ca.crt %s\nENV NODE_EXTRA_CA_CERTS=%s SSL_CERT_FILE=%s npm_config_cafile=%s GIT_SSL_CAINFO=%s CURL_CA_BUNDLE=%s\nUSER node\n' "$b" "$RAW" "$RAW" "$RAW" "$RAW" "$RAW" "$RAW" > "${sdir}/Dockerfile"
    else
      # A slim base may carry NO ca-certificates at all (node:24-bookworm-slim: no /etc/ssl, no
      # update-ca-certificates). Installing it is then a circle — apt reaches deb.debian.org over
      # https through the intercepting proxy and cannot verify the proxy's certificate without the
      # very CA it is installing — so apt is handed the copied proxy CA for that one install
      # (Acquire::https::CAInfo). And the step FAILS when no bundle came out of it: the old form
      # ended in `|| true`, so a base with no bundle shadowed "successfully", every build FROM it
      # pointed NODE_EXTRA_CA_CERTS at a file that did not exist, and bina-ds died in corepack with
      # SELF_SIGNED_CERT_IN_CHAIN (measured 2026-10-15). update-ca-certificates folds
      # /usr/local/share/ca-certificates/*.crt into the bundle itself, so the proxy CA is in it.
      printf 'FROM %s\nCOPY ccr-ca.crt %s\n%s\nRUN set -e; mkdir -p /etc/ssl/certs; if ! command -v update-ca-certificates >/dev/null 2>&1; then apt-get -o Acquire::https::CAInfo=%s update && apt-get -o Acquire::https::CAInfo=%s install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*; fi; update-ca-certificates; test -s %s\n%s\n' "$b" "$RAW" "$CCR_APT_HTTPS_RUN" "$RAW" "$RAW" "$CAP" "$ENVS" > "${sdir}/Dockerfile"
    fi
    # The shadow takes the base's TAG. A base pinned `name:tag@sha256:…` (gate G15) is shadowed FROM that digest —
    # the pinned content — and named `name:tag`, since no tag can carry a digest. Each pinned base whose shadow WAS
    # built is listed in CCR_SHADOWED_PINS, and ccr_build_serial drops only those digests from a FROM, so the FROM
    # finds this shadow; a pinned base whose shadow failed keeps its digest, and its build fails where it is, pinned.
    # shellcheck disable=SC2046,SC2086 — proxy flags are intentionally word-split; empty off-cloud.
    if docker build $(ccr_proxy_build_flags) -q -t "${b%@*}" -f "${sdir}/Dockerfile" "${sdir}" >/dev/null 2>&1; then
      n=$((n+1)); [ "${b}" = "${b%@*}" ] || CCR_SHADOWED_PINS="${CCR_SHADOWED_PINS:-} ${b}"
    else
      warn "shadow build failed for ${b}"
    fi
  done
  rm -rf "${sdir}"
  [ "$n" -gt 0 ] && log "proxy CA → CA-shadowed ${n} base image(s) so in-container pip/npm/git trust it"
  return 0
}

# n8n-postgres requests a high nofile ulimit (compose default hard 262144). A sandbox host may cap
# the hard limit far lower; docker then REFUSES TO START the container ("operation not permitted
# setting rlimit"), which aborts the whole `up`. When the host hard limit is below the request,
# export a capped PG_NOFILE_* for this process so compose asks for something the kernel allows.
# NO-OP when the host limit already meets the request or reports "unlimited" (normal laptop/VPS).
# `--notice`: said as a `[dgo]` line on stderr (dcx's callers parse its stdout and its first other stderr line),
# where `dgo run` and the baseline keep their warning in the run's own log.
ccr_clamp_nofile() {
  local notice=""; [ "${1:-}" = --notice ] && notice=1
  local hard; hard="$(ulimit -Hn 2>/dev/null)"
  case "${hard}" in ''|unlimited|*[!0-9]*) return 0 ;; esac
  local want="${PG_NOFILE_HARD:-262144}"; case "${want}" in *[!0-9]*) want=262144 ;; esac
  if [ "${hard}" -lt "${want}" ]; then
    export PG_NOFILE_HARD="${hard}"
    local soft="${PG_NOFILE_SOFT:-1024}"; [ "${soft}" -gt "${hard}" ] && soft="${hard}"
    export PG_NOFILE_SOFT="${soft}"
    if [ -n "${notice}" ]; then
      echo "[$(cli_name)] host nofile hard limit ${hard} < requested ${want} → PG_NOFILE_HARD=${hard} for this command" >&2
    else
      warn "host nofile hard limit ${hard} < requested ${want} → PG_NOFILE_HARD=${hard} for this run (else n8n-postgres won't start)"
    fi
  fi
  return 0
}

# browser42's base is DIGEST-PINNED (cloakhq/cloakbrowser@sha256:…), so the CA-shadow could not retag
# it to trust a MITM proxy: its build failed on a proxied sandbox and, because compose builds during
# `up`, aborted the WHOLE bring-up. Since DGO-2540 every third-party base is pinned so (gate G15):
# ccr_shadow_bases shadows a pinned base FROM its digest under its tag, and ccr_build_serial builds from
# Dockerfiles whose FROMs name that tag. A compose build (dcx build, its fallback) still reads the digest.
#
# This used to drop the `browser42` compose profile. That profile is GONE — it was a second switch
# for whether the app runs, underneath platform.state.yaml, and it silently produced an app that
# was enabled, compiled in, routed, and had no containers (gate G22). browser42 now ships
# `enabled: false` like every other gallery app, so a plain `dgo run` never builds it and the
# sandbox needs no accommodation.
#
# Kept as a WARNING rather than deleted: if an operator enables browser42 on a proxied host they
# should be told why the build is about to fail, instead of silently having their choice reverted.

# Free GiB available on the writable filesystem (0 if it can't be read).
ccr_disk_avail_gb() { df -P "${REPO_ROOT}" 2>/dev/null | awk 'NR==2{print int($4/1048576)}' || echo 0; }

# ccr_room_before <svc> — between serial builds, under CCR_DISK_MIN_GB (default 6) free: the build cache above its cap
# goes back (disk_reclaim --cache, DGO_BUILD_CACHE_GB). Not `docker builder prune -f`, which frees dangling cache
# only: on 2026-11-30 the Dell's take of batch 177 rebuilt every image here, the cache grew to 45 GB of reclaimable
# layers, `/` reached 100% and took the CI runners with it while this branch pruned nothing.
ccr_room_before() {
  [ "$(ccr_disk_avail_gb)" -lt "${CCR_DISK_MIN_GB:-6}" ] || return 0
  warn "low disk ($(ccr_disk_avail_gb) GiB free) → the build cache above its cap goes back before ${1}"
  disk_reclaim --cache
}

# Build the first-party images ONE AT A TIME (proxied envs only), via `docker build --network host`
# so their `apt-get`/`pip`/`npm` reach a host-loopback egress proxy (`docker compose build` can't set
# the network, and a strict proxy rejects plain-HTTP apt with 403 — the shadowed bases already switch
# apt to https). Serial also avoids the concurrent-npm OOM ("Exit handler never called") on a small
# host, and between builds it gives back the build cache above its cap whenever free disk dips below
# CCR_DISK_MIN_GB (default 6; ccr_room_before) so the disk doesn't fill to 100%. Returns non-zero if any build failed.
# NO-OP off-cloud (the caller's normal parallel `docker compose build --pull` path stays as-is).
#
# WHICH services get built is not a list anyone maintains: it is every service the compiled compose
# gives a `build:`. It used to be CCR_FIRSTPARTY_BUILD, thirteen names typed by hand in this file —
# which meant layer 0 named thirteen layer-3 apps (gate G31), and meant adding an app silently
# excluded it from the serial build until someone remembered to come back here. `homepage` needed a
# comment explaining its absence; now it is absent because it has no `build:`, which is the actual
# reason. Pass explicit service names to override.
ccr_build_serial() {
  # [2026-08-23] Runs for TWO reasons now, not one. The original was a proxied cloud
  # sandbox. The second is a host whose DEFAULT BRIDGE has no egress: measured on
  # portable-ubuntu, a docker0 container pings 1.1.1.1 but cannot open TCP/443 or UDP/53,
  # while the stack's own user-defined network reaches both. Nothing the platform RUNS
  # notices, because every service is on traefik-network -- only `docker build`, which
  # uses docker0, fails, ~22 services deep inside a pip install.
  # Building over the host network is not a workaround for a broken host: it is the
  # same choice this function already makes for the proxy case, for the same reason
  # (`docker compose build` cannot set a build network, which is why this shells out).
  ccr_have_proxy_ca || dgo_container_dns_broken || return 0
  deploy_ledger_gate build || return 1     # it builds without dcx, so it asks the ledger itself (G90)
  local svcs="$*" rc=0
  log "proxied env → building first-party images serially (host network, proxy-aware apt)${svcs:+: ${svcs}}"
  # Resolve each service's build context/dockerfile/image/args from the merged compose config once.
  # The parser goes in a tempfile: `cmd | python3 - <<PY` would give python the HEREDOC as stdin, not
  # the piped JSON — so load the script from a file and let the pipe be stdin.
  local pyf; pyf="$(mktemp)"
  cat > "${pyf}" <<'PY'
import sys, json, shlex
try: data = json.load(sys.stdin)
except Exception: sys.exit(0)
services = data.get("services", {}) or {}
# No explicit selection = every service the COMPILED compose says is built from source. The
# `if not b: continue` below is what excludes prebuilt images, so the set needs no hand-kept list.
sel = sys.argv[1].split() if len(sys.argv) > 1 and sys.argv[1].strip() else list(services)
for s in sel:
    svc = services.get(s, {})
    b = svc.get("build")
    if not b: continue
    if isinstance(b, str): ctx, df, args = b, "Dockerfile", {}
    else:
        ctx = b.get("context", "."); df = b.get("dockerfile", "Dockerfile"); args = b.get("args", {}) or {}
    if isinstance(args, list):
        args = {k: v for a in args for k, _, v in [a.partition("=")]}
    img = svc.get("image") or ("digital-office-" + s)
    argflags = " ".join("--build-arg " + shlex.quote("%s=%s" % (k, v)) for k, v in args.items())
    # a second build context (compose `additional_contexts`: a platform file an app builds in, e.g. the office's
    # one door for a Python app) goes with it, or `COPY --from=<name>` finds nothing
    ctxs = (b.get("additional_contexts") or {}) if isinstance(b, dict) else {}
    if isinstance(ctxs, list):
        ctxs = {k: v for a in ctxs for k, _, v in [a.partition("=")]}
    argflags += "".join(" --build-context " + shlex.quote("%s=%s" % (k, v)) for k, v in ctxs.items())
    print("\t".join([s, img, ctx, df, argflags]))
PY
  local specs; specs="$( dcx config --format json 2>/dev/null | python3 "${pyf}" "$svcs" 2>/dev/null || true)"
  rm -f "${pyf}"
  # [2026-08-23] THIS FALLBACK CANNOT CARRY THE HOST-NETWORK ACCOMMODATION, and that is not
  # fixable by adding a flag: `docker compose build` has no per-service --network, which is the
  # whole reason the loop below shells out to `docker build` instead. So on a host whose default
  # bridge has no egress, this path builds with no working network and dies on package
  # downloads. It says so now rather than reporting a plain "build failed" ten minutes later.
  if [ -z "${specs}" ]; then
    warn "could not resolve build specs (python/compose) — falling back to compose build"
    if dgo_container_dns_broken; then
      warn "  ...and this host has NO container egress on the default bridge. compose build"
      warn "  cannot be given --network host, so package downloads will fail. Fix the spec"
      warn "  resolution (python3 + dcx config --format json) rather than trusting this build."
    fi
    dcx build ${svcs} || rc=1
    return "$rc"
  fi
  local pflags; pflags="$(ccr_proxy_build_flags)"
  local s img ctx df argflags imgs="" t0 h0; t0="$(date +%s)"; h0="$(build_head)"
  while IFS=$'\t' read -r s img ctx df argflags; do
    imgs="${imgs} ${img}"
    [ -n "$s" ] || continue
    ccr_room_before "${s}"
    # Behind the proxy a base pinned by digest is the shadow ccr_shadow_bases made under the base's TAG: a FROM naming
    # the digest would skip it for the registry's copy, which cannot trust the proxy, and the build dies on TLS. So the
    # build reads a copy of its Dockerfile whose FROM lines name the tag for each base in CCR_SHADOWED_PINS — its
    # shadow was built FROM the digest, so it is the pinned content still. Any other digest stays as written, and so
    # does every Dockerfile off the proxy (a host whose bridge has no egress builds over the host network as it is).
    local dfile="${ctx}/${df}" pin sedx=""
    for pin in ${CCR_SHADOWED_PINS:-}; do
      grep -qsF "${pin}" "${dfile}" && sedx="${sedx}s#${pin//./\\.}#${pin%@*}#g;"
    done
    if ccr_have_proxy_ca && [ -n "${sedx}" ]; then
      dfile="$(mktemp)"
      sed -E "/^[[:space:]]*[Ff][Rr][Oo][Mm][[:space:]]/ { ${sedx} }" "${ctx}/${df}" > "${dfile}"
    fi
    # shellcheck disable=SC2086 — pflags/argflags are intentionally word-split.
    if docker build ${pflags} ${argflags} -t "${img}" -f "${dfile}" "${ctx}"; then ok "built ${s}"; else bad "build failed: ${s}"; rc=1; fi
    [ "${dfile}" = "${ctx}/${df}" ] || rm -f "${dfile}"
  done <<EOF
${specs}
EOF
  # shellcheck disable=SC2086 — image refs; built by `docker build`, so they carry no compose label to be found by
  images_record "${t0}" "${h0}" ${imgs}
  docker builder prune -f >/dev/null 2>&1 || true   # reclaim intermediate layers before bring-up
  return "$rc"
}

# ready_images — a first `dgo run` fetches the images this very commit was published with, instead of building them
# (DGO-3804; scripts/ready-images.py says which). 0: they are here and the rest was built, so the run's `up` builds only
# what is still missing; 1: nothing was fetched, and the run builds as it always did. Only for an office with no container and no data yet — a
# live one builds in its own order (build_in_turn) — and only an image this machine does not have is fetched; one that
# does not come (not published yet, no way to the registry, another processor) is built with the rest.
ready_images() {
  local cfg names have_not="" n plan pulls build="" src tag users arch dir i=0 got=0 t0 held=0
  [ -z "${DGO_BUILD_HERE:-}" ] || return 1
  office_holds_data || held=$?
  [ "${held}" = 1 ] || return 1
  t0="$(date +%s)"; cfg="$(mktemp)" || return 1
  if ! dcx config --format json > "${cfg}" 2>/dev/null; then rm -f "${cfg}"; return 1; fi
  names="$(python3 -c 'import json,sys
for v in (json.load(open(sys.argv[1])).get("services") or {}).values():
    if isinstance(v, dict) and v.get("build") and v.get("image"): print(v["image"])' "$(npath "${cfg}")" 2>/dev/null | tr -d '\r' | sort -u)" || names=""
  for n in ${names}; do docker image inspect "${n}" >/dev/null 2>&1 || have_not="${have_not} ${n}"; done
  plan="$([ -z "${have_not}" ] || ROOT="$(npath "${REPO_ROOT}")" HAVE_NOT="${have_not}" python3 "$(npath "${REPO_ROOT}/scripts/ready-images.py")" < "${cfg}" 2>/dev/null | tr -d '\r')" || plan=""
  rm -f "${cfg}"
  pulls="$(sed -n 's/^PULL //p' <<< "${plan}")"
  [ -n "${pulls}" ] || return 1
  build="$(sed -n 's/^BUILD *//p' <<< "${plan}")"
  arch="$(docker version --format '{{.Server.Arch}}' 2>/dev/null)" || return 1
  dir="$(mktemp -d)" || return 1
  say "fetching this version's ready images ($(wc -l <<< "${pulls}" | tr -d ' ')); what was not published is built here"
  while read -r src tag users; do
    i=$((i + 1))
    ( docker pull -q "${src}" >/dev/null 2>&1 \
        && [ "$(docker image inspect --format '{{.Architecture}}' "${src}" 2>/dev/null)" = "${arch}" ] \
        && docker tag "${src}" "${tag}" >/dev/null 2>&1 && : > "${dir}/${i}" ) &
  done <<< "${pulls}"
  wait
  i=0
  while read -r src tag users; do
    i=$((i + 1))
    if [ -e "${dir}/${i}" ]; then got=$((got + 1)); else build="${build} ${users}"; fi
  done <<< "${pulls}"
  rm -rf "${dir}"
  if [ "${got}" = 0 ]; then say "  none is published for this version: building them here"; return 1; fi
  # one at a time where the machine has no room for a bake (DGO-4086). One that fails is `up`'s to build again, alone:
  # going back to a full `--build` would build again every image that was just fetched
  if [ -n "$(build_turn_why)" ]; then
    for n in ${build}; do dcx build "${n}" || say "  ${n} did not build — the bring-up tries it once more"; done
  # shellcheck disable=SC2086 — service names
  elif [ -n "${build// /}" ] && ! dcx build ${build}; then say "  what was not published did not build — the bring-up tries it once more"; fi
  say "  ${got} fetched: $(( $(date +%s) - t0 ))s"
}

# ── ONE IMAGE AT A TIME, ON A MACHINE WITHOUT THE ROOM FOR ALL OF THEM (DGO-4086) ───────────────────
# `up --build` hands every image to ONE parallel bake. A version that changes every app is then ~30 builds at once: on
# 2026-12-23 EXW (2 cores, 8 GB, three client sites beside the office) went to load 497, the kernel killed what it could
# and the server answered nobody for ten minutes, twice; Examplef's 16 GB free went to 0 under three databases. The bake
# cannot be stopped between two images, so a small machine builds them here, before `up` touches a container.
#
# build_turn_why → why THIS engine builds in turn, or nothing where it has the room for a bake. Asked of the ENGINE, not
# of the host: the MacBook has ten cores and its engine four. DGO_BUILD_TURNS=1|0 chooses for one command.
build_turn_why() {
  case "${DGO_BUILD_TURNS:-}" in 0) return 0 ;; 1) echo "DGO_BUILD_TURNS=1"; return 0 ;; esac
  local cores="" mem="" free vol
  read -r cores mem <<<"$(docker info --format '{{.NCPU}} {{.MemTotal}}' 2>/dev/null)" || true
  case "${cores}" in ''|*[!0-9]*) ;; *) [ "${cores}" -gt 4 ] || { echo "${cores} cores"; return 0; } ;; esac
  case "${mem}" in ''|*[!0-9]*) ;; *) [ "${mem}" -ge 12000000000 ] || { echo "$(( mem / 1048576 )) MB of memory"; return 0; } ;; esac
  free="$(disk_free_gb --engine)"
  [ -z "${free}" ] || [ "${free}" -ge 30 ] || { echo "${free} GiB free"; return 0; }
  vol="$(wsl_volume)"; free="$(wsl_volume_gib "${vol}")"      # under WSL, the drive that disk is a file on (build_turn_short)
  [ -z "${free}" ] || [ "${free}" -ge 30 ] || echo "${free} GiB free on ${vol%% *}:"
  return 0
}

# build_turn_specs [service…] → per image `up --build` would build, tab-separated: a service, the image's name, the sum
# of its build definition (with a «+» when it takes args), and what it is built from (context, Dockerfile, second
# contexts). Every service with a `build:`, or the named ones and what they depend on (BUILD_TURN_NAMED=1: the named
# alone, for a caller that pulled the others — follow.sh images_build); one line for services that build one image from
# one definition.
build_turn_specs() {
  _dcx_run config --format json 2>/dev/null | python3 -c '
import hashlib, json, os, sys
d = json.load(sys.stdin); svcs = d.get("services") or {}
want, todo = set(), sys.argv[1:] or list(svcs)
while todo:
    s = todo.pop()
    if s in want or s not in svcs: continue
    want.add(s)
    if os.environ.get("BUILD_TURN_NAMED") != "1": todo += list(svcs[s].get("depends_on") or {})
seen = set()
for s in sorted(want):
    b = svcs[s].get("build")
    if not b: continue
    img = svcs[s].get("image") or "%s-%s" % (d.get("name") or "", s)
    key = (img, json.dumps(b, sort_keys=True))
    if key in seen: continue
    seen.add(key)
    ctx = b.get("context") or "."
    more = [c for c in (b.get("additional_contexts") or {}).values() if ":" not in c]
    print("\t".join([s, img, hashlib.sha256(key[1].encode()).hexdigest()[:16] + ("+" if b.get("args") else ""), ctx,
                     os.path.join(ctx, b.get("dockerfile") or "Dockerfile")] + more))
' "$@"
}

# build_turn_short → the disk that has no room for one more image, in words; nothing where both have it. Two disks: the
# engine's own (DGO_BUILD_ROOM_GB, 4), and under WSL the Windows drive that disk is a file on, which the engine cannot see
# fill (the HP, 2026-12-23: 808 GB free inside while C: went from 20 to 9). More is asked of the drive
# (DGO_BUILD_ROOM_HOST_GB, 8): from a container its reading is minutes old, and Windows itself stops on a full C:.
build_turn_short() {   # [--engine: the engine's own disk alone]
  local need="${DGO_BUILD_ROOM_GB:-4}" host="${DGO_BUILD_ROOM_HOST_GB:-8}" free vol
  free="$(disk_free_gb --engine)"
  if [ -n "${free}" ] && [ "${free}" -lt "${need}" ]; then echo "${free} GiB free, ${need} wanted"; return 0; fi
  [ "${1:-}" != --engine ] || return 0
  vol="$(wsl_volume)"; free="$(wsl_volume_gib "${vol}")"
  if [ -n "${free}" ] && [ "${free}" -lt "${host}" ]; then
    echo "${vol%% *}: has ${free} GiB free, ${host} wanted — the Windows drive that holds this distro's disk"
  fi
}

# build_turn_low → 0 while one of them is short, even after the build cache went back (the caller's `short` says which;
# its `emptied`: all of the cache went, in this run).
# What goes back to a Windows drive may be read only minutes later: it is still short then, and the run stops, the safe way.
build_turn_low() {
  short="$(build_turn_short)"; [ -n "${short}" ] || return 1
  DGO_BUILD_CACHE_GB=2 disk_reclaim --cache
  short="$(build_turn_short)"; [ -n "${short}" ] || return 1
  # still short on the engine's own disk: all of the cache, once in a run. Slower builds after it, and room for them: at
  # EXW (2026-12-29) the way back ended only once 4.47 GB of it had gone by hand (DGO-4655). Not for a Windows drive,
  # which gets nothing back from it in time; not before every image, or a way back with no room would build each one cold
  [ -z "${emptied}" ] && [ -n "$(build_turn_short --engine)" ] || return 0
  emptied=1; docker builder prune -af >/dev/null 2>&1 </dev/null || true
  short="$(build_turn_short)"; [ -n "${short}" ] || { say "the whole build cache went back: there is room for the next image"; return 1; }
}

# build_turn_keep <service> <image> <sum> <paths, tab-separated> → 0: the name is on an image that was built from exactly
# what the checkout holds now, by the builds' own proof (scripts/version.py made); 1: none here is known to be. Never
# stale_images' answer: it reads running containers and some suffixes only, so a changed requirements.txt is «current».
build_turn_keep() {
  local -a path=(); local made was
  IFS=$'\t' read -ra path <<<"$4"
  made="$( cd "${REPO_ROOT}" && python3 "$(npath "${REPO_ROOT}/scripts/version.py")" made --service "$1" --image "$2" \
             --sum "$3" -- "${path[@]}" 2>/dev/null )" || made=""
  [ -n "${made}" ] || return 1
  was="$(docker image inspect -f '{{.Id}}' "$2" 2>/dev/null)" || was=""
  [ "${made}" != "${was}" ] || return 0
  [ -z "${was}" ] || [ "${DGO_ALLOW_ROLLBACK:-}" = 1 ] || build_turn_hold "${was}" "$2"
  docker tag "${made}" "$2" >/dev/null 2>&1 || return 1
  [ -z "${was}" ] || back="${back}$2 ${was}"$'\n'
}

# build_turn_clean <commit> <paths, tab-separated> → 0 while these paths hold exactly what the commit holds
build_turn_clean() {
  local -a path=(); IFS=$'\t' read -ra path <<<"$2"
  git -C "${REPO_ROOT}" diff --quiet "$1" -- "${path[@]}" 2>/dev/null || return 1
  [ -z "$(git -C "${REPO_ROOT}" ls-files --others --exclude-standard -- "${path[@]}" 2>/dev/null || echo unread)" ]
}

# build_in_turn <why> [the run's words…] → 0: every image was built from this checkout, and `up` needs no --build;
# 1: a build failed, the others were made; 28 (ENOSPC): the room ran out, the names went back to the images of before,
# and the caller must END there: its `up` would recreate the office half on the new code.
# With no room, an image proven to be this code's is used as it is, so an office with a full disk can still be brought
# up. A ROLLBACK (DGO_ALLOW_ROLLBACK) takes every proven image FIRST: the earlier ones are dangling by then, and giving
# room back deletes them. It never stops for room, as disk_admit: going back is how the office stays what it was.
build_in_turn() {
  local why="$1" specs s img sum paths was clean out st rc=0 n=0 kept=0 total t0 h0 t1 left="" back="" short="" held="" emptied="" back_to="${DGO_ALLOW_ROLLBACK:-}"
  local -a named=() imgs=() proof=(); shift
  while [ $# -gt 0 ]; do          # the services among the words, read as image_refresh reads them
    case "$1" in
      -t|--timeout|--wait-timeout|--scale|--pull|--exit-code-from|--attach|--no-attach) shift; [ $# -gt 0 ] && shift ;;
      -*) shift ;;
      *) named+=("$1"); shift ;;
    esac
  done
  deploy_ledger_gate build || return 1       # it builds without dcx, so it asks the ledger itself (G90)
  compose_admit build || return 28
  specs="$(build_turn_specs ${named[@]+"${named[@]}"} 2>/dev/null)" \
    || { bad "the compiled services could not be read — nothing was built"; return 1; }
  [ -n "${specs}" ] || return 0
  if [ "${back_to}" = 1 ]; then
    total="$(grep -c . <<<"${specs}")"
    while IFS=$'\t' read -r s img sum paths <&3; do
      if build_turn_keep "${s}" "${img}" "${sum}" "${paths}"; then kept=$(( kept + 1 ))
      else left="${left}${s}"$'\t'"${img}"$'\t'"${sum}"$'\t'"${paths}"$'\n'; fi
    done 3<<<"${specs}"
    [ "${kept}" = 0 ] || say "going back: ${kept} of ${total} images are the ones built from this code, still here"
    specs="${left%$'\n'}"; kept=0
    [ -n "${specs}" ] || return 0
  fi
  total="$(grep -c . <<<"${specs}")"; t0="$(date +%s)"; h0="$(build_head)"
  # what a build says is read for «no space left»: kept in memory where it can be, off the disk that may be the full one
  out="$(mktemp -p /dev/shm 2>/dev/null || mktemp 2>/dev/null)" || out=/dev/null
  say "this machine builds its images one at a time (${why}): ${total} to check, what runs keeps running meanwhile"
  while IFS=$'\t' read -r s img sum paths <&3; do
    n=$(( n + 1 ))
    if build_turn_low && [ "${back_to}" != 1 ]; then
      if build_turn_keep "${s}" "${img}" "${sum}" "${paths}"; then kept=$(( kept + 1 )); continue; fi
      build_turn_stop; return 28
    fi
    was="$(docker image inspect -f '{{.Id}}' "${img}" 2>/dev/null)" || was=""
    [ -z "${was}" ] || [ "${back_to}" = 1 ] || build_turn_hold "${was}" "${img}"
    clean=""; ! build_turn_clean "${h0}" "${paths}" || clean=1
    t1="$(date +%s)"
    _dcx_run build "${s}" </dev/null 2>&1 | tee "${out}"; st="${PIPESTATUS[0]}"
    if [ "${st}" = 0 ]; then
      say "image ${n}/${total}: ${s} — $(( $(date +%s) - t1 ))s"
      # the proof a later run asks for (build_turn_keep): the same commit's content before the build and after it
      [ -z "${clean}" ] || build_turn_clean "${h0}" "${paths}" || clean=""
      imgs+=("${img}"); proof+=(--proof "${img}=${clean:+${sum}}")
      [ -z "${was}" ] || back="${back}${img} ${was}"$'\n'
    else
      bad "build failed: ${s}"; rc=1
      # a build that filled the disk itself: by its own words, or by what is free before anything is given back
      if [ "${back_to}" != 1 ]; then
        short="$(build_turn_short)"
        if [ -n "${short}" ] || grep -qi 'no space left on device' "${out}"; then build_turn_stop; return 28; fi
      fi
    fi
  done 3<<<"${specs}"
  [ "${out}" = /dev/null ] || rm -f "${out}"
  [ "${kept}" = 0 ] || say "${kept} of ${total} images were already built from this code and were not built again"
  [ "${#imgs[@]}" = 0 ] || images_record "${t0}" "${h0}" "${proof[@]}" "${imgs[@]}"
  return "${rc}"
}
build_turn_stop() {   # build_in_turn's own ending (it reads its s, n, total, out, short, back and held): the names go back, and it is said
  local name id lost="" ref
  [ "${out}" = /dev/null ] || rm -f "${out}"
  while read -r name id; do
    [ -z "${name}" ] || docker tag "${id}" "${name}" >/dev/null 2>&1 || lost="${lost} ${name}"
  done <<<"${back}"
  bad "no room to build ${s} (image ${n} of ${total}): ${short:-the build itself said the disk was full}. The office was NOT brought up on the new images: free space (\`./$(cli_name) machine storage\`), then run it again"
  [ -z "${lost}" ] || bad "these names stay on the image built now, their earlier one is gone:${lost}"
  # each name is back on its image, so this run's own second names are not needed; one an earlier run left may be the
  # only name of what a container runs on, and stays
  [ -n "${lost}" ] || for ref in ${held}; do docker rmi "${ref}" >/dev/null 2>&1 </dev/null || true; done
}

# THE IMAGE A BUILD REPLACES KEEPS A NAME OF ITS OWN until the office is judged on the new one (DGO-4655). Docker 29's
# containerd store deletes an image once its last name moves, even while a container runs on it: at EXW (29.1.3,
# 2026-12-29) a take that ran out of room could give no name back, and its rollback had to build the office again. The
# tag is one the declared cleanup keeps (machine/prune.py TURN_TAG), and carries the office's project, for two offices
# on one engine share their images' names. While a take is open (follow.sh writes TAKING before its merge) a held name
# neither moves nor goes, whoever runs: a take's later stage, or a session's `dgo run` beside it. Outside one it moves on
# to what this build replaces, except while a container still has the held image: that is what runs here now.
build_turn_tag() { printf 'rollback-turn-%s' "$(office_project)"; }
build_turn_open() { grep -q '^TAKING=.' "${REPO_ROOT}/data/follow/state" 2>/dev/null; }
build_turn_hold() {   # <image id> <its name>; adds the name it gives to build_in_turn's `held`
  local base="${2##*/}" name; name="${2%"${base}"}${base%%:*}:$(build_turn_tag)"
  if docker image inspect -f '{{.Id}}' "${name}" >/dev/null 2>&1; then
    build_turn_open && return 0
    [ -z "$(docker ps -aq --filter "ancestor=${name}" 2>/dev/null)" ] || return 0   # -a: an app asleep on demand too
  fi
  if docker tag "$1" "${name}" >/dev/null 2>&1; then held="${held:-} ${name}"
  else say "${cy}the image ${2} is on now could not be kept for a way back${c0}"; fi
}
build_turn_drop() {   # the names of build_turn_hold go; an image nothing else names goes with its own
  local ref tag; tag="$(build_turn_tag)"
  while read -r ref; do
    case "${ref}" in *":${tag}") docker rmi "${ref}" >/dev/null 2>&1 </dev/null || true ;; esac
  done < <(docker image ls --format '{{.Repository}}:{{.Tag}}' 2>/dev/null)
}

# stale_images — the RUNNING containers whose image is OLDER than the files it was built from, one
# "service (age)" per line. The sibling of stale_containers above, and the answer to a different
# question: a bring-up WITHOUT --build re-creates a container and runs the OLD code, so nothing in
# the files or in `docker ps` shows the drift (eng-013, instance 3 — measured 2026-10-11: project-pln
# 32.6h behind its sources, bina-ds 26.6h, computers 11.5h). Build contexts are read from the APP
# composes, because the compiled .generated/compose.yml does not carry them (measured: 0 services
# there, 36 in the apps).
# It is the IMAGE's time that is compared, never the container's (DGO-1356): a container re-created today
# from an image of last week is new, and comparing it hid exactly the case this exists for — measured
# 2026-11-05 on the Dell, dgo-carry created 11-04 from an image of 10-31, before the relay its checkout had.
# ONLY THE SERVICES THIS OFFICE DECLARES (its compiled config, as filemount_refresh asks): a container of an app the
# office has since disabled still runs and its sources still move, and «rebuild it» cannot work for it — handed to
# `dgo run` by a take, its one name failed the whole rebuild (vps1, 2026-11-12: «no such service: chat», chat disabled
# and its 10-17 container still up; none of the 13 stale services was rebuilt, DGO-1848). dgo status says such a
# container already, as «declared off, yet RUNNING». A config that cannot be read keeps every row: the run that follows
# then fails loudly, as before, never a silent «nothing is stale».
stale_images() {
  local rows declared row out=()
  rows="$(_stale_image_rows)" || return 0
  [ -n "${rows}" ] || return 0
  declared=" $(_dcx_run config --services 2>/dev/null | tr -d '\r' | tr '\n' ' ')"
  if [ -z "${declared// /}" ]; then echo "${rows}"; return 0; fi
  while IFS= read -r row; do
    [[ "${declared} " == *" ${row%% *} "* ]] && out+=("${row}")
  done < <(printf '%s\n' "${rows}" | grep -oE '[^ ]+ \([0-9]+h\)')
  [ "${#out[@]}" -eq 0 ] || echo "${out[*]}"
}

# _stale_image_rows — stale_images' measurement: every running compose service with a build context, "svc (Nh) …"
_stale_image_rows() {
  ( cd "${REPO_ROOT}" && python3 - <<'PY'
import datetime, os, pathlib, re, subprocess, glob
try:
    import yaml
except Exception:
    raise SystemExit(0)
ctx_by_svc = {}
for f in glob.glob('apps/*/docker-compose.yml') + glob.glob('platform-base/*/docker-compose.yml'):
    try:
        cfg = yaml.safe_load(open(f, encoding='utf-8')) or {}
    except Exception:
        continue
    for svc, node in (cfg.get('services') or {}).items():
        b = (node or {}).get('build')
        c = b.get('context') if isinstance(b, dict) else (b if isinstance(b, str) else None)
        if c:
            ctx_by_svc.setdefault(svc, (pathlib.Path(f).parent / str(c)).resolve())
out = subprocess.run(['docker', 'ps', '--format',
                      '{{.Label "com.docker.compose.service"}}'], capture_output=True, text=True).stdout
running = {s for s in out.split() if s}
SUF = ('.py', '.js', '.mjs', '.ts', '.tsx', '.sh', '.json', '.css', '.html', '.go', '.yaml', '.yml')
rows = []
for svc, ctx in sorted(ctx_by_svc.items()):
    if svc not in running or not ctx.is_dir():
        continue
    newest = 0.0
    for root, dirs, files in os.walk(ctx):
        # a Go module of its own inside the app's folder (its core/, DGO-4043) is compiled into dgo: no image copies it
        if 'go.mod' in files and pathlib.Path(root) != ctx:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in ('node_modules', '.git', '__pycache__', 'dist', 'build', 'vendor')]
        for f in files:
            if f.endswith(SUF) or f == 'Dockerfile':
                try:
                    newest = max(newest, os.path.getmtime(os.path.join(root, f)))
                except OSError:
                    pass
    if not newest:
        continue
    name = subprocess.run(['docker', 'ps', '-q', '--filter', f'label=com.docker.compose.service={svc}',
                           '--format', '{{.Names}}'], capture_output=True, text=True).stdout.split()
    if not name:
        continue
    image = subprocess.run(['docker', 'inspect', '-f', '{{.Image}}', name[0]],
                           capture_output=True, text=True).stdout.strip()
    # An image that names the commit it was built from (org.opencontainers.image.revision: the line's ready-made
    # images, scripts/ci/push-images.sh) is current while its context holds what that commit holds. A take's merge
    # rewrites the files, and so their times, never what they hold: every image a take pulled read «older than its
    # sources» and was built again (the reader, DGO-2123).
    rev = subprocess.run(['docker', 'image', 'inspect', '-f',
                          '{{index .Config.Labels "org.opencontainers.image.revision"}}', image],
                         capture_output=True, text=True).stdout.strip() if image else ''
    if re.fullmatch(r'[0-9a-f]{40}', rev) and subprocess.run(
            ['git', 'diff', '--quiet', rev, '--', str(ctx)], capture_output=True).returncode == 0 and not subprocess.run(
            ['git', 'ls-files', '--others', '--exclude-standard', '--', str(ctx)],
            capture_output=True, text=True).stdout.strip():
        continue
    created = subprocess.run(['docker', 'image', 'inspect', '-f', '{{.Created}}', image],
                             capture_output=True, text=True).stdout.strip() if image else ''
    if not created:
        continue
    try:
        img = datetime.datetime.fromisoformat(created.replace('Z', '+00:00')).timestamp()
    except ValueError:
        continue
    if newest > img:
        rows.append(f"{svc} ({round((newest - img) / 3600)}h)")
if rows:
    print(' '.join(rows))
PY
  )
}

# stale_image_services — the same, the service names alone (what `dgo run <svc…>` takes).
stale_image_services() {
  stale_images | sed -E 's/ \([0-9]+h\)//g'
}

# image_drift — the RUNNING containers whose image is NOT the one their tag points at now, one
# "<container><TAB><tag>" per line (a tab, because a tag carries '/' and ':' and a space would split
# it). The third way a container runs what the files no longer are, and the one neither sibling sees:
# stale_containers reads compose's own dry run (a changed DECLARATION) and stale_images reads the build
# contexts' mtimes (SOURCES newer than the container) — while a rebuild nobody replaced is invisible to
# both, because the tag moved to a new image id and the container kept running the old one. Every file
# on disk then says the fix is in and the browser is served the old code (eng-013 instance 3, the shape
# that hit this office 2026-11-02: the bring-up moved the tags and nothing re-created the consumers).
# The engine holds both halves, so nothing here is a list: a container's `.Image` is the id it was
# CREATED from and `.Config.Image` is the reference it asked for — resolve that reference now, and a
# difference IS "the tag moved and no re-create followed it".
#
# Silent, on purpose, about the two shapes that are NOT this drift:
#   - a reference pinned to a DIGEST (`…@sha256:…`, a `Config.Image` carrying the '@'): a pinned image
#     has no moving tag, so a difference means the digest was re-pulled and whatever DECLARED it is
#     what gets re-created — reported here it would be a permanent false alarm on a healthy container;
#   - an UNTAGGED local image (`Config.Image` is `<none>`): a build nobody named has nothing to have
#     moved away from, and every re-create of it would report forever.
# A reference the engine no longer holds answers nothing and is skipped: that is an image GONE (the
# container still runs it, which `docker ps` shows), not a tag that moved. Reads only — no restart, no
# prune, no write; `dgo status` prints what this finds and nothing acts on it by itself.
image_drift() {
  local ids
  ids="$(docker ps -q 2>/dev/null || true)"
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086  # container ids are hex from the engine, never a word needing quotes
  docker inspect --format '{{.Name}}|{{.Image}}|{{.Config.Image}}' ${ids} 2>/dev/null | python3 -c '
import subprocess, sys
tags = {}
for line in sys.stdin:
    name, _, rest = line.strip().partition("|")
    running, _, ref = rest.partition("|")
    if not name or not running or not ref:
        continue
    if "@" in ref or ref.startswith("<none>") or ref.endswith(":<none>"):
        continue
    if ref not in tags:
        tags[ref] = subprocess.run(["docker", "image", "inspect", "-f", "{{.Id}}", ref],
                                   capture_output=True, text=True).stdout.strip()
    now = tags[ref]
    if now and now != running:
        print(name.lstrip("/") + "\t" + ref)
' 2>/dev/null || true
}

# _dbx_containers — every RUNNING container as one JSON line: its name, its labels, and the networks it
# is attached to with each network's aliases/DNS names. The engine's own answer to "what talks, and
# where", and the one input the two readers below share. `.Config.Env` is deliberately NOT asked for:
# labels and network membership are all this needs, and an environment is where the secrets are — so a
# fixture of this output can be kept, read and handed to a test without redacting anything.
_dbx_containers() {
  local ids
  ids="$(docker ps -q 2>/dev/null || true)"
  [ -n "${ids}" ] || return 0
  # shellcheck disable=SC2086  # container ids are hex from the engine, never a word needing quotes
  docker inspect --format '{"name":{{json .Name}},"labels":{{json .Config.Labels}},"networks":{{json .NetworkSettings.Networks}}}' \
    ${ids} 2>/dev/null || true
}

# shared_hosts — a Host(…) that a container of ANOTHER compose project claims while this office's
# containers claim it too, one "<host><TAB><container> <container>…" per line.
#
# The edge reads every container on the engine that sits on a network THE EDGE ITSELF is on, so a
# hostname is not owned by whoever declared it: two stacks answering one host means traefik picks the
# winner by router priority, and half the requests go somewhere nobody meant (measured on this office:
# a neighbouring stack's `network` container claimed `Host(network.localhost)` that way, apps/office-
# routes/AGENT.md). Nothing here is a list of hosts — the claims are the containers' own
# `traefik.http.routers.<name>.rule` labels, which is the compiled form of every app.json's routing.
#
# WHY ONLY A FOREIGN PROJECT (do not "fix" this back into "one host, two containers"). Two containers
# of THIS office on one host is the office's own design, measured here on 2026-11-04, and every
# host-only rule below would fire on all of it:
#   - `console-hp` owns `Host(console.localhost)` outright, and bina-ds, bina-claude, browser42,
#     project-pln each add `Host(console.localhost) && PathPrefix(/a/<alias>/…)` — that IS how the
#     console frames an app in a tile. Traefik's priority is the rule's length, so the prefix wins
#     where it applies; nothing is ambiguous, and the old advice ("give this office's app a host of its
#     own") would be wrong.
#   - `n8n-hp` holds `Host(n8n.localhost)` and `n8n-webhook-hp` holds
#     `Host(n8n.localhost) && (PathPrefix(/webhook/…) || …)` — the deliberate split in
#     apps/n8n/AGENT.md ("/webhook/ is answered by n8n-webhook").
# The finding is the one the note in `dgo status` describes: ANOTHER STACK's router owning a host this
# office also serves. The compose project is the engine's own answer to "whose container is this", so
# the office's own project (derived from the deployment, never a list) is simply the majority answer,
# and only a claim from a different one is reported.
#
# Precise about three more things, each one measured:
#   - only containers on a network the edge is ALSO on count; a container elsewhere is never read by
#     traefik, so its Host(…) is not a routing rule at all and reporting it is a false alarm;
#   - `traefik.enable=false` means "not this edge's", so its routers do not exist even on the edge's
#     network;
#   - only `traefik.http.routers.*.rule` — the legacy `traefik.frontend.rule` format is not a router
#     this traefik builds, and a `!Host(…)` EXCLUDES a host rather than claiming it.
# No edge container at all means nothing routes: the answer is empty, exit 0 — a check that cannot run
# must not accuse anybody. Reads only.
shared_hosts() {
  _dbx_containers | python3 -c '
import json, re, sys

rows = []
for line in sys.stdin:
    try:
        d = json.loads(line)
    except ValueError:
        continue
    rows.append((str(d.get("name") or "").lstrip("/"), d.get("labels") or {}, d.get("networks") or {}))

EDGE = re.compile(r"^traefik(-[A-Za-z0-9_]+)?$")
edge_nets = set()
for name, labels, nets in rows:
    svc = labels.get("com.docker.compose.service") or ""
    if svc == "traefik" or EDGE.match(name):
        edge_nets |= set(nets)
if not edge_nets:
    sys.exit(0)

QUOTES = "`" + chr(39) + chr(34)
HOST = re.compile(r"(?<!!)Host\(\s*[" + QUOTES + r"]([^" + QUOTES + r"]+)[" + QUOTES + r"]\s*\)")

claims = {}
project_of = {}
for name, labels, nets in rows:
    project_of[name] = labels.get("com.docker.compose.project") or "(no-compose-project)"
    if not (set(nets) & edge_nets):
        continue
    if str(labels.get("traefik.enable", "true")).strip().lower() == "false":
        continue
    for key, val in labels.items():
        if not (key.startswith("traefik.http.routers.") and key.endswith(".rule")):
            continue
        for host in HOST.findall(str(val)):
            host = host.strip()
            if host:
                claims.setdefault(host.lower(), set()).add(name)

for host in sorted(claims):
    who = claims[host]
    if len(who) > 1 and len({project_of[n] for n in who}) > 1:
        print(host + "\t" + " ".join(sorted(who)))
' 2>/dev/null || true
}

# shared_names — a NAME more than one container answers to on the SAME network, when at least one of
# them belongs to ANOTHER compose project, one "<name><TAB><container> <container>…" per line.
#
# Docker's DNS does not refuse a duplicate: two containers registered under one name on one network are
# round-robined, so every other call lands in the other office. It is the sharp end of the fleet's own
# naming: this engine carries a second stack with containers of its own, and a container name two
# containers answer to is a docker name, not a thing anybody declared twice.
# The names are the engine's: the container's own name, its per-network ALIASES and docker's DNSNames.
#
# WHY A FOREIGN PROJECT ONLY, same reason as shared_hosts above: inside one stack a shared name is
# usually deliberate — a webhook worker and its web process, a service and the stand-in that takes one
# path — and the round-robin is then the design. What is never a design is this office's app answering
# a name another stack's container also holds: that is a call landing in someone else's office.
# A name held in two DIFFERENT networks is not a finding at all — DNS never crosses that boundary —
# so the comparison is per network, always. Reads only.
shared_names() {
  _dbx_containers | python3 -c '
import json, sys

per_net = {}
project_of = {}
for line in sys.stdin:
    try:
        d = json.loads(line)
    except ValueError:
        continue
    name = str(d.get("name") or "").lstrip("/")
    if not name:
        continue
    labels = d.get("labels") or {}
    project_of[name] = labels.get("com.docker.compose.project") or "(no-compose-project)"
    for net, cfg in (d.get("networks") or {}).items():
        cfg = cfg or {}
        names = {name}
        names |= set(cfg.get("Aliases") or [])
        names |= set(cfg.get("DNSNames") or [])
        for n in names:
            if n:
                per_net.setdefault(net, {}).setdefault(n, set()).add(name)

for net in sorted(per_net):
    for n in sorted(per_net[net]):
        who = per_net[net][n]
        if len(who) > 1 and len({project_of[c] for c in who}) > 1:
            print(n + "\t" + " ".join(sorted(who)))
' 2>/dev/null || true
}
