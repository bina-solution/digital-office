#!/usr/bin/env python3
"""test_prepare — which GPU the phone draws on (DGO-2871), by running hooks/prepare on throwaway trees.

    python3 apps/android-emulator/test_prepare.py      (G72 runs it; standard library only, needs bash)

The hook writes ANDROID_EMULATOR_GPU_DEVICE into the tree's .env: a render node no other app holds (Ollama's), Intel's
first, never a virtual node without a vendor (WSL's vgem); one the office chose is kept while the machine has it and
Ollama does not; one that is gone is let go. The machine's DRM tree and /dev/dri are the test's
(ANDROID_EMULATOR_DRM_ROOT, ANDROID_EMULATOR_DEV_ROOT): a node is a link to a character device (/dev/null, /dev/zero…),
each a different one, as render nodes are.
"""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))


class Prepare(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="emu-prepare-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.makedirs(os.path.join(self.root, "apps/android-emulator/hooks"))
        shutil.copy(os.path.join(HERE, "hooks", "prepare"), os.path.join(self.root, "apps/android-emulator/hooks"))
        os.makedirs(os.path.join(self.root, "scripts"))
        shutil.copy(os.path.join(REPO, "scripts", "lib.sh"), os.path.join(self.root, "scripts"))
        self.drm, self.dev = os.path.join(self.root, "sys-drm"), os.path.join(self.root, "dev-dri")
        os.makedirs(self.drm)
        os.makedirs(self.dev)

    def node(self, name, vendor, device=True):
        os.makedirs(os.path.join(self.drm, name, "device"))
        if vendor:
            with open(os.path.join(self.drm, name, "device", "vendor"), "w") as f:
                f.write(vendor + "\n")
        if device:      # each a different character device: the hook compares nodes by what they resolve to
            chars = ["/dev/null", "/dev/zero", "/dev/full", "/dev/urandom", "/dev/random"]
            os.symlink(chars[len(os.listdir(self.dev)) % len(chars)], os.path.join(self.dev, name))
        return os.path.join(self.dev, name)

    def run_hook(self, env_text=""):
        with open(os.path.join(self.root, ".env"), "w") as f:
            f.write("DEPLOYMENT_NAME=test\n" + env_text)
        env = dict(os.environ, ANDROID_EMULATOR_DRM_ROOT=self.drm, ANDROID_EMULATOR_DEV_ROOT=self.dev)
        r = subprocess.run(["bash", os.path.join(self.root, "apps/android-emulator/hooks/prepare")], env=env,
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.root, ".env")) as f:
            said = dict(ln.split("=", 1) for ln in f.read().splitlines() if "=" in ln)
        return said.get("ANDROID_EMULATOR_GPU_DEVICE"), r.stdout + r.stderr

    def test_intels_node_first(self):
        self.node("renderD129", "0x1002")
        intel = self.node("renderD128", "0x8086")
        self.assertEqual(self.run_hook()[0], intel)

    def test_never_the_node_ollama_holds(self):
        intel = self.node("renderD128", "0x8086")
        amd = self.node("renderD129", "0x1002")
        self.assertEqual(self.run_hook(f"OLLAMA_GPU_DEVICE={intel}\n")[0], amd)

    def test_no_free_gpu_writes_nothing(self):
        amd = self.node("renderD129", "0x1002")
        self.node("renderD130", "0x8086", device=False)          # listed by the machine, not a device here
        said, out = self.run_hook(f"OLLAMA_GPU_DEVICE={amd}\n")
        self.assertIsNone(said)
        self.assertIn("draws on the CPU", out)

    def test_a_node_the_office_chose_is_kept_while_the_machine_has_it(self):
        self.node("renderD128", "0x8086")
        amd = self.node("renderD129", "0x1002")
        self.assertEqual(self.run_hook(f"ANDROID_EMULATOR_GPU_DEVICE={amd}\n")[0], amd)
        os.remove(amd)                                           # no device here (a container), still in sysfs
        self.assertEqual(self.run_hook(f"ANDROID_EMULATOR_GPU_DEVICE={amd}\n")[0], amd)

    def test_a_virtual_node_is_no_gpu(self):
        self.node("renderD128", "")                              # WSL's vgem: a platform device, no vendor
        said, out = self.run_hook()
        self.assertIsNone(said)
        self.assertIn("draws on the CPU", out)

    def test_a_kept_node_that_is_now_ollamas_is_given_up(self):
        intel = self.node("renderD128", "0x8086")
        amd = self.node("renderD129", "0x1002")                  # the drivers loaded the other way round this boot
        self.assertEqual(self.run_hook(f"ANDROID_EMULATOR_GPU_DEVICE={amd}\nOLLAMA_GPU_DEVICE={amd}\n")[0], intel)
        os.remove(amd)                                           # nothing else free: let go
        self.assertIsNone(self.run_hook(f"ANDROID_EMULATOR_GPU_DEVICE={intel}\nOLLAMA_GPU_DEVICE={intel}\n")[0])

    def test_a_node_that_is_gone_is_let_go(self):
        gone = os.path.join(self.dev, "renderD140")
        self.assertIsNone(self.run_hook(f"ANDROID_EMULATOR_GPU_DEVICE={gone}\n")[0])   # or `up` cannot map it
        intel = self.node("renderD128", "0x8086")
        self.assertEqual(self.run_hook(f"ANDROID_EMULATOR_GPU_DEVICE={gone}\n")[0], intel)


if __name__ == "__main__":
    unittest.main()
