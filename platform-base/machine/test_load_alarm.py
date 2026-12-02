#!/usr/bin/env python3
"""test_load_alarm.py — a saturated machine is SAID: once, after five minutes, and closed when it is back (DGO-2231).

Measured 2026-11-24/25: the HP at load 22–80 on 6 cores for hours, its links' door not answering — and no notice
anywhere. The watch's decisions are pinned here: readings are handed to load_watch(), and the notices service is a
recorder in place of app._notify / app._get_json.

    python3 platform-base/machine/test_load_alarm.py      (inside the machine image: it imports the app)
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


SENT: list[tuple[str, str, dict | None]] = []
OPEN: list[dict] = []


def notify(method, url, body=None):
    SENT.append((method, url, body))
    if body and method == "POST" and url == app.NOTIFY_URL:
        OPEN.append({"id": len(OPEN) + 1, "source_id": body["source_id"], "is_read": False, "level": body["level"]})
    return True


app._notify = notify
app._get_json = lambda url: {"notifications": OPEN}


def posts():
    return [b for m, u, b in SENT if m == "POST" and u == app.NOTIFY_URL and b]


def ticks(n, load15, cores=6):
    for _ in range(n):
        app.load_watch(load15, cores)


ticks(app.LOAD_SUSTAIN_TICKS - 1, 30.0)
check(posts() == [], "a load not yet held five minutes says nothing")
ticks(1, 30.0)
check(len(posts()) == 1 and posts()[0]["level"] == "error" and posts()[0]["source_id"] == "machine-load",
      "held five minutes at 5x the cores: one error notice")
ticks(50, 30.0)
check(len(posts()) == 1, "…and only one, however long it lasts")
ticks(1, 8.0)
check(app._load_alarm_state["over"] and not any(u.endswith("/read") for _, u, _ in SENT),
      "a load still over 1x the cores does not close it")
ticks(1, 5.0)
check(not app._load_alarm_state["over"] and any(u.endswith("/1/read") for _, u, _ in SENT),
      "back under 1x the cores: the notice is closed")

SENT.clear()
OPEN.clear()
ticks(app.LOAD_SUSTAIN_TICKS, 13.0)
check(len(posts()) == 1 and posts()[0]["level"] == "warn", "2x–5x the cores: a warning")
check(app.load_alarm(1.5, 2) is None and app.load_alarm(4.0, 2)["level"] == "warn"
      and app.load_alarm(12.0, 2)["level"] == "error" and app.load_alarm(9.0, 0) is None,
      "the sentence: fine under 2x, warn from 2x, error from 5x, nothing without a core count")

print(f"\n{'FAILED ' + str(len(FAIL)) if FAIL else 'all passed'}")
sys.exit(1 if FAIL else 0)
