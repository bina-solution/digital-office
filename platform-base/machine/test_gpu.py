"""The graphics card's own memory, as the kernel counts it (msg 9469): what a card says, and nothing where none says."""
import os
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))


def the_function():
    """`_gpu_info` and what it reads with, without the service around it (docker, fastapi)."""
    src = open(os.path.join(HERE, "app.py"), encoding="utf-8").read()
    part = lambda name: src[src.index(f"def {name}("):].split("\n\n\n", 1)[0]  # noqa: E731
    m = types.ModuleType("gpu_part")
    exec("from __future__ import annotations\nimport glob\nfrom pathlib import Path\nfrom typing import Any\n\n\n" + part("_read_text") + "\n\n\n" + part("_gpu_info"), m.__dict__)
    return m._gpu_info


class TheCard(unittest.TestCase):
    def card(self, root, n, **files):
        d = os.path.join(root, f"card{n}", "device")
        os.makedirs(d)
        for name, text in files.items():
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)

    def test_the_largest_card_with_a_memory_of_its_own(self):
        with tempfile.TemporaryDirectory() as d:
            gpu = the_function()
            self.assertIsNone(gpu(d))
            self.card(d, 0, vendor="0x8086\n")                              # built in the processor: no memory of its own
            self.assertIsNone(gpu(d))
            self.card(d, 1, mem_info_vram_total="4294967296\n", mem_info_vram_used="4976640\n")
            self.assertEqual(gpu(d), {"total": 4294967296, "used": 4976640, "percent": 0.1, "busy": None})
            self.card(d, 2, mem_info_vram_total="8589934592\n", mem_info_vram_used="9999999999\n", gpu_busy_percent="37\n")
            self.assertEqual(gpu(d), {"total": 8589934592, "used": 8589934592, "percent": 100.0, "busy": 37.0})
            self.card(d, 3, mem_info_vram_total="unknown\n")
            self.assertEqual(gpu(d)["total"], 8589934592)


if __name__ == "__main__":
    unittest.main()
