#!/usr/bin/env python3
"""test_ai_openwebui — «צ׳אט עם מודלים» (Open WebUI): the sign-in bridge, the CLI against a faked engine, the hooks.

Four sets of claims, none of which needs the engine or docker:

  * THE DECLARATION (app.json `accounts`: bridge; gate G135 holds the declaration to this file) — read from
    docker-compose.yml as written: the office's sign-in is the only door, no port is published, the engine trusts
    one header that only the bridge writes, a person is a plain `user`, the session key lives in the app's own store.
  * THE BRIDGE (bridge/office_bridge.py), its own functions and the ASGI app over a faked engine: the office's
    user name becomes the account by either way in, a caller's own trusted header is removed, the CLI's name — the
    engine's admin — is honoured from the loopback only, and nobody is let in before that admin exists.
  * THE CLI (cli.py) against a fake of the engine's own routes: every answer is {"ok", "state"}, a refusal is
    named, the exit code is 0/1/2, the session token is never printed, the flow is told after the answer.
  * THE CHANNELS: every op the manifest declares has its verb in hooks/, each with its `#:` help line.

  python3 apps/ai-openwebui/test_ai_openwebui.py        # exit 0 = every claim held
"""
import asyncio
import contextlib
import http.server
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest

import yaml

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
COMPOSE = yaml.safe_load((HERE / "docker-compose.yml").read_text(encoding="utf-8"))
MANIFEST = json.loads((HERE / "app.json").read_text(encoding="utf-8"))
SERVICE = COMPOSE["services"]["ai-openwebui"]
ENV = dict(line.split("=", 1) for line in SERVICE["environment"])
TOKEN = "tok-3693-never-printed"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Declaration(unittest.TestCase):
    def test_the_engine_trusts_one_header_that_only_the_bridge_writes(self):
        self.assertEqual(ENV["WEBUI_AUTH"], "true")
        self.assertEqual(ENV["WEBUI_AUTH_TRUSTED_EMAIL_HEADER"], "X-Office-Email")
        self.assertEqual(ENV["WEBUI_AUTH_TRUSTED_NAME_HEADER"], "X-Office-Name")
        bridge = load("office_bridge_decl", HERE / "bridge" / "office_bridge.py")
        self.assertEqual((bridge.EMAIL, bridge.NAME), (b"x-office-email", b"x-office-name"))

    def test_the_bridge_is_what_the_container_serves(self):
        self.assertEqual(SERVICE["entrypoint"], ["bash", "/opt/dgo/start-office.sh"])
        self.assertEqual(ENV["PYTHONPATH"], "/opt/dgo")
        self.assertIn("./bridge/office_bridge.py:/opt/dgo/office_bridge.py:ro", SERVICE["volumes"])
        self.assertIn("./bridge/start-office.sh:/opt/dgo/start-office.sh:ro", SERVICE["volumes"])
        start = (HERE / "bridge" / "start-office.sh").read_text(encoding="utf-8")
        self.assertIn("uvicorn office_bridge:app", start)
        self.assertIn("exit 78", start, "an image whose start.sh changed must refuse to start, not start bare")

    def test_the_callers_address_is_the_sockets_own(self):
        # uvicorn would otherwise believe any X-Forwarded-For, and the bridge keeps the admin to the loopback
        self.assertEqual(ENV["FORWARDED_ALLOW_IPS"], "127.0.0.1")

    def test_the_office_sign_in_is_the_only_door(self):
        route = MANIFEST["routing"][0]
        self.assertEqual(route["auth"], "sso")
        self.assertEqual(MANIFEST["people"], "admins")
        self.assertNotIn("auth_exclude", route)
        self.assertNotIn("ports", SERVICE, "a published port is the trusted-header door with nobody in front of it")
        self.assertEqual(SERVICE["networks"], ["traefik-network"])

    def test_a_person_is_a_plain_user_who_sees_the_offices_models(self):
        # upstream's default role is `pending`: a locked screen. `admin` may add Python the server runs.
        self.assertEqual(ENV["DEFAULT_USER_ROLE"], "user")
        self.assertEqual(ENV["BYPASS_MODEL_ACCESS_CONTROL"], "true")

    def test_the_declaration_is_this_file_not_the_admin_screen(self):
        self.assertEqual(ENV["ENABLE_PERSISTENT_CONFIG"], "false")
        self.assertEqual(ENV["ENABLE_OPENAI_API"], "false")

    def test_the_session_key_and_the_data_live_in_the_apps_own_store(self):
        self.assertTrue(ENV["WEBUI_SECRET_KEY_FILE"].startswith("/app/backend/data/"))
        self.assertNotIn("WEBUI_SECRET_KEY", ENV)
        self.assertIn("../../data/ai-openwebui/state:/app/backend/data", SERVICE["volumes"])
        self.assertEqual(MANIFEST["data"]["paths"], ["data/ai-openwebui/state"])

    def test_nothing_leaves_the_office(self):
        self.assertEqual(ENV["OFFLINE_MODE"], "true")
        self.assertEqual(ENV["ENABLE_VERSION_UPDATE_CHECK"], "false")
        self.assertEqual(ENV["ANONYMIZED_TELEMETRY"], "false")

    def test_the_image_is_upstreams_pinned_by_digest(self):
        self.assertRegex(SERVICE["image"], r"^ghcr\.io/open-webui/open-webui:v[0-9.]+-slim@sha256:[0-9a-f]{64}$")

    def test_the_console_may_frame_it_and_the_route_names_that_middleware(self):
        label = next(l for l in SERVICE["labels"] if "ai-openwebui-embed" in l)
        self.assertRegex(label, r"=frame-ancestors 'self' http://\$\{CONSOLE_BASE_URL\} https://\$\{CONSOLE_BASE_URL\}$")
        self.assertEqual(MANIFEST["routing"][0]["middlewares"], ["ai-openwebui-embed"])


class OfficeBridge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = load("office_bridge", HERE / "bridge" / "office_bridge.py")

    def written(self, headers, host):
        out, mail = self.b.rewrite(headers, host)
        got = {k.lower(): v for k, v in out}
        return mail, got.get(b"x-office-email"), got.get(b"x-office-name")

    def test_a_user_name_becomes_the_account_by_either_way_in(self):
        edge = [(b"X-authentik-username", b"Owner"), (b"X-authentik-email", b"someone@example.org")]
        door = [(b"x-authentik-username", b"owner"), (b"x-dgo-office", b"vps1")]
        self.assertEqual(self.written(edge, "172.18.0.9"), ("person11@example.com", b"person11@example.com", b"owner"))
        self.assertEqual(self.written(door, "172.18.0.7")[0], "person11@example.com")

    def test_a_user_name_that_is_an_e_mail_stays_as_it_is(self):
        self.assertEqual(self.b.account("Dana@Example.org"), "dana@example.org")

    def test_a_name_that_cannot_be_an_account_writes_nothing(self):
        for bad in ("", "bad name!", "a\nb", "@x", "a@b", "x" * 80):
            self.assertEqual(self.b.account(bad), "", bad)
        self.assertEqual(self.written([(b"x-authentik-username", b"bad name!")], "172.18.0.9"), ("", None, None))

    def test_a_callers_own_trusted_header_is_removed(self):
        forged = [(b"X-Office-Email", b"person10-x@example.com"), (b"x-office-name", b"boss")]
        self.assertEqual(self.written(forged, "172.18.0.9"), ("", None, None))
        out, _ = self.b.rewrite(forged + [(b"x-authentik-username", b"dana")], "172.18.0.9")
        mails = [v for k, v in out if k.lower() == b"x-office-email"]
        self.assertEqual(mails, [b"person12@example.com"])

    def test_the_edges_e_mail_alone_is_nobody(self):
        self.assertEqual(self.written([(b"x-authentik-email", b"someone@example.org")], "172.18.0.9")[0], "")

    def test_the_clis_name_is_honoured_from_the_loopback_only(self):
        cli = [(b"x-authentik-username", self.b.CLI.encode())]
        self.assertEqual(self.written(cli, "127.0.0.1")[0], self.b.CLI + "@office.internal")
        self.assertEqual(self.written(cli, "172.18.0.9")[0], "", "the network reached the engine's admin")
        relayed = cli + [(b"X-Forwarded-For", b"127.0.0.1")]
        self.assertEqual(self.written(relayed, "127.0.0.1")[0], "", "a relayed request is not the container itself")
        upper = [(b"x-authentik-username", self.b.CLI.upper().encode())]
        self.assertEqual(self.written(upper, "172.18.0.9")[0], "", "the same account in another case")

    def serve(self, ready, host, path="/api/v1/auths/signin", kind="http", headers=None):
        """One request through the ASGI app over a faked engine → (what the engine saw or None, what was sent)."""
        seen, sent = [], []

        async def engine(scope, receive, send):
            seen.append(scope)
            await send({"type": "http.response.start", "status": 200, "headers": []})

        async def receive():
            return {"type": "websocket.connect" if kind == "websocket" else "http.request"}

        async def send(message):
            sent.append(message)

        self.b._engine = engine
        self.b._kicked.acquire(blocking=False)        # this test decides readiness, not a thread
        (self.b._ready.set if ready else self.b._ready.clear)()
        scope = {"type": kind, "path": path, "client": (host, 4242),
                 "headers": headers or [(b"x-authentik-username", b"dana")]}
        asyncio.run(self.b.app(scope, receive, send))
        return (seen[0] if seen else None), sent

    def test_nobody_is_let_in_before_the_engines_admin_exists(self):
        seen, sent = self.serve(False, "172.18.0.9")
        self.assertIsNone(seen)
        self.assertEqual(sent[0]["status"], 503)
        self.assertIn((b"retry-after", b"5"), sent[0]["headers"])
        seen, sent = self.serve(False, "172.18.0.9", kind="websocket", path="/ws/socket.io/")
        self.assertIsNone(seen)
        self.assertEqual(sent[0], {"type": "websocket.close", "code": 1013})

    def test_health_and_the_containers_own_loopback_pass_while_starting(self):
        self.assertIsNotNone(self.serve(False, "172.18.0.9", path="/health")[0])
        self.assertIsNotNone(self.serve(False, "127.0.0.1")[0])

    def test_once_ready_the_engine_sees_the_account_and_never_the_callers_copy(self):
        seen, _ = self.serve(True, "172.18.0.9", headers=[(b"x-authentik-username", b"dana"),
                                                          (b"x-office-email", b"person10-x@example.com")])
        got = [v for k, v in seen["headers"] if k.lower() == b"x-office-email"]
        self.assertEqual(got, [b"person12@example.com"])

    def test_the_mark_makes_a_restart_ready_at_once(self):
        with tempfile.NamedTemporaryFile() as mark:
            keep, self.b.MARK = self.b.MARK, mark.name
            try:
                self.b._ready.clear()
                self.b._kicked = threading.Lock()
                self.b.kick()
                self.assertTrue(self.b._ready.is_set())
            finally:
                self.b.MARK = keep

    def refused(self, code, body, tries=3):
        """make_admin against an engine that answers every sign-in with this HTTP error, `body()` its body anew each
        time (every answer is its own stream) → (make_admin's result, what it said)."""
        def refuse(req, timeout=0):
            raise self.b.urllib.error.HTTPError(req.full_url, code, "refused", {}, body())
        said = io.StringIO()
        keep, self.b.urllib.request.urlopen = self.b.urllib.request.urlopen, refuse
        try:
            self.b._ready.clear()
            with contextlib.redirect_stderr(said):
                got = self.b.make_admin(tries=tries, pause=0)
        finally:
            self.b.urllib.request.urlopen = keep
        self.assertFalse(self.b._ready.is_set())
        return got, said.getvalue()

    def test_an_engine_that_refuses_the_account_is_said_once_in_its_own_words(self):
        """The refusal's body is the reason (G66): read and said once, on one line, not swallowed try after try."""
        got, said = self.refused(403, lambda: io.BytesIO(b'{"detail":\n  "sign-in is closed"}'))
        self.assertFalse(got)
        self.assertIn("HTTP 403", said)
        self.assertIn("sign-in is closed", said)
        self.assertEqual(said.count("\n"), 1, "one line, however many tries and whatever the body's line breaks")

    def test_a_refusal_whose_body_cannot_be_read_ends_the_round_and_never_the_thread(self):
        """A body cut short raises inside the handler; that must not escape — the thread is the only one that makes
        the bridge ready, and nothing starts another."""
        class Cut(io.BytesIO):
            def read(self, *a):
                raise TimeoutError("timed out")
        got, said = self.refused(500, Cut, tries=2)
        self.assertFalse(got)
        self.assertIn("HTTP 500", said)


class FakeEngine(http.server.BaseHTTPRequestHandler):
    """Open WebUI's own routes, as cli.py calls them. `mode` on the server picks the case."""

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authed(self):
        return self.headers.get("Authorization") == "Bearer " + TOKEN

    def do_GET(self):
        mode = self.server.mode
        if self.path == "/health":
            return self._send(200, {"status": mode != "unhealthy"})
        if self.path == "/api/version":
            return self._send(200, {"version": "0.14.2"})
        if self.path == "/api/models":
            if not self._authed():
                return self._send(401, {"detail": "Not authenticated"})
            if mode == "models_broken":
                return self._send(500, {"detail": "Internal Server Error"})
            rows = [{"id": "arena-model", "owned_by": "arena"}, {"id": "deepseek-r1:1.5b", "owned_by": "ollama"}]
            return self._send(200, {"data": [] if mode == "no_models" else rows})
        self._send(404, {"detail": "Not Found"})

    def do_POST(self):
        mode = self.server.mode
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/v1/auths/signin":
            if mode == "no_header" or not self.headers.get("X-authentik-username"):
                return self._send(400, {"detail": "Your provider has not provided a trusted header."})
            self.server.signed_in_as = self.headers["X-authentik-username"]
            return self._send(200, {"token": TOKEN, "role": "admin"})
        if self.path == "/api/chat/completions":
            if not self._authed():
                return self._send(401, {"detail": "Not authenticated"})
            self.server.asked = body
            if mode == "model_refuses":
                return self._send(400, {"detail": "Model not found"})
            if mode == "error_body":
                return self._send(502, {"error": {"message": "upstream closed"}})
            content = None if mode == "null_content" else "שלום מהמודל"
            return self._send(200, {"choices": [{"message": {"role": "assistant", "content": content}}]})
        self._send(404, {"detail": "Not Found"})


class Cli(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeEngine)
        cls.server.mode, cls.server.asked, cls.server.signed_in_as = "ok", None, None
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.cli = load("owui_cli", HERE / "cli.py")
        cls.real_emit = staticmethod(cls.cli.emit)
        cls.cli.API = "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.events, cls.printed_before = [], []

        def caught(*a):                              # the flow, caught — with what was already on stdout
            cls.events.append(a)
            cls.printed_before.append(sys.stdout.getvalue() if hasattr(sys.stdout, "getvalue") else None)
        cls.cli.emit = caught

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def run_cli(self, *argv, mode="ok"):
        self.server.mode = mode
        del self.events[:]
        del self.printed_before[:]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cli.main(list(argv))
        self.assertNotIn(TOKEN, out.getvalue() + err.getvalue(), "the session token was printed")
        self.assertEqual(self.cli.PENDING, [], "an event was left unsent")
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_status_up_names_the_version_and_counts_the_models(self):
        code, out, _ = self.run_cli("status", "--json")
        d = json.loads(out)
        self.assertEqual((code, d["ok"], d["state"], d["version"], d["models"]), (0, True, "up", "0.14.2", 2))
        self.assertEqual(d["sign_in"], "X-authentik-username")

    def test_status_says_when_no_model_is_listed(self):
        code, out, _ = self.run_cli("status", "--json", mode="no_models")
        d = json.loads(out)
        self.assertEqual((code, d["state"], d["models"]), (0, "up_no_models", 0))
        self.assertIn("ollama pull", d["detail"])
        self.assertIn("ollama status", d["detail"])

    def test_status_names_a_model_list_it_could_not_read(self):
        code, out, _ = self.run_cli("status", "--json", mode="models_broken")
        d = json.loads(out)
        self.assertEqual((d["state"], d["models"], d["http"]), ("up_models_unreadable", None, 500))

    def test_status_down_is_a_failure_with_its_state(self):
        code, out, _ = self.run_cli("status", "--json", mode="unhealthy")
        self.assertEqual((code, json.loads(out)["state"]), (1, "down"))

    def test_an_engine_that_does_not_answer_is_down_not_a_crash(self):
        keep, self.cli.API = self.cli.API, "http://127.0.0.1:9"
        try:
            code, out, _ = self.run_cli("models", "--json")
        finally:
            self.cli.API = keep
        self.assertEqual((code, json.loads(out)["state"]), (1, "down"))

    def test_the_cli_signs_in_as_its_own_account_by_the_offices_user_name(self):
        self.run_cli("models", "--json")
        self.assertEqual(self.server.signed_in_as, "dgo-cli")
        self.assertEqual(ENV["AI_OPENWEBUI_CLI_ACCOUNT"], "${AI_OPENWEBUI_CLI_ACCOUNT:-dgo-cli}")

    def test_a_refused_sign_in_is_named(self):
        code, out, _ = self.run_cli("models", "--json", mode="no_header")
        d = json.loads(out)
        self.assertEqual((code, d["ok"], d["state"], d["http"]), (1, False, "signin_refused", 400))

    def test_ask_answers_through_the_screens_own_route_and_tells_the_flow_no_words(self):
        code, out, _ = self.run_cli("ask", "שלום", "--json")
        d = json.loads(out)
        self.assertEqual((code, d["state"], d["model"], d["answer"]), (0, "answered", "deepseek-r1:1.5b", "שלום מהמודל"))
        self.assertEqual(self.server.asked["messages"], [{"role": "user", "content": "שלום"}])
        self.assertFalse(self.server.asked["stream"])
        kind, title, data = self.events[0]
        self.assertEqual(kind, "chat.answered")
        self.assertNotIn("שלום מהמודל", json.dumps([title, data], ensure_ascii=False))
        self.assertEqual(set(data), {"model", "seconds", "chars"})

    def test_the_flow_is_told_after_the_answer_is_printed(self):
        self.run_cli("ask", "שלום", "--json")
        self.assertIn("שלום מהמודל", self.printed_before[0])

    def test_with_no_model_named_the_offices_own_model_is_asked(self):
        self.run_cli("ask", "hi", "--json")
        self.assertEqual(self.server.asked["model"], "deepseek-r1:1.5b")     # not the arena row listed first

    def test_ask_takes_the_model_named(self):
        self.run_cli("ask", "hi", "--model", "qwen3.5:2b", "--json")
        self.assertEqual(self.server.asked["model"], "qwen3.5:2b")

    def test_ask_with_no_model_is_refused_before_anything_is_sent(self):
        self.server.asked = None
        code, out, _ = self.run_cli("ask", "hi", "--json", mode="no_models")
        self.assertEqual((code, json.loads(out)["state"], self.server.asked), (1, "no_models", None))
        self.assertEqual((self.events[0][0], self.events[0][2]["why"]), ("chat.failed", "no_models"))

    def test_a_question_that_dies_at_the_sign_in_is_in_the_flow_too(self):
        code, out, _ = self.run_cli("ask", "hi", "--json", mode="no_header")
        self.assertEqual((code, json.loads(out)["state"]), (1, "signin_refused"))
        self.assertEqual((self.events[0][0], self.events[0][2]["why"]), ("chat.failed", "signin_refused"))

    def test_a_model_that_refuses_is_a_failure_with_the_engines_sentence(self):
        code, out, _ = self.run_cli("ask", "hi", "--json", mode="model_refuses")
        d = json.loads(out)
        self.assertEqual((code, d["state"], d["http"], d["detail"]), (1, "refused", 400, "Model not found"))
        self.assertEqual(self.events[0][0], "chat.failed")

    def test_an_answer_that_is_not_text_is_a_failure_not_a_traceback(self):
        code, out, _ = self.run_cli("ask", "hi", "--json", mode="null_content")
        self.assertEqual((code, json.loads(out)["state"]), (1, "refused"))

    def test_an_error_with_no_detail_still_says_what_the_engine_said(self):
        code, out, _ = self.run_cli("ask", "hi", "--json", mode="error_body")
        d = json.loads(out)
        self.assertEqual((d["state"], d["http"]), ("refused", 502))
        self.assertIn("upstream closed", d["detail"])

    def test_a_question_that_ran_out_of_time_is_a_timeout_not_down(self):
        keep = self.cli.call

        def slow(method, path, *a, **k):
            return (0, "timeout") if path == "/api/chat/completions" else keep(method, path, *a, **k)
        self.cli.call = slow
        try:
            code, out, _ = self.run_cli("ask", "hi", "--json")
        finally:
            self.cli.call = keep
        self.assertEqual((code, json.loads(out)["state"]), (1, "timeout"))

    def test_the_real_emitter_never_raises_where_the_publisher_is_absent(self):
        self.assertIsNone(self.real_emit("chat.answered", "x", {"model": "m"}))

    def test_without_json_a_person_reads_the_answer_alone(self):
        code, out, _ = self.run_cli("ask", "שלום")
        self.assertEqual((code, out), (0, "שלום מהמודל"))

    def test_usage_is_exit_2_and_an_unknown_flag_is_refused_by_name(self):
        self.assertEqual(self.run_cli("bogus")[0], 2)
        self.assertEqual(self.run_cli("ask")[0], 2)
        code, _, err = self.run_cli("ask", "hi", "--loud")
        self.assertEqual(code, 2)
        self.assertIn("--loud", err)


class Channels(unittest.TestCase):
    def test_every_declared_op_has_its_verb_and_every_hook_its_help_line(self):
        hooks = HERE / "hooks"
        for op in MANIFEST["ops"]:
            self.assertTrue((hooks / op["verb"]).is_file(), "op %s has no hooks/%s" % (op["id"], op["verb"]))
        for hook in hooks.iterdir():
            lines = hook.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines[1].startswith("#: " + hook.name + " — "), "%s: no #: help line" % hook.name)

    def test_the_capability_serves_every_op_it_requires(self):
        declared = {op["id"] for op in MANIFEST["ops"]}
        self.assertEqual(set(MANIFEST["capabilities"][0]["required_ops"]), declared)

    def test_the_flow_verb_reads_the_apps_own_stream(self):
        self.assertIn("platform-base/redis/hooks/flow\" ai-openwebui", (HERE / "hooks" / "flow").read_text())

    def test_an_office_that_does_not_run_it_still_answers_json_on_stdout(self):
        script = ('cn() { :; }; read_env_value() { echo no-such-office; }; REPO_ROOT="$1"; '
                  '. "$1/apps/ai-openwebui/where.sh"; owui_cli status --json')
        run = subprocess.run(["bash", "-c", script, "bash", str(REPO)], capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 1)
        d = json.loads(run.stdout)
        self.assertEqual((d["ok"], d["state"]), (False, "not_running"))
        self.assertIn("does not run on this office", run.stderr)

    def test_env_is_written_by_the_platforms_one_writer(self):
        prepare = (HERE / "hooks" / "prepare").read_text(encoding="utf-8")
        self.assertIn("env_set AI_OPENWEBUI_OLLAMA_URL", prepare)
        self.assertNotRegex(prepare, r"open\([^)]*[\"']w[\"']", "the hook writes .env itself")


if __name__ == "__main__":
    unittest.main()
