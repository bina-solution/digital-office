#!/usr/bin/env python3
"""agent-door-routes-lint — G131: a door the relay CALLS a route on implements that route.

    python3 scripts/refactor/agent-door-routes-lint.py              # report, exit 0
    python3 scripts/refactor/agent-door-routes-lint.py --strict     # a missing route fails

THE BUG (DGO-2905, the owner's msg 3213 «אני לא מקבל תגובה מיידית מקלוד», open three weeks): the relay asks every
agent door `GET /v1/opening` before it offers a «@<model>» message's first words (apps/azaria-group/relay/quick.py,
`OPENING = "/v1/opening"`). `bina-claude` never implemented that route, so the call answered 404, `quick.can()` read
an empty provider list, and the first words were silently skipped — no error, no log, nothing to see. The compiler
checks that a door DECLARES the ops its consumers need (`reconcile.py`, `required_ops`), but nothing ever checked
that the door's ADAPTER actually answers them: a declaration is not an implementation, and the gap between the two
is exactly where three weeks went.

WHAT IT READS. Every app whose `app.json` declares a capability with `interface: agent.v1` is a door. For each, the
routes this office PROVES it needs — the relay's own constants, read from quick.py and route.py — are looked for in
that app's adapter sources (`.mjs`/`.js`/`.py` under adapter/, or its main). A route the caller uses and the door
never names is the finding. It reads the CALLER for its list, never a copy of it: a route added to the relay is
checked the same day.
"""
from __future__ import annotations

import json
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RELAY = os.path.join(ROOT, "apps/azaria-group/relay")
#: the routes the relay names for the doors it asks — read from the relay, so this gate follows it
CALLERS = ("quick.py", "route.py")
#: a route the relay asks of ONE door alone: Azaria's app says which engine it runs, and route.py awake() asks it whether
#: that app is up. It is held to that door, and never asked of the Claude doors
ONE_DOOR = {"/v1/engine": "azaria"}


def relay_routes() -> list[tuple[str, str]]:
    """[(route, the line that names it)] from the relay's own constants."""
    out = {}
    for name in CALLERS:
        path = os.path.join(RELAY, name)
        if not os.path.exists(path):
            continue
        for line in open(path, encoding="utf-8", errors="replace"):
            for m in re.finditer(r'"(/v1/[a-z0-9/_-]+)"', line):
                out.setdefault(m.group(1), "%s: %s" % (name, line.strip()[:90]))
    return sorted(out.items())


def agent_doors() -> list[tuple[str, str]]:
    """[(app id, its adapter source text)] for every app declaring an agent.v1 capability."""
    doors = []
    for base in ("apps", "platform-base"):
        for app in sorted(os.listdir(os.path.join(ROOT, base))):
            manifest = os.path.join(ROOT, base, app, "app.json")
            if not os.path.exists(manifest):
                continue
            try:
                doc = json.load(open(manifest, encoding="utf-8"))
            except (ValueError, OSError):
                continue
            caps = ((doc.get("capabilities") or []) if isinstance(doc, dict) else [])
            if not any(str(c.get("interface") or "") == "agent.v1" for c in caps if isinstance(c, dict)):
                continue
            root = os.path.join(ROOT, base, app)
            text = []
            for dirpath, dirnames, names in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in ("node_modules", "test", "tests", "__pycache__")]
                for name in names:
                    if name.endswith((".mjs", ".js", ".py")):
                        try:
                            text.append(open(os.path.join(dirpath, name), encoding="utf-8", errors="replace").read())
                        except OSError:
                            pass
            doors.append((str(doc.get("id") or app), "\n".join(text)))
    return doors


def findings(routes=None) -> list[tuple[str, str, str]]:
    routes = relay_routes() if routes is None else routes
    out = []
    for app, text in agent_doors():
        if not text:
            continue
        for route, why in routes:
            if ONE_DOOR.get(route, app) == app and route not in text:
                out.append((app, route, why))
    return out


def selftest() -> int:
    """Both directions, on this repository's own doors: a route nothing implements MUST be found, and one the doors
    do implement MUST NOT be. A gate only ever observed passing has not been tested."""
    fake = ("/v1/a-route-no-door-implements", "selftest")
    found = findings([fake])
    real = findings()
    ok_found = len(found) > 0
    ok_clean = len(real) == 0
    # a route of one door alone is still held to that door
    ONE_DOOR[fake[0]] = "azaria"
    one = findings([fake])
    del ONE_DOOR[fake[0]]
    ok_found = ok_found and [f[0] for f in one] == ["azaria"]
    print(("ok   " if ok_found else "FAIL ") + "finds a route no door names (%d door(s))" % len(found))
    print(("ok   " if ok_clean else "FAIL ") + "quiet on the routes every door names (%d finding(s))" % len(real))
    return 0 if (ok_found and ok_clean) else 1


def main(argv) -> int:
    if "--selftest" in argv or "--self-test" in argv:    # gates.sh calls the house spelling (DGO-3322)
        return selftest()
    got = findings()
    for app, route, why in got:
        print("MISSING %-16s %-18s called by %s" % (app, route, why))
    print("agent-door-routes-lint: %d route(s) the relay calls that a door never names" % len(got))
    return 1 if ("--strict" in argv and got) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
