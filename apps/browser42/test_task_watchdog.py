import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


PATH = Path(__file__).with_name("task-watchdog.py")
SPEC = importlib.util.spec_from_file_location("browser42_task_watchdog", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def write_task(directory: str, slug: str, task: dict) -> Path:
    path = Path(directory) / slug / "task.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(task))
    return path


class TaskWatchdogTests(unittest.TestCase):
    def setUp(self):
        self._spans = MODULE.SPANS_ENABLED
        MODULE.SPANS_ENABLED = False  # unit tests never touch the network (same as test_task_runner.py)
        self._notify = MODULE.NOTIFICATIONS_URL
        MODULE.NOTIFICATIONS_URL = ""  # …and an empty notice-centre address means "no notice" (handoff.py)

    def tearDown(self):
        MODULE.SPANS_ENABLED = self._spans
        MODULE.NOTIFICATIONS_URL = self._notify

    def test_stale_active_task_gets_stall_timeout(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "slow", {"slug": "slow", "state": "active", "stage": "inspecting", "created_at": 0, "heartbeat_at": 10, "first_activity_at": 10})
            self.assertEqual(MODULE.sweep(current=10 + MODULE.STALL_SECONDS + 1), ["slow"])
            task = json.loads(path.read_text())
            self.assertEqual(task["state"], "stalled")
            self.assertEqual(task["failure"]["code"], "stall_timeout")

    def test_a_settled_task_is_read_once_until_its_file_changes(self):
        # DGO-2818: 784 of the HP's 785 tasks were done, and each was read, locked and read again every 5 s
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "old", {"slug": "old", "state": "finished", "stage": "done", "created_at": 0})
            young = write_task(directory, "young", {"slug": "young", "state": "finished", "stage": "done", "created_at": 0})
            os.utime(path, (1, 1))                           # written long ago: remembered; `young` just now: not yet
            reads = []
            real = Path.read_text
            with patch.object(Path, "read_text", lambda self, *a, **k: reads.append(self.name) or real(self, *a, **k)):
                MODULE.sweep(current=10_000)
                MODULE.sweep(current=10_005)
                self.assertEqual(sorted(reads), ["task.json"] * 3,
                                 "a finished task read on the first pass only; one written within the second, again")
                self.assertNotIn(young, MODULE._settled)
                # …and made active again by a write (another size, another time), it is read and can stall
                path.write_text(json.dumps({"slug": "old", "state": "active", "stage": "inspecting", "created_at": 0,
                                            "heartbeat_at": 10, "first_activity_at": 10, "again": True}))
                self.assertEqual(MODULE.sweep(current=10 + MODULE.STALL_SECONDS + 1), ["old"])
            MODULE._settled.clear()
            self.assertEqual(json.loads(path.read_text())["state"], "stalled")

    def test_recent_stage_reentry_counts_as_activity(self):
        # Regression for incident 20260804-sub2: a task whose stage was entered long ago
        # but which keeps heartbeating / transitioning must NEVER be killed by a stage clock.
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            write_task(directory, "busy", {
                "slug": "busy", "state": "active", "stage": "inspecting",
                "created_at": 0, "heartbeat_at": 100,
                "first_activity_at": 10,
                "stage_timings": {"inspecting": {"entered_at": 100}},
            })
            self.assertEqual(MODULE.sweep(current=100 + MODULE.STALL_SECONDS - 1), [])

    def test_sweep_preserves_accepted_task(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "done", {"slug": "done", "state": "accepted", "heartbeat_at": 0})
            self.assertEqual(MODULE.sweep(current=999), [])
            self.assertEqual(json.loads(path.read_text())["state"], "accepted")

    def test_allocated_task_stalls_after_inactivity_budget(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "queued", {"slug": "queued", "state": "allocated", "stage": "allocated", "created_at": 100, "heartbeat_at": 100})
            # Inside the inactivity budget nothing happens...
            self.assertEqual(MODULE.sweep(current=100 + MODULE.ALLOCATED_STALL_SECONDS - 1), [])
            # ...but a silent queue (nothing heartbeats queued tasks) is stalled on the
            # short budget, not after the 30-minute total (0805c: 19 min of silence).
            self.assertEqual(MODULE.sweep(current=100 + MODULE.ALLOCATED_STALL_SECONDS + 1), ["queued"])
            self.assertEqual(json.loads(path.read_text())["failure"]["code"], "queue_timeout")

    def test_allocated_task_survives_while_heartbeating(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "busy", {"slug": "busy", "state": "allocated", "stage": "allocated", "created_at": 100, "heartbeat_at": 100 + MODULE.ALLOCATED_STALL_SECONDS + 50})
            self.assertEqual(MODULE.sweep(current=100 + MODULE.ALLOCATED_STALL_SECONDS + 60), [])
            self.assertEqual(json.loads(path.read_text())["state"], "allocated")

    def test_total_budget_runs_from_first_activity(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "long", {
                "slug": "long", "state": "active", "stage": "extracting",
                "created_at": 0, "heartbeat_at": MODULE.TOTAL_SECONDS + 50,
                "first_activity_at": 50,
            })
            current = 50 + MODULE.TOTAL_SECONDS + 1
            self.assertEqual(MODULE.sweep(current=current), ["long"])
            self.assertEqual(json.loads(path.read_text())["failure"]["code"], "task_timeout")

    def test_legacy_task_without_first_activity_anchors_on_created(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            write_task(directory, "legacy", {"slug": "legacy", "state": "active", "stage": "inspecting", "created_at": 100, "heartbeat_at": 100})
            # Inside both budgets -> survives, and no KeyError from the missing field.
            self.assertEqual(MODULE.sweep(current=150), [])

    def test_stall_closes_tab_group_and_span(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "slow", {"slug": "slow", "state": "active", "stage": "inspecting", "created_at": 10, "heartbeat_at": 10, "first_activity_at": 10})
            closed = []
            spans = []
            with patch.object(MODULE, "broker_command", side_effect=lambda command: closed.append(command) or {"ok": True, "closed": 1}), \
                    patch.object(MODULE, "span_close_tab", side_effect=lambda slug, opened_at, status: spans.append((slug, opened_at, status))):
                stalled = MODULE.sweep(current=10 + MODULE.STALL_SECONDS + 1)
            self.assertEqual(stalled, ["slow"])
            self.assertEqual(closed, [{"action": "close", "slug": "slow"}])
            self.assertEqual(spans, [("slow", 10, "error")])

    def test_stall_broker_failure_is_not_fatal(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            path = write_task(directory, "slow", {"slug": "slow", "state": "active", "stage": "inspecting", "created_at": 10, "heartbeat_at": 10, "first_activity_at": 10})
            with patch.object(MODULE, "broker_command", side_effect=RuntimeError("broker down")), \
                    patch.object(MODULE, "span_close_tab"):
                stalled = MODULE.sweep(current=10 + MODULE.STALL_SECONDS + 1)
            self.assertEqual(stalled, ["slow"])
            self.assertEqual(json.loads(path.read_text())["state"], "stalled")

    def test_stall_tells_the_owner_the_tab_is_released_and_links_the_view(self):
        # DGO-571: a stalled task is a task nobody is driving. The owner gets ONE notice that tells the
        # truth — the tab is released (the reaper would reap a terminal task's tab anyway) — and links
        # the live view, promising no tab in front. Sent before the close, with the stall as its episode.
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            write_task(directory, "slow", {"slug": "slow", "state": "active", "stage": "inspecting", "created_at": 10, "heartbeat_at": 10, "first_activity_at": 10})
            order = []
            current = 10 + MODULE.STALL_SECONDS + 1
            with patch.object(MODULE, "NOTIFICATIONS_URL", "http://notifications.test:8977"), \
                    patch.object(MODULE.handoff, "notify_human", side_effect=lambda slug, body, link, url=None, since=None, title=None, title_en=None, body_en=None: order.append(("notice", slug, body, link, url, since, title, title_en, body_en)) or True), \
                    patch.object(MODULE, "broker_command", side_effect=lambda command: order.append(("broker", command["action"])) or {"ok": True}), \
                    patch.dict("os.environ", {"CONSOLE_BASE_URL": "console.localhost:8080", "AUTH_PROTOCOL": "http"}):
                self.assertEqual(MODULE.sweep(current=current), ["slow"])
        self.assertEqual([step[0] for step in order], ["notice", "broker"])
        _, slug, body, link, url, since, title, title_en, body_en = order[0]
        self.assertEqual((slug, url, since), ("task-stalled", "http://notifications.test:8977", current))   # one row for every stall (DGO-4636)
        self.assertEqual(title_en, "The office browser — a task stopped: slow")
        # a stall is no person's step: its title says the task stopped, never «נדרש אדם» (12-14, three under load)
        self.assertEqual(title, "דפדפן הלשכה — משימה נעצרה: slow")
        self.assertEqual(link, "http://console.localhost:8080/a/browser42/")
        self.assertNotIn("/handoff/", link)
        self.assertIn("שוחררה", body)
        self.assertIn("stall_timeout", body)
        self.assertIn("inspecting", body)
        # the English twin (DGO-3313): the same facts, no Hebrew letter
        self.assertIn("released", body_en)
        self.assertIn("stall_timeout", body_en)
        self.assertIn("«inspecting»", body_en)
        self.assertFalse(any("֐" <= ch <= "׿" for ch in body_en), body_en)

    def test_a_full_queue_is_capacity_one_row_a_day_not_a_person(self):
        # DGO-2111 root 16: a task that never left the queue met a full browser. Its notice is ONE row under a
        # stable id («browser-capacity»), new once a day at the day's first timeout, counting the day's timeouts, and
        # it says no person is wanted. Not «נדרש אדם» under each slug.
        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory) / "tasks"), \
                patch.object(MODULE, "DATA", Path(directory)):
            calls = []
            first = 10 + MODULE.ALLOCATED_STALL_SECONDS + 1
            with patch.object(MODULE, "NOTIFICATIONS_URL", "http://notifications.test:8977"), \
                    patch.object(MODULE.handoff, "notify_human", side_effect=lambda slug, body, link, url=None, title=None, since=None, title_en=None, body_en=None: calls.append((slug, body, title, since, title_en, body_en)) or True), \
                    patch.object(MODULE, "broker_command", return_value={"ok": True}), \
                    patch.object(MODULE, "span_close_tab"), patch.object(MODULE, "span_watchdog_stale"):
                write_task(str(Path(directory) / "tasks"), "q1", {"slug": "q1", "state": "active", "stage": "allocated", "created_at": 10, "heartbeat_at": 10})
                self.assertEqual(MODULE.sweep(current=first), ["q1"])
                write_task(str(Path(directory) / "tasks"), "q2", {"slug": "q2", "state": "active", "stage": "allocated", "created_at": 20, "heartbeat_at": 20})
                self.assertEqual(MODULE.sweep(current=first + 60), ["q2"])
        self.assertEqual(len(calls), 2)
        self.assertEqual({c[0] for c in calls}, {"browser-capacity"}, "one stable row, never a row per task")
        self.assertEqual([c[3] for c in calls], [first, first], "the day's first timeout is its time, all day")
        self.assertIn("1 משימות", calls[0][1])
        self.assertIn("2 משימות", calls[1][1], "the count shows a queue that stays full")
        self.assertIn("«q2»", calls[1][1])
        self.assertIn("לא צעד של אדם", calls[1][1])
        self.assertNotIn("נדרש אדם", calls[1][2])
        # the English twin (DGO-3313): its own title, the same count and slug, no Hebrew letter
        self.assertEqual(calls[1][4], "The office browser is busy — tasks did not start")
        self.assertTrue(calls[1][5].startswith("2 tasks did not start today, the last one «q2»"), calls[1][5])
        self.assertIn("not a person's step", calls[1][5])
        self.assertFalse(any("֐" <= ch <= "׿" for ch in calls[1][4] + calls[1][5]))

    def _sweep_with_spans(self, task_payload: dict, current: int, spans_enabled: bool = True):
        """Run one sweep with urllib.request.urlopen mocked; returns (stalled, span POSTs)."""
        posts = []

        class _FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, timeout=None):
            posts.append({"url": request.full_url, "timeout": timeout, "body": json.loads(request.data.decode("utf-8"))})
            return _FakeResponse()

        with tempfile.TemporaryDirectory() as directory, patch.object(MODULE, "TASKS", Path(directory)):
            write_task(directory, task_payload["slug"], task_payload)
            with patch.object(MODULE, "urlopen", side_effect=fake_urlopen), \
                    patch.object(MODULE, "broker_command", return_value={"ok": True}), \
                    patch.object(MODULE, "SPANS_ENABLED", spans_enabled):
                stalled = MODULE.sweep(current=current)
        watchdog_posts = [post for post in posts if post["body"]["id"].startswith("b42:watchdog:")]
        return stalled, watchdog_posts

    def _assert_stale_span(self, post, slug, reason, current, meta):
        self.assertEqual(post["url"], MODULE.SPANS_URL)
        self.assertEqual(post["timeout"], 1.5)
        body = post["body"]
        self.assertEqual(body["id"], f"b42:watchdog:{slug}:{reason}:{int(current)}")
        self.assertEqual(body["src"], "browser42")
        self.assertEqual(body["svc"], "watchdog")
        self.assertEqual(body["svcid"], slug)
        self.assertEqual(body["label"], f"stall:{reason}")
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["s"], int(current) * 1000)
        self.assertEqual(body["e"], int(current) * 1000)
        self.assertEqual(body["d"], 0)
        self.assertEqual(body["meta"], meta)

    def test_stale_stall_timeout_posts_span(self):
        current = 10 + MODULE.STALL_SECONDS + 1
        stalled, posts = self._sweep_with_spans(
            {"slug": "slow", "state": "active", "stage": "inspecting", "created_at": 10, "heartbeat_at": 10, "first_activity_at": 10},
            current)
        self.assertEqual(stalled, ["slow"])
        self.assertEqual(len(posts), 1)
        self._assert_stale_span(posts[0], "slow", "stall_timeout", current,
                                {"slug": "slow", "reason": "stall_timeout", "stage": "inspecting",
                                 "created_at": 10, "first_activity_at": 10, "last_activity_at": 10})

    def test_stale_queue_timeout_posts_span(self):
        current = 100 + MODULE.TOTAL_SECONDS + 1
        stalled, posts = self._sweep_with_spans(
            {"slug": "queued", "state": "allocated", "stage": "allocated", "created_at": 100, "heartbeat_at": 100},
            current)
        self.assertEqual(stalled, ["queued"])
        self.assertEqual(len(posts), 1)
        self._assert_stale_span(posts[0], "queued", "queue_timeout", current,
                                {"slug": "queued", "reason": "queue_timeout", "stage": "allocated",
                                 "created_at": 100, "first_activity_at": 0, "last_activity_at": 100})

    def test_stale_task_timeout_posts_span(self):
        current = 50 + MODULE.TOTAL_SECONDS + 1
        stalled, posts = self._sweep_with_spans(
            {"slug": "long", "state": "active", "stage": "extracting", "created_at": 0,
             "heartbeat_at": MODULE.TOTAL_SECONDS + 50, "first_activity_at": 50},
            current)
        self.assertEqual(stalled, ["long"])
        self.assertEqual(len(posts), 1)
        self._assert_stale_span(posts[0], "long", "task_timeout", current,
                                {"slug": "long", "reason": "task_timeout", "stage": "extracting",
                                 "created_at": 0, "first_activity_at": 50,
                                 "last_activity_at": MODULE.TOTAL_SECONDS + 50})

    def test_no_span_post_when_spans_disabled(self):
        current = 10 + MODULE.STALL_SECONDS + 1
        stalled, posts = self._sweep_with_spans(
            {"slug": "slow", "state": "active", "stage": "inspecting", "created_at": 10, "heartbeat_at": 10, "first_activity_at": 10},
            current, spans_enabled=False)
        self.assertEqual(stalled, ["slow"])
        self.assertEqual(posts, [])


class RetentionTests(unittest.TestCase):
    """Nothing the browser writes stays forever (DGO-1921)."""

    def test_old_undriven_tasks_and_old_output_go_and_everything_else_stays(self):
        import os
        now = 2_000_000_000
        old = now - 15 * 86400
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(MODULE, "TASKS", Path(tmp) / "tasks"), patch.object(MODULE, "OUTPUT", Path(tmp) / "output"), \
                patch.object(MODULE, "PRUNED", Path(tmp) / ".pruned"), \
                patch.object(MODULE, "TASK_KEEP_DAYS", 14), patch.object(MODULE, "OUTPUT_KEEP_DAYS", 7):
            tasks = Path(tmp) / "tasks"
            gone = [write_task(tasks, s, {"slug": s, "state": st}) for s, st in
                    (("done", "finished"), ("verified", "accepted"), ("dead", "stalled"))]
            driven = write_task(tasks, "driven", {"slug": "driven", "state": "active"})
            recent = write_task(tasks, "recent", {"slug": "recent", "state": "finished"})
            for path in gone + [driven]:
                os.utime(path, (old, old))
            os.utime(recent, (now - 86400, now - 86400))
            output = Path(tmp) / "output"
            output.mkdir()
            (output / "console-old.log").write_text("x")
            (output / "console-new.log").write_text("x")
            (output / ".gitkeep").write_text("")      # the checkout's: a second reader caught it pruned
            for name in ("console-old.log", ".gitkeep"):
                os.utime(output / name, (old, old))
            os.utime(output / "console-new.log", (now, now))
            (Path(tmp) / ".pruned" / "cut-short-1" / "screenshots").mkdir(parents=True)   # an unfinished delete
            removed = MODULE.prune(now)
            self.assertEqual(removed, {"tasks": 3, "output": 1})
            self.assertTrue(all(not p.parent.exists() for p in gone))
            self.assertTrue(driven.exists())
            self.assertTrue(recent.exists())
            self.assertEqual(sorted(p.name for p in tasks.iterdir()), ["driven", "recent"])
            self.assertFalse((Path(tmp) / ".pruned" / "cut-short-1").exists())
            self.assertEqual(sorted(p.name for p in output.iterdir()), [".gitkeep", "console-new.log"])

    def test_one_pass_removes_at_most_its_limit(self):
        import os
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(MODULE, "TASKS", Path(tmp) / "tasks"), patch.object(MODULE, "OUTPUT", Path(tmp) / "none"), \
                patch.object(MODULE, "PRUNED", Path(tmp) / ".pruned"), patch.object(MODULE, "TASK_KEEP_DAYS", 14):
            for i in range(5):
                os.utime(write_task(Path(tmp) / "tasks", f"t{i}", {"slug": f"t{i}", "state": "finished"}), (0, 0))
            self.assertEqual(MODULE.prune(2_000_000_000, limit=2)["tasks"], 2)
            self.assertEqual(len(list((Path(tmp) / "tasks").iterdir())), 3)

    def test_zero_keeps_everything(self):
        import os
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(MODULE, "TASKS", Path(tmp)), patch.object(MODULE, "OUTPUT", Path(tmp) / "none"), \
                patch.object(MODULE, "PRUNED", Path(tmp) / ".pruned"), \
                patch.object(MODULE, "TASK_KEEP_DAYS", 0), patch.object(MODULE, "OUTPUT_KEEP_DAYS", 0):
            path = write_task(tmp, "done", {"slug": "done", "state": "finished"})
            os.utime(path, (0, 0))
            self.assertEqual(MODULE.prune(), {"tasks": 0, "output": 0})
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()