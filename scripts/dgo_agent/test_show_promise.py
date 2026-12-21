#!/usr/bin/env python3
"""test_show_promise — `dgo agent show pending-…` says what became of a promise of the Claude door's line (DGO-3670).

    python3 scripts/dgo_agent/test_show_promise.py

Measured on the HP 2026-12-18: the line dropped the desk's worker `pending-53002f31-…` «stale» at 02:28:56Z, and its
`show` read «state idle (blank)» — the read of a fresh session, with the drop and its time nowhere. A promise waiting
in the line reads «queued #N», one being started «starting», and one the line gave up on says so, with its time.
Python 3.9, standard library only.
"""
from __future__ import annotations

import contextlib
import io
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import cli  # noqa: E402

PID = "pending-53002f31-8627-441a-8533-5cfc876605fc"


class Door:
    def __init__(self, answer):
        self.answer = answer

    def session(self, sid, fresh=False):
        return dict(self.answer)


def show(answer: dict) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.cmd_show(Door(answer), types.SimpleNamespace(id=PID, json=False))
    assert rc == 0
    return out.getvalue()


class ShowPromise(unittest.TestCase):
    BASE = {"id": PID, "title": "", "running": False, "blank": True, "preset": "claude-desktop", "turns": 0}

    def test_a_promise_the_line_dropped_says_so_with_its_time(self):
        said = show(dict(self.BASE, starting=False, failed="stale", maybe=False, failed_at="2026-12-18T02:28:56.318Z",
                         error="never started: it waited 31 min in the line"))
        self.assertIn("never started", said)
        self.assertIn("dropped from the line: stale at 2026-12-18 02:28:56Z", said)
        self.assertNotIn("idle", said, "never the read of a fresh session")

    def test_a_start_that_may_have_been_delivered_says_that(self):
        said = show(dict(self.BASE, starting=False, failed="not-confirmed", maybe=True,
                         failed_at="2026-12-18T02:28:56Z", error="typed, its session not seen yet"))
        self.assertIn("may have been delivered", said)
        self.assertIn("not-confirmed", said)

    def test_a_promise_waiting_in_the_line_reads_queued_with_its_place(self):
        said = show(dict(self.BASE, starting=True, queued=True, queue=3))
        self.assertIn("queued #3 in the line", said)
        self.assertNotIn("idle", said)
        said = show(dict(self.BASE, starting=True))
        self.assertIn("starting", said)

    def test_a_session_reads_as_before(self):
        said = show({"id": "local_4e051a4b", "title": "a worker", "running": False, "turns": 4, "queue": 0})
        self.assertIn("idle", said)
        self.assertNotIn("dropped", said)


if __name__ == "__main__":
    unittest.main()
