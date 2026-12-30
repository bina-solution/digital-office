"""bake_photos.py <src dir> <out dir> — photographs of materials (Poly Haven, CC0) at the colour each has in the building.

A photograph keeps its own grain and stains; only its average is moved to the material's colour in kit.js (HUE), so the light
that was computed for the building stays true to it. Needs Pillow and numpy; run where there is room, never on the visitor's road."""
import sys
from pathlib import Path
import numpy as np
from PIL import Image

WANT = {                                           # file: (photograph, average sRGB, how strongly it differs from it, quality)
    "wood": ("teak_veneer", (190, 138, 98), 1.0, 72), "pale": ("oak_veneer_01", (226, 184, 136), 0.9, 72),
    "copper": ("rust_coarse_01", (150, 96, 74), 1.0, 72), "floor": ("smooth_concrete_floor", (122, 88, 70), 0.9, 74),
    "flags": ("pavement_02", (160, 138, 116), 0.95, 72), "concrete": ("concrete_floor_02", (190, 186, 176), 0.75, 66)}
src, out = Path(sys.argv[1]), Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
for name, (photo, want, k, q) in WANT.items():
    a = np.asarray(Image.open(src / f"{photo}.jpg").convert("RGB"), dtype=np.float32)
    mean = a.reshape(-1, 3).mean(0); b = (a / mean - 1) * k + 1
    Image.fromarray(np.clip(b * np.array(want, np.float32), 0, 255).astype(np.uint8)).save(out / f"{name}.webp", quality=q, method=6)
    print(name, mean.round(), (out / f"{name}.webp").stat().st_size)
