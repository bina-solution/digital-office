"""«יומן»'s API and its command line, behind the office's real door (platform-base/forward-auth/signin.py) — DGO-3104.

  * who may call: nobody without a token or a session; a person who is not an admin reads nothing; an admin reads and
    changes, as JSON, from the app's own page only; an app with the token feeds its own calendar, a person never does;
  * an entry: added, moved (it keeps its length), one time of it taken out, deleted; what cannot be kept is refused;
  * a feed is whole: matched by key, what is no longer sent goes, and it wakes no agent;
  * the command line writes the same entries (times as a person writes them).

    python3 apps/calendar/tests/test_api.py      (in the app's image: fastapi + uvicorn; signin.py on the path)
"""
from __future__ import annotations

import contextlib
import datetime as dt
import http.server
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.environ.update(CALENDAR_DATA=tempfile.mkdtemp(prefix="calendar-"), CALENDAR_API_TOKEN="tok-test", TZ="Asia/Jerusalem",
                  CALENDAR_TRUST_LOOPBACK="0", CALENDAR_CLOCK="0", no_proxy="127.0.0.1,localhost", NO_PROXY="127.0.0.1,localhost")
time.tzset()
sys.path.insert(0, str(HERE.parent))
for up in HERE.parents:                                    # the tree's own copies; in the app's image, /opt/dgo's
    if (up / "platform-base" / "forward-auth" / "signin.py").is_file():
        sys.path[1:1] = [str(up / "platform-base" / "forward-auth"), str(up / "platform-base" / "connections"), str(up / "scripts")]
        break


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class WhoAmI(http.server.BaseHTTPRequestHandler):
    """forward-auth's /whoami, as the door asks it: the cookie names who is signed in."""

    def do_GET(self):
        who = {"dgo_session=admin": ("owner", ["admins"]), "dgo_session=staff": ("staff", [])}.get(self.headers.get("Cookie", ""))
        self.send_response(200 if who else 401)
        self.end_headers()
        if who:
            self.wfile.write(json.dumps({"signed_in": True, "username": who[0], "groups": who[1]}).encode())

    def log_message(self, *a):
        pass


wp = free_port()
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", wp), WhoAmI).serve_forever, daemon=True).start()
os.environ["CALENDAR_WHOAMI_URL"] = f"http://127.0.0.1:{wp}/whoami"

import uvicorn  # noqa: E402

import app as calendar_app  # noqa: E402
import cli  # noqa: E402

port = free_port()
server = uvicorn.Server(uvicorn.Config(calendar_app.app, host="127.0.0.1", port=port, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
while not server.started:
    time.sleep(0.05)
BASE = f"http://127.0.0.1:{port}"
CALLED = []


def call(method, path, body=None, *, cookie="", token="", ctype="application/json", site="same-origin"):
    h = {"content-type": ctype, "sec-fetch-site": site}
    if cookie:
        h["cookie"] = f"dgo_session={cookie}"
    if token:
        h["authorization"] = f"Bearer {token}"
    req = urllib.request.Request(BASE + path, method=method, headers=h, data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            raw = r.read()
            return r.status, json.loads(raw) if raw[:1] == b"{" else raw.decode()
    except urllib.error.HTTPError as e:
        raw = e.read()
        return e.code, json.loads(raw) if raw[:1] == b"{" else raw.decode()


def admin(method, path, body=None, **k):
    return call(method, path, body, cookie="admin", **k)


class Who(unittest.TestCase):
    def test_who_may_read_and_write(self):
        self.assertEqual(call("GET", "/api/events")[0], 401)
        self.assertEqual(call("GET", "/api/events", cookie="staff")[0], 403)
        self.assertEqual(call("POST", "/api/event", {"title": "x", "start": "2027-01-01T10:00"}, cookie="staff")[0], 403)
        for who in ({"cookie": "staff"}, {"token": "tok-test"}):       # an account's calendar is an admin's to connect
            self.assertEqual(call("POST", "/api/accounts", {"url": "https://example.com/x.ics"}, **who)[0], 403)
        self.assertEqual(call("POST", "/api/accounts", {"url": "http://connections:8990/x"}, cookie="admin")[0], 400)
        self.assertEqual(admin("GET", "/api/events")[0], 200)
        self.assertEqual(admin("POST", "/api/event", {"title": "x", "start": "2027-01-01T10:00"}, site="same-site")[0], 403)
        self.assertEqual(admin("POST", "/api/event", {"title": "x"}, ctype="text/plain")[0], 400)
        self.assertEqual(call("GET", "/")[0], 401)
        self.assertIn("</html>", admin("GET", "/")[1])
        self.assertIn("</html>", admin("GET", "/day/2026-12-25")[1])
        self.assertEqual(admin("GET", "/static/app.js")[0], 200)

    def test_an_entry_says_who_wrote_it(self):
        self.assertEqual(admin("POST", "/api/event", {"title": "x", "start": "2027-01-02T10:00"})[1]["data"]["by"], "owner")

    def test_the_token_reads_and_feeds_and_no_more(self):
        self.assertEqual(call("GET", "/api/events", token="tok-test")[0], 200)
        e = admin("POST", "/api/event", {"title": "x", "start": "2027-01-03T10:00"})[1]["data"]
        for method, path, b in (("POST", "/api/event", {"title": "x", "start": "2027-01-03T10:00", "wake": {"who": "claude", "brief": "x"}}),
                                ("PATCH", f"/api/event/{e['id']}", {"title": "y"}), ("DELETE", f"/api/event/{e['id']}", None),
                                ("POST", f"/api/event/{e['id']}/wake", {}), ("PUT", "/api/calendars/mine", {"he": "x"})):
            self.assertEqual(call(method, path, b, token="tok-test")[0], 403, (method, path))

    def test_health_needs_no_one(self):
        self.assertEqual(call("GET", "/healthz")[0], 200)


class Entries(unittest.TestCase):
    def add(self, **b):
        code, got = admin("POST", "/api/event", {"title": "פגישה", "start": "2027-02-01T10:00", **b})
        self.assertEqual(code, 201, got)
        return got["data"]

    def days(self, eid, lo, hi):
        return [e["occ"] for e in admin("GET", f"/api/events?from={lo}&to={hi}")[1]["data"] if e["id"] == eid]

    def test_added_moved_and_deleted(self):
        e = self.add(end="2027-02-01T11:30")
        got = admin("PATCH", f"/api/event/{e['id']}", {"start": "2027-02-03T09:00"})[1]["data"]
        self.assertEqual((got["start"], got["end"]), ("2027-02-03T09:00", "2027-02-03T10:30"))
        self.assertEqual(self.days(e["id"], "2027-02-01", "2027-02-10"), ["2027-02-03T09:00"])
        self.assertEqual(admin("DELETE", f"/api/event/{e['id']}")[0], 200)
        self.assertEqual(admin("GET", f"/api/event/{e['id']}")[0], 404)

    def test_an_hour_when_no_end_is_said(self):
        self.assertEqual(self.add()["end"], "2027-02-01T11:00")
        self.assertEqual(self.add(start="2027-02-01", all_day=True)["end"], "2027-02-01")

    def test_one_time_taken_out(self):
        e = self.add(repeat="FREQ=DAILY;COUNT=3")
        self.assertEqual(admin("DELETE", f"/api/event/{e['id']}?occ=2027-02-02T10:00")[0], 200)
        self.assertEqual(self.days(e["id"], "2027-02-01", "2027-02-10"), ["2027-02-01T10:00", "2027-02-03T10:00"])

    def test_what_is_refused(self):
        for b in ({"title": ""}, {"start": "2027-02-01"}, {"end": "2027-01-01T10:00"}, {"repeat": "FREQ=HOURLY"}, {"tz": "Mars/Base"},
                  {"calendar": "shabbat"}, {"calendar": "nowhere"}, {"wake": {"who": "root"}}, {"wake": {"who": "azaria", "model": "x"}},
                  {"link": "javascript:alert(1)"}, {"colour": "red"}, {"wake": {"who": "azaria", "before": -5}}):
            code, got = admin("POST", "/api/event", {"title": "x", "start": "2027-02-01T10:00", **b})
            self.assertEqual(code, 400, (b, got))
            self.assertTrue(got["detail"])

    def test_the_shabbat_is_there(self):
        got = [e for e in admin("GET", "/api/events?from=2026-12-20&to=2026-12-27")[1]["data"] if e["calendar"] == "shabbat"]
        self.assertEqual([e["start"][:10] for e in got], ["2026-12-25"])
        self.assertEqual(admin("DELETE", "/api/event/shabbat")[0], 404)

    def test_another_zone_is_shown_on_the_offices_clock(self):
        e = self.add(start="2027-03-01T09:00", tz="America/New_York")
        got = [x for x in admin("GET", "/api/events?from=2027-03-01&to=2027-03-02")[1]["data"] if x["id"] == e["id"]]
        self.assertEqual(got[0]["start"], "2027-03-01T16:00+02:00")


class Feed(unittest.TestCase):
    def put(self, events, **k):
        return call("PUT", "/api/feed/meetings", {"he": "פגישות", "en": "Meetings", "colour": "sky", "events": events}, **(k or {"token": "tok-test"}))

    def test_a_feed_is_whole_and_an_apps(self):
        one, two = {"key": "a", "title": "א", "start": "2027-04-01T10:00"}, {"key": "b", "title": "ב", "start": "2027-04-01T12:00"}
        self.assertEqual(self.put([one, two])[1]["data"], {"calendar": "meetings", "events": 2, "gone": 0})
        rows = lambda: {e["title"]: e["id"] for e in admin("GET", "/api/events?from=2027-04-01&to=2027-04-02&calendar=meetings")[1]["data"]}
        ids = rows()
        self.assertEqual(self.put([{**one, "title": "א׳"}])[1]["data"]["gone"], 1)
        self.assertEqual(rows(), {"א׳": ids["א"]}, "the same entry, its id kept")
        self.assertEqual(admin("DELETE", f"/api/event/{ids['א']}")[0], 400, "a person does not change an app's entry")
        self.assertEqual(admin("POST", "/api/event", {"title": "x", "start": "2027-04-01T10:00", "calendar": "meetings"})[0], 400)
        code, got = self.put([one, {"key": "c", "title": "", "start": "2027-04-01T10:00"}])
        self.assertEqual((code, rows()), (400, {"א׳": ids["א"]}), "refused whole: nothing of it was written")

    def test_a_feed_wakes_no_agent_and_is_no_persons(self):
        e = {"key": "a", "title": "x", "start": "2027-04-01T10:00", "wake": {"who": "azaria", "brief": "x"}}
        self.assertEqual(self.put([e])[0], 400)
        self.assertEqual(self.put([], cookie="admin")[0], 403)
        self.assertEqual(call("PUT", "/api/feed/office", {"events": []}, token="tok-test")[0], 400, "the office's own is no app's")


class Cli(unittest.TestCase):
    def setUp(self):
        os.environ["CALENDAR_TRUST_LOOPBACK"] = "1"
        cli.API = BASE

    def tearDown(self):
        os.environ["CALENDAR_TRUST_LOOPBACK"] = "0"

    def run_cli(self, *argv, stdin=""):
        out, old = io.StringIO(), sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(list(argv)), 0)
        finally:
            sys.stdin = old
        return out.getvalue()

    def test_a_day_with_the_cli(self):
        got = json.loads(self.run_cli("add", "סיכום", "המיילים", "--at", "2027-05-02T08:00", "--until", "08:30", "--repeat", "weekdays", "--azaria",
                                      "--brief-file", "-", "--before", "15", "--json", stdin="לסכם את המיילים"))["data"]
        self.assertEqual((got["title"], got["end"], got["repeat"]), ("סיכום המיילים", "2027-05-02T08:30", "FREQ=WEEKLY;BYDAY=SU,MO,TU,WE,TH"))
        self.assertEqual(got["wake"], {"who": "azaria", "brief": "לסכם את המיילים", "before": 15, "model": ""})
        self.assertIn("סיכום המיילים", self.run_cli("list", "2027-05-02", "2027-05-02"))
        self.assertIn("wakes Azaria, 15 min before: לסכם", self.run_cli("show", got["id"]))
        got = json.loads(self.run_cli("change", got["id"], "--before", "0", "--json"))["data"]
        self.assertEqual(got["wake"], {"who": "azaria", "brief": "לסכם את המיילים", "before": 0, "model": ""}, "the rest of the wake stays")
        self.assertIsNone(json.loads(self.run_cli("change", got["id"], "--no-wake", "--json"))["data"]["wake"])
        self.run_cli("cancel", got["id"], "--on", "2027-05-03T08:00")
        self.assertNotIn("סיכום", self.run_cli("list", "2027-05-03", "2027-05-03"))
        self.run_cli("cancel", got["id"])
        self.assertNotIn("סיכום", self.run_cli("list", "2027-05-04", "2027-05-04"))

    def test_times_as_a_person_writes_them(self):
        at = dt.datetime(2026, 12, 23, 10, 0)
        self.assertEqual(cli.clock("15:30", False, at), "2026-12-23T15:30")
        self.assertEqual(cli.clock("9:30", False, at), "2026-12-24T09:30", "it passed today: tomorrow")
        self.assertEqual(cli.clock("tomorrow 08:00", False, at), "2026-12-24T08:00")
        self.assertEqual(cli.clock("2026-12-25", True, at), "2026-12-25")
        for bad in ("soon", "2026-12-25", ""):
            with self.assertRaises(cli.Usage):
                cli.clock(bad, False, at)

    def test_a_wrong_call(self):
        for argv in (["fly"], ["add", "x"], ["add", "--at", "15:30"], ["show"], ["add", "x", "--at", "15:30", "--azaria", "--run"],
                     ["add", "x", "--at", "15:30", "--brief", "y"], ["add", "x", "--colour2", "y"]):
            with self.assertRaises(cli.Usage, msg=argv):
                cli.main(argv)


if __name__ == "__main__":
    unittest.main()
