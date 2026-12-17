#!/usr/bin/env python3
"""test_g72_ledger.py — the shadow's ledger read back as the plan's numbers (scripts/ci/g72-ledger.py; DGO-2582,
plans/ci-wheel.yaml wci-203; the owner's msg 2171).

    python3 scripts/test_g72_ledger.py

A ledger of five proofs: a selection with a miss, a line that cannot be read, two clean selections, an ALL, a clean
selection. Held: the miss is named with its proof; the run counts the three proofs that selected after the unreadable
line (it may have held a miss, so it breaks the run; ALL selects everything and can miss nothing, so it neither counts
nor breaks); a proof whose reds were read from the log (a floor of them) breaks it too; the medians are of the
selections only; a ledger that is missing, or empty, is said — never read as «no miss».
"""
from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import tempfile

REPO = pathlib.Path(__file__).resolve().parents[1]
LEDGER = REPO / "scripts" / "ci" / "g72-ledger.py"
fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(("PASS  " if ok else "FAIL  ") + name)
    if not ok:
        fails += 1
        for line in detail.splitlines()[-12:]:
            print("      | " + line)


def run(*args: str) -> str:
    p = subprocess.run([sys.executable, str(LEDGER), *args], capture_output=True, text=True, timeout=60)
    return f"rc={p.returncode}\n{p.stdout}{p.stderr}"


def proof(i: int, **kw) -> dict:
    d = {"at": f"2026-12-1{i}T00:00:00Z", "head": f"{i}" * 40, "total": 600, "would_run": 100, "all": False,
         "misses": [], "red": [], "seconds_selected": 200.0, "seconds_all": 2000.0, "reds_from": "results.json"}
    d.update(kw)
    return d


with tempfile.TemporaryDirectory() as d:
    tmp = pathlib.Path(d)
    f = tmp / "shadow.jsonl"
    rows = [proof(1, misses=["apps/a/test_x.py"], red=["apps/a/test_x.py"], would_run=50, seconds_selected=100.0),
            proof(2, would_run=120), proof(3, would_run=90),
            proof(4, all=True, would_run=600, seconds_selected=2000.0), proof(5, would_run=110)]
    f.write_text(json.dumps(rows[0]) + "\n{not json\n" + "".join(json.dumps(r) + "\n" for r in rows[1:]),
                 encoding="utf-8")
    out = run(str(f))
    check("the miss is named with its proof", "misses: 1" in out and "MISS apps/a/test_x.py at 111111111" in out, out)
    check("the run counts the proofs that selected after the unreadable line, not the ALL",
          "since the last miss or doubt: 3" in out, out)
    check("the medians are of the selections only (100 of 600 tests; ~200 s of 2000 s)",
          "median selection: 100 of 600 tests; ~200 s of 2000 s" in out, out)
    check("five proofs, four selected, one ALL, one line not read",
          "5 proof(s)" in out and "4 selected, 1 ran ALL" in out and "1 line(s) could not be read" in out, out)
    j = json.loads(run(str(f), "--json").split("\n", 1)[1])
    check("--json says the same", j["streak"] == 3 and len(j["misses"]) == 1 and j["would_run"] == 100
          and j["unreadable"] == 1, json.dumps(j))
    check("it says and decides nothing: exit 0", out.startswith("rc=0"), out)
    with f.open("a", encoding="utf-8") as w:
        w.write(json.dumps(proof(6, reds_from="the log (its last lines only)")) + "\n")
    out = run(str(f))
    check("a proof whose reds came from the log breaks the run: it may have hidden a miss",
          "since the last miss or doubt: 0" in out, out)
    out = run(str(tmp / "none.jsonl"))
    check("a ledger that is not there is said — no miss counted", "is not there" in out and out.startswith("rc=0"), out)
    (tmp / "empty.jsonl").write_text("", encoding="utf-8")
    out = run(str(tmp / "empty.jsonl"))
    check("an empty ledger is said — no miss counted", "has no line" in out, out)

print()
print(f"{fails} failing")
sys.exit(1 if fails else 0)
