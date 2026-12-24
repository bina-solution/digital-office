"""Live: the words while the person is still talking (DGO-4034, the owner's msg 7404 — «אפשרות לזמן אמת ותמלול ראשוני
מהיר», as Telegram writes a voice note while it is recorded).

A live stream is a STREAMING model (the catalogue's `sherpa-online`: ivrit.ai's Hebrew zipformer, 72 MB) held in
memory for the stream's life, fed the sound as it comes and answering with the words so far after every piece. The
browser sends 16 kHz mono PCM (int16, little-endian) every half second or so; each POST answers at once with the
lines the recogniser closed (a pause ends a line) and the partial line it is still hearing. Nothing is a socket:
the same plain requests as the rest of the API, through the same doors.

The accurate text is NOT this one: when the recording ends, the screen sends the whole of it to the big model as an
ordinary job, and that transcript replaces the draft (the two-pass shape sessions.py describes, here with a model
built for streaming instead of 30-second windows of Whisper). The small model stays in memory beside the big one
(Engine.small), so the draft does not wait for a job and a job does not wait for the draft.
"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from typing import Any

from .engine import SAMPLE_RATE, NoRoom, _SherpaOnline, engine_for, hears

LOG = logging.getLogger("asr.live")

#: streams at once (each holds its own decoder state; the model itself is shared)
MAX_STREAMS = int(os.environ.get("SPEECH_LIVE_MAX") or 3)
#: a stream nobody fed for this long is closed and its hold on the model released
IDLE_SECONDS = float(os.environ.get("SPEECH_LIVE_IDLE_SECONDS") or 30)
#: the longest a stream may run (a forgotten tab)
MAX_SECONDS = float(os.environ.get("SPEECH_LIVE_MAX_SECONDS") or 3600)
#: the most sound one POST may carry: 10 s of 16 kHz int16
MAX_PIECE_BYTES = 10 * SAMPLE_RATE * 2


class LiveRefused(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class _Stream:
    def __init__(self, engine: Any, stream: Any, language: str) -> None:
        self.id = "lv_" + uuid.uuid4().hex[:12]
        self.engine = engine
        self.stream = stream
        self.language = language
        self.opened = time.time()
        self.last = self.opened
        self.lock = threading.Lock()
        self.closed = False


class Live:
    def __init__(self) -> None:
        self._streams: dict[str, _Stream] = {}
        self._opening = 0   # starts between their slot and their stream (start)
        self._lock = threading.Lock()
        threading.Thread(target=self._reaper, name="live-reaper", daemon=True).start()

    def start(self, language: str, model: str | None = None) -> dict[str, Any]:
        language = (language or "he").strip().lower()
        engine = engine_for(model or "live", language)
        kind = (((engine.entry or {}).get("runtime") or {}).get("kind"))
        if kind != "sherpa-online":
            raise LiveRefused(409, "אין מודל זורם מוכן לשפה הזאת — בחרו אחד במאגר המודלים (למשל ivrit.ai Zipformer)")
        if not hears(engine, language):
            raise LiveRefused(400, f"{engine.name} לא שומע {language}")
        with self._lock:
            # the slot is taken here, under the lock: two starts at once cannot both pass the limit
            if len(self._streams) + self._opening >= MAX_STREAMS:
                raise LiveRefused(429, f"כבר {MAX_STREAMS} הקלטות חיות פתוחות — נסו שוב בעוד רגע")
            self._opening += 1
        try:
            try:
                engine.acquire()
            except NoRoom as exc:
                raise LiveRefused(507, str(exc)) from None
            try:
                recogniser = engine._model
                if not isinstance(recogniser, _SherpaOnline):
                    raise LiveRefused(409, "המודל הזה לא זורם")
                st = _Stream(engine, recogniser.open_live(), language)
            except Exception:
                engine.release()
                raise
            with self._lock:
                self._streams[st.id] = st
        finally:
            with self._lock:
                self._opening -= 1
        LOG.info("live %s opened (%s, %s)", st.id, engine.name, language)
        return {"id": st.id, "model": engine.name, "language": language, "sample_rate": SAMPLE_RATE,
                "loaded_now": engine.loaded_just_now}

    def _get(self, sid: str) -> _Stream:
        st = self._streams.get(sid)
        if st is None or st.closed:
            raise LiveRefused(404, "ההקלטה החיה הזאת כבר נסגרה")
        return st

    def feed(self, sid: str, pcm: bytes) -> dict[str, Any]:
        import numpy as np

        if len(pcm) > MAX_PIECE_BYTES:
            raise LiveRefused(413, "חתיכה ארוכה מדי — עד 10 שניות בכל שליחה")
        st = self._get(sid)
        samples = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32) / 32768.0
        t0 = time.time()
        with st.lock:
            if st.closed:
                raise LiveRefused(404, "ההקלטה החיה הזאת כבר נסגרה")
            out = st.stream.feed(samples)
            st.last = time.time()
        out.update(id=sid, model=st.engine.name, decode_ms=round((time.time() - t0) * 1000))
        return out

    def end(self, sid: str) -> dict[str, Any]:
        st = self._get(sid)
        with st.lock:
            out = st.stream.finish()
        self._close(st, reason="ended")
        out.update(id=sid, model=st.engine.name)
        return out

    def _close(self, st: _Stream, *, reason: str) -> None:
        with self._lock:
            if st.closed:
                return
            st.closed = True
            self._streams.pop(st.id, None)
        st.engine.release()
        LOG.info("live %s closed (%s, %.0f s)", st.id, reason, time.time() - st.opened)

    def count(self) -> int:
        return len(self._streams)

    def _reaper(self) -> None:
        while True:
            time.sleep(5)
            now = time.time()
            for st in list(self._streams.values()):
                if now - st.last > IDLE_SECONDS or now - st.opened > MAX_SECONDS:
                    self._close(st, reason="idle" if now - st.last > IDLE_SECONDS else "too long")


LIVE = Live()
