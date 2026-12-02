#!/usr/bin/env bash
# g72-shadow.sh — G72's test selector in SHADOW (DGO-2582, plans/ci-wheel.yaml wci-203/204; the owner's msg 2171:
# «שינויים קטנים יעלו מאוד מהר ע"י שבודקים באמת מה שרלוונטי»). G72 runs every one of its ~457 tests on every proof:
# about 10 of a proof's 18–30 minutes (175–177, 2026-11-30). Measured on lane-2's recording, a small change needs 1–13.
#
# What it does, after the slow lane, and never instead of it — nothing is skipped here:
#   1. which tests `dgo ci py-affected` would have run for HEAD, measured from the record G72 made on the last green
#      (what each test that passed there READ, scripts/ci/trace/sitecustomize.py) — or ALL, and why;
#   2. every test the slow lane saw FAIL that this selection would have skipped: a MISS, the one number that has to stay
#      at zero before any selection is trusted to skip anything;
#   3. this run's record kept under HEAD, for the proof after it once HEAD is green (the newest ten kept).
#
#   bash scripts/ci/g72-shadow.sh <the slow lane's log>
#
# Environment: G72_TRACE_DIR (the run's traces and record.json, plane-tests-lint.py), G72_TRACE_ENV (whose records
# compare: the Python's `python3 -V` unless set), G72_RECORDS (where records are kept; default ~/.cache/dgo-g72-records on the runner), DGO_BIN (a built dgo;
# else built here from packaging/dgo). Exit 0 always: a shadow says, and decides nothing.
set -uo pipefail
export PYTHONIOENCODING=utf-8 PYTHONUTF8=1   # a test's path may be Hebrew; Windows' python would die printing it (G10)

log="${1:-}"
trace="${G72_TRACE_DIR:-}"
store="${G72_RECORDS:-${HOME}/.cache/dgo-g72-records}"
envname="${G72_TRACE_ENV:-$(python3 -V 2>&1)}"      # the slow lane records with the same Python
tmp="$(mktemp -d)"
trap 'rm -rf "${tmp}"' EXIT

say() { printf 'G72 shadow: %s\n' "$*"; }

if [ -z "${log}" ] || [ ! -f "${log}" ]; then say "no slow-lane log to read — nothing measured"; exit 0; fi
head="$(git rev-parse HEAD 2>/dev/null || true)"
green="$(git rev-parse -q --verify 'refs/remotes/origin/green/dgo-stable^{commit}' 2>/dev/null || true)"
mkdir -p "${store}" 2>/dev/null || true

# the tests, as G72 finds them
python3 - > "${tmp}/tests.txt" 2>"${tmp}/discover.err" <<'PY'
import importlib.util, pathlib
repo = pathlib.Path(".").resolve()
spec = importlib.util.spec_from_file_location("g72", repo / "scripts" / "refactor" / "plane-tests-lint.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)
for t in g.discover(repo):
    print(t.relative_to(repo).as_posix())
PY
total="$(grep -c . "${tmp}/tests.txt" 2>/dev/null || echo 0)"
if [ "${total}" = 0 ]; then say "G72's tests could not be listed ($(head -c 200 "${tmp}/discover.err")) — nothing measured"; exit 0; fi

# 1. the selection, from the last green's record
dgo="${DGO_BIN:-}"
if [ -z "${dgo}" ]; then
  dgo="${tmp}/dgo"
  (cd packaging/dgo && CGO_ENABLED=0 go build -o "${dgo}" .) >"${tmp}/build.log" 2>&1 \
    || { say "dgo could not be built ($(tail -1 "${tmp}/build.log")) — nothing measured"; dgo=""; }
fi
record=""
[ -n "${green}" ] && [ -f "${store}/${green}.json" ] && record="${store}/${green}.json"
sel="ALL"
why="no dgo to ask"
if [ -n "${dgo}" ]; then
  sel="$("${dgo}" ci py-affected --tests "${tmp}/tests.txt" --inputs "${record}" --env "${envname}" 2>"${tmp}/why.txt")"
  why="$(sed 's/^G72: //' "${tmp}/why.txt" | tail -1)"
fi
if [ -z "${record}" ]; then why="no record of the last green (${green:0:9}) here — ${why}"; fi
printf '%s\n' "${sel}" > "${tmp}/selected.txt"
if grep -qx ALL "${tmp}/selected.txt"; then
  say "would run ALL ${total} — ${why}"
  picked="${total}"
else
  picked="$(grep -c . "${tmp}/selected.txt" || true)"
  say "would run ${picked} of ${total} — ${why}"
  sed 's/^/  would run  /' "${tmp}/selected.txt"
fi

# 2. misses: a red the selection would have skipped
# a failing TEST's line, at whatever indent gates.sh gives a gate's output — not a failing gate's own line («FAIL  name»)
grep -oE '^[[:space:]]+FAIL[[:space:]]+[^[:space:]]+\.(py|sh|mjs)([[:space:]]|$)' "${log}" | awk '{print $2}' | sort -u > "${tmp}/failed.txt"
misses=0
if ! grep -qx ALL "${tmp}/selected.txt"; then
  while IFS= read -r t; do
    [ -n "${t}" ] || continue
    if ! grep -qxF "${t}" "${tmp}/selected.txt"; then
      say "MISS ${t} failed here and would have been skipped"
      misses=$((misses + 1))
    fi
  done < "${tmp}/failed.txt"
fi
say "${misses} miss(es); $(grep -c . "${tmp}/failed.txt" || true) red test(s) in the slow lane; ${picked} of ${total} would have run"

# 3. this run's record, under HEAD
if [ -n "${trace}" ] && [ -f "${trace}/record.json" ] && [ -n "${head}" ]; then
  cp "${trace}/record.json" "${store}/${head}.json" 2>/dev/null \
    && say "the record of $(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["packages"]))' \
         "${store}/${head}.json" 2>/dev/null || echo "?") passing test(s) kept as ${head:0:9}"
  # shellcheck disable=SC2012 — names are commit hashes
  ls -t "${store}"/*.json 2>/dev/null | tail -n +11 | xargs -r rm -f
else
  say "no record made in this run (G72_TRACE_DIR unset or empty) — the next proof measures from nothing"
fi
exit 0
