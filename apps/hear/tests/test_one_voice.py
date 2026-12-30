#!/usr/bin/env python3
"""test_one_voice — a recording that is one person's is not searched for voices (DGO-4575).

The owner's voice note of eighteen minutes (msg 9039, 2026-12-28) became text after eleven, six of them the pass that
tells voices apart, over a recording that was sent as one person's. `num_speakers=1` reached the clustering and changed
only its answer: the whole recording was read again first. Told «one», the lines are his and the audio is not opened.

What is left of the count is said too (`speakers_told`): the learning keeps a voice only where one was counted.

On the tree before DGO-4575 it fails.

Run in hear's image, from apps/hear:  python3 tests/test_one_voice.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
DATA = tempfile.mkdtemp(prefix="one-voice-test-")
os.environ.update(SPEECH_DATA_DIR=DATA, SPEECH_MODEL_DIR=os.path.join(DATA, "models"), SPEECH_IDLE_UNLOAD_SECONDS="0")

from asr import diarize  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


class Opened(Exception):
    pass


def opened(*_a, **_k):
    raise Opened


diarize._load_encoder = diarize._Audio = opened


def lines():
    return [{"id": i + 1, "start": 5.0 * i, "end": 5.0 * i + 4.5, "text": f"line {i + 1}"} for i in range(6)]


# ── the pass itself
try:
    got = diarize.attach(lines(), "/none.wav", num_speakers=1)
    check({s["speaker"] for s in got["segments"]} == {f"{diarize.LABEL} 1"}, "told «one», every line is his")
    check([(v["id"], v["segments"], v["seconds"]) for v in got["speakers"]] == [("S1", 6, 27.0)], "and he is the one who spoke")
except Opened:
    check(False, "told «one», the recording is not opened a second time")
for told in (None, 2):
    try:
        diarize.attach(lines(), "/none.wav", num_speakers=told)
        check(False, f"told «{told}», the voices are looked for")
    except Opened:
        check(True, f"told «{told}», the voices are looked for")

# ── a whole job, through the real worker, the model stood in for: told, it ends with his lines and says that it was told
from types import SimpleNamespace as Obj  # noqa: E402

from asr import jobs  # noqa: E402
from asr.engine import ENGINES  # noqa: E402

heard = [Obj(start=s["start"] * 9, end=s["end"] * 9, text=s["text"], avg_logprob=-0.2, words=None) for s in lines()]
for engine in ENGINES.values():
    engine._model = Obj(transcribe=lambda _audio, **_k: (iter(heard), Obj(duration=270.0, language="he", language_probability=0.9)))
for told in (1, None):
    path = os.path.join(DATA, "uploads", f"{told}.ogg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").close()
    job = jobs.JOBS.submit({"path": path, "name": "a.ogg", "bytes": 0, "duration": 270.0, "kind": "upload"},
                           {"model": "ivrit", "language": "he", "num_speakers": told})
    job.wait(20)
    r = job.result or {}
    who = {s.get("speaker") for s in r.get("segments") or []}
    if told:
        check(who == {f"{diarize.LABEL} 1"} and r.get("speakers_told") is True and "diarize_error" not in r["usage"],
              f"a job told «one» ends with his lines, and says it was told ({who}, {r.get('usage')})")
    else:
        check("speakers_told" not in r and "Opened" in str((r.get("usage") or {}).get("diarize_error")), f"a job nobody told looks for the voices ({r.get('usage')})")

# ── the door: whoever says whose voice it is has said that it is one
from fastapi.testclient import TestClient  # noqa: E402

from asr import app as service  # noqa: E402

seen: list[dict] = []


class Job:
    id, status, usage = "tr_test", "queued", None


def take(_source, options):
    seen.append(options)
    return Job()


service._enqueue = take
service.JOBS.save_upload = lambda _f, name: {"path": "/none", "name": name, "bytes": 1, "duration": 1080.0, "kind": "upload"}
door = TestClient(service.app)
for form, query, want in (({"speaker": "tg:1"}, "", 1), ({}, "", None), ({}, "&num_speakers=1", 1),
                          ({"speaker": "tg:1"}, "&num_speakers=3", 3), ({"speaker": "  "}, "", None)):
    r = door.post("/transcribe?async=1" + query, data=form, files={"file": ("a.ogg", b"x")})
    check(r.status_code == 202 and seen[-1]["num_speakers"] == want, f"{form or 'nobody said'}{query} → {want} (got {seen[-1]['num_speakers'] if seen else r.text})")

print("test_one_voice:", "PASS" if not FAIL else f"{len(FAIL)} FAILED")
sys.exit(1 if FAIL else 0)
