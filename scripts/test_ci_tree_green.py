#!/usr/bin/env python3
"""tree-green (scripts/ci/tree-green): a check that passed on a tree is not run again on that tree (DGO-3654).

    python3 scripts/test_ci_tree_green.py

The owner, msg 5814: do not run the same gates again and again on code that did not change. Measured 2026-12-12…18 on the
Dell's runner: every version's proof ran the native core's Go tests in its `go` job, and go-test then ran them again on
the same dgo-stable commit (6 runs, 111 runner-minutes). These are the script's decisions, in a throwaway repository
with a store of its own, and the two workflows that use it, read from their YAML: who asks, who records, and when.

A green must never come from a different tree, from other tools, from a checkout with tracked changes, or from a
record that names another tree; and a record's fields reach the job's log only by their shape (a «::» line in a log is
a workflow command).
"""
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "ci" / "tree-green"
GO_TEST = ROOT / ".github" / "workflows" / "go-test.yml"
GATES = ROOT / ".github" / "workflows" / "gates-hosted.yml"


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class TreeGreen(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="tree-green-"))
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        (self.repo / "a.txt").write_text("one\n")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-qm", "one")
        self.store = self.tmp / "store"
        self.env = {**os.environ, "DGO_TREE_GREEN_DIR": str(self.store), "GITHUB_RUN_ID": "123456",
                    "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r",
                    "GITHUB_WORKFLOW": "gates-hosted", "GITHUB_JOB": "go", "GITHUB_REF_NAME": "dgo-stable"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_it(self, *args, env=None):
        return subprocess.run(["bash", str(SCRIPT), *args, "-C", str(self.repo)], capture_output=True, text=True,
                              env=env or self.env)

    def test_a_tree_never_recorded_runs(self):
        r = self.run_it("check", "go-tests")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("has not passed on tree", r.stdout)

    def test_recorded_then_had_with_the_run_it_came_from(self):
        self.assertEqual(self.run_it("record", "go-tests").returncode, 0)
        r = self.run_it("check", "go-tests")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("in run 123456 (gates-hosted/go, dgo-stable", r.stdout)
        self.assertIn("https://github.com/o/r/actions/runs/123456", r.stdout)

    def test_another_name_is_another_set_of_checks(self):
        self.run_it("record", "go-tests")
        self.assertEqual(self.run_it("check", "other-checks").returncode, 1)

    def test_the_same_tree_on_another_commit_is_had(self):
        # a merge or a follow that brings no byte of change: another commit, the same tree — the verdict is the tree's
        self.run_it("record", "go-tests")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "same tree")
        r = self.run_it("check", "go-tests")
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_a_changed_tree_runs(self):
        self.run_it("record", "go-tests")
        (self.repo / "a.txt").write_text("two\n")
        git(self.repo, "commit", "-qam", "two")
        self.assertEqual(self.run_it("check", "go-tests").returncode, 1)

    def test_a_checkout_with_tracked_changes_runs_and_records_nothing(self):
        self.run_it("record", "go-tests")
        (self.repo / "a.txt").write_text("dirty\n")
        r = self.run_it("check", "go-tests")
        self.assertEqual(r.returncode, 1)
        self.assertIn("differs from HEAD", r.stdout)
        shutil.rmtree(self.store)
        self.run_it("record", "go-tests")
        self.assertFalse(self.store.exists() and any(self.store.rglob("*-*")), "a dirty tree was recorded")

    def test_other_tools_are_another_key(self):
        self.run_it("record", "go-tests")
        stub = self.tmp / "bin"
        stub.mkdir()
        (stub / "go").write_text("#!/bin/sh\necho go version go9.99 linux/amd64\n")
        (stub / "go").chmod(0o755)
        r = self.run_it("check", "go-tests", env={**self.env, "PATH": f"{stub}:{os.environ['PATH']}"})
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("go9.99", r.stdout)

    def test_a_record_that_names_another_tree_is_not_a_green(self):
        self.run_it("record", "go-tests")
        rec = next(p for p in (self.store / "go-tests").iterdir() if not p.name.startswith("."))
        rec.write_text(re.sub(r"^tree=.*$", "tree=" + "0" * 40, rec.read_text(), flags=re.M))
        self.assertEqual(self.run_it("check", "go-tests").returncode, 1)

    def test_a_records_fields_reach_the_log_only_by_their_shape(self):
        self.run_it("record", "go-tests")
        rec = next(p for p in (self.store / "go-tests").iterdir() if not p.name.startswith("."))
        text = rec.read_text()
        text = re.sub(r"^job=.*$", "job=::set-env name=X::1", text, flags=re.M)
        text = re.sub(r"^url=.*$", "url=::warning::injected", text, flags=re.M)
        rec.write_text(text)
        r = self.run_it("check", "go-tests")
        self.assertEqual(r.returncode, 0)
        self.assertNotIn("::", r.stdout)

    def test_a_name_is_a_word(self):
        for bad in ("../x", "A B", ""):
            self.assertEqual(self.run_it("check", bad).returncode, 2, bad)

    def test_no_repository_runs(self):
        empty = self.tmp / "nogit"
        empty.mkdir()
        r = subprocess.run(["bash", str(SCRIPT), "check", "go-tests", "-C", str(empty)], capture_output=True,
                           text=True, env={**self.env, "GIT_CEILING_DIRECTORIES": str(self.tmp)})
        self.assertEqual(r.returncode, 1)


def job(text, name):
    """the lines of one top-level job of a workflow file"""
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [a-z][a-z0-9-]*:\n|\Z)", text, flags=re.M | re.S)
    assert m, name
    return m.group(1)


class Wiring(unittest.TestCase):
    def test_go_test_asks_on_a_push_alone_before_any_test(self):
        t = GO_TEST.read_text(encoding="utf-8")
        ask = t.index('if [ "${GITHUB_EVENT_NAME}" = push ] && bash scripts/ci/tree-green check go-tests; then')
        self.assertLess(ask, t.index("go test -p 2 -count=1"))
        self.assertLess(ask, t.index("step-aside\" --watch --line-too & watcher=$!"))

    def test_go_test_records_only_a_full_green_run_of_the_default_oracle(self):
        t = GO_TEST.read_text(encoding="utf-8")
        rec = t.index("bash scripts/ci/tree-green record go-tests")
        guard = t[t.rindex("if ", 0, rec):rec]
        for need in ('-n "${full}"', '"${GITHUB_EVENT_NAME}" != pull_request', '-z "${DGO_ORACLE_PROCESS:-}"'):
            self.assertIn(need, guard)
        self.assertLess(t.index("if [ \"${#red[@]}\" -gt 0 ]; then printf '::error::%s\\n' \"${red[@]}\"; exit 1; fi\n"
                                "          # green"), rec)
        # a selected run is not the whole set: `full` is dropped when a module's packages are not ./...
        self.assertIn('[ "${pkgs}" = "./..." ] || full=""', t)
        self.assertLess(t.index('[ "${pkgs}" = "./..." ] || full=""'), t.index('if [ -z "${pkgs}" ]; then'))

    def test_the_proofs_go_job_asks_with_its_python_and_skips_both_test_steps_on_a_hit(self):
        g = job(GATES.read_text(encoding="utf-8"), "go")
        ask = g.index("tree-green check go-tests -C .go")
        self.assertLess(g.index("actions/setup-python@"), ask)
        self.assertLess(g.index("the checkout, not the last run's leftovers"), ask)
        for step in ("vet, gofmt and the tests of platform-base/forward-auth",
                     "vet, gofmt and the tests of the native core"):
            i = g.index(step)
            self.assertLess(ask, i)
            cond = g[i:g.index("\n", g.index("if:", i))]
            self.assertIn("steps.cached.outputs.hit != 'true'", cond, step)

    def test_the_proofs_go_job_records_only_when_both_steps_ran_and_passed(self):
        g = job(GATES.read_text(encoding="utf-8"), "go")
        rec = g.index("tree-green record go-tests -C .go")
        self.assertLess(g.index("vet, gofmt and the tests of the native core"), rec)
        cond = g[g.rindex("if:", 0, rec):rec]
        for need in ("success()", "needs.gates.outputs.forward_auth == 'true'", "needs.gates.outputs.native == 'true'",
                     "steps.cached.outputs.hit != 'true'"):
            self.assertIn(need, cond)
        self.assertIn("continue-on-error: true", cond)


if __name__ == "__main__":
    unittest.main(verbosity=2)
