#!/usr/bin/env python3
""": test_claude_connect — what «דלת לקלוד» promises (DGO-4062), checked without a running DGO.

Run it anywhere python 3.10+ is:  python3 -I apps/claude-connect/tests/test_claude_connect.py

The parts where being wrong is silent or dangerous:
  * the argv is a LIST handed to exec — a shell line in it is a word, never syntax;
  * the first word is a verb, never a flag or a path;
  * /api/run answers only the shared bearer token;
  * a run is bounded in time (the process group dies) and in output (the pipe keeps draining);
  * every run is logged with the person;
  * mcp shows `dgo` only while it holds the token, refuses it without confirm, and never to `no-app-changes`.
"""
import importlib
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
MCP = os.path.join(os.path.dirname(APP), "mcp")

ROOT = tempfile.mkdtemp(prefix="cc-root-")
DATA = tempfile.mkdtemp(prefix="cc-data-")
FAKE_DGO = """#!/bin/sh
# a stand-in for ./dgo: says its words one per line, and obeys a few test verbs
case "$1" in
  sleep) sleep "$2" ;;
  flood) head -c "$2" /dev/zero | tr '\\0' 'x' ;;
  fail) echo "no such thing" ; exit 7 ;;
  stdin) cat ; echo "[eof]" ;;
  env) env ; exit 0 ;;
  bg) (setsid sleep 30 &) ; echo "left one behind" ; exit 0 ;;
esac
for w in "$@"; do printf '%s\\n' "$w"; done
"""
with open(os.path.join(ROOT, "dgo"), "w") as f:
    f.write(FAKE_DGO)
os.chmod(os.path.join(ROOT, "dgo"), stat.S_IRWXU)

os.environ.update({"DGO_ROOT": ROOT, "CLAUDE_CONNECT_DATA": DATA, "CLAUDE_CONNECT_TOKEN": "t" * 64,
                   "CLAUDE_CONNECT_OUT_MAX": "5000", "DEPLOYMENT_DOMAIN": "example.com",
                   "CONNECTIONS_URL": "http://127.0.0.1:9"})          # a closed port: no vault unless a test starts one
sys.path.insert(0, APP)
import server  # noqa: E402


class ArgvTest(unittest.TestCase):
    def test_list_of_words_only(self):
        for bad in (None, "apps list", [], ["apps", 3], ["apps\x00"], ["x" * 5000], ["a"] * 65):
            with self.assertRaises(server.Refused, msg=repr(bad)[:40]):
                server.check_argv(bad)

    def test_first_word_is_a_verb(self):
        for bad in (["-rf"], ["../x"], ["/bin/sh"], ["Apps"], ["apps;id"], [""]):
            with self.assertRaises(server.Refused, msg=bad):
                server.check_argv(bad)
        self.assertEqual(server.check_argv(["project-pln", "tasks", "show", "DGO-1"])[0], "project-pln")

    def test_shell_syntax_is_a_word(self):
        out = server.run(["echo", "$(id)", ";", "rm", "-rf", "/", "|", "x"], 10)
        self.assertEqual(out["code"], 0)
        self.assertEqual(out["out"].splitlines(), ["echo", "$(id)", ";", "rm", "-rf", "/", "|", "x"])


class RunTest(unittest.TestCase):
    def test_exit_code_is_the_commands(self):
        out = server.run(["fail"], 10)
        self.assertEqual((out["code"], out["ok"]), (7, False))
        self.assertIn("no such thing", out["out"])

    def test_timeout_kills_the_group(self):
        out = server.run(["sleep", "30"], 1)
        self.assertTrue(out["timed_out"])
        self.assertLess(out["ms"], 10000)

    def test_output_is_bounded_and_drained(self):
        out = server.run(["flood", "200000"], 20)          # 40 times the cap: the command must still finish
        self.assertTrue(out["truncated"])
        self.assertLessEqual(len(out["out"].encode()), 5000)
        self.assertFalse(out["timed_out"])

    def test_a_process_left_behind_does_not_hold_the_answer(self):
        # the second reader's case: setsid escapes the process group and keeps the pipe open for 30 s
        out = server.run(["bg"], 3)
        self.assertEqual(out["code"], 0)
        self.assertTrue(out["left_behind"])
        self.assertIn("left one behind", out["out"])
        self.assertLess(out["ms"], 10000)

    def test_stdin_is_empty(self):
        out = server.run(["stdin"], 5)
        self.assertFalse(out["timed_out"])
        self.assertIn("[eof]", out["out"])

    def test_the_door_key_is_not_the_commands(self):
        out = server.run(["env"], 5)
        self.assertEqual(out["code"], 0)
        self.assertIn("DGO_CALLER=claude-connect", out["out"])
        self.assertNotIn("CLAUDE_CONNECT_TOKEN", out["out"])
        self.assertNotIn("t" * 64, out["out"])

    def test_mcp_url(self):
        self.assertEqual(server.mcp_url(), "https://mcp.example.com/mcp")


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post(self, body, token=None):
        req = urllib.request.Request(self.base + "/api/run", data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              **({"Authorization": f"Bearer {token}"} if token else {})})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_no_token_no_run(self):
        self.assertEqual(self.post({"argv": ["apps"]})[0], 401)
        self.assertEqual(self.post({"argv": ["apps"]}, token="wrong")[0], 401)

    def test_run_and_log(self):
        code, got = self.post({"argv": ["apps", "list"], "person": "dana"}, token="t" * 64)
        self.assertEqual(code, 200)
        self.assertEqual(got["data"]["out"].splitlines(), ["apps", "list"])
        last = server.last_runs(1)[0]
        self.assertEqual((last["person"], last["argv"], last["code"], last["phase"]),
                         ("dana", ["apps", "list"], 0, "ended"))
        with open(server.RUNS, encoding="utf-8") as f:
            phases = [json.loads(x).get("phase") for x in f.readlines()[-2:]]
        self.assertEqual(phases, ["started", "ended"])        # the start is written before the command runs

    def test_refusal_is_a_sentence(self):
        code, got = self.post({"argv": ["-x"]}, token="t" * 64)
        self.assertEqual(code, 400)
        self.assertIn("not a DGO verb", got["error"])

    def test_odd_input_is_answered_not_crashed(self):
        # a non-ASCII bearer, as raw UTF-8 bytes on the wire (urllib sends header text as latin-1)
        self.assertEqual(self.post({"argv": ["apps"]}, token=("ט" * 10).encode().decode("latin-1"))[0], 401)
        for bad in ([1], {"a": 1}, "60", True):
            code, got = self.post({"argv": ["apps"], "timeout": bad}, token="t" * 64)
            self.assertEqual(code, 400, bad)
            self.assertIn("whole number", got["error"])

    def test_state_has_no_person_from_a_stranger(self):
        req = urllib.request.Request(self.base + "/api/state", headers={"X-authentik-username": "mallory"})
        s = json.loads(urllib.request.urlopen(req, timeout=10).read())["data"]
        self.assertEqual(s["person"], "")                   # loopback is not the edge
        self.assertTrue(s["runner"])
        self.assertIn("dgo@digital-office", s["plugin"]["install"])


class FakeBroker:
    """The credential plane's lease route, granting one row — what a DGO with claude-connect installed answers."""

    def __init__(self, env):
        class H(server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                ask = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                FakeBroker.asked.append(ask)
                data = json.dumps({"env": env if "claude-connect-token" in ask.get("connections", []) else {}})
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data.encode())
        FakeBroker.asked = []
        self.srv = server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class LeaseTest(unittest.TestCase):
    def setUp(self):
        self.saved = (os.environ.pop("CLAUDE_CONNECT_TOKEN", None), server.CONNECTIONS)
        server._LEASE.update(at=0.0, token="")

    def tearDown(self):
        os.environ["CLAUDE_CONNECT_TOKEN"], server.CONNECTIONS = self.saved
        server._LEASE.update(at=0.0, token="")

    def test_no_vault_no_runner(self):
        self.assertEqual(server.token(), "")
        self.assertFalse(server.state("")["data"]["runner"])

    def test_leased_from_the_vault_and_cached(self):
        b = FakeBroker({"CLAUDE_CONNECT_TOKEN": "v" * 64})
        try:
            server.CONNECTIONS = b.url
            self.assertEqual(server.token(), "v" * 64)
            self.assertEqual(server.token(), "v" * 64)
            self.assertEqual(len(FakeBroker.asked), 1)           # the second answer came from the cache
            self.assertEqual(FakeBroker.asked[0]["service"], "claude-connect")
        finally:
            b.close()


class McpToolTest(unittest.TestCase):
    def load(self, token, connections="http://127.0.0.1:9"):
        os.environ["CLAUDE_CONNECT_TOKEN"] = token
        os.environ["CONNECTIONS_URL"] = connections
        os.environ.setdefault("MCP_DATA_DIR", tempfile.mkdtemp(prefix="mcp-test-"))
        if MCP not in sys.path:
            sys.path.insert(0, MCP)
        import office
        importlib.reload(office)
        import mcp
        return importlib.reload(mcp)

    def tearDown(self):
        os.environ["CLAUDE_CONNECT_TOKEN"] = "t" * 64
        os.environ["CONNECTIONS_URL"] = "http://127.0.0.1:9"

    def test_absent_without_the_token(self):
        mcp = self.load("")
        self.assertNotIn("dgo", [t["name"] for t in mcp.wire_tools("", admin=True)])
        res, _ = mcp.call("dgo", {"argv": ["apps"], "confirm": True}, {"person": "dana", "admin": True})
        self.assertTrue(res["isError"])
        self.assertIn("claude-connect", res["content"][0]["text"])

    def test_present_once_the_vault_has_the_row(self):
        b = FakeBroker({"CLAUDE_CONNECT_TOKEN": "v" * 64})
        try:
            mcp = self.load("", connections=b.url)
            self.assertIn("dgo", [t["name"] for t in mcp.wire_tools("", admin=True)])
            self.assertEqual(FakeBroker.asked[0]["service"], "mcp")
        finally:
            b.close()

    def test_present_with_the_token_and_scoped(self):
        mcp = self.load("t" * 64)
        self.assertIn("dgo", [t["name"] for t in mcp.wire_tools("", admin=True)])
        self.assertNotIn("dgo", [t["name"] for t in mcp.wire_tools("no-app-changes", admin=True)])
        self.assertNotIn("dgo", [t["name"] for t in mcp.wire_tools("some-unknown-scope", admin=True)])
        res, _ = mcp.call("dgo", {"argv": ["apps", "list"]},
                          {"person": "dana", "scope": "no-app-changes", "admin": True})
        self.assertTrue(res["isError"])

    def test_only_an_admins_token(self):
        # the second reader's case: a person the owner invited (not an admin) connects and asks for the engine
        mcp = self.load("t" * 64)
        self.assertNotIn("dgo", [t["name"] for t in mcp.wire_tools("")])          # admin defaults to False
        res, log = mcp.call("dgo", {"argv": ["computers", "exec", "local", "--", "id"], "confirm": True},
                            {"person": "guest", "scope": ""})
        self.assertTrue(res["isError"])
        self.assertIn("admins", res["content"][0]["text"])
        self.assertFalse(log["ok"])

    def test_refuses_without_confirm_and_validates(self):
        mcp = self.load("t" * 64)
        res, _ = mcp.call("dgo", {"argv": ["apps", "list"]}, {"person": "dana", "admin": True})
        self.assertFalse(res["isError"])
        self.assertIn("Not done", res["content"][0]["text"])
        res, _ = mcp.call("dgo", {"argv": "apps list", "confirm": True}, {"person": "dana", "admin": True})
        self.assertTrue(res["isError"])
        self.assertIn("must be a list", res["content"][0]["text"])

    def test_a_refresh_is_never_wider(self):
        self.load("t" * 64)
        import store
        importlib.reload(store)
        a = store.mint("guest", "x", with_refresh=True, scope="no-app-changes", admin=False)
        r = store.lookup(a["refresh_token"], touch=False)
        self.assertEqual((r["scope"], r["admin"]), ("no-app-changes", False))
        b = store.mint("dana", "y", with_refresh=True, admin=True)
        self.assertTrue(store.lookup(b["refresh_token"], touch=False)["admin"])

    def test_runs_through_the_door(self):
        srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            os.environ["CLAUDE_CONNECT_URL"] = f"http://127.0.0.1:{srv.server_address[1]}"
            mcp = self.load("t" * 64)
            res, log = mcp.call("dgo", {"argv": ["apps", "list"], "confirm": True},
                                {"person": "dana", "admin": True})
            self.assertFalse(res["isError"], res)
            self.assertIn("[exit 0", res["content"][0]["text"])
            self.assertEqual(server.last_runs(1)[0]["person"], "dana")
            self.assertTrue(log["ok"])
        finally:
            srv.shutdown()
            srv.server_close()
            os.environ.pop("CLAUDE_CONNECT_URL", None)


if __name__ == "__main__":
    unittest.main(verbosity=1)
