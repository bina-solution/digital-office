#!/usr/bin/env python3
"""test_app_status.py — `dgo <app> status` for an app with no hooks/status: its declared services, what runs, and an
exit that says whether every one is up (scripts/app-status.sh; queue A23 of the daily run 2026-12-13: status answered
for 24 of 78 apps).

    python3 scripts/test_app_status.py

A scratch repo holds a copy of app-status.sh, one app's docker-compose.yml and platform.state.yaml; a fake `docker` on
PATH answers `ps` from a file. Needs bash; no engine, no network.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

COMPOSE = """services:
  web:
    image: x
    environment:
      A: b
  web-worker:
    image: y
  web-init:
    image: y
    restart: "no"
  web-debug:
    image: y
    profiles: ["debug"]
volumes:
  data:
"""
STATE = """apps:
  web:              { state: enabled, by: cli }
  bare:             { enabled: false }
  old:              { enabled: false }
"""
# ps lines: <service> TAB <compose project> TAB <name> TAB <status>; the fake honours both filters as docker does
DOCKER = """#!/bin/sh
svc="$(echo "$*" | sed -n 's/.*com.docker.compose.service=\\([^ ]*\\).*/\\1/p')"
proj="$(echo "$*" | sed -n 's/.*com.docker.compose.project=\\([^ ]*\\).*/\\1/p')"
grep "^${svc}	${proj:-[^	]*}	" "$PS" | cut -f3-
"""
UP = "web\tmydgo\tweb-t\tUp 2 hours (healthy)\nweb-worker\tmydgo\tweb-worker-t\tUp 2 hours\n" \
     "web-init\tmydgo\tweb-init-t\tExited (0) 2 hours ago\n"


@unittest.skipIf(shutil.which("bash") is None, "needs bash")
class AppStatus(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        (self.t / "repo" / "scripts").mkdir(parents=True)
        (self.t / "repo" / "apps" / "web").mkdir(parents=True)
        (self.t / "repo" / "apps" / "bare").mkdir(parents=True)
        (self.t / "bin").mkdir()
        shutil.copy(HERE / "app-status.sh", self.t / "repo" / "scripts" / "app-status.sh")
        (self.t / "repo" / "apps" / "web" / "docker-compose.yml").write_text(COMPOSE)
        (self.t / "repo" / "platform.state.yaml").write_text(STATE)
        (self.t / "repo" / ".env").write_text("COMPOSE_PROJECT_NAME=mydgo\n")
        (self.t / "repo" / "apps" / "old").mkdir()
        (self.t / "repo" / "apps" / "old" / "docker-compose.yml").write_text("services:\n  old:\n    image: z\n")
        (self.t / "bin" / "docker").write_text(DOCKER)
        (self.t / "bin" / "docker").chmod(0o755)

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)

    def run_status(self, *args, ps=""):
        (self.t / "ps").write_text(ps)
        env = {**os.environ, "PS": str(self.t / "ps"), "PATH": f"{self.t / 'bin'}{os.pathsep}{os.environ['PATH']}"}
        r = subprocess.run(["bash", str(self.t / "repo" / "scripts" / "app-status.sh"), *args],
                           capture_output=True, text=True, env=env, timeout=60)
        return r.returncode, r.stdout + r.stderr

    def test_every_declared_service_up_is_listed_and_exits_0(self):
        rc, out = self.run_status("apps", "web", ps=UP)
        self.assertEqual(rc, 0, out)
        self.assertIn("web — enabled", out)
        self.assertIn("web: web-t — Up 2 hours (healthy)", out)
        self.assertIn("web-worker: web-worker-t", out)
        self.assertIn("web-init: web-init-t — Exited (0)", out, "a one-shot that finished is said, and is no failure")
        self.assertIn("web-debug: no container (runs only under its compose profile)", out)
        self.assertNotIn("data", out, "a volume is not a service")
        self.assertNotIn("environment", out, "a nested key is not a service")

    def test_another_projects_container_of_the_same_service_is_not_counted(self):
        # platform-os-net's redis-posnet, Exited, beside this office's healthy redis (the second reader, live)
        rc, out = self.run_status("apps", "web", ps=UP + "web\tplatform-os-net\tweb-posnet\tExited (0) 3 weeks ago\n")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("web-posnet", out)

    def test_an_unhealthy_one_exits_1(self):
        rc, out = self.run_status("apps", "web", ps=UP.replace("(healthy)", "(unhealthy)"))
        self.assertEqual(rc, 1, out)

    def test_a_long_running_service_that_exited_0_is_down(self):
        rc, out = self.run_status("apps", "web", ps=UP.replace("web-worker-t\tUp 2 hours", "web-worker-t\tExited (0) 1 hour ago"))
        self.assertEqual(rc, 1, out)

    def test_an_enabled_app_missing_a_container_says_so_and_exits_1(self):
        rc, out = self.run_status("apps", "web", ps="web\tmydgo\tweb-t\tUp 2 hours (healthy)\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("web-worker: no container", out)

    def test_a_disabled_apps_leftovers_are_said_never_a_failure(self):
        rc, out = self.run_status("apps", "old", ps="old\tmydgo\told-t\tExited (137) 2 days ago\n")
        self.assertEqual(rc, 0, out)
        self.assertIn("old: old-t — Exited (137)", out)

    def test_the_older_enabled_false_form_reads_disabled(self):
        rc, out = self.run_status("apps", "bare")
        self.assertEqual(rc, 0, out)
        self.assertIn("bare — disabled", out)
        self.assertIn("nothing of its own runs", out)

    def test_no_app_is_usage(self):
        self.assertEqual(self.run_status()[0], 2)


if __name__ == "__main__":
    sys.exit(unittest.main())
