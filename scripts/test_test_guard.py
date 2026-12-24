#!/usr/bin/env python3
"""The exit guard (scripts/ci/trace/sitecustomize.py's DGO_TEST_GUARD, scripts/ci/test_guard.py, G72): what a test's
processes left at exit — a line to the internet, a thread that died, a daemon still running (DGO-3654).

    python3 scripts/test_test_guard.py

The two shapes that cost v0.4.3 two candidates, each in a few lines: a thread dying on an exception nobody caught
(apps/sites, e24963ac7) and a daemon that looks up api.telegram.org and is still running at exit (the relay,
ad139733e). Each is found on every run, with no network and no crash needed. Then the real plane-tests-lint.py on a
tree of its own: a new finding fails a test that passed, a known one is said, and with no baseline nothing fails.
Standard library only; nothing here sends a packet: the lookup is of a numeric host, and Telegram's name is the
event its lookup raises (sys.audit), as the guard sees it.
"""
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]


def load():
    spec = importlib.util.spec_from_file_location("test_guard_under_test", REPO / "scripts" / "ci" / "test_guard.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# the relay's shape and the sites' shape, and what must never count: a name of the office's own, the loopback
SHAPES = '''
import socket, sys, threading, time
def warm():
    # a real lookup that sends nothing (a numeric host), and the event a lookup of Telegram's name raises
    socket.getaddrinfo("1.1.1.1", 443, 0, 0, 0, socket.AI_NUMERICHOST)
    sys.audit("socket.getaddrinfo", "api.telegram.org", 443, 0, 0, 0)
    time.sleep(30)
for near in ("bina-ds", "localhost", "auth.localhost", "127.0.0.1", "10.1.2.3", "x.invalid"):
    sys.audit("socket.getaddrinfo", near, 80, 0, 0, 0)
socket.getaddrinfo("127.0.0.1", 80, 0, 0, 0, socket.AI_NUMERICHOST)
threading.Thread(target=warm, name="quick-warm", daemon=True).start()
t = threading.Thread(target=lambda: 1 / 0, name="sites-bundle")
t.start(); t.join()
time.sleep(0.3)
print("OK")
'''


class Guard(unittest.TestCase):
    def setUp(self):
        self.g = load()
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="guard-"))
        (self.tmp / "shapes.py").write_text(SHAPES, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_guarded(self, guarded=True):
        env = {k: v for k, v in os.environ.items() if k not in ("DGO_TEST_GUARD", "DGO_CI_TRACE")}
        folder = self.g.prepare(env) if guarded else None
        r = subprocess.run([sys.executable, str(self.tmp / "shapes.py")], env=env, capture_output=True, text=True,
                           timeout=120)
        self.assertIn("OK", r.stdout, r.stderr)
        return self.g.collect(folder)

    def test_both_shapes_are_found_on_a_run_that_did_not_crash(self):
        found = self.run_guarded()
        self.assertEqual(found.get("net"), ["looked up 1.1.1.1:443", "looked up api.telegram.org:443"],
                         "the office's own names, the loopback and a private net never count")
        self.assertEqual(found.get("died"), ["thread sites-bundle died on ZeroDivisionError"])
        self.assertEqual(len(found.get("daemon") or []), 1)
        self.assertTrue(found["daemon"][0].startswith("quick-warm at "), found["daemon"])

    def test_without_the_switch_nothing_is_written(self):
        self.assertEqual(self.run_guarded(guarded=False), {})

    def test_the_judge(self):
        found = {"net": ["looked up api.telegram.org:443"], "died": ["thread x died on E"], "daemon": ["w at a.py:f"]}
        refused, said = self.g.judge("t/test_a.py", found, None)
        self.assertEqual(refused, [], "no baseline: said, never a verdict")
        self.assertEqual(len(said), 3)
        refused, said = self.g.judge("t/test_a.py", found, {})
        self.assertEqual(len(refused), 2, "a new line to the internet and a new dead thread fail; a daemon never")
        self.assertTrue(all(s.startswith("NEW — ") for s in said[:2]) and not said[2].startswith("NEW"), said)
        known = {"net": {"t/test_a.py": "the relay's warm, DGO-3520"}, "died": {"t/test_a.py": "known"}}
        self.assertEqual(self.g.judge("t/test_a.py", found, known)[0], [])
        self.assertEqual(self.g.stale({"t/test_a.py": {"daemon": ["w"]}}, {"t/test_a.py"}, known),
                         ["net t/test_a.py", "died t/test_a.py"], "what it no longer does is named, to be taken out")
        self.assertEqual(self.g.stale({}, set(), known), [], "a test that did not run says nothing of the baseline")

    def test_an_unreadable_baseline_knows_nothing(self):
        bad = self.tmp / "b.json"
        bad.write_text("{not json")
        self.assertEqual(self.g.baseline(bad), {})
        self.assertIsNone(self.g.baseline(self.tmp / "none.json"))


class G72(unittest.TestCase):
    """The real plane-tests-lint.py on a tree with one plane test of the relay's shape."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="guard-g72-"))
        self.repo = self.tmp / "repo"
        for d in ("scripts/refactor", "scripts/ci/trace", "platform-base/thing"):
            (self.repo / d).mkdir(parents=True)
        shutil.copy(REPO / "scripts" / "refactor" / "plane-tests-lint.py", self.repo / "scripts" / "refactor")
        shutil.copy(REPO / "scripts" / "ci" / "test_guard.py", self.repo / "scripts" / "ci")
        shutil.copy(REPO / "scripts" / "ci" / "trace" / "sitecustomize.py", self.repo / "scripts" / "ci" / "trace")
        (self.repo / "platform-base" / "thing" / "app.py").write_text("X = 1\n")
        (self.repo / "platform-base" / "thing" / "test_warm.py").write_text(SHAPES.replace("1 / 0", "None"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def g72(self):
        env = {k: v for k, v in os.environ.items()
               if k not in ("DGO_TEST_GUARD", "DGO_CI_TRACE", "G72_TRACE_DIR", "DGO_HELD_STORE", "G72_JOBS")}
        p = subprocess.run([sys.executable, "scripts/refactor/plane-tests-lint.py"], cwd=self.repo, env=env,
                           capture_output=True, text=True, timeout=300)
        return p.returncode, p.stdout + p.stderr

    def test_a_new_line_to_the_internet_fails_a_test_that_passed(self):
        rc, out = self.g72()
        self.assertEqual(rc, 0, "no baseline yet: said, never a verdict\n" + out)
        self.assertRegex(out, r"(?m)^  GUARD     platform-base/thing/test_warm\.py  — opened a line to the internet: "
                              r"looked up 1\.1\.1\.1:443, looked up api\.telegram\.org:443$")
        self.assertIn("there is no baseline yet", out)
        base = self.repo / "scripts" / "refactor" / "test-guard-baseline.json"
        base.write_text("{}\n")
        rc, out = self.g72()
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"(?m)^  FAIL      platform-base/thing/test_warm\.py  — it passed, and opened a line to "
                              r"the internet: looked up 1\.1\.1\.1:443, looked up api\.telegram\.org:443")
        base.write_text(json.dumps({"net": {"platform-base/thing/test_warm.py": "the relay's warm (DGO-3520)"}}))
        rc, out = self.g72()
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?m)^  GUARD     platform-base/thing/test_warm\.py  — opened a line")
        self.assertRegex(out, r"(?m)^  GUARD     platform-base/thing/test_warm\.py  — a daemon thread was still running "
                              r"at exit: quick-warm at ")


if __name__ == "__main__":
    unittest.main(verbosity=1)
