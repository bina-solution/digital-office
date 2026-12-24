#!/usr/bin/env python3
"""held (scripts/ci/held.py): a unit of the gates that already passed is not run again where its verdict cannot have
changed — on this very tree with the same tools (DGO-3654).

    python3 scripts/test_held.py

Throwaway git repositories, a store of their own, and a real scripts/ci/gates.sh run on a tree of two gates of its own
(its lists cut to them): the first run runs both and keeps their passes, the rerun on the same tree holds them, a red is
never held, and a change runs them again. Standard library and bash only. It never skips itself.
"""
import contextlib
import importlib.util
import io
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

REPO = pathlib.Path(__file__).resolve().parents[1]
HELPER = REPO / "scripts" / "ci" / "held.py"
GATES = REPO / "scripts" / "ci" / "gates.sh"
LOCK = REPO / "scripts" / "ci" / "gates-lock.sh"
ENV_KEYS = ("DGO_HELD_STORE", "DGO_HELD_ROOT", "DGO_BIN", "G72_RECORDS", "G72_TRACE_ENV", "GITHUB_RUN_ID",
            "GITHUB_RUN_ATTEMPT")


def load():
    spec = importlib.util.spec_from_file_location("held_under_test", HELPER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                               "GIT_COMMITTER_EMAIL": "t@t"}).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="held-"))
        self.repo, self.store = self.tmp / "repo", self.tmp / "store"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "a.txt").write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "one")
        self.saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        os.environ.update(DGO_HELD_STORE=str(self.store), DGO_HELD_ROOT=str(self.repo), G72_RECORDS=str(self.tmp / "r"))
        self.h = load()

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def quiet(self, fn, *a):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            return fn(*a), err.getvalue()


class Key(Base):
    def test_a_clean_checkout_has_a_key_of_its_tree_and_tools(self):
        k, _ = self.quiet(self.h.key, self.repo)
        self.assertRegex(k, r"^[0-9a-f]{40}\.[0-9a-f]{12}$")
        self.assertEqual(k.split(".")[0], git(self.repo, "rev-parse", "HEAD^{tree}"))

    def test_no_store_no_key(self):
        os.environ.pop("DGO_HELD_STORE")
        self.assertEqual(self.quiet(self.h.key, self.repo)[0], "")

    def test_a_tree_of_a_tests_own_is_never_held(self):
        os.environ["DGO_HELD_ROOT"] = str(self.tmp)            # the top-level run named another checkout
        self.assertEqual(self.quiet(self.h.key, self.repo)[0], "")
        os.environ.pop("DGO_HELD_ROOT")                         # …or none
        self.assertEqual(self.quiet(self.h.key, self.repo)[0], "")

    def test_a_checkout_with_changes_or_untracked_files_is_never_held(self):
        (self.repo / "new.txt").write_text("x\n")
        k, said = self.quiet(self.h.key, self.repo)
        self.assertEqual(k, "")
        self.assertIn("1 changed or untracked path", said)
        (self.repo / "new.txt").unlink()
        (self.repo / "a.txt").write_text("changed\n")
        self.assertEqual(self.quiet(self.h.key, self.repo)[0], "")

    def test_other_tools_are_another_key(self):
        k1, _ = self.quiet(self.h.key, self.repo)
        self.h._TOOLS["text"] = self.h.tools() + "; python 9.9"
        self.assertNotEqual(self.quiet(self.h.key, self.repo)[0], k1)


class HeldAndKept(Base):
    def test_only_a_pass_is_held_and_only_on_its_tree(self):
        k, _ = self.quiet(self.h.key, self.repo)
        self.assertEqual(self.h.keep(self.repo, "gate", {"a-lint": "PASS", "b-lint": "FAIL", "c-lint": "NOT RUN"}, k), 1)
        got = self.h.held(self.repo, "gate", ["a-lint", "b-lint", "c-lint"], k)
        self.assertEqual(list(got), ["a-lint"])
        self.assertIn(f"passed on this tree ({k[:9]})", got["a-lint"])
        self.assertEqual(self.h.held(self.repo, "self-test", ["a-lint"], k), {}, "a kind holds only its own")
        # a new commit of the same tree (a rerun, a re-push) holds it; a commit of another tree does not
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "same tree")
        self.assertEqual(list(self.h.held(self.repo, "gate", ["a-lint"], self.quiet(self.h.key, self.repo)[0])),
                         ["a-lint"])
        (self.repo / "a.txt").write_text("two\n")
        git(self.repo, "commit", "-qam", "two")
        self.assertEqual(self.h.held(self.repo, "gate", ["a-lint"], self.quiet(self.h.key, self.repo)[0]), {})

    def test_no_key_holds_and_keeps_nothing(self):
        self.assertEqual(self.h.keep(self.repo, "gate", {"a-lint": "PASS"}, ""), 0)
        self.assertEqual(self.h.held(self.repo, "gate", ["a-lint"], ""), {})
        self.assertFalse(any(self.store.glob("*.json")))

    def test_an_unreadable_ledger_holds_nothing(self):
        k, _ = self.quiet(self.h.key, self.repo)
        (self.store / f"{k}.json").write_text("{not json")
        self.assertEqual(self.h.held(self.repo, "gate", ["a-lint"], k), {})
        self.assertEqual(self.h.keep(self.repo, "gate", {"a-lint": "PASS"}, k), 1)   # and is written whole again
        self.assertEqual(list(self.h.held(self.repo, "gate", ["a-lint"], k)), ["a-lint"])

    def test_g72_without_a_built_dgo_holds_by_the_tree_alone(self):
        k, _ = self.quiet(self.h.key, self.repo)
        self.h.keep(self.repo, "g72", {"apps/x/test_x.py": "PASS"}, k)
        got = self.h.held(self.repo, "g72", ["apps/x/test_x.py", "apps/y/test_y.py"], k)
        self.assertEqual(list(got), ["apps/x/test_x.py"])

    def test_g72_with_a_built_dgo_holds_what_py_affected_does_not_name(self):
        records = self.tmp / "r"
        records.mkdir()
        head = git(self.repo, "rev-parse", "HEAD")                # a record names real commits: git measures them
        self.record(head, {"t/test_a.py": head})
        dgo = self.tmp / "dgo"
        os.environ.update(DGO_BIN=str(dgo), G72_TRACE_ENV="Python 3.12.16")
        k, _ = self.quiet(self.h.key, self.repo)
        units = ["t/test_a.py", "t/test_b.py"]
        for says, rc, want in (('echo t/test_b.py; echo "G72: 1 of 2 tests run" >&2', 0, ["t/test_a.py"]),
                               ("echo ALL", 0, []), ("echo t/test_b.py", 1, [])):
            self.fake_dgo(says, rc)
            got, _ = self.quiet(self.h.held, self.repo, "g72", units, k)
            self.assertEqual(sorted(got), want, says)
            if want:
                self.assertEqual(got["t/test_a.py"], f"nothing it read changed since it passed on {head[:9]} "
                                                     "(dgo ci py-affected)")
        os.environ["DGO_BIN"] = str(self.tmp / "no-such-dgo")      # no binary: held by the tree alone
        self.assertEqual(self.quiet(self.h.held, self.repo, "g72", units, k)[0], {})

    def record(self, head, packages, env="Python 3.12.16"):
        (self.tmp / "r" / f"{head}.json").write_text(__import__("json").dumps(
            {"head": head, "env": env, "packages": {t: {"head": h} for t, h in packages.items()}}))

    def fake_dgo(self, says, rc=0):
        dgo = self.tmp / "dgo"
        dgo.write_text(f'#!/bin/sh\n[ "$1 $2" = "ci py-affected" ] || exit 9\necho "$@" > "{self.tmp}/asked"\n'
                       f'{says}\nexit {rc}\n')
        dgo.chmod(0o755)

    def test_a_record_from_before_a_change_to_the_selector_holds_nothing(self):
        (self.tmp / "r").mkdir()
        sel = self.repo / "scripts" / "ci" / "held.py"
        sel.parent.mkdir(parents=True)
        sel.write_text("one\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "the selector, one")
        old = git(self.repo, "rev-parse", "HEAD")
        sel.write_text("two\n")
        git(self.repo, "commit", "-qam", "the selector, two")
        new = git(self.repo, "rev-parse", "HEAD")
        os.environ.update(DGO_BIN=str(self.tmp / "dgo"), G72_TRACE_ENV="Python 3.12.16")
        self.fake_dgo("echo t/test_b.py")
        k, _ = self.quiet(self.h.key, self.repo)
        units = ["t/test_a.py", "t/test_b.py"]
        self.record(old, {"t/test_a.py": old})
        got, err = self.quiet(self.h.held, self.repo, "g72", units, k)
        self.assertEqual(got, {}, "a record from before the selector's change holds nothing")
        self.assertIn("1 of 1 record(s) are from before a change to the selector", err)
        self.assertFalse((self.tmp / "asked").exists(), "dgo is not even asked")
        self.record(new, {"t/test_a.py": old})                     # carried from before the change: still nothing
        self.assertEqual(self.quiet(self.h.held, self.repo, "g72", units, k)[0], {})
        self.record(new, {"t/test_a.py": new})
        self.assertEqual(sorted(self.quiet(self.h.held, self.repo, "g72", units, k)[0]), ["t/test_a.py"])

    def test_the_records_are_asked_with_the_python_and_these_tools(self):
        env = self.h.trace_env()
        self.assertRegex(env, r"^Python \d+\.\d+\.\d+ tools [0-9a-f]{12}$")
        (self.tmp / "r").mkdir()
        head = git(self.repo, "rev-parse", "HEAD")
        self.record(head, {"t/test_a.py": head}, env=env)
        os.environ["DGO_BIN"] = str(self.tmp / "dgo")              # G72_TRACE_ENV unset: trace_env(), as recorded
        self.fake_dgo("echo t/test_b.py")
        k, _ = self.quiet(self.h.key, self.repo)
        self.assertEqual(sorted(self.quiet(self.h.held, self.repo, "g72", ["t/test_a.py", "t/test_b.py"], k)[0]),
                         ["t/test_a.py"])
        self.assertTrue((self.tmp / "asked").read_text().strip().endswith("--env " + env))
        cli = subprocess.run(["python3", str(HELPER), "trace-env"], capture_output=True, text=True, timeout=120)
        self.assertEqual(cli.stdout.strip(), env, "the workflow's G72_TRACE_ENV is the same words")

    def test_a_held_test_keeps_its_entry_in_the_record_that_replaces_the_one_under_head(self):
        records = self.tmp / "r"
        records.mkdir()
        head = "a" * 40
        (records / f"{head}.json").write_text('{"env": "Python 3.12.16", "packages": {"t/test_a.py": {"head": "%s", '
                                              '"files": ["t/test_a.py"]}}}' % head)
        (records / f"{'b' * 40}.json").write_text('{"env": "Python 3.11.0", "packages": {"t/test_b.py": {"head": "x"}}}')
        rec = self.tmp / "record.json"
        rec.write_text('{"env": "Python 3.12.16", "packages": {"t/test_c.py": {"head": "c"}}, "unheld": {}}')
        self.assertEqual(self.h.carry(rec, ["t/test_a.py", "t/test_b.py", "t/test_c.py"]), 1)
        got = __import__("json").loads(rec.read_text())["packages"]
        self.assertEqual(sorted(got), ["t/test_a.py", "t/test_c.py"], "another Python's record is never carried")
        self.assertEqual(got["t/test_a.py"]["head"], head)


class TheCommandLine(Base):
    def run_held(self, *args, stdin=""):
        return subprocess.run(["python3", str(HELPER), *args], cwd=self.repo, input=stdin, capture_output=True,
                              text=True, timeout=120, env=os.environ.copy())

    def test_key_then_keep_then_held(self):
        k = self.run_held("key").stdout.strip()
        self.assertRegex(k, r"^[0-9a-f]{40}\.[0-9a-f]{12}$")
        self.run_held("keep", "--kind", "gate", "--key", k, stdin="a-lint\tPASS\nb-lint\tFAIL\n")
        out = self.run_held("held", "--kind", "gate", "--key", k, stdin="a-lint\nb-lint\n").stdout
        self.assertEqual([ln.split("\t")[0] for ln in out.splitlines()], ["a-lint"])
        self.assertEqual(self.run_held("held", "--kind", "gate", "--key", "", stdin="a-lint\n").stdout, "")


class GatesSh(Base):
    """The real gates.sh, its lists cut to two gates of this tree: alpha (fast, self-tested) and beta (slow). The lists
    hold for gates.sh's own registry check, which every fast lane starts with (DGO-3389): beta takes no --self-test, and
    run-gates.py is there, with no --strict gate."""

    SELF_TEST = 'if "--self-test" in sys.argv:\n    print("{n} self-test: ok")\n    sys.exit(0)\n'
    GATE = 'print("{n}: checked")\nsys.exit(1 if open("verdict.txt").read().strip() == "red" else 0)\n'

    def setUp(self):
        super().setUp()
        (self.repo / "scripts" / "ci").mkdir(parents=True)
        (self.repo / "scripts" / "refactor").mkdir()
        src = GATES.read_text(encoding="utf-8")
        for name, value in (("GATES", "alpha-lint beta-lint"), ("SELF_TESTED", "alpha-lint"), ("STRICT", ""),
                            ("SLOW", "beta-lint")):
            # GATES spans lines and ends on a line of its own; the others are one line each
            pat = rf"^{name}=\(\n.*?^\)\n" if name == "GATES" else rf"^{name}=\([^\n]*\)\n"
            src, n = re.subn(pat, f"{name}=({value})\n", src, count=1, flags=re.M | re.S)
            self.assertEqual(n, 1, f"gates.sh has no {name} list to cut")
        (self.repo / "scripts" / "ci" / "gates.sh").write_text(src, encoding="utf-8")
        shutil.copy(LOCK, self.repo / "scripts" / "ci" / "gates-lock.sh")
        shutil.copy(HELPER, self.repo / "scripts" / "ci" / "held.py")
        for n in ("alpha-lint", "beta-lint"):
            code = "import sys\n" + (self.SELF_TEST if n == "alpha-lint" else "") + self.GATE
            (self.repo / "scripts" / "refactor" / f"{n}.py").write_text(code.format(n=n), encoding="utf-8")
        (self.repo / "scripts" / "refactor" / "run-gates.py").write_text("GATE_ARGS = {}\n", encoding="utf-8")
        (self.repo / "verdict.txt").write_text("green\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "gates")
        os.environ.pop("DGO_HELD_ROOT")                         # the top-level run names its own checkout

    def lane(self, lane):
        env = {**os.environ, "DGO_GATES_LOCK": "off", "DGO_GATES_HEAVY": "off", "DGO_GATES_IN_CONTAINER": "1"}
        p = subprocess.run(["bash", "scripts/ci/gates.sh", lane], cwd=self.repo, capture_output=True, text=True,
                           timeout=300, env=env)
        return p.returncode, p.stdout + p.stderr

    def test_a_rerun_on_the_same_tree_runs_nothing_that_passed(self):
        rc, out = self.lane("--fast")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?m)^  registry  holds: 2 gates, 1 self-tests  ")
        self.assertRegex(out, r"(?m)^  self-test  alpha-lint  \(\d+ s\)  alpha-lint self-test: ok$")
        self.assertRegex(out, r"(?m)^  PASS  alpha-lint  \(\d+ s\)$")
        self.assertNotIn("held: passed", out)
        rc, out = self.lane("--fast")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?m)^  self-test  alpha-lint  \(0 s\)  held: passed on this tree")
        self.assertRegex(out, r"(?m)^  PASS  alpha-lint  \(0 s\)\n      held: passed on this tree")
        self.assertIn("gates: 2 held", out)
        self.assertRegex(out, r"(?m)^gates: 1/1 PASS")             # the line the release page reads, unchanged

    def test_a_red_is_never_held_and_a_change_runs_everything_again(self):
        (self.repo / "verdict.txt").write_text("red\n")
        git(self.repo, "commit", "-qam", "red")
        self.assertEqual(self.lane("--slow")[0], 1)
        rc, out = self.lane("--slow")
        self.assertEqual(rc, 1, "a red is asked again, never held")
        self.assertRegex(out, r"(?m)^  FAIL  beta-lint  \(\d+ s\)$")
        (self.repo / "verdict.txt").write_text("green\n")
        git(self.repo, "commit", "-qam", "green")
        rc, out = self.lane("--slow")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("held: passed", out)
        self.assertIn("held: passed", self.lane("--slow")[1])
        (self.repo / "a.txt").write_text("changed\n")              # another tree: it runs
        git(self.repo, "commit", "-qam", "another tree")
        self.assertNotIn("held: passed", self.lane("--slow")[1])

    def test_a_self_test_beside_a_red_gate_is_asked_again(self):
        (self.repo / "verdict.txt").write_text("red\n")
        git(self.repo, "commit", "-qam", "red")
        self.assertEqual(self.lane("--fast")[0], 1)
        rc, out = self.lane("--fast")
        self.assertEqual(rc, 1, out)
        # held, it would leave the plain-run comparison of the rerun's gate nothing to compare (the second reader)
        self.assertRegex(out, r"(?m)^  self-test  alpha-lint  \(\d+ s\)  alpha-lint self-test: ok$")
        self.assertNotIn("held: passed", out)

    def test_a_self_test_that_is_the_plain_run_is_never_kept(self):
        (self.repo / "scripts" / "refactor" / "alpha-lint.py").write_text(
            'print("alpha-lint: checked")  # it names "--self-test", so the lists hold, and ignores it\n')
        git(self.repo, "commit", "-qam", "alpha ignores --self-test")
        for _ in range(2):
            rc, out = self.lane("--fast")
            self.assertEqual(rc, 1, out)
            self.assertIn("SELF-TEST IS THE PLAIN RUN  alpha-lint", out)
            self.assertIn("gates: 1 FAILING — alpha-lint:self-test-ignored", out)      # that alone is the red
            self.assertNotIn("held: passed", out)

    def test_without_a_store_every_gate_runs(self):
        self.assertEqual(self.lane("--fast")[0], 0)
        os.environ.pop("DGO_HELD_STORE")
        rc, out = self.lane("--fast")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("held", out)


class G72(Base):
    """The real plane-tests-lint.py on a tree of one plane and two tests: the rerun runs only the one that failed."""

    def setUp(self):
        super().setUp()
        (self.repo / "scripts" / "refactor").mkdir(parents=True)
        (self.repo / "scripts" / "ci").mkdir()
        shutil.copy(REPO / "scripts" / "refactor" / "plane-tests-lint.py", self.repo / "scripts" / "refactor")
        shutil.copy(HELPER, self.repo / "scripts" / "ci" / "held.py")
        plane = self.repo / "platform-base" / "thing"
        plane.mkdir(parents=True)
        (plane / "app.py").write_text("X = 1\n")
        (plane / "test_good.py").write_text('print("good")\n')
        (plane / "test_bad.py").write_text('import sys\nsys.exit(0 if open("verdict.txt").read().strip() == "green" '
                                           'else 1)\n')
        (self.repo / "verdict.txt").write_text("red\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "plane")
        for k in ("G72_JOBS", "G72_TRACE_DIR"):
            os.environ.pop(k, None)

    def g72(self):
        p = subprocess.run(["python3", "scripts/refactor/plane-tests-lint.py"], cwd=self.repo, capture_output=True,
                           text=True, timeout=300, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        return p.returncode, p.stdout + p.stderr

    def test_the_rerun_runs_only_what_failed(self):
        rc, out = self.g72()
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"(?m)^  PASS      platform-base/thing/test_good\.py")
        rc, out = self.g72()
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"(?m)^  HELD      platform-base/thing/test_good\.py  — passed on this tree")
        self.assertRegex(out, r"(?m)^  FAIL      platform-base/thing/test_bad\.py")
        self.assertIn("1 held (passed before where nothing they read changed)", out)
        os.environ.pop("DGO_HELD_STORE")                         # no store: both run
        self.assertNotIn("HELD", self.g72()[1])

    def test_a_built_dgo_holds_a_test_nothing_it_read_changed_for(self):
        (self.tmp / "r").mkdir()
        head = git(self.repo, "rev-parse", "HEAD")
        (self.tmp / "r" / f"{head}.json").write_text(__import__("json").dumps(
            {"head": head, "env": "Python 3.12.16", "packages": {"platform-base/thing/test_good.py": {"head": head}}}))
        dgo = self.tmp / "dgo"
        dgo.write_text('#!/bin/sh\necho platform-base/thing/test_bad.py\n')
        dgo.chmod(0o755)
        (self.repo / "verdict.txt").write_text("green\n")         # another tree: nothing is held by it
        git(self.repo, "commit", "-qam", "green")
        os.environ.update(DGO_BIN=str(dgo), G72_TRACE_ENV="Python 3.12.16")
        rc, out = self.g72()
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, rf"(?m)^  HELD      platform-base/thing/test_good\.py  — nothing it read changed since "
                              rf"it passed on {head[:9]} \(dgo ci py-affected\)$")
        self.assertRegex(out, r"(?m)^  PASS      platform-base/thing/test_bad\.py")

    def test_a_store_that_fails_runs_everything(self):
        (self.repo / "scripts" / "ci" / "held.py").write_text(
            'def key(repo):\n    return "f" * 40 + "." + "0" * 12\n\n'
            'def held(*a):\n    raise RuntimeError("the store is gone")\n\nkeep = carry = held\n')
        git(self.repo, "commit", "-qam", "a store that fails")
        rc, out = self.g72()
        self.assertEqual(rc, 1, out)                              # test_bad's own red, nothing else
        self.assertNotIn("Traceback", out)
        self.assertIn("nothing is held — scripts/ci/held.py failed (RuntimeError('the store is gone'))", out)
        self.assertRegex(out, r"(?m)^  PASS      platform-base/thing/test_good\.py")
        self.assertRegex(out, r"(?m)^  FAIL      platform-base/thing/test_bad\.py")


if __name__ == "__main__":
    unittest.main(verbosity=1)
