#!/usr/bin/env python3
"""test_tiny — TinyASR, the engine of Telegram's app, as one of «שמע»'s own (DGO-4757, msg 9389).

What is tested is everything around the library, with the library stood in for (the real one, with the real Hebrew and
English packs, is proven on the Dell): the C calls this file makes, in the order the header asks for.

- the two packs of one repository are two folders: one on disk does not make the other «on disk», and removing one
  leaves the other;
- a recording: every sample reaches the library, its end is told once, each piece is a segment with the file's times and
  its words (one marked `join` has no space before it); the language is the pack's; the caller's names reach the
  library's biasing; the recording's object is freed at the end, and when a job stops half way;
- sound that is not a number is never handed over;
- a live stream through live.py: what the library calls final is a line, the rest the partial; the end gives the whole
  draft; the session is freed before the models are;
- a refusal says the library's own reason; a library of another API version is refused;
- in hear's image, the built library itself answers with the version this code was written against.

On the tree before this change every case fails: there was no such engine.

Run in hear's image, from apps/hear:  python3 tests/test_tiny.py
"""
from __future__ import annotations

import ctypes
import gc
import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
DATA = tempfile.mkdtemp(prefix="asr-tiny-test-")
os.environ.update(SPEECH_DATA_DIR=DATA, SPEECH_MODEL_DIR=os.path.join(DATA, "models"), SPEECH_DIARIZE="0",
                  SPEECH_IDLE_UNLOAD_SECONDS="0")

import numpy as np  # noqa: E402

from asr import catalog, tiny  # noqa: E402
from asr import engine as eng  # noqa: E402
from asr import live as livemod  # noqa: E402

FAIL: list[str] = []
RATE = tiny.SAMPLE_RATE


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


class Lib:
    """include/tinyasr.h as this code calls it: one word per second heard, a piece per ten seconds."""

    def __init__(self):
        self.calls, self.freed, self.objects, self.refuse = [], [], {}, None

    def _new(self, kind, err, **has):
        if self.refuse:
            err.value = self.refuse.encode()
            return None
        handle = len(self.calls) + 1000
        self.calls.append(kind)
        self.objects[handle] = {"kind": kind, "heard": 0, "given": 0, "ended": 0, "finite": True, **has}
        return handle

    def tinyasr_load(self, asr, n, vad, m, err, size):
        return self._new("models", err, asr=asr, vad=vad)

    def tinyasr_lang_count(self, m):
        return 1

    def tinyasr_lang(self, m, i):
        return b"he"

    def tinyasr_set_threads(self, m, n):
        self.objects[m]["threads"] = n

    def tinyasr_file_new(self, m, lang, beam, err, size):
        return self._new("file", err, lang=lang)

    def tinyasr_file_set_context(self, f, title, description, caption, score):
        self.objects[f]["context"] = title

    def _hear(self, o, at, n):
        sound = np.ctypeslib.as_array(ctypes.cast(at, ctypes.POINTER(ctypes.c_float)), (n,))
        o["finite"] &= bool(np.isfinite(sound).all())
        o["heard"] += n

    def tinyasr_file_push(self, f, at, n):
        self._hear(self.objects[f], at, n)

    def tinyasr_file_finish(self, f):
        self.objects[f]["ended"] += 1

    @staticmethod
    def _words(a, b):
        return [{"text": f"מילה{i}", "start": float(i), "end": i + 0.5, **({"join": True} if i % 10 == 1 else {})}
                for i in range(a, b)]

    def tinyasr_file_next(self, f):
        o = self.objects[f]
        ready = o["heard"] // RATE
        to = o["given"] + 10 if ready >= o["given"] + 10 else ready if o["ended"] else o["given"]
        if to == o["given"]:
            return None
        words, o["given"] = self._words(o["given"], to), to
        return json.dumps(words).encode()

    def tinyasr_session_new(self, m, lang, clock, beam, low_cpu, err, size):
        return self._new("session", err, lang=lang, models=m)

    def tinyasr_session_push(self, s, at, n):
        o = self.objects[s]
        self._hear(o, at, n)
        sec = o["heard"] // RATE
        if sec - o["given"] >= 3:
            events = [{"type": "eou", "at": 1.0, "p": 0.9}, {"type": "commit", "words": self._words(o["given"], sec)}]
            o["given"] = sec
        else:
            events = [{"type": "partial", "open": self._words(o["given"], sec), "tail": [{"text": "זנב", "start": 0, "end": 1}]}]
        return json.dumps(events).encode()

    def tinyasr_session_finish(self, s):
        o = self.objects[s]
        sec = o["heard"] // RATE
        return json.dumps([{"type": "commit", "words": self._words(o["given"], sec)}] if sec > o["given"] else []).encode()

    def _free(self, handle):
        self.freed.append(self.objects[handle]["kind"])

    tinyasr_free = tinyasr_file_free = tinyasr_session_free = _free


def on_disk(engine) -> None:
    for rel in engine.entry["runtime"]["files"].values():
        path = os.path.join(engine.model_dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with tiny.gzip.open(path, "wb") as f:
            f.write(os.path.basename(rel).encode())
    with open(os.path.join(engine.model_dir, ".ready"), "w", encoding="utf-8") as f:
        f.write(engine.revision)
    engine._disk_checked = False


def main() -> int:
    he, en = eng.ENGINES["telegram-tinyasr-he"], eng.ENGINES["telegram-tinyasr-en"]
    check(type(he) is eng.TinyEngine and he.small and he.only_language == "he" and en.only_language == "en",
          "both packs are engines: small, each one language's")

    # ── two packs of one repository
    check(he.repo == en.repo and he.model_dir != en.model_dir, "two packs of one repository are two folders")
    on_disk(he)
    check(he.model_present() and not en.model_present(), "one on disk does not make the other «on disk»")
    on_disk(en)
    catalog.remove(en.name)
    check(he.model_present() and not en.model_present(), "removing one leaves the other")

    # ── the library's own version
    path = os.environ.get("SPEECH_TINYASR_LIB") or "/usr/local/lib/libtinyasr.so"
    if os.path.exists(path):
        check(tiny.library().tinyasr_version() == tiny.API_VERSION, f"the image's library is API {tiny.API_VERSION}")
        real, tiny.API_VERSION, tiny._lib = tiny.API_VERSION, 9, None
        try:
            tiny.library()
            check(False, "a library of another API version is refused")
        except RuntimeError as exc:
            check("API" in str(exc), f"a library of another API version is refused ({exc})")
        tiny.API_VERSION = real
    else:
        print(f"SKIP  no library at {path}: not hear's image")
    lib = tiny._lib = Lib()

    # ── a recording
    sound = np.zeros(int(65.5 * RATE), dtype=np.float32)
    sound[7] = np.nan
    with he.session() as engine:
        check(lib.objects[engine._model.handle]["asr"] == b"he.tzf.gz" and engine.compute == "int4",
              "the pack is opened out of its .gz, and a job's record says int4")
        segs, info = engine.transcribe(sound, language="he", word_timestamps=True, initial_prompt="עזריה, קלוד",
                                       beam_size=5, vad_filter=False, vad_parameters=None, multilingual=False)
        segs = list(segs)
        f = next(o for o in lib.objects.values() if o["kind"] == "file")
        check(f["heard"] == len(sound) and f["ended"] == 1, "every sample reaches the library, and its end once")
        check(f["finite"], "a sample that is not a number is not handed over")
        check(f["lang"] == b"he" and info.language == "he" and info.duration == 65.5, "the language is the pack's")
        check(f["context"] == "עזריה, קלוד".encode(), "the caller's names reach the library's biasing")
        check([s.start for s in segs] == [0, 10, 20, 30, 40, 50, 60] and segs[-1].end == 64.5,
              f"each piece is a segment, at the file's times ({[(s.start, s.end) for s in segs]})")
        check(segs[0].text.startswith("מילה0מילה1 מילה2"), f"a word marked join has no space before it ({segs[0].text[:20]})")
        check(segs[0].words[0].word == " מילה0" and segs[0].words[1].word == "מילה1" and segs[0].words[2].end == 2.5,
              "words carry their times, and a space as the other engines' do")
        check(lib.freed == ["file"], "the recording's object is freed at the end")
        half, _ = engine.transcribe(sound, language="he")
        check(next(half).words is None, "no words when the job asked for none")
        half.close()
        check(lib.freed == ["file", "file"], "…and when a job stops half way")
        check(list(engine.transcribe(np.zeros(0, dtype=np.float32), language="he")[0]) == [], "no sound: no segments")
        lib.refuse = "this model does not have the language given"
        try:
            list(engine.transcribe(sound, language="he")[0])
            check(False, "a refusal says the library's reason")
        except RuntimeError as exc:
            check(lib.refuse in str(exc), f"a refusal says the library's reason ({exc})")
        lib.refuse = None

    # ── a live stream
    lib.freed.clear()
    st = livemod.LIVE.start("he", he.name)
    pcm = (np.zeros(2 * RATE, dtype="<i2") + 100).tobytes()
    a = livemod.LIVE.feed(st["id"], pcm)
    check(a["lines"] == [] and a["partial"] == "מילה0מילה1 זנב", f"two seconds of sound → the partial ({a})")
    b = livemod.LIVE.feed(st["id"], pcm)
    check(b["lines"] == ["מילה0מילה1 מילה2 מילה3"] and b["partial"] == "", f"what is final is a line ({b})")
    livemod.LIVE.feed(st["id"], pcm)
    c = livemod.LIVE.end(st["id"])
    check(c["lines"] == ["מילה0מילה1 מילה2 מילה3", "מילה4 מילה5"] and c["text"] == " ".join(c["lines"]),
          f"the end gives the whole draft ({c['lines']})")
    gc.collect()
    check(lib.freed == ["session"] and he.state()["busy"] is False, "the end frees the session and its hold on the model")
    try:
        livemod.LIVE.start("en", he.name)
        check(False, "a pack is refused a language it is not offered for")
    except livemod.LiveRefused as exc:
        check(exc.status == 400, "a pack is refused a language it is not offered for (400)")
    he.unload(reason="test")
    gc.collect()
    check(lib.freed == ["session", "models"], f"the models go last, when nothing holds them ({lib.freed})")

    print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
