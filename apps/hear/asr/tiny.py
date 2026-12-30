"""TinyASR — the speech engine Telegram puts in its phone app, as one of «שמע»'s own (DGO-4757, msg 9389).

A Rust library with no dependencies (github.com/dkaraush/tinyasr, Apache-2.0) and one INT4 zipformer per language pack
(huggingface.co/TelegramMessenger/TinyASR). Its files (.tzf) open in no other engine, so the library itself is built
into the image at a pinned commit (Dockerfile, stage `tinyasr`) and called here through its C API (include/tinyasr.h).

It gives the two ways of hearing the rest of the service knows:
  * transcribe(path, **kw) -> (lazy segments, info), faster-whisper's own call: the full-context pass, a sentence at a
    time, cut by the library's own VAD and end-of-turn head, so nothing is cut here;
  * open_live() -> feed/finish, LiveStream's shape: the words while the person talks.

The C API: an object (a file, a session) is one thread's at a time, and a string it returns lives until its next call;
the loaded models are read-only and serve several of them at once. The models are freed when the last user of them
goes — a segment generator or a live stream holds them — never by hand.
"""

from __future__ import annotations

import ctypes
import gzip
import json
import os
import time
import weakref
from types import SimpleNamespace
from typing import Any, Iterator

SAMPLE_RATE = 16000
#: the C API this file was written against (tinyasr_version()): another one may read its arguments differently
API_VERSION = 10
#: sound handed to a file at once: the library keeps only the stretch it is working on
PUSH_SECONDS = 30
_ERR = 512

_lib: Any = None
_CLOCK = ctypes.CFUNCTYPE(ctypes.c_double)
#: the library spaces its re-decodes by how long they took; kept here, or the callback is collected under it
_clock = _CLOCK(time.monotonic)


def library() -> Any:
    """The shared library, once, with every call's types."""
    global _lib
    if _lib is not None:
        return _lib
    lib = ctypes.CDLL(os.environ.get("SPEECH_TINYASR_LIB") or "/usr/local/lib/libtinyasr.so")
    ptr, text, size, num, real = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_uint32, ctypes.c_float
    for name, result, args in (
        ("tinyasr_version", num, []),
        ("tinyasr_load", ptr, [text, size, text, size, text, size]),
        ("tinyasr_free", None, [ptr]),
        ("tinyasr_set_threads", None, [ptr, num]),
        ("tinyasr_lang_count", num, [ptr]),
        ("tinyasr_lang", text, [ptr, num]),
        ("tinyasr_file_new", ptr, [ptr, text, num, text, size]),
        ("tinyasr_file_set_context", None, [ptr, text, text, text, real]),
        ("tinyasr_file_push", None, [ptr, ptr, size]),
        ("tinyasr_file_finish", None, [ptr]),
        ("tinyasr_file_next", text, [ptr]),
        ("tinyasr_file_free", None, [ptr]),
        ("tinyasr_session_new", ptr, [ptr, text, _CLOCK, num, ctypes.c_int, text, size]),
        ("tinyasr_session_push", text, [ptr, ptr, size]),
        ("tinyasr_session_finish", text, [ptr]),
        ("tinyasr_session_free", None, [ptr]),
    ):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = result, args
    if lib.tinyasr_version() != API_VERSION:
        raise RuntimeError(f"libtinyasr speaks API {lib.tinyasr_version()}, not {API_VERSION}")
    _lib = lib
    return lib


def _freed_with(owner: Any, free: Any, handle: int) -> None:
    """Free the library's object when its last user goes — but not as the process ends: a call of a thread that is still
    in the library would read what was freed under it, and the system takes the memory back anyway."""
    weakref.finalize(owner, free, handle).atexit = False


def _made(handle: int | None, err: Any, what: str) -> int:
    if not handle:
        raise RuntimeError(f"tinyasr: {what}: {err.value.decode('utf-8', 'replace') or 'refused'}")
    return handle


def _samples(audio: Any) -> Any:
    """float32, contiguous, finite: what the library reads through a bare pointer."""
    import numpy as np

    return np.nan_to_num(np.ascontiguousarray(audio, dtype=np.float32), nan=0.0, posinf=0.0, neginf=0.0)


def _text(words: list[dict[str, Any]]) -> str:
    """Words as a line: a word marked `join` is written with no space before it."""
    return "".join(("" if w.get("join") else " ") + w["text"] for w in words).strip()


def _read(path: str) -> bytes:
    with (gzip.open if path.endswith(".gz") else open)(path, "rb") as f:
        return f.read()


class Tiny:
    """One language pack in memory."""

    #: what a job's record says it ran on (Engine.compute)
    compute = "int4"

    def __init__(self, model: str, vad: str, language: str = "auto", threads: int = 1) -> None:
        lib = library()
        asr, silero, err = _read(model), _read(vad), ctypes.create_string_buffer(_ERR)
        self.handle = _made(lib.tinyasr_load(asr, len(asr), silero, len(silero), err, _ERR), err, "the model")
        _freed_with(self, lib.tinyasr_free, self.handle)
        if threads > 1:
            lib.tinyasr_set_threads(self.handle, threads)
        self.languages = [lib.tinyasr_lang(self.handle, i).decode() for i in range(lib.tinyasr_lang_count(self.handle))]
        #: the language the catalogue offers the pack for; `auto`: the one each job names
        self.language = language

    def _language(self, asked: str | None) -> bytes:
        return (self.language if self.language != "auto" else asked or "").encode()

    def transcribe(self, source: Any, *, language: str | None = None, word_timestamps: bool = False,
                   initial_prompt: str | None = None, **_whisper: Any):
        """`source`: a file, or a long recording's piece (jobs._pieces), its sound already at 16 kHz. `initial_prompt`
        (names and terms the sound holds) is the library's own biasing. Whisper's other knobs, the VAD's among them,
        mean nothing to it: it cuts by its own, and hears every stretch that holds speech."""
        import numpy as np

        if isinstance(source, np.ndarray):
            audio = _samples(source)
        else:
            from faster_whisper.audio import decode_audio

            audio = _samples(decode_audio(source, sampling_rate=SAMPLE_RATE))
        lang = self._language(language)
        duration = len(audio) / SAMPLE_RATE
        info = SimpleNamespace(language=lang.decode(), language_probability=1.0, duration=duration,
                               duration_after_vad=duration)

        def segments() -> Iterator[Any]:
            lib, err = library(), ctypes.create_string_buffer(_ERR)
            f = _made(lib.tinyasr_file_new(self.handle, lang, 0, err, _ERR), err, "the recording")
            try:
                if initial_prompt:
                    lib.tinyasr_file_set_context(f, initial_prompt.encode(), None, None, 0.0)
                step = PUSH_SECONDS * SAMPLE_RATE
                for at in range(0, len(audio) + step, step):     # one turn more than the sound: the end is told in it
                    piece = audio[at:at + step]
                    if len(piece):
                        lib.tinyasr_file_push(f, piece.ctypes.data, len(piece))
                    else:
                        lib.tinyasr_file_finish(f)
                    while (raw := lib.tinyasr_file_next(f)) is not None:
                        words = json.loads(raw)
                        if not words:
                            continue
                        yield SimpleNamespace(
                            start=words[0]["start"], end=max(words[0]["start"], words[-1]["end"]), text=_text(words),
                            avg_logprob=0.0,
                            words=[SimpleNamespace(word=("" if w.get("join") else " ") + w["text"], start=w["start"],
                                                   end=max(w["start"], w["end"]), probability=1.0)
                                   for w in words] if word_timestamps else None)
                    if not len(piece):
                        return
            finally:
                lib.tinyasr_file_free(f)

        return segments(), info

    def _decode(self, samples: Any) -> str:
        """One stretch's text: the second hearing the night's learning asks the live model for (learn.py)."""
        return " ".join(s.text for s in self.transcribe(samples)[0])

    def open_live(self, language: str | None = None) -> "TinyLive":
        return TinyLive(self, self._language(language))


class TinyLive:
    """One person talking (engine.LiveStream's shape): a sentence the library calls final is a line, and what it may
    still change — the open sentence, and the newest words after it — is the partial."""

    def __init__(self, model: Tiny, lang: bytes) -> None:
        lib, err = library(), ctypes.create_string_buffer(_ERR)
        self.model = model      # held: the session reads the models until it is freed
        # low_cpu: the open sentence is heard again less often — the machine that hears has one core for it
        self.handle = _made(lib.tinyasr_session_new(model.handle, lang, _clock, 0, 1, err, _ERR), err, "the live stream")
        _freed_with(self, lib.tinyasr_session_free, self.handle)
        self.lines: list[str] = []
        self.partial = ""
        self.heard_seconds = 0.0

    def _take(self, raw: bytes | None) -> None:
        for event in json.loads(raw or b"[]"):
            if event["type"] == "commit":
                if line := _text(event["words"]):
                    self.lines.append(line)
                self.partial = ""
            elif event["type"] == "partial":
                self.partial = _text(event["open"] + event["tail"])

    def feed(self, samples: Any) -> dict[str, Any]:
        audio = _samples(samples)
        self._take(library().tinyasr_session_push(self.handle, audio.ctypes.data, len(audio)))
        self.heard_seconds += len(audio) / SAMPLE_RATE
        return {"lines": list(self.lines), "partial": self.partial, "heard_seconds": round(self.heard_seconds, 2)}

    def finish(self) -> dict[str, Any]:
        self._take(library().tinyasr_session_finish(self.handle))
        if self.partial:        # words the end left open are still words heard
            self.lines.append(self.partial)
            self.partial = ""
        return {"lines": list(self.lines), "partial": "", "heard_seconds": round(self.heard_seconds, 2),
                "text": " ".join(self.lines)}
