#!/usr/bin/env python3
"""branch_gates.py: a gate that goes red on the branch is one item that night, with its lines and its commit (DGO-4760).

    python3 scripts/test_branch_gates.py

Real git in a temporary checkout, a gates.sh that prints what the real one prints, and a `dgo` that keeps what it was
asked. Held here: a red gate opens one item, naming the file's commit since the last run and no older one; red again is
silent; green and red again is new; what a session has open in the checkout is not read; a lane that did not reach its end
is said once and forgets no gate; whatever the lane's last line calls red is red; an item that could not be opened is said
the next night; `--dry` opens and keeps nothing; the work tree is gone after each run, and what a killed run left (the
tree, its registration alone, its folder alone, a half-made one) does not stop the next; two runs never share a tree.
"""
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("branch_gates", HERE / "branch_gates.py")
BG = importlib.util.module_from_spec(spec)
spec.loader.exec_module(BG)

ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
       "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
# as the real lane prints it: a gate is red when the tree holds the word BAD in a file of that name
GATES = r"""
[ "${DGO_GATES_HEAVY:-}" = off ] || exit 1               # in the heavy slot at the lowest weight, every build waits for it
echo "  registry  holds: 2 gates, 1 self-tests  (0 s)"
for g in alpha-lint beta-lint; do
  if grep -q BAD "apps/$g.js"; then printf '  FAIL  %s  (1 s)\n' "$g"; printf '      FAIL  apps/%s.js:3  a word\n' "$g"
  else printf '  PASS  %s  (0 s)\n' "$g"; fi
done
[ ! -e cut ] || exit 1
echo "gates: 2 s in all — the fast lane (2 of 3 gates)"
"""
DGO = r"""#!/usr/bin/env bash
[ ! -e "$(dirname "$0")/.no-answer" ] || exit 1
printf '%s\n' "$*" >> "$(dirname "$0")/.asked"
[ "$3" != new ] || { cat "${7#@}" >> "$(dirname "$0")/.asked"; echo "DGO-77 opened"; }
"""


class Night(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.cache = Path(self.tmp.name) / "an office", Path(self.tmp.name) / "a cache"
        (self.root / "scripts" / "ci").mkdir(parents=True)
        (self.root / "apps").mkdir()
        self.git("init", "-q", "-b", "hp-dgo")
        self.write("scripts/ci/gates.sh", GATES)
        self.write(".gitignore", ".state/\n.asked\n.no-answer\n/dgo\n")
        self.write("dgo", DGO)
        os.chmod(self.root / "dgo", 0o755)
        self.commit("the first", "apps/alpha-lint.js", "ok\n")
        self.commit("the second", "apps/beta-lint.js", "ok\n")

    def git(self, *a):
        return subprocess.run(["git", "-C", str(self.root), *a], env={**os.environ, **ENV}, check=True,
                              capture_output=True, text=True).stdout

    def write(self, path, text):
        (self.root / path).write_text(text, encoding="utf-8")

    def commit(self, subject, path, text):
        self.write(path, text)
        self.git("add", "-A")
        self.git("commit", "-qm", subject)

    def night(self, dry=False):
        """(exit, what was asked of Projects in this run)."""
        asked = self.root / ".asked"
        asked.unlink(missing_ok=True)
        with contextlib.redirect_stdout(io.StringIO()) as out:
            rc = BG.night(self.root, dry, self.cache)
        self.said = out.getvalue()
        self.assertEqual(list(self.cache.iterdir()) if self.cache.exists() else [], [], "the work tree stayed")
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)
        return rc, asked.read_text(encoding="utf-8") if asked.exists() else ""

    def state(self):
        return json.loads((self.root / ".state/branch-gates/last.json").read_text(encoding="utf-8"))

    def test_a_red_gate_is_said_once_with_its_commit(self):
        self.assertEqual(self.night(), (0, ""))
        self.commit("a word (DGO-5)", "apps/alpha-lint.js", "BAD\n")
        self.commit("another file", "apps/beta-lint.js", "fine\n")
        rc, asked = self.night()
        self.assertEqual(rc, 0)
        self.assertIn("project-pln tasks new DGO באג: שער אדום אחד בענף hp-dgo: alpha-lint --comment @", asked)
        self.assertIn("project-pln tasks label DGO-77 באג", asked)
        self.assertIn("FAIL  apps/alpha-lint.js:3  a word", asked)
        self.assertIn("a word (DGO-5)", asked)
        self.assertNotIn("the first", asked)             # older than the last run
        self.assertNotIn("another file", asked)
        self.assertEqual(self.state()["red"], ["alpha-lint"])
        self.commit("more", "apps/beta-lint.js", "BAD\n")
        asked = self.night()[1]
        self.assertIn("שער אדום אחד בענף hp-dgo: beta-lint", asked)
        self.assertNotIn("**alpha-lint**", asked)        # still red, said already
        self.commit("mended", "apps/alpha-lint.js", "ok\n")
        self.assertEqual(self.night(), (0, ""))
        self.commit("broken again", "apps/alpha-lint.js", "BAD\n")
        self.assertIn("broken again", self.night()[1])

    def test_a_branch_that_did_not_move_is_not_run(self):
        self.night()
        self.assertEqual(self.night(), (0, ""))
        self.assertIn("has not moved", self.said)

    def test_what_is_open_in_the_checkout_is_not_the_branch(self):
        self.write("apps/alpha-lint.js", "BAD\n")
        self.assertEqual(self.night(), (0, ""))
        self.assertEqual((self.root / "apps/alpha-lint.js").read_text(), "BAD\n")

    def test_a_lane_cut_before_its_end_is_said_once_and_forgets_no_gate(self):
        self.commit("a word", "apps/alpha-lint.js", "BAD\n")
        self.night()
        known = self.state()["commit"]
        self.commit("cut", "cut", "x\n")
        self.assertIn("לא הגיעה לסופה", self.night()[1])
        self.assertEqual((self.state()["red"], self.state()["commit"]), (["alpha-lint", "gates.sh"], known))
        self.assertEqual(self.night(), (0, ""))          # asked again though the branch stands still, and said once
        self.assertIn("1 red, 0 of them new", self.said)
        self.git("rm", "-q", "cut")
        self.commit("whole again", "apps/beta-lint.js", "BAD\n")
        asked = self.night()[1]
        self.assertIn("שער אדום אחד בענף hp-dgo: beta-lint", asked)
        self.assertIn("whole again", asked)

    def test_the_lanes_last_line_is_the_word(self):
        log = ("  SELF-TEST FAIL  a-lint  (1 s)\n      why\n  FAIL  b-lint  (2 s)\n      apps/x.js:3\n"
               "  SELF-TEST IS THE PLAIN RUN  c-lint — its --self-test printed exactly what the gate prints\n\n"
               "gates: 9 s in all — the fast lane (87 of 112 gates)\n"
               "gates: 3 FAILING — a-lint:self-test b-lint c-lint:self-test-ignored — the fast lane (87 of 112 gates)\n")
        red = BG.reds(log)
        self.assertEqual({k: len(v) for k, v in red.items()}, {"a-lint:self-test": 1, "b-lint": 1, "c-lint:self-test-ignored": 1})
        self.assertIn("PLAIN RUN", red["c-lint:self-test-ignored"][0])
        self.assertEqual([BG.again(n) for n in ("a-lint:self-test", "b-lint", "gates-registry")],
                         ["python3 scripts/refactor/a-lint.py --self-test", "python3 scripts/refactor/b-lint.py",
                          "bash scripts/ci/gates.sh --verify-ci"])
        self.assertEqual(BG.reds("gates: 9 s in all\ngates: 1 FAILING — z-lint\n"), {"z-lint": []})
        self.assertIsNone(BG.reds("  FAIL  b-lint  (2 s)\n"))

    def test_an_item_that_was_not_opened_is_said_the_next_night(self):
        self.commit("a word", "apps/alpha-lint.js", "BAD\n")
        self.write(".no-answer", "")
        self.assertEqual(self.night()[0], 1)
        (self.root / ".no-answer").unlink()
        self.assertIn("alpha-lint", self.night()[1])

    def test_dry_opens_and_keeps_nothing(self):
        self.commit("a word", "apps/alpha-lint.js", "BAD\n")
        self.assertEqual(self.night(dry=True), (0, ""))
        self.assertIn("שער אדום אחד", self.said)
        self.assertFalse((self.root / ".state/branch-gates/last.json").exists())

    def test_what_a_killed_run_left_does_not_stop_the_next(self):
        self.night(dry=True)
        tree = self.cache / hashlib.sha256(str(self.root).encode()).hexdigest()[:12]
        add = lambda: self.git("worktree", "add", "-q", "--force", "--detach", str(tree), "HEAD")
        for left in ("the tree", "its registration alone", "its folder alone", "a half-made one"):
            with self.subTest(left):
                add()
                if left == "its registration alone":
                    shutil.rmtree(tree)
                elif left == "its folder alone":
                    self.git("worktree", "remove", "--force", str(tree))
                    tree.mkdir()
                    (tree / "x").write_text("x")
                elif left == "a half-made one":
                    next((self.root / ".git/worktrees").iterdir()).joinpath("locked").write_text("initializing\n")
                self.assertEqual(self.night(dry=True), (0, ""))

    def test_two_runs_never_share_a_tree(self):
        import fcntl
        self.night()
        with open(self.root / ".state/branch-gates/lock", "w") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            self.assertEqual(self.night(), (1, ""))
        self.assertIn("another run", self.said)

    def test_only_the_owner_of_the_checkout_runs_it(self):
        with mock.patch.object(BG.os, "geteuid", return_value=self.root.stat().st_uid + 1):
            self.assertEqual(self.night(), (1, ""))
        self.assertIn("run it as the checkout's owner: sudo -u", self.said)
        self.assertFalse((self.root / ".state").exists())

    def test_a_lane_past_its_limit_is_ended_with_what_it_started(self):
        self.write("scripts/ci/gates.sh", "sleep 600 & echo $! > pid; echo began; wait\n")
        self.assertEqual(BG.run_lane(self.root, limit=20), "began\n")   # long: at load 100 a shell takes seconds to start
        pid = int((self.root / "pid").read_text())
        for _ in range(100):                             # killed, and gone once the kernel got to it
            try:
                if Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] in "ZX":
                    return
            except OSError:
                return
            time.sleep(0.1)
        self.fail("what the lane started is still running")

    def test_the_real_lane_prints_what_is_read_here(self):
        real = (HERE / "ci" / "gates.sh").read_text(encoding="utf-8")
        for line in ("printf '  FAIL  %s  (%s s)\\n'", 'echo "  SELF-TEST FAIL  ${g}  ($((SECONDS - t)) s)"', "s in all", "FAILING — ${failed[*]}${of}"):
            self.assertIn(line, real)

    def test_the_units_hold_a_path_with_a_space_and_a_percent(self):
        svc, tim = BG.units(Path("/srv/My Office 100%"), "me")
        self.assertIn('ExecStart=/usr/bin/env python3 "/srv/My Office 100%%/scripts/branch_gates.py"', svc)
        self.assertIn("User=me", svc)
        self.assertIn("OnCalendar=*-*-* 03:40:00", tim)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):              # a failure prints Hebrew: a Windows console would die on it (G10)
        stream.reconfigure(encoding="utf-8")
    unittest.main()
