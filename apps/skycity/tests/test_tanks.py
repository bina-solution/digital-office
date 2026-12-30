"""test_tanks.py — what the DGO has and how much of it is taken, as its apps say it (tanks.py, msg 9469), no network.

    python3 apps/skycity/tests/test_tanks.py
"""
import io
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import giving  # noqa: E402
import tanks  # noqa: E402

PC = {"id": "hp-laptop", "he": "המחשב הלבן", "s": "ok", "path": "/c/local", "holds": [{"k": "memory", "he": "זיכרון", "unit": "byte", "of": 100, "in": 40}, {"k": "disk", "he": "אחסון", "unit": "byte", "of": 100, "in": 900}]}


def said(*rows) -> bytes:
    return json.dumps({"tanks": list(rows)}).encode()


class Gives:
    def __init__(self, known, whole=True):
        self.known, self.base, self.whole = {k: (v, 0, "") for k, v in known.items()}, {k: "http://" + k for k in known}, whole

    def look(self):
        return {}


class What(unittest.TestCase):
    def test_a_group_is_taken_as_it_is_and_never_over_its_brim(self):
        g = tanks.groups(said(PC))[0]
        self.assertEqual((g["id"], g["en"], g["path"], [t["in"] for t in g["holds"]]), ("hp-laptop", "המחשב הלבן", "/c/local", [40, 100]))

    def test_no_end_and_not_said_are_two_things(self):
        rows = [{"k": "credit", "he": "קרדיט", "unit": "percent", "of": of, "in": held, "left": True} for of, held in ((None, None), (100, None), (100, 5), (None, 0))]
        got = tanks.groups(said({**PC, "holds": rows}))[0]["holds"]
        self.assertEqual([(t["of"], t["in"], t["left"]) for t in got], [(None, None, True), (100, None, True), (100, 5, True), (None, 0, True)])

    def test_what_is_no_group_and_no_tank_is_left_out(self):
        bad = [{**PC, "id": "../x"}, {**PC, "s": "fine"}, {**PC, "he": " "}, PC, PC, 7, {**PC, "id": "b", "holds": [{"k": "x"}, {**PC["holds"][0], "unit": "elephant"}, {**PC["holds"][0], "of": float("1e400"), "in": True}], "path": "http://evil"}]
        got = tanks.groups(json.dumps({"tanks": bad}).encode())
        self.assertEqual([g["id"] for g in got], ["hp-laptop", "b"])
        self.assertEqual(([(t["of"], t["in"]) for t in got[1]["holds"]], "path" in got[1]), ([(None, None)], False))
        for raw in (b"", b"[]", b"<html>", b'{"tanks": 5}', b'{"tanks": null}'):
            self.assertEqual(tanks.groups(raw), [])


class Who(unittest.TestCase):
    def ask(self, known, answers, whole=True):
        def open_(req, timeout):
            got = answers[req.full_url]
            if isinstance(got, Exception):
                raise got
            return io.BytesIO(got)
        return tanks.Tanks(Gives(known, whole), open_)

    def test_every_app_that_has_some_is_asked_and_no_other(self):
        t = self.ask({"computers": {"tanks": "/t"}, "bina.hp": {"tanks": "/t"}, "drive": {"pieces": []}}, {"http://computers/t": said(PC), "http://bina.hp/t": said({**PC, "id": "credit-x"})})
        got = t.look()
        self.assertEqual({(g["id"], g["app"]) for g in got["tanks"]}, {("hp-laptop", "computers"), ("credit-x", "bina.hp")})
        self.assertFalse(got["asking"])

    def test_the_first_who_asks_waits_for_all_of_them_also_when_one_answers_at_once(self):
        """The round is let go of only once one app has answered; the other takes a moment more, and is still in the first answer."""
        t = self.ask({"a": {"tanks": "/t"}, "b": {"tanks": "/t"}}, {"http://a/t": said(PC), "http://b/t": said({**PC, "id": "credit-x"})})
        quick, start = t.open, threading.Thread.start

        def open_(req, timeout):
            if req.full_url == "http://b/t":
                time.sleep(0.1)
            return quick(req, timeout)

        def go(thread):
            start(thread)
            until = time.monotonic() + 5
            while thread.name == "tanks" and not t.known and time.monotonic() < until:
                time.sleep(0.001)
        t.open = open_
        with mock.patch.object(threading.Thread, "start", go):
            got = t.look()
        self.assertEqual((sorted(g["id"] for g in got["tanks"]), got["asking"]), (["credit-x", "hp-laptop"], False))

    def test_two_that_speak_of_one_thing_are_one_and_the_fuller_word_stands(self):
        less = {**PC, "holds": PC["holds"][:1]}
        got = self.ask({"a": {"tanks": "/t"}, "b": {"tanks": "/t"}}, {"http://a/t": said(less), "http://b/t": said(PC)}).look()["tanks"]
        self.assertEqual([(g["app"], len(g["holds"])) for g in got], [("b", 2)])

    def test_one_that_does_not_answer_takes_nobody_with_it_and_its_old_word_ends(self):
        t = self.ask({"a": {"tanks": "/t"}, "b": {"tanks": "/t"}}, {"http://a/t": said(PC), "http://b/t": OSError("down")})
        got = t.look()
        self.assertEqual(([g["app"] for g in got["tanks"]], got["asking"]), (["a"], True))
        t.known["a"] = (time.monotonic() - tanks.OLD - 1, t.known["a"][1])
        t.at = time.monotonic()
        self.assertEqual(t.look()["tanks"], [])

    def test_the_address_is_under_well_known(self):
        one = {"schema": "world.v1", "tanks": "/.well-known/world-tanks.json"}
        self.assertEqual((giving.now(one, "tanks"), giving.now(one), giving.now({**one, "tanks": "/api/secret"}, "tanks")), ("/.well-known/world-tanks.json", "", ""))


if __name__ == "__main__":
    unittest.main()
