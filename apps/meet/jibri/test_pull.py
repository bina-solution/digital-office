#!/usr/bin/env python3
"""apps/meet — the recorder takes what the meeting providers offer (jibri/pull.py), with the door and ffmpeg played
by stand-ins and the placing done by the real tool (tools/import/import_recording.py) in a temporary store.

Run: python3 apps/meet/jibri/test_pull.py     (no docker, no network)
What it holds: an offered recording becomes ONE meeting, stamped on the recorder's own clock, and its provider is
told; nothing is asked while a meeting is recorded; an item that cannot be taken is told to its provider with the
reason and left for an hour; a round that died after placing does not fetch the file again; and no copy of an
offered file is ever left beside the store.
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL_DIR = os.path.join(HERE, "..", "tools", "import")
sys.path.insert(0, TOOL_DIR)                       # in the recorder the tool is mounted beside the puller
os.environ["MEET_RECORDER_WATCH_SECRET"] = "a-secret-of-the-test"
os.environ["TZ"] = "Asia/Jerusalem"                 # the recorder's own (docker-compose.yml)
if hasattr(time, "tzset"):
    time.tzset()
spec = importlib.util.spec_from_file_location("meet_pull", os.path.join(HERE, "pull.py"))
pull = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pull)
imp = pull.imp


def ffmpeg_stand_in(cmd, timeout=3600, watch=None):
    """ffprobe / ffmpeg / the finalize script, as the tool calls them: every file is H.264 + AAC in an mp4, unless
    its bytes begin with «MUTE» (no sound)."""
    cmd = cmd[3:] if cmd[:3] == ["nice", "-n", "15"] else cmd
    if cmd[0] == "ffprobe":
        with open(cmd[-1], "rb") as f:
            mute = f.read(4) == b"MUTE"
        streams = [{"codec_type": "video", "codec_name": "h264"}] + ([] if mute else [{"codec_type": "audio", "codec_name": "aac"}])
        return 0, json.dumps({"streams": streams, "format": {"duration": "600.0", "format_name": "mov,mp4,m4a,3gp,3g2,mj2",
                                                               "tags": {"major_brand": "mp42"}}})
    if cmd[0] == "ffmpeg":
        with open(cmd[-1], "wb") as f:
            f.write(b"OGG!")
        return 0, ""
    raise AssertionError("unexpected program: %r" % cmd)


class Door:
    """meet-start's recorder door and, behind it, one provider «zoom»: its outbox, its files, what it was told."""

    def __init__(self):
        self.calls, self.items, self.files = [], [], {}
        self.taken, self.refused, self.deaf_to_taken, self.providers = [], [], False, ["zoom"]

    def offer(self, rid, body, start="2026-11-24T10:00:00Z", size=None, **more):
        self.files[rid] = body
        item = {"id": rid, "source": "zoom", "source_id": "uuid-" + rid, "title": "פגישה עם ספק", "host": "host@example.com",
                "start_time": start, "when": start.replace("T", " ").rstrip("Z"), "room_hint": "zoom-hint", "take": "video.mp4",
                "files": [{"name": "video.mp4", "kind": "MP4", "bytes": len(body) if size is None else size}]}
        item.update(more)
        self.items.append(item)

    def __call__(self, path, body, timeout=60):
        self.calls.append((path, dict(body)))
        if path.endswith("/file"):
            return io.BytesIO(self.files[body["id"]])
        op = body.get("op")
        if op == "list":
            out = {"ok": True, "providers": self.providers}
        elif op == "outbox":
            out = {"ok": True, "items": [i for i in self.items if i["id"] not in [t["id"] for t in self.taken]]}
        elif op == "taken":
            if self.deaf_to_taken:
                raise pull.DoorError("the door did not answer (timeout)")
            self.taken.append(body)
            out = {"ok": True}
        elif op == "refused":
            self.refused.append(body)
            out = {"ok": True}
        else:
            raise AssertionError("an op nobody expected: %r" % body)
        return io.BytesIO(json.dumps(out).encode())

    def ops(self):
        return [("file" if p.endswith("/file") else b.get("op")) for p, b in self.calls]


class PullTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.tmp.name, "recordings")
        self.stages = os.path.join(self.tmp.name, ".meet-import")
        os.mkdir(self.store)
        self.door = Door()
        pull.door, pull.STORE, pull._left = self.door, self.store, {}
        imp.run, imp.FINALIZE, imp.JIBRI_HEALTH = ffmpeg_stand_in, os.path.join(self.tmp.name, "no-finalize.sh"), ""
        self.lines = []
        pull.say = lambda *w: self.lines.append(" ".join(str(x) for x in w))
        # the machine's own free disk is not what these tests are about: a round refuses a recording below DISK_RESERVE
        # free, and the Dell's runner had less than that during a proof — 12 of these failed there (217's proof,
        # 2026-12-03). The test of that rule sets its own (test_no_room_on_the_disk_is_said_before_a_byte_moves).
        self._disk_usage = pull.shutil.disk_usage
        pull.shutil.disk_usage = lambda p: type("U", (), {"free": imp.DISK_RESERVE + (1 << 40)})()

    def tearDown(self):
        pull.shutil.disk_usage = self._disk_usage
        self.tmp.cleanup()

    def left_beside_the_store(self):
        """What is beside the store but the door's one fixed file (its lock)."""
        return sorted(n for n in os.listdir(self.stages) if n != ".lock") if os.path.isdir(self.stages) else []

    def recording(self):
        live = os.path.join(self.store, "live-session")
        os.mkdir(live)
        with open(os.path.join(live, "exu108_2026-11-24-10-00-00.mp4"), "wb") as f:
            f.write(b"being written now")

    def test_an_office_with_no_provider_is_asked_one_small_question(self):
        self.door.providers = []
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual(self.door.ops(), ["list"])

    def test_an_offered_recording_becomes_one_meeting_on_the_recorders_clock(self):
        body = b"zoom's own mp4 " * 200000                 # 3 MB: more than one piece
        self.door.offer("r1", body)
        self.assertEqual(pull.one_round(), 1, self.lines)
        self.assertEqual(self.door.ops(), ["list", "outbox", "file", "taken"])
        session, = os.listdir(self.store)
        self.assertTrue(session.startswith("zoom-"))
        folder = os.path.join(self.store, session)
        # 10:00 UTC on 24.11 is 12:00 in Jerusalem: the room and the file say what the people of the office lived
        self.assertIn("zoom-261124-1200_2026-11-24-12-00-00.mp4", os.listdir(folder))
        video = os.path.join(folder, "zoom-261124-1200_2026-11-24-12-00-00.mp4")
        with open(video, "rb") as f:
            self.assertEqual(f.read(), body, "every byte, in order")
        with open(os.path.join(folder, "metadata.json"), encoding="utf-8") as f:
            meta = json.load(f)
        self.assertEqual((meta["source"]["kind"], meta["source"]["id"], meta["source"]["title"], meta["source"]["host"]),
                         ("zoom", "uuid-r1", "פגישה עם ספק", "host@example.com"))
        self.assertEqual(meta["initiator"], {"id": "import:zoom"})
        self.assertEqual(self.door.taken, [{"op": "taken", "provider": "zoom", "id": "r1", "session": session,
                                            "file": "zoom-261124-1200_2026-11-24-12-00-00.mp4"}])
        self.assertEqual(self.left_beside_the_store(), [], "no copy of the file is left beside the store")
        self.assertEqual(os.stat(video).st_nlink, 1, "and the meeting's video is the one name its bytes have")
        # the next round: the provider offers nothing more, and nothing is fetched
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual(self.door.ops()[4:], ["list", "outbox"])

    def test_nothing_is_asked_while_a_meeting_is_recorded(self):
        self.door.offer("r1", b"bytes")
        self.recording()
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual(self.door.calls, [], "not a question, not a byte")

    def test_a_meeting_that_begins_between_two_items_ends_the_round(self):
        self.door.offer("r1", b"first meeting")
        self.door.offer("r2", b"second meeting", start="2026-11-24T11:00:00Z")
        real = pull.take

        def take_then_a_meeting_begins(provider, item):
            out = real(provider, item)
            self.recording()
            return out
        pull.take = take_then_a_meeting_begins
        try:
            self.assertEqual(pull.one_round(), 1)
        finally:
            pull.take = real
        self.assertEqual(self.door.ops(), ["list", "outbox", "file", "taken"], "the second item was not touched")
        self.assertEqual(pull._left, {}, "and it is not «left for an hour»: it was never the item's fault")

    def test_a_meeting_that_begins_during_a_download_stops_it(self):
        self.door.offer("r1", b"x" * (3 << 20))
        pull.FETCH_LOOK_BYTES, looks = 1 << 20, []
        real = imp.recording_now

        def a_meeting_begins(store):                    # free for the round, the item and the ask; then bytes arrive
            looks.append(1)
            return len(looks) > 3
        imp.recording_now = a_meeting_begins
        try:
            self.assertEqual(pull.one_round(), 0)
        finally:
            imp.recording_now, pull.FETCH_LOOK_BYTES = real, 64 << 20
        self.assertEqual((os.listdir(self.store), self.left_beside_the_store()), ([], []), "nothing placed, nothing kept")
        self.assertEqual((self.door.refused, pull._left), ([], {}), "the item is not at fault: asked again next round")
        self.assertTrue(any("a meeting began" in line for line in self.lines), self.lines)

    def test_a_file_with_no_size_or_too_many_bytes_is_not_taken(self):
        self.door.offer("r1", b"bytes", size=0)
        self.assertEqual(pull.one_round(), 0)
        self.assertIn("did not say how big", self.door.refused[0]["why"])
        self.assertNotIn("file", self.door.ops(), "an unbounded stream is never begun")
        self.door.refused, pull._left = [], {}
        self.door.items, self.door.calls = [], []
        self.door.offer("r2", b"y" * 5000, size=10)
        self.assertEqual(pull.one_round(), 0)
        self.assertIn("more than the 10 bytes", self.door.refused[0]["why"])
        self.assertEqual((os.listdir(self.store), self.left_beside_the_store()), ([], []))

    def test_a_door_that_does_not_answer_is_the_next_rounds(self):
        self.door.offer("r1", b"bytes")
        real = self.door.__call__

        def deaf(path, body, timeout=60):
            if path.endswith("/file"):
                raise pull.DoorError("the door did not answer (TimeoutError)", later=True)
            return real(path, body, timeout)
        pull.door = deaf
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual((self.door.refused, pull._left), ([], {}), "meet-start restarting is not the item's fault")

    def test_who_opened_it_is_never_the_providers_word(self):
        self.door.offer("r1", b"bytes", initiator="qa-host")
        self.assertEqual(pull.one_round(), 1, self.lines)
        session, = os.listdir(self.store)
        with open(os.path.join(self.store, session, "metadata.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["initiator"], {"id": "import:zoom"}, "a provider cannot hide a meeting from the workflow")

    @unittest.skipUnless(hasattr(os, "fork"), "the lock is the recorder's Linux's")
    def test_another_import_running_is_the_next_rounds_and_no_fault_of_the_item(self):
        import fcntl
        self.door.offer("r1", b"one meeting")
        os.makedirs(self.stages, exist_ok=True)
        with open(os.path.join(self.stages, ".lock"), "a+") as other:   # `dgo meet import` by hand, running now
            fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(pull.one_round(), 0)
        self.assertEqual((self.door.ops(), self.door.refused, pull._left), (["list", "outbox"], [], {}))
        self.assertEqual(pull.one_round(), 1, self.lines)

    def test_a_file_that_arrives_short_is_not_a_meeting_and_its_provider_is_told(self):
        self.door.offer("r1", b"half of it", size=5000)
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual(os.listdir(self.store), [])
        self.assertEqual(self.left_beside_the_store(), [])
        self.assertEqual([(r["id"], "bytes arrived" in r["why"]) for r in self.door.refused], [("r1", True)])
        self.assertEqual(self.door.taken, [])
        # …and it is left for an hour, not asked every five minutes
        calls = len(self.door.calls)
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual(self.door.ops()[calls:], ["list", "outbox"])
        pull._left[("zoom", "r1")] = time.time() - 1          # the hour passed
        self.door.items[0]["files"][0]["bytes"] = len(b"half of it")
        self.assertEqual(pull.one_round(), 1, self.lines)

    def test_a_recording_the_tool_refuses_is_told_with_the_tools_own_reason(self):
        self.door.offer("r1", b"MUTE: a file with no sound")
        self.assertEqual(pull.one_round(), 0)
        self.assertEqual(len(self.door.refused), 1)
        self.assertIn("no sound", self.door.refused[0]["why"])
        self.assertEqual((os.listdir(self.store), self.left_beside_the_store()), ([], []))

    def test_a_round_that_died_after_placing_does_not_fetch_again(self):
        self.door.offer("r1", b"one meeting's bytes")
        self.door.deaf_to_taken = True
        self.assertEqual(pull.one_round(), 0, "placed, but the provider did not hear it")
        self.assertEqual(len(os.listdir(self.store)), 1)
        self.door.deaf_to_taken = False
        calls = len(self.door.calls)
        self.assertEqual(pull.one_round(), 1)
        self.assertEqual(self.door.ops()[calls:], ["list", "outbox", "taken"], "told again — and the file was NOT brought again")
        self.assertEqual(len(os.listdir(self.store)), 1, "one meeting")
        self.assertEqual(self.door.taken[0]["session"], os.listdir(self.store)[0])

    def test_no_room_on_the_disk_is_said_before_a_byte_moves(self):
        import collections
        import shutil
        real = shutil.disk_usage
        shutil.disk_usage = lambda p: collections.namedtuple("usage", "total used free")(1 << 40, 1 << 40, imp.DISK_RESERVE + 10)
        try:
            self.door.offer("r1", b"x" * 1000)
            self.assertEqual(pull.one_round(), 0)
        finally:
            shutil.disk_usage = real
        self.assertEqual(self.door.ops(), ["list", "outbox", "refused"], "no file was asked for")
        self.assertIn("not enough room", self.door.refused[0]["why"])

    def test_a_provider_that_gives_no_time_in_utc_is_taken_at_its_word(self):
        self.door.offer("r1", b"bytes", start="", when="2026-11-24 09:30", room_hint="phone-241124")
        self.door.items[0]["when"] = "2026-11-24 09:30"
        self.assertEqual(pull.one_round(), 1, self.lines)
        session, = os.listdir(self.store)
        self.assertIn("phone-241124_2026-11-24-09-30-00.mp4", os.listdir(os.path.join(self.store, session)))

    def test_one_item_that_breaks_does_not_end_the_round(self):
        self.door.offer("bad", b"x")
        self.door.offer("r2", b"a good meeting", start="2026-11-24T11:00:00Z")
        del self.door.files["bad"]                             # the door raises a KeyError for it: no stand-in answer
        self.assertEqual(pull.one_round(), 1, self.lines)
        self.assertEqual([t["id"] for t in self.door.taken], ["r2"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
