import importlib.util
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


PATH = Path(__file__).with_name("reaper.py")
SPEC = importlib.util.spec_from_file_location("browser42_reaper", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def write_task(directory: str, slug: str, task: dict) -> Path:
    path = Path(directory) / slug / "task.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(task))
    return path


class ReaperLaneReconciliationTests(unittest.TestCase):
    """R-lane: a task that dies before finish must not leave its any-concurrency
    tab lane open forever. The reaper closes lanes for terminal (or zombie-allocated)
    tasks that have no live tagged tab."""

    def setUp(self):
        self._spans = MODULE.SPANS_ENABLED
        self._closed = set(MODULE.LANE_CLOSED)
        MODULE.SPANS_ENABLED = True
        MODULE.LANE_CLOSED.clear()

    def tearDown(self):
        MODULE.SPANS_ENABLED = self._spans
        MODULE.LANE_CLOSED.clear()
        MODULE.LANE_CLOSED.update(self._closed)

    def reconcile(self, directory, live, closed, now=1_000_000):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp)), \
                patch.object(MODULE, "span_close_tab", closed):
            for slug, task in directory.items():
                write_task(tmp, slug, task)
            MODULE.reconcile_lanes(set(live), now=now)

    def test_terminal_task_without_live_tab_closes_lane(self):
        closed = []
        now = 1_000_000
        self.reconcile({"old": {"slug": "old", "state": "finished", "created_at": now - 5000}}, [],
                       lambda slug, opened_at, status: closed.append((slug, status)))
        self.assertEqual(closed, [("old", "reaped")])
        self.assertIn("old", MODULE.LANE_CLOSED)

    def test_live_tagged_tab_spares_lane(self):
        closed = []
        now = 1_000_000
        self.reconcile({"live": {"slug": "live", "state": "active", "created_at": now - 10}}, ["live"],
                       lambda slug, opened_at, status: closed.append(slug))
        self.assertEqual(closed, [])

    def test_allocated_zombie_closes_lane_after_timeout(self):
        closed = []
        now = 1_000_000
        self.reconcile({"zombie": {"slug": "zombie", "state": "allocated", "created_at": now - MODULE.ALLOC_LANE_TIMEOUT - 1}}, [],
                       lambda slug, opened_at, status: closed.append(slug))
        self.assertEqual(closed, ["zombie"])

    def test_allocated_recent_task_spares_lane(self):
        closed = []
        now = 1_000_000
        self.reconcile({"queued": {"slug": "queued", "state": "allocated", "created_at": now - 5}}, [],
                       lambda slug, opened_at, status: closed.append(slug))
        self.assertEqual(closed, [])

    def test_active_task_without_tagged_tab_still_spares_lane(self):
        # An actively-working task may momentarily have no tagged tab (between
        # allocate and claim); only terminal states and zombie-allocated are closed.
        closed = []
        now = 1_000_000
        self.reconcile({"busy": {"slug": "busy", "state": "active", "created_at": now - 60}}, [],
                       lambda slug, opened_at, status: closed.append(slug))
        self.assertEqual(closed, [])

    def test_unknown_slug_spares_lane(self):
        closed = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp)), \
                patch.object(MODULE, "span_close_tab", lambda *a: closed.append(a)):
            MODULE.reconcile_lanes(set())
        self.assertEqual(closed, [])

    def test_lane_closed_once_per_process(self):
        closed = []
        now = 1_000_000
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp)), \
                patch.object(MODULE, "span_close_tab", lambda slug, opened_at, status: closed.append(slug)):
            write_task(tmp, "done", {"slug": "done", "state": "finished", "created_at": now - 9000})
            MODULE.reconcile_lanes(set())
            MODULE.reconcile_lanes(set())
        self.assertEqual(closed, ["done"])


class ReaperLanesAcrossRestartsTests(unittest.TestCase):
    """msg 2975: every restart closed every finished task's lane again — 705 posts, 65 minutes, no sweep meanwhile.
    The closed set outlives the process, and a pass stops at its budget."""

    def setUp(self):
        self._spans = MODULE.SPANS_ENABLED
        self._closed = set(MODULE.LANE_CLOSED)
        MODULE.SPANS_ENABLED = True
        MODULE.LANE_CLOSED.clear()

    def tearDown(self):
        MODULE.SPANS_ENABLED = self._spans
        MODULE.LANE_CLOSED.clear()
        MODULE.LANE_CLOSED.update(self._closed)

    def test_a_pass_stops_at_its_budget_and_the_next_one_goes_on(self):
        closed, t = [], [0.0]

        def post(slug, opened_at, status):
            closed.append(slug)
            t[0] += 6.0                  # each post: six seconds (the span service measured slow that hour)
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp)), \
                patch.object(MODULE, "LANE_PASS_BUDGET_S", 10.0), \
                patch.object(MODULE, "span_close_tab", post):
            for slug in ("a", "b", "c"):
                write_task(tmp, slug, {"slug": slug, "state": "finished", "created_at": 1})
            MODULE.reconcile_lanes(set(), clock=lambda: t[0])
            first = list(closed)
            MODULE.reconcile_lanes(set(), clock=lambda: t[0])
        self.assertEqual(len(first), 2)                  # 0 and 6 are inside the 10 s; at 12 the pass stops
        self.assertEqual(sorted(closed), ["a", "b", "c"])  # the next pass closes the third, and only it

    def test_lanes_closed_before_a_restart_are_not_closed_again(self):
        closed = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp) / "tasks"), \
                patch.object(MODULE, "LANES_CLOSED_FILE", Path(tmp) / "lanes-closed.json"), \
                patch.object(MODULE, "span_close_tab", lambda slug, opened_at, status: closed.append(slug)):
            write_task(str(Path(tmp) / "tasks"), "done", {"slug": "done", "state": "finished", "created_at": 1})
            MODULE.reconcile_lanes(set())
            MODULE.save_lanes_closed()
            MODULE.LANE_CLOSED.clear()                     # the process ends; a new one starts
            self.assertEqual(MODULE.load_lanes_closed(), 1)
            MODULE.reconcile_lanes(set())
        self.assertEqual(closed, ["done"])

    def test_a_post_the_span_service_did_not_take_is_asked_again_and_never_saved_as_closed(self):
        tries = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp) / "tasks"), \
                patch.object(MODULE, "LANES_CLOSED_FILE", Path(tmp) / "lanes-closed.json"), \
                patch.object(MODULE, "span_close_tab",
                             lambda slug, opened_at, status: tries.append(slug) or len(tries) > 1):
            write_task(str(Path(tmp) / "tasks"), "done", {"slug": "done", "state": "finished", "created_at": 1})
            MODULE.reconcile_lanes(set())                  # the service is down: False
            self.assertNotIn("done", MODULE.LANE_CLOSED)
            MODULE.reconcile_lanes(set())                  # it is back: True
            MODULE.save_lanes_closed()
            saved = json.loads((Path(tmp) / "lanes-closed.json").read_text())["slugs"]
        self.assertEqual(tries, ["done", "done"])
        self.assertEqual(saved, ["done"])

    def test_a_half_written_or_wrong_file_is_read_as_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lanes-closed.json"
            with patch.object(MODULE, "LANES_CLOSED_FILE", path):
                for text in ('{"slugs": ["a", "b"', '{"slugs": 5}', '{"slugs": true}', "\x00\x00"):
                    path.write_text(text)
                    self.assertEqual(MODULE.load_lanes_closed(), 0, text)
                path.write_text('{"slugs": ["a", 7, "b"]}')
                self.assertEqual(MODULE.load_lanes_closed(), 2)
        self.assertEqual(MODULE.LANE_CLOSED, {"a", "b"})

    def test_the_file_keeps_only_tasks_that_still_exist(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp) / "tasks"), \
                patch.object(MODULE, "LANES_CLOSED_FILE", Path(tmp) / "lanes-closed.json"):
            write_task(str(Path(tmp) / "tasks"), "kept", {"slug": "kept", "state": "finished"})
            MODULE.LANE_CLOSED.update({"kept", "retired"})  # «retired»'s directory went with retention
            MODULE.save_lanes_closed()
            saved = json.loads((Path(tmp) / "lanes-closed.json").read_text())["slugs"]
        self.assertEqual(saved, ["kept"])

    def test_no_file_or_an_unwritable_one_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(MODULE, "LANES_CLOSED_FILE", Path(tmp) / "missing" / "lanes-closed.json"), \
                patch.object(MODULE, "TASKS_DIR", Path(tmp)):
            self.assertEqual(MODULE.load_lanes_closed(), 0)
            MODULE.LANE_CLOSED.add("x")
            MODULE.save_lanes_closed()                     # no folder for it: said nowhere, raises nothing
        self.assertEqual(MODULE.LANE_CLOSED, {"x"})


class DeadArtifactsTests(unittest.TestCase):
    def test_a_new_reaper_removes_what_a_dead_one_left_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as base, patch.object(MODULE.tempfile, "gettempdir", return_value=base):
            (Path(base) / "playwright-artifacts-dead1").mkdir()
            (Path(base) / "playwright-artifacts-dead2" / "x").mkdir(parents=True)
            (Path(base) / "other").mkdir()
            self.assertEqual(MODULE.remove_dead_artifacts(), 2)
            self.assertEqual(sorted(p.name for p in Path(base).iterdir()), ["other"])


class LiveTaskTests(unittest.TestCase):
    """Only a task being driven keeps the browser awake (DGO-1921)."""

    def live(self, *states):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "TASKS_DIR", Path(tmp)):
            for i, state in enumerate(states):
                write_task(tmp, f"t{i}", {"slug": f"t{i}", "state": state})
            return MODULE.live_task_exists()

    def test_a_driven_task_holds_the_browser(self):
        for state in ("allocated", "active", "verifying"):
            self.assertTrue(self.live("finished", state), state)

    def test_a_verified_task_nobody_finished_does_not(self):
        """nf36-marketingweek sat in `accepted` from 2026-11-05 and the browser never slept again."""
        self.assertFalse(self.live("accepted", "finished", "stalled", "closed", "rejected"))


class SavedTabsTests(unittest.TestCase):
    """The tabs a sleep writes down (DGO-1336): a sign-in's state or one-time code never reaches the volume."""

    def test_a_sign_in_tab_is_saved_by_host_and_path_and_every_other_tab_whole(self):
        pages = [types.SimpleNamespace(url=u) for u in (
            "https://accounts.google.com/o/oauth2/v2/auth?client_id=x&state=desktop:u.n",
            "https://claude.ai/login/popup-google-auth?code=4/abc&scope=email",
            "https://claude.com/cai/login/app-google-auth?open_in_browser=1&hop_nonce=n",
            "https://docs.example/guide?page=2", "about:blank", "https://docs.example/guide?page=2")]
        browser = types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=pages)])
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "LAST_TABS", Path(tmp) / "last-tabs.json"):
            self.assertEqual(MODULE.save_tabs(browser), 4)
            saved = json.loads((Path(tmp) / "last-tabs.json").read_text())["urls"]
        self.assertEqual(saved, ["https://accounts.google.com/o/oauth2/v2/auth", "https://claude.ai/login/popup-google-auth",
                                 "https://claude.com/cai/login/app-google-auth", "https://docs.example/guide?page=2"])
        self.assertNotRegex(json.dumps(saved), r"code=|state=|hop_nonce=")


class SurvivingTests(unittest.TestCase):
    """What failed on 2026-11-06 and cost three days (the office browser's own item).

    The reaper's driver grew into its container's ceiling and was killed; the python half then sat
    on a call that never returned, wrote no tab list, and every other playwright caller hung 30 s.
    These are the parts that make that impossible to repeat silently."""

    def test_an_empty_set_never_overwrites_the_saved_tabs(self):
        """A browser that has just started holds nothing but its own new tab. Writing that over the
        list is how six tab addresses were lost at 06:01:48 on 2026-11-09."""
        browser = types.SimpleNamespace(contexts=[types.SimpleNamespace(
            pages=[types.SimpleNamespace(url="chrome://newtab/"), types.SimpleNamespace(url="about:blank")])])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "last-tabs.json"
            path.write_text(json.dumps({"saved_at": 1, "urls": ["https://example.com/kept"]}))
            with patch.object(MODULE, "LAST_TABS", path):
                self.assertEqual(MODULE.save_tabs(browser), 0)
            self.assertEqual(json.loads(path.read_text())["urls"], ["https://example.com/kept"])

    def test_a_tab_a_restore_could_not_open_stays_in_the_list(self):
        """A restore that fails on one address must not lose it: `goto` may time out with the tab
        open (kept, and counted) or with no tab at all (kept in the file for next time)."""
        opened = []

        class Context:
            def new_page(self):
                if len(opened) == 1:
                    raise RuntimeError("no tab for this one")
                page = types.SimpleNamespace(url="about:blank", goto=lambda u, **k: opened.append(u))
                return page

        browser = types.SimpleNamespace(contexts=[types.SimpleNamespace(pages=[], new_page=None)], pages=[])
        browser.contexts[0].new_page = Context().new_page
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "last-tabs.json"
            path.write_text(json.dumps({"saved_at": 1, "urls": ["https://one.example/", "https://two.example/"]}))
            with patch.object(MODULE, "LAST_TABS", path):
                self.assertEqual(MODULE.restore_tabs(browser), 1)
            self.assertEqual(json.loads(path.read_text())["urls"], ["https://two.example/"])

    def test_a_restore_opens_the_newest_up_to_the_cap_and_never_leaves_without_a_list(self):
        """19 tabs reopened together are what choked the Chrome that had them (the HP, 2026-12-24, DGO-4212)."""
        opened = []
        pages = [types.SimpleNamespace(url="about:blank"), types.SimpleNamespace(url="https://9.example/")]
        browser = types.SimpleNamespace(contexts=[types.SimpleNamespace(
            pages=pages, new_page=lambda: types.SimpleNamespace(url="about:blank", goto=lambda u, **k: opened.append(u)))])
        urls = [f"https://{n}.example/" for n in range(19)]
        with tempfile.TemporaryDirectory() as tmp:
            path, before = Path(tmp) / "last-tabs.json", Path(tmp) / "last-tabs.before.json"
            path.write_text(json.dumps({"saved_at": 1, "urls": urls}))
            with patch.object(MODULE, "LAST_TABS", path), patch.object(MODULE, "BEFORE_TABS", before), \
                    patch.object(MODULE, "MAX_TABS", 6):
                self.assertEqual(MODULE.restore_tabs(browser), 4)
                self.assertEqual(opened, urls[-4:])
                self.assertEqual(json.loads(before.read_text())["urls"], urls)
                self.assertEqual(json.loads(path.read_text())["urls"], ["https://9.example/"] + urls[-4:])
                pages.extend(types.SimpleNamespace(url=u) for u in opened)      # …and a second one opens nothing more
                self.assertEqual(MODULE.restore_tabs(browser), 0)
                self.assertEqual(len(opened), 4)

    def test_the_watchdog_clock_is_armed_only_while_driver_work_runs(self):
        """A sweep in flight past SWEEP_TIMEOUT is a dead driver; the idle-sleep wait must never look
        like one (that wait is hours long and legitimate)."""
        MODULE._SWEEPING["since"] = 0.0
        seen = {}
        MODULE._under_deadline(lambda: seen.update(since=MODULE._SWEEPING["since"]))
        self.assertEqual(MODULE._SWEEPING["since"], 0.0)
        self.assertGreater(seen["since"], 0.0)


class AwakeReasonTests(unittest.TestCase):
    """«כל מקביל» says WHY the browser is awake (C25): the HP's was awake 15 h behind a /view session while the app
    listed only «browser42-browser (running)»."""

    def reason(self, markers, idle=10, limit=120, task=False, now=10_000.0):
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "ACTIVITY_DIR", Path(tmp)):
            for name, at in markers.items():
                f = Path(tmp) / name
                f.write_text("")
                import os
                os.utime(f, (at, at))
            return MODULE.awake_reason(idle, limit, task, now)

    def test_a_live_view_is_named(self):
        self.assertIn("/view", self.reason({"viewer": 9_990, "agent": 5_000}))

    def test_a_task_wins_over_any_marker(self):
        self.assertEqual(self.reason({"viewer": 9_990}, task=True), "משימה מפעילה אותו")

    def test_no_recent_marker_says_when_it_sleeps(self):
        said = self.reason({"agent": 1_000}, idle=40)
        self.assertIn("40", said)
        self.assertIn("120", said)

    def test_sleep_off_is_said(self):
        self.assertIn("BROWSER42_IDLE_SLEEP_S=0", self.reason({}, limit=0))

    def test_the_span_is_pushed_with_its_reason_and_one_id(self):
        pushed = []
        with tempfile.TemporaryDirectory() as tmp, patch.object(MODULE, "ACTIVITY_DIR", Path(tmp)), \
                patch.object(MODULE, "span_push", pushed.append):
            MODULE.span_awake(MODULE.time.time() - 60, 5, 120, False)
            MODULE.span_asleep(MODULE.time.time() - 60)
        self.assertEqual([p["id"] for p in pushed], ["b42:awake", "b42:awake"])
        self.assertEqual([p["status"] for p in pushed], ["running", "done"])
        self.assertTrue(pushed[0]["label"].startswith("🌐 הדפדפן של הלשכה ער — "))


class ReaperGiveUpTests(unittest.TestCase):
    """A reaper that cannot connect exits for a fresh driver; a FRESH one that cannot either means Chrome is wedged
    (the HP, 2026-11-28: 15 h, CDP's websocket stuck while /json/version answered) — it asks the graceful restart."""

    def run_connect(self, tmp, fails=True):
        class Exited(Exception):
            pass

        def connect(*_a, **_k):
            if fails:
                raise TimeoutError("ws preparing")
            return "browser"

        p = types.SimpleNamespace(chromium=types.SimpleNamespace(connect_over_cdp=connect))
        with patch.object(MODULE, "GAVE_UP", Path(tmp) / ".reaper-gave-up"), \
                patch.object(MODULE, "SLEEP_REQUEST", Path(tmp) / ".sleep-request"), \
                patch.object(MODULE, "SLEEPING", Path(tmp) / ".sleeping"), \
                patch.object(MODULE, "RECONNECT_GIVE_UP", 2), \
                patch.object(MODULE.time, "sleep", lambda _s: None), \
                patch.object(MODULE.os, "_exit", lambda _c: (_ for _ in ()).throw(Exited())):
            try:
                return MODULE._connect(p)
            except Exited:
                return "exited"

    def test_a_first_give_up_exits_for_a_fresh_driver_and_leaves_chrome_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_connect(tmp), "exited")
            self.assertTrue((Path(tmp) / ".reaper-gave-up").exists())
            self.assertFalse((Path(tmp) / ".sleep-request").exists())

    def test_a_fresh_driver_giving_up_again_asks_chromes_graceful_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_connect(tmp)
            self.assertEqual(self.run_connect(tmp), "exited")
            self.assertTrue((Path(tmp) / ".sleep-request").exists())

    def test_an_old_give_up_is_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".reaper-gave-up").write_text("1000")
            self.run_connect(tmp)
            self.assertFalse((Path(tmp) / ".sleep-request").exists())

    def test_a_connect_that_holds_forgets_the_give_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_connect(tmp)
            self.assertEqual(self.run_connect(tmp, fails=False), "browser")
            self.assertFalse((Path(tmp) / ".reaper-gave-up").exists())


class FakeChrome:
    """The browser's websocket: pages by target id; the ones in `silent` never answer an evaluate."""

    def __init__(self, pages, silent=()):
        self.pages, self.silent, self.closed, self.out = dict(pages), set(silent), [], []

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False

    def send(self, text):
        m = json.loads(text)
        n, method, params = m["id"], m["method"], m["params"]
        if method == "Target.getTargets":
            infos = [{"targetId": t, "type": "page", "url": u} for t, u in self.pages.items()]
            result = {"targetInfos": infos + [{"targetId": "w", "type": "service_worker", "url": ""}]}
        elif method == "Target.attachToTarget":
            self.out.append({"method": "Target.attachedToTarget", "params": {}})      # an event is not an answer
            result = {"sessionId": "s-" + params["targetId"]}
        elif method == "Runtime.evaluate":
            if m["sessionId"][2:] in self.silent:
                return
            result = {"result": {"value": 1}}
        elif method == "Target.closeTarget":
            self.closed.append(params["targetId"])
            self.pages.pop(params["targetId"])
            result = {"success": True}
        self.out.append({"id": n, "result": result})

    def recv(self, timeout=None):
        if not self.out:
            raise TimeoutError
        return json.dumps(self.out.pop(0))


class SilentPageTests(unittest.TestCase):
    """One page that answers nobody keeps every playwright client out (the HP, 2026-12-24: four pages on a Cloudflare
    challenge, every connect ended at its 120 s) — DGO-4212."""

    PAGES = {"a": "https://a.example/", "b": "https://b.example/", "c": "https://c.example/?code=secret"}

    def setUp(self):
        MODULE._silent.clear()
        self.addCleanup(MODULE._silent.clear)

    def rounds(self, chrome, times, tmp, state=None, task=False, viewed=None):
        activity = Path(tmp) / ".activity"
        activity.mkdir(exist_ok=True)
        if viewed is not None:
            (activity / "viewer").touch()
            MODULE.os.utime(activity / "viewer", (MODULE.time.time() - viewed,) * 2)
        handoffs = Path(tmp) / "handoffs"
        handoffs.mkdir(exist_ok=True)
        if state:
            (handoffs / "x.json").write_text(json.dumps({"state": state}))
        client = types.ModuleType("websockets.sync.client")
        client.connect = lambda *_a, **_k: chrome
        said = types.SimpleNamespace(read=lambda *_a: b'{"webSocketDebuggerUrl": "ws://x/devtools/browser/1"}')

        class Answer:
            def __enter__(self):
                return said

            def __exit__(self, *_a):
                return False

        modules = {"websockets": types.ModuleType("websockets"), "websockets.sync": types.ModuleType("websockets.sync"),
                   "websockets.sync.client": client}
        with patch.dict("sys.modules", modules), patch.object(MODULE, "urlopen", lambda *_a, **_k: Answer()), \
                patch.object(MODULE, "HANDOFFS_DIR", handoffs), patch.object(MODULE, "ACTIVITY_DIR", activity), \
                patch.object(MODULE, "LAST_TABS", Path(tmp) / "last-tabs.json"), \
                patch.object(MODULE, "live_task_exists", lambda: task):
            return [MODULE.drop_silent_pages() for _ in range(times)]

    def test_a_page_silent_after_two_failed_connects_is_closed_and_not_reopened(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "last-tabs.json").write_text(json.dumps({"urls": ["https://a.example/", "https://b.example/"]}))
            chrome = FakeChrome(self.PAGES, silent={"b"})
            self.assertEqual(self.rounds(chrome, 2, tmp), [0, 1])
            self.assertEqual(chrome.closed, ["b"])
            self.assertEqual(json.loads((Path(tmp) / "last-tabs.json").read_text())["urls"], ["https://a.example/"])

    def test_the_tabs_are_written_down_while_no_connect_holds_and_nothing_listed_is_lost(self):
        listed = [{"type": "page", "url": u} for u in ("https://a.example/", "about:blank", "https://a.example/",
                                                        "https://b.example/cb?code=secret")] + [{"type": "iframe", "url": "https://x/"}]

        class Answer:
            def __enter__(self):
                return types.SimpleNamespace(read=lambda: json.dumps(listed).encode())

            def __exit__(self, *_a):
                return False

        with tempfile.TemporaryDirectory() as tmp:
            last = Path(tmp) / "last-tabs.json"
            with patch.object(MODULE, "LAST_TABS", last), patch.object(MODULE, "urlopen", lambda *_a, **_k: Answer()):
                MODULE.note_tabs()
                self.assertEqual(json.loads(last.read_text())["urls"], ["https://b.example/cb", "https://a.example/"])
                last.write_text('{"urls": ["https://kept.example/", "https://a.example/"]}')
                MODULE.note_tabs()
                self.assertEqual(json.loads(last.read_text())["urls"], ["https://kept.example/", "https://a.example/", "https://b.example/cb"])

    def test_a_page_that_answers_the_second_time_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            chrome = FakeChrome(self.PAGES, silent={"b"})
            self.rounds(chrome, 1, tmp)
            chrome.silent = {"c"}
            self.assertEqual(self.rounds(chrome, 1, tmp), [0])
            self.assertEqual(chrome.closed, [])

    def test_when_most_pages_are_silent_it_is_the_browser_and_none_is_closed(self):
        for silent in (set(self.PAGES), {"a", "b"}):
            with tempfile.TemporaryDirectory() as tmp:
                chrome = FakeChrome(self.PAGES, silent=silent)
                self.assertEqual(self.rounds(chrome, 4, tmp), [0, 0, 0, 0])
                self.assertEqual(chrome.closed, [])

    def test_a_live_view_keeps_every_page_and_an_old_one_does_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            chrome = FakeChrome(self.PAGES, silent={"b"})
            self.assertEqual(self.rounds(chrome, 3, tmp, viewed=10), [0, 0, 0])
            self.assertEqual(self.rounds(chrome, 2, tmp, viewed=600), [0, 1])

    def test_a_driven_task_or_a_person_at_a_sign_in_keeps_every_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            chrome = FakeChrome(self.PAGES, silent={"b"})
            self.assertEqual(self.rounds(chrome, 3, tmp, task=True), [0, 0, 0])
            self.assertEqual(self.rounds(chrome, 3, tmp, state="needed"), [0, 0, 0])
            self.assertEqual(self.rounds(chrome, 2, tmp, state="done"), [0, 1])

    def test_a_connect_that_waited_asks_the_pages_and_one_refused_at_once_or_a_sleeping_browser_does_not(self):
        for asleep, slow, expected in ((False, 0, 1), (True, 0, 0), (False, 60, 0)):
            with tempfile.TemporaryDirectory() as tmp:
                marker = Path(tmp) / ".sleeping"
                answers, asked = [TimeoutError("x"), "browser"], []

                def connect(*_a, _answers=answers, _asleep=asleep, _marker=marker, **_k):
                    self.assertFalse(_marker.exists(), "a connect is a launch: never of a browser that sleeps")
                    if _asleep:
                        _marker.write_text("1")             # it was put to sleep while this connect waited
                    said = _answers.pop(0)
                    if isinstance(said, Exception):
                        raise said
                    return said

                p = types.SimpleNamespace(chromium=types.SimpleNamespace(connect_over_cdp=connect))
                with patch.object(MODULE, "GAVE_UP", Path(tmp) / "g"), patch.object(MODULE, "SLEEPING", Path(tmp) / ".sleeping"), \
                        patch.object(MODULE, "SLEEP_REQUEST", Path(tmp) / ".sleep-request"), \
                        patch.object(MODULE.time, "sleep", lambda s, m=marker: m.unlink(missing_ok=True) if s == 5 else None), \
                        patch.object(MODULE, "SLOW_CONNECT_S", slow), patch.dict(MODULE._silent, {"b": 1}), \
                        patch.object(MODULE, "note_tabs", lambda: None), \
                        patch.object(MODULE, "drop_silent_pages", lambda: asked.append(1)):
                    self.assertEqual(MODULE._connect(p), "browser")
                    self.assertEqual(MODULE._silent, {})       # «in a row» ends with a connect that holds
                self.assertEqual(len(asked), expected)


class DifferentChromeTests(unittest.TestCase):
    """A Chrome that restarted behind the websocket is connected to anew: on the old connection every sweep read the
    dead one's pages (the HP, 2026-12-24: seven restarts, no tab closed, 19 against a cap of six) — DGO-4212."""

    def drive(self, ids, sweeps, drop_after=0):
        """main() with browsers «old» and «new»: → (which browser each sweep read, connects and closes in order)."""
        class Stop(BaseException):
            pass

        order, dropped, swept, made = [], set(), [], ["old", "new"]

        def connect(_p):
            name = made.pop(0)
            order.append(f"connect {name}")
            return types.SimpleNamespace(name=name, contexts=[], close=lambda: order.append(f"close {name}"),
                                         is_connected=lambda: name not in dropped)

        def reap(b):
            swept.append(b.name)
            if len(swept) == drop_after:
                dropped.add(b.name)
            if len(swept) == sweeps:
                raise Stop
            return set()

        api = types.ModuleType("playwright.sync_api")
        api.sync_playwright = lambda: types.SimpleNamespace(start=lambda: None)
        said = iter(ids)
        nowhere = Path(tempfile.gettempdir()) / "no-such-marker"
        with patch.dict("sys.modules", {"playwright": types.ModuleType("playwright"), "playwright.sync_api": api}), \
                patch.object(MODULE, "_connect", connect), patch.object(MODULE, "reap", reap), \
                patch.object(MODULE, "chrome_identity", lambda: next(said)), patch.object(MODULE, "restore_tabs", lambda _b: 0), \
                patch.object(MODULE, "remove_dead_artifacts", lambda: 0), patch.object(MODULE, "load_lanes_closed", lambda: 0), \
                patch.object(MODULE, "reconcile_lanes", lambda _s: None), patch.object(MODULE, "span_push", lambda _p: True), \
                patch.object(MODULE, "idle_sleep_s", lambda: 0), patch.object(MODULE, "live_task_exists", lambda: False), \
                patch.object(MODULE, "SLEEPING", nowhere), patch.object(MODULE, "SLEEP_REQUEST", nowhere), \
                patch.object(MODULE.threading, "Thread", lambda **_k: types.SimpleNamespace(start=lambda: None)), \
                patch.object(MODULE.time, "sleep", lambda _s: None):
            with self.assertRaises(Stop):
                MODULE.main()
        return swept, order

    def test_the_sweep_goes_on_with_a_connection_to_the_new_chrome(self):
        swept, order = self.drive(["one", "two", "two", "two", "two"], sweeps=3)
        self.assertEqual(swept, ["old", "new", "new"])      # one sweep sees the new id, the next one acts on it
        self.assertEqual(order, ["connect old", "connect new", "close old"])

    def test_a_dropped_connection_is_made_again_though_a_sweep_of_nothing_succeeds(self):
        swept, order = self.drive(["one"] * 9, sweeps=3, drop_after=1)
        self.assertEqual(swept, ["old", "new", "new"])
        self.assertEqual(order, ["connect old", "connect new"])


if __name__ == "__main__":
    unittest.main()
