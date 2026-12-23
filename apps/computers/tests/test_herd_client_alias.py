#!/usr/bin/env python3
"""test_herd_client_alias — a client whose box goes by another id is still the client's own herd (DGO-3792's cell).

EXW's server calls itself `exw-vps` (its DGO_OFFICE_ID, dgo-extend's herd marks); herd.yaml names the client `exw`.
`./dgo computers herd` said «== exw-vps (exw-vps) — not in the target» and counted its own apps — drive, n8n, mail,
sites, supabase… — as ten «runs on more than one office» of ours. A client's `aliases` now name the ids it goes by:
  - an office read under an alias is the client's herd, compared with nothing here, and no difference of ours;
  - an office id that is no client's key or alias stays ours.
On a made-up herd only: the public copy's herd.yaml has no clients.

Needs PyYAML (herd_map reads herd.yaml). Run: python3 tests/test_herd_client_alias.py   (from apps/computers)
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


def ctr(name, service):
    return {"Name": "/" + name, "State": {"Status": "running", "ExitCode": 0, "OOMKilled": False},
            "Config": {"Labels": {"com.docker.compose.service": service, "com.docker.compose.project": "mydgo"},
                       "Image": "ghcr.io/acme/%s:latest" % service}}


def remote(*apps):
    return {"label": "x", "overview": {"containers": [
        {"name": a, "raw_name": a + "-x", "status": "running", "image": "ghcr.io/acme/%s:latest" % a,
         "labels": {"com.docker.compose.service": a, "com.docker.compose.project": "x"}} for a in apps]}}


def main() -> int:
    doc = {"offices": {"hp-laptop": {"label": "HP"}},
           "apps": {"drive": "hp-laptop", "n8n": "hp-laptop"},
           "clients": {"exw": {"herd": "EXW", "aliases": ["exw-vps"]}, "exampleu": {"herd": "Exampleu"}}}
    target = hm.Target(doc)
    check(target.client("exw-vps") == "exw" and target.client("EXW-VPS") == "exw", "an alias names its client, whatever the case")
    check(target.client("exw") == "exw" and target.client("exampleu") == "exampleu", "a client's own key still names it")
    check(target.client("stranger") == "", "an id that is no client's stays ours")

    namer = hm.Namer({"drive": {}, "n8n": {}}, {}, {}, {}, {})
    bundle = {"self": "hp-laptop", "read_at": "2026-12-19 14:00 UTC", "offices": {
        "hp-laptop": {"local": True, "inspect": [ctr("drive-hp", "drive"), ctr("n8n-hp", "n8n")], "df": {},
                      "follow_state": None},
        "exw-vps": remote("drive", "n8n"),
        "stranger": remote("drive")}}
    res = hm.compare(bundle, target, namer)
    check(res["offices"]["exw-vps"].get("client") == "EXW", f"the box read under its alias is EXW's herd: {res['offices']['exw-vps']}")
    dup = res["duplicates"]
    check("stranger" in dup.get("drive", []) and "exw-vps" not in dup.get("drive", []),
          f"drive runs twice with the stranger, never with EXW's own: {dup}")
    check("n8n" not in dup, f"n8n, on the HP and EXW's box only, runs once of ours: {dup}")
    # never the real herd.yaml here: the public copy empties its clients (public-export herd_clients_pass)

    print("test_herd_client_alias: all passed" if not FAIL else f"test_herd_client_alias: {len(FAIL)} failure(s)")
    for what in FAIL:
        print("  FAIL", what)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
