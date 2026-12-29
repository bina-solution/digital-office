#!/usr/bin/env bash
# test_tasks_help.sh — `tasks --help` (and `help`, and a run with no words) names EVERY verb tasks.py takes.
#
# The defect (DGO-4077): the help printed one line and no verb. A session that guessed `tasks priority DGO-3876 high`
# was answered «unknown verb … see ./dgo project-pln tasks --help», read a one-line help, and filed that no verb can
# change a priority — `tasks edit DGO-12 --priority p` had been there since 2026-11-10.
#
# Proved here, with the REAL hooks/tasks in a scratch copy of the repo's layout:
#   1. `--help`, `help` and no words each print every verb of tasks.py (read from its own WRITE_VERBS, plus the read
#      verbs), so a verb added to the applier and not to the hook turns this red;
#   2. the help says how a priority is changed;
#   3. `help` later in the line is a word, never the help (`comment DGO-1 help` is a comment, `new DGO help` a name);
#   4. the bare run exits 2, `--help` and `help` exit 0.
#
#   bash apps/project-pln/test_tasks_help.sh
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
T="$(mktemp -d)"; trap 'rm -rf "${T}"' EXIT
mkdir -p "${T}/scripts" "${T}/apps/project-pln/hooks" "${T}/apps/computers" "${T}/.generated/registry"
for f in hooks/tasks where.sh outbox.py batch_files.py; do
  tr -d '\r' < "${HERE}/${f}" > "${T}/apps/project-pln/${f}"
done
cp "${HERE}/tasks.py" "${T}/apps/project-pln/tasks.py"
printf 'workspace:\n  slug: bina\n' > "${T}/apps/project-pln/bootstrap.yaml"
printf 'apps:\n  project-pln: hp-laptop\n' > "${T}/apps/computers/herd.yaml"
cat > "${T}/scripts/lib.sh" <<'EOF'
say()  { echo "[dgo] $*"; }
c0=""; c1=""; cr=""; cg=""; cy=""; DN=vps1
npath() { printf '%s' "$1"; }
read_env() { return 0; }
running() { true; }
dcx() { echo "REACHED-THE-APPLIER $*" >> "${STUB_LOG}"; return 0; }   # a help must never get here
EOF
printf '#!/usr/bin/env bash\nexit 0\n' > "${T}/dgo"; chmod +x "${T}/dgo"
export STUB_LOG="${T}/calls.log"; : > "${STUB_LOG}"
HOOK="${T}/apps/project-pln/hooks/tasks"

FAILS=0
ok()   { echo "ok   $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }

# the verbs the applier takes: its WRITE_VERBS (minus the noun `item`), and the reads
VERBS="$(python3 -I - "${HERE}/tasks.py" <<'EOF'
import re, sys
src = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r"WRITE_VERBS\s*=\s*\{([^}]*)\}", src, re.S)
if not m:
    sys.exit("WRITE_VERBS not found in tasks.py")
verbs = set(re.findall(r'"([a-z]+)"', m.group(1)))     # item is a noun of the same verbs, and is helped too
verbs |= {"list", "show", "take"}                        # the reads, and the verb main() takes but WRITE_VERBS omits
verbs |= {"flush"}                                       # the hook's own: what a lost link kept waiting
print(" ".join(sorted(verbs)))
EOF
)"
[ -n "${VERBS}" ] && ok "the applier's verbs read: ${VERBS}" || { fail "no verbs read from tasks.py"; exit 1; }

check_help() {   # <label> <args…>
  local label="$1"; shift
  local out missing=""
  out="$(bash "${HOOK}" "$@" 2>&1)"; LAST_RC=$?     # a global: this runs in the shell, so FAILS counts
  for v in ${VERBS}; do
    printf '%s\n' "${out}" | grep -E -q "tasks [a-z|]*\b${v}\b" || missing="${missing} ${v}"
  done
  [ -z "${missing}" ] && ok "${label}: every verb is named" || fail "${label}: no line names:${missing}"
  printf '%s\n' "${out}" | grep -q -- "edit DGO-12 --priority" && ok "${label}: says how a priority is changed" \
    || fail "${label}: does not say how a priority is changed"
}

# the other direction: a verb the help NAMES (`./dgo project-pln tasks <verb>[|<verb>…]`) must be one the applier takes —
# the help that sent a session to `tasks priority` is the very defect, turned round
NAMED="$(bash "${HOOK}" --help 2>&1 | sed -n 's|^ *\./dgo project-pln tasks \([a-z|]*\).*|\1|p' | tr '|' '\n' | sort -u)"
BAD=""
for w in ${NAMED}; do case " ${VERBS} " in *" ${w} "*) ;; *) BAD="${BAD} ${w}" ;; esac; done
[ -n "${NAMED}" ] && [ -z "${BAD}" ] && ok "every verb the help names is one the applier takes" || fail "the help names no verb, or one that does not exist:${BAD}"

check_help "--help" --help;  [ "${LAST_RC}" = 0 ] && ok "--help exits 0" || fail "--help exits ${LAST_RC}"
check_help "help" help;      [ "${LAST_RC}" = 0 ] && ok "help exits 0" || fail "help exits ${LAST_RC}"
check_help "no words";       [ "${LAST_RC}" = 2 ] && ok "no words exits 2" || fail "no words exits ${LAST_RC}"

# 3. «help» later in the line is a word
: > "${STUB_LOG}"
bash "${HOOK}" comment DGO-1 "this needs help" >/dev/null 2>&1 || true
bash "${HOOK}" new DGO help >/dev/null 2>&1 || true
if grep -q "REACHED-THE-APPLIER" "${STUB_LOG}"; then ok "«help» as a later word still reaches the applier"
else fail "«help» as a later word printed the help instead of running"; fi
[ "$(grep -c 'REACHED-THE-APPLIER' "${STUB_LOG}")" = 2 ] && ok "both lines reached the applier" || fail "not both lines reached the applier"

# nothing above reached the applier for a help
: > "${STUB_LOG}"
bash "${HOOK}" --help >/dev/null 2>&1; bash "${HOOK}" help >/dev/null 2>&1; bash "${HOOK}" >/dev/null 2>&1 || true
[ ! -s "${STUB_LOG}" ] && ok "a help never reaches the applier" || fail "a help reached the applier"

if [ "${FAILS}" = 0 ]; then echo "test_tasks_help: all passed"; exit 0; fi
echo "test_tasks_help: ${FAILS} failed"; exit 1
