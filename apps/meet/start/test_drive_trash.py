#!/usr/bin/env python3
"""EXU-149 — what a person put in drive's trash is never copied back into «קבצים».

`_in_drive` — what the copier asks before each file — against a stand-in drive: a file in the tree; a file trashed
out of its live meeting folder; a meeting folder trashed after its recording ended (stops it) and a LATER meeting
with the same folder name (copied: the same room on the same day is the same folder); a trashed folder made again
by a copy in flight (still stops the trashed recording); a same-named folder trashed elsewhere (not ours); the trash
read in pages; read afresh after a «missing» (a copy follows). And the transcript writer (`_flow_folder_trashed`)
leaves a meeting whose own folder lies in the trash.

Harvested from Exampleu's office with the fix (exampleu/main 0c4256f98). The stand-in drive also answers /api/changes
with no number (an engine that has none): this line's `drive_folders` asks the drive's change number first (DGO-2212).

Run with Python ≥ 3.10 (server.py's own): python3 test_drive_trash.py — no network, no drive.
"""
import datetime
import io
import os
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from urllib.parse import parse_qs, unquote, urlsplit

HERE = pathlib.Path(__file__).resolve().parent
os.environ["MEET_RECORDINGS"] = tempfile.mkdtemp(prefix="meet-trash-")
sys.path.insert(0, str(HERE))
import server  # noqa: E402


def utc(s):
    return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc).timestamp()


TOP = "/" + server.DRIVE_FOLDER
LIVE, GONE, REBORN = TOP + "/2026-11-26 · exu110", TOP + "/2026-11-26 · verify-lobby-1803", TOP + "/2026-11-26 · verify-lobby-1809"
TREE = {"/": "", TOP: "P", LIVE: "L", LIVE + "/exu110.mp4": "f1", REBORN: "R2"}      # REBORN: made again after the trash
TRASH_FOLDERS = [{"name": "2026-11-28 · lobby", "parent": "P", "last": "2026-11-28 14:30"},   # newest first, as drive
                 {"name": "2026-11-26 · verify-lobby-1803", "parent": "P", "last": "2026-11-28 00:55"},
                 {"name": "2026-11-26 · verify-lobby-1809", "parent": "P", "last": "2026-11-28 00:55"},
                 {"name": "2026-11-28 · lobby", "parent": "P", "last": "2026-11-28 09:30"},   # the morning's, trashed
                 {"name": "2026-11-27 · exu111", "parent": "SOMEWHERE-ELSE", "last": "2026-11-28 00:55"}]
LIVE_NAMES = ["2026-11-26 · exu110", "2026-11-26 · verify-lobby-1809"]              # «פגישות»'s folders in the tree
PAGE1 = [{"name": f"old-{i}.pdf", "folder": "Q"} for i in range(999)] + [{"name": "exu110.ogg", "folder": "L"}]
PAGE2 = [{"name": "exu110.srt.old", "folder": "L"}]
CALLS = []


def fake_drive(method, path, body=None, timeout=60):
    CALLS.append(path)
    u = urlsplit(path)
    if u.path == "/api/changes":
        return 200, {}                                          # an engine with no change number
    if u.path == "/api/files":
        q = parse_qs(u.query)
        assert q.get("trash") == ["1"]
        off = int((q.get("offset") or ["0"])[0])
        return 200, {"files": PAGE1 if off == 0 else PAGE2 if off == 1000 else [], "folders": TRASH_FOLDERS}
    if u.path == "/api/fs":
        p = unquote(path[len("/api/fs?path="):])
        if p in TREE:
            return 200, {"folder": {"id": TREE[p], "name": p.rsplit("/", 1)[-1], "path": p}, "files": [], "folders": []}
        raise urllib.error.HTTPError(path, 404, "not found", {}, io.BytesIO(b""))
    raise AssertionError(f"unexpected drive call {method} {path}")


def rec(day, room, ended):
    return {"started": day + "T10:00:00", "room": room, "mtime": utc(ended)}


class TrashIsADecision(unittest.TestCase):
    def setUp(self):
        self.real, self.real_json = server._drive, server._drive_json
        server._drive = fake_drive
        server._drive_json = lambda method, path, **kw: {"folders": [{"name": n} for n in LIVE_NAMES]}
        server._trash_seen.update(at=-1e12, ids={}, ended=0.0)
        CALLS.clear()

    def tearDown(self):
        server._drive, server._drive_json = self.real, self.real_json

    def reads(self):
        return sum(1 for c in CALLS if c.startswith("/api/files?trash=1") and "offset=0" in c)

    def test_in_the_tree(self):
        folder = server._meeting_folder(rec("2026-11-26", "exu110", "2026-11-26 12:00"))
        self.assertTrue(server._in_drive(folder + "/exu110.mp4"))

    def test_file_trashed_out_of_its_live_folder(self):
        folder = server._meeting_folder(rec("2026-11-26", "exu110", "2026-11-26 12:00"))
        self.assertTrue(server._in_drive(folder + "/exu110.ogg"))

    def test_a_trashed_file_on_the_second_page(self):
        folder = server._meeting_folder(rec("2026-11-26", "exu110", "2026-11-26 12:00"))
        self.assertTrue(server._in_drive(folder + "/exu110.srt.old"))
        self.assertTrue(any("offset=1000" in c for c in CALLS))

    def test_new_file_in_a_live_folder_is_copied(self):
        folder = server._meeting_folder(rec("2026-11-26", "exu110", "2026-11-26 12:00"))
        self.assertFalse(server._in_drive(folder + "/exu110-b.mp4"))

    def test_folder_trashed_after_its_recording_ended(self):
        folder = server._meeting_folder(rec("2026-11-26", "verify-lobby-1803", "2026-11-26 20:05"))
        self.assertEqual(folder, GONE)
        self.assertTrue(server._in_drive(folder + "/verify-lobby-1803_2026-11-26-20-03-50.ogg"))

    def test_a_later_meeting_in_the_same_folder_name_is_copied(self):
        folder = server._meeting_folder(rec("2026-11-26", "verify-lobby-1803", "2026-11-28 09:30"))
        self.assertFalse(server._in_drive(folder + "/verify-lobby-1803_2026-11-28-09-00-00.ogg"))

    def test_a_trashed_folder_made_again_by_a_copy_in_flight(self):
        folder = server._meeting_folder(rec("2026-11-26", "verify-lobby-1809", "2026-11-26 20:11"))
        self.assertEqual(folder, REBORN)
        self.assertTrue(server._in_drive(folder + "/verify-lobby-1809_2026-11-26-20-10-00.mp4"))

    def test_new_meeting_is_copied_even_if_a_namesake_is_trashed_elsewhere(self):
        folder = server._meeting_folder(rec("2026-11-27", "exu111", "2026-11-27 12:00"))
        self.assertFalse(server._in_drive(folder + "/exu111.mp4"))

    def test_trash_read_once_while_it_answers_and_afresh_after_a_missing(self):
        folder = server._meeting_folder(rec("2026-11-26", "exu110", "2026-11-26 12:00"))
        server._in_drive(folder + "/exu110.ogg")
        server._in_drive(folder + "/exu110.ogg")
        self.assertEqual(self.reads(), 1, "trashed answers come from one reading")
        server._in_drive(folder + "/new-1.mp4")
        server._in_drive(folder + "/new-2.mp4")
        self.assertEqual(self.reads(), 2, "a «missing» is followed by a copy, so the next file reads the trash again")

    def test_a_name_trashed_twice_keeps_its_latest_trash(self):
        folder = server._meeting_folder(rec("2026-11-28", "lobby", "2026-11-28 14:00"))    # the afternoon's meeting
        self.assertTrue(server._in_drive(folder + "/lobby_2026-11-28-13-00-00.mp4"), "trashed again at 14:30")

    def test_the_transcript_writer_leaves_this_meetings_trashed_folder(self):
        days = {"verify-lobby-1803": "2026-11-26", "exu110": "2026-11-26", "exu112": "2026-11-28"}
        recs = [{"room": "verify-lobby-1803", "started": "2026-11-26T20:03:50", "mtime": utc("2026-11-26 20:05"),
                 "done": True}]
        real = server.meeting_date, server.recordings
        server.meeting_date = lambda room: days[room]
        server.recordings = lambda limit=300: recs
        try:
            server._folders.update(at=0.0, names=None)
            server._room_folders.clear()
            self.assertTrue(server._flow_folder_trashed("verify-lobby-1803"), "no live folder; its own folder trashed after it")
            self.assertFalse(server._flow_folder_trashed("exu110"), "a live folder: written as before")
            self.assertFalse(server._flow_folder_trashed("exu112"), "never had a folder: made as before")
            days["lobby"] = "2026-11-29"                                           # «lobby» trashed on 28.11, meets 29.11
            self.assertFalse(server._flow_folder_trashed("lobby"), "another day's folder in the trash is not this meeting's")
            days["lobby"] = "2026-11-28"
            recs.append({"room": "lobby", "started": "2026-11-28T14:40:00", "mtime": utc("2026-11-28 15:00"), "done": False})
            self.assertTrue(server._flow_folder_trashed("lobby"), "a meeting still being recorded there does not count")
            recs[-1]["done"] = True
            self.assertFalse(server._flow_folder_trashed("lobby"), "a later meeting the same day (ended after the trash)")
            recs[-1]["mtime"] = utc("2026-11-28 14:00")
            self.assertTrue(server._flow_folder_trashed("lobby"), "the meeting that was trashed (ended before 14:30)")
        finally:
            server.meeting_date, server.recordings = real

    def test_other_errors_still_raise(self):
        def broken(method, path, body=None, timeout=60):
            raise urllib.error.HTTPError(path, 502, "bad gateway", {}, io.BytesIO(b""))
        server._drive = broken
        with self.assertRaises(urllib.error.HTTPError):
            server._in_drive(LIVE + "/exu110.mp4")


if __name__ == "__main__":
    unittest.main(verbosity=2)
