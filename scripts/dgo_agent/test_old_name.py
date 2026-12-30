#!/usr/bin/env python3
"""test_old_name — `dgo agent` still runs, and says once, on stderr, that it is `dgo azaria` now (DGO-3965).

    python3 scripts/dgo_agent/test_old_name.py

Python 3.9, standard library only. The last case runs the checkout's own `./dgo`, for its --help alone.
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from dgo_agent import cli, over_computer  # noqa: E402

NOTICE = "dgo agent is now called dgo azaria"


def said(argv, word="agent", **env) -> str:
    os.environ.update({"DGO_AGENT_WORD": word, **env})
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        cli.old_name_notice(argv)
    return err.getvalue()


class OldName(unittest.TestCase):
    def test_the_former_word_is_told_the_name_in_one_line(self):
        self.assertEqual(said(["list"]).count("\n"), 1)
        self.assertIn(NOTICE, said(["list"]))
        self.assertIn(NOTICE, said(["--help"]), "whoever asks for help is the one who is learning it")
        self.assertIn(NOTICE, said(["send", "x", "print it with --json please"]), "a message's words are not a flag")

    def test_the_right_word_and_a_script_hear_nothing(self):
        self.assertEqual(said(["list"], word="azaria"), "")
        self.assertEqual(said(["list"], word=""), "", "the hooks run agent.py itself")
        for quiet in (["list", "--json"], ["-q", "list"], ["list", "--quiet"]):
            self.assertEqual(said(quiet), "", quiet)

    def test_nothing_of_it_is_handed_on(self):
        said(["list"], DGO_AGENT_NOTICE="off")
        self.assertFalse({"DGO_AGENT_WORD", "DGO_AGENT_NOTICE"} & set(os.environ))

    def test_an_office_that_runs_it_for_another_says_nothing(self):
        self.assertEqual(said(["list"], DGO_AGENT_NOTICE="off"), "")
        script = over_computer.agent_script(["list"], "exw")
        self.assertLess(script.index("DGO_AGENT_NOTICE=off"), script.index("exec ./dgo agent list"))

    def test_the_far_side_is_called_by_the_name_its_own_dgo_knows(self):
        # the last line of the far script, run in a checkout whose `dgo` prints the word it was given
        last = over_computer.agent_script(["show", "a b"], "exw").rsplit("export DGO_AGENT_NOTICE=off && ", 1)[1]
        for case, word in (("  agent|azaria)", "azaria"), ("  azaria)", "azaria"), ("  agent)", "agent"),
                           ("  agent)   # azaria's door", "agent")):
            with tempfile.TemporaryDirectory() as d:
                dgo = Path(d) / "dgo"
                dgo.write_text(f'#!/bin/sh\necho "$1|$2|$3"; exit 0\ncase "$1" in\n{case} ;;\nesac\n', encoding="utf-8")
                dgo.chmod(0o755)
                got = subprocess.run(["sh", "-c", last], cwd=d, capture_output=True, text=True, timeout=60)
            self.assertEqual((got.stdout, got.returncode), (f"{word}|show|a b\n", 0), case)
        # and this checkout's own `dgo` is one that knows it
        self.assertRegex((REPO / "dgo").read_text(encoding="utf-8"), r"(?m)^ +([a-z]+[|])*azaria([|][a-z]+)*[)]")

    def run_dgo(self, word):
        return subprocess.run(["bash", str(REPO / "dgo"), word, "--help"], capture_output=True, text=True, timeout=300)

    def test_dgo_says_which_word_was_typed(self):
        old, new = self.run_dgo("agent"), self.run_dgo("azaria")
        self.assertEqual((old.returncode, new.returncode, old.stdout), (0, 0, new.stdout))
        self.assertIn(NOTICE, old.stderr)
        self.assertNotIn(NOTICE, new.stderr + new.stdout)


if __name__ == "__main__":
    unittest.main()
