#!/usr/bin/env python3
"""test_context.py — `dgo context [app]` builds what an app is and does from the app itself and from what runs,
never from a hand-written fact about an installation (DGO-1960).

    python3 scripts/test_context.py

A made-up app in a throwaway folder (a manifest, a compose file, three hooks, a brief, its own hooks/context) and a
made-up engine: the context names its commands with their help lines, counts only its own containers of this
office's deployment, says an unhealthy one, carries its brief, and adds what its hooks/context says live. Then the
real catalogue of this checkout: every app the compiler knows gets a row, through the compiler's own functions.
Needs PyYAML (the compiler does).
"""
from __future__ import annotations

import contextlib
import importlib.util
import sys
import tempfile
from pathlib import Path

# the made-up app has a Hebrew title: on Windows python's own stdout is not UTF-8, and printing a failure would crash
# the test (G10)
for _stream in (sys.stdout, sys.stderr):
    with contextlib.suppress(AttributeError, ValueError):
        _stream.reconfigure(encoding="utf-8")

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("context_under_test", HERE / "context.py")
ctx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctx)

FAIL: list[str] = []


def check(cond, what):
    if not cond:
        FAIL.append(what)


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp) / "demo"
    (d / "hooks").mkdir(parents=True)
    (d / "docker-compose.yml").write_text("services:\n  demo-web: {image: x}\n  demo-worker: {image: y}\n")
    (d / "AGENT.md").write_text("# Operating demo\n\nIts vocabulary and its traps.\n")
    (d / "hooks" / "list").write_text("#!/usr/bin/env bash\n#: list — every thing the demo holds\necho\n")
    (d / "hooks" / "flow").write_text("#!/usr/bin/env bash\nset -u\n#: flow — what happened, live\necho\n")
    # dgo's own app_verbs: the verb is the base name, whatever its ending (`./dgo demo sweep` runs sweep.py)
    (d / "hooks" / "sweep.py").write_text("#!/usr/bin/env python3\n#: sweep — clear what is old\n")
    (d / "hooks" / "check.mjs").write_text("#!/usr/bin/env node\n#: check — the app answers\n")
    (d / "hooks" / "__pycache__").mkdir()
    (d / "hooks" / "context").write_text("#!/usr/bin/env bash\n#: context — what demo says about itself\necho 'queue: 3 waiting'\n")
    app = {"id": "demo", "title": {"he": "הדגמה", "en": "Demo"}, "summary": {"en": "A made-up app"}, "layer": 3,
           "agent": {"context": "AGENT.md"}, "routing": [{"host": "demo", "port": 80}], "_dir": d}
    engine = [{"service": "demo-web", "project": "office", "running": True, "health": "healthy"},
              {"service": "demo-worker", "project": "office", "running": True, "health": "unhealthy"},
              {"service": "demo-web", "project": "another-deployment", "running": True, "health": ""},
              {"service": "other", "project": "office", "running": True, "health": ""}]
    project = ctx._own_project(engine)
    check(project == "office", f"this office's deployment is the one most containers run in: {project}")

    row = ctx.app_context("demo", app, {"demo"}, engine, project)
    check(row["enabled"] and row["running"] == 2 and row["containers"] == 2,
          f"its own containers of this deployment only: {row['running']}/{row['containers']}")
    check(row["unhealthy"] == 1, f"an unhealthy container is counted: {row['unhealthy']}")
    verbs = {c["verb"]: c["help"] for c in row["commands"]}
    check(set(verbs) == {"check", "context", "flow", "list", "sweep"},
          f"the verbs dgo lists — base names, endings dropped, __pycache__ not: {sorted(verbs)}")
    check(verbs["flow"] == "flow — what happened, live", f"a help line read past the first lines: {verbs['flow']!r}")
    check(verbs["sweep"] == "sweep — clear what is old" and verbs["check"] == "check — the app answers",
          f"the help of a .py and a .mjs verb, from the file the verb resolves to: {verbs}")
    check(row.get("live") == "queue: 3 waiting", f"its hooks/context is asked, live: {row.get('live')!r}")
    check(row["addresses"] == ["demo"], f"its addresses from the manifest: {row['addresses']}")

    page = ctx.render_app(row, ctx._brief(app))
    for want in ("context — demo: Demo · הדגמה", "enabled · 2 running / 2 container(s) · 1 UNHEALTHY",
                 "./dgo demo list", "== what it says about itself now (hooks/context)", "queue: 3 waiting",
                 "== its brief (agent.context)", "Its vocabulary and its traps."):
        check(want in page, f"the page says «{want}»:\n{page}")

    quiet = ctx.app_context("demo", app, set(), engine, project, live=False)
    check(not quiet["enabled"] and "live" not in quiet, "the office page asks no app's hook, and says not enabled")

    # a hook that fails says so; nothing running here counts nothing (not another deployment's containers)
    (d / "hooks" / "context").write_text("#!/usr/bin/env bash\necho 'half an answer'; exit 3\n")
    failed = ctx.app_context("demo", app, {"demo"}, engine, project)
    check(failed.get("live") == "its hooks/context failed (exit 3): half an answer", f"a failed hook: {failed.get('live')!r}")
    idle = ctx.app_context("demo", app, {"demo"}, engine, "", live=False)
    check(idle["containers"] == 0, f"no deployment running here: nothing counted, got {idle['containers']}")

    # an engine that was not read (None) is unknown, never «0 running», and both pages say so (DGO-3770)
    blind = ctx.app_context("demo", app, {"demo"}, None, ctx._own_project(None), live=False)
    check((blind["running"], blind["containers"], blind["unhealthy"]) == (None, None, None),
          f"an engine not read gives unknown counts: {blind['running']}/{blind['containers']}/{blind['unhealthy']}")
    seen = {"read": False, "why": "docker did not answer in 60 s"}
    page = ctx.render_app({**blind, "engine": seen}, "")
    check("containers unknown: docker did not answer in 60 s" in page and "0 running" not in page,
          f"the app page says the engine was not read:\n{page}")
    office_page = ctx.render_office([blind], "office-a", seen)
    check("how many run is NOT KNOWN: docker did not answer in 60 s" in office_page and "0 running" not in office_page,
          f"the office page says the engine was not read:\n{office_page}")
    check(" ? " in office_page.splitlines()[1], f"an app row shows «?», not 0/0: {office_page.splitlines()[1]!r}")

# _engine itself: a timeout, a docker that fails, and one that answers with nothing (DGO-3770)
_real_run = ctx.subprocess.run
try:
    def _timeout(*a, **k):
        raise ctx.subprocess.TimeoutExpired(a[0], k.get("timeout"))
    ctx.subprocess.run = _timeout
    got, why = ctx._engine()
    check(got is None and why == f"docker did not answer in {ctx.ENGINE_TIMEOUT_S} s", f"a timeout: {got!r}, {why!r}")
    ctx.subprocess.run = lambda *a, **k: ctx.subprocess.CompletedProcess(a[0], 1, "", "Cannot connect to the Docker daemon\n")
    got, why = ctx._engine()
    check(got is None and why == "docker ps exited 1: Cannot connect to the Docker daemon", f"a failing docker: {got!r}, {why!r}")
    asked = []
    ctx.subprocess.run = lambda *a, **k: (asked.append(list(a[0])), ctx.subprocess.CompletedProcess(a[0], 0, "", ""))[1]
    got, why = ctx._engine()
    check(got == [] and why == "", f"a docker with no container is read, and empty: {got!r}, {why!r}")
    # a json template names .Size: without --size=false docker computes every container's size (47 s, DGO-3901)
    check(asked and asked[0][:3] == ["docker", "ps", "-a"] and "--size=false" in asked[0],
          f"the engine is asked without sizes: {asked!r}")

    def _no_docker(*a, **k):
        raise FileNotFoundError(2, "No such file or directory", "docker")
    ctx.subprocess.run = _no_docker
    got, why = ctx._engine()
    check(got is None and why.startswith("docker could not be asked:"), f"no docker at all: {got!r}, {why!r}")
finally:
    ctx.subprocess.run = _real_run

# the real catalogue, through the compiler's own functions: every app gets a row, nothing about an installation needed
rc = ctx._reconcile()
cat = rc.load_catalog()
rows = [ctx.app_context(aid, a, set(), [], "", live=False) for aid, a in sorted(cat.items())]
check(len(rows) == len(cat) and len(cat) > 20, f"every app of this checkout has a row: {len(rows)} of {len(cat)}")
page = ctx.render_office([{**r, "enabled": True} for r in rows], "office-a")
check(page.startswith("context — office office-a") and "./dgo computers map" in page, "the office page:\n" + page[:300])

if FAIL:
    print("FAIL test_context:\n  " + "\n  ".join(FAIL))
    sys.exit(1)
print(f"ok test_context: an app's context from itself and from what runs; {len(cat)} apps of this checkout read")
