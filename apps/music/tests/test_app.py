"""«מוזיקה» over its own HTTP, with a stand-in engine:  python3 apps/music/tests/test_app.py"""
import importlib
import json
import os
import stat
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from pathlib import Path

HOME = Path(tempfile.mkdtemp(prefix="music-test-"))
ENGINE = HOME / "ace-synth"
# the stand-in does what the description says: writes the numbered WAV the real engine writes, fails, or never ends
ENGINE.write_text(f"""#!{sys.executable}
import json, sys, time
from pathlib import Path
req = Path(sys.argv[sys.argv.index("--request") + 1])
ask = json.loads(req.read_text())
if "fail" in ask["caption"]: sys.exit(3)
if "empty" in ask["caption"]: sys.exit(0)
if "slow" in ask["caption"]: time.sleep(60)
if "pause" in ask["caption"]: time.sleep(4)
if "quiet" in ask["caption"]:
    end = time.monotonic() + 7
    while time.monotonic() < end: pass
if "steps" in ask["caption"]:
    for n in range(8): print("step", n, flush=True); time.sleep(0.5)
req.with_name("piece0.wav").write_bytes(b"RIFF" + b"x" * 96)
""", encoding="utf-8")
ENGINE.chmod(ENGINE.stat().st_mode | stat.S_IXUSR)
os.environ.update(MUSIC_ENGINE=str(ENGINE), MUSIC_OUT=str(HOME / "out"), MUSIC_LINE="2", MUSIC_KEEP="3", MUSIC_NEEDS_MB="1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
app = importlib.import_module("music.app")


class Music(unittest.TestCase):
    def setUp(self):
        self.server = app.serve(0, "127.0.0.1")
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, path, doc=None, method=None):
        body = None if doc is None else json.dumps(doc).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, body, method=method, headers={"Content-Type": "application/json"}), timeout=20) as r:
                data = r.read()
                return r.status, json.loads(data) if "json" in r.headers["Content-Type"] else data
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def make(self, caption, **more):
        status, job = self.ask("/make", {"caption": caption, **more})
        self.assertEqual(status, 202, job)
        return job["id"]

    def until(self, job, *states):
        end = time.monotonic() + 30
        while time.monotonic() < end:
            doc = self.ask(f"/jobs/{job}")[1]
            if doc["status"] in states:
                return doc
            time.sleep(0.05)
        self.fail(f"{job} is {doc['status']}, not {states}")

    def test_a_piece_is_made_and_its_audio_is_given(self):
        job = self.make("warm guitar", seconds=30, bpm=104, seed=42)
        doc = self.until(job, "done", "failed")
        self.assertEqual(doc["status"], "done", doc)
        status, wav = self.ask(f"/jobs/{job}/audio")
        self.assertEqual((status, wav[:4]), (200, b"RIFF"))
        sent = json.loads((HOME / "out" / job / "piece.json").read_text())
        self.assertEqual((sent["duration"], sent["bpm"], sent["seed"], sent["lyrics"]), (30, 104, 42, "[Instrumental]"))
        # the engine finds a model by its file's whole name (model-registry.h; its ARCHITECTURE.md says both): the one
        # sent is a file the image holds
        listed = [line.split()[1] for line in (Path(app.__file__).parents[1] / "models.txt").read_text().splitlines()
                  if line and not line.startswith("#")]
        self.assertIn(sent["synth_model"], listed)

    def test_a_finished_piece_outlives_the_container_and_an_unfinished_one_does_not(self):
        job = self.make("warm", title="עסקי · רגוע")
        self.until(job, "done")
        (HOME / "out" / "mu_00000000beef").mkdir()
        until = time.monotonic() + 10
        while not (HOME / "out" / job / "job.json").exists() and time.monotonic() < until:
            time.sleep(0.02)
        again = app.Studio()
        self.assertEqual((again.get(job)["status"], again.get(job)["title"]), ("done", "עסקי · רגוע"))
        self.assertFalse((HOME / "out" / "mu_00000000beef").exists())

    def test_the_screen_a_part_of_the_sound_and_another_sites_page(self):
        for path, word in (("/", b"static/app.js"), ("/static/app.js", b"use strict"), ("/static/app.css", b"--bg")):
            self.assertIn(word, urllib.request.urlopen(self.base + path, timeout=20).read())
        self.assertEqual(self.ask("/static/../music/app.py")[0], 404)
        job = self.make("warm")
        self.until(job, "done")
        r = urllib.request.urlopen(urllib.request.Request(f"{self.base}/jobs/{job}/audio", headers={"Range": "bytes=2-5"}), timeout=20)
        self.assertEqual((r.status, r.read(), r.headers["Content-Range"]), (206, b"FFxx", "bytes 2-5/100"))
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(urllib.request.Request(self.base + "/make", b'{"caption":"x"}', {"Content-Type": "text/plain"}), timeout=20)
        self.assertEqual(cm.exception.code, 415)

    def test_a_machine_with_no_memory_to_spare_refuses(self):
        was, app.NEEDS_MB = app.NEEDS_MB, 1 << 40
        self.addCleanup(setattr, app, "NEEDS_MB", was)
        status, doc = self.ask("/make", {"caption": "warm"})
        self.assertEqual(status, 503)
        self.assertIn("MB free", doc["detail"])

    def test_the_next_in_line_waits_for_memory_and_says_when_none_came(self):
        self.until(self.make("pause"), "making")
        job = self.make("next")
        was = app.NEEDS_MB, app.WAIT_S
        app.NEEDS_MB, app.WAIT_S = 1 << 40, 1
        try:
            doc = self.until(job, "done", "failed")
        finally:
            app.NEEDS_MB, app.WAIT_S = was
        self.assertEqual((doc["status"], doc["error"]), ("failed", "the machine had no memory to spare"))
        self.assertEqual(self.until(self.make("fine"), "done", "failed")["status"], "done")

    def test_how_far_it_is_comes_from_the_engine(self):
        job = {"id": "mu_0000000000aa", "status": "making"}
        home = HOME / "out" / job["id"]
        home.mkdir(parents=True, exist_ok=True)
        self.addCleanup(app.shutil.rmtree, home, True)
        self.assertEqual(app.Studio.seen(job)["percent"], 0)
        (home / "engine.log").write_text("[DiT] Step 1/8 t=1\n[DiT] Step 4/8 t=0.8\n")
        self.assertEqual(app.Studio.seen(job)["percent"], 45)

    def test_a_failure_is_said_and_the_line_goes_on(self):
        for caption, why in (("fail", "ended with 3"), ("empty", "ended with 0")):
            bad = self.until(self.make(caption), "done", "failed")
            self.assertEqual(bad["status"], "failed")
            self.assertIn(why, bad["error"])
            self.assertEqual(self.ask(f"/jobs/{bad['id']}/audio")[0], 409)
        self.assertEqual(self.until(self.make("fine"), "done", "failed")["status"], "done")

    def test_a_slow_piece_that_moves_is_left_and_a_silent_one_is_stopped(self):
        with unittest.mock.patch.object(app, "STALL_SECONDS", 2):
            self.assertEqual(self.until(self.make("steps"), "done", "failed")["status"], "done")    # 4 s, never 2 silent
            bad = self.until(self.make("slow"), "done", "failed")
            self.assertEqual((bad["status"], bad["error"]), ("failed", "the engine did nothing for 2 s"))
        with unittest.mock.patch.object(app, "STALL_SECONDS", 3):
            self.assertEqual(self.until(self.make("quiet"), "done", "failed")["status"], "done")    # no word, but at work
        with unittest.mock.patch.object(app, "JOB_SECONDS", 1):
            self.assertEqual(self.until(self.make("steps"), "done", "failed")["error"], "stopped after 1 s")

    def test_a_silent_end_is_cut_and_the_real_length_is_said(self):
        def wav(*levels):       # seconds of stereo at 1 kHz: a tone of that height, on a constant level
            path = HOME / "t.wav"
            with app.wave.open(str(path), "wb") as w:
                w.setparams((2, 2, 1000, 0, "NONE", ""))
                w.writeframes(app.array.array("h", [34 + (h if i % 4 < 2 else -h) for h in levels for i in range(2000)]).tobytes())
            return path
        for levels, length in (((900, 900, 0, 0), 2.3), ((900, 0, 900), 3.0), ((0, 0), 0)):
            path = wav(*levels)
            self.assertEqual(app.Studio.trim(path, 20), length)
        self.assertEqual(app.Studio.trim(wav(900, 900, 0, 0), 20), 2.3)
        with app.wave.open(str(HOME / "t.wav")) as w:
            self.assertEqual((w.getnframes(), w.getnchannels()), (2300, 2))

    def test_one_at_a_time_a_full_line_is_refused_and_a_cancel_frees_it(self):
        first = self.make("slow")
        self.until(first, "making")
        second, third = self.make("next"), self.make("after")
        self.assertEqual(self.ask(f"/jobs/{second}")[1]["status"], "waiting")
        self.assertEqual(self.ask("/make", {"caption": "too many"})[0], 429)
        self.assertEqual(self.ask(f"/cancel?id={third}", {})[1]["status"], "cancelled")
        t0 = time.monotonic()
        self.assertEqual(self.ask(f"/cancel?id={first}", {})[1]["status"], "cancelled")
        self.assertEqual(self.until(second, "done", "failed")["status"], "done")
        self.assertLess(time.monotonic() - t0, 25)                      # the engine was ended, not waited for
        self.assertEqual(self.ask(f"/jobs/{first}")[1]["status"], "cancelled")
        self.assertEqual(self.ask(f"/cancel?id={first}", {})[0], 404)   # nothing left to stop

    def test_a_wrong_request_says_what_is_allowed(self):
        for doc, status, word in (({}, 400, "caption"), ([], 400, "JSON object"), ({"caption": " "}, 400, "caption"),
                                  ({"caption": "a", "seconds": 5}, 400, "10 to 60"), ({"caption": "a", "seconds": 600}, 400, "10 to 60"),
                                  ({"caption": "a", "bpm": True}, 400, "bpm"), ({"caption": "a", "seed": -1}, 400, "seed"),
                                  ({"caption": "a", "lyrics": "x"}, 400, "lyrics"), ({"caption": "a" * 1001}, 413, "1000")):
            got, body = self.ask("/make", doc)
            self.assertEqual(got, status, doc)
            self.assertIn(word, body["detail"])
        self.assertEqual(self.ask("/jobs/mu_000000000000")[0], 404)
        self.assertEqual(self.ask("/jobs/..%2Fetc")[0], 404)

    def test_half_a_character_does_not_break_the_list(self):
        self.until(self.make("a \ud800 b"), "done")
        self.assertEqual(self.ask("/jobs")[0], 200)

    def test_a_long_piece_is_kept_after_newer_ones_were_cancelled(self):
        long = self.make("pause")
        self.until(long, "making")
        for _ in range(4):
            self.assertEqual(self.ask(f"/cancel?id={self.make('no')}", {})[0], 200)
        self.assertEqual(self.until(long, "done", "failed")["status"], "done")
        time.sleep(0.2)
        self.assertEqual(self.ask(f"/jobs/{long}/audio")[0], 200)

    def test_pieces_that_were_stopped_or_failed_never_push_a_finished_one_off(self):
        done = [self.make(f"one {n}") for n in range(2)]
        for job in done:
            self.until(job, "done")
        for _ in range(5):
            self.until(self.make("fail"), "failed")
        time.sleep(0.2)
        for job in done:
            self.assertEqual(self.ask(f"/jobs/{job}/audio")[0], 200)
        self.assertLessEqual(len([j for j in self.ask("/jobs")[1]["jobs"] if j["status"] == "failed"]), 3)

    def test_a_disk_that_refuses_the_record_does_not_end_the_line(self):
        real = app.Path.write_text

        def full(path, *a, **k):
            if path.name == "job.tmp":
                raise OSError(28, "No space left on device")
            return real(path, *a, **k)
        with unittest.mock.patch.object(app.Path, "write_text", full):
            first = self.make("one")
            self.assertEqual(self.until(first, "done", "failed")["status"], "done")
            self.assertEqual(self.until(self.make("two"), "done", "failed")["status"], "done", "the line goes on")
            self.assertEqual(self.ask(f"/jobs/{first}/audio")[0], 200)

    def test_only_the_last_pieces_are_kept(self):
        made = [self.make("one")]
        self.until(made[0], "done")
        for _ in range(4):
            made.append(self.make("more"))
            self.until(made[-1], "done")
        time.sleep(0.2)
        self.assertEqual([j["id"] for j in self.ask("/jobs")[1]["jobs"]], made[:1:-1])
        self.assertFalse((HOME / "out" / made[0]).exists())


if __name__ == "__main__":
    unittest.main()
