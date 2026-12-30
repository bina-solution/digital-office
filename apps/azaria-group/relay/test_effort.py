#!/usr/bin/env python3
"""The effort of a new session, kept in one setting (azaria.effort, DGO-3976), without redis, a door or Telegram:
    python3 apps/azaria-group/relay/test_effort.py
What is asked: nothing chosen is Extra; a word he says is kept as the level's id and any other word sets nothing; the
relay's own starts name the level he said, else the office's; «… לכל השיחות» and the screen's button set the running
sessions, one after another, and name the ones that did not change; an effort the app did not take is said once."""
import json
import os
import sys
import tempfile
import unittest
import unittest.mock

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, HERE)
import tests_offline  # noqa: E402,F401 — first: no test reaches a real door, vault or settings file (DGO-3338)
import commands      # noqa: E402
import efforts       # noqa: E402
import route         # noqa: E402
import run           # noqa: E402
import server        # noqa: E402
from test_commands import Bot, ev                                      # noqa: E402
from test_desk import FakeRedis                                        # noqa: E402

OPUS = "claude-opus-5-5"
# the door's own shape: the Claude app's models beside the catalog, never a provider of it (test_route.WITH_CLAUDE)
CATALOG = {"models": [{"id": OPUS, "section": "main"}], "routableProviders": ["glm"],
           "groups": [{"id": "glm", "name": "GLM · Z.ai", "models": [{"id": "glm-5.3"}]}]}


def fresh():
    try:
        os.remove(server.SETTINGS)
    except OSError:
        pass


class Keys:
    """The redis commands of the line of asks, over a list and a dict. `asks`: what waits already."""

    def __init__(self, *asks):
        self.k, self.line = {}, [json.dumps(a) for a in asks]

    def cmd(self, op, *a):
        if op == "SET":
            self.k[a[0]] = a[1]
            return "OK"
        if op == "GET":
            return self.k.get(a[0])
        if op == "EXPIRE":
            return 1
        assert a[0] == efforts.APPLY_KEY, (op, a)
        if op == "RPUSH":
            self.line.append(a[1])
            return len(self.line)
        if op == "LINDEX":
            return self.line[int(a[1])] if self.line else None
        if op == "LREM":
            self.line.remove(a[2])
            return 1
        raise AssertionError(op)

    def cmds(self, *commands):
        return [self.cmd(*c) for c in commands]

    def last(self):
        return json.loads(self.k[efforts.APPLIED_KEY])


class Door:
    """Claude's sessions behind the door: GET lists them, POST …/model sets one (`refuse`: the ids the app refuses)."""

    def __init__(self, *rows, refuse=()):
        self.rows, self.refuse, self.calls = {r["id"]: dict(r) for r in rows}, refuse, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if (method, path) == ("GET", "/v1/sessions?engine=claude"):
            return {"sessions": list(self.rows.values())}
        if method == "POST" and path.endswith("/model"):
            sid = path.split("/")[3]
            if sid in self.refuse:
                raise ConnectionError("HTTP 409 the session waits on its person")
            self.rows[sid].update(body)
            return {"model": self.rows[sid]["model"], "effort": self.rows[sid]["effort"]}
        raise AssertionError((method, path))

    def sets(self):
        return [(p.split("/")[3], b) for m, p, b in self.calls if m == "POST"]


def row(sid, effort="medium", model=OPUS, running=True, **kw):
    return dict({"id": sid, "title": "title of " + sid, "model": model, "effort": effort, "running": running}, **kw)


class Levels(unittest.TestCase):
    def test_a_word_is_kept_as_the_levels_id(self):
        for word, level in (("אקסטרה", "xhigh"), ("Extra", "xhigh"), ("xhigh", "xhigh"), ("מקס", "max"), (" High ", "high"),
                            ("בינוני", "medium"), ("low", "low"), ("", ""), ("ברירת מחדל", ""), ("default", "")):
            self.assertEqual(efforts.setting(word), level, word)

    def test_a_word_that_is_no_level_of_the_app_is_none(self):
        for word in ("off", "כבוי", "minimal", "ultracode", "הרבה", None, 5, True):
            self.assertIsNone(efforts.setting(word), word)

    def test_the_nearest_a_model_has(self):
        self.assertEqual(efforts.nearest("xhigh", ["low", "medium", "high", "xhigh", "max"]), "xhigh")
        self.assertEqual(efforts.nearest("xhigh", ["low", "medium", "high"]), "high")      # below it, never above it
        self.assertEqual(efforts.nearest("low", ["medium", "high"]), "medium")             # nothing below: its lowest
        self.assertEqual(efforts.nearest("xhigh", ["off", "high"]), "high")
        self.assertEqual(efforts.nearest("xhigh", []), "")


class Setting(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_nothing_chosen_is_empty_and_the_name_says_extra(self):
        self.assertEqual(server.load_settings()["azaria"]["effort"], "")
        self.assertEqual(route.kept_effort(), "")
        self.assertEqual(efforts.name(route.kept_effort()), "Extra")

    def test_one_setting_from_every_writer(self):
        server.save_settings({"azaria": {"effort": "Max"}})          # the CLI, by the name the app shows
        self.assertEqual(route.kept_effort(), "max")
        route.set_group_effort("high")                               # the group
        self.assertEqual(server.load_settings()["azaria"]["effort"], "high")
        route.set_group_effort("")
        self.assertEqual(server.load_settings()["azaria"]["effort"], "")

    def test_a_wrong_level_is_refused_in_hebrew_and_nothing_is_saved(self):
        for bad in ("off", "גדול", 5, None):
            with self.assertRaises(ValueError) as cm:
                server.save_settings({"azaria": {"effort": bad}})
            self.assertRegex(str(cm.exception), "[א-ת]")
        self.assertFalse(os.path.exists(server.SETTINGS))


class Words(unittest.TestCase):
    def p(self, text, **kw):
        return commands.parse(ev(1, text, **kw)["data"])

    def test_set_effort(self):
        for text, got in (("הגדר מאמץ אקסטרה", ("effort", "אקסטרה")), ("הגדר את המאמץ: מקס", ("effort", "מקס")),
                          ("set effort extra", ("effort", "extra")), ("Set the effort to high.", ("effort", "high")),
                          ("הגדר מאמץ ברירת מחדל", ("effort", "ברירת מחדל")), ("הגדר מאמץ", ("effort", "")),
                          ("הגדר מאמץ אקסטרה לכל השיחות", ("effort_all", "אקסטרה")),
                          ("הגדר מאמץ גבוה לכל הסשנים שרצים עכשיו", ("effort_all", "גבוה")),
                          ("set effort extra for all sessions", ("effort_all", "extra")),
                          ("set effort max for all", ("effort_all", "max"))):
            self.assertEqual(self.p(text), got, text)

    def test_the_model_for_all_running_sessions(self):
        self.assertEqual(self.p("הגדר מודל אופוס לכל השיחות"), ("model_all", "אופוס"))
        self.assertEqual(self.p("set model opus for all sessions"), ("model_all", "opus"))
        self.assertEqual(self.p("הגדר מודל אופוס"), ("model", "אופוס"))

    def test_a_sentence_stays_his_message(self):
        for text in ("הגדר מאמץ גדול יותר לשרת", "המאמץ נמוך מדי", "set effort extra now please", "תן מקס מאמץ",
                     "תעשה את זה לכל השיחות", "קבע מאמץ משותף", "set effort estimates for all", "קבע מאמץ משותף לכולם",
                     "קבע מודל חדש לכולם", "set model access for all sessions"):
            self.assertIsNone(self.p(text), text)

    def test_a_mark_beside_the_word_is_no_other_word(self):
        for text, level in (("הגדר מאמץ «מקס»", "max"), ("הגדר מאמץ ל-גבוה", "high"), ("הגדר מאמץ: אקסטרה!", "xhigh")):
            got = self.p(text)
            self.assertEqual(got and efforts.setting(got[1]), level, text)

    def test_nobody_the_office_named_sets_nothing(self):
        self.assertIsNone(self.p("הגדר מאמץ מקס", out=False))


class GroupCommand(unittest.TestCase):
    def setUp(self):
        fresh()
        self.bot, self.door = Bot(), Door(row("local_a"), row("local_b", "xhigh"), row("local_idle", running=False))
        self.r = Keys()
        self.ctx = unittest.mock.Mock(bot=self.bot, door=self.door, redis_fn=lambda: self.r)
        for name, value in (("answered_here", lambda *a: None), ("language", unittest.mock.Mock(
                words=lambda doc: doc["he"]))):
            p = unittest.mock.patch.object(commands, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_a_level_is_kept_and_said_by_the_name_the_app_shows(self):
        commands.run_effort(ev(5, "הגדר מאמץ מקס"), "מקס", "line", self.ctx)
        self.assertEqual(route.kept_effort(), "max")
        self.assertEqual(len(self.bot.said), 1)
        self.assertIn("Max", self.bot.said[0][1])
        self.assertEqual(self.door.calls, [], "the running sessions stay as they are")

    def test_alone_says_the_level_now_and_the_words(self):
        commands.run_effort(ev(5, "הגדר מאמץ"), "", "line", self.ctx)
        self.assertIn("Extra", self.bot.said[0][1])
        self.assertIn("הגדר מאמץ <רמה>", self.bot.said[0][1])
        self.assertFalse(os.path.exists(server.SETTINGS))

    def test_an_unknown_word_sets_nothing_and_touches_no_session(self):
        commands.run_effort(ev(5, "הגדר מאמץ ענק לכל השיחות"), "ענק", "line", self.ctx, True)
        self.assertIn("«ענק»", self.bot.said[0][1])
        self.assertFalse(os.path.exists(server.SETTINGS))
        self.assertEqual((len(self.bot.said), self.r.line), (1, []))

    def for_all(self, word):
        """His «הגדר מאמץ <word> לכל השיחות», then run.py's own look at the line."""
        commands.run_effort(ev(5, "…"), word, "line", self.ctx, True)
        self.assertEqual(self.door.calls, [], "never in the message's own thread: the relay may start again under it")
        self.assertTrue(run.apply_once(self.r, self.door, self.bot))
        self.assertEqual(self.r.line, [])

    def test_for_all_sets_the_running_ones_and_says_how_many(self):
        self.for_all("אקסטרה")
        self.assertEqual(self.door.sets(), [("local_a", {"effort": "xhigh"})])
        self.assertIn("אחת אחרי השנייה", self.bot.said[0][1])
        self.assertIn("1 הוחלפו, 1 כבר היו כך", self.bot.said[1][1])
        self.assertEqual(self.bot.said[1][0], 5, "below his message")

    def test_one_that_did_not_change_is_named(self):
        self.door.refuse = ("local_a",)
        self.for_all("מקס")
        self.assertIn("לא הוחלפו: «title of local_a»", self.bot.said[1][1])
        self.assertEqual(self.door.rows["local_b"]["effort"], "max", "the next one is still asked")

    def test_a_door_that_is_down_is_said(self):
        self.door = unittest.mock.Mock(side_effect=ConnectionError("no route"), calls=[])
        self.for_all("מקס")
        self.assertEqual(route.kept_effort(), "max", "the setting was kept")
        self.assertIn("הנתב של Claude לא ענה", self.bot.said[1][1])

    def test_an_ask_that_was_not_kept_is_said_at_once(self):
        self.ctx.redis_fn = unittest.mock.Mock(side_effect=ConnectionError("redis is down"))
        commands.run_effort(ev(5, "…"), "מקס", "line", self.ctx, True)
        self.assertEqual((route.kept_effort(), len(self.bot.said)), ("max", 1))
        self.assertIn("הנתב של Claude לא ענה", self.bot.said[0][1])

    def test_the_model_for_all_goes_with_the_offices_level(self):
        route.set_group_effort("max")
        with unittest.mock.patch.object(route, "catalog", lambda door, **kw: CATALOG):
            commands.run_model(ev(5, "…"), "אופוס", "line", self.ctx, False, True)
        self.assertEqual(json.loads(self.r.line[0])["want"], {"model": OPUS, "effort": "max"})


class Running(unittest.TestCase):
    def test_only_what_differs_is_asked_and_only_of_a_running_session(self):
        door = Door(row("local_a", "xhigh", "claude-sonnet-5-5"), row("local_b", "xhigh", OPUS + "[1m]"),
                    row("local_c", "medium", {"provider": "claude", "model": OPUS}), row("pending-1"),
                    row("local_gone", process_gone=True), row("local_idle", running=False))
        got = route.apply_running(door, {"model": OPUS, "effort": "xhigh"})
        # with a model its effort too: each model has a level of its own, and the switch may move it
        self.assertEqual(door.sets(), [("local_a", {"model": OPUS, "effort": "xhigh"}), ("local_c", {"effort": "xhigh"})])
        self.assertEqual(got, {"changed": ["title of local_a", "title of local_c"], "same": 1, "failed": []})

    def test_one_resting_between_his_messages_is_running_too(self):
        door = Door(row("local_rest", running=False, live=True), row("local_closed", running=False, live=False))
        self.assertEqual(route.apply_running(door, {"effort": "max"})["changed"], ["title of local_rest"])

    def test_one_not_read_back_in_time_is_asked_once_more_a_definite_answer_is_not(self):
        door, late, tried = Door(row("local_a", "max"), row("local_b", "max"), row("local_c", "max")), [1], []

        def slow(method, path, body=None):
            sid = path.split("/")[3] if method == "POST" else ""
            if sid:
                tried.append(sid)
            if sid == "local_a" and late:
                late.pop()
                raise ConnectionError("the agent door: HTTP 502 the app's record says {'effort': 'max'}, not {'effort': 'xhigh'}")
            if sid == "local_b":                             # cut from its sentence, whole in the answer (door_json)
                raise type("Refused", (ConnectionError,), {"answer": {"code": "waiting"}})("the agent door: HTTP 409 {")
            return door(method, path, body)
        got = route.apply_running(slow, {"effort": "xhigh"})
        self.assertEqual(tried, ["local_a", "local_b", "local_c", "local_a"])
        self.assertEqual(got, {"changed": ["title of local_c", "title of local_a"], "same": 0, "failed": ["title of local_b"]})

    def test_a_switch_the_app_asks_about_keeps_the_model_and_not_the_level(self):
        door, tried = Door(row("local_a", "medium", "claude-opus-4-8"), row("local_b", "xhigh", "claude-opus-4-8")), []

        def asks(method, path, body=None):
            if method == "POST":
                tried.append((path.split("/")[3], body))
                if "model" in body:
                    raise type("Refused", (ConnectionError,), {"answer": {"code": "not-sent", "error": "nothing was changed: "
                        "the model Opus 5.5 could not be set (the app asked «Switch model?» — cancelled by its own «Cancel»)"}})("502 {")
            return door(method, path, body)
        got = route.apply_running(asks, {"model": OPUS, "effort": "xhigh"})
        both = {"model": OPUS, "effort": "xhigh"}
        self.assertEqual(tried, [("local_a", both), ("local_b", both), ("local_a", {"effort": "xhigh"})])
        self.assertEqual(got, {"changed": ["title of local_a"], "same": 0,
                               "failed": ["title of local_a (claude-opus-4-8)", "title of local_b (claude-opus-4-8)"]})

    def test_a_list_that_did_not_come_is_never_said_as_none_running(self):
        with self.assertRaises(ConnectionError):
            route.apply_running(lambda *a: {"sessions": [{"id": "sess-1", "running": True}], "partial": True}, {"effort": "max"})


class Start(unittest.TestCase):
    def setUp(self):
        fresh()

    def posted(self, text):
        """The body the relay opens a Claude session with, for his message `text`."""
        calls = []

        def door(method, path, body=None):
            calls.append((method, path, body))
            return {"id": "pending-1"} if (method, path) == ("POST", "/v1/sessions") else {}
        route.start(door, "opus", {"provider": route.CLAUDE, "model": OPUS}, {"message_id": 7, "text": text}, "words",
                    pause=lambda s: None)
        return next(b for m, p, b in calls if (m, p) == ("POST", "/v1/sessions"))

    def test_nothing_said_and_nothing_chosen_leaves_it_to_the_door(self):
        # the Claude door names the product's default for every caller (server.mjs): the relay adds nothing of its own
        self.assertNotIn("effort", self.posted("היי אופוס תסכם את השבוע"))

    def test_the_offices_choice_then_his_own_word(self):
        route.set_group_effort("high")
        self.assertEqual(self.posted("היי אופוס תסכם את השבוע")["effort"], "high")
        self.assertEqual(self.posted("היי אופוס מקס תסכם את השבוע")["effort"], "max")


class NotTaken(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_said_below_his_message_once_with_both_levels(self):
        r, bot = FakeRedis(), Bot()
        ctx = unittest.mock.Mock(bot=bot, redis_fn=lambda: r)
        off = {"id": "local_s", "effort_mismatch": {"asked": "xhigh", "got": "medium", "tried": True}}
        said = []
        with unittest.mock.patch.object(route, "dgo_words", lambda code="": route.WORDS["he"]), \
                unittest.mock.patch.object(route, "post", lambda c, d, text: said.append(text) or 1), \
                unittest.mock.patch.object(route, "_prompt_once", unittest.mock.Mock(side_effect=[True, False])):
            route.tell_effort(ctx, {"chat_id": -100, "message_id": 77}, "claude/" + OPUS, off)
            route.tell_effort(ctx, {"chat_id": -100, "message_id": 78}, "claude/" + OPUS, off)
        self.assertEqual(len(said), 1)
        for part in ("Medium", "Extra", "«הגדר מאמץ Extra לכל השיחות»"):
            self.assertIn(part, said[0])

    def test_a_level_of_this_one_message_is_never_advised_for_all(self):
        said, off = [], {"id": "local_s", "effort_mismatch": {"asked": "max", "got": "medium", "tried": True}}
        with unittest.mock.patch.object(route, "dgo_words", lambda code="": route.WORDS["he"]), \
                unittest.mock.patch.object(route, "post", lambda c, d, text: said.append(text) or 1), \
                unittest.mock.patch.object(route, "_prompt_once", lambda *a: True):
            route.tell_effort(unittest.mock.Mock(), {"chat_id": -100, "message_id": 77}, "claude/" + OPUS, off)
        self.assertIn("Max", said[0])
        self.assertNotIn("לכל השיחות", said[0])


class Said(unittest.TestCase):
    """The level in a message that names a model: right after the name, never a word of what he asks."""

    def test_beside_the_model(self):
        for text, level in (("היי אופוס מקס תבדוק", "max"), ("היי אופוס קלוד דסקטופ גבוה תבדוק", "high"),
                            ("/opus max go", "max"), ("היי דיפ סיק נמוך תסכם", "low"), ("אופוס, אקסטרה: תבדוק", "xhigh"),
                            ("היי אופוס במאמץ בינוני תסכם", "medium"), ("היי אופוס, מקס תבדוק את זה", "max"),
                            ("היי אופוס - מקס תבדוק", "max"), ("היי אופוס 5.5 מקס תבדוק", "max"),
                            ("@אופוס 5.5 מקס בדוק", "max"), ("/opus low", "low"), ("/opus high: check it", "high"),
                            ("@opus effort low check it", "low"), ("@opus high effort please", "high")):
            self.assertEqual(route.effort_said(text), level, text)

    def test_a_word_of_the_request_is_no_level(self):
        for text in ("המחיר נמוך מדי בהצעה ללקוח", "low disk on the Dell", "יש עומס גבוה בשרת", "היי אופוס יש עומס גבוה",
                     "היי אופוס המחיר נמוך", "/opus the low disk", "@opus low disk on the Dell",
                     "@opus high load on the HP", "היי אופוס on high priority", "@opus at low cost", "max", "גבוה מדי",
                     "היי", ""):
            self.assertEqual(route.effort_said(text), "", text)


class ScreensAsk(unittest.TestCase):
    """«החל על כולן» on the screen and `dgo azaria-group apply`: the server writes the ask, the relay does it."""

    def setUp(self):
        fresh()
        p = unittest.mock.patch.object(run.route, "catalog", lambda door: CATALOG)
        p.start()
        self.addCleanup(p.stop)

    def test_nothing_asked_touches_nothing(self):
        door = Door(row("local_a"))
        self.assertFalse(run.apply_once(Keys(), door))
        self.assertEqual(door.calls, [])

    def test_the_ask_is_done_said_and_taken_away(self):
        r, door, bot = Keys(), Door(row("local_a"), row("local_b", "xhigh")), Bot()
        ask = server.ask_apply(r)["ask"]
        self.assertEqual(server.apply_state(r), {"asked": ask, "last": None})
        self.assertTrue(run.apply_once(r, door, bot))
        self.assertEqual(door.sets(), [("local_a", {"effort": "xhigh"})])
        self.assertEqual(bot.said, [], "asked on the screen: said there, never in the group")
        last = server.apply_state(r)["last"]
        self.assertIsNone(server.apply_state(r)["asked"])
        self.assertEqual((last["changed"], last["same"], last["failed"]), (["title of local_a"], 1, []))
        self.assertEqual(last["want"], {"effort": "xhigh", "model": OPUS})
        self.assertRegex(last["at"], r"^20\d\d-.*Z$")

    def test_a_model_that_is_not_claudes_is_never_set_on_claudes_sessions(self):
        server.save_settings({"azaria": {"model": "glm", "effort": "max"}})
        door = Door(row("local_a"))
        run.apply_once(Keys({"id": "1"}), door)
        self.assertEqual(door.sets(), [("local_a", {"effort": "max"})])

    def test_a_door_that_is_down_is_said_on_the_screen(self):
        r = Keys({"id": "1"})
        self.assertTrue(run.apply_once(r, unittest.mock.Mock(side_effect=ConnectionError("no route"))))
        self.assertIn("error", r.last())
        self.assertEqual(r.line, [])

    def test_two_asks_are_both_done_in_their_order(self):
        """A model, then a level, both «לכל השיחות» within seconds: the second takes nothing of the first's place."""
        r, door = Keys({"id": "1", "want": {"model": OPUS, "effort": "high"}}, {"id": "2", "want": {"effort": "max"}}), \
            Door(row("local_a", model="claude-sonnet-5-5"))
        self.assertEqual([run.apply_once(r, door) for _ in range(3)], [True, True, False])
        self.assertEqual([b for _, b in door.sets()], [{"model": OPUS, "effort": "high"}, {"effort": "max"}])

    def test_one_cut_in_the_middle_waits_for_the_next_start(self):
        r = Keys({"id": "1"})
        with self.assertRaises(KeyboardInterrupt):
            run.apply_once(r, unittest.mock.Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(len(r.line), 1)


if __name__ == "__main__":
    unittest.main()
