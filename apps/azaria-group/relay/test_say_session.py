#!/usr/bin/env python3
"""A message say-group posts to the group is its session's (DGO-3498): a reply to it continues that session.
    python3 apps/azaria-group/relay/test_say_session.py
The group's case: msg 4941, a video the session of msg 4939 posted with `./dgo telegram say-group --attach`, was never
written to `dgo:desk:route-session`; the reply 4942 found no session (replied → None), the bot's message was refused
by `chosen`, and the reply fell to the answerer, which sat on «left-in-composer» for hours."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)

import say_group      # noqa: E402

GROUP = "-1001234567890"
SID = "session-5f748ad0-1111-2222-3333-444455556666"


class Store:
    """HSET / EXPIRE / HGET over one dict (say_group.remember_session)."""

    def __init__(self, down=False):
        self.h, self.ttl, self.down, self.closed = {}, {}, down, 0

    def cmd(self, op, *a):
        if self.down:
            raise ConnectionError("redis closed the connection")
        if op == "HSET":
            self.h.setdefault(a[0], {})[a[1]] = a[2]
            return 1
        if op == "EXPIRE":
            self.ttl[a[0]] = int(a[1])
            return 1
        if op == "HGET":
            return self.h.get(a[0], {}).get(a[1])
        raise AssertionError("unexpected redis command " + op)

    def close(self):
        self.closed += 1


class RememberSession(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.saved = (say_group.SAY_REDIS, os.environ.get("DSH_SESSION_ID"))
        say_group.SAY_REDIS = lambda: self.store
        os.environ["DSH_SESSION_ID"] = SID

    def tearDown(self):
        say_group.SAY_REDIS, sid = self.saved
        if sid is None:
            os.environ.pop("DSH_SESSION_ID", None)
        else:
            os.environ["DSH_SESSION_ID"] = sid

    def test_the_posted_message_is_its_sessions_with_the_routes_ttl(self):
        say_group.remember_session(GROUP, 4941)
        field = "%s:4941" % GROUP
        self.assertEqual(json.loads(self.store.h[say_group.ROUTE_SESSION][field]), {"sid": SID})
        self.assertEqual(self.store.ttl[say_group.ROUTE_SESSION], say_group.ROUTE_SESSION_TTL)
        self.assertEqual(say_group.ROUTE_SESSION, "dgo:desk:route-session")    # route.SESSION: the one key
        self.assertEqual(self.store.closed, 1)

    def test_a_run_by_hand_with_no_session_records_nothing(self):
        os.environ.pop("DSH_SESSION_ID", None)
        say_group.remember_session(GROUP, 4941)
        self.assertEqual(self.store.h, {})

    def test_a_lost_redis_is_never_the_reason_a_message_was_not_sent(self):
        say_group.SAY_REDIS = lambda: Store(down=True)
        say_group.remember_session(GROUP, 4941)                # raises nothing
        say_group.SAY_REDIS = None
        say_group.remember_session(GROUP, 4941)                # no redis declared: nothing, as before


if __name__ == "__main__":
    unittest.main()
