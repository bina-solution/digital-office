"""app — «ראייה», the DGO's eyes: a document or a picture in, its words out (DGO-3810).

    POST /read    the file: multipart `file`, or the bare bytes with ?name= . Answers 202 {id} at once; ?wait=1 answers
                  when it is read. ?engine=local|google, ?again=1 (do not take the kept reading)
    GET  /job     ?id=        where it stands, and the text once it is read
    POST /find    {file_id, after: "…"}   the value written after a label («סה"כ», «invoice no»)
    POST /cancel  ?id=        nobody waits for it any more
    GET  /jobs  /health  /healthz
    GET  /  /app.css  /app.js             the screen, the tile «ראייה» (static/)

and the document engine's own routes, with its own answers, so a caller moves here by its address alone:
    POST /documentOcr /documentJsonQuery /documentDraw /pdfToJpeg · GET /documentImage · GET|POST /documentOcrDraw /docExists

The engine (Tesseract, a PDF's own text layer, Google Vision when asked) still runs in `apitools`; this service is its one
door, so moving the engine's code changes nobody else. A reading is held in memory for an hour and then only the
engine's own cache has it. The flow, the list and the log say pages, words and seconds — never a file's name or its text.
"""
from __future__ import annotations

import collections
import http.client
import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlsplit

LOG = logging.getLogger("vision")

PORT = int(os.environ.get("PORT", "8080"))
ENGINE = os.environ.get("VISION_ENGINE_URL", "http://apitools:8080").rstrip("/")
ENGINE_TIMEOUT = float(os.environ.get("VISION_TIMEOUT_SECONDS", "900"))
MAX_BYTES = int(os.environ.get("VISION_MAX_BYTES", str(50 << 20)))      # the engine's own limit
MAX_ACTIVE = int(os.environ.get("VISION_MAX_ACTIVE", "3"))
MAX_HELD = int(os.environ.get("VISION_MAX_HELD_BYTES", str(3 * MAX_BYTES + (1 << 20))))     # all the files in memory at once
KEEP_SECONDS = float(os.environ.get("VISION_KEEP_SECONDS", "3600"))
KEEP_TEXTS = 20
WAIT_BUSY = float(os.environ.get("VISION_BUSY_WAIT_SECONDS", "5"))      # the engine refuses rather than queue

ENGINES = {"local": "local", "google": "google"}
#: what the engine reads; the screen turns any other picture a browser can open into a JPEG before it sends it
KINDS = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg"}
#: the engine's routes a caller may still ask by their old names, and the methods each takes
PASSED = {"/documentOcr": ("POST",), "/documentJsonQuery": ("POST",), "/documentDraw": ("POST",),
          "/pdfToJpeg": ("POST",), "/documentImage": ("GET",), "/documentOcrDraw": ("GET", "POST"),
          "/docExists": ("GET", "POST")}
FILE_ID = re.compile(r"[0-9a-f]{32}")

STATIC = Path(os.environ.get("VISION_STATIC_DIR") or Path(__file__).resolve().parent.parent / "static")
SCREEN = {"/": ("index.html", "text/html; charset=utf-8"), "/app.css": ("app.css", "text/css; charset=utf-8"),
          "/app.js": ("app.js", "text/javascript; charset=utf-8")}

# the office's one flow.v1 publisher, mounted by the compose; without it nothing is published and reading is the same
sys.path.append("/opt/dgo")
try:
    import flowpub
except ImportError:
    flowpub = None


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ── the engine ──────────────────────────────────────────────────────────────────────────────────
class Engine:
    """The document engine over HTTP. One connection a request: a reading may take minutes."""

    def __init__(self, base: str = ENGINE):
        self.base = urlsplit(base)

    def ask(self, method: str, path: str, body=None, kind: str = "", timeout: float = ENGINE_TIMEOUT):
        """(status, content type, body). OSError when it does not answer."""
        c = http.client.HTTPConnection(self.base.hostname, self.base.port or 80, timeout=timeout)
        try:
            head = {"Content-Type": kind} if kind else {}
            if isinstance(body, list):          # sent piece by piece, so a big file is never copied to be wrapped
                head["Content-Length"] = str(sum(map(len, body)))
            c.request(method, path, body=body, headers=head)
            r = c.getresponse()
            return r.status, r.getheader("Content-Type") or "application/octet-stream", r.read()
        except http.client.HTTPException as e:
            raise OSError(f"the answer broke off ({type(e).__name__})") from None
        finally:
            c.close()

    def up(self) -> bool:
        try:
            return self.ask("GET", "/readyz", timeout=5)[0] == 200
        except OSError:
            return False


class Room:
    """How many bytes of files are in memory. A file that would pass the limit is refused before it is read in."""

    def __init__(self):
        self._lock, self.held = threading.Lock(), 0

    def take(self, size: int) -> None:
        with self._lock:
            if self.held + size > MAX_HELD:
                raise Refused(429, "other files are being taken in; ask again in a moment")
            self.held += size

    def give(self, size: int) -> None:
        with self._lock:
            self.held -= size


def multipart(data, kind: str, ext: str) -> tuple[list, str]:
    """The file as a form. Its name is not the caller's: a name says who a document is about."""
    mark = uuid.uuid4().hex
    head = (f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="document.{ext}"\r\n'
            f"Content-Type: {kind}\r\n\r\n").encode()
    return [head, data, f"\r\n--{mark}--\r\n".encode()], f"multipart/form-data; boundary={mark}"


def form_file(body: bytes, kind: str) -> tuple[memoryview, str]:
    """(bytes, file name) of the part named `file`; the bytes are a view into the body, not a copy."""
    m = re.search(r'boundary="?([^";]+)"?', kind)
    if not m:
        raise Refused(400, "the form has no boundary")
    mark = b"--" + m.group(1).encode("latin-1", "replace")
    at = body.find(mark)
    while at >= 0:
        start, end = at + len(mark), body.find(b"\r\n" + mark, at + len(mark))
        gap = body.find(b"\r\n\r\n", start, start + 8192)
        if gap < 0 or end < 0:
            break
        head = body[start:gap]
        if re.search(rb'[; ]name="file"', head):
            name = re.search(rb'filename="([^"]*)"', head)
            return memoryview(body)[gap + 4:max(end, gap + 4)], name.group(1).decode("utf-8", "replace") if name else ""
        at = end + 2
    raise Refused(400, "the form has no `file`")


def sniff(data, name: str) -> str:
    """The file's extension: from its first bytes, and from its name only when they do not say."""
    first = bytes(data[:1024])
    for magic, ext in ((b"%PDF", "pdf"), (b"\x89PNG\r\n\x1a\n", "png"), (b"\xff\xd8\xff", "jpg")):
        if first.startswith(magic):
            return ext
    if b"%PDF" in first and name.lower().endswith(".pdf"):
        return "pdf"
    raise Refused(415, "a PDF, a PNG or a JPEG is read; this is none of them")


def text_of(doc: dict) -> str:
    ocr = doc.get("ocr_json") or {}
    whole = ocr.get("fullTextAnnotation")
    if isinstance(whole, dict) and isinstance(whole.get("text"), str) and whole["text"].strip():
        return whole["text"].strip()
    words = ocr.get("textAnnotations") or []
    return str(words[0].get("description") or "").strip() if words else ""


# ── the readings ────────────────────────────────────────────────────────────────────────────────
class Reader:
    def __init__(self, engine):
        self.engine = engine
        self._lock = threading.Lock()
        self.jobs: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self.room, self.working = Room(), 0

    def open(self, data, name: str, engine: str, again: bool, let_go=lambda: None) -> dict:
        """`let_go` is called once the file is no longer held — by this call only when it answers with a job."""
        if not len(data):
            raise Refused(400, "the file is empty")
        if engine and engine not in ENGINES:
            raise Refused(400, f"engine is one of: {', '.join(ENGINES)}")
        ext = sniff(data, name)
        job = {"id": "vi_" + uuid.uuid4().hex[:12], "status": "reading", "kind": "pdf" if ext == "pdf" else "picture",
               "bytes": len(data), "at": time.time(), "ms": None, "words": None, "characters": None, "engine": None,
               "file_id": None, "error": None, "text": None, "_t0": time.monotonic(), "_done": threading.Event()}
        with self._lock:
            self._sweep()
            # a stopped reading makes room for the next, but the engine still works on it: not without end
            if self._active() >= MAX_ACTIVE or self.working >= 2 * MAX_ACTIVE:
                raise Refused(429, f"{MAX_ACTIVE} documents are being read already")
            self.jobs[job["id"]] = job
            self.working += 1

        def work():
            try:
                self._read(job, data, ext, engine, again)
            finally:
                with self._lock:
                    self.working -= 1
                let_go()
        threading.Thread(target=work, daemon=True).start()
        return job

    def _active(self) -> int:
        return sum(j["status"] == "reading" for j in self.jobs.values())

    def _sweep(self) -> None:
        """What was read an hour ago keeps its line and loses its text; so does all but the last twenty."""
        held = [j for j in self.jobs.values() if j["text"] is not None]
        for j in held[:max(0, len(held) - KEEP_TEXTS)] + [j for j in held if time.time() - j["at"] > KEEP_SECONDS]:
            j["text"], j["file_id"] = None, None
        for i in [i for i, j in self.jobs.items() if j["status"] != "reading"][:max(0, len(self.jobs) - 50)]:
            del self.jobs[i]

    def _read(self, job: dict, data, ext: str, engine: str, again: bool) -> None:
        bar = self._bar_open(job)
        ask = {k: v for k, v in (("ocr_engine", engine), ("cache", "false" if again else "")) if v}
        body, kind = multipart(data, KINDS[ext], ext)
        path = "/documentOcr" + ("?" + urlencode(ask) if ask else "")
        end, status, error, got = time.monotonic() + ENGINE_TIMEOUT, "failed", None, {}
        try:
            while True:
                code, _, answer = self.engine.ask("POST", path, body, kind)
                if code != 429 or time.monotonic() > end:
                    break
                time.sleep(WAIT_BUSY)               # the engine is full; it says so at once and does not queue
                if job["status"] != "reading":      # stopped while it waited: the engine is not asked for nothing
                    break
            doc = json.loads(answer) if code == 200 else {}
            if code == 200 and not (isinstance(doc, dict) and isinstance(doc.get("ocr_json"), dict)):
                error = "engine refused the file"   # it says so with a 200 and an `error`, which is not for a log
            elif code == 200:
                text = text_of(doc)
                got = {"text": text, "words": doc.get("ocr_n_words") or len(text.split()), "characters": len(text),
                       "engine": doc.get("ocr_engine"), "file_id": doc.get("file_hash")}
                status = "done"
            else:
                error = "busy" if code == 429 else f"engine {code}"
        except TimeoutError:
            error = "timeout"
        except (OSError, ValueError) as e:
            error = "engine does not answer" if isinstance(e, OSError) else "engine answer is not JSON"
            LOG.warning("%s failed: %s", job["id"], type(e).__name__)
        with self._lock:
            if job["status"] == "reading":          # not cancelled meanwhile
                job.update(got, status=status, error=error)
            job["ms"] = round((time.monotonic() - job["_t0"]) * 1000)
        self._bar_close(job, bar)
        job["_done"].set()

    def get(self, job_id: str) -> dict:
        with self._lock:
            self._sweep()
            job = self.jobs.get(job_id)
            if not job:
                raise Refused(404, f"{job_id or 'no id'}: no such reading")
            return self.shown(job, text=True)

    def cancel(self, job_id: str) -> None:
        with self._lock:
            job = self.jobs.get(job_id)
            if not job or job["status"] != "reading":
                raise Refused(404, f"{job_id or 'no id'}: not being read now")
            job["status"] = "cancelled"

    @staticmethod
    def shown(job: dict, text: bool = False) -> dict:
        out = {k: v for k, v in job.items() if k[0] != "_" and (text or k not in ("text", "file_id"))}
        if job["status"] == "reading":
            out["ms"] = round((time.monotonic() - job["_t0"]) * 1000)
        return out

    def lately(self) -> list:
        with self._lock:
            self._sweep()
            return [self.shown(j) for j in reversed(self.jobs.values())]

    def active(self) -> int:
        with self._lock:
            self._sweep()
            return self._active()

    # ── the flow: every reading is one bar on `dgo:flow:vision` ──
    def _bar_open(self, job: dict):
        if flowpub is None:
            return None
        try:
            title = "קריאת " + ("מסמך" if job["kind"] == "pdf" else "תמונה")
            data = {"job": job["id"], "kind": job["kind"], "bytes": job["bytes"]}
            sid, t0, _ = flowpub.span_start("vision", "read", title, data)
            return title, data, sid, t0
        except Exception:  # noqa: BLE001 - the flow is a window on the work, never in its way
            LOG.warning("the flow bar was not opened", exc_info=True)
            return None

    def _bar_close(self, job: dict, bar) -> None:
        if not bar:
            return
        title, data, sid, t0 = bar
        try:
            flowpub.span_end("vision", "read", title, sid, t0, job["status"] == "failed",
                             data | {k: job[k] for k in ("status", "words", "engine", "error")})
        except Exception:  # noqa: BLE001
            LOG.warning("the flow bar was not closed", exc_info=True)


# ── HTTP ────────────────────────────────────────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "vision"
    timeout = 120
    reader: Reader

    def log_message(self, fmt, *args):
        path = getattr(self, "path", "")    # a line that is no request has none
        if path != "/healthz":              # the path alone: a query may carry a file's name
            LOG.info("%s %s %s", self.address_string(), self.command, path.partition("?")[0])

    def send(self, status: int, kind: str, body: bytes, **headers) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in ({"Cache_Control": "no-store"} | headers).items():
            self.send_header(k.replace("_", "-"), v)
        if status >= 400:                   # the body may be unread: this connection is not used again
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def answer(self, status: int, doc: dict, **headers) -> None:
        self.send(status, "application/json; charset=utf-8", json.dumps(doc, ensure_ascii=False).encode(), **headers)

    holding = 0

    def held_no_more(self) -> None:
        self.holding, size = 0, self.holding
        self.reader.room.give(size)

    def handle_one(self, method: str) -> None:
        try:
            self.route(method)
        finally:
            self.held_no_more()

    def route(self, method: str) -> None:
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        try:
            if url.path in PASSED:
                return self.passed(method, url)
            route = getattr(self, f"{method}_{url.path[1:]}".lower(), None) if re.fullmatch(r"/[a-z]+", url.path) else None
            if route:
                return route(q)
            if method == "GET" and url.path in SCREEN:
                return self.screen(*SCREEN[url.path])
            raise Refused(404, f"no such route: {method} {url.path}")
        except Refused as r:
            self.held_no_more()
            self.answer(r.status, {"detail": str(r)}, **({"Retry_After": "5"} if r.status == 429 else {}))

    def do_GET(self):  # noqa: N802
        self.handle_one("GET")

    def do_POST(self):  # noqa: N802
        self.handle_one("POST")

    def drain(self, size: int) -> None:
        """A caller still sending hears the refusal only after it has sent: read what it sends and keep none of it."""
        left = min(size, 8 * MAX_BYTES)
        while left > 0 and (got := self.rfile.read(min(left, 1 << 20))):
            left -= len(got)

    def body(self, most: int = 0) -> bytes:
        most = most or MAX_BYTES + 65536
        if self.headers.get("Transfer-Encoding"):
            raise Refused(411, "send the body with a Content-Length")
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise Refused(400, "Content-Length is not a number") from None
        if size < 0:
            raise Refused(400, "Content-Length is not a length")
        if size > most:
            self.drain(size)
            raise Refused(413, f"too large; the most is {most >> 10} KB")
        try:
            self.reader.room.take(size)
        except Refused:
            self.drain(size)
            raise
        self.holding += size
        data = self.rfile.read(size)
        if len(data) != size:
            raise Refused(400, "the body broke off")
        return data

    def get_healthz(self, q) -> None:
        self.reader.active()                # asked twice a minute, so what is an hour old goes with nobody looking
        self.answer(200, {"ok": True})

    def get_health(self, q) -> None:
        self.answer(200, {"engine": "up" if self.reader.engine.up() else "down", "reading": self.reader.active(),
                          "most_reading": MAX_ACTIVE, "engines": list(ENGINES), "kinds": sorted(KINDS),
                          "max_bytes": MAX_BYTES, "flow": flowpub.stats() if flowpub else None})

    def get_jobs(self, q) -> None:
        self.answer(200, {"jobs": self.reader.lately()})

    def get_job(self, q) -> None:
        self.answer(200, self.reader.get(q.get("id", "")))

    def post_cancel(self, q) -> None:
        self.body(65536)
        self.reader.cancel(q.get("id", ""))
        self.answer(200, {"id": q["id"], "status": "cancelled"})

    def post_read(self, q) -> None:
        data, name = self.body(), q.get("name", "")
        if (self.headers.get("Content-Type") or "").startswith("multipart/"):
            data, name = form_file(data, self.headers["Content-Type"])
        if len(data) > MAX_BYTES:
            raise Refused(413, f"too large; the most is {MAX_BYTES >> 20} MB")
        size = self.holding
        job = self.reader.open(data, name, q.get("engine", ""), q.get("again") == "1", lambda: self.reader.room.give(size))
        self.holding = 0                    # the reading holds it now
        if q.get("wait") != "1":
            return self.answer(202, self.reader.shown(job))
        job["_done"].wait(ENGINE_TIMEOUT + 30)
        self.answer(200 if job["status"] == "done" else 502, self.reader.shown(job, text=True))

    def post_find(self, q) -> None:
        """The simplest of the engine's questions. A richer one is /documentJsonQuery, in the engine's own words."""
        try:
            doc = json.loads(self.body(65536))
            file_id, after = doc["file_id"], doc["after"]
        except (ValueError, KeyError, TypeError):
            raise Refused(400, 'the body is {"file_id": …, "after": "a label"}') from None
        labels = [after] if isinstance(after, str) else after
        if not isinstance(file_id, str) or not FILE_ID.fullmatch(file_id):
            raise Refused(400, "file_id is the one /job gives")
        if not isinstance(labels, list) or not labels or not all(isinstance(a, str) and a.strip() for a in labels):
            raise Refused(400, "after is a label, or a list of them")
        ask = {"file_id": file_id, "ocr_json_query": {
            "action": "find after", "action_value": [a.strip()[:200] for a in labels[:10]],
            "value_validations": [{"validation_type": "length_greater_than", "validation_value": 0}],
            "is_rtl": any("\u0590" <= ch <= "\u05ff" for ch in "".join(labels))}}
        status, _, body = self.engine("POST", "/documentJsonQuery", json.dumps(ask).encode(), "application/json")
        try:
            got = json.loads(body)
        except ValueError:
            raise Refused(502, "the engine's answer is not JSON") from None
        if status != 200:
            raise Refused(404 if status == 404 else 429 if status == 429 else 502, f"the engine refused ({status})")
        # The engine says «nothing there» as a 200 with an error inside it, and that error carries the whole document.
        found = got.get("result") if isinstance(got, dict) else None
        failed = found.get("error") if isinstance(found, dict) else None
        if failed and failed.get("type") != "NoMatchFound":
            raise Refused(502, f"the engine could not answer ({failed.get('type')})")
        value = None if failed or not isinstance(found, dict) else found.get("result")
        # Its last resort is whatever follows the label in the raw text; a lone comma there is not a value.
        if isinstance(value, str) and not any(ch.isalnum() for ch in value):
            value = None
        self.answer(200, {"after": labels, "value": value})

    def engine(self, method: str, path: str, body=None, kind: str = ""):
        try:
            return self.reader.engine.ask(method, path, body, kind)
        except OSError as e:
            raise Refused(504 if isinstance(e, TimeoutError) else 503, "the document engine does not answer") from None

    def passed(self, method: str, url) -> None:
        if method not in PASSED[url.path]:
            raise Refused(405, f"{url.path} takes {' or '.join(PASSED[url.path])}")
        body = self.body() if method == "POST" else None
        status, kind, answer = self.engine(method, url.path + ("?" + quote(url.query, safe="=&%+,.-_~:/") if url.query else ""),
                                           body, self.headers.get("Content-Type") or "")
        self.send(status, kind, answer)

    def screen(self, name: str, kind: str) -> None:
        try:
            body = (STATIC / name).read_bytes()
        except OSError:
            return self.answer(404, {"detail": "this image carries no screen"})
        self.send(200, kind, body, Cache_Control="no-cache")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], OSError):      # a caller who hung up is no error
            LOG.exception("a request from %s failed", client_address[0])


def serve(engine, port: int, host: str = "0.0.0.0") -> Server:
    return Server((host, port), type("VisionHandler", (Handler,), {"reader": Reader(engine)}))


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(message)s")
    LOG.info("«ראייה» listens on %d, the engine is %s", PORT, ENGINE)
    serve(Engine(), PORT).serve_forever()


if __name__ == "__main__":
    main()
