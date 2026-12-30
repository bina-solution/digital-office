#!/usr/bin/env python3
"""server — the Updates app's door for the other apps (DGO-3844 step 3): the facts and the ONE choice, over HTTP.

    GET  /api/updates            {facts, choice, offer, settings, lang, page}: what the host's `dgo updates check` last
                                 wrote (facts.json), the choice recorded, what the group is told of it (updates.offer —
                                 Azaria in the group reads this and nothing else, DGO-4559), the settings, the DGO's
                                 language, and the release-request page where this DGO publishes the versions
    POST /api/updates/choice     {version, choice: all|chosen|later, apps, by} → the choice, recorded as `dgo updates
                                 choose` records it (updates.choose_on on those facts); 409 with the reason when follow
                                 would never read it
    POST /api/updates/settings   {auto?, tell?, channel?, by?, adopt?} → the settings; 409 with the reason. `adopt`: an
                                 app hands over the value it kept until now (updates.set_prefs)
    GET  /, /app.js, /app.css, /bina-lang.js   the screen «עדכונים», a tile of the console: the status, what changes,
                                 the history and the settings
    GET  /healthz                200 while it serves

No git in here, and no network: the container has neither (a stock python image, this folder mounted read-only,
data/updates the app's own data home). The host's check is the one reader of the public repository, run by follow's
cycle; this door serves its answer and records the choice beside it. Reachable on the office network only — no route
of its own: people reach the screen through the console's /a/updates/, its sign-in and `people: admins` in front.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import peers  # noqa: E402  (who writes here: DGO-4722)
import updates  # noqa: E402  (DGO_UPDATES_DATA names /data in the container)

PORT = int(os.environ.get("UPDATES_PORT") or 8971)
MAX_BODY = 16 * 1024
# the names this door answers /api/ under: its service name on the office network (azaria-group asks
# http://updates:8971). A page that renamed another host to this door's address (DNS rebinding, through the office's
# browser) sends its own name, and is refused before anything is read or decided
HOSTS = {h.strip().lower() for h in (os.environ.get("UPDATES_HOSTS") or "updates,updates:8971").split(",") if h.strip()}
REGISTRY = pathlib.Path(os.environ.get("UPDATES_REGISTRY") or "/registry")
STATIC = pathlib.Path(__file__).resolve().parent / "static"
PAGES = {"index.html": "text/html; charset=utf-8", "app.js": "application/javascript; charset=utf-8",
         "app.css": "text/css; charset=utf-8", "bina-lang.js": "application/javascript; charset=utf-8"}


def facts() -> dict:
    try:
        doc = json.loads((updates.DATA / "facts.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def registry(name: str) -> dict:
    try:
        doc = json.loads((REGISTRY / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def given_name() -> str:
    """The host this DGO's registry gives the app («updates.<domain>»): a linked DGO's console asks by it (DGO-4559)."""
    for a in registry("office.apps.json").get("apps") or []:
        if isinstance(a, dict) and a.get("app") == "updates":
            return str(a.get("host") or "").strip().lower()
    return ""


def lang() -> str:
    return "en" if str(registry("locale.json").get("active") or "he")[:2] == "en" else "he"


def release_page() -> str:
    """The release-request page of the DGO that publishes the versions (its company app, bs-group), as the shell's
    route; "" where there is none — every client's."""
    for a in registry("office.apps.json").get("apps") or []:
        if isinstance(a, dict) and a.get("app") == "bs-group" and a.get("alias"):
            return f"/#/m/{a['alias']}/release-request"
    return ""


def answer_all() -> dict:
    f, c = facts(), updates.read_choice()
    s = updates.prefs()
    s["channel"] = s["channel"] or f.get("channel") or "stable"
    if s["auto"] is None:       # nobody chose: off — but a DGO with no azaria-group takes a new version by itself
        apps = registry("office.apps.json").get("apps") or []        # (scripts/follow.sh release_gate), and says so
        s["auto"] = bool(apps) and not any(isinstance(a, dict) and a.get("app") == "azaria-group" for a in apps)
    return {"facts": f, "choice": c, "offer": updates.offer(f, c), "settings": s, "lang": lang(),
            "page": release_page() if f.get("follow") != "main" else ""}


class Door(BaseHTTPRequestHandler):
    server_version = "dgo-updates"
    timeout = 15          # a client that stops sending (a short body, an idle connection) frees its thread

    def misnamed(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host in HOSTS or host and host == given_name():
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

    def cross_site(self) -> bool:
        """A request a page of ANOTHER site made (the browser says so: Sec-Fetch-Site) is refused: the screen framed
        hidden in a page browser42 opened, a click on it recording a choice nobody made. The console frames the
        screen from its own origin (or, on the hub, a sibling host of its site), so its requests are never
        «cross-site»; a caller without the header (a server, azaria-group) is not a browser page."""
        if (self.headers.get("Sec-Fetch-Site") or "").strip().lower() != "cross-site":
            return False
        self.answer(403, {"error": "a page of another site cannot open or drive this screen"})
        return True

    def page(self, name: str) -> None:
        """The screen (step 3b): three files from static/, served as written — under the console at /a/updates/,
        the console's own sign-in in front and its `people: admins` enforced there (no route of this app's own).
        Under any Host: the console's proxy sends its own, and the files hold nothing but the screen."""
        try:
            body = (STATIC / name).read_bytes()
        except OSError:
            return self.answer(404, {"error": f"the screen's {name} is missing from this app"})
        self.send_response(200)
        self.send_header("Content-Type", PAGES[name])
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802 (the stdlib's name)
        if self.path == "/healthz":
            return self.answer(200, {"ok": True})
        name = self.path.split("?")[0].lstrip("/") or "index.html"
        if name in PAGES:
            return None if self.cross_site() else self.page(name)
        if self.misnamed():
            return None
        if self.path.split("?")[0] == "/api/updates":
            return self.answer(200, answer_all())
        return self.answer(404, {"error": "no such door here"})

    def do_POST(self):  # noqa: N802
        if self.misnamed() or self.cross_site():
            return None
        if self.path not in ("/api/updates/choice", "/api/updates/settings"):
            return self.answer(404, {"error": "no such door here"})
        peers.note(self.client_address[0], self.path)
        # JSON only, said so: a page in a browser on this network (browser42) can then send it only after a preflight,
        # and this door answers no OPTIONS — a form or a text/plain POST from a page never reaches the decision
        if (self.headers.get("Content-Type") or "").split(";")[0].strip().lower() != "application/json":
            return self.answer(415, {"error": "it is sent as application/json"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if n <= 0 or n > MAX_BODY:
            return self.answer(400, {"error": "it is sent as a JSON object of at most 16 KB"})
        try:
            body = json.loads(self.rfile.read(n).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self.answer(400, {"error": "what was sent is not JSON"})
        if not isinstance(body, dict):
            return self.answer(400, {"error": "it is sent as an object"})
        # who chose: the person the console signed in (its /a/ proxy writes X-authentik-username, the screen's way
        # here), else what the caller says (another app, server to server)
        by = (self.headers.get("X-authentik-username") or "").strip()
        try:          # http.server reads a header as latin-1; the console passes authentik's UTF-8 (a Hebrew name)
            by = by.encode("latin-1").decode("utf-8")
        except UnicodeError:
            pass
        by = by.strip() or str(body.get("by") or "")
        if self.path == "/api/updates/settings":
            try:
                updates.set_prefs({k: v for k, v in body.items() if k not in ("by", "adopt")}, by[:120],
                                  adopt=body.get("adopt") is True)
            except ValueError as e:
                return self.answer(409, {"error": str(e)})
            except OSError as e:
                return self.answer(500, {"error": f"the settings could not be written ({e.strerror or e})"})
            return self.answer(200, {"settings": answer_all()["settings"]})
        try:
            rec = updates.choose_on(facts(), str(body.get("version") or ""), str(body.get("choice") or ""),
                                    body.get("apps") or [], by[:120])
        except ValueError as e:
            return self.answer(409, {"error": str(e)})
        except OSError as e:
            return self.answer(500, {"error": f"the choice could not be written ({e.strerror or e})"})
        except Exception:  # noqa: BLE001 — said, never a dropped connection its reader would take as «did not answer»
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
