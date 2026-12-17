#!/usr/bin/env python3
"""balance.py: a provider's balance said days before it runs out (DGO-3139) — the fifth zero that nobody announced."""
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import balance  # noqa: E402
import quick    # noqa: E402

KEY = "sk-NEVER-SAID-0123456789"
H = 3600.0
T0 = 1_765_000_000.0


def answer(amount, available=True, currency="USD", extra=None):
    infos = [{"currency": currency, "total_balance": "%.2f" % amount, "granted_balance": "0.00",
              "topped_up_balance": "%.2f" % amount}]
    if extra:
        infos.append({"currency": extra[0], "total_balance": "%.2f" % extra[1]})
    return {"is_available": available, "balance_infos": infos}


class FakeQuick:
    """quick.Quick as balance.tick sees it: the amounts it answers, in order."""

    def __init__(self, amounts, status=200):
        self.amounts, self.status, self.calls = list(amounts), status, 0

    def can_balance(self, pid):
        return pid == "deepseek-official"

    def balance(self, pid):
        self.calls += 1
        got = self.amounts.pop(0)
        if isinstance(got, Exception):
            raise got
        return self.status, (got if isinstance(got, dict) else answer(got))


class Estimate(unittest.TestCase):
    def test_every_entry_with_an_amount_is_read_and_one_without_is_no_zero(self):
        self.assertEqual(balance.amounts_of(answer(4.5)), (True, [("USD", 4.5)]))
        self.assertEqual(balance.amounts_of({"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": "30.00"}, {"currency": "USD"}, "x"]}), (True, [("CNY", 30.0)]))
        self.assertEqual(balance.amounts_of({}), (False, []))

    def test_the_spend_is_the_drops_over_the_time_and_a_top_up_is_no_spend(self):
        rows = [[T0, 10.0, "USD"], [T0 + 12 * H, 9.0, "USD"], [T0 + 24 * H, 8.0, "USD"],
                [T0 + 36 * H, 20.0, "USD"], [T0 + 48 * H, 18.0, "USD"]]          # a top-up of 13 at 36 h
        rate, span = balance.per_day(rows, T0 + 48 * H, "USD")
        self.assertAlmostEqual(rate, 2.0)                                           # (1 + 1 + 2) over two days
        self.assertEqual(span, 48 * H)

    def test_too_little_history_or_no_spend_is_no_estimate(self):
        self.assertEqual(balance.per_day([[T0, 10.0, "USD"], [T0 + 11 * H, 9.0, "USD"]], T0 + 11 * H, "USD"),
                         (0.0, 11 * H))
        self.assertEqual(balance.per_day([[T0, 10.0, "USD"], [T0 + 30 * H, 10.0, "USD"]], T0 + 30 * H, "USD"),
                         (0.0, 30 * H))
        self.assertEqual(balance.per_day([], T0, "USD"), (0.0, 0.0))

    def test_a_week_old_sample_and_another_currency_are_left_out(self):
        rows = [[T0 - 8 * 86400, 100.0, "USD"], [T0, 50.0, "CNY"], [T0 + 12 * H, 10.0, "USD"],
                [T0 + 36 * H, 9.0, "USD"]]
        self.assertEqual(balance.per_day(rows, T0 + 36 * H, "USD"), (1.0, 24 * H))  # 1 over the last 24 h, in USD

    def test_the_account_lasts_as_long_as_its_longest_currency(self):
        rows = [[T0, 5.0, "USD"], [T0, 70.0, "CNY"], [T0 + 24 * H, 3.0, "USD"], [T0 + 24 * H, 50.0, "CNY"]]
        days = balance.estimate(rows, T0 + 24 * H, [("USD", 3.0), ("CNY", 50.0)])
        self.assertEqual(days[:3], (2.5, "CNY", 50.0))                              # USD 1.5 days, CNY 2.5
        unspent = [[T0, 5.0, "USD"], [T0, 999.0, "CNY"], [T0 + 24 * H, 3.0, "USD"], [T0 + 24 * H, 999.0, "CNY"]]
        self.assertIsNone(balance.estimate(unspent, T0 + 24 * H, [("USD", 3.0), ("CNY", 999.0)]),
                          "money that is not being spent: no end to say")
        self.assertIsNone(balance.estimate(rows, T0 + 24 * H, [("USD", 0.0)]), "nothing left: dropped.py says it")

    def test_the_line_says_the_hours_it_measured_and_what_stops(self):
        line = balance.line_he("deepseek-official", 3.8, "USD", 2.4, 1.58, 12 * H)
        self.assertIn("נשארו 3.80 USD", line)
        self.assertIn("ב-12 השעות האחרונות", line)
        self.assertIn("DeepSeek מפסיק לענות ללשכה", line)
        self.assertIn("https://platform.deepseek.com/top_up (DGO-2750)", line)
        self.assertIn("ב-5 הימים האחרונים", balance.line_he("deepseek-official", 3.8, "USD", 2.4, 1.58, 5.5 * 86400))

    def test_an_english_dgo_keeps_the_line_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO keeps is in its language — Examplef's is English
        tests_offline.speak(self, "en")
        line = balance.line("deepseek-official", 3.8, "USD", 2.4, 1.58, 12 * H)
        self.assertIn("3.80 USD left", line)
        self.assertIn("over the last 12 hours", line)
        self.assertIn("DeepSeek stops answering the DGO", line)
        self.assertIn("https://platform.deepseek.com/top_up (DGO-2750)", line)
        self.assertNotRegex(line, "[א-ת]")
        self.assertIn("ב-12 השעות האחרונות", balance.line_he("deepseek-official", 3.8, "USD", 2.4, 1.58, 12 * H))


class Tick(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.p = os.path.join(self.dir, "relay", "balance.json")
        self.t = [T0]
        self.said, self.noted, self.logged = [], [], []

    def tick(self, q, down=False):
        return balance.tick(q, say=lambda text: self.said.append(text) or True,
                            note=lambda ref, text: self.noted.append((ref, text)) or True,
                            clock=lambda: self.t[0], log=self.logged.append, p=self.p, is_down=lambda pid: down)

    def run_days(self, q, hours, down=False):
        for _ in range(hours):
            self.tick(q, down)
            self.t[0] += H

    def test_once_an_hour_and_the_first_sample_says_nothing(self):
        q = FakeQuick([9.0, 8.9])
        self.assertEqual(self.tick(q), [("deepseek-official", None)])
        self.t[0] += H - 1
        self.assertEqual(self.tick(q), [])                                         # not due: not asked
        self.assertEqual(q.calls, 1)
        self.assertEqual((self.said, self.noted), ([], []))
        self.assertIn("no estimate yet", self.logged[-1])

    def test_under_three_days_it_is_said_once_a_day_in_the_group_and_on_its_item(self):
        q = FakeQuick([5.0 - 0.1 * h for h in range(60)])                         # 2.4 a day, from 5.00
        self.run_days(q, 13)                                                       # 12 h of history: 3.8 left, 1.6 days
        self.assertEqual(len(self.said), 1)
        self.assertEqual([ref for ref, _ in self.noted], ["DGO-2750"])
        self.assertIn("נשארו 3.80 USD", self.said[0])
        self.assertEqual(self.noted[0][1], self.said[0])
        self.run_days(q, 23)                                                       # the rest of that day: not again
        self.assertEqual((len(self.said), len(self.noted)), (1, 1))
        self.run_days(q, 2)                                                        # a day after it: once more
        self.assertEqual((len(self.said), len(self.noted)), (2, 2))
        doc = json.load(open(self.p, encoding="utf-8"))["deepseek-official"]
        self.assertAlmostEqual(doc["per_day"], 2.4, places=3)

    def test_with_a_week_left_nothing_is_said(self):
        q = FakeQuick([50.0 - 0.1 * h for h in range(30)])                         # 2.4 a day, 20 days
        self.run_days(q, 30)
        self.assertEqual((self.said, self.noted), ([], []))
        self.assertIn("days left", self.logged[-1])

    def test_money_left_in_another_currency_is_no_end(self):
        q = FakeQuick([answer(5.0 - 0.1 * h, extra=("CNY", 999.0)) for h in range(30)])   # the reader's account
        self.run_days(q, 30)
        self.assertEqual((self.said, self.noted), ([], []))

    def test_a_provider_off_the_route_or_spent_already_is_not_said_again(self):
        q = FakeQuick([5.0 - 0.1 * h for h in range(30)])
        self.run_days(q, 20, down=True)                                            # dropped.py's 402 line said it
        self.assertEqual(self.said, [])
        q = FakeQuick([0.0] * 5)
        self.t[0] += balance.SAY_EVERY_S
        self.run_days(q, 3)
        self.assertEqual(self.said, [])
        q = FakeQuick([answer(1.0, available=False)] * 3)
        self.run_days(q, 3)
        self.assertEqual(self.said, [])

    def test_each_way_is_its_own_and_one_that_failed_is_tried_the_next_hour(self):
        q = FakeQuick([5.0 - 0.1 * h for h in range(40)])
        tries, noted = [], []

        def say(text):
            tries.append((self.t[0] - T0) / H)
            if len(tries) < 3:
                raise ConnectionError("Telegram did not answer")
            return True
        for _ in range(20):
            balance.tick(q, say=say, note=lambda ref, text: noted.append(ref) or True, clock=lambda: self.t[0],
                         log=self.logged.append, p=self.p)
            self.t[0] += H
        self.assertEqual(noted, ["DGO-2750"])                                      # the item heard it, once
        self.assertEqual(tries, [12, 13, 14])                                      # the group: each hour, until it went
        self.assertTrue(any("did not reach the group" in x for x in self.logged))
        tries2, q2 = [], FakeQuick([5.0 - 0.1 * h for h in range(40)])
        for _ in range(15):                                                        # neither way took it: next hour again
            balance.tick(q2, say=lambda text: tries2.append(1) or False, note=lambda ref, text: False,
                         clock=lambda: self.t[0], log=self.logged.append, p=os.path.join(self.dir, "other.json"))
            self.t[0] += H
        self.assertEqual(len(tries2), 3)                                           # hours 12, 13, 14 — not once a day

    def test_a_time_in_the_future_is_no_time_and_a_broken_sample_is_none(self):
        os.makedirs(os.path.dirname(self.p))
        with open(self.p, "w", encoding="utf-8") as f:                             # the clock stepped back a month
            json.dump({"deepseek-official": {"asked": T0 + 30 * 86400, "said_group": T0 + 30 * 86400,
                                             "samples": [[], [T0 - H, "x", "USD"], [T0 - 13 * H, 6.3, "USD"],
                                                         [T0 + 86400, 99.0, "USD"]]}}, f)
        q = FakeQuick([5.0])
        self.assertEqual(len(self.tick(q)), 1)                                     # asked: «next month» is no time
        self.assertEqual(len(self.said), 1)                                        # 1.3 in 13 h: 2.1 days, said
        doc = json.load(open(self.p, encoding="utf-8"))["deepseek-official"]
        self.assertEqual(doc["samples"], [[T0 - 13 * H, 6.3, "USD"], [T0, 5.0, "USD"]])

    def test_no_answer_is_no_sample_and_no_store_asks_nothing(self):
        q = FakeQuick([ConnectionError("down"), 9.0])
        self.assertEqual(self.tick(q), [])
        self.assertIn("was not asked (ConnectionError)", self.logged[-1])
        self.assertFalse(json.load(open(self.p, encoding="utf-8"))["deepseek-official"].get("samples"))
        q2 = FakeQuick([9.0])
        saved = os.environ.pop("BALANCE_FILE", None)
        try:
            self.assertEqual(balance.tick(q2, clock=lambda: self.t[0]), [])       # no BALANCE_FILE: a test, by hand
        finally:
            if saved is not None:
                os.environ["BALANCE_FILE"] = saved
        self.assertEqual(q2.calls, 0)
        self.assertEqual(balance.tick(None, p=self.p), [])


class Response(io.BytesIO):
    def __init__(self, body: bytes, status=200, will_close=True):
        super().__init__(body)
        self.status, self.will_close = status, will_close

    def isclosed(self):
        return True


class Conn:
    def __init__(self, resp):
        self.resp, self.requests, self.closed = resp, [], False

    def request(self, method, path, body=None, headers=None):
        self.requests.append((method, path, body, dict(headers or {})))

    def getresponse(self):
        return self.resp

    def connect(self):
        pass

    def close(self):
        self.closed = True


class QuickBalance(unittest.TestCase):
    """quick.Quick.balance asks the agent door (bina-ds GET /v1/opening/balance), which holds the key: the relay asks no
    provider itself (DGO-3143, msg 3844)."""

    def make(self, *conns):
        conns, forgot = list(conns), []
        q = quick.Quick(door=("http://bina-ds:3081", lambda: "t", lambda: forgot.append(1)),
                        pool=lambda host: quick.Pool(host, connect=lambda: conns.pop(0)))
        q.balances = {"deepseek-official"}             # as the door's list said (warm)
        return q, forgot

    @staticmethod
    def said(status, doc, **kw):
        """The door's answer: the provider's own status and JSON, passed on."""
        return Conn(Response(json.dumps({"status": status, "balance": doc}).encode(), **kw))

    def test_the_door_is_asked_and_no_key_is_the_relays(self):
        c = self.said(200, answer(7.25))
        q, _ = self.make(c)
        status, doc = q.balance("deepseek-official")
        self.assertEqual((status, balance.amounts_of(doc)), (200, (True, [("USD", 7.25)])))
        method, path, body, headers = c.requests[0]
        self.assertEqual((method, path, body), ("GET", "/v1/opening/balance?provider=deepseek-official", None))
        self.assertEqual(headers["authorization"], "Bearer t")                    # the door's token, never a key
        self.assertNotIn(KEY, json.dumps(c.requests))
        self.assertTrue(c.closed)                                                  # the host said it closes the line
        self.assertTrue(q.can_balance("deepseek-official"))
        self.assertFalse(q.can_balance("exampleu"))

    def test_a_line_read_to_its_end_stays_warm_for_the_next_message(self):
        c = self.said(200, answer(2.0), will_close=False)
        q, _ = self.make(c)
        q.balance("deepseek-official")
        self.assertFalse(c.closed)
        self.assertIs(q.pools["bina-ds:3081"].free[0][0], c)

    def test_a_401_is_asked_once_more_the_door_leasing_afresh(self):
        q, forgot = self.make(self.said(401, {"error": "bad key"}), self.said(200, answer(3.0)))
        status, doc = q.balance("deepseek-official")
        self.assertEqual(status, 200)
        self.assertEqual(forgot, [], "the provider's 401 is the door's key, not the relay's token to the door")

    def test_a_door_that_could_not_ask_raises(self):
        q, _ = self.make(Conn(Response(b'{"error":"the vault holds no deepseek-key","code":"no-key"}', 503)))
        with self.assertRaisesRegex(ConnectionError, "HTTP 503"):
            q.balance("deepseek-official")


if __name__ == "__main__":
    unittest.main()
