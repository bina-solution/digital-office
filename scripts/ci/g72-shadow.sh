#!/usr/bin/env bash
# g72-shadow.sh — G72's test selector in SHADOW (DGO-2582, plans/ci-wheel.yaml wci-203/204; the owner's msg 2171:
# «שינויים קטנים יעלו מאוד מהר ע"י שבודקים באמת מה שרלוונטי»). G72 runs every one of its ~457 tests on every proof:
# about 10 of a proof's 18–30 minutes (175–177, 2026-11-30). Measured on lane-2's recording, a small change needs 1–13.
#
# What it does, after the slow lane, and never instead of it — nothing is skipped here:
#   1. which tests `dgo ci py-affected` would have run for HEAD, measured from EVERY record kept here (what each test
#      that passed READ, scripts/ci/trace/sitecustomize.py; each test from the commit it passed on, red run or green)
#      — or ALL, and why — and how many of G72's seconds that selection would have cost;
#   2. every test the slow lane saw FAIL that this selection would have skipped: a MISS, the one number that has to stay
#      at zero before any selection is trusted to skip anything — read from G72's own results.json, every test's
#      verdict, since the log shows a failing gate's last eight lines (four reds of fifteen, 2026-12-10);
#   3. this run's record kept under HEAD, for the proofs after it (the newest ten kept), and one line of what was
#      measured appended to <records>/shadow.jsonl — the ledger the MISS count of wci-203 is read from
#      (scripts/ci/g72-ledger.py: every miss, the proofs since the last one, the median selection).
#
# Until 2026-12-10 it measured from the LAST GREEN's record alone. The line had no green after 12-05 03:22 and the
# store's first record is of 14:09Z that day, so every shadow since said ALL, and no record was ever read.
#
#   bash scripts/ci/g72-shadow.sh <the slow lane's log>
#
# Environment: G72_TRACE_DIR (the run's traces, record.json and results.json, plane-tests-lint.py), G72_TRACE_ENV (whose
# records compare: the Python's `python3 -V` unless set), G72_RECORDS (where records are kept; default
# ~/.cache/dgo-g72-records on the runner), DGO_BIN (a built dgo; else built here from packaging/dgo). Exit 0 always: a
# shadow says, and decides nothing.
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

# 1. the selection, from every record kept here (newest first), and what they hold
dgo="${DGO_BIN:-}"
if [ -z "${dgo}" ]; then
  dgo="${tmp}/dgo"
  (cd packaging/dgo && CGO_ENABLED=0 go build -o "${dgo}" .) >"${tmp}/build.log" 2>&1 \
    || { say "dgo could not be built ($(tail -1 "${tmp}/build.log")) — nothing measured"; dgo=""; }
fi
# shellcheck disable=SC2012 — names are commit hashes
ls -t "${store}"/*.json 2>/dev/null | grep -E '/[0-9a-f]{40}\.json$' > "${tmp}/records.txt" || true
records="$(paste -sd, "${tmp}/records.txt")"
python3 - "${envname}" "${tmp}/records.txt" > "${tmp}/held.txt" 2>/dev/null <<'PY'
import json, sys
env, files = sys.argv[1], [f for f in open(sys.argv[2], encoding="utf-8").read().splitlines() if f]
envs, usable = {}, []
for f in files:
    try:
        d = json.load(open(f, encoding="utf-8"))
    except (OSError, ValueError):
        continue
    envs[d.get("env") or "?"] = envs.get(d.get("env") or "?", 0) + 1
    if d.get("env") == env and d.get("module") == "g72" and d.get("packages"):  # the records dgo can use
        usable.append(str(d.get("head", ""))[:9])
print(len(usable))
if usable:
    print(f"{len(usable)} record(s) made with {env}, the newest {usable[0]}")
elif envs:
    print(f"none of the {sum(envs.values())} record(s) here made with {env}: "
          + ", ".join(f"{e} ×{n}" for e, n in sorted(envs.items())))
else:
    print("no record here")
PY
usable="$(sed -n 1p "${tmp}/held.txt")"; held="$(sed -n 2p "${tmp}/held.txt")"
sel="ALL"
why="no dgo to ask"
if [ -n "${dgo}" ]; then
  if sel="$("${dgo}" ci py-affected --tests "${tmp}/tests.txt" --inputs "${records}" --env "${envname}" 2>"${tmp}/why.txt")"
  then
    why="$(sed 's/^G72: //' "${tmp}/why.txt" | tail -1)"
  else  # a selector that failed selected nothing: every test, never «none» (the second reader)
    sel="ALL"; why="dgo ci py-affected failed: $(tail -1 "${tmp}/why.txt")"
  fi
fi
why="${why} (${held:-the records could not be read})"
printf '%s\n' "${sel}" > "${tmp}/selected.txt"

# the seconds each test took in this run (results.json), and the reds — from there, else from the log
results=""
[ -n "${trace}" ] && [ -f "${trace}/results.json" ] && results="${trace}/results.json"
cost_sel=""; cost_all=""; cost=""
if [ -n "${results}" ] && python3 - "${results}" "${tmp}/selected.txt" > "${tmp}/cost.txt" 2>/dev/null <<'PY'
import json, sys
res = json.load(open(sys.argv[1], encoding="utf-8"))
sel = set(open(sys.argv[2], encoding="utf-8").read().split())
every = sum(s for _v, s in res.values())
picked = every if "ALL" in sel else sum(s for t, (_v, s) in res.items() if t in sel)
print(f"{picked:.0f} {every:.0f}")
for t, (v, _s) in sorted(res.items()):
    if v == "FAIL":
        print(t)
PY
then
  read -r cost_sel cost_all < <(head -1 "${tmp}/cost.txt") || true
  tail -n +2 "${tmp}/cost.txt" > "${tmp}/failed.txt"
  reds_from="results.json"
  cost=" (~${cost_sel} s of the ${cost_all} s G72's tests took here, one at a time)"
else
  # (results.json that cannot be read is never «no red»: the log's, then)
  # a failing TEST's line, at whatever indent gates.sh gives a gate's output — not a failing gate's own line
  # («FAIL  name»); the log shows a failing gate's last lines only, so it is a floor of the reds, never their count
  grep -oE '^[[:space:]]+FAIL[[:space:]]+[^[:space:]]+\.(py|sh|mjs)([[:space:]]|$)' "${log}" | awk '{print $2}' \
    | sort -u > "${tmp}/failed.txt"
  reds_from="the log (its last lines only)"
fi

if grep -qx ALL "${tmp}/selected.txt"; then
  say "would run ALL ${total} — ${why}"
  picked="${total}"
else
  picked="$(grep -c . "${tmp}/selected.txt" || true)"
  say "would run ${picked} of ${total}${cost} — ${why}"
  sed 's/^/  would run  /' "${tmp}/selected.txt"
fi

# 2. misses: a red the selection would have skipped
: > "${tmp}/misses.txt"
if ! grep -qx ALL "${tmp}/selected.txt"; then
  while IFS= read -r t; do
    [ -n "${t}" ] || continue
    if ! grep -qxF "${t}" "${tmp}/selected.txt"; then
      say "MISS ${t} failed here and would have been skipped"
      printf '%s\n' "${t}" >> "${tmp}/misses.txt"
    fi
  done < "${tmp}/failed.txt"
fi
misses="$(grep -c . "${tmp}/misses.txt" || true)"
say "${misses} miss(es); $(grep -c . "${tmp}/failed.txt" || true) red test(s) in the slow lane (read from ${reds_from}); ${picked} of ${total} would have run"
# each red by name: the job's own log is what the release page reads (the gate lines stay on the runner), and on
# 2026-12-17 it said «1 red test(s)» and nothing could say which (8bc317441, run 50053063234)
sed 's/^/  red  /' "${tmp}/failed.txt"

# …and the line of the ledger (the newest 2000 kept)
python3 - "${store}/shadow.jsonl" "${tmp}" "${head}" "${envname}" "${usable:-0}" "${total}" "${picked}" "${why}" \
  "${reds_from}" "${cost_sel}" "${cost_all}" 2>/dev/null <<'PY' || say "the ledger could not be written (${store}/shadow.jsonl)"
import datetime, json, os, sys
ledger, tmp, head, env, usable, total, picked, why, reds_from, sel_s, all_s = sys.argv[1:]
lines = lambda n: [x for x in open(os.path.join(tmp, n), encoding="utf-8").read().splitlines() if x]
line = {"at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "head": head, "env": env,
        "records": int(usable), "total": int(total), "would_run": int(picked), "all": "ALL" in lines("selected.txt"),
        "why": why, "reds_from": reds_from, "red": lines("failed.txt"), "misses": lines("misses.txt"),
        "seconds_selected": float(sel_s) if sel_s else None, "seconds_all": float(all_s) if all_s else None}
old = open(ledger, encoding="utf-8").read().splitlines()[-1999:] if os.path.exists(ledger) else []
with open(ledger + ".new", "w", encoding="utf-8") as f:
    f.write("".join(x + "\n" for x in old) + json.dumps(line, ensure_ascii=False) + "\n")
os.replace(ledger + ".new", ledger)
PY

# 3. this run's record, under HEAD
if [ -n "${trace}" ] && [ -f "${trace}/record.json" ] && [ -n "${head}" ]; then
  cp "${trace}/record.json" "${store}/${head}.json" 2>/dev/null \
    && say "the record of $(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["packages"]))' \
         "${store}/${head}.json" 2>/dev/null || echo "?") passing test(s) kept as ${head:0:9}"
  # shellcheck disable=SC2012 — names are commit hashes
  # …never the last green's: ten red proofs before a green would have taken it (the second reader of DGO-2582's
  # records on the state volume) — kept, though every record is read now
  ls -t "${store}"/*.json 2>/dev/null | tail -n +11 | grep -vxF "${store}/${green:-none}.json" | xargs -r rm -f
else
  say "no record made in this run (G72_TRACE_DIR unset or empty) — the next proof measures from the ones before"
fi
exit 0
