#!/usr/bin/env python3
"""An update of azaria carries the services that run azaria's image with it (DGO-4620).

2026-12-28: `dgo update azaria` replaced the harness and left azaria-llm-routes on the previous image, so the new
price book was never written. Runs the REAL `follow_image` of apps/azaria/self-update.sh in bash, with `dc` and
`docker` stubbed.

    python3 apps/azaria/test_self_update_siblings.py
"""
import pathlib
import subprocess
import unittest

SCRIPT = pathlib.Path(__file__).with_name("self-update.sh")
TEXT = SCRIPT.read_text(encoding="utf-8")
STUBS = r"""
set -euo pipefail
APP=azaria; SERVICE=azaria
log() { echo "log $*"; }
dc() { case "$*" in "ps --services") printf '%s\n' $SERVICES ;; "ps -q "*) echo "c-$3" ;; esac; }
dc_logged() { echo "dc $*"; return "${UP_RC:-0}"; }
docker() { eval "echo \"\$$(echo "$4" | tr - _)\""; }
"""


def piece():
    start = TEXT.index("follow_image() {")
    return TEXT[start:TEXT.index("\n}\n", start) + 3]


def follow(services, up_rc=0, **images):
    given = "".join("%s='%s'\n" % pair for pair in images.items())
    script = STUBS + given + "SERVICES='%s'\nUP_RC=%d\n" % (services, up_rc) + piece() + "follow_image c-azaria\necho end\n"
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    return out.returncode, out.stdout


NEW, OLD = "sha256:" + "a" * 64, "sha256:" + "b" * 64
UP = "dc up -d --no-deps --no-build azaria-llm-routes"


class FollowImage(unittest.TestCase):
    def test_a_sibling_on_the_previous_image_is_recreated(self):
        rc, out = follow("azaria azaria-llm-routes", c_azaria=NEW + "|az:latest", c_azaria_llm_routes=OLD + "|az:latest")
        self.assertEqual(rc, 0)
        self.assertIn(UP, out)

    def test_a_sibling_already_on_it_is_left(self):
        _, out = follow("azaria azaria-llm-routes", c_azaria=NEW + "|az:latest", c_azaria_llm_routes=NEW + "|az:latest")
        self.assertNotIn("dc up", out)

    def test_another_image_or_another_app_is_never_touched(self):
        _, out = follow("azaria azaria-group n8n", c_azaria=NEW + "|az:latest", c_azaria_group=OLD + "|group:latest",
                        c_n8n=OLD + "|az:latest")
        self.assertNotIn("dc up", out)

    def test_a_sibling_that_fails_does_not_fail_the_update(self):
        rc, out = follow("azaria-llm-routes", up_rc=1, c_azaria=NEW + "|az:latest", c_azaria_llm_routes=OLD + "|az:latest")
        self.assertEqual(rc, 0)
        self.assertIn("log FAILED: azaria-llm-routes", out)
        self.assertIn("end", out)

    def test_the_update_asks_it_after_healthy_and_never_on_a_restart(self):
        ok = TEXT.index('log "ok: azaria healthy on image')
        call = TEXT.index('[ "${verb}" = restart ] || follow_image')
        self.assertTrue(ok < call < TEXT.index("rolling back to the previous image"))


if __name__ == "__main__":
    unittest.main()
