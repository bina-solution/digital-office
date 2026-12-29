"""The calendars of the apps on the business's other computers (feeds.py, DGO-4175): the business's own DGOs alone are
asked; an entry opens its page by the one link; what does not answer keeps what it had; an app with no calendar is let be.

    python3 apps/calendar/tests/test_feeds.py
"""
import contextlib
import datetime as dt
import http.server
import io
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in (HERE.parent, HERE.parents[2] / "scripts"):
    if p.is_dir():
        sys.path.insert(0, str(p))
import feeds  # noqa: E402
import store as kept  # noqa: E402

DOC = {"schema": "calendar.v1", "he": "פגישות", "en": "Meetings", "colour": "sky", "events": [
    {"key": "bs115", "title": "סטנדרט היישומים", "start": "2026-12-05T18:14", "end": "2026-12-05T18:51", "path": "flow/bs115/"},
    {"key": "dgo101~2026-12-20", "title": "מראה הלשכה", "start": "2026-12-20T15:07", "end": "2026-12-20T15:29", "path": "/flow/dgo101~2026-12-20/"}]}


class Feeds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.store = kept.Store(self.dir / "calendar.db")
        self.addCleanup(self.store.db.close)
        (self.dir / "herd.offices.json").write_text(json.dumps(
            {"offices": {"white-laptop": {"aliases": ["hp-laptop"]}, "vps1": {"aliases": []}, "dell": {}}}))
        self.given("vps1", "meet")
        self.asked, self.answers = [], {"http://meet.vps1:9003": DOC}
        self.feeds = self.of("hp-laptop")

    def of(self, own):
        def ask(base):
            self.asked.append(base)
            got = self.answers.get(base)
            if isinstance(got, Exception):
                raise got
            return got
        return feeds.Feeds(self.store, self.dir, own, ask)

    def given(self, office, app, commit="c1"):
        (self.dir / f"remote.{office}.{app}.json").write_text(json.dumps(
            {"id": f"{app}.{office}", "remote": {"office": office, "commit": commit}, "door": {"base": f"http://{app}.{office}:9003"}}))

    def look(self, at, of=None):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            (of or self.feeds).look(at)
        return said.getvalue()

    def rows(self):
        z = dt.timezone.utc
        return self.store.span(dt.datetime(2026, 12, 1, tzinfo=z), dt.datetime(2026, 12, 31, tzinfo=z), "from-meet-vps1")

    def test_a_calendar_of_another_computer(self):
        self.look(0)
        c = self.store.calendar("from-meet-vps1")
        self.assertEqual((c["he"], c["en"], c["colour"], c["source"]), ("פגישות", "Meetings", "sky", "app"))
        self.assertEqual([(e["title"], e["link"]) for e in self.rows()],
                         [("סטנדרט היישומים", "/go/meet.vps1/flow/bs115/"), ("מראה הלשכה", "/go/meet.vps1/flow/dgo101~2026-12-20/")])
        ids = [e["id"] for e in self.rows()]
        self.answers["http://meet.vps1:9003"] = {**DOC, "events": DOC["events"][1:]}
        self.look(feeds.EVERY - 1)
        self.assertEqual(len(self.asked), 1, "not before its time")
        self.look(feeds.EVERY)
        self.assertEqual([e["id"] for e in self.rows()], ids[1:], "whole: what is no longer there goes, the rest keeps its id")

    def test_the_business_s_own_dgos_alone(self):
        self.given("examplef", "meet")                       # a client's DGO is linked too
        self.look(0)
        self.assertEqual(self.asked, ["http://meet.vps1:9003"])
        self.asked.clear()
        for own in ("examplef", ""):                         # …and a DGO that is not of the herd reads nobody's
            self.look(0, self.of(own))
        self.assertEqual(self.asked, [])

    def test_what_does_not_answer_keeps_what_it_had(self):
        self.given("vps1", "zooz")
        self.look(0)
        self.answers["http://meet.vps1:9003"] = feeds.Away("timed out")
        self.asked.clear()
        self.assertIn("meet.vps1: timed out", self.look(feeds.NO_CALENDAR))
        self.assertEqual(self.asked, ["http://meet.vps1:9003"], "its computer is off: the next app there is not asked in this round")
        self.assertEqual(self.look(feeds.NO_CALENDAR + feeds.EVERY), "", "said once")
        self.assertEqual(len(self.rows()), 2)
        self.answers["http://meet.vps1:9003"] = {**DOC, "events": [{"key": "x"}]}      # nothing in it can be kept
        self.assertIn("title is missing", self.look(feeds.NO_CALENDAR + 2 * feeds.EVERY))
        self.assertEqual(len(self.rows()), 2)

    def test_one_entry_that_cannot_be_kept_is_left_out_alone(self):
        odd = [{"key": "back", "title": "הלילה שהשעון חוזר", "start": "2026-10-25T01:40", "end": "2026-10-25T01:20"},
               {"key": "bs115", "title": "פעמיים", "start": "2026-12-05T18:14"}, {"title": "בלי מפתח", "start": "2026-12-05T18:14"}, "x"]
        self.answers["http://meet.vps1:9003"] = {**DOC, "events": DOC["events"] + odd}
        self.assertIn("4 left out", self.look(0))
        self.assertEqual([e["title"] for e in self.rows()], ["סטנדרט היישומים", "מראה הלשכה"])
        self.assertEqual(self.look(feeds.EVERY), "", "said when the calendar changes, not every ten minutes")

    def test_a_calendar_deleted_here_comes_back(self):
        self.look(0)
        self.store.drop_calendar("from-meet-vps1")
        self.look(feeds.EVERY)
        self.assertEqual(len(self.rows()), 2)

    def beside(self, *apps, linked=()):
        (self.dir / "agent-context.json").write_text(json.dumps({"apps": [
            {"id": a, **({"linked": "vps1"} if a in linked else {}), "capabilities": [{"name": a, "interface": f"{a}.v1", "endpoint": f"http://{a}:1"},
                                       {"name": f"{a}-calendar", "interface": i, "endpoint": f"http://{a}:2"}]} for a, i in apps]}))

    def test_an_app_beside_this_one(self):
        self.beside(("accounting", feeds.FEED), ("mail", "mail-push.v1"), ("assets", feeds.FEED), ("sites", feeds.FEED), linked=("sites",))
        self.answers["http://accounting:2"] = {"schema": "calendar.v1", "he": "הנהלת חשבונות", "en": "Accounting", "events": [
            {"key": "annual-2026", "title": "דוח שנתי", "start": "2026-12-31", "all_day": True, "path": "reports"}]}
        self.look(0)
        self.assertEqual(self.asked, ["http://accounting:2", "http://assets:2", "http://meet.vps1:9003"],
                         "only those that say they have a calendar, and run here")
        z = dt.timezone.utc
        got = self.store.span(dt.datetime(2026, 12, 30, tzinfo=z), dt.datetime(2027, 1, 2, tzinfo=z), "from-accounting")
        self.assertEqual([(e["title"], e["link"]) for e in got], [("דוח שנתי", "/go/accounting/reports")])
        self.answers["http://accounting:2"] = feeds.Away("off")           # it is stopped: the app after it is still asked,
        self.answers["http://assets:2"] = {**DOC, "he": "נכסים", "en": "Assets"}     # and one that had none is asked again soon
        self.look(feeds.EVERY)
        self.assertEqual(self.asked[3:], ["http://accounting:2", "http://assets:2", "http://meet.vps1:9003"])
        self.assertIn("from-assets", [c["id"] for c in self.store.calendars()])
        self.assertIn("from-accounting", [c["id"] for c in self.store.calendars()])

    def test_a_client_s_dgo_has_its_own_apps_calendars(self):
        self.beside(("accounting", feeds.FEED))
        self.look(0, self.of("a-client"))
        self.assertEqual(self.asked, ["http://accounting:2"])

    def test_an_app_without_one_is_let_be(self):
        self.answers.clear()
        self.look(0)
        self.look(feeds.EVERY)
        self.assertEqual((len(self.asked), len(self.store.calendars())), (1, 3))
        self.look(feeds.NO_CALENDAR)
        self.assertEqual(len(self.asked), 2)
        self.given("vps1", "meet", "c2")                       # its DGO took a new commit: it may have one now
        self.answers["http://meet.vps1:9003"] = DOC
        self.look(feeds.NO_CALENDAR + 15)
        self.assertEqual(len(self.rows()), 2)

    def test_an_app_that_no_longer_has_one(self):
        self.look(0)
        self.answers["http://meet.vps1:9003"] = feeds.Closed("HTTP 401")   # who asks is not known: nothing said about a calendar
        self.assertIn("HTTP 401", self.look(feeds.EVERY))
        self.look(feeds.EVERY + 2 * feeds.GONE)
        self.assertEqual(len(self.rows()), 2)
        self.answers.clear()
        at = 2 * feeds.EVERY + 2 * feeds.GONE
        self.look(at)
        self.assertEqual(len(self.rows()), 2, "not at the first answer")
        self.look(at + feeds.GONE)
        self.assertNotIn("from-meet-vps1", [c["id"] for c in self.store.calendars()])

    def test_an_app_that_does_not_know_who_asks_and_has_none(self):
        self.answers["http://meet.vps1:9003"] = feeds.Closed("HTTP 401")
        self.assertEqual(self.look(0), "")
        self.look(feeds.EVERY)
        self.assertEqual(len(self.asked), 1)

    def test_an_office_by_its_other_name(self):
        (self.dir / "herd.offices.json").write_text(json.dumps(
            {"offices": {"hp-laptop": {}, "dell": {"aliases": ["portable-ubuntu"]}}}))
        self.given("portable-ubuntu", "meet")
        self.look(0)
        self.assertEqual(self.asked, ["http://meet.portable-ubuntu:9003"])

    def test_a_tile_no_longer_given(self):
        self.look(0)
        row = self.dir / "remote.vps1.meet.json"
        text = row.read_text()
        row.unlink()
        self.look(100)
        row.write_text(text)                                   # the registry was being written: nothing is lost
        self.look(200)
        row.unlink()
        self.look(300)
        self.look(300 + feeds.GONE - 1)
        self.assertEqual(len(self.rows()), 2)
        self.look(300 + feeds.GONE)
        self.assertNotIn("from-meet-vps1", [c["id"] for c in self.store.calendars()])


class Asking(unittest.TestCase):
    """What the other side can answer."""

    def test_answers(self):
        said = {}

        class App(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                code, text, head = said[self.path]
                self.send_response(code)
                for k, v in head.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(text.encode())

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        said["/in"] = (200, json.dumps(DOC), {})
        for got, want in (((200, json.dumps(DOC), {}), DOC), ((200, "<!doctype html>", {}), None), ((200, "[]", {}), None),
                          ((200, '{"schema": "flow.v1"}', {}), None), ((404, "", {}), None),
                          ((302, "", {"Location": base + "/in"}), None)):          # a sign-in page is never followed
            said[feeds.WELL_KNOWN] = got
            self.assertEqual(feeds.Feeds._ask(base), want, got)
        for code, head, kind in ((500, {}, OSError), (502, {}, feeds.Away), (401, {}, feeds.Closed), (403, {}, feeds.Closed),
                                 (404, {"X-Dgo-Door": "no-app"}, OSError)):     # the door's own 404, while it reads its table
            said[feeds.WELL_KNOWN] = (code, "", head)
            with self.assertRaises(OSError) as e:
                feeds.Feeds._ask(base)
            self.assertIs(type(e.exception), kind)
        with self.assertRaises(feeds.Away):
            feeds.Feeds._ask("http://127.0.0.1:1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
