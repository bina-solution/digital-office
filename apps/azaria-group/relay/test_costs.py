#!/usr/bin/env python3
"""A request's cost (costs.py, DGO-3507, msg 5002): the delta of its lane session's cost — no redis, no door.
    python3 apps/azaria-group/relay/test_costs.py"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file
import costs  # noqa: E402
import desk   # noqa: E402


class FakeRedis:
    def __init__(self):
        self.h = {}

    def cmd(self, *a):
        verb, key = a[0], a[1] if len(a) > 1 else None
        h = self.h.setdefault(key, {})
        if verb == "HSET":
            h[a[2]] = a[3]
            return 1
        if verb == "HGET":
            return h.get(a[2])
        if verb == "EXPIRE":
            return 1
        raise AssertionError("unexpected redis command %r" % (a,))


KEY = "-1001234567890:5002"
SID = "session-abc"


class TheDeltaOfASessionIsTheRequestsCost(unittest.TestCase):
    def test_note_takes_a_base_and_total_reads_the_session_now(self):
        r = FakeRedis()
        costs.note(r, KEY, SID, 1.25, 100.0)
        self.assertEqual(costs.total(r, KEY, lambda sid: 1.75), 0.5)

    def test_the_same_session_carrying_the_request_is_not_noted_twice(self):
        r = FakeRedis()
        costs.note(r, KEY, SID, 1.0, 100.0)
        costs.note(r, KEY, SID, 1.1, 200.0)      # a second tick on the same session: the base stays the first
        self.assertEqual(len(costs.entries(r, KEY)), 1)
        self.assertEqual(costs.entries(r, KEY)[0]["base"], 1.0)

    def test_freeze_closes_the_delta_at_the_moment_the_lane_left(self):
        r = FakeRedis()
        costs.note(r, KEY, SID, 1.0, 100.0)
        costs.freeze(r, KEY, SID, 1.4)
        # the session went on to spend a lot on the NEXT request: this request's cost stays 0.4
        self.assertEqual(costs.total(r, KEY, lambda sid: 9.0), 0.4)

    def test_two_sessions_on_one_request_add_up(self):
        r = FakeRedis()
        costs.note(r, KEY, "s1", 0.0, 1.0)
        costs.freeze(r, KEY, "s1", 0.2)
        costs.note(r, KEY, "s2", 1.0, 2.0)
        self.assertEqual(costs.total(r, KEY, lambda sid: 1.5 if sid == "s2" else 0.0), 0.7)

    def test_a_door_that_cannot_say_is_never_counted_as_free(self):
        r = FakeRedis()
        costs.note(r, KEY, SID, 1.0, 1.0)

        def say_not(sid):
            raise ConnectionError("no door")

        self.assertEqual(costs.total(r, KEY, say_not), 0.0)   # skipped, not negative, and no exception
        self.assertEqual(costs.total(r, KEY, lambda sid: None), 0.0)

    def test_attach_carries_usd_and_text_or_nothing(self):
        r = FakeRedis()
        self.assertEqual(costs.attach(r, KEY, lambda sid: 1.0), {})
        costs.note(r, KEY, SID, 1.0, 1.0)
        got = costs.attach(r, KEY, lambda sid: 1.0423)
        self.assertAlmostEqual(got["usd"], 0.0423, places=6)
        self.assertEqual(got["text"], "$0.0423")


class ARequestOnClaudeSaysSo(unittest.TestCase):
    """DGO-3507: a lane on Claude Desktop (`local_…`) — its door says no money — left every request with no cost."""
    CLAUDE = "local_54121aef-8dd3-4755-8013-6a39323d28d1"

    def test_a_claude_session_whose_door_says_no_money_is_kept_as_a_via_row(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, None, 1.0)
        costs.note(r, KEY, self.CLAUDE, None, 2.0)                       # the same session, not twice
        self.assertEqual(costs.entries(r, KEY), [{"session": self.CLAUDE, "via": "claude", "at": 1.0}])

    def test_another_session_with_no_money_is_still_not_noted(self):
        r = FakeRedis()
        costs.note(r, KEY, SID, None, 1.0)
        self.assertEqual(costs.entries(r, KEY), [])

    def test_attach_says_through_claude_in_the_dgos_language_and_never_a_price(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, None, 1.0)
        got = costs.attach(r, KEY, lambda sid: None)
        self.assertEqual(got["via"], "claude")
        self.assertNotIn("usd", got)
        self.assertIn(got["text"], (costs.VIA["he"]["claude"], costs.VIA["en"]["claude"]))
        self.assertEqual(costs.via_words("en")["claude"], "through Claude (subscription)")
        self.assertEqual(costs.via_words("en-us"), costs.VIA["en"])
        self.assertEqual(costs.via_words("fr"), costs.VIA["he"])

    def test_money_spent_on_a_priced_session_is_said_with_the_claude_part(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, None, 1.0)
        costs.note(r, KEY, SID, 1.0, 2.0)
        got = costs.attach(r, KEY, lambda sid: 1.25 if sid == SID else None)
        self.assertEqual(got["usd"], 0.25)
        self.assertTrue(got["text"].startswith("$0.2500 · "), got["text"])

    def test_a_pending_promise_of_a_claude_app_is_a_claude_row_too(self):
        r = FakeRedis()
        costs.note(r, KEY, "pending-97923934-7f91-4c5b-acb7-7070087b05f2", None, 1.0)
        self.assertEqual(costs.attach(r, KEY, lambda sid: None)["via"], "claude")

    def test_a_claude_row_is_never_charged_a_running_total_its_door_may_say_later(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, None, 1.0)
        self.assertEqual(costs.total(r, KEY, lambda sid: 7.5), 0.0)

    def test_the_plane_comment_says_it_ran_through_claude(self):
        rec = {"message_id": 5209, "cost": {"via": "claude", "text": costs.VIA["he"]["claude"]}}
        row = {"kind": "progress", "at": "2026-12-16T16:56:00Z", "text": "מהלך"}
        self.assertIn("עלות עד כה: דרך Claude (מנוי)", desk.one_comment(rec, row))


class ARequestOnClaudeIsPricedFromItsTokens(unittest.TestCase):
    """DGO-3630, msg 5683: «ביחס לטוקנים, למחיר של התוכנית ולכמות שמקבלים, אפשר לחשב את המחיר». The Claude door
    (usage-cost.mjs) says {usd: tokens at API list prices, plan: {…, per_api_usd}}: the request says both figures."""
    CLAUDE = "local_54121aef-8dd3-4755-8013-6a39323d28d1"
    PLAN = {"name": "Ultra", "month_usd": 200, "estimate": True, "why": "no-five-hour-limit", "per_api_usd": 0.05,
            "source": "https://claude.com/pricing", "quota_week_usd": 920}

    def door(self, usd, plan=None):
        return {"usd": usd, "plan": self.PLAN if plan is None else plan}

    def test_the_delta_of_the_tokens_and_its_share_of_the_plan(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, self.door(10.0), 1.0)
        got = costs.attach(r, KEY, lambda sid: self.door(12.5))
        self.assertNotIn("usd", got)                          # no money moved: the subscription is paid anyway
        self.assertEqual((got["api_usd"], got["sub_usd"]), (2.5, 0.125))
        self.assertEqual(got["plan"]["name"], "Ultra")
        self.assertNotIn("source", got["plan"])               # only PLAN_KEEP is kept on the row
        self.assertIn("$2.5000 לפי מחירון ה-API", got["text"])
        self.assertIn("$0.1250 מהמנוי", got["text"])
        self.assertIn("הערכה לפי Ultra $200 לחודש", got["text"])

    def test_with_no_rate_yet_the_share_is_said_as_not_measured(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, self.door(1.0, {}), 1.0)
        got = costs.attach(r, KEY, lambda sid: self.door(1.5, {}))
        self.assertEqual(got["api_usd"], 0.5)
        self.assertNotIn("sub_usd", got)
        self.assertIn("החלק מהמנוי עוד לא נמדד", got["text"])

    def test_freeze_keeps_the_plan_of_the_moment_the_lane_left(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, self.door(1.0), 1.0)
        costs.freeze(r, KEY, self.CLAUDE, self.door(3.0))
        later = dict(self.PLAN, per_api_usd=0.5)
        got = costs.attach(r, KEY, lambda sid: {"usd": 99.0, "plan": later})
        self.assertEqual((got["api_usd"], got["sub_usd"]), (2.0, 0.1))

    def test_a_promise_starts_from_nothing_and_counts_once_it_runs(self):
        r = FakeRedis()
        costs.note(r, KEY, "pending-97923934-7f91-4c5b-acb7-7070087b05f2", None, 1.0)
        self.assertEqual(costs.attach(r, KEY, lambda sid: None)["via"], "claude")
        self.assertEqual(costs.attach(r, KEY, lambda sid: self.door(0.75))["api_usd"], 0.75)

    def test_the_words_in_english_and_a_declared_plan(self):
        declared = {"name": "Max", "month_usd": 100, "estimate": False, "per_api_usd": 0.1}
        got = costs.words({"api_usd": 1.0, "sub_usd": 0.1, "plan": declared}, "en")
        self.assertEqual(got, "$1.0000 at API list prices · $0.1000 of the subscription (Max $100/month)")

    def test_an_items_total_sums_both_figures(self):
        import say_group
        recs = [{"holder": "DGO-1", "cost": {"api_usd": 1.0, "sub_usd": 0.05, "plan": self.PLAN}},
                {"holder": "DGO-1", "cost": {"api_usd": 2.0, "sub_usd": 0.10, "plan": self.PLAN}},
                {"holder": "DGO-2", "cost": {"api_usd": 9.0, "sub_usd": 9.0}}]
        got = say_group.item_total(recs, "DGO-1")
        self.assertIn("$3.0000 לפי מחירון ה-API", got)
        self.assertIn("$0.1500 מהמנוי", got)

    def test_a_release_with_no_figure_is_closed_by_the_sessions_next_request(self):
        # the second reader: a null at release (the door still reading the transcript) left the row open, and the
        # request was charged the lane's NEXT request's work
        r, nxt = FakeRedis(), "-1001234567890:5003"
        costs.note(r, KEY, self.CLAUDE, self.door(1.0), 1.0)
        costs.freeze(r, KEY, self.CLAUDE, None)
        costs.note(r, nxt, self.CLAUDE, self.door(3.0), 2.0)          # the next request begins at 3.0
        self.assertEqual(costs.attach(r, KEY, lambda sid: self.door(50.0))["api_usd"], 2.0)
        self.assertEqual(costs.attach(r, nxt, lambda sid: self.door(3.5))["api_usd"], 0.5)

    def test_the_last_rate_said_prices_a_row_whose_plan_had_none(self):
        r = FakeRedis()
        costs.note(r, KEY, self.CLAUDE, self.door(0.0), 1.0)
        costs.freeze(r, KEY, self.CLAUDE, self.door(1.0))
        costs.note(r, KEY, "local_other", self.door(0.0, {}), 2.0)
        got = costs.attach(r, KEY, lambda sid: self.door(1.0, {"name": "Ultra", "month_usd": 200}))
        self.assertEqual((got["api_usd"], got["sub_usd"]), (2.0, 0.1))

    def test_the_door_answer_reaches_the_desk_as_said(self):
        import relay_group
        self.assertEqual(costs.said(self.door(2.0))[0], 2.0)
        self.assertEqual(costs.said(1.5), (1.5, None))
        self.assertEqual(costs.said(True), (None, None))
        self.assertTrue(callable(relay_group.agent_cost))


class ThePlaneCommentCarriesTheCostSoFar(unittest.TestCase):
    def test_one_comment_adds_the_cost_line_when_the_relay_attributed_one(self):
        rec = {"message_id": 5002, "cost": {"usd": 0.5, "text": "$0.5000"}}
        row = {"kind": "progress", "at": "2026-12-16T15:30:00Z", "text": "מהלך"}
        self.assertIn("עלות עד כה: $0.5000", desk.one_comment(rec, row))

    def test_one_comment_without_a_cost_is_unchanged(self):
        rec = {"message_id": 5002}
        row = {"kind": "progress", "at": "2026-12-16T15:30:00Z", "text": "מהלך"}
        self.assertNotIn("עלות", desk.one_comment(rec, row))

    def test_one_comment_adds_what_the_whole_item_has_cost(self):
        # msg 5002: «העלות המצטברת למשימה» — the item's total beside the request's own figure
        rec = {"message_id": 5002, "holder": "DGO-3507", "cost": {"usd": 0.5, "text": "$0.5000"}}
        row = {"kind": "progress", "at": "2026-12-17T11:10:00Z", "text": "מהלך"}
        said = desk.one_comment(rec, row, "$1.2500 · דרך Claude (מנוי)")
        self.assertIn("עלות עד כה: $0.5000 · בכל DGO-3507: $1.2500 · דרך Claude (מנוי)", said)

    def test_the_items_total_stands_alone_when_the_request_has_no_cost_yet(self):
        rec = {"message_id": 5002, "holder": "DGO-3507"}
        row = {"kind": "progress", "at": "2026-12-17T11:10:00Z", "text": "מהלך"}
        self.assertIn("עלות עד כה בכל DGO-3507: $1.2500", desk.one_comment(rec, row, "$1.2500"))

    def test_the_items_total_is_never_the_same_figure_twice_nor_without_an_item(self):
        row = {"kind": "progress", "at": "2026-12-17T11:10:00Z", "text": "מהלך"}
        rec = {"message_id": 5002, "holder": "DGO-3507", "cost": {"usd": 0.5, "text": "$0.5000"}}
        self.assertNotIn("בכל", desk.one_comment(rec, row, "$0.5000"))
        self.assertNotIn("בכל", desk.one_comment({"message_id": 5002, "cost": rec["cost"]}, row, "$1.0000"))


class ACostNeverWritesBackAnOldRecord(unittest.TestCase):
    """DGO-3556: the relay read the open records, then asked each lane's cost of the door, then stored the copy it
    read — msg 4675's `desk block`, run in between, was overwritten and gone."""

    class Desk(FakeRedis):
        def cmd(self, *a):
            if a[0] == "HKEYS":
                return list(self.h.get(a[1], {}))
            return super().cmd(*a)

    def test_a_verb_run_while_the_window_asked_the_door_is_kept(self):
        import types
        import relay_group
        r = self.Desk()
        desk.store(r, desk.new_record({"chat_id": -100, "message_id": 4675, "text": "בקשה"}), event=False)
        stale = desk.load(r, -100, 4675)                            # the window's read
        again = desk.load(r, -100, 4675)                            # …a later window's, still without the cost
        fresh = desk.load(r, -100, 4675)                            # …and a lane's `desk block` meanwhile
        desk.store(r, desk.block(fresh, "כניסה אחת — https://console.example/#/m/bina-claude", "measured"),
                   event=False)
        saved = relay_group.costs
        relay_group.costs = types.SimpleNamespace(attach=lambda r_, key, ask: {"via": "claude", "text": "דרך Claude"})
        try:
            self.assertEqual(relay_group.attach_costs(r, [stale], "unused"), 1)
            self.assertEqual(relay_group.attach_costs(r, [again], "unused"), 0,
                             "the record as it is now already carries it: not written twice")
            gone = desk.new_record({"chat_id": -100, "message_id": 9, "text": "x"})   # pruned while the door was asked
            self.assertEqual(relay_group.attach_costs(r, [gone], "unused"), 0)
            self.assertIsNone(desk.load(r, -100, 9), "a record no longer there is not brought back")
        finally:
            relay_group.costs = saved
        now = desk.load(r, -100, 4675)
        self.assertEqual(now["cost"], {"via": "claude", "text": "דרך Claude"})
        self.assertTrue(desk.waits_on_him(now), "the block survives the cost")
        self.assertIn("waits on the owner", now["history"][-1].get("note", ""))


if __name__ == "__main__":
    unittest.main()
