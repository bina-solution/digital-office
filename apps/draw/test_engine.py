"""draw/test_engine.py — which device draws, and the engine's command line (standard library only).

    python3 -m unittest apps/draw/test_engine.py
"""
from __future__ import annotations

import io
import json
import math
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine  # noqa: E402

# `sd-cli --list-devices` inside the draw container on the Dell, 2026-12-23 (DGO-3811), stdout + stderr
DELL = """ggml_vulkan: Found 2 Vulkan devices:
ggml_vulkan: 0 = Intel(R) HD Graphics 5500 (BDW GT2) (Intel open-source Mesa driver) | uma: 1 | rebar: 1 | fp16: 1 | bf16: 0 | fp4: 0 | warp size: 32 | shared memory: 65536 | int dot: 0 | matrix cores: none
ggml_vulkan: 1 = AMD Radeon R7 M265 Series (RADV OLAND) (radv) | uma: 0 | rebar: 0 | fp16: 0 | bf16: 0 | fp4: 0 | warp size: 64 | shared memory: 32768 | int dot: 0 | matrix cores: none
load_backend: loaded Vulkan backend from /opt/sd/libggml-vulkan.so
load_backend: loaded CPU backend from /opt/sd/libggml-cpu-haswell.so
Vulkan0\tIntel(R) HD Graphics 5500 (BDW GT2)
Vulkan1\tAMD Radeon R7 M265 Series (RADV OLAND)
CPU\tIntel(R) Core(TM) i7-5500U CPU @ 2.40GHz
"""

# the same binary on the Dell's host user, who may not open /dev/dri (root:render 660)
NO_GPU = """ggml_vulkan: No devices found.
load_backend: loaded Vulkan backend from /opt/sd/libggml-vulkan.so
load_backend: loaded CPU backend from /opt/sd/libggml-cpu-haswell.so
CPU\tIntel(R) Core(TM) i7-5500U CPU @ 2.40GHz
"""

# a machine with an integrated GPU only: it shares RAM with the CPU and is never picked by itself
IGPU_ONLY = """ggml_vulkan: 0 = Intel(R) HD Graphics 5500 (BDW GT2) (Intel open-source Mesa driver) | uma: 1 | rebar: 1
Vulkan0\tIntel(R) HD Graphics 5500 (BDW GT2)
CPU\tIntel(R) Core(TM) i7-5500U CPU @ 2.40GHz
"""

FILES = {"diffusion-model": "flux3-image-klein-Q4_K.gguf", "llm": "Qwen3VL-4B-Instruct-Q4_K_M.gguf",
         "vae": "ae.safetensors"}


def cmd(**kw):
    args = dict(prompt="a cat", width=512, height=512, steps=4, seed=42, threads=3, backend="cpu",
                out=Path("/data/images/x.png"))
    args.update(kw)
    return engine.command(Path("/opt/sd/sd-cli"), Path("/data/models"), FILES, **args)


class Devices(unittest.TestCase):
    def test_the_dell_lists_two_gpus_and_its_cpu(self):
        d = engine.parse_devices(DELL)
        self.assertEqual([x["name"] for x in d], ["Vulkan0", "Vulkan1", "CPU"])
        self.assertEqual([x["uma"] for x in d], [True, False, None])
        self.assertEqual(d[1]["description"], "AMD Radeon R7 M265 Series (RADV OLAND)")

    def test_the_discrete_gpu_draws_and_the_text_encoder_stays_on_the_cpu(self):
        backend, gpu = engine.choose_backend(engine.parse_devices(DELL))
        self.assertEqual(backend, "te=cpu,diffusion=Vulkan1,vae=Vulkan1")
        self.assertEqual(gpu["name"], "Vulkan1")

    def test_no_gpu_draws_on_the_cpu(self):
        self.assertEqual(engine.choose_backend(engine.parse_devices(NO_GPU)), ("cpu", None))

    def test_an_integrated_gpu_alone_is_not_picked(self):
        self.assertEqual(engine.choose_backend(engine.parse_devices(IGPU_ONLY)), ("cpu", None))

    def test_an_operators_backend_is_kept_as_it_is(self):
        backend, gpu = engine.choose_backend(engine.parse_devices(DELL), "te=cpu,diffusion=vulkan0")
        self.assertEqual(backend, "te=cpu,diffusion=vulkan0")
        self.assertEqual(gpu["name"], "Vulkan0")

    def test_an_operators_bare_device_names_the_gpu(self):
        backend, gpu = engine.choose_backend(engine.parse_devices(DELL), "Vulkan1")
        self.assertEqual((backend, gpu["name"]), ("Vulkan1", "Vulkan1"))

    def test_an_operators_cpu_in_capitals_is_the_cpu(self):
        backend, gpu = engine.choose_backend(engine.parse_devices(DELL), "CPU")
        self.assertIsNone(gpu)
        self.assertNotIn("--params-backend", cmd(backend=backend))

    def test_nothing_listed_is_the_cpu(self):
        self.assertEqual(engine.choose_backend(engine.parse_devices("")), ("cpu", None))


class Command(unittest.TestCase):
    def test_a_side_is_a_multiple_of_16_inside_256_1024(self):
        self.assertEqual([engine.grid(n) for n in (100, 500, 512, 1100)], [256, 496, 512, 1024])

    def test_an_edit_keeps_the_photos_shape(self):
        self.assertEqual(engine.fit(4032, 3024, 512), (512, 384))
        self.assertEqual(engine.fit(1080, 1920, 512), (288, 512))
        self.assertEqual(engine.fit(400, 300, 512), (400, 300))      # never enlarged
        self.assertEqual(engine.fit(2000, 200, 512), (512, 256))     # the model's floor

    def test_generate_on_the_gpu_tiles_the_vae_and_passes_the_backend(self):
        c = cmd(backend="te=cpu,diffusion=Vulkan1,vae=Vulkan1")
        self.assertEqual(c[c.index("--backend") + 1], "te=cpu,diffusion=Vulkan1,vae=Vulkan1")
        self.assertIn("--vae-tiling", c)
        self.assertIn("--mmap", c)
        self.assertEqual(c[c.index("--params-backend") + 1], "disk")
        self.assertEqual(c[c.index("--cfg-scale") + 1], "1.0")
        self.assertNotIn("-r", c)

    def test_on_the_cpu_there_is_no_tiling_and_no_disk_params(self):
        c = cmd()
        self.assertNotIn("--vae-tiling", c)
        self.assertNotIn("--params-backend", c)

    def test_an_edit_passes_every_reference_with_r_in_order(self):
        refs = [Path(f"/tmp/ref-{i:02d}.png") for i in range(3)]
        c = cmd(refs=refs)
        got = [c[i + 1] for i, a in enumerate(c) if a == "-r"]
        self.assertEqual(got, [str(r) for r in refs])

    def test_more_than_ten_references_is_refused(self):
        with self.assertRaises(ValueError):
            cmd(refs=[Path(f"/tmp/{i}.png") for i in range(engine.MAX_REFS + 1)])

    def test_a_vram_budget_is_passed_when_set(self):
        c = cmd(backend="te=cpu,diffusion=Vulkan1,vae=Vulkan1", max_vram="Vulkan1=3.6")
        self.assertEqual(c[c.index("--max-vram") + 1], "Vulkan1=3.6")


class Card(unittest.TestCase):
    """The card's memory as /sys gives it, and when another app holds too much of it to draw."""

    def drm(self, cards: dict) -> Path:
        root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, root)
        for name, mem in cards.items():
            dev = root / name / "device"
            dev.mkdir(parents=True)
            if mem:
                (dev / "mem_info_vram_total").write_text(f"{mem[0]}\n")
                (dev / "mem_info_vram_used").write_text(f"{mem[1]}\n")
        return root

    def test_the_card_with_memory_of_its_own_is_read(self):
        # the Dell: card0 is the AMD (4 GiB, 4,976,640 bytes used at rest), card1 the Intel, which reports none
        root = self.drm({"card0": (4 * engine.GIB, 4976640), "card1": None, "card0-eDP-1": None})
        self.assertEqual(engine.card_memory(root), (4 * engine.GIB, 4976640))

    def test_the_bigger_card_wins_and_a_connector_is_not_a_card(self):
        root = self.drm({"card0": (2 * engine.GIB, 0), "card1": (8 * engine.GIB, 0),
                         "card1-HDMI-A-1": (16 * engine.GIB, 0)})
        self.assertEqual(engine.card_memory(root), (8 * engine.GIB, 0))

    def test_only_the_card_of_the_gpu_that_draws_is_read(self):
        # an AMD APU's integrated GPU reports its share too; an NVIDIA card's driver reports nothing here
        root = self.drm({"card0": (8 * engine.GIB, 3 * engine.GIB), "card1": (4 * engine.GIB, 0)})
        (root / "card0/device/vendor").write_text("0x1002\n")
        (root / "card1/device/vendor").write_text("0x10de\n")
        self.assertEqual(engine.card_memory(root, "0x10de"), (4 * engine.GIB, 0))
        self.assertEqual(engine.card_memory(root, "0x1002"), (8 * engine.GIB, 3 * engine.GIB))
        self.assertIsNone(engine.card_memory(root, "0x8086"))

    def test_the_vendor_from_the_device_list(self):
        self.assertEqual(engine.vendor("AMD Radeon R7 M265 Series (RADV OLAND)"), "0x1002")
        self.assertEqual(engine.vendor("Intel(R) HD Graphics 5500 (BDW GT2)"), "0x8086")
        self.assertEqual(engine.vendor("NVIDIA GeForce RTX 3060"), "0x10de")
        self.assertEqual(engine.vendor("llvmpipe (LLVM 19.1.7, 256 bits)"), "")

    def test_a_card_that_says_nothing_readable_is_skipped(self):
        root = self.drm({"card0": (4 * engine.GIB, 0)})
        (root / "card0/device/mem_info_vram_used").write_text("n/a\n")
        self.assertIsNone(engine.card_memory(root))

    def test_no_card_reports(self):
        self.assertIsNone(engine.card_memory(self.drm({"card0": None})))
        self.assertIsNone(engine.card_memory("/nonexistent/drm"))

    def test_a_card_at_rest_gives_the_budget(self):
        self.assertIsNone(engine.card_held((4 * engine.GIB, 4976640), "3.6"))

    def test_the_boundary(self):
        # free exactly the budget runs; a byte less is held
        want = math.ceil(3.6 * engine.GIB)       # 3.6 GiB is not a whole number of bytes
        self.assertIsNone(engine.card_held((4 * engine.GIB, 4 * engine.GIB - want), "3.6"))
        self.assertIsNotNone(engine.card_held((4 * engine.GIB, 4 * engine.GIB - want + 1), "3.6"))

    def test_a_model_on_the_card_holds_it(self):
        self.assertEqual(engine.card_held((4 * engine.GIB, 2 * engine.GIB), "3.6"), 2.0)
        self.assertEqual(engine.card_held((4 * engine.GIB, 2 * engine.GIB), "Vulkan1=3.6"), 2.0)

    def test_unknown_means_not_held(self):
        self.assertIsNone(engine.card_held(None, "3.6"))
        self.assertIsNone(engine.card_held((4 * engine.GIB, 2 * engine.GIB), ""))
        self.assertIsNone(engine.card_held((4 * engine.GIB, 2 * engine.GIB), "lots"))


class Refusal(unittest.TestCase):
    """What a server that refused said, in one line — and never an exception of its own."""

    class Dead(io.BytesIO):
        def read(self, *a):
            raise TimeoutError("the connection died")

    def of(self, code, body):
        e = urllib.error.HTTPError("http://drive/x", code, "Forbidden", {}, body)
        return engine.refusal(e.code, e.reason, e.read)

    def test_the_servers_own_words(self):
        self.assertEqual(self.of(502, io.BytesIO(b"<h1>Bad\n  gateway</h1>")), "502: <h1>Bad gateway</h1>")
        self.assertEqual(self.of(400, io.BytesIO(b'{"detail": "x"}')), '400: {"detail": "x"}')
        self.assertEqual(self.of(400, io.BytesIO(b'["error"]')), '400: ["error"]')
        self.assertLessEqual(len(self.of(500, io.BytesIO(b"x" * 5000))), 300)

    def test_the_drives_hebrew_is_read_not_its_escapes(self):
        self.assertEqual(self.of(403, io.BytesIO(json.dumps({"error": "אין חיבור"}).encode())), "403: אין חיבור")

    def test_an_empty_or_dead_body_leaves_the_status_and_the_reason(self):
        self.assertEqual(self.of(403, io.BytesIO(b"")), "403: Forbidden")
        self.assertEqual(self.of(403, self.Dead(b"never")), "403: Forbidden")


if __name__ == "__main__":
    unittest.main()
