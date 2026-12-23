#!/usr/bin/env python3
"""test_list_everything — `dgo agent list --everything` is every conversation Azaria's app lists under «הכל» (DGO-3676).

    python3 scripts/dgo_agent/test_list_everything.py

The owner, msg 5735: «הרשימה של השנים זה כל מה שרואים ביישום עזריה > הכל» — Azaria's sessions and each Claude app's,
in one list. The app merges them at /ui/sessions, which takes a person's sign-in; the CLI's token gets a 403 there, so
the CLI reads the two doors itself. Measured on the HP 2026-12-21: 1012 of Azaria's + 220 of bina-claude's = 1232.
A Claude app that does not answer is said on stderr and the list goes on. Python 3.9, standard library only.
"""
from __future__ import annotations

import contextlib
import io
import json
import re
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import cli  # noqa: E402
from dgo_agent.client import AgentError  # noqa: E402


class Door:
    def __init__(self, sessions=None, fails=None):
        self.sessions, self.fails, self.timeout, self.office = sessions or [], fails, 60.0, ""

    def call(self, method, path, body=None):
        if self.fails:
            raise AgentError(self.fails)
        return {"sessions": [dict(s) for s in self.sessions]}


class BadJson(Door):
    def call(self, method, path, body=None):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")   # a 200 whose body is not JSON (the reader)


AZARIA = [{"id": "session-a1", "title": "בדיקה", "updated_at": "2026-12-21T06:00:00Z"},
          {"id": "session-a2", "title": "blank", "blank": True, "updated_at": "2026-12-21T05:00:00Z"}]
CLAUDE = [{"id": "local_c1", "title": "release", "running": True, "updated_at": "2026-12-21T04:00:00Z"},
          {"id": "local_c2", "title": "old", "archived": True, "updated_at": "2026-12-20T04:00:00Z"}]


def run(claude_door, json_out=True, everything=True):
    out, err = io.StringIO(), io.StringIO()
    a = types.SimpleNamespace(fresh=False, all=False, json=json_out, everything=everything)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.cmd_list(Door(AZARIA), a, door=lambda app: claude_door)
    assert rc == 0
    return out.getvalue(), err.getvalue()


class ListEverything(unittest.TestCase):
    def setUp(self):
        self._apps = cli.claude_apps
        cli.claude_apps = lambda: ["bina-claude"]

    def tearDown(self):
        cli.claude_apps = self._apps

    def test_both_doors_one_list_marked_by_engine(self):
        rows = json.loads(run(Door(CLAUDE))[0])
        self.assertEqual({(r["id"], r["engine"], r["app"]) for r in rows},
                         {("session-a1", "azaria", "bina-ds"), ("local_c1", "claude", "bina-claude")})

    def test_a_claude_app_that_does_not_answer_is_said_and_the_list_goes_on(self):
        out, err = run(Door(fails="HTTP 502 from the door"))
        self.assertEqual([r["id"] for r in json.loads(out)], ["session-a1"])
        self.assertIn("bina-claude: not listed (HTTP 502 from the door)", err)

    def test_the_rows_say_whose_they_are_and_the_running_one_comes_first(self):
        out, _ = run(Door(CLAUDE), json_out=False)
        lines = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in out.splitlines() if ln.strip()]   # a colour terminal's codes
        self.assertTrue(lines[0].startswith("claude ") and "local_c1" in lines[0], lines)
        self.assertTrue(lines[1].startswith("azaria ") and "session-a1" in lines[1], lines)

    def test_an_office_whose_default_is_claude_lists_each_conversation_once(self):
        door = Door(AZARIA + [dict(CLAUDE[0], engine="claude"), dict(CLAUDE[1], engine="claude")])
        out, err = io.StringIO(), io.StringIO()
        a = types.SimpleNamespace(fresh=False, all=False, json=True, everything=True)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli.cmd_list(door, a, door=lambda app: Door(CLAUDE))
        rows = json.loads(out.getvalue())
        self.assertEqual(sorted(r["id"] for r in rows), ["local_c1", "session-a1"])
        self.assertEqual([r["app"] for r in rows if r["id"] == "local_c1"], ["bina-claude"])

    def test_a_door_that_answers_no_json_is_said_too(self):
        out, err = run(BadJson())
        self.assertEqual([r["id"] for r in json.loads(out)], ["session-a1"])
        self.assertIn("bina-claude: not listed", err)

    def test_another_office_is_refused_in_words(self):
        door = Door(AZARIA)
        door.office = "exampleu"
        with self.assertRaises(AgentError) as e:
            cli.every_session(door, types.SimpleNamespace(fresh=False), door=lambda app: Door(CLAUDE))
        self.assertIn("this office's own list", e.exception.message)

    def test_without_the_flag_the_list_is_azarias_door_alone(self):
        rows = json.loads(run(Door(CLAUDE), everything=False)[0])
        self.assertEqual([r["id"] for r in rows], ["session-a1"])
        self.assertNotIn("engine", rows[0])


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):          # it prints Hebrew: UTF-8 io on Windows too (G10)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    unittest.main()
