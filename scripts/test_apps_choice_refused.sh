#!/usr/bin/env bash
# test_apps_choice_refused.sh — `dgo apps enable|disable` of a part the compile refuses (a second n8n worker without
# the queue it works from) is taken back out of the state (DGO-4038): the real dgo, in a folder of its own, with the
# compiler stubbed — it is the state's one writer, and here it keeps «<app> <disposition>» lines in a file — and no docker.
#     bash scripts/test_apps_choice_refused.sh
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"; [ -n "${T}" ] || exit 1
trap 'rm -rf "${T}"' EXIT
mkdir -p "${T}/platform/manager" "${T}/bin"
cp "${HERE}/dgo" "${T}/dgo"; ln -s "${HERE}/scripts" "${T}/scripts"; : > "${T}/.env"
printf '#!/bin/sh\nexit "${ENGINE:-1}"\n' > "${T}/bin/docker"; chmod +x "${T}/bin/docker"
cat > "${T}/platform/manager/reconcile.py" <<'PY'
import os, sys
state = dict(ln.split() for ln in open("choices"))
if sys.argv[1] == "set-state":
    app, to = sys.argv[3], sys.argv[5]
    print(f"{app} is already {to} — nothing to change" if state.get(app) == to else f"{app} -> {to} (by cli)")
    state[app] = to
    open("choices", "w").writelines(f"{k} {v}\n" for k, v in state.items())
elif sys.argv[1] == "render":
    print("rendered" if not os.environ.get("REFUSE") else "compiling")
    sys.exit(os.environ.get("REFUSE") or 0)
PY
bad=0
ok() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; sed 's/^/        /' "${T}/out" "${T}/choices"; bad=1; fi; }
go() { printf 'n8n enabled\nn8n-queue disabled\n' > "${T}/choices"
       ( cd "${T}" && PATH="${T}/bin:${PATH}" ./dgo apps "$@" ) > "${T}/out" 2>&1; rc=$?; }
is() { grep -qx "$1" "${T}/choices"; }

REFUSE=$'PARTS REFUSED:\n  - n8n: worker-2 waits on worker-1' go enable n8n-worker-2
ok "a refused part: non-zero" '[ "${rc}" -ne 0 ]'
ok "…taken back" 'is "n8n-worker-2 disabled" && is "n8n enabled"'
ok "…the compiler's own words are shown" 'grep -q "worker-2 waits on worker-1" "${T}/out"'
ok "…and what was not done" 'grep -q "n8n-worker-2 not enabled" "${T}/out"'
REFUSE=$'PARTS REFUSED:\n  - x' go disable n8n n8n-queue
ok "only what this command changed is taken back" 'is "n8n enabled" && is "n8n-queue disabled" && [ "${rc}" -ne 0 ]'
REFUSE="VALIDATION FAILED: something of another app" go enable n8n-worker-2
ok "another refusal keeps the choice, as before" 'is "n8n-worker-2 enabled" && [ "${rc}" -ne 0 ]'
REFUSE= go enable n8n-queue n8n-worker-2
ok "a choice that compiles is kept" 'is "n8n-queue enabled" && is "n8n-worker-2 enabled" && [ "${rc}" -eq 0 ] && grep -q rendered "${T}/out"'
ENGINE=0 go disable n8n
ok "switched off and not stopped (an engine that does not say the project's name): non-zero, not a success" '[ "${rc}" -ne 0 ] && is "n8n disabled" && grep -q "the same command again finishes it" "${T}/out"'
exit ${bad}
