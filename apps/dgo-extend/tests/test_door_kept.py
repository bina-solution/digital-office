#!/usr/bin/env python3
"""test_door_kept — a connection across the link takes another request (DGO-2989), and nothing it guards got looser.

Each request used to cross on a connection of its own: a trip to the other office before it was asked, and a big answer
begun at ten packets a trip. Held here, over real sockets, with an app that answers in every shape an app here does:
  * a second GET on the same connection is answered, and is REWRITTEN like the first: what the peer claims about who is
    asking is removed from both, and the app gets each on a connection of its own;
  * where an answer ends is read or not guessed: a length, chunks in any cut, no body at all; an answer whose end is the
    app's closing, a short one, one longer than it said, one that says two things, all end the connection;
  * a request with a body, one that says it closes, and one no edge passed on, are answered and closed as before;
  * after a request's own body nothing more is given to the app, whatever form it says its length in (DGO-4407), and what
    comes with a websocket's request waits until the app agreed to one;
  * a client that leaves ends the app's work; a door that is stopped serves an open connection nothing more;
  * on the asking side a request sent into silence gives its connection up, with the ones that only wait beside it, and
    leaves alone what is under way: an upload, a stream, a websocket.

Run: python3 apps/dgo-extend/tests/test_door_kept.py
"""
from __future__ import annotations

import importlib.util
import os
import socket
import sys
import threading
import time
import types
from pathlib import Path

os.environ["DGO_DOOR_KEEP_IDLE"] = "3"
APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
spec = importlib.util.spec_from_file_location("dgo_door_kept_mod", APP / "link-proxy.py")
door = importlib.util.module_from_spec(spec)
spec.loader.exec_module(door)
door.log = lambda *_: None
door.access_record = lambda rec: RECORDS.append(rec)

RECORDS: list[dict] = []
FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class App:
    """An app that answers `/name` with ANSWERS[name], in pieces, and closes; every head it was sent is kept."""

    def __init__(self, answers: dict):
        self.answers, self.heads, self.bodies, self.left = answers, [], [], threading.Event()
        self.srv = socket.create_server(("127.0.0.1", 0))
        self.port = self.srv.getsockname()[1]
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            c, _ = self.srv.accept()
            threading.Thread(target=self.one, args=(c,), daemon=True).start()

    def one(self, c):
        got = b""
        while b"\r\n\r\n" not in got:
            got += c.recv(65536)
        head, _, body = got.partition(b"\r\n\r\n")
        self.heads.append(head)
        name = head.split(b" ")[1].decode().strip("/")
        if name == "body":
            while len(body) < 5:
                body += c.recv(100)
            c.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n" + body)
        elif name == "all":                        # an app that goes on reading, whatever it was told of the connection
            c.settimeout(0.4)
            try:
                while more := c.recv(65536):
                    body += more
            except socket.timeout:
                pass
            self.bodies.append(body)
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n" if b"websocket" in head
                      else b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
            if b"websocket" in head:
                c.sendall(c.recv(100))
        elif name == "wait":
            if c.recv(1) == b"":
                self.left.set()
        elif name == "ws":
            c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
            c.sendall(b"echo " + c.recv(100))
        else:
            for part in self.answers[name]:
                if isinstance(part, float):
                    time.sleep(part)
                else:
                    c.sendall(part)
        c.close()


def bytewise(raw: bytes) -> list[bytes]:
    return [raw[i:i + 1] for i in range(len(raw))]


CHUNKED = (b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n4;x=1\r\nWiki\r\nA\r\n0\r\n\r\n12345\r\n0\r\nX-T: 1\r\n\r\n")
APPS = App({
    "plain": [b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nConnection: close\r\nSet-Cookie: a=b\r\n\r\nhello"],
    "old": [b"HTTP/1.0 200 OK\r\nContent-Length: 3\r\n\r\nold"],
    "chunked": [CHUNKED],
    "slow": bytewise(CHUNKED),
    "empty": [b"HTTP/1.1 304 Not Modified\r\nContent-Length: 77\r\nETag: x\r\n\r\n"],
    "none": [b"HTTP/1.1 204 No Content\r\n\r\n"],
    "open": [b"HTTP/1.0 200 OK\r\n\r\nto the", b" end"],
    "short": [b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nhello"],
    "long": [b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\nhelloHTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\nevil"],
    "two": [b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Length: 4\r\n\r\nhello"],
    "both": [b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"],
    "badchunk": [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\nzz\r\nhello\r\n0\r\n\r\n"],
    "cutchunk": [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n9\r\n0\r\n\r\n"],
    "early": [b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"],
    "stream": [b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n3\r\none\r\n", 1.0, b"3\r\ntwo\r\n0\r\n\r\n"],
    "head": [b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\n\r\n"],
    "events": [b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\nTransfer-Encoding: chunked\r\n\r\n6\r\ndata: \r\n",
               30.0],
})


def serve(**more):
    d = door.Door({"kind": "catalog", "office": "vps1", "app": "x", "bind": "127.0.0.1", "port": port(),
                   "target": f"127.0.0.1:{APPS.port}", "direction": "serve", **more})
    d.fixed = ("127.0.0.1", APPS.port, "owner")
    d.start()
    assert d.ready.wait(5), d.refused
    return d


EDGE = "X-Forwarded-Host: x.hp\r\nX-Dgo-Keeps: 1\r\n"


def ask(path: str, method="GET", more: str = "", body: bytes = b"", edge: str = EDGE) -> bytes:
    return (f"{method} /{path} HTTP/1.1\r\nHost: x.hp\r\n{edge}X-authentik-username: mallory\r\nX_Dgo_Office: exw\r\n"
            f"X-Dgo-Identity: v1 forged\r\n{more}\r\n").encode() + body


def read(s, until: bytes, wait=4.0) -> bytes:
    """What arrives until `until` closes it, or the connection does."""
    got = b""
    s.settimeout(wait)
    while not (until and got.endswith(until)):
        try:
            data = s.recv(65536)
        except socket.timeout:
            return got + b"<silence>"
        except OSError:
            data = b""
        if not data:
            return got + b"<closed>"
        got += data
    return got


def again(s, edge: str = EDGE) -> bool:
    """Does this connection take another request?"""
    try:
        s.sendall(ask("plain", edge=edge))
        return read(s, b"hello").endswith(b"\r\n\r\nhello")
    except OSError:
        return False


def talk(d, path, until, **kw):
    s = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
    s.sendall(ask(path, **kw))
    return s, read(s, until)


def main() -> int:
    d = serve()

    s, got = talk(d, "plain", b"hello")
    check(got.endswith(b"\r\n\r\nhello") and b"Set-Cookie: a=b" in got and b"onnection" not in got,
          "an answer with a length arrives whole, and no longer says it closes")
    check(again(s) and again(s), "…and its connection takes a second request, and a third")
    heads = APPS.heads[-3:]
    check(all(b"mallory" not in h and b"exw" not in h and b"forged" not in h for h in heads),
          "what the peer claims about who asks is removed from each of them")
    check(all(h.count(b"X-Authentik-Username: owner") == 1 and h.count(b"X-Dgo-Office: vps1") == 1
              and h.count(b"Connection: close") == 1 for h in heads),
          "…and the door's own word is on each, with one connection to the app per request")
    time.sleep(0.1)
    check([(r["status"], r["path"]) for r in RECORDS[-3:]] == [(200, "/plain")] * 3, "each is a record of its own")

    for path, method, until, what in (
            ("old", "GET", b"old", "an HTTP/1.0 answer with a length"), ("chunked", "GET", b"X-T: 1\r\n\r\n", "chunks"),
            ("slow", "GET", b"X-T: 1\r\n\r\n", "chunks that come a byte at a time"),
            ("empty", "GET", b"\r\n\r\n", "a 304 that names a length"), ("none", "GET", b"\r\n\r\n", "a 204"),
            ("head", "HEAD", b"\r\n\r\n", "a HEAD, which has no body")):
        s, got = talk(d, path, until, method=method)
        check(got.startswith(b"HTTP/1.1 ") and got.endswith(until) and again(s), f"{what}: whole, and another follows")

    for path, want, what in (
            ("open", b"to the end<closed>", "an answer that ends when the app closes"),
            ("short", b"\r\n\r\nhello<closed>", "one that ended before its length"),
            ("long", b"\r\n\r\nhello<closed>", "one that sent more than it said: the rest is nobody's answer"),
            ("two", b"\r\n\r\nhello<closed>", "one that says two lengths"),
            ("both", b"0\r\n\r\n<closed>", "one that says a length and chunks"),
            ("badchunk", b"zz\r\nhello\r\n0\r\n\r\n<closed>", "chunks that do not read as chunks"),
            ("cutchunk", b"9\r\n0\r\n\r\n<closed>", "chunks cut short, at bytes that look like an end"),
            ("early", b"\r\n\r\nok<closed>", "one that says something before it answers")):
        _, got = talk(d, path, b"")
        check(got.endswith(want), f"{what}: as it came, and the connection ends with it" + ("" if got.endswith(want) else f" {got!r}"))

    for kw, what in (({"method": "POST", "more": "Content-Length: 5\r\n", "body": b"bytes"}, "a POST"),
                     ({"more": "Content-Length: 5\r\n", "body": b"bytes"}, "a GET with a body"),
                     ({"more": "Content_Length: 5\r\n", "body": b"bytes"}, "…in the spelling a WSGI app reads as one")):
        _, got = talk(d, "body", b"", **kw)
        check(got.endswith(b"\r\n\r\nbytes<closed>"), f"{what}: its body reaches the app, and the connection ends")
    _, got = talk(d, "plain", b"", more="Connection: close\r\n")
    check(got.endswith(b"hello<closed>"), "a client that says it closes is closed")
    for edge, what in (("", "…and so is one no edge stands before: it may read until the closing"),
                       ("X-Forwarded-Host: x.hp\r\n", "…and an office that does not say it can keep one"),
                       ("X-Dgo-Keeps: 1\r\n", "…and one that says it and is no edge")):
        _, got = talk(d, "plain", b"", edge=edge)
        check(got.endswith(b"hello<closed>") and b"\r\nConnection: close\r\n" in got, what)
    check(not any(b"eeps" in h for h in APPS.heads), "…and what it says is between the two offices, not for the app")

    second = ask("plain")
    chunks = b"5\r\nbytes\r\n0\r\n\r\n"
    for method, more, body, what in (("POST", "Content-Length: 0\r\n", b"", "an empty body"),
                                     ("POST", "Content-Length: 5\r\n", b"bytes", "a body with a length"),
                                     ("POST", "Transfer-Encoding: chunked\r\n", chunks, "a body in chunks"),
                                     ("DELETE", "", b"", "no word of a body"), ("GET", "Connection: close\r\n", b"", "a closing")):
        n = len(APPS.heads)
        s, got = talk(d, "all", b"ok", method=method, more=more, body=body + second)
        check(APPS.bodies[-1] == body and len(APPS.heads) == n + 1 and got.endswith(b"ok"),
              f"a request with {what}: what was sent after it never reaches the app")
        s = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
        s.sendall(ask("all", method, more, b""))
        for part in bytewise(body) + [second]:
            s.sendall(part)
        check(read(s, b"ok").endswith(b"ok") and APPS.bodies[-1] == body, "…nor when it comes later, in pieces")
    time.sleep(0.2)
    check([(x["status"], x["method"]) for x in RECORDS[-4:]] == [(200, "DELETE")] * 2 + [(200, "GET")] * 2,
          "…and each is recorded with the answer it got")
    n = len(APPS.heads)
    for more, body, what in (("Content-Length: 5\r\nContent-Length: 0\r\n", b"bytes", "two lengths"),
                             ("Content-Length: 5\r\nTransfer-Encoding: chunked\r\n", b"bytes", "a length and chunks"),
                             ("Content-Length : 5\r\n", b"bytes", "a length strangely written"),
                             ("Transfer-Encoding: chunked\r\n", b"zz\r\n", "chunks that are none")):
        _, got = talk(d, "all", b"", method="POST", more=more, body=body + second)
        check(got.startswith(b"HTTP/1.1 400") and len(APPS.heads) == n, f"a request with {what} is refused, and the app is not asked")
    s = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
    s.sendall(ask("all", "POST", "Transfer-Encoding: chunked\r\n", b"5\r\nbytes\r\n"))
    time.sleep(0.1)
    s.sendall(b"0\n\n" + second)
    read(s, b"")
    check(len(APPS.heads) == n + 1 and all(b"mallory" not in x for x in APPS.bodies), "…and one whose chunks end strangely ends there")
    _, got = talk(d, "all", b"ok", method="POST", more="Content-Length: 5\r\nA.B: 1\r\nX-Amz-Decoded-Content-Length: 9\r\n", body=b"bytes")
    check(got.endswith(b"ok") and APPS.bodies[-1] == b"bytes", "a header with an odd name, or one that ends like a length, is no reason to refuse")
    s = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
    s.sendall(ask("all", more="Upgrade: websocket\r\nConnection: Upgrade\r\n", body=b"early"))
    check(read(s, b"early").endswith(b"\r\n\r\nearly") and APPS.bodies[-1] == b"",
          "what comes with a websocket's request is given to the app once it agreed to one")

    n = len(APPS.heads)
    s = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
    s.sendall(ask("plain") + ask("old"))
    got = read(s, b"\r\n\r\nold")
    check(got.count(b"HTTP/1.1 200") == 2 and len(APPS.heads) == n + 2 and b"mallory" not in APPS.heads[-1],
          "two requests sent at once are two requests, each rewritten")

    s, got = talk(d, "stream", b"one\r\n", )
    t = time.monotonic()
    check(got.endswith(b"one\r\n") and read(s, b"0\r\n\r\n").endswith(b"two\r\n0\r\n\r\n") and time.monotonic() - t > 0.5,
          "a stream's first words are given as they come, not at its end")

    s = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
    s.sendall(ask("wait"))
    time.sleep(0.2)
    s.close()
    check(APPS.left.wait(3), "a client that leaves while the app works ends the app's connection")

    s, _ = talk(d, "plain", b"hello")
    s.sendall(ask("ws", more="Upgrade: websocket\r\nConnection: Upgrade\r\n"))
    check(b" 101 " in read(s, b"\r\n\r\n"), "a websocket opens on a connection that was answered before")
    s.sendall(b"frame")
    check(read(s, b"frame") == b"echo frame", "…and carries both ways")

    s, _ = talk(d, "plain", b"hello")
    t = time.monotonic()
    check(read(s, b"", 6) == b"<closed>" and 2 < time.monotonic() - t < 5, "a quiet connection is closed after its time")

    door.KEEP_MAX = 1
    streams = [talk(d, "events", b"data: \r\n")[0] for _ in range(3)]
    s, _ = talk(d, "plain", b"hello")
    n = len(APPS.heads)
    s2 = socket.create_connection(("127.0.0.1", d.rule["port"]), 5)
    s2.sendall(ask("plain") + ask("old"))
    got = read(s2, b"")
    check(got.endswith(b"hello<closed>") and b"\r\nConnection: close\r\n" in got and again(s),
          "past the limit a connection closes with its answer, as all did; an open event stream is not counted")
    check(len(APPS.heads) == n + 2, "…and what its client sent after the first request never reaches the app")
    for x in streams:
        x.close()
    door.KEEP_MAX = 48

    s, _ = talk(d, "plain", b"hello")
    n = len(APPS.heads)
    d.stop()
    check(not again(s) and len(APPS.heads) == n, "a door that was stopped serves an open connection nothing more")
    check(not d._open or time.sleep(0.5) or not d._open, "…and holds none")

    # ── the asking side ──
    d = serve()
    edge = "X-Forwarded-Host: x.hp\r\n"                     # what an edge writes: `dgo-link` adds the rest
    f = door.Forwarder({"office": "hp", "app": "x", "bind": "127.0.0.1", "port": port(), "direction": "use",
                        "target": f"127.0.0.1:{d.rule['port']}"})
    f.start()
    assert f.ready.wait(5), f.refused
    s, got = talk(f, "plain", b"hello", edge=edge)
    quiet, _ = talk(f, "plain", b"hello", edge=edge)
    check(got.endswith(b"hello") and again(s, edge), "through both offices' ends a connection takes another request")
    waits = socket.create_connection(("127.0.0.1", f.rule["port"]), 5)
    waits.sendall(ask("wait", edge=edge))
    time.sleep(2.2)                                         # an answer this old is a connection that waits
    live = list(f._live)
    check(len(live) == 3 and not any(c.gone() for c in live), "an office that answers is not counted silent")
    socket_of, silent = live[0].ends[0], {"retransmits": 0, "heard": 0}

    class Told:
        """The kernel's own answer, with a silence written into it."""

        def __init__(self, real):
            self.real = real

        def getsockopt(self, *a):
            info = bytearray(self.real.getsockopt(*a))
            info[2] = silent["retransmits"]
            info[56:60] = silent["heard"].to_bytes(4, sys.byteorder)
            return bytes(info)

        def shutdown(self, how):
            self.real.shutdown(how)

    live[0].ends = (Told(socket_of), live[0].ends[1])
    s.sendall(ask("wait", edge=edge))
    time.sleep(0.3)
    silent.update(retransmits=6, heard=100)
    check(live[0].again and not live[0].gone(), "bytes acknowledged since the request began: under way, the kernel's")
    silent.update(heard=60_000)
    live[0].stream = True
    check(not live[0].gone(), "…and a websocket's or a stream's are too")
    live[0].stream = False
    check(live[0].gone() and not live[2].again, "a request nobody acknowledged a byte of was sent into silence")
    check(read(s, b"", 4) == b"<closed>", "…and its connection is given up")
    check(read(quiet, b"", 1) == b"<closed>", "…with the ones that only waited for a next request")
    check(read(waits, b"", 1) == b"<silence>", "…and not one that waits for its answer")
    for path, more, what in (("events", "", "an event stream"), ("ws", "Upgrade: websocket\r\nConnection: Upgrade\r\n", "a websocket")):
        time.sleep(0.3)
        n = len(f._live)
        x, _ = talk(f, path, b"\r\n\r\n" if path == "ws" else b"data: \r\n", more=more, edge=edge)
        f._live[-1].answered -= 60
        check(len(f._live) == n + 1 and f._live[-1].stream and not f._live[-1].waits(), f"{what} is not one that waits")
        x.close()
    x, _ = talk(f, "plain", b"hello", edge=edge)
    f._live[-1].answered -= 60
    check(f._live[-1].waits(), "…an answered connection is")
    f._live[-1].got = 2 << 20
    check(not f._live[-1].waits(), "…unless its answer was long: that may be a download")
    x.close()

    class NoThread(threading.Thread):
        def start(self):
            raise RuntimeError("can't start new thread")

    time.sleep(0.3)
    lone = door.Forwarder({**f.rule, "target": f"127.0.0.1:{APPS.port}"})      # straight to the app: only it is out of threads
    a, b = socket.socketpair()
    door.threading = types.SimpleNamespace(Thread=NoThread)
    try:
        lone._serve(a)
    except RuntimeError:
        pass
    finally:
        door.threading = threading
    check(not lone._live and read(b, b"", 1) == b"<closed>", "a machine out of threads leaves no connection behind")
    time.sleep(0.3)
    check(len(f._live) == 1, "a connection that ended is not kept: the one that waits is left")
    waits.close()

    for path, body in (("body", b"GET / HTTP/1.1\r\n\r\n"), ("plain", b"")):
        name = "Content-Length: %d\r\n" % len(body) if body else ""
        got = door._Carried(a, b, f._halt, True).passed(ask(path, "POST" if body else "GET", name, body, edge), True)
        check(got.count(b"X-Dgo-Keeps") == (0 if body else 1), "a request with a body is sent on as it is" if body else
              "…and one that is only a head says its office can keep the connection")
    c = door._Carried(a, b, f._halt, True)
    c.passed(ask("body", "POST", "Expect: 100-continue\r\nContent-Length: 18\r\n", b"", edge), True)
    c.passed(b"HTTP/1.1 100 Continue\r\n\r\n", False)
    check(c.passed(b"GET / HTTP/1.1\r\n\r\n", True) == b"GET / HTTP/1.1\r\n\r\n", "…a body that looks like a request included")
    c = door._Carried(a, b, f._halt, True)
    whole = ask("ws", more="Upgrade: websocket\r\nConnection: Upgrade\r\n", edge=edge)
    got = c.passed(whole[:40], True) + c.passed(whole[40:], True)
    check(c.stream and not c.only and got.replace(b"\r\nX-Dgo-Keeps: 1", b"") == whole, "a websocket whose head comes in two pieces is one")
    c = door._Carried(a, b, f._halt, True)
    c.passed(ask("js/websocket.js", edge=edge), True)
    c.passed(b"HTTP/1.1 200 OK\r\nContent-Length: 17\r\n\r\ntext/event-stream", False)
    check(not c.stream, "a file about websockets, or about event streams, is not one")

    s, _ = talk(f, "plain", b"hello", edge=edge)            # answered just now
    quiet, _ = talk(f, "plain", b"hello", edge=edge)
    f._live[-1].answered -= 60
    n = len(APPS.heads)
    check(f._live[-1].waits() and f._live[-2].answered, "two connections are answered, one of them a while ago")
    f.stop()
    check(read(quiet, b"", 1) == b"<closed>", "a rule that was changed closes the connections that wait")
    check(not again(s, edge) and len(APPS.heads) == n, "…and asks its old office nothing more on any other")
    d.stop()
    print(f"\n{len(FAIL)} failed")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
