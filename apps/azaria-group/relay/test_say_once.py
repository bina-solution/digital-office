#!/usr/bin/env python3
"""The same words are said in the group once (say_group.Once, DGO-2810), without Telegram or redis:
    python3 apps/azaria-group/relay/test_say_once.py
The group's case: 2026-12-03 14:12:04, 14:12:37 and 14:13:35 — one reply three times (msgs 2954–2956), twice under the
same request, because a caller that got no answer in time under load ran the verb again."""
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import say_group     # noqa: E402

GROUP = "-1001234567890"


class Redis:
    """SET … NX EX, SET … EX, GET, DEL — over one dict, with the expiry each key was given."""

    def __init__(self, store=None, down=False):
        self.store = {} if store is None else store
        self.ttl, self.down, self.closed = {}, down, 0

    def cmd(self, op, *a):
        if self.down:
            raise ConnectionError("redis closed the connection")
        if op == "SET":
            key, value, rest = a[0], a[1], [str(x) for x in a[2:]]
            if "NX" in rest and key in self.store:
                return None
            self.store[key] = value
            if "EX" in rest:
                self.ttl[key] = int(rest[rest.index("EX") + 1])
            return "OK"
        if op == "GET":
            return self.store.get(a[0])
        if op == "DEL":
            return 1 if self.store.pop(a[0], None) is not None else 0
        raise AssertionError("unexpected redis command " + op)

    def close(self):
        self.closed += 1


class Mark(unittest.TestCase):

    def setUp(self):
        self.r = Redis()
        self.now = [1000.0]

    def once(self, text="עלה אצל דוגמה: כרטיס הגדרה בראש הדף", for_msg="2914", attach=""):
        return say_group.Once(GROUP, for_msg, text, attach, lambda: self.r, lambda: self.now[0])

    def test_the_first_send_goes_and_holds_its_place_for_two_minutes(self):
        a = self.once()
        self.assertEqual(a.begin(), ("go",))
        self.assertTrue(a.holding)
        self.assertEqual(list(self.r.ttl.values()), [say_group.SENDING_S])
        self.assertTrue(all(k.startswith("dgo:desk:said:") for k in self.r.store))

    def test_the_same_words_while_the_first_is_in_flight_are_not_sent(self):
        self.once().begin()
        self.now[0] += 33
        b = self.once()
        self.assertEqual(b.begin(), ("sending", 33))
        self.assertFalse(b.holding)
        b.failed()                                           # …and its leaving does not free the FIRST one's mark
        self.assertEqual(len(self.r.store), 1)

    def test_once_sent_the_same_words_answer_with_the_first_message_for_ten_minutes(self):
        a = self.once()
        a.begin()
        a.sent(2954)
        self.assertEqual(list(self.r.ttl.values()), [say_group.SAID_S])
        self.now[0] += 33
        self.assertEqual(self.once().begin(), ("said", "2954", 33))
        a.failed()                                           # sent: nothing frees it for a second send
        self.assertEqual(self.once().begin(), ("said", "2954", 33))

    def test_a_send_that_failed_is_free_to_be_tried_again_at_once(self):
        a = self.once()
        a.begin()
        a.failed()
        self.assertEqual(self.r.store, {})
        self.assertEqual(self.once().begin(), ("go",))

    def test_other_words_another_request_or_another_file_are_their_own(self):
        self.once().begin()
        self.assertEqual(self.once(text="עלה אצל דוגמה: כרטיס הגדרה בראש הדף.").begin(), ("go",))
        self.assertEqual(self.once(for_msg="2915").begin(), ("go",), "the same answer under another request is his call")
        self.assertEqual(self.once(attach="setup.png").begin(), ("go",))
        self.assertEqual(len(self.r.store), 4)

    def test_a_redis_that_does_not_answer_never_holds_a_message_back(self):
        self.r.down = True
        a = self.once()
        self.assertEqual(a.begin(), ("go",))
        a.sent(1)
        a.failed()                                           # none of it raises
        none = say_group.Once(GROUP, "1", "x", "", None)
        self.assertEqual(none.begin(), ("go",))

    def test_every_connection_it_opens_is_closed(self):
        a = self.once()
        a.begin()
        a.sent(7)
        self.assertEqual(self.r.closed, 2)

    def test_a_run_whose_mark_ran_out_never_frees_the_mark_another_run_took(self):
        a = self.once()
        a.begin()                                            # …its send outlives SENDING_S: the mark is gone
        self.r.store.clear()
        self.now[0] += say_group.SENDING_S + 5
        b = self.once()
        self.assertEqual(b.begin(), ("go",))
        a.failed()                                           # the first run's send fails only now
        self.assertEqual(len(self.r.store), 1, "the second run's mark stands")
        b.sent(2960)
        a.holding = True
        a.failed()
        self.assertEqual(self.once().begin(), ("said", "2960", 0), "…and so does what it sent")

    def test_what_telegram_answered_is_kept_until_the_groups_stream_has_it(self):
        a = self.once()
        a.begin()
        self.assertIsNone(a.untold())
        a.sent(2954, {"message_id": 2954, "text": "עלה אצל דוגמה"})
        self.assertEqual(sorted(self.r.ttl.values()), [say_group.SAID_S, say_group.SAID_S])
        self.assertEqual(self.once().untold(), {"message_id": 2954, "text": "עלה אצל דוגמה"})
        a.told()
        self.assertIsNone(self.once().untold())
        self.assertEqual(self.once().begin()[:2], ("said", "2954"))


class Where(unittest.TestCase):
    """Where the mark is kept: the office's redis wherever one is declared — by its name (the relay's container) or by
    its password alone (the hook running the verb beside its caller) — and nowhere else."""

    def declared(self, **env):
        with mock.patch.dict(os.environ, env, clear=False):
            for k in ("REDIS_HOST", "REDIS_PASSWORD"):
                if k not in env:
                    os.environ.pop(k, None)
            return say_group._once_redis()

    def test_a_host_with_no_redis_declared_keeps_no_mark(self):
        self.assertIsNone(self.declared())

    def test_the_relays_container_and_the_hooks_own_run_both_keep_it(self):
        self.assertTrue(callable(self.declared(REDIS_HOST="redis-hp")))
        self.assertTrue(callable(self.declared(REDIS_PASSWORD="x")))

    def test_a_redis_that_cannot_be_reached_is_no_mark_and_no_error(self):
        dial = self.declared(REDIS_HOST="127.0.0.1", REDIS_PASSWORD="x")
        with mock.patch.dict(os.environ, {"REDIS_HOST": "127.0.0.1", "REDIS_PORT": "1"}, clear=False):
            a = say_group.Once(GROUP, "1", "x", "", dial)
            self.assertEqual(a.begin(), ("go",))
            a.sent(1)
            a.failed()


class Verb(unittest.TestCase):
    """main() end to end over a fake Telegram: what the caller reads, and how often Telegram was asked."""

    def setUp(self):
        self.r = Redis()
        self.posts = []
        self.answer = lambda: {"ok": True, "result": {"message_id": 2954 + len(self.posts) - 1,
                                                      "chat": {"id": int(GROUP), "username": "g"}}}
        say_group.SAY_REDIS = lambda: self.r

    def tearDown(self):
        say_group.SAY_REDIS = None

    def urlopen(self, req, timeout=None):
        self.posts.append(json.loads(req.data.decode("utf-8")))
        got = self.answer()
        if isinstance(got, Exception):
            raise got
        return mock.MagicMock(__enter__=lambda s: mock.MagicMock(read=lambda: json.dumps(got).encode("utf-8")),
                              __exit__=lambda s, *a: False)

    def say(self, *args, to=("--chat-id", GROUP), announce=None):
        out = io.StringIO()
        with mock.patch.object(say_group.urllib.request, "urlopen", self.urlopen), \
                mock.patch.object(say_group, "bot_token", lambda label: "t"), \
                mock.patch.object(say_group, "chat_id_of", lambda title, explicit: explicit or GROUP), \
                mock.patch.object(say_group, "announce", announce or (lambda res: "")), \
                mock.patch.object(sys, "stderr", io.StringIO()), \
                mock.patch.object(sys, "stdout", out):
            try:
                code = say_group.main(["say_group.py"] + list(to) + list(args))
            except SystemExit as e:
                code = e.code
        return code, out.getvalue().strip()

    def test_the_group_by_its_name_and_by_its_id_are_the_same_place(self):
        first = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה", to=("--chat", "Bina Solutions Main"))
        again = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        self.assertEqual((first, again), ((0, "2954"), (0, "2954")))
        self.assertEqual(len(self.posts), 1)

    def test_an_answer_the_stream_never_got_is_told_by_the_next_run_without_a_second_send(self):
        told = []
        refuse = lambda res: "redis closed the connection"                   # noqa: E731
        self.assertEqual(self.say("--for", "2914", "--quiet", "--announce", "עלה אצל דוגמה", announce=refuse), (0, "2954"))

        def announce(res):
            told.append(res.get("message_id"))
            return ""
        for _ in range(2):
            self.assertEqual(self.say("--for", "2914", "--quiet", "--announce", "עלה אצל דוגמה", announce=announce),
                             (0, "2954"))
        self.assertEqual(told, [2954], "told once, by the first run that could")
        self.assertEqual(len(self.posts), 1, "Telegram was asked once")

    def test_run_twice_it_posts_one_message_and_the_second_run_gives_the_firsts_number(self):
        first = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        again = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        self.assertEqual((first, again), ((0, "2954"), (0, "2954")))
        self.assertEqual(len(self.posts), 1, "Telegram was asked once")
        code, said = self.say("--for", "2914", "עלה אצל דוגמה")
        self.assertEqual(code, 0)
        self.assertIn("already said as message_id 2954", said)
        self.assertEqual(len(self.posts), 1)

    def test_again_sends_it_all_the_same(self):
        self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        code, said = self.say("--for", "2914", "--quiet", "--again", "עלה אצל דוגמה")
        self.assertEqual((code, said), (0, "2955"))
        self.assertEqual(len(self.posts), 2)

    def test_a_reply_telegram_refused_can_be_sent_again_at_once(self):
        self.answer = lambda: {"ok": False, "description": "Bad Request: chat not found"}
        code, _ = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.r.store, {}, "its mark is freed")
        self.answer = lambda: {"ok": True, "result": {"message_id": 2960, "chat": {"id": int(GROUP)}}}
        self.assertEqual(self.say("--for", "2914", "--quiet", "עלה אצל דוגמה"), (0, "2960"))
        self.assertEqual(len(self.posts), 2)

    def test_a_reply_telegram_did_not_answer_can_be_sent_again_at_once(self):
        self.answer = lambda: OSError("timed out")
        code, _ = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        self.assertNotEqual(code, 0)
        self.assertEqual(self.r.store, {})

    def test_while_the_first_is_in_flight_the_second_says_so_and_posts_nothing(self):
        say_group.Once(GROUP, "2914", "עלה אצל דוגמה", "", lambda: self.r).begin()       # another run holds the place
        code, _ = self.say("--for", "2914", "--quiet", "עלה אצל דוגמה")
        self.assertIn("another run began sending these very words", str(code))
        self.assertIn("nothing was sent a second time", str(code))
        self.assertEqual(self.posts, [])
        self.assertEqual(len(self.r.store), 1, "the first run's mark stands")

    def test_an_edit_is_never_marked(self):
        # the pinned board (msg 2348) is the one message rewritten (msg 3844): getChat names it, then the edit
        self.answer = lambda: {"ok": True, "result": {"message_id": 77, "pinned_message": {"message_id": 77}}}
        for _ in range(2):
            code, _ = self.say("--edit", "pinned", "ההודעה הנעוצה, מעודכנת")
            self.assertEqual(code, 0)
        self.assertEqual(self.r.store, {})
        self.assertEqual([p.get("message_id") for p in self.posts], [None, 77, None, 77])

    def test_a_reply_is_never_rewritten(self):
        # msg 3844 (DGO-3143): «תבטל לגמרי את כל העניין של עריכת ההודעה בקבוצה» — a number is refused, nothing is asked
        code, _ = self.say("--edit", "77", "תשובה מתוקנת")
        self.assertIn("never rewritten", str(code))
        self.assertIn("--edit pinned", str(code))
        self.assertEqual(self.posts, [])

    def test_with_no_redis_declared_it_speaks_as_it_always_did(self):
        say_group.SAY_REDIS = None
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("REDIS_HOST", None)
            os.environ.pop("REDIS_PASSWORD", None)
            self.assertEqual(self.say("--for", "2914", "--quiet", "עלה אצל דוגמה"), (0, "2954"))
            self.assertEqual(self.say("--for", "2914", "--quiet", "עלה אצל דוגמה"), (0, "2955"))
        self.assertEqual(len(self.posts), 2)


if __name__ == "__main__":
    unittest.main(verbosity=1)
