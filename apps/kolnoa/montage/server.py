"""«קולנוע»'s screen and API — one stdlib server beside OpenMontage upstream (which it never imports).

  /healthz          {"ok":true} once ffmpeg, node and upstream's composer are all in the image
  /api/state        the studio: upstream ref, the store, the pipelines, every engine (free and paid, with its state)
  /api/renders      the finished videos, measured (om.py renders)
  /renders/<file>   a video or GIF, with Range (a phone's player seeks with it)
  /posters/<film>.webp          a frame of a film (floor.py)
  /.well-known/world.json       its floor in Sky City, and the studio's things to build with there (floor.py)
  anything else     the screen (static/index.html), which reads its own route from the URL; /film/<film> is one film
"""
import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path

sys.path.insert(0, "/opt/dgo")
import floor  # noqa: E402
import om  # noqa: E402

PORT = int(os.environ.get("KOLNOA_PORT", "8770"))
PAGE = Path("/opt/dgo/static/index.html")
TYPES = {".mp4": "video/mp4", ".gif": "image/gif", ".webm": "video/webm", ".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


def ready() -> bool:
    return bool(om.shutil.which("ffmpeg") and om.shutil.which("node")) and (om.UP / "remotion-composer" / "node_modules").is_dir()


class H(http.server.BaseHTTPRequestHandler):
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, f: Path):
        size = f.stat().st_size
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("range", ""))
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else end
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
            if start > end:
                self.send_response(416)
                self.send_header("content-range", f"bytes */{size}")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("content-range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("content-type", TYPES.get(f.suffix, "application/octet-stream"))
        self.send_header("accept-ranges", "bytes")
        self.send_header("content-length", str(end - start + 1))
        self.end_headers()
        with f.open("rb") as fh:
            fh.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = fh.read(min(1 << 16, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/healthz":
                return self.send_json({"ok": ready()}, 200 if ready() else 503)
            if path == "/api/state":
                return self.send_json({**om.status(), "pipelines": om.pipelines()})
            if path == "/api/renders":
                return self.send_json(om.renders())
            if path.startswith("/renders/"):
                name = urllib.parse.unquote(path[len("/renders/"):])   # the screen sends encodeURIComponent names
                f = (om.RENDERS / name).resolve()
                if "/" in name or not f.is_file() or f.parent != om.RENDERS.resolve():
                    return self.send_json({"ok": False, "error": "no such render"}, 404)
                return self.send_file(f)
            if path.startswith("/posters/"):
                name = urllib.parse.unquote(path[len("/posters/"):])
                try:
                    f = floor.poster(name.removesuffix(".webp")) if name.endswith(".webp") else None
                except (OSError, subprocess.SubprocessError):
                    f = None
                return self.send_file(f) if f else self.send_json({"ok": False, "error": "no such film"}, 404)
            if path == floor.WELL_KNOWN:
                return self.send_json(floor.world())
            # the screen's mount: /a/kolnoa framed by the console (its X-Forwarded-Prefix), / on its own host —
            # its links and its route are read against it (document.baseURI), as examplex's are
            prefix = self.headers.get("X-Forwarded-Prefix") or ""
            prefix = prefix if re.fullmatch(r"/a/[\w.-]{1,80}", prefix) else ""
            body = PAGE.read_bytes().replace(b"<head>", f'<head><base href="{prefix}/">'.encode(), 1)
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *a):
        pass


class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


if __name__ == "__main__":
    # A fresh store is an empty folder (the mount hides the image's /work): make the places upstream's links point
    # at (projects, pipeline, output, library) and ours, so neither a render nor a link meets a missing folder
    for d in ("projects", "pipeline", "output", "library", "renders", "captures"):
        try:
            (om.WORK / d).mkdir(parents=True, exist_ok=True)
        except OSError as e:
            print(f"[kolnoa] the store is not writable ({om.WORK}/{d}: {e}) — renders will fail", flush=True)
    threading.Thread(target=lambda: (floor.posters(), om.renders()), daemon=True).start()      # what takes time is made before somebody asks for it
    print(f"kolnoa's studio on :{PORT}", flush=True)
    S(("0.0.0.0", PORT), H).serve_forever()
