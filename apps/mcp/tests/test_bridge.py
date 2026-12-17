#!/usr/bin/env python3
"""test_bridge — the stdio bridge to the office's ONE door (apps/mcp/bridge/azaria_tools.py, DGO-3062).

    python3 -I apps/mcp/tests/test_bridge.py

Hermetic: a fake door (standard library http.server, in this process, on loopback) that answers the way mcp does
(JSON bodies, Mcp-Session-Id, 202 for a notification, 401 for a token it does not know, 404 for a session it forgot);
temporary files; no network beyond 127.0.0.1. What holds:
  * own door (exactly `mcp-<deployment>`; an office that runs mcp never falls back to the herd) → the door's whole
    list (14); any other door — the bare `mcp`, loopback too →
    the list without app_enable / app_disable / app_install (11), and a call to one is refused HERE, before it
    reaches the door;
  * every request is answered — a failure inside the bridge, a body that is not an object, params that are not
    one; no redirect is followed and no proxy from the environment is used (the token goes to the door only); an
    event stream with CRLF is read; a failed lookup of the door is looked up again;
  * a file root writes (the token, Claude Desktop's config) keeps the owner of its place, through a symlink;
  * the door that forgot the session (a restart) is initialized again, once, and the call goes through;
  * a refused token, a missing token file and a dead door each answer the request in ONE sentence — never a hang,
    and never the token on stdout or stderr;
  * --store-token writes exactly one token, mode 600 in a 700 folder, and says only its id;
  * --desktop-config adds or replaces ONLY mcpServers.azaria-tools, keeps every other key and the file's mode, and
    leaves a file that is not JSON untouched;
  * the stdio server, end to end, as a client starts it: initialize → tools/list → EOF ends it by itself.
"""
import hashlib
import http.server
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


_HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.join(os.path.dirname(_HERE), "bridge", "azaria_tools.py")
sys.path.insert(0, os.path.dirname(BRIDGE))
import azaria_tools as at  # noqa: E402

TOKEN = "dgo_mcp_" + "A1b2C3d4E5f6G7h8J9k0L1m2N3p4Q5r6"
NAMES = ["office_status", "apps_list", "app_info", "tasks_list", "task_show", "drive_list", "drive_read",
         "drive_search", "app_enable", "app_disable", "app_install", "task_open", "task_comment", "task_move"]


class FakeDoor(http.server.BaseHTTPRequestHandler):
    sessions: set = set()
    calls: list = []
    forget_next = False
    redirect_next = False
    bare_next = False

    def log_message(self, *a):
        pass

    def _send(self, code, body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else b""
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            return self._send(401, {"error": "invalid_token"},
                              {"WWW-Authenticate": 'Bearer resource_metadata="x"'})
        FakeDoor.calls.append(msg.get("method"))
        if FakeDoor.redirect_next:
            FakeDoor.redirect_next = False
            return self._send(302, {}, {"Location": "http://127.0.0.1:9/elsewhere"})
        if FakeDoor.bare_next and msg.get("id") is not None and msg.get("method") != "initialize":
            FakeDoor.bare_next = False
            return self._send(200, 42)
        sess = self.headers.get("Mcp-Session-Id") or ""
        if FakeDoor.forget_next and sess:
            FakeDoor.forget_next = False
            FakeDoor.sessions.discard(sess)
        if sess and sess not in FakeDoor.sessions:
            return self._send(404, {"jsonrpc": "2.0", "id": None,
                                    "error": {"code": -32600, "message": "unknown session; initialize again"}})
        if msg.get("id") is None:
            return self._send(202)
        if msg["method"] == "initialize":
            new = "s%d" % (len(FakeDoor.sessions) + 1)
            FakeDoor.sessions.add(new)
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"],
                                    "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                                               "serverInfo": {"name": "fake"}}}, {"Mcp-Session-Id": new})
        if msg["method"] == "tools/list":
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"],
                                    "result": {"tools": [{"name": n, "inputSchema": {}} for n in NAMES]}})
        if msg["method"] == "tools/call":
            FakeDoor.calls.append("call:" + str((msg.get("params") or {}).get("name")
                                                if isinstance(msg.get("params"), dict) else msg.get("params")))
            return self._send(200, {"jsonrpc": "2.0", "id": msg["id"],
                                    "result": {"content": [{"type": "text", "text": "ok"}], "isError": False}})
        return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "nope"}})


def _door():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeDoor)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]


INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test"}}}


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv, cls.url = _door()
        cls.tmp = tempfile.mkdtemp(prefix="bridge-")
        cls.tokfile = os.path.join(cls.tmp, "tok")
        with open(cls.tokfile, "w") as f:
            f.write(TOKEN + "\n")

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        FakeDoor.calls.clear()
        os.environ["AZARIA_TOOLS_TOKEN_FILE"] = self.tokfile
        os.environ["AZARIA_TOOLS_URL"] = self.url

    def bridge(self, own=True):
        b = at.Bridge(out=io.BytesIO())
        b.door = {"url": self.url, "own": own, "how": "test"}
        self.assertEqual(b.handle(INIT)[0]["id"], 1)
        return b

    def tools(self, b):
        ans = b.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        return [t["name"] for t in ans[0]["result"]["tools"]]

    def test_own_door_gives_all_fourteen(self):
        self.assertEqual(self.tools(self.bridge(own=True)), NAMES)

    def test_another_offices_door_leaves_out_app_changes(self):
        got = self.tools(self.bridge(own=False))
        self.assertEqual(len(got), 11)
        self.assertFalse(set(got) & set(at.APP_CHANGES))
        self.assertIn("task_comment", got)

    def test_an_app_change_on_a_linked_door_is_refused_here(self):
        b = self.bridge(own=False)
        ans = b.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                        "params": {"name": "app_disable", "arguments": {"id": "x", "confirm": True}}})
        self.assertTrue(ans[0]["result"]["isError"])
        self.assertIn("goes through that office", ans[0]["result"]["content"][0]["text"])
        self.assertNotIn("call:app_disable", FakeDoor.calls)

    def test_a_task_change_on_a_linked_door_goes_through(self):
        b = self.bridge(own=False)
        ans = b.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                        "params": {"name": "task_comment", "arguments": {}}})
        self.assertFalse(ans[0]["result"]["isError"])
        self.assertIn("call:task_comment", FakeDoor.calls)

    def test_a_forgotten_session_is_started_again_once(self):
        b = self.bridge()
        FakeDoor.forget_next = True
        self.assertEqual(len(self.tools(b)), 14)
        self.assertEqual(FakeDoor.calls.count("initialize"), 2)

    def test_a_refused_token_is_one_sentence_and_never_the_token(self):
        bad = os.path.join(self.tmp, "bad")
        with open(bad, "w") as f:
            f.write("dgo_mcp_" + "Z" * 32)
        os.environ["AZARIA_TOOLS_TOKEN_FILE"] = bad
        b = at.Bridge(out=io.BytesIO())
        b.door = {"url": self.url, "own": True, "how": "test"}
        ans = b.handle(INIT)
        self.assertIn("refused this office's token", ans[0]["error"]["message"])
        self.assertNotIn("dgo_mcp_", json.dumps(ans))

    def test_a_missing_token_file_says_how_to_make_it(self):
        os.environ["AZARIA_TOOLS_TOKEN_FILE"] = os.path.join(self.tmp, "none")
        b = at.Bridge(out=io.BytesIO())
        b.door = {"url": self.url, "own": True, "how": "test"}
        self.assertIn("take-token", b.handle(INIT)[0]["error"]["message"])

    def test_a_dead_door_answers_the_request(self):
        b = at.Bridge(out=io.BytesIO())
        b.door = {"url": "http://127.0.0.1:9", "own": True, "how": "test"}
        ans = b.handle(INIT)
        self.assertIn("did not answer", ans[0]["error"]["message"])
        self.assertIsNone(b.door)                   # asked again next time: a door that moved is found

    def test_a_notification_gets_no_answer(self):
        b = self.bridge()
        self.assertEqual(b.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                                   "params": {"requestId": 9}}), [])

    def test_own_or_linked_by_the_address(self):
        for url, own in [("http://mcp-portable:8080", True), ("http://mcp:8080", False),
                         ("http://mcp-other:8080", False), ("http://127.0.0.1:1", False), ("http://[::1]:1", False),
                         ("http://localhost:8080", False), ("http://mcp.hp-laptop:9004", False),
                         ("https://mcp.example.com", False), ("http://other:8080", False)]:
            self.assertEqual(at.is_own(url, "portable"), own, url)
        self.assertFalse(at.is_own("http://mcp-:8080", ""))

    def test_an_office_that_runs_mcp_never_falls_back_to_the_herd(self):
        repo = tempfile.mkdtemp(prefix="bridge-repo-")
        with open(os.path.join(repo, "platform.state.yaml"), "w") as f:
            f.write("apps:\n  mcp: { state: enabled, by: cli }\n")
        old_repo, old_url = at.REPO, os.environ.pop("AZARIA_TOOLS_URL", None)
        os.environ["DEPLOYMENT_NAME"] = "no-such-deployment-dgo3062"
        at.REPO = repo
        try:
            got = at.resolve()
        finally:
            at.REPO = old_repo
            os.environ.pop("DEPLOYMENT_NAME", None)
            if old_url is not None:
                os.environ["AZARIA_TOOLS_URL"] = old_url
        self.assertIn("its own door or none", got.get("error", ""))

    def test_deployment_defaults_as_compose_does(self):
        repo = tempfile.mkdtemp(prefix="bridge-repo-")              # no .env at all
        old_repo, old_dn = at.REPO, os.environ.pop("DEPLOYMENT_NAME", None)
        at.REPO = repo
        try:
            self.assertEqual(at.deployment(), "bina-deployment")
        finally:
            at.REPO = old_repo
            if old_dn is not None:
                os.environ["DEPLOYMENT_NAME"] = old_dn

    def test_a_refused_token_keeps_the_door_and_rechecks_it_later(self):
        bad = os.path.join(self.tmp, "bad2")
        with open(bad, "w") as f:
            f.write("dgo_mcp_" + "Y" * 32)
        b = self.bridge()
        os.environ["AZARIA_TOOLS_TOKEN_FILE"] = bad
        b.handle({"jsonrpc": "2.0", "id": 11, "method": "tools/list"})
        self.assertIsNotNone(b.door)                                 # kept: no lookup storm while it stays refused
        self.assertTrue(b.refused)
        b.found_at = 0                                               # a minute later: looked up again
        self.assertEqual(b.where().get("url"), self.url)
        self.assertFalse(b.refused)

    def test_an_answer_with_a_lone_surrogate_is_written(self):
        out = io.BytesIO()
        at.Bridge(out=out).emit([{"jsonrpc": "2.0", "id": 12, "result": {"text": "\ud800"}}])
        line = out.getvalue().decode("ascii")
        self.assertEqual(json.loads(line)["id"], 12)

    def test_any_failure_is_answered_never_left_waiting(self):
        b = self.bridge()

        def boom(*a, **k):
            raise RuntimeError("inside")
        b.post = boom
        ans = b.answer({"jsonrpc": "2.0", "id": 7, "method": "tools/list"})
        self.assertEqual((ans[0]["id"], ans[0]["error"]["code"]), (7, -32603))
        self.assertIn("RuntimeError", ans[0]["error"]["message"])
        self.assertEqual(b.answer({"jsonrpc": "2.0", "method": "notifications/x"}), [])

    def test_params_that_are_not_an_object_are_answered(self):
        ans = self.bridge(own=False).answer({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": [1]})
        self.assertEqual(ans[0]["id"], 8)

    def test_a_redirect_is_not_followed(self):
        b = self.bridge()
        FakeDoor.redirect_next = True
        ans = b.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/list"})
        self.assertIn("redirect", ans[0]["error"]["message"])

    def test_a_body_that_is_not_an_object_is_answered(self):
        b = self.bridge()
        FakeDoor.bare_next = True
        ans = b.handle({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
        self.assertIn("no answer", ans[0]["error"]["message"])

    def test_no_proxy_from_the_environment(self):
        old = {k: os.environ.get(k) for k in ("http_proxy", "HTTP_PROXY", "no_proxy", "NO_PROXY")}
        os.environ.update(http_proxy="http://127.0.0.1:9", HTTP_PROXY="http://127.0.0.1:9", no_proxy="", NO_PROXY="")
        try:
            self.assertEqual(len(self.tools(self.bridge())), 14)       # the dead proxy was never asked
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_a_failed_lookup_is_looked_up_again(self):
        b = at.Bridge(out=io.BytesIO())
        os.environ["AZARIA_TOOLS_URL"] = "10.0.0.5:9004"                # no scheme: refused, not cached for long
        self.assertIn("error", b.where())
        os.environ["AZARIA_TOOLS_URL"] = self.url
        b.failed_at = 0
        self.assertEqual(b.where().get("url"), self.url)

    def test_event_stream_with_crlf(self):
        body = (b'event: message\r\ndata: {"jsonrpc":"2.0","id":1,"result":{}}\r\n\r\n'
                b'data: {"jsonrpc":"2.0","id":2,"result":{}}\r\n\r\n')
        self.assertEqual([m["id"] for m in at._messages(body, "text/event-stream")], [1, 2])
        self.assertEqual(at._messages(b"42", "application/json"), [])


class StoreTokenTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bridge-tok-")
        self.path = os.path.join(self.tmp, "sub", "azaria-tools.token")

    def run_store(self, data):
        out = io.StringIO()
        old = sys.stdout
        sys.stdout = out
        try:
            rc = at.store_token(self.path, data)
        finally:
            sys.stdout = old
        return rc, out.getvalue()

    def test_writes_600_in_700_and_says_only_the_id(self):
        rc, said = self.run_store(json.dumps({"id": "row", "value": TOKEN}))
        self.assertEqual(rc, 0)
        self.assertEqual(_read(self.path).strip(), TOKEN)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode), 0o700)
        self.assertNotIn(TOKEN, said)
        self.assertIn(hashlib.sha256(TOKEN.encode()).hexdigest()[:12], said)

    def test_takes_the_hooks_prose(self):
        prose = "\n  token for «x» (y) — id abc\n  %s\n\n  This is the ONLY time it is printed.\n" % TOKEN
        self.assertEqual(self.run_store(prose)[0], 0)

    def test_refuses_none_or_two(self):
        self.assertEqual(self.run_store("nothing here")[0], 1)
        self.assertEqual(self.run_store(TOKEN + " dgo_mcp_" + "B" * 32)[0], 1)
        self.assertFalse(os.path.exists(self.path))


@unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() == 0, "needs root to give a file away")
class OwnerKeptTest(unittest.TestCase):
    def test_a_token_written_by_root_belongs_to_the_place_it_is_in(self):
        anchor = tempfile.mkdtemp(prefix="bridge-own-")
        os.chown(anchor, 4321, 4321)
        path = os.path.join(anchor, "a", "b", "azaria-tools.token")
        old = sys.stdout
        sys.stdout = io.StringIO()
        try:
            self.assertEqual(at.store_token(path, TOKEN), 0)
        finally:
            sys.stdout = old
        for p in (path, os.path.dirname(path), os.path.dirname(os.path.dirname(path))):
            self.assertEqual(os.stat(p).st_uid, 4321, p)

    def test_desktop_config_keeps_its_owner_and_follows_a_link(self):
        d = tempfile.mkdtemp(prefix="bridge-own-cfg-")
        real = os.path.join(d, "real.json")
        with open(real, "w") as f:
            json.dump({"preferences": {}}, f)
        os.chmod(real, 0o600)
        os.chown(real, 4321, 4321)
        link = os.path.join(d, "claude_desktop_config.json")
        os.symlink(real, link)
        old = sys.stdout
        sys.stdout = io.StringIO()
        try:
            self.assertEqual(at.desktop_config(link, "/b", "/t"), 0)
        finally:
            sys.stdout = old
        self.assertTrue(os.path.islink(link))
        self.assertIn("azaria-tools", json.loads(_read(real))["mcpServers"])
        self.assertEqual((os.stat(real).st_uid, stat.S_IMODE(os.stat(real).st_mode)), (4321, 0o600))


class DesktopConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bridge-cfg-")
        self.path = os.path.join(self.tmp, "claude_desktop_config.json")
        with open(self.path, "w") as f:
            json.dump({"preferences": {"sidebarMode": "x"}, "coworkUserFilesPath": "/p"}, f)
        os.chmod(self.path, 0o600)

    def merge(self):
        old = sys.stdout
        sys.stdout = io.StringIO()
        try:
            return at.desktop_config(self.path, "/workspace/office/apps/mcp/bridge/azaria_tools.py", "/t/tok")
        finally:
            sys.stdout = old

    def test_adds_only_its_key_and_keeps_the_rest_and_the_mode(self):
        self.assertEqual(self.merge(), 0)
        d = json.loads(_read(self.path))
        self.assertEqual(d["preferences"], {"sidebarMode": "x"})
        self.assertEqual(d["coworkUserFilesPath"], "/p")
        e = d["mcpServers"]["azaria-tools"]
        self.assertEqual(e["command"], "python3")           # a command: the app does not skip it (no modal)
        self.assertNotIn("url", e)
        self.assertEqual(e["env"]["AZARIA_TOOLS_TOKEN_FILE"], "/t/tok")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_keeps_other_servers_and_is_idempotent(self):
        d = json.loads(_read(self.path))
        d["mcpServers"] = {"other": {"command": "x"}}
        with open(self.path, "w") as f:
            json.dump(d, f)
        self.merge()
        before = _read(self.path)
        self.merge()
        self.assertEqual(_read(self.path), before)
        self.assertIn("other", json.loads(before)["mcpServers"])

    def test_not_json_is_left_untouched(self):
        with open(self.path, "w") as f:
            f.write("{ not json")
        old = sys.stderr
        sys.stderr = io.StringIO()
        try:
            self.assertEqual(self.merge(), 1)
        finally:
            sys.stderr = old
        self.assertEqual(_read(self.path), "{ not json")


class StdioEndToEndTest(unittest.TestCase):
    """The bridge as a client starts it: one process, JSON lines in and out, EOF ends it."""

    def test_initialize_list_and_eof(self):
        srv, url = _door()
        tmp = tempfile.mkdtemp(prefix="bridge-e2e-")
        tok = os.path.join(tmp, "tok")
        with open(tok, "w") as f:
            f.write(TOKEN)
        env = dict(os.environ, AZARIA_TOOLS_URL=url, AZARIA_TOOLS_TOKEN_FILE=tok)
        lines = [INIT, {"jsonrpc": "2.0", "method": "notifications/initialized"},
                 {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}]
        p = subprocess.run([sys.executable, "-I", BRIDGE], input="".join(json.dumps(m) + "\n" for m in lines),
                           capture_output=True, text=True, env=env, timeout=60)
        srv.shutdown()
        srv.server_close()
        self.assertEqual(p.returncode, 0, p.stderr)
        got = [json.loads(ln) for ln in p.stdout.splitlines() if ln.strip()]
        self.assertEqual([g.get("id") for g in got], [1, 2])
        self.assertEqual(len(got[1]["result"]["tools"]), 11)       # loopback may be a tunnel: another office's
        self.assertIn("another office's", p.stderr)
        self.assertNotIn(TOKEN, p.stdout + p.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
