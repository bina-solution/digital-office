"""bake_light.py <work dir> [draft] — the building's light, computed once and put in static/baked/ (DGO-4581).

The page itself is opened with nobody in it, its triangles are read out of it, bake_light.c follows the light through them, and
two small files come out: `light.bin`, the light that reaches every point of the air (three grids: the great hall, the round
one and the apps'), and `floor.webp`, all that falls on the great hall's floor, so a desk has a shadow under it. Run it again after a change
of hall.js, city.js' sky or the lamps; tests/test_light.py says when it was not. Needs Chrome, Playwright, Pillow, numpy, gcc;
run it on the old Dell, never on the HP.
"""
import base64
import hashlib
import http.server
import json
import struct
import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter
from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))
from shelf import Shelf  # noqa: E402

LAMP, DAY = 60.0, 2.4                                            # how much light a lamp and a skylight give: what they look like is kit.js'
GRIDS = [((-31.0, -0.4, -20.4), (61.6, 12.4, 25.2), (56, 11, 28)), ((-103.0, -9.0, -56.0), (-26.0, 11.8, 22.0), (34, 10, 34)),
         ((25.0, -0.4, -44.6), (61.4, 8.0, -20.4), (24, 7, 17))]
FLOOR = ((-31.0, -20.4), (61.6, 25.2), (1160, 570))               # x, z: its two corners, and its points
READ = """() => { const THREE = SKY.THREE, tris = [], mats = [], names = [], row = new Map(), seen = {}, c = document.createElement("canvas"); c.width = c.height = 32; const x = c.getContext("2d", { willReadFrequently: true });
  const lin = (v) => (v /= 255, v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
  const mean = (m) => { let r = [1, 1, 1]; if (m.map && m.map.image) { x.clearRect(0, 0, 32, 32); x.drawImage(m.map.image, 0, 0, 32, 32); const d = x.getImageData(0, 0, 32, 32).data; r = [0, 0, 0]; for (let i = 0; i < d.length; i += 4) for (let k = 0; k < 3; k++) r[k] += lin(d[i + k]) / 1024; } return [m.color.r * r[0], m.color.g * r[1], m.color.b * r[2]]; };
  const at = (m) => { if (!row.has(m)) { const a = mean(m), basic = m.isMeshBasicMaterial, lamp = m.name === "glow"; const light = !basic ? [0, 0, 0] : a.map((v) => v * (lamp ? LAMP / 1.7 : m.name === "daylight" ? DAY : 1)); names.push(m.name); mats.push([...(basic ? [0, 0, 0] : a.map((v) => Math.min(0.92, v * (1 - 0.6 * (m.metalness || 0))))), ...light, lamp ? 1 : 0]); row.set(m, mats.length - 1); } return row.get(m); };
  const v = new THREE.Vector3(); SKY.scene.updateMatrixWorld(true);
  SKY.scene.traverse((o) => { if (!o.isMesh) return; const m = Array.isArray(o.material) ? o.material[0] : o.material, why = o.isInstancedMesh ? "instanced" : !(m.isMeshStandardMaterial || m.isMeshBasicMaterial || m.isMeshLambertMaterial) ? "shader" : m.transparent || m.name === "glass" ? "clear" : ""; const p = o.geometry.attributes.position, ix = o.geometry.index, n = ix ? ix.count : p.count, key = (o.name || m.name || "?") + (why ? " -" + why : ""); seen[key] = (seen[key] || 0) + n / 3; if (why) return;
    const k = at(m), q = new Float32Array(n * 3); for (let i = 0; i < n; i++) { v.fromBufferAttribute(p, ix ? ix.getX(i) : i).applyMatrix4(o.matrixWorld); q[i * 3] = v.x; q[i * 3 + 1] = v.y; q[i * 3 + 2] = v.z; }
    for (let i = 0; i < q.length; i += 9) { if (q[i] < -190 || q[i] > 190 || q[i + 1] < -70) continue; tris.push(...q.subarray(i, i + 9), k); } });
  const b = new Uint8Array(new Float32Array(tris).buffer); let s = ""; for (let i = 0; i < b.length; i += 32768) s += String.fromCharCode(...b.subarray(i, i + 32768)); return { geo: btoa(s), mats, names, seen }; }"""


def geometry(work: Path) -> int:
    shelf = Shelf(APP / "static")

    class Hand(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            p = self.path.split("?")[0]
            status, headers, body = shelf.page() if p == "/" else shelf.file(p[8:]) if p.startswith("/static/") else (404, {}, b"")
            self.send_response(status)
            for h in headers.items():
                self.send_header(*h)
            self.end_headers()
            self.wfile.write(body)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hand)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", args=["--ignore-gpu-blocklist", "--disable-gpu-watchdog", "--use-angle=gl-egl"])
        page = b.new_page(viewport={"width": 64, "height": 64}, reduced_motion="reduce")
        page.set_default_timeout(240000)
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/?q=0")
        page.wait_for_function("() => window.SKY && SKY.ready")
        got = page.evaluate(READ.replace("LAMP /", f"{LAMP} /").replace("? DAY :", f"? {DAY} :"))
        b.close()
    (work / "geo.bin").write_bytes(base64.b64decode(got["geo"]))
    (work / "mats.txt").write_text("\n".join(" ".join(str(v) for v in m) for m in got["mats"]) + "\n")
    print(json.dumps(got["seen"], ensure_ascii=False), flush=True)
    return got["names"].index("floor")


def filled(a: np.ndarray, bad: np.ndarray) -> np.ndarray:
    """A probe that stands inside a wall sees nothing true: it takes the mean of its good neighbours."""
    a, good = a.copy(), ~bad
    for _ in range(12):
        if good.all():
            break
        s, n = np.zeros_like(a), np.zeros(good.shape)
        for ax in range(3):
            for d in (1, -1):
                g, v = np.roll(good, d, ax), np.roll(a, d, ax)
                edge = [slice(None)] * 3
                edge[ax] = 0 if d == 1 else -1
                g[tuple(edge)] = False
                s += v * g[..., None]
                n += g
        new = ~good & (n > 0)
        a[new] = s[new] / n[new][:, None]
        good |= new
    return a


def main() -> None:
    work, draft = Path(sys.argv[1]), "draft" in sys.argv[2:]
    work.mkdir(parents=True, exist_ok=True)
    row = geometry(work)
    tool = [str(work / "bake_light"), str(work / "geo.bin"), str(work / "mats.txt")]
    subprocess.run(["gcc", "-O3", "-march=native", "-ffast-math", "-fopenmp", str(APP / "tools/bake_light.c"), "-o", tool[0], "-lm"], check=True)
    grids, body = [], b""
    for i, (a, b, n) in enumerate(GRIDS):
        out = work / f"probes{i}.bin"
        subprocess.run([*tool, "probes", *map(str, (*a, *b, *n)), "256" if draft else "2048", str(out)], check=True)
        q = np.fromfile(out, np.float32).reshape(n[2], n[1], n[0], 13)
        q = filled(q[..., :12], q[..., 12] > 0.2)
        c0 = np.maximum(q[..., :3], 0)
        top = float(np.percentile(c0, 99.9))
        flat = np.clip(np.sqrt(np.minimum(c0 / top, 1)) * 255, 0, 255).round().astype(np.uint8)
        lean = np.clip(q[..., 3:] / np.maximum(np.tile(c0, 3), 1e-4) / 1.75 * 127 + 128, 1, 255).round().astype(np.uint8)
        grids.append({"min": a, "max": b, "n": n, "top": round(top, 5)})
        body += np.concatenate([flat, lean], -1).transpose(3, 0, 1, 2).tobytes()          # a plane a number, so it packs well
        print("grid", i, "mean", c0.mean((0, 1, 2)).round(3), "top", round(top, 3))
    (x0, z0), (x1, z1), (w, h) = FLOOR
    out = work / "floor.bin"
    subprocess.run([*tool, "floor", *map(str, (x0, z0, x1, z1, w, h, 0)), "16" if draft else "128", str(out), str(row)], check=True)
    e = np.fromfile(out, np.float32).reshape(h, w, 3)
    e = filled(e[:, None], e[:, None, :, 0] < 0)[:, 0]
    e = np.maximum(e, 0)
    top = float(np.percentile(e, 99.7))
    pic = Image.fromarray((np.sqrt(np.clip(e / top, 0, 1)) * 255).round().astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.6 if draft else 0.7))
    pic.save(APP / "static/baked/floor.webp", quality=86, method=6)
    head = json.dumps({"grids": grids, "floor": {"min": [x0, z0], "max": [x1, z1], "top": round(top, 5)}, "of": of()}).encode()
    head += b" " * (-len(head) % 4)
    (APP / "static/baked/light.bin").write_bytes(struct.pack("<I", len(head)) + head + body)
    print("floor mean", e.mean((0, 1)).round(3), "top", round(top, 3), {n: (APP / "static/baked" / n).stat().st_size for n in ("light.bin", "floor.webp")})


def of() -> str:
    """What the light was computed for: the building's own file."""
    return hashlib.sha256((APP / "static/world/hall.js").read_bytes()).hexdigest()[:16]


if __name__ == "__main__":
    main()
