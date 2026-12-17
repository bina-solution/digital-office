#!/usr/bin/env python3
"""test_idle_alarm.py — a container that burns while the computer rests is SAID: once, after two windows, and closed
when it rests again (DGO-3180).

telegram-desktop burned a flat 0.31 cores for at least 11 hours (until 2026-12-09 13:22) and no notice said it. The
watch's decisions are pinned here: minutes are handed to idle_watch() as the record writes them, and the notices service
is a recorder in place of app._notify / app._get_json; the base is a record written into a temporary directory.

    python3 platform-base/machine/test_idle_alarm.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


SENT: list[tuple[str, str, dict | None]] = []
OPEN: list[dict] = []


def notify(method, url, body=None):
    SENT.append((method, url, body))
    if body and method == "POST" and url == app.NOTIFY_URL:
        OPEN.append({"id": len(OPEN) + 1, "source_id": body["source_id"], "is_read": False, "level": body["level"]})
    return True


app._notify = notify
app._get_json = lambda url: {"notifications": OPEN}
W = app.IDLE_WINDOW_MIN
NOW = 1_765_000_000.0


def posts():
    return [b for m, u, b in SENT if m == "POST" and u == app.NOTIFY_URL and b]


def closed():
    return [u for _, u, _ in SENT if u.endswith("/read")]


def reset(base=None):
    SENT.clear()
    OPEN.clear()
    app._idle_state.update({"win": [], "held": {}, "over": set(), "said_on": {}, "synced": True,
                            "base": base or {}, "base_at": NOW})


def minutes(n, top, load15=1.0, cores=6, quiet=True):
    for _ in range(n):
        app.idle_watch(top, load15, cores, NOW, quiet=quiet)


BURN = [["telegram-desktop-hp", 0.31], ["plane-db-hp", 0.03]]
REST = [["plane-db-hp", 0.03]]

reset()
minutes(W, BURN)
check(posts() == [], "one window of a flat burn says nothing yet")
minutes(W - 1, BURN)
check(posts() == [], "…nor 59 minutes of it")
minutes(1, BURN)
check(len(posts()) == 1 and posts()[0]["source_id"] == "machine-idle-telegram-desktop-hp"
      and posts()[0]["level"] == "warn" and "0.31" in posts()[0]["title"],
      "two windows in a row: one warning, for that container, with its number")
minutes(3 * W, BURN)
check(len(posts()) == 1, "…and only one, however long it lasts")
check(not closed(), "a container still burning keeps its notice open")
minutes(W, REST)
check(closed() == [f"{app.NOTIFY_URL}/1/read"] and "telegram-desktop-hp" not in app._idle_state["over"],
      "its first window at rest closes it")

reset()
minutes(2 * W, BURN, load15=3.0, cores=6)
check(app._idle_state["win"] == [] and posts() == [], "a minute at load half the cores or over is not a rest minute")
minutes(2 * W, BURN, quiet=False)
check(app._idle_state["win"] == [] and posts() == [], "nor one the watch is told is not quiet")
desk_now, heavy = app._desk_now, app.desk.heavy_slot
app._desk_now, app.desk.heavy_slot = (lambda: {"in_use": True}), (lambda locks, proc: {"held": False})
app.idle_watch(BURN, 1.0, 6, NOW)
check(app._idle_state["win"] == [], "the computer in use (desk.json): not a rest minute")
app._desk_now, app.desk.heavy_slot = (lambda: {"in_use": False}), (lambda locks, proc: {"held": True})
app.idle_watch(BURN, 1.0, 6, NOW)
check(app._idle_state["win"] == [], "the heavy-work slot held: not a rest minute")
app._desk_now, app.desk.heavy_slot = (lambda: None), (lambda locks, proc: {"held": None})
app.idle_watch(BURN, 1.0, 6, NOW)
check(len(app._idle_state["win"]) == 1, "no desk reading and no slot on this office: a low load is rest")
app._desk_now, app.desk.heavy_slot = desk_now, heavy

reset()
minutes(2 * W, BURN)
app._idle_state.update({"base": {"telegram-desktop-hp": 0.08}, "base_at": NOW})
minutes(W, [["telegram-desktop-hp", 0.12]])
check(not closed() and "telegram-desktop-hp" in app._idle_state["over"],
      "while said, judged against the base it was said on: a base that rose with the burn does not close it")
minutes(W, REST)
check(len(closed()) == 1 and not app._idle_state["said_on"], "…and its first window at rest still does")

reset()
OPEN.extend([{"id": 7, "source_id": "machine-idle-old-hp", "is_read": False, "level": "warn"},
             {"id": 8, "source_id": "machine-idle-telegram-desktop-hp", "is_read": False, "level": "warn"},
             {"id": 9, "source_id": "machine-load", "is_read": False, "level": "warn"}])
app._idle_state["synced"] = False
minutes(2 * W, BURN)
check(posts() == [] and closed() == [f"{app.NOTIFY_URL}/7/read"] and app._idle_state["synced"],
      "after a restart its open notices are taken back: the one now at rest closed, the one still burning not said twice")
minutes(2 * W, [])
check(app._idle_state["win"] == [], "a minute with no container measured (the recorder's first) is not kept")

reset()
burst = [[["browser42-browser-hp", 1.0]]] * 5 + [[["browser42-browser-hp", 0.0]]] * (W - 5)
for _ in range(2):
    for top in burst:
        app.idle_watch(top, 1.0, 6, NOW, quiet=True)
check(posts() == [], "a burst that rests most of the window is not a burner")

reset(base={"bina-claude-desktop-hp": 0.08, "telegram-desktop-hp": 0.5})
minutes(2 * W, [["bina-claude-desktop-hp", 0.12], ["telegram-desktop-hp", 0.31]])
check([p["source_id"] for p in posts()] == ["machine-idle-telegram-desktop-hp"],
      "judged against its own rest (0.12 on a base of 0.08 is not twice it), and a base is never over 0.1 cores")

reset()
minutes(2 * W, BURN)
minutes(W, [["n8n-worker-1-hp", 0.0]])
check(len(closed()) == 1, "a container gone from the record while said is closed too")

reset()
app._notify = lambda method, url, body=None: False
minutes(2 * W, BURN)
check(not app._idle_state["over"] and app._idle_state["held"].get("telegram-desktop-hp") == 0,
      "a post the notices service refused is not counted as said")
app._notify = notify

check(app.idle_alarm("x", [0.03] * W, 0.0) is None and app.idle_alarm("x", [0.05] * W, 0.0) is not None
      and app.idle_alarm("x", [], 0.0) is None,
      "the sentence: nothing at 0.03 (under twice the 0.02 floor), said at 0.05, nothing without minutes")

def record(d: Path, hours: int) -> None:
    """A record of `hours` hours ending at NOW: three minutes in four busy (load 9 on 6 cores, a-hp at 2 cores — so a
    base that let them in would be 2.0), the fourth at rest, a-hp at 0.05 in each and b-hp at 0.2 in every third; and
    three lines the record cannot vouch for."""
    (d / "history").mkdir()
    days: dict[str, list[str]] = {}
    t0 = NOW - hours * 3600
    bad = [{"t": int(t0), "load15": 1.0, "cores": 6, "top": [["x-hp"]]},
           {"t": int(t0), "load15": 1.0, "cores": 6, "top": [["x-hp", None]]},
           {"t": int(t0), "load15": 1.0, "cores": "six", "top": [["x-hp", 9.0]]}]
    days.setdefault(time.strftime("%Y-%m-%d", time.gmtime(t0)), []).extend(json.dumps(r) for r in bad)
    for i in range(hours * 60):
        t = int(t0 + i * 60)
        busy = i % 4 != 0
        top = [["a-hp", 2.0]] if busy else [["a-hp", 0.05]] + ([["b-hp", 0.2]] if i % 3 == 0 else [])
        days.setdefault(time.strftime("%Y-%m-%d", time.gmtime(t)), []).append(
            json.dumps({"t": t, "load15": 9.0 if busy else 1.0, "cores": 6, "top": top}))
    for day, rows in days.items():
        (d / "history" / f"{day}.jsonl").write_text("".join(r + "\n" for r in rows), encoding="utf-8")


with tempfile.TemporaryDirectory() as d:
    app.POWER_DIR = Path(d)
    record(Path(d), 48)
    app._idle_state["base_at"] = 0.0
    base = app._idle_base(NOW)
    check(base.get("a-hp") == 0.05, "the base: a container's median over the rest minutes, the busy ones left out")
    check(base.get("b-hp") == 0.0, "…a minute it is not named in counting 0")
    check("x-hp" not in base, "…and a line the record cannot vouch for left out, not the hour's base")
    app._idle_state["base"] = {"kept": 1.0}
    check(app._idle_base(NOW + 60) == {"kept": 1.0}, "the base is read once an hour, not each window")
    check(app._idle_base(NOW + 3600).get("a-hp") == 0.05, "…and again an hour later")

with tempfile.TemporaryDirectory() as d:
    app.POWER_DIR = Path(d)
    record(Path(d), 6)
    app._idle_state["base_at"] = 0.0
    check(app._idle_base(NOW) == {}, "no base while the record holds under a day of rest")

print(f"\n{'FAILED ' + str(len(FAIL)) if FAIL else 'all passed'}")
sys.exit(1 if FAIL else 0)
