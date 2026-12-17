#!/usr/bin/env python3
"""g72-ledger.py — what G72's selector in shadow measured, proof by proof (DGO-2582, plans/ci-wheel.yaml wci-203; the
owner's msg 2171). scripts/ci/g72-shadow.sh appends one line per proof to <records>/shadow.jsonl: what it would have
run, the slow lane's reds, the misses. This reads it back as the numbers the plan asks for:

  * every MISS — a test the full run saw FAIL that the selection would have skipped — with its proof;
  * the run of proofs since the last miss in which a selection was made and every red was read from G72's own
    results.json (ALL selects everything and can miss nothing, so it neither counts nor breaks the run; a proof whose
    reds were read from the log — a floor of them, four of fifteen once — or a line that cannot be read, may hide a
    miss, so it breaks the run): wci-203's exit is 20 such proofs in a row, and wci-401 skips nothing before it;
  * on the proofs that selected, the median of what would have run — tests and G72's seconds — against all.

    python3 scripts/ci/g72-ledger.py [<shadow.jsonl>] [--json]

The ledger is on the runner's state volume (G72_RECORDS=/state/g72-records on the Dell); without an argument it is
read from $G72_RECORDS, else from ~/.cache/dgo-g72-records. A ledger that is not there, or has no line, is said — never
read as «no miss». Exit 0 always: it says, and decides nothing.
"""
from __future__ import annotations

import json
import os
import pathlib
import statistics
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def read(path: pathlib.Path) -> tuple[list[dict | None], int]:
    """The ledger's lines in order — None where a line could not be read, kept in its place — and how many those are."""
    lines: list[dict | None] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        try:
            doc = json.loads(raw)
        except ValueError:
            doc = None
        lines.append(doc if isinstance(doc, dict) else None)
    return lines, sum(1 for d in lines if d is None)


def summary(read_lines: list[dict | None]) -> dict:
    lines = [d for d in read_lines if d is not None]
    misses = [{"at": d.get("at"), "head": d.get("head"), "test": t} for d in lines for t in d.get("misses") or []]
    selected = [d for d in lines if not d.get("all")]
    streak = 0
    for d in reversed(read_lines):
        if d is None or d.get("misses") or (not d.get("all") and d.get("reds_from") != "results.json"):
            break
        streak += 0 if d.get("all") else 1

    def median(key: str) -> float | None:
        vals = [d[key] for d in selected if isinstance(d.get(key), (int, float))]
        return statistics.median(vals) if vals else None

    return {"proofs": len(lines), "selected": len(selected), "all": len(lines) - len(selected), "misses": misses,
            "streak": streak, "would_run": median("would_run"), "total": median("total"),
            "seconds_selected": median("seconds_selected"), "seconds_all": median("seconds_all"),
            "first": lines[0].get("at") if lines else None, "last": lines[-1].get("at") if lines else None}


def main(argv: list[str]) -> int:
    as_json = "--json" in argv
    args = [a for a in argv if a != "--json"]
    store = os.environ.get("G72_RECORDS") or str(pathlib.Path.home() / ".cache" / "dgo-g72-records")
    path = pathlib.Path(args[0] if args else os.path.join(store, "shadow.jsonl"))
    if not path.is_file():
        print(f"G72 ledger: {path} is not there — no proof measured, no miss counted")
        return 0
    read_lines, bad = read(path)
    lines = [d for d in read_lines if d is not None]
    s = summary(read_lines)
    s["unreadable"] = bad
    if as_json:
        print(json.dumps(s, ensure_ascii=False))
        return 0
    if not lines:
        print(f"G72 ledger: {path} has no line — no proof measured, no miss counted")
        return 0
    print(f"G72 ledger: {s['proofs']} proof(s), {s['first']} → {s['last']}; {s['selected']} selected, {s['all']} ran ALL"
          + (f"; {bad} line(s) could not be read" if bad else ""))
    print(f"  misses: {len(s['misses'])}" + "".join(f"\n    MISS {m['test']} at {str(m['head'])[:9]} ({m['at']})"
                                                for m in s["misses"]))
    print(f"  proofs that selected, every red read from results.json, since the last miss or doubt: {s['streak']} "
          "(wci-203 asks 20 in a row before anything skips)")
    if s["selected"]:
        secs = (f"; ~{s['seconds_selected']:.0f} s of {s['seconds_all']:.0f} s of G72's test time"
                if s["seconds_selected"] is not None and s["seconds_all"] is not None else "")
        print(f"  median selection: {s['would_run']:.0f} of {s['total']:.0f} tests{secs}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
