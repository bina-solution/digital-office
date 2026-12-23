#!/usr/bin/env python3
"""The channel's one grader (server/grade.py) grades the group the way a health round needs it — what
`./dgo azaria-group status` and `./dgo telegram channel status` print (DGO-2501, DGO-2504):
    python3 apps/azaria-group/test_grade.py
The case that made it: 2026-11-23…25, the relay refused every message for two days with «the composer is not empty»
and nothing the office's health check reads said so."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "server"))
import grade as channel     # noqa: E402  (it was apps/telegram/channel.py)

NOW = 1_800_000_000.0


def iso(t):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


ACCOUNT = {"connected": True, "reason": "", "me": {"id": 1, "name": "ED"}, "flow": {"error": ""}}


def relay(**kw):
    doc = {"chat": "Bina Solutions Main", "chat_id": "-100", "since": iso(NOW - 86400), "at": iso(NOW - 20),
           "session": "local_new", "kept": True, "last_in": {"id": "1-0", "msg": 1640, "at": iso(NOW - 600)},
           "last_delivered": {"id": "1-0", "msg": 1640, "at": iso(NOW - 590)},
           "last_reply": {"msg": 1641, "to": 1640, "at": iso(NOW - 500)}, "refusing": None, "renewals": [],
           "desk": {"open": 24, "due_now": 3, "unanswered": 2, "overdue": 18, "oldest_days": 15.0,
                    "done_unconfirmed": 4, "at": iso(NOW - 100)}}
    doc.update(kw)
    return doc


class GradeTests(unittest.TestCase):

    def test_a_working_channel_is_zero_and_says_the_desk(self):
        code, title, lines, _ = channel.grade(relay(), ACCOUNT, NOW)
        self.assertEqual((code, title), (0, "Bina Solutions Main"))
        text = "\n".join(lines)
        self.assertIn("24 open", text)
        self.assertIn("18 overdue", text)
        self.assertIn("connected as ED", text)

    def test_requests_working_a_day_with_nothing_new_are_named_not_graded(self):
        # DGO-3094 fix 3: which of his asks stand, how long, under which item — so whoever reads the status takes it
        dk = dict(relay()["desk"], stuck=12, stuck_named=[{"msg": 3412, "days": 3.2, "items": ["DGO-3061"]},
                                                          {"msg": 3500, "days": 1.1, "items": []}])
        code, _, lines, facts = channel.grade(relay(desk=dk), ACCOUNT, NOW)
        self.assertEqual(code, 0, "named, not a problem of the channel's")
        text = "\n".join(lines)
        self.assertIn("12 «working» with nothing new for over a day: msg 3412 (3.2 d, DGO-3061); msg 3500 (1.1 d)"
                      " · and 10 more", text)
        self.assertIn("דלפק: 12 בקשות «בעבודה» בלי שום דבר חדש יותר מיום: msg 3412 (3.2 d, DGO-3061)",
                      "\n".join(facts["he"]))
        code, _, lines, _ = channel.grade(relay(), ACCOUNT, NOW)
        self.assertNotIn("nothing new", "\n".join(lines), "none stuck: no line")

    def test_the_two_deaf_days_are_a_one_with_the_refusal(self):
        why = 'HTTP 502 {"error":"nothing was sent: the composer is not empty'
        code, _, lines, facts = channel.grade(
            relay(refusing={"id": "2-0", "msg": 1601, "rounds": 214, "since": iso(NOW - 2 * 86400), "why": why},
                  last_delivered={"id": "0-1", "msg": 1600, "at": iso(NOW - 2 * 86400 - 60)}), ACCOUNT, NOW)
        self.assertEqual(code, 1)
        self.assertTrue(any("msg 1601" in p["text"] and "composer" in p["text"] for p in facts["problems"]))

    def test_the_screen_gets_its_own_words_and_no_id_http_or_json(self):
        # msg 2253: his screen printed «HTTP 409 {"error":…}» and a session id — the CLI's lines, word for word
        why = ('the agent door did not take the message: HTTP 409 {"error":"another call is driving the app right '
               'now; nothing was sent — send again when it ends","code":"locked"}')
        code, _, lines, facts = channel.grade(
            relay(session="local_13742024-a20b-4dc6-8bab-93a038c9fba2",
                  refusing={"id": "2-0", "msg": 2348, "rounds": 8, "since": iso(NOW - 780), "why": why},
                  renewals=[{"at": iso(NOW - 3600), "old": "local_a", "new": "local_b", "why": "full context"}]),
            ACCOUNT, NOW)
        self.assertEqual(code, 1)
        self.assertTrue(any("HTTP 409" in p["text"] for p in facts["problems"]), "the CLI keeps the door's own words")
        he = "\n".join(facts["he"] + [p["he"] for p in facts["problems"]])
        self.assertIn("Claude מקליד ברגע זה הודעה אחרת", he)
        self.assertIn("הודעה 2348", he)
        for raw in ("HTTP", "{", "local_", "session", "relay", "desk", "msg "):
            self.assertNotIn(raw, he)
        self.assertEqual(len(facts["he"]), len(lines), "one line of the screen for each line of the CLI")

    def test_a_short_refusal_is_shown_but_not_graded(self):
        code, _, lines, _ = channel.grade(
            relay(refusing={"id": "2-0", "msg": 1641, "rounds": 2, "since": iso(NOW - 60), "why": "busy"}), ACCOUNT, NOW)
        self.assertEqual(code, 0)
        self.assertTrue(any(x.startswith("refusing (short") for x in lines))

    def test_no_relay_status_is_down(self):
        code, _, _, facts = channel.grade(None, ACCOUNT, NOW)
        self.assertEqual(code, 2)
        self.assertIn("not running", facts["problems"][0]["text"])

    def test_a_relay_that_stopped_writing_is_down(self):
        code, _, _, _ = channel.grade(relay(at=iso(NOW - 600)), ACCOUNT, NOW)
        self.assertEqual(code, 2)

    def test_a_disconnected_account_is_down(self):
        code, _, _, _ = channel.grade(relay(), {"connected": False, "reason": "session expired"}, NOW)
        self.assertEqual(code, 2)

    def test_a_request_waiting_an_hour_on_the_session_is_a_one(self):
        code, _, _, facts = channel.grade(relay(awaiting={"msg": 1650, "since": iso(NOW - 4000)}), ACCOUNT, NOW)
        self.assertEqual(code, 1)
        self.assertIn("still open with no answer", facts["problems"][0]["text"])

    def test_a_thanks_nobody_replied_to_is_not_a_silent_session(self):
        # the relay leaves `awaiting` empty for what is not an open request: the verb grades what the relay acts on
        code, _, _, _ = channel.grade(
            relay(last_delivered={"id": "1-0", "msg": 1650, "at": iso(NOW - 4000)},
                  last_reply={"msg": 1641, "to": 1640, "at": iso(NOW - 5000)}, awaiting=None), ACCOUNT, NOW)
        self.assertEqual(code, 0)

    def test_a_relay_silent_three_minutes_is_down(self):
        self.assertEqual(channel.grade(relay(at=iso(NOW - 80)), ACCOUNT, NOW)[0], 0, "inside its minute and the grace")
        # DGO-3822: a status that missed its minute is no ✅ — Examplen's read «works» at 2 minutes, its relay stopped
        code, _, _, facts = channel.grade(relay(at=iso(NOW - 170)), ACCOUNT, NOW)
        self.assertEqual(code, 1)
        self.assertIn("missed its minute", facts["problems"][0]["text"])
        self.assertEqual(channel.grade(relay(at=iso(NOW - 190)), ACCOUNT, NOW)[0], 2, "v040-218: red within 3 min")

    def test_a_relay_that_said_it_waits_is_not_down(self):
        code, _, _, _ = channel.grade(relay(at=iso(NOW - 500), next_write_by=iso(NOW + 100)), ACCOUNT, NOW)
        self.assertEqual(code, 0, "a refused round's pause, announced, is not a stopped relay")
        code, _, _, _ = channel.grade(relay(at=iso(NOW - 900), next_write_by=iso(NOW - 300)), ACCOUNT, NOW)
        self.assertEqual(code, 2, "past its own promise by more than the margin")

    def test_a_session_still_a_promise_after_its_renewal_is_down(self):
        # DGO-2613: «✅ works» for four hours while the session was a promise whose start had failed
        P = "pending-fb2d8026-6822-47dd-a1c5-5e0dad12f5c1"
        ren = [{"at": iso(NOW - 4 * 3600), "old": "local_2d416f1d", "new": P, "why": "refused"}]
        code, _, _, facts = channel.grade(relay(session=P, renewals=ren), ACCOUNT, NOW)
        self.assertEqual(code, 2)
        self.assertIn("still a promise", facts["problems"][0]["text"])
        fresh = [dict(ren[0], at=iso(NOW - 120))]
        self.assertEqual(channel.grade(relay(session=P, renewals=fresh), ACCOUNT, NOW)[0], 0,
                         "a promise two minutes old is a door at its cap, starting")
        self.assertEqual(channel.grade(relay(renewals=ren), ACCOUNT, NOW)[0], 0, "the session it became works")
        self.assertEqual(channel.grade(relay(session=P, since=iso(NOW - 3600)), ACCOUNT, NOW)[0], 2,
                         "a relay restarted since keeps no renewals: still a promise an hour after its start")
        self.assertEqual(channel.grade(relay(session=P, since=iso(NOW - 60)), ACCOUNT, NOW)[0], 0)

    def test_renewals_that_took_nothing_are_a_one(self):
        code, _, _, facts = channel.grade(relay(unproven=3), ACCOUNT, NOW)
        self.assertEqual(code, 1)
        self.assertIn("door itself refuses", facts["problems"][0]["text"])

    def test_the_app_not_answering_is_a_one(self):
        code, _, _, _ = channel.grade(relay(), None, NOW)
        self.assertEqual(code, 1)

    def test_an_office_without_a_telegram_app_is_not_graded_on_an_account(self):
        code, _, lines, _ = channel.grade(relay(), None, NOW, account_known=False)
        self.assertEqual(code, 0)
        self.assertTrue(any(x.startswith("account: not graded") for x in lines))

    def test_the_canonical_op_shape_is_read_too(self):
        code, _, _, _ = channel.grade(relay(), {"ok": True, "op": "status", "data": ACCOUNT}, NOW)
        self.assertEqual(code, 0)

    def test_json_is_the_facts_with_a_grade(self):
        os.environ["RELAY_STATUS"] = json.dumps(relay())
        os.environ["ACCOUNT_STATUS"] = json.dumps(ACCOUNT)
        try:
            import io
            import contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = channel.main(["channel", "status", "--json"])
            doc = json.loads(buf.getvalue())
        finally:
            del os.environ["RELAY_STATUS"], os.environ["ACCOUNT_STATUS"]
        self.assertEqual(code, 0)
        self.assertEqual(doc["grade"], "ok")


def bot(**kw):
    doc = {"bot": "exampleuazariabot", "id": 900, "reads_all": True, "member": "administrator",
           "polled_at": iso(NOW - 10), "error": "", "conflict_until": "", "published": 3, "chats": [],
           "at": iso(NOW - 10)}
    doc.update(kw)
    return doc


class BotGradeTests(unittest.TestCase):
    """A group heard through the office's own bot (azg-201): the bot is graded, the account is not."""

    def grade(self, b, mode="all", account=None):
        return channel.grade(relay(source="bot"), account, NOW, account_known=False, bot=b, bot_matters=True,
                             mode=mode)

    def test_a_bot_that_hears_every_message_works_and_the_account_is_nobodys_business(self):
        code, _, lines, _ = self.grade(bot(), account={"connected": False, "reason": "logged out"})
        self.assertEqual(code, 0)
        self.assertIn("bot: @exampleuazariabot · administrator", "\n".join(lines))
        self.assertNotIn("account", "\n".join(lines))

    def test_no_reader_or_a_stopped_one_is_down(self):
        self.assertEqual(self.grade(None)[0], 2)
        self.assertEqual(self.grade(bot(at=iso(NOW - 600)))[0], 2)

    def test_another_reader_of_the_bot_or_no_token_is_down_with_its_words(self):
        code, _, lines, _ = self.grade(bot(error="another reader holds this bot — one reader per bot"))
        self.assertEqual(code, 2)
        self.assertIn("one reader per bot", "\n".join(lines))

    def test_privacy_on_waits_for_every_message_and_is_fine_for_addressed(self):
        code, _, lines, _ = self.grade(bot(reads_all=False, member="member"))
        self.assertEqual(code, 1)
        self.assertIn("/setprivacy", "\n".join(lines))
        self.assertEqual(self.grade(bot(reads_all=False, member="member"), mode="addressed")[0], 0)

    def test_a_bot_taken_out_of_the_group_is_down(self):
        self.assertEqual(self.grade(bot(member="kicked"))[0], 2)

    def test_a_409_waited_out_is_said_as_that_not_as_a_stopped_reader(self):
        # the second reader: the reader waits 30 min after a 409; a stale-first rule said «stopped?» after 3 min
        code, _, lines, _ = self.grade(bot(error="another reader holds this bot — one reader per bot",
                                           conflict_until=iso(NOW + 900), at=iso(NOW - 400)))
        self.assertEqual(code, 2)
        self.assertIn("one reader per bot", "\n".join(lines))
        self.assertNotIn("stopped?", "\n".join(lines))

    def test_a_membership_telegram_would_not_tell_waits(self):
        self.assertEqual(self.grade(bot(member="unknown: Bad Gateway"))[0], 1)


if __name__ == "__main__":
    unittest.main(verbosity=1)
