#!/usr/bin/env python3
"""test_server — the Updates app's door (server.py, DGO-3844 step 3), on a loopback port of its own: the facts and
the choice served, a choice recorded or refused with its reason, a body that is no choice refused before it is read.

    python3 platform-base/updates/test_server.py
"""
import http.client
import io
import json
import os
import pathlib
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import server  # noqa: E402
import updates  # noqa: E402


class Door(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="dgo-updates-door-"))
        self.saved = (updates.DATA, updates.choose_on)
        self.registry, server.REGISTRY = server.REGISTRY, self.tmp / "registry"
        updates.DATA = self.tmp
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Door)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.port = self.httpd.server_address[1]
        self.base = "http://127.0.0.1:%d" % self.port
        self.hosts, server.HOSTS = server.HOSTS, {"127.0.0.1:%d" % self.port}   # this loopback door's own name

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.HOSTS, server.REGISTRY = self.hosts, self.registry
        updates.DATA, updates.choose_on = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else "GET",
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_the_facts_and_the_choice_are_served(self):
        code, doc = self.call("/api/updates")
        self.assertEqual((code, doc["facts"], doc["choice"], doc["offer"]["state"]), (200, {}, {}, "unread"))
        facts = {"newest": "v0.5.0", "ok_at": "2026-12-20T18:00:00Z"}
        (self.tmp / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
        rec = {"version": "0.5.0", "choice": "later", "apps": [], "at": 1797500000.0, "by": "t"}
        (self.tmp / "choice.json").write_text(json.dumps(rec), encoding="utf-8")
        code, doc = self.call("/api/updates")
        self.assertEqual((code, doc["facts"], doc["choice"]), (200, facts, rec))
        self.assertEqual(self.call("/healthz"), (200, {"ok": True}))

    def test_a_write_of_a_container_the_office_does_not_know_is_said_and_served(self):
        import io
        table = {"console-x": {"10.0.0.2"}}

        def lookup(name):
            return table.get(name) or set()
        gate = server.peers.Gate(["console-x", "azaria-group"], lookup=lookup)
        out = io.StringIO()
        self.assertFalse(server.peers.note("10.0.0.2", "/api/updates/choice", gate, out))
        self.assertFalse(server.peers.note("::ffff:127.0.0.1", "/api/updates/choice", gate, out))
        self.assertEqual(out.getvalue(), "")
        self.assertTrue(server.peers.note("10.0.0.9", "/api/updates/choice", gate, out))
        self.assertIn("write-peer unknown 10.0.0.9 /api/updates/choice", out.getvalue())
        asked, real = [], server.peers.note
        server.peers.note = lambda address, path: asked.append(path)
        try:
            self.call("/api/updates")
            self.call("/api/updates/settings", {"auto": "yes"})
        finally:
            server.peers.note = real
        self.assertEqual(asked, ["/api/updates/settings"], "a write is asked about, a read is not")

    def test_a_choice_is_recorded_on_the_facts_or_refused_with_its_reason(self):
        seen = []

        def fake(facts, version, kind, apps, by):
            seen.append((facts, version, kind, apps, by))
            if kind == "later":
                raise ValueError("v0.5.1 is a patch of v0.5.0: follow takes it by itself")
            return {"version": version.lstrip("v"), "choice": kind, "apps": apps, "at": 1.0, "by": by}

        updates.choose_on = fake
        (self.tmp / "facts.json").write_text(json.dumps({"newest": "v0.5.0"}), encoding="utf-8")
        code, doc = self.call("/api/updates/choice", {"version": "v0.5.0", "choice": "chosen", "apps": ["mail"], "by": "owner"})
        self.assertEqual((code, doc["choice"]["apps"]), (200, ["mail"]))
        self.assertEqual(seen[0], ({"newest": "v0.5.0"}, "v0.5.0", "chosen", ["mail"], "owner"), "decided on the facts")
        self.assertEqual(self.call("/api/updates/choice", {"version": "v0.5.1", "choice": "later"}),
                         (409, {"error": "v0.5.1 is a patch of v0.5.0: follow takes it by itself"}))

    def test_the_real_decision_on_the_hosts_facts_records_what_follow_reads(self):
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())        # facts nobody refreshes are refused
        facts = {"schema": "dgo.updates.v1", "follow": "main", "channel": "stable", "checked_at": now,
                 "ok_at": "2026-12-20T18:00:00Z", "error": None, "newest": "v0.5.0", "release": "v0.5.0",
                 "published_at": "2026-12-19T10:00:00Z", "running": "v0.4.2", "in_part": False, "unread": None,
                 "manifest": {"version": "0.5.0", "from": "0.4.2", "files": 5, "core": {"files": 1}, "base": [],
                              "apps": [{"id": "mail", "files": 3, "title": {"he": "דואר", "en": "Mail"}},
                                       {"id": "drive", "files": 1, "title": {"he": "דרייב", "en": "Drive"}, "removed": True}]},
                 "manifest_error": None}
        (self.tmp / "facts.json").write_text(json.dumps(facts), encoding="utf-8")
        code, doc = self.call("/api/updates/choice", {"version": "0.5.0", "choice": "chosen", "apps": ["mail"], "by": "card"})
        self.assertEqual((code, doc["choice"]["version"], doc["choice"]["apps"]), (200, "0.5.0", ["mail"]))
        self.assertEqual(json.loads((self.tmp / "choice.json").read_text(encoding="utf-8")), doc["choice"])
        self.assertEqual(self.call("/api/updates/choice", {"version": "0.5.0", "choice": "chosen", "apps": ["drive"]}),
                         (409, {"error": "v0.5.0 does not change drive — it changes: mail"}))
        # apps that are no ids: refused with why, never an error that drops the connection
        self.assertEqual(self.call("/api/updates/choice", {"version": "0.5.0", "choice": "chosen", "apps": [[1], {}]}),
                         (409, {"error": "the apps of a choice are a list of app ids"}))
        (self.tmp / "facts.json").unlink()
        self.assertEqual(self.call("/api/updates/choice", {"version": "0.5.0", "choice": "all"})[0], 409)
        self.assertEqual(self.call("/api/updates")[1]["choice"]["apps"], ["mail"], "a refusal leaves the record")

    def test_a_body_that_is_no_choice_is_refused_before_anything_decides(self):
        updates.choose_on = lambda *a: self.fail("nothing may decide on a body that is no choice")
        for raw, code in ((b"not json", 400), (b"[1, 2]", 400), (b"x" * (server.MAX_BODY + 1), 400)):
            self.assertEqual(self.call("/api/updates/choice", raw=raw)[0], code)
        self.assertEqual(self.call("/api/nothing")[0], 404)
        # what a page could send without a preflight (a form, text/plain) never reaches the decision
        for kind in ("text/plain", "application/x-www-form-urlencoded", None):
            self.assertEqual(self.raw("POST", "/api/updates/choice", b'{"version": "0.5.0", "choice": "all"}',
                                      {"Content-Type": kind} if kind else {})[0], 415, kind)

    def lay(self, name, doc):
        server.REGISTRY.mkdir(exist_ok=True)
        (server.REGISTRY / name).write_text(json.dumps(doc), encoding="utf-8")

    def test_the_settings_are_served_set_and_refused(self):
        self.assertEqual(self.call("/api/updates")[1]["settings"], {"auto": False, "tell": True, "channel": "stable"})
        code, doc = self.call("/api/updates/settings", {"auto": True, "channel": "preview"})
        self.assertEqual((code, doc["settings"]["auto"], doc["settings"]["channel"]), (200, True, "preview"))
        self.assertEqual(self.call("/api/updates")[1]["settings"], {"auto": True, "tell": True, "channel": "preview"})
        code, doc = self.call("/api/updates/settings", {"auto": "yes"})
        self.assertEqual((code, doc["error"]), (409, "auto is on or off"))
        self.assertEqual(self.call("/api/updates/settings", raw=b"[]")[0], 400)
        # what azaria-group kept, handed over: never over what a person set
        self.assertEqual(self.call("/api/updates/settings", {"auto": False, "adopt": True, "by": "azaria-group"})[1]["settings"]["auto"], True)

    def test_a_dgo_with_no_azaria_group_and_no_word_about_it_takes_a_version_by_itself_and_shows_so(self):
        self.lay("office.apps.json", {"apps": [{"app": "mail", "alias": "mail"}]})
        self.assertTrue(self.call("/api/updates")[1]["settings"]["auto"])
        self.lay("office.apps.json", {"apps": [{"app": "mail"}, {"app": "azaria-group", "alias": "azaria-group"}]})
        self.assertFalse(self.call("/api/updates")[1]["settings"]["auto"])

    def test_the_language_and_the_page_of_the_dgo_that_publishes(self):
        doc = self.call("/api/updates")[1]
        self.assertEqual((doc["lang"], doc["page"]), ("he", ""))
        self.lay("locale.json", {"active": "en"})
        self.lay("office.apps.json", {"apps": [{"app": "bs-group", "alias": "bs-group"}, {"app": "azaria-group"}]})
        doc = self.call("/api/updates")[1]
        self.assertEqual((doc["lang"], doc["page"]), ("en", "/#/m/bs-group/release-request"))
        (self.tmp / "facts.json").write_text(json.dumps({"follow": "main"}), encoding="utf-8")
        self.assertEqual(self.call("/api/updates")[1]["page"], "", "never a client's")

    def test_the_screen_is_served_and_another_sites_page_can_neither_open_nor_drive_it(self):
        for path, kind in (("/", "text/html"), ("/app.js", "application/javascript"), ("/app.css", "text/css"),
                           ("/bina-lang.js", "application/javascript"), ("/?lang=en", "text/html")):
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                self.assertEqual((r.status, r.headers.get_content_type()), (200, kind), path)
        updates.choose_on = lambda *a: self.fail("another site's page may decide nothing")
        for method, path, body in (("GET", "/", None), ("POST", "/api/updates/choice", b'{"choice": "all"}'),
                                   ("POST", "/api/updates/settings", b'{"auto": true}')):
            self.assertEqual(self.raw(method, path, body, {"Sec-Fetch-Site": "cross-site", "Content-Type": "application/json"})[0],
                             403, (method, path))
        self.assertFalse((self.tmp / "settings.json").exists())

    def test_who_chose_is_the_name_the_offices_door_gives(self):
        seen = []
        updates.choose_on = lambda f, v, k, a, by: seen.append(by) or {"choice": k}
        for headers in ({"X-authentik-username": "willi"}, {}):
            self.raw("POST", "/api/updates/choice", b'{"version": "0.5.0", "choice": "all", "by": "me"}',
                     {"Content-Type": "application/json", **headers})
        self.assertEqual(seen, ["willi", "me"])

    def raw(self, method, path, body=None, headers=None):
        """A request sent as written — urllib would add a Content-Type to a POST that has none."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
            c.putheader("Host", (headers or {}).pop("Host", "127.0.0.1:%d" % self.port))
            for k, v in (headers or {}).items():
                c.putheader(k, v)
            if body is not None:
                c.putheader("Content-Length", str(len(body)))
            c.endheaders(body)
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"{}")
        finally:
            c.close()

    def test_a_page_that_renamed_another_host_to_this_door_is_refused(self):
        """DNS rebinding through the office's browser: the request carries the page's own name, never the door's."""
        updates.choose_on = lambda *a: self.fail("nothing may decide on a request under another name")
        for method, path, body in (("GET", "/api/updates", None), ("POST", "/api/updates/choice", b'{"choice": "all"}')):
            code, doc = self.raw(method, path, body, {"Host": "evil.example:8971", "Content-Type": "application/json"})
            self.assertEqual(code, 421, (method, path))
            self.assertIn("service name", doc["error"])
        self.assertEqual(self.raw("GET", "/healthz", None, {"Host": "127.0.0.1:8971"})[0], 200, "the probe is any name's")
        self.assertEqual(server.HOSTS & {"updates", "updates:8971"}, set())
        self.assertEqual(self.hosts, {"updates", "updates:8971"}, "azaria-group's address is the door's name by default")

    def test_a_linked_dgos_console_asks_by_the_name_the_registry_gives(self):
        """The tile on the hub's console reaches this door as `updates.<domain>`: only the registry's own name passes."""
        ask = lambda host: self.raw("GET", "/api/updates", None, {"Host": host})[0]
        self.assertEqual(ask("updates.localhost"), 421, "no registry, no name")
        server.REGISTRY.mkdir(exist_ok=True)
        (server.REGISTRY / "office.apps.json").write_text(json.dumps(
            {"apps": [{"app": "mail", "host": "mail.localhost"}, {"app": "updates", "host": "updates.localhost"}]}), encoding="utf-8")
        self.assertEqual([ask(h) for h in ("updates.localhost", "Updates.localhost", "mail.localhost", "evil.example", "")],
                         [200, 200, 421, 421, 421])

    def test_a_client_that_stops_sending_frees_its_thread(self):
        self.assertLessEqual(server.Door.timeout, 30)
        saved, server.Door.timeout = server.Door.timeout, 1          # the rule, at a second, not the door's 15
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            # a short body, and a connection that never sends a request line at all: both closed, neither a traceback
            for sent in (b"POST /api/updates/choice HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nContent-Type: application/json\r\n"
                         b"Content-Length: 100\r\n\r\n{\"choice\"" % self.port, b""):
                s = socket.create_connection(("127.0.0.1", self.port), timeout=30)
                try:
                    if sent:
                        s.sendall(sent)
                    t0 = time.time()
                    self.assertEqual(s.recv(100), b"", "the door closes the connection once its timeout passes")
                    self.assertLess(time.time() - t0, 10)
                finally:
                    s.close()
            time.sleep(0.3)
            said = sys.stderr.getvalue()
        finally:
            sys.stderr, server.Door.timeout = err, saved
        self.assertNotIn("Traceback", said)
        self.assertNotIn("127.0.0.1", said, "no client address in the door's log")

    def test_a_data_folder_docker_made_is_given_to_the_checkouts_owner_once(self):
        calls, saved = [], (server.os.stat, server.os.geteuid, server.os.chown)
        owners = {}

        class St:
            def __init__(self, uid):
                self.st_uid, self.st_gid = uid, uid + 1
        try:
            server.os.stat = lambda p: St(owners[str(p)])
            server.os.chown = lambda p, u, g: calls.append((str(p), u, g))
            for euid, data, app, given in ((0, 0, 1000, True), (0, 1000, 1000, False), (0, 0, 0, False),
                                           (1000, 0, 1000, False)):
                server.os.geteuid = lambda e=euid: e
                owners.update({str(updates.DATA): data, "/app": app})
                calls.clear()
                self.assertEqual(server.own_data("/app"), given, (euid, data, app))
                self.assertEqual(calls, [(str(updates.DATA), 1000, 1001)] if given else [])

            def refuse(*a):
                raise PermissionError(1, "not permitted")
            server.os.geteuid, server.os.chown = (lambda: 0), refuse
            owners.update({str(updates.DATA): 0, "/app": 1000})
            self.assertFalse(server.own_data("/app"), "a host that maps owners its own way: left as it is")
        finally:
            server.os.stat, server.os.geteuid, server.os.chown = saved


if __name__ == "__main__":
    unittest.main(verbosity=2)
