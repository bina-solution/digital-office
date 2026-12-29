#!/usr/bin/env python3
"""test_door_unread — «no app is given under that name» is said only from a table that was just read (DGO-4513).

The phone's Azaria answered 404 for a moment, ten times in four days: each time the link's container had started, the
first request read the table and every other one of the page was told No from an empty one. Held here, over real sockets:
  * the requests of one page, all at once on a door that knows nothing yet: one read, and every one reaches the app;
  * a name given since the table was read, after a quiet night: found; a name that is given is served without waiting;
  * a table that cannot be read: 503 «door-starting», never 404, and the reads do not pile up; then it is read, and works;
  * a name that is not given is still 404, from a fresh table, with no read of its own.

Run: python3 apps/dgo-extend/tests/test_door_unread.py
"""
from __future__ import annotations

import importlib.util
import os
import socket
import sys
import threading
import time
from pathlib import Path

os.environ["DGO_DOOR_ROUTES_RETRY"] = "0.5"
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
spec = importlib.util.spec_from_file_location("dgo_door_unread_mod", APP / "link-proxy.py")
door = importlib.util.module_from_spec(spec)
spec.loader.exec_module(door)
door.log = lambda *_: None
RECORDS: list[dict] = []
door.access_record = lambda rec: RECORDS.append(rec)
FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def app() -> int:
    srv = socket.create_server(("127.0.0.1", 0), backlog=64)

    def one(c):
        with c:
            c.recv(65536)
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nhi")

    def run():
        while True:
            c, _ = srv.accept()
            threading.Thread(target=one, args=(c,), daemon=True).start()

    threading.Thread(target=run, daemon=True).start()
    return srv.getsockname()[1]


APP_PORT = app()


def doc(*names):
    return {"office": "vps1", "apps": [{"app": n, "alias": n, "service": "127.0.0.1", "port": APP_PORT,
                                       "host": f"{n}.localhost"} for n in names]}


class Table:
    """What the office gives, as the door reads it: `now` (None = it cannot be read), slow, and counted."""

    def __init__(self, now, slow=0.4):
        self.now, self.slow, self.reads = now, slow, 0

    def __call__(self):
        self.reads += 1
        time.sleep(self.slow)
        return self.now or {}


def a_door(table):
    d = door.Door({"kind": "door", "app": "door", "office": "phone", "bind": "127.0.0.1", "port": port()})
    d._fetch = table
    d.start()
    assert d.ready.wait(5) and not d.refused, d.refused
    return d


def ask(d, name):
    t = time.monotonic()
    with socket.create_connection(("127.0.0.1", d.rule["port"]), timeout=20) as s:
        s.sendall(f"GET / HTTP/1.1\r\nHost: {name}\r\nConnection: close\r\n\r\n".encode())
        got = b""
        while b := s.recv(65536):
            got += b
    said = next((ln.split(b":", 1)[1].strip().decode() for ln in got.split(b"\r\n") if ln.lower().startswith(b"x-dgo-door:")), "")
    return int(got.split(b" ", 2)[1]), said, time.monotonic() - t


def together(d, name, n):
    out = []
    ts = [threading.Thread(target=lambda: out.append(ask(d, name))) for _ in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


t = Table(doc("bina"))
got = together(a_door(t), "bina.localhost", 12)
check([g[0] for g in got] == [200] * 12, f"a page's requests on a door that knows nothing yet all reach the app: {sorted(g[:2] for g in got)}")
check(t.reads == 1, f"…and one read served them all: {t.reads}")

t = Table(doc("bina"))
d = a_door(t)
ask(d, "bina.localhost")
d._at -= 6 * 3600
t.now = doc("bina", "mail")
got = ask(d, "mail.localhost")
check(got[:2] == (200, ""), f"a name given during a quiet night is found by the first request for it: {got[:2]}")
d._at -= 6 * 3600
got = ask(d, "bina.localhost")
check(got[0] == 200 and got[2] < 0.3, f"a name the table holds is served without waiting for the read: {got[0]} in {got[2]:.2f} s")

t = Table(None, slow=0.2)
d = a_door(t)
got = together(d, "bina.localhost", 12)
check({g[:2] for g in got} == {(503, "door-starting")}, f"a table that cannot be read is 503, never «not given»: {sorted({g[:2] for g in got})}")
check(t.reads == 1, f"…and twelve requests did not read twelve times: {t.reads}")
check(RECORDS[-1]["status"] == 503 and RECORDS[-1]["said"] == "door-starting", "…and the access record says the same")
t.now = doc("bina")
time.sleep(0.6)
check(ask(d, "bina.localhost")[0] == 200, "…and once it can be read, the next request is served")

reads = t.reads
check([ask(d, "vault.localhost")[:2] for _ in range(3)] == [(404, "no-app")] * 3, "a name that is not given is still 404")
check(t.reads == reads, "…from the table just read, with no read of its own")

print(f"\n{len(FAIL)} failed" if FAIL else "\nall passed")
sys.exit(1 if FAIL else 0)
