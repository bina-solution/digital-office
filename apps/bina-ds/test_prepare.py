#!/usr/bin/env python3
"""test_prepare — which memory folder Azaria reads at start (DGO-3117), by running hooks/prepare on throwaway trees.

    python3 apps/bina-ds/test_prepare.py      (G72 runs it; standard library only, needs bash and python3)

The hook writes BINA_DS_AGENT_MEMORY into the tree's .env: on a Windows office the Claude app's memory folder of the
user whose .dgo/office.json names this checkout (the folder's key, or after a move its old key's), on a Linux office
(or a Windows one whose record has none) the checkout owner's own; a folder the office named is kept while it is there;
one that is gone is not let go (the hook may run where the drive is not mounted); a name a .env line does not carry as
it is (a space, $) is not written; nothing found, nothing written; the .env's other lines stay. The machine's drives,
the office's Windows name and the owner's home are the test's (BINA_DS_WINDOWS_ROOT, BINA_DS_OFFICE_WINDOWS_DIR,
BINA_DS_CLAUDE_HOME).
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
OFFICE = "\\\\wsl.localhost\\Ubuntu\\home\\owner\\MyDGO"
OLD = "C:\\Users\\user\\Desktop\\Desktop\\MyDGO"


def key(path):
    return re.sub(r"[^A-Za-z0-9]", "-", path)


class Prepare(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="bina-ds-prepare-")
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo = os.path.join(self.root, "office")
        os.makedirs(os.path.join(self.repo, "apps/bina-ds/hooks"))
        shutil.copy(os.path.join(HERE, "hooks", "prepare"), os.path.join(self.repo, "apps/bina-ds/hooks"))
        os.makedirs(os.path.join(self.repo, "scripts"))
        shutil.copy(os.path.join(REPO, "scripts", "lib.sh"), os.path.join(self.repo, "scripts"))
        self.win, self.home = os.path.join(self.root, "mnt"), os.path.join(self.root, "home")
        os.makedirs(self.win)
        os.makedirs(self.home)

    def record(self, user, dir_, from_=None, drive="c"):
        d = os.path.join(self.win, drive, "Users", user, ".dgo")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "office.json"), "w", encoding="utf-8") as f:
            json.dump({"dir": dir_, **({"from": from_} if from_ else {}), "at": "2026-12-03T19:52:37Z"}, f)
        return os.path.join(self.win, drive, "Users", user)

    def memory(self, profile, folder):
        m = os.path.join(profile, ".claude", "projects", key(folder), "memory")
        os.makedirs(m)
        with open(os.path.join(m, "MEMORY.md"), "w") as f:
            f.write("- [a note](a.md) — one line\n")
        return m

    def run_hook(self, env_text="", office=OFFICE, home=None):
        with open(os.path.join(self.repo, ".env"), "w") as f:
            f.write("DEPLOYMENT_NAME=test\n" + env_text)
        env = dict(os.environ, BINA_DS_WINDOWS_ROOT=self.win, BINA_DS_OFFICE_WINDOWS_DIR=office,
                   BINA_DS_CLAUDE_HOME=self.home if home is None else home)
        r = subprocess.run(["bash", os.path.join(self.repo, "apps/bina-ds/hooks/prepare")], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.repo, ".env")) as f:
            said = dict(ln.split("=", 1) for ln in f.read().splitlines() if "=" in ln)
        self.assertEqual(said.get("DEPLOYMENT_NAME"), "test", "the .env's other lines stay")
        return said.get("BINA_DS_AGENT_MEMORY"), r.stdout + r.stderr

    def test_the_windows_user_whose_record_names_this_office(self):
        other = self.record("guest", "C:\\Users\\guest\\other-office")
        self.memory(other, "C:\\Users\\guest\\other-office")
        mine = self.memory(self.record("user", OFFICE, OLD), OFFICE)
        self.assertEqual(self.run_hook()[0], mine)

    def test_a_name_a_dotenv_line_does_not_carry_is_not_written(self):
        for user in ("Mr $HOME", "a#b"):
            with self.subTest(user=user):
                self.memory(self.record(user, OFFICE, drive=user[0].lower()), OFFICE)
                said, out = self.run_hook()
                self.assertIsNone(said)
                self.assertIn("does not carry as it is", out)

    def test_a_record_without_a_memory_falls_to_the_owners_own(self):
        self.record("user", OFFICE, OLD)                 # this office's record, and no memory under either key
        m = os.path.join(self.home, ".claude", "projects", key(os.path.realpath(self.repo)), "memory")
        os.makedirs(m)
        self.assertEqual(self.run_hook()[0], m)

    def test_a_record_of_another_office_gives_nothing(self):
        p = self.record("user", "C:\\Users\\user\\some-other-office")
        self.memory(p, "C:\\Users\\user\\some-other-office")
        said, out = self.run_hook()
        self.assertIsNone(said)
        self.assertIn("AGENTS.md alone", out)

    def test_after_a_move_the_old_folders_memory_when_the_new_key_has_none(self):
        old = self.memory(self.record("user", OFFICE, OLD), OLD)
        self.assertEqual(self.run_hook()[0], old)

    def test_case_and_wsl_dollar_name_the_same_folder(self):
        mine = self.memory(self.record("user", OFFICE), OFFICE)
        self.assertEqual(self.run_hook(office="\\\\WSL$\\Ubuntu\\home\\owner\\mydgo\\")[0], mine)

    def test_a_linux_office_reads_its_owners_own(self):
        m = os.path.join(self.home, ".claude", "projects", key(os.path.realpath(self.repo)), "memory")
        os.makedirs(m)
        self.assertEqual(self.run_hook(office="")[0], m)

    def test_a_named_folder_is_kept_while_it_is_there(self):
        named = os.path.join(self.root, "chosen-memory")
        os.makedirs(named)
        self.memory(self.record("user", OFFICE), OFFICE)
        said, out = self.run_hook(f"BINA_DS_AGENT_MEMORY={named}\n")
        self.assertEqual(said, named)
        self.assertIn("reads the office's memory from", out)

    def test_a_named_folder_that_is_gone_is_replaced_by_one_found_and_else_kept(self):
        gone = os.path.join(self.root, "gone-memory")
        said, out = self.run_hook(f"BINA_DS_AGENT_MEMORY={gone}\n")
        self.assertEqual(said, gone, "not let go: from a container the drive is not there at all")
        self.assertIn("reads nothing", out)
        mine = self.memory(self.record("user", OFFICE), OFFICE)
        self.assertEqual(self.run_hook(f"BINA_DS_AGENT_MEMORY={gone}\n")[0], mine)

    def test_a_torn_record_is_skipped(self):
        d = os.path.join(self.win, "c", "Users", "user", ".dgo")
        os.makedirs(d)
        with open(os.path.join(d, "office.json"), "w") as f:
            f.write('{"dir": "\\\\\\\\wsl.local')
        said, out = self.run_hook()
        self.assertIsNone(said)
        self.assertIn("AGENTS.md alone", out)


if __name__ == "__main__":
    unittest.main()
