#!/usr/bin/env python3
"""test_herd_asleep — `dgo computers herd` says an app autoheal put to sleep on demand is asleep, never «STOPPED HERE»
(DGO-3792).

Measured on the HP, 2026-12-19: «STOPPED HERE   archify belongs here and does not run  (0/1)», and the same for
attendance, cameras, calculator and kadima, while autoheal's log said «ASLEEP archify-hp: on demand, and its network
quiet for 121 min — opening it starts it again». Each was a difference in the herd's count, and none was one.

The rule is autoheal's and the apps screen's: an exited container with the label autoheal sleeps by, ended as a stop
ends it (0, 143, 137 at the end of the grace), not by the OOM killer. Held here:
  - on this office (the inspect): asleep → its own line, no difference; the OOM killer's 137, a crash's 1, and a
    stopped container without the label stay STOPPED HERE; an app whose other container runs stays in place;
  - on a linked office (machine's overview: no exit code, no OOM flag) nothing is called asleep — no guess.

Needs PyYAML (herd_map reads herd.yaml). Run: python3 tests/test_herd_asleep.py   (from apps/computers)
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import herd_map as hm  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


def ctr(name, service, status, code=0, oom=False, idle=True):
    lab = {"com.docker.compose.service": service, "com.docker.compose.project": "mydgo"}
    if idle:
        lab[hm.IDLE_LABEL] = "2h"
    return {"Name": "/" + name, "State": {"Status": status, "ExitCode": code, "OOMKilled": oom},
            "Config": {"Labels": lab, "Image": "ghcr.io/acme/%s:latest" % service}}


def main() -> int:
    target = hm.Target({"offices": {"hp-laptop": {"label": "HP"}, "vps1": {"label": "vps1"}},
                        "apps": {"archify": "hp-laptop", "kadima": "hp-laptop", "cad": "hp-laptop", "books": "hp-laptop",
                                 "plain": "hp-laptop", "meet-zoom": "hp-laptop", "calculator": "vps1"}})
    namer = hm.Namer({a: {} for a in target.apps}, {"meet-zoom-desktop": "meet-zoom"}, {}, {}, {})
    hp = [ctr("archify-hp", "archify", "exited", 137),              # stopped at the end of the grace: asleep
          ctr("kadima-hp", "kadima", "exited", 143),                # took the SIGTERM: asleep
          ctr("cad-hp", "cad", "exited", 137, oom=True),            # the OOM killer: fallen
          ctr("books-hp", "books", "exited", 1),                    # crashed: fallen
          ctr("plain-hp", "plain", "exited", 137, idle=False),      # not on demand: a stopped app
          ctr("meet-zoom-hp", "meet-zoom", "running", idle=False),  # the always-on sibling runs…
          ctr("meet-zoom-desktop-hp", "meet-zoom-desktop", "exited", 143)]  # …beside its sleeping desktop
    vps1 = {"label": "vps1", "overview": {"containers": [
        {"name": "calculator", "raw_name": "calculator-staging", "status": "exited", "image": "ghcr.io/acme/calculator:latest",
         "labels": {"com.docker.compose.service": "calculator", "com.docker.compose.project": "staging", hm.IDLE_LABEL: "2h"}}]}}
    bundle = {"self": "hp-laptop", "read_at": "2026-12-19 13:30 UTC", "offices": {
        "hp-laptop": {"local": True, "inspect": hp, "df": {}, "follow_state": None}, "vps1": vps1}}

    check(hm.asleep_of({"Status": "exited", "ExitCode": 137, "OOMKilled": False}, {hm.IDLE_LABEL: "2h"}),
          "an exited on-demand container that ended as a stop is asleep")
    check(not hm.asleep_of({"Status": "exited", "ExitCode": 137}, {hm.IDLE_LABEL: "2h"}),
          "an inspect with no OOM flag is not asleep: no guess")
    check(not hm.asleep_of({"Status": "running", "ExitCode": 0, "OOMKilled": False}, {hm.IDLE_LABEL: "2h"}),
          "a running container is not asleep")

    res = hm.compare(copy.deepcopy(bundle), target, namer)
    rep = res["offices"]["hp-laptop"]["report"]
    check(sorted(rep["asleep"]) == ["archify", "kadima"], f"asleep on this office: archify and kadima: {rep['asleep']}")
    stopped = sorted(app for app, _a in rep["stopped_here"])
    check(stopped == ["books", "cad", "plain"], f"the OOM's 137, a crash and a stop without the label stay STOPPED HERE: {stopped}")
    check("meet-zoom" in rep["in_place"], f"an app whose other container runs is in place: {rep['in_place']}")
    rv = res["offices"]["vps1"]["report"]
    check([app for app, _a in rv["stopped_here"]] == ["calculator"] and not rv["asleep"],
          f"a linked office's row carries no exit code: stopped, never guessed asleep: {rv}")

    page = hm.render(res, target, bundle)
    check("   asleep         archify, kadima  (on demand: stopped, not crashed; opening one starts it)" in page,
          "the page says the asleep apps on one line")
    check("STOPPED HERE   archify" not in page and "STOPPED HERE   cad belongs here" in page,
          "archify is not STOPPED HERE; cad is")

    # the same office with archify killed by the OOM killer: one difference more, and it is STOPPED HERE again
    worse = copy.deepcopy(bundle)
    worse["offices"]["hp-laptop"]["inspect"][0]["State"]["OOMKilled"] = True
    res2 = hm.compare(worse, target, namer)
    check(res2["drift"] == res["drift"] + 1, f"an OOM-killed archify is one more difference: {res['drift']} → {res2['drift']}")
    check("archify" in [app for app, _a in res2["offices"]["hp-laptop"]["report"]["stopped_here"]],
          "…and it is STOPPED HERE")

    print("test_herd_asleep: all passed" if not FAIL else f"test_herd_asleep: {len(FAIL)} failure(s)")
    for what in FAIL:
        print("  FAIL", what)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
