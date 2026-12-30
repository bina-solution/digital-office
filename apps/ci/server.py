#!/usr/bin/env python3
"""server.py — the screen of «CI/CD» (DGO-3855; the owner's msg 6380): what CI this DGO has, what runs, what each run
cost, and how much of that time was spent on nothing.

It decides nothing. The history is ONE file, data/ci/report.json, which the engine (ci.py) writes after each pull; the
pull runs here, every CI_PULL_S (feed.py), so the screen is as fresh on whatever computer of the herd the app is on.
What runs NOW is asked of GitHub when somebody looks. This container holds no key (the git app does) and is given the
checkout's .git read-only, never its files. The page is static/index.html.

  GET /             the page (static/index.html)
  GET /api/report   {"ok": true, "op": "report", "data": <report.json> | null, "said": "<why null>"}
  GET /api/now      {"ok": true, "op": "now", "data": {"at", "runs": […], "ended": […]} | null, "said": "<why null>",
                     "pull": {"at", "ok", "said"}}
  GET /healthz      {"ok": true, "op": "healthz", "data": {"report": <is there one>, "measured_at": …}}

Framed by a console (routing[].module.embed): this office's proxies it under its own origin ('self'), and the hub's —
the console the owner opens, vps1's for the HP — frames it on `ci.<office>.console.<domain>`, ANOTHER origin, which
'self' alone refuses (ERR_BLOCKED_BY_RESPONSE, 20.12). So the consoles are named, as the app standard says
(build-your-first-app.md): CI_FRAME_ANCESTORS (this office's console) and CI_CONSOLE_URL (the hub's), each reduced
to its origin and kept only when it is one. The standard library only.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ci
import feed

HERE = pathlib.Path(__file__).resolve().parent
DATA = pathlib.Path(os.environ.get("CI_DATA") or "/data")
PORT = int(os.environ.get("CI_PORT") or "8969")
ORIGIN = re.compile(r"^https?://[A-Za-z0-9.-]+(:\d+)?$")


def frame_ancestors() -> str:
    """'self' and every console named in the environment, as origins (a path or a slash after one is dropped)."""
    out = ["'self'"]
    for raw in (os.environ.get("CI_FRAME_ANCESTORS", "") + " " + os.environ.get("CI_CONSOLE_URL", "")).replace(",", " ").split():
        p = urllib.parse.urlsplit(raw)
        o = f"{p.scheme}://{p.netloc}"
        if ORIGIN.match(o) and o not in out:
            out.append(o)
    return "frame-ancestors " + " ".join(out)


FRAME_ANCESTORS = frame_ancestors()
PAGE = HERE / "static" / "index.html"
FEED = feed.Feed(ci, ci.REPO)
NO_REPORT = "עוד לא נמדדה היסטוריה בלשכה הזו. היישום קורא אותה מ-GitHub דרך יישום git בעצמו, והקריאה הראשונה לוקחת כמה דקות (ביד: ./dgo ci pull)"

# G10: the sentences above are Hebrew; a console in another codepage would die printing one of them
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def read_report() -> tuple[dict | None, str]:
    """The report and, when there is none to give, the sentence that says why."""
    path = DATA / "report.json"
    try:
        rep = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, NO_REPORT
    except (OSError, ValueError) as e:                            # written atomically by the engine: this is not a race
        print(f"ci: {path} could not be read: {e}", file=sys.stderr)
        return None, "הדוח של היישום לא נקרא — ./dgo ci report כותב אותו מחדש"
    if not isinstance(rep, dict):
        print(f"ci: {path} holds a {type(rep).__name__}, not the engine's object", file=sys.stderr)
        return None, "הדוח של היישום לא נקרא — ./dgo ci report כותב אותו מחדש"
    return rep, ""


class Screen(BaseHTTPRequestHandler):
    server_version = "dgo-ci"

    def log_message(self, fmt: str, *args) -> None:              # the healthcheck every 30 s is not news
        # a request line the stdlib refused has no .path yet: it is logged, never a traceback in place of its 400
        if not getattr(self, "path", "").startswith("/healthz"):
            sys.stderr.write(f"ci: {self.address_string()} {fmt % args}\n")

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", FRAME_ANCESTORS)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:                                     # noqa: N802 (the stdlib's name)
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            rep, _ = read_report()
            return self._json(200, {"ok": True, "op": "healthz",
                                    "data": {"report": rep is not None, "measured_at": (rep or {}).get("measured_at")}})
        if path == "/api/report":
            rep, said = read_report()
            return self._json(200, {"ok": True, "op": "report", "data": rep, "said": said})
        if path == "/api/now":
            now, said = FEED.now()
            return self._json(200, {"ok": True, "op": "now", "data": now, "said": said, "pull": FEED.last})
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        return self._json(404, {"ok": False, "op": "", "error": "אין כאן דף כזה"})


def as_the_office() -> None:
    """Be the user whose folder data/ci is, not root: `./dgo ci pull` on the host writes the same files, and git reads a
    .git of its own user. A folder the engine made as root stays root's: there is nobody else to be."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    at, home = DATA.stat(), ci.REPO.parent
    if at.st_uid == 0:
        return
    os.chown(home, at.st_uid, at.st_gid)
    os.setgroups([])
    os.setgid(at.st_gid)
    os.setuid(at.st_uid)


def main() -> int:
    as_the_office()
    feed.store()
    if os.environ.get("CI_PULL", "1") != "0":
        threading.Thread(target=FEED.loop, name="pull", daemon=True).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Screen)
    print(f"ci: the screen on :{PORT}, reading {DATA / 'report.json'}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
