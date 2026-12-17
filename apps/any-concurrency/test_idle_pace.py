#!/usr/bin/env python3
"""test_idle_pace — «כל מקביל»'s pollers slow down when nobody looks, and a look wakes them at once (DGO-2220).

On an idle office the timeline's pollers ran at full speed for nobody: n8n's event log every 1.5 s, its database every
2 s, four apps' span doors every 5 s. Now a poller sleeps its own interval while somebody looks (a /api/spans read
that is not a background one, a live socket) and max(its own, IDLE_POLL_S) otherwise, woken by the next look.
Run: python3 apps/any-concurrency/test_idle_pace.py   (in the app's image: it imports app.py, aiodocker and FastAPI)
"""
from __future__ import annotations

import asyncio
import importlib.util
import os
import sys
import time
from pathlib import Path

os.environ["VIEW_IDLE_AFTER_S"] = "0.05"         # read at import: a look counts for 50 ms here, five minutes live
os.environ["IDLE_POLL_S"] = "5"
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("any_concurrency_app", HERE / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


async def main() -> None:
    ticks = [0]

    async def poller():
        while True:
            ticks[0] += 1
            await app._pace(0.01)

    app._saw_viewer()                              # somebody looks (the import's own boot look is long past)
    task = asyncio.create_task(poller())
    await asyncio.sleep(0.03)
    check(ticks[0] >= 2, f"right after a look the poller runs at its own pace ({ticks[0]} ticks in 30 ms)")
    await asyncio.sleep(0.15)                      # the look is older than VIEW_IDLE_AFTER_S now
    settled = ticks[0]
    await asyncio.sleep(0.3)
    check(ticks[0] == settled, f"nobody looking: no tick in 300 ms ({ticks[0] - settled})")
    app._saw_viewer()
    await asyncio.sleep(0.03)
    check(ticks[0] > settled, "a look wakes it at once")
    task.cancel()

    # only the screen's read while shown (look=1) is a look; raphael's, the CLI's and a hidden tab's are not
    app._last_view[0] = time.monotonic() - 10
    await app.get_spans(hours=0.01, sources="none", look=0)
    check(not app._watched(), "a read with no look=1 does not count as somebody looking")
    await app.get_spans(hours=0.01, sources="none", look=1)
    check(app._watched(), "the shown screen's read does")

    # a span door is asked every SPAN_SOURCE_IDLE_S with nobody looking, not every IDLE_POLL_S (DGO-3095): Plane's
    # door rebuilt every project's spans for each ask — every six minutes for nobody, a quarter of a core and more
    asked, paced = [], []

    async def door(source, session=None, since_ms=None, hours=None):
        asked.append(since_ms is not None)
        return []

    async def pace(active_s, idle_s=None):
        paced.append((active_s, idle_s))
        if len(paced) >= 2:
            raise asyncio.CancelledError

    async def broken(source, session=None, since_ms=None, hours=None):
        asked.append(since_ms is not None)
        raise OSError("door down")

    async def run(fetch):
        asked.clear(), paced.clear()
        real_fetch, real_pace = app._fetch_span_source, app._pace
        app._fetch_span_source, app._pace = fetch, pace
        try:                                       # bounded: a loop that never waits through _pace never ends here
            await asyncio.wait_for(app.span_pull_loop(None, None, {},
                                                      app.SpanSource("http://door.invalid/spans", "door", "door", 10)), 3)
        except (asyncio.CancelledError, asyncio.TimeoutError):
            pass
        finally:
            app._fetch_span_source, app._pace = real_fetch, real_pace

    idle = max(app.SPAN_SOURCE_POLL_S, float(os.environ.get("SPAN_SOURCE_IDLE_S") or 1800))
    await run(door)
    check(asked == [False, True], f"the loop seeded, then asked for what changed ({asked})")
    want = (app.SPAN_SOURCE_POLL_S, idle)
    check(paced and all(p == want for p in paced),
          f"each wait asks for {want[0]:g} s while watched and {want[1]:g} s with nobody looking ({paced})")
    # a door that fails: 15 s while watched, the other pollers' IDLE_POLL_S otherwise — never half an hour, its
    # ok=false is an error in raphael's collector until the next ask clears it
    await run(broken)
    check(asked == [False, False] and paced and all(p == (15, None) for p in paced),
          f"a failing door is asked again in 15 s while watched and at IDLE_POLL_S with nobody looking ({paced})")
    check(getattr(app, "SPAN_SOURCE_IDLE_S", 0) > app.IDLE_POLL_S,
          "a door waits longer than the other pollers with nobody looking")


asyncio.run(main())
print(f"{'OK' if not FAIL else 'FAILED'}: {len(FAIL)} failure(s)")
sys.exit(1 if FAIL else 0)
