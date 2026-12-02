#!/usr/bin/env python3
"""test_backup_flow — a backup run is one bar on dgo:flow:data-management, its counts at its end (DGO-1885).

    python3 platform-base/data-management/test_backup_flow.py      # in the data-management image: exit 0 = it holds

The owner asked to see every app on «כל מקביל» (DGO-1885), and a backup told nothing on the office's stream. What
is asked: a run opens a bar when it starts (its target, who asked) and closes it with the same span — ended with
its files, bytes, added and check, failed when it failed, ended with its state when it was skipped; nothing of the
result but those scalars travels (never a repository's address, which carries the token); no publisher mounted
is no stream, and the run is what it was.

It needs the app's own packages (fastapi), so off the image it prints G72's NOT RUN line and exits 2: never a pass.
"""
import asyncio
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    import fastapi  # noqa: F401
except ImportError:
    print("NOT RUN test_backup_flow: fastapi is not importable here — run it in the data-management image")
    sys.exit(2)
import app  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


class Pub:
    def __init__(self):
        self.calls = []

    def span_start(self, a, kind, title, data=None, link=""):
        self.calls.append(("start", a, kind, title, data))
        return "sid1", 1000, True

    def span_end(self, a, kind, title, sid, t0, failed=False, data=None, link=""):
        self.calls.append(("end", a, kind, sid, t0, failed, data))
        return True


def run(outcome):
    pub = Pub()
    app.flowpub = pub
    app.JOBS["j"] = {"id": "j", "kind": "backup", "target": "herd-vps1", "state": "starting", "log": [], "emitted": 0,
                     "by": "schedule"}

    def fake(*a, **k):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    app.BACKUP.run, real = fake, app.BACKUP.run
    try:
        asyncio.run(app._run_backup("j", "herd-vps1"))
    finally:
        app.BACKUP.run = real
    return pub.calls


calls = run({"files": 12, "bytes": 3456, "added": 78, "check": "7/7 ok", "repository": "rest:https://x:TOKEN@h/r",
             "retention": {"kept": 3}})
check("a run opens a bar with its target and who asked",
      calls[0] == ("start", "data-management", "backup.run", "גיבוי · herd-vps1", {"target": "herd-vps1", "by": "schedule"}),
      calls[0])
check("…and closes the same bar with its counts, nothing else of the result",
      calls[1] == ("end", "data-management", "backup.run", "sid1", 1000, False,
                   {"target": "herd-vps1", "state": "done", "files": 12, "bytes": 3456, "added": 78, "check": "7/7 ok"}),
      calls[1])
check("the token never travels", "TOKEN" not in repr(calls), calls)
calls = run(app.BACKUP.Failed("no space"))
check("a failed run is a failed bar", calls[1][5] is True and calls[1][6]["state"] == "failed", calls)
calls = run(app.BACKUP.Refused("busy"))
check("a skipped run is not a failure: ended, its state says skipped",
      calls[1][5] is False and calls[1][6]["state"] == "skipped", calls)
app.flowpub = None
app.JOBS["j"] = {"id": "j", "kind": "backup", "target": "t", "state": "starting", "log": [], "emitted": 0}
app.BACKUP.run, real = (lambda *a, **k: {"files": 1}), app.BACKUP.run
try:
    asyncio.run(app._run_backup("j", "t"))
finally:
    app.BACKUP.run = real
check("no publisher is no stream, and the run is done", app.JOBS["j"]["state"] == "done", app.JOBS["j"])

print(f"\n{'all passed' if not FAILS else f'{len(FAILS)} failed'}")
sys.exit(1 if FAILS else 0)
