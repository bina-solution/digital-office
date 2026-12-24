#!/usr/bin/env python3
"""test_debian_docker_group — the installer puts the person who runs it in the docker group (DGO-3764).
    python3 scripts/test_debian_docker_group.py
add_user_to_docker_group runs from debian-install.sh (its last line, `main`, left out); id, sudo, usermod, groupadd and
getent are stubs, so nothing on this machine is touched.
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "debian-install.sh"
# id: -u → the uid, -un → the person, -nG <user> → the groups that user is in
STUBS = {
    "id": '#!/bin/bash\ncase "$1" in -u) echo "$MY_UID" ;; -un) echo "$ME" ;;\n'
          '-nG) case " $IN_DOCKER " in *" $2 "*) echo "$2 docker" ;; *) echo "$2 $OTHER" ;; esac ;; esac\n',
    "sudo": '#!/bin/bash\nexec "$@"\n',
    "usermod": '#!/bin/bash\necho "usermod $*" >> "$LOG"\nexit "${USERMOD_RC:-0}"\n',
    "groupadd": '#!/bin/bash\necho "groupadd $*" >> "$LOG"\n',
    "getent": '#!/bin/bash\n[ -z "$NO_GROUP" ]\n',
}


class DockerGroup(unittest.TestCase):
    def run_step(self, **env):
        with tempfile.TemporaryDirectory() as d:
            b, log = Path(d) / "bin", Path(d) / "log"
            b.mkdir()
            log.touch()
            for name, body in STUBS.items():
                (b / name).write_text(body)
                (b / name).chmod(0o755)
            *lines, last = SOURCE.read_text().rstrip("\n").split("\n")
            self.assertEqual(last, "main")                  # anything after it would run the real installer here
            body = "\n".join(lines)
            p = subprocess.run(["/bin/bash", "-c", body + "\nadd_user_to_docker_group\n"], capture_output=True, text=True,
                               timeout=60, env={"PATH": f"{b}:/usr/bin:/bin", "HOME": d, "LOG": str(log), "MY_UID": "1001",
                                                "ME": "office", "IN_DOCKER": "", "OTHER": "", "NO_GROUP": "", **env})
            return p.returncode, p.stdout + p.stderr, log.read_text().splitlines()

    def test_a_shell_someone_else_opened_adds_the_person_in_it(self):
        # the public CI, v0.4.5: `sudo -iu office` from «runner», who was in the group already
        self.assertEqual(self.run_step(SUDO_USER="runner", USER="office", IN_DOCKER="runner")[2], ["usermod -aG docker office"])
        # a new server: root made the person and opened their shell
        self.assertEqual(self.run_step(SUDO_USER="root", USER="office")[2], ["usermod -aG docker office"])

    def test_a_login_of_ones_own(self):
        self.assertEqual(self.run_step(USER="office")[2], ["usermod -aG docker office"])
        self.assertEqual(self.run_step()[2], ["usermod -aG docker office"])                 # no USER at all: cron, a service

    def test_who_is_in_the_group_is_left_alone_and_docker_users_is_not_the_group(self):
        self.assertEqual(self.run_step(IN_DOCKER="office")[2], [])
        self.assertEqual(self.run_step(OTHER="docker-users")[2], ["usermod -aG docker office"])

    def test_root_adds_nobody(self):
        self.assertEqual(self.run_step(MY_UID="0", ME="root", SUDO_USER="office")[2], [])

    def test_no_group_yet_and_a_user_that_cannot_be_added(self):
        self.assertEqual(self.run_step(NO_GROUP="1")[2], ["groupadd docker", "usermod -aG docker office"])
        rc, out, _ = self.run_step(USERMOD_RC="6")
        self.assertEqual(rc, 0)
        self.assertIn("could not add office", out)


if __name__ == "__main__":
    unittest.main()
