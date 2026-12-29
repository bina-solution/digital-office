#!/usr/bin/env python3
"""server.py — the screen of «CI/CD» (DGO-3855; the owner's msg 6380): what CI this DGO has, what runs, what each run
cost, and how much of that time was spent on nothing.

It reads ONE file and decides nothing. The engine (ci.py) measures on the host — it needs the checkout's git for the
trees and the git app for GitHub's history — and writes everything the screen draws into data/ci/report.json after
each pull (`./dgo ci pull`, `./dgo ci report`). This container has no git, no checkout and no token: data/ci is
mounted read-only, and the page is static/index.html.

  GET /             the page (static/index.html)
  GET /api/report   {"ok": true, "op": "report", "data": <report.json> | null, "said": "<why null>"}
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
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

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
NO_REPORT = "עוד לא נמדדה היסטוריה בלשכה הזו — ./dgo ci pull קורא אותה מ-GitHub דרך יישום git, וכותב את מה שהמסך מציג"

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
        if path in ("/", "/index.html"):
            return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        return self._json(404, {"ok": False, "op": "", "error": "אין כאן דף כזה"})


def main() -> int:
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Screen)
    print(f"ci: the screen on :{PORT}, reading {DATA / 'report.json'}", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
