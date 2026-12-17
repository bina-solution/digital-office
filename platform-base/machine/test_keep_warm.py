#!/usr/bin/env python3
"""test_keep_warm.py — no request waits for a build: the snapshot is kept warm with nobody watching (DGO-2886).

The owner: «זה אמור להראות את הנתון בשבריר שנייה ולהתעדכן בלייב». A request that met no warm snapshot built one —
every container inspected and two readings a second apart: 5.3 s, and a 30 s timeout, on the HP at 02:0xZ
2026-12-05. A build is cheap since b0d8f5d9e (~0.25 s CPU), so the collector keeps the snapshot younger than
KEEP_WARM_S whoever watches.

    python3 platform-base/machine/test_keep_warm.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


NOW = 1_000_000.0
app._cheap_host = lambda: True                              # a cgroup v1 host, as the HP
check(app.KEEP_WARM_S + app.REFRESH_INTERVAL_S + 1 < 3 * app.REFRESH_INTERVAL_S,
      "kept younger than a request's «warm» (3 × REFRESH_INTERVAL_S) even when the tick that sees it due comes a whole "
      "interval late and its build takes a second: a request never builds while the collector runs")
# the loop, replayed: a tick every interval, a build of 0.3 s when due — the oldest snapshot a request can meet
app._last_access = 0.0
app._overview_cache, t, oldest = (0.0, {}), 0.0, 0.0
while t < 600:
    t += app.REFRESH_INTERVAL_S + 0.05                       # the sleep, and the tick's own work
    oldest = max(oldest, t - app._overview_cache[0])
    if app._build_due(t):
        oldest = max(oldest, t + 0.3 - app._overview_cache[0])
        app._overview_cache = (t + 0.3, {})
check(oldest < 3 * app.REFRESH_INTERVAL_S, f"ten minutes of idle ticks: the oldest snapshot a request meets is "
                                           f"{oldest:.1f} s, under {3 * app.REFRESH_INTERVAL_S:.0f} s")
app._overview_cache = None
app._last_access = 0.0
check(app._build_due(NOW), "no snapshot yet (a fresh start): built")
app._overview_cache = (NOW - 5, {})
check(not app._build_due(NOW), "nobody watching, a snapshot of 5 s: not built again yet")
app._overview_cache = (NOW - app.KEEP_WARM_S, {})
check(app._build_due(NOW), "nobody watching, a snapshot KEEP_WARM_S old: built — kept warm")
app._overview_cache = (NOW - 1, {})
app._last_access = NOW - 10
check(app._build_due(NOW), "a page watching (a request 10 s ago): built every tick, as before")
app._last_access = NOW - app.ACTIVE_WINDOW_S - 1
check(not app._build_due(NOW), "the page gone and the snapshot fresh: not built")
app._cheap_host = lambda: False                             # cgroup v2: every container asked of the engine
app._overview_cache = (NOW - app.KEEP_WARM_S - 5, {})
check(not app._build_due(NOW), "on a cgroup v2 host nobody watching: not kept warm (a build costs ~0.8 s CPU there)")
app._last_access = NOW - 10
check(app._build_due(NOW), "…a page watching there: built every tick, as before")
app._overview_cache = None
app._last_access = 0.0
check(app._build_due(NOW), "…and with no snapshot at all: built")
check(app.KEEP_WARM_S <= 1.5 * app.REFRESH_INTERVAL_S, "KEEP_WARM_S is held to 1.5 intervals whatever the env says")

# a request while the collector builds: the snapshot it has, never a second build beside it (a slow build, the HP)
built = []


async def no_build(measure_storage=True):
    built.append(measure_storage)
    return {"docker": {"containers_running": 0}, "containers": []}
app._build_overview = no_build
app._overview_cache, app._building = (app.time.time() - 45, {"x": 1, "docker": {}}), True
snap = json.loads(app.asyncio.run(app.overview()).body)
check(built == [] and snap.get("x") == 1 and snap.get("cache_age_s", 0) >= 45,
      "a request during a running build: the last snapshot with its age, no build in the request")
# the reply is the build's part encoded once and the request's own parts added: the same document `_snapshot` makes
app._history.append({"t": 1.0, "cpu": 2.0, "rx": 3, "tx": 4})
doc = {"generated_at": "g", "host": {"hostname": "שם"}, "containers": [{"name": "a", "labels": {"k": "v"}}]}
cached = (app.time.time() - 2, doc)
whole = app._snapshot(cached)
spliced = json.loads(app._snapshot_response(cached).body)
check({k: v for k, v in spliced.items() if k != "cache_age_s"} == {k: v for k, v in whole.items() if k != "cache_age_s"}
      and abs(spliced["cache_age_s"] - whole["cache_age_s"]) < 1, "the spliced reply is the document `_snapshot` makes")
check(app._overview_json[0] is cached, "…its build's part encoded once and kept for the next request")
lean = json.loads(app._snapshot_response(cached, lean=True).body)
check(lean["containers"] == [] and "history" in lean and lean["host"] == doc["host"],
      "containers=0: no services, the rest as the full answer (the brief view's)")
doc2 = {"docker": {"containers_total": 101}, "storage": {"root": {"percent": 17}, "docker_df": {"Images": [1]},
                                                         "top_paths": [1]}, "containers": [{"name": "a"}]}
lean2 = app._lean(doc2)
check(lean2["docker"] == doc2["docker"] and lean2["storage"] == {"root": {"percent": 17}} and doc2["containers"],
      "…the count kept, the docker sizes and the folder walk left out, the build's own document untouched")
app._building = False
app._overview_cache = (app.time.time() - 45, {"x": 1, "docker": {}})
app.asyncio.run(app.overview())
check(len(built) == 1, "with no build running and the snapshot cold, the request builds once (as before)")

# the collector's storage walk: while watched, or when there is none yet — never for nobody all night
for watched, have, want in ((False, None, True), (False, {"x": 1}, False), (True, {"x": 1}, True)):
    built.clear()
    app._last_access = app.time.time() - (1 if watched else app.ACTIVE_WINDOW_S + 5)
    app._storage_cache = None if have is None else (app.time.time(), have)
    app._building = True
    app.asyncio.run(app._full_build_once())
    check(built == [want], f"the storage walk {'started' if want else 'not started'}: watched={watched}, "
                           f"a measure {'kept' if have else 'none yet'} (got {built})")

print(f"\n{'FAIL' if FAIL else 'PASS'} — {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
