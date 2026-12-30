#!/usr/bin/env python3
"""test_azaria_verbs — a verb of Azaria's app that says it is `./dgo azaria <verb>` is one this command knows (DGO-3360).

    python3 scripts/dgo_agent/test_azaria_verbs.py

`dgo <app> <verb>` runs the app's hook for every app but her: «azaria» is this CLI's own name. `costs` was written, said
so in its help, and was refused as an invalid choice for two weeks. Standard library only; no DGO is asked.
"""
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
from dgo_agent import cli  # noqa: E402


def promised() -> dict:
    """{verb: the line that says it} of the hooks whose own help names `./dgo azaria <verb>` (or a former name of hers)."""
    out = {}
    for hook in sorted((REPO / "apps/azaria/hooks").iterdir()):
        text = hook.read_text(encoding="utf-8", errors="replace") if hook.is_file() else ""
        for line in re.findall(r"^#: .*", text, re.M):
            if re.search(rf"\./dgo (azaria|bina|bina-ds|agent) {re.escape(hook.name)}\b", line):
                out[hook.name] = line
    return out


class Verbs(unittest.TestCase):
    def test_what_a_hook_says_it_is_called_is_answered(self):
        verbs = promised()
        self.assertTrue({"board", "contract", "costs"} <= set(verbs), verbs)
        for verb, line in verbs.items():
            self.assertIn(f"./dgo azaria {verb}", line, "the name she has now")
            r = subprocess.run([sys.executable, str(REPO / "scripts/agent.py"), verb, "--help"], capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, f"dgo azaria {verb}: {r.stderr[-200:]}")

    def test_costs_asks_for_a_week_when_nothing_is_said(self):
        ran = []
        with mock.patch.object(cli.subprocess, "run", lambda cmd: ran.append(cmd) or SimpleNamespace(returncode=0)), \
             mock.patch.object(cli.time, "time", lambda: 1798540800.0):
            self.assertEqual(cli.cmd_costs(None, SimpleNamespace(since=None, until=None, top=12, json=False)), 0)
            cli.cmd_costs(None, SimpleNamespace(since="2026-12-15T13:47Z", until="2026-12-16T00:00Z", top=3, json=True))
        week = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(1798540800 - 7 * 86400))
        self.assertEqual(ran[0][1:], ["--since", week, "--top", "12"])
        self.assertEqual(ran[1][1:], ["--since", "2026-12-15T13:47Z", "--top", "3", "--until", "2026-12-16T00:00Z", "--json"])


if __name__ == "__main__":
    unittest.main()
