#!/usr/bin/env python3
"""test_host_floor — a scheduled pass answers to the host's memory, as a build does (DGO-3095 S1; standard library
only; G72 runs it).

    python3 apps/newsflow/test_host_floor.py

On 2026-12-09 run 175 (246 sources, the office's Chromium +1.2 GB) took Windows from 840 to 550 MB free, and the pass
after it took it to 375 MB. Pinned here, with machine's answer faked:
1. host_free_mb reads machine's `/api/power` → `host` fact in MB; no fact (None, a missing field, machine away) is None.
2. quiet() waits while the host is under HOST_MIN_MB, says so once, and goes as soon as the host has its floor; it
   still gives up after NEWSFLOW_QUIET_WAIT_MIN. A host with no fact holds nothing.
3. A scheduled pass stops at the source where the host falls short. The sources it reached were tried; the rest are
   «skipped: the pass stopped (the host is short of memory)» and keep their place in the rotation; `stopped` says how
   much was free. A pass asked for by hand is never stopped for it, and a host with no fact stops nothing.
4. The pass's budget is read before the host (a row past it still says «ran out of its budget», and the host is not
   asked); the host is asked at most once in HOST_ASK_S; the dry stop's row reads exactly as before.
5. The routine's own pass is the scheduled one: schedule() calls collect(None, scheduled=True).
"""
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import tempfile
import time
import unittest
import urllib.error
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix="newsflow-host-floor-")
os.environ["NEWSFLOW_DB"] = os.path.join(TMP, "newsflow.db")
os.environ["NEWSFLOW_TASKS"] = os.path.join(TMP, "tasks.json")
os.environ["NEWSFLOW_SEEN"] = os.path.join(TMP, "source-seen.json")
os.environ["NEWSFLOW_HOST_MIN_MB"] = "1500"
# the VM's own memory is pinned too (2026-12-13): a roomy guest by default, so every case above reads only the host
MEMINFO = os.path.join(TMP, "meminfo")
os.environ["NEWSFLOW_MEMINFO"] = MEMINFO
os.environ["NEWSFLOW_GUEST_MIN_MB"] = "1500"


def guest(avail_mb):
    with open(MEMINFO, "w", encoding="utf-8") as f:
        f.write(f"MemTotal:        8137000 kB\nMemFree:          100000 kB\nMemAvailable:   {avail_mb * 1024} kB\n")


guest(4000)
spec = importlib.util.spec_from_file_location("newsflow_main_host_floor", os.path.join(HERE, "main.py"))
nf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nf)
nf.init()


class Answer:
    """What urlopen hands back: a context manager with read()."""
    def __init__(self, doc):
        self.body = json.dumps(doc).encode()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.body


class HostFreeMb(unittest.TestCase):
    def ask(self, answer):
        asked = []

        def urlopen(url, timeout=0):
            asked.append(url)
            if isinstance(answer, Exception):
                raise answer
            return Answer(answer)
        real = nf.urllib.request.urlopen
        nf.urllib.request.urlopen = urlopen
        out = io.StringIO()
        try:
            with redirect_stdout(out):
                return nf.host_free_mb(), asked, out.getvalue()
        finally:
            nf.urllib.request.urlopen = real

    def setUp(self):
        nf._UNKNOWN_SAID.clear()

    def test_the_fact_in_mb(self):
        free, asked, said = self.ask({"host": {"os": "windows", "mem_free": 900 << 20, "mem_total": 16 << 30,
                                               "age_s": 12}})
        self.assertEqual(free, 900)
        self.assertEqual(asked, [nf.MACHINE + "/api/power"])
        self.assertEqual(said, "")

    def test_no_fact_is_none(self):
        for answer in ({"host": None}, {}, {"host": {"os": "windows"}}, ["not", "machine"],
                       urllib.error.URLError("refused"), TimeoutError("timed out")):
            self.assertIsNone(self.ask(answer)[0], answer)

    def test_no_fact_is_said_once_with_why(self):
        said = [self.ask(urllib.error.URLError("refused"))[2], self.ask({"host": None})[2]]
        self.assertIn("the host's memory is not known: machine did not answer (URLError)", said[0])
        self.assertIn("a scheduled pass is not held for it", said[0])
        self.assertEqual(said[1], "", "said once a process, not every 2 minutes")
        nf._UNKNOWN_SAID.clear()
        self.assertIn("machine has no fresh fact of the host", self.ask({"host": None})[2])


class Clock:
    """quiet()'s time: sleep moves it on, nothing really waits."""
    def __init__(self):
        self.now = 1_000_000.0
        self.slept = 0

    def time(self):
        return self.now

    def sleep(self, s):
        self.now += s
        self.slept += 1


class Quiet(unittest.TestCase):
    def run_quiet(self, frees, load=0.1, wait_min="180"):
        """quiet() with the host answering `frees` in turn (the last one for ever after) and the load fixed."""
        frees = list(frees)
        clock = Clock()
        real = (nf.time, nf.host_free_mb, getattr(os, "getloadavg", None), os.environ.get("NEWSFLOW_QUIET_WAIT_MIN"))
        nf.time = clock
        nf.host_free_mb = lambda: frees.pop(0) if len(frees) > 1 else frees[0]
        os.getloadavg = lambda: (load, load, load)
        os.environ["NEWSFLOW_QUIET_WAIT_MIN"] = wait_min
        out = io.StringIO()
        try:
            with redirect_stdout(out):
                nf.quiet()
        finally:
            nf.time, nf.host_free_mb = real[0], real[1]
            if real[2] is None:
                del os.getloadavg
            else:
                os.getloadavg = real[2]
            if real[3] is None:
                os.environ.pop("NEWSFLOW_QUIET_WAIT_MIN", None)
            else:
                os.environ["NEWSFLOW_QUIET_WAIT_MIN"] = real[3]
        return clock.slept, out.getvalue()

    def test_a_short_host_holds_the_pass_until_it_has_its_floor(self):
        slept, said = self.run_quiet([500, 700, 1600])
        self.assertEqual(slept, 2)
        self.assertEqual(said.count("the host is short of memory"), 1, said)
        self.assertIn("Windows has 500 MB free, 1500 MB wanted", said)

    def test_a_host_with_its_floor_or_no_fact_holds_nothing(self):
        self.assertEqual(self.run_quiet([4000]), (0, ""))
        self.assertEqual(self.run_quiet([None]), (0, ""))

    def test_it_still_gives_up_after_its_limit(self):
        slept, said = self.run_quiet([300], wait_min="10")
        self.assertEqual(slept, 5)                        # 10 minutes of 2-minute looks, then the pass goes
        self.assertIn("the host is short of memory", said)

    def test_the_load_still_holds_it_and_each_reason_is_said_once(self):
        cores = os.cpu_count() or 1
        slept, said = self.run_quiet([500], load=cores + 1, wait_min="6")
        self.assertEqual(slept, 3)
        self.assertEqual(said.count("the machine is busy"), 1, said)
        self.assertEqual(said.count("the host is short of memory"), 1, said)


def add(url, title, source, category, at):
    """An article in the store, as a pass before this one kept it (test_efficiency's own helper)."""
    c = sqlite3.connect(nf.DB)
    c.execute("insert or ignore into articles(url_key,url,title,source,category,found_at,first_seen_at) values (?,?,?,?,?,?,?)",
              (nf.url_key(url), url, title, source, category, at, at))
    c.commit()
    c.close()


class Pass(unittest.TestCase):
    """collect() against a fake office browser (`reads(slug)`: does that page give links) and a host answering `frees`
    in turn, one per ask (the last one for ever after). HOST_ASK_S is 0 unless a test says otherwise, so every source
    asks."""

    def run_pass(self, sources, frees, scheduled, reads=lambda s: True, gave=(), ask_s=0, budget=None):
        with open(nf.SEEN, "w") as fh:
            json.dump({s: 1000.0 + i for i, s in enumerate(sources)}, fh)
        with open(nf.TASKS, "w") as fh:
            json.dump([], fh)
        at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 86400))
        for slug in gave:                                  # a source that gave an article yesterday
            add(f"https://gave.example/{slug}", f"An earlier headline that this source gave once ({slug})", slug,
                "tech", at)
        current, frees, self.asks = {}, list(frees), 0

        def b42(verb, task="", *rest, timeout=0):
            if verb == "start":
                current[task] = task.split("-", 1)[1].removesuffix("-r")
                return {"ok": True}
            if verb == "inspect":
                slug = current.get(task, "")
                if not reads(slug):
                    return {"controls": []}
                return {"controls": [{"role": "link", "handle": "h1", "href": f"https://news.example/{slug}/story",
                                      "name": f"Markets move as the central bank holds its rate for {slug}"}]}
            if verb == "js":
                return {"result": "{}"}
            return {"ok": True}

        def host():
            self.asks += 1
            return frees.pop(0) if len(frees) > 1 else frees[0]

        real = (nf.b42, nf.SOURCES, nf.publish, nf.host_free_mb, nf.HOST_ASK_S, nf.PASS_BUDGET_S)
        nf.b42, nf.SOURCES = b42, [(s, f"https://{s}.example/", "tech") for s in sources]
        nf.publish = lambda events: ""                     # never the office's real stream
        nf.host_free_mb, nf.HOST_ASK_S = host, ask_s
        if budget is not None:
            nf.PASS_BUDGET_S = budget
        try:
            with redirect_stdout(io.StringIO()):
                out = nf.collect(None, scheduled=scheduled)
        finally:
            nf.b42, nf.SOURCES, nf.publish, nf.host_free_mb, nf.HOST_ASK_S, nf.PASS_BUDGET_S = real
        with open(nf.SEEN) as fh:
            return out, json.load(fh)

    @staticmethod
    def skipped(out):
        return [s for s, v in out["report"].items() if v == "skipped: the pass stopped (the host is short of memory)"]

    def test_a_scheduled_pass_stops_where_the_host_falls_short(self):
        srcs = [f"short{i}" for i in range(6)]
        out, seen = self.run_pass(srcs, [3000, 2000, 900], scheduled=True)
        self.assertEqual(self.skipped(out), srcs[2:])
        self.assertIn("Windows has 900 MB free, 1500 MB wanted", out["stopped"])
        for i, s in enumerate(srcs):
            if i < 2:
                self.assertGreater(seen[s], 1000.0 + i, f"{s} had its turn")
            else:
                self.assertEqual(seen[s], 1000.0 + i, f"{s} was not reached and keeps its place in the rotation")

    def test_a_short_host_at_the_start_stops_it_before_the_first_source(self):
        srcs = [f"first{i}" for i in range(3)]
        out, _ = self.run_pass(srcs, [400], scheduled=True)
        self.assertEqual(self.skipped(out), srcs)

    def test_a_short_vm_names_the_vm_in_every_skipped_row(self):
        srcs = [f"vm{i}" for i in range(3)]
        guest(650)
        try:
            out, _ = self.run_pass(srcs, [3000], scheduled=True)
        finally:
            guest(4000)
        rows = [s for s, v in out["report"].items() if v == "skipped: the pass stopped (the VM is short of memory)"]
        self.assertEqual(rows, srcs)
        self.assertIn("650 MB available, 1500 MB wanted", out["stopped"])

    def test_a_pass_asked_for_by_hand_is_never_stopped_for_it(self):
        srcs = [f"hand{i}" for i in range(3)]
        out, _ = self.run_pass(srcs, [400], scheduled=False)
        self.assertEqual(self.skipped(out), [])
        self.assertEqual(out["stopped"], "")

    def test_a_host_with_no_fact_stops_nothing(self):
        srcs = [f"nofact{i}" for i in range(3)]
        out, _ = self.run_pass(srcs, [None], scheduled=True)
        self.assertEqual(self.skipped(out), [])
        self.assertEqual(out["stopped"], "")

    def test_the_budget_is_read_before_the_host(self):
        srcs = [f"late{i}" for i in range(3)]
        out, _ = self.run_pass(srcs, [400], scheduled=True, budget=-1)
        self.assertTrue(all(v.startswith("skipped: the pass ran out of its") for v in out["report"].values()),
                        out["report"])
        self.assertEqual((self.asks, out["stopped"]), (0, ""), "a row past the budget does not ask the host")

    def test_the_host_is_asked_at_most_once_a_minute(self):
        srcs = [f"once{i}" for i in range(5)]
        out, _ = self.run_pass(srcs, [4000], scheduled=True, ask_s=60)
        self.assertEqual(self.asks, 1)
        self.assertEqual(self.skipped(out), [])

    def test_the_dry_stop_row_reads_as_before(self):
        srcs = [f"dry{i}" for i in range(nf.DRY_STOP + 2)]
        out, _ = self.run_pass(srcs, [4000], scheduled=True, reads=lambda s: False, gave=srcs)
        rows = [v for v in out["report"].values() if v.startswith("skipped: the pass stopped")]
        self.assertEqual(rows, ["skipped: the pass stopped (the office browser read nothing)"] * 2)
        self.assertIn("read nothing from %d sources in a row" % nf.DRY_STOP, out["stopped"])


class Stop(BaseException):
    """Ends schedule()'s endless loop from its second sleep."""


class Schedule(unittest.TestCase):
    def test_the_routine_pass_is_the_scheduled_one(self):
        calls, sleeps = [], []

        class Clock:
            @staticmethod
            def sleep(s):
                sleeps.append(s)
                if len(sleeps) > 1:
                    raise Stop

        def collect(*a, **k):
            calls.append((a, k))
            return {"run": 1, "added": 0, "sources_ok": 0, "sources_tried": 0, "flow": "ok", "stopped": ""}

        real = (nf.time, nf.status, nf.quiet, nf.collect, os.environ.get("NEWSFLOW_EVERY_MIN"))
        nf.time, nf.status, nf.quiet, nf.collect = Clock, lambda: {}, lambda: None, collect
        os.environ["NEWSFLOW_EVERY_MIN"] = "360"
        try:
            with redirect_stdout(io.StringIO()), self.assertRaises(Stop):
                nf.schedule()
        finally:
            nf.time, nf.status, nf.quiet, nf.collect = real[:4]
            if real[4] is None:
                os.environ.pop("NEWSFLOW_EVERY_MIN", None)
            else:
                os.environ["NEWSFLOW_EVERY_MIN"] = real[4]
        self.assertEqual(calls, [((None,), {"scheduled": True})])


class GuestFloor(unittest.TestCase):
    """6. The VM itself (2026-12-13): Windows had 1.5 GB free while the guest ran on a full swap with 147–650 MB
    available. host_short() now holds a pass for the VM too; a side that says nothing holds nothing."""

    def setUp(self):
        self.real = nf.host_free_mb
        nf.host_free_mb = lambda: 4000            # Windows roomy: only the guest decides here

    def tearDown(self):
        nf.host_free_mb = self.real
        guest(4000)

    def test_the_guest_in_mb(self):
        guest(650)
        self.assertEqual(nf.guest_avail_mb(), 650)

    def test_a_short_guest_holds_the_pass_and_says_the_vm(self):
        guest(650)
        self.assertEqual(nf.host_short(), "the VM is short of memory (650 MB available, 1500 MB wanted)")

    def test_a_roomy_guest_holds_nothing(self):
        guest(2000)
        self.assertEqual(nf.host_short(), "")

    def test_the_host_is_said_first_when_both_are_short(self):
        guest(650)
        nf.host_free_mb = lambda: 900
        self.assertEqual(nf.host_short(), "the host is short of memory (Windows has 900 MB free, 1500 MB wanted)")

    def test_an_unreadable_guest_holds_nothing(self):
        real = nf.MEMINFO
        nf.MEMINFO = os.path.join(TMP, "no-such-meminfo")
        try:
            self.assertIsNone(nf.guest_avail_mb())
            self.assertEqual(nf.host_short(), "")
        finally:
            nf.MEMINFO = real


if __name__ == "__main__":
    try:
        unittest.main(verbosity=1)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
