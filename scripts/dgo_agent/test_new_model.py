#!/usr/bin/env python3
"""test_new_model — `dgo agent new|do --model provider/model[@effort]` opens the session on that model (DGO-3700).

    python3 scripts/dgo_agent/test_new_model.py

The owner, msg 6014 («למה עברת להשתמש בפאבל בלי שהגדרתי לך»): workers opened with `dgo agent new` ran on Fable while
the group's model was Opus — the CLI sent no model, and the door took the app's own. A session opens on the office's
model unless its caller names another; `--model` is how it names one, in `agent model --set`'s spelling. The Claude door
takes it in POST /v1/sessions (its first message starts the session on it); a door whose session exists at once (the
harness) has it selected before the first message; a model the door does not list is refused before anything opens.
Python 3.9, standard library only.
"""
from __future__ import annotations

import contextlib
import io
import sys
import types
import unittest
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):                     # a failure prints Hebrew: UTF-8 on every host (G10)
    _stream.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import cli  # noqa: E402

CLAUDE_MODELS = {"default": {"provider": "anthropic", "model": "claude-opus-5-5"},
                 "models": [{"id": "claude-opus-5-5"}, {"id": "claude-haiku-5-5"}], "groups": []}
HARNESS_MODELS = {"default": {"provider": "deepseek-official", "model": "deepseek-flash"},
                  "groups": [{"id": "deepseek-official", "models": [{"id": "deepseek-flash"}, {"id": "deepseek-v4-pro"}]}]}


class Door:
    """A door that records its calls: a promise (`pending-…`) on the Claude door, a session at once on the harness."""

    def __init__(self, models, opens="pending-1"):
        self.models, self.opens, self.calls = models, opens, []

    def call(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/v1/models":
            return self.models
        if path == "/v1/sessions":
            return {"id": self.opens, "preset": "x"}
        if path.endswith("/messages"):
            return {"id": "local_new"}
        return {}


def run(fn, door, **args):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(door, types.SimpleNamespace(**args))


def new(door, model):
    return run(cli.cmd_new, door, text=["hello"], cwd=None, title=None, preset=None, file=[], model=model, json=False,
               follow=False, thinking=False, verbose=False)


class NewModel(unittest.TestCase):
    def posts(self, door):
        return [(p, b) for m, p, b in door.calls if m == "POST"]

    def test_the_claude_door_takes_the_model_in_the_start(self):
        door = Door(CLAUDE_MODELS)
        self.assertEqual(new(door, "claude/claude-haiku-5-5@low"), 0)
        self.assertEqual(self.posts(door), [
            ("/v1/sessions", {"provider": "claude", "model": "claude-haiku-5-5", "effort": "low"}),
            ("/v1/sessions/pending-1/messages", {"text": "hello", "files": []})])

    def test_no_model_sends_none_and_asks_no_catalog(self):
        door = Door(CLAUDE_MODELS)
        self.assertEqual(new(door, None), 0)
        self.assertEqual(door.calls[0], ("POST", "/v1/sessions", {}), "the door's — the office's — model")
        self.assertNotIn("/v1/models", [p for _, p, _ in door.calls])

    def test_a_session_that_exists_at_once_has_it_selected_before_its_first_message(self):
        door = Door(HARNESS_MODELS, opens="s-42")
        self.assertEqual(new(door, "deepseek-official/deepseek-v4-pro"), 0)
        self.assertEqual([p for p, _ in self.posts(door)], ["/v1/sessions", "/v1/sessions/s-42/model", "/v1/sessions/s-42/messages"])
        self.assertEqual(self.posts(door)[1][1], {"provider": "deepseek-official", "model": "deepseek-v4-pro"})

    def test_a_model_the_door_does_not_list_is_refused_before_anything_opens(self):
        door = Door(CLAUDE_MODELS)
        with self.assertRaises(cli.AgentError) as e:
            new(door, "claude/opus")
        self.assertIn("is not a model of this door", str(e.exception))
        self.assertEqual(self.posts(door), [], "nothing opened on another model in silence")

    def test_a_harness_model_on_a_door_that_opens_in_the_claude_app_is_refused_before_its_first_message(self):
        door = Door({"models": CLAUDE_MODELS["models"], "groups": HARNESS_MODELS["groups"]})   # bina-ds on «claude»
        with self.assertRaises(cli.AgentError) as e:
            new(door, "deepseek-official/deepseek-v4-pro")
        self.assertIn("opens the session in the Claude app", str(e.exception))
        self.assertEqual([p for p, _ in self.posts(door)], ["/v1/sessions"], "no message: nothing was sent")

    def test_the_spelling_is_model_sets(self):
        with self.assertRaises(cli.AgentError) as e:
            new(Door(CLAUDE_MODELS), "claude-opus-5-5")
        self.assertIn("--model takes provider/model[@effort]", str(e.exception))

    def test_lane_owner_rides_on_the_first_message_and_none_sends_no_lane(self):
        # DGO-3703: the run's manager opens in the Claude door's owner lane, never behind workers' turns for the cap
        door = Door(CLAUDE_MODELS)
        self.assertEqual(run(cli.cmd_new, door, text=["hello"], cwd=None, title=None, preset=None, file=[], model=None,
                             lane="owner", json=False, follow=False, thinking=False, verbose=False), 0)
        self.assertEqual(self.posts(door)[-1], ("/v1/sessions/pending-1/messages",
                                                {"text": "hello", "files": [], "lane": "owner"}))
        door = Door(CLAUDE_MODELS)
        self.assertEqual(new(door, None), 0)
        self.assertNotIn("lane", self.posts(door)[-1][1])
        self.assertEqual(cli.build_parser().parse_args(["new", "--lane", "owner", "hi"]).lane, "owner")

    def test_do_opens_its_item_on_the_model_named(self):
        door = Door(CLAUDE_MODELS)
        rc = run(cli.cmd_do, door, ref="DGO-12", text=[], session=None, preset=None, model="claude/claude-opus-5-5",
                 json=False, follow=False, thinking=False, verbose=False)
        self.assertEqual(rc, 0)
        self.assertEqual(self.posts(door)[0], ("/v1/sessions", {"title": "DGO-12", "provider": "claude", "model": "claude-opus-5-5"}))

    def test_do_into_a_going_session_takes_no_model(self):
        with self.assertRaises(cli.AgentError) as e:
            run(cli.cmd_do, Door(CLAUDE_MODELS), ref="DGO-12", text=[], session="local_x", preset=None,
                model="claude/claude-opus-5-5", json=False, follow=False, thinking=False, verbose=False)
        self.assertIn("--model is for a new session", str(e.exception))


if __name__ == "__main__":
    unittest.main()
