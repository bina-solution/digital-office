#!/usr/bin/env python3
"""test_edge_status — «כל מקביל» reads the edge's code 0 as a held connection («ממתין»), never as an error (DGO-2247).

The owner's screen, 2026-12-04: 639 «שגיאה» in six hours on the hub, 487 of them the link door's /relay — two home offices
waiting 90 s at a time for the MacBook, which was away. The edge logs every upgraded connection (a websocket: /relay,
/carry, websockify) with status 0: it hands the connection over and never sees an answer. The lines below are vps1's,
2026-12-04, rebuilt field for field from the spans the timeline kept (ip, path, router, duration, code).
Run: python3 apps/any-concurrency/test_edge_status.py   (in the app's image: it imports app.py, aiodocker and FastAPI)
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("any_concurrency_app", HERE / "app.py")
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)

FAIL: list[str] = []


def check(cond, what):
    print(("PASS  " if cond else "FAIL  ") + what)
    if not cond:
        FAIL.append(what)


def line(path: str, code: int, ms: int, router: str = "dgo-extend-link-door@docker") -> str:
    return (f'93.184.216.1 - - [04/Dec/2026:12:31:14 +0000] "GET {path} HTTP/1.1" {code} 0 "-" "-" 193207 '
            f'"{router}" "http://172.20.0.31:8984" {ms}ms')


TAG = "efed8dd0487df429dc621353a954d5a165316cc185e5dbcdd12ba1f0c4f475bd"

park = app._parse_traefik_line(line(f"/relay?tag={TAG}&side=dial", 0, 90002))
check(park is not None, "a /relay line of the edge is read")
check(park and park["status"] == "waiting", "a link that waited 90 s at the hub is «waiting», not an error")
check(park and park["meta"]["code"] == 0 and park["d"] == 90002, "its code and its length are kept as the edge wrote them")

carry = app._parse_traefik_line(line("/carry", 0, 8380000))
check(carry and carry["status"] == "waiting", "a link's 2.3-hour session (/carry, code 0) is not an error")

vnc = app._parse_traefik_line(line("/websockify", 0, 61000,
                                   "dgo-remote-portable-ubuntu-android-emulator-console-own-origin@docker"))
check(vnc and vnc["status"] == "waiting", "any upgraded connection (websockify) reads the same way")

check(app._parse_traefik_line(line(f"/relay?tag={TAG}&side=dial", 403, 2))["status"] == "canceled",
      "a refused upgrade keeps its own status (403)")
check(app._parse_traefik_line(line("/api/x", 502, 30))["status"] == "error", "a 502 is still an error")
check(app._parse_traefik_line(line("/api/x", 504, 30))["status"] == "error", "a 504 is still an error")
check(app._parse_traefik_line(line("/api/x", 200, 30))["status"] == "success", "a 200 is still a success")
check("waiting" in app._SPAN_STATUSES, "«waiting» is a status the store and the screen know")

html = (HERE / "static" / "index.html").read_text(encoding="utf-8")
check('waiting:["lime-d"' in html and 'waiting:"ממתין"' in html and ".b-waiting{" in html,
      "the screen draws «waiting» with its own colour, word and badge")
check('["error","שגיאה"]' in html and 'S.stat==="error" && sp.status==="crashed"' in html,
      "the «שגיאה» filter is error (and crashed) only: a wait is not in it")

print(f"\n{'FAIL' if FAIL else 'PASS'}: {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
