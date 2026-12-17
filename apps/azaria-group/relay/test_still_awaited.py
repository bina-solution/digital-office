#!/usr/bin/env python3
"""The request the relay's status says waits on the session (`awaiting`) is asked of the desk, not of the stream alone
(DGO-2790), without Telegram, redis or a door:
    python3 apps/azaria-group/relay/test_still_awaited.py
Measured on Examplen 2026-12-03: msg 29 answered in msg 31 and dropped at 19:01Z, msg 31 never on the stream, and the page
said «משהו מחכה» on msg 29 for hours."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import relay_group     # noqa: E402

GROUP = "-1005661411437"


class Desk:
    """The desk's two names still_awaited reads: OPEN and load."""
    OPEN = ("received", "working")

    def __init__(self, rec=None, error=None):
        self.rec, self.error, self.asked = rec, error, []

    def load(self, r, chat_id, message_id):
        self.asked.append((chat_id, message_id))
        if self.error:
            raise self.error
        return self.rec


def awaited(rec=None, error=None, doc=None, chat_id=GROUP):
    d = Desk(rec, error)
    with mock.patch.object(relay_group, "desk", d):
        got = relay_group.still_awaited(object(), {"awaiting": {"msg": 29, "since": "2026-12-03T19:00:41Z"}}
                                        if doc is None else doc, chat_id)
    return got, d.asked


class StillAwaitedTests(unittest.TestCase):
    def test_nothing_awaited_is_not_asked(self):
        self.assertEqual(awaited(doc={"awaiting": None}), (False, []))

    def test_open_and_unanswered_still_waits(self):
        got, asked = awaited({"state": "working", "answers": []})
        self.assertTrue(got)
        self.assertEqual(asked, [(GROUP, 29)])

    def test_an_answer_the_stream_never_showed_ends_the_wait(self):
        # Examplen's msg 29: dropped on the desk with msg 31 as its answer, and no echo of msg 31 on the stream
        self.assertFalse(awaited({"state": "dropped", "answers": [31]})[0])

    def test_answered_but_still_open_ends_the_wait(self):
        self.assertFalse(awaited({"state": "working", "answers": [31]})[0])

    def test_closed_or_done_ends_the_wait(self):
        for state in ("done", "closed", "dropped"):
            self.assertFalse(awaited({"state": state, "answers": []})[0], state)

    def test_a_record_the_desk_no_longer_has_ends_the_wait(self):
        self.assertFalse(awaited(None)[0])

    def test_a_ledger_that_refuses_decides_nothing(self):
        self.assertTrue(awaited(error=ConnectionError("redis refused: OOM"))[0])

    def test_a_lost_connection_is_the_loops_to_reconnect(self):
        with self.assertRaises(ConnectionError):
            awaited(error=ConnectionError("redis: connection reset"))

    def test_no_desk_or_no_group_decides_nothing(self):
        self.assertTrue(awaited(chat_id="")[0])
        with mock.patch.object(relay_group, "desk", None):
            self.assertTrue(relay_group.still_awaited(object(), {"awaiting": {"msg": 29}}, GROUP))


if __name__ == "__main__":
    unittest.main()
