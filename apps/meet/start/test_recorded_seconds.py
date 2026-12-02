#!/usr/bin/env python3
"""A recording's length (DGO-2118, msg 825): its watchdog's measure (capture.json), else — an imported recording, where
no watchdog ran — the duration `dgo meet import` measured (import.json). Before, an imported meeting ended at the
file's mtime, the moment of the import: msg825 (recorded 2026-11-10, 3 minutes, imported 11-27) played as 403 hours.
Run: python3 test_recorded_seconds.py (or pytest). Needs nothing but server.py.
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("MEET_JWT_SECRET", "test-secret-" + "x" * 32)
os.environ.setdefault("MEET_HOST", "meet.example.test")
sys.path.insert(0, str(HERE))
import server  # noqa: E402


class RecordedSeconds(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.saved = server.RECORDINGS
        server.RECORDINGS = self.root
        os.makedirs(os.path.join(self.root, "s1"))
        self.rec = {"session": "s1", "file": "msg825_2026-11-10-23-47-00.mp4"}
        self.base = os.path.join(self.root, "s1", "msg825_2026-11-10-23-47-00")

    def tearDown(self):
        server.RECORDINGS = self.saved
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, suffix, doc):
        with open(self.base + suffix, "w", encoding="utf-8") as f:
            json.dump(doc, f)

    def test_watchdog_measure(self):
        self.write(".capture.json", {"recorded_seconds": 5100.5})
        self.assertEqual(server.recorded_seconds(self.rec), 5100.5)

    def test_imported_recording_uses_the_import_measure(self):
        self.write(".import.json", {"kind": "import", "duration": 186.2})
        self.assertEqual(server.recorded_seconds(self.rec), 186.2)

    def test_watchdog_first(self):
        self.write(".capture.json", {"recorded_seconds": 60.0})
        self.write(".import.json", {"duration": 186.2})
        self.assertEqual(server.recorded_seconds(self.rec), 60.0)

    def test_a_zero_or_broken_measure_falls_through(self):
        self.write(".capture.json", {"recorded_seconds": 0})
        with open(self.base + ".import.json", "w", encoding="utf-8") as f:
            f.write("{")
        self.assertIsNone(server.recorded_seconds(self.rec))
        self.write(".import.json", {"duration": 186.2})
        self.assertEqual(server.recorded_seconds(self.rec), 186.2)

    def test_nothing_measured(self):
        self.assertIsNone(server.recorded_seconds(self.rec))


if __name__ == "__main__":
    unittest.main(verbosity=2)
