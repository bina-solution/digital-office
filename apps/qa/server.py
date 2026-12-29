#!/usr/bin/env python3
"""server.py — the screen of «אבטחת איכות» (DGO-4197): every check of this DGO, its last result, and a button to run it.

    GET  /              the page (static/)
    GET  /api/state     what the engine measured (report.json), each check with its LAST result, and the run going on now
    GET  /shots/<tile>/<phone|desktop>[.base].jpg   a screen as it was last shot, and the picture it is held to
    POST /api/run       {"what": "<app or check>"} | {"which": "changed" | "screens" | "all"} — asked of the runner beside it
    POST /api/accept    {"what": "<check>", "at": "<when it was shot>"} — a person says a changed screen is right: from now on it is what the next is held to
    POST /api/stop      the run ends after the check it is on
    POST /api/auto      {"each": bool, "night": bool} — what this DGO runs by itself
    GET  /healthz

It decides nothing and runs nothing: qa.py measures and runs, in a container of its own that nobody can reach (`qa wait`);
this one, which people reach, has no docker, no checkout and no secret. They meet in data/qa. A POST needs the header
X-Qa, which a page of another site cannot send. The standard library only.
"""
from __future__ import annotations

import calendar
import gzip
import hashlib
import json
import os
import pathlib
import re
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qa  # noqa: E402  (its read/write alone: QA_DATA names /data in the container)

DATA = qa.DATA
PORT = int(os.environ.get("QA_PORT") or "8966")
ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?$")
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".json": "application/json"}
NAME = re.compile(r"[\w][\w./-]{0,160}")
SHOT = re.compile(r"/shots/((?:\w[\w.-]{0,80}|-)/(?:phone|desktop)(?:\.base)?\.jpg)")


def frame_ancestors() -> str:
    """'self' and every console named in the environment, as origins (a path or a slash after one is dropped)."""
    out = ["'self'"]
    for raw in (os.environ.get("QA_FRAME_ANCESTORS", "") + " " + os.environ.get("QA_CONSOLE_URL", "")).replace(",", " ").split():
        p = urllib.parse.urlsplit(raw)
        o = f"{p.scheme}://{p.netloc}"
        if ORIGIN.match(o) and o not in out:
            out.append(o)
    return "frame-ancestors " + " ".join(out)


FRESH_S = 120


def age(path) -> float:
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return float("inf")


def state() -> dict:
    """The engine's report with the results that came after it laid over: a run is seen as it goes."""
    doc = qa.read(DATA / "report.json", {})
    results, shots = qa.read(DATA / "results.json", {}), qa.read(DATA / "screens.json", {})
    total = {"ok": 0, "bad": 0, "none": 0, "new": 0, "due": 0, "moved": 0}
    for app in doc.get("apps") or []:
        for c in app["checks"]:
            r = results.get(c["id"])
            if r and r.get("at") and r["at"] != c.get("at"):
                c.update(v=r["v"], s=r["s"], at=r["at"], said=r["said"], h=r["h"], due=False, old=False)
            total[c["v"]] += 1
            total["due"] += bool(c.get("due"))
            if c["id"] in shots and "tile" in c:
                one = shots[c["id"]]
                c["shot"] = {**{k: one.get(k) for k in ("at", "phone", "desktop")}, "when": one.get("when") or {},
                             "raw": bool(one.get("raw")) and c["v"] == "bad" and "raw value" in c["said"]}
                c["moved"] = c["v"] == "ok" and any((one.get("over") or {}).values())
                total["moved"] += c["moved"]
    running = qa.read(DATA / "run.json", {}) or None
    if not running and age(DATA / "report.json") > FRESH_S and not (DATA / "ask" / "measure.json").exists():
        qa.write(DATA / "ask" / "measure.json", {"measure": True})      # somebody looks: the runner counts again
    asked = len([f for f in (DATA / "ask").glob("*.json") if f.name != "measure.json"])
    auto = qa.read(DATA / "auto.json", {})
    return {**doc, "total": total, "run": running, "asked": asked,
            "last": max((r.get("at") or "" for r in results.values()), default=""),
            "auto": {k: bool(auto.get(k)) for k in ("each", "night")}}


def accept(what: str, at: str | None) -> bool:
    """The pictures of a screen, as the person saw them (`at`), become what the next ones are held to, and a raw value
    that is printed on it belongs there."""
    with qa.shots_held():
        return said_right(what, at)


def said_right(what: str, at: str | None) -> bool:
    shots = qa.read(DATA / "screens.json", {})
    one = shots.get(what)
    if not isinstance(one, dict) or not at or one.get("at") != at or not SHOT.fullmatch(f"/shots/{one.get('tile')}/phone.jpg"):
        return False
    drawn = calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%SZ"))
    files = [DATA / "screens" / one["tile"] / f"{x}.jpg" for x in ("phone", "desktop")]
    if any(f.is_file() and f.stat().st_mtime > drawn + 2 for f in files):
        return False                               # a run that was cut off left a newer picture, and nobody saw it
    for name in ("phone", "desktop"):
        if qa.as_seen(one["tile"], name):
            one[name] = 0
    one.update(fine=one.get("raw") or "", over={}, fp=one.get("of"))      # the picture it is held to, and the code that drew it
    qa.write(DATA / "screens.json", shots)
    return True


class Door(BaseHTTPRequestHandler):
    server_version = "dgo-qa"
    timeout = 20

    def log_message(self, fmt: str, *args) -> None:
        if not getattr(self, "path", "").startswith(("/healthz", "/api/state")):
            sys.stderr.write(f"qa: {fmt % args}\n")

    def send(self, code: int, body: bytes, kind: str, keep: bool = False) -> None:
        tag = f'"{hashlib.sha1(body).hexdigest()[:20]}"'
        if code == 200 and self.headers.get("If-None-Match") == tag:
            code, body = 304, b""
        zipped = len(body) > 2048 and not kind.startswith("image/jp") and "gzip" in (self.headers.get("Accept-Encoding") or "")
        body = gzip.compress(body, 5) if zipped else body
        self.send_response(code)
        self.send_header("Content-Type", kind if kind.startswith("image/jp") else f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("ETag", tag)
        self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", FRAME_ANCESTORS)
        if zipped:
            self.send_header("Content-Encoding", "gzip")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer(self, code: int, op: str, **more) -> None:
        self.send(code, json.dumps({"ok": code < 400, "op": op, **more}, ensure_ascii=False).encode("utf-8"), "application/json")

    def do_GET(self) -> None:                                     # noqa: N802 (the stdlib's name)
        path = urllib.parse.unquote(self.path.split("?", 1)[0])
        if path == "/healthz":
            return self.answer(200, "healthz", data={"report": (DATA / "report.json").exists()})
        if path == "/api/state":
            return self.answer(200, "state", data=state())
        shot = SHOT.fullmatch(path)
        if shot:
            file = DATA / "screens" / shot[1]
            return self.send(200, file.read_bytes(), "image/jpeg") if file.is_file() else self.answer(404, "", error="המסך הזה עוד לא צולם")
        name = "index.html" if path in ("/", "/apps", "/screens") or path.startswith(("/app/", "/check/", "/screen/")) else path.lstrip("/")
        file = (HERE / "static" / name).resolve()
        if (HERE / "static").resolve() not in file.parents or not file.is_file():
            return self.answer(404, "", error="אין כאן דף כזה")
        return self.send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))

    do_HEAD = do_GET

    def do_POST(self) -> None:                                    # noqa: N802
        size = int(self.headers.get("Content-Length") or 0)
        if not self.headers.get("X-Qa") or not 0 <= size <= 4096:
            return self.answer(403, "", error="הבקשה לא באה מהמסך של היישום")
        try:
            q = json.loads(self.rfile.read(size) or b"{}")
            assert isinstance(q, dict)
        except (ValueError, AssertionError):
            return self.answer(400, "", error="הבקשה לא נקראה")
        if self.path == "/api/stop":
            qa.write(DATA / "stop", {"at": qa.now()})
            for f in (DATA / "ask").glob("*.json"):
                f.unlink(missing_ok=True)
            return self.answer(200, "stop")
        if self.path == "/api/auto":
            auto = qa.read(DATA / "auto.json", {})
            auto.update({k: q[k] for k in ("each", "night") if isinstance(q.get(k), bool)})
            qa.write(DATA / "auto.json", auto)
            return self.answer(200, "auto", data={k: bool(auto.get(k)) for k in ("each", "night")})
        if self.path == "/api/accept":
            return (self.answer(200, "accept") if accept(str(q.get("what") or ""), q.get("at")) else
                    self.answer(409, "accept", error="המסך צולם שוב מאז. כדאי להסתכל על הצילום החדש"))
        if self.path == "/api/run":
            what, which = str(q.get("what") or ""), str(q.get("which") or "")
            if bool(what) == bool(which) or (what and not NAME.fullmatch(what)) or which not in ("", "changed", "screens", "all"):
                return self.answer(400, "run", error="לא נאמר מה לבדוק")
            if len(list((DATA / "ask").glob("*.json"))) >= 20:
                return self.answer(429, "run", error="כבר מחכות יותר מדי בדיקות")
            qa.write(DATA / "ask" / f"{time.time_ns()}.json", {"what": what, "which": which, "name": what or which})
            return self.answer(202, "run")
        return self.answer(404, "", error="אין כאן דבר כזה")


FRAME_ANCESTORS = frame_ancestors()


if __name__ == "__main__":
    os.umask(0)                                    # the runner and the CLI write the same folder as other users
    print(f"qa: the screen on :{PORT}, reading {DATA}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Door).serve_forever()
