#!/usr/bin/env python3
"""A provider that refuses the office leaves the group's route by itself, and comes back once it answers (dropped.py,
DGO-3119), without the vault, the model, the doors, Telegram or redis:
    python3 apps/azaria-group/relay/test_dropped.py
The case: on 2026-12-09 at 14:42:50Z DeepSeek's balance ran out, and the owner's group heard nothing for over an hour.
The answerer's door (azaria) answers on DeepSeek, and «/model ds» sent every plain message to it as well. The run's
manager, for the owner: «a provider that answers 402 or 401 is dropped from the route by itself, with one line in the
status saying so, and comes back once it answers 200».
What is asked:
- a 402 or a 401 drops the provider: from the model's first words, from a routed turn, or from the relay's own check.
  Nothing else does (a 429, a 500, no answer);
- the record keeps when the refusal began, and never a key's end or an address;
- while the provider is dropped:
  - plain messages on the group's «/model» go to the answerer;
  - a reply to its session goes to the answerer too;
  - «@ds» by name still goes to it;
  - the door that answers on it gives way to the Claude door, which keeps a session of its own and runs no lanes;
- the status says it in one line;
- a dropped provider is asked again every few minutes, and a 200 brings it back."""
import calendar
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("AZARIA_GROUP_DATA", tempfile.mkdtemp())
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault, bot or settings file (DGO-3338)
import commands      # noqa: E402
import dropped       # noqa: E402
import kept_language  # noqa: E402
import quick         # noqa: E402
import route         # noqa: E402
from test_commands import ev                                                  # noqa: E402
from test_desk import GROUP, own_settings                                     # noqa: E402
from test_quick import Conn, PICK, Response, STREAM                           # noqa: E402
from test_route import REFUSED, Bot, Ctx, Door, Redis, fresh, record, take   # noqa: E402

DS = "deepseek-official"
#: DeepSeek's own words for the spent balance (the king's `./dgo agent new`, 2026-12-09 16:50 IL), with a request id
SPENT = '{"error":{"message":"Insufficient Balance (request_id: 2a2955f0-e3f4)","type":"unknown_error"}}'


class Clock:
    def __init__(self, at=1000.0):
        self.at = at

    def __call__(self):
        return self.at


class Asker:
    """quick.Quick as dropped.tick uses it: `answers` are what each probe gets, in order (an exception is raised)."""

    def __init__(self, *answers, can=(DS,)):
        self.answers, self.providers, self.asked, self.warmed = list(answers), can, [], 0

    def can(self, provider):
        return provider in self.providers

    def warm_soon(self):
        """run.line(): the door's list kept warm for the ticks — while the relay idles too (DGO-3143)."""
        self.warmed += 1

    def probe(self, provider, model):
        self.asked.append((provider, model))
        got = self.answers.pop(0)
        if isinstance(got, Exception):
            raise got
        return got


class Fresh(unittest.TestCase):
    """Every test starts on an empty record and leaves one: a provider one test dropped never takes another test's
    (another file's) «/model ds» off the route."""

    def setUp(self):
        fresh()

    def tearDown(self):
        fresh()


class Record(Fresh):
    def test_no_record_is_kept_where_no_process_keeps_one(self):
        with mock.patch.dict(os.environ, {"DROPPED_FILE": ""}):
            self.assertFalse(dropped.drop(DS, 402), "a test, or a tool by hand in the relay's container")
            self.assertEqual(dropped.down(), {})
            dropped.say_door("claude", "ds", "x", "bina-claude", DS)
            self.assertEqual(dropped.door_now(), {})
        self.assertEqual(dropped.down(), {}, "and nothing landed in the tests' own record either")
        self.assertEqual(dropped.where("/data"), os.path.join("/data", "relay", "dropped.json"))

    def test_what_the_answering_app_says_while_it_is_not_ok_is_kept_for_the_status(self):
        # DGO-4759: a dialog over the Claude app was known to its driver, and the group's status never heard of it
        clock = Clock(1000.0)
        said = {"id": "bina-claude", "ok": False, "code": "dialog",
                "error": "a dialog stands over the app («Usage limit reached»)"}
        self.addCleanup(dropped.say_app)
        self.assertEqual(dropped.app_now(clock), {}, "an app that said nothing has no record")
        dropped.say_app(said, clock)
        self.assertEqual(dropped.app_now(clock), {"id": "bina-claude", "code": "dialog", "error": said["error"],
                                                  "since": 1000.0, "at": 1000.0}, "its own code and words, as it said them")
        clock.at = 1060.0
        dropped.say_app(said, clock)
        self.assertEqual((dropped.app_now(clock)["since"], dropped.app_now(clock)["at"]), (1000.0, 1060.0),
                         "the same code heard again: since when it began, and when it was last heard")
        dropped.say_app(dict(said, code="signin-stale", error="the sign-in is too old"), clock)
        self.assertEqual((dropped.app_now(clock)["code"], dropped.app_now(clock)["since"]), ("signin-stale", 1060.0),
                         "another code is another fault: it began now")
        clock.at = 1060.0 + dropped.APP_STALE_S + 1
        self.assertEqual(dropped.app_now(clock), {}, "a word nobody said again is nobody's: the relay that kept it runs no more")
        dropped.say_app(dict(said, code="signin-stale"), clock)
        self.assertEqual(dropped.app_now(clock)["since"], clock.at, "…and the same code after such a silence began again")
        clock.at -= 10
        self.assertEqual(dropped.app_now(clock), {}, "a word dated ahead of the clock is never read as fresh")
        clock.at += 10
        dropped.say_app({}, clock)
        self.assertEqual((dropped.app_now(clock), os.path.exists(dropped.app_path())), ({}, False),
                         "an app that is ok again: no record, and no file left")
        dropped.say_app({}, clock)                          # …and saying so twice breaks nothing
        with mock.patch.dict(os.environ, {"DROPPED_FILE": ""}):
            dropped.say_app(said, clock)
            self.assertEqual(dropped.app_now(clock), {}, "no record is kept where no process keeps one")
        self.assertEqual(dropped.app_now(clock), {}, "…and nothing landed in the tests' own record either")

    def test_a_402_or_a_401_drops_a_provider_once_and_keeps_when_it_began(self):
        said = []
        self.assertTrue(dropped.drop(DS, 402, "Insufficient Balance", "deepseek-flash", clock=lambda: 100.0,
                                     log=said.append))
        self.assertFalse(dropped.drop(DS, "401 Authentication Fails", "", clock=lambda: 200.0, log=said.append))
        d = dropped.down()[DS]
        self.assertEqual((d["since"], d["status"], d["model"]), (100.0, 401, "deepseek-flash"))
        self.assertEqual(len(said), 1, "said once, when it left the route")
        self.assertIn("leaves the group's route until it answers again", said[0])
        self.assertTrue(dropped.is_down(DS))

    def test_no_other_answer_drops_one(self):
        for status in (429, 500, 502, 200, None, "", "QUOTA", "HTTP 402"):
            self.assertFalse(dropped.drop(DS, status, "x"), status)
        self.assertEqual(dropped.down(), {})

    def test_back_takes_it_off_the_list(self):
        dropped.drop(DS, 402, clock=lambda: 0.0)
        said = []
        self.assertTrue(dropped.back(DS, clock=lambda: 3600.0, log=said.append))
        self.assertFalse(dropped.is_down(DS))
        self.assertFalse(dropped.back(DS))
        self.assertIn("answers again: it is back on the group's route (it was dropped 60 min)", said[0])
        self.assertEqual(dropped.back_at(DS), 3600.0, "when it came back is kept")
        self.assertEqual(dropped.down(), {}, "and is no provider")
        dropped.drop(DS, 402, clock=lambda: 4000.0)
        self.assertEqual((dropped.back_at(DS), list(dropped.down())), (3600.0, [DS]))

    def test_the_words_never_keep_a_key_or_an_address(self):
        dropped.drop(DS, 401, "Authentication Fails, Your api key: ****abcd is invalid")
        self.assertNotIn("abcd", dropped.down()[DS]["words"])
        dropped.drop("dgo-ollama-exampleu", 402, "no credit at http://ollama.exampleu:9002/v1")
        self.assertEqual(dropped.down()["dgo-ollama-exampleu"]["words"], "")
        dropped.drop("x", 402, SPENT)
        self.assertNotIn("request_id", dropped.down()["x"]["words"])

    def test_the_status_says_it_in_one_line_each(self):
        dropped.drop(DS, 402, clock=lambda: 0.0)
        dropped.drop("dgo-ollama-exampleu", 401, clock=lambda: 0.0)
        en, he = dropped.lines(clock=lambda: 300.0)
        # it stays the group's model: nothing answers in its place, he changes it (DGO-3158)
        self.assertEqual(en[0], "deepseek-official refuses the office for 5 min: HTTP 402, its balance is spent; it "
                                "stays the group's model until he changes it (/model, or the azaria-group screen)")
        self.assertIn("refuses the office's key", en[1])
        self.assertEqual(len(he), 2)
        self.assertIn("הספק לא עונה כרגע", he[0])
        self.assertNotIn("נגמרה", he[0])
        self.assertIn("נשאר המודל של הקבוצה עד שתחליף", he[0])
        self.assertFalse(any("עונה בינתיים" in h or "יחזור לבד" in h for h in he))
        self.assertEqual(dropped.lines({}), ([], []))

    def test_an_english_dgo_reads_the_screens_lines_in_english(self):
        # the owner, msg 4834 (DGO-3486): what the DGO says is in its language — and never the provider's balance in
        # either (msg 4714)
        tests_offline.speak(self, "en")
        dropped.drop(DS, 402, clock=lambda: 0.0)
        en, said = dropped.lines(clock=lambda: 300.0)
        self.assertEqual(said, ["deepseek-official has not answered for 5 min: 402 — the provider is not answering "
                                "right now. It stays the group's model until you change it (/model, or on the Azaria "
                                "group screen)."])
        self.assertNotIn("balance", said[0])
        self.assertIn("its balance is spent", en[0])          # the CLI's lines stay as they were
        self.assertEqual(dropped.why_he(402), "הספק לא עונה כרגע")

    def test_an_unreadable_record_is_no_provider_dropped(self):
        with open(dropped.path(), "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(dropped.down(), {})
        self.assertTrue(dropped.drop(DS, 402))


#: the group's session as azaria logged it at 15:50:17Z: a desk sweep's turn, refused «Insufficient Balance»
SPENT_TURN = [{"seq": 57, "at": "2026-12-09T15:50:16.079Z", "turn": 5, "type": "turn.start"},
              {"seq": 60, "at": "2026-12-09T15:50:16.477Z", "type": "user", "text": "DESK SWEEP", "source": "user"},
              {"seq": 65, "at": "2026-12-09T15:50:17.980Z", "turn": 5, "type": "turn.end", "reason": {
                  "kind": "error", "error": {"message": "Insufficient Balance (request_id: 37b4e494-03d1)",
                                             "code": "QUOTA", "status": 402}}}]
ROW = {"id": "session-9d451b3a", "running": False, "queue": 0,
       "model": {"provider": DS, "model": "deepseek-flash"}}
ENDED = float(calendar.timegm((2026, 12, 9, 15, 50, 17, 0, 0, 0)))     # SPENT_TURN's end


class Check(Fresh):
    """run.py's watch, every 30 s: the group's session's last turn (dropped.from_turn), and the dropped ones asked again
    (dropped.tick)."""

    def test_the_group_sessions_refused_turn_drops_its_provider_from_the_doors_own_log(self):
        said = []
        self.assertEqual(dropped.from_turn(ROW, SPENT_TURN, log=said.append), DS)
        d = dropped.down()[DS]
        self.assertEqual((d["status"], d["model"]), (402, "deepseek-flash"))
        self.assertNotIn("request_id", d["words"])
        self.assertEqual(dropped.from_turn(ROW, SPENT_TURN), "", "dropped already: nothing new")
        self.assertEqual(len(said), 1)

    def test_a_refusal_from_before_it_came_back_never_drops_it_again(self):
        dropped.drop(DS, 402, clock=lambda: ENDED - 600)
        dropped.back(DS, clock=lambda: ENDED + 60)
        self.assertEqual(dropped.from_turn(ROW, SPENT_TURN), "", "the old turn: no flapping between the doors")
        self.assertFalse(dropped.is_down(DS))
        # the same turn, had it ended after the provider came back, does drop it
        dropped.drop(DS, 402, clock=lambda: 0.0)
        dropped.back(DS, clock=lambda: ENDED - 60)
        self.assertEqual(dropped.from_turn(ROW, SPENT_TURN), DS)

    def test_the_same_refused_turn_read_again_never_holds_the_probe_off(self):
        # the relay stays on azaria when the Claude door does not resolve, and reads the same turn every 30 s: its
        # record must keep the time of the last real refusal and ask, or the probe would never be due (second reader)
        dropped.from_turn(ROW, SPENT_TURN, clock=lambda: 1000.0)
        for t in (1030.0, 1060.0, 1000.0 + dropped.PROBE_S):
            self.assertEqual(dropped.from_turn(ROW, SPENT_TURN, clock=lambda: t), "")
        d = dropped.down()[DS]
        self.assertEqual((d["probed"], d["refused"]), (1000.0, 1000.0))
        q = Asker((402, SPENT))
        dropped.tick(q, clock=lambda: 1000.0 + dropped.PROBE_S)
        self.assertEqual(len(q.asked), 1, "due on time")

    def test_a_turn_that_answered_or_failed_otherwise_drops_nothing(self):
        answered = SPENT_TURN[:2] + [dict(SPENT_TURN[2], reason=None)]
        rate = SPENT_TURN[:2] + [dict(SPENT_TURN[2], reason={"kind": "error", "error": {"status": 429}})]
        timeless = SPENT_TURN[:2] + [{k: v for k, v in SPENT_TURN[2].items() if k != "at"}]
        for evs in (answered, rate, timeless, SPENT_TURN[:2], [], None):
            self.assertEqual(dropped.from_turn(ROW, evs), "")
        self.assertEqual(dropped.from_turn({}, SPENT_TURN, DS, "deepseek-flash"), DS, "the door's provider stands in")

    def test_a_429_that_says_the_balance_is_spent_drops_its_provider(self):
        # GLM's lane turns on 2026-12-15 from 17:30Z: no status, the 429 only in the message — read as a try, and the
        # owner's requests rested six hours each while no model could answer
        words = '429: {"code":"1113","message":"Insufficient balance or no resource package. Please recharge."}'
        glm = SPENT_TURN[:2] + [dict(SPENT_TURN[2], reason={"kind": "error", "error": {"message": words,
                                                                                      "code": "QUOTA"}})]
        row = {"id": "session-ea40ce6b", "model": {"provider": "glm", "model": "glm-5.3"}}
        self.assertEqual(dropped.from_turn(row, glm, clock=lambda: 1000.0), "glm")
        self.assertEqual(dropped.down()["glm"]["status"], 402)
        self.assertEqual(dropped.turn_status({"message": words}), 402)
        self.assertEqual(dropped.turn_status({"status": 429, "message": "Too many requests"}), 429, "a rate limit passes")
        self.assertEqual(dropped.turn_status({"message": "500: Insufficient balance"}), "500: Insufficient balance")
        self.assertEqual(dropped.turn_status({"status": 402, "message": "x"}), 402)
        self.assertIsNone(dropped.turn_status(None))
        # and the probe keeps it off while its words say the same: a 429 that only limits the rate does not
        t = 1000.0 + dropped.PROBE_S
        q = Asker((429, "Insufficient balance or no resource package. Please recharge."), can=("glm",))
        dropped.tick(q, clock=lambda: t)
        self.assertEqual((len(q.asked), dropped.down()["glm"]["refused"]), (1, t), "asked, and refused again")
        q = Asker((429, "Rate limit reached for requests"), can=("glm",))
        dropped.tick(q, clock=lambda: t + dropped.PROBE_S)
        self.assertEqual((len(q.asked), dropped.down()["glm"]["refused"]), (1, t), "asked; a rate limit is no refusal")

    def test_a_400_that_says_the_balance_is_spent_drops_its_provider(self):
        # Anthropic, 2026-12-23 06:19Z, a new conversation on the DGO's default: read as an error of the request, so the
        # provider stayed on the route and the group would have read its words (msg 4714: never there)
        words = ('400 {"type":"error","error":{"type":"invalid_request_error","message":"Your credit balance is too low to '
                 'access the Anthropic API. Please go to Plans & Billing to upgrade or purchase credits."}}')
        turn = SPENT_TURN[:2] + [dict(SPENT_TURN[2], reason={"kind": "error", "error": {"message": words, "code": "INVALID_REQUEST"}})]
        row = {"id": "session-1143a5dc", "model": {"provider": "anthropic", "model": "claude-opus-5-5"}}
        self.assertEqual(dropped.from_turn(row, turn, clock=lambda: 1000.0), "anthropic")
        self.assertEqual(dropped.down()["anthropic"]["status"], 402)
        said = route.error_line({"provider": "anthropic", "model": "claude-opus-5-5"}, route.inner({"message": words, "code": "INVALID_REQUEST"}))
        self.assertFalse([w for w in ("credit", "balance", "Billing", "400") if w in said], said)
        for shape in ("API Error: " + words, words[4:], "Your credit balance is too low to access the Anthropic API."):
            self.assertEqual(dropped.turn_status({"message": shape, "code": "INVALID_REQUEST"}), 402, shape)
            said = route.error_line({"provider": "anthropic", "model": "claude-opus-5-5"}, route.inner({"message": shape, "code": "INVALID_REQUEST"}))
            self.assertNotIn("credit", said, shape)
        other = '400 {"type":"error","error":{"type":"invalid_request_error","message":"max_tokens: too large"}}'
        self.assertFalse(dropped.refusal(dropped.turn_status({"message": other})), "a request it cannot read is no refusal")

    def test_a_provider_the_office_has_no_key_for_is_dropped(self):
        # Exampleu, 2026-12-22 to 12-29: the group's session stood on DeepSeek with no key in the vault. Every turn ended
        # like this one, with no status: 1,073 turns, no answer, and no word of it on any screen
        err = {"message": 'llm-deepseek: no API key for provider route "deepseek-official"; store DEEPSEEK_API_KEY through '
                          "the credentials service (the web Models page writes it), or export DEEPSEEK_API_KEY in the "
                          "launching environment", "code": "MISSING_CREDENTIAL"}
        turn = SPENT_TURN[:2] + [dict(SPENT_TURN[2], reason={"kind": "error", "error": err})]
        self.assertEqual(dropped.from_turn(ROW, turn, clock=lambda: 1000.0), DS)
        self.assertEqual(dropped.down()[DS]["status"], 401)
        self.assertTrue(dropped.lines()[1], "the screen says it")
        said = route.error_line({"provider": DS, "model": "deepseek-flash"}, route.inner(dict(err)))
        self.assertFalse([w for w in ("DEEPSEEK_API_KEY", "credentials", "environment") if w in said], said)
        self.assertIsNone(dropped.turn_status({"code": "OTHER"}) or None, "another code with no status is no refusal")

    def test_a_dropped_provider_is_asked_every_few_minutes_and_comes_back_on_a_200(self):
        t = Clock(0.0)
        dropped.drop(DS, 402, "", "deepseek-flash", clock=t)
        q = Asker((402, "Insufficient Balance"), (200, ""))
        t.at = dropped.PROBE_S - 1
        self.assertEqual(dropped.tick(q, clock=t), [])
        self.assertEqual(q.asked, [], "not before it is due")
        t.at = dropped.PROBE_S + 1
        self.assertEqual(dropped.tick(q, clock=t), [])
        self.assertTrue(dropped.is_down(DS), "a 402 again: still off the route")
        t.at = dropped.PROBE_S + 60
        dropped.tick(q, clock=t)
        self.assertEqual(len(q.asked), 1, "the next ask waits PROBE_S from the last one")
        t.at = 2 * dropped.PROBE_S + 2
        self.assertEqual(dropped.tick(q, clock=t), [(DS, "back")])
        self.assertEqual(q.asked, [(DS, "deepseek-flash")] * 2, "on the model it was dropped on")
        self.assertFalse(dropped.is_down(DS))

    def test_a_provider_dropped_again_soon_after_it_came_back_is_asked_half_as_often_each_time(self):
        # the relay's key says 200 while the door's own is refused: back, refused again, back… (the second reader)
        t, said = Clock(0.0), []
        dropped.drop(DS, 402, "", "deepseek-flash", clock=t)
        waits = []
        for _ in range(6):
            waits.append(dropped.down()[DS]["wait"])
            t.at += waits[-1]
            self.assertEqual(dropped.tick(Asker((200, "")), clock=t), [(DS, "back")])
            t.at += 60                                   # the door's next turn is refused a minute later
            dropped.drop(DS, 402, "", "deepseek-flash", clock=t, log=said.append)
        self.assertEqual(waits, [300, 600, 1200, 2400, 3600, 3600])
        self.assertIn("asked every 60 min", said[-1])
        t.at += 3600 + dropped.FLAP_S                    # back, and this time it stays up past FLAP_S
        dropped.tick(Asker((200, "")), clock=t)
        t.at += dropped.FLAP_S + 1
        dropped.drop(DS, 402, "", "deepseek-flash", clock=t)
        self.assertEqual(dropped.down()[DS]["wait"], dropped.PROBE_S, "a new outage starts from PROBE_S")

    def test_a_provider_whose_asks_get_no_answer_is_put_back_after_a_while_with_no_refusal(self):
        t = Clock(0.0)
        dropped.drop(DS, 402, "", "deepseek-flash", clock=t)
        q = Asker(*[TimeoutError("no answer")] * 10)
        while t.at < dropped.RETRY_S - dropped.PROBE_S:
            t.at += dropped.PROBE_S
            self.assertEqual(dropped.tick(q, clock=t), [])
        t.at = dropped.RETRY_S
        self.assertEqual(dropped.tick(q, clock=t), [(DS, "back")], "never off the route for good")

    def test_a_provider_that_is_up_is_never_asked(self):
        q = Asker()
        self.assertEqual(dropped.tick(q, clock=lambda: 10 ** 7), [])
        self.assertEqual(q.asked, [], "no paid call while nothing is dropped")

    def test_no_answer_or_another_status_moves_nothing(self):
        t = Clock(10000.0)
        q = Asker((429, "rate"), (500, "busy"), TimeoutError("no answer"))
        dropped.drop(DS, 402, "", "deepseek-flash", clock=t)
        for _ in range(3):
            t.at += dropped.PROBE_S + 1
            self.assertEqual(dropped.tick(q, clock=t), [])
            self.assertTrue(dropped.is_down(DS))
        self.assertEqual(len(q.asked), 3)
        self.assertEqual(dropped.down()[DS]["probed"], t.at, "the ask that got nothing still counts as asked")

    def test_a_provider_the_relay_cannot_ask_itself_is_put_back_after_a_while_and_never_asked(self):
        dropped.drop("dgo-ollama-exampleu", 402, "", "qwen3.5:4b", clock=lambda: 0.0)
        q = Asker(can=())
        self.assertEqual(dropped.tick(q, clock=lambda: dropped.RETRY_S - 1), [])
        self.assertTrue(dropped.is_down("dgo-ollama-exampleu"))
        self.assertEqual(dropped.tick(q, clock=lambda: dropped.RETRY_S + 1), [("dgo-ollama-exampleu", "back")])
        self.assertEqual(q.asked, [], "the next message asks it")
        dropped.drop(DS, 402, "", "deepseek-flash", clock=lambda: 0.0)
        self.assertEqual(dropped.tick(None, clock=lambda: dropped.RETRY_S + 1), [(DS, "back")],
                         "a relay with no vault to ask from puts it back the same way")


def refused(status: int, words: str) -> bytes:
    """The agent door's answer when the provider refused (azaria adapter opening.mjs): 502, its own status inside."""
    return json.dumps({"error": "deepseek-official: HTTP %d %s" % (status, words), "code": "provider",
                       "status": status}).encode()


DOOR_SPENT = refused(402, "Insufficient Balance")
DOOR_AUTH = refused(401, "Authentication Fails, Your api key: *** is invalid")


class Line(Fresh):
    """quick.py, through the agent door (DGO-3143): the model's first words, and the one-token ask."""

    def quick(self, *conns):
        made, self.forgot = iter(conns), []
        q = quick.Quick(door=("http://azaria:3081", lambda: "t", lambda: self.forgot.append(1)),
                        pool=lambda h: quick.Pool(h, connect=lambda: next(made), clock=lambda: 0.0), clock=lambda: 0.0)
        q.opens = {DS}
        return q

    def test_a_dropped_provider_that_writes_its_first_words_is_back(self):
        dropped.drop(DS, 402, "", "deepseek-flash", clock=lambda: 0.0)
        q = self.quick(Conn(Response(STREAM)))
        self.assertEqual(list(q.stream(PICK, "s", "שלום")), ["של", "ום"])
        self.assertFalse(dropped.is_down(DS))

    def test_a_401_and_the_probe_asks_once_more_the_door_leasing_afresh(self):
        q = self.quick(Conn(Response(DOOR_AUTH, 502)), Conn(Response(b"event: end\ndata: {}\n\n")),
                       Conn(Response(DOOR_AUTH, 502)), Conn(Response(DOOR_AUTH, 502)))
        self.assertEqual(q.probe(DS, "deepseek-flash"), (200, ""), "a key rotated in the vault is not a refusal")
        status, words = q.probe(DS, "deepseek-flash")
        self.assertEqual(status, 401, "the kept key, then one leased afresh: both refused")
        self.assertNotIn("abcd", words)
        self.assertEqual(self.forgot, [], "the provider's 401 is the door's key, never the relay's token to the door")

    def test_a_spent_balance_in_the_first_words_drops_the_provider(self):
        q = self.quick(Conn(Response(DOOR_SPENT, status=502)))
        with self.assertRaisesRegex(ConnectionError, "HTTP 402 "):
            list(q.stream(PICK, "s", "שלום"))
        d = dropped.down()[DS]
        self.assertEqual((d["status"], d["model"]), (402, "deepseek-flash"))

    def test_a_401_in_the_first_words_drops_nothing(self):
        # a key rotated since the door's lease: the door leases it afresh, and the next message goes (the second reader)
        q = self.quick(Conn(Response(DOOR_AUTH, 502)), Conn(Response(STREAM)))
        with self.assertRaisesRegex(ConnectionError, "HTTP 401 "):
            list(q.stream(PICK, "s", "שלום"))
        self.assertEqual(dropped.down(), {})
        self.assertEqual(list(q.stream(PICK, "s", "שלום")), ["של", "ום"])

    def test_a_429_in_the_first_words_drops_nothing(self):
        q = self.quick(Conn(Response(refused(429, "rate"), status=502)))
        with self.assertRaises(ConnectionError):
            list(q.stream(PICK, "s", "שלום"))
        self.assertEqual(dropped.down(), {})

    def test_the_probe_asks_one_token_and_says_what_came(self):
        ok = Conn(Response(b'event: delta\ndata: {"text": "."}\n\nevent: end\ndata: {}\n\n'))
        spent = Conn(Response(DOOR_SPENT, 502))
        q = self.quick(ok, spent)
        self.assertEqual(q.probe(DS, "deepseek-flash"), (200, ""))
        method, path, body, headers = ok.requests[0]
        self.assertEqual((method, path), ("POST", "/v1/opening"))           # the door's, never the provider's
        self.assertEqual(json.loads(body), {"provider": DS, "model": "deepseek-flash", "text": ".", "max_tokens": 1})
        self.assertTrue(ok.closed, "a probe's line is never kept for a message")
        status, words = q.probe(DS, "deepseek-flash")
        self.assertEqual(status, 402)
        self.assertIn("Insufficient Balance", words)
        self.assertEqual(dropped.down(), {}, "the probe says; dropped.tick decides")

    def test_a_door_that_could_not_ask_is_no_word_from_the_provider(self):
        q = self.quick(Conn(Response(b'{"error":"the vault holds no deepseek-key","code":"no-key"}', 503)))
        with self.assertRaisesRegex(ConnectionError, "did not ask"):
            q.probe(DS, "deepseek-flash")


class GroupRoute(Fresh):
    """route.py and commands.py: the group's «/model», a reply, «@ds», a routed turn's refusal."""

    def setUp(self):
        self.r, self.door, self.bot = Redis(), Door(), Bot()
        self.ctx = Ctx(self.r, self.door, self.bot)
        route.POLL_S = 0.0
        fresh()
        own_settings(self, "ds")                  # `azaria.model`, in a file of the test's own (DGO-3338)

    def test_a_routed_answer_brings_its_provider_back(self):
        dropped.drop(DS, 402, "", "deepseek-flash", clock=lambda: 0.0)
        take(self.r, record(self.r, 2564, "@ds שלום"), self.ctx)
        self.assertIn("בוצע", self.bot.said[-1][1])
        self.assertFalse(dropped.is_down(DS), "a provider no probe can ask comes back the same way")

    def test_a_plain_message_on_a_refusing_providers_model_stays_its_own(self):
        # DGO-3158 (msg 3979: «מודל הוא קבוע ומשתנה על ידי»): until then it went to the answerer while DeepSeek refused
        plain = ev(3311, "תסכם את השבוע")["data"]
        self.assertEqual(commands.routed(plain, self.ctx), ("ds", "תסכם את השבוע"))
        dropped.drop(DS, 402)
        self.assertEqual(commands.routed(plain, self.ctx), ("ds", "תסכם את השבוע"), "still the group's model")
        self.assertTrue(route.usable("ds", self.door))
        line = route.model_line("ds", route.catalog(self.door))
        self.assertIn("דיפסיק · ", line)                               # the group's model by its Hebrew name (DGO-3916)
        self.assertNotIn("נגמרה", line, "«/model» names the choice, never a provider's balance (msg 4714)")
        self.assertNotIn("לא עונה", line)
        self.assertNotIn("לעזריה", line)

    def test_a_reply_to_a_refusing_models_answer_continues_its_session(self):
        route.set_group_model("")
        route.remember(self.ctx, GROUP, 9001, "s-1", "deepseek-official/deepseek-flash")
        dropped.drop(DS, 401)
        reply = ev(3790, "ומה עם הדוח?", reply_to=9001)["data"]
        self.assertEqual(commands.routed(reply, self.ctx), ("deepseek-official/deepseek-flash", "ומה עם הדוח?"))

    def test_no_line_says_another_model_answers_instead(self):
        # msg 3978 «DeepSeek לא עונה כרגע — נגמרה היתרה אצל הספק (402). עזריה עונה במקומו.» is the behaviour he called a bug
        import test_no_edit
        for name in ("route.py", "commands.py", "relay_group.py", "run.py", "dropped.py"):
            code = " ".join(line for _, line in test_no_edit.code_lines(os.path.join(HERE, name)))
            self.assertNotIn("עונה במקומו", code, name)
        self.assertFalse(hasattr(commands, "down_first") or hasattr(route, "down_words"))

    def office_sent(self, mid, words):
        """A line the office sent before DGO-3158, as its key keeps it (route.OFFICE) → its id."""
        self.r.cmd("SET", route.OFFICE % (GROUP, mid), json.dumps({"id": 9001, "text": words}, ensure_ascii=False))
        return 9001

    def test_a_line_sent_before_is_known_by_its_words_and_the_answer_is_still_an_answer(self):
        # its echo may be read before its id is known, or its send timed out after Telegram took it — and the
        # answerer's own answer in that time is an answer (the second reader: «pending» took any bot reply for the line)
        words = "DeepSeek לא עונה כרגע — נגמרה היתרה אצל הספק (402). עזריה עונה במקומו."
        self.r.cmd("SET", route.OFFICE % (GROUP, 3787), json.dumps({"id": None, "text": words}, ensure_ascii=False))
        echo = {"chat_id": GROUP, "message_id": 9001, "reply_to": 3787, "text": route.RLM + words}
        self.assertTrue(route.office_line(self.r, echo), "its own words: the line")
        self.assertFalse(route.office_line(self.r, dict(echo, text="היי ED, מה צריך?")), "the answerer's: an answer")
        self.assertFalse(route.office_line(self.r, dict(echo, reply_to=3786)), "another message's")

    def test_the_desk_records_no_answer_for_the_office_line_and_one_for_the_answer(self):
        # a reply of the bot is the request's answer (relay_group.note_group_message): a line the office sent before
        # DGO-3158 must not be, or «delivered, still open, no answer» would never see a silent answerer again
        import desk
        import relay_group
        record(self.r, 3787, "היי")
        sent = self.office_sent(3787, "DeepSeek לא עונה כרגע — נגמרה היתרה אצל הספק (402). עזריה עונה במקומו.")

        def bot_line(mid):
            return {"type": "message.new", "at": "2026-12-09T17:53:24Z",
                    "data": {"chat_id": GROUP, "message_id": mid, "sender": "Azaria", "reply_to": 3787, "text": "x"}}
        relay_group.note_group_message(self.r, bot_line(sent), ("Azaria",))
        self.assertFalse(desk.load(self.r, GROUP, 3787).get("answers"), "the office's line is no answer")
        relay_group.note_group_message(self.r, bot_line(sent + 1), ("Azaria",))
        self.assertEqual(desk.load(self.r, GROUP, 3787).get("answers"), [sent + 1], "the answerer's is")

    def test_another_providers_model_is_not_touched(self):
        route.set_group_model("exampleu")
        dropped.drop(DS, 402)
        self.assertEqual(commands.routed(ev(3320, "תכין סיכום")["data"], self.ctx), ("exampleu", "תכין סיכום"))

    def test_a_routed_turn_refused_402_drops_its_provider(self):
        door, bot = Door(events={DS: REFUSED}), Bot()
        take(self.r, record(self.r, 2563, "@deepseek תתקין את openmontage"), Ctx(self.r, door, bot))
        self.assertIn("402", bot.said[0][1], "his reply still says the refusal")
        d = dropped.down()[DS]
        self.assertEqual((d["status"], d["model"]), (402, "deepseek-flash"))
        self.assertNotIn("request_id", d["words"])


class Door_(Fresh):
    """run.py: the door the group is answered through."""

    C = {"azaria": {"model": "ds", "lanes": 6, "mode": "all"}, "group": {"chat_id": "-100123"}}
    GONE = {DS: {"status": 402, "since": 0}}

    @classmethod
    def setUpClass(cls):
        # imported when the tests run, never when they are loaded: run.py reads its data directory once, at its import,
        # and test_run.py chooses that directory when IT is loaded (after this file, in the suite's order)
        cls.service = importlib.import_module("run")

    def setUp(self):
        super().setUp()
        self.service._DOOR_CATALOG.clear()
        self.service._DOOR_SAID.clear()

    def test_the_doors_provider_is_read_from_its_own_catalog_never_the_routes(self):
        # the relay on the Claude door fills route's ONE catalog with bina-claude's («anthropic»): read through it, the
        # «ds» door's provider was never the dropped one, and the relay went back to «ds» every few minutes
        asked, said = [], []
        claude_doc = {"default": {"provider": "anthropic", "model": "the app's choice"}, "groups": []}
        route._CACHE.update(doc=claude_doc, at=10.0 ** 12)
        self.addCleanup(route._CACHE.update, doc=None, at=0.0)

        def door_json(method, path, body, tp, timeout=60, door=None):
            asked.append((method, path, door))
            return {"default": {"provider": DS, "model": "deepseek-flash"}}

        def unreached(*a, **kw):
            raise ConnectionError("the agent door: HTTP 502 azaria is not up")

        with mock.patch.object(self.service, "log", said.append):
            with mock.patch.object(self.service.relay_group, "door_json", door_json):
                self.assertEqual(self.service.door_provider("ds", clock=lambda: 0.0), (DS, "deepseek-flash"))
                self.service.door_provider("ds", clock=lambda: route.CATALOG_S - 1)
                self.assertEqual(self.service.door_provider("claude"), ("", ""), "a door with no fallback")
            self.assertEqual(asked, [("GET", "/v1/models", ("http://azaria:3081", "azaria"))], "read once a while")
            self.assertEqual(route._CACHE["doc"], claude_doc, "the routes' catalog untouched")
            with mock.patch.object(self.service.relay_group, "door_json", unreached):
                for t in (route.CATALOG_S + 1, route.CATALOG_S + 31, route.CATALOG_S + 61):
                    self.assertEqual(self.service.door_provider("ds", clock=lambda: t), (DS, "deepseek-flash"),
                                     "a door that does not answer keeps its last read: no flapping")
        self.assertEqual(len(said), 1, "said once an outage, not every 30 s")

    def test_the_group_sessions_refused_turn_is_recorded_and_the_group_stays_on_its_choice(self):
        # DGO-3158 (msg 3979): «תפסיק לעשות ספקים דינמיים» — recorded for the status and «/model»'s line, never a move
        sf = os.path.join(tempfile.mkdtemp(), "session")
        with open(sf, "w", encoding="utf-8") as f:
            f.write("session-9d451b3a\n")
        asked = []

        def door_json(method, path, body, tp, timeout=60, door=None):
            asked.append(path)
            return {"events": SPENT_TURN} if "/messages" in path else ROW

        with mock.patch.dict(os.environ, {"SESSION_FILE": sf}), \
                mock.patch.object(self.service.relay_group, "door_json", door_json):
            self.assertEqual(self.service.answerer_refused(DS, "deepseek-flash"), DS)
        self.assertEqual(asked, ["/v1/sessions/session-9d451b3a",
                                 "/v1/sessions/session-9d451b3a/messages?limit=%d" % self.service.TURN_TAIL])
        self.assertTrue(dropped.is_down(DS), "recorded")
        self.assertFalse(hasattr(self.service, "door_of") or hasattr(self.service, "FALLBACK"), "and nothing moves")
        with mock.patch.dict(os.environ, {"SESSION_FILE": os.path.join(tempfile.mkdtemp(), "none")}):
            self.assertEqual(self.service.answerer_refused(DS, "deepseek-flash"), "", "no session yet: nothing read")

    def test_a_start_unconfirmed_on_one_door_never_holds_the_other(self):
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "first-start"), "w", encoding="utf-8") as f:
            f.write("session-0123456789abcdef %d" % time.time())     # the ds door's start, unconfirmed a moment ago
        starts = []
        with mock.patch.dict(os.environ, {"SESSION_FILE": os.path.join(d, "session.claude")}), \
                mock.patch.object(self.service.relay_group, "start_session",
                                  lambda text, tp, group=False: starts.append(text) or "local_claude1"), \
                mock.patch.object(self.service.relay_group, "session_started_since", lambda *a, **kw: ""):
            self.assertEqual(self.service.first_session({"group": {"chat_id": "-1"}}), "ok")
        self.assertEqual(len(starts), 1, "the Claude door's first session is started")
        with open(os.path.join(d, "session.claude"), encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines()[0], "local_claude1")

    def test_the_idle_relay_still_asks_the_dropped_providers(self):
        # the Claude door resolves but opens no session: the loop idles, and only DeepSeek's return answers the group
        dropped.drop(DS, 402, "", "deepseek-flash", clock=lambda: time.time() - dropped.PROBE_S - 1)
        q = Asker((200, ""))
        c = dict(self.C, azaria=dict(self.C["azaria"], on=True))
        idle = [0]

        def sleep(s):
            idle[0] += 1
            raise SystemExit("one idle pass")

        with mock.patch.object(self.service, "choices", lambda: c), \
                mock.patch.object(self.service, "why_idle", lambda c: ""), \
                mock.patch.object(self.service, "another_relay", lambda: ""), \
                mock.patch.object(self.service, "door_provider", lambda door, clock=None: (DS, "deepseek-flash")), \
                mock.patch.object(self.service, "first_session", lambda c: ""), \
                mock.patch.object(self.service, "take_kept", lambda c: ""), \
                mock.patch.object(self.service.relay_group, "GROUP_SETTINGS", None), \
                mock.patch.object(self.service, "start_reports", lambda: None), \
                mock.patch.object(self.service, "start_updates", lambda: None), \
                mock.patch.object(self.service, "start_menu", lambda: None), \
                mock.patch.object(self.service, "start_apply", lambda: None), \
                mock.patch.object(self.service, "tell_idle", lambda *a: None), \
                mock.patch.object(self.service, "say_idle", lambda *a: None), \
                mock.patch.object(self.service, "look_at_bot", lambda *a: None), \
                mock.patch.object(self.service.relay_group, "beat", lambda *a: None), \
                mock.patch.object(self.service.relay_group, "_resolves", lambda host: True), \
                mock.patch.object(self.service.quick, "shared", lambda: q), \
                mock.patch.object(self.service.time, "sleep", sleep), \
                mock.patch.dict(os.environ, {}):
            with self.assertRaises(SystemExit):
                self.service.main()
        self.assertEqual((idle[0], q.asked), (1, [(DS, "deepseek-flash")]))
        self.assertGreaterEqual(q.warmed, 1, "the door's list is read while the relay idles: no reader warms it then")
        self.assertFalse(dropped.is_down(DS), "back: the next pass starts the group on its own door")

    def test_a_door_change_never_erases_the_model(self):
        # DGO-3338 (msg 4718): until then a change of `azaria.door` took his «/model» away (DGO-3158's choice_wins, the
        # screen's door-chosen) — his «opus» was gone at 21:18:41Z. The door is derived now; nothing takes the model
        store = own_settings(self, "opus")
        c = {"provider": "telegram", "azaria": {"on": True, "model": "opus"}, "group": {"chat_id": GROUP}}
        self.assertEqual(self.service.door_for(c), "claude")
        route.set_group_model("deepseek")                                 # «הגדר מודל deepseek»: another door
        c["azaria"]["model"] = store.load_settings()["azaria"]["model"]
        # the HP's HEBREW_MODELS maps the Latin «deepseek» to «ds» (its own words for a model, msg 4613/3350)
        self.assertEqual((self.service.door_for(c), c["azaria"]["model"]), ("ds", "ds"))
        self.assertFalse(hasattr(self.service, "choice_wins"), "no code takes a model away on a door change")
        with self.assertRaises(ValueError):                               # and the door is never chosen beside it
            store.save_settings({"azaria": {"door": "claude"}})
        self.assertEqual(store.load_settings()["azaria"]["model"], "ds")

    def test_a_choice_whose_door_cannot_open_goes_back_to_the_model_that_worked(self):
        # DGO-3822: Examplen's group moved to Opus at 23:32:52Z, its Claude app two weeks old, and for 22 minutes every
        # pass was refused «HTTP 502 … the app's tree is not here» — no session, and nobody heard why
        store, data, said = own_settings(self, "opus"), tempfile.mkdtemp(), []
        self.service._REFUSED.clear()
        self.addCleanup(self.service._REFUSED.clear)
        self.service.worked({"azaria": {"model": "ds"}}, "ds", data)        # the group answered on «ds» before
        c, refused = {"azaria": {"model": "opus"}}, "HTTP 502 the model Opus 5.5 could not be set: the app's tree is not here"
        with mock.patch.object(self.service, "say_group", lambda text: said.append(text) or True):
            self.assertEqual(self.service.keep_last_worked(c, "claude", refused, data, now=1000.0), "")
            self.assertEqual(self.service.keep_last_worked(c, "claude", "", data, now=1120.0), "", "a pass that waited")
            self.assertEqual((store.load_settings()["azaria"]["model"], said), ("opus", []), "not before its bound")
            back = self.service.keep_last_worked(c, "claude", refused, data, now=1000.0 + self.service.CHOICE_TRY_S)
        self.assertIn("went back to «ds»", back)
        self.assertIn("the app's tree is not here", back, "the log keeps the door's words")
        self.assertEqual(store.load_settings()["azaria"]["model"], "ds", "the choice is the model that worked")
        self.assertEqual(len(said), 1, said)
        self.assertIn("«opus»", said[0])
        self.assertIn("bina-claude", said[0])
        self.assertNotIn("502", said[0], "no door's or provider's words in the group (msg 4714)")
        self.assertFalse(kept_language.foreign(said[0], "he"), said[0])

    def test_a_door_that_worked_and_refuses_now_is_an_outage_never_a_move(self):
        # msg 4613: nothing moves when a provider falls — the bound is for a NEW choice only
        store, data, said = own_settings(self, "opus"), tempfile.mkdtemp(), []
        self.service._REFUSED.clear()
        self.addCleanup(self.service._REFUSED.clear)
        c = {"azaria": {"model": "opus"}}
        with mock.patch.object(self.service, "say_group", lambda text: said.append(text) or True):
            self.assertEqual(self.service.keep_last_worked(c, "claude", "HTTP 502", data, now=0.0), "")
            self.assertEqual(self.service.keep_last_worked(c, "claude", "HTTP 502", data, now=10.0 ** 4), "",
                             "no session ever opened here: nothing to go back to")
            self.service.worked(c, "claude", data)
            self.assertEqual(self.service.keep_last_worked(c, "claude", "HTTP 502", data, now=10.0 ** 5), "")
            self.assertEqual(self.service.keep_last_worked(c, "claude", "HTTP 502", data, now=10.0 ** 6), "")
        self.assertEqual((store.load_settings()["azaria"]["model"], said), ("opus", []))

    def test_the_group_never_hears_a_providers_refusal(self):
        # the owner, msg 4714: the group never hears a provider's balance or refusal — it is noted on DGO-2750 only
        said, noted = [], []
        with mock.patch.object(self.service, "say_group", lambda text: said.append(text) or True), \
                mock.patch.object(self.service, "note_item", lambda ref, text: noted.append((ref, text)) or True):
            dropped.drop(DS, 402, "", "deepseek-flash", clock=lambda: 0.0)
            self.assertTrue(self.service.tell_refused(DS))
        self.assertEqual(said, [], "no provider line in the group (msg 4714)")
        self.assertEqual([ref for ref, _ in noted], ["DGO-2750"])
        # in the DGO's language (DGO-3486: it was fixed English), and never its balance
        self.assertEqual(noted[0][1], self.service.refused_line(DS, 402))
        self.assertFalse(kept_language.foreign(noted[0][1], "he"), noted[0][1])   # the rule the desk keeps by
        self.assertIn("deepseek-official", noted[0][1])
        self.assertIn("HTTP 402", noted[0][1])
        self.assertNotIn("balance", noted[0][1])
        self.assertNotIn("יתרה", noted[0][1])

    def test_a_refusing_provider_never_moves_the_group_off_the_offices_choice(self):
        # DGO-3158 (msg 3979): until then DeepSeek's 402 moved the group to the Claude engine (DGO-3119)
        dropped.drop(DS, 402, "", "deepseek-flash", clock=lambda: 0.0)
        env = {}
        c = dict(self.C, azaria=dict(self.C["azaria"], on=True))

        def first(c_):
            env.update(os.environ)
            raise SystemExit("the run's settings are set")
        with mock.patch.object(self.service, "choices", lambda: c), \
                mock.patch.object(self.service, "why_idle", lambda c: ""), \
                mock.patch.object(self.service, "another_relay", lambda: ""), \
                mock.patch.object(self.service, "door_provider", lambda door, clock=None: (DS, "deepseek-flash")), \
                mock.patch.object(self.service, "keyed_session", lambda **kw: ""), \
                mock.patch.object(self.service, "first_session", first), \
                mock.patch.object(self.service, "take_kept", lambda c: ""), \
                mock.patch.object(self.service.relay_group, "GROUP_SETTINGS", None), \
                mock.patch.object(self.service, "start_reports", lambda: None), \
                mock.patch.object(self.service, "start_updates", lambda: None), \
                mock.patch.object(self.service, "start_menu", lambda: None), \
                mock.patch.object(self.service, "start_apply", lambda: None), \
                mock.patch.object(self.service, "tell_idle", lambda *a: None), \
                mock.patch.object(self.service.relay_group, "beat", lambda *a: None), \
                mock.patch.dict(os.environ, {}):
            with self.assertRaises(SystemExit):
                self.service.main()
        self.assertEqual((env["RELAY_ENGINE"], env["SESSION_FILE"].rsplit(os.sep, 1)[-1]), ("azaria", "session.ds"))
        self.assertEqual(dropped.door_now(), {}, "no door in force but the choice: none said")

    def test_the_fallback_door_keeps_its_own_session_and_runs_no_lanes(self):
        # the fallback is the Claude app as an ENGINE at the one door, never its own door (DGO-3143, msg 3844)
        env = self.service.env_for(self.C, "claude")
        self.assertEqual((env["AGENT_URL"], env["RELAY_AGENT_SERVICE"], env["RELAY_ENGINE"]),
                         ("http://azaria:3081", "azaria", "claude"))
        self.assertTrue(env["SESSION_FILE"].endswith(os.path.join("relay", "session.claude")))
        self.assertEqual(env["DESK_LANES"], "")
        env = self.service.env_for(self.C)
        self.assertTrue(env["SESSION_FILE"].endswith(os.path.join("relay", "session.ds")), "the door's own (DGO-3159)")
        self.assertEqual((env["AGENT_URL"], env["RELAY_ENGINE"], env["DESK_LANES"]), ("http://azaria:3081", "azaria", "6"))

    def test_the_door_in_force_is_said_for_the_status_and_forgotten_on_the_chosen_one(self):
        dropped.say_door("claude", "ds", "deepseek-official refused the office (HTTP 402)", "bina-claude")
        self.assertEqual(dropped.door_now()["service"], "bina-claude")
        dropped.say_door("ds", "ds")
        self.assertEqual(dropped.door_now(), {})

    def test_the_watch_keeps_what_the_answering_app_says_of_itself_and_forgets_it_once_it_is_ok(self):
        # DGO-4759: every pass asks the door what the app that answers the group says of itself (relay_group.door_app)
        said = {"id": "bina-claude", "ok": False, "code": "dialog",
                "error": "a dialog stands over the app («Usage limit reached»)"}
        answers, kept, logged = [said, None, RuntimeError("the door broke off mid-answer"), {}], [], []
        self.addCleanup(dropped.say_app)

        def door_app():
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            return got

        def wait(seconds):
            kept.append(dropped.app_now().get("code"))      # what the status would read before this pass
            return not answers or len(kept) > 5             # stopped once every answer was given — or never asked for

        with mock.patch.object(self.service, "choices", lambda: self.C), \
                mock.patch.object(self.service, "door_provider", lambda door, model="": ("", "")), \
                mock.patch.object(self.service, "line", lambda: None), \
                mock.patch.object(self.service, "check_balance", lambda: None), \
                mock.patch.object(self.service, "log", logged.append), \
                mock.patch.object(dropped, "tick", lambda q, **kw: []), \
                mock.patch.object(self.service.relay_group, "door_app", door_app), \
                mock.patch.object(self.service.relay_group.STOP, "wait", wait):
            self.service.watch(self.C, "ds")
        self.assertEqual(kept, [None, "dialog", "dialog", "dialog", None],
                         "kept once said; a pass that did not hear the app, or broke off, moves nothing; forgotten once it is ok")
        self.assertEqual(logged, ["the answering app's word was not read (the door broke off mid-answer)"],
                         "a door that broke off is said, and the watch goes on")

    def test_a_relay_whose_first_session_did_not_open_keeps_what_the_app_says_too(self):
        # DGO-4759 (the second reader): no watch runs before the first session, and the status said only that the
        # group's session was not opened yet — never the app's own word, which is why
        said = {"id": "bina-claude", "ok": False, "code": "dialog", "error": "a dialog stands over the app"}
        q, c = Asker((200, "")), dict(self.C, azaria=dict(self.C["azaria"], on=True))
        self.addCleanup(dropped.say_app)

        def sleep(s):
            raise SystemExit("one idle pass")

        with mock.patch.object(self.service, "choices", lambda: c), \
                mock.patch.object(self.service, "why_idle", lambda c: ""), \
                mock.patch.object(self.service, "another_relay", lambda: ""), \
                mock.patch.object(self.service, "door_provider", lambda door, clock=None: (DS, "deepseek-flash")), \
                mock.patch.object(self.service, "first_session", lambda c: ""), \
                mock.patch.object(self.service, "take_kept", lambda c: ""), \
                mock.patch.object(self.service.relay_group, "GROUP_SETTINGS", None), \
                mock.patch.object(self.service, "start_reports", lambda: None), \
                mock.patch.object(self.service, "start_updates", lambda: None), \
                mock.patch.object(self.service, "start_menu", lambda: None), \
                mock.patch.object(self.service, "start_apply", lambda: None), \
                mock.patch.object(self.service, "tell_idle", lambda *a: None), \
                mock.patch.object(self.service, "say_idle", lambda *a: None), \
                mock.patch.object(self.service, "look_at_bot", lambda *a: None), \
                mock.patch.object(self.service.relay_group, "beat", lambda *a: None), \
                mock.patch.object(self.service.relay_group, "_resolves", lambda host: True), \
                mock.patch.object(self.service.relay_group, "door_app", lambda: said), \
                mock.patch.object(self.service.quick, "shared", lambda: q), \
                mock.patch.object(self.service.time, "sleep", sleep), \
                mock.patch.dict(os.environ, {}):
            self.assertRaises(SystemExit, self.service.main)    # a call, not a `with`: Python compiles 20 nested at most
        self.assertEqual(dropped.app_now().get("code"), "dialog", "kept by the idle loop: the status can say why")


if __name__ == "__main__":
    unittest.main()
