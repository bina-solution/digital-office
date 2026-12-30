"""app — «מוזיקה», the DGO's music: a description in, an instrumental piece out (DGO-3696).

    GET  /        /static/<file>                        its screen
    POST /make    {caption, title?, seconds?, bpm?, seed?}   202 and the job: a piece takes minutes on a processor
    GET  /jobs    /jobs/<id>    /jobs/<id>/audio        the last pieces, one of them, its WAV
    POST /cancel  ?id=                                  stop one that waits or is being made
    GET  /health  /healthz

One piece is made at a time and the rest wait in line. The engine is a program that runs for one piece and ends, so its
memory is held only while music is made. The last KEEP finished pieces stay in MUSIC_OUT, a new container's too.
"""
from __future__ import annotations

import array
import collections
import json
import logging
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

LOG = logging.getLogger("music")
PORT = int(os.environ.get("PORT", "8080"))
ENGINE = os.environ.get("MUSIC_ENGINE", "/opt/engine/ace-synth")
MODELS = os.environ.get("MUSIC_MODELS", "/opt/models")
MODEL = os.environ.get("MUSIC_MODEL", "acestep-v15-turbo-Q4_K_M.gguf")   # the file's whole name: the engine compares that
OUT = Path(os.environ.get("MUSIC_OUT", "/data"))
STATIC = Path(__file__).resolve().parents[1] / "static"
PAGE = {"": ("index.html", "text/html"), "static/app.css": ("app.css", "text/css"), "static/app.js": ("app.js", "text/javascript")}
# the sound is written in tiles: whole, 20 seconds took 3.2 GB at its peak (the Dell, 2026-12-29)
TILE = ["--vae-chunk", os.environ.get("MUSIC_TILE", "256"), "--vae-overlap", "32"]
NEEDS_MB = int(os.environ.get("MUSIC_NEEDS_MB", "2200"))        # free on the machine, or a piece is refused
WAIT_S = int(os.environ.get("MUSIC_WAIT_SECONDS", "900"))      # how long the next in line waits for that memory
STEPS = int(os.environ.get("MUSIC_STEPS", "8"))                 # the turbo model's own
MOST_SECONDS = int(os.environ.get("MUSIC_MOST_SECONDS", "60"))
# a piece is stopped when its engine has neither spoken nor worked for this long, never for being slow: on a machine at
# load 100 one step took 13 minutes, a limit of one hour threw a piece away at step 6 of 8, and the sound is made
# without a word in the log (the HP, 2026-12-29)
STALL_SECONDS = int(os.environ.get("MUSIC_STALL_SECONDS", "3600"))
JOB_SECONDS = int(os.environ.get("MUSIC_JOB_SECONDS", "21600"))  # and the most a piece may take in all
LINE = int(os.environ.get("MUSIC_LINE", "8"))
KEEP = int(os.environ.get("MUSIC_KEEP", "40"))
MOST_CHARS = 1000

# the office's one flow.v1 publisher, mounted by the compose; without it nothing is published and music is the same
sys.path.append("/opt/dgo")
try:
    import flowpub
except ImportError:
    flowpub = None


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def options(doc) -> dict:
    """The request, checked. Every refusal names what is allowed."""
    if not isinstance(doc, dict):
        raise Refused(400, 'the body is one JSON object: {"caption": …}')
    extra = set(doc) - {"caption", "title", "seconds", "bpm", "seed"}
    if extra:
        raise Refused(400, f"unknown: {', '.join(sorted(extra))}; allowed: caption, title, seconds, bpm, seed")
    caption = doc.get("caption")
    if not isinstance(caption, str) or not caption.strip():
        raise Refused(400, "caption is missing: what the piece sounds like")
    if len(caption) > MOST_CHARS:
        raise Refused(413, f"caption is {len(caption)} characters; the most is {MOST_CHARS}")
    # half a character (a lone surrogate) is valid JSON and cannot be sent back: it would break every later list
    title = doc.get("title") or ""
    if not isinstance(title, str) or len(title) > 120:
        raise Refused(400, "title is a name of at most 120 characters")
    out = {"caption": caption.strip().encode("utf-8", "replace").decode(), "title": title.strip().encode("utf-8", "replace").decode()}
    for key, low, high, default in (("seconds", 10, MOST_SECONDS, 20), ("bpm", 40, 200, 0), ("seed", 0, 2**31 - 1, None)):
        value = doc.get(key)
        if value is None:
            value = secrets.randbelow(2**31) if key == "seed" else default
        elif type(value) is not int or not low <= value <= high:
            raise Refused(400, f"{key} is a whole number from {low} to {high}")
        out[key] = value
    return out


def free_mb() -> int:
    try:
        with open("/proc/meminfo", encoding="ascii") as f:
            return next(int(row.split()[1]) // 1024 for row in f if row.startswith("MemAvailable"))
    except (OSError, StopIteration, ValueError):
        return 1 << 30


class Studio:
    """The line of pieces and the one that is being made."""

    def __init__(self):
        self.cond = threading.Condition()
        self.line: collections.deque = collections.deque()
        self.jobs: collections.OrderedDict = collections.OrderedDict()
        self.proc: subprocess.Popen | None = None
        self.now: str | None = None
        self.load()

    def load(self) -> None:
        """The finished pieces of the container before this one; what it was in the middle of is let go."""
        kept = []
        for home in OUT.glob("mu_*"):
            try:
                kept.append(json.loads((home / "job.json").read_text(encoding="utf-8")))
            except (FileNotFoundError, ValueError):
                shutil.rmtree(home, ignore_errors=True)
            except OSError:                             # a disk that would not read it now may read it at the next start
                LOG.warning("%s was not read", home.name, exc_info=True)
        for job in sorted(kept, key=lambda j: j["at"]):
            self.jobs[job["id"]] = job

    @staticmethod
    def seen(job: dict) -> dict:
        """The job as it is told: while it is made, with how far the engine says it is."""
        out = dict(job)
        if job["status"] == "making":
            out["percent"] = 0
            try:
                at = re.findall(rb"Step (\d+)/(\d+)", (OUT / job["id"] / "engine.log").read_bytes())
                if at:              # said as a step begins; the sound itself is written after the last one
                    out["percent"] = min(95, 5 + 90 * int(at[-1][0]) // (int(at[-1][1]) + 1))
            except OSError:
                pass
        return out

    def add(self, opts: dict) -> dict:
        with self.cond:
            if not self.now and free_mb() < NEEDS_MB:       # the machine is the whole DGO's: it is not pushed into swap
                raise Refused(503, f"the machine has {free_mb()} MB free; a piece needs {NEEDS_MB}")
            if len(self.line) >= LINE:
                raise Refused(429, f"{LINE} pieces wait already")
            job = {"id": "mu_" + secrets.token_hex(6), "status": "waiting", "at": time.time(), "made_seconds": None,
                   "error": None, **opts}
            self.jobs[job["id"]] = job
            self.line.append(job["id"])
            self.cond.notify()
            return dict(job)

    def get(self, job_id: str) -> dict:
        with self.cond:
            if job_id not in self.jobs:
                raise Refused(404, f"{job_id or 'no id'}: no such piece")
            return self.seen(self.jobs[job_id])

    def all(self) -> list:
        with self.cond:
            return [self.seen(j) for j in reversed(self.jobs.values())]

    def cancel(self, job_id: str) -> dict:
        with self.cond:
            job = self.jobs.get(job_id)
            if not job or job["status"] not in ("waiting", "making"):
                raise Refused(404, f"{job_id or 'no id'}: not waiting and not being made")
            job["status"] = "cancelled"
            if job_id in self.line:
                self.line.remove(job_id)
            if self.now == job_id and self.proc:
                self.end(self.proc)
            return dict(job)

    @staticmethod
    def end(proc) -> None:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def work(self) -> None:
        while True:
            self.one()

    def one(self) -> None:
        with self.cond:
            while not self.line:
                self.cond.wait()
            job = self.jobs[self.line.popleft()]
            self.now = job["id"]
        end = time.monotonic() + WAIT_S                 # what was free when it joined the line may be taken by now
        while free_mb() < NEEDS_MB and job["status"] == "waiting" and time.monotonic() < end:
            time.sleep(1)
        with self.cond:
            if job["status"] == "waiting":
                job["status"] = "making"
        t0, error = time.monotonic(), None
        bar = self.bar(job)
        try:
            if job["status"] == "making":
                error = self.make(job) if free_mb() >= NEEDS_MB else "the machine had no memory to spare"
        except Exception as exc:  # noqa: BLE001 - one piece fails, the line goes on
            LOG.exception("%s failed", job["id"])
            error = type(exc).__name__
        with self.cond:
            self.now = self.proc = None
            job["made_seconds"] = round(time.monotonic() - t0, 1)
            if job["status"] == "making":
                job["status"], job["error"] = ("failed", error) if error else ("done", None)
            if job["status"] == "done":
                self.write(job)
            else:
                shutil.rmtree(OUT / job["id"], ignore_errors=True)
            # the piece that just ended is never the one that goes, however old its number is
            # …and the finished are counted apart: pieces that were stopped or failed never push one off the disk
            for kind in (("done",), ("failed", "cancelled")):
                over = [k for k, j in self.jobs.items() if j["status"] in kind and k != job["id"]]
                for old in over[:max(0, len(over) + (job["status"] in kind) - KEEP)]:
                    del self.jobs[old]
                    shutil.rmtree(OUT / old, ignore_errors=True)
        self.bar_end(job, bar)
        LOG.info("%s %s in %.0f s", job["id"], job["status"], job["made_seconds"])

    @staticmethod
    def write(job: dict) -> None:
        """What a container after this one knows the piece by: written whole or not at all, and a disk that refuses it
        ends neither the piece nor the line — the sound is there to be taken while this container runs."""
        home = OUT / job["id"]
        try:
            (home / "job.tmp").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
            (home / "job.tmp").replace(home / "job.json")
        except OSError:
            LOG.exception("%s: not written down; it is kept until this container ends", job["id"])

    def make(self, job: dict) -> str | None:
        """Run the engine for one piece; None when its WAV is there, else why not."""
        home = OUT / job["id"]
        home.mkdir(parents=True)
        # no language model beside it: the description, the tempo and the length go to the music model as they are.
        # «[Instrumental]» is the exact string it was trained with for a piece without singing.
        ask = {"caption": job["caption"], "lyrics": "[Instrumental]", "vocal_language": "unknown", "duration": job["seconds"], "bpm": job["bpm"],
               "seed": job["seed"], "inference_steps": STEPS, "output_format": "wav16", "synth_model": MODEL}
        (home / "piece.json").write_text(json.dumps(ask), encoding="utf-8")
        with open(home / "engine.log", "wb") as log:
            proc = subprocess.Popen([ENGINE, "--models", MODELS, "--request", str(home / "piece.json"), *TILE], cwd=home,
                                    stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
            with self.cond:
                self.proc = proc
                if job["status"] == "cancelled":        # asked to stop before there was a process to stop
                    self.end(proc)
            code, late = self.wait(proc, home / "engine.log")
            if late:
                return late
        if job["status"] == "cancelled":
            return None
        made = sorted(home.glob("*.wav"))
        if code == 0 and made and made[0].stat().st_size > 44:
            job["length"] = self.trim(made[0], job["seconds"])
            if not job["length"]:
                return "the engine made only silence"
            made[0].rename(home / "audio.wav")
            return None
        LOG.error("%s: %s", job["id"], (home / "engine.log").read_bytes()[-1500:].decode("utf-8", "replace"))
        return "the engine ran out of memory" if code == -signal.SIGKILL else f"the engine ended with {code}"

    @staticmethod
    def trim(path: Path, asked: int) -> float:
        """The piece's real length in seconds, its silent end cut off; 0 when all of it is silent. The model may end a piece
        before the length it was asked for: the first one here played 13.3 of its 20 seconds, and the rest was silence."""
        try:
            with wave.open(str(path)) as w:
                kind, sound = w.getparams(), array.array("h", w.readframes(w.getnframes()))
            step = kind.framerate // 10 * kind.nchannels
        except (OSError, ValueError, EOFError, wave.Error):
            return asked        # not a sound this can read: left as it was made
        end = len(sound)
        # silence is a tenth of a second that moves less than -60 dB, whatever constant level it sits on
        while end > 0 and all(max(c) - min(c) < 66 for c in
                              (sound[max(0, end - step) + n:end:kind.nchannels] for n in range(kind.nchannels)) if c):
            end -= step
        if end <= 0:
            return 0
        end = min(len(sound), end + 3 * step)
        if end < len(sound):
            with wave.open(str(path), "wb") as w:
                w.setparams(kind)
                w.writeframes(sound[:end].tobytes())
        return round(end / kind.nchannels / kind.framerate, 1)

    @staticmethod
    def worked(pid: int) -> int:
        """The processor time a process has had, in the kernel's ticks; 0 where there is no /proc to say."""
        try:
            user, system = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[11:13]
            return int(user) + int(system)
        except (OSError, ValueError):
            return 0

    def wait(self, proc: subprocess.Popen, log: Path) -> tuple[int, str | None]:
        """The engine's end: its code, and why it was stopped when it was."""
        t0 = moved = time.monotonic()
        last = None
        while True:
            try:
                return proc.wait(min(20, STALL_SECONDS, JOB_SECONDS)), None
            except subprocess.TimeoutExpired:
                now, seen = time.monotonic(), (log.stat().st_size, self.worked(proc.pid))
            if seen != last:
                last, moved = seen, now
            late = (f"the engine did nothing for {STALL_SECONDS} s" if now - moved >= STALL_SECONDS else
                    f"stopped after {JOB_SECONDS} s" if now - t0 >= JOB_SECONDS else None)
            if late:
                self.end(proc)
                return proc.wait(), late

    # ── the flow: every piece is one bar on `dgo:flow:music`; never its description ──
    @staticmethod
    def bar(job: dict):
        if flowpub is None:
            return None
        try:
            data = {"job": job["id"], "seconds": job["seconds"]}
            title = f"מוזיקה · {job['seconds']} שניות"
            sid, t0, _ = flowpub.span_start("music", "piece", title, data)
            return title, data, sid, t0
        except Exception:  # noqa: BLE001 - the flow is a window on the work, never in its way
            LOG.warning("the flow bar was not opened", exc_info=True)
            return None

    @staticmethod
    def bar_end(job: dict, bar) -> None:
        if not bar:
            return
        title, data, sid, t0 = bar
        try:
            flowpub.span_end("music", "piece", title, sid, t0, job["status"] == "failed", data | {"status": job["status"]})
        except Exception:  # noqa: BLE001
            LOG.warning("the flow bar was not closed", exc_info=True)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "music"
    timeout = 60
    studio: Studio

    def log_message(self, fmt, *args):
        if self.path != "/healthz":
            LOG.info("%s %s", self.address_string(), fmt % args)

    def answer(self, status: int, doc: dict) -> None:
        body = json.dumps(doc, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if status == 429:
            self.send_header("Retry-After", "60")
        if status >= 400:           # the body may be unread: this connection is not used again
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if path[1:] in PAGE:
                return self.page(*PAGE[path[1:]])
            if path == "/healthz":
                return self.answer(200, {"ok": True})
            if path == "/health":
                s = self.studio
                with s.cond:
                    making, waiting = s.now, len(s.line)
                return self.answer(200, {"engine": "ACE-Step 1.5", "model": MODEL, "making": making, "waiting": waiting,
                                         "most_seconds": MOST_SECONDS})
            if path == "/jobs":
                return self.answer(200, {"jobs": self.studio.all()})
            m = re.fullmatch(r"/jobs/(mu_[0-9a-f]{12})(/audio)?", path)
            if not m:
                raise Refused(404, f"no such route: {path}")
            job = self.studio.get(m[1])
            if not m[2]:
                return self.answer(200, job)
            if job["status"] != "done":
                raise Refused(409, f"{m[1]} is {job['status']}")
            return self.audio(OUT / m[1] / "audio.wav")
        except Refused as r:
            self.answer(r.status, {"detail": str(r)})

    def page(self, name: str, kind: str) -> None:
        body = (STATIC / name).read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def audio(self, path: Path) -> None:
        try:
            f = open(path, "rb")
        except FileNotFoundError:
            raise Refused(404, "the piece is not kept any more") from None
        with f:
            size = os.fstat(f.fileno()).st_size
            # a part, when one is asked: an iPhone plays no sound from a server that cannot give one
            m = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range") or "")
            first, last = (int(m[1]), min(size - 1, int(m[2]) if m[2] else size - 1)) if m else (0, size - 1)
            part = bool(m) and first <= last
            if not part:
                first, last = 0, size - 1
            self.send_response(206 if part else 200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Accept-Ranges", "bytes")
            if part:
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
            self.send_header("Content-Length", str(last - first + 1))
            self.end_headers()
            f.seek(first)
            left = last - first + 1
            while left and (block := f.read(min(left, 1 << 16))):
                self.wfile.write(block)
                left -= len(block)

    def do_POST(self):  # noqa: N802
        url = urlsplit(self.path)
        try:
            size = self.headers.get("Content-Length") or "0"
            if not size.isdigit() or int(size) > 64 * 1024 or self.headers.get("Transfer-Encoding"):
                raise Refused(413, "send one small JSON object with a Content-Length")
            # JSON by name: a page of another site cannot send that with the person's sign-in
            if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
                raise Refused(415, "send application/json")
            body = self.rfile.read(int(size))
            if url.path == "/make":
                try:
                    doc = json.loads(body)
                except ValueError:
                    raise Refused(400, "the body is not JSON") from None
                return self.answer(202, self.studio.add(options(doc)))
            if url.path == "/cancel":
                return self.answer(200, self.studio.cancel((parse_qs(url.query).get("id") or [""])[0]))
            raise Refused(404, f"no such route: {url.path}")
        except Refused as r:
            self.answer(r.status, {"detail": str(r)})


class Server(ThreadingHTTPServer):
    daemon_threads = True


def serve(port: int, host: str = "0.0.0.0") -> Server:
    studio = Studio()
    threading.Thread(target=studio.work, daemon=True).start()
    return Server((host, port), type("MusicHandler", (Handler,), {"studio": studio}))


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(message)s")
    OUT.mkdir(parents=True, exist_ok=True)
    LOG.info("«מוזיקה» listens on %d", PORT)
    serve(PORT).serve_forever()


if __name__ == "__main__":
    main()
