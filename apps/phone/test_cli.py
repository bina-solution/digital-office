"""`dgo phone …`: each verb is the call it should be, and an answer reads as what happened (DGO-3686).

    python3 -m unittest apps/phone/test_cli.py
"""
import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cli  # noqa: E402


class Plan(unittest.TestCase):
    def test_every_verb_is_its_own_call(self):
        for args, path, body in [
            (["status"], "/api/status", None),
            (["sms", "send", "5556", "שלום", "מהלשכה"], "/api/sms/send", {"to": "5556", "text": "שלום מהלשכה"}),
            (["sms", "5556", "hi"], "/api/sms/send", {"to": "5556", "text": "hi"}),
            (["sms", "list", "5", "sent"], "/api/sms?limit=5&box=sent", None),
            (["messages"], "/api/sms?limit=20&box=all", None),
            (["sms", "show", "5556"], "/api/sms/show", {"to": "5556"}),
            (["call", "+972501234567"], "/api/call", {"to": "+972501234567"}),
            (["hangup"], "/api/call/end", {}),
            (["calls", "3"], "/api/calls?limit=3", None),
            (["apps"], "/api/apps", None),
            (["open", "com.android.settings"], "/api/apps/open", {"package": "com.android.settings"}),
            (["screen"], "/api/screen?as=json", None),
            (["use"], "/api/use", None),
            (["use", "music", "play", "הנני", "זושא"], "/api/use", {"app": "music", "act": "play", "q": "הנני זושא"}),
            (["use", "music", "pause"], "/api/use", {"app": "music", "act": "pause", "q": ""}),
            (["read"], "/api/screen/text", None),
            (["tap", "540", "1200"], "/api/input", {"action": "tap", "x": 540, "y": 1200}),
            (["swipe", "1", "2", "3", "4"], "/api/input", {"action": "swipe", "x1": 1, "y1": 2, "x2": 3, "y2": 4}),
            (["type", "two", "words"], "/api/input", {"action": "type", "text": "two words"}),
            (["key", "home"], "/api/input", {"action": "key", "key": "home"}),
            (["log", "7"], "/api/log?limit=7", None),
            # what only the phone has (DGO-4374): a name, a reminder's words and a place go in the body
            (["contacts", "אמא"], "/api/contacts/find", {"q": "אמא"}),
            (["contacts", "דני", "כהן"], "/api/contacts/find", {"q": "דני כהן"}),
            (["location"], "/api/location", None),
            (["remind", "+10m", "לקנות", "חלב"], "/api/reminders", {"at": "+10m", "text": "לקנות חלב"}),
            (["remind", "18:30", "x"], "/api/reminders", {"at": "18:30", "text": "x"}),
            (["remind", "2026-12-28", "9:00", "פגישה"], "/api/reminders", {"at": "2026-12-28T09:00", "text": "פגישה"}),
            (["remind", "2026-12-28", "9:00:30", "פגישה"], "/api/reminders",
             {"at": "2026-12-28T09:00:30", "text": "פגישה"}),
            (["reminders"], "/api/reminders", None),
            (["reminder", "cancel", "3"], "/api/reminders/cancel", {"id": 3}),
            (["reminders", "cancel", "3"], "/api/reminders/cancel", {"id": 3}),
            (["navigate", "היכל", "מנורה", "מבטחים"], "/api/navigate", {"to": "היכל מנורה מבטחים"}),
            (["navigate", "32.0617,34.7896"], "/api/navigate", {"to": "32.0617,34.7896"}),
        ]:
            _, got_path, got_body, _ = cli.plan(args)
            self.assertEqual((got_path, got_body), (path, body), args)

    def test_a_message_from_stdin_keeps_its_text_whole(self):
        text = "it's \"quoted\"\nשורה שנייה"
        _, path, body, _ = cli.plan(["sms", "send"], stdin=io.StringIO(json.dumps({"to": "5556", "text": text})))
        self.assertEqual((path, body), ("/api/sms/send", {"to": "5556", "text": text}))

    def test_a_name_a_reminder_and_a_place_come_whole_from_stdin_too(self):
        for args, doc, path in [
            (["contacts"], {"q": "ג'ורג' \"הגדול\""}, "/api/contacts/find"),
            (["remind"], {"at": "18:30", "text": "לקנות חלב\nוגם ג'ינס"}, "/api/reminders"),
            (["navigate"], {"to": "רח' הרצל 5, תל אביב"}, "/api/navigate"),
        ]:
            _, got_path, body, _ = cli.plan(args, stdin=io.StringIO(json.dumps(doc)))
            self.assertEqual((got_path, body), (path, doc), args)
        # …and what is not those words, each a string, is usage — never half a body
        for args, doc in [(["contacts"], {"q": ""}), (["contacts"], {"name": "x"}), (["remind"], {"at": "18:30"}),
                          (["remind"], {"at": 1830, "text": "x"}), (["navigate"], {"to": None}), (["navigate"], ["x"])]:
            with self.assertRaises(cli.Usage, msg=(args, doc)):
                cli.plan(args, stdin=io.StringIO(json.dumps(doc)))

    def test_a_wrong_call_is_usage_and_nothing_is_planned(self):
        for args in ([], ["sms", "send", "5556"], ["call"], ["tap", "1"], ["tap", "a", "b"], ["key", "power"],
                     ["open"], ["status", "now"], ["shell", "id"], ["calls", "many"],
                     ["contacts"], ["location", "now"], ["remind", "+10m"], ["remind"], ["navigate"],
                     ["reminder", "cancel"], ["reminder", "cancel", "x"], ["reminders", "all"]):
            with self.assertRaises(cli.Usage, msg=args):
                cli.plan(args, stdin=io.StringIO("not json"))
        # a message from stdin is two strings: a null is never sent as the word «None»
        for doc in ({"to": "5556", "text": None}, {"to": 5556, "text": "x"}, {"to": "5556", "text": ""}, ["5556", "x"]):
            with self.assertRaises(cli.Usage, msg=doc):
                cli.plan(["sms", "send"], stdin=io.StringIO(json.dumps(doc)))


class Where(unittest.TestCase):
    def test_the_phone_is_the_one_linked_office_that_publishes_it(self):
        with tempfile.TemporaryDirectory() as d:
            def put(name, doc):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    json.dump(doc, f)
            put("remote.examplef.drive.json", {"app": "drive", "remote": {"office": "examplef"}})
            self.assertEqual(cli.phones(d), [])
            with self.assertRaises(cli.Away):
                cli.pick("", cli.phones(d))
            put("remote.owner-phone.phone.json", {"app": "phone", "remote": {"office": "owner-phone"}})
            self.assertEqual(cli.pick("", cli.phones(d)), "owner-phone")
            put("remote.test-phone.phone.json", {"app": "phone", "remote": {"office": "test-phone"}})
            with self.assertRaises(cli.Usage):
                cli.pick("", cli.phones(d))
            self.assertEqual(cli.pick("test-phone", cli.phones(d)), "test-phone")
            # another app that took the alias is not a phone — and naming its office does not make it one
            put("remote.other.phone.json", {"app": "softphone", "remote": {"office": "other"}})
            self.assertEqual(cli.phones(d), ["owner-phone", "test-phone"])
            for on in ("other", "monday"):
                with self.assertRaises(cli.Away, msg=on):
                    cli.pick(on, cli.phones(d))


class Flags(unittest.TestCase):
    def run_main(self, argv):
        seen = {}

        def plan(args, stdin=None):
            seen["args"] = args
            raise cli.Usage("stop here")
        real, cli.plan = cli.plan, plan
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            code = cli.main(argv)
        finally:
            cli.plan, sys.stderr = real, err
        return code, seen.get("args")

    def test_what_follows_the_verb_is_the_verbs_own(self):
        # a message that holds the words of a flag is sent as written, to the phone that was named before it
        code, args = self.run_main(["--on", "owner-phone", "sms", "send", "5556", "see", "you", "--on", "monday", "--json"])
        self.assertEqual(args, ["sms", "send", "5556", "see", "you", "--on", "monday", "--json"])
        self.assertEqual(code, 2)

    def test_an_unknown_flag_before_the_verb_is_usage(self):
        code, args = self.run_main(["--to", "x", "status"])
        self.assertEqual((code, args), (2, None))


class Ask(unittest.TestCase):
    def run_as(self, stdout="", stderr="", code=0):
        seen = {}

        def run(argv, **kw):
            seen["argv"], seen["input"] = argv, kw.get("input")
            return subprocess.CompletedProcess(argv, code, stdout=stdout, stderr=stderr)
        return seen, run

    def test_a_post_goes_out_as_json_and_the_answer_comes_back(self):
        seen, run = self.run_as(json.dumps({"status": 200, "body": json.dumps({"ok": True, "sent": True, "to": "5556"})}))
        status, d = cli.ask("test-phone", "/api/sms/send", {"to": "5556", "text": "שלום"}, run=run)
        self.assertEqual((status, d["to"]), (200, "5556"))
        argv = seen["argv"]
        self.assertEqual(argv[2:6], ["test-phone", "phone", "/api/sms/send", "--json"])
        self.assertEqual(argv[argv.index("-X") + 1], "POST")
        # the body rides stdin: a message is never an argument a process list shows
        self.assertEqual(argv[argv.index("-d") + 1], "@-")
        self.assertEqual(json.loads(seen["input"]), {"to": "5556", "text": "שלום"})
        self.assertNotIn("שלום", " ".join(argv))

    def test_a_refusal_keeps_its_status_and_sentence(self):
        _, run = self.run_as(json.dumps({"status": 403, "body": json.dumps({"ok": False, "code": "permission",
                                                                              "needs": "sms", "error": "לא אושר"})}), code=1)
        status, d = cli.ask("test-phone", "/api/sms/send", {"to": "1", "text": "x"}, run=run)
        self.assertEqual((status, d["code"], d["needs"]), (403, "permission", "sms"))

    def test_a_phone_that_is_off_did_not_answer_it_did_not_refuse(self):
        """The link's own 502 (no `code`: not the phone's word) read «הטלפון סירב (502)» when the phone was off."""
        for status, body in ((502, "this office has no route to phone-emu right now"), (504, ""), (503, "{}")):
            _, run = self.run_as(json.dumps({"status": status, "body": body}), code=1)
            with self.assertRaises(cli.Away) as e:
                cli.ask("phone-emu", "/api/sms/send", {"to": "1", "text": "x"}, run=run)
            self.assertIn("לא ענה", str(e.exception))
            self.assertIn(str(status), str(e.exception))
        # the phone's own word under the same status stays the phone's: «failed», «pending», «bridge»
        for status, code in ((502, "failed"), (504, "pending"), (503, "bridge")):
            _, run = self.run_as(json.dumps({"status": status, "body": json.dumps({"ok": False, "code": code, "error": "x"})}), code=1)
            self.assertEqual(cli.ask("phone-emu", "/api/status", run=run)[1]["code"], code)

    def test_no_link_is_away_with_the_last_line_said(self):
        _, run = self.run_as("", "dgo remote: test-phone is not a linked office\n", code=3)
        with self.assertRaises(cli.Away) as e:
            cli.ask("test-phone", "/api/status", run=run)
        self.assertIn("not a linked office", str(e.exception))


class ThroughTheHub(unittest.TestCase):
    """A phone only dials, so it is linked to the herd's hub; an office with no link of its own asks it there."""

    LISTING = {"home": {"office": "vps1"}, "offices": [
        {"office": "phone-emu", "apps": [{"alias": "phone", "app": "phone"}]},
        {"office": "hp-laptop", "apps": [{"alias": "bina", "app": "bina-ds"}, {"alias": "phone", "app": "softphone"}]},
        {"office": "empty"}]}

    def listing(self, stdout=None, code=0):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, code, stdout=json.dumps(self.LISTING) if stdout is None else stdout, stderr="")
        return calls, run

    def test_the_hub_is_the_herd_files(self):
        with tempfile.TemporaryDirectory() as d:
            herd = os.path.join(d, "herd.yaml")
            with open(herd, "w", encoding="utf-8") as f:
                f.write("offices:\n  vps1: {}\n  hub: not-this-one\nhub: vps1   # the public office\n")
            self.assertEqual(cli.hub(herd), "vps1")
            with open(herd, "w", encoding="utf-8") as f:
                f.write("offices: {}\n")
            self.assertEqual(cli.hub(herd), "")
            self.assertEqual(cli.hub(os.path.join(d, "none.yaml")), "")

    def test_a_phone_linked_here_is_asked_here_and_the_hub_is_never_asked(self):
        calls, run = self.listing()
        self.assertEqual(cli.route("", ["owner-phone"], "vps1", run), (["owner-phone"], ""))
        self.assertEqual(cli.route("owner-phone", ["owner-phone", "test-phone"], "vps1", run), (["owner-phone", "test-phone"], ""))
        self.assertEqual(calls, [])

    def test_with_no_phone_linked_here_the_hubs_phones_are_the_ones(self):
        calls, run = self.listing()
        self.assertEqual(cli.route("", [], "vps1", run), (["phone-emu"], "vps1"))
        self.assertTrue(calls[0][1].endswith("via.py"))
        self.assertEqual((calls[0][2], calls[0][-2:]), ("vps1", ["remote", "--json"]))
        # --on names a phone this office has no link to: the hub's
        self.assertEqual(cli.route("phone-emu", ["owner-phone"], "vps1", run), (["phone-emu"], "vps1"))
        # an office neither holds as a phone — another app under the alias is no phone there either
        for on in ("monday", "hp-laptop"):
            self.assertEqual(cli.route(on, ["owner-phone"], "vps1", run), (["owner-phone"], ""), on)

    def test_no_hub_or_a_hub_that_does_not_answer_leaves_what_is_here(self):
        calls, run = self.listing()
        self.assertEqual(cli.route("", [], "", run), ([], ""))
        self.assertEqual(calls, [])
        for said in ("", "via: vps1 could not be asked\n", "[1, 2]"):
            _, run = self.listing(stdout=said, code=2)
            self.assertEqual(cli.route("", [], "vps1", run), ([], ""), said)

        def late(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 1)
        self.assertEqual(cli.route("", [], "vps1", late), ([], ""))

    def test_through_the_hub_the_body_is_piped_all_the_way(self):
        seen, run = Ask().run_as(json.dumps({"status": 200, "body": json.dumps({"ok": True, "to": "5556"})}))
        status, d = cli.ask("phone-emu", "/api/sms/send", {"to": "5556", "text": "שלום"}, run=run, through="vps1")
        self.assertEqual((status, d["to"]), (200, "5556"))
        argv = seen["argv"]
        at = argv.index("remote")
        self.assertTrue(argv[1].endswith("via.py"))
        self.assertEqual(argv[2], "vps1")
        self.assertIn("--stdin", argv[:at])
        self.assertEqual(argv[at + 1:at + 5], ["phone-emu", "phone", "/api/sms/send", "--json"])
        self.assertEqual(argv[argv.index("-d") + 1], "@-")
        self.assertEqual(json.loads(seen["input"]), {"to": "5556", "text": "שלום"})
        self.assertNotIn("שלום", " ".join(argv))
        # a read pipes nothing, and says so: the hub's verb is given no stdin to wait on
        seen, run = Ask().run_as(json.dumps({"status": 200, "body": "{}"}))
        cli.ask("phone-emu", "/api/status", run=run, through="vps1")
        self.assertNotIn("--stdin", seen["argv"])
        self.assertIsNone(seen["input"])

    def test_what_the_hub_printed_before_the_answer_is_not_the_answer(self):
        _, run = Ask().run_as("perf-profile: note\n" + json.dumps({"status": 200, "body": json.dumps({"ok": True})}))
        self.assertEqual(cli.ask("phone-emu", "/api/status", run=run, through="vps1"), (200, {"ok": True}))


class Say(unittest.TestCase):
    def test_status_says_what_is_allowed_and_what_is_not(self):
        lines = cli.say("status", {"model": "Google sdk_gphone64", "android": "15", "battery": 83, "charging": True,
                                   "network": "wifi", "allowed": {"sms": True, "calls": False, "control": True}})
        self.assertIn("סוללה 83% · בטעינה", lines[0])
        self.assertEqual(lines[1], "מותר: SMS, שליטה בטלפון")
        self.assertIn("שיחות", lines[2])
        # the three rows of DGO-4374 are named too: a phone that does not say them has not given them
        for name in ("אנשי קשר", "מיקום", "תזכורות"):
            self.assertIn(name, lines[2])
        lines = cli.say("status", {"allowed": {"contacts": True, "location": True, "reminders": True}})
        self.assertEqual(lines[1], "מותר: אנשי קשר, מיקום, תזכורות")
        # whether an app that needs a container can run on the phone itself (DGO-1723); an older app says nothing
        self.assertFalse([x for x in lines if "מכולות" in x])
        line = cli.say("status", {"containers": {"engine": "emulated", "why": "אין AVF", "installed": False, "free_gb": 41}})[-1]
        self.assertEqual(line, "מכולות על הטלפון: בהדמיה, איטי · המכונה לא מותקנת · 41 GB פנויים · אין AVF")

    def test_a_contact_is_its_name_its_label_and_its_number(self):
        self.assertEqual(cli.say("contacts", {"contacts": [{"name": "אמא", "number": "0501234567", "label": "נייד"},
                                                           {"name": "אמא של דני", "number": "030000018"}]}),
                         ["אמא  נייד  0501234567", "אמא של דני  030000018"])
        self.assertEqual(cli.say("contacts", {"contacts": []}), ["אין בטלפון איש קשר בשם הזה"])
        self.assertIn("ויש עוד", cli.say("contacts", {"contacts": [{"name": "א", "number": "1"}], "more": True})[-1])

    def test_the_place_is_two_numbers_its_accuracy_and_when(self):
        line = cli.say("location", {"lat": 32.061712, "lon": 34.789634, "accuracy_m": 12.4, "at": 1798365600000})[0]
        self.assertTrue(line.startswith("32.06171,34.78963  דיוק 12 מ׳  "), line)
        self.assertNotIn("האחרון", line)
        self.assertIn("לא של עכשיו", cli.say("location", {"lat": 1, "lon": 2, "at": 0, "stale": True})[0])
        self.assertEqual(cli.say("location", {}), ["הטלפון ענה, אבל בלי מיקום"])

    def test_a_reminder_says_its_number_and_the_phones_own_time(self):
        self.assertEqual(cli.say("remind", {"id": 3, "when": "27/12 14:05", "exact": True}), ["תזכורת 3 נקבעה ל-27/12 14:05"])
        self.assertIn("בערך", cli.say("remind", {"id": 3, "when": "27/12 14:05", "exact": False})[0])
        self.assertEqual(cli.say("reminders", {"reminders": [{"id": 3, "when": "27/12 14:05", "text": "לקנות חלב"}]}),
                         ["3  27/12 14:05  לקנות חלב"])
        self.assertEqual(cli.say("reminders", {"reminders": []}), ["אין תזכורות ממתינות"])
        self.assertEqual(cli.say("reminder.cancel", {"id": 3}), ["תזכורת 3 בוטלה"])

    def test_a_navigation_says_where_and_in_which_app(self):
        self.assertEqual(cli.say("navigate", {"to": "היכל מנורה מבטחים", "opened": "com.google.android.apps.maps"}),
                         ["הניווט נפתח בטלפון: היכל מנורה מבטחים (com.google.android.apps.maps)"])
        self.assertIn("שואל באיזה יישום", cli.say("navigate", {"to": "x", "choose": True})[0])

    def test_the_screenshot_is_saved_and_the_answer_loses_its_base64(self):
        png = b"\x89PNG\r\n\x1a\n" + bytes(64)
        with tempfile.TemporaryDirectory() as d:
            doc = {"ok": True, "png": base64.b64encode(png).decode(), "bytes": len(png), "width": 1080, "height": 2400}
            file = cli.save("test-phone", doc, os.path.join(d, "s.png"))
            with open(file, "rb") as f:
                self.assertEqual(f.read(), png)
            self.assertNotIn("png", doc)
            self.assertEqual(doc["file"], file)
            with self.assertRaises(cli.Away):
                cli.save("test-phone", {"png": base64.b64encode(b"<html>").decode()}, os.path.join(d, "x.png"))

    def test_the_screen_text_gives_each_thing_its_centre(self):
        lines = cli.say("read", {"package": "com.android.settings", "items": [
            {"text": "Network", "at": [0, 100, 1080, 300], "press": True}, {"label": "Search", "at": [10, 10, 30, 30], "edit": True}]})
        self.assertEqual(lines[1].strip(), "לחיץ [540,200]  Network")
        self.assertEqual(lines[2].strip(), "שדה [20,20]  Search")


class Flow(unittest.TestCase):
    def test_each_act_is_said_once_and_in_its_order(self):
        a, b, c = ({"at": f"t{i}", "op": "tap", "who": "x", "ok": True} for i in range(3))
        seen = set()
        self.assertEqual(cli.fresh([b, a], seen), [a, b])
        self.assertEqual(cli.fresh([c, b, a], seen), [c])
        self.assertEqual(cli.fresh([c, b, a], seen), [])


class Quick(unittest.TestCase):
    """The one hop through the hub (DGO-4433)."""

    @staticmethod
    def hub(code=0, stdout="", seen=None):
        def run(argv, **kw):
            if seen is not None:
                seen.append((argv, kw.get("input")))
            body = json.dumps({"code": code, "stdout": stdout})
            return subprocess.CompletedProcess(argv, 0, json.dumps({"status": 200, "body": body}), "")
        return run

    def test_the_answer_is_the_doors_and_the_message_is_in_no_command_line(self):
        seen = []
        run = self.hub(stdout=json.dumps({"office": "owner-phone", "status": 403, "body": json.dumps({"code": "permission"})}), seen=seen)
        got = cli.quick("", "/api/sms/send", {"to": "5556", "text": "סוד"}, "vps1", run=run)
        self.assertEqual(got, (403, {"code": "permission"}, "owner-phone"))
        argv, sent = seen[0]
        self.assertNotIn("סוד", " ".join(argv))
        order = json.loads(sent)
        self.assertNotIn("סוד", order["command"])
        self.assertEqual(json.loads(order["stdin"])["body"]["text"], "סוד")

    def test_only_a_request_that_never_left_may_be_asked_again(self):
        self.assertIsNone(cli.quick("", "/api/call", {"to": "1"}, "vps1", run=self.hub(98)))
        for run in (self.hub(99), self.hub(0, "half an ans"),
                    lambda argv, **kw: subprocess.CompletedProcess(argv, 3, "", "no link")):
            with self.assertRaises(cli.Away):
                cli.quick("", "/api/call", {"to": "1"}, "vps1", run=run)

    def test_the_hub_asks_only_the_one_phone_its_registry_names_at_its_own_address(self):
        def record(d, office, port, app="phone"):
            with open(os.path.join(d, ".generated", "registry", f"remote.{office}.phone.json"), "w") as f:
                json.dump({"app": app, "remote": {"office": office}, "door": {"base": f"http://phone.{office}:{port}"}}, f)

        def asked(d, on):
            # a `docker` that prints the request it was handed, in place of the container
            env = {**os.environ, "PATH": d + os.pathsep + os.environ["PATH"]}
            return subprocess.run([sys.executable, "-c", cli.ON_HUB, "c1", "x"], cwd=d, env=env, text=True, capture_output=True,
                                  input=json.dumps({"on": on, "path": "/api/status", "body": None, "timeout": 5}))
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".generated", "registry"))
            with open(os.path.join(d, "docker"), "w") as f:
                f.write("#!/bin/sh\ncat\n")
            os.chmod(os.path.join(d, "docker"), 0o755)
            self.assertEqual(asked(d, "").returncode, 98)
            record(d, "one", 9007)
            record(d, "other", 9001, app="not-the-phone")
            self.assertEqual(json.loads(asked(d, "").stdout)["url"], "http://phone.one:9007/api/status")
            self.assertEqual(asked(d, "other").returncode, 98)
            record(d, "two", 9009)
            self.assertEqual((asked(d, "").returncode, asked(d, "").stdout), (98, ""))
            self.assertEqual(json.loads(asked(d, "two").stdout)["url"], "http://phone.two:9009/api/status")


if __name__ == "__main__":
    unittest.main()
