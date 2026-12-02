#!/usr/bin/env python3
"""debian-install.sh puts the person who runs it with sudo in the docker group whether Docker was just installed or
was already there, and names that person, not whoever ran a sudo around them; a run as root adds nobody (DGO-2737).

    python3 scripts/test_debian_install_group.py

fresh-install on v0.3.8 failed on both Ubuntus. On 24.04 the machine came with Docker 28, so the step, which only
the install ran, added nobody. On 26.04 it added `runner`, the ${SUDO_USER} a stranger's shell inherited from the
`sudo -iu` that started it. Either way install.sh did not say «log out and back in», and the first `dgo run` found
no engine it could reach. ensure_docker_group is cut out of the script and run with stubs for id, getent, sudo,
groupadd and usermod, which write what they were asked into a log: no root, no Docker, no real user is touched.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "debian-install.sh")
BASH = shutil.which("bash")

STUBS = {
    # id -u · id -un · id -nG <who>: FAKE_UID, FAKE_USER, FAKE_GROUPS_<who> (space-separated)
    "id": '''#!/bin/sh
case "$1" in
  -u) echo "${FAKE_UID}" ;;
  -un) echo "${FAKE_USER}" ;;
  -nG) eval "echo \\"\\${FAKE_GROUPS_$2:-$2}\\"" ;;
esac
''',
    "getent": '#!/bin/sh\n[ "${FAKE_DOCKER_GROUP:-1}" = 1 ] && echo "docker:x:999:" && exit 0\nexit 2\n',
    "sudo": '#!/bin/sh\necho "sudo $*" >> "${STUB_LOG}"\n"$@"\n',
    "groupadd": '#!/bin/sh\necho "groupadd $*" >> "${STUB_LOG}"\n',
    "usermod": '#!/bin/sh\necho "usermod $*" >> "${STUB_LOG}"\n',
}


def function_text(name):
    src = open(SCRIPT, encoding="utf-8").read()
    m = re.search(r"^%s\(\) \{\n.*?^\}\n" % re.escape(name), src, re.S | re.M)
    if not m:
        raise AssertionError("debian-install.sh has no function %s" % name)
    return m.group(0)


class DockerGroup(unittest.TestCase):
    def run_step(self, uid, user, sudo_user=None, groups=None, docker_group=True):
        with tempfile.TemporaryDirectory() as d:
            for n, body in STUBS.items():
                p = os.path.join(d, n)
                with open(p, "w") as f:
                    f.write(body)
                os.chmod(p, 0o755)
            log = os.path.join(d, "calls")
            with open(log, "w"):
                pass
            env = {"PATH": d + ":/usr/bin:/bin", "STUB_LOG": log, "FAKE_UID": str(uid), "FAKE_USER": user,
                   "FAKE_DOCKER_GROUP": "1" if docker_group else "0", "SUDO": "" if uid == 0 else "sudo"}
            if sudo_user is not None:
                env["SUDO_USER"] = sudo_user
            for who, g in (groups or {}).items():
                env["FAKE_GROUPS_" + who] = g
            prog = 'log() { echo "--- $1 ---"; }\n' + function_text("ensure_docker_group") + "ensure_docker_group\n"
            r = subprocess.run([BASH, "-c", prog], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(log) as f:
                return [l for l in f.read().splitlines() if not l.startswith("sudo ")]

    def test_a_person_running_it_is_added_not_the_one_who_ran_sudo_around_them(self):
        # fresh-install's stranger: `sudo -iu office bash` left SUDO_USER=runner in office's shell
        self.assertEqual(self.run_step(1002, "office", sudo_user="runner"), ["usermod -aG docker office"])

    def test_a_run_as_root_adds_nobody_as_before(self):
        # whatever SUDO_USER says — even one that names no user here (a container's inherited environment)
        self.assertEqual(self.run_step(0, "root"), [])
        self.assertEqual(self.run_step(0, "root", sudo_user="alice"), [])
        self.assertEqual(self.run_step(0, "root", sudo_user="nobody-here"), [])

    def test_someone_already_in_the_group_is_left_as_is(self):
        self.assertEqual(self.run_step(1002, "office", groups={"office": "office docker"}), [])

    def test_a_machine_with_no_docker_group_gets_one_first(self):
        self.assertEqual(self.run_step(1002, "office", docker_group=False),
                         ["groupadd docker", "usermod -aG docker office"])

    def test_it_runs_whether_docker_was_installed_or_already_there(self):
        main = function_text("main")
        self.assertRegex(main, r"install_docker\n\s*ensure_docker_group\n",
                         "main runs ensure_docker_group right after install_docker, on every path through it")
        self.assertNotIn("usermod", function_text("install_docker"),
                         "install_docker adds no one: an early return (Docker already there) skipped it")


if __name__ == "__main__":
    unittest.main()
