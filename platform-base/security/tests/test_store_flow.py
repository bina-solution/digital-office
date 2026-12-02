#!/usr/bin/env python3
"""test_store_flow — the security app tells the door's own defence on dgo:flow:security, never a person (DGO-1885).

    python3 platform-base/security/tests/test_store_flow.py      # stdlib only: exit 0 = it holds

The owner asked to see every app on «כל מקביל» (DGO-1885), and security told nothing on the office's stream: its
events were in its own table only. What is asked: `Store.event` still records every row; it tells the door's own
defence (FLOW_KINDS) as `<kind>.<level>` under the app's own id, with the title and the kind, level, address and ref;
a sign-in or an approved address (a person's) is not told; the same kind and title is told once per FLOW_EVERY_S, so
a loop failing every pass does not fill the stream; the detail (who acted, an error's text) never travels; an
address or ref left empty is not sent; no publisher mounted is no stream and no error.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import store  # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        {detail}"))
    if not ok:
        FAILS.append(name)


class Pub:
    def __init__(self):
        self.events = []

    def emit(self, app, typ, title, data=None, link=""):
        self.events.append((app, typ, title, data))
        return True


with tempfile.TemporaryDirectory() as d:
    s = store.Store(os.path.join(d, "security.db"))
    pub = Pub()
    store.flowpub = pub
    s.event("ban", "warn", "93.184.216.3 נחסם", "על ידי dana@example.com", "93.184.216.3", "jail:edge")
    s.event("certs", "info", "התעודות חודשו")
    s.event("attempt", "warn", "93.184.216.54 ניסה להיכנס", "dana", "93.184.216.54")      # a person's sign-in: never told
    s.event("address", "info", "כתובת אושרה", "", "9.9.9.9")
    for _ in range(5):
        s.event("fault", "error", "הלולאה ingest נכשלה", "Traceback …")         # a loop failing every pass
    rows = s.db.execute("SELECT kind, detail FROM event ORDER BY ts").fetchall()
    check("every row is still recorded", len(rows) == 9 and tuple(rows[0]) == ("ban", "על ידי dana@example.com"), rows)
    check("one event per told row, under the app's own id",
          [(e[0], e[1], e[2]) for e in pub.events] == [("security", "ban.warn", "93.184.216.3 נחסם"),
                                                         ("security", "certs.info", "התעודות חודשו"),
                                                         ("security", "fault.error", "הלולאה ingest נכשלה")], pub.events)
    check("a person's sign-in or address is not told",
          not any(e[1].split(".")[0] in ("attempt", "address") for e in pub.events), pub.events)
    check("its kind, level, address and ref", pub.events[0][3] == {"kind": "ban", "level": "warn", "ip": "93.184.216.3",
                                                                    "ref": "jail:edge"}, pub.events[0][3])
    check("an empty address or ref is not sent", pub.events[1][3] == {"kind": "certs", "level": "info"}, pub.events[1][3])
    check("the detail never travels", "dana" not in repr(pub.events) and "Traceback" not in repr(pub.events), pub.events)
    store.flowpub = None
    try:
        s.event("fault", "error", "x")
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    check("no publisher is no stream and no error", ok)

print(f"\n{'all passed' if not FAILS else f'{len(FAILS)} failed'}")
sys.exit(1 if FAILS else 0)
