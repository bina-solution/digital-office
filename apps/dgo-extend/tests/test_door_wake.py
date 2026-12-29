"""An app the door gives a linked office that does not answer is asked to start here (DGO-3573).

The owner, msg 5440: «פותחים את זה, זה אמור להידלק, להיפתח». A linked office's tile reaches an app through this
office's door, which connects to the app's own compose service; when nothing answers there, the door asks
THIS office's control plane to start it (`_wake_here`) and answers what it said — `app-waking` (503) while it
starts, `app-held` (503) when a hand stopped it here for a while, and `app-down` (502) as before for anything
else. A re-shared app's upstream is another office's door, not a service of this one: it is never asked for.

Run: python3 apps/dgo-extend/tests/test_door_wake.py
"""
from __future__ import annotations

import importlib.util
import socket
import sys
import threading
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
spec = importlib.util.spec_from_file_location("dgo_door_wake_mod", APP / "link-proxy.py")
lp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lp)

FAIL: list = []
lp.log = lambda line: None


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def asked(state: str, shared: bool = False, path: bytes = b"/") -> tuple[bytes, list, dict]:
    """One page request for `notes.hp-laptop` through a door whose app refuses the connection, with the control
    plane answering `state`: (the answer, what the door asked it, the access record)."""
    calls, recs = [], []
    lp._wake_here = lambda service, office: (calls.append((service, office)) or state)
    lp.access_record = recs.append
    rule = {"office": "macbook", "app": "door", "kind": "door", "direction": "serve", "bind": "10.79.5.1",
            "port": 9005, "target": "dgo-extend:8984", "clients": ["10.79.5.2"]}
    door = lp.Door(rule)
    port = _closed_port()
    if shared:
        door._routes = lp.Door._table({"office": "hp-laptop", "shared": [{"apps": [
            {"host": "notes.hp-laptop", "service": "127.0.0.1", "port": port, "origin_host": "notes.vps1"}]}]})
    else:
        door._routes = lp.Door._table({"office": "hp-laptop", "apps": [
            {"app": "notes", "alias": "notes", "service": "127.0.0.1", "port": port, "host": "notes.hp-laptop"}]})
    door._at = time.time()
    a, b = socket.socketpair()
    t = threading.Thread(target=door._serve, args=(a, "10.79.5.2"), daemon=True)
    t.start()
    b.sendall(b"GET " + path + b" HTTP/1.1\r\nHost: notes.hp-laptop\r\nAccept: text/html\r\n\r\n")
    b.settimeout(5)
    out = b""
    try:
        while True:
            chunk = b.recv(4096)
            if not chunk:
                break
            out += chunk
    except OSError:
        pass
    t.join(5)
    b.close()
    return out, calls, (recs[-1] if recs else {})


def test_a_stopped_app_is_asked_to_start_and_the_answer_says_so():
    out, calls, rec = asked("starting")
    check(calls == [("127.0.0.1", "macbook")], "the door asks to start the app's own service, for the asking office")
    check(out.startswith(b"HTTP/1.1 503") and b"X-Dgo-Door: app-waking" in out,
          "…and answers 503 app-waking while it starts")
    check("מדליק".encode() in out, "…with the card that says it is starting")
    check(rec.get("said") == "app-waking" and rec.get("status") == 503, "…and its access record says the same")


def test_an_app_held_off_by_hand_says_so_and_anything_else_is_app_down():
    out, _, _ = asked("held")
    check(out.startswith(b"HTTP/1.1 503") and b"X-Dgo-Door: app-held" in out, "held by hand: 503 app-held")
    # `running`: up a while and not answering — a hung app is not «starting» (DGO-3573's second reader)
    for state in ("", "off", "missing", "failed", "unhealthy", "running"):
        out, _, rec = asked(state)
        check(out.startswith(b"HTTP/1.1 502") and b"X-Dgo-Door: app-down" in out and rec.get("status") == 502,
              f"the control plane said {state or 'nothing'}: app-down, as before")


def test_a_reshared_app_is_never_asked_for():
    out, calls, _ = asked("starting", shared=True)
    check(calls == [] and b"X-Dgo-Door: app-down" in out, "a re-shared app's upstream is another door: not asked")


def test_a_question_about_an_app_starts_nothing():            # the calendar asks every linked app for one (DGO-4175)
    out, calls, _ = asked("starting", path=b"/.well-known/calendar.json")
    check(calls == [] and b"X-Dgo-Door: app-down" in out, "/.well-known/ asks about the app: it is not started for it")


def main() -> int:
    test_a_stopped_app_is_asked_to_start_and_the_answer_says_so()
    test_an_app_held_off_by_hand_says_so_and_anything_else_is_app_down()
    test_a_reshared_app_is_never_asked_for()
    test_a_question_about_an_app_starts_nothing()
    print(f"\n{'FAILED: ' + str(len(FAIL)) if FAIL else 'all passed'}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
