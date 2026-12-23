#!/usr/bin/env python3
"""An update of bina-ds waits only for bina-ds's own turns, not for the Claude app's (msg 1915, DGO-2565).

While the office's default engine is «claude», bina-ds's /v1/sessions lists the Claude app's conversations beside the
harness's (adapter/engine.mjs, `engine: "claude"`). They run in that app, so restarting bina-ds never cuts them —
counted as running, they held every update of the HP to its bound. Runs the REAL `turns_running` of
apps/bina-ds/self-update.sh in bash, with `curl` stubbed to answer a list.

    python3 apps/bina-ds/test_self_update_turns.py
"""
import json
import os
import pathlib
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).with_name("self-update.sh")
TEXT = SCRIPT.read_text(encoding="utf-8")


def piece():
    """The function, as the script has it."""
    start = TEXT.index("turns_running() {")
    end = TEXT.index("\n}\n", start) + 3
    return TEXT[start:end]


def turns(sessions):
    with tempfile.TemporaryDirectory() as tmp:
        token = pathlib.Path(tmp, "api-token")
        token.write_text("t\n")
        answer = pathlib.Path(tmp, "sessions.json")
        answer.write_text(json.dumps({"sessions": sessions}))
        script = (piece() + "\n"
                  + 'curl() { cat "%s"; }\n' % answer
                  + 'turns_running cid\n')
        env = {**os.environ, "API_TOKEN_FILE": str(token), "BINA_DS_SELF_UPDATE_API_URL": "http://door"}
        out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, timeout=30)
        return out.returncode, out.stdout.strip()


class TurnsRunning(unittest.TestCase):
    def test_only_the_harness_turns_count(self):
        rows = [{"id": "session-a", "running": True},
                {"id": "session-b", "running": False},
                {"id": "local_1", "running": True, "engine": "claude", "app": "bina-claude"},
                {"id": "local_2", "running": True, "engine": "claude", "app": "bina-claude"}]
        self.assertEqual(turns(rows), (0, "1"))

    def test_claude_alone_is_quiet(self):
        rows = [{"id": "local_%d" % i, "running": True, "engine": "claude"} for i in range(7)]
        self.assertEqual(turns(rows), (0, "0"))

    def test_no_engine_field_still_counts(self):
        self.assertEqual(turns([{"id": "session-a", "running": True}, {"id": "session-c", "running": True}]), (0, "2"))


if __name__ == "__main__":
    unittest.main()
