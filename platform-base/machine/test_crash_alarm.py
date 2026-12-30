#!/usr/bin/env python3
"""test_crash_alarm.py — a container in a crash loop is SAID: once, in both languages, and closed when it stands (DGO-3868).

EXW, 2026-10-15: authentik fell and rose 1,600 times, every sign-in answered 500, and the office said nothing. The
watch's decisions are pinned here without breaking a container: the engine's answers are handed to crash_watch(), and
the notices service is a recorder in place of app._notify / app._get_json.

    python3 platform-base/machine/test_crash_alarm.py      (inside the machine image: it imports the app)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["OFFICE_LOCALE_FILE"] = "/nonexistent/locale.json"       # the texts asserted here are the Hebrew office's
sys.path.insert(0, str(Path(__file__).resolve().parent))
import app  # noqa: E402

FAIL: list[str] = []


def check(cond, what):
    print(("PASS " if cond else "FAIL ") + what)
    if not cond:
        FAIL.append(what)


OPEN: list[dict] = []
POSTS: list[dict] = []
UP = {"ok": True}


def fake_notify(method, url, body=None):
    if not UP["ok"]:
        return False
    if body is not None:
        POSTS.append(body)
        OPEN.append({"id": len(OPEN) + 1, "source_id": body["source_id"], "is_read": False})
    elif url.endswith("/read"):
        for row in OPEN:
            if row["id"] == int(url.rsplit("/", 2)[-2]):
                row["is_read"] = True
    return True


app._notify = fake_notify
ASKED: list[str] = []


def fake_get(url):
    ASKED.append(url)
    return {"notifications": [dict(r) for r in OPEN]} if UP["ok"] else None


app._get_json = fake_get


def reset(keep_open=False):
    POSTS.clear()
    if not keep_open:
        OPEN.clear()
    UP["ok"] = True
    app._crash_state.update({"at": None, "seen": {}, "over": set(), "synced": False})


def c(restarts, cid="a", code=1, oom=False):
    return {"id": cid, "restarts": restarts, "exit_code": code, "oom": oom}


def unread():
    return [r["source_id"] for r in OPEN if not r["is_read"]]


# the pure sentence
check(app.crash_alarm("authentik", 5, 15) is None, "five restarts in the window: no alarm")
a = app.crash_alarm("authentik", 12, 10, 137, True)
check(a and a["level"] == "error" and "12 פעמים" in a["title"] and "הזיכרון" in a["body"], "a loop: an error, with why")
check(a and "12 times" in a["title_en"] and "memory" in a["body_en"], "…and its English twin")
z = app.crash_alarm("authentik", 12, 10, 0)
check(z and "קוד" not in z["body"] and "exit code" not in z["body_en"] and z["body"].startswith("מה שתלוי"),
      "exit code 0 is what the engine leaves on a container it just started: not said as the cause")

# a loop is said once; a history of restarts from before the watch is not a loop
reset()
app.crash_watch(0, {"authentik": c(1600)})
check(POSTS == [], "1,600 old restarts at the first look: nothing said")
app.crash_watch(100, {"authentik": c(1700)})
check(POSTS == [], "under five minutes since the last look: not looked at")
app.crash_watch(300, {"authentik": c(1605)})
app.crash_watch(600, {"authentik": c(1610)})
app.crash_watch(900, {"authentik": c(1615)})
app.crash_watch(1200, {"authentik": c(1620)})
check([p["source_id"] for p in POSTS] == ["machine-crash-authentik"] and "10 פעמים ב-10 דקות" in POSTS[0]["title"],
      "the engine's slowest loop (one a minute) is said once, at the second look after the first")
check(all("unread=1" in u and "source=machine" in u for u in ASKED), "the open notices are asked by source, not from the newest 60")

# it stands: closed
app.crash_watch(1500, {})
check(unread() == [] and not app._crash_state["over"], "it stood ten minutes (or is gone): its notice is closed")

# the office starts: seven restarts in the first seconds, and then it stands
reset()
app.crash_watch(0, {"hub": c(1)})
app.crash_watch(300, {"hub": c(8)})
app.crash_watch(600, {"hub": c(8)})
check(POSTS == [], "seven quick restarts while the office starts, then it stands: nothing said")

# looks land a little late, a loop of two minutes a round
reset()
for i in range(4):
    app.crash_watch(i * 308, {"slow": c(int(i * 2.5))})
check(len(POSTS) == 1, "a loop of two minutes a round is said, with looks that land late")

# a service that waits for its database, a replaced container, a restart by hand
reset()
app.crash_watch(0, {"n8n": c(0)})
app.crash_watch(300, {"n8n": c(3)})
app.crash_watch(600, {"n8n": c(0, "b")})
app.crash_watch(900, {"n8n": c(5, "b")})
app.crash_watch(1200, {"n8n": c(0, "b")})
app.crash_watch(1500, {"n8n": c(5, "b")})
check(POSTS == [], "three at start, a new container, a count that went back: no loop in any of them")

# the window moves: a slow drip is not a loop
reset()
for i in range(12):
    app.crash_watch(i * 300, {"drip": c(i)})
check(POSTS == [], "one restart every five minutes: never six in the window")

# the notices service is away: said, and closed, once it is back
reset()
app.crash_watch(0, {"x": c(0)})
app.crash_watch(300, {"x": c(10)})
UP["ok"] = False
app.crash_watch(600, {"x": c(20)})
check(POSTS == [] and not app._crash_state["over"], "a post that failed is not counted as said")
UP["ok"] = True
app.crash_watch(900, {"x": c(40)})
check(len(POSTS) == 1, "…and is said at the next look")
UP["ok"] = False
app.crash_watch(1200, {})
check(app._crash_state["over"] == {"x"}, "a close that found no service is kept")
UP["ok"] = True
app.crash_watch(1500, {})
check(unread() == [], "…and is done at the next look")

# this service restarted while a notice was open: it takes it back, does not say it twice, and closes it
reset()
OPEN.append({"id": 1, "source_id": "machine-crash-y", "is_read": False})
OPEN.append({"id": 2, "source_id": "machine-load", "is_read": False})
app.crash_watch(0, {"y": c(50)})
app.crash_watch(300, {"y": c(70)})
app.crash_watch(600, {"y": c(90)})
check(POSTS == [], "a loop whose notice is already open is not said again after a restart of this service")
app.crash_watch(900, {})
check(unread() == ["machine-load"], "…and its notice, and only its, is closed when it stands")


# what is asked of the engine: one list, and an inspect of the young ones only
class Api:
    inspected: list[str] = []

    def containers(self):
        return [{"Id": i, "State": s, "Status": t} for i, s, t in (
            ("1", "running", "Up 2 hours (healthy)"), ("2", "restarting", "Restarting (1) 40 seconds ago"),
            ("3", "running", "Up 9 seconds"), ("4", "running", "Up 14 minutes"), ("5", "running", "Up 7 minutes (healthy)"),
            ("6", "running", "Up Less than a second"), ("7", "running", "Up About a minute"),
            ("8", "running", "Up About an hour"), ("9", "running", "Up 1 second"))]

    def inspect_container(self, cid):
        self.inspected.append(cid)
        return {"Name": f"/c{cid}-{app.DEPLOYMENT_NAME}", "RestartCount": 4, "State": {"ExitCode": 2, "OOMKilled": False}}


app._crash_engine = type("Client", (), {"api": Api()})()
got = app._young_containers()
check(Api.inspected == ["2", "3", "5", "6", "7", "9"], "only the restarting and those up under ten minutes are inspected")
check(got.get("c2") == {"id": "2", "restarts": 4, "exit_code": 2, "oom": False}, "a row: the app's name, its count and exit code")


class Broken:
    @property
    def api(self):
        raise RuntimeError("no engine")


reset()
app._crash_state["over"].add("z")
app._crash_engine = Broken()
app.crash_watch(0)
check(app._crash_state["over"] == {"z"}, "an engine that does not answer closes nothing and raises nothing")

print(f"\n{'FAILED' if FAIL else 'OK'}: {len(FAIL)} failed")
sys.exit(1 if FAIL else 0)
