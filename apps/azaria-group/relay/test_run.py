#!/usr/bin/env python3
"""run.py — the relay as azaria-group's service, driven by the office's choices (azg-301, DGO-2504):
    python3 apps/azaria-group/relay/test_run.py
Each switch of the screen reaches the relay as what it means, and the relay says why it does not run."""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ["AZARIA_GROUP_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, HERE)
import run  # noqa: E402


def write(doc):
    with open(os.path.join(os.environ["AZARIA_GROUP_DATA"], "settings.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)


class RunTests(unittest.TestCase):

    def test_no_group_or_switched_off_says_why_and_does_not_run(self):
        write({})
        self.assertIn("no group is chosen", run.why_idle(run.choices()))
        write({"group": {"chat_id": "-100123"}, "azaria": {"on": False}})
        self.assertIn("switched off", run.why_idle(run.choices()))
        write({"group": {"chat_id": "-100123"}, "provider": "whatsapp"})
        self.assertIn("whatsapp", run.why_idle(run.choices()))
        write({"group": {"chat_id": "-100123"}})
        self.assertEqual(run.why_idle(run.choices()), "")

    def test_the_choices_become_the_relays_settings(self):
        write({"group": {"chat_id": "-100123"}, "azaria": {"door": "ds", "mode": "addressed"}})
        env = run.env_for(run.choices())
        self.assertEqual((env["AGENT_URL"], env["RELAY_AGENT_SERVICE"], env["RELAY_MODE"]),
                         ("http://bina-ds:3081", "bina-ds", "addressed"))
        self.assertEqual(env["RELAY_SETTINGS_FROM"], "azaria-group", "the screen then says the switches are obeyed")
        self.assertEqual(env["AGENT_TOKEN_FILE"], "", "the token comes from the vault, never another app's volume")
        self.assertTrue(env["SESSION_FILE"].endswith(os.path.join("relay", "session")))
        self.assertNotIn("DESK_SWEEP_SECONDS", env)
        write({"group": {"chat_id": "-100123"}, "azaria": {"desk": False, "renew": False}})
        env = run.env_for(run.choices())
        self.assertEqual(env["DESK_SWEEP_SECONDS"], "0")
        self.assertEqual(env["RELAY_SILENT_SECONDS"], "0")
        self.assertGreater(float(env["RELAY_ROTATE_SECONDS"]), 1e9)
        self.assertEqual(env["RELAY_AGENT_SERVICE"], "bina-claude", "the office's Claude by default")

    def test_a_group_heard_through_the_bot_is_read_off_the_apps_own_stream(self):
        write({"group": {"chat_id": "-100123", "source": "bot"}})
        env = run.env_for(run.choices())
        self.assertEqual((env["RELAY_STREAM"], env["RELAY_SOURCE"]), ("dgo:flow:azaria-group", "bot"))
        write({"group": {"chat_id": "-100123"}})
        env = run.env_for(run.choices())
        self.assertEqual((env["RELAY_STREAM"], env["RELAY_SOURCE"]), ("", "account"),
                         "the account's stream, as before — an empty value is the relay's default")
        self.assertIsNone(run.start_bot(run.choices()), "no bot reader where the account hears the group")

    def test_a_wrong_value_in_the_file_is_the_default_never_a_crash(self):
        write({"group": "-100", "azaria": {"door": "gpt", "on": "false"}})
        c = run.choices()
        self.assertEqual((c["azaria"]["door"], c["azaria"]["on"]), ("claude", True))
        self.assertIn("no group is chosen", run.why_idle(c))


class SecondReaderTests(unittest.TestCase):
    """The second reader of stage 2: a new office has no session; a relay raised by hand may still answer."""

    def setUp(self):
        os.environ["SESSION_FILE"] = os.path.join(os.environ["AZARIA_GROUP_DATA"], "relay-session-test")
        try:
            os.remove(os.environ["SESSION_FILE"])
        except OSError:
            pass

    def test_a_new_office_opens_its_first_session_with_a_brief_it_can_be_found_by(self):
        briefs = []
        saved = run.relay_group.start_session
        run.relay_group.start_session = lambda text, tp: briefs.append(text) or "local_first"
        try:
            self.assertEqual(run.first_session({"group": {"title": "G", "chat_id": "-1"}}), "ok")
        finally:
            run.relay_group.start_session = saved
        with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
            self.assertEqual(fh.read().splitlines()[0], "local_first")
        self.assertTrue(run.relay_group.brief_marker(briefs[0]).startswith("session-"),
                        "a start the door cannot confirm is found by this brief's own marker")
        self.assertEqual(run.first_session({"group": {}}), "ok", "kept: never a second first session")

    def test_a_first_session_the_door_did_not_open_waits_never_crashes(self):
        saved = run.relay_group.start_session

        def refuse(text, tp):
            raise ConnectionError("the vault did not give bina-claude's token (HTTP 403)")
        run.relay_group.start_session = refuse
        try:
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "")
        finally:
            run.relay_group.start_session = saved
        self.assertFalse(os.path.exists(os.environ["SESSION_FILE"]))

    def test_a_start_that_may_have_opened_one_is_looked_for_and_never_repeated_within_the_gap(self):
        tried = os.path.join(os.path.dirname(os.environ["SESSION_FILE"]), "first-start")
        try:
            os.remove(tried)
        except OSError:
            pass
        starts, looked = [], []
        s1, s2 = run.relay_group.start_session, run.relay_group.session_started_since

        def unconfirmed(text, tp):
            starts.append(text)
            raise ConnectionError('the agent door did not start a session: HTTP 504 "code":"unknown"')
        run.relay_group.start_session = unconfirmed
        run.relay_group.session_started_since = lambda at, tp, tries=6, every=10.0, marker="": looked.append(marker) or ""
        try:
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "")
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "")
            self.assertEqual(len(starts), 1, "never a second first session within the gap")
            self.assertTrue(looked and looked[0].startswith("session-"), "looked for by the first brief's marker")
            run.relay_group.session_started_since = lambda at, tp, tries=6, every=10.0, marker="": "local_late"
            self.assertEqual(run.first_session({"group": {"chat_id": "-1"}}), "ok")
            with open(os.environ["SESSION_FILE"], encoding="utf-8") as fh:
                self.assertEqual(fh.read().splitlines()[0], "local_late", "the late one is kept")
        finally:
            run.relay_group.start_session, run.relay_group.session_started_since = s1, s2

    def test_a_relay_that_said_it_waits_is_still_another_relay(self):
        import time
        now = time.time()
        old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600))
        later = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 300))
        saved = run.server.relay_status
        try:
            run.server.relay_status = lambda r=None: ({"at": old, "next_write_by": later, "settings_from": ""}, "")
            self.assertIn("another relay", run.another_relay(now), "a door call of 750 s is not a stopped relay")
        finally:
            run.server.relay_status = saved

    def test_another_relay_that_still_writes_the_status_holds_this_one(self):
        import time
        now = time.time()
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 20))
        saved = run.server.relay_status
        try:
            run.server.relay_status = lambda r=None: ({"at": stamp, "settings_from": ""}, "")
            self.assertIn("another relay", run.another_relay(now))
            run.server.relay_status = lambda r=None: ({"at": stamp, "settings_from": "azaria-group"}, "")
            self.assertEqual(run.another_relay(now), "", "its own status from a run before is not another relay")
            old = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - 600))
            run.server.relay_status = lambda r=None: ({"at": old, "settings_from": ""}, "")
            self.assertEqual(run.another_relay(now), "", "a relay that stopped writing has stopped")
        finally:
            run.server.relay_status = saved

    def test_the_reports_run_on_their_own_thread_into_the_group_the_office_chose(self):
        write({"group": {"chat_id": "-100777"}, "azaria": {"on": False},
               "reports": [{"id": "door-daily", "on": True, "at": "00:00"}]})
        made, ticks = {}, []

        class Fake:
            def __init__(self, settings_fn, produce, post, path, **kw):
                made.update(settings=settings_fn, produce=produce, post=post, path=path)
                self.zone_name = "UTC"

            def tick(self):
                ticks.append(1)
        saved = (run.reports.Reports, run.relay_group.bot_token, list(run.relay_group.ALIVE))
        sent = []
        run.reports.Reports = Fake
        run.relay_group.bot_token = lambda label: "t"
        try:
            t = run.start_reports()
            for _ in range(50):
                if ticks:
                    break
                t.join(0.05)
            self.assertTrue(ticks, "the scheduler ticks")
            self.assertEqual(t.name, "reports")
            self.assertIn(t.is_alive, run.relay_group.ALIVE, "a dead scheduler is an unhealthy service")
            self.assertEqual(sorted(made["produce"]), ["desk", "door-daily", "herd", "search"])
            self.assertTrue(made["path"].endswith(os.path.join("relay", "reports.json")), "the app's own store")
            run.reports._send, real = (lambda url, body: sent.append(json.loads(body))), run.reports._send
            try:
                made["post"]("שלום")
            finally:
                run.reports._send = real
            self.assertEqual(sent[0]["chat_id"], "-100777", "the group the office chose, by its id")
            # chosen by its title alone: the id THIS app's relay learned for THIS title — never another group's
            write({"group": {"title": "Bina Solutions Main"}})
            saved_rs = run.server.relay_status
            try:
                for st, want in (({"settings_from": "azaria-group", "chat": "Bina Solutions Main", "chat_id": "-1005"},
                                  "-1005"),
                                 ({"settings_from": "azaria-group", "chat": "an earlier group", "chat_id": "-1006"}, None),
                                 ({"settings_from": "", "chat": "Bina Solutions Main", "chat_id": "-1007"}, None)):
                    run.server.relay_status = lambda r=None, st=st: (st, "")
                    sent.clear()
                    run.reports._send = lambda url, body: sent.append(json.loads(body))
                    try:
                        made["post"]("שלום")
                    except run.reports.Waits:
                        pass
                    finally:
                        run.reports._send = real
                    self.assertEqual(sent[0]["chat_id"] if sent else None, want, st)
            finally:
                run.server.relay_status = saved_rs
        finally:
            run.reports.Reports, run.relay_group.bot_token = saved[0], saved[1]
            run.relay_group.ALIVE[:] = saved[2]

    def test_the_service_starts_the_reports_before_it_waits_for_azaria(self):
        # Azaria switched off: the service idles with its reason — and the reports were started before that
        write({"group": {"chat_id": "-100777"}, "azaria": {"on": False}})
        order = []

        class Out(Exception):
            pass

        def idle(c):
            order.append("idle: " + run.why_idle.__wrapped__(c))
            raise Out
        saved = run.start_reports, run.why_idle
        run.start_reports = lambda: order.append("reports")
        idle.__wrapped__ = run.why_idle
        run.why_idle = idle
        try:
            with self.assertRaises(Out):
                run.main()
        finally:
            run.start_reports, run.why_idle = saved
        self.assertEqual(order[0], "reports")
        self.assertIn("switched off", order[1])


if __name__ == "__main__":
    unittest.main(verbosity=1)
