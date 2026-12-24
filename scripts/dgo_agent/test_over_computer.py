#!/usr/bin/env python3
"""test_over_computer — `dgo agent --office <office>` reaches an office that is NOT linked through this office's
Computers app (DGO-1684): the right computer, the command as typed minus the local flags, and nothing of ours
crossing to the other office.

    python3 scripts/dgo_agent/test_over_computer.py

Python 3.9, standard library only; no engine, no network: `dgo computers ssh` is played by a fake runner, and
the remote script is checked by running it in a local `sh` against a fake `docker` and a fake checkout.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()          # never the operator's cached tokens
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for _stream in (sys.stdout, sys.stderr):                     # a failure prints Hebrew: UTF-8 on every host (G10)
    _stream.reconfigure(encoding="utf-8")

from dgo_agent import over_computer as oc  # noqa: E402
from dgo_agent.client import AgentError  # noqa: E402

LIST = (
    f"{'computer_local-local':28} {'המחשב הזה':24} root@172.18.0.1\n"
    f"{'computer_ssh-00000007':28} {'שרת פיתוח בינה סלושנס':24} root@93.184.216.2\n"
    f"{'computer_ssh-00000006':28} {'שרת דוגמה':24} root@93.184.216.5\n"
)


class FakeDgo:
    """`dgo computers ssh list` and the office probe, per computer; records every call."""

    def __init__(self, offices: dict):
        self.offices = offices            # computer id → the console container's name there ("" = no office)
        self.calls = []

    def __call__(self, args, timeout):
        self.calls.append(args)
        if args[:3] == ["computers", "ssh", "list"]:
            return subprocess.CompletedProcess(args, 0, LIST, "")
        name = self.offices.get(args[2], "")
        return subprocess.CompletedProcess(args, 0, f"{name}\t/root/digital-office\n" if name else "", "")


class Flags(unittest.TestCase):
    def test_local_flags_never_cross(self):
        typed = ["--office", "exampleu", "--app", "bina-claude", "--token", "SECRET", "--url=http://x", "send", "abc", "שלום עולם"]
        self.assertEqual(oc.strip_local_flags(typed), ["--app", "bina-claude", "send", "abc", "שלום עולם"])
        self.assertEqual(oc.strip_local_flags(["--office=exampleu", "list", "--json"]), ["list", "--json"])

    def test_an_abbreviated_token_or_office_is_refused_not_forwarded(self):
        for typed in (["--tok", "SECRET", "list"], ["--off", "exampleu", "list"], ["--ur=http://x", "list"]):
            with self.assertRaises(AgentError):
                oc.strip_local_flags(typed)

    def test_a_local_file_is_refused(self):
        for typed in (["new", "-f", "brief.md", "go"], ["send", "x", "--file=a.txt", "go"], ["new", "--fi", "a", "go"],
                      ["new", "-f/tmp/brief.md", "go"], ["new", "-Ff", "brief.md", "go"]):
            with self.assertRaises(AgentError):
                oc.strip_local_flags(typed)
        for typed in (["new", "-F", "-t", "of it", "go"], ["new", "-tfirst", "go"], ["send", "x", "a -f in the text"]):
            self.assertEqual(oc.strip_local_flags(typed), typed)

    def test_a_long_label_does_not_shift_the_host(self):
        line = f"{'computer_ssh-00000006':28} {'שרת דוגמה, הראשי של הלקוח הגדול':24} root@93.184.216.5  (shared)"
        self.assertEqual(oc.parse_list(line), [{"id": "computer_ssh-00000006", "label": "שרת דוגמה, הראשי של הלקוח הגדול",
                                                "host": "93.184.216.5"}])


class FindTheComputer(unittest.TestCase):
    def setUp(self):
        oc.save_config({})
        # what is learnt by asking is tested apart from this checkout's own herd file, which may already say it
        self.herd_names, oc.herd_names = oc.herd_names, lambda office: {office.strip().lower()}
        self.addCleanup(setattr, oc, "herd_names", self.herd_names)

    def test_by_the_name_the_office_calls_itself_then_remembered(self):
        fake = FakeDgo({"computer_ssh-00000007": "console-staging", "computer_ssh-00000006": "console-exampleu"})
        f = oc.Finder(run=fake)
        self.assertEqual(f.find("exampleu"), "computer_ssh-00000006")
        self.assertNotIn("computer_local-local", [c[2] for c in fake.calls if len(c) > 2])
        fake.calls.clear()
        self.assertEqual(oc.Finder(run=fake).find("Exampleu"), "computer_ssh-00000006")
        self.assertEqual(fake.calls, [], "the second time asks nobody")
        self.assertEqual(oc.Finder(run=fake).find("staging"), "computer_ssh-00000007", "learnt on the way")

    def test_by_id_label_or_host_without_asking_any_computer(self):
        fake = FakeDgo({})
        for name in ("computer_ssh-00000006", "שרת דוגמה", "93.184.216.5"):
            self.assertEqual(oc.Finder(run=fake).find(name), "computer_ssh-00000006")
        self.assertTrue(all(c[:3] == ["computers", "ssh", "list"] for c in fake.calls))

    def test_the_herds_other_name_or_address_for_it_asks_no_computer(self):
        # a client on 2026-12-22: its link has a hyphen its console's name has not, and the herd declares its address
        fake = FakeDgo({})
        f = oc.Finder(run=fake, names=lambda office: {office, "exu", "93.184.216.5"})
        self.assertEqual(f.find("exu-vps"), "computer_ssh-00000006")
        self.assertEqual([c[:3] for c in fake.calls], [["computers", "ssh", "list"]])
        # …and a name learnt before answers for the other one, asking nobody at all
        oc.Finder(run=FakeDgo({"computer_ssh-00000006": "console-exu"}), names=lambda o: {o}).find("exu")
        fake.calls.clear()
        self.assertEqual(oc.Finder(run=fake, names=lambda o: {o, "exu"}).find("exu-vps"), "computer_ssh-00000006")
        self.assertEqual(fake.calls, [])
        oc.Finder(run=fake, names=lambda o: {o, "exu"}).forget("exu-vps")
        self.assertNotIn("exu", oc.Finder(run=fake)._remembered())

    def test_the_herd_file_says_the_names(self):
        saved, oc.herd_names = oc.REPO, self.herd_names
        with tempfile.TemporaryDirectory() as d:
            oc.REPO = Path(d)
            try:
                self.assertEqual(oc.herd_names("Acme-VPS"), {"acme-vps"}, "no herd file: its own name")
                (oc.REPO / "apps/computers").mkdir(parents=True)
                herd = oc.REPO / "apps/computers/herd.yaml"
                herd.write_text("offices:\n  mill:\n    aliases: [old-mill]\nclients:\n  acme:\n    aliases: [acme-vps]\n"
                                "    host: 192.0.2.7\n  bare:\n", encoding="utf-8")
                try:
                    import yaml  # noqa: F401
                except ImportError:
                    self.skipTest("no PyYAML on this python")
                self.assertEqual(oc.herd_names("Acme-VPS"), {"acme", "acme-vps", "192.0.2.7"})
                self.assertEqual(oc.herd_names("old-mill"), {"mill", "old-mill"})
                self.assertEqual(oc.herd_names("elsewhere"), {"elsewhere"})
                self.assertFalse(oc.shares_its_server("acme-vps"))
                self.assertFalse(oc.shares_its_server("mill"), "no address declared: nothing to share")
                with herd.open("a", encoding="utf-8") as f:
                    f.write("  beside:\n    host: 192.0.2.7\n")
                self.assertTrue(oc.shares_its_server("acme-vps") and oc.shares_its_server("beside"))
                herd.write_text("offices: [", encoding="utf-8")
                self.assertEqual(oc.herd_names("acme"), {"acme"}, "a broken herd file stops nothing")
            finally:
                oc.REPO = saved

    def test_an_office_nobody_runs_is_an_error_that_says_how_offices_are_found(self):
        f = oc.Finder(run=FakeDgo({"computer_ssh-00000006": "console-exampleu"}))
        with self.assertRaises(AgentError) as e:
            oc.run_there("nowhere", ["list"], finder=f)
        self.assertIn("DEPLOYMENT_NAME", e.exception.message)

    def test_every_office_on_a_computer_is_learnt(self):
        def run(args, timeout):
            if args[:3] == ["computers", "ssh", "list"]:
                return subprocess.CompletedProcess(args, 0, LIST, "")
            out = "console-exampleu-ci\t/root/ci\nconsole-exampleu\t/root/digital-office\n" if args[2] == "computer_ssh-00000006" else ""
            return subprocess.CompletedProcess(args, 0, out, "")
        f = oc.Finder(run=run)
        self.assertEqual(f.find("exampleu"), "computer_ssh-00000006")
        self.assertEqual(oc.Finder(run=FakeDgo({})).find("exampleu-ci"), "computer_ssh-00000006", "remembered")

    def test_a_computer_that_times_out_costs_only_itself(self):
        def run(args, timeout):
            if args[2] == "computer_ssh-00000007":
                raise subprocess.TimeoutExpired(args, timeout)
            return FakeDgo({"computer_ssh-00000006": "console-exampleu"})(args, timeout)
        self.assertEqual(oc.Finder(run=run).find("exampleu"), "computer_ssh-00000006")


class TheRemoteScript(unittest.TestCase):
    """What arrives on the far side, run by a real `sh` against a fake docker and checkout."""

    def run_far(self, script, console_dir, also=""):
        d = Path(tempfile.mkdtemp())
        (d / "bin").mkdir()
        (d / "bin" / "docker").write_text(f"#!/bin/sh\nprintf '{also}console-exampleu\\t{console_dir}\\n'\n")
        (d / "bin" / "docker").chmod(0o755)
        line = oc.wrapped(script)
        env = {**os.environ, "PATH": f"{d / 'bin'}:{os.environ['PATH']}"}
        return subprocess.run(["sh", "-c", line], capture_output=True, text=True, env=env)

    def test_runs_dgo_agent_in_the_offices_checkout_with_the_words_intact(self):
        co = Path(tempfile.mkdtemp())
        (co / "bbox").write_text("#!/bin/sh\nprintf '%s|' \"$PWD\" \"$@\"\n")   # the far office's name for it, until cli-108
        (co / "bbox").chmod(0o755)
        args = ["--app", "bina-claude", "new", "-F", "תבדוק את הדיסק, ואת ה-$HOME שלך \"עכשיו\"; rm -rf /"]
        p = self.run_far(oc.agent_script(args, "exampleu"), co)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout, "|".join([str(co), "agent", *args]) + "|")

    def test_an_office_on_0_4_runs_its_dgo(self):
        co = Path(tempfile.mkdtemp())
        for name in ("dgo", "bbox"):   # 0.4's checkout: the command and its alias
            (co / name).write_text(f"#!/bin/sh\nprintf '%s|' {name} \"$@\"\n")
            (co / name).chmod(0o755)
        p = self.run_far(oc.agent_script(["list"], "exampleu"), co)
        self.assertEqual((p.returncode, p.stdout), (0, "dgo|agent|list|"), p.stderr)

    def test_the_office_by_its_name_when_the_computer_runs_two(self):
        co = Path(tempfile.mkdtemp())
        (co / "bbox").write_text("#!/bin/sh\nprintf '%s' \"$PWD\"\n")   # the far office's name for it, until cli-108
        (co / "bbox").chmod(0o755)
        p = self.run_far(oc.agent_script(["list"], "exampleu"), co, also="console-exampleu-ci\\t/root/ci\\n")
        self.assertEqual((p.returncode, p.stdout), (0, str(co)), p.stderr)
        p = self.run_far(oc.agent_script(["list"], "elsewhere"), co, also="console-exampleu-ci\\t/root/ci\\n")
        self.assertEqual(p.returncode, oc.NO_CHECKOUT, "two offices and neither by that name: none")

    def test_the_neighbour_on_a_shared_server_never_runs_it(self):
        # Exampler and Examplen, one server: with only the neighbour's console up, the command is refused, not run there
        co = Path(tempfile.mkdtemp())
        (co / "dgo").write_text("#!/bin/sh\nprintf '%s' \"$PWD\"\n")
        (co / "dgo").chmod(0o755)
        p = self.run_far(oc.agent_script(["list"], "mill", {"mill", "192.0.2.7"}, alone=False), co)
        self.assertEqual((p.returncode, p.stdout), (oc.NO_CHECKOUT, ""))
        # alone on its server, or running under another of its names, it is the one meant
        self.assertEqual(self.run_far(oc.agent_script(["list"], "mill", {"mill"}), co).stdout, str(co))
        self.assertEqual(self.run_far(oc.agent_script(["list"], "mill", {"mill", "exampleu"}, alone=False), co).stdout, str(co))

    def test_a_computer_without_an_office_answers_97(self):
        p = self.run_far(oc.agent_script(["list"], "exampleu"), "/nonexistent")
        self.assertEqual(p.returncode, oc.NO_CHECKOUT)
        self.assertIn("no office checkout", p.stderr)

    def test_the_wrapped_line_has_nothing_a_hop_could_requote(self):
        line = oc.wrapped("echo 'שלום' \"$x\" `y`")
        self.assertRegex(line, r'^sh -c "\$\(echo [A-Za-z0-9+/=]+ \| base64 -d\)"$')


if __name__ == "__main__":
    unittest.main(verbosity=2)
