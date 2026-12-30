#!/usr/bin/env python3
"""test_card — «שמע» on the machine's graphics card (asr/card.py, DGO-3808, the owner's msg 7127), with whisper-server
stood in for by a small program of its name that speaks its protocol. The real one was run on the Dell's Radeon.

Run in hear's image (it has numpy and faster-whisper), from apps/hear:  python3 tests/test_card.py
"""
from __future__ import annotations

import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
TMP = Path(tempfile.mkdtemp(prefix="asr-card-test-"))
os.environ.update(SPEECH_DATA_DIR=str(TMP), SPEECH_MODEL_DIR=str(TMP / "models"), SPEECH_IDLE_UNLOAD_SECONDS="0",
                  SPEECH_DRI=str(TMP / "dri"), PATH=f"{TMP / 'bin'}:{os.environ['PATH']}")

import numpy as np  # noqa: E402

from asr import card  # noqa: E402
from asr import engine as eng  # noqa: E402

RATE = card.RATE
SERVER = f"""#!{sys.executable}
import json, os, sys, http.server
a = dict(zip(sys.argv[1::2], sys.argv[2::2])); d = {str(TMP)!r}
open(d + '/started', 'a').write(a['-dev'] + '\\n')
e = lambda s: print(s, file=sys.stderr, flush=True)
e('whisper_init_from_file_with_params_no_state: loading model from x.bin')
if not os.path.exists(d + '/no-card'):
    e('ggml_vulkan: 0 = Intel(R) HD Graphics 5500 (BDW GT2) (Mesa) | uma: 1 | fp16: 1')
    e('ggml_vulkan: 1 = AMD Radeon R7 M265 Series (RADV OLAND) (radv) | uma: 0 | fp16: 0')
e('whisper_model_load: loading model')
if os.path.exists(d + '/broken'): sys.exit(3)
if not os.path.exists(d + '/no-card'): e('whisper_backend_init_gpu: using Vulkan' + a['-dev'] + ' backend')
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *x): pass
    def out(self, code, doc):
        b = json.dumps(doc).encode(); self.send_response(code); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self): self.out(200, {{'status': 'ok'}})
    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length'])); n = len(open(d + '/asked', 'a+b').read() or b'')
        open(d + '/asked', 'ab').write(b'x'); n = os.path.getsize(d + '/asked')
        open(d + '/body', 'wb').write(body)
        if os.path.exists(d + '/fail-at') and n >= int(open(d + '/fail-at').read()): return self.out(500, {{}})
        self.out(200, {{'language': 'he', 'segments': [{{'text': '\\u202b שלום עולם', 'start': 1.0, 'end': 99.0, 'avg_logprob': -0.1, 'words': [
            {{'word': '\\u202b', 'start': 1.0, 'end': 1.0, 'probability': 1}}, {{'word': ' של', 'start': 1.0, 'end': 1.2, 'probability': .9}},
            {{'word': 'ום', 'start': 1.2, 'end': 1.5, 'probability': .5}}, {{'word': ' עולם', 'start': 1.6, 'end': 2.0, 'probability': .8}}]}},
            {{'text': ' \\u202b ', 'start': 2.0, 'end': 2.0}}]}})
http.server.ThreadingHTTPServer(('127.0.0.1', int(a['--port'])), H).serve_forever()
"""


class Cpu:
    """The CPU's model: says where in the file it was asked to begin, by the length it was given."""

    def __init__(self):
        self.asked = []

    def transcribe(self, audio, **kw):
        self.asked.append((len(audio), kw))
        word = SimpleNamespace(word=" מעבד", start=0.5, end=1.0, probability=1.0)
        return iter([SimpleNamespace(start=0.5, end=1.0, text="מעבד", avg_logprob=0.0, words=[word])]), None


class Case(unittest.TestCase):
    def setUp(self):
        for name in ("no-card", "broken", "fail-at", "asked", "started", "body"):
            (TMP / name).unlink(missing_ok=True)
        (TMP / "dri").mkdir(exist_ok=True)
        (TMP / "dri" / "renderD129").touch()
        (TMP / "bin").mkdir(exist_ok=True)
        exe = TMP / "bin" / card.SERVER
        exe.write_text(SERVER, encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
        self.model = card.IVRIT.path(str(TMP / "models"))
        self.model.parent.mkdir(exist_ok=True)
        self.model.touch()
        card._rest_until, card._device, self.cpu = 0.0, None, Cpu()
        self.free = mock.patch.object(card, "free_mb", lambda: 3000)
        self.free.start()
        self.addCleanup(self.free.stop)

    def open(self):
        got = card.open_on_card(card.IVRIT, str(TMP / "models"), lambda: self.cpu)
        if got:
            self.addCleanup(got.close)
        return got

    def test_the_card_with_its_own_memory_is_found_once(self):
        self.assertIsNotNone(self.open())
        self.assertEqual((TMP / "started").read_text().split(), ["0", "1"])
        self.open()
        self.assertEqual((TMP / "started").read_text().split(), ["0", "1", "1"])

    def test_words_and_times(self):
        held = self.open()
        segs, info = held.transcribe(np.zeros(RATE * 5, np.float32), language="he", word_timestamps=True, initial_prompt="דגו", beam_size=5)
        segs = list(segs)
        self.assertEqual([(s.text, s.start, s.end) for s in segs], [("שלום עולם", 1.0, 5.0)])       # never past the sound's end
        self.assertEqual([(w.word, w.start, w.end, w.probability) for w in segs[0].words], [(" שלום", 1.0, 1.5, .5), (" עולם", 1.6, 2.0, .8)])
        self.assertEqual((info.language, info.duration, held.compute), ("he", 5.0, "vulkan"))
        body = (TMP / "body").read_bytes()
        for said in ("דגו".encode(), b'name="no_language_probabilities"\r\n\r\ntrue', b'name="language"\r\n\r\nhe',
                     b'name="split_on_word"\r\n\r\ntrue'):
            self.assertIn(said, body)
        self.assertIsNone(list(held.transcribe(np.zeros(RATE, np.float32), language="he")[0])[0].words)

    def test_a_long_sound_is_cut_in_quiet_and_nothing_is_lost(self):
        sound = np.full(RATE * 70, 0.5, np.float32)
        sound[RATE * 25:RATE * 25 + RATE // 5] = 0
        spans = card.windows(sound)
        self.assertEqual((spans[0][0], spans[-1][1]), (0, len(sound)))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(spans, spans[1:])))
        self.assertTrue(all(b - a <= card.WINDOW_SECONDS * RATE for a, b in spans))
        self.assertTrue(RATE * 25 <= spans[0][1] <= RATE * 25.2)
        self.assertEqual(card.windows(np.zeros(0, np.float32)), [])
        starts = [s.start for s in self.open().transcribe(sound, language="he")[0]]
        self.assertEqual([round(s - 1, 3) for s in starts], [round(a / RATE, 3) for a, _ in spans])

    def test_a_card_that_fails_in_the_middle_leaves_the_rest_to_the_cpu(self):
        (TMP / "fail-at").write_text("2")
        held, sound = self.open(), np.full(RATE * 60, 0.5, np.float32)
        second = card.windows(sound)[1][0]
        segs = list(held.transcribe(sound, language="he", word_timestamps=True, beam_size=5)[0])
        self.assertEqual([s.text for s in segs], ["שלום עולם", "מעבד"])
        self.assertAlmostEqual(segs[1].start, second / RATE + 0.5)
        self.assertAlmostEqual(segs[1].words[0].end, second / RATE + 1.0)
        self.assertEqual((self.cpu.asked[0][0], self.cpu.asked[0][1]["beam_size"]), (len(sound) - second, 5))
        self.assertIsNone(held.server)                              # the card's memory went back
        self.assertEqual(held.compute, "vulkan + int8")
        list(held.transcribe(sound, language="he")[0])              # the next piece goes straight to the CPU, whole
        self.assertEqual(self.cpu.asked[1][0], len(sound))
        self.assertEqual(held.compute, "int8")
        self.assertIsNone(self.open())                              # and the card rests

    def test_the_quiet_the_vad_found_is_not_sent_and_the_times_are_the_sounds(self):
        held, sound = self.open(), np.full(RATE * 100, 0.5, np.float32)
        speech = [{"start": RATE * 10, "end": RATE * 12}, {"start": RATE * 90, "end": RATE * 94}]
        with mock.patch("faster_whisper.vad.get_speech_timestamps", lambda *a, **k: speech):
            segs, info = held.transcribe(sound, language="he", vad_filter=True, vad_parameters={"min_silence_duration_ms": 500},
                                         word_timestamps=True)
            segs = list(segs)
        self.assertEqual((info.duration, info.duration_after_vad), (100.0, 6.0))
        self.assertEqual([(s.start, s.end) for s in segs], [(11.0, 94.0)])
        self.assertEqual([w.start for w in segs[0].words], [11.0, 11.6])
        self.assertLess(len((TMP / "body").read_bytes()), RATE * 2 * 7)
        with mock.patch("faster_whisper.vad.get_speech_timestamps", lambda *a, **k: []):
            self.assertEqual(list(held.transcribe(sound, language="he", vad_filter=True)[0]), [])
        kept = card.Kept(sound, speech)
        self.assertEqual([kept.was(s, e) // RATE for s, e in ((RATE * 2, False), (RATE * 2, True), (0, False), (RATE * 6, True))], [90, 12, 10, 94])

    def test_the_language(self):
        held = self.open()
        with self.assertRaises(ValueError):
            held.transcribe(np.zeros(RATE, np.float32), language="xx")
        self.assertEqual(card._rest_until, 0.0)
        segs, info = held.transcribe(np.zeros(RATE, np.float32))
        list(segs)
        self.assertEqual((info.language, info.language_probability), ("he", 0.0))

    def test_when_the_card_is_not_used(self):
        for name in ("no-card", "broken"):
            (TMP / name).touch()
            self.assertIsNone(self.open(), name)
            self.assertGreater(card._rest_until, time.monotonic(), name)
            (TMP / name).unlink()
            card._rest_until = 0.0
        with mock.patch.object(card, "free_mb", lambda: 400):
            self.assertIsNone(self.open())
        with mock.patch.dict(os.environ, SPEECH_CARD="0"):
            self.assertIsNone(self.open())
        with mock.patch.object(card, "fetch_soon") as soon:
            self.model.unlink()
            self.assertIsNone(self.open())
            soon.assert_called_once()
        with mock.patch.object(card, "fetch", side_effect=OSError("cut")) as fetch:
            for _ in range(3):
                card.fetch_soon(card.IVRIT, str(TMP / "models"))
                with card._fetching:                                # its thread has ended
                    pass
            fetch.assert_called_once()
        card._fetch_after = 0.0

    def test_the_memory_of_the_card(self):
        self.free.stop()
        drm = TMP / "drm"
        for n, total, used in ((0, 256 << 20, 0), (1, 4 << 30, 1 << 30)):
            (drm / f"card{n}" / "device").mkdir(parents=True, exist_ok=True)
            (drm / f"card{n}" / "device" / "mem_info_vram_total").write_text(str(total))
            (drm / f"card{n}" / "device" / "mem_info_vram_used").write_text(str(used))
        self.assertEqual(card.free_mb(str(drm)), 3072)
        (TMP / "dri" / "renderD129").unlink()
        self.assertIsNone(card.free_mb(str(drm)))
        self.free.start()

    def test_the_engine_opens_and_lets_go(self):
        e = eng.Engine("ivrit")
        e.on_card, e._open, e.ensure_model = card.IVRIT, lambda path: self.cpu, lambda: "/nowhere"
        with e.session():
            server = e._model.server
            self.assertEqual((e.compute, e.state()["compute"]), ("vulkan", "vulkan"))
        e.unload(reason="the test")
        self.assertIsNotNone(server.proc.poll())
        with mock.patch.object(card, "free_mb", lambda: None):
            with e.session():
                self.assertEqual((e.compute, e._model), (e.compute_type, self.cpu))
            with e.session():                                       # no card yet: the CPU's model is kept
                self.assertEqual(e.state()["loads"], 2)
        with e.session():                                           # the card is free: it hears, with nobody idle
            self.assertEqual((e.compute, e.state()["loads"]), ("vulkan", 3))
        e.unload(reason="the test")
        self.assertIs(eng.ENGINES["ivrit"].on_card, card.IVRIT)

    def test_a_model_half_made_is_never_there(self):
        self.model.unlink()
        hub = SimpleNamespace(hf_hub_download=lambda *a, local_dir, **k: str(Path(local_dir) / "whole"))
        with mock.patch.dict(sys.modules, huggingface_hub=hub), mock.patch.object(card.subprocess, "run", side_effect=OSError("cut")), \
                mock.patch.object(card.shutil, "disk_usage", lambda p: SimpleNamespace(free=9e9)):
            with self.assertRaises(OSError):
                card.fetch(card.IVRIT, str(TMP / "models"))
        self.assertEqual(list((TMP / "models").glob("*q8_0*")), [])


if __name__ == "__main__":
    unittest.main()
