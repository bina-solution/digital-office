#!/usr/bin/env python3
"""test_config_path — the agent client's token cache is ~/.config/dgo/agent.json, and a cache a release before 0.4.1
wrote under ~/.config/bbox/ is read until the new one exists, never written (DGO-2484, msg 2207; until cli-108).

    python3 scripts/dgo_agent/test_config_path.py

Python 3.9, standard library only; XDG_CONFIG_HOME is a temporary folder, never the operator's cached tokens.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dgo_agent import client  # noqa: E402

HOME = Path(os.environ["XDG_CONFIG_HOME"])
NEW, FORMER = HOME / "dgo" / "agent.json", HOME / "bbox" / "agent.json"


class ConfigPath(unittest.TestCase):
    def setUp(self):
        for p in (NEW, FORMER):
            p.unlink(missing_ok=True)

    def write(self, path: Path, cfg: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cfg), encoding="utf-8")

    def test_paths(self):
        self.assertEqual((client.CONFIG_PATH, client.FORMER_CONFIG_PATH), (NEW, FORMER))

    def test_nothing_cached_is_empty(self):
        self.assertEqual(client.load_config(), {})

    def test_the_former_cache_is_read_while_the_new_one_is_not_there(self):
        self.write(FORMER, {"token": "old"})
        self.assertEqual(client.load_config(), {"token": "old"})

    def test_the_new_cache_wins(self):
        self.write(FORMER, {"token": "old"})
        self.write(NEW, {"token": "new"})
        self.assertEqual(client.load_config(), {"token": "new"})

    def test_a_broken_new_cache_falls_back_to_the_former(self):
        self.write(FORMER, {"token": "old"})
        NEW.parent.mkdir(parents=True, exist_ok=True)
        NEW.write_text("{not json", encoding="utf-8")
        self.assertEqual(client.load_config(), {"token": "old"})

    def test_save_writes_the_new_path_only_0600(self):
        self.write(FORMER, {"token": "old"})
        client.save_config({"token": "fresh"})
        self.assertEqual(json.loads(NEW.read_text(encoding="utf-8")), {"token": "fresh"})
        self.assertEqual(NEW.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(FORMER.read_text(encoding="utf-8")), {"token": "old"})
        self.assertEqual(client.load_config(), {"token": "fresh"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
