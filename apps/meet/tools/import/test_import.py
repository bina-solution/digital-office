#!/usr/bin/env python3
"""apps/meet — `dgo meet import`: the placing, with ffmpeg and the finalize script played by a stand-in, and the
hook itself, with the engine played by a stand-in.

Run: python3 apps/meet/tools/import/test_import.py     (no docker, no network, a temporary store)
What it holds: a recording is placed the way the recorder leaves one, WHOLE and in one step; the same recording
twice — two runs at once, or once by hand and once by an automation — is one meeting; nothing in the store is ever
touched by a run that fails; nothing is brought in while the recorder records, or onto a disk with no room; a
refusal is always one JSON line; what is placed is what start/server.py lists; and the hook asks the recorder
BEFORE it copies a file anywhere, and removes its own copy whatever happens.
"""
import collections
import contextlib
import errno
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
spec = importlib.util.spec_from_file_location("import_recording", os.path.join(HERE, "import_recording.py"))
imp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(imp)
imp.JIBRI_HEALTH = ""                               # Jibri is never asked from a test (a test says what it answers)
REAL_RUN, REAL_JIBRI = imp.run, imp.jibri_busy
REAL_RENAME, REAL_LISTDIR, REAL_CHMOD, REAL_DISK = os.rename, os.listdir, os.chmod, shutil.disk_usage
REAL_CHOWN, REAL_EUID = getattr(os, "chown", None), getattr(os, "geteuid", None)
Usage = collections.namedtuple("usage", "total used free")


def read(path, mode="r"):
    with open(path, mode, **({} if "b" in mode else {"encoding": "utf-8"})) as f:
        return f.read()


class Stand:
    """ffprobe / ffmpeg / the finalize script, as the tool calls them. A file's NAME says what it holds:
    «…sound…» has no picture, «…mute…» has no sound, «…junk…» is not media, «…broken…» makes ffmpeg fail,
    «.webm» is another container and another picture (vp9), «.mov» is QuickTime's own wrapper around H.264,
    «…hevc…» is an mp4 whose picture is not H.264, «…amr…» an mp4 whose sound a browser does not play, «…cover…» a
    sound with an album picture, «…nolen…» a file whose length is not known; a video named «…nofinal…» gets no sound
    from the finalize script. `while_running`, when set, is called as a program runs — and the watch is then asked,
    as the real `run` asks it every few seconds."""

    def __init__(self):
        self.calls, self.while_running = [], None

    def __call__(self, cmd, timeout=3600, watch=None):
        polite = cmd[:3] == ["nice", "-n", "15"]
        cmd = cmd[3:] if polite else cmd
        self.calls.append({"cmd": cmd, "polite": polite})
        out = self.answer(cmd)
        if cmd[0] != "ffprobe" and self.while_running:
            self.while_running()
        stop = watch() if watch else None
        if stop is not None:
            raise stop
        return out

    def answer(self, cmd):
        if cmd[0] == "ffprobe":
            path = cmd[-1]
            if "junk" in path:
                return 1, "Invalid data found when processing input"
            vcodec = "vp9" if path.endswith(".webm") else "hevc" if "hevc" in path else "mjpeg" if "cover" in path else "h264"
            streams = ([] if "sound" in path else [{"codec_type": "video", "codec_name": vcodec,
                                                    "disposition": {"attached_pic": 1 if "cover" in path else 0}}]) + (
                [] if "mute" in path else [{"codec_type": "audio", "codec_name": "amr_nb" if "amr" in path else "aac"}])
            fmt = "matroska,webm" if path.endswith(".webm") else "mov,mp4,m4a,3gp,3g2,mj2"
            brand = "qt  " if path.endswith(".mov") else "isom"
            return 0, json.dumps({"streams": streams, "format": {"duration": "N/A" if "nolen" in path else "61.5",
                                                                 "format_name": fmt, "tags": {"major_brand": brand}}})
        if cmd[0] == "ffmpeg":
            src, dst = cmd[[i for i, a in enumerate(cmd) if a == "-i"][-1] + 1], cmd[-1]
            if "broken" in src or "broken" in dst:
                return 1, "Conversion failed!"
            with open(dst, "wb") as f:
                f.write(b"OGG!" if dst.endswith(".ogg.part") else b"MP4 made from " + os.path.basename(src).encode())
            return 0, ""
        if cmd[0] == "sh":                                   # the office's finalize: the sound and its notes
            folder = cmd[-1]
            for n in os.listdir(folder):
                if n.endswith(".mp4") and "nofinal" not in n:
                    for ext, body in ((".ogg", b"OGG by finalize"), (".silence.json", b"{}"), (".holes.json", b'{"pct": 9}')):
                        with open(os.path.join(folder, n[:-4] + ext), "wb") as f:
                            f.write(body)
            return 0, ""
        raise AssertionError("unexpected program: %r" % cmd)

    def made(self, ending):
        return [c for c in self.calls if c["cmd"][0] == "ffmpeg" and c["cmd"][-1].endswith(ending)]


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.tmp.name, "recordings")
        self.stages = os.path.join(self.tmp.name, ".meet-import")
        self.inbox = os.path.join(self.tmp.name, "inbox")
        os.mkdir(self.store)
        os.mkdir(self.inbox)
        self.final = os.path.join(self.inbox, "meet-finalize.sh")       # in the inbox: tree() does not count it
        open(self.final, "w").close()
        self.stand = Stand()
        imp.run, imp.FINALIZE = self.stand, self.final

    def tearDown(self):
        os.rename, os.listdir, os.chmod, shutil.disk_usage = REAL_RENAME, REAL_LISTDIR, REAL_CHMOD, REAL_DISK
        imp.jibri_busy = REAL_JIBRI
        if REAL_CHOWN:
            os.chown, os.geteuid = REAL_CHOWN, REAL_EUID
        self.tmp.cleanup()

    def src(self, name, body=b"the bytes of a zoom recording"):
        p = os.path.join(self.inbox, name)
        with open(p, "wb") as f:
            f.write(body)
        return p

    def raw(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = imp.main(argv)
        lines = buf.getvalue().strip().splitlines()
        self.assertEqual(len(lines), 1, "exactly one JSON line comes out: %r" % lines)
        return code, json.loads(lines[0])

    def go(self, *extra, file=None, room="room108", when="2026-11-24 10:00"):
        return self.raw(["--file", file, "--room", room, "--when", when, "--store", self.store] + list(extra))

    def tree(self, top=None):
        """Every file under the test's folder but the inbox, and but the door's one fixed file (its lock, empty)."""
        top = top or self.tmp.name
        return {os.path.relpath(os.path.join(d, n), top): os.path.getsize(os.path.join(d, n))
                for d, _, names in os.walk(top) for n in names
                if not os.path.join(d, n).startswith(self.inbox) and os.path.join(d, n) != os.path.join(self.stages, ".lock")}

    def no_stage_left(self):
        self.assertEqual([n for n in (os.listdir(self.stages) if os.path.isdir(self.stages) else []) if n != ".lock"], [])

    def disk(self, free):
        shutil.disk_usage = lambda p: Usage(50 << 30, (50 << 30) - free, free)

    # ── the placing ────────────────────────────────────────────────────────────────────────────────────────────
    def test_a_video_is_placed_as_the_recorder_leaves_one(self):
        body = b"zoom video bytes " * 100
        code, out = self.go("--source", "zoom", "--source-id", "abc/DEF+123==", "--title", "פגישה עם ספק", "--who",
                            "אבי, נועה ; רון", "--host", "אבי", file=self.src("GMT20261124-meeting.mp4", body))
        self.assertEqual((code, out["ok"], out["state"]), (0, True, "imported"), out)
        folder = os.path.join(self.store, out["session"])
        self.assertTrue(imp.SESSION_RE.fullmatch(out["session"]) and out["session"].startswith("zoom-"))
        self.assertEqual(out["file"], "room108_2026-11-24-10-00-00.mp4")
        self.assertEqual(read(os.path.join(folder, out["file"]), "rb"), body, "an mp4 video is the same bytes, not a re-encode")
        self.assertEqual(sorted(os.listdir(folder)), ["metadata.json", "room108_2026-11-24-10-00-00.import.json",
                                                      "room108_2026-11-24-10-00-00.mp4", "room108_2026-11-24-10-00-00.ogg",
                                                      "room108_2026-11-24-10-00-00.silence.json"],
                         "the office's finalize ran; its «holes» alarm is not kept for a recording made elsewhere")
        self.assertGreater(out["audio_bytes"], 0)
        meta = json.loads(read(os.path.join(folder, "metadata.json")))
        self.assertEqual([p["name"] for p in meta["participants"]], ["אבי", "נועה", "רון"])
        self.assertEqual(meta["initiator"], {"id": "import:zoom"})
        self.assertEqual((meta["source"]["kind"], meta["source"]["id"], meta["source"]["title"], meta["source"]["sound_only"]),
                         ("zoom", "abc/DEF+123==", "פגישה עם ספק", False))
        self.assertEqual(os.stat(folder).st_mode & 0o055, 0o055, "«פגישות» reads the folder")
        self.no_stage_left()
        self.assertTrue(all(c["polite"] for c in self.stand.calls if c["cmd"][0] in ("ffmpeg", "sh")), "never at the recorder's own priority")

    def test_the_store_gets_the_meeting_whole_in_one_step(self):
        seen = []

        def spy(a, b):
            seen.append((sorted(os.listdir(a)), os.path.exists(b)))
            REAL_RENAME(a, b)
        os.rename = spy
        code, out = self.go(file=self.src("call.mp4"))
        os.rename = REAL_RENAME
        self.assertEqual(code, 0, out)
        self.assertEqual(len(seen), 1, "one rename puts it there")
        self.assertEqual(seen[0], (["metadata.json", "room108_2026-11-24-10-00-00.import.json", "room108_2026-11-24-10-00-00.mp4",
                                    "room108_2026-11-24-10-00-00.ogg", "room108_2026-11-24-10-00-00.silence.json"], False))

    def test_what_is_placed_is_what_the_meetings_screen_lists(self):
        start = os.path.join(HERE, "..", "..", "start")
        os.environ.setdefault("MEET_RECORDINGS", self.store)
        sys.path.insert(0, start)
        try:
            sspec = importlib.util.spec_from_file_location("meet_start_server_for_the_import_test", os.path.join(start, "server.py"))
            server = importlib.util.module_from_spec(sspec)
            sspec.loader.exec_module(server)
        finally:
            sys.path.remove(start)
        server.RECORDINGS = self.store
        _, out = self.go("--source", "zoom", "--source-id", "u1", "--who", "אבי, נועה", file=self.src("call.mp4"))
        rows = server.recordings()
        self.assertEqual(len(rows), 1, rows)
        r = rows[0]
        self.assertEqual((r["session"], r["file"], r["room"], r["started"], r["people"], r["done"], r["initiator"], r["audio"]),
                         (out["session"], out["file"], "room108", "2026-11-24 10:00", ["אבי", "נועה"], True, "import:zoom", out["audio"]))
        self.assertGreater(r["audio_bytes"], 0)
        self.assertFalse(r["holes"], "no «the recording was damaged» for a recording made elsewhere")

    def test_sound_alone_gets_a_still_picture(self):
        code, out = self.go(file=self.src("phone-sound.m4a"))
        self.assertEqual((code, out["state"], out["sound_only"]), (0, "imported", True), out)
        made = self.stand.made(".mp4")
        self.assertEqual(len(made), 1)
        self.assertIn("color=c=black:s=320x180:r=1", made[0]["cmd"])
        self.assertTrue(out["session"].startswith("import-"))
        cmd = made[0]["cmd"]
        self.assertEqual(cmd[cmd.index("-t") + 1], "61.500", "the picture is as long as the sound, said in seconds")
        self.assertNotIn("-shortest", cmd, "beside -t it dropped a short sound's picture altogether (vps1)")
        self.assertGreater(cmd.index("-t"), max(i for i, a in enumerate(cmd) if a == "-i") + 1, "…of the OUTPUT, not of an input")

    def one_thread(self, cmd):
        """`-threads 1` before EVERY input (that input's decoder: HEVC and VP9 decode on every core of the host, not of
        the quota — the third reader) and after the last (the encoder — the second reader), the filters on one too."""
        inputs = [i for i, a in enumerate(cmd) if a == "-i"]
        for i in inputs:
            self.assertEqual(cmd[i - 2:i], ["-threads", "1"], cmd)
        after = [i for i, a in enumerate(cmd) if a == "-threads" and i > inputs[-1]]
        self.assertEqual(len(after), 1, cmd)
        self.assertEqual(cmd[after[0] + 1], "1")
        self.assertEqual(cmd.count("-threads"), len(inputs) + 1)
        self.assertEqual(cmd[cmd.index("-filter_threads") + 1], "1")

    def test_another_picture_is_encoded_on_one_thread_never_wider_than_the_recorders_own(self):
        code, out = self.go(file=self.src("screen.webm"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        made, = self.stand.made(".mp4")
        self.assertIn("libx264", made["cmd"])
        self.assertEqual(made["cmd"][made["cmd"].index("-vf") + 1], "scale=trunc(min(1280\\,iw)/2)*2:-2")
        self.one_thread(made["cmd"])
        still, = [c for c in Stand.made(self.run_again("phone-sound.m4a"), ".mp4")]
        self.one_thread(still["cmd"])

    def run_again(self, name):
        """One more import with a stand-in of its own: only its calls."""
        self.stand = Stand()
        imp.run = self.stand
        code, out = self.go(file=self.src(name, b"other bytes: " + name.encode()), room="again")
        self.assertEqual(code, 0, out)
        return self.stand

    def test_an_mp4_is_known_by_what_it_is_not_by_its_name(self):
        body = b"an mp4 with no extension"
        code, out = self.go(file=self.src("recording", body))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        self.assertEqual(read(os.path.join(self.store, out["session"], out["file"]), "rb"), body)
        self.assertEqual(self.stand.made(".mp4"), [])

    def test_h264_in_quicktimes_wrapper_is_rewrapped_and_the_picture_kept(self):
        code, out = self.go(file=self.src("iphone.mov"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        made, = self.stand.made(".mp4")
        self.assertEqual(made["cmd"][made["cmd"].index("-c:v") + 1], "copy", "the picture is not encoded again")
        self.assertNotIn("libx264", made["cmd"])
        self.one_thread(made["cmd"])

    def test_an_mp4_whose_picture_is_not_h264_is_encoded(self):
        code, out = self.go("--dry-run", file=self.src("iphone-hevc.mp4"))
        self.assertEqual((out["state"], out["converts"]), ("would-import", True), "named .mp4, and a browser would show no picture")
        code, out = self.go(file=self.src("iphone-hevc.mp4"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        made, = self.stand.made(".mp4")
        self.assertIn("libx264", made["cmd"])

    def test_without_the_finalize_script_the_same_sound_is_made(self):
        imp.FINALIZE = os.path.join(self.tmp.name, "absent.sh")
        code, out = self.go(file=self.src("call.mp4"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        ogg, = self.stand.made(".ogg.part")
        self.assertEqual(ogg["cmd"][-12:-1], ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "libopus", "-b:a", "32k", "-f", "ogg"])
        self.one_thread(ogg["cmd"])

    def test_a_finalize_that_made_no_sound_is_made_up_for(self):
        code, out = self.go(file=self.src("call.mp4"), room="nofinal")
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        self.assertEqual(len(self.stand.made(".ogg.part")), 1)
        self.assertEqual(read(os.path.join(self.store, out["session"], "nofinal_2026-11-24-10-00-00.ogg"), "rb"), b"OGG!")

    def test_a_test_recording_names_the_quiet_initiator(self):
        code, out = self.go("--initiator", "qa-host", file=self.src("call.mp4"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        meta = json.loads(read(os.path.join(self.store, out["session"], "metadata.json")))
        self.assertEqual(meta["initiator"], {"id": "qa-host"}, "meet hands a qa-host recording to no workflow (DGO-959)")

    def test_values_that_begin_with_a_dash_are_values(self):
        code, out = self.raw(["--file=" + self.src("call.mp4"), "--room=room108", "--when=2026-11-24 10:00", "--store=" + self.store,
                              "--title=-סיכום", "--original=-rec.mp4", "--who=-א, ב"])
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        meta = json.loads(read(os.path.join(self.store, out["session"], "metadata.json")))
        self.assertEqual((meta["source"]["title"], meta["source"]["original_name"], meta["participants"][0]["name"]),
                         ("-סיכום", "-rec.mp4", "-א"))

    @unittest.skipUnless(REAL_CHOWN and REAL_EUID, "ownership is the office's own kind of machine's")
    def test_the_owner_is_set_and_the_folder_opened_before_the_placing(self):
        events = []
        os.geteuid = lambda: 0
        os.chown = lambda p, u, g: events.append(("chown", os.path.basename(p)))

        def chmod(p, mode):
            events.append(("chmod", os.path.basename(p), mode))
            REAL_CHMOD(p, mode)

        def rename(a, b):
            events.append(("rename", os.path.basename(a)))
            REAL_RENAME(a, b)
        os.chmod, os.rename = chmod, rename
        try:
            code, out = self.go(file=self.src("call.mp4"))
        finally:
            os.chmod, os.rename, os.chown, os.geteuid = REAL_CHMOD, REAL_RENAME, REAL_CHOWN, REAL_EUID
        self.assertEqual(code, 0, out)
        stage = next(e[1] for e in events if e[0] == "rename")
        files = [i for i, e in enumerate(events) if e[0] == "chown" and e[1] != stage]
        self.assertEqual(len(files), 5, "every file of the meeting: %r" % events)
        self.assertTrue(max(files) < events.index(("chown", stage)) < events.index(("chmod", stage, 0o755)) < events.index(("rename", stage)),
                        "the files, the folder, its mode — and only then the placing: %r" % events)

    # ── one recording is one meeting ───────────────────────────────────────────────────────────────────────────
    def test_the_same_source_id_twice_is_already_and_says_what_is_held(self):
        _, first = self.go("--source", "zoom", "--source-id", "uuid-1", file=self.src("a.mp4", b"A" * 50))
        before, calls = self.tree(), len(self.stand.calls)
        code, again = self.go("--source", "zoom", "--source-id", "uuid-1", "--title", "another title",
                              file=self.src("b.mp4", b"B" * 70), room="other", when="2026-12-01 09:00")
        self.assertEqual((code, again["state"], again["session"], again["file"]), (0, "already", first["session"], first["file"]))
        self.assertEqual((again["room"], again["started"]), ("room108", "2026-11-24 10:00"), "the meeting that is held, not the one asked")
        self.assertEqual(self.tree(), before, "nothing was written the second time")
        self.assertEqual(len(self.stand.calls), calls, "and nothing was even converted")

    def test_the_same_bytes_are_one_meeting_whatever_the_source_was_called(self):
        _, first = self.go("--source", "zoom", file=self.src("a.mp4", b"same bytes"))
        code, again = self.go(file=self.src("renamed.mp4", b"same bytes"), room="else1")
        self.assertEqual((code, again["state"], again["session"]), (0, "already", first["session"]))
        self.assertEqual(len(os.listdir(self.store)), 1)
        self.assertEqual(imp.session_for("phone", "", "abc"), imp.session_for("zoom", "", "abc"),
                         "with no id two runs at once under two source names build ONE folder name: one rename wins")

    def test_by_hand_and_then_by_the_automation_is_one_meeting(self):
        _, first = self.go(file=self.src("call.mp4", b"one recording"))
        code, again = self.go("--source", "zoom", "--source-id", "U", file=self.src("zoom.mp4", b"one recording"), room="zoom-1")
        self.assertEqual((code, again["state"], again["session"], again["room"]), (0, "already", first["session"], "room108"), again)
        self.assertEqual(len(os.listdir(self.store)), 1)

    def test_by_the_automation_and_then_by_hand_is_one_meeting(self):
        _, first = self.go("--source", "zoom", "--source-id", "U", file=self.src("zoom.mp4", b"one recording"), room="zoom-1")
        code, again = self.go(file=self.src("call.mp4", b"one recording"))
        self.assertEqual((code, again["state"], again["session"], again["room"]), (0, "already", first["session"], "zoom-1"), again)
        self.assertEqual(len(os.listdir(self.store)), 1)

    def test_two_ids_are_two_meetings(self):
        _, a = self.go("--source", "zoom", "--source-id", "u1", file=self.src("a.mp4", b"meeting one"))
        _, b = self.go("--source", "zoom", "--source-id", "u2", file=self.src("b.mp4", b"meeting two"), when="2026-11-24 12:00")
        self.assertNotEqual(a["session"], b["session"])
        self.assertEqual(b["state"], "imported")

    def test_two_runs_at_once_make_one_meeting(self):
        session = imp.session_for("zoom", "u-race", "")
        target = os.path.join(self.store, session)

        def other_run_wins(a, b):                           # while this run was building, another one placed the meeting
            os.mkdir(b)
            for n, body in (("metadata.json", b"{}"), ("first_2026-11-24-09-00-00.mp4", b"the first run's video")):
                with open(os.path.join(b, n), "wb") as f:
                    f.write(body)
            REAL_RENAME(a, b)                                # …so this rename meets a full folder, as the kernel refuses it
        os.rename = other_run_wins
        code, out = self.go("--source", "zoom", "--source-id", "u-race", file=self.src("mine.mp4", b"second run"))
        os.rename = REAL_RENAME
        self.assertEqual((code, out["state"], out["file"], out["room"]), (0, "already", "first_2026-11-24-09-00-00.mp4", "first"), out)
        self.assertEqual(sorted(os.listdir(target)), ["first_2026-11-24-09-00-00.mp4", "metadata.json"], "the first run's meeting, untouched")
        self.assertEqual(read(os.path.join(target, "first_2026-11-24-09-00-00.mp4"), "rb"), b"the first run's video")
        self.no_stage_left()

    # ── a run that does not finish touches nothing in the store ────────────────────────────────────────────────
    def populate(self):
        """Another meeting, finished, and a folder of this very identity that something else left half-made."""
        other = os.path.join(self.store, "7324e356-032e-4bc2")
        os.mkdir(other)
        for n in ("metadata.json", "arl101_2026-11-24-11-27-53.mp4", "arl101_2026-11-24-11-27-53.ogg"):
            with open(os.path.join(other, n), "wb") as f:
                f.write(b"someone else's meeting: " + n.encode())
        return self.tree()

    def test_a_folder_that_is_not_a_finished_meeting_is_not_added_to(self):
        session = imp.session_for("zoom", "u9", "")
        os.mkdir(os.path.join(self.store, session))
        with open(os.path.join(self.store, session, "old_2026-01-01-00-00-00.mp4"), "wb") as f:
            f.write(b"left by something else")
        before = self.populate()
        code, out = self.go("--source", "zoom", "--source-id", "u9", file=self.src("a.mp4"))
        self.assertEqual((code, out["ok"], out["state"]), (3, False, "refused"), out)
        self.assertIn("not a finished meeting", out["why"])
        self.assertEqual(self.tree(), before)

    def test_a_folder_with_a_note_and_no_video_is_not_already_there(self):
        session = imp.session_for("zoom", "u7", "")
        os.mkdir(os.path.join(self.store, session))
        with open(os.path.join(self.store, session, "metadata.json"), "wb") as f:
            f.write(b"{}")
        code, out = self.go("--source", "zoom", "--source-id", "u7", file=self.src("a.mp4"))
        self.assertEqual((code, out["state"]), (3, "refused"), "«already» would name a meeting «פגישות» lists nowhere: %r" % out)
        self.assertIn("not a finished meeting", out["why"])

    def test_an_empty_folder_of_that_name_is_just_filled(self):
        session = imp.session_for("zoom", "u8", "")
        os.mkdir(os.path.join(self.store, session))
        code, out = self.go("--source", "zoom", "--source-id", "u8", file=self.src("a.mp4"))
        self.assertEqual((code, out["state"], out["session"]), (0, "imported", session), out)

    def test_a_failed_conversion_leaves_the_store_as_it_was(self):
        before = self.populate()
        code, out = self.go(file=self.src("broken-sound.m4a"))
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertEqual(self.tree(), before, "not a file more, not a file less — and no stage left")

    def test_no_sound_out_leaves_the_store_as_it_was(self):
        imp.FINALIZE = os.path.join(self.tmp.name, "absent.sh")
        before = self.populate()
        code, out = self.go(file=self.src("call.mp4"), room="broken")       # the stand-in fails on «broken» in the .ogg's path
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("no sound", out["why"])
        self.assertEqual(self.tree(), before)

    def test_a_full_disk_is_a_refusal_in_words_not_a_traceback(self):
        before = self.populate()
        real = imp.make_video

        def full(*a, **kw):
            with open(a[1], "wb") as f:
                f.write(b"half a vid")
            raise OSError(28, "No space left on device")
        imp.make_video = full
        try:
            code, out = self.go(file=self.src("call.mp4"))
        finally:
            imp.make_video = real
        self.assertEqual((code, out["ok"], out["state"]), (3, False, "refused"), out)
        self.assertIn("No space left", out["why"])
        self.assertEqual(self.tree(), before)

    def test_a_cancelled_run_places_nothing(self):
        before = self.populate()
        src, real = self.src("call.mp4"), imp.own_as_store

        def cancel(store, folder):                          # the hook's trap removed its copy while this run built
            os.unlink(src)
            real(store, folder)
        imp.own_as_store = cancel
        try:
            code, out = self.go(file=src)
        finally:
            imp.own_as_store = real
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("cancelled", out["why"])
        self.assertEqual(self.tree(), before)

    def test_a_placing_the_disk_refuses_says_the_disks_own_word(self):
        before = self.populate()

        def refuse(a, b):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        os.rename = refuse
        code, out = self.go(file=self.src("call.mp4"))
        os.rename = REAL_RENAME
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("cross-device", out["why"])
        self.assertNotIn("appeared", out["why"], "a disk's refusal is not «another run was first»")
        self.assertEqual(self.tree(), before)

    def test_a_command_that_is_not_whole_is_a_refusal_too(self):
        code, out = self.raw(["--file", self.src("call.mp4"), "--when", "2026-11-24 10:00", "--store", self.store])
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("--room", out["why"])
        code, out = self.raw(["--file", self.src("call.mp4"), "--room", "room108", "--when", "2026-11-24 10:00", "--title"])
        self.assertEqual((code, out["state"]), (3, "refused"), out)

    def test_refusals_touch_nothing(self):
        good = self.src("call.mp4")
        cases = [
            (dict(file=good, room="Exu 108"), "room"),
            (dict(file=good, room="../x"), "room"),
            (dict(file=good, when="yesterday"), "time"),
            (dict(file=os.path.join(self.inbox, "absent.mp4")), "no such file"),
            (dict(file=self.src("empty.mp4", b"")), "empty"),
            (dict(file=self.src("junk.bin")), "cannot be read"),
            (dict(file=self.src("mute.mp4")), "no sound"),
        ]
        for kw, word in cases:
            code, out = self.go(**kw)
            self.assertEqual((code, out["ok"], out["state"]), (3, False, "refused"), (kw, out))
            self.assertIn(word, out["why"], kw)
        code, out = self.go("--source", "Zoom Cloud", file=good)
        self.assertEqual((code, out["state"]), (3, "refused"))
        self.assertEqual(self.tree(), {})

    def test_dry_run_writes_nothing_and_says_whether_it_would_convert(self):
        code, out = self.go("--dry-run", "--source", "zoom", "--source-id", "u1", file=self.src("call.mp4"))
        self.assertEqual((code, out["state"], out["video"], out["duration"], out["converts"]), (0, "would-import", True, 61.5, False), out)
        code, out = self.go("--dry-run", file=self.src("phone-sound.m4a"))
        self.assertEqual((out["state"], out["converts"]), ("would-import", True))
        self.assertEqual(self.tree(), {})

    # ── the recorder comes first: its CPU, its disk, and what killed runs leave ────────────────────────────────
    def recording(self):
        live = os.path.join(self.store, "live-session")
        os.makedirs(live, exist_ok=True)
        with open(os.path.join(live, "room108_2026-11-24-10-00-00.mp4"), "wb") as f:
            f.write(b"being written now")

    def test_nothing_is_brought_in_while_the_recorder_records(self):
        self.recording()
        for name in ("phone-sound.m4a", "call.mp4"):        # a file to convert — and one kept as its own bytes, too:
            code, out = self.go(file=self.src(name))        # its hash and its sound are made on the recorder's CPU quota
            self.assertEqual((code, out["state"]), (3, "refused"), (name, out))
            self.assertIn("recording a meeting now", out["why"])
        self.assertEqual([c for c in self.stand.calls if c["cmd"][0] in ("ffmpeg", "sh")], [], "nothing ran beside the recording")
        self.assertEqual(sorted(os.listdir(self.store)), ["live-session"])
        code, out = self.go("--even-while-recording", file=self.src("call.mp4"), room="forced")
        self.assertEqual((code, out["state"]), (0, "imported"), out)

    def test_a_recording_that_ended_does_not_hold_the_door(self):
        self.recording()
        old = time.time() - 600
        os.utime(os.path.join(self.store, "live-session", "room108_2026-11-24-10-00-00.mp4"), (old, old))
        code, out = self.go(file=self.src("phone-sound.m4a"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)

    def test_a_folder_that_vanishes_mid_look_does_not_hide_a_live_recording(self):
        self.recording()
        os.mkdir(os.path.join(self.store, "a-vanished"))

        def flaky(p):
            if p == self.store:
                return ["a-vanished", "live-session"]
            if p.endswith("a-vanished"):
                raise FileNotFoundError(p)                   # `meet move --remove` took it between the two looks
            return REAL_LISTDIR(p)
        os.listdir = flaky
        try:
            self.assertTrue(imp.recording_now(self.store))
        finally:
            os.listdir = REAL_LISTDIR

    def test_no_room_on_the_disk_is_said_before_anything_is_written(self):
        src = self.src("call.mp4", b"x" * 1000)
        self.disk(imp.DISK_RESERVE + 999)
        code, out = self.go(file=src)
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("not enough room", out["why"])
        self.assertEqual(self.tree(), {})
        self.assertEqual([c for c in self.stand.calls if c["cmd"][0] != "ffprobe"], [])
        self.disk(imp.DISK_RESERVE + 1000)
        code, out = self.go(file=src)
        self.assertEqual((code, out["state"]), (0, "imported"), out)

    def test_this_doors_own_incoming_copy_becomes_the_video_itself(self):
        os.mkdir(self.stages)
        src = os.path.join(self.stages, "in.Ab12Cd34")       # where hooks/import streams a file to
        with open(src, "wb") as f:
            f.write(b"y" * 5000)
        os.chmod(src, 0o600)                                 # as mktemp makes it
        self.disk(imp.DISK_RESERVE)                          # not a byte more is asked of the disk: nothing is copied
        probe_a, probe_b = os.path.join(self.inbox, "link-a"), os.path.join(self.inbox, "link-b")
        open(probe_a, "w").close()
        try:
            os.link(probe_a, probe_b)
        except OSError:
            self.skipTest("this disk gives a file no second name")      # asked of the disk itself, never of the tool
        code, out = self.go(file=src)
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        placed = os.path.join(self.store, out["session"], out["file"])
        self.assertEqual(os.stat(placed).st_ino, os.stat(src).st_ino, "one more name for the same bytes, not a second copy")
        self.assertEqual(os.stat(placed).st_mode & 0o044, 0o044, "and «פגישות» can read it")
        os.unlink(src)                                       # the hook's cleanup
        self.assertEqual(os.path.getsize(placed), 5000, "the meeting keeps its video")

    def test_asking_first_answers_for_the_words_the_recorder_and_the_disk_and_writes_nothing(self):
        ask = ["--ask", "--room=room108", "--when=2026-11-24T10:00", "--size=1000", "--store=" + self.store]
        self.disk(imp.DISK_RESERVE + 2000)
        self.assertEqual(self.raw(ask)[1], {"ok": True, "state": "may-import", "room": "room108", "started": "2026-11-24 10:00", "source": "import"})
        for words, why in ((["--room=Exu 108"], "room"), (["--when=yesterday"], "time"), (["--source=Zoom Cloud"], "source")):
            code, out = self.raw(ask + words)
            self.assertEqual((code, out["state"]), (3, "refused"), (words, out))
            self.assertIn(why, out["why"])
        self.disk(imp.DISK_RESERVE + 1999)                   # a file that must be converted is held twice
        code, out = self.raw(ask)
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("not enough room", out["why"])
        self.disk(imp.DISK_RESERVE + 2000)
        self.recording()
        code, out = self.raw(ask)
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("recording a meeting now", out["why"])
        self.assertEqual(self.raw(ask + ["--even-while-recording"])[0], 0)
        self.assertEqual(self.stand.calls, [], "nothing is read of any file")
        self.assertFalse(os.path.exists(self.stages), "and nothing is written, not even this door's own folder")

    def test_a_meeting_that_begins_while_an_import_runs_stops_it_and_nothing_is_placed(self):
        before = self.populate()
        self.stand.while_running = self.recording           # the 11:00 meeting starts during the 10:58 conversion
        code, out = self.go(file=self.src("screen.webm"))
        self.assertEqual((code, out["state"], out.get("later")), (3, "refused", True), out)
        self.assertIn("a meeting began", out["why"])
        self.assertEqual(len(self.stand.made(".mp4")), 1, "stopped at the first look, not at the end")
        self.assertEqual({k: v for k, v in self.tree().items() if "live-session" not in k}, before)
        self.no_stage_left()

    def test_a_cancel_stops_the_run_at_its_next_look(self):
        src = self.src("screen.webm")
        self.stand.while_running = lambda: os.path.exists(src) and os.unlink(src)
        code, out = self.go(file=src)
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("cancelled", out["why"])
        self.assertEqual(len(self.stand.calls), 2, "ffprobe, then the one ffmpeg that was stopped: %r" % self.stand.calls)
        self.assertEqual(os.listdir(self.store), [])

    def test_a_disk_that_comes_down_to_the_reserve_stops_the_run(self):
        self.disk(imp.DISK_RESERVE + (1 << 30))
        self.stand.while_running = lambda: self.disk(imp.DISK_RESERVE - 1)
        code, out = self.go(file=self.src("screen.webm"))
        self.assertEqual((code, out["state"]), (3, "refused"), out)
        self.assertIn("reserve", out["why"])
        self.assertEqual(os.listdir(self.store), [])

    def test_a_watched_program_is_stopped_within_seconds(self):
        """The real `run`: a program that would run 60 s is killed at the watch's first «stop»."""
        imp.WATCH_SECONDS, looks = 0.2, []

        def watch():
            looks.append(1)
            return imp.Refused("stop", later=True) if len(looks) >= 2 else None
        t0 = time.time()
        with self.assertRaises(imp.Refused):
            REAL_RUN([sys.executable, "-c", "import time; time.sleep(60)"], watch=watch)
        self.assertLess(time.time() - t0, 10)
        self.assertEqual(REAL_RUN([sys.executable, "-c", "print('done')"]), (0, "done\n"))
        with self.assertRaises(imp.Refused) as said:
            REAL_RUN([sys.executable, "-c", "import time; time.sleep(60)"], timeout=0)
        self.assertIn("longer than", str(said.exception))
        imp.WATCH_SECONDS = 5

    def test_jibri_busy_is_a_meeting_being_recorded_before_a_byte_is_written(self):
        imp.jibri_busy = lambda: True
        code, out = self.go(file=self.src("call.mp4"))
        self.assertEqual((code, out["state"], out.get("later")), (3, "refused", True), out)
        self.assertIn("recording a meeting now", out["why"])
        code, out = self.raw(["--ask", "--room=room108", "--when=2026-11-24T10:00", "--store=" + self.store])
        self.assertEqual((code, out.get("later")), (3, True), out)

    def test_jibris_own_answer_is_read(self):
        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        real = imp.urllib.request.urlopen
        imp.JIBRI_HEALTH = "http://jibri.test/health"
        try:
            for said, busy in (({"status": {"busyStatus": "BUSY"}}, True), ({"status": {"busyStatus": "IDLE"}}, False)):
                imp.urllib.request.urlopen = lambda url, timeout=3, said=said: Answer(json.dumps(said).encode())
                self.assertIs(imp.jibri_busy(), busy)

            def deaf(url, timeout=3):
                raise OSError("connection refused")
            imp.urllib.request.urlopen = deaf
            self.assertIsNone(imp.jibri_busy(), "a Jibri that does not answer: the store is asked instead")
        finally:
            imp.urllib.request.urlopen, imp.JIBRI_HEALTH = real, ""

    @unittest.skipUnless(imp.fcntl, "the lock is the recorder's Linux's")
    def test_one_import_at_a_time(self):
        os.mkdir(self.stages)
        with open(os.path.join(self.stages, ".lock"), "a+") as other:
            imp.fcntl.flock(other.fileno(), imp.fcntl.LOCK_EX | imp.fcntl.LOCK_NB)      # another run holds it
            code, out = self.go(file=self.src("call.mp4"))
            self.assertEqual((code, out["state"], out.get("later")), (3, "refused", True), out)
            self.assertIn("another import is running", out["why"])
            code, out = self.raw(["--ask", "--room=room108", "--when=2026-11-24T10:00", "--store=" + self.store])
            self.assertEqual((code, out.get("later")), (3, True), out)
            self.assertEqual(self.stand.calls, [], "not even read")
        code, out = self.go(file=self.src("call.mp4"))
        self.assertEqual((code, out["state"]), (0, "imported"), "the lock is let go with the run that held it")
        code, out = self.go(file=self.src("other.mp4", b"another recording"), room="second")
        self.assertEqual((code, out["state"]), (0, "imported"), "…and this run let go of it too")

    def test_a_half_folder_or_a_broken_note_is_not_already_there(self):
        sha = imp.sha256_of(self.src("call.mp4"))
        half = os.path.join(self.store, "zoom-" + "a" * 40)
        broken = os.path.join(self.store, "phone-" + "b" * 40)
        for folder, note in ((half, json.dumps({"sha256": sha})), (broken, "{not json")):
            os.mkdir(folder)
            with open(os.path.join(folder, "x_2026-11-24-10-00-00.import.json"), "w", encoding="utf-8") as f:
                f.write(note)
        with open(os.path.join(half, "x_2026-11-24-10-00-00.mp4"), "wb") as f:
            f.write(b"a video with no metadata.json: not finished")
        old = time.time() - 3600                            # left an hour ago: not a recording going on now
        os.utime(os.path.join(half, "x_2026-11-24-10-00-00.mp4"), (old, old))
        code, out = self.go(file=self.src("call.mp4"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        code, again = self.go(file=self.src("call.mp4"), room="else2")
        self.assertEqual((again["state"], again["session"]), ("already", out["session"]), "a broken note does not end the search")

    def test_a_sound_a_browser_does_not_play_is_made_aac_the_picture_kept(self):
        code, out = self.go(file=self.src("camera-amr.3gp"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        made, = self.stand.made(".mp4")
        self.assertEqual((made["cmd"][made["cmd"].index("-c:v") + 1], made["cmd"][made["cmd"].index("-c:a") + 1]), ("copy", "aac"))

    def test_an_album_picture_is_not_a_video(self):
        code, out = self.go(file=self.src("voice-cover.m4a"))
        self.assertEqual((code, out["state"], out["sound_only"]), (0, "imported", True), out)
        made, = self.stand.made(".mp4")
        self.assertIn("color=c=black:s=320x180:r=1", made["cmd"])

    def test_a_sound_of_unknown_length_is_given_no_length(self):
        code, out = self.go(file=self.src("sound-nolen.m4a"))
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        made, = self.stand.made(".mp4")
        self.assertNotIn("-t", made["cmd"])
        self.assertIn("-shortest", made["cmd"], "the sound's own end is the picture's end")

    def test_a_quiet_test_that_holds_the_recording_is_said(self):
        self.go("--initiator", "qa-host", file=self.src("call.mp4"))
        code, again = self.go(file=self.src("call.mp4"))
        self.assertEqual((code, again["state"], again["held_by"]), (0, "already", "qa-host"),
                         "the real import is told it is held as a test — never silently not transcribed")

    def test_asking_first_says_already_for_an_id_that_is_held(self):
        _, first = self.go("--source", "zoom", "--source-id", "U1", file=self.src("call.mp4"))
        self.disk(0)                                        # no room at all: «already» needs none
        code, out = self.raw(["--ask", "--room=other", "--when=2026-12-01T09:00", "--source=zoom", "--source-id=U1",
                              "--size=999999999", "--store=" + self.store])
        self.assertEqual((code, out["state"], out["session"], out["room"]), (0, "already", first["session"], "room108"), out)

    def test_a_file_handed_over_from_beside_the_store_is_never_swept_by_its_own_run(self):
        os.mkdir(self.stages)
        src = os.path.join(self.stages, "in.zoom123")       # put there with its recording's old time (docker cp, rsync -t)
        with open(src, "wb") as f:
            f.write(b"z" * 3000)
        two_days = time.time() - 48 * 3600
        os.utime(src, (two_days, two_days))
        code, out = self.go(file=src)
        self.assertEqual((code, out["state"]), (0, "imported"), out)
        video = os.path.join(self.store, out["session"], out["file"])
        self.assertGreater(os.stat(video).st_mtime, time.time() - 600, "the meeting is «now» in «פגישות», as a copy would be")

    def test_a_size_that_is_not_a_number_is_said(self):
        code, out = self.raw(["--ask", "--room=room108", "--when=2026-11-24T10:00", "--size=big", "--store=" + self.store])
        self.assertEqual((code, out["state"]), (3, "refused"))
        self.assertIn("number of bytes", out["why"])

    def test_a_killed_runs_stage_is_swept_after_a_day_and_a_fresh_one_is_left_alone(self):
        os.mkdir(self.stages)
        stale, fresh = (os.path.join(self.stages, n) for n in ("stage-old", "stage-now"))
        for p in (stale, fresh):
            os.mkdir(p)
            with open(os.path.join(p, "x.mp4"), "wb") as f:
                f.write(b"x")
        for n in ("in.Xy12", "in.Old1", "someone-elses.txt"):       # the hook's copy of a run going on now; one a killed run left; not ours
            with open(os.path.join(self.stages, n), "wb") as f:
                f.write(b"bytes")
        day_ago = time.time() - 25 * 3600
        for n in ("stage-old", "in.Old1", "someone-elses.txt"):
            os.utime(os.path.join(self.stages, n), (day_ago, day_ago))
        code, out = self.go(file=self.src("call.mp4"))
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(n for n in os.listdir(self.stages) if n != ".lock"), ["in.Xy12", "someone-elses.txt", "stage-now"],
                         "only this door's own names, and only a day old: a run going on now and a stranger's file stay")

    # ── the names are names the server reads ───────────────────────────────────────────────────────────────────
    def test_the_rules_are_the_servers_own(self):
        server = read(os.path.join(HERE, "..", "..", "start", "server.py"))

        def literal(name):
            return re.search(r'^%s = re\.compile\(r"([^"]+)"\)' % name, server, re.M).group(1)
        self.assertEqual(imp.SESSION_RE.pattern, literal("SESSION_RE"))
        self.assertEqual(imp.ROOM_RE.pattern, literal("FLOW_ROOM_RE"))
        file_re, audio_re = re.compile(literal("FILE_RE")), re.compile(literal("AUDIO_RE"))
        _, out = self.go(file=self.src("call.mp4"), room="a.b-c_9", when="2026-01-02T03:04:05")
        self.assertTrue(file_re.fullmatch(out["file"]) and audio_re.fullmatch(out["audio"]), out)
        stamp = re.search(r'^STAMP_RE = re\.compile\(\s*r?"([^"]+)"', server, re.M)
        self.assertIsNotNone(stamp, "the server's own reading of «room_time.mp4» is where this test expects it")
        m = re.compile(stamp.group(1)).match(out["file"])
        self.assertTrue(m and m.group("room") == "a.b-c_9" and (m["y"], m["m"], m["d"], m["H"], m["M"]) == ("2026", "01", "02", "03", "04"))
        finalize = read(os.path.join(HERE, "..", "..", "jibri", "finalize.sh"))
        self.assertIn("-vn -ac 1 -ar 16000 -c:a libopus -b:a 32k -f ogg", finalize, "the sound's shape is finalize.sh's")
        self.assertEqual(" ".join(imp.OGG_ARGS), "-vn -ac 1 -ar 16000 -c:a libopus -b:a 32k -f ogg")
        self.assertIn(".holes.json", finalize, "the alarm this door removes is the one finalize.sh writes, by this name")
        self.assertIn("qa-host", read(os.path.join(HERE, "..", "..", "docker-compose.yml")), "the quiet initiator the README names")


STAND_IN_ENGINE = r"""#!/usr/bin/env bash
# A stand-in for the engine (test_import.py): it runs NOTHING. It answers as the recorder would and writes down what
# it was asked, one call a line, the words separated by the unit separator.
{ printf '%s\037' "$@"; printf '\n'; } >> "${STAND_LOG}"
case "$1" in
  -H) exit 1 ;;                       # scripts/lib.sh looking for an engine when it is sourced: there is none here
  inspect) echo "${STAND_RUNNING}" ;;
  exec)
    all=" $* "
    case "${all}" in
      *" python3 - --ask "*) cat > /dev/null; printf '%s\n' "${STAND_ASK}"; exit "${STAND_ASK_RC}" ;;
      *" python3 - "*) cat > /dev/null; [ -n "${STAND_PLACE_SLEEP:-}" ] && exec sleep "${STAND_PLACE_SLEEP}"
                       printf '%s\n' "${STAND_PLACE}"; exit "${STAND_PLACE_RC}" ;;
      *mktemp*) echo "/storage/.meet-import/in.TEST1234" ;;
      *"cat > "*) wc -c | tr -d '[:space:]' > "${STAND_LOG}.bytes" ;;
      *" rm -f "*) : ;;
      *) echo "stand-in engine: an exec nobody expected: $*" >&2; exit 97 ;;
    esac ;;
  *) echo "stand-in engine: a call nobody expected: $*" >&2; exit 98 ;;
esac
"""
PLACED = {"ok": True, "state": "imported", "session": "zoom-0f0f", "file": "room108_2026-11-24-10-00-00.mp4", "room": "room108",
          "started": "2026-11-24 10:00", "source": "zoom", "bytes": 2000000, "audio": "room108_2026-11-24-10-00-00.ogg",
          "audio_bytes": 300000, "sound_only": False, "duration": 61.5}


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "the hook is bash, on the office's own kind of machine")
class HookTest(unittest.TestCase):
    """hooks/import, run for real, in a copy of the tree's three files, with the engine played by STAND_IN_ENGINE.
    The engine of the machine is never asked: the stand-in is first on PATH (checked by the first test) and
    DOCKER_HOST names an address nothing listens on."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        self.repo = os.path.join(t, "repo")
        for d in ("apps/meet/hooks", "apps/meet/tools/import", "scripts"):
            os.makedirs(os.path.join(self.repo, d))
        for rel in ("apps/meet/hooks/import", "apps/meet/tools/import/import_recording.py", "scripts/lib.sh"):
            shutil.copy(os.path.join(REPO, rel), os.path.join(self.repo, rel))
        with open(os.path.join(self.repo, ".env"), "w", encoding="utf-8") as f:
            f.write("DEPLOYMENT_NAME=proof\n")
        self.bin = os.path.join(t, "bin")
        os.mkdir(self.bin)
        self.engine = os.path.join(self.bin, "docker")
        with open(self.engine, "w", encoding="utf-8", newline="\n") as f:
            f.write(STAND_IN_ENGINE)
        os.chmod(self.engine, 0o755)
        self.log = os.path.join(t, "engine.log")
        self.file = os.path.join(t, "-zoom call.mp4")         # a name with a dash and a space
        with open(self.file, "wb") as f:
            f.write(b"z" * 4321)

    def tearDown(self):
        self.tmp.cleanup()

    def env(self, **more):
        e = dict(os.environ, PATH=self.bin + os.pathsep + os.environ.get("PATH", ""), DOCKER_HOST="tcp://127.0.0.1:1",
                 STAND_LOG=self.log, STAND_RUNNING="true", STAND_ASK=json.dumps({"ok": True, "state": "may-import"}),
                 STAND_ASK_RC="0", STAND_PLACE=json.dumps(PLACED, ensure_ascii=False), STAND_PLACE_RC="0")
        e.update(more)
        return e

    def hook(self, *args, **more):
        p = subprocess.run(["bash", os.path.join(self.repo, "apps/meet/hooks/import")] + list(args), env=self.env(**more),
                           cwd=self.repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        calls = [line.split("\x1f")[:-1] for line in read(self.log).splitlines()] if os.path.exists(self.log) else []
        os.path.exists(self.log) and os.unlink(self.log)       # each run of the hook: its own calls
        # what the HOOK asked: the shared library's own look for an engine (`docker -H … info`, at its sourcing) is not it
        return p.returncode, p.stdout.decode("utf-8", "replace"), [c for c in calls if c[0] != "-H"]

    WORDS = ["--room", "room108", "--when", "2026-11-24T10:00", "--source", "zoom", "--source-id", "abc/DEF==",
             "--title", "-סיכום", "--who", "אבי, נועה"]

    def test_the_engine_of_this_test_is_the_stand_in(self):
        p = subprocess.run(["bash", "-c", "command -v docker"], env=self.env(), stdout=subprocess.PIPE)
        self.assertEqual(p.stdout.decode().strip(), self.engine)

    def test_a_command_with_no_room_or_time_reaches_no_recorder(self):
        for words, word in ((["--when", "2026-11-24T10:00"], "--room"), (["--room", "room108"], "--when")):
            code, out, calls = self.hook(self.file, *words)
            self.assertEqual((code, calls), (2, []), out)
            self.assertIn(word, out)
            code, out, calls = self.hook(self.file, "--json", *words)
            line = json.loads(out.strip())
            self.assertEqual((code, calls, line["ok"], line["state"]), (2, [], False, "refused"), out)
            self.assertIn(word, line["why"])
        code, out, calls = self.hook(os.path.join(self.tmp.name, "absent.mp4"), "--json", *self.WORDS)
        self.assertEqual((code, calls, json.loads(out.strip())["state"]), (2, [], "refused"))

    def test_the_recorder_is_asked_before_anything_is_copied(self):
        no = {"ok": False, "state": "refused", "why": "the recorder is recording a meeting now — ask again then"}
        code, out, calls = self.hook(self.file, "--json", *self.WORDS, STAND_ASK=json.dumps(no, ensure_ascii=False), STAND_ASK_RC="3")
        self.assertEqual((code, json.loads(out.strip())), (3, no), "the tool's own refusal, as it is")
        self.assertEqual([c[0] for c in calls], ["inspect", "exec"], "asked, and nothing after it: no place made, no byte copied")
        asked = calls[1]
        self.assertEqual(asked[:6], ["exec", "-i", "meet-jibri-proof", "python3", "-", "--ask"])
        self.assertIn("--size=4321", asked)
        self.assertIn("--title=-סיכום", asked, "one word per option: a value may begin with a dash")
        # …and the words the hook sends are words the tool takes
        store = os.path.join(self.tmp.name, "recordings")
        os.mkdir(store)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = imp.main(asked[5:] + ["--store=" + store])
        self.assertEqual((rc, json.loads(buf.getvalue())["state"]), (0, "may-import"), buf.getvalue())
        code, out, _ = self.hook(self.file, *self.WORDS, STAND_ASK=json.dumps(no, ensure_ascii=False), STAND_ASK_RC="3")
        self.assertEqual(code, 3)
        self.assertIn("לא נכנס", out)

    def test_the_file_is_streamed_placed_and_this_runs_copy_removed(self):
        code, out, calls = self.hook(self.file, "--json", *self.WORDS)
        self.assertEqual((code, json.loads(out.strip())), (0, PLACED), out)
        kinds = ["inspect", "ask", "mktemp", "stream", "place", "remove"]
        self.assertEqual(len(calls), len(kinds), calls)
        inner = "/storage/.meet-import/in.TEST1234"
        self.assertIn("chown --reference=/storage/recordings /storage/.meet-import", calls[2][-1],
                      "this door's folder is the store's owner's, whoever ran first")
        self.assertEqual(calls[3][-1], inner)
        self.assertEqual(read(self.log + ".bytes"), "4321", "every byte of the file went in")
        place = calls[4]
        self.assertEqual(place[:5], ["exec", "-i", "meet-jibri-proof", "python3", "-"])
        self.assertEqual(place[5:7], ["--file=" + inner, "--original=-zoom call.mp4"])
        self.assertEqual(place[7:], ["--room=room108", "--when=2026-11-24T10:00", "--source=zoom", "--source-id=abc/DEF==",
                                     "--title=-סיכום", "--who=אבי, נועה"])
        self.assertEqual(calls[5], ["exec", "meet-jibri-proof", "rm", "-f", inner])
        code, out, _ = self.hook(self.file, *self.WORDS)
        self.assertEqual(code, 0)
        self.assertIn("נכנס ל«פגישות»: room108", out)

    def test_the_tools_refusal_is_the_hooks_exit_and_the_copy_is_still_removed(self):
        no = {"ok": False, "state": "refused", "why": "the file has no sound"}
        code, out, calls = self.hook(self.file, "--json", *self.WORDS, STAND_PLACE=json.dumps(no), STAND_PLACE_RC="3")
        self.assertEqual((code, json.loads(out.strip())), (3, no))
        self.assertEqual(calls[-1][-3:], ["rm", "-f", "/storage/.meet-import/in.TEST1234"])

    def test_a_held_recording_is_said_without_a_byte_streamed(self):
        held = {"ok": True, "state": "already", "session": "zoom-0f0f", "file": "room108_2026-11-24-10-00-00.mp4",
                "room": "room108", "started": "2026-11-24 10:00", "held_by": "qa-host"}
        code, out, calls = self.hook(self.file, *self.WORDS, STAND_ASK=json.dumps(held))
        self.assertEqual((code, [c[0] for c in calls]), (0, ["inspect", "exec"]), out)
        self.assertIn("כבר ב«פגישות»", out)
        self.assertIn("כבדיקה (qa-host)", out, "a test that holds the recording is said")

    def test_words_as_one_word_each_and_help(self):
        code, out, calls = self.hook(self.file, "--json", "--room=room108", "--when=2026-11-24T10:00", "--title=-א")
        self.assertEqual(code, 0, out)
        self.assertEqual(calls[1][6:], ["--size=4321", "--room=room108", "--when=2026-11-24T10:00", "--title=-א"])
        code, out, calls = self.hook("--help")
        self.assertEqual((code, calls), (0, []))
        self.assertIn("import <file>", out)

    def test_an_answer_that_is_not_the_tools_is_a_refusal_in_json_too(self):
        engine_said = "OCI runtime exec failed: exec failed: unable to start container process: python3: not found"
        code, out, calls = self.hook(self.file, "--json", *self.WORDS, STAND_PLACE=engine_said, STAND_PLACE_RC="126")
        line = json.loads(out.strip())
        self.assertEqual((code, line["ok"], line["state"]), (126, False, "refused"), out)
        self.assertIn("python3: not found", line["why"], "the engine's own words are carried, not hidden")
        self.assertEqual(calls[-1][-3:], ["rm", "-f", "/storage/.meet-import/in.TEST1234"])
        code, out, _ = self.hook(self.file, *self.WORDS, STAND_PLACE=engine_said, STAND_PLACE_RC="0")
        self.assertEqual(code, 1, "never 0 for an answer that is not an answer")
        self.assertIn("python3: not found", out)

    def test_a_stopped_run_stops_now_and_removes_its_copy(self):
        p = subprocess.Popen(["bash", os.path.join(self.repo, "apps/meet/hooks/import"), self.file, "--json"] + self.WORDS,
                             env=self.env(STAND_PLACE_SLEEP="60"), cwd=self.repo, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for _ in range(200):                             # until the place step has begun
                if os.path.exists(self.log) and "--file=" in read(self.log):
                    break
                time.sleep(0.05)
            t0 = time.time()
            p.terminate()                                    # what `timeout` sends: to the hook alone
            rc = p.wait(timeout=20)
        finally:
            if p.poll() is None:
                p.kill()
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(rc, 130)
        self.assertLess(time.time() - t0, 10, "not at the end of the recorder's minute")
        time.sleep(0.3)
        removes = [line for line in read(self.log).splitlines() if "\x1frm\x1f-f\x1f" in line]
        self.assertEqual(len(removes), 1, "its copy was removed — and the recorder, finding it gone, places nothing")

    def test_a_recorder_that_is_not_running_is_said_and_nothing_is_asked_of_it(self):
        code, out, calls = self.hook(self.file, "--json", *self.WORDS, STAND_RUNNING="false")
        line = json.loads(out.strip())
        self.assertEqual((code, line["state"], [c[0] for c in calls]), (1, "refused", ["inspect"]), out)
        self.assertIn("not running", line["why"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
