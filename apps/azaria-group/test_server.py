#!/usr/bin/env python3
"""azaria-group's service without redis, Telegram or a door (DGO-2504):  python3 apps/azaria-group/test_server.py
The office's choices are one file every channel writes; a wrong value is refused in Hebrew and never half-saved; the
group's messages and its desk are read from the relay's own keys; the grade is the channel's one grader."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(HERE, "server"))
import server  # noqa: E402

CHAT = "-1001234567890"


class FakeRedis:
    def __init__(self, kv=None):
        self.kv = kv or {}

    def cmds(self, *commands):
        out = []
        for c in commands:
            op, key = c[0], c[1]
            v = self.kv.get(key)
            if op == "GET":
                out.append(v)
            elif op == "HGETALL":
                flat = []
                for k, x in (v or {}).items():
                    flat += [k, x]
                out.append(flat)
            elif op == "HKEYS":
                out.append(list((v or {}).keys()))
            elif op == "HMGET":
                out.append([(v or {}).get(f) for f in c[2:]])
            elif op == "XREVRANGE":
                out.append(v or [])
            elif op == "LINDEX":
                out.append(v[int(c[2])] if v else None)
            else:
                raise AssertionError(op)
        return out


def fresh():
    try:
        os.remove(server.SETTINGS)
    except OSError:
        pass


class SettingsTests(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_a_new_office_starts_from_the_defaults_with_no_company_in_them(self):
        st = server.load_settings()
        self.assertEqual(st["group"], {"title": "", "chat_id": "", "source": "account"})
        self.assertTrue(st["azaria"]["on"])
        self.assertNotIn("Bina", json.dumps(st, ensure_ascii=False))

    def test_a_change_is_merged_and_kept_in_one_file(self):
        server.save_settings({"azaria": {"mode": "addressed"}, "group": {"chat_id": CHAT}})
        server.save_settings({"reports": [{"id": "door-daily", "on": True, "at": "07:30"}]})
        st = server.load_settings()
        self.assertEqual(st["azaria"]["mode"], "addressed")
        self.assertTrue(st["azaria"]["on"], "a partial change keeps the rest")
        self.assertEqual(st["group"]["chat_id"], CHAT)
        rep = {r["id"]: r for r in st["reports"]}
        self.assertEqual((rep["door-daily"]["on"], rep["door-daily"]["at"]), (True, "07:30"))
        self.assertFalse(rep["board-news"]["on"])

    def test_azaria_by_her_name_is_off(self):
        # DGO-3338: «azaria» / «עזריה» on the screen or the CLI is Azaria herself — the answerer, «off»
        for name in ("azaria", "Azaria", "עזריה"):
            self.assertEqual(server.check({"azaria": {"model": name}})["azaria"]["model"], "off", name)

    def test_wrong_values_are_refused_in_hebrew_and_nothing_is_saved(self):
        for bad in ({"azaria": {"mode": "sometimes"}}, {"azaria": {"door": "gpt"}}, {"azaria": {"door": "claude"}},
                    {"azaria": {"model": "אופוס"}}, {"azaria": {"model": "opus now"}}, {"provider": "signal"},
                    {"colour": "red"}, {"reports": [{"id": "herd", "at": "25:00"}]}):
            with self.assertRaises(ValueError) as cm:
                server.save_settings(bad)
            self.assertRegex(str(cm.exception), "[א-ת]", "refused in Hebrew")
        self.assertFalse(os.path.exists(server.SETTINGS))

    def test_a_reports_cadence_in_days_is_kept_and_a_wrong_one_refused(self):
        # DGO-3298 (msg 4628): the search report once in two weeks
        rep = {r["id"]: r for r in server.load_settings()["reports"]}
        self.assertEqual(rep["search"]["every"], 1, "every day, as before")
        self.assertNotIn("every", rep["shabbat"], "the Shabbat's summary keeps its own week")
        server.save_settings({"reports": [{"id": "search", "on": True, "every": 14}]})
        rep = {r["id"]: r for r in server.load_settings()["reports"]}
        self.assertEqual((rep["search"]["on"], rep["search"]["at"], rep["search"]["every"]), (True, "07:00", 14))
        self.assertEqual(rep["herd"]["every"], 1)
        for bad in ({"reports": [{"id": "search", "every": 0}]}, {"reports": [{"id": "search", "every": 366}]},
                    {"reports": [{"id": "search", "every": "14"}]}, {"reports": [{"id": "search", "every": True}]},
                    {"reports": [{"id": "search", "every": 1.5}]}, {"reports": [{"id": "shabbat", "every": 7}]}):
            with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                server.save_settings(bad)
            self.assertRegex(str(cm.exception), "[א-ת]", "refused in Hebrew")
        self.assertEqual({r["id"]: r for r in server.load_settings()["reports"]}["search"]["every"], 14)

    def test_a_cadence_of_the_wrong_kind_in_the_file_is_every_day(self):
        with open(server.SETTINGS, "w", encoding="utf-8") as fh:
            json.dump({"reports": [{"id": "search", "on": True, "every": "14"}, {"id": "herd", "every": True},
                                   {"id": "desk", "every": 7}, {"id": "shabbat", "every": 7}]}, fh)
        rep = {r["id"]: r for r in server.load_settings()["reports"]}
        self.assertEqual((rep["search"]["every"], rep["herd"]["every"], rep["desk"]["every"]), (1, 1, 7))
        self.assertNotIn("every", rep["shabbat"])

    def test_the_search_report_takes_phrases_and_sites_as_the_cli_writes_them(self):
        server.save_settings({"search": {"phrases": "פתרונות תוכנה לעסקים|  הלשכה   הדיגיטלית ",
                                         "sites": "https://www.Digital-Office.co.il/he, bina-solutions.co.il"}})
        st = server.load_settings()["search"]
        self.assertEqual(st["phrases"], ["פתרונות תוכנה לעסקים", "הלשכה הדיגיטלית"])
        self.assertEqual(st["sites"], ["digital-office.co.il", "bina-solutions.co.il"], "a domain, never an address")
        self.assertIn("search", [r["id"] for r in server.load_settings()["reports"]])
        for bad in ({"search": {"sites": "not a domain"}}, {"search": {"sites": "co.il"}}, {"search": {"phrases": ["x" * 81]}},
                    {"search": {"phrases": "|".join("p%d" % i for i in range(9))}}, {"search": {"engine": "bing"}}):
            with self.assertRaises(ValueError) as cm:
                server.save_settings(bad)
            self.assertRegex(str(cm.exception), "[א-ת]", "refused in Hebrew")
        self.assertEqual(server.load_settings()["search"]["sites"], ["digital-office.co.il", "bina-solutions.co.il"])


class ReadTests(unittest.TestCase):
    def setUp(self):
        fresh()

    def test_the_feed_is_the_relays_memory_with_who_answered(self):
        r = FakeRedis({
            server.STATUS_KEY: json.dumps({"chat": "G", "chat_id": CHAT}),
            server.MSGS % CHAT: {"1610": json.dumps({"sender": "ED", "at": "2026-11-23T10:12:00Z", "text": "ת״ז"}),
                                 "1611": json.dumps({"sender": "Azaria", "at": "2026-11-25T09:01:00Z", "text": "קיבלתי"}),
                                 "1612": json.dumps({"sender": "ED", "at": "2026-11-25T09:05:00Z", "text": "תודה"})},
            server.ANSWERS: {CHAT + ":1610:1611": "1"},
        })
        msgs = server.feed(10, r)
        self.assertEqual([m["msg"] for m in msgs], [1610, 1611, 1612], "oldest first")
        self.assertTrue(msgs[0]["answered"])
        self.assertTrue(msgs[1]["bot"], "the answer is the bot's own message")
        self.assertFalse(msgs[2]["answered"] or msgs[2]["bot"])

    def test_no_group_known_is_an_empty_feed_not_an_error(self):
        self.assertEqual(server.feed(10, FakeRedis()), [])

    def test_the_desk_lists_only_open_requests_oldest_first(self):
        recs = {"a": json.dumps({"message_id": 9, "state": "working", "at": "2026-11-10T00:00:00Z", "items": ["DGO-1"],
                                 "promises": [{"what": "עד מחר"}]}),
                "b": json.dumps({"message_id": 7, "state": "received", "at": "2026-11-09T00:00:00Z"}),
                "c": json.dumps({"message_id": 5, "state": "closed", "at": "2026-11-01T00:00:00Z"})}
        out = server.desk_open(FakeRedis({server.REQUESTS: recs}))
        self.assertEqual([d["msg"] for d in out], [7, 9])
        self.assertEqual(out[1]["promise"], "עד מחר")
        self.assertEqual([d["stopped"] for d in out], ["", ""], "nobody's carrier died: nothing reads stopped")

    def test_a_request_whose_carrier_died_reads_stopped_unless_a_lane_holds_it(self):
        """DGO-3646: its worker killed by the app's restart, the screen said «בעבודה» for hours."""
        why = "its maker, session local_aed49b4a, stopped at 2026-12-17T23:07:34+00:00: killed mid-turn"
        rec = {"chat_id": CHAT, "message_id": 5763, "state": "working", "at": "2026-12-18T00:14:00Z", "items": ["DGO-3643"],
               "promises": [{"what": "worker local_aed49b4a carries it", "due": "2026-12-19T00:00:00Z",
                             "ended": "2026-12-18T01:00:00Z", "ended_why": why, "kept": False}]}
        r = FakeRedis({server.REQUESTS: {"%s:5763" % CHAT: json.dumps(rec)}})
        self.assertEqual(server.desk_open(r)[0]["stopped"], why)
        r.kv["dgo:desk:lanes"] = {"lane-1": json.dumps({"key": "%s:5763" % CHAT, "session": "local_x"})}
        self.assertEqual(server.desk_open(r)[0]["stopped"], "", "a lane carries it: «בעבודה»")
        odd = dict(rec, promises=["a promise written as words"] + rec["promises"])
        r = FakeRedis({server.REQUESTS: {"%s:5763" % CHAT: json.dumps(odd)}})
        self.assertEqual(len(server.desk_open(r)), 1, "one odd record never empties the panel (the second reader)")

    def test_status_grades_the_relays_own_state(self):
        import time
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        r = FakeRedis({server.STATUS_KEY: json.dumps({"chat": "G", "chat_id": CHAT, "at": now, "session": "local_x"})})
        acc = {"connected": True, "reason": "", "me": {"name": "ED"}, "flow": {"error": ""}}
        st = server.status(r, acc=acc, ask_account=False)
        self.assertEqual(st["grade"], "ok", st["problems"])
        self.assertEqual(st["group"]["chat_id"], CHAT, "the relay's group until one is chosen on the screen")
        self.assertEqual(server.status(FakeRedis(), ask_account=False)["grade"], "down", "no relay status at all")

    def test_a_relay_started_with_the_title_only_still_shows_its_group_once_it_learned_the_id(self):
        r = FakeRedis({server.STATUS_KEY: json.dumps({"chat": "G", "chat_id": -1001234567890})})
        self.assertEqual(server.status(r, ask_account=False)["group"], {"title": "G", "chat_id": CHAT})


class TypeTests(unittest.TestCase):
    """The second reader: `group=-100…` stored a string where a section belongs and every read died after it."""

    def setUp(self):
        fresh()

    def test_every_leaf_has_its_kind(self):
        for bad in ({"group": "-100123"}, {"azaria": False}, {"azaria": {"on": "false"}}, {"azaria": {"on": 0}},
                    {"azaria": {"onn": True}}, {"access": {"people": "ED"}}, {"group": {"chat_id": "abc"}},
                    {"reports": [{"id": "heard", "on": True}]}, {"reports": {"herd": True}},
                    {"reports": [{"id": "herd", "on": "yes"}]}, {"reports": [{"id": "herd", "colour": 1}]},
                    {}, [], "x"):
            with self.assertRaises(ValueError, msg=repr(bad)) as cm:
                server.save_settings(bad)
            self.assertRegex(str(cm.exception), "[א-ת]")
        self.assertFalse(os.path.exists(server.SETTINGS), "nothing half-saved")

    def test_a_chat_id_given_as_a_number_is_kept_as_the_office_writes_it(self):
        st = server.save_settings({"group": {"chat_id": -1001234567890}})
        self.assertEqual(st["group"]["chat_id"], "-1001234567890")

    def test_a_report_added_later_appears_in_an_office_that_already_has_a_file(self):
        with open(server.SETTINGS, "w", encoding="utf-8") as fh:
            json.dump({"reports": [{"id": "herd", "on": True, "at": "10:00"}]}, fh)
        ids = [r["id"] for r in server.load_settings()["reports"]]
        self.assertEqual(ids, list(server.REPORT_IDS))
        self.assertTrue({r["id"]: r for r in server.load_settings()["reports"]}["herd"]["on"])

    def test_a_relay_status_that_is_not_an_object_is_no_status(self):
        r = FakeRedis({server.STATUS_KEY: "[1,2]"})
        self.assertIsNone(server.relay_status(r)[0])


class HandlerTests(unittest.TestCase):
    """The HTTP door itself, on a real socket: every request ends with an answer, in Hebrew when refused."""

    @classmethod
    def setUpClass(cls):
        import threading
        from http.server import ThreadingHTTPServer
        cls.saved = (server.relay_status, server.account)
        server.relay_status = lambda r=None: (None, "")          # no redis here
        server.account = lambda: None
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        server.relay_status, server.account = cls.saved

    def setUp(self):
        fresh()

    def req(self, method, path, body=None, headers=None):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=headers or {})
        r = c.getresponse()
        return r.status, r.getheader("content-type") or "", r.read()

    def test_the_screen_is_served_for_the_root_and_each_tab_and_its_files_under_a_tab_too(self):
        for p in ("/", "/azaria", "/reports"):
            code, ctype, _ = self.req("GET", p)
            self.assertEqual((code, ctype.split(";")[0]), (200, "text/html"), p)
        code, ctype, _ = self.req("GET", "/reports/static/app.css")
        self.assertEqual((code, ctype.split(";")[0]), (200, "text/css"), "a tab address with a trailing slash")
        for p in ("/healthz/", "/ops/", "/api/settings/"):
            self.assertEqual(self.req("GET", p)[0], 200, p)
        self.assertEqual(self.req("GET", "/static/../server/server.py")[0], 404)

    def test_refusals_are_answers_in_hebrew(self):
        cases = [("POST", "/api/settings", b"[1,2]", {}), ("POST", "/api/settings", b'{"group":"x"}', {}),
                 ("GET", "/api/feed?n=abc", None, {}), ("GET", "/api/feed?n=-3", None, {}),
                 ("POST", "/feed", b"x", {})]
        for m, p, b, h in cases:
            code, _, raw = self.req(m, p, b, h)
            self.assertEqual(code, 400, (m, p))
            self.assertRegex(json.loads(raw)["detail"], "[א-ת]")

    def test_a_negative_length_is_refused_not_read_forever(self):
        import socket
        s = socket.create_connection(("127.0.0.1", self.port), timeout=10)
        s.sendall(b"POST /api/settings HTTP/1.1\r\nHost: x\r\nContent-Length: -1\r\n\r\n")
        self.assertIn(b" 400 ", s.recv(200))
        s.close()

    def test_settings_round_trip_and_the_ops_contract(self):
        code, _, raw = self.req("POST", "/api/settings", json.dumps({"azaria": {"mode": "addressed"}}).encode())
        self.assertEqual((code, json.loads(raw)["azaria"]["mode"]), (200, "addressed"))
        code, _, raw = self.req("POST", "/settings", b"{}")
        doc = json.loads(raw)
        self.assertEqual((doc["ok"], doc["op"], doc["data"]["azaria"]["mode"]), (True, "settings", "addressed"))
        self.assertEqual(json.loads(self.req("GET", "/ops")[2])["ops"], server.OPS)
        st = json.loads(self.req("GET", "/api/status")[2])
        self.assertEqual(st["grade"], "down")
        self.assertFalse(st["enforced"], "the switches are not obeyed until the relay reads them")


class RoundTwoTests(unittest.TestCase):
    """The second reader's second round."""

    def setUp(self):
        fresh()

    def test_a_name_typed_without_the_id_still_shows_the_relays_id(self):
        server.save_settings({"group": {"title": "X", "chat_id": ""}})
        g = server.group_of(server.load_settings(), {"chat": "Bina", "chat_id": CHAT})
        self.assertEqual(g, {"title": "X", "chat_id": CHAT})

    def test_a_telegram_app_that_is_down_still_counts_where_the_relay_hears_through_it(self):
        self.assertTrue(server.account_matters({"chat": "G"}), "a relay from before `source`: the account stream")
        self.assertTrue(server.account_matters({"source": "account"}))
        self.assertFalse(server.account_matters({"source": "bot"}))
        self.assertFalse(server.account_matters(None))
        import time
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        r = FakeRedis({server.STATUS_KEY: json.dumps({"chat": "G", "chat_id": CHAT, "at": now})})
        st = server.status(r, ask_account=False)        # the account never answered
        self.assertEqual(st["grade"], "waits", "telegram down is «something waits», not «works»")

    def test_an_old_file_with_a_wrong_kind_shows_the_default(self):
        with open(server.SETTINGS, "w", encoding="utf-8") as fh:
            json.dump({"azaria": {"on": "false", "mode": "sometimes"}, "group": "-100",
                       "reports": [{"id": "herd", "on": "yes", "at": "99:99"}]}, fh)
        st = server.load_settings()
        self.assertTrue(st["azaria"]["on"] is True and st["azaria"]["mode"] == "all")
        self.assertEqual(st["group"], {"title": "", "chat_id": "", "source": "account"})
        rep = {r["id"]: r for r in st["reports"]}["herd"]
        self.assertEqual((rep["on"], rep["at"]), (False, "09:30"))


class BotSourceTests(unittest.TestCase):
    """«שומעים את הקבוצה דרך» = «הבוט של הלשכה» (azg-201): a choice like the others, and the bot is what is graded."""

    def setUp(self):
        fresh()

    def test_the_source_is_a_choice_and_a_wrong_one_is_refused(self):
        self.assertEqual(server.save_settings({"group": {"source": "bot"}})["group"]["source"], "bot")
        with self.assertRaises(ValueError):
            server.save_settings({"group": {"source": "carrier-pigeon"}})
        self.assertEqual(server.load_settings()["group"]["source"], "bot", "nothing half-saved")

    def test_heard_through_the_bot_the_bot_is_graded_and_the_account_never_asked(self):
        import time
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        server.save_settings({"group": {"chat_id": CHAT, "source": "bot"}})
        asked = []
        saved = server.account
        server.account = lambda: asked.append(1) or {"connected": False}
        try:
            r = FakeRedis({server.STATUS_KEY: json.dumps({"chat": "G", "chat_id": CHAT, "at": now, "source": "bot"}),
                           server.BOT_KEY: json.dumps({"bot": "b", "reads_all": True, "member": "administrator",
                                                       "polled_at": now, "error": "", "at": now})})
            st = server.status(r)
            self.assertEqual((st["grade"], st["bot"]["bot"], asked), ("ok", "b", []))
            st = server.status(FakeRedis({server.STATUS_KEY: json.dumps({"chat": "G", "at": now, "source": "bot"})}))
            self.assertEqual(st["grade"], "down", "a bot nobody reads is a group nobody hears")
        finally:
            server.account = saved


class PeopleTests(unittest.TestCase):
    """azg-401: a person is their Telegram id (what a command is allowed by) and a name to read it by."""

    def setUp(self):
        fresh()

    def test_a_person_starts_with_an_id_and_a_name_alone_is_refused(self):
        st = server.save_settings({"access": {"people": ["5001  משה כהן ", "5002"]}})
        self.assertEqual(st["access"]["people"], ["5001 משה כהן", "5002"])
        self.assertEqual(server.people_ids(st["access"]), ["5001", "5002"])
        with self.assertRaises(ValueError):
            server.save_settings({"access": {"people": ["משה"]}})
        self.assertEqual(server.load_settings()["access"]["people"], ["5001 משה כהן", "5002"], "nothing half-saved")

    def test_the_feed_carries_the_speakers_id_for_the_screen_to_offer(self):
        server.save_settings({"group": {"chat_id": CHAT, "title": "דוגמה פיתוח"}})
        msgs = {"7": json.dumps({"sender": "משה", "at": "2026-11-25T10:00:00Z", "text": "היי", "sender_id": 5001}),
                "8": json.dumps({"sender": "ישן", "at": "2026-11-25T10:01:00Z", "text": "לפני"}),
                "9": json.dumps({"sender": "דוגמה פיתוח", "at": "2026-11-25T10:02:00Z", "text": "מנהל אנונימי",
                                 "sender_id": 1234567890})}
        r = FakeRedis({server.MSGS % CHAT: msgs, server.ANSWERS: {}})
        rows = server.feed(10, r)
        self.assertEqual([(m["msg"], m["sender_id"]) for m in rows], [(7, "5001"), (8, ""), (9, "")],
                         "the group speaking as itself is never offered as a person (the second reader)")

    def test_a_bot_office_never_locks_everyone_out(self):
        server.save_settings({"group": {"chat_id": CHAT, "source": "bot"}})
        with self.assertRaises(ValueError):
            server.save_settings({"access": {"only_approved": True}})
        server.save_settings({"access": {"people": ["5001 משה"], "only_approved": True}})
        with self.assertRaises(ValueError):
            server.save_settings({"access": {"people": []}})       # removing the last one, with the switch on
        self.assertEqual(server.load_settings()["access"]["people"], ["5001 משה"])

    def test_an_old_name_only_entry_drops_alone_and_a_long_name_is_cut_not_refused(self):
        with open(server.SETTINGS, "w", encoding="utf-8") as fh:
            json.dump({"access": {"people": ["ED", "5001 משה", "٥٠٠١ ספרות"]}}, fh, ensure_ascii=False)
        self.assertEqual(server.load_settings()["access"]["people"], ["5001 משה"],
                         "the valid entry stays (a next save would otherwise erase it); non-ASCII digits are no id")
        st = server.save_settings({"access": {"people": ["5002 " + "א" * 200]}})
        self.assertEqual(len(st["access"]["people"][0]), 100)


class CliTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, HERE)

    def test_set_words_become_the_change_the_api_takes(self):
        import cli
        self.assertEqual(cli.change_of(["azaria.on=false", "azaria.mode=addressed", "reports.herd.at=09:00",
                                        "provider=telegram"]),
                         {"azaria": {"on": False, "mode": "addressed"}, "reports": [{"id": "herd", "at": "09:00"}],
                          "provider": "telegram"})

    def test_a_reports_switch_and_its_hour_in_one_set(self):
        import cli
        self.assertEqual(cli.change_of(["reports.herd=on", "reports.herd.at=09:00"]),
                         {"reports": [{"id": "herd", "on": True, "at": "09:00"}]})

    def test_a_reports_cadence_is_a_number_of_days(self):
        import cli
        self.assertEqual(cli.change_of(["reports.search=on", "reports.search.every=14"]),
                         {"reports": [{"id": "search", "on": True, "every": 14}]})
        self.assertEqual(cli.change_of(["reports.search.every=two"]), {"reports": [{"id": "search", "every": "two"}]},
                         "not a number: sent as typed, and the service says why it refuses")

    def test_a_group_named_yes_stays_a_name(self):
        import cli
        self.assertEqual(cli.change_of(["group.title=yes"]), {"group": {"title": "yes"}})

    def test_the_updates_window_and_a_kind_in_one_set(self):
        # the brief's own words (DGO-3317): ./dgo azaria-group set updates.window=5 updates.kinds.comment=false
        import cli
        self.assertEqual(cli.change_of(["updates.window=5", "updates.kinds.comment=false", "updates.on=off"]),
                         {"updates": {"window": "5", "kinds": {"comment": False}, "on": False}})


class UpdatesTests(unittest.TestCase):
    """The item updates' choices (relay/updates.py, DGO-3317): one file the screen, the CLI and the API write."""

    def setUp(self):
        fresh()

    def test_an_office_starts_with_them_on_every_kind_but_edits_one_message_in_five_minutes(self):
        u = server.load_settings()["updates"]
        self.assertEqual((u["on"], u["window"], u["photos"]), (True, 5, True))
        self.assertEqual(u["kinds"], {"created": True, "status": True, "comment": True, "files": True, "edits": False})

    def test_a_kind_switched_alone_keeps_the_others_and_the_window_comes_as_the_cli_types_it(self):
        server.save_settings({"updates": {"window": "10", "kinds": {"comment": False}}})
        server.save_settings({"updates": {"kinds": {"edits": True}}})
        u = server.load_settings()["updates"]
        self.assertEqual(u["window"], 10)
        self.assertEqual(u["kinds"], {"created": True, "status": True, "comment": False, "files": True, "edits": True})

    def test_a_wrong_window_or_kind_is_refused_in_hebrew_and_nothing_is_saved(self):
        for bad in ({"updates": {"window": 0}}, {"updates": {"window": 61}}, {"updates": {"window": True}},
                    {"updates": {"kinds": {"likes": True}}}, {"updates": {"kinds": {"comment": "no"}}},
                    {"updates": {"kinds": {}}}):
            with self.assertRaises(ValueError) as cm:
                server.save_settings(bad)
            self.assertRegex(str(cm.exception), "[א-ת]")
        self.assertFalse(os.path.exists(server.SETTINGS))

    def test_a_file_that_names_some_kinds_keeps_the_rest_at_their_defaults(self):
        os.makedirs(os.path.dirname(server.SETTINGS), exist_ok=True)
        with open(server.SETTINGS, "w", encoding="utf-8") as fh:
            json.dump({"updates": {"kinds": {"files": False}}}, fh)
        u = server.load_settings()["updates"]
        self.assertEqual((u["kinds"]["files"], u["kinds"]["created"], u["kinds"]["edits"]), (False, True, False))

    def test_the_status_carries_what_the_poster_last_did(self):
        doc = {"next": None, "last": {"result": "נשלח", "lines": 3}, "examples": {}, "zone": "UTC"}
        r = FakeRedis({"dgo:azaria-group:updates": json.dumps(doc, ensure_ascii=False)})
        self.assertEqual(server.updates_state(r), doc)


class ReportsStateTests(unittest.TestCase):
    """The screen shows what each scheduled report did last and the office's clock (azg-502, relay/reports.py)."""

    def setUp(self):
        fresh()

    def test_the_status_carries_what_the_scheduler_said(self):
        doc = {"door-daily": {"day": "2026-11-25", "at": "07:30", "result": "נשלח"}, "zone": "Asia/Jerusalem"}
        r = FakeRedis({server.REPORTS_KEY: json.dumps(doc, ensure_ascii=False)})
        self.assertEqual(server.reports_state(r), doc)
        self.assertEqual(server.status(r, ask_account=False)["reports"], doc)

    def test_nothing_written_yet_or_a_broken_copy_is_none_never_an_error(self):
        self.assertIsNone(server.reports_state(FakeRedis()))
        self.assertIsNone(server.reports_state(FakeRedis({server.REPORTS_KEY: "{not json"})))
        self.assertIsNone(server.reports_state(FakeRedis({server.REPORTS_KEY: "[1]"})))

        class Down:
            def cmds(self, *c):
                raise OSError("redis down")
        self.assertIsNone(server.reports_state(Down()))


class ModelChoicesTests(unittest.TestCase):
    """The screen's «מי עונה בקבוצה» list, the relay's own «/» menu rows (msg 5050: a choice from a list)."""

    def test_the_status_carries_the_names_that_route_now(self):
        rows = [{"v": "ds", "d": "DeepSeek · deepseek-flash"}, {"v": "opus", "d": "Claude · claude-opus-5-5"}]
        r = FakeRedis({server.MODELS_KEY: json.dumps(rows, ensure_ascii=False)})
        self.assertEqual(server.models_state(r), rows)
        self.assertEqual(server.status(r, ask_account=False)["models"], rows)

    def test_nothing_written_yet_or_a_broken_copy_is_an_empty_list_never_an_error(self):
        self.assertEqual(server.models_state(FakeRedis()), [])
        self.assertEqual(server.models_state(FakeRedis({server.MODELS_KEY: "{not json"})), [])
        self.assertEqual(server.models_state(FakeRedis({server.MODELS_KEY: '{"v":"opus"}'})), [])
        self.assertEqual(server.models_state(FakeRedis({server.MODELS_KEY: '[{"v":"opus"},{"v":""},{"d":"x"}]'})),
                         [{"v": "opus", "d": ""}])

        class Down:
            def cmds(self, *c):
                raise OSError("redis down")
        self.assertEqual(server.models_state(Down()), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
