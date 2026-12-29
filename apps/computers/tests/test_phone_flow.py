"""what this office asked of a phone becomes events on `dgo:flow:phone`, once each, with nobody's number (DGO-4437).

    python3 apps/computers/tests/test_phone_flow.py
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import phone_flow  # noqa: E402


def row(at, op, what="", ok=True, code="", id=""):
    r = {"at": f"2026-12-27T10:00:{at:02d}Z", "who": "t", "op": op, "ok": ok}
    return {**r, **({"what": what} if what else {}), **({"code": code} if code else {}), **({"id": id} if id else {})}


class Herd:
    log, status = [], 200

    def computers(self):
        return [{"where": "local", "label": "x"}, {"where": "pc", "kind": "computer"}, {"where": "ph", "kind": "phone", "label": "הטלפון"}]

    def url(self, where, svc, path):
        return f"http://{svc}.{where}:9005/{path}"

    def _fetch(self, url, timeout):
        assert url == "http://phone.ph:9005/api/log?limit=200", url
        return self.status, ({"log": list(reversed(self.log))} if self.status == 200 else None), ""


class Flow(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path, self.herd, self.out = os.path.join(self.dir.name, "f.json"), Herd(), []
        self.flow = self.new()

    def new(self):
        return phone_flow.PhoneFlow(self.herd, lambda *a: self.out.append(a), self.path)

    def types(self):
        got, self.out[:] = [e[1] for e in self.out], []
        return got

    def test_history_is_not_news_and_an_act_is_told_once(self):
        self.herd.log = [row(1, "app.open", "com.waze")]
        self.flow.once()
        self.assertEqual(self.types(), [])
        self.herd.log.append(row(2, "app.ask", "music play"))
        self.flow.once()
        self.assertEqual(self.out, [("phone", "app.ask.done", "הטלפון: בקשה מיישום: music play",
                                     {"op": "app.ask", "ok": True, "at": "2026-12-27T10:00:02Z", "what": "music play"})])
        self.types()
        self.flow.once()
        self.new().once()                               # a restart
        self.assertEqual(self.types(), [])

    def test_a_phone_whose_log_was_empty_tells_its_first_act(self):
        self.flow.once()
        self.herd.log = [row(1, "navigate")]
        self.flow.once()
        self.assertEqual(self.types(), ["navigate.done"])

    def test_two_acts_of_one_second_read_apart_are_two(self):
        self.herd.log = [row(1, "app.ask", "music next")]
        self.flow.once()
        self.herd.log.append(row(1, "app.ask", "music next"))
        self.flow.once()
        self.flow.once()
        self.assertEqual(self.types(), ["app.ask.done"])

    def test_a_phone_that_slept_loses_nothing(self):
        self.flow.once()
        self.herd.status = 504
        self.herd.log = [row(3, "app.open", "com.waze")]
        self.flow.once()
        self.assertEqual(self.types(), [])
        self.herd.status = 200
        self.flow.once()
        self.assertEqual(self.types(), ["app.open.done"])

    def test_no_number_leaves_and_a_message_is_told_when_it_ended(self):
        self.flow.once()
        self.herd.log = [row(1, "sms.send", "+972500000000", False, "asked", "a.1")]
        self.flow.once()
        self.assertEqual(self.types(), [])
        self.herd.log = [row(4, "sms.send", "+972500000000", True, "", "a.1"), row(5, "call", "+972500000000", False, "declined"),
                         row(6, "sms.send", "+972500000000", False, "pending", "a.2"), row(7, "app.open", "05 00 (x)")]
        self.flow.once()
        self.assertNotIn("0000", json.dumps(self.out))
        self.assertNotIn("05 00", json.dumps(self.out))
        self.assertEqual(self.types(), ["sms.send.done", "call.failed", "sms.send.pending", "app.open.done"])

    def test_a_clock_that_went_back_does_not_silence_the_phone(self):
        self.herd.log = [row(50, "app.open", "com.waze")]
        self.flow.once()
        self.herd.log = [row(5, "tap", "1,1")]
        self.flow.once()
        self.herd.log.append(row(8, "navigate"))
        self.flow.once()
        self.assertEqual(self.types(), ["navigate.done"])

    def test_one_phones_bad_answer_does_not_make_the_others_act_told_twice(self):
        self.flow.once()
        self.herd.log = [row(1, "navigate")]
        two = self.herd.computers()
        self.herd.computers = lambda: [*two, {"where": "bad", "kind": "phone"}]
        for start in (lambda: self.flow, self.new):     # and after a restart
            with self.assertRaises(AssertionError):     # (the stand-in refuses the other phone's address)
                start().once()
        self.assertEqual(self.types(), ["navigate.done"])

    def test_the_hand_on_the_glass_is_not_an_event(self):
        self.flow.once()
        self.herd.log = [row(1, "tap", "10,20"), row(2, "screen"), row(3, "type", "4 תווים"), row(4, "contacts.find"), row(5, "give", "vps1")]
        self.flow.once()
        self.assertEqual(self.types(), [])


if __name__ == "__main__":
    unittest.main()
