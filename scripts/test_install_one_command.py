#!/usr/bin/env python3
"""test_install_one_command — a bare server gets from one command to the setup link (DGO-3804).
    python3 scripts/test_install_one_command.py
install_python (debian-install.sh) and main (packaging/install.sh) run on stubs: nothing on this machine is installed,
nobody is added to a group and no office is started.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
#: python3 reads YAML once the stub apt-get «installed» it, or never (OWN_PYTHON: somebody's own python3 on the PATH)
PYTHON = '#!/bin/bash\n[ -e "$D/yaml" ]\n'
APT = '#!/bin/bash\necho "apt-get $*" >> "$D/log"\n[ -n "$OWN_PYTHON" ] || touch "$D/yaml"\n'
#: the shell is from before the docker group; runuser (root's, through sudo) opens the same person with the groups as they
#: are now — seen on a real Ubuntu 24.04, 2026-12-29
ID = '#!/bin/bash\ncase "$1" in -un) echo office ;; -u) echo 1001 ;; -nG) echo "office${NEW_LOGIN:+ docker}" ;; esac\n'
SUDO = ('#!/bin/bash\necho "sudo $*" >> "$D/log"\n[ -z "$NO_SUDO" ] || exit 1\n[ "$1" = runuser ] && shift 4 && export NEW_LOGIN=1\n'
        'exec "$@"\n')
GETENT = '#!/bin/bash\necho "docker:x:999:office"\n'
UNAME = '#!/bin/bash\necho Linux\n'
DGO = '#!/bin/bash\necho "dgo $* login=${NEW_LOGIN:-old} apps=${DGO_SETUP_APPS:-} who=${DGO_OWNER_EMAIL:-}" >> "$D/log"\n'


class OneCommand(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "bin").mkdir()

    def put(self, **stubs):
        for name, body in stubs.items():
            f = self.d / "bin" / name.replace("_", "-")
            f.write_text(body)
            f.chmod(0o755)

    def bash(self, script, **env):
        p = subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, timeout=60, cwd=self.d,
                           env={"PATH": f"{self.d}/bin:/usr/bin:/bin", "HOME": str(self.d), "D": str(self.d), **env})
        log = self.d / "log"
        return p.returncode, p.stdout + p.stderr, log.read_text() if log.exists() else ""

    def python(self, **env):
        self.put(python3=PYTHON, apt_get=APT, id=ID, sudo=SUDO)
        body = (ROOT / "debian-install.sh").read_text().rstrip("\n").rsplit("\n", 1)
        self.assertEqual(body[1], "main")                   # anything after it would run the real installer here
        return self.bash(body[0] + "\ninstall_python\n", **env)

    def test_a_bare_server_gets_the_yaml_reader_before_the_first_run(self):
        rc, out, log = self.python()
        self.assertEqual(rc, 0, out)
        self.assertIn("apt-get install -y python3 python3-yaml", log)
        (self.d / "log").unlink()
        self.assertEqual(self.python()[2], "", "already there: nothing installed")
        main = (ROOT / "debian-install.sh").read_text().split("\nmain() {")[1]
        self.assertLess(main.index("install_python"), main.index("install_docker"))

    def test_a_python_of_ones_own_that_does_not_see_it_is_said(self):
        rc, out, _ = self.python(OWN_PYTHON="1")
        self.assertEqual(rc, 0)
        self.assertIn("does not read YAML", out)

    def install(self, **env):
        self.put(id=ID, sudo=SUDO, getent=GETENT, uname=UNAME, git="#!/bin/bash\n")
        home = self.d / "digital-office"
        (home / ".git").mkdir(parents=True)
        for name, body in (("dgo", DGO), ("debian-install.sh", "#!/bin/bash\n")):
            (home / name).write_text(body)
            (home / name).chmod(0o755)
        return self.bash((ROOT / "packaging/install.sh").read_text(), **env)

    @unittest.skipUnless(Path("/etc/debian_version").exists(), "install.sh stops where Linux is not Debian")
    def test_one_command_brings_the_office_up_with_the_new_group(self):
        rc, out, log = self.install(DGO_SETUP_APPS="mail,drive", DGO_OWNER_EMAIL="person7@example.com", DGO_AGENT_TOKEN="x")
        self.assertEqual(rc, 0, out)
        self.assertIn("dgo run login=1 apps=mail,drive who=person7@example.com", log)
        self.assertNotIn("log out", out)
        self.assertNotIn("DGO_AGENT_TOKEN", log, "sudo writes its command line to the system's log")

    @unittest.skipUnless(Path("/etc/debian_version").exists(), "install.sh stops where Linux is not Debian")
    def test_where_sudo_opens_no_login_the_command_is_said_as_before(self):
        rc, out, log = self.install(NO_SUDO="1", DGO_SETUP_APPS="mail")
        self.assertEqual(rc, 0, out)
        self.assertIn("log out and back in, then run:", out)
        self.assertIn("DGO_SETUP_APPS=mail ./dgo run", out)
        self.assertNotIn("dgo run login", log)

    @unittest.skipUnless(Path("/etc/debian_version").exists(), "install.sh stops where Linux is not Debian")
    def test_who_was_in_the_group_all_along_runs_as_ever(self):
        _, out, log = self.install(NEW_LOGIN="1")
        self.assertIn("dgo run login=1", log, out)
        self.assertNotIn("sudo", log)


if __name__ == "__main__":
    unittest.main()
