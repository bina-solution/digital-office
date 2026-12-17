#!/usr/bin/env python3
"""test_herd_aliases — an app placed on an office's alias is placed on that office (run DGO-3095, cell 3.1).

The HP's key in herd.yaml became `white-laptop`, with `hp-laptop` among its aliases (msg 3674, 86de7024f), while
every app under `apps:` still says `hp-laptop`. Target built the alias map and never applied it to the places, so
`dgo computers herd` told the HP to MOVE every app it runs onto «hp-laptop» (30 lines on 2026-12-09 19:00), and
«runs on more than one office» showed `white-laptop → hp-laptop`. Here a made-up herd compares it the way the page does.

Needs PyYAML (herd_map imports it). Run: python3 tests/test_herd_aliases.py   (from apps/computers)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import herd_map as hm  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


NAMER = hm.Namer({"console": {}, "drive": {}, "n8n": {}, "apitools": {}},
                 {"console": "console", "drive": "drive", "n8n": "n8n", "apitools": "apitools"},
                 {}, {}, {})
FOLLOW = {"at": "2026-12-09 17:00:00 UTC", "result": "current", "detail": "dgo-stable green at 237ed8e is in x-dgo"}


def ctr(name, service, project):
    return {"labels": {"com.docker.compose.service": service, "com.docker.compose.project": project},
            "name": name, "status": "running", "image": f"example/{service}:1"}


def office(project, *services):
    return {"label": project, "overview": {"containers": [ctr(f"{s}-{project}", s, project) for s in services],
                                            "follow": FOLLOW}}


DOC = {"offices": {"white-laptop": {"label": "HP", "aliases": ["hp-laptop", "hp"], "follow": "dgo-stable"},
                   "dell": {"label": "Dell", "aliases": ["portable-ubuntu"], "follow": "dgo-stable"}},
       "base": ["console"],
       "apps": {"drive": "hp-laptop", "n8n": "white-laptop", "apitools": "portable-ubuntu"},
       "per_office": {}}
BUNDLE = {"self": "hp-laptop", "read_at": "2026-12-09 17:00 UTC",
          "offices": {"hp-laptop": office("mydgo", "console", "drive", "n8n"),
                      "portable-ubuntu": office("digital-office", "console", "apitools", "n8n")}}


def main() -> int:
    res = hm.compare(BUNDLE, hm.Target(DOC), NAMER)
    hp = res["offices"]["white-laptop"]["report"]
    check(hp["move"] == [], f"an app placed on the HP's alias is not moved off the HP: {hp['move']}")
    check(sorted(hp["in_place"]) == ["console", "drive", "n8n"], f"…it is in place there: {hp['in_place']}")
    dell = res["offices"]["dell"]["report"]
    check("apitools" in dell["in_place"], f"the Dell's alias places apitools on the Dell: {dell['in_place']}")
    check([(a, w) for a, w, _ in dell["move"]] == [("n8n", "white-laptop")],
          f"a real difference is still said, by the office's own key: {dell['move']}")
    check(res["duplicates"] == {"n8n": ["white-laptop", "dell"]}, f"only n8n runs twice: {res['duplicates']}")
    page = hm.render(res, hm.Target(DOC), BUNDLE)
    check("→ hp-laptop" not in page, "no line sends an app to an alias of the office it is on:\n" + page)
    # the same herd with the places written by the office's own key reads the same: the alias changes nothing
    keyed = {**DOC, "apps": {"drive": "white-laptop", "n8n": "white-laptop", "apitools": "dell"}}
    check(hm.compare(BUNDLE, hm.Target(keyed), NAMER)["drift"] == res["drift"],
          "a place by alias and a place by key are the same place")
    # per_office lists name offices by alias too
    po = {**DOC, "per_office": {"drive": ["hp"]}}
    check(hm.compare(BUNDLE, hm.Target(po), NAMER)["offices"]["white-laptop"]["report"]["in_place"].count("drive") == 1,
          "a per_office list that names the HP by its alias keeps drive in place there")
    for f in FAIL:
        print("FAIL", f)
    print(f"test_herd_aliases: {'FAILED' if FAIL else 'ok'} ({len(FAIL)} failures)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
