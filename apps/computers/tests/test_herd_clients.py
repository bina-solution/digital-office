#!/usr/bin/env python3
"""test_herd_clients — a client's office is a herd of its own: `dgo computers herd` shows it, and compares it with
nothing of ours (msg 947, DGO-1887).

Exampleu is linked to our herd, and herd.yaml names it under `clients` (DGO-1840: «each client is a herd of its own»).
The herd page read it as one of OUR offices against OUR placement: it told us to MOVE its drive and n8n onto our HP,
listed them as «runs on more than one office», said vps1 was MISSING meet-zoom «which runs on exampleu», and counted all
of it among «130 differences». Here a made-up herd — our two offices and a client's — is compared the way the page does.

Needs PyYAML (herd_map imports it). Run: python3 tests/test_herd_clients.py   (from apps/computers)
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


NAMER = hm.Namer({"console": {}, "drive": {}, "n8n": {}, "meet-zoom": {}, "loans": {}},
                 {"console": "console", "drive": "drive", "n8n": "n8n", "meet-zoom": "meet-zoom", "loans": "loans"},
                 {}, {}, {})
FOLLOW = {"at": "2026-11-27 19:40:00 UTC", "result": "current", "detail": "dgo-stable green at 237ed8e is in x-dgo"}


def ctr(name, service, project):
    return {"labels": {"com.docker.compose.service": service, "com.docker.compose.project": project},
            "name": name, "status": "running", "image": f"example/{service}:1"}


def office(project, *services):
    return {"label": project, "overview": {"containers": [ctr(f"{s}-{project}", s, project) for s in services],
                                            "follow": FOLLOW}}


DOC = {"offices": {"hp-laptop": {"label": "HP", "follow": "dgo-stable"}, "vps1": {"label": "vps1", "follow": "dgo-stable"}},
       "base": ["console"], "apps": {"drive": "hp-laptop", "n8n": "hp-laptop", "meet-zoom": "vps1"},
       "clients": {"exampleu": {"herd": "Exampleu"}}}
BUNDLE = {"self": "hp-laptop", "read_at": "2026-11-27 19:45 UTC",
          "offices": {"hp-laptop": office("ours-hp", "console", "drive", "n8n"),
                      "vps1": office("ours-vps1", "console"),
                      "exampleu": office("theirs", "console", "drive", "n8n", "meet-zoom", "loans")}}


def main() -> int:
    res = hm.compare(BUNDLE, hm.Target(DOC), NAMER)
    u = res["offices"]["exampleu"]
    check(u.get("client") == "Exampleu", f"exampleu is read as the client herd it is: {u.get('client')!r}")
    check(not any(u["report"][k] for k in u["report"]), f"nothing of ours is asked of a client's office: {u['report']}")
    check(not res["duplicates"], f"a client's drive and n8n are not «runs on more than one office»: {res['duplicates']}")
    v = res["offices"]["vps1"]["report"]
    # MISSING is said of an app present elsewhere in the herd (compare's rule): the client's meet-zoom is not ours
    check(v["missing"] == [], f"vps1 is not told meet-zoom «runs on exampleu»: {v['missing']}")
    check(res["drift"] == 0, f"a client's office adds no difference of ours: {res['drift']}")
    page = hm.render(res, hm.Target(DOC), BUNDLE)
    block = page.split("== exampleu (exampleu)")[1].split("\n== ")[0]
    check("a client's own herd (Exampleu)" in page, "the page says whose herd it is:\n" + page)
    check("MOVE" not in block and "NOT IN TARGET" not in block, "the client's block moves nothing:\n" + block)
    check("runs           console, drive, loans, meet-zoom, n8n" in block, "…and shows what it runs:\n" + block)
    check("current" in block, "…and whether it takes its version:\n" + block)
    two = {**DOC, "offices": {**DOC["offices"], "hp-laptop": {**DOC["offices"]["hp-laptop"],
                                                               "label": {"he": "המחשב הלבן", "en": "HP"}}}}
    page = hm.render(hm.compare(BUNDLE, hm.Target(two), NAMER), hm.Target(two), BUNDLE)
    check("== HP (hp-laptop)" in page and "{'he'" not in page,
          "a label in two languages is said in this page's English, never as a dict:\n" + page[:400])
    # the client by its id in another case is still the client's (clients.py matches so); a `clients` key that is an
    # office of ours stays ours (the second reader)
    cased = {**BUNDLE, "offices": {("Exampleu" if k == "exampleu" else k): v for k, v in BUNDLE["offices"].items()}}
    r = hm.compare(cased, hm.Target(DOC), NAMER)
    check(r["offices"]["Exampleu"].get("client") == "Exampleu" and not r["duplicates"],
          f"«Exampleu» is the client «exampleu»: {r['offices']['Exampleu'].get('client')!r}, {r['duplicates']}")
    ours = hm.compare(BUNDLE, hm.Target({**DOC, "clients": {**DOC["clients"], "vps1": {"herd": "Not ours?"}}}), NAMER)
    check(not ours["offices"]["vps1"].get("client"), "a `clients` key that is an office of ours never hides it")
    # the same herd with no `clients`: the old page, so this test would have caught it
    old = hm.compare(BUNDLE, hm.Target({k: v for k, v in DOC.items() if k != "clients"}), NAMER)
    check(("drive", "hp-laptop") in [(a, w) for a, w, _ in old["offices"]["exampleu"]["report"]["move"]],
          "without `clients` the client's drive is told to move to our HP (the defect this test is about)")
    for what in FAIL:
        print("FAIL", what)
    print(f"test_herd_clients: {'FAIL' if FAIL else 'ok'} ({len(FAIL)} failed)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
