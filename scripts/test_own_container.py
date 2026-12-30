#!/usr/bin/env python3
"""test_own_container — on a server of two offices, each office's commands reach its own containers (DGO-4735).

    python3 scripts/test_own_container.py

A made-up docker answers `ps` with its filters, so nothing of the machine is asked. The case it was found on:
/root/digital-office (Examplen) and /root/exampler on one server; `./dgo link status` and `./dgo azaria list` in the
second answered for the first.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.dont_write_bytecode = True
from dgo_agent import client  # noqa: E402

DOCKER = r'''#!/usr/bin/env python3
import os, sys
rows = [r.split() for r in os.environ["ROWS"].split(";") if r]          # project service name
a, fmt, quiet = sys.argv[1:], "", False
if a[:1] != ["ps"]: sys.exit(9)
i = 1
while i < len(a):
    if a[i] == "--filter":
        k, v = a[i + 1].split("=", 1); i += 1
        if k == "name": rows = [r for r in rows if r[2].startswith(v.lstrip("^"))]
        elif v.startswith("com.docker.compose.service="): rows = [r for r in rows if r[1] == v.split("=")[1]]
        elif v.startswith("com.docker.compose.project="): rows = [r for r in rows if r[0] == v.split("=")[1]]
        else: sys.exit(8)
    elif a[i] == "--format": fmt = a[i + 1]; i += 1
    elif a[i] in ("-q", "-aq"):
        quiet = True
        if a[i] == "-aq": rows += [r.split() for r in os.environ.get("DOWN", "").split(";") if r]
    i += 1
for p, s, n in rows:
    print(n if quiet else fmt.replace('{{.Label "com.docker.compose.project"}}', p).replace("{{.Names}}", n))
'''
TWO = "digital-office dgo-extend dgo-extend-examplen;exampler dgo-extend dgo-extend-exampler"


class Own(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "bin").mkdir()
        d = self.tmp / "bin" / "docker"
        d.write_text(DOCKER, encoding="utf-8")
        d.chmod(0o755)

    def office(self, folder, env=""):
        root = self.tmp / folder
        root.mkdir(exist_ok=True)
        (root / ".env").write_text(env, encoding="utf-8")
        return root

    def env(self, rows, **more):
        e = {k: v for k, v in os.environ.items() if k not in ("COMPOSE_PROJECT_NAME", "REPO_ROOT")}
        return {**e, "PATH": f"{self.tmp / 'bin'}:{e['PATH']}", "ROWS": rows, **more}

    def sh(self, root, rows, service="dgo-extend", **more):
        r = subprocess.run(["bash", "-c", f'set -euo pipefail; . "{REPO}/scripts/own-container.sh"; own_container {service}'],
                           env=self.env(rows, REPO_ROOT=str(root), **more), capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip(), r.stderr

    def test_each_office_its_own(self):
        self.assertEqual(self.sh(self.office("digital-office"), TWO)[0], "dgo-extend-examplen")
        self.assertEqual(self.sh(self.office("exampler"), TWO)[0], "dgo-extend-exampler")

    def test_the_project_the_env_names(self):
        root = self.office("MyDGO", "COMPOSE_PROJECT_NAME=exampler\n")
        self.assertEqual(self.sh(root, TWO)[0], "dgo-extend-exampler")
        self.assertEqual(self.sh(root, TWO, COMPOSE_PROJECT_NAME="digital-office")[0], "dgo-extend-examplen")

    def test_one_office_under_another_name_is_found_as_before(self):
        self.assertEqual(self.sh(self.office("office"), TWO.split(";")[0])[0], "dgo-extend-examplen")

    def test_two_offices_and_neither_is_this_one(self):
        out, err = self.sh(self.office("elsewhere"), TWO)
        self.assertEqual(out, "", "never a guess between two offices")
        self.assertIn("more than one office", err)

    def test_none_runs(self):
        self.assertEqual(self.sh(self.office("exampler"), TWO, service="computers")[0], "")

    def test_its_own_is_down_and_the_neighbours_runs(self):
        # the second reader of DGO-4735: with Exampler's stopped, one row was left and it was Examplen's — `link down` cut his
        examplen, down = TWO.split(";")
        exr = self.office("exampler")
        self.assertEqual(self.sh(exr, examplen, DOWN=down)[0], "")
        self.assertEqual(self.sh(exr, examplen, DOWN="exampler traefik traefik-exampler")[0], "", "not installed there")
        was = client.REPO
        try:
            client.REPO = exr
            r = subprocess.run(["sh", "-c", client._ps_own("dgo-extend")], env=self.env(examplen, DOWN=down), capture_output=True, text=True)
            self.assertEqual(r.stdout.split(), [], "never the neighbour's token, nor his vault")
        finally:
            client.REPO = was

    def test_the_agents_cli_asks_its_own_office(self):
        was = client.REPO
        os.environ.pop("COMPOSE_PROJECT_NAME", None)
        try:
            for folder, want in (("digital-office", "dgo-extend-examplen"), ("exampler", "dgo-extend-exampler")):
                client.REPO = self.office(folder)
                r = subprocess.run(["sh", "-c", client._ps_own("dgo-extend")], env=self.env(TWO), capture_output=True, text=True)
                self.assertEqual(r.stdout.split(), [want])
        finally:
            client.REPO = was

    def test_a_cached_address_of_the_other_office(self):
        was = client.REPO
        try:
            client.REPO = self.office("exampler", "AZARIA_AGENT_PORT=13081\n")
            self.assertTrue(client._other_offices_url("http://127.0.0.1:3081"))
            self.assertFalse(client._other_offices_url("http://127.0.0.1:13081"))
            self.assertFalse(client._other_offices_url("http://azaria:3081"), "by its name, from a container: its own")
            self.assertFalse(client._other_offices_url(None))
            client.REPO = self.office("digital-office")
            self.assertFalse(client._other_offices_url("http://127.0.0.1:3081"), "no port of its own said: as before")
        finally:
            client.REPO = was


if __name__ == "__main__":
    unittest.main()
