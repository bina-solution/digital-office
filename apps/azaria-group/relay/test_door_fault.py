#!/usr/bin/env python3
"""test_door_fault — a «לא הגיע לספק» files its own bug (DGO-3627, the owner's msg 5679: «תדווח באג כשזה קורה זה מאוד
חמור»). From 21:57Z on 2026-12-17 every «@opus» failed on the door's cold start, and nothing in the office filed it: he
saw it in the group first. One Plane item per reason per day, a comment per repeat, the line names the item — and a
Plane that does not answer never holds back the line.

    python3 -m unittest apps/azaria-group/relay/test_door_fault.py      (or from this folder: python3 -m unittest test_door_fault)
"""
import os
import sys
import time
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import commands      # noqa: E402
import desk          # noqa: E402
import route         # noqa: E402
from test_route import WITH_CLAUDE, Bot, Ctx, Door, Redis, fresh, record, take   # noqa: E402
from test_desk import GROUP  # noqa: E402

# the door's words on 2026-12-17 22:36Z (the relay's log), on two messages
NO_MODEL = ('the agent door: HTTP 502 {"error":"nothing was sent: the model Opus 5.5 could not be set (no «Model: …» '
            'button by the composer) — nothing was sent on another; the text was taken back out of the New page\'s '
            'composer","code":"not-sent","id":"pending-10c44841-ad89-42c1-baed-66f164ed5bb2"}')
NO_MODEL_2 = NO_MODEL.replace("pending-10c44841-ad89-42c1-baed-66f164ed5bb2", "pending-77322bf1-a7b9-4963-a595-7e461156a2a5")
DAY = 1797552000.0                      # 2026-12-18 00:00:00Z


class Plane:
    """Plane as commands.Plane answers: find by identity, create, comment — in memory."""

    def __init__(self, down=False):
        self.items, self.comments, self.down = [], [], down

    def project(self):
        return "p1"

    def find(self, ext, source="telegram"):
        if self.down:
            raise ConnectionError("Plane did not answer")
        return next((i for i in self.items if (i["external_source"], i["external_id"]) == (source, ext)), None)

    def call(self, path, body=None, timeout=20):
        if path == "/projects/p1/issues/":
            item = dict(body, id="i%d" % (len(self.items) + 1), sequence_id=3700 + len(self.items))
            self.items.append(item)
            return item
        self.comments.append((path, body["comment_html"]))
        return {"id": "c%d" % len(self.comments)}


class FiledWhereTheOfficeWorks(unittest.TestCase):
    """DGO-3822: Examplen's office has no DGO project — its «@opus» fault (2026-12-19 23:30:56Z) was «not filed in full (no
    Plane project DGO)», and its work is in GEN (GEN-31)."""

    EXAMPLEN = [{"id": "m", "identifier": "MEET", "created_at": "2026-12-04T13:32:10.730421+02:00"},
            {"id": "g", "identifier": "GEN", "created_at": "2026-12-02T19:15:17.050904+02:00"}]

    def setUp(self):
        route._FAULTS.clear()

    def plane(self, rows):
        p = commands.Plane()
        p.call = lambda path, body=None, timeout=20: {"results": rows} if path == "/projects/" else (
            dict(body, id="i1", sequence_id=31) if path.endswith("/issues/") else None)
        return p

    def test_an_office_without_dgo_files_in_its_own_first_project_and_says_its_ref(self):
        p = self.plane(self.EXAMPLEN)
        p.find = lambda ext, source="telegram": None
        with unittest.mock.patch.object(commands, "PROJECT", "DGO"), \
                unittest.mock.patch.object(commands, "PROJECT_DECLARED", False):
            self.assertEqual(route.fault_item("opus", NO_MODEL, 127, lambda: DAY, p), "GEN-31")
        self.assertEqual((p.pid, p.ident), ("g", "GEN"))

    def test_dgo_where_the_office_has_it(self):
        p = self.plane(self.EXAMPLEN + [{"id": "d", "identifier": "DGO", "created_at": "2026-12-09T00:00:00+02:00"}])
        with unittest.mock.patch.object(commands, "PROJECT", "DGO"), \
                unittest.mock.patch.object(commands, "PROJECT_DECLARED", False):
            self.assertEqual((p.project(), p.ident), ("d", "DGO"))

    def test_a_project_the_office_names_is_the_only_one(self):
        p = self.plane(self.EXAMPLEN)
        with unittest.mock.patch.object(commands, "PROJECT", "OPS"), \
                unittest.mock.patch.object(commands, "PROJECT_DECLARED", True):
            with self.assertRaises(RuntimeError):
                p.project()

    def test_a_page_of_the_list_is_no_ground_for_the_oldest(self):
        p = self.plane(self.EXAMPLEN)
        p.call = lambda path, body=None, timeout=20: {"results": self.EXAMPLEN, "next_page_results": True}
        with unittest.mock.patch.object(commands, "PROJECT", "DGO"), \
                unittest.mock.patch.object(commands, "PROJECT_DECLARED", False):
            with self.assertRaises(RuntimeError):
                p.project()
        p.call = lambda path, body=None, timeout=20: {"results": self.EXAMPLEN, "next_page_results": False}
        with unittest.mock.patch.object(commands, "PROJECT", "DGO"), \
                unittest.mock.patch.object(commands, "PROJECT_DECLARED", False):
            self.assertEqual((p.project(), p.ident), ("g", "GEN"))


class OneItemPerReason(unittest.TestCase):
    def setUp(self):
        route._FAULTS.clear()            # what the relay remembers of its day is no other test's

    def test_a_repeat_names_its_item_at_once_however_slow_plane_is(self):
        p = Plane()
        route.fault_item("opus", NO_MODEL, 9240, lambda: DAY, p)
        find = p.find
        p.find = lambda ext, source="telegram": time.sleep(3) or find(ext, source)
        t0 = time.monotonic()
        self.assertEqual(route.fault_item("opus", NO_MODEL_2, 9244, lambda: DAY, p), "DGO-3700")
        self.assertLess(time.monotonic() - t0, 2)

    def test_an_item_filed_after_its_line_went_out_is_named_by_the_next(self):
        p = Plane()
        find = p.find
        p.find = lambda ext, source="telegram": time.sleep(0.4) or find(ext, source)
        self.assertEqual(route.fault_item("opus", NO_MODEL, 9240, lambda: DAY, p, wait=0.05), "")
        for _ in range(100):
            if route._FAULTS:
                break
            time.sleep(0.05)
        self.assertEqual(route.fault_item("opus", NO_MODEL_2, 9244, lambda: DAY, Plane(down=True)), "DGO-3700")

    def test_the_first_fault_opens_an_item_with_the_doors_words_and_the_message(self):
        p = Plane()
        self.assertEqual(route.fault_item("opus", NO_MODEL, 5697, lambda: DAY + 3600, p), "DGO-3700")
        (item,), = [p.items]
        self.assertEqual(item["external_source"], "door-fault")
        self.assertTrue(item["external_id"].startswith("door-fault:2026-12-18:"))
        self.assertIn("«@opus» לא הגיע לספק", item["name"])
        self.assertIn("no «Model: …» button", item["name"])
        self.assertIn("5697", item["description_html"])
        self.assertIn("01:00:00Z", item["description_html"])
        self.assertEqual(item["priority"], "urgent")

    def test_the_same_fault_on_another_message_is_a_comment_never_a_second_item(self):
        p = Plane()
        a = route.fault_item("opus", NO_MODEL, 5697, lambda: DAY + 60, p)
        b = route.fault_item("opus", NO_MODEL_2, 5699, lambda: DAY + 120, p)
        self.assertEqual((a, b, len(p.items)), ("DGO-3700", "DGO-3700", 1))
        (path, html), = p.comments
        self.assertEqual(path, "/projects/p1/issues/i1/comments/")
        self.assertIn("5699", html)

    def test_another_reason_or_another_day_is_its_own_item(self):
        p = Plane()
        route.fault_item("opus", NO_MODEL, 5697, lambda: DAY, p)
        route.fault_item("opus", "the agent door: HTTP 409 not-focused", 5698, lambda: DAY, p)
        route.fault_item("opus", NO_MODEL, 5800, lambda: DAY + 86400, p)
        self.assertEqual(len(p.items), 3)
        self.assertEqual(p.comments, [])

    def test_a_plane_that_does_not_answer_gives_no_item_and_never_raises(self):
        self.assertEqual(route.fault_item("opus", NO_MODEL, 5697, lambda: DAY, Plane(down=True)), "")

    def test_a_slow_plane_never_holds_the_line_past_its_wait(self):
        class Slow(Plane):
            def find(self, ext, source="telegram"):
                time.sleep(2)
                return None
        t0 = time.monotonic()
        self.assertEqual(route.fault_item("opus", NO_MODEL, 5697, lambda: DAY, Slow(), wait=0.3), "")
        self.assertLess(time.monotonic() - t0, 1.5)

    def test_a_comment_that_fails_still_names_the_item_it_found(self):
        p = Plane()
        route.fault_item("opus", NO_MODEL, 5697, lambda: DAY, p)

        def broken(path, body=None, timeout=20):
            raise ConnectionError("Plane 503")
        p.call = broken
        self.assertEqual(route.fault_item("opus", NO_MODEL_2, 5699, lambda: DAY, p), "DGO-3700")

    def test_the_title_is_the_doors_own_sentence(self):
        p = Plane()
        route.fault_item("opus", NO_MODEL, 5697, lambda: DAY, p)
        self.assertIn("Opus 5.5 could not be set", p.items[0]["name"])
        self.assertNotIn('"code"', p.items[0]["name"])

    def test_the_reason_keeps_the_words_and_drops_what_changes(self):
        self.assertEqual(route.fault_reason(NO_MODEL), route.fault_reason(NO_MODEL_2))
        self.assertIn("could not be set", route.fault_reason(NO_MODEL))
        self.assertNotIn("10c44841", route.fault_reason(NO_MODEL))

    def test_every_wording_of_one_fault_is_one_reason_and_another_fault_is_not(self):
        door = 'the agent door: HTTP 502 {"error":"nothing was sent: %s'
        model = [route.fault_reason(door % t) for t in (     # the HP's own lines, 2026-12-23..27 (DGO-4151)
            'the model Opus 5.6 could not be set (Error: atspi_error: timeout from dbind (1)) — nothing was sent on another","code":"not-sent"}',
            'the model Opus 5.5 could not be set (no «Model: …» button by the composer) — nothing was sent on another; the te',
            'the model Opus 5.6 could not be set (TimeoutError: set_model ran out of its 20 s bef')]
        self.assertEqual(len(set(model)), 1, model)
        self.assertIn("could not be set", model[0])
        other = {route.fault_reason(door % t) for t in ("the app's file chooser did not open (Ctrl+U)\"}",
                                                        'a dialog is up over the app («Need more usage?») — nothing clicked"}')}
        self.assertEqual(len(other | set(model)), 3)


class TheLineNamesTheItem(unittest.TestCase):
    """The whole route, as msg 5697 went: the door refuses the cold start; the line he reads names the bug."""

    def setUp(self):
        self.r = Redis()
        fresh()

    def test_a_refused_start_says_its_bug(self):
        door, p = Door(WITH_CLAUDE), Plane()

        def call(method, path, body=None):
            if (method, path) == ("POST", "/v1/sessions"):
                raise ConnectionError(NO_MODEL)
            return door(method, path, body)
        bot = Bot()
        with unittest.mock.patch.object(commands, "Plane", lambda: p):
            take(self.r, record(self.r, 5697, "/opus ועכשו ?"), Ctx(self.r, call, bot))
        (msg, said), = bot.said
        self.assertIn("לא הגיע לספק", said)
        self.assertIn("הבאג: DGO-3700.", said)
        self.assertEqual(len(p.items), 1)
        self.assertEqual(desk.load(self.r, GROUP, 5697)["state"], "failed")

    def test_a_providers_limit_is_said_and_files_nothing(self):
        door, p = Door(WITH_CLAUDE), Plane()

        def call(method, path, body=None):
            if (method, path) == ("POST", "/v1/sessions"):
                raise ConnectionError("You've hit your weekly limit · resets Dec 23, 6am (UTC)")
            return door(method, path, body)
        bot = Bot()
        with unittest.mock.patch.object(commands, "Plane", lambda: p):
            take(self.r, record(self.r, 5745, "/opus ועכשו ?"), Ctx(self.r, call, bot))
        (msg, said), = bot.said
        self.assertNotIn("הבאג", said)
        self.assertEqual(p.items, [])


if __name__ == "__main__":
    unittest.main()
