#!/usr/bin/env bash
#: login-family — one sign-in family for every app of the office:  ./dgo <app> login [status|<mail>|code <code>|cancel]
#:
#: THE OWNER'S STANDARD (msg 3410, DGO-2951): «זה אמור להיות חלק מהסטנדרט שלנו שכל יישום צריך שיהיה לו את ה-4
#: ערוצים אז ה-cli צריך לאפשר login <mail>, login status, login code <code>, etc». An app whose only way in is a
#: person on its screen is an app no agent and no automation can bring back after a sign-out — and a sign-out is
#: the one failure that stops an app dead (DGO-1430: the group bot stood still 48 hours).
#:
#: THE FAMILY, named once here and asked of every wrapped app by G108:
#:   login                 what this app's way in is, and what the family can do for it here
#:   login status          is it signed in, as whom, and since when          (GET  /v1/login)
#:   login <mail>          start a sign-in for that address                  (POST /v1/login)
#:   login code <code>     hand the vendor's code to the app                 (POST /v1/login/code)
#:   login cancel          abandon a sign-in in flight                      (POST /v1/login/cancel)
#:
#: HOW AN APP ANSWERS. The app's own adapter implements the four doors; an app that cannot drive a step says WHY in
#: its answer (`"step": "code", "supported": false, "why": "…"`) and this script prints that reason — never a success
#: it did not have. `--json` prints the adapter's answer as it came.
#: Exit: 0 the step happened · 3 not signed in (status) · 4 the vendor/this app cannot drive that step · 1 no answer.
set -uo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
. "${REPO_ROOT}/scripts/lib.sh"
case "${1:-}" in -h|--help) sed -n 's/^#: //p' "${BASH_SOURCE[0]}"; exit 0 ;; esac

APP="${1:?login-family: the app}"; shift
JSON=0
ARGS=()
for a in "$@"; do case "$a" in
  --json) JSON=1 ;;
  -h|--help) sed -n 's/^#: //p' "${BASH_SOURCE[0]}"; exit 0 ;;
  *) ARGS+=("$a") ;;
esac; done
STEP="status"; WHAT=""
case "${#ARGS[@]}" in
  0) STEP="usage" ;;
  1) case "${ARGS[0]}" in
       status|usage|cancel) STEP="${ARGS[0]}" ;;
       *) STEP="start"; WHAT="${ARGS[0]}" ;;
     esac ;;
  *) case "${ARGS[0]}" in
       code) STEP="code"; WHAT="${ARGS[1]}" ;;
       *) echo "login: «${ARGS[*]}» is not a step — login <mail> | login code <code> | login status | login cancel" >&2; exit 2 ;;
     esac ;;
esac

# The adapter's four doors, as one request each. In the app's own container, as `status` asks its health: no address
# and no key leaves the office, and an instance's adapter is the instance's (`bbox` sets DGO_INSTANCE_ID, DGO-1920).
CONTAINER="${DGO_INSTANCE_ID:-${APP}}"
call() {   # call <METHOD> <path> [body] → the adapter's answer on stdout
  local method="$1" path="$2" body="${3:-}"
  local args=(-X "$method" -sS -m 20 -H 'content-type: application/json')
  [ -n "$body" ] && args+=(-d "$body")
  # THE APP'S OWN ACTION TOKEN, read inside its container from the file its entrypoint wrote
  # (agent-contract.md: never an .env value, never a shell argument). The doors of /v1 are behind it like every
  # other door — a family that is asked without it is refused, and a refusal is not an answer about the sign-in.
  dcx exec -T "${CONTAINER}" sh -c 'tok=""; for f in "${AGENT_TOKEN_FILE:-}" /data/api-token /state/api-token; do
      [ -n "$f" ] && [ -r "$f" ] && { tok="$(cat "$f")"; break; }; done
    if [ -n "$tok" ]; then curl -H "authorization: Bearer $tok" "$@"; else curl "$@"; fi' -- "${args[@]}" "http://127.0.0.1:3091${path}" 2>/dev/null
}

say_json() { printf '%s\n' "$1"; }

# One step's answer, as a person reads it: what happened, or WHY this app cannot drive that step (never a success it
# did not have). Exit 4 is «this vendor/this app cannot drive that step» — a fact about the product, not a failure
# of the office, and the reason is printed with it.
step_said() {   # step_said <answer> <what it would have said> — returns/prints, never exits: the caller decides
  local ans="$1" said="$2" ok why
  # a step happened only when the adapter SAYS so (`"ok": true`). An adapter too old to know the door answers
  # something else — a 404 body, or nothing — and that is never read as a success (measured 2026-12-06: an old
  # adapter answered the not-found page and this printed «started a sign-in»).
  ok="$(printf '%s' "$ans" | python3 -c "import json,sys;d=json.load(sys.stdin);print('yes' if isinstance(d,dict) and d.get('ok') is True else 'no')" 2>/dev/null)"
  why="$(printf '%s' "$ans" | python3 -c "import json,sys;d=json.load(sys.stdin);print((d.get('why') or d.get('how') or '') if isinstance(d,dict) else '')" 2>/dev/null)"
  if [ "$ok" = yes ]; then printf '%s\n' "$said"; return 0; fi
  printf '%s: %s\n' "${APP}" "${why:-this app cannot drive that step (the adapter did not say «ok»)}" >&2
  return 4
}
field() { printf '%s' "$1" | python3 -c "import json,sys;d=json.load(sys.stdin);print(d.get('$2','') if isinstance(d,dict) else '')" 2>/dev/null; }

if [ "$STEP" = usage ]; then
  ans="$(call GET /v1/login)"
  if [ -z "$ans" ]; then echo "login: ${APP}'s adapter does not answer — is the app up? (\`./dgo ${APP} status\`)" >&2; exit 1; fi
  if [ "$JSON" = 1 ]; then say_json "$ans"; exit 0; fi
  way="$(field "$ans" how)"; state="$(field "$ans" logged_in)"
  printf 'login — %s\n' "${APP}"
  printf '  now:      %s\n' "${state:-unknown}${way:+ — ${way}}"
  printf '  the family: login <mail> · login code <code> · login status · login cancel\n'
  printf '  this app drives: %s\n' "$(field "$ans" drives)"
  exit 0
fi

case "$STEP" in
  status)
    ans="$(call GET /v1/login)"
    [ -n "$ans" ] || { echo "login: ${APP}'s adapter does not answer — is the app up?" >&2; exit 1; }
    [ "$JSON" = 1 ] && { say_json "$ans"; exit 0; }
    python3 - "$ans" <<'PY'
import json, sys
d = json.loads(sys.argv[1])
state = d.get("logged_in")
way = d.get("method") or d.get("how") or ""
if state is True:  print(f"signed in — {way}"); sys.exit(0)
if state is False: print(f"NOT signed in — {way}"); sys.exit(3)
print(f"unknown — {way}"); sys.exit(1)
PY
    ;;
  start)
    ans="$(call POST /v1/login "{\"email\":$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1]))' "$WHAT")}")"
    [ -n "$ans" ] || { echo "login: ${APP}'s adapter does not answer — is the app up?" >&2; exit 1; }
    [ "$JSON" = 1 ] && { say_json "$ans"; exit 0; }
    step_said "$ans" "started a sign-in for ${WHAT}"; exit $?
    ;;
  code)
    ans="$(call POST /v1/login/code "{\"code\":$(python3 -c 'import json,sys;print(json.dumps(sys.argv[1]))' "$WHAT")}")"
    [ -n "$ans" ] || { echo "login: ${APP}'s adapter does not answer — is the app up?" >&2; exit 1; }
    [ "$JSON" = 1 ] && { say_json "$ans"; exit 0; }
    step_said "$ans" "handed the code to ${APP}"; exit $?
    ;;
  cancel)
    ans="$(call POST /v1/login/cancel '{}')"
    [ -n "$ans" ] || { echo "login: ${APP}'s adapter does not answer — is the app up?" >&2; exit 1; }
    [ "$JSON" = 1 ] && { say_json "$ans"; exit 0; }
    step_said "$ans" "abandoned the sign-in in flight"; exit $?
    ;;
esac
