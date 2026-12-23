#!/usr/bin/env python3
"""test_app_status_asleep — `dgo <app> status` says an app autoheal put to sleep on demand is asleep, and exits 0
(DGO-3792).

    python3 scripts/test_app_status_asleep.py

`dgo archify status` failed on «archify-hp — Exited (137) 11 hours ago» while autoheal's log said «ASLEEP
archify-hp: on demand … opening it starts it again». The rule is lib.sh asleep_containers': autoheal's label
(binaos.on-demand.idle) and a stop's exit (0, 143, 137), never the OOM killer's. On test_app_status' own office, with
a fake docker that also answers `inspect` (name, label, exit code, OOM flag):
    labelled, 137, not OOM        → «asleep on demand», exit 0
    labelled, 143, not OOM        → asleep, exit 0
    labelled, 137, OOM-killed     → down, exit 1
    labelled, exit 1 (a crash)    → down, exit 1
    no label, 137                 → down, exit 1
    an engine whose inspect fails → down, exit 1 (never a DOWN hidden)
Needs bash; G72 reads scripts/test_*.py.
"""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_app_status as base  # noqa: E402 — its office, compose and state (DGO-2967's test)

DOCKER = r"""#!/bin/sh
if [ "$1" = inspect ]; then
  [ -n "$INSPECT_FAIL" ] && exit 1
  for a; do n="$a"; done
  grep "^${n}	" "$INSPECT" | cut -f2-
  exit 0
fi
svc="$(echo "$*" | sed -n 's/.*com.docker.compose.service=\([^ ]*\).*/\1/p')"
proj="$(echo "$*" | sed -n 's/.*com.docker.compose.project=\([^ ]*\).*/\1/p')"
grep "^${svc}	${proj:-[^	]*}	" "$PS" | cut -f3-
"""

REST = "web-worker\tmydgo\tweb-worker-t\tUp 2 hours\nweb-init\tmydgo\tweb-init-t\tExited (0) 2 hours ago\n"


class Asleep(base.AppStatus):
    def setUp(self):
        super().setUp()
        (self.t / "bin" / "docker").write_text(DOCKER)
        (self.t / "bin" / "docker").chmod(0o755)

    def web(self, status, inspect, fail=False):
        (self.t / "inspect").write_text(inspect)
        os.environ["INSPECT"] = str(self.t / "inspect")
        if fail:
            os.environ["INSPECT_FAIL"] = "1"
        try:
            return self.run_status("apps", "web", ps="web\tmydgo\tweb-t\t%s\n" % status + REST)
        finally:
            os.environ.pop("INSPECT_FAIL", None)

    def test_a_labelled_stop_at_the_end_of_the_grace_is_asleep_and_exits_0(self):
        rc, out = self.web("Exited (137) 11 hours ago", "web-t\t2h|137|false\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("asleep on demand", out)

    def test_a_labelled_sigterm_is_asleep(self):
        rc, out = self.web("Exited (143) 1 hour ago", "web-t\t2h|143|false\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("asleep on demand", out)

    def test_the_oom_killers_137_is_down(self):
        rc, out = self.web("Exited (137) 11 hours ago", "web-t\t2h|137|true\n")
        self.assertEqual(rc, 1, out)
        self.assertNotIn("asleep", out)

    def test_a_crash_of_an_on_demand_app_is_down(self):
        rc, out = self.web("Exited (1) 2 hours ago", "web-t\t2h|1|false\n")
        self.assertEqual(rc, 1, out)

    def test_a_stop_without_the_label_is_down(self):
        rc, out = self.web("Exited (137) 11 hours ago", "web-t\t|137|false\n")
        self.assertEqual(rc, 1, out)

    def test_an_inspect_that_fails_never_hides_a_down(self):
        rc, out = self.web("Exited (137) 11 hours ago", "web-t\t2h|137|false\n", fail=True)
        self.assertEqual(rc, 1, out)


if __name__ == "__main__":
    loader = unittest.TestLoader()
    # this file's own six: the base class's eight run in test_app_status.py
    suite = unittest.TestSuite(loader.loadTestsFromName(n, Asleep) for n in loader.getTestCaseNames(Asleep)
                               if n in Asleep.__dict__)
    r = unittest.TextTestRunner(verbosity=1).run(suite)
    sys.exit(0 if r.wasSuccessful() else 1)
