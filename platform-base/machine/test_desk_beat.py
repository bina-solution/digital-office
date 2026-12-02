#!/usr/bin/env python3
"""test_desk_beat.py — desk.json is written when its answer changes, else every DESK_BEAT_S (DGO-2223).

It was rewritten every 10 s on every office, a server with no desktop too. Its readers (the screen, the heavy-work
admit) call a reading older than DESK_STALE_S «unknown», so the beat stays under it. The desk and the file are
recorders; the loop is stopped by its own sleep after the ticks asked for.

    python3 platform-base/machine/test_desk_beat.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


class Stop(Exception):
    pass


def run(readings, ticks):
    """The loop over `readings` (one per tick, the last repeated), `ticks` ticks: (writes, sleeps)."""
    clock, writes, sleeps, n = [1000.0], [], [], [0]
    real = (app.desk.read_desk, app.desk.write_desk, app.time.sleep, app.time.monotonic)

    def read(_root):
        r = readings[min(n[0], len(readings) - 1)]
        return dict(r)

    def sleep(s):
        sleeps.append(s)
        clock[0] += s
        n[0] += 1
        if n[0] >= ticks:
            raise Stop

    app.desk.read_desk, app.desk.write_desk = read, lambda _d, r: writes.append(r)
    app.time.sleep, app.time.monotonic = sleep, lambda: clock[0]
    try:
        app._desk_loop()
    except Stop:
        pass
    finally:
        app.desk.read_desk, app.desk.write_desk, app.time.sleep, app.time.monotonic = real
    return writes, sleeps


check(app.DESK_BEAT_S < app.DESK_STALE_S, "the beat is under the readers' stale rule")
B = app.DESK_BEAT_S
check(app._desk_write_due(("a",), None, 0, -1e9) and not app._desk_write_due(("a",), ("a",), B - 1, 0)
      and app._desk_write_due(("a",), ("a",), B, 0) and app._desk_write_due(("b",), ("a",), 1, 0),
      "due: a new answer at once; the same answer only after DESK_BEAT_S")

busy = {"in_use": True, "idle_s": 3, "how": "gnome"}
writes, sleeps = run([busy], 9)                       # 9 ticks of 10 s = 90 s, the same answer
check(len(writes) == 9 * app.DESK_TICK_S // app.DESK_BEAT_S + (1 if (9 * app.DESK_TICK_S) % app.DESK_BEAT_S else 0)
      and set(sleeps) == {app.DESK_TICK_S},
      f"a desktop in use, unchanged: asked every {app.DESK_TICK_S} s, written every {app.DESK_BEAT_S} s ({len(writes)})")

away = {"in_use": False, "idle_s": 900, "how": "gnome"}
writes, _ = run([busy, busy, away, away], 4)
check([w["in_use"] for w in writes] == [True, False], "somebody left: written at once")

none = {"in_use": None, "idle_s": None, "how": "unknown", "why": "no session bus"}
writes, sleeps = run([none], 4)                       # a server: 4 ticks
check(set(sleeps) == {app.DESK_BEAT_S} and len(writes) == 4,
      f"no desktop: one wake and one write every {app.DESK_BEAT_S} s ({sleeps}, {len(writes)})")
check(all(isinstance(w.get("at"), int) for w in writes), "every write carries its own time")

print(f"\n{'FAILED ' + str(len(FAIL)) if FAIL else 'all passed'}")
sys.exit(1 if FAIL else 0)
