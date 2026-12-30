"""test_second_person.py — second_person.py against a stand-in office: the sign-in, mail and projects, each as it answers
an invited person, and each way it was wrong before the bridges (msg 4823)."""
import contextlib
import importlib.util
import io
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

spec = importlib.util.spec_from_file_location("second_person", Path(__file__).with_name("second_person.py"))
sp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sp)
CODE = "c" * 40


class Office(BaseHTTPRequestHandler):
    """The edge: a host with no cookie of its own goes to the sign-in and comes back with one."""
    how: dict = {}

    def log_message(self, *a):
        pass

    def say(self, status, doc=None, **head):
        body = (doc if isinstance(doc, str) else json.dumps(doc)).encode()
        self.send_response(status)
        for k, v in head.items():
            self.send_header(k.replace("_", "-"), v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        good = self.path == "/invite" and form["code"] == [CODE] and form["password"] == form["again"]
        if not good or self.how.get("invite") == "refused":
            return self.say(403, "<p>ההזמנה לא תקפה</p>")
        self.say(303, "", Location="/", Set_Cookie="dgo_session=dana; Path=/")

    def do_GET(self):
        host, url = self.headers["Host"], urlsplit(self.path)
        if host == "signin.localhost":
            if "dgo_session=dana" not in (self.headers["Cookie"] or ""):
                return self.say(200, "<form>login</form>")
            back = parse_qs(url.query)["rd"][0]
            return self.say(302, "", Location=f"{back}?ticket=1")
        if url.query == "ticket=1":
            return self.say(302, "", Location=url.path, Set_Cookie="dgo_session=dana; Path=/")
        if "dgo_session=dana" not in (self.headers["Cookie"] or ""):
            return self.say(302, "", Location=f"http://signin.localhost/login?rd=http://{host}{url.path}")
        how = self.how
        answers = {
            ("mail.localhost", "/api/account"): (200, {"user": how.get("mailbox", "dana@local.test")}),
            ("mail.localhost", "/api/connections"): (200, {"active": "1", "connections": [{"id": "1"}] * how.get("boxes", 1)}),
            ("mail.localhost", "/api/mailboxes"): (how.get("manage", 403), {}),
            ("mail.localhost", "/api/messages"): (how.get("read", 200), {"messages": []}),
            ("plane.localhost", "/"): (200, "<html>"),
            ("plane.localhost", "/api/users/me/"): (200, how.get("me", {"email": "dana@plane.localhost"})),
            ("plane.localhost", "/api/users/me/workspaces/"): (200, how.get("spaces", [{"slug": "office"}])),
        }
        self.say(*answers.get((host, url.path), (404, {})))


class SecondPerson(unittest.TestCase):
    def run_it(self, code=CODE, apps="mail,project-pln", **how):
        server = ThreadingHTTPServer(("127.0.0.1", 0), type("O", (Office,), {"how": how}))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        done = mock.Mock(returncode=0 if code else 1, stdout=f"compose says hello\n{code}\n", stderr="the name is taken")
        out = io.StringIO()
        # one try each: the real waits are for an app that is still starting
        with mock.patch.object(sp.subprocess, "run", return_value=done), mock.patch.object(sp.time, "sleep"), \
                mock.patch.object(sp.time, "monotonic", side_effect=iter(range(0, 10**6, 300))), contextlib.redirect_stdout(out):
            rc = sp.main(["--edge", f"127.0.0.1:{server.server_address[1]}", "--apps", apps])
        self.assertNotIn(CODE, out.getvalue())
        return rc, out.getvalue()

    def test_an_invited_person_has_an_account_in_every_app(self):
        rc, said = self.run_it()
        self.assertEqual((rc, said.count("PASS"), said.count("FAIL")), (0, 3, 0), said)

    def test_each_way_it_was_wrong_is_red_and_says_which_app(self):
        for how, why in (({"mailbox": "admin@local.test"}, "FAIL  mail: mail opened admin@local.test for dana"),
                         ({"boxes": 3}, "FAIL  mail: mail lists 3 mailbox(es)"),
                         ({"manage": 200}, "FAIL  mail: the office's mail management answered 200"),
                         ({"read": 502}, "FAIL  mail: the messages of dana@local.test"),
                         ({"me": {"email": "owner@office.test"}}, "FAIL  project-pln: projects opened as owner@office.test"),
                         ({"me": "<form>sign up</form>"}, "FAIL  project-pln: projects: GET plane.localhost/api/users/me/ — a page at"),
                         ({"spaces": []}, "a member of no workspace")):
            with self.subTest(how):
                rc, said = self.run_it(**how)
                self.assertEqual((rc, said.count("FAIL")), (1, 1), said)
                self.assertIn(why, said)

    def test_no_invitation_or_a_refused_one_ends_it(self):
        for kw, why in (({"code": ""}, "the name is taken"), ({"invite": "refused"}, "the invitation's form answered 403")):
            rc, said = self.run_it(**kw)
            self.assertEqual((rc, said.count("PASS")), (1, 0), said)
            self.assertIn(why, said)

    def test_a_cookie_goes_back_only_to_the_name_that_set_it(self):
        b = sp.Browser("127.0.0.1:1")
        b.jar = {("mail.localhost", "a"): "1", ("office.test", "b"): "2"}
        sent = {}
        with mock.patch.object(sp.http.client, "HTTPConnection") as conn:
            conn.return_value.request.side_effect = lambda m, p, body, head: sent.update({head["Host"]: head.get("Cookie")})
            conn.return_value.getresponse.side_effect = OSError("no")
            for h in ("mail.localhost", "plane.localhost", "drive.office.test"):
                b.ask(h, "/")
        self.assertEqual(sent, {"mail.localhost": "a=1", "plane.localhost": None, "drive.office.test": "b=2"})


if __name__ == "__main__":
    unittest.main()
