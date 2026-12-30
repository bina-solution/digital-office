/* kit.js — what the world is made of: the materials (laid out here; their grain is a photograph that comes a moment later), the builder that joins
   thousands of parts into a few draws, and the ground and walls a person walks by. */
import * as THREE from "three";

// ── the materials' own colours: sRGB, 0–255. A world has wood and copper in it; the page's own colours are the office's
export const HUE = {
  cedar: [190, 138, 98], cedarDark: [122, 78, 50], pale: [226, 184, 136], birch: [232, 188, 126], copper: [138, 88, 72], patina: [82, 92, 104],
  concrete: [190, 186, 176], floor: [118, 84, 66], steel: [46, 52, 56], duct: [150, 152, 152], panel: [226, 216, 192], stone: [150, 124, 98],
  black: [22, 23, 25], paper: [246, 243, 234], glass: [190, 214, 220], leaf: [88, 122, 62], leafDark: [58, 90, 50], bark: [86, 68, 54],
  grass: [122, 146, 82], paving: [198, 188, 172], road: [88, 90, 94], rock: [126, 112, 98], water: [58, 122, 128], cloud: [255, 252, 246],
  body: [244, 242, 234], olive: [122, 140, 58], lime: [198, 222, 84], sky: [92, 168, 214], violet: [150, 110, 210], lamp: [255, 214, 158]
};
export const col = (name, k = 1) => { const h = HUE[name] || name; return new THREE.Color().setRGB(h[0] / 255 * k, h[1] / 255 * k, h[2] / 255 * k, THREE.SRGBColorSpace); };
export const css = (name, k = 1) => col(name, k).getStyle();

// ── one seeded chance, so the building is the same building every time
export function chance(seed = 7) { let s = seed >>> 0; return () => { s = (s + 0x6D2B79F5) >>> 0; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

function canvas(w, h) { const c = document.createElement("canvas"); c.width = w; c.height = h; return [c, c.getContext("2d", { willReadFrequently: true })]; }     // kept in plain memory: a phone that drops its graphics memory does not lose the pictures
function noise(ctx, w, h, amount, cells, rnd) {           // soft blotches, tiled: small random grids drawn large
  const m = cells + 2, [n, x] = canvas(m, m), d = x.createImageData(m, m), g = [...Array(cells * cells)].map(() => rnd() * 255);
  for (let i = 0; i < m * m; i++) { const u = (i % m + cells - 1) % cells, w = (Math.floor(i / m) + cells - 1) % cells; d.data.set([g[w * cells + u], g[w * cells + u], g[w * cells + u], 255], i * 4); }   // one cell more on every side, taken from the other side: the tile has no seam
  x.putImageData(d, 0, 0);
  ctx.save(); ctx.globalAlpha = amount; ctx.globalCompositeOperation = "overlay"; ctx.imageSmoothingQuality = "high"; ctx.drawImage(n, -w / cells, -h / cells, w * m / cells, h * m / cells); ctx.restore();
}
function tex(c, metres, srgb = true, tall = metres) {
  const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.repeat.set(1 / metres, 1 / tall);
  if (srgb) t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t;
}

function planks(base, { rows, gap, tones, knots, seed, long = 3 }) {   // horizontal boards with a dark line between them
  const S = 1024, r = chance(seed), [c, x] = canvas(S, S), [b, y] = canvas(S, S), H = S / rows;
  x.fillStyle = css("black"); x.fillRect(0, 0, S, S); y.fillStyle = css("black", 0.2); y.fillRect(0, 0, S, S);
  for (let i = 0; i < rows; i++) {
    const start = r() * S; let run = 0;
    while (run < S) {
      let w = S / long * (0.7 + r() * 0.9); if (S - run - w < S / long * 0.4) w = S - run; const X = (start + run) % S; run += w;
      const k = tones[0] + r() * (tones[1] - tones[0]), high = 0.72 + r() * 0.28, grain = [...Array(16)].map(() => [r(), r(), r(), r()]), eyes = [...Array(knots)].map(() => [r(), r(), r(), r(), r()]);
      for (const at of [X, X - S]) {                       // a board that runs off one side comes in on the other
        if (at + w < 0) continue; x.fillStyle = css(base, k); x.fillRect(at, i * H + gap / 2, w - 2, H - gap);
        y.fillStyle = css([255, 255, 255], high); y.fillRect(at, i * H + gap / 2, w - 2, H - gap);
        for (const [a, b, c2, e] of grain) { x.globalAlpha = 0.05 + b * 0.13; x.fillStyle = css(base, c2 < 0.7 ? 0.45 : 1.3); x.fillRect(at, i * H + gap / 2 + a * (H - gap), w - 2, 0.6 + e * 1.6); }
        x.globalAlpha = 0.5; for (const [a, b, c2, e, f] of eyes) if (f < 0.6) { x.fillStyle = css(base, 0.4); x.beginPath(); x.ellipse(at + a * w, i * H + H / 2 + (b - 0.5) * H * 0.5, 0.8 + c2 * 1.6, 1.5 + e * 3, 0, 0, 7); x.fill(); }
        x.globalAlpha = 1;
      }
    }
  }
  noise(x, S, S, 0.1, 9, r);
  return [c, b];
}
function copper(seed) {
  const S = 1024, r = chance(seed), [c, x] = canvas(S, S), [b, y] = canvas(S, S), rows = 8, cols = 7, H = S / rows, W = S / cols;
  x.fillStyle = css("black"); x.fillRect(0, 0, S, S); y.fillStyle = css("black", 0.3); y.fillRect(0, 0, S, S);
  for (let i = 0; i < rows; i++) for (let j = -1; j <= cols; j++) {
    const X = (j + (i % 2) / 2) * W, seedless = chance(((i * 31 + ((j + cols) % cols) * 7) >>> 0) + seed), k = 0.72 + seedless() * 0.75, blue = seedless();
    const g = x.createLinearGradient(X, i * H, X + W, i * H + H);
    g.addColorStop(0, css("copper", k)); g.addColorStop(0.55, css(blue > 0.62 ? "patina" : "copper", k * 1.12)); g.addColorStop(1, css("copper", k * 0.86));
    x.fillStyle = g; x.fillRect(X + 1.5, i * H + 1.5, W - 3, H - 3); y.fillStyle = css([255, 255, 255], 0.7 + seedless() * 0.3); y.fillRect(X + 2, i * H + 2, W - 4, H - 4);
  }
  noise(x, S, S, 0.18, 40, r); return [c, b];
}
function plain(base, seed, { size = 512, soft = 0.4, fine = 0.2, joints = 0 } = {}) {
  const r = chance(seed), [c, x] = canvas(size, size); x.fillStyle = css(base); x.fillRect(0, 0, size, size);
  noise(x, size, size, soft, 7, r); noise(x, size, size, soft * 0.7, 21, r); noise(x, size, size, fine, 160, r);
  if (joints) { x.fillStyle = css(base, 0.5); for (let i = 0; i < joints; i++) { x.fillRect(0, i * size / joints, size, 1.6); x.fillRect(i * size / joints, 0, 1.6, size); } }
  return c;
}
function flags(base, seed, n) {                              // irregular flat stones: the nearest and second-nearest of n points, tiled
  const S = 384, r = chance(seed), [c, x] = canvas(S, S), im = x.createImageData(S, S), pts = [...Array(n)].map(() => [r() * S, r() * S, 0.74 + r() * 0.5, r()]);
  const h = HUE[base];
  for (let v = 0; v < S; v++) for (let u = 0; u < S; u++) {
    let a = 1e9, b = 1e9, who = 0;
    for (let i = 0; i < n; i++) { let dx = Math.abs(u - pts[i][0]), dy = Math.abs(v - pts[i][1]); if (dx > S / 2) dx = S - dx; if (dy > S / 2) dy = S - dy; const d = Math.hypot(dx, dy * 1.25); if (d < a) { b = a; a = d; who = i; } else if (d < b) b = d; }
    const edge = Math.min(1, (b - a) / 5), k = pts[who][2] * (0.42 + 0.58 * edge), o = (v * S + u) * 4, warm = pts[who][3] * 18 - 9;
    im.data[o] = h[0] * k + warm; im.data[o + 1] = h[1] * k + warm * 0.3; im.data[o + 2] = h[2] * k - warm; im.data[o + 3] = 255;
  }
  x.putImageData(im, 0, 0); noise(x, S, S, 0.2, 90, r); return c;
}

const blank = () => { const [c, x] = canvas(1, 1); x.fillStyle = css([255, 255, 255]); x.fillRect(0, 0, 1, 1); return c; };

// ── the photographs (static/photo/, Poly Haven, CC0; tools/bake_photos.py): until one arrives its place holds one point of its
//    average colour, so the first picture is whole without it and nothing is compiled again when it comes
const MEAN = { wood: [190, 138, 98], pale: [226, 184, 136], copper: [150, 96, 74], floor: [122, 88, 70], concrete: [190, 186, 176] };
const GRAIN = Object.fromEntries(Object.entries(MEAN).map(([k, c]) => { const t = new THREE.DataTexture(new Uint8Array([...c, 255]), 1, 1); t.colorSpace = THREE.SRGBColorSpace; t.needsUpdate = true; return [k, { value: t }]; }));
// of: which · tile: the layout's own size in metres · metres: how much of the world one photograph covers · rows, cols: boards or tiles in the layout · rough: how much its stains shine
const SKIN = {
  slats: { of: "wood", tile: [8, 2.4], metres: 1.3, rows: 14 }, soffit: { of: "wood", tile: [6, 1.8], metres: 1.3, rows: 12, much: 0.8 }, bar: { of: "pale", tile: [5, 1.25], metres: 1.1, rows: 7, turn: true },
  birch: { of: "pale", tile: [2.6, 2.6], metres: 1.6, much: 0.8, turn: true }, timber: { of: "pale", tile: [1, 1], metres: 1.2, turn: true }, wood: { of: "pale", tile: [1, 1], metres: 1.2, turn: true }, walnut: { of: "wood", tile: [1, 1], metres: 1.2 },
  copper: { of: "copper", tile: [2.7, 2.7], metres: 1.5, rows: 8, cols: 7, rough: 0.9 }, floor: { of: "floor", tile: [9, 9], metres: 3.4, again: true, rough: 1.1 }, concrete: { of: "concrete", tile: [3, 3], metres: 2.4, again: true }
};
export async function photographs(m, bring) {                // asked for once the world stands; each is put in its place between two pictures
  const open = async (name) => createImageBitmap(new Blob([await bring(`photo/${name}.webp`)], { type: "image/webp" }), { imageOrientation: "flipY", premultiplyAlpha: "none", colorSpaceConversion: "none" });
  const real = (image) => { const t = new THREE.Texture(image); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; t.flipY = false; t.needsUpdate = true; return t; };
  await Promise.all(Object.keys(GRAIN).map(async (k) => { GRAIN[k].value = real(await open(k)); }));
  const t = real(await open("flags")); t.repeat.set(1 / 2.6, 1 / 2.6); m.flags.map.dispose(); m.flags.map = t;
}
export function materials() {
  const std = (o) => new THREE.MeshStandardMaterial(o), two = ([c, b], m, o, tall = m) => std({ map: tex(c, m, true, tall), bumpMap: tex(b, m, false, tall), bumpScale: 2.2, ...o });
  const one = (c, m, o) => std({ map: tex(c, m), ...o });
  const m = {
    slats: two(planks("cedar", { rows: 14, gap: 5, tones: [0.72, 1.16], knots: 1, seed: 3 }), 8, { roughness: 0.78 }, 2.4),
    bar: two(planks("pale", { rows: 7, gap: 20, tones: [0.92, 1.07], knots: 2, seed: 11, long: 2 }), 5, { roughness: 0.6 }, 1.25),
    soffit: two(planks("cedar", { rows: 12, gap: 2, tones: [0.86, 1.2], knots: 1, seed: 21 }), 6, { roughness: 0.62 }, 1.8),
    copper: two(copper(5), 2.7, { metalness: 0.82, roughness: 0.36, bumpScale: 1.2 }),
    concrete: one(plain("concrete", 9, { soft: 0.13, fine: 0.12 }), 3, { roughness: 0.85 }),
    floor: one(plain("floor", 13, { size: 1024, soft: 0.1, fine: 0.03, joints: 2 }), 9, { roughness: 0.3, metalness: 0 }),
    flags: one(flags("stone", 17, 24), 5, { roughness: 0.72 }),
    tread: one(plain("paving", 19, { soft: 0.4, fine: 0.55 }), 1.2, { roughness: 0.6 }),
    paving: one(plain("paving", 23, { soft: 0.3, fine: 0.25, joints: 6 }), 3.6, { roughness: 0.82 }),
    road: one(plain("road", 29, { soft: 0.12, fine: 0.13 }), 5, { roughness: 0.9 }),
    grass: one(plain("grass", 31, { soft: 0.6, fine: 0.6 }), 6, { roughness: 1 }),
    rock: one(plain("rock", 37, { soft: 0.8, fine: 0.4 }), 14, { roughness: 1, flatShading: true }),
    boulder: one(plain("stone", 41, { soft: 0.8, fine: 0.5 }), 2, { roughness: 0.95, flatShading: true }),
    panel: one(plain("panel", 43, { soft: 0.07, fine: 0.1, joints: 2 }), 4.8, { roughness: 0.95, side: THREE.DoubleSide }),
    birch: one(plain("birch", 47, { soft: 0.1, fine: 0.08, joints: 2 }), 2.6, { roughness: 0.5 }),
    timber: one(blank(), 1, { color: col("birch", 0.86), roughness: 0.6 }), wood: one(blank(), 1, { color: col("pale", 0.82), roughness: 0.55 }), walnut: one(blank(), 1, { color: col("cedarDark", 1.15), roughness: 0.5 }),
    steel: std({ color: col("steel"), roughness: 0.5, metalness: 0.55 }), duct: std({ color: col("duct"), roughness: 0.34, metalness: 0.85 }),
    black: std({ color: col("black"), roughness: 0.32, metalness: 0.2 }), stoneTop: std({ color: col("black", 1.3), roughness: 0.16, metalness: 0.1 }),
    seat: std({ color: col("steel", 1.3), roughness: 0.8 }), paper: std({ color: col("paper"), roughness: 0.9 }), white: std({ color: col("panel", 1.05), roughness: 0.7 }),
    bark: std({ color: col("bark"), roughness: 1 }), leaf: std({ color: col("leaf"), roughness: 1, flatShading: true }), leafDark: std({ color: col("leafDark"), roughness: 1, flatShading: true }),
    book1: std({ color: col("olive"), roughness: 0.7 }), book2: std({ color: col("sky", 0.7), roughness: 0.7 }), book3: std({ color: col("copper", 1.5), roughness: 0.7 }), book4: std({ color: col("violet", 0.7), roughness: 0.7 }),
    glow: new THREE.MeshBasicMaterial({ color: col("lamp", 1.7) }), daylight: new THREE.MeshBasicMaterial({ color: col("cloud", 1.05) }),
    glass: new THREE.MeshStandardMaterial({ color: col("glass"), roughness: 0.04, metalness: 0.1, transparent: true, opacity: 0.13, depthWrite: false, side: THREE.DoubleSide }),
    water: std({ color: col("water"), roughness: 0.06, metalness: 0.25 })
  };
  // a tile seen from afar repeats: the same picture, read seven times larger, breaks it
  const FAR = new Set(["grass", "paving", "road", "flags", "concrete", "floor", "rock"]);
  for (const k of new Set([...FAR, ...Object.keys(SKIN)])) {
    const g = SKIN[k], far = FAR.has(k) ? (k === "grass" ? "1.5" : "0.7") : "", key = k + (g ? "-grain" : "");
    m[k].customProgramCacheKey = () => (g ? key : far === "1.5" ? "far-grass" : "far");
    m[k].onBeforeCompile = (s) => {
      let code = "#include <map_fragment>";
      if (far) code += `\ndiffuseColor.rgb *= 1.0 + (texture2D(map, vMapUv * 0.137 + 0.31).g - texture2D(map, vMapUv * 0.041 + 0.7).g) * ${far};`;
      if (g) {                                               // the photograph at its own size in the world; every board and every tile takes another piece of it
        s.uniforms.grain = GRAIN[g.of]; const [w, h] = g.tile, n = (v) => v.toFixed(3), mean = col(MEAN[g.of]);
        code += `
        vec2 metre = vMapUv * vec2(${n(w)}, ${n(h)}), cut = vec2(${g.rows ? `floor(vMapUv.y * ${n(g.rows)})` : "0.0"}, 0.0);
        ${g.cols ? `cut.y = floor(vMapUv.x * ${n(g.cols)} - 0.5 * mod(cut.x + 1.0, 2.0));` : ""}
        vec2 piece = fract(sin(vec2(dot(cut, vec2(12.99, 78.23)), dot(cut, vec2(39.35, 11.14)))) * 4375.85);
        vec2 gUv = (${g.turn ? "metre.yx" : "metre"}) / ${n(g.metres)} + piece;
        vec3 grained = texture2D(grain, gUv, -0.5).rgb / vec3(${n(mean.r)}, ${n(mean.g)}, ${n(mean.b)});
        ${g.again ? `grained = mix(grained, texture2D(grain, gUv.yx * 0.31 + 0.4).rgb / vec3(${n(mean.r)}, ${n(mean.g)}, ${n(mean.b)}), 0.45);` : ""}
        diffuseColor.rgb *= mix(vec3(1.0), grained, ${n(g.much ?? 1)});`;
        s.fragmentShader = s.fragmentShader.replace("#include <roughnessmap_fragment>", `#include <roughnessmap_fragment>\nroughnessFactor = clamp(roughnessFactor * (1.0 + (1.0 - grained.g) * ${n(g.rough ?? 0.5)}), 0.06, 1.0);`).replace("void main() {", "uniform sampler2D grain;\nvoid main() {");
      }
      s.fragmentShader = s.fragmentShader.replace("#include <map_fragment>", code);
    };
  }
  for (const k in m) m[k].name = k;
  return m;
}

// ── the builder: every part goes to its material's heap, a heap is one draw. UVs are metres, so a board is a board anywhere
const V = new THREE.Vector3(), N = new THREE.Vector3(), M = new THREE.Matrix4(), Q = new THREE.Quaternion(), E = new THREE.Euler(), ONE = new THREE.Vector3(1, 1, 1);
export class Heap {
  constructor(mats) { this.mats = mats; this.of = new Map(); }
  put(mat, geo, matrix, metric = true) {
    let g = geo.index ? geo.toNonIndexed() : geo.clone();
    if (matrix) g.applyMatrix4(matrix);
    const n = g.attributes.position.count, h = this.of.get(mat) || this.of.set(mat, { p: [], n: [], u: [] }).get(mat), P = g.attributes.position, K = g.attributes.normal, U = g.attributes.uv;
    for (let i = 0; i < n; i++) {
      V.fromBufferAttribute(P, i); N.fromBufferAttribute(K, i); h.p.push(V.x, V.y, V.z); h.n.push(N.x, N.y, N.z);
      if (!metric && U) h.u.push(U.getX(i), U.getY(i));
      else if (Math.abs(N.y) > 0.7) h.u.push(V.x, V.z);
      else { const along = Math.abs(N.x) > Math.abs(N.z) ? 1 : 0; h.u.push(along ? V.z : V.x, V.y); }
    }
    g.dispose(); return this;
  }
  box(mat, x, y, z, w, h, d, ry = 0, rz = 0, rx = 0) {      // x, z: the middle; y: the bottom
    return this.put(mat, new THREE.BoxGeometry(w, h, d), M.compose(new THREE.Vector3(x, y + h / 2, z), Q.setFromEuler(E.set(rx, ry, rz, "YXZ")), ONE));
  }
  tube(mat, a, b, r, sides = 8, r2 = r) {                   // a round bar from point to point
    const A = new THREE.Vector3(...a), B = new THREE.Vector3(...b), L = A.distanceTo(B);
    return this.put(mat, new THREE.CylinderGeometry(r2, r, L, sides), M.compose(A.clone().lerp(B, 0.5), Q.setFromUnitVectors(V.set(0, 1, 0).clone(), B.clone().sub(A).normalize()), ONE));
  }
  beam(mat, a, b, w, h) {                                   // a square bar from point to point, its top up
    const A = new THREE.Vector3(...a), B = new THREE.Vector3(...b), m = new THREE.Matrix4().lookAt(B, A, new THREE.Vector3(0, 1, 0)); m.setPosition(A.clone().lerp(B, 0.5));
    return this.put(mat, new THREE.BoxGeometry(w, h, A.distanceTo(B)), m);
  }
  flat(mat, pts, y, up = true, holes = []) {                // a floor or a ceiling of any outline: [[x, z], …]
    const s = new THREE.Shape(pts.map((p) => new THREE.Vector2(p[0], -p[1]))); holes.forEach((h) => s.holes.push(new THREE.Path(h.map((p) => new THREE.Vector2(p[0], -p[1])))));
    const g = new THREE.ShapeGeometry(s); g.rotateX(-Math.PI / 2); if (!up) { g.scale(1, -1, 1); const ix = g.index.array; for (let i = 0; i < ix.length; i += 3) [ix[i], ix[i + 1]] = [ix[i + 1], ix[i]]; g.computeVertexNormals(); }
    return this.put(mat, g, new THREE.Matrix4().makeTranslation(0, y, 0));
  }
  sheet(mat, line, y0, y1) {                                // a wall that follows a line of points: [[x, z], …]; the boards run along it
    const h = this.of.get(mat) || this.of.set(mat, { p: [], n: [], u: [] }).get(mat); let run = 0;
    for (let i = 0; i + 1 < line.length; i++) {
      const [a, b] = [line[i], line[i + 1]], L = Math.hypot(b[0] - a[0], b[1] - a[1]), n = [-(b[1] - a[1]) / L, (b[0] - a[0]) / L], q = [[a, y0, run], [b, y0, run + L], [b, y1, run + L], [a, y0, run], [b, y1, run + L], [a, y1, run]];
      q.forEach(([p, y, u]) => { h.p.push(p[0], y, p[1]); h.n.push(n[0], 0, n[1]); h.u.push(u, y); }); run += L;
    }
    return this;
  }
  done({ cast = [], both = [] } = {}) {
    const g = new THREE.Group();
    for (const [mat, h] of this.of) {
      const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(h.p, 3)); geo.setAttribute("normal", new THREE.Float32BufferAttribute(h.n, 3)); geo.setAttribute("uv", new THREE.Float32BufferAttribute(h.u, 2));
      const mesh = new THREE.Mesh(geo, this.mats[mat]); if (both.includes(mat)) mesh.material.side = THREE.DoubleSide;
      mesh.castShadow = !["glass", "glow", "daylight", "water"].includes(mat) && !cast.includes(mat); mesh.receiveShadow = !["glow", "daylight", "glass"].includes(mat); mesh.name = mat;
      if (mat === "glass") mesh.renderOrder = 5;
      mesh.matrixAutoUpdate = false; g.add(mesh);
    }
    this.of.clear(); return g;
  }
}

// ── where a person can stand and what stops him. Walls are lines on the plan with a height; floors answer «how high is it here»
export class Ground {
  constructor() { this.walls = []; this.floors = []; this.n = 0; }                          // n: whoever keeps the walls by their place knows by it that they changed
  drop(list) { const gone = new Set(list); if (gone.size) { this.walls = this.walls.filter((w) => !gone.has(w)); this.n++; } }
  wall(a, b, y0 = -9, y1 = 14, r = 0.15) { this.n++; this.walls.push({ ax: a[0], az: a[1], bx: b[0], bz: b[1], y0, y1, r }); }
  line(pts, ...o) { for (let i = 0; i + 1 < pts.length; i++) this.wall(pts[i], pts[i + 1], ...o); }
  block(x, z, w, d, y0 = 0, y1 = 2, ry = 0) { const c = Math.cos(ry), s = Math.sin(ry), p = [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]].map(([u, v]) => [x + u * c + v * s, z - u * s + v * c]); this.line([...p, p[0]], y0, y1, 0.05); }
  floor(fn) { this.floors.push(fn); }                       // fn(x, z) → a height, or null where it is not
  at(x, z, y) { let best = null; for (const f of this.floors) { const h = f(x, z, y); if (h !== null && h !== undefined && h <= y + 0.55 && (best === null || h > best)) best = h; } return best; }
  move(p, dx, dz, r = 0.32) {                               // one step: refused where there is no floor, pushed off the walls
    let x = p.x + dx, z = p.z + dz;
    for (let again = 0; again < 3; again++) for (const w of this.walls) {
      if (p.y + 1.7 < w.y0 || p.y + 0.4 > w.y1) continue;
      const ex = w.bx - w.ax, ez = w.bz - w.az, t = Math.max(0, Math.min(1, ((x - w.ax) * ex + (z - w.az) * ez) / (ex * ex + ez * ez || 1))), qx = x - (w.ax + ex * t), qz = z - (w.az + ez * t), d = Math.hypot(qx, qz), R = r + w.r;
      if (d < R) { if (d > 1e-5) { x += qx / d * (R - d); z += qz / d * (R - d); } else return p; }
    }
    const y = this.at(x, z, p.y); if (y === null) return p;
    p.x = x; p.z = z; p.ground = y; return p;
  }
}

// ── a sign: words drawn on a board
export function sign(lines, { w = 2, h = 0.5, px = 256, back = "black", ink = "paper", lit = true, dir = "rtl" } = {}) {
  const [c, x] = canvas(Math.round(w * px), Math.round(h * px)); x.fillStyle = css(back); x.fillRect(0, 0, c.width, c.height); x.fillStyle = css(ink); x.textAlign = "center"; x.textBaseline = "middle"; x.direction = dir;
  const n = lines.length; lines.forEach((l, i) => { let s = c.height / n * (i ? 0.44 : 0.6); do { x.font = `600 ${s}px Heebo, Assistant, "Noto Sans Hebrew", system-ui, sans-serif`; s *= 0.94; } while (x.measureText(l).width > c.width * 0.9); x.fillText(l, c.width / 2, c.height * (i + 0.5) / n); });
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  return new THREE.Mesh(new THREE.PlaneGeometry(w, h), lit ? new THREE.MeshBasicMaterial({ map: t }) : new THREE.MeshStandardMaterial({ map: t, roughness: 0.7 }));
}
export { canvas };
