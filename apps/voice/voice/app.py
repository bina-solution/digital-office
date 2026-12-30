"""app — «קול», the DGO's voice: text in, audio out as it is made (DGO-3809).

    POST /say     {text, voice?, language?, first_steps?, steps?, continues?, speed?, format?, id?}   the audio, piece
                  by piece (chunked). The first sentence is made in `first_steps`, the later ones in `steps`; a text that
                  goes on with an answer already speaking says `continues: true`, and has no first sentence
    POST /cancel  ?id=                  stop one that is speaking; closing the connection stops it too
    POST /warm                          load the model now (a conversation opened): the first answer does not wait for it
    GET  /voices  /jobs  /health  /healthz
    GET  /  /app.css  /app.js           the screen, the tile «קול» (static/)

format: `wav` (default; one WAV whose length is not known in advance), `pcm` (the bare samples: 44.1 kHz, 16-bit,
mono, little-endian), or `events`: one JSON object a line — {type: start|audio|end|error}, each `audio` a whole small WAV in
base64 with the words it says, for a player that queues pieces and marks the text.

The answer's status is sent with the first piece, so a request that cannot be spoken is a plain 4xx/5xx. A failure after
that breaks the stream (no closing chunk): a cut answer never looks whole.
"""
from __future__ import annotations

import base64
import collections
import json
import logging
import os
import re
import socket
import struct
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .engine import FIRST_STEPS, LANGUAGES, SAMPLE_RATE, STEPS, STEPS_RANGE, VOICES, Engine
from .text import pieces

LOG = logging.getLogger("voice")

PORT = int(os.environ.get("PORT", "8080"))
IDLE_SECONDS = float(os.environ.get("VOICE_IDLE_UNLOAD_SECONDS", "600"))     # 0: never released
MAX_CHARS = int(os.environ.get("VOICE_MAX_CHARS", "20000"))
MAX_ACTIVE = int(os.environ.get("VOICE_MAX_ACTIVE", "4"))
DEFAULT_VOICE = os.environ.get("VOICE_DEFAULT", "daniel")

# the screen: three files, read per request (the compose mounts them, so an edit is live with no rebuild)
STATIC = Path(os.environ.get("VOICE_STATIC_DIR") or Path(__file__).resolve().parent.parent / "static")
SCREEN = {"/": ("index.html", "text/html; charset=utf-8"), "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8")}

# the office's one flow.v1 publisher, mounted by the compose; without it nothing is published and speech is the same
sys.path.append("/opt/dgo")
try:
    import flowpub
except ImportError:
    flowpub = None


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class Cancelled(Exception):
    pass


def wav_header(data_bytes: int | None) -> bytes:
    """A WAV header; None is a stream whose length nobody knows yet (the largest sizes the format can say)."""
    size = 0xFFFFFFFF if data_bytes is None else data_bytes
    riff = 0xFFFFFFFF if data_bytes is None else data_bytes + 36
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", riff, b"WAVE", b"fmt ", 16, 1, 1, SAMPLE_RATE,
                       SAMPLE_RATE * 2, 2, 16, b"data", size)


def options(doc) -> dict:
    """The request, checked. Every refusal names what is allowed."""
    if not isinstance(doc, dict):
        raise Refused(400, "the body is one JSON object: {\"text\": …}")
    text = doc.get("text")
    if not isinstance(text, str) or not text.strip():
        raise Refused(400, "text is missing")
    if len(text) > MAX_CHARS:
        raise Refused(413, f"text is {len(text)} characters; the most is {MAX_CHARS}")
    out = {"text": text}
    for key, allowed, default in (("voice", tuple(VOICES), DEFAULT_VOICE), ("language", LANGUAGES, "he"),
                                  ("format", ("wav", "pcm", "events"), "wav")):
        out[key] = doc.get(key) or default
        if out[key] not in allowed:
            raise Refused(400, f"{key} is one of: {', '.join(allowed)}")
    for key, default in (("first_steps", FIRST_STEPS), ("steps", STEPS)):
        out[key] = doc.get(key, default)
        if type(out[key]) is not int or not STEPS_RANGE[0] <= out[key] <= STEPS_RANGE[1]:
            raise Refused(400, f"{key} is a whole number from {STEPS_RANGE[0]} to {STEPS_RANGE[1]}")
    if not isinstance(doc.get("continues", False), bool):
        raise Refused(400, "continues is true or false")
    if doc.get("continues"):
        out["first_steps"] = out["steps"]
    speed = doc.get("speed", 1.0)
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not 0.5 <= speed <= 2.0:
        raise Refused(400, "speed is a number from 0.5 to 2.0")
    out["speed"] = float(speed)
    # a caller that may vanish without closing its connection names the job, and cancels it by that name
    out["id"] = doc.get("id") or "sp_" + uuid.uuid4().hex[:12]
    if not isinstance(out["id"], str) or not re.fullmatch(r"sp_[0-9a-f]{12}", out["id"]):
        raise Refused(400, "id is sp_ and twelve hex digits")
    return out


class Job:
    """One answer being spoken. The record holds no words: what a person was told is not this app's to keep."""

    def __init__(self, opts: dict, count: int):
        self.id = opts["id"]
        self.t0 = time.monotonic()
        self.cancelled = False
        self.record = {"id": self.id, "status": "speaking", "voice": opts["voice"], "first_steps": opts["first_steps"],
                       "steps": opts["steps"],
                       "language": opts["language"], "characters": len(opts["text"]), "pieces": count, "spoken": 0,
                       "audio_seconds": 0.0, "first_ms": None, "ms": None, "at": time.time()}


class Speaker:
    """The answers that are speaking and the last fifty that did, over the one engine."""

    def __init__(self, engine):
        self.engine = engine
        self._lock = threading.Lock()
        self.active: dict[str, Job] = {}
        self.done: collections.deque = collections.deque(maxlen=50)

    def open(self, opts: dict) -> tuple[Job, list]:
        parts = pieces(opts["text"], opts["language"])
        if not parts:
            raise Refused(422, "nothing in the text can be spoken")
        job = Job(opts, len(parts))
        with self._lock:
            if len(self.active) >= MAX_ACTIVE:
                raise Refused(429, f"{MAX_ACTIVE} answers are speaking already")
            if job.id in self.active:
                raise Refused(409, f"{job.id} is speaking already")
            self.active[job.id] = job
        return job, parts

    def audio(self, job: Job, parts: list, opts: dict):
        """(the piece, its samples, its silence) one by one, made only as they are taken. Always closes the job."""
        bar = self._bar_open(job)
        status = "failed"
        try:
            for part in parts:
                if job.cancelled:
                    raise Cancelled()
                pcm = self.engine.speak(part.text, opts["voice"], opts["language"],
                                        opts["first_steps"] if part.first else opts["steps"], opts["speed"])
                if job.cancelled:
                    raise Cancelled()
                rec = job.record
                rec["spoken"] += 1
                if not pcm:
                    continue
                gap = b"\0\0" * int(part.gap * SAMPLE_RATE)
                rec["audio_seconds"] = round(rec["audio_seconds"] + (len(pcm) + len(gap)) / 2 / SAMPLE_RATE, 2)
                if rec["first_ms"] is None:
                    rec["first_ms"] = round((time.monotonic() - job.t0) * 1000)
                yield part, pcm, gap
            status = "done"
        except (Cancelled, GeneratorExit):
            status = "cancelled"
            raise
        finally:
            job.record.update(status=status, ms=round((time.monotonic() - job.t0) * 1000))
            with self._lock:
                self.active.pop(job.id, None)
                self.done.appendleft(job.record)
            self._bar_close(job, bar)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self.active.get(job_id)
            if job:
                job.cancelled = True
            return job is not None

    def jobs(self) -> list:
        with self._lock:
            return [dict(j.record) for j in self.active.values()] + [dict(r) for r in self.done]

    # ── the flow: every answer is one bar on `dgo:flow:voice`; never its words ──
    def _bar_open(self, job: Job):
        if flowpub is None:
            return None
        try:
            r = job.record
            title = f"דיבור · {VOICES[r['voice']]['he']} · {r['characters']} תווים"
            data = {k: r[k] for k in ("voice", "first_steps", "steps", "language", "characters", "pieces")} | {"job": job.id}
            sid, t0, _ = flowpub.span_start("voice", "speech", title, data)
            return title, data, sid, t0
        except Exception:  # noqa: BLE001 - the flow is a window on the work, never in its way
            LOG.warning("the flow bar was not opened", exc_info=True)
            return None

    def _bar_close(self, job: Job, bar) -> None:
        if not bar:
            return
        title, data, sid, t0 = bar
        end = data | {k: job.record[k] for k in ("status", "spoken", "audio_seconds", "first_ms")}
        try:
            if job.record["status"] == "cancelled":
                flowpub.emit("voice", "speech.cancelled", title,
                             end | {"span": sid, "t0": t0, "ms": max(0, int(time.time() * 1000) - int(t0))})
            else:
                flowpub.span_end("voice", "speech", title, sid, t0, job.record["status"] == "failed", end)
        except Exception:  # noqa: BLE001
            LOG.warning("the flow bar was not closed", exc_info=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "voice"
    timeout = 60                    # a listener who stopped reading does not hold his place for ever
    speaker: Speaker

    def setup(self):
        super().setup()
        # each piece leaves when it is written, not when the next one fills the packet
        self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def log_message(self, fmt, *args):
        if self.path != "/healthz":
            LOG.info("%s %s", self.address_string(), fmt % args)

    def answer(self, status: int, doc: dict, **headers) -> None:
        body = json.dumps(doc, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        if status >= 400:           # the body may be unread: this connection is not used again
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def health(self) -> dict:
        e = self.speaker.engine
        return {"engine": "BlueTTS 2.5", "state": e.state, "error": e.error, "load_seconds": e.load_seconds,
                "idle_unload_seconds": IDLE_SECONDS, "speaking": len(self.speaker.active), "most_speaking": MAX_ACTIVE,
                "flow": flowpub.stats() if flowpub else None}

    def do_GET(self):  # noqa: N802
        path = urlsplit(self.path).path
        if path == "/healthz":      # a released model is a healthy state
            return self.answer(200, {"ok": True})
        if path == "/health":
            return self.answer(200, self.health())
        if path == "/voices":
            return self.answer(200, {"default": DEFAULT_VOICE, "first_steps": FIRST_STEPS, "steps": STEPS, "languages": list(LANGUAGES),
                                     "voices": [{"id": v, "name": n, "provider": "local"} for v, n in VOICES.items()]})
        if path == "/jobs":
            return self.answer(200, {"jobs": self.speaker.jobs()})
        if path in SCREEN:
            return self.screen(*SCREEN[path])
        return self.answer(404, {"detail": f"no such route: {path}"})

    def screen(self, name: str, kind: str) -> None:
        try:
            body = (STATIC / name).read_bytes()
        except OSError:
            return self.answer(404, {"detail": "this image carries no screen"})
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        url = urlsplit(self.path)
        try:
            body = self.read_body()
            if url.path == "/say":
                try:
                    doc = json.loads(body)
                except ValueError:
                    raise Refused(400, "the body is not JSON") from None
                return self.say(options(doc))
            if url.path == "/warm":
                threading.Thread(target=self.warm, daemon=True).start()
                return self.answer(202, {"state": self.speaker.engine.state})
            if url.path == "/cancel":
                job_id = (parse_qs(url.query).get("id") or [""])[0]
                if not self.speaker.cancel(job_id):
                    raise Refused(404, f"{job_id or 'no id'}: not speaking now")
                return self.answer(200, {"id": job_id, "status": "cancelled"})
            raise Refused(404, f"no such route: {url.path}")
        except Refused as r:
            self.answer(r.status, {"detail": str(r)}, **({"Retry_After": "5"} if r.status == 429 else {}))

    def read_body(self) -> bytes:
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "Content-Length is not a number") from None
        if self.headers.get("Transfer-Encoding"):
            raise Refused(411, "send the body with a Content-Length")
        if not 0 <= size <= MAX_CHARS * 12 + 4096:      # a character is at most twelve bytes of JSON (an escaped emoji)
            # read and dropped, so the caller hears the refusal and not a broken connection
            left = min(max(size, 0), 16 << 20)
            while left and (got := self.rfile.read(min(left, 1 << 16))):
                left -= len(got)
            raise Refused(413, f"the body is too long; the most is {MAX_CHARS} characters of text")
        return self.rfile.read(size)

    def warm(self) -> None:
        try:
            self.speaker.engine.ensure()
        except Exception:  # noqa: BLE001 - /health says it
            LOG.exception("the model did not load")

    def chunk(self, data: bytes) -> None:
        self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
        self.wfile.flush()

    def say(self, opts: dict) -> None:
        job, parts = self.speaker.open(opts)
        stream = self.speaker.audio(job, parts, opts)
        fmt, started = opts["format"], False
        try:
            for part, pcm, gap in stream:
                if not started:
                    self.begin(job, fmt)
                    started = True
                if fmt == "events":
                    self.event(type="audio", index=job.record["spoken"] - 1, text=part.shown,
                               seconds=round((len(pcm) + len(gap)) / 2 / SAMPLE_RATE, 2),
                               wav=base64.b64encode(wav_header(len(pcm) + len(gap)) + pcm + gap).decode())
                else:
                    self.chunk(pcm + gap)
            if not started:
                raise Refused(422, "nothing in the text can be spoken")
            if fmt == "events":
                self.event(type="end", **{k: job.record[k] for k in ("id", "audio_seconds", "first_ms", "ms", "pieces")})
            self.wfile.write(b"0\r\n\r\n")
        except Refused:
            raise
        except OSError:                 # the listener left: what is left of the answer is not made
            self.close_connection = True
        except Exception as exc:        # noqa: BLE001 - the engine failed, or the answer was cancelled
            gone = isinstance(exc, Cancelled)
            if not gone:
                LOG.exception("%s failed", job.id)
            self.close_connection = True
            if not started:
                raise Refused(409 if gone else 500, "cancelled" if gone else f"the engine failed: {type(exc).__name__}") from None
            if fmt == "events":
                self.event(type="error", error="cancelled" if gone else "engine")
        finally:
            stream.close()              # closes the job when the listener left in the middle

    def begin(self, job: Job, fmt: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", {"wav": "audio/wav", "events": "application/x-ndjson; charset=utf-8",
                                          "pcm": f"audio/L16;rate={SAMPLE_RATE};channels=1;endianness=little-endian"}[fmt])
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("X-Voice-Job", job.id)
        self.send_header("X-Voice-First-Ms", str(job.record["first_ms"]))
        self.end_headers()
        if fmt == "wav":
            self.chunk(wav_header(None))
        elif fmt == "events":
            self.event(type="start", id=job.id, sample_rate=SAMPLE_RATE, pieces=job.record["pieces"])

    def event(self, **doc) -> None:
        self.chunk(json.dumps(doc, ensure_ascii=False).encode() + b"\n")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):      # a listener who hung up is no error
            LOG.exception("a request from %s failed", client_address[0])


def serve(engine, port: int, host: str = "0.0.0.0") -> Server:
    return Server((host, port), type("VoiceHandler", (Handler,), {"speaker": Speaker(engine)}))


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(message)s")
    if DEFAULT_VOICE not in VOICES:
        sys.exit(f"VOICE_DEFAULT is {DEFAULT_VOICE!r}; it is one of: {', '.join(VOICES)}")
    if not all(STEPS_RANGE[0] <= n <= STEPS_RANGE[1] for n in (FIRST_STEPS, STEPS)):
        sys.exit(f"VOICE_FIRST_STEPS and VOICE_STEPS are from {STEPS_RANGE[0]} to {STEPS_RANGE[1]}")
    engine = Engine()
    if IDLE_SECONDS > 0:
        def idle():
            while True:
                time.sleep(min(30.0, IDLE_SECONDS))
                engine.release_if_idle(IDLE_SECONDS)
        threading.Thread(target=idle, daemon=True).start()
    LOG.info("«קול» listens on %d", PORT)
    serve(engine, PORT).serve_forever()


if __name__ == "__main__":
    main()
