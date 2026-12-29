"""engine — BlueTTS (MIT) and its Hebrew phonemizer RenikudPlus, loaded once, one piece at a time, on the CPU.

Everything it reads is in the image, each file checked against its sha256 (fetch.py): a start downloads nothing.
Hebrew goes through the int8 phonemizer (311 MB, 85.9% of words right) and not the full one (1.23 GB, 86.2%): with the
full one the first sentence was killed at 1.6 GB, with this one the peak is about 1.1 GB (vps1, 2026-12-27, DGO-3809).

The voices are the four BlueTTS publishes. There is no way to add one here: a voice made from a person's recording
needs that person's written consent.
"""
from __future__ import annotations

import collections
import contextlib
import ctypes
import gc
import logging
import os
import re
import threading
import time

LOG = logging.getLogger("voice.engine")

MODELS = os.environ.get("VOICE_MODELS", "/opt/models")
VOICES = {
    "daniel": {"he": "דניאל", "en": "Daniel"},
    "adam": {"he": "אדם", "en": "Adam"},
    "noa": {"he": "נועה", "en": "Noa"},
    "lily": {"he": "לילי", "en": "Lily"},
}
#: how many steps the model takes over a piece: 5 is its own default, 2 quicker. The first sentence has a
#: setting of its own, being the one a listener waits for; it is 5 too, because at 2 «שמע» heard wrong words (AGENT.md)
FIRST_STEPS = int(os.environ.get("VOICE_FIRST_STEPS") or 5)
STEPS = int(os.environ.get("VOICE_STEPS") or 5)
STEPS_RANGE = (1, 16)
LANGUAGES = ("he", "en")
SAMPLE_RATE = 44100


class Turns:
    """A lock given in the order it was asked for: a short answer waits for one piece of a long text, not for all of
    it (a plain Lock goes back to the thread that just let go of it)."""

    def __init__(self):
        self._cond = threading.Condition()
        self._line: collections.deque = collections.deque()

    @contextlib.contextmanager
    def turn(self):
        me = object()
        with self._cond:
            self._line.append(me)
            self._cond.wait_for(lambda: self._line[0] is me)
        try:
            yield
        finally:
            with self._cond:
                self._line.popleft()
                self._cond.notify_all()


class Engine:
    def __init__(self):
        self.turns = Turns()
        self.state = "released"             # released | loading | ready | error
        self.error: str | None = None
        self.load_seconds: float | None = None
        self.used_at = time.monotonic()
        self._tts = None
        self._styles: dict = {}

    def ensure(self) -> None:
        """The model in memory; a no-op when it is. Waits its turn, so two first requests load it once."""
        with self.turns.turn():
            self._load()

    def _load(self) -> None:
        self.used_at = time.monotonic()
        if self._tts is not None:
            return
        self.state, t0 = "loading", time.monotonic()
        try:
            from blue_onnx import load_text_to_speech, load_voice_style
            tts = load_text_to_speech(MODELS, renikud_path=os.path.join(MODELS, "model_int8.onnx"))
            if tts.sample_rate != SAMPLE_RATE:
                raise RuntimeError(f"the model speaks at {tts.sample_rate} Hz, not {SAMPLE_RATE}")
            styles = {v: load_voice_style([os.path.join(MODELS, "voices", f"{v}.json")]) for v in VOICES}
            # the phonemizer loads itself on the first Hebrew word, and the first run is the slow one: both are paid here
            tts("שלום.", lang="he", style=styles["daniel"], total_step=FIRST_STEPS, speed=1.0)
        except Exception as exc:
            self.state, self.error = "error", f"{type(exc).__name__}: {exc}"
            raise
        self._tts, self._styles = tts, styles
        self.state, self.error = "ready", None
        self.load_seconds = round(time.monotonic() - t0, 2)
        LOG.info("model loaded in %.1f s", self.load_seconds)

    def speak(self, text: str, voice: str, language: str, steps: int, speed: float) -> bytes:
        """One piece as 16-bit mono PCM (empty when nothing in it can be said)."""
        import numpy as np
        from blue_onnx import limit_peak, prepare_text_for_synthesis
        with self.turns.turn():
            self._load()
            # the engine says each number in a slower breath of its own: right for a phone number, but it leaves the
            # «ב» of «ב-10:30» alone in a breath and costs a run per number — so only a long number gets it
            slow = bool(re.search(r"\d[\d-]{6,}", text))
            said = prepare_text_for_synthesis(text, lang=language, mark_slow=slow)
            if not said.strip():
                return b""
            audio, _ = self._tts(said, lang=language, style=self._styles[voice], total_step=steps, speed=speed)
            self.used_at = time.monotonic()
        audio = limit_peak(np.asarray(audio, dtype=np.float32).reshape(-1))
        return (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2").tobytes()

    def release_if_idle(self, seconds: float) -> bool:
        if self._tts is None or time.monotonic() - self.used_at < seconds:
            return False
        with self.turns.turn():
            if time.monotonic() - self.used_at < seconds:
                return False
            self._tts, self._styles, self.state = None, {}, "released"
            gc.collect()
            with contextlib.suppress(OSError, AttributeError):
                ctypes.CDLL("libc.so.6").malloc_trim(0)
        LOG.info("model released after %.0f idle seconds", seconds)
        return True
