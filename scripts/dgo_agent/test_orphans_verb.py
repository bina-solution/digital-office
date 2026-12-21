#!/usr/bin/env python3
"""test_orphans_verb — `dgo agent orphans`: the checkout's uncommitted files whose writing session left every door,
by session, with its item, from the Claude door by default (DGO-3671).

    python3 scripts/dgo_agent/test_orphans_verb.py

Measured on the HP 2026-12-18: after the account switch, the desk found lane-2's, e01fc967's and lane-3's uncommitted
work only by searching the transcripts by hand (DGO-3642's comments). The door's `/v1/orphans` names them; this verb
reads it. Python 3.9, standard library only.
"""
from __future__ import annotations

import contextlib
import io
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import cli  # noqa: E402

ANSWER = {"checkout": "/home/owner/MyDGO", "days": 7, "caught": True, "transcripts": 726, "changed": 174, "held": 59,
          "unknown": 102, "unknown_paths": ["x"], "orphans": [
              {"path": "apps/sites/presence.py", "status": " M", "session": "local_aaaaaaaa-1111", "cli": "c1",
               "title": "DGO-3565 sites presence", "account": "44b14dc9-0000", "item": "DGO-3565",
               "at": "2026-12-18T05:00:00.000Z"},
              {"path": "notes/lane3.md", "status": "??", "session": None, "cli": "c2", "title": "", "account": None,
               "item": None, "at": "2026-12-18T04:00:00.000Z"},
              {"path": "apps/sites/app.py", "status": " M", "session": "local_aaaaaaaa-1111", "cli": "c1",
               "title": "DGO-3565 sites presence", "account": "44b14dc9-0000", "item": "DGO-3565",
               "at": "2026-12-18T03:00:00.000Z"}]}


class Door:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def call(self, method, path, body=None):
        self.asked.append((method, path))
        return self.answer


def run(answer, json_=False):
    door, out = Door(answer), io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = cli.cmd_orphans(door, types.SimpleNamespace(json=json_))
    assert rc == 0
    return door.asked, out.getvalue()


class Orphans(unittest.TestCase):
    def test_by_session_with_its_item_and_every_file(self):
        asked, text = run(ANSWER)
        self.assertEqual(asked, [("GET", "/v1/orphans")])
        self.assertIn("3 uncommitted files in /home/owner/MyDGO whose writing session left every door", text)
        self.assertIn("of 174 changed: 59 written by a session this door holds, 102 by no session's file tool in the "
                      "last 7 days", text)
        self.assertNotIn("changed after", text, "none later: not said")
        _, later = run(dict(ANSWER, later=12, later_paths=["platform.state.yaml"]))
        self.assertIn("last 7 days, 12 changed after their last file-tool write (a shell, git, another app) or gone",
                      later)
        blocks = text.split("\n\n")
        self.assertIn("DGO-3565  local_aaaaaaaa-1111", blocks[1])
        self.assertIn(" M apps/sites/presence.py", blocks[1])
        self.assertIn(" M apps/sites/app.py", blocks[1], "a session's files together, whatever their order")
        self.assertIn("account 44b14dc9", blocks[1])
        self.assertIn("no item  transcript c2", blocks[2], "a session no record names: its transcript")
        self.assertIn("?? notes/lane3.md", blocks[2])
        self.assertIn("never revert it blind", text)
        self.assertNotIn("still reading", text)

    def test_none_counted_and_a_door_still_reading_says_so(self):
        _, text = run(dict(ANSWER, orphans=[], caught=False, transcripts=12))
        self.assertIn("0 uncommitted files", text)
        self.assertIn("still reading its transcripts (12 so far)", text)
        self.assertNotIn("never revert", text)
        _, one = run(dict(ANSWER, orphans=ANSWER["orphans"][:1], days=1))
        self.assertIn("1 uncommitted file in", one, "counted, never «file(s)»")
        self.assertIn("in the last 1 day", one)

    def test_json_is_the_door_s_answer(self):
        import json
        _, text = run(ANSWER, json_=True)
        self.assertEqual(json.loads(text), ANSWER)

    def test_the_claude_door_by_default_and_app_wins(self):
        seen = []

        def client(**kw):
            seen.append(kw.get("app"))
            raise cli.AgentError("stop here", 1)
        with mock.patch.object(cli, "Client", client), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["orphans"])
            cli.main(["--app", "bina-ds", "orphans"])
            cli.main(["orphans", "--app", "bina-ds"])
            cli.main(["list"])
        self.assertEqual(seen, ["bina-claude", "bina-ds", "bina-ds", ""], "only `orphans` defaults to a door")


if __name__ == "__main__":
    unittest.main(verbosity=1)
