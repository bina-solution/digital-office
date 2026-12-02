#!/usr/bin/env python3
"""test_redact.py — «כל מקביל» never keeps a credential's value from a request it shows (redact.py).

    python3 apps/any-concurrency/test_redact.py      (standard library only)

Why: Exampleu's «כל מקביל» held Meet's room JWTs in its spans' labels, 2026-11-28 (the edge logs the whole URI).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from redact import redact_query, redact_query_string  # noqa: E402

FAILS = []


def check(name, got, want):
    ok = got == want
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"\n        got {got!r}, want {want!r}"))
    if not ok:
        FAILS.append(name)


check("a room's token is blanked, the room kept",
      redact_query("/xmpp-websocket?room=verify-lobby-exu1e2&token=eyJhbGciOiJIUzI1NiJ9.x.y"),
      "/xmpp-websocket?room=verify-lobby-exu1e2&token=…")
check("the sign-in's state and an OAuth code", redact_query("/cb?code=4/0AX-abc&state=s1&scope=email"),
      "/cb?code=…&state=s1&scope=email")
check("the first key too, and any case", redact_query("/x?Token=abc&page=2"), "/x?Token=…&page=2")
check("a fragment is not eaten", redact_query("/x?sig=abc#top"), "/x?sig=…#top")
check("ordinary parameters stay", redact_query("/a/b?page=2&q=foo"), "/a/b?page=2&q=foo")
check("no query, no change", redact_query("/plain/path"), "/plain/path")
check("a key that only ends like one stays", redact_query("/x?monkey=1&pkey=2"), "/x?monkey=1&pkey=2")
check("a query given apart", redact_query_string("room=x&token=eyJ.abc"), "room=x&token=…")
check("an empty query stays empty", redact_query_string(""), "")
check("no query at all", redact_query_string(None), None)

print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
