#!/usr/bin/env python3
"""Two offices on one engine (DGO-3588): lib.sh cn() names only this office's containers, and those of no compose
project, never the other office's. A stub `docker` answers `docker ps` with both offices' rows.
    python3 -m unittest scripts/test_neighbour_scope.py"""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

LIB = Path(__file__).resolve().parent / "lib.sh"
# `ps --format`: the project's column only when the format asks for the label
STUB = '#!/bin/sh\n[ "$1" = ps ] || exit 0\ncase "$*" in *Label*) cat "${ROWS}" ;; *) cut -d" " -f1 "${ROWS}" ;; esac\n'
BOTH = ["console-examplen digital-office", "app-management-examplen digital-office", "apitools digital-office",
        "console-kol-barama kol-barama", "ui-capture "]


class Cn(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        (self.t / "bin").mkdir()
        (self.t / "bin" / "docker").write_text(STUB)
        (self.t / "bin" / "docker").chmod(0o755)

    def cn(self, svc, project, dn, rows):
        (self.t / "rows").write_text("".join(r + "\n" for r in rows))
        env = dict(os.environ, PATH=f"{self.t / 'bin'}:{os.environ.get('PATH', '/usr/bin:/bin')}",
                   ROWS=str(self.t / "rows"), COMPOSE_PROJECT_NAME=project)
        out = subprocess.run(["bash", "-c", f'. "{LIB}" >/dev/null 2>&1; DN={dn}; cn {svc}'], env=env,
                             capture_output=True, text=True, timeout=60)
        return out.stdout.strip()

    def test_its_own_container_by_its_deployment_name(self):
        self.assertEqual(self.cn("console", "kol-barama", "kol-barama", BOTH), "console-kol-barama")

    def test_a_fixed_name_of_the_other_office_is_not_this_offices(self):
        self.assertEqual(self.cn("apitools", "kol-barama", "kol-barama", BOTH), "")

    def test_the_other_offices_container_is_never_the_fallback(self):
        # ensure_converged would have posted this office's reconcile into the other's app-management
        self.assertEqual(self.cn("app-management", "kol-barama", "kol-barama", BOTH), "")

    def test_a_container_of_no_compose_project_is_found_as_before(self):
        self.assertEqual(self.cn("ui-capture", "kol-barama", "kol-barama", BOTH), "ui-capture")

    def test_its_own_container_under_another_suffix_is_still_found(self):
        rows = ["console-examplen digital-office", "console-kol-barama-1 kol-barama"]
        self.assertEqual(self.cn("console", "kol-barama", "kol-barama", rows), "console-kol-barama-1")

    def test_the_front_office_is_untouched(self):
        self.assertEqual(self.cn("console", "digital-office", "examplen", BOTH), "console-examplen")
        self.assertEqual(self.cn("apitools", "digital-office", "examplen", BOTH), "apitools")


if __name__ == "__main__":
    unittest.main()
