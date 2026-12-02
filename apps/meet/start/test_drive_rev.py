#!/usr/bin/env python3
"""A meeting's small files are not asked of «קבצים» again while the drive's change number holds (DGO-2212).

vps1, 2026-11-24: the 120 s look at the meetings (flow_to_drive) re-read every meeting's items.json and edits.jsonl from
the drive, because an answer was kept 10 s only — 1,574 `GET /api/fs/content` an hour with nobody at work, 973 of them
for a file that is not there. Now an answer is kept while `GET /api/changes` says the same number; a drive with no
number keeps the old rule. Run with Python >= 3.10: python3 test_drive_rev.py — this file and server.py, no network.
"""
import io
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
import urllib.error

HERE = pathlib.Path(__file__).resolve().parent
TMP = tempfile.mkdtemp(prefix="meet-drive-rev-")
os.environ["MEET_RECORDINGS"] = TMP
sys.path.insert(0, str(HERE))
import server  # noqa: E402

ROOM = "exu101"
FOLDER = f"/{server.DRIVE_FOLDER}/2026-11-20 · {ROOM}"


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


class Drive:
    """The drive in memory: its files, its change number, and every call made to it."""

    def __init__(self, rev="r1", files=None):
        self.rev, self.files, self.calls = rev, dict(files or {}), []
        self.folders = [FOLDER.rsplit("/", 1)[1]]
        self.changes_fail = None                            # an HTTP code /api/changes answers with, or None

    def raw(self, method, path, body=None, data=None, headers=None, timeout=120):
        """server._drive: (status, json)."""
        if path.startswith("/api/changes"):
            self.calls.append((method, "/api/changes"))
            if self.changes_fail:
                raise urllib.error.HTTPError("http://drive", self.changes_fail, "refused", {}, io.BytesIO(b""))
            return 200, {"rev": self.rev, "build": "t"}
        return 200, self.json(method, path, body)

    def json(self, method, path, body=None, missing=None, **kw):
        self.calls.append((method, path.split("?")[0]))
        if path.startswith("/api/changes"):
            return {"rev": self.rev, "build": "t"}
        if path.startswith("/api/fs?"):
            return {"folders": [{"name": n} for n in self.folders]}
        if path.startswith("/api/fs/content") and method == "PUT":
            return {}
        if path.startswith("/api/fs/mkdir"):
            return {}
        raise AssertionError(f"unexpected drive call {method} {path}")

    def open(self, method, path, data=None, headers=None, timeout=60):
        self.calls.append((method, path.split("?")[0]))
        name = path.rsplit("%2F", 1)[-1].rsplit("/", 1)[-1]
        if name not in self.files:
            raise urllib.error.HTTPError("http://drive", 404, "none", {}, io.BytesIO(b""))
        return io.BytesIO(self.files[name].encode("utf-8"))

    def count(self, what, method="GET"):
        return sum(1 for c in self.calls if c == (method, what))


class DriveRevTest(unittest.TestCase):
    def setUp(self):
        self.clock = [1_000_000.0]
        self.drive = Drive(files={"items.json": '{"task:1": {"state": "approved"}}'})
        self.real = (server._drive_json, server._drive_open, server.time.time, server.store_kind, server._drive)
        server._drive_json = self.drive.json
        server._drive_open = self.drive.open
        server._drive = self.drive.raw
        server.time.time = lambda: self.clock[0]
        server.store_kind = lambda: "drive"
        server._meta_cache.clear()
        server._room_folders.clear()
        server._folders.update(at=0.0, names=None, rev=None)
        server._drive_rev.update(at=0.0, rev=None)
        server._store_state.update(down_at=0.0, told_at=0.0)

    def tearDown(self):
        server._drive_json, server._drive_open, server.time.time, server.store_kind, server._drive = self.real

    def at(self, seconds):
        self.clock[0] = 1_000_000.0 + seconds

    def test_an_idle_drive_is_asked_for_a_file_once(self):
        for t in (0, 15, 130, 250, 1000, 1150):              # all within META_MAX (20 minutes)
            self.at(t)
            self.assertIn("approved", server.meta_text(ROOM, "items.json"))
        self.assertEqual(self.drive.count("/api/fs/content"), 1, self.drive.calls)
        self.assertLessEqual(self.drive.count("/api/changes"), 6)

    def test_a_missing_file_is_not_asked_for_again_either(self):
        for t in (0, 130, 250, 370):
            self.at(t)
            self.assertIsNone(server.meta_text(ROOM, "edits.jsonl"))
        self.assertEqual(self.drive.count("/api/fs/content"), 1, self.drive.calls)

    def test_a_change_anywhere_reads_the_file_again(self):
        self.at(0)
        server.meta_text(ROOM, "items.json")
        self.drive.files["items.json"] = '{"task:1": {"state": "rejected"}}'
        self.drive.rev = "r2"                              # link_tasks.py wrote it, from another process
        self.at(130)
        self.assertIn("rejected", server.meta_text(ROOM, "items.json"))
        self.assertEqual(self.drive.count("/api/fs/content"), 2)

    def test_within_meta_ttl_nothing_is_asked(self):
        self.at(0)
        server.meta_text(ROOM, "items.json")
        before = len(self.drive.calls)
        self.at(5)
        server.meta_text(ROOM, "items.json")
        self.assertEqual(len(self.drive.calls), before)

    def test_a_drive_with_no_change_number_keeps_the_age_rule(self):
        self.drive.rev = None
        for t in (0, 15, 30):
            self.at(t)
            server.meta_text(ROOM, "items.json")
        self.assertEqual(self.drive.count("/api/fs/content"), 3)

    def test_a_fresh_read_always_asks(self):
        self.at(0)
        server.meta_text(ROOM, "items.json")
        self.at(1)
        server.meta_text(ROOM, "items.json", fresh=True)
        self.assertEqual(self.drive.count("/api/fs/content"), 2)

    def test_its_own_write_is_read_once_more_then_kept(self):
        self.at(0)
        with server._store:
            server.meta_put(ROOM, "items.json", '{"task:2": {"state": "proposed"}}')
        self.drive.files["items.json"] = '{"task:2": {"state": "proposed"}}'
        self.drive.rev = "r2"
        for t in (15, 130, 250):
            self.at(t)
            self.assertIn("task:2", server.meta_text(ROOM, "items.json"))
        self.assertEqual(self.drive.count("/api/fs/content"), 1, self.drive.calls)

    def test_the_folder_list_is_kept_while_the_number_holds(self):
        for t in (0, 70, 200, 900):
            self.at(t)
            server._room_folders.clear()
            self.assertEqual(server.drive_folder(ROOM), FOLDER)
        self.assertEqual(self.drive.count("/api/fs"), 1, self.drive.calls)
        self.drive.rev = "r3"
        self.at(1000)
        server._room_folders.clear()
        server.drive_folder(ROOM)
        self.assertEqual(self.drive.count("/api/fs"), 2)

    def test_a_folder_made_here_is_listed_again_at_once(self):
        self.at(0)
        server.drive_folders()
        server._room_folders.clear()
        server.drive_folder("newroom", create=True)          # mkdir; the number may not have moved yet
        server.drive_folders()
        self.assertEqual(self.drive.count("/api/fs"), 2, self.drive.calls)

    def test_a_drive_that_does_not_answer_the_number_still_reads(self):
        self.drive.changes_fail = 500                          # only /api/changes fails: the store is not down
        self.at(0)
        self.assertIn("approved", server.meta_text(ROOM, "items.json"))
        self.at(30)
        self.assertIn("approved", server.meta_text(ROOM, "items.json"))
        self.assertEqual(self.drive.count("/api/fs/content"), 2)
        self.assertEqual(server._store_state["down_at"], 0.0, "a failing /api/changes marked the whole store down")

    def test_a_folder_made_after_a_miss_is_found(self):
        self.drive.folders = []                                # the room has no folder yet: nothing to read
        self.at(0)
        self.assertIsNone(server.meta_text(ROOM, "items.json"))
        self.drive.folders = [FOLDER.rsplit("/", 1)[1]]       # to_drive made it, link_tasks.py wrote items.json
        self.drive.rev = "r2"
        self.at(130)
        self.assertIn("approved", server.meta_text(ROOM, "items.json"))

    def test_a_kept_answer_is_asked_again_after_meta_max(self):
        self.at(0)
        server.meta_text(ROOM, "items.json")
        self.at(server.META_MAX + 30)
        server.meta_text(ROOM, "items.json")
        self.assertEqual(self.drive.count("/api/fs/content"), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
