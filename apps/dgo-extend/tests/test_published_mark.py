#!/usr/bin/env python3
"""test_published_mark.py — the colour chosen in Settings is the one the linked offices are told (DGO-3956).

Settings wrote the colour into the office's record and the link published the identity's: a linked office went on
drawing the old one.

    python3 apps/dgo-extend/tests/test_published_mark.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import identity  # noqa: E402

FAIL = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


ident, reg = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
(ident / "identity.json").write_text(json.dumps({"office": "hp", "mark": {"color": "grey", "animal": "elephant"}}))


def told(doc):
    f = reg / "office.mark.json"
    f.unlink(missing_ok=True)
    if doc is not None:
        f.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return identity.published_mark(reg, ident)


OWN = {"color": "grey", "animal": "elephant"}
check(told(None) == OWN, "no record in the registry (an older render): the identity's mark, as before")
check(told({}) == OWN, "an office that chose nothing: the identity's mark")
check(told({"hue": "plum"}) == {"color": "plum", "animal": "elephant"}, "a colour chosen in Settings is the one told")
check(told({"hue": "lime", "animal": "deer"}) == {"color": "lime", "animal": "deer"}, "a colour and an animal")
check(told({"hue": "muted"})["color"] == "grey", "the palette's name for grey is told as grey")
check(told({"hue": "plum", "animal": "home"}) == {"color": "plum", "animal": "elephant"}, "an animal nobody drew: the colour still goes")
check(told({"hue": "#ff0000", "animal": "deer"}) == {"color": "grey", "animal": "deer"}, "a raw colour value is never told")
check(told("not json") == OWN and told([1]) == OWN, "a broken file: the identity's mark")
src = (Path(identity.__file__).with_name("app.py")).read_text(encoding="utf-8")
check("published_mark(REGISTRY_DIR)" in src, "the catalog this office publishes takes it")

print(f"\n{'FAILED' if FAIL else 'OK'}: {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
