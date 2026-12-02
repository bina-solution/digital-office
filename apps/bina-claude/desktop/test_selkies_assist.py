#!/usr/bin/env python3
"""test_selkies_assist — the phone keyboard's guard is pinned, and the image builds it and proves it (DGO-575, msg 2508).

selkies-assist-guard.py changes one method of selkies 2.1.0's bundle; the bundle is the base image's, not this
repository's, so what is asked here without it is the pin: a bundle that is not the one read is refused and left as it
is, and Dockerfile.desktop guards every copy and then runs the replay (test_selkies_assist.mjs) on the guarded one.
Where a bundle is at hand (SELKIES_CORE=<selkies-core.js>, or inside the image), the replay is red on it as shipped
(«71712») and green guarded.

    python3 apps/bina-claude/desktop/test_selkies_assist.py
"""
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).parent
SPEC = importlib.util.spec_from_file_location("selkies_assist_guard", HERE / "selkies-assist-guard.py")
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)
REPLAY = HERE / "test_selkies_assist.mjs"
SHIPPED = os.environ.get("SELKIES_CORE") or "/usr/share/selkies/selkies-dashboard/src/selkies-core.js"


class Pin(unittest.TestCase):
    def test_a_bundle_that_is_not_the_one_read_is_refused_and_left_as_it_is(self):
        with tempfile.TemporaryDirectory() as d:
            other = Path(d, "assets", "selkies-core-XXXX.js")
            other.parent.mkdir()
            text = "class A{" + guard.FORGETS + "_resetAssist(){}}"          # the method, in another bundle
            other.write_text(text, encoding="utf-8")
            with self.assertRaises(SystemExit) as stop:
                guard.main(d)
            self.assertIn("is not the selkies 2.1.0 bundle", str(stop.exception.code))
            self.assertEqual(other.read_text(encoding="utf-8"), text)

    def test_no_bundle_at_all_stops_the_build(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(SystemExit):
            guard.main(d)

    def test_the_guard_is_one_call_of_the_bundles_own(self):
        self.assertEqual(guard.FORGETS.replace("this._assistTyped=``}", "this._resetAssist()}"), guard.GUARD)

    def test_the_image_guards_every_copy_and_runs_the_replay_on_it(self):
        text = (HERE.parent / "Dockerfile.desktop").read_text(encoding="utf-8")
        self.assertIn("COPY desktop/selkies-assist-guard.py desktop/test_selkies_assist.mjs /opt/bina-claude/", text)
        self.assertIn("python3 /opt/bina-claude/selkies-assist-guard.py /usr/share/selkies", text)
        self.assertIn("node /opt/bina-claude/test_selkies_assist.mjs", text)


@unittest.skipUnless(Path(SHIPPED).is_file() and shutil.which("node"), "no selkies bundle or no node here")
class OnTheBundle(unittest.TestCase):
    def replay(self, path):
        return subprocess.run([shutil.which("node"), str(REPLAY), str(path)], capture_output=True, text=True, timeout=60)

    def test_red_as_shipped_green_guarded(self):
        with tempfile.TemporaryDirectory() as d:
            copy = Path(d, "selkies-core.js")
            shutil.copyfile(SHIPPED, copy)
            if guard.sha(copy.read_bytes()) == guard.ORIGINAL:
                shipped = self.replay(copy)
                self.assertNotEqual(shipped.returncode, 0)
                self.assertIn("71712", shipped.stderr)
            guard.main(d)
            self.assertEqual(guard.sha(copy.read_bytes()), guard.GUARDED)
            guarded = self.replay(copy)
            self.assertEqual(guarded.returncode, 0, guarded.stdout + guarded.stderr)
            self.assertIn("4 cases ok", guarded.stdout)


if __name__ == "__main__":
    unittest.main()
