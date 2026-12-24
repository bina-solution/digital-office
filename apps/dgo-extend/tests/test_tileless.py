#!/usr/bin/env python3
"""test_tileless — an app whose screen lives in another app is a DOOR on a link, never a tile on a phone (DGO-4097).

The case: machine's readings are drawn inside computers (DGO-890, `"tile": false`), and the console draws no tile for it.
A phone draws every row of the catalog it is given, so the owner saw «מכונה» beside «מחשבים» with the same page in it.
A linked office still gets the row — its computers app reads `machine.<office>` through the link — and the flag with it.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "apps/dgo-extend"))
import catalog  # noqa: E402

ok = bad = 0


def check(what: str, cond: bool) -> None:
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print(("PASS  " if cond else "FAIL  ") + what)


ROWS = [{"app": "machine", "alias": "machine", "port": 8080, "name": "מכונה", "host": "machine.localhost", "tile": False},
        {"app": "computers", "alias": "computers", "port": 8080, "name": "מחשבים", "host": "computers.localhost"}]
doc = catalog.build({"apps": ROWS}, "hp-laptop", {"he": "א", "en": "a"}, now=1)
by = {a["alias"]: a for a in doc["apps"]}
check("the row of an app without a tile is published, for the offices that read it", "machine" in by)
check("…and says so", by.get("machine", {}).get("tile") is False)
check("an app with a tile carries no flag (a reader from before it sees the row it always saw)", "tile" not in by["computers"])


def handed(tileless, fetched=doc):
    out = catalog.reshare({"*": {}, "shared": ["hp-laptop"]}, "phone-1", "vps1", {"hp-laptop": fetched}, {"hp-laptop": 9100},
                          tileless=tileless)
    return {a["alias"]: a for s in out for a in s["apps"]}


check("handed on to an office, the row and its flag stay", handed(None).get("machine", {}).get("tile") is False)
check("handed on to a phone, the row is left out", set(handed(set())) == {"computers"})
old = {**doc, "apps": [{k: v for k, v in a.items() if k != "tile"} for a in doc["apps"]]}
check("an origin from before the flag is judged by this office's own registry", set(handed({"machine"}, old)) == {"computers"})

src = (ROOT / "apps/dgo-extend/app.py").read_text(encoding="utf-8")
check("this office's own apps are left out for a phone too", 'if phone and row.get("tile") is False:' in src)
print(f"test_tileless: {ok} passed, {bad} failed")
sys.exit(bool(bad))
