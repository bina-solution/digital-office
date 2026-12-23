#!/usr/bin/env python3
"""server — the Updates app's door for the other apps (DGO-3844 step 3): the facts and the ONE choice, over HTTP.

    GET  /api/updates          the facts the host's `dgo updates check` last wrote (data/updates/facts.json: what
                               runs here, the newest release, what it changes app by app, when it was read, an
                               error in words) and the choice recorded — azaria-group's card «עדכונים» reads this
                               instead of GitHub's API, so the public repository has ONE reader
    POST /api/updates/choice   {version, choice: all|chosen|later, apps, by} → the choice, recorded as `dgo updates
                               choose` records it (updates.choose_on on those facts); 409 with the reason when follow
                               would never read it
    GET  /healthz              200 while it serves

No git in here, and no network: the container has neither (a stock python image, this folder mounted read-only,
data/updates the app's own data home). The host's check is the one reader of the public repository, run by follow's
cycle; this door serves its answer and records the choice beside it. Reachable on the office network only — no route.
"""
from __future__ import annotations

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import updates  # noqa: E402  (DGO_UPDATES_DATA names /data in the container)

PORT = int(os.environ.get("UPDATES_PORT") or 8971)
MAX_BODY = 16 * 1024
# the names this door answers /api/ under: its service name on the office network (azaria-group's card asks
# http://updates:8971). A page that renamed another host to this door's address (DNS rebinding, through the office's
# browser) sends its own name, and is refused before anything is read or decided
HOSTS = {h.strip().lower() for h in (os.environ.get("UPDATES_HOSTS") or "updates,updates:8971").split(",") if h.strip()}


def facts() -> dict:
    try:
        doc = json.loads((updates.DATA / "facts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


class Door(BaseHTTPRequestHandler):
    server_version = "dgo-updates"
    timeout = 15          # a client that stops sending (a short body, an idle connection) frees its thread

    def misnamed(self) -> bool:
        if (self.headers.get("Host") or "").strip().lower() in HOSTS:
            return False
        self.answer(421, {"error": "this door answers under its service name on the office network only"})
        return True

    def answer(self, code: int, doc: dict) -> None:
        body = json.dumps(doc, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 (the stdlib's name)
        if self.path == "/healthz":
            return self.answer(200, {"ok": True})
        if self.misnamed():
            return None
        if self.path.split("?")[0] == "/api/updates":
            return self.answer(200, {"facts": facts(), "choice": updates.read_choice()})
        return self.answer(404, {"error": "no such door here"})

    def do_POST(self):  # noqa: N802
        if self.misnamed():
            return None
        if self.path != "/api/updates/choice":
            return self.answer(404, {"error": "no such door here"})
        # JSON only, said so: a page in a browser on this network (browser42) can then send it only after a preflight,
        # and this door answers no OPTIONS — a form or a text/plain POST from a page never reaches the decision
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self.answer(415, {"error": "the choice is sent as application/json"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n <= 0 or n > MAX_BODY:
            return self.answer(400, {"error": "the choice is sent as a JSON object of at most 16 KB"})
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self.answer(400, {"error": "the choice is not JSON"})
        if not isinstance(body, dict):
            return self.answer(400, {"error": "the choice is sent as an object"})
        try:
            rec = updates.choose_on(facts(), str(body.get("version") or ""), str(body.get("choice") or ""),
                                    body.get("apps") or [], str(body.get("by") or ""))
        except ValueError as e:
            return self.answer(409, {"error": str(e)})
        except OSError as e:
            return self.answer(500, {"error": f"the choice could not be written ({e.strerror or e})"})
        except Exception:  # noqa: BLE001 — said, never a dropped connection the card would read as «did not answer»
            return self.answer(500, {"error": "the choice could not be decided here: nothing recorded"})
        return self.answer(200, {"choice": rec})

    def log_message(self, fmt, *args):  # one line per request on stderr, no client address (the office network's)
        # a connection that timed out or sent no request line has no command or path yet: «-», never a traceback
        sys.stderr.write("%s %s\n" % (getattr(self, "command", None) or "-",
                                      (getattr(self, "path", None) or "-").split("?")[0]))


def own_data(here: str = os.path.dirname(os.path.abspath(__file__))) -> bool:
    """The data folder docker made for this container (missing at the first `up`) is root's, and the host's check —
    run as the checkout's user — could then never write its facts there. It is given to the checkout's owner (the
    owner of this folder, mounted at /app), once: a folder that is not root's is left as it is. → given or not."""
    try:
        app, data = os.stat(here), os.stat(updates.DATA)
        if os.geteuid() != 0 or data.st_uid != 0 or app.st_uid == 0:
            return False
        os.chown(updates.DATA, app.st_uid, app.st_gid)
    except OSError:      # a host that maps owners its own way (a Mac's file sharing): left as it is
        return False
    return True


def main() -> int:
    own_data()
    ThreadingHTTPServer(("0.0.0.0", PORT), Door).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
