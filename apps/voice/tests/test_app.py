"""app.py and the shell verbs, over real sockets, with the engine stood in for: the stream, the stop, the failures.

    python3 apps/voice/tests/test_app.py        (standard library, bash and a stub `docker`; no container, no network)
"""
import base64
import http.client
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave

APP = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
from voice import app  # noqa: E402

TONE = b"\x01\x02" * 4410       # 0.1 s


class Fake:
    """Says 0.1 s a piece. `gate` holds every piece after the first until the test lets it go."""
    state, error, load_seconds = "ready", None, 1.0

    def __init__(self):
        self.said, self.gate, self.fail_at = [], threading.Event(), None
        self.gate.set()

    def ensure(self):
        self.state = "warmed"

    def speak(self, text, voice, language, steps, speed):
        if self.said:
            self.gate.wait(10)
        if self.fail_at == len(self.said):
            raise RuntimeError("no more memory: the words are secret")
        self.said.append((text, voice, language, steps, speed))
        return TONE


class Flow:
    def __init__(self):
        self.events = []

    def span_start(self, a, kind, title, data=None):
        self.events.append((f"{kind}.started", title, data))
        return "s1", 0, None

    def span_end(self, a, kind, title, sid, t0, failed, data=None):
        self.events.append((f"{kind}.{'failed' if failed else 'ended'}", title, data))

    def emit(self, a, kind, title, data=None):
        self.events.append((kind, title, data))

    def stats(self):
        return {}


class Base(unittest.TestCase):
    def setUp(self):
        self.engine, self.flow = Fake(), Flow()
        app.flowpub = self.flow
        self.server = app.serve(self.engine, 0, "127.0.0.1")
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.engine.gate.set()
        self.server.shutdown()
        self.server.server_close()

    def ask(self, method, path, doc=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, None if doc is None else json.dumps(doc))
        return c.getresponse()

    def doc(self, method, path, body=None):
        r = self.ask(method, path, body)
        return r.status, json.loads(r.read())

    def until(self, true, what):
        for _ in range(200):
            if true():
                return
            time.sleep(0.02)
        self.fail(what)


class Say(Base):
    def test_the_first_sentence_arrives_before_the_second_is_made(self):
        self.engine.gate.clear()
        r = self.ask("POST", "/say", {"text": "אחת. שתיים.", "format": "pcm"})
        self.assertEqual((r.status, r.read(len(TONE))), (200, TONE))
        self.assertEqual(len(self.engine.said), 1)
        self.engine.gate.set()
        rest = r.read()
        self.assertEqual(rest, b"\0\0" * int(0.25 * 44100) + TONE)

    def test_a_wav_a_player_reads(self):
        r = self.ask("POST", "/say", {"text": "אחת. שתיים.", "voice": "noa", "first_steps": 3, "speed": 1.2})
        raw = r.read()
        self.assertEqual(r.headers["Content-Type"], "audio/wav")
        with wave.open(io.BytesIO(raw)) as w:
            self.assertEqual((w.getframerate(), w.getnchannels(), w.getsampwidth()), (44100, 1, 2))
        self.assertEqual(self.engine.said[0], ("אחת.", "noa", "he", 3, 1.2))

    def test_the_first_sentence_has_steps_of_its_own(self):
        long = "הפגישה הראשונה בעשר עם הלקוח מתל אביב, והשנייה באחת בצהריים בזום עם רואה החשבון."
        steps = lambda: [s[3] for s in self.engine.said]                         # noqa: E731
        self.ask("POST", "/say", {"text": long + " שתיים. שלוש.", "first_steps": 2}).read()
        self.assertEqual(steps(), [2, 2, 5, 5])
        self.engine.said = []
        self.ask("POST", "/say", {"text": "אחת. שתיים.", "first_steps": 2, "continues": True}).read()
        self.assertEqual(steps(), [5, 5])
        self.engine.said = []
        self.ask("POST", "/say", {"text": "אחת. שתיים."}).read()
        self.assertEqual(steps(), [5, 5])          # 2 for the first was tried and heard wrong (DGO-3809)
        for bad in (0, 17, "2", True, 2.0, None):
            self.assertEqual(self.doc("POST", "/say", {"text": "אחת.", "steps": bad})[0], 400, bad)

    def test_events_carry_whole_wavs_and_an_end(self):
        lines = [json.loads(x) for x in self.ask("POST", "/say", {"text": "אחת. שתיים.", "format": "events"}).read().splitlines()]
        self.assertEqual([x["type"] for x in lines], ["start", "audio", "audio", "end"])
        with wave.open(io.BytesIO(base64.b64decode(lines[1]["wav"]))) as w:
            self.assertEqual(w.getnframes(), 4410 + 11025)
        self.assertEqual((lines[1]["text"], lines[3]["audio_seconds"]), ("אחת.", 0.45))

    def test_what_is_refused_and_why(self):
        for body, status, word in (({}, 400, "text"), ({"text": " "}, 400, "text"), ([], 400, "JSON object"),
                                   ({"text": "א", "voice": "bibi"}, 400, "daniel"), ({"text": "א", "speed": 9}, 400, "0.5"),
                                   ({"text": "א", "speed": True}, 400, "0.5"), ({"text": "א", "format": "mp3"}, 400, "wav"),
                                   ({"text": "א" * 20001}, 413, "20000"), ({"text": "🎉"}, 422, "nothing")):
            got, doc = self.doc("POST", "/say", body)
            self.assertEqual(got, status, body)
            self.assertIn(word, doc["detail"])
        self.assertEqual(self.engine.said, [])

    def test_a_listener_who_leaves_stops_the_rest(self):
        self.engine.gate.clear()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/say", json.dumps({"text": " ".join(["עוד משפט."] * 200), "format": "pcm"}))
        r = c.getresponse()
        r.read(10)
        r.close()
        c.close()
        self.engine.gate.set()
        self.until(lambda: self.doc("GET", "/jobs")[1]["jobs"][0]["status"] == "cancelled", "the job went on")
        self.assertLess(len(self.engine.said), 200)
        self.assertEqual([e[0] for e in self.flow.events], ["speech.started", "speech.cancelled"])

    def test_cancel_breaks_the_stream(self):
        self.engine.gate.clear()
        r = self.ask("POST", "/say", {"text": "אחת. שתיים. שלוש.", "format": "pcm"})
        r.read(10)
        self.assertEqual(self.doc("POST", "/cancel?id=" + r.headers["X-Voice-Job"])[0], 200)
        self.engine.gate.set()
        with self.assertRaises(http.client.IncompleteRead):
            r.read()
        self.assertEqual(self.doc("POST", "/cancel?id=" + r.headers["X-Voice-Job"])[0], 404)

    def test_a_failure_is_a_500_at_the_start_and_a_broken_stream_later(self):
        self.engine.fail_at = 0
        status, doc = self.doc("POST", "/say", {"text": "אחת. שתיים."})
        self.assertEqual((status, doc["detail"]), (500, "the engine failed: RuntimeError"))
        self.engine.said, self.engine.fail_at = [], 1
        with self.assertRaises(http.client.IncompleteRead):
            self.ask("POST", "/say", {"text": "אחת. שתיים."}).read()
        self.assertEqual(self.flow.events[-1][0], "speech.failed")
        self.assertEqual(self.doc("GET", "/health")[1]["speaking"], 0)

    def test_the_fifth_answer_waits_outside(self):
        self.engine.gate.clear()
        held = [self.ask("POST", "/say", {"text": "אחת. שתיים.", "format": "pcm"})]
        for _ in range(3):
            threading.Thread(target=self.ask, args=("POST", "/say", {"text": "אחת."}), daemon=True).start()
        self.until(lambda: self.doc("GET", "/health")[1]["speaking"] == 4, "four did not start")
        r = self.ask("POST", "/say", {"text": "אחת."})
        self.assertEqual((r.status, r.headers["Retry-After"]), (429, "5"))
        self.engine.gate.set()
        held[0].read()

    def test_no_words_leave_in_the_flow_or_the_record(self):
        self.ask("POST", "/say", {"text": "סודימאוד."}).read()
        self.until(lambda: len(self.flow.events) == 2, "the bar did not close")
        self.assertEqual([e[0] for e in self.flow.events], ["speech.started", "speech.ended"])
        self.assertNotIn("סודי", json.dumps([self.flow.events, self.doc("GET", "/jobs")[1]], ensure_ascii=False))

    def test_the_screen_is_three_files_and_no_other(self):
        for path, kind, holds in (("/", "text/html", 'id="text"'), ("/app.css", "text/css", ".player"),
                                  ("/app.js", "text/javascript", "'say'")):
            r = self.ask("GET", path)
            body = r.read().decode()
            self.assertEqual((r.status, r.getheader("Content-Type").split(";")[0]), (200, kind), path)
            self.assertIn(holds, body, path)
        for path in ("/index.html", "/../app.json", "/static/app.js"):
            self.assertEqual(self.ask("GET", path).status, 404, path)

    def test_warm(self):
        self.assertEqual(self.ask("POST", "/warm").status, 202)
        self.until(lambda: self.engine.state == "warmed", "it did not load")


class Image(unittest.TestCase):
    def test_the_engine_reports_to_nobody_and_downloads_nothing(self):
        dockerfile = (APP / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("ENV ORT_DISABLE_TELEMETRY=1", dockerfile)
        self.assertIn("HF_HUB_OFFLINE=1", dockerfile)


class Turn(unittest.TestCase):
    def test_a_short_answer_waits_for_one_piece_only(self):
        from voice.engine import Turns
        turns, order, waiting = Turns(), [], threading.Event()

        def short():
            waiting.set()
            with turns.turn():
                order.append("short")
        with turns.turn():
            t = threading.Thread(target=short)
            t.start()
            waiting.wait(5)
            for _ in range(200):
                if len(turns._line) == 2:
                    break
                time.sleep(0.01)
        for _ in range(3):
            with turns.turn():
                order.append("long")
        t.join(5)
        self.assertEqual(order, ["short", "long", "long", "long"])


DOCKER = """#!/usr/bin/env bash
[ "$1" = inspect ] && { [ -n "${HERE:-}" ] && echo true; exit; }
[ "$1" = exec ] && { shift 4; exec python3 "$@"; }
"""


class Shell(Base):
    def run_say(self, *argv, here="1", text=None):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            (d / "bin").mkdir()
            (d / "bin" / "docker").write_text(DOCKER, encoding="utf-8")
            (d / "bin" / "docker").chmod(0o755)
            (d / "r" / "apps" / "voice").mkdir(parents=True)
            (d / "r" / "scripts").mkdir()
            (d / "r" / "scripts" / "lib.sh").write_text('read_env_value() { [ "$1" = DEPLOYMENT_NAME ] && echo t; }\n')
            for name in ("cli.sh", "cli.py"):
                (d / "r" / "apps" / "voice" / name).write_bytes((APP / name).read_bytes())
            (d / "r" / "apps" / "voice" / "hooks").mkdir()
            hook = d / "r" / "apps" / "voice" / "hooks" / "say"
            hook.write_bytes((APP / "hooks" / "say").read_bytes())
            r = subprocess.run(["bash", str(hook), *argv], input=text, capture_output=True, timeout=30, cwd=d,
                               env={**os.environ, "PATH": f"{d / 'bin'}:{os.environ['PATH']}", "HERE": here,
                                    "TMPDIR": str(d), "VOICE_LOCAL": f"http://127.0.0.1:{self.port}"})
            files = {p.name: p.read_bytes() for p in d.glob("*.wav*")}
            return r, files

    def test_a_file_with_a_true_length(self):
        r, files = self.run_say("אחת. שתיים.", "--out", "a.wav", "--voice", "noa", "--first-steps", "4", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        report = json.loads(r.stdout)
        self.assertEqual((report["file"], report["pieces"], report["audio_seconds"]), ("a.wav", 2, 0.45))
        self.assertEqual(list(files), ["a.wav"])
        with wave.open(io.BytesIO(files["a.wav"])) as w:
            self.assertEqual(w.getnframes(), 4410 * 2 + 11025)
        self.assertEqual([(s[1], s[3]) for s in self.engine.said], [("noa", 4), ("noa", 5)])

    def test_stdin_to_stdout(self):
        r, _ = self.run_say("-", "--out", "-", text="אחת. שתיים.".encode())
        self.assertEqual((r.returncode, r.stdout[:4], len(r.stdout)), (0, b"RIFF", 44 + 2 * (4410 * 2 + 11025)))

    def test_a_refusal_leaves_no_file(self):
        r, files = self.run_say("אחת.", "--voice", "bibi")
        self.assertEqual((r.returncode, files), (1, {}))
        self.assertIn("daniel", r.stderr.decode())
        self.assertEqual(self.run_say()[0].returncode, 2)

    def test_a_folder_is_refused_and_a_file_that_was_there_survives(self):
        self.assertEqual(self.run_say("אחת.", "--out", "bin")[0].returncode, 2)
        self.assertEqual(self.engine.said, [])

    def test_a_job_named_by_its_caller(self):
        body = {"text": "אחת.", "id": "sp_0123456789ab"}
        self.assertEqual(self.ask("POST", "/say", body).headers["X-Voice-Job"], "sp_0123456789ab")
        self.assertEqual(self.doc("POST", "/say", {"text": "אחת.", "id": "x"})[0], 400)

    def test_a_long_text_is_measured_in_characters_and_too_long_is_said(self):
        self.assertEqual(self.doc("POST", "/say", {"text": "🎉" * 20000})[0], 422)
        r, _ = self.run_say("-", text=("א" * 1000000).encode())
        self.assertEqual(r.returncode, 1)
        self.assertIn("20000", r.stderr.decode())

    def test_a_dgo_without_voice_says_so(self):
        r, files = self.run_say("אחת.", here="")
        self.assertEqual((r.returncode, files), (3, {}))
        self.assertIn("VOICE_URL", r.stderr.decode())


if __name__ == "__main__":
    unittest.main()
