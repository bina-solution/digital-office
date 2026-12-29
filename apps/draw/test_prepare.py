#!/usr/bin/env python3
"""test_prepare — the memory cap a drawing gets (DGO-3520), by running hooks/prepare on throwaway trees.

    python3 apps/draw/test_prepare.py      (G72 runs it; standard library only, needs bash)

The cap of docker-compose.yml, 6g, is a machine's whose card holds the diffusion model. Where the CPU draws, every weight
is in RAM and the drawing is killed at 6g, so the hook writes DRAW_MEMORY=10g; an operator's own value is kept, one this
hook wrote is let go when a card comes, and a machine under 12 GiB keeps the 6g. The machine's DRM tree and its memory are
the test's (DRAW_DRM_ROOT, DRAW_MEMINFO).
"""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
GIB = 1 << 30


class Memory(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="draw-prepare-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "apps/draw/hooks"))
        shutil.copy(os.path.join(HERE, "hooks", "prepare"), os.path.join(self.root, "apps/draw/hooks"))
        shutil.copytree(os.path.join(REPO, "scripts"), os.path.join(self.root, "scripts"),
                        ignore=lambda d, names: [n for n in names if n not in ("lib.sh", "herd_home.py")])
        self.drm = os.path.join(self.root, "sys-drm")
        os.makedirs(self.drm)

    def card(self, vendor, vram=0):
        for name in ("renderD128", "card0"):
            os.makedirs(os.path.join(self.drm, name, "device"))
            with open(os.path.join(self.drm, name, "device", "vendor"), "w") as f:
                f.write(vendor + "\n")
        if vram:
            with open(os.path.join(self.drm, "card0", "device", "mem_info_vram_total"), "w") as f:
                f.write(str(vram) + "\n")

    def prepare(self, env_text="", ram=31):
        path = os.path.join(self.root, ".env")
        with open(path, "w") as f:
            f.write("DEPLOYMENT_NAME=test\n" + env_text)
        with open(os.path.join(self.root, "meminfo"), "w") as f:
            f.write(f"MemTotal:       {ram * 1048576} kB\nMemFree:        1000 kB\n")
        env = dict(os.environ, DRAW_DRM_ROOT=self.drm, DRAW_MEMINFO=os.path.join(self.root, "meminfo"))
        for _ in range(2):                       # the second run finds its own words and changes nothing
            r = subprocess.run(["bash", os.path.join(self.root, "apps/draw/hooks/prepare")], env=env,
                               capture_output=True, text=True, timeout=300)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("memory cap", r.stdout)
        with open(path) as f:
            said = dict(ln.split("=", 1) for ln in f.read().splitlines() if "=" in ln)
        return said.get("DRAW_MEMORY"), said.get("DRAW_MEMORY_AUTO")

    def test_no_gpu_gets_the_cpus_cap(self):
        self.assertEqual(self.prepare(), ("10g", "10g"))

    def test_a_card_with_its_own_memory_keeps_the_apps(self):
        self.card("0x1002", 4 * GIB)
        self.assertEqual(self.prepare(), (None, None))

    def test_a_card_that_shares_the_ram_does_not_draw(self):
        self.card("0x8086")                      # Intel's, `uma: 1`: engine.py never picks it
        self.assertEqual(self.prepare(), ("10g", "10g"))

    def test_an_operators_own_value_is_kept(self):
        self.assertEqual(self.prepare("DRAW_MEMORY=8g\n"), ("8g", None))

    def test_an_operator_who_draws_on_the_cpu_gets_its_cap(self):
        self.card("0x1002", 4 * GIB)
        self.assertEqual(self.prepare("DRAW_BACKEND=cpu\n"), ("10g", "10g"))
        self.assertEqual(self.prepare("DRAW_DRI=/dev/null\n"), ("10g", "10g"))

    def test_the_hooks_own_value_goes_when_a_card_comes(self):
        self.card("0x1002", 4 * GIB)
        self.assertEqual(self.prepare("DRAW_MEMORY=10g\nDRAW_MEMORY_AUTO=10g\n"), (None, None))

    def test_a_small_machine_keeps_the_apps(self):
        self.assertEqual(self.prepare(ram=11), (None, None))


if __name__ == "__main__":
    unittest.main()
