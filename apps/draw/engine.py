"""draw/engine.py — which device draws, and the engine's command line. No web framework here, so it is
tested with the standard library alone (test_engine.py).

THE DEVICE. The image carries stable-diffusion.cpp's Vulkan build, which also holds the CPU backends, so one
image runs on any machine: `sd-cli --list-devices` names every device the container can open. A discrete GPU
(Vulkan's `uma: 0`) takes the diffusion model and the VAE; the text encoder stays on the CPU, so the GPU's
memory is the diffusion model's. The Dell, measured 2026-12-23 (DGO-3811):

    ggml_vulkan: 0 = Intel(R) HD Graphics 5500 (BDW GT2) (Intel open-source Mesa driver) | uma: 1 | ...
    ggml_vulkan: 1 = AMD Radeon R7 M265 Series (RADV OLAND) (radv) | uma: 0 | ...
    Vulkan0 Intel(R) HD Graphics 5500 (BDW GT2)
    Vulkan1 AMD Radeon R7 M265 Series (RADV OLAND)
    CPU     Intel(R) Core(TM) i7-5500U CPU @ 2.40GHz

so diffusion and VAE go to Vulkan1 (4 GiB of its own) and the text encoder to the CPU. An integrated GPU
(`uma: 1`) shares the machine's RAM and is slower than its CPU here, so it is never picked by itself. With no
GPU the whole run is the CPU's, as it was on examplen. DRAW_BACKEND, when set, is used as it is.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

GPU_LINE = re.compile(r"ggml_vulkan:\s*(\d+)\s*=\s*(.*?)\s*\|\s*uma:\s*(\d)")
DEVICE_LINE = re.compile(r"^(\S+)\t(.+)$")

MAX_REFS = 10        # docs/models/flux3.md: «Edit with up to 10 reference images»


def refusal(code: int, reason: str, read) -> str:
    """A server's refusal in one line: its status and its own words (`read`, the HTTPError's), or the reason when the
    body is empty or does not arrive — a caller for which a failure is never fatal stays so. A JSON body's `error` is
    those words: the drive escapes its Hebrew (\\u05e9…), which nobody can read."""
    try:
        said = read(4096).decode("utf-8", "replace")
    except Exception:                                        # noqa: BLE001 — the status is still said below
        said = ""
    try:
        said = str(json.loads(said)["error"])
    except (ValueError, LookupError, TypeError, RecursionError):   # not JSON, or no `error` in it: the body as it came
        pass
    return f"{code}: {' '.join(said.split()) or reason}"[:300]


def parse_devices(text: str) -> list[dict]:
    """`sd-cli --list-devices` (stdout and stderr together) → [{name, description, kind, uma}]."""
    uma = {int(m.group(1)): m.group(3) == "1" for m in GPU_LINE.finditer(text)}
    out = []
    for line in text.splitlines():
        m = DEVICE_LINE.match(line.strip("\r"))
        if not m or m.group(1).startswith(("ggml_", "load_backend")):
            continue
        name, desc = m.group(1), m.group(2).strip()
        kind, shared = "cpu", None
        g = re.fullmatch(r"(?i)vulkan(\d+)", name)
        if g:
            kind, shared = "gpu", uma.get(int(g.group(1)))
        out.append({"name": name, "description": desc, "kind": kind, "uma": shared})
    return out


def choose_backend(devices: list[dict], override: str = "") -> tuple[str, dict | None]:
    """→ (the --backend value, the GPU that draws or None). An override is the operator's and is kept: a bare
    device (`Vulkan1`) or an assignment list (`te=cpu,diffusion=Vulkan1`); the GPU it names is the one that draws."""
    override = override.strip()
    if override:
        name = re.search(r"diffusion=([^,&\s]+)", override)
        named = name.group(1) if name else ("" if "=" in override else override)
        gpu = next((d for d in devices if d["kind"] == "gpu" and d["name"].lower() == named.lower()), None)
        return override, gpu
    gpu = next((d for d in devices if d["kind"] == "gpu" and d["uma"] is False), None)
    if gpu is None:
        return "cpu", None
    return f"te=cpu,diffusion={gpu['name']},vae={gpu['name']}", gpu


def grid(n: int) -> int:
    """The model wants a side that is a multiple of 16 (docs/models/flux3.md); a caller's 500 becomes 496."""
    return max(256, min(1024, (int(n) // 16) * 16))


def fit(width: int, height: int, side: int) -> tuple[int, int]:
    """An image's own shape with its long side at most `side`, both sides scaled by ONE factor — a 4032×3024
    photo edited at 512 becomes 512×384, never a square. A side under 256 is raised to the model's floor."""
    f = min(1.0, side / max(1, width, height))
    return max(256, round(width * f)), max(256, round(height * f))


GIB = 1 << 30
CARD = re.compile(r"card\d+")
VENDORS = {"0x1002": ("amd", "radeon"), "0x10de": ("nvidia", "geforce"), "0x8086": ("intel",)}


def vendor(description: str) -> str:
    """The PCI vendor id of the GPU `--list-devices` describes ("AMD Radeon R7 M265 …" → 0x1002), or ""."""
    low = description.lower()
    return next((vid for vid, words in VENDORS.items() if any(w in low for w in words)), "")


def card_memory(drm: str | Path = "/sys/class/drm", vid: str = "") -> tuple[int, int] | None:
    """(total, used) bytes of the card with the most memory of its own, as its driver reports them (amdgpu's and
    radeon's mem_info_vram_*), among the cards of vendor `vid` when one is given — the card that draws, not an
    APU's integrated GPU beside it, which reports its share too. None when no such card reports.

    The card is not the app's alone: on the Dell its ollama is given the same one (OLLAMA_GPU_DEVICE=renderD129)
    and holds a model on it for 10 minutes after a question. /sys is the one reading both apps share."""
    best = None
    for card in sorted(Path(drm).glob("card*")):
        if not CARD.fullmatch(card.name):        # card0-eDP-1 is a connector of card0, not a card
            continue
        try:
            if vid and (card / "device" / "vendor").read_text().strip().lower() != vid:
                continue
            total = int((card / "device" / "mem_info_vram_total").read_text())
            used = int((card / "device" / "mem_info_vram_used").read_text())
        except (OSError, ValueError):
            continue
        if best is None or total > best[0]:
            best = (total, used)
    return best


def card_held(memory: tuple[int, int] | None, budget: str) -> float | None:
    """The GiB another app holds when the card cannot give this run its budget (DRAW_MAX_VRAM, `3.6` or
    `Vulkan1=3.6`); None when it can, or when either is unknown. Only that budget was ever run (a smaller one,
    and the RAM it would cost, never was), so a held card is said, not squeezed: the caller answers busy, and
    the holder lets go within minutes."""
    if not memory or not budget.strip():
        return None
    try:
        want = float(budget.strip().rsplit("=", 1)[-1])
    except ValueError:
        return None
    total, used = memory
    if (total - used) / GIB >= want:
        return None
    return round(used / GIB, 1)


def command(sd: Path, models: Path, files: dict, *, prompt: str, width: int, height: int, steps: int,
            seed: int, threads: int, backend: str, out: Path, refs: list[Path] | None = None,
            max_vram: str = "") -> list[str]:
    """One run of the engine. `files` maps a role of models.yaml to its file name. `refs` makes it an edit:
    each is passed with -r, the way docs/models/flux3.md's «Klein: image editing» recipe gives them."""
    refs = list(refs or [])
    if len(refs) > MAX_REFS:
        raise ValueError(f"at most {MAX_REFS} reference images, got {len(refs)}")
    cmd = [
        str(sd), "-M", "img_gen",
        "--diffusion-model", str(models / files["diffusion-model"]),
        "--llm", str(models / files["llm"]),
        "--vae", str(models / files["vae"]),
        "-p", prompt,
        "-W", str(grid(width)), "-H", str(grid(height)),
        "--steps", str(steps),
        # a distilled model: guidance is in the weights, CFG off (cfg 1.0), as its card says
        "--cfg-scale", "1.0",
        "--seed", str(seed),
        "-t", str(threads),
        "--backend", backend,
        "-o", str(out),
    ]
    if backend.strip().lower() != "cpu":
        # what drew the Dell's first image (2026-12-23, run 5): the weights are memory-mapped and kept on the
        # disk (--params-backend disk) until a device takes them, so the diffusion model goes from the file
        # into the GPU and the machine's RAM holds only the text encoder — the container peaked at 4.49 GiB
        # where every placement that read the weights into RAM first was killed at 3.5 and 4.3 GiB. The VAE
        # decodes in tiles, so a 1024 side fits beside the diffusion model in 4 GiB.
        cmd += ["--vae-tiling", "--mmap", "--params-backend", "disk"]
    if max_vram.strip():
        cmd += ["--max-vram", max_vram.strip()]
    for r in refs:
        cmd += ["-r", str(r)]
    return cmd
