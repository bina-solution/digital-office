#!/usr/bin/env python3
"""test_desc_en — a linked app says what it is in English on an English DGO (DGO-3868).

    python3 apps/dgo-extend/tests/test_desc_en.py

A peer's catalog carries `desc_en` beside `desc`; the entry this office writes from it kept the English name and dropped
the English description, so the compiler gave the Hebrew twice and EXW's store showed it. The text is another machine's:
it is a string, cut to the catalog's length, and one that is not is left out without costing the app.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), os.path.join(HERE, "..", "..", "..", "platform", "manager")]
import projection  # noqa: E402

fails = []


def entry(**more):
    app = {"app": "examplech-services", "alias": "services", "port": 8987, "desc": "הצעות מחיר",
           "title": {"he": "שירותי צ׳ימני", "en": "Examplech services"}, "module": {"kind": "external"}, **more}
    return projection._entry("examplef", {"apps": [app], "label": {"he": "ל", "en": "EXF"}}, set(), "10.0.0.2")


def check(what, got, want):
    if got != want:
        fails.append(f"{what}: {got!r}, want {want!r}")


check("the English goes with the entry", entry(desc_en="Quotes and jobs")["apps"][0].get("desc_en"), "Quotes and jobs")
check("a long one is cut, not refused", len(entry(desc_en="x" * 900)["apps"][0]["desc_en"]), 512)
for bad in ("", None, {"a": {"b": 1}}, ["x"]):
    e = entry(desc_en=bad)
    check(f"{bad!r} is left out and the app stays", ("desc_en" in e["apps"][0], e["apps"][0]["alias"]), (False, "services"))

try:
    import reconcile
except ImportError as e:   # the app's own image carries no compiler; the checkout does
    print(f"skip  the compiler's half ({e})")
else:
    for given, want in (({"desc_en": "Quotes and jobs"}, "Quotes and jobs"), ({}, "הצעות מחיר")):
        tile = next(iter(reconcile.remote_records([entry(**given)]).values()))
        check(f"the compiled tile, given {given}", (tile["desc"], tile["desc_en"]), ("הצעות מחיר", want))

print("\n".join(f"FAIL  {f}" for f in fails) or "test_desc_en: OK")
sys.exit(1 if fails else 0)
