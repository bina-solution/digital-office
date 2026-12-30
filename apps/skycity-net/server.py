"""server — the network of Sky City (skycity-net.v1): the street everybody shares (DGO-4702).

Its callers are DGOs, each with its organisation's key, and never a person's browser: a person sees the city in «סקיי סיטי», the app
of his own DGO, which asks here (apps/skycity/street_net.py).

    GET    /v1/city       who stands on the street: [{id, plot, he, en, up, apps, door}] — for everyone
    POST   /v1/accounts   {id, he, en?} → {id, key}: an account; the key is said this once
    GET    /v1/house      my account: its number, whether it was opened, whether it is published           ┐
    PUT    /v1/house      {he?, en?, apps?: [{he, en?, icon?}], door?}: publish it; again, a beat           │ Authorization: Bearer <key>
    DELETE /v1/house      off the street; the account and the number stay                                   │
    DELETE /v1/accounts   the account and all that is known of it, gone                                     ┘
    GET    /healthz

    /api/accounts…        whoever runs the network, from inside the container only (cli.py: `./dgo skycity-net …`)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from net import Net, Wrong

PORT = int(os.environ.get("SKYCITY_NET_PORT", "8962"))
FILE = Path(os.environ.get("SKYCITY_NET_STORE", "/data/net.json"))
BODY = 64 * 1024
JOINS = 5                                                  # new accounts an hour from one address
LOOPBACK = ("127.0.0.1", "::1")
ACT = re.compile(r"/api/accounts/([a-z0-9-]{1,31})/(open|close|remove)")
NET: Net | None = None
CAME: dict[str, list[float]] = {}                          # an address → when it opened accounts, this last hour


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version, timeout = "skycity-net/1", "", "HTTP/1.1", 20

    def _say(self, code: int, d: dict) -> None:
        raw = json.dumps(d, ensure_ascii=False).encode()
        self.send_response(code)
        for k, v in (("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(raw))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                     *([("Connection", "close")] if self.close_connection else [])):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _body(self) -> dict:
        size = self.headers.get("Content-Length") or "0"
        if not size.isdigit() or int(size) > BODY or self.headers.get("Transfer-Encoding"):
            raise Wrong("too much, or no length", 413)
        raw = self.rfile.read(int(size))
        if self.headers.get_content_type() != "application/json":
            raise Wrong("this is not JSON", 415)
        try:
            d = json.loads(raw)
        except (ValueError, RecursionError):
            d = None
        if not isinstance(d, dict):
            raise Wrong("this is not a JSON object")
        return d

    def _often(self) -> None:
        """One address opens a few accounts an hour. Behind the edge it is the last one named: the edge writes that itself."""
        who, now = (self.headers.get("X-Forwarded-For") or self.client_address[0]).split(",")[-1].strip()[:64], time.monotonic()
        for k in [k for k, at in list(CAME.items()) if now - at[-1] > 3600]:
            CAME.pop(k, None)
        at = [t for t in CAME.get(who, []) if now - t < 3600]
        if len(at) >= JOINS:
            raise Wrong("this address opened enough accounts for now", 429)
        CAME[who] = [*at, now]

    def _route(self) -> None:
        path, does = urlsplit(self.path).path.rstrip("/"), "GET" if self.command == "HEAD" else self.command
        if does == "GET" and path == "/healthz":
            return self._say(200, {"ok": True, "houses": len(NET.city())})
        if does == "GET" and path == "/v1/city":
            return self._say(200, {"ok": True, "schema": "skycity-net.v1", "houses": NET.city()})
        if path == "/v1/accounts" and does == "POST":
            d = self._body()
            self._often()
            return self._say(201, {"ok": True, **NET.join(d)})
        if path in ("/v1/house", "/v1/accounts"):
            d = self._body() if does == "PUT" else {}      # read before anything is refused: a refusal over a body nobody read may not arrive
            me = NET.who(self.headers.get("Authorization"))
            if path == "/v1/house" and does in ("GET", "PUT", "DELETE"):
                return self._say(200, {"ok": True, **(NET.publish(me, d) if does == "PUT" else NET.mine(me) if does == "GET" else NET.hide(me))})
            if path == "/v1/accounts" and does == "DELETE":
                NET.leave(me)
                return self._say(200, {"ok": True})
            raise Wrong("no such act", 405)
        if path.startswith("/api/") and self.client_address[0] in LOOPBACK:
            if path == "/api/accounts" and does == "GET":
                return self._say(200, {"ok": True, "accounts": NET.all()})
            m = ACT.fullmatch(path)
            if m and does == "POST":
                d = self._body()
                if m[2] == "open" and not (d.get("plot") is None or type(d["plot"]) is int):
                    raise Wrong("`plot` is a number")
                got = {"open": lambda i: NET.open(i, d.get("plot")), "close": NET.close, "remove": lambda i: NET.leave(i) or {"id": i}}[m[2]](m[1])
                return self._say(200, {"ok": True, **got})
        raise Wrong("there is nothing here", 404)

    def _safe(self) -> None:
        if self.headers.get("Transfer-Encoding") or (self.headers.get("Content-Length") or "0") != "0":
            self.close_connection = True                   # it came with a body: whether it was read or not, nothing of it is taken for the next request
        try:
            self._route()
        except Wrong as e:
            self._say(e.code, {"ok": False, "detail": str(e)})
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            self.close_connection = True
        except Exception:                                  # noqa: BLE001 — one request's failure, said in the log and not to the caller
            traceback.print_exc()
            self.close_connection = True
            self._say(500, {"ok": False, "detail": "it did not work, and the log says why"})

    do_GET = do_HEAD = do_POST = do_PUT = do_DELETE = _safe

    def log_message(self, *_):
        pass


def main() -> None:
    global NET
    NET = Net(FILE)
    print(f"skycity-net on :{PORT}: {len(NET.of)} accounts, {len(NET.city())} houses", flush=True)
    s = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    s.daemon_threads = True
    s.serve_forever()


if __name__ == "__main__":
    sys.exit(main())
