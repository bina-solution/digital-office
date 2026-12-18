#!/usr/bin/env python3
"""office_unit.py: two offices on one server never share a host timer, and an office alone keeps its names (DGO-3588).
    python3 -m unittest scripts/test_office_unit.py"""
import importlib.util
import os
import shutil
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("office_unit", HERE / "office_unit.py")
OU = importlib.util.module_from_spec(spec)
spec.loader.exec_module(OU)


def checkout(base: Path, name: str, project: str = "") -> Path:
    p = base / name
    (p / "scripts").mkdir(parents=True)
    (p / "scripts" / "lib.sh").write_text("# the library every entry sources\n")
    if project:
        (p / ".env").write_text(f"X=1\nCOMPOSE_PROJECT_NAME={project}\n")
    return p


def unit(d: Path, name: str, root: Path, pct: bool = False):
    wd = str(root).replace("%", "%%") if pct else str(root)
    (d / f"{name}.service").write_text(f"[Unit]\nDescription=x\n\n[Service]\nType=oneshot\nWorkingDirectory=-{wd}\n")


class OfficeUnit(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp())
        self.units = self.t / "units"
        self.units.mkdir()
        self.env = os.environ.pop("COMPOSE_PROJECT_NAME", None)
        self.front = checkout(self.t, "digital-office")
        self.neighbour = checkout(self.t, "kol-barama", "kol-barama")

    def tearDown(self):
        shutil.rmtree(self.t, ignore_errors=True)
        if self.env is not None:
            os.environ["COMPOSE_PROJECT_NAME"] = self.env

    def name(self, base, root):
        return OU.name(base, root, self.units)

    def test_alone_no_unit_takes_the_base(self):
        self.assertEqual(self.name("dgo-follow", self.front), "dgo-follow")

    def test_alone_its_own_unit_keeps_the_base(self):
        unit(self.units, "dgo-follow", self.front)
        self.assertEqual(self.name("dgo-follow", self.front), "dgo-follow")

    def test_beside_another_office_takes_its_project(self):
        unit(self.units, "dgo-follow", self.front)
        self.assertEqual(self.name("dgo-follow", self.neighbour), "dgo-follow-kol-barama")
        self.assertEqual(self.name("dgo-follow", self.front), "dgo-follow")     # the front is untouched

    def test_project_from_the_folder_when_env_names_none(self):
        unit(self.units, "dgo-progress", self.neighbour)
        self.assertEqual(self.name("dgo-progress", self.front), "dgo-progress-digital-office")

    def test_project_from_the_environment_first(self):
        unit(self.units, "dgo-follow", self.front)
        os.environ["COMPOSE_PROJECT_NAME"] = "other"
        try:
            self.assertEqual(self.name("dgo-follow", self.neighbour), "dgo-follow-other")
        finally:
            del os.environ["COMPOSE_PROJECT_NAME"]

    def test_its_own_suffixed_unit_sticks(self):
        # the front's unit is gone (or moved): the neighbour keeps the name it got, never a second timer
        unit(self.units, "dgo-follow-kol-barama", self.neighbour)
        self.assertEqual(self.name("dgo-follow", self.neighbour), "dgo-follow-kol-barama")

    def test_a_moved_home_is_still_this_office(self):
        gone = self.t / "old-home"                                  # holds no checkout any more
        unit(self.units, "dgo-follow", gone)
        self.assertEqual(self.name("dgo-follow", self.neighbour), "dgo-follow")

    def test_a_home_move_while_the_old_folder_still_holds_the_checkout(self):
        # home-move.sh runs the new folder before it marks the old, and pins the old project in the new .env: one
        # office, one set of timers — from the new folder, and back from the old one if the move rolls back
        old = checkout(self.t, "MyDGO")
        new = checkout(self.t / "c", "office", "mydgo")
        unit(self.units, "dgo-follow", old)
        self.assertEqual(self.name("dgo-follow", new), "dgo-follow")
        unit(self.units, "dgo-follow", new)
        self.assertEqual(self.name("dgo-follow", old), "dgo-follow")

    def test_the_other_offices_folder_gone_keeps_its_own_name(self):
        # the front's checkout removed and its unit left: the neighbour keeps the timer it has, never a second one
        unit(self.units, "dgo-follow-kol-barama", self.neighbour)
        unit(self.units, "dgo-follow", self.t / "removed")
        self.assertEqual(self.name("dgo-follow", self.neighbour), "dgo-follow-kol-barama")

    def test_env_is_read_as_lib_sh_reads_it(self):
        # the FIRST `KEY=` line, as written (scripts/lib.sh _env_raw); an indented or exported line is not it
        (self.neighbour / ".env").write_text("  COMPOSE_PROJECT_NAME=x\nCOMPOSE_PROJECT_NAME=kb\nCOMPOSE_PROJECT_NAME=y\n")
        self.assertEqual(OU.project(self.neighbour), "kb")

    def test_a_unit_that_names_no_folder_is_as_before(self):
        (self.units / "dgo-shabbat.service").write_text("[Service]\nExecStart=/bin/true\n")
        self.assertEqual(self.name("dgo-shabbat", self.neighbour), "dgo-shabbat")

    def test_doubled_percent_is_read_back(self):
        odd = checkout(self.t, "a%b")
        unit(self.units, "dgo-shabbat", odd, pct=True)
        self.assertEqual(self.name("dgo-shabbat", odd), "dgo-shabbat")
        self.assertEqual(self.name("dgo-shabbat", self.neighbour), "dgo-shabbat-kol-barama")

    def test_cli_prints_the_name(self):
        import subprocess, sys
        unit(self.units, "dgo-follow", self.front)
        # nothing of the office's in the environment — but the interpreter's own library path stays: setup-python's
        # 3.12 on the runner is built shared and finds libpython only through LD_LIBRARY_PATH, so without it the
        # loader ends with 127 before a line of office_unit.py runs (candidate 79f43cef1's one red, G72, msg 5699)
        env = {"PATH": "/usr/bin:/bin", **{k: os.environ[k] for k in ("LD_LIBRARY_PATH",) if k in os.environ}}
        out = subprocess.run([sys.executable, str(HERE / "office_unit.py"), "dgo-follow", "--root", str(self.neighbour),
                              "--unit-dir", str(self.units)], capture_output=True, text=True, env=env)
        self.assertEqual((out.returncode, out.stdout.strip()), (0, "dgo-follow-kol-barama"))


if __name__ == "__main__":
    unittest.main()
