"""server — cura-api: Cura's headless side, for agents, automations and the CLI (slicing.v1, DGO-4331).

    GET  /healthz                      it is up
    GET  /readyz                       the engine starts and a printer is set up — or which of them is missing
    GET  /api/printers                 the printers set up in Cura, and which one is active on its screen
    POST /api/slice?name=cube.stl      an STL as the body → its G-code, with the printer's own profile
           &printer=ender3v2             which printer (its name, or a part of it); else the active one
           &set=speed_print=120          one setting for this slice only; may repeat
    GET  /api/jobs                     the last slices, newest first
    GET  /api/jobs/<id>                one of them
    GET  /api/jobs/<id>/gcode          its G-code

Answers are the office's canonical ops: {"ok": true, "op": "…", "data": …} or {"ok": false, "error": "…"}. It is reached
on the office's network only (http://cura-api:8080). Cura's profile is read and never written; a slice's G-code is kept
in /jobs, the newest CURA_KEEP_JOBS of them. Each slice is one bar on the event stream, `dgo:flow:cura`
(slice.started → slice.ended / slice.failed), and `gcode.ready` once its G-code can be fetched — with the job, the
layers, the time and the filament, and no file name: what a person prints is theirs.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import slicer

sys.path.insert(0, os.environ.get("FLOWPUB_DIR") or "/opt/dgo")
try:
    import flowpub                                           # the office's ONE flow.v1 publisher, mounted read-only
except ImportError as e:
    flowpub = None
    print(f"cura-api: no event stream ({e})", file=sys.stderr, flush=True)

PORT = int(os.environ.get("CURA_API_PORT") or 8080)
JOBS = Path(os.environ.get("CURA_JOBS") or "/jobs")
KEEP = max(1, int(os.environ.get("CURA_KEEP_JOBS") or 50))
MAX_BYTES = int(os.environ.get("CURA_MAX_MB") or 256) << 20
JOB = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")
#: one slice at a time: the engine takes every core it is given
ENGINE = threading.Lock()
WAIT_SECONDS = 300


class Said(Exception):
    """An answer that is not a success: its HTTP status and its words."""

    def __init__(self, code: int, text: str):
        super().__init__(text)
        self.code = code


def bar(printer: str, job: str):
    """The slice's bar on the event stream. The stream never stops a slice: with no publisher there is no bar."""
    if flowpub is None:
        return contextlib.nullcontext()
    return flowpub.span("cura", "slice", f"פריסה להדפסה · {printer}", data={"job": job, "printer": printer})


def slice_job(body, length: int, name: str, asked: str, overrides: dict) -> dict:
    printer = slicer.Printer(slicer.pick(asked), overrides)
    job = time.strftime("%Y%m%d-%H%M%S-", time.gmtime()) + secrets.token_hex(2)
    work = JOBS / f".work-{job}"
    work.mkdir(parents=True)
    try:
        model = work / "model.stl"
        left = length
        with model.open("wb") as f:
            while left:
                chunk = body.read(min(left, 1 << 20))
                if not chunk:
                    raise Said(400, "the model stopped arriving before its end")
                f.write(chunk)
                left -= len(chunk)
        if not ENGINE.acquire(timeout=WAIT_SECONDS):
            raise Said(503, "another slice is still running — try again in a few minutes")
        try:
            with bar(printer.row["name"], job):
                got = slicer.slice_model(model, work / "out.gcode", printer)
        finally:
            ENGINE.release()
        model.unlink()
        stem = re.sub(r"\.stl$", "", name, flags=re.I) or "model"
        row = {"job": job, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "model": name,
               "file": f"{stem}.gcode", "gcode": f"/api/jobs/{job}/gcode", **got}
        (work / "job.json").write_text(json.dumps(row, ensure_ascii=False, indent=1), encoding="utf-8")
        work.rename(JOBS / job)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    if flowpub is not None:
        flowpub.emit("cura", "gcode.ready", f"קובץ הדפסה מוכן · {got['printer']}",
                     data={"job": job, **{k: got[k] for k in ("printer", "layers", "print_seconds", "filament_m")}})
    for old in jobs_kept()[KEEP:]:
        shutil.rmtree(old, ignore_errors=True)
    return row


def jobs_kept() -> list[Path]:
    return sorted((p for p in JOBS.glob("*") if JOB.fullmatch(p.name)), key=lambda p: p.name, reverse=True)


def job_dir(job: str) -> Path:
    if not JOB.fullmatch(job) or not (JOBS / job / "job.json").is_file():
        raise Said(404, f"no slice «{job[:40]}» is kept here (the newest {KEEP} are)")
    return JOBS / job


def job_row(d: Path) -> dict:
    return json.loads((d / "job.json").read_text(encoding="utf-8"))


def ready() -> dict:
    r = subprocess.run([str(slicer.ENGINE_DIR / "CuraEngine"), "help"], cwd="/", stdin=subprocess.DEVNULL,
                       env={"LD_LIBRARY_PATH": str(slicer.ENGINE_DIR), "PATH": "/usr/bin:/bin"},
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=20)
    said = r.stdout.decode("utf-8", errors="replace").strip().splitlines()
    if not said or "version" not in said[0]:
        raise Said(503, f"the engine does not start: {(said or ['no output'])[0][:200]}")
    have = slicer.printers()
    if not have:
        raise Said(503, "no printer is set up in Cura yet")
    return {"engine": said[0], "printers": len(have)}


class Door(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 120                                            # a caller that stops sending does not hold a thread

    def log_message(self, fmt, *args):
        if "/healthz" not in self.path:
            sys.stderr.write("cura-api: " + fmt % args + "\n")

    def _send(self, code: int, d: dict) -> None:
        b = json.dumps(d, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        if code >= 400:                                      # its body may be unread: the connection ends here
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(b)

    def _ok(self, op: str, data) -> None:
        self._send(200, {"ok": True, "op": op, "data": data})

    def _route(self, method: str) -> None:
        url = urlsplit(self.path)
        path, q = url.path.rstrip("/"), parse_qs(url.query, keep_blank_values=True)
        try:
            if method == "GET" and path == "/healthz":
                return self._ok("health", {"up": True})
            if method == "GET" and path == "/readyz":
                return self._ok("ready", ready())
            if method == "GET" and path == "/api/printers":
                return self._ok("printers", [{k: p[k] for k in ("id", "name", "definition", "active")}
                                             for p in slicer.printers()])
            if method == "POST" and path == "/api/slice":
                return self._slice(q)
            if method == "GET" and path == "/api/jobs":
                return self._ok("jobs", [job_row(d) for d in jobs_kept() if (d / "job.json").is_file()])
            m = re.fullmatch(r"/api/jobs/([^/]+)(/gcode)?", path)
            if method == "GET" and m:
                d = job_dir(m.group(1))
                return self._gcode(d) if m.group(2) else self._ok("job", job_row(d))
            return self._send(404, {"ok": False, "error": f"no such door: {method} {path[:80] or '/'}"})
        except Said as e:
            return self._send(e.code, {"ok": False, "error": str(e)})
        except slicer.Refused as e:
            return self._send(422, {"ok": False, "error": str(e)})
        except Exception as e:                               # noqa: BLE001 — an answer, never an empty reply
            sys.stderr.write(f"cura-api: {method} {path}: {type(e).__name__}: {e}\n")
            return self._send(500, {"ok": False, "error": f"cura-api failed: {type(e).__name__} (its log says more)"})

    def _slice(self, q: dict) -> None:
        unknown = set(q) - {"name", "printer", "set"}
        if unknown:
            raise Said(400, f"unknown parameter: {', '.join(sorted(unknown))} (name, printer, set)")
        length = self.headers.get("Content-Length") or ""
        if not length.isdigit() or not int(length):
            raise Said(411, "send the STL as the request's body, with its Content-Length")
        if int(length) > MAX_BYTES:
            raise Said(413, f"the model is over {MAX_BYTES >> 20} MB")
        overrides = {}
        for pair in q.get("set", []):
            key, eq, value = pair.partition("=")
            if not eq:
                raise Said(400, f"set={pair[:60]}: write it as set=<setting>=<value>")
            overrides[key.strip()] = value.strip()
        name = Path(q.get("name", ["model.stl"])[-1].replace("\\", "/")).name[:120] or "model.stl"
        self._ok("slice", slice_job(self.rfile, int(length), name, q.get("printer", [""])[-1], overrides))

    def _gcode(self, d: Path) -> None:
        name = job_row(d)["file"]
        with (d / "out.gcode").open("rb") as f:
            self.close_connection = True                     # whatever cuts it: nothing else follows on this connection
            self.send_response(200)
            self.send_header("Content-Type", "text/x-gcode; charset=utf-8")
            self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
            self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name, safe='')}")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                shutil.copyfileobj(f, self.wfile)
            except OSError as e:                             # never an error's words in the middle of a G-code
                sys.stderr.write(f"cura-api: {d.name}: its G-code was cut: {e}\n")

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")


def main() -> None:
    JOBS.mkdir(parents=True, exist_ok=True)
    for left in JOBS.glob(".work-*"):                        # a slice the last stop cut
        shutil.rmtree(left, ignore_errors=True)
    print(f"cura-api: listening on :{PORT}, {len(slicer.printers())} printer(s) in Cura's profile", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Door).serve_forever()


if __name__ == "__main__":
    main()
