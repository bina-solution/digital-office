import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch


PATH = Path(__file__).with_name("group-manager.py")
if "websockets.sync.client" not in sys.modules:
    websockets = types.ModuleType("websockets")
    sync = types.ModuleType("websockets.sync")
    client = types.ModuleType("websockets.sync.client")
    client.connect = None
    sys.modules.setdefault("websockets", websockets)
    sys.modules.setdefault("websockets.sync", sync)
    sys.modules.setdefault("websockets.sync.client", client)
SPEC = importlib.util.spec_from_file_location("browser42_group_manager", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class FakeSocket:
    def __init__(self, result):
        self.result = result
        self.sent = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def send(self, message):
        self.sent = message

    def recv(self, timeout):
        return self.result


class GroupManagerTests(unittest.TestCase):
    def test_broker_command_returns_success(self):
        socket = FakeSocket('{"ok": true, "tabId": 42}')
        with patch.object(MODULE, "websocket_connect", return_value=socket):
            result = MODULE.broker_command({"action": "allocate"})
        self.assertEqual(result["tabId"], 42)
        self.assertIn('"role": "client"', socket.sent)

    def test_broker_command_raises_explicit_error(self):
        socket = FakeSocket('{"ok": false, "error": "extension is not connected"}')
        with patch.object(MODULE, "websocket_connect", return_value=socket), patch.object(MODULE.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "extension is not connected"):
                MODULE.broker_command({"action": "allocate"})

    def test_open_rejects_missing_direct_url_before_allocation(self):
        with self.assertRaisesRegex(ValueError, "direct http"):
            MODULE.cmd_open("task", "about:blank")

    def test_open_rejects_implicit_slug(self):
        with self.assertRaisesRegex(ValueError, "explicit slug"):
            MODULE.cmd_open(None, "https://example.com")

    def test_handles_round_trip_without_site_specific_selector(self):
        original = {"kind": "role", "role": "button", "name": "Continue", "nth": 1}
        self.assertEqual(MODULE.parse_handle(MODULE.handle(original)), original)

    def test_container_handle_round_trip(self):
        original = {"kind": "tag", "tag": "article", "nth": 2}
        self.assertEqual(MODULE.parse_handle(MODULE.handle(original)), original)

    def test_task_slug_is_never_rewritten(self):
        self.assertEqual(MODULE.canonical_slug("task-20260803"), "task-20260803")
        with self.assertRaisesRegex(ValueError, "never rewritten"):
            MODULE.canonical_slug("Task 20260803")

    def test_task_error_has_stable_code(self):
        error = MODULE.BrowserTaskError("task_not_found", "missing")
        self.assertEqual(error.code, "task_not_found")
        self.assertEqual(str(error), "missing")

    def test_invalid_url_has_machine_readable_code(self):
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.direct_url("file:///tmp/nope")
        self.assertEqual(caught.exception.code, "invalid_url")

    def test_a_refused_lease_is_reported_as_itself(self):
        # The two `except` clauses named classes this file never imported, so a refusal — the
        # branch the docstring promises is "reported AS ITSELF" — surfaced as a NameError.
        refusal = urllib.error.HTTPError("http://connections/api/broker/lease", 403, "Forbidden", {},
                                         io.BytesIO(b'{"error": "not declared"}'))
        with patch.object(MODULE, "_self_container_id", return_value=""), \
             patch.object(MODULE, "urlopen", side_effect=refusal):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.lease_connection("some-site")
        self.assertEqual(caught.exception.code, "credential_refused")
        self.assertIn("403", str(caught.exception))
        self.assertIn("not declared", str(caught.exception))

    def test_an_unreachable_credential_plane_is_reported_as_itself(self):
        with patch.object(MODULE, "_self_container_id", return_value=""), \
             patch.object(MODULE, "urlopen", side_effect=urllib.error.URLError("no route to host")):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.lease_connection("some-site")
        self.assertEqual(caught.exception.code, "credential_unreachable")
        self.assertIn("no route to host", str(caught.exception))

    def test_error_code_classifies_transient_cdp_failure(self):
        self.assertEqual(MODULE.error_code(RuntimeError("CDP connection returned 502")), "transient_cdp_failure")

    def test_retry_safe_retries_only_transient_failure(self):
        task = {"slug": "task", "state": "active"}
        calls = []

        def flaky():
            calls.append(True)
            if len(calls) == 1:
                raise RuntimeError("CDP 502")
            return "ok"

        with patch.object(MODULE.time, "sleep"), patch.object(MODULE, "journal"):
            self.assertEqual(MODULE.retry_safe(task, "inspect", flaky), "ok")
        self.assertEqual(len(calls), 2)

    def test_numeric_start_requirements_need_records_and_urls(self):
        self.assertEqual(MODULE.parse_start_requirements("5"), {
            "minimum_extractions": 1,
            "minimum_records": 5,
            "required_record_fields": ["text", "url"],
        })

    def test_invalid_start_requirements_have_stable_error(self):
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.parse_start_requirements("{broken")
        self.assertEqual(caught.exception.code, "invalid_requirements")

    def test_task_start_response_has_top_level_identity(self):
        source = Path(MODULE.__file__).read_text(encoding="utf-8")
        self.assertIn('"ownership_generation": task["ownership_generation"]', source)

    def test_terminal_task_cannot_transition_again(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            task = {"slug": "task", "state": "accepted", "created_at": 1, "updated_at": 1, "heartbeat_at": 1}
            MODULE.write_task(task)
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.transition(task, "active", "acted")
            self.assertEqual(caught.exception.code, "terminal_task")

    def test_stalled_task_cannot_be_resurrected_by_stale_snapshot(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            stale = {
                "slug": "task",
                "state": "active",
                "stage": "inspecting",
                "updated_at": 1,
                "heartbeat_at": 1,
                "revision": 0,
                "evidence": {"screenshots": [], "extractions": []},
            }
            current = {**stale, "state": "stalled", "revision": 1}
            MODULE.write_task(current)
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.transition(stale, "active", "inspected", stage="inspecting")
            self.assertEqual(caught.exception.code, "terminal_task")
            self.assertEqual(MODULE.read_task("task")["state"], "stalled")

    def _verify_with_extension(self, extension_session):
        """Runs task_verify against a fake extension status and returns the checks map."""
        from types import SimpleNamespace

        screenshot = b"evidence"
        task = {
            "slug": "task",
            "state": "active",
            "stage": "verifying",
            "created_at": 1,
            "updated_at": 1,
            "heartbeat_at": 1,
            "native_group": {"id": 7, "color": "blue", "label": "task"},
            "ownership_generation": "gen-1",
            "tab_id": 1,
            "evidence": {
                "screenshots": [{"path": "tasks/task/screenshots/final.png", "sha256": MODULE.hashlib.sha256(screenshot).hexdigest()}],
                "extractions": [[{"text": "Story", "url": "https://example.com/1"}]],
            },
            "requirements": {"minimum_extractions": 1, "minimum_records": 1, "required_record_fields": ["text", "url"]},
        }
        page = SimpleNamespace(url="https://example.com/", startswith=lambda prefix: True)
        browser = SimpleNamespace()
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(MODULE, "TASKS", Path(directory)), \
                patch.object(MODULE, "task_connection", return_value=(None, browser, page)), \
                patch.object(MODULE, "broker_command", return_value={"ok": True, "session": extension_session}):
            evidence = Path(directory) / "task" / "screenshots" / "final.png"
            evidence.parent.mkdir(parents=True)
            evidence.write_bytes(screenshot)
            MODULE.write_task(task)
            return MODULE.task_verify("task")

    def test_verify_detects_extension_ownership_drift(self):
        result = self._verify_with_extension(None)
        self.assertFalse(result["checks"]["extension_ownership"])
        self.assertFalse(result["ok"])
        self.assertEqual(result["state"], "rejected")

    def test_verify_passes_when_extension_ownership_matches(self):
        result = self._verify_with_extension({
            "tabId": 1,
            "groupId": 7,
            "generation": "gen-1",
            "ownedTabIds": [1],
        })
        self.assertTrue(result["checks"]["extension_ownership"])
        self.assertTrue(result["ok"])
        self.assertEqual(result["state"], "accepted")

    def test_tab_census_warns_above_threshold(self):
        with patch.object(MODULE, "broker_command_fast", return_value={"ok": True, "sessions": [
            {"slug": "a", "openTabs": 3},
            {"slug": "b", "openTabs": 2},
        ]}):
            census = MODULE.tab_census()
        self.assertEqual(census["openTabs"], 5)
        self.assertIn("warning", census)
        self.assertIn("browser tabs are open", census["warning"])

    def test_tab_census_silent_below_threshold(self):
        with patch.object(MODULE, "broker_command_fast", return_value={"ok": True, "sessions": [
            {"slug": "a", "openTabs": 1},
        ]}):
            census = MODULE.tab_census()
        self.assertEqual(census["openTabs"], 1)
        self.assertNotIn("warning", census)

    def test_tab_census_survives_broker_failure(self):
        with patch.object(MODULE, "broker_command_fast", side_effect=RuntimeError("down")):
            census = MODULE.tab_census()
        self.assertEqual(census["openTabs"], 0)
        self.assertNotIn("warning", census)

    # -- a wedged extension is a refusal at once, not a 300 s hold of the runner's slot (2026-12-03) --
    def test_start_refuses_by_name_when_the_extension_does_not_answer(self):
        with patch.object(MODULE, "broker_command_fast", side_effect=TimeoutError("timed out")), \
             patch.object(MODULE, "broker_command", side_effect=AssertionError("allocate must not be sent")):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.require_extension()
        self.assertEqual(caught.exception.code, "extension_unresponsive")
        self.assertIn("nothing was opened", str(caught.exception))

    def test_start_refuses_before_any_allocation_when_the_extension_does_not_answer(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(MODULE, "TASKS", Path(folder), create=True), \
             patch.object(MODULE, "broker_command_fast", side_effect=TimeoutError("timed out")), \
             patch.object(MODULE, "broker_command", side_effect=AssertionError("allocate must not be sent")):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.task_start("probe-no-extension", "https://example.com/", {})
        self.assertEqual(caught.exception.code, "extension_unresponsive")

    def test_start_goes_on_when_the_extension_answers(self):
        with patch.object(MODULE, "broker_command_fast", return_value={"ok": True, "sessions": []}):
            self.assertIsNone(MODULE.require_extension())

    def test_start_goes_on_when_the_extension_is_not_connected_so_a_sleeping_browser_still_wakes(self):
        # not connected = the browser may be asleep: the start's own CDP read wakes it (page_targets), as before
        reply = {"ok": False, "error": {"code": "extension_unavailable", "message": "extension is not connected"}}
        with patch.object(MODULE, "broker_command_fast", return_value=reply):
            self.assertIsNone(MODULE.require_extension())

    def test_only_silence_is_refused_any_other_answer_or_failure_goes_on_as_before(self):
        # a refusal of another kind, a string error from the worker, a refused or closed socket: the start's own
        # broker call retries and names them (broker_command's 20 attempts) — the probe must not turn them into new refusals
        for outcome in ({"ok": False, "error": {"code": "protocol_mismatch", "message": "unsupported"}},
                        {"ok": False, "error": "tabs.group timed out"},
                        ConnectionRefusedError("broker restarting"), OSError("closed")):
            kwargs = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
            with patch.object(MODULE, "broker_command_fast", **kwargs):
                self.assertIsNone(MODULE.require_extension(), msg=repr(outcome))

    def test_the_probe_is_one_short_list(self):
        with patch.object(MODULE, "broker_command_fast", return_value={"ok": True, "sessions": []}) as probe:
            MODULE.require_extension()
        probe.assert_called_once_with({"action": "list"}, timeout=MODULE.EXTENSION_PROBE_S)
        self.assertLess(MODULE.EXTENSION_PROBE_S, 60)

    # -- an open ENDS at its deadline even when its main thread is blocked where SIGALRM cannot reach --
    def test_hard_deadline_ends_a_process_blocked_in_a_call_that_never_returns(self):
        code = (
            "import importlib.util, sys, time, types\n"
            "try:\n"
            "    import websockets.sync.client\n"
            "except ImportError:\n"
            "    for name in ('websockets', 'websockets.sync', 'websockets.sync.client'):\n"
            "        sys.modules.setdefault(name, types.ModuleType(name))\n"
            "    sys.modules['websockets.sync.client'].connect = None\n"
            f"spec = importlib.util.spec_from_file_location('gm', {str(PATH)!r})\n"
            "gm = importlib.util.module_from_spec(spec); spec.loader.exec_module(gm)\n"
            "gm.arm_hard_deadline(1, 'episode-x')\n"
            "time.sleep(60)\n"                       # the main thread never comes back to Python in time
        )
        started = time.monotonic()
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(done.returncode, 2)
        payload = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual(payload["error"]["code"], "open_deadline")
        self.assertEqual(payload["episode"], "episode-x")
        self.assertFalse(payload["ok"])

    def test_done_attaches_census_and_pushes_span_when_cli_set(self):
        MODULE._CLI = {"started_at": 1, "argv": ["start", "task-1"], "command": "start", "slug": "task-1"}
        pushed = []

        def fake_span_push(payload):
            pushed.append(payload)

        with patch.object(MODULE, "span_push", side_effect=fake_span_push), \
                patch.object(MODULE, "tab_census", return_value={"sessions": 1, "openTabs": 1, "slugs": ["task-1"]}), \
                patch.object(MODULE, "emit") as fake_emit:
            MODULE.done({"ok": True, "slug": "task-1"}, 0)
        payload, code = fake_emit.call_args.args
        self.assertEqual(code, 0)
        self.assertEqual(payload["tabs"]["openTabs"], 1)
        self.assertNotIn("warning", payload)
        self.assertEqual(len(pushed), 1)
        self.assertEqual(pushed[0]["meta"]["command"], "start")
        self.assertTrue(pushed[0]["status"], "ok")
        MODULE._CLI = {}

    def test_done_attaches_warning_when_census_says_so(self):
        MODULE._CLI = {"started_at": 1, "argv": ["status", "task-1"], "command": "status", "slug": "task-1"}
        with patch.object(MODULE, "span_push"), \
                patch.object(MODULE, "tab_census", return_value={"sessions": 2, "openTabs": 9, "warning": "⚠️ 9 browser tabs are open"}), \
                patch.object(MODULE, "emit") as fake_emit:
            MODULE.done({"ok": True, "slug": "task-1"}, 0)
        payload, _ = fake_emit.call_args.args
        self.assertEqual(payload["tabs"]["openTabs"], 9)
        self.assertEqual(payload["warning"], "⚠️ 9 browser tabs are open")
        MODULE._CLI = {}

    def test_resolve_slug_explicit_name_wins(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(MODULE, "GROUPS", Path(directory)), \
                patch.object(MODULE, "CURRENT", Path(directory) / ".current"), \
                patch.dict(MODULE.os.environ, {"BROWSER42_SESSION": "env-session", "PATH": MODULE.os.environ.get("PATH", "")}):
            slug, source = MODULE.resolve_slug("my-task", return_source=True)
            self.assertEqual((slug, source), ("my-task", "name"))

    def test_resolve_slug_env_is_stable_and_beats_current(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(MODULE, "GROUPS", Path(directory)), \
                patch.object(MODULE, "CURRENT", Path(directory) / ".current"), \
                patch.dict(MODULE.os.environ, {"BROWSER42_SESSION": "wave1-ai", "PATH": MODULE.os.environ.get("PATH", "")}):
            first, source = MODULE.resolve_slug(return_source=True)
            second = MODULE.resolve_slug()
            self.assertEqual((first, source, second), ("wave1-ai", "env", "wave1-ai"))

    def test_resolve_slug_reuses_fresh_current(self):
        with tempfile.TemporaryDirectory() as directory:
            current = Path(directory) / ".current"
            current.write_text("my-session")
            with patch.object(MODULE, "GROUPS", Path(directory)), \
                    patch.object(MODULE, "CURRENT", current), \
                    patch.dict(MODULE.os.environ, {"PATH": MODULE.os.environ.get("PATH", "")}):
                current.touch()
                slug, source = MODULE.resolve_slug(return_source=True)
                self.assertEqual((slug, source), ("my-session", "current"))

    def test_resolve_slug_mints_when_current_stale(self):
        with tempfile.TemporaryDirectory() as directory:
            current = Path(directory) / ".current"
            current.write_text("stale-session")
            old = time.time() - MODULE.SESSION_TTL_SECONDS - 10
            os.utime(current, (old, old))
            with patch.object(MODULE, "GROUPS", Path(directory)), \
                    patch.object(MODULE, "CURRENT", current), \
                    patch.dict(MODULE.os.environ, {"PATH": MODULE.os.environ.get("PATH", "")}):
                slug, source = MODULE.resolve_slug(return_source=True)
                self.assertEqual(source, "minted")
                self.assertTrue(slug.startswith("auto-"))
                self.assertNotEqual(slug, "stale-session")

    def test_session_fresh_clears_group_but_keeps_slug(self):
        with tempfile.TemporaryDirectory() as directory:
            current = Path(directory) / ".current"
            current.write_text("my-session")
            printed = []
            with patch.object(MODULE, "GROUPS", Path(directory)), \
                    patch.object(MODULE, "CURRENT", current), \
                    patch.object(MODULE, "touch"), \
                    patch.object(MODULE, "clear_group") as fake_clear, \
                    patch("builtins.print", side_effect=lambda *a, **k: printed.append(a[0])), \
                    patch.dict(MODULE.os.environ, {"PATH": MODULE.os.environ.get("PATH", "")}):
                MODULE.cmd_session("--fresh")
            slug = printed[0]
            fake_clear.assert_called_once_with("my-session")
            # Session identity NEVER changes within a session — --fresh clears the group,
            # not the slug.
            self.assertEqual(slug, "my-session")


class Emitted(Exception):
    """emit() ends the process with os._exit; the tests stop it here and look at what it printed."""


class HandoffOpenTests(unittest.TestCase):
    """`dgo b42 open <app> <url>` (DGO-1336): recorded, awake, the slug's tabs closed, one tab — one at a time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.patches = [patch.object(MODULE, "DATA", root), patch.object(MODULE, "GROUPS", root / "groups"),
                        patch.object(MODULE.handoff, "current_episode", return_value="e1")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def test_a_manifest_keeps_the_bare_address(self):
        self.assertEqual(MODULE.bare("https://claude.com/cai/login/app-google-auth?open_in_browser=1&hop_nonce=x"),
                         "https://claude.com/cai/login/app-google-auth")
        self.assertEqual(MODULE.bare("not an address"), "")

    def test_usage_is_refused_before_the_browser_is_touched(self):
        with patch.object(MODULE.handoff, "wake", side_effect=AssertionError("woken for a usage error")):
            for argv in ([], ["bina-claude"], ["Bina Claude", "https://claude.com/x"], ["bina-claude", "claude://x"],
                         ["bina-claude", "https://claude.com/x", "--bogus"],
                         ["bina-claude", "https://claude.com/x", "--slug", "Bad Slug"]):
                with self.assertRaises((MODULE.BrowserTaskError, ValueError), msg=str(argv)):
                    MODULE.cmd_handoff_open(argv)

    def test_the_order_is_recorded_awake_closed_opened_one_tab(self):
        steps = []
        stale_page = types.SimpleNamespace(close=lambda: steps.append("closed a restored tab"))
        pages = {"before": [stale_page], "after": [object()]}
        printed = []

        def tabs(_browser, slug):
            return pages["before"] if "opened" not in steps else pages["after"]

        def opened(slug, url):
            steps.append("opened")
            self.assertEqual((slug, url), ("claude-signin", "https://claude.com/cai/login/app-google-auth?hop_nonce=n"))
            return {"tag": "b42g:claude-signin", "tabs": 1, "tab_id": 5, "group_id": 6, "color": "cyan"}

        def record(slug, state, app=None, sentence=None, episode=None):
            steps.append(f"recorded {state}")
            return {"slug": slug, "for": app, "state": state, "sentence": sentence, "id": episode or "e1"}

        def emitted(payload, code=0):
            printed.append(payload)
            raise Emitted()

        with patch.object(MODULE.handoff, "wake", side_effect=lambda: steps.append("awake") or True), \
                patch.object(MODULE, "clear_group", side_effect=lambda slug: steps.append(f"cleared {slug}")), \
                patch.object(MODULE, "connect", return_value=(None, None)), \
                patch.object(MODULE, "reconnect", return_value=(None, None)), \
                patch.object(MODULE, "group_tabs", side_effect=tabs), \
                patch.object(MODULE, "open_group", side_effect=opened), \
                patch.object(MODULE.handoff, "write_record", side_effect=record), \
                patch.object(MODULE, "emit", side_effect=emitted):
            with self.assertRaises(Emitted):
                MODULE.cmd_handoff_open(["bina-claude", "https://claude.com/cai/login/app-google-auth?hop_nonce=n",
                                         "--slug", "claude-signin", "--sentence", "בחרו חשבון"])
        # the person is brought to the browser at once — a cold browser takes up to 69 s to wake
        self.assertEqual(steps, ["recorded needed", "awake", "cleared claude-signin", "closed a restored tab", "opened"])
        answer = printed[0]
        self.assertEqual((answer["ok"], answer["slug"], answer["for"], answer["handoff"]["sentence"]),
                         (True, "claude-signin", "bina-claude", "בחרו חשבון"))
        self.assertNotIn("hop_nonce", json.dumps(answer), "the address is never printed")

    def test_the_open_arms_a_hard_deadline_past_its_alarm_and_cancels_it_when_it_ends(self):
        # SIGALRM alone cannot end an open blocked in a Playwright call (2026-12-03: 2 h 28 min past its 270 s)
        events = []

        class Timer:
            def cancel(self):
                events.append("cancelled")

        def armed(seconds, episode):
            events.append(("armed", seconds, episode))
            return Timer()

        def emitted(payload, code=0):
            events.append(("emitted", payload["ok"]))
            raise Emitted()

        def record(slug, state, app=None, sentence=None, episode=None):
            return {"slug": slug, "for": app, "state": state, "sentence": sentence, "id": "e1"}

        pages = iter([[], [object()]])
        with patch.object(MODULE.handoff, "wake", return_value=True), \
                patch.object(MODULE, "clear_group"), patch.object(MODULE, "connect", return_value=(None, None)), \
                patch.object(MODULE, "reconnect", return_value=(None, None)), \
                patch.object(MODULE, "group_tabs", side_effect=lambda *_: next(pages)), \
                patch.object(MODULE, "open_group", return_value={"tab_id": 5, "group_id": 6}), \
                patch.object(MODULE.handoff, "write_record", side_effect=record), \
                patch.object(MODULE, "arm_hard_deadline", side_effect=armed), \
                patch.object(MODULE, "emit", side_effect=emitted):
            with self.assertRaises(Emitted):
                MODULE.cmd_handoff_open(["bina-claude", "https://claude.com/x", "--slug", "claude-signin"])
        self.assertEqual(events[0], ("armed", MODULE.HANDOFF_OPEN_S + MODULE.HANDOFF_HARD_GRACE_S, "e1"))
        self.assertEqual(events[1:], ["cancelled", ("emitted", True)], "cancelled BEFORE the answer is printed")

    def test_a_refused_open_cancels_its_hard_deadline_before_it_reports(self):
        events = []

        class Timer:
            def cancel(self):
                events.append("cancelled")

        def emitted(payload, code=0):
            events.append(("emitted", payload["ok"]))
            raise Emitted()

        with patch.object(MODULE.handoff, "wake", return_value=False), \
                patch.object(MODULE, "arm_hard_deadline", return_value=Timer()), \
                patch.object(MODULE, "done", side_effect=emitted):
            with self.assertRaises(Emitted):
                MODULE.cmd_handoff_open(["bina-claude", "https://claude.com/x", "--slug", "claude-signin"])
        self.assertEqual(events, ["cancelled", ("emitted", False)])

    def refused(self, argv, patches):
        """Run an open that is refused; return the JSON it ends with (done → emit, stopped here).
        `patches` maps (object, attribute) → patch.object's keywords."""
        said = []

        def emitted(payload, code=0):
            said.append((payload, code))
            raise Emitted()

        with patch.object(MODULE, "emit", side_effect=emitted), patch.object(MODULE, "tab_census", return_value={}):
            stack = [patch.object(*target, **kw) for target, kw in patches.items()]
            for p in stack:
                p.start()
            try:
                with self.assertRaises(Emitted):
                    MODULE.cmd_handoff_open(argv)
            finally:
                for p in stack:
                    p.stop()
        return said[0]

    def test_a_browser_that_does_not_wake_opens_nothing_and_says_so_with_its_episode(self):
        recorded = []
        payload, code = self.refused(["bina-claude", "https://claude.com/x"], {
            (MODULE.handoff, "wake"): {"return_value": False},
            (MODULE.handoff, "write_record"): {"side_effect": lambda *a, **k: recorded.append(a) or {"state": "needed", "id": "e1"}},
            (MODULE, "open_group"): {"side_effect": AssertionError("opened while asleep")}})
        self.assertEqual((code, payload["error"]["code"], payload["episode"]), (2, "browser_not_awake", "e1"))
        self.assertEqual(recorded[0][:2], ("bina-claude-signin", "needed"), "the record stays needed: its caller ends it")

    def test_two_tabs_after_the_open_are_not_a_hand_off(self):
        payload, code = self.refused(["bina-claude", "https://claude.com/x", "--slug", "claude-signin"], {
            (MODULE.handoff, "wake"): {"return_value": True}, (MODULE, "clear_group"): {},
            (MODULE, "connect"): {"return_value": (None, None)}, (MODULE, "reconnect"): {"return_value": (None, None)},
            (MODULE, "group_tabs"): {"side_effect": [[], [object(), object()]]},
            (MODULE, "open_group"): {"return_value": {"tab_id": 1, "group_id": 2}},
            (MODULE.handoff, "write_record"): {"return_value": {"state": "needed", "id": "e1"}}})
        self.assertEqual((code, payload["ok"], payload["error"]["code"]), (2, False, "not_one_tab"))

    def test_an_attempt_a_newer_press_superseded_leaves_the_tabs_alone(self):
        """Two presses during a cold wake: the older open must not decide which page is in front."""
        payload, _ = self.refused(["bina-claude", "https://claude.com/x", "--slug", "claude-signin"], {
            (MODULE.handoff, "write_record"): {"return_value": {"state": "needed", "id": "e1"}},
            (MODULE.handoff, "current_episode"): {"return_value": "e2"},
            (MODULE.handoff, "wake"): {"side_effect": AssertionError("a superseded attempt wakes nothing")},
            (MODULE, "open_group"): {"side_effect": AssertionError("a superseded attempt opens nothing")}})
        self.assertEqual((payload["error"]["code"], payload["episode"]), ("superseded", "e1"))
        self.assertTrue((Path(self.tmp.name) / "handoffs" / ".claude-signin.lock").exists(), "decided under the slug's lock")

    def test_a_close_by_episode_closes_only_while_that_episode_is_the_open_one(self):
        """A watcher that ended its sign-in closes its tab — never the tab of a press made a moment after."""
        cleared, said, printed = [], [], []

        def emitted(payload, code=0):
            said.append((payload, code))
            raise Emitted()

        def clearing():
            return patch.object(MODULE, "clear_group", side_effect=lambda slug: cleared.append(slug) or {"closed": 1})

        with clearing(), patch.object(MODULE, "emit", side_effect=emitted), \
                patch.object(MODULE.handoff, "current_episode", return_value="e2"):
            with self.assertRaises(Emitted):
                MODULE.cmd_close("claude-signin", ["--episode", "e1"])
        self.assertEqual((said[0][1], said[0][0]["error"]["code"], cleared), (3, "superseded", []))
        with clearing(), patch.object(MODULE.os, "_exit", side_effect=SystemExit), \
                patch("builtins.print", side_effect=lambda *a, **k: printed.append(" ".join(map(str, a)))):
            with self.assertRaises(SystemExit):
                MODULE.cmd_close("claude-signin", ["--episode", "e1"])
        self.assertEqual(cleared, ["claude-signin"])
        self.assertIn("(episode e1)", printed[0])
        for malformed in (["--episode"], ["--bogus", "e1"], ["--episode", "e1", "more"]):
            with patch.object(MODULE, "clear_group", side_effect=AssertionError("closed on a usage error")), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
                MODULE.cmd_close("claude-signin", malformed)
            self.assertEqual(stopped.exception.code, 2, malformed)


class FakeFrame:
    def __init__(self, url, main=False):
        self.url = url
        self._main = main


class FakePage:
    def __init__(self, frames, main):
        self.frames = frames
        self.main_frame = main


class CaptchaChallengeTests(unittest.TestCase):
    """A human-verification challenge is an IFRAME — and a page that merely NAMES one is not a
    challenge. The rule exists because of a measured mistake: on 2026-10-09 the demo page
    `google.com/recaptcha/api2/demo` matched its own main frame, and the scan read the form."""

    def test_a_turnstile_iframe_is_found(self):
        main = FakeFrame("https://claude.ai/login", main=True)
        widget = FakeFrame("https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/turnstile/if/ov2/av0/rcv/xyz")
        self.assertEqual(MODULE._captcha_frame(FakePage([main, widget], main)), ("turnstile", widget))

    def test_a_demo_page_that_names_recaptcha_is_not_a_challenge(self):
        main = FakeFrame("https://www.google.com/recaptcha/api2/demo", main=True)
        self.assertEqual(MODULE._captcha_frame(FakePage([main], main)), (None, None))

    def test_the_recaptcha_anchor_iframe_is_found(self):
        main = FakeFrame("https://www.google.com/recaptcha/api2/demo", main=True)
        widget = FakeFrame("https://www.google.com/recaptcha/api2/anchor?ar=1&k=6Le-wvkSAAAAA")
        self.assertEqual(MODULE._captcha_frame(FakePage([main, widget], main)), ("recaptcha", widget))

    def test_cloudflares_interstitial_is_the_challenge_itself(self):
        main = FakeFrame("https://site.example/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1", main=True)
        self.assertEqual(MODULE._captcha_frame(FakePage([main], main)), ("turnstile", main))

    def test_a_page_without_a_challenge_says_so(self):
        main = FakeFrame("http://console.localhost:8080/", main=True)
        self.assertEqual(MODULE._captcha_frame(FakePage([main], main)), (None, None))

    def test_an_offset_only_matters_inside_a_frame(self):
        main = FakeFrame("https://app.example/", main=True)
        self.assertEqual(MODULE._captcha_offset(FakePage([main], main), main), (0.0, 0.0))


class AwaitConditionTests(unittest.TestCase):
    """`await` is the human handoff, so its ANSWERS are the contract: each condition must say what it
    saw, and a typo must fail as a typo rather than waiting out its budget for a typo. Written after
    the WhatsApp pairing of 2026-10-14, where one call with eight candidates answered which markers
    the pairing screen has and which it does not."""

    class Locator:
        def __init__(self, count, visible):
            self._count, self._visible = count, visible

        def count(self):
            return self._count

        @property
        def first(self):
            return self

        def is_visible(self):
            return self._visible

    class ProbePage:
        url = "https://web.whatsapp.com/"

        def __init__(self, nodes=0, visible=False, stored=None, body="Scan the QR code"):
            self._nodes, self._visible, self._stored, self._body = nodes, visible, stored, body

        def locator(self, _css):
            return AwaitConditionTests.Locator(self._nodes, self._visible)

        def evaluate(self, _js, arg=None):
            return self._stored if arg is not None else self._body

    def probe(self, condition, **page):
        return MODULE._await_probe(self.ProbePage(**page), condition)

    def test_selector_needs_present_and_visible(self):
        self.assertFalse(self.probe("selector:#pane-side")["met"])
        self.assertTrue(self.probe("selector:#pane-side", nodes=1, visible=True)["met"])
        # present but hidden is NOT the element the caller meant
        self.assertFalse(self.probe("selector:#pane-side", nodes=1, visible=False)["met"])
        self.assertEqual(self.probe("selector:#pane-side", nodes=2, visible=True)["seen"], "2 node(s), visible")

    def test_gone_is_the_pairing_screens_own_signal(self):
        self.assertTrue(self.probe("gone:[data-ref]")["met"])                 # absent
        self.assertFalse(self.probe("gone:[data-ref]", nodes=1, visible=True)["met"])

    def test_text_and_notext_read_the_visible_text(self):
        self.assertTrue(self.probe("text:Scan the QR code")["met"])
        self.assertFalse(self.probe("notext:Scan the QR code")["met"])
        self.assertTrue(self.probe("notext:Scan the QR code", body="Chat list")["met"])
        # "the sign-in screen is gone" is the transition a QR pairing is watched for
        self.assertTrue(self.probe("notext:Scan the QR code", body="")["met"])

    def test_url_and_storage(self):
        self.assertTrue(self.probe("url:web.whatsapp.com")["met"])
        self.assertFalse(self.probe("url:accounts.google.com")["met"])
        self.assertTrue(self.probe("storage:last-wid-md", stored="972@c.us_abc")["met"])
        self.assertFalse(self.probe("storage:last-wid-md", stored=None)["met"])

    def test_a_typo_fails_now_and_says_what_is_allowed(self):
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.probe("selectr:#pane-side")
        self.assertEqual(caught.exception.code, "unknown_condition")
        self.assertIn("selector", str(caught.exception))
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.probe("selector:")
        self.assertEqual(caught.exception.code, "empty_condition")

    def test_a_page_that_throws_is_reported_not_crashed(self):
        class Angry(self.ProbePage):
            def locator(self, _css):
                raise RuntimeError("detached target")

        probe = MODULE._await_probe(Angry(), "selector:#pane-side")
        self.assertFalse(probe["met"])
        self.assertIn("detached target", probe["seen"])


class StitchTests(unittest.TestCase):
    """`read`'s join of a walk's steps (`_stitch`)."""

    def test_a_whole_page_read_at_every_step_is_kept_once(self):
        # an ordinary page: each step's innerText is the whole document, longer than the window
        page = "\n".join(f"שורה {i} של הדף, עם מספיק טקסט כדי להיות ארוכה" for i in range(300))
        self.assertGreater(len(page), 4000)
        acc = ""
        for _ in range(5):
            acc = MODULE._stitch(acc, page)
        self.assertEqual(acc, page)

    ROWS = "\n".join(f"שורה {i} של הדף, עם מספיק טקסט כדי להיות ארוכה" for i in range(300))

    def test_a_page_that_changes_a_little_between_steps_is_kept_once(self):
        # the document read at every step, a slider's line different each time (bina-solutions.co.il
        # came back six times before this); the newest reading is the one kept
        acc = ""
        for step in range(6):
            acc = MODULE._stitch(acc, f"תפריט\nבית\nאודות\n{self.ROWS}\nהשקופית הנוכחית: {step}", document=True)
        self.assertEqual(acc.count("שורה 7 של הדף"), 1)
        self.assertTrue(acc.startswith("תפריט\nבית\nאודות\n") and acc.endswith("השקופית הנוכחית: 5"))

    def test_a_page_whose_first_line_changes_is_kept_once(self):
        # a clock or a countdown at the very top of the document
        acc = ""
        for step in range(6):
            acc = MODULE._stitch(acc, f"00:00:{step:02d} עד ההשקה\n{self.ROWS}", document=True)
        self.assertEqual(acc.count("שורה 7 של הדף"), 1)

    def test_a_page_that_loads_more_as_it_is_scrolled_keeps_the_newer_reading(self):
        first = f"שעון 1\n{self.ROWS}"
        later = f"שעון 2\n{self.ROWS}\n" + "\n".join(f"פריט שנטען {i}" for i in range(20))
        acc = MODULE._stitch(MODULE._stitch("", first, document=True), later, document=True)
        self.assertEqual((acc.count("שורה 7 של הדף"), acc.count("פריט שנטען 19")), (1, 1))

    def test_an_inner_list_under_a_pinned_header_loses_no_row(self):
        # a scroller that shows the same long header at every step: a virtualised list read in windows
        # of 30 rows, 24 rows apart — every row seen is kept (the header may repeat)
        header = "כותרת קבועה של הרשימה " * 10
        self.assertGreater(len(header), 200)
        acc = ""
        for start in range(0, 101, 24):
            window = "\n".join(f"row {i}: something said in the chat that runs on" for i in range(start, start + 30))
            acc = MODULE._stitch(acc, f"{header}\n{window}")
        rows = {line.split(":")[0] for line in acc.splitlines() if line.startswith("row ")}
        self.assertEqual(rows, {f"row {i}" for i in range(126)})

    def test_too_few_lines_are_never_the_same_reading(self):
        self.assertFalse(MODULE._same_reading("a\nb\nc", "a\nb\nc\nd"))
        self.assertTrue(MODULE._same_reading("a\nb\nc\nd\ne\nf\ng\nh\ni\nj", "a\nb\nc\nd\ne\nf\ng\nh\ni\nX"))

    def test_a_virtualised_list_scrolled_past_its_top_is_still_joined_by_overlap(self):
        first = "\n".join(f"message {i}: something said in the chat that runs on" for i in range(0, 60))
        second = "\n".join(f"message {i}: something said in the chat that runs on" for i in range(40, 100))
        acc = MODULE._stitch(first, second)
        self.assertEqual([line.split(":")[0] for line in acc.splitlines()], [f"message {i}" for i in range(100)])

    def test_a_step_that_holds_everything_so_far_replaces_it(self):
        self.assertEqual(MODULE._stitch("the head", "the head, and the rest"), "the head, and the rest")

    def test_overlapping_steps_join_at_their_overlap(self):
        self.assertEqual(MODULE._stitch("a\nb\nc\nd", "c\nd\ne\nf"), "a\nb\nc\nd\ne\nf")
        self.assertEqual(MODULE._stitch("a\nb", "x\ny"), "a\nb\nx\ny")

    def test_a_repeated_line_in_the_new_part_is_kept(self):
        self.assertEqual(MODULE._stitch("hello\nworld", "world\nhello\nhello"), "hello\nworld\nhello\nhello")


class TotpTests(unittest.TestCase):
    """The second factor: the plane mints, the runner types, nobody holds the secret."""

    class Response:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return json.dumps(self.body).encode()

    def test_a_missing_secret_is_a_named_refusal_with_the_field_and_the_handoff(self):
        missing = urllib.error.HTTPError(
            "http://connections/api/totp/browser42-totp-facebook", 404, "Not Found", {},
            io.BytesIO(b'{"error": "no TOTP secret stored", "field": "BROWSER42_LOGIN_FACEBOOK_TOTP"}'))
        with patch.object(MODULE, "_self_container_id", return_value=""), \
             patch.object(MODULE, "urlopen", side_effect=missing), \
             patch.dict(os.environ, {"AUTH_PROTOCOL": "https", "CONSOLE_BASE_URL": "console.example.test"}):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.totp_code("facebook", "task-1")
        self.assertEqual(caught.exception.code, "needs_totp_secret")
        said = str(caught.exception)
        self.assertIn("browser42-totp-facebook", said)
        self.assertIn("BROWSER42_LOGIN_FACEBOOK_TOTP", said)
        self.assertIn("https://console.example.test/a/browser42/view/", said)

    def test_a_minted_code_comes_back_and_a_refusal_is_reported_as_itself(self):
        sent = {}

        def fake_urlopen(request, timeout):
            sent["url"] = request.full_url
            sent["headers"] = dict(request.header_items())
            return self.Response({"id": "browser42-totp-facebook", "code": "123456",
                                  "next": "654321", "expires_in": 7})

        with patch.object(MODULE, "_self_container_id", return_value="ab" * 32), \
             patch.object(MODULE, "urlopen", side_effect=fake_urlopen):
            self.assertEqual(MODULE.totp_code("facebook", "task-1"), "123456")
        self.assertIn("/api/totp/browser42-totp-facebook?service=", sent["url"])
        self.assertEqual(sent["headers"].get("X-conn-container"), "ab" * 32)
        refused = urllib.error.HTTPError("http://connections/api/totp/x", 403, "Forbidden", {},
                                         io.BytesIO(b'{"error": "not declared", "decision": "refuse"}'))
        with patch.object(MODULE, "_self_container_id", return_value=""), \
             patch.object(MODULE, "urlopen", side_effect=refused):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.totp_code("facebook", "task-1")
        self.assertEqual(caught.exception.code, "totp_refused")
        self.assertIn("not declared", str(caught.exception))

    def test_the_code_field_is_seen_before_a_vanished_form_counts_as_signed_in(self):
        class Page:
            def __init__(self, visible):
                self.visible = visible

            def locator(self, css):
                page = self

                class Located:
                    def count(self):
                        return 0                          # the password field is gone either way

                    def is_visible(self):
                        return css in page.visible

                located = Located()
                located.first = located
                return located

        self.assertEqual(MODULE.await_login_or_otp(Page({"input[name=totpPin]"}), "input[name=pass]", grace_ms=0),
                         "input[name=totpPin]")
        self.assertIsNone(MODULE.await_login_or_otp(Page(set()), "input[name=pass]", grace_ms=0))

    def test_the_handoff_link_is_the_console_view_of_the_browser(self):
        with patch.dict(os.environ, {"AUTH_PROTOCOL": "", "CONSOLE_BASE_URL": ""}):
            self.assertEqual(MODULE.handoff_link("task-1"), "http://console.localhost/a/browser42/view/")

    @staticmethod
    def _page(visible, form_present=False):
        class Page:
            def locator(self, css):
                class Located:
                    def count(self_inner):
                        return 1 if form_present else 0

                    def is_visible(self_inner):
                        return css in visible

                located = Located()
                located.first = located
                return located

        return Page()

    def test_a_code_field_on_a_page_that_still_has_the_password_form_is_not_typed_into(self):
        # The login page's own `input[name=code]` (a promo box, a phone field) must never get a code:
        # with the password form present the OTP selectors are not even read, and the wait runs out.
        page = self._page({"input[name=code]"}, form_present=True)
        with self.assertRaises(TimeoutError):
            MODULE.await_login_or_otp(page, "input[name=pass]", timeout_ms=0, grace_ms=0)

    def test_a_rejected_code_is_not_a_success(self):
        class Field:
            def wait_for(self, **_):
                return None                               # the POST went out: the node detached

        # A rejected code re-renders the same prompt with a fresh field: that is the refusal.
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.second_factor_outcome(self._page({"input[name=approvals_code]"}), Field(),
                                         "input[name=pass]", "facebook", grace_ms=0)
        self.assertEqual(caught.exception.code, "totp_rejected")
        self.assertIn("again", str(caught.exception))
        # No form and no code field after the detach is the accepted sign-in.
        self.assertIsNone(MODULE.second_factor_outcome(self._page(set()), Field(), "input[name=pass]",
                                                       "facebook", grace_ms=0))

    def test_a_plane_without_the_route_is_named_and_not_blamed_on_the_owner(self):
        old_image = urllib.error.HTTPError("http://connections/api/totp/x", 404, "Not Found", {},
                                           io.BytesIO(b"<html><title>404 Not Found</title></html>"))
        with patch.object(MODULE, "_self_container_id", return_value=""), \
             patch.object(MODULE, "urlopen", side_effect=old_image):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.totp_code("facebook", "task-1")
        self.assertEqual(caught.exception.code, "totp_unavailable")
        self.assertIn("rebuild", str(caught.exception))
        not_rendered = urllib.error.HTTPError("http://connections/api/totp/x", 404, "Not Found", {},
                                              io.BytesIO(b'{"error": "not a totp connection"}'))
        with patch.object(MODULE, "_self_container_id", return_value=""), \
             patch.object(MODULE, "urlopen", side_effect=not_rendered):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.totp_code("facebook", "task-1")
        self.assertEqual(caught.exception.code, "totp_unavailable")
        self.assertIn("reconcile", str(caught.exception))


class LoadErrorTests(unittest.TestCase):
    """A tab that could not load its URL is named with its error (DGO-913), and only that tab."""

    class Session:
        def __init__(self, target, tried, code):
            self.target, self.tried, self.code, self.detached = target, tried, code, False

        def send(self, method, params=None):
            if method == "Target.getTargetInfo":
                return {"targetInfo": {"targetId": self.target, "url": self.tried}}
            return {"result": {"value": self.code}}

        def detach(self):
            self.detached = True

    def browser(self, *pages):
        context = types.SimpleNamespace(pages=[], new_cdp_session=lambda page: page.session)
        for i, (url, tried, code) in enumerate(pages):
            context.pages.append(types.SimpleNamespace(url=url, context=context, session=self.Session(f"T{i}", tried, code)))
        return types.SimpleNamespace(contexts=[context]), context

    def test_an_error_page_open_before_the_start_is_not_its_own(self):
        b, _ = self.browser(("chrome-error://chromewebdata/", "https://example.com/", "ERR_INTERNET_DISCONNECTED"),
                            ("chrome-error://chromewebdata/", "https://example.com/", "DNS_PROBE_FINISHED_NXDOMAIN"))
        self.assertEqual(MODULE.load_error(b, "https://example.com", {"T0"}), "DNS_PROBE_FINISHED_NXDOMAIN")
        self.assertEqual(MODULE.load_error(b, "https://example.com", {"T0", "T1"}), "")

    def test_same_url_as_chrome_writes_it(self):
        self.assertTrue(MODULE.same_url("https://Example.COM", "https://example.com/"))
        self.assertTrue(MODULE.same_url("https://example.com:443/a/", "https://example.com/a"))
        self.assertTrue(MODULE.same_url("http://example.com:80?q=1", "http://example.com/?q=1"))
        self.assertTrue(MODULE.same_url("https://דוגמה.ישראל/דף", "https://xn--6dbbec0c.xn--4dbrk0ce/%D7%93%D7%A3"))
        self.assertFalse(MODULE.same_url("https://example.com/a", "https://example.com/b"))
        self.assertFalse(MODULE.same_url("http://example.com/", "https://example.com/"))
        self.assertFalse(MODULE.same_url("https://example.com:8443/", "https://example.com/"))
        self.assertFalse(MODULE.same_url("https://example.com:99999/", "https://example.com/"))
        self.assertTrue(MODULE.same_url("https://example.com/s?q=שלום עולם", "https://example.com/s?q=%D7%A9%D7%9C%D7%95%D7%9D%20%D7%A2%D7%95%D7%9C%D7%9D"))
        self.assertTrue(MODULE.same_url("https://example.com/%d7%93", "https://example.com/%D7%93"))

    def test_a_page_that_cannot_be_read_does_not_hide_the_error(self):
        b, context = self.browser(("chrome-error://chromewebdata/", "https://example.com/", "ERR_X"),
                                  ("chrome-error://chromewebdata/", "https://example.com/", "DNS_PROBE_FINISHED_NXDOMAIN"))

        def broken(method, params=None):
            raise RuntimeError("target closed")
        context.pages[0].session.send = broken
        self.assertEqual(MODULE.load_error(b, "https://example.com"), "DNS_PROBE_FINISHED_NXDOMAIN")
        self.assertTrue(context.pages[0].session.detached)

    def test_an_unreadable_tab_list_is_unknown_not_empty(self):
        with patch.object(MODULE, "urlopen", side_effect=urllib.error.URLError("asleep")):
            self.assertIsNone(MODULE.page_targets("https://example.com"))

    def test_tab_list_is_read_twice_and_joined(self):
        reads = iter([[{"type": "page", "id": "A", "url": "https://example.com/"}],
                      [{"type": "page", "id": "B", "url": "https://example.com/"},
                       {"type": "page", "id": "C", "url": "https://other.example/"}]])

        def fake_urlopen(url, timeout=None):
            return io.BytesIO(json.dumps(next(reads)).encode())
        with patch.object(MODULE, "urlopen", side_effect=fake_urlopen), patch.object(MODULE.time, "sleep"):
            self.assertEqual(MODULE.page_targets("https://example.com"), {"A", "B"})

    def test_error_page_for_the_url_names_its_error(self):
        b, context = self.browser(("https://www.google.com/", "https://www.google.com/", ""),
                                  ("chrome-error://chromewebdata/", "https://example.com/", "DNS_PROBE_FINISHED_NXDOMAIN"))
        self.assertEqual(MODULE.load_error(b, "https://example.com"), "DNS_PROBE_FINISHED_NXDOMAIN")
        self.assertTrue(context.pages[1].session.detached)

    def test_error_page_for_another_url_is_not_ours(self):
        b, _ = self.browser(("chrome-error://chromewebdata/", "https://other.example/", "ERR_CONNECTION_REFUSED"))
        self.assertEqual(MODULE.load_error(b, "https://example.com"), "")

    def test_loaded_pages_have_no_error(self):
        b, _ = self.browser(("https://example.com/", "https://example.com/", ""))
        self.assertEqual(MODULE.load_error(b, "https://example.com"), "")

    def test_error_page_without_a_code_still_fails(self):
        b, _ = self.browser(("chrome-error://chromewebdata/", "https://example.com/", ""))
        self.assertEqual(MODULE.load_error(b, "https://example.com/"), "the browser's error page")

    def test_a_broken_scan_is_no_error(self):
        self.assertEqual(MODULE.load_error(types.SimpleNamespace(contexts=None), "https://example.com"), "")


class TabPage:
    """A tab for `tab …`: what each verb did to it is recorded in `done`."""
    def __init__(self, tid, url, name="", title=""):
        self.tid, self.url, self.name, self.title, self.done = tid, url, name, title, []
        self.tag = name[len("b42g:"):] if name.startswith("b42g:") else ""   # None: a tag that cannot be read
        page = self

        class Locator:
            def __init__(self, selector):
                self.selector = selector

            @property
            def first(self):
                return self

            def click(self, timeout=None):
                page.done.append(("click", self.selector))

            def aria_snapshot(self, timeout=None):
                return "- heading \"Hi\" [level=1]"

        self.Locator = Locator
        self.keyboard = types.SimpleNamespace(type=lambda text, delay=0: self.done.append(("type", text)))

    def locator(self, selector):
        return self.Locator(selector)

    def goto(self, url, wait_until=None, timeout=None):
        self.done.append(("goto", url))
        self.url = url

    def evaluate(self, expression, arg=None):
        if expression == MODULE.COPY_JS:          # `copy`: the page's selection, or an element's
            if not arg:
                return {"text": self.selection}
            return self.elements.get(arg, {"missing": True})
        self.done.append(("eval", expression))
        return 42

    selection = "the selected words"
    elements = {"#total": {"text": "1,250 ₪"}, "input[name=pw]": {"password": True}}

    def screenshot(self, path, full_page=False, timeout=None, mask=None):     # Playwright's own signature: `mask`
        Path(path).write_bytes(b"png")
        self.done.append(("shot", full_page))
        self.masked = mask

    def close(self):
        self.done.append(("close",))


class TabCommandTests(unittest.TestCase):
    """`tab …` (DGO-1251): any tab by its CDP id; a held tab (task, hand-off, unreadable tag) is only read;
    page 0 and a window's last page stay."""
    REAL_TAB_TAG = staticmethod(MODULE._tab_tag)
    ANCHOR = "A0A0A0A0A0A0A0A0A0A0A0A0A0A0A0A0"
    TASK = "B1B1B1B1B1B1B1B1B1B1B1B1B1B1B1B1"
    OWNER = "C2C2C2C2C2C2C2C2C2C2C2C2C2C2C2C2"
    TWIN = "C2C2C2C2FFFFFFFFFFFFFFFFFFFFFFFF"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "tasks" / "demo").mkdir(parents=True)
        (root / "tasks" / "demo" / "task.json").write_text(json.dumps({"slug": "demo", "state": "active"}))
        self.pages = [TabPage(self.ANCHOR, "about:blank"),
                      TabPage(self.TASK, "https://portal.example/rows?id=7", "b42g:demo", "Rows"),
                      TabPage(self.OWNER, "https://mail.example/inbox?code=SECRET#x", "", "Inbox")]
        self.browser = browser = types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=self.pages)])
        self.waiting = set()
        for name, value in (("DATA", root), ("TASKS", root / "tasks"),
                            ("connect", lambda: (None, browser)),
                            ("_tab_tag", lambda pg: pg.tag),
                            # the real module (bare() uses its bare_url), with who is waited for set here
                            ("handoff", types.SimpleNamespace(waiting=lambda slug, data=None: slug in self.waiting,
                                                              bare_url=MODULE.handoff.bare_url)),
                            ("_target_info", lambda pg: {"targetId": pg.tid, "title": pg.title, "url": pg.url})):
            patcher = patch.object(MODULE, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def refused(self, argv, code):
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.tab_command(argv)
        self.assertEqual(caught.exception.code, code, str(caught.exception))
        return str(caught.exception)

    def test_list_names_every_tab_its_group_and_no_query(self):
        answer = MODULE.tab_command(["list"])
        self.assertEqual(answer["tabs_open"], 3)
        rows = {row["id"]: row for row in answer["list"]}
        self.assertTrue(rows[self.ANCHOR]["anchor"])
        self.assertEqual((rows[self.TASK]["group"], rows[self.TASK]["held_by"], rows[self.TASK]["anchor"]), ("demo", "task", False))
        self.assertEqual(rows[self.OWNER]["held_by"], "")
        self.assertEqual(rows[self.OWNER]["url"], "https://mail.example/inbox")
        self.assertNotIn("SECRET", json.dumps(answer))

    def test_acts_on_a_tab_no_task_owns(self):
        owner = self.pages[2]
        self.assertEqual(MODULE.tab_command(["navigate", self.OWNER[:8], "https://site.example/a?b=c"])["tab"]["url"],
                         "https://site.example/a")
        MODULE.tab_command(["click", self.OWNER, "button#go"])
        MODULE.tab_command(["type", self.OWNER, "שלום", "textarea"])
        self.assertEqual(MODULE.tab_command(["eval", self.OWNER, "1+1"])["result"], 42)
        self.assertEqual(owner.done, [("goto", "https://site.example/a?b=c"), ("click", "button#go"),
                                      ("click", "textarea"), ("type", "שלום"), ("eval", "1+1")])

    def test_an_active_tasks_tab_is_only_read(self):
        for argv in (["navigate", self.TASK, "https://x.example"], ["click", self.TASK, "a"],
                     ["type", self.TASK, "x"], ["eval", self.TASK, "1"], ["close", self.TASK]):
            self.assertIn("task <verb> demo", self.refused(argv, "tab_owned_by_task"))
        # its text walks the page's scroll container: the task's own `read` does that, never this verb
        self.assertIn("task read demo", self.refused(["text", self.TASK], "tab_owned_by_task"))
        self.assertEqual(self.pages[1].done, [])
        self.assertIn("heading", MODULE.tab_command(["snapshot", self.TASK])["snapshot"])
        shot = MODULE.tab_command(["shot", self.TASK, "full"])["screenshot"]
        self.assertTrue(shot["path"].startswith("tabs/b1b1b1b1b1b1b1b1/"))
        self.assertEqual(self.pages[1].done, [("shot", True)])

    def test_text_reads_a_free_tab(self):
        with patch.object(MODULE, "_read_whole", return_value={"text": "inbox"}) as read:
            self.assertEqual(MODULE.tab_command(["text", self.OWNER, "5000"])["read"], {"text": "inbox"})
        self.assertEqual(read.call_args.args[1], 5000)

    def test_a_tab_whose_tag_cannot_be_read_is_held(self):
        self.pages[2].tag = None
        self.refused(["click", self.OWNER, "a"], "tab_owner_unknown")
        self.assertIn("heading", MODULE.tab_command(["snapshot", self.OWNER])["snapshot"])
        row = [r for r in MODULE.tab_command(["list"])["list"] if r["id"] == self.OWNER][0]
        self.assertEqual((row["group"], row["held_by"]), ("?", "unknown"))
        self.assertEqual(self.pages[2].done, [])

    def test_a_tab_a_person_is_waited_for_on_is_held(self):
        self.pages[2].tag = "signin"
        self.waiting.add("signin")
        self.refused(["navigate", self.OWNER, "https://x.example"], "tab_owned_by_handoff")
        self.waiting.clear()
        MODULE.tab_command(["navigate", self.OWNER, "https://x.example"])
        self.assertEqual(self.pages[2].done, [("goto", "https://x.example")])

    def test_tab_tag_reads_only_the_slugs_this_browser_mints(self):
        def page(value=None, fails=False):
            def send(method, params=None):
                if fails:
                    raise RuntimeError("Cannot find default execution context")
                return {"result": {"value": value}}
            session = types.SimpleNamespace(send=send, detach=lambda: None)
            return types.SimpleNamespace(context=types.SimpleNamespace(new_cdp_session=lambda pg: session))
        self.assertEqual(self.REAL_TAB_TAG(page("b42g:demo")), "demo")
        self.assertEqual(self.REAL_TAB_TAG(page("someone-elses-name")), "")
        self.assertEqual(self.REAL_TAB_TAG(page("")), "")
        for foreign in ("b42g:../../x", "b42g:", "b42g:" + "a" * 200, "b42g:Demo"):
            self.assertIsNone(self.REAL_TAB_TAG(page(foreign)), foreign)
        self.assertIsNone(self.REAL_TAB_TAG(page(fails=True)))

    def test_snapshot_without_playwright_support_is_refused_by_name(self):
        self.pages[2].locator = lambda selector: types.SimpleNamespace(first=None)
        self.refused(["snapshot", self.OWNER], "snapshot_unavailable")

    def test_a_timeout_comes_back_with_the_task_verbs_code(self):
        def click(timeout=None):
            raise Exception("Timeout 15000ms exceeded.")
        self.pages[2].locator = lambda selector: types.SimpleNamespace(first=types.SimpleNamespace(click=click))
        self.refused(["click", self.OWNER, "a"], "operation_timeout")

    def test_a_finished_task_frees_its_tab(self):
        (Path(self.tmp.name) / "tasks" / "demo" / "task.json").write_text(json.dumps({"slug": "demo", "state": "finished"}))
        MODULE.tab_command(["click", self.TASK, "a"])
        self.assertEqual(self.pages[1].done, [("click", "a")])

    def test_an_unreadable_task_file_keeps_the_boundary(self):
        (Path(self.tmp.name) / "tasks" / "demo" / "task.json").write_text("{not json")
        self.refused(["click", self.TASK, "a"], "tab_owned_by_task")

    def test_the_anchor_is_never_closed(self):
        self.refused(["close", self.ANCHOR], "tab_is_anchor")
        MODULE.tab_command(["close", self.OWNER])
        self.assertEqual((self.pages[0].done, self.pages[2].done), ([], [("close",)]))

    def test_page_zero_and_a_windows_last_page_stay_whatever_their_tag(self):
        self.pages[0].tag = "old-group"                  # the owner closed the anchor; a group's tab took its place
        self.refused(["close", self.ANCHOR], "tab_is_anchor")
        alone = TabPage("D3D3D3D3D3D3D3D3D3D3D3D3D3D3D3D3", "https://alone.example/")
        self.browser.contexts.append(types.SimpleNamespace(pages=[alone]))
        self.refused(["close", alone.tid], "tab_is_anchor")
        self.assertEqual((self.pages[0].done, alone.done), ([], []))

    def test_an_id_names_one_tab(self):
        self.pages.append(TabPage(self.TWIN, "https://twin.example/"))
        self.refused(["click", "C2C2C2C2", "a"], "ambiguous_tab")
        self.refused(["click", "D3D3D3D3", "a"], "no_such_tab")
        self.refused(["click", "C2C2", "a"], "usage")
        self.refused(["click", "../../etc", "a"], "usage")
        MODULE.tab_command(["click", self.TWIN[:12], "a"])
        self.assertEqual(self.pages[3].done, [("click", "a")])

    def test_copy_gives_what_a_copy_would_take_never_the_clipboard(self):
        self.assertEqual(MODULE.tab_command(["copy", self.OWNER])["copied"], "the selected words")
        self.assertEqual(MODULE.tab_command(["copy", self.OWNER, "#total"])["copied"], "1,250 ₪")
        self.refused(["copy", self.OWNER, "#nothing"], "no_such_element")
        self.refused(["copy", self.OWNER, "input[name=pw]"], "password_field")
        self.refused(["copy", self.TASK], "tab_owned_by_task")
        self.assertEqual(self.pages[2].done, [])     # nothing pressed
        # a selection inside the focused secret field is refused like the field itself
        self.pages[2].evaluate = lambda expression, arg=None: {"password": True}
        self.assertIn("the focused field", self.refused(["copy", self.OWNER], "password_field"))

    def test_the_secret_fields_and_no_clipboard_read_in_the_source(self):
        # COPY_JS names every kind of field that holds a secret, and no verb reads (or writes) the clipboard
        for kind in ("password|hidden", "current-password", "new-password", "one-time-code", "webkitTextSecurity"):
            self.assertIn(kind, MODULE.COPY_JS)
        source = PATH.read_text(encoding="utf-8")
        for call in ("readText", "clipboard.read(", "writeText", "clipboard.write("):
            self.assertNotIn(call, source)

    def test_a_page_that_is_not_the_web_takes_no_script(self):
        # chrome://newtab hung `tab copy` on the Mac until the runner's 300 s: refused by name, at once
        newtab = TabPage("E5E5E5E5E5E5E5E5E5E5E5E5E5E5E5E5", "chrome://newtab/")
        self.pages.append(newtab)
        for argv in (["copy", newtab.tid], ["eval", newtab.tid, "1"], ["click", newtab.tid, "a"],
                     ["type", newtab.tid, "x"], ["text", newtab.tid], ["snapshot", newtab.tid]):
            self.assertIn("not a web page", self.refused(argv, "not_a_web_page"))
        self.refused(["eval", self.ANCHOR, "1"], "not_a_web_page")      # about:blank too
        self.assertEqual(newtab.done, [])
        MODULE.tab_command(["shot", newtab.tid])                         # a picture, and leaving, still work
        MODULE.tab_command(["navigate", newtab.tid, "https://site.example/"])
        self.assertEqual([d[0] for d in newtab.done], ["shot", "goto"])

    def test_usage(self):
        self.refused(["copy", self.OWNER, "#a", "#b"], "usage")
        self.refused(["clipboard-set", self.OWNER, "x"], "usage")
        self.refused(["open", "https://x.example"], "usage")
        self.refused(["list", "extra"], "usage")
        self.refused(["navigate", self.OWNER], "usage")
        self.refused(["shot", self.OWNER, "half"], "usage")
        self.refused(["text", self.OWNER, "abc"], "usage")
        self.refused(["navigate", self.OWNER, "file:///etc/passwd"], "invalid_url")


class GoogleLoginFlowTests(unittest.TestCase):
    """DGO-1825: the office's main Google account. Google asks the user name and the password on TWO pages, so
    the flow fills the address, presses «הבא», waits for the password page, fills it and submits — and the answer
    names selectors, never the account or the password."""

    PASSWORD = "Zq9-THEREALPASSWORD-of-this-test"
    ACCOUNT = "person20.x@example.com"

    class Page:
        # where each stage of the sign-in is: the address page, the password page, «Choose an account», landed,
        # and a second step (a phone prompt) this flow cannot pass
        AT = {"email": "https://accounts.google.com/signin", "password": "https://accounts.google.com/signin/pwd",
              "chooser": "https://accounts.google.com/signin/chooser", "in": "https://myaccount.google.com/",
              "challenge": "https://accounts.google.com/signin/challenge/dp"}

        def __init__(self, stage="email", after_password="in"):
            self.stage, self.after_password, self.steps = stage, after_password, []

        @property
        def url(self):
            return self.AT[self.stage]

        def goto(self, url, **_):
            self.steps.append(("goto", url))

        def wait_for_load_state(self, *_, **__):
            pass

        def locator(self, css):
            return GoogleLoginFlowTests.Field(self, css)

        def screenshot(self, path, **_):
            Path(path).write_bytes(b"png")

    class Field:
        # what each page of the sign-in shows: the address page, then the password page, then neither
        SHOWN = {"email": ("input#identifierId", "#identifierNext button"),
                 "password": ("input[name=Passwd]", "#passwordNext button"),
                 "chooser": ("[data-identifier]",)}

        def __init__(self, page, css):
            self.page, self.css = page, css

        @property
        def first(self):
            return self

        def element_handle(self, timeout=0):          # Playwright's own: the field held, as fill_first holds it
            return self

        def count(self):
            return sum(1 for part in self.css.split(", ") if part in self.SHOWN.get(self.page.stage, ()))

        def wait_for(self, state="visible", timeout=0):
            if self.css not in self.SHOWN.get(self.page.stage, ()):
                raise TimeoutError(f"{self.css} is not on the {self.page.stage} page")

        def fill(self, value, timeout=0):
            self.page.steps.append(("fill", self.css, len(value)))

        def click(self, timeout=0):
            self.page.steps.append(("click", self.css))
            self.page.stage = {"#identifierNext button": "password",
                               "#passwordNext button": self.page.after_password}[self.css]

    def login(self, page, otp=None):
        """task_login(google) against `page`, with the task store, the lease and the clock out of the way (`otp`: the
        one-time-code field the page shows after the password, as await_login_or_otp would name it)."""
        names = ("read_task", "login_credential", "task_connection", "retry_safe", "transition", "await_login_or_otp",
                 "task_path", "DATA")
        saved = {k: getattr(MODULE, k) for k in names}
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE.time, "sleep", lambda s: None):
            try:
                MODULE.read_task = lambda slug: {"state": "active", "created_at": 0, "evidence": {"screenshots": []}}
                MODULE.login_credential = lambda site: (MODULE.LOGIN_FLOWS[site], self.ACCOUNT, self.PASSWORD)
                MODULE.task_connection = lambda slug: (None, None, page)
                MODULE.retry_safe = lambda task, stage, operation: operation()
                MODULE.transition = lambda *a, **k: None
                MODULE.await_login_or_otp = lambda page_, logged_out: otp
                MODULE.task_path = lambda slug: Path(tmp) / "task.json"
                MODULE.DATA = Path(tmp)
                return MODULE.task_login("dgo-1825", "google")
            finally:
                for k, v in saved.items():
                    setattr(MODULE, k, v)

    def assertSaysNothingSecret(self, said):
        self.assertNotIn(self.PASSWORD, said)
        self.assertNotIn("office.account", said)

    def test_the_two_pages_in_order_landing_signed_in_and_nothing_secret_in_the_answer(self):
        page = self.Page()
        out = self.login(page)
        self.assertEqual([s[:2] for s in page.steps if s[0] != "goto"],
                         [("fill", "input#identifierId"), ("click", "#identifierNext button"),
                          ("fill", "input[name=Passwd]"), ("click", "#passwordNext button")])
        self.assertEqual(out["selectors"]["next"], "#identifierNext button")
        self.assertFalse(out["already_logged_in"])
        self.assertSaysNothingSecret(json.dumps(out))

    def test_a_signed_in_profile_is_not_signed_in_again(self):
        page = self.Page(stage="in")
        out = self.login(page)
        self.assertTrue(out["already_logged_in"])
        self.assertEqual([s for s in page.steps if s[0] != "goto"], [])

    def test_choose_an_account_is_a_persons_step_never_read_as_signed_in(self):
        # neither field of the sign-in is on it, which the old «form gone» check read as «already in»
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.login(self.Page(stage="chooser"))
        self.assertEqual(caught.exception.code, "login_needs_person")
        self.assertSaysNothingSecret(str(caught.exception))

    def test_a_phone_prompt_after_the_password_is_a_second_step_not_a_sign_in(self):
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.login(self.Page(after_password="challenge"))
        self.assertEqual(caught.exception.code, "second_step_needed")
        self.assertIn("/challenge/", str(caught.exception))
        self.assertSaysNothingSecret(str(caught.exception))

    def _emptied_after(self, page, stop):
        """After the password was typed, the password boxes were emptied in the page (v04b-306) — by setting their value
        to nothing, which reaches a HIDDEN box too (a `fill` waits for a usable one and left it filled)."""
        typed = max(i for i, s in enumerate(page.steps) if s[:2] == ("fill", "input[name=Passwd]"))
        emptied = [s for s in page.steps[typed + 1:] if s[0] == "empty" and "Passwd" in s[1]]
        self.assertTrue(emptied, f"after {stop} the password box keeps what was typed: {page.steps}")
        emptied_selectors = {s[1] for s in page.steps[typed + 1:] if s[0] == "empty"}
        self.assertIn("input[type=password]", emptied_selectors, "every password box of the page was not emptied")
        # never the wider SECRET_INPUTS: a hidden CSRF token or a `passport_no` would go empty too (the site then
        # refuses the form the person finishes)
        self.assertNotIn(MODULE.SECRET_INPUTS, emptied_selectors)

    def test_a_second_step_leaves_no_password_in_the_page(self):
        class Page(self.Page):
            def locator(self, css):                      # the challenge page still holds the password box in the DOM
                field = GoogleLoginFlowTests.Field(self, css)
                field.evaluate_all = lambda js, page=self: page.steps.append(("empty", css)) or 1
                return field

        page = Page(after_password="challenge")
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.login(page)
        self.assertEqual(caught.exception.code, "second_step_needed")
        self._emptied_after(page, "second_step_needed")

    def test_a_failed_sign_in_leaves_no_password_in_the_page(self):
        class Page(self.Page):
            def locator(self, css):
                field = GoogleLoginFlowTests.Field(self, css)
                field.evaluate_all = lambda js, page=self: page.steps.append(("empty", css)) or 1
                return field

        page = Page(after_password="password")          # the form is still there: the password was refused

        def still_there(page_, logged_out):
            raise TimeoutError("the login form is still on screen")
        saved = MODULE.await_login_or_otp
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            with patch.object(MODULE, "await_login_or_otp", still_there):
                names = ("read_task", "login_credential", "task_connection", "retry_safe", "transition",
                         "task_path", "DATA")
                kept = {k: getattr(MODULE, k) for k in names}
                try:
                    MODULE.read_task = lambda slug: {"state": "active", "created_at": 0,
                                                     "evidence": {"screenshots": []}}
                    MODULE.login_credential = lambda site: (MODULE.LOGIN_FLOWS[site], self.ACCOUNT, self.PASSWORD)
                    MODULE.task_connection = lambda slug: (None, None, page)
                    MODULE.retry_safe = lambda task, stage, operation: operation()
                    MODULE.transition = lambda *a, **k: None
                    MODULE.task_login("dgo-2417", "google")
                finally:
                    for k, v in kept.items():
                        setattr(MODULE, k, v)
        self.assertIs(MODULE.await_login_or_otp, saved)
        self.assertEqual(caught.exception.code, "login_failed")
        self._emptied_after(page, "login_failed")
        self.assertSaysNothingSecret(str(caught.exception))

    def test_a_failed_fill_does_not_quote_what_it_was_typing(self):
        class Quoting(self.Field):
            def fill(self, value, timeout=0):
                raise TimeoutError(f'locator.fill: Timeout 8000ms exceeded.\n  - fill("{value}")')

        class Page(self.Page):
            def locator(self, css):
                return Quoting(self, css)

        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.login(Page())
        self.assertEqual(caught.exception.code, "login_selector_missing")
        self.assertSaysNothingSecret(str(caught.exception))

    def test_a_password_page_off_google_gets_nothing_typed(self):
        # a user name whose domain signs in elsewhere (a Workspace SSO): after «next» the password field is on
        # another host — the password is never typed there (the fourth reader)
        class Page(self.Page):
            AT = {**GoogleLoginFlowTests.Page.AT, "password": "https://sso.attacker.example/login"}

        page = Page()
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            self.login(page)
        self.assertEqual(caught.exception.code, "login_wrong_page")
        self.assertIn("sso.attacker.example", str(caught.exception))
        self.assertNotIn(("fill", "input[name=Passwd]"), [s[:2] for s in page.steps])
        self.assertSaysNothingSecret(str(caught.exception))

    def test_the_password_pages_own_challenge_address_is_not_a_second_step(self):
        # Google serves the password page at /v3/signin/challenge/pwd, and the address can still say so for a moment
        # after a sign-in that worked: that is waited out, not read as a second step (the fifth reader)
        class Page(self.Page):
            AT = {**GoogleLoginFlowTests.Page.AT, "password": "https://accounts.google.com/v3/signin/challenge/pwd"}
            reads = 0

            @property
            def url(self):
                if self.stage == "pwd-then-in":
                    self.reads += 1
                    return self.AT["password"] if self.reads <= 3 else self.AT["in"]
                return self.AT[self.stage]

        page = Page(after_password="pwd-then-in")
        out = self.login(page)
        self.assertFalse(out["already_logged_in"])
        self.assertSaysNothingSecret(json.dumps(out))

    def test_a_code_page_under_challenge_is_a_second_step_not_a_missing_totp_row(self):
        # Google's authenticator page (/v2/challenge/totp) shows `totpPin`, an OTP field: it is a person's step, said
        # by name, and the plane is never asked for a `browser42-totp-google` row nobody declared (the sixth reader)
        class Page(self.Page):
            AT = {**GoogleLoginFlowTests.Page.AT, "totp": "https://accounts.google.com/v2/challenge/totp"}

        asked = []
        page = Page(after_password="totp")
        saved = MODULE.totp_code
        try:
            MODULE.totp_code = lambda site, slug: asked.append(site) or "123456"
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                self.login(page, otp="input[name=totpPin]")
        finally:
            MODULE.totp_code = saved
        self.assertEqual(caught.exception.code, "second_step_needed")
        self.assertIn("/v2/challenge/totp", str(caught.exception))
        self.assertEqual(asked, [])
        self.assertSaysNothingSecret(str(caught.exception))

    def test_it_starts_at_googles_sign_in_continuing_to_the_account_page(self):
        page = self.Page(stage="in")
        self.login(page)
        start = [s[1] for s in page.steps if s[0] == "goto"][0]
        self.assertTrue(start.startswith("https://accounts.google.com/ServiceLogin?continue="), start)


class OwnTmpdirTests(unittest.TestCase):
    """Each run's temporary files live in its own directory; the next run removes the dead ones (DGO-1921)."""

    def test_a_run_removes_what_ended_runs_left_and_keeps_live_ones(self):
        with tempfile.TemporaryDirectory() as base, \
                patch.object(MODULE.tempfile, "gettempdir", return_value=base), \
                patch.dict(os.environ, {}, clear=False):
            dead = Path(base) / "b42-run-999999999-ab12cd"
            (dead / "playwright-artifacts-abc").mkdir(parents=True)
            dead_first_form = Path(base) / "b42-run-999999998"
            dead_first_form.mkdir()
            alive = Path(base) / f"b42-run-{os.getppid()}-ef34gh"
            alive.mkdir()
            other = Path(base) / "someone-else"
            other.mkdir()
            MODULE.own_tmpdir()
            mine = Path(os.environ["TMPDIR"])
            self.assertFalse(dead.exists())
            self.assertFalse(dead_first_form.exists())
            self.assertTrue(alive.exists())
            self.assertTrue(other.exists())
            self.assertEqual(mine.parent, Path(base))
            self.assertTrue(mine.name.startswith(f"b42-run-{os.getpid()}-"), mine.name)
            self.assertTrue(mine.is_dir())
            MODULE.own_tmpdir()                          # never adopts an existing directory
            self.assertNotEqual(Path(os.environ["TMPDIR"]), mine)

    def test_a_tmp_that_cannot_be_written_costs_no_verb(self):
        with patch.object(MODULE, "own_tmpdir", side_effect=OSError("read-only")), \
                patch.object(MODULE, "Path"), \
                patch.object(MODULE, "cmd_list", side_effect=SystemExit(0)) as listed, \
                patch.object(sys, "argv", ["group-manager.py", "list"]):
            with self.assertRaises(SystemExit):
                MODULE.main()
            listed.assert_called_once()



class SecretFieldsInScreenshotsTests(unittest.TestCase):
    """v04b-309: a screenshot never shows a password a field holds — not a `type=password` box (dots by itself), and
    not a page that draws its password as a plain box (InterNIC's portal): each is covered by Playwright's `mask`."""

    def test_every_shot_covers_the_secret_fields(self):
        seen = {}

        class Page:
            def locator(self, css):
                seen["css"] = css
                return ("locator", css)

            def screenshot(self, **options):
                seen.update(options)

        MODULE._shot(Page(), path="x.png", timeout=1)
        self.assertEqual(seen["mask"], [("locator", MODULE.SECRET_INPUTS)])
        for kind in ("input[type=password]", "input[name*=pass i]", "input[autocomplete=one-time-code]"):
            self.assertIn(kind, MODULE.SECRET_INPUTS)
        self.assertEqual(seen["path"], "x.png")

    def test_no_screenshot_is_taken_around_the_mask(self):
        source = PATH.read_text(encoding="utf-8")
        calls = [line.strip() for line in source.splitlines() if "page.screenshot(" in line]
        self.assertEqual(len(calls), 1, calls)
        self.assertTrue(calls[0].startswith("return page.screenshot(mask=[page.locator(SECRET_INPUTS)]"), calls)

    def test_a_frame_that_detaches_is_listed_again_and_never_fails_the_shot_or_unmasks_the_page(self):
        tried = []

        class Frame:
            def locator(self, css):
                return ("frame", css)

        main = Frame()

        class Page:
            frames, main_frame = [main, Frame()], main

            def locator(self, css):
                return ("page", css)

            def screenshot(self, **options):
                tried.append(len(options["mask"]))
                if len(tried) < 3:
                    raise RuntimeError("Page.screenshot: Frame was detached")
                return b"png"

        self.assertEqual(MODULE._shot(Page(), path="x.png"), b"png")
        self.assertEqual(tried, [2, 2, 1])            # with the frames twice, then the page alone — always masked

        class Broken(Page):
            def screenshot(self, **options):
                raise RuntimeError("Timeout 30000ms exceeded")

        with self.assertRaises(RuntimeError):         # any other failure is said as it is, not retried
            MODULE._shot(Broken(), path="x.png")

    def test_a_secret_field_inside_a_frame_is_covered_too(self):
        seen = {}

        class Frame:
            def __init__(self, name):
                self.name = name

            def locator(self, css):
                return (self.name, css)

        main, inner = Frame("main"), Frame("iframe")

        class Page:
            frames, main_frame = [main, inner], main

            def locator(self, css):
                return ("page", css)

            def screenshot(self, **options):
                seen.update(options)

        MODULE._shot(Page(), path="x.png")
        self.assertEqual(seen["mask"], [("page", MODULE.SECRET_INPUTS), ("iframe", MODULE.SECRET_INPUTS)])
        for kind in ("input[placeholder*=סיסמ]", "input[aria-label*=password i]"):
            self.assertIn(kind, MODULE.SECRET_INPUTS)


class SlotSignInTests(unittest.TestCase):
    """v04b-305: `task login <slug> <slot id>` signs in with a slot in «סודות» — the generic flow (login_flows.py), the
    slot leased by its own id, the password typed only on the host the slot names."""
    SLOT = "browser-login-www-shop-test-co-il"
    ENV = {"BROWSER_LOGIN_WWW_SHOP_TEST_CO_IL_USER": "office.account",
           "BROWSER_LOGIN_WWW_SHOP_TEST_CO_IL_PASSWORD": "Zq9-slot-gm-test-value",
           "BROWSER_LOGIN_WWW_SHOP_TEST_CO_IL_URL": "https://www.shop-test.co.il/login"}

    def test_a_slot_takes_the_generic_flow_bound_to_its_host(self):
        asked = []
        with patch.object(MODULE, "lease_connection", lambda cid: asked.append(cid) or dict(self.ENV)):
            flow, user, password = MODULE.login_credential(self.SLOT)
        self.assertEqual(asked, [self.SLOT])
        self.assertEqual(flow["url"], "https://www.shop-test.co.il/login")
        self.assertEqual(flow["pass_host"], "www.shop-test.co.il")
        self.assertEqual(user, "office.account")

    def test_an_empty_slot_is_refused_by_its_own_name(self):
        with patch.object(MODULE, "lease_connection", lambda cid: {}):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.login_credential(self.SLOT)
        self.assertEqual(caught.exception.code, "credential_not_configured")
        self.assertIn(self.SLOT, str(caught.exception))

    def test_a_name_that_is_neither_a_flow_nor_a_slot_is_still_refused(self):
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.login_credential("nowhere")
        self.assertEqual(caught.exception.code, "unknown_login_site")

    def test_a_slots_one_time_code_is_a_persons_step_with_one_notice(self):
        """v04b-306: a slot's site that asks a code (an SMS) — the person's step, named, one notice with the link."""
        notices, twins = [], []
        slot = "browser-login-www-shop-test-co-il"
        flow = {"url": "https://www.shop-test.co.il/login", "user": ["input#u"], "pass": ["input#p"],
                "submit": ["button#go"], "logged_out": "input#p", "pass_host": "www.shop-test.co.il"}

        class Field:
            first = property(lambda self: self)

            def __init__(self, page):
                self.page = page

            def element_handle(self, timeout=0):
                return self

            def wait_for(self, state="visible", timeout=0):
                pass

            def fill(self, value, timeout=0):
                self.page.typed.append(len(value))

            def click(self, timeout=0):
                pass

            def count(self):
                return 1

            def evaluate_all(self, js):
                return 0

        class Page:
            url = "https://www.shop-test.co.il/login"
            typed = []

            def locator(self, css):
                return Field(self)

        with patch.object(MODULE, "await_login_or_otp", lambda page, logged_out: "input[name=otp]"),                 patch.object(MODULE, "human_handoff", lambda slug, body, since=None, body_en=None: notices.append(body) or twins.append(body_en) or "LINK"),                 patch.object(MODULE, "totp_code", lambda *a: self.fail("a slot's code was asked of the vault")):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE._sign_in({"created_at": 1}, "dgo-2417", slot, flow, Page(), None,
                                ["office.account", "Zq9-slot-gm-test-value"])
        self.assertEqual(caught.exception.code, "second_step_needed")
        self.assertIn("one-time code", str(caught.exception))
        self.assertIn("LINK", str(caught.exception))
        self.assertEqual(len(notices), 1, notices)
        self.assertNotIn("Zq9-slot-gm-test-value", str(caught.exception) + " ".join(notices))
        # the English twin (DGO-3313): the same person's step, in English
        self.assertEqual(twins, ["www.shop-test.co.il: a one-time code — finish it in the office browser, and the task "
                                 "continues"])

    def test_a_refused_lease_is_said_as_refused_never_as_an_empty_slot(self):
        class Answer:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"env": {}, "granted": [], "refused": [
                    {"id": SlotSignInTests.SLOT, "reason": "'x' is not in browser42-task-runner's declared connections[]"}
                ]}).encode()

        with patch.object(MODULE, "urlopen", lambda request, timeout=0: Answer()):
            with self.assertRaises(MODULE.BrowserTaskError) as caught:
                MODULE.lease_connection(self.SLOT)
        self.assertEqual(caught.exception.code, "credential_refused")
        self.assertIn("declared connections", str(caught.exception))

    def test_a_plain_http_page_never_gets_an_https_slots_password(self):
        typed = []

        class Box:
            first = property(lambda self: self)

            def element_handle(self, timeout=0):
                return self

            def wait_for(self, state="visible", timeout=0):
                pass

            def fill(self, value, timeout=0):
                typed.append(len(value))

        class Page:
            url = "http://www.shop-test.co.il/login"

            def locator(self, css):
                return Box()

        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.fill_first(Page(), ["input[type=password]"], "Zq9-slot-gm-test-value", "password",
                              host="www.shop-test.co.il", scheme="https")
        self.assertEqual(caught.exception.code, "login_wrong_page")
        self.assertEqual(typed, [])

    def test_the_user_name_is_not_typed_on_another_host_either(self):
        typed = []

        class Box:
            first = property(lambda self: self)

            def element_handle(self, timeout=0):
                return self

            def wait_for(self, state="visible", timeout=0):
                pass

            def fill(self, value, timeout=0):
                typed.append(len(value))

            def evaluate_all(self, js):
                return 0

        class Page:
            url = "https://sso.other.example/login"

            def locator(self, css):
                return Box()

        flow = {"url": "https://www.shop-test.co.il/login", "user": ["input#u"], "pass": ["input#p"],
                "submit": ["button#go"], "logged_out": "input#p", "pass_host": "www.shop-test.co.il",
                "pass_scheme": "https"}
        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE._sign_in({"created_at": 1}, "dgo-2416", self.SLOT, flow, Page(), None,
                            ["office.account", "Zq9-slot-gm-test-value"])
        self.assertEqual(caught.exception.code, "login_wrong_page")
        self.assertEqual(typed, [], "the account name was typed on another host")

    def test_a_password_field_on_another_host_gets_nothing_typed(self):
        typed = []

        class Box:
            first = property(lambda self: self)

            def element_handle(self, timeout=0):
                return self

            def wait_for(self, state="visible", timeout=0):
                pass

            def fill(self, value, timeout=0):
                typed.append(len(value))

        class Page:
            url = "https://login.attacker.example/pwd"

            def locator(self, css):
                return Box()

        with self.assertRaises(MODULE.BrowserTaskError) as caught:
            MODULE.fill_first(Page(), ["input[type=password]"], "Zq9-slot-gm-test-value", "password",
                              host="www.shop-test.co.il")
        self.assertEqual(caught.exception.code, "login_wrong_page")
        self.assertEqual(typed, [])
        self.assertNotIn("Zq9-slot-gm-test-value", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
