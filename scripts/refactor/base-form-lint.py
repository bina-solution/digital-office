#!/usr/bin/env python3
"""G148 — the idea's minimal form stays minimal: what the agent needs to run, and the base that holds her, are counted (DGO-4007).

    python3 scripts/refactor/base-form-lint.py              # exit 1 when the base grew or shrank without its number changing here
    python3 scripts/refactor/base-form-lint.py --self-test

The idea (context/dgo/the-idea.md, concept 9) is an agent that does a business's work alone and securely, on a
computer you own or rent, and the owner's word on the basic DGO (2026-11-01) is «very light». Two declared sets carry
both, and nothing counted either:
- the AGENT's closure: Azaria and everything the compiler pulls in for her (identity, secrets, workflow, the
  container runtime, and what those need) — seven apps on 2026-12-27;
- the BASE: `platform.state.core.yaml`'s nine, as they run — the nine, `containers` and `updates` (the two the compiler
  switches on unless a state says otherwise: `reconcile.ON_UNLESS_SAID`), 11 apps — plus Azaria and her four more
  (n8n, its postgres and redis): 15 apps, about 1.2 GB in use on the HP (measured 2026-12-27).
A line in an `app.json` (a new `use … requires` on Azaria or on one of her providers) grows both silently: n8n and its
database came in that way once (DGO-4082, DGO-4038). This gate states the lists as the owner has them and fails when one
differs, naming the apps that came or went. The number changes here, in the commit that changes the base, with its item
— so growing the base is a decision somebody wrote down, not an edge of the graph.

How it counts — the compiler's own functions, never a copy of them (the first version re-read the state file itself and
was wrong in four ways, found by a second reader): `reconcile.disposition` for «enabled», `reconcile.enabled_ids` for
what runs, `reconcile.resolve(cat, state, roots=…)` for the closure, with the core state itself so its `bindings` apply;
the resolver's own errors («no rule to choose between two providers») are printed as the cause, not turned into a
changed count. The catalog is read from `apps/` and `platform-base/` only: `load_catalog` also reads the gitignored
`instances/`, which made one laptop count 118 and a clean checkout 117. Not counted, on purpose: `https-redirect`,
which the compiler adds only for an office with a public domain (a thing of one machine's `.env`, outside the roots lane).
An empty catalog or state FAILS — a blind scan is not green. Not asked: memory itself (it moves with the model and the load).
"""
from __future__ import annotations

import copy
import importlib.util
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
CORE_STATE = "platform.state.core.yaml"
AGENT = "azaria"
# what the compiler pulls in for the agent alone: her own, the identity and the vault she requires, the workflow engine
# (n8n, with its database and its kv), and the container runtime every app that declares `compose` is given
AGENT_CLOSURE = ["azaria", "connections", "containers", "forward-auth", "n8n", "postgres", "redis"]
# the owner's nine (DGO-1090, 2026-11-01: «the basic DGO should be very light») — what platform.state.core.yaml says on
CORE = ["app-management", "bina-ui", "computers", "connections", "console", "dgo-extend", "forward-auth", "notifications", "traefik"]
# the nine as they run: the two that are on unless said otherwise (reconcile.ON_UNLESS_SAID) come with them
CORE_RUNNING = sorted(CORE + ["containers", "updates"])
# the base: the core as it runs, the agent, and the four more she pulls in (n8n, its postgres and redis)
BASE = sorted(set(CORE_RUNNING) | {"azaria", "n8n", "postgres", "redis"})
TRACKED = ("apps", "platform-base")


def load_reconcile(root: pathlib.Path):
    path = root / "platform" / "manager" / "reconcile.py"
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("reconcile_for_g148", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def tracked_catalog(rec) -> dict:
    """The manifests the product ships: `load_catalog` also reads the gitignored instances/ (a laptop's own copies)."""
    return {k: v for k, v in rec.load_catalog().items() if v.get("_dir") is not None and v["_dir"].parent.name in TRACKED}


def core_state(root: pathlib.Path) -> dict:
    import yaml
    return yaml.safe_load((root / CORE_STATE).read_text(encoding="utf-8")) or {}


def explicit_enabled(rec, state: dict) -> list[str]:
    return sorted(k for k, e in (state.get("apps") or {}).items() if isinstance(e, dict) and rec.disposition(e) == "enabled")


def diff(label: str, want: list[str], got: list[str]) -> list[str]:
    came, went = sorted(set(got) - set(want)), sorted(set(want) - set(got))
    if not (came or went):
        return []
    parts = ([f"came: {', '.join(came)}"] if came else []) + ([f"went: {', '.join(went)}"] if went else [])
    return [f"{label} is {len(got)} apps, the gate says {len(want)} — " + "; ".join(parts)]


def check(rec, cat: dict, state: dict) -> tuple[list[str], int, int, int]:
    """(problems, manifests, agent closure size, base size). `rec` is the compiler's own module."""
    if not cat or not (state.get("apps") or {}):
        return ["the catalog or the core state is empty — nothing was counted"], len(cat or {}), 0, 0
    with_agent = copy.deepcopy(state)
    with_agent.setdefault("apps", {})[AGENT] = {"enabled": True}
    try:
        agent, d1 = rec.resolve(cat, state, roots=[AGENT])
        core_run, d2 = rec.resolve(cat, state, roots=sorted(rec.enabled_ids(state, cat)))
        base, d3 = rec.resolve(cat, with_agent, roots=sorted(rec.enabled_ids(with_agent, cat)))
    except SystemExit as e:       # the compiler's own refusal (an app that is not in the catalog)
        return [f"the compiler's resolver refused: {e}"], len(cat), 0, 0
    bad = sorted({f"the resolver says: {m}" for lvl, m in d1 + d2 + d3 if lvl == "error"})
    bad += diff("the agent's closure", AGENT_CLOSURE, sorted(agent))
    bad += diff("the core state's explicit set", CORE, explicit_enabled(rec, state))
    bad += diff("the core as it runs", CORE_RUNNING, sorted(core_run))
    bad += diff("the base (the core and the agent, as they run)", BASE, sorted(base))
    return bad, len(cat), len(agent), len(base)


def report(bad: list[str], n_cat: int, n_agent: int, n_base: int) -> int:
    if bad:
        print(f"base-form-lint — G148 FAIL: the idea's minimal form is not the one stated here ({n_cat} manifests read):")
        for b in bad:
            print("  " + b)
        print("  The base is a decision: change the lists in scripts/refactor/base-form-lint.py in the commit that changes it,")
        print("  with its item (DGO-4007) — an app that came in through a `requires` is a change of the base.")
        return 1
    print(f"base-form-lint — G148 PASS: {n_cat} manifests; the agent needs {n_agent} apps, the base (core + agent) {n_base}")
    return 0


def main(root: pathlib.Path) -> int:
    try:
        rec = load_reconcile(root)
        return report(*check(rec, tracked_catalog(rec), core_state(root)))
    except OSError as e:
        return report([f"cannot read what the gate counts: {e}"], 0, 0, 0)


def parts(problem: str) -> tuple[str, set, set]:
    """(label, came, went) of one `diff` line — so the self-test compares apps by name, not by substring."""
    came = re.search(r"came: ([^;]*)", problem)
    went = re.search(r"went: ([^;]*)", problem)
    split = lambda m: set(m.group(1).split(", ")) if m else set()
    return problem.split(" is ")[0], split(came), split(went)


def self_test() -> int:
    fails: list[str] = []
    rec = load_reconcile(ROOT)
    cat, state = tracked_catalog(rec), core_state(ROOT)
    labels = {"agent": "the agent's closure", "explicit": "the core state's explicit set", "running": "the core as it runs",
              "base": "the base (the core and the agent, as they run)"}

    def got(c, s):
        return [parts(p) for p in check(rec, c, s)[0] if " is " in p and ("came:" in p or "went:" in p)], check(rec, c, s)[0]

    def expect(name, c, s, label, came=(), went=(), absent=()):
        found, raw = got(c, s)
        mine = [f for f in found if f[0] == labels[label]]
        if not mine or not set(came) <= mine[0][1] or not set(went) <= mine[0][2]:
            fails.append(f"{name}: «{labels[label]}» did not show came={set(came)} went={set(went)} (got {found[:3]} {raw[:1]})")
        for other in absent:
            if any(f[0] == labels[other] for f in found):
                fails.append(f"{name}: «{labels[other]}» spoke too, and must not (the change stays inside it)")

    base_line = check(rec, cat, state)[0]
    if base_line:
        fails.append("the tree is not green: " + "; ".join(base_line)[:300])
    # (a) the agent starts to require a capability only `drive` gives — it comes into her closure and into the base
    grown = copy.deepcopy(cat)
    cap = next((c["name"] for c in grown["drive"].get("capabilities") or [] if isinstance(c, dict) and c.get("name")), None)
    if cap:
        grown[AGENT]["use"] = list(grown[AGENT].get("use") or []) + [{"capability": cap, "strength": "requires"}]
        expect("a new requires on Azaria", grown, state, "agent", came=["drive"])
        expect("a new requires on Azaria", grown, state, "base", came=["drive"])
    else:
        fails.append("self-test cannot find a capability of `drive` to add")
    # (b) she turns a `wants` into a `requires` of something the core already runs (notify → notifications): the agent's
    # line speaks alone, the base's does not (and dropping a direct `requires` would change nothing here — the vault and
    # the identity stay reachable through each other, which is why this case adds one instead)
    firmer = copy.deepcopy(cat)
    firmer[AGENT]["use"] = [dict(u, strength="requires") if u.get("capability") == "notify" else u for u in firmer[AGENT].get("use") or []]
    expect("a wants made a requires inside the core", firmer, state, "agent", came=["notifications"], absent=["base", "running", "explicit"])
    # (c) the core state turns a tenth app on: the explicit set, the core as it runs and the base all say so
    ten = copy.deepcopy(state)
    ten["apps"]["mail"] = {"enabled": True}
    expect("a tenth app in the core state", cat, ten, "explicit", came=["mail"])
    expect("a tenth app in the core state", cat, ten, "running", came=["mail"])
    # (d) a state that says `updates` off: the explicit nine are untouched, the core as it runs loses it
    off = copy.deepcopy(state)
    off["apps"]["updates"] = {"enabled": False}
    expect("updates said off", cat, off, "running", went=["updates"], absent=["explicit", "agent"])
    # (e) a second provider of a capability the agent requires, both on in the state: the resolver «has 2 eligible
    # providers» error is the cause that is printed, not a changed count
    twin = copy.deepcopy(cat)
    twin["connections-twin"] = copy.deepcopy(cat["connections"])
    twin["connections-twin"]["id"] = "connections-twin"
    twin_state = copy.deepcopy(state)
    twin_state["apps"]["connections-twin"] = {"enabled": True}
    if not any(p.startswith("the resolver says:") for p in check(rec, twin, twin_state)[0]):
        fails.append(f"two providers of `secrets` were not reported as the resolver's own error: {check(rec, twin, twin_state)[0][:2]}")
    # (f) an app the compiler cannot find is a refusal in the gate's words, not a traceback
    gone = {k: v for k, v in cat.items() if k != AGENT}
    if not any("resolver refused" in p for p in check(rec, gone, state)[0]):
        fails.append("a catalog without Azaria was not reported as the resolver's refusal")
    # (g) a blind scan is not green, and the report exits 1 on any problem
    if not check(rec, {}, state)[0] or not check(rec, cat, {})[0]:
        fails.append("an empty catalog or an empty core state read as green")
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        if report(["x"], 1, 1, 1) != 1 or report([], 1, 1, 1) != 0:
            fails.append("report() does not exit 1 on a problem and 0 on none")
    for f in fails:
        print("SELF-TEST FAIL", f)
    if not fails:
        print("base-form-lint --self-test: each of the four lines is pinned alone (a new requires, a wants made a requires inside the core, a "
              "tenth app, `updates` said off), the resolver's own error and refusal are the cause printed, a blind scan fails, the exit code is read")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(self_test() if "--self-test" in sys.argv else main(ROOT))
