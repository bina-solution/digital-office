#!/usr/bin/env python3
"""test_one_port — a stale hand port yields to the tile's real port, and its agent door is kept (C39, DGO-2575).

Measured 2026-11-28 01:5xZ (ci-artifacts/lane-2104/comment-2575.txt): the HP's registry says Azaria's tile is
`bina-ds` on 3081 (EXU-64 moved her screen to the adapter, which answers `/v1` too), but its `serve:` map kept
the DGO-32-era hand entry `bina-ds: {port: 3080, agent_api_port: 3081}`, and «an explicit serve: field wins»
published 3080 — the DeepSeek harness — to every peer: vps1's `dgo remote` read «bina … ui 3080 api 3081»,
and the public console framed «Azaria · full harness», where every `/ui/*` call is a 404.

The fix publishes the registry's port with the agent door kept: «a screen and its agent on one port»
(`catalog.ONE_PORT`). Every office on code from before refused such a row and the WHOLE catalog with it, so the
row goes only to an office whose catalog says it reads it (`reads`); every other office keeps the row it had.
Asked through the catalog a linked office pulls (`build_catalog(office=…)`), the plan that reaches it
(`linkproxy`) and the `remote:` block it writes (`projection.apply_plan`).

Run: python3 apps/dgo-extend/tests/test_one_port.py   (app.py loaded as test_app_input loads it)
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("test_app_input", HERE / "test_app_input.py")
tai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tai)
app = tai.load()
catalog = app.catalog
import linkproxy  # noqa: E402  (on the path test_app_input set)
import projection  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


#: The HP's registry rows as `.generated/registry/office.apps.json` holds them tonight (the fields that matter).
REGISTRY = {"apps": [
    {"app": "bina-ds", "alias": "bina", "name": "עזריה", "port": 3081, "service": "bina-ds", "host": "azaria.localhost",
     "module": {"kind": "external", "id": "bina", "path": "/a/bina/"}},
    {"app": "bina-claude", "alias": "bina-claude", "name": "קלוד דסקטופ", "port": 3000, "service": "bina-claude-desktop",
     "agent_api_port": 3091, "agent_api_service": "bina-claude", "host": "claude.localhost"},
    {"app": "bina-claude", "alias": "claude-terminal", "name": "טרמינל", "port": 7681, "service": "bina-claude"},
    {"app": "drive", "alias": "drive", "name": "קבצים", "port": 8975, "service": "drive"},
    {"app": "plane", "alias": "plane", "name": "ניהול פרויקטים", "port": 80, "service": "plane-proxy"},
]}
#: …and its `serve:` map's hand entries: the stale one, and ones that name a real tile port.
SERVE = {"*": {}, "bina-ds": {"port": 3080, "agent_api_port": 3081},
         "bina-claude": {"port": 3000, "agent_api_port": 3091}, "drive": {"port": 8975}}


def setup(serve: dict, reads: dict):
    """This office (the HP) with `serve`, and the catalog each peer last gave it saying what it `reads`."""
    reg = Path(tempfile.mkdtemp(prefix="dgo-one-port-reg-"))
    (reg / "office.apps.json").write_text(json.dumps(REGISTRY), encoding="utf-8")
    app.REGISTRY_DIR = reg
    app.HERD_FILE = Path(tempfile.mkdtemp(prefix="dgo-one-port-herd-")) / "none.yaml"   # no herd file: nothing withheld
    app.cv.home_office = lambda: {"id": "hp-laptop", "serve": serve}
    import identity as idmod
    idmod.public = lambda *a, **k: {"office": "hp-laptop", "mark": idmod.mark_for("hp-laptop")}
    state = Path(os.environ["DGO_STATE_DIR"])
    (state / app.cv.HOME_FILE).write_text(json.dumps({"id": "hp-laptop", "serve": serve, "tunnel": {"slot": 3}}),
                                          encoding="utf-8")
    app.DECL_DIR.mkdir(parents=True, exist_ok=True)
    for f in app.DECL_DIR.glob("*.yaml"):
        f.unlink()
    remote = state / "remote"
    remote.mkdir(parents=True, exist_ok=True)
    for f in remote.glob("*.json"):
        f.unlink()
    for office, words in reads.items():
        doc = {"office": office, "apps": [], **({"reads": words} if words is not None else {})}
        (remote / f"{office}.json").write_text(json.dumps(doc), encoding="utf-8")


def rows(office: str) -> dict:
    return {a["alias"]: a for a in app.build_catalog(office=office).get("apps") or []}


def old_rule(cat: dict) -> list[str]:
    """The refusal every office on code from before C39 holds a peer's catalog to (vps1 runs it tonight)."""
    return [a["alias"] for a in cat.get("apps") or []
            if (a.get("api") or {}).get("port") and int(a["api"]["port"]) == int(a["port"])]


def main() -> int:
    # ── the bina case: the stale 3080 yields to 3081, and the agent door is still published ───────────────────
    setup(SERVE, {"vps1": ["one-port"], "macbook": None})
    new = rows("vps1")
    check(new["bina"]["port"] == 3081, f"an office that reads one-port gets Azaria's screen, 3081: {new['bina']}")
    check((new["bina"].get("api") or {}).get("port") == 3081,
          f"…and her agent door, the same 3081, still published: {new['bina'].get('api')}")
    check(new["bina"].get("host") == "azaria.localhost", f"…under the authority the registry names: {new['bina']}")
    check(not catalog.validate(app.build_catalog(office="vps1")),
          f"such a catalog validates on this code: {catalog.validate(app.build_catalog(office='vps1'))}")
    check(app.build_catalog(office="vps1").get("reads") == [catalog.ONE_PORT], "this office says what it reads")
    mine = rows("")
    check(mine["bina"]["port"] == 3081 and (mine["bina"].get("api") or {}).get("port") == 3081,
          f"this office reading its own list runs this code: 3081 and its door: {mine['bina']}")

    # an office whose catalog says nothing (code from before) keeps the row it was given — never one it refuses
    old = rows("macbook")
    check(old["bina"]["port"] == 3080 and (old["bina"].get("api") or {}).get("port") == 3081,
          f"an office that does not read one-port keeps 3080 with the agent door 3081: {old['bina']}")
    check(not old_rule(app.build_catalog(office="macbook")),
          f"…and nothing its own rule refuses: {old_rule(app.build_catalog(office='macbook'))}")
    check(rows("nobody")["bina"]["port"] == 3080, "an office with no stored catalog is one that reads nothing new")
    setup(SERVE, {"vps1": ["something-else"]})
    check(rows("vps1")["bina"]["port"] == 3080, "a `reads` list without one-port is not one-port")

    # ── the owner's hand entries still win where they name a real tile port ──────────────────────────────────
    setup(SERVE, {"vps1": ["one-port"], "macbook": None})
    for office in ("vps1", "macbook"):
        got = rows(office)
        check(got["bina-claude"]["port"] == 3000 and got["bina-claude"]["api"]["port"] == 3091,
              f"{office}: bina-claude's hand entry on its real tile keeps 3000 and its door 3091: {got['bina-claude']}")
        check(got["claude-terminal"]["port"] == 7681, f"{office}: the app's other tile keeps its own port: "
                                                      f"{got['claude-terminal']}")
        check(got["drive"]["port"] == 8975 and "api" not in got["drive"], f"{office}: drive as written: {got['drive']}")
    # a hand entry naming ANOTHER tile's port of its own app is still a tile port — the owner's word, it wins
    setup({**SERVE, "bina-claude": {"port": 7681, "agent_api_port": 3091}}, {"vps1": ["one-port"]})
    check(rows("vps1")["bina-claude"]["port"] == 7681, "a hand entry on a real tile port of the app wins")
    # a stale port with no agent door on the tile yields for every office, old ones too
    setup({**SERVE, "drive": {"port": 9999}}, {"vps1": ["one-port"], "macbook": None})
    check(rows("macbook")["drive"]["port"] == 8975 and rows("vps1")["drive"]["port"] == 8975,
          f"a stale port no tile listens on yields for every office: {rows('macbook')['drive']}")

    # ── the serving side: one port, opened once ──────────────────────────────────────────────────────────────
    stale = catalog.serve_with_agents(REGISTRY, SERVE)
    for spec in ({"port": 3081, "agent_api_port": 3081}, stale["bina-ds"]):
        doors = [r for r in linkproxy._serve_doors("vps1", 3, "10.79.3.1", "10.79.3.2", {"bina-ds": spec})
                 if r["app"] == "bina-ds"]
        check([(d["port"], d["target"]) for d in doors] == [(3081, "bina-ds:3081")],
              f"Azaria's agent door is ONE listener on 3081, to bina-ds:3081, for {spec}: {doors}")

    # ── the consuming side: its listener moves, so its `remote:` block names two ports ───────────────────────
    setup(SERVE, {"vps1": ["one-port"]})
    cat = app.build_catalog(office="vps1")
    by_peer = catalog.served_by_peer({"hp-laptop": cat})
    check(by_peer["hp-laptop"]["bina-ds"] == {"port": 3081, "agent_api_port": 3081},
          f"the plan's use half reads both ports: {by_peer['hp-laptop'].get('bina-ds')}")
    home = {"id": "vps1", "tunnel": {"slot": 3}, "serve": {}}
    plan = linkproxy.build(home, [{"id": "hp-laptop", "tunnel": {"slot": 3},
                                   "links": [{"office": "vps1", "direction": "serve"}]}],
                           by_peer, control_bind="172.18.0.9")
    agents = [r for r in plan["rules"] if r.get("kind") == "agent" and r["app"] == "bina-ds"]
    check(len(agents) == 1 and agents[0]["port"] in linkproxy.agent_range(3)
          and agents[0]["published"] == 3081 and agents[0]["target"] == "10.79.3.2:3081",
          f"one listener of the pair's own, reaching the HP's 3081: {agents}")
    check(len({(r["bind"], r["port"]) for r in plan["rules"]}) == len(plan["rules"]),
          "no two rules of one plan hold one address and port")
    others = [r for r in plan["rules"] if r.get("kind") == "agent" and r["app"] == "bina-claude"]
    check([r["port"] for r in others] == [3091], f"a door on a port of its own stays where it was: {others}")
    # a plan the HP SHIPPED (a far end it dials, `converge._remote_delivery`) is rendered from the HP's own
    # `serve:` map, which names 3080 — the far office flags the door from what IT was given (second reader)
    shipped = linkproxy.build({"id": "vps1", "tunnel": {"slot": 3}, "serve": {}},
                              [{"id": "hp-laptop", "links": [{"office": "vps1", "direction": "serve"}]}],
                              {"hp-laptop": catalog.with_control(SERVE)}, side=2, halves=("use",))
    shipped["rendered_by"] = "hp-laptop"
    far = linkproxy.build_multi({"id": "vps1", "serve": {}}, [], by_peer, shipped={"hp-laptop": shipped})
    far_agents = [r for r in far["rules"] if r.get("kind") == "agent" and r["app"] == "bina-ds"]
    check(len(far_agents) == 1 and far_agents[0]["port"] in linkproxy.agent_range(3),
          f"a shipped listener for a door on the tile's port moves too: {far_agents}")
    old_peer = catalog.served_by_peer({"hp-laptop": app.build_catalog(office="macbook")})
    stay = linkproxy.build_multi({"id": "vps1", "serve": {}}, [], old_peer, shipped={"hp-laptop": shipped})
    check([r["port"] for r in stay["rules"] if r.get("kind") == "agent" and r["app"] == "bina-ds"] == [3081],
          "…and stays on 3081 for an office given the row from before (3080, agent 3081)")
    # the serving half a dialing office renders from a FETCHED one-port catalog opens that door once
    fetched = {"apps": [{"app": "bina-ds", "alias": "bina", "port": 3081, "service": "bina-ds",
                         "api": {"port": 3081}}]}
    far_doors = catalog.serve_with_agents(fetched, {"*": {}})
    check(far_doors.get("bina-ds") == {"service": "bina-ds", "port": 3081, "agent_api_port": 3081},
          f"a fetched one-port row is an agent door: {far_doors.get('bina-ds')}")
    rendered = [r for r in linkproxy._serve_doors("hp-laptop", 3, "10.79.3.2", "10.79.3.1", far_doors)
                if r["app"] == "bina-ds"]
    check([(r["port"], r["target"]) for r in rendered] == [(3081, "bina-ds:3081")], f"…opened once: {rendered}")

    block = projection.state_block({"hp-laptop": cat}, {"id": "vps1", "tunnel": {"slot": 3}})
    placed = {"hp-laptop": {"agents": {"bina-ds": agents[0]["port"] if agents else 0}}}
    bina = next(a for a in projection.apply_plan(block, placed)[0]["apps"] if a["app"] == "bina-ds")
    check(bina["port"] == 3081 and bina.get("agent_api_port") == (agents[0]["port"] if agents else None),
          f"the block names the tile's 3081 and this office's own listener: {bina}")
    unplaced = projection.apply_plan(projection.state_block({"hp-laptop": cat}, {"id": "vps1", "tunnel": {"slot": 3}}),
                                     {})
    bare = next(a for a in unplaced[0]["apps"] if a["app"] == "bina-ds")
    check("agent_api_port" not in bare, f"a door the plan did not place is left out, never the tile's port twice: {bare}")
    # …and the compiler, unchanged, takes both blocks whole (its rule: an agent port is another port)
    serve_spec = importlib.util.spec_from_file_location("serve_compiler", HERE.parents[2] / "platform/manager/serve.py")
    compiler = importlib.util.module_from_spec(serve_spec)
    serve_spec.loader.exec_module(compiler)
    for name, blk in (("placed", block), ("unplaced", unplaced)):
        entries, errs = compiler.plan({"remote": blk}, {})
        check(not errs and entries and any(a["app"] == "bina-ds" for a in entries[0]["apps"]),
              f"the {name} block compiles with Azaria in it: {errs}")

    for f in FAIL:
        print("FAIL", f)
    print("test_one_port:", "PASS" if not FAIL else f"{len(FAIL)} problem(s)")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
