import importlib.util
import json
import threading
import unittest
from pathlib import Path
from unittest.mock import patch


PATH = Path(__file__).with_name("task-runner.py")
SPEC = importlib.util.spec_from_file_location("browser42_task_runner", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class TaskRunnerTests(unittest.TestCase):
    def setUp(self):
        MODULE.STATE = MODULE.RunnerState(MODULE.MAX_CONCURRENT)

    def test_an_answer_to_a_caller_that_hung_up_is_dropped_without_a_traceback(self):
        class Gone:
            def write(self, _):
                raise BrokenPipeError(32, "Broken pipe")

            def flush(self):
                raise BrokenPipeError(32, "Broken pipe")

        h = MODULE.Handler.__new__(MODULE.Handler)
        h.request_version, h.command, h.path = "HTTP/1.1", "GET", "/v1/handoffs"
        h.close_connection, h._headers_buffer, h.wfile = False, [], Gone()
        h.log_request = lambda *a: None
        h.respond(200, {"ok": True, "handoffs": []})        # nothing raised: the caller is gone, nothing to say

    def test_accepts_declared_task_commands(self):
        self.assertEqual(
            MODULE.validate_arguments(["start", "task-1", "https://example.com", "3"]),
            ["start", "task-1", "https://example.com", "3"],
        )
        self.assertEqual(MODULE.validate_arguments(["inspect", "task-1"]), ["inspect", "task-1"])
        self.assertEqual(MODULE.validate_arguments(["goal", "task-1", "https://example.com", "ai"]),
                         ["goal", "task-1", "https://example.com", "ai"])

    def test_rejects_shell_like_or_malformed_requests(self):
        for arguments in ([], ["shell", "whoami"], ["start", "task-1"], ["status", ""], "status task-1", ["goal", "only-slug"]):
            with self.assertRaises(ValueError):
                MODULE.validate_arguments(arguments)

    def test_tab_takes_a_verb_and_up_to_three_arguments(self):
        # DGO-1251: `tab list` … `tab type <id> <text> <selector>`; the verb's own arity is group-manager's
        self.assertEqual(MODULE.validate_arguments(["tab", "list"]), ["tab", "list"])
        self.assertEqual(len(MODULE.validate_arguments(["tab", "type", "C2C2C2C2", "hi", "textarea"])), 5)
        for arguments in (["tab"], ["tab", "type", "C2C2C2C2", "hi", "textarea", "more"]):
            with self.assertRaises(ValueError):
                MODULE.validate_arguments(arguments)

    def test_rejects_unknown_command(self):
        with self.assertRaises(ValueError):
            MODULE.validate_arguments(["rm", "-rf", "/"])

    def test_rebuilds_response_includes_request_id(self):
        status, payload = MODULE.build_response({"argv": ["status", "test"]})
        self.assertEqual(status, 200)
        self.assertIn("requestId", payload)
        self.assertEqual(len(payload["requestId"]), 32)

    def test_returns_passed_request_id(self):
        status, payload = MODULE.build_response({"argv": ["status", "test"], "requestId": "wave1-ai"})
        self.assertEqual(status, 200)
        self.assertEqual(payload["requestId"], "wave1-ai")

    def test_rejects_invalid_json_argv(self):
        status, payload = MODULE.build_response({"argv": []})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])

    def test_rejects_unknown_command_in_response(self):
        status, payload = MODULE.build_response({"argv": ["destroy", "x"]})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])

    def test_slot_queue_acquire_and_release(self):
        MODULE.STATE = MODULE.RunnerState(max_concurrent=1)
        acquired, depth = MODULE.STATE.acquire("r1", 0)
        self.assertTrue(acquired)
        self.assertEqual(MODULE.STATE.snapshot()["active"], 1)
        # Second acquire with zero wait fails immediately but reports cleanly.
        acquired, _ = MODULE.STATE.acquire("r2", 0)
        self.assertFalse(acquired)
        MODULE.STATE.release("r1")
        self.assertEqual(MODULE.STATE.snapshot()["active"], 0)

    def test_work_command_queues_until_slot_frees(self):
        MODULE.STATE = MODULE.RunnerState(max_concurrent=1)
        self.assertTrue(MODULE.STATE.acquire("hold", 0)[0])

        def free_later():
            import time
            time.sleep(0.2)
            MODULE.STATE.release("hold")

        thread = threading.Thread(target=free_later, daemon=True)
        thread.start()
        # The work command waits for the slot instead of failing instantly.
        status, payload = MODULE.build_response({"argv": ["inspect", "x"], "requestId": "q1"})
        thread.join(timeout=5)
        self.assertEqual(status, 200)  # protocol-error payload is fine; the slot queue worked
        self.assertEqual(payload["requestId"], "q1")
        self.assertEqual(MODULE.STATE.snapshot()["active"], 0)

    def test_work_command_busy_when_queue_wait_exhausted(self):
        MODULE.STATE = MODULE.RunnerState(max_concurrent=1)
        self.assertTrue(MODULE.STATE.acquire("hold", 0)[0])
        with patch.object(MODULE, "QUEUE_WAIT_SECONDS", 0.05):
            status, payload = MODULE.build_response({"argv": ["inspect", "x"], "requestId": "q2"})
        self.assertEqual(status, 429)
        self.assertEqual(payload["error"]["code"], "runner_busy")
        MODULE.STATE.release("hold")

    def test_read_commands_bypass_slots_entirely(self):
        MODULE.STATE = MODULE.RunnerState(max_concurrent=1)
        self.assertTrue(MODULE.STATE.acquire("hold", 0)[0])
        # Monitoring reads must never contend with owning agents.
        status, payload = MODULE.build_response({"argv": ["status", "x"], "requestId": "mon1"})
        self.assertEqual(status, 200)
        self.assertEqual(MODULE.STATE.snapshot()["active"], 1)  # only "hold"
        MODULE.STATE.release("hold")

    def test_client_gone_only_once_the_peer_closed_and_never_eats_a_byte(self):
        import socket
        mine, theirs = socket.socketpair()
        try:
            self.assertFalse(MODULE.client_gone(mine))
            theirs.sendall(b"x")
            self.assertFalse(MODULE.client_gone(mine))
            self.assertEqual(mine.recv(1), b"x")          # peeked, not consumed
            theirs.close()
            self.assertTrue(MODULE.client_gone(mine))
        finally:
            mine.close()

    def test_a_task_whose_client_hung_up_is_killed_with_its_tree(self):
        import os
        import sys
        import tempfile
        import time
        pidfile = os.path.join(tempfile.mkdtemp(), "grandchild")
        # a task that leaves a grandchild behind, as Playwright does
        stand_in = [sys.executable, "-c",
                    "import subprocess,sys,time; p=subprocess.Popen(['sleep','60']); "
                    f"open({pidfile!r},'w').write(str(p.pid)); time.sleep(60)"]
        # the client «leaves» only once the grandchild exists, so a slow machine cannot kill the task before it spawns
        with patch.object(MODULE, "TASK_COMMAND", stand_in), patch.object(MODULE, "GONE_POLL_SECONDS", 0.2):
            t0 = time.monotonic()
            status, payload = MODULE.build_response({"argv": ["inspect", "x"], "requestId": "gone1"},
                                                    lambda: os.path.exists(pidfile))
        self.assertLess(time.monotonic() - t0, 30)
        self.assertEqual(status, 499)
        self.assertEqual(payload["error"]["code"], "client_gone")
        with open(pidfile) as fh:
            grandchild = int(fh.read())

        def alive(pid):                                   # a zombie nobody reaped yet is dead too
            try:
                with open(f"/proc/{pid}/stat") as fh:
                    return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
            except OSError:
                return False
        for _ in range(50):
            if not alive(grandchild):
                break
            time.sleep(0.1)
        self.assertFalse(alive(grandchild), "the grandchild died with the task")
        self.assertEqual(MODULE.STATE.snapshot()["active"], 0)   # its slot given back

    def test_a_client_gone_while_queued_never_starts_its_task(self):
        with patch.object(MODULE, "run_task") as ran:
            status, payload = MODULE.build_response({"argv": ["act", "x", "y"], "requestId": "q-gone"}, lambda: True)
        ran.assert_not_called()
        self.assertEqual((status, payload["error"]["code"]), (499, "client_gone"))
        self.assertEqual(MODULE.STATE.snapshot()["active"], 0)

    def test_a_client_that_stays_gets_its_answer(self):
        import sys
        stand_in = [sys.executable, "-c", "import json,time; time.sleep(0.5); print(json.dumps({'ok': True}))"]
        with patch.object(MODULE, "TASK_COMMAND", stand_in), patch.object(MODULE, "GONE_POLL_SECONDS", 0.1):
            status, payload = MODULE.build_response({"argv": ["inspect", "x"], "requestId": "stay1"}, lambda: False)
        self.assertEqual((status, payload["ok"]), (200, True))

    def test_health_returns_state(self):
        health = MODULE.build_health()
        self.assertTrue(health["ok"])
        self.assertEqual(health["service"], "browser42-task-runner")
        self.assertIn("maxConcurrent", health)
        self.assertIn("active", health)
        self.assertIn("queueWaitSeconds", health)


class RunnerTokenTests(unittest.TestCase):
    """DGO-1152: /v1/task needs the runner's own token; warn serves and logs, refuse answers 401."""

    def setUp(self):
        import tempfile
        from http.server import ThreadingHTTPServer
        self.dir = tempfile.mkdtemp()
        self.path = str(Path(self.dir) / "task-runner" / "api-token")
        self.token = MODULE.load_or_mint_token(self.path)
        self.saved = (MODULE.TOKEN, MODULE.TASK_AUTH)
        MODULE.TOKEN = self.token
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), MODULE.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        import shutil
        self.server.shutdown()
        self.server.server_close()
        MODULE.TOKEN, MODULE.TASK_AUTH = self.saved
        shutil.rmtree(self.dir, ignore_errors=True)

    def post(self, headers=None):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        req = Request(self.url + "/v1/task", data=b'{"argv": ["status", "t"]}', method="POST",
                      headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urlopen(req, timeout=10) as r:
                return r.status
        except HTTPError as e:
            return e.code

    def test_the_token_is_minted_once_kept_and_private(self):
        import os
        import stat
        self.assertGreaterEqual(len(self.token), 32)
        self.assertEqual(MODULE.load_or_mint_token(self.path), self.token)
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_refuse_stage_answers_401_without_the_token_or_with_a_wrong_one(self):
        MODULE.TASK_AUTH = "refuse"
        with patch.object(MODULE, "build_response", return_value=(200, {"ok": True})) as served:
            self.assertEqual(self.post(), 401)
            self.assertEqual(self.post({"Authorization": "Bearer " + "x" * 43}), 401)
            self.assertEqual(self.post({"Authorization": self.token}), 401)      # no Bearer
            served.assert_not_called()

    def test_refuse_stage_serves_the_token(self):
        MODULE.TASK_AUTH = "refuse"
        with patch.object(MODULE, "build_response", return_value=(200, {"ok": True})) as served:
            self.assertEqual(self.post({"Authorization": f"Bearer {self.token}"}), 200)
            served.assert_called_once()

    def test_refuse_stage_with_no_token_file_refuses_everyone(self):
        MODULE.TASK_AUTH, MODULE.TOKEN = "refuse", ""
        with patch.object(MODULE, "build_response", return_value=(200, {"ok": True})):
            self.assertEqual(self.post({"Authorization": "Bearer "}), 401)

    def test_warn_stage_serves_a_caller_without_the_token(self):
        MODULE.TASK_AUTH = "warn"
        with patch.object(MODULE, "build_response", return_value=(200, {"ok": True})) as served:
            self.assertEqual(self.post(), 200)
            served.assert_called_once()

    def test_healthz_stays_open(self):
        from urllib.request import urlopen
        MODULE.TASK_AUTH = "refuse"
        with urlopen(self.url + "/healthz", timeout=10) as r:
            self.assertEqual(r.status, 200)

    def test_the_handoffs_are_open_and_say_who_waits_never_where(self):
        """DGO-1336: a console that shows this browser asks which app waits for a person in it."""
        import sys
        from urllib.request import urlopen
        sys.path.insert(0, str(PATH.parent))
        import handoff                                    # the runner imports it the same way (mounted beside it)
        MODULE.TASK_AUTH = "refuse"
        with patch.object(handoff, "DATA", Path(self.dir)):
            handoff.write_record("claude-signin", "needed", app="bina-claude", sentence="בחרו חשבון")
            (Path(self.dir) / "handoffs" / "claude-signin.json").write_text(json.dumps({
                **json.loads((Path(self.dir) / "handoffs" / "claude-signin.json").read_text(encoding="utf-8")),
                "url": "https://claude.com/x?hop_nonce=leak"}), encoding="utf-8")
            with urlopen(self.url + "/v1/handoffs", timeout=10) as r:
                answer = json.loads(r.read())
                self.assertEqual(r.status, 200)
        self.assertEqual([(h["slug"], h["for"], h["state"]) for h in answer["handoffs"]],
                         [("claude-signin", "bina-claude", "needed")])
        self.assertNotIn("leak", json.dumps(answer))


if __name__ == "__main__":
    unittest.main()