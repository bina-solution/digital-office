/* land.js — the country under Sky City (DGO-4577): every hill, road and building of it, from the whole land down to one room.

   One tree of tiles. From afar a tile is a picture on its own relief (ground, dem); near, it is drawn here from the outlines
   themselves (town): the ground on a canvas, every building raised to its height, and its shadow. A tile is replaced by its four
   only when all four stand, so there is never a hole. Metres; x east, z south, 0,0 is under Sky City. The country's file and the
   search are country.py's; the choosing of a building, a floor and a room is dwelling.js'. */
import * as THREE from "three";
import { col, css, chance } from "./kit.js";
import { Dwelling } from "./dwelling.js";

const RAD = Math.PI / 180, SKY = [34.7785, 32.0775], TALL = 650;      // TALL: how high the city in the clouds hangs
const merc = (lon, lat) => [(lon + 180) / 360, (1 - Math.log(Math.tan(lat * RAD) + 1 / Math.cos(lat * RAD)) / Math.PI) / 2];
// the ground round one point, flat, in metres of the latitude `at`: 0,0 is that point
export function chart(zero, at = zero[1]) {
  const C = 40075016.686 * Math.cos(at * RAD), [HX, HY] = merc(...zero);
  return { C, HX, HY, xz: (lon, lat) => { const [x, y] = merc(lon, lat); return [(x - HX) * C, (y - HY) * C]; }, lonlat: (x, z) => [(x / C + HX) * 360 - 180, Math.atan(Math.sinh(Math.PI * (1 - 2 * (z / C + HY)))) / RAD],
    side: (z) => C / 2 ** z, corner: (z, x, y) => [(x / 2 ** z - HX) * C, (y / 2 ** z - HY) * C] };
}
const HOME = chart(SKY, 31.5); export const { xz, lonlat } = HOME;
const HAZE = [206, 216, 222], N = 32, V = N + 1, TILE = 8192, mix = (a, b, t) => a + (b - a) * t, soft = (a, b, x) => { const t = Math.max(0, Math.min(1, (x - a) / (b - a))); return t * t * (3 - 2 * t); };
// the ground's colours are the picture's own (tools/bake_country.py, PAINT), in the order of its LAND table
const PAINT = [[36, 88, 116], [52, 112, 140], [92, 118, 74], [124, 150, 92], [168, 172, 116], [190, 182, 168], [226, 208, 166], [178, 172, 164], [176, 160, 130], [150, 148, 146]];
const WIDE = [22, 18, 15, 12, 10, 7, 6, 4.4, 3.6, 2.2], rgb = (c, k = 1) => `rgb(${c.map((v) => Math.round(v * k)).join(" ")})`, LEAN = [0.62, 0.42];      // a metre of height throws this much shadow, east and south

// ── what a file says ──
export function relief(buf) { const a = new Int16Array(buf); for (let j = 0; j < 65; j++) for (let i = 1; i < 65; i++) a[j * 65 + i] += a[j * 65 + i - 1]; return a; }
export function outlines(buf) {                               // → {built, roads, land}: heads, how many points each, and the points
  const [b, bp, r, rp, a, ap] = new Uint32Array(buf, 0, 6), d = new Int16Array(buf, 24); let at = 0; const take = (n) => d.subarray(at, at += n), part = (n, p) => ({ n, head: take(n), many: take(n), pts: take(p * 2) });
  return { built: part(b, bp), roads: part(r, rp), land: part(a, ap) };
}

// ── every building of a tile in one geometry; the largest first, so a far tile draws only the head of it ──
const WALLS = [[232, 224, 208], [222, 212, 194], [238, 234, 226], [214, 202, 182], [226, 216, 204], [206, 198, 188], [240, 230, 208]], TOWER = [[176, 196, 210], [196, 206, 212], [214, 214, 210]];
const within = (ring, x, z) => { let r = false; ring.forEach(([ax, az], i) => { const [bx, bz] = ring[(i + 1) % ring.length]; if ((az > z) !== (bz > z) && x < (bx - ax) * (z - az) / (bz - az) + ax) r = !r; }); return r; };
export function blocks({ n, head, many, pts }, size, high) {
  const P = pts.length / 2, pos = new Float32Array(P * 6), look = new Float32Array(P * 6), hue = new Uint8Array(P * 6), index = [], first = new Uint32Array(n + 1), ground = new Float32Array(n), k = size / TILE; let v = 0, p = 0;
  for (let i = 0; i < n; i++) {
    const m = many[i], h = Math.abs(head[i]) / 10, ring = []; let low = 1e9, sum = 0, area = 0;
    for (let j = 0; j < m; j++) { const x = pts[(p + j) * 2] * k, z = pts[(p + j) * 2 + 1] * k, y = high(x, z); ring.push(new THREE.Vector2(x, z)); low = Math.min(low, y); sum += y; }
    for (let j = 0; j < m; j++) { const a = ring[j], b = ring[(j + 1) % m]; area += a.x * b.y - b.x * a.y; }
    const seed = Math.abs(Math.sin(ring[0].x * 12.98 + ring[0].y * 78.2) * 43758.5) % 1, top = sum / m + h, size2 = Math.abs(area) / 2, tone = h > 45 ? TOWER[Math.floor(seed * 3)] : WALLS[Math.floor(seed * 7)], tiled = h < 9.5 && size2 > 70 && size2 < 420 && seed > 0.42 ? 1 : 0; ground[i] = sum / m;
    for (let j = 0; j < m; j++) for (const up of [0, 1]) { const o = (v + j * 2 + up) * 3; pos[o] = ring[j].x; pos[o + 1] = up ? top : low - 1; pos[o + 2] = ring[j].y; look[o] = sum / m; look[o + 1] = tiled; look[o + 2] = seed; hue[o] = tone[0]; hue[o + 1] = tone[1]; hue[o + 2] = tone[2]; }
    for (let j = 0; j < m; j++) { const a = v + j * 2, b = v + ((j + 1) % m) * 2; if (area > 0) index.push(a, b + 1, b, a, a + 1, b + 1); else index.push(a, b, b + 1, a + 1, a, b + 1); }      // both end at the same corner: the windows are measured from it
    for (const [a, b, c] of THREE.ShapeUtils.triangulateShape(ring, [])) { const A = ring[a], B = ring[b], D = ring[c], up = (B.y - A.y) * (D.x - A.x) - (B.x - A.x) * (D.y - A.y) > 0; index.push(v + a * 2 + 1, v + (up ? b : c) * 2 + 1, v + (up ? c : b) * 2 + 1); }
    v += m * 2; p += m; first[i + 1] = index.length;
  }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("look", new THREE.BufferAttribute(look, 3)); g.setAttribute("color", new THREE.BufferAttribute(hue, 3, true)); g.setIndex(new THREE.BufferAttribute(new Uint32Array(index), 1)); g.computeBoundingSphere();
  return { g, first, ground };
}
function stone() {                                            // plaster by day: storeys and windows are drawn by the wall's own height, no picture
  const m = new THREE.MeshLambertMaterial({ vertexColors: true, flatShading: true });
  m.onBeforeCompile = (s) => {
    s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nattribute vec3 look; varying vec3 vAt; varying vec3 vLook; flat out vec2 vEnd;").replace("#include <begin_vertex>", "#include <begin_vertex>\nvAt = position; vLook = look; vEnd = position.xz;");
    s.fragmentShader = s.fragmentShader.replace("#include <common>", "#include <common>\nvarying vec3 vAt; varying vec3 vLook; flat in vec2 vEnd;").replace("#include <color_fragment>", `#include <color_fragment>
      vec3 out3 = normalize(cross(dFdx(vAt), dFdy(vAt)));
      if (abs(out3.y) < 0.5) {
        float u = distance(vAt.xz, vEnd) / 3.1, f = (vAt.y - vLook.x) / 3.2, far = smoothstep(0.1, 0.42, max(fwidth(u), fwidth(f)));      // along the wall from its own corner (blocks: both its triangles end there)
        float pane = smoothstep(0.26, 0.32, fract(u)) * smoothstep(0.78, 0.72, fract(u)) * smoothstep(0.3, 0.36, fract(f)) * smoothstep(0.86, 0.8, fract(f)), slab = smoothstep(0.1, 0.03, fract(f));
        diffuseColor.rgb = mix(diffuseColor.rgb * (1.0 - 0.1 * slab), diffuseColor.rgb * vec3(0.34, 0.4, 0.46), mix(pane * 0.86, 0.17, far)); diffuseColor.rgb *= mix(0.72, 1.0, smoothstep(0.0, 1.4, f));
      } else { vec2 q = abs(fract(vAt.xz / 5.5 + vLook.z) - 0.5); diffuseColor.rgb = mix(diffuseColor.rgb * 0.94, vec3(0.45, 0.16, 0.085), vLook.y) * (1.0 - 0.16 * step(0.3, vLook.z) * step(q.x, 0.13) * step(q.y, 0.2) * (1.0 - vLook.y)); }`);
  };
  return m;
}

// ── the ground of a near tile, drawn from its outlines ──
function floorOf(town, high, under, seed, wide) {              // wide: the tile's side, in metres
  const W = 1024, k = W / TILE, m = W / wide, c = document.createElement("canvas"); c.width = c.height = W; const x = c.getContext("2d"), r = chance(seed), path = (pts, a, n) => { x.beginPath(); for (let i = 0; i < n; i++) x.lineTo(pts[(a + i) * 2] * k, pts[(a + i) * 2 + 1] * k); };
  if (under) { const s = document.createElement("canvas"); s.width = s.height = 5; s.getContext("2d").drawImage(under.img, under.x, under.y, under.w, under.w, 0, 0, 5, 5); x.imageSmoothingQuality = "high"; x.drawImage(s, 0.5, 0.5, 4, 4, 0, 0, W, W); } else { x.fillStyle = rgb(HAZE, 0.9); x.fillRect(0, 0, W, W); }
  if (town) {
    let at = 0; const { land, roads, built } = town;
    for (let i = 0; i < land.n; i++) { const kind = land.head[i], n = land.many[i]; path(land.pts, at, n); x.fillStyle = rgb(PAINT[kind] || HAZE); x.globalAlpha = kind === 5 ? 0.55 : kind > 6 ? 0.8 : 1; x.fill(); x.globalAlpha = 1;
      if (kind === 2 || kind === 3) { x.save(); x.clip(); let a = 1e9, b = 1e9, d = -1e9, e = -1e9; for (let j = 0; j < n; j++) { const X = land.pts[(at + j) * 2] * k, Y = land.pts[(at + j) * 2 + 1] * k; a = Math.min(a, X); d = Math.max(d, X); b = Math.min(b, Y); e = Math.max(e, Y); } a = Math.max(0, a); b = Math.max(0, b); d = Math.min(W, d); e = Math.min(W, e); const many = Math.min(kind === 2 ? 2600 : 900, (d - a) * (e - b) / (kind === 2 ? 60 : 190)); for (let j = 0; j < many; j++) { x.fillStyle = rgb(kind === 2 ? [70, 96, 56] : [96, 124, 70], 0.85 + r() * 0.35); x.beginPath(); x.arc(a + r() * (d - a), b + r() * (e - b), 1.2 + r() * 1.6, 0, 7); x.fill(); } x.restore(); } at += n; }
    x.lineCap = x.lineJoin = "round"; const lines = (f) => { let a = 0; for (let i = 0; i < roads.n; i++) { const n = roads.many[i], cls = roads.head[i]; if (f(cls)) { path(roads.pts, a, n); x.stroke(); } a += n; } };
    lines((c) => { x.strokeStyle = rgb([204, 196, 182]); x.lineWidth = (WIDE[c] + (c < 7 ? 5 : 0)) * m; return true; }); lines((c) => { x.strokeStyle = rgb(c < 3 ? [104, 105, 110] : [122, 121, 122]); x.lineWidth = Math.max(1, WIDE[c] * m); return c < 8; });
    x.setLineDash([3, 5]); lines((c) => { x.strokeStyle = rgb([236, 234, 226]); x.lineWidth = 0.7; return c < 4; }); x.setLineDash([]);
    // what each building throws on the ground, painted whole and laid over once: two shadows are not darker than one
    const s = document.createElement("canvas"); s.width = s.height = W; const y = s.getContext("2d"); y.fillStyle = rgb([22, 30, 44]); let a = 0; for (let i = 0; i < built.n; i++) { const n = built.many[i], h = Math.min(60, Math.abs(built.head[i]) / 10), dx = h * LEAN[0] * m, dy = h * LEAN[1] * m, X = (j) => built.pts[(a + j % n) * 2] * k, Y = (j) => built.pts[(a + j % n) * 2 + 1] * k; for (let j = 0; j < n; j++) { y.beginPath(); y.moveTo(X(j), Y(j)); y.lineTo(X(j + 1), Y(j + 1)); y.lineTo(X(j + 1) + dx, Y(j + 1) + dy); y.lineTo(X(j) + dx, Y(j) + dy); y.fill(); } y.beginPath(); for (let j = 0; j < n; j++) y.lineTo(X(j) + dx, Y(j) + dy); y.fill(); a += n; }
    x.globalAlpha = 0.34; x.drawImage(s, 0, 0); x.globalAlpha = 1;
  }
  // the lie of the land: the same light the far pictures were baked with
  const l = document.createElement("canvas"); l.width = l.height = N; const q = l.getContext("2d"), d = q.createImageData(N, N), px = wide / N; for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) { const gx = (high(i + 1, j) - high(i, j)) / px, gy = (high(i, j + 1) - high(i, j)) / px, t = 255 * Math.min(1, 0.35 + 0.65 * Math.max(0.52, Math.min(1.32, (0.85 + (gx * 0.62 + gy * 0.55) * 1.5) / 0.85))); d.data.set([t, t, t, 255], (j * N + i) * 4); } q.putImageData(d, 0, 0);
  x.globalCompositeOperation = "multiply"; x.drawImage(l, 0, 0, W, W); return c;
}

const INDEX = (() => { const ix = [], at = (i, j) => j * V + i; for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) ix.push(at(i, j), at(i, j + 1), at(i + 1, j), at(i + 1, j), at(i, j + 1), at(i + 1, j + 1));
  const rim = []; for (let i = 0; i < V; i++) rim.push(at(i, 0)); for (let j = 1; j < V; j++) rim.push(at(N, j)); for (let i = N - 1; i >= 0; i--) rim.push(at(i, N)); for (let j = N - 1; j > 0; j--) rim.push(at(0, j)); rim.forEach((a, k) => { const b = rim[(k + 1) % rim.length], c = V * V + k, d = V * V + (k + 1) % rim.length; ix.push(a, b, c, b, d, c); }); return { ix: new THREE.BufferAttribute(new Uint16Array(ix), 1), rim }; })();
const UV = (x0, y0, w) => { const a = new Float32Array((V * V + INDEX.rim.length) * 2); for (let k = 0; k < V * V + INDEX.rim.length; k++) { const s = k < V * V ? k : INDEX.rim[k - V * V]; a[k * 2] = x0 + (s % V) / N * w; a[k * 2 + 1] = y0 + Math.floor(s / V) / N * w; } return new THREE.BufferAttribute(a, 2); };
const WHOLE = UV(0, 0, 1), QUARTER = [UV(0, 0, 0.5), UV(0.5, 0, 0.5), UV(0, 0.5, 0.5), UV(0.5, 0.5, 0.5)];

export class Land {
  constructor({ gl, root, level, T, N: num, calm, map = HOME }) {
    Object.assign(this, { map, gl, root, level, T, num, calm, on: false, ready: false, nodes: new Map(), dems: new Map(), line: [], built: [], busy: 0, frameNo: 0, at: { x: 0, z: 0 }, dist: 2600, yaw: 0, lean: 0, fly: null, names: [], stone: stone() });
    this.scene = new THREE.Scene(); this.scene.background = col(HAZE); this.scene.fog = new THREE.Fog(col(HAZE), 1, 2); this.cam = new THREE.PerspectiveCamera(42, 1, 1, 1e6); this.ground = new THREE.Group(); this.scene.add(this.ground);
    const sun = new THREE.DirectionalLight(col([255, 244, 226]), 2.5); sun.position.set(-LEAN[0], 1, -LEAN[1]); this.scene.add(sun, new THREE.HemisphereLight(col([206, 222, 240]), col([168, 156, 138]), 1.35));
    this.ray = new THREE.Raycaster(); this.home = new Dwelling(this, T, num);
  }

  // ── the file ──
  async open() { const r = await fetch(this.root + "api/country", { credentials: "same-origin", cache: "no-store" }), a = await r.json(); if (!r.ok || !a.ok) throw new Error(a.detail || r.status); if (!a.here) return false; this.about = a; this.places = a.places.map(([he, en, kind, people, lon, lat]) => { const [x, z] = xz(lon, lat); return { he, en: en || he, kind, people, x, z, weight: people + kind * 6000 }; }).sort((p, q) => q.weight - p.weight); this.top = a.zooms.ground[0]; this.fine = a.zooms.ground[1]; this.ready = true; return true; }
  async bring(layer, z, x, y) { for (let again = 0; ; again++) { try { const r = await fetch(`${this.root}land/${this.about.v}/${layer}/${z}/${x}/${y}`, { credentials: "same-origin" }); if (r.status === 204) return null; if (r.status === 410) { await this.open(); continue; } if (!r.ok) throw new Error(r.status); return layer === "ground" ? await createImageBitmap(await r.blob()) : await r.arrayBuffer(); } catch (e) { if (again > 2) throw e; await new Promise((ok) => setTimeout(ok, 700 * (again + 1))); } } }
  dem(z, x, y) { const k = `${z}/${x}/${y}`; let d = this.dems.get(k); if (!d) { d = { a: null, p: null }; d.p = this.bring("dem", z, x, y).then((b) => { d.a = b ? relief(b) : new Int16Array(65 * 65); return d.a; }); d.p.catch(() => this.dems.delete(k)); this.dems.set(k, d); } return d; }
  high(x, z) {                                                // how high the ground is there, in metres, off the finest relief that has come
    const { C, HX, HY } = this.map, u = x / C + HX, v = z / C + HY; for (let q = this.fine + 1; q >= this.top; q--) { const s = 2 ** q, i = Math.floor(u * s), j = Math.floor(v * s), d = this.dems.get(`${q}/${i}/${j}`); if (d && d.a) { const a = (u * s - i) * 64, b = (v * s - j) * 64, m = Math.min(63, Math.floor(a)), n = Math.min(63, Math.floor(b)), f = a - m, g = b - n, A = d.a; return (mix(mix(A[n * 65 + m], A[n * 65 + m + 1], f), mix(A[n * 65 + 65 + m], A[n * 65 + 66 + m], f), g)) / 10; } } return 0;
  }

  // ── the tiles ──
  node(z, x, y, up) { const k = `${z}/${x}/${y}`; let n = this.nodes.get(k); if (!n) { const [cx, cz] = this.map.corner(z, x, y); n = { k, z, x, y, up, cx, cz, s: this.map.side(z), state: "", used: 0 }; this.nodes.set(k, n); } n.used = this.frameNo; return n; }
  async fill(n) {
    const q = Math.min(n.z, this.fine + 1), sh = n.z - q, d = this.dem(q, n.x >> sh, n.y >> sh).p, own = n.z <= this.fine + (this.abroad ? 1 : 0) ? this.bring("ground", n.z, n.x, n.y) : n.z === 14 ? this.bring("town", 14, n.x, n.y) : null; const [a, b] = await Promise.all([d, own]);
    const H = new Float32Array(V * V), [ox, oy] = sh ? [(n.x & 1) * 32, (n.y & 1) * 32] : [0, 0], by = sh ? 1 : 2; for (let j = 0; j < V; j++) for (let i = 0; i < V; i++) H[j * V + i] = a[(oy + j * by) * 65 + ox + i * by] / 10; Object.assign(n, { H, got: b });
  }
  build(n) {
    const g = new THREE.BufferGeometry(), M = V * V + INDEX.rim.length, pos = new Float32Array(M * 3); let low = 1e9, top = -1e9; for (let k = 0; k < M; k++) { const s = k < V * V ? k : INDEX.rim[k - V * V], h = n.H[s]; pos[k * 3] = (s % V) / N * n.s; pos[k * 3 + 1] = k < V * V ? h : h - n.s * 0.02 - 8; pos[k * 3 + 2] = Math.floor(s / V) / N * n.s; low = Math.min(low, h); top = Math.max(top, h); }
    g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setIndex(INDEX.ix); g.boundingSphere = new THREE.Sphere(new THREE.Vector3(n.s / 2, (low + top) / 2, n.s / 2), Math.hypot(n.s * 0.72, (top - low) / 2 + n.s * 0.03)); let map, uv = WHOLE;
    if (n.z <= this.fine || (n.z === this.fine + 1 && n.got)) { map = new THREE.Texture(n.got || undefined); if (n.got) map.needsUpdate = true; else map = null; }
    else if (n.z === this.fine + 1) { map = n.up.map; n.lent = true; uv = QUARTER[(n.y & 1) * 2 + (n.x & 1)]; }
    else {
      const at = (i, j) => n.H[Math.max(0, Math.min(N, j)) * V + Math.max(0, Math.min(N, i))], high = (x, z) => { const a = Math.max(0, Math.min(N - 1e-6, x / n.s * N)), b = Math.max(0, Math.min(N - 1e-6, z / n.s * N)), i = Math.floor(a), j = Math.floor(b), f = a - i, h = b - j; return mix(mix(at(i, j), at(i + 1, j), f), mix(at(i, j + 1), at(i + 1, j + 1), f), h); };
      const t = n.town = n.got ? n.got.built ? n.got : outlines(n.got) : null, far = n.up.up, img = far && far.map && far.map.image, w = img ? img.width / 4 : 0; map = new THREE.CanvasTexture(floorOf(t, at, img ? { img, x: (n.x & 3) * w, y: (n.y & 3) * w, w } : null, n.x * 31 + n.y, n.s));
      if (t && t.built.n) { const b = blocks(t.built, n.s, high); n.first = b.first; n.foot = b.ground; n.homes = new THREE.Mesh(b.g, this.stone); n.homes.position.set(n.cx, 0, n.cz); n.homes.updateMatrixWorld(); n.homes.userData.n = n; }
    }
    if (map && !n.lent) { map.flipY = false; map.colorSpace = THREE.SRGBColorSpace; map.anisotropy = 8; map.wrapS = map.wrapT = THREE.ClampToEdgeWrapping; }
    g.setAttribute("uv", uv); n.map = map; n.mesh = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ map, color: map ? col([255, 255, 255]) : col(HAZE), toneMapped: false })); n.mesh.position.set(n.cx, 0, n.cz); n.got = null; n.state = "stands";
  }
  // the index and the uv belong to all the tiles: thrown away with one, they would be gone from under the rest
  drop(n) { if (n.mesh) { this.ground.remove(n.mesh); n.mesh.geometry.setIndex(null).deleteAttribute("uv").dispose(); n.mesh.material.dispose(); if (n.map && !n.lent) { n.map.dispose(); if (n.map.image && n.map.image.close) n.map.image.close(); } } if (n.homes) { this.ground.remove(n.homes); n.homes.geometry.dispose(); } n.state = "gone"; this.nodes.delete(n.k); }
  ask(n, far) { n.wanted = this.frameNo; n.far = far; if (n.state) return; n.state = "asked"; this.line.push(n); }
  serve() {
    this.line = this.line.filter((n) => { if (this.frameNo - n.wanted < 12) return true; n.state = ""; return false; }); this.line.sort((a, b) => a.z - b.z || a.far - b.far);
    while (this.busy < 8 && this.line.length) { const n = this.line.shift(); this.busy++; n.state = "comes"; this.fill(n).then(() => { if (n.state === "comes") this.built.push(n); }, () => { n.state = "failed"; setTimeout(() => { if (n.state === "failed") n.state = ""; }, 4000); this.lost = true; this.again = performance.now() + 5000; }).finally(() => { this.busy--; }); }
    for (let k = 0; k < 3 && this.built.length; k++) { const n = this.built.shift(); if (n.state !== "comes") continue; if (n.z > this.fine && (!n.up.mesh || (n.z === 14 && !n.up.up.mesh))) { n.state = ""; continue; } this.build(n); if (n.z === 14) break; }
  }
  pick() {                                                    // which tiles stand now: from the whole land down, by how large each looks
    const seen = new Set(), P = this.cam.position, look = new THREE.Frustum().setFromProjectionMatrix(new THREE.Matrix4().multiplyMatrices(this.cam.projectionMatrix, this.cam.matrixWorldInverse)), box = new THREE.Box3(), pix = this.gl.domElement.height / (2 * Math.tan(this.cam.fov * RAD / 2)), near = [2600, 3400, 5200][this.level], town = this.abroad || !this.level ? near : Math.max(near, 4400);      // `town`: he comes out of the sky at up to 4400 m, and the houses he saw from it still stand
    const go = (n) => {
      const dx = Math.max(n.cx - P.x, 0, P.x - n.cx - n.s), dz = Math.max(n.cz - P.z, 0, P.z - n.cz - n.s), d = Math.hypot(dx, dz, Math.max(20, P.y / this.tall - this.under)); if (!n.mesh) { this.ask(n, d); return false; }
      box.min.set(n.cx, -500 * this.tall, n.cz); box.max.set(n.cx + n.s, 2500 * this.tall, n.cz + n.s); const split = look.intersectsBox(box) && (n.z < this.fine + (this.abroad ? 1 : 0) ? n.s / d * pix > 640 : n.z === this.fine ? d < near * 2.2 : n.z === this.fine + 1 && d < town);
      if (split) { const kids = [0, 1, 2, 3].map((k) => this.node(n.z + 1, n.x * 2 + (k & 1), n.y * 2 + (k >> 1), n)); let all = true; for (const k of kids) if (!k.mesh) { this.ask(k, d); all = false; } if (all) { for (const k of kids) go(k); return true; } }
      seen.add(n); if (n.homes) n.homes.geometry.setDrawRange(0, d < near * 0.45 ? Infinity : n.first[Math.min(n.town.built.n, Math.round(d < near * 0.75 ? 1100 : 420))]); return true;
    };
    const [w, s, e, t] = this.about.box, z = this.top, a = merc(w, t), b = merc(e, s); for (let x = Math.floor(a[0] * 2 ** z); x <= Math.floor(b[0] * 2 ** z); x++) for (let y = Math.floor(a[1] * 2 ** z); y <= Math.floor(b[1] * 2 ** z); y++) go(this.node(z, x, y, null));
    for (const n of this.nodes.values()) for (const o of [n.mesh, n.homes]) if (o) { if (seen.has(n)) { if (!o.parent) this.ground.add(o); } else if (o.parent) this.ground.remove(o); } this.seen = seen;
    if (this.frameNo % 90 === 0) { for (const n of this.nodes.values()) if (!n.mesh && !n.state && this.frameNo - n.used > 240) this.nodes.delete(n.k);          // asked for in passing and never brought: it holds nobody
      const old = [...this.nodes.values()].filter((n) => n.mesh && this.frameNo - n.used > 240 && n.z > this.top && ![0, 1, 2, 3].some((k) => this.nodes.has(`${n.z + 1}/${n.x * 2 + (k & 1)}/${n.y * 2 + (k >> 1)}`))).sort((p, q) => p.used - q.used); const many = [...this.nodes.values()].filter((n) => n.mesh).length; old.slice(0, Math.max(0, many - [60, 90, 160][this.level])).forEach((n) => this.drop(n)); }
  }

  // ── where the eye is ──
  tip() { return Math.max(0.16, Math.min(1.5, mix(0.56, 1.36, soft(Math.log(2500), Math.log(180000), Math.log(this.dist))) + this.lean)); }
  aim() {
    this.tall = mix(1, 2.6, soft(Math.log(15000), Math.log(260000), Math.log(this.dist))); this.ground.scale.y = this.tall; this.home.root.scale.y = this.tall; const t = this.tip(), want = this.high(this.at.x, this.at.z); this.under = this.under === undefined ? want : mix(this.under, want, 0.12); const y = this.under * this.tall, c = this.cam;
    // `raise`: the card is over the lower part of the screen, and the building stands above it
    c.position.set(this.at.x + this.dist * Math.cos(t) * Math.sin(this.yaw), y + this.dist * Math.sin(t), this.at.z + this.dist * Math.cos(t) * Math.cos(this.yaw)); c.position.y = Math.max(c.position.y, this.high(c.position.x, c.position.z) * this.tall + 14); c.near = Math.max(1, this.dist * 0.03); c.far = this.dist * 9 + 30000; c.lookAt(this.at.x, y + this.home.lift(), this.at.z); this.raise = mix(this.raise || 0, this.home.b ? 0.15 : 0, 0.12); c.setViewOffset(this.w, this.h, 0, Math.round(this.h * this.raise), this.w, this.h); c.updateProjectionMatrix(); c.updateMatrixWorld(); this.scene.fog.near = this.dist * 2.4 + 2500; this.scene.fog.far = this.dist * 7 + 16000;
  }
  size(w, h) { this.w = w; this.h = h; this.cam.aspect = w / h; this.cam.fov = w < h ? 46 : 38; this.cam.updateProjectionMatrix(); }
  goTo({ x, z, dist, yaw = this.yaw, lean = 0 }, secs) {
    const from = { x: this.at.x, z: this.at.z, l: Math.log(this.dist), yaw: this.yaw, lean: this.lean }, L = Math.hypot(x - from.x, z - from.z), l = Math.log(dist), rise = Math.max(0, Math.log(Math.max(1, L * 0.9)) - Math.max(from.l, l)), turn = Math.atan2(Math.sin(yaw - from.yaw), Math.cos(yaw - from.yaw));
    return new Promise((done) => { if (this.fly) this.fly.done(); this.fly = { t: 0, for: this.calm ? 0.01 : secs ?? Math.min(5.5, 1.2 + Math.abs(l - from.l) * 0.45 + rise * 0.8), done, step: (k) => { const s = k * k * k * (k * (k * 6 - 15) + 10); this.at.x = mix(from.x, x, s); this.at.z = mix(from.z, z, s); this.dist = Math.exp(mix(from.l, l, s) + rise * 4 * k * (1 - k) * (1 - Math.abs(2 * k - 1) * 0.3)); this.yaw = from.yaw + turn * s; this.lean = mix(from.lean, lean, s); } }; });
  }
  whole(secs) { const [x, z] = xz(35.02, 31.35); return this.goTo({ x, z, dist: this.w < this.h ? 640000 : 760000, yaw: 0 }, secs); }
  held() { if (this.fly) { const f = this.fly; this.fly = null; f.done(); } }      // a finger on the map stops the flight
  over(px, py) { this.ray.setFromCamera(new THREE.Vector2(px / this.w * 2 - 1, 1 - py / this.h * 2), this.cam); const o = this.ray.ray.origin, d = this.ray.ray.direction, y = (this.under || 0) * this.tall; return d.y < -0.02 ? [o.x + d.x * (y - o.y) / d.y, o.z + d.z * (y - o.y) / d.y] : null; }
  pan(ax, ay, bx, by) { const a = this.over(ax, ay), b = this.over(bx, by); if (!a || !b) return; const most = this.dist * 0.6, k = Math.min(1, most / Math.max(1, Math.hypot(a[0] - b[0], a[1] - b[1]))); this.at.x += (a[0] - b[0]) * k; this.at.z += (a[1] - b[1]) * k; this.keep(); }
  // out of the sky onto the map: the ground that was in the middle of his picture stays there, as large as it was and from the same side (the map's lens is narrower, so it stands farther back)
  fromSky({ x, z, turn, tip, far, high, fov }) {
    const k = Math.tan(fov * RAD / 2) / Math.tan(this.cam.fov * RAD / 2), off = high / Math.tan(tip); Object.assign(this.at, { x: x - Math.sin(turn) * off, z: z - Math.cos(turn) * off });
    Object.assign(this, { dist: (far + high / Math.sin(tip)) * k, yaw: turn, lean: 0 }); this.lean = tip - this.tip(); return { x, z, tip, high, k, dist: this.dist, lean: this.lean, at: { ...this.at } };
  }
  toSky(r) { const tip = Math.max(0.2, Math.min(1.5, r.tip + this.lean - r.lean)); return { x: r.x, z: r.z, turn: this.yaw, tip, far: this.dist / r.k - r.high / Math.sin(tip) }; }      // and back up into it, over the place he left
  zoom(by) { this.dist = Math.max(70, Math.min(900000, this.dist * by)); }
  turn(yaw, lean) { this.yaw += yaw; const was = this.tip(); this.lean = Math.max(-1.2, Math.min(1, this.lean + lean)); if (this.tip() === was) this.lean -= lean; }
  keep() { const [w, s, e, n] = this.about.box, a = this.map.xz(w, n), b = this.map.xz(e, s); this.at.x = Math.max(a[0], Math.min(b[0], this.at.x)); this.at.z = Math.max(a[1], Math.min(b[1], this.at.z)); }

  frame(dt) {
    this.frameNo++; if (this.fly) { const f = this.fly; f.t += dt; f.step(Math.min(1, f.t / f.for)); if (f.t >= f.for) { this.fly = null; f.done(); } }
    this.aim(); this.pick(); this.serve(); if (this.fly || this.line.length || this.busy || this.built.length || performance.now() < this.again) this.stir = this.frameNo; this.home.tick(dt); this.gl.render(this.scene, this.cam);
  }

  // ── a tap: the building under it ──
  hit(px, py) {
    this.ray.setFromCamera(new THREE.Vector2(px / this.w * 2 - 1, 1 - py / this.h * 2), this.cam); const homes = [...(this.seen || [])].filter((n) => n.homes).map((n) => n.homes), r = this.ray.intersectObjects(homes, false)[0]; return r ? this.building(r.object.userData.n, r.faceIndex * 3) : null;
  }
  building(n, at) { let a = 0, b = n.first.length - 1; while (a + 1 < b) { const m = (a + b) >> 1; if (n.first[m] <= at) a = m; else b = m; } return this.one(n, a); }
  one(n, i) { const { head, many, pts } = n.town.built; let p = 0; for (let j = 0; j < i; j++) p += many[j]; const k = n.s / TILE, ring = [...Array(many[i])].map((_, j) => [n.cx + pts[(p + j) * 2] * k, n.cz + pts[(p + j) * 2 + 1] * k]); return { ring, y: n.foot[i], h: Math.abs(head[i]) / 10, guess: head[i] < 0, n, i, from: p * 2, to: (p + many[i]) * 2 }; }
  near(x, z, most = 45) {                                     // the building at a point, or the nearest to it: a house number is often a dot on the pavement
    let best = null, by = most; for (const n of this.nodes.values()) if (n.homes && x > n.cx - 60 && x < n.cx + n.s + 60 && z > n.cz - 60 && z < n.cz + n.s + 60) for (let i = 0, p = 0, B = n.town.built, k = n.s / TILE; i < B.n; p += B.many[i++]) {
      const m = B.many[i], X = (j) => n.cx + B.pts[(p + j % m) * 2] * k, Y = (j) => n.cz + B.pts[(p + j % m) * 2 + 1] * k; if (Math.abs(X(0) - x) > 260 || Math.abs(Y(0) - z) > 260) continue; let d = 1e9, inside = false;
      for (let j = 0; j < m; j++) { const ax = X(j), az = Y(j), bx = X(j + 1), bz = Y(j + 1), ex = bx - ax, ez = bz - az, t = Math.max(0, Math.min(1, ((x - ax) * ex + (z - az) * ez) / (ex * ex + ez * ez || 1))); d = Math.min(d, Math.hypot(x - ax - ex * t, z - az - ez * t)); if ((az > z) !== (bz > z) && x < ex * (z - az) / ez + ax) inside = !inside; }
      if (inside) d = 0; if (d < by) { by = d; best = [n, i]; } }
    return best && this.one(...best);
  }
  // from which side a house is seen best: the least of its neighbours between it and the eye, and as small a turn as can be
  side(x, z, wide, tip) {
    const by = []; for (const n of this.nodes.values()) if (n.homes && x > n.cx - 150 && x < n.cx + n.s + 150 && z > n.cz - 150 && z < n.cz + n.s + 150) for (let i = 0, p = 0, B = n.town.built, k = n.s / TILE; i < B.n; p += B.many[i++]) { if (Math.hypot(n.cx + B.pts[p * 2] * k - x, n.cz + B.pts[p * 2 + 1] * k - z) < 150) by.push({ h: Math.abs(B.head[i]) / 10, ring: [...Array(B.many[i])].map((_, j) => [n.cx + B.pts[(p + j) * 2] * k, n.cz + B.pts[(p + j) * 2 + 1] * k]) }); }
    let best = this.yaw, least = 1e9; const rise = Math.tan(tip);
    for (let k = 0; k < 12; k++) { const a = this.yaw + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * Math.PI / 6, s = Math.sin(a), c = Math.cos(a); let over = k * 1.5; for (const w of [-0.6, 0, 0.6]) for (let d = wide; d < wide + 90; d += 5) { const up = (d - wide * 0.5) * rise, px = x + s * d + c * w * wide, pz = z + c * d - s * w * wide; for (const b of by) if (b.h > up && within(b.ring, px, pz)) over += b.h - up; } if (over < least) { least = over; best = a; } }
    return best;
  }
  // the map at a point, down to its buildings: true once it stands. Nobody gives up on it by the clock while tiles are still on their
  // way, or asked for again after a failure (a weak network, a slow phone); false when nothing is coming any more, or the person went on to something else
  async reach(x, z, still = () => true, most = 180000) {
    const { C, HX, HY } = this.map, k = `14/${Math.floor((x / C + HX) * 16384)}/${Math.floor((z / C + HY) * 16384)}`, from = performance.now(); this.stir = this.frameNo;
    while (still() && performance.now() - from < most) { const n = this.nodes.get(k); if (n && n.mesh) return true; if (this.frameNo - this.stir > 12) return false; await new Promise((ok) => setTimeout(ok, 120)); } return false;
  }
  // nothing flies, nothing is asked for, and a few pictures were drawn since: a slow phone asks for the tiles of a place only when it first draws it
  whenStill(most = 9000) { const from = performance.now(); this.stir = this.frameNo; return new Promise((ok) => { const look = () => { if (performance.now() - from > most || this.frameNo - this.stir > 3) ok(); else setTimeout(look, 120); }; setTimeout(look, 200); }); }

  // ── names over the land: the larger first, none on another ──
  label(box) {
    if (!this.names.length) for (let i = 0; i < 16; i++) { const e = document.createElement("span"); box.append(e); this.names.push(e); }
    const v = new THREE.Vector3(), taken = [], most = this.level ? 16 : 10, he = this.T(1, 0); let k = 0; const reach = this.dist * 3 + 4000;
    const put = (x, y, z, text, kind) => { v.set(x, y, z).project(this.cam); if (v.z > 1 || Math.abs(v.x) > 0.94 || v.y > 0.8 || v.y < -0.86) return false; const px = (v.x + 1) / 2 * this.w, py = (1 - v.y) / 2 * this.h, wide = text.length * 4.4 + 12; if (taken.some((t) => Math.abs(t[0] - px) < t[2] + wide && Math.abs(t[1] - py) < 24)) return false; taken.push([px, py, wide]); const e = this.names[k++]; if (e.textContent !== text) e.textContent = text; e.className = kind; e.style.transform = `translate(-50%,-100%) translate(${px.toFixed(1)}px,${py.toFixed(1)}px)`; e.hidden = false; return true; };
    if (this.home.mark) { const m = this.home.mark; put(m.x, m.y * this.tall + Math.max(12, this.dist * 0.05), m.z, this.T("הלשכה שלי", "My DGO"), "mine"); }
    if (this.dist > 900 && !this.abroad) put(0, Math.max(TALL, this.dist * 0.06), 0, this.T("סקיי סיטי", "Sky City"), "sky");
    if (this.dist > 700) for (const p of this.places) { if (k >= most) break; if (this.dist > 60000 && p.kind < 5 && p.people < this.dist / 9) continue; if (this.dist > 14000 && p.people < this.dist / 14 && p.kind < 4) continue; if (Math.hypot(p.x - this.at.x, p.z - this.at.z) > reach) continue; put(p.x, this.high(p.x, p.z) * this.tall, p.z, he ? p.he : p.en, p.kind > 3 ? "town" : ""); }
    for (; k < this.names.length; k++) this.names[k].hidden = true;
  }
}
export { css };
