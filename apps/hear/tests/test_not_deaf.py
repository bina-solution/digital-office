#!/usr/bin/env python3
"""test_not_deaf — a short clip that waits behind a long job never makes hear deaf to everybody else (DGO-3843).

2026-12-29 on the Dell: a small clip was accepted while the big model worked; its handler waited ON the event loop, and
no health, status, cancel or other request was answered until the big job ended. Run in hear's image (it has fastapi),
from apps/hear:  python3 tests/test_not_deaf.py    The command's half needs Python alone.
"""
import asyncio
import importlib.util
import io
import os
import pathlib
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

APP = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
DATA = tempfile.mkdtemp(prefix="hear-deaf-")
os.environ.update(SPEECH_DATA_DIR=DATA, SPEECH_MODEL_DIR=os.path.join(DATA, "models"), SPEECH_DIARIZE="0",
                  SPEECH_IDLE_UNLOAD_SECONDS="0")


@unittest.skipUnless(importlib.util.find_spec("fastapi"), "fastapi is in hear's image")
class Server(unittest.TestCase):
    def test_the_loop_turns_while_a_clip_waits(self):
        """Each step waits for a sign only a turning loop gives; one that holds the loop never gets it. No clock."""
        from asr import app as A
        signs = {step: threading.Event() for step in ("save", "queue", "wait")}
        begun = {step: threading.Event() for step in signs}
        got = {}

        def step(name, answer):
            def run(*_):
                begun[name].set()
                got[name] = signs[name].wait(10)
                return answer
            return run
        job = types.SimpleNamespace(id="tr_x", status="error", error={"code": "x", "message": "y"}, usage={},
                                    wait=step("wait", True))
        ask, clip = types.SimpleNamespace(headers={}), types.SimpleNamespace(filename="a.wav", file=io.BytesIO(b"x"))

        async def everybody_else():
            for name in signs:
                while not begun[name].is_set():
                    await asyncio.sleep(0.01)
                signs[name].set()

        async def go():
            others = asyncio.ensure_future(everybody_else())
            with self.assertRaises(A.HTTPException) as e:
                await A._handle_transcribe(ask, clip, None, "he", "json", None, None, None, False)
            self.assertEqual(e.exception.status_code, 500)  # the job's own end reached the one who asked
            others.cancel()
        with mock.patch.object(A.JOBS, "save_upload", step("save", {"name": "a.wav", "duration": 0.5})), \
                mock.patch.object(A, "_enqueue", step("queue", job)):
            asyncio.run(go())
        self.assertEqual(got, {"save": True, "queue": True, "wait": True})


class Command(unittest.TestCase):
    def wait(self, answers, silent=600):
        spec = importlib.util.spec_from_file_location("hear_cli", APP / "cli.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        cli.POLL_S, cli.SILENT_S = 0, silent
        said = iter(answers)

        def call(method, path, *a, patient=False, **k):
            if method == "POST":
                return 202, b'{"id": "tr_x"}', "application/json"
            return next(said)
        cli.call, shown = call, []
        cli.show_result = lambda *a: shown.append(a)
        stdin = types.SimpleNamespace(buffer=io.BytesIO(b"audio"))
        with mock.patch.object(cli.sys, "stdin", stdin), mock.patch.object(cli.sys, "stderr", io.StringIO()):
            cli.transcribe(["--wait"])
        return shown

    def test_one_question_with_no_answer_is_not_the_jobs_end(self):
        done = (200, b'{"id": "tr_x", "status": "completed"}', "application/json")
        self.assertEqual(len(self.wait([None, None, done])), 1)

    def test_a_transcriber_silent_for_long_is_said(self):
        with self.assertRaises(SystemExit) as e:
            self.wait([None] * 9, silent=0)
        self.assertEqual(e.exception.code, 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
