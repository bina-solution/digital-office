#!/usr/bin/env python3
"""test_token_held.py — a token that worked goes on working while the vault does not answer (DGO-2907, msg 9315)."""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline   # noqa: E402,F401 — before the relay: no real door, vault, bot or settings file
import commands        # noqa: E402
import relay_group     # noqa: E402


def until(f):
    end = time.time() + 10
    while not f() and time.time() < end:
        time.sleep(0.01)
    return f()


class Held(unittest.TestCase):
    def setUp(self):
        self.cache = {"value": "old", "at": time.time() - 301, "missed_at": 0.0, "why": ""}
        for p in (mock.patch.dict(relay_group._TOKENS, {"door-x": self.cache}), mock.patch.object(relay_group, "log")):
            p.start()
            self.addCleanup(p.stop)

    def ask(self):
        return relay_group.agent_token("", "door-x")

    def test_a_silent_vault_leaves_the_held_token(self):
        asked, ended, over = [], [], threading.Event()
        self.addCleanup(over.set)

        def silent(*a, **k):
            asked.append(1)
            over.wait(10)                  # silent until this test says so: a busy machine is not a slow relay
            ended.append(1)
            raise TimeoutError("timed out")
        with mock.patch.object(relay_group.urllib.request, "urlopen", silent):
            self.assertEqual([self.ask() for _ in range(20)], ["old"] * 20)
            self.assertEqual(ended, [], "nobody waits for the vault")
            over.set()
            self.assertTrue(until(lambda: relay_group.log.called))
            self.assertEqual((self.ask(), len(asked)), ("old", 1), "asked once a minute, not per call")

    def test_a_new_token_takes_its_place(self):
        with mock.patch.object(relay_group, "_from_vault", lambda s, c: c.update(value="new", at=time.time())):
            self.assertEqual(self.ask(), "old")
            self.assertTrue(until(lambda: self.cache["value"] == "new"))
            self.assertEqual(self.ask(), "new")

    def test_a_refused_token_is_never_held(self):
        relay_group.forget_token("door-x")
        with mock.patch.object(relay_group.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(ConnectionError) as cm:
                self.ask()
        self.assertNotIsInstance(cm.exception, TimeoutError, "a timeout is «taken as delivered» by the delivery")
        self.assertTrue(any(u in str(cm.exception) for u in relay_group.Answerer.UNSENT), "nothing was sent")

    def test_a_silent_vault_is_never_a_delivery(self):
        relay_group.forget_token()
        none = {k: "" for k in os.environ if k.endswith("_AGENT_TOKEN")}      # by its former name too
        with mock.patch.dict(os.environ, none), \
                mock.patch.object(relay_group.time, "sleep"), \
                mock.patch.object(relay_group.urllib.request, "urlopen", side_effect=TimeoutError("timed out")):
            with self.assertRaises(ConnectionError):
                relay_group.tell_agent("s1", "hello", "")

    def together(self, vault):
        """Ten calls at once with no token held: what each got, and how often the vault was asked."""
        relay_group.forget_token("door-x")
        asked, got, here = [], [], []

        def slow(service, cache):
            asked.append(1)
            until(lambda: len(here) == 10)     # all ten have come, however long the machine took to start them
            time.sleep(0.5)
            return vault(cache)

        def call():
            here.append(1)
            try:
                got.append(self.ask())
            except TimeoutError as e:
                got.append(str(e))
        with mock.patch.object(relay_group, "_from_vault", slow):
            ts = [threading.Thread(target=call) for _ in range(10)]
            for t in ts:
                t.start()
            for t in ts:
                t.join(10)
        return got, len(asked)

    def test_who_waits_together_asks_once(self):
        def gives(cache):
            cache.update(value="new", at=time.time())
            return "new"

        def silent(cache):
            raise TimeoutError("timed out")
        self.assertEqual(self.together(gives), (["new"] * 10, 1))
        self.assertEqual(self.together(silent), (["timed out"] * 10, 1), "one failure is everyone's")
        self.assertEqual(self.together(gives), (["new"] * 10, 1), "and the next call asks again")

    def test_a_replaced_bot_token_still_sends_the_reply(self):
        used = []

        def telegram(url, body, timeout=0):
            used.append(url.split("/bot")[-1].split("/")[0])
            if used[-1] == "old":
                raise commands.urllib.error.HTTPError("u", 401, "Unauthorized", {}, None)
            return {"ok": True}
        b = commands.Bot(lambda: "new")
        b.tok, b.at = "old", time.time()
        with mock.patch.object(commands, "http_json", telegram), mock.patch.object(commands, "log"):
            self.assertEqual(b._send(1, {}), {"ok": True})
        self.assertEqual(used, ["old", "new"])

    def test_the_bots_token(self):
        gives = [TimeoutError("timed out"), "new"]

        def vault():
            got = gives.pop(0)
            if isinstance(got, Exception):
                raise got
            return got
        with mock.patch.object(commands, "log") as said:
            b = commands.Bot(vault)
            b.tok, b.at = "old", time.time() - 3601
            self.assertEqual(b.token(), "old")
            self.assertTrue(until(lambda: said.called))
            self.assertEqual((b.token(), len(gives)), ("old", 1))
            b.at = time.time() - 3601
            b.token()
            self.assertTrue(until(lambda: b.tok == "new"))


if __name__ == "__main__":
    unittest.main()
