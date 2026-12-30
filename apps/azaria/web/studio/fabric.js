/* fabric.js — how a cloth looks (the studio of «עזריה בגוף», DGO-4756): its threads, its pile, its shine and its seams.

   A weave is not a picture: the height of every thread is worked out (which one passes over which, by the kind of the weave),
   and from it come the way the light turns on it (a normal map), the dark between the threads and how rough each is. The mesh
   is laid flat in metres (cut.js), so a thread has its size on every garment. The way of the maps follows the «Atelier» example
   of nedo-web-sim (Apache-2.0). The dyes are the palette's tokens, or the wardrobe's own numbers (wardrobe.json): cloth is not a
   part of the screen. */

const hash = (n) => { const s = Math.sin(n * 127.1 + 311.7) * 43758.5453; return s - Math.floor(s); };
// is the upright thread over the other one, at this crossing
const OVER = { plain: (i, j) => ((i + j) & 1) === 0, slub: (i, j) => ((i + j) & 1) === 0, ripstop: (i, j) => ((i + j) & 1) === 0, twill: (i, j) => ((i - j) % 4 + 4) % 4 !== 3, satin: (i, j) => ((i * 2 - j) % 5 + 5) % 5 !== 0 };

function heights(f, size) {
  const n = f.threads, cell = size / n, H = new Float32Array(size * size), W = new Uint8Array(size * size), S = f.weave === "slub" ? 0.5 : 0.18, warp = Array.from({ length: n }, (_, k) => 1 - S * hash(k * 3.1 + n)), weft = Array.from({ length: n }, (_, k) => 1 - S * hash(k * 7.7 + 19 + n)), round = (t) => Math.sqrt(Math.max(0, Math.sin(Math.PI * Math.min(1, Math.max(0, (t - 0.06) / 0.88)))));
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const fx = x / cell, fy = y / cell, i = Math.floor(fx) % n, j = Math.floor(fy) % n, tx = fx - Math.floor(fx), ty = fy - Math.floor(fy), at = y * size + x; let h, up = 1;
    if (f.weave === "knit") {                                // columns of loops: every stitch is two legs that lean to each other
      const leg = tx < 0.5 ? 0 : 1, u = (leg ? tx - 0.5 : tx) * 2, slant = (u - 0.5) + (leg ? 1 : -1) * (ty - 0.5) * 0.55; h = Math.sqrt(Math.max(0, 1 - (slant * 2.1) ** 2)) * (0.72 + 0.28 * Math.sin(ty * Math.PI)) * (0.9 + 0.1 * hash(i * 5 + j * 11)); up = leg;
    } else if (f.weave === "pile") h = 0.55 + 0.45 * hash(i * 13.7 + j * 71.3 + Math.floor(tx * 2) * 3 + Math.floor(ty * 2) * 7);
    else if (f.weave === "grain") {                          // leather: cells of uneven size with a crease between them
      let a = 9, b = 9; for (let dj = -1; dj <= 1; dj++) for (let di = -1; di <= 1; di++) { const ci = (i + di + n) % n, cj = (j + dj + n) % n, d = Math.hypot(di + 0.15 + 0.7 * hash(ci * 17.3 + cj * 5.1) - tx, dj + 0.15 + 0.7 * hash(ci * 3.7 + cj * 29.9) - ty); if (d < a) { b = a; a = d; } else if (d < b) b = d; } h = Math.min(1, 0.25 + (b - a) * 2.4);
    } else {
      up = OVER[f.weave](i, j) ? 1 : 0; const dive = (t) => 0.75 + 0.25 * (0.5 + 0.5 * Math.cos(Math.PI * (t - 0.5))), a = round(tx) * warp[i] * (up ? dive(ty) : 0.35), b = round(ty) * weft[j] * (up ? 0.35 : dive(tx)), rib = f.weave === "ripstop" && (i % 12 < 2 || j % 12 < 2) ? 1.35 : 1; h = Math.max(a, b) * rib; up = a >= b ? 1 : 0;
    }
    H[at] = h; W[at] = up;
  }
  return { H, W };
}
const kept = new Map();
function maps(THREE, f, size = 256) {
  if (kept.has(f.id)) return kept.get(f.id);
  const { H, W } = heights(f, size), N = new Uint8Array(size * size * 4), D = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const at = y * size + x, o = at * 4, dx = (H[y * size + (x + 1) % size] - H[y * size + (x + size - 1) % size]) * 2.4, dy = (H[((y + 1) % size) * size + x] - H[((y + size - 1) % size) * size + x]) * 2.4, l = 1 / Math.hypot(dx, dy, 1);
    N[o] = (-dx * l * 0.5 + 0.5) * 255; N[o + 1] = (-dy * l * 0.5 + 0.5) * 255; N[o + 2] = (l * 0.5 + 0.5) * 255; N[o + 3] = 255; D[o] = (0.45 + 0.55 * Math.min(1, H[at] * 1.6)) * 255; D[o + 1] = Math.max(0, Math.min(1, 1 - 0.75 * H[at])) * 255; D[o + 2] = W[at] * 255; D[o + 3] = 255;
  }
  const tex = (data) => { const t = new THREE.DataTexture(data, size, size, THREE.RGBAFormat); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.NoColorSpace; t.anisotropy = 8; t.generateMipmaps = true; t.minFilter = THREE.LinearMipmapLinearFilter; t.magFilter = THREE.LinearFilter; t.needsUpdate = true; return t; }, out = { normal: tex(N), data: tex(D) }; kept.set(f.id, out); return out;
}

// a dye → linear light. A token is read off the screen as it is now, so a dark ground turns it as it turns the rest
export function dyeOf(THREE, dyes, id) { const d = dyes.find((x) => x.id === id) || dyes[0], c = new THREE.Color(); if (d.token) { const s = getComputedStyle(document.documentElement).getPropertyValue(d.token).trim(); c.set(s); } else c.setRGB(...d.rgb, THREE.SRGBColorSpace); return c; }

export function material(lib, fabric, colour, lining) {
  const { THREE, TSL: T } = lib, u = { weave: T.uniform(1), warp: T.uniform(new THREE.Color()), weft: T.uniform(new THREE.Color()), inside: T.uniform(new THREE.Color()), thread: T.uniform(new THREE.Color()), lo: T.uniform(0.5), hi: T.uniform(0.9), sheen: T.uniform(new THREE.Color()), sheenRough: T.uniform(0.5), deep: T.uniform(new THREE.Vector2(1, 1)), coat: T.uniform(0) };
  const first = maps(THREE, fabric), nrm = T.texture(first.normal), dat = T.texture(first.data), at = T.uv().mul(u.weave), d = dat.sample(at), cut = T.attribute("cut", "vec2").toVarying("vCut"), seam = cut.x, hem = cut.y;
  // a line of stitches beside a seam, two at a hem; the fold along a seam is darker, and a hem is two layers
  const line = (dist, where) => T.float(1).sub(T.smoothstep(T.float(0.0006), T.float(0.0013), T.abs(dist.sub(where)))), dash = T.step(T.fract(T.uv().x.add(T.uv().y).mul(230)), T.float(0.62)), stitch = line(seam, 0.006).max(line(hem, 0.016)).max(line(hem, 0.0205)).mul(dash).mul(0.8), fold = T.smoothstep(T.float(0), T.float(0.004), seam).mul(0.3).add(0.7).mul(T.mix(T.float(0.9), T.float(1), T.smoothstep(T.float(0.021), T.float(0.024), hem)));
  const cloth = T.mix(u.weft, u.warp, d.b).mul(d.r.mul(0.55).add(0.45)).mul(fold), out = T.mix(cloth, u.thread, stitch), back = u.inside.mul(d.r.mul(0.4).add(0.6)), mat = new THREE.MeshPhysicalNodeMaterial({ side: THREE.DoubleSide });
  mat.colorNode = T.select(T.frontFacing, out, back); mat.roughnessNode = T.mix(u.lo, u.hi, d.g); mat.metalnessNode = T.float(0); mat.normalNode = T.normalMap(nrm.sample(at), u.deep); mat.sheenNode = T.select(T.frontFacing, u.sheen, u.sheen.mul(0.3)); mat.sheenRoughnessNode = u.sheenRough; mat.clearcoatNode = u.coat; mat.clearcoatRoughnessNode = T.float(0.35);
  const wear = (f, c, l) => {
    const m = maps(THREE, f); nrm.value = m.normal; dat.value = m.data; u.weave.value = 1 / (f.threads * f.pitch); u.warp.value.copy(c); u.weft.value.copy(f.undyed && l ? l : c).multiplyScalar(f.undyed ? 0.2 : 0.86); u.inside.value.copy(c).multiplyScalar(0.55); const light = c.r * 0.3 + c.g * 0.6 + c.b * 0.1; u.thread.value.copy(c).multiplyScalar(light > 0.35 ? 0.45 : 1).lerp(new THREE.Color(1, 1, 1), light > 0.35 ? 0 : 0.35);
    [u.lo.value, u.hi.value] = f.rough; u.sheen.value.copy(c).lerp(new THREE.Color(1, 1, 1), 0.35).multiplyScalar(f.sheen); u.sheenRough.value = f.sheenRough; u.deep.value.set(f.normal, f.normal); u.coat.value = f.coat || 0;
  };
  wear(fabric, colour, lining); return { mat, wear };
}

// a picture of the cloth for its button: the same threads, seen flat under a slanted light. → a data address
const small = new Map();
export function swatch(f, css, size = 72) {
  const key = `${f.id}|${css}`; if (small.has(key)) return small.get(key);
  const n = Math.min(f.threads, f.weave === "knit" ? 7 : 14), { H, W } = heights({ ...f, threads: n }, size), c = document.createElement("canvas"); c.width = c.height = size; const g = c.getContext("2d"); g.fillStyle = css; g.fillRect(0, 0, size, size); const I = g.getImageData(0, 0, size, size), shine = 0.35 * f.sheen + (1 - f.rough[0]) * 0.5;
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) { const o = (y * size + x) * 4, h = H[y * size + x], s = h - H[((y + size - 1) % size) * size + (x + size - 1) % size], band = Math.exp(-(((x + y) / size - 0.8) ** 2) * 9) * shine, k = 0.62 + 0.42 * h + s * 0.35 + (f.undyed && !W[y * size + x] ? 0.35 : 0); for (let i = 0; i < 3; i++) I.data[o + i] = Math.min(255, I.data[o + i] * k + 255 * band * 0.4); }
  g.putImageData(I, 0, 0); const url = c.toDataURL(); small.set(key, url); return url;
}
