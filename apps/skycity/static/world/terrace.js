/* terrace.js — whoever is on our sites and apps right now sits outside (DGO-4672, msg 9039): first at the café's tables, then on
   benches round the pond. A bench stands there only while somebody sits on it. In his hands is what his browser says he looks with,
   a telephone, a tablet or a small computer; a program or a browser with no screen has a machine's box on his knees, and whoever does
   not say has the newspaper. Beside him stands the sign of the site, the app or the door he is at, and a table is one place's (msg 9509).

   They may be hundreds. Whoever is far is one of a few instanced draws, whatever their number, with nothing of his own to compute;
   the nearest few are given to the crew of the hall, who moves them one by one. The picture on the signs and the screens is one for
   all: a square of it for each site. */
import * as THREE from "three";
import { Heap, Ground, canvas, css, col } from "./kit.js";
import { POSES, figure, way, spot } from "./azaria.js";
import { route } from "./self.js";
import { glyph } from "./icons.js";

// the terrace's own outline and its pond (hall.js, whose light is computed once for what is in it: nothing is added there)
export const DECK = [[19.4, 34], [46, 36], [60, 26], [62, 4], [52, -4.6], [25.6, -5.4]], POND = [50, 17, 7.4, 10.4];
const PITCH = 0.88, ROW = 5, RINGS = [3.6, 5.4, 7.2, 9, 10.8, 12.6, 14.4], ROCKS = [[38.6, 18, 2.5], [39.4, 10, 2.3]], WIDE = [30, 63, -6.5, 36.2], EDGE = [[36.4, 27.5], [41.6, 3]], WAY = ["k1 k2", "k2 k5", "k2 k3", "k3 t2", "t2 k4"].map((e) => e.split(" ").map(spot));
export const POSE = { phone: "phone", tablet: "phone", computer: "lap", server: "lap", "": "read" };
const NEAR = 13, HANDS = [6, 10, 12], LEAVE = 8;             // how near a figure of its own is drawn, how many at most on each class of machine, and how many walk at once

const line = (x, z, a, b) => { const ex = b[0] - a[0], ez = b[1] - a[1], t = Math.max(0, Math.min(1, ((x - a[0]) * ex + (z - a[1]) * ez) / (ex * ex + ez * ez || 1))); return Math.hypot(x - a[0] - ex * t, z - a[1] - ez * t); };
// the benches: rings round the pond, everybody with his face to the water, in fives with a way between them. Only where the floor is free
export function rows(ground) {
  const [px, pz, rx, rz] = POND, out = [], clear = (x, z, r) => ground.walls.every((w) => w.y0 > 1.8 || w.y1 < 0.05 || line(x, z, [w.ax, w.az], [w.bx, w.bz]) > r + w.r);
  const canopy = (x, z) => { const [a, b] = EDGE, t = (a[1] - z) / (a[1] - b[1]); return t > -0.05 && x < a[0] + (b[0] - a[0]) * Math.min(1, t) + 0.5; };       // the café keeps its own floor
  const free = (x, z, turn) => x > WIDE[0] && x < WIDE[1] && z > WIDE[2] && z < WIDE[3] && !canopy(x, z) && ROCKS.every(([u, v, r]) => Math.hypot(x - u, z - v) > r) && WAY.every(([a, b]) => line(x, z, a, b) > 1.1) && ground.at(x, z, 0) === 0 && clear(x, z, 0.5) && clear(x + Math.sin(turn) * 0.72, z + Math.cos(turn) * 0.72, 0.36);
  for (const d of RINGS) {
    const a = rx + d, b = rz + d; let last = null, far = 0, wait = 0, run = [];
    for (let t = 0; t < Math.PI * 2; t += 0.0008) {
      const x = px + Math.cos(t) * a, z = pz + Math.sin(t) * b; if (last) far += Math.hypot(x - last[0], z - last[1]); last = [x, z]; if (far < PITCH) continue; far -= PITCH; if (wait) { wait--; continue; }
      const turn = Math.atan2(-Math.cos(t) / a, -Math.sin(t) / b); if (!free(x, z, turn)) { run = []; continue; }
      run.push({ x, y: 0, z, turn, front: [x + Math.sin(turn) * 0.72, z + Math.cos(turn) * 0.72] }); if (run.length === ROW) { out.push(run); run = []; wait = 1; }
    }
  }
  const [cx, cz] = [36, 17], at = (r) => Math.hypot(r[2].x - cx, r[2].z - cz); return out.sort((p, q) => at(p) - at(q));      // the first to be set out is the nearest to the café
}

// one place of a bench, his face to +z: three boards to sit on, two behind him, and at his left a small table for the sign
function bench(mats) {
  const h = new Heap(mats); for (const z of [-0.17, 0, 0.17]) h.box("timber", 0, 0.4, z, PITCH, 0.04, 0.15); for (const [y, z] of [[0.58, -0.3], [0.76, -0.335]]) h.box("timber", 0, y, z, PITCH, 0.13, 0.03, 0, 0, -0.2);
  for (const x of [-0.34, 0.34]) { h.box("steel", x, 0, 0.18, 0.04, 0.4, 0.04); h.box("steel", x, 0, -0.24, 0.04, 0.4, 0.04); h.box("steel", x, 0.36, -0.03, 0.04, 0.04, 0.46); h.beam("steel", [x, 0.38, -0.25], [x, 0.92, -0.38], 0.04, 0.03); }
  h.box("timber", PITCH / 2, 0.6, 0.08, 0.22, 0.03, 0.4); h.box("steel", PITCH / 2, 0.42, 0.06, 0.04, 0.18, 0.04); return h.done().children.map((m) => [m.geometry, m.material, m.name]);
}

// ── the one picture: a square for each site, and in it what stands on the sign, what is on a computer and what is on a telephone ──
const S = 384, SIDE = 5, CARD = [0, 0, 384, 154], PAGE = [0, 160, 272, 170], GLASS = [280, 160, 96, 205], FACE = "Heebo, Assistant, system-ui, sans-serif", REST = SIDE * SIDE - 1;
const ltr = (s) => !/[\u0590-\u05ff]/.test(s);
export function fit(x, text, most, from, to, weight = 700) { let s = from; do x.font = `${weight} ${s}px ${FACE}`; while (x.measureText(text).width > most && (s -= 2) >= to); let t = text; while (x.measureText(t).width > most && t.length > 3) t = t.slice(0, -2).trimEnd() + "…"; return t; }
export function paint(x, i, { name, of = "", icon = "globe" }, HE) {
  const X = i % SIDE * S, Y = Math.floor(i / SIDE) * S, box = ([a, b, w, h], c, k = 1) => { x.fillStyle = css(c, k); x.fillRect(X + a, Y + b, w, h); }, put = (t, px, py, c, align) => { x.fillStyle = css(c); x.textAlign = align; x.direction = ltr(t) ? "ltr" : "rtl"; x.fillText(t, X + px, Y + py); };
  x.save(); x.beginPath(); x.rect(X, Y, S, S); x.clip(); x.textBaseline = "alphabetic"; box([0, 0, S, S], "paper");
  const m = HE ? 384 - 84 : 0; box([m, 0, 84, 154], "olive", 0.92); glyph(x, icon, X + m + 15, Y + 50, 54, css("paper"), 2); const from = HE ? m - 12 : 96, side = HE ? "right" : "left";
  put(fit(x, name, 278, 50, 24), from, of ? 78 : 92, "black", side); if (of) put(fit(x, of, 278, 32, 22, 500), from, 122, "bark", side);
  // the page he has open: its head, and the lines of it as they look from here
  const page = ([a, b, w, h], head, size) => { box([a, b, w, h], "paper", 1.02); box([a, b, w, head], "olive", 0.85); glyph(x, icon, X + a + (HE ? w - size - 6 : 6), Y + b + (head - size) / 2, size, css("paper"), 2.2); const t = fit(x, name, w - size - 22, size * 0.9, 10); put(t, HE ? a + w - size - 13 : a + size + 13, b + head / 2 + size * 0.32, "paper", side); };
  const lines = ([a, b, w, h], top, step) => { for (let y = top, n = 0; y < h - 8; y += step, n++) { const l = (w - 20) * [1, 0.94, 0.98, 0.6][n % 4]; x.fillStyle = css("concrete", 0.86); x.fillRect(X + a + (HE ? w - 10 - l : 10), Y + b + y, l, step * 0.42); } };
  page(PAGE, 32, 22); box([PAGE[0] + 10, PAGE[1] + 42, 104, 70], "sky", 0.9); lines([PAGE[0] + 112, PAGE[1], 160, 116], 44, 14); lines(PAGE, 124, 14); page(GLASS, 28, 16); box([GLASS[0] + 8, GLASS[1] + 36, 80, 52], "sky", 0.9); lines(GLASS, 98, 13); x.restore();
}
// a plane that shows one part of a square; the instance says of which site
function pane(w, h, [a, b, pw, ph], place = []) {
  const g = new THREE.PlaneGeometry(w, h).toNonIndexed(), all = S * SIDE, uv = g.attributes.uv; for (let i = 0; i < uv.count; i++) uv.setXY(i, (a + uv.getX(i) * pw) / all, 1 - (b + (1 - uv.getY(i)) * ph) / all); const p = [], n = [], u = [];
  for (const m of place) { const c = g.clone().applyMatrix4(m); p.push(...c.attributes.position.array); n.push(...c.attributes.normal.array); u.push(...uv.array); }
  const o = new THREE.BufferGeometry(); for (const [k, l, z] of [["position", p, 3], ["normal", n, 3], ["uv", u, 2]]) o.setAttribute(k, new THREE.Float32BufferAttribute(l, z)); return o;
}
const at = (x, y, z, rx = 0, ry = 0) => new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(rx, ry, 0, "YXZ")), new THREE.Vector3(1, 1, 1));

export class Terrace {
  constructor(mats, ground, crew, time, o) {                 // o: T, HE, level, chairs, me (where the visitor is), sign(guest) → {name, of, icon}, gone(a), built() when benches came or went
    Object.assign(this, { mats, ground, crew, time, o, readers: new Map(), still: [], root: new THREE.Group(), sites: new Map(), sets: new Map(), paths: new Map(), full: null, spent: false, next: 0, dirty: false });
    o.chairs.forEach((c, i) => Object.assign(c, { row: -1 - Math.floor(i / 4), front: null, site: "" })); this.seats = [...o.chairs, ...rows(ground).flatMap((r, i) => r.map((s) => ({ ...s, row: i, who: null, site: "" })))]; this.out = new Map();      // the chairs are the hall's own: the visitor sits on them too
    const [c, x] = canvas(S * SIDE, S * SIDE); this.x = x; x.fillStyle = css("paper"); x.fillRect(0, 0, c.width, c.height); this.map = new THREE.CanvasTexture(c); this.map.colorSpace = THREE.SRGBColorSpace; this.map.anisotropy = 8;
    this.shown = new THREE.MeshBasicMaterial({ map: this.map }); this.shown.onBeforeCompile = (s) => { s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nattribute vec2 square;").replace("#include <uv_vertex>", "#include <uv_vertex>\nvMapUv += square;"); };
    this.skin = new THREE.MeshStandardMaterial({ color: col([255, 255, 255]), roughness: 0.42 }); this.skin.envMap = crew.bars.material.envMap;       // the same as the crew's, so nobody changes when he is handed over
    this.skin.onBeforeCompile = (s) => { s.uniforms.now = time; s.vertexShader = s.vertexShader.replace("#include <common>", "#include <common>\nuniform float now;").replace("#include <begin_vertex>", "#include <begin_vertex>\nfloat ph = fract(sin(dot(instanceMatrix[3].xz, vec2(12.9898, 78.233))) * 43758.5453) * 6.28; float up = smoothstep(1.02, 1.4, position.y); transformed.z += sin(now * 0.8 + ph) * 0.018 * up; transformed.x += sin(now * 0.43 + ph * 2.0) * 0.022 * up;"); };      // his hands stay on what they hold
    this.case = new THREE.MeshStandardMaterial({ color: col("steel", 1.3), roughness: 0.34, metalness: 0.5 }); this.lit = new THREE.MeshBasicMaterial({ color: col("lime") });
  }

  // ── who sits where ─────────────────────────────────────────────────────────
  // a table, or a bench, is one site's or one app's (msg 9509): with those who are on it, or at a table where nobody sits; and at another's only
  // when none is free. A bench is not set out where the visitor stands
  free(site) {
    const me = this.o.me, there = (s) => !s.who && (s.row < 0 || this.out.has(s.row) || Math.hypot(s.x - me.x, s.z - me.z) > 5), sat = this.seats.filter((s) => s.who), with1 = new Set(sat.filter((s) => s.site === site).map((s) => s.row)), taken = new Set(sat.map((s) => s.row));
    return this.seats.find((s) => there(s) && with1.has(s.row)) || this.seats.find((s) => there(s) && !taken.has(s.row)) || this.seats.find(there) || null;
  }
  spare() { return this.seats.filter((s) => s.row >= 0 && !s.who && this.out.has(s.row)); }      // where the visitor may sit among them
  take(list, first) {                                        // the last reading: who came, who left, and who went on to another site
    const now = new Set(list.map((g) => g.id)); let walk = first ? 0 : 3; this.spent = false;
    for (const [id, a] of this.readers) if (!now.has(id)) { this.readers.delete(id); this.leave(a); this.dirty = true; }
    for (const g of list) {
      let a = this.readers.get(g.id); const sign = this.o.sign(g), key = [sign.name, sign.of].join("|"), on = POSE[g.on] ? g.on : "";
      if (!a) {
        const s = this.free(key); if (!s) continue; s.who = g.id; this.set(s.row);
        a = { seed: parseInt(g.id.slice(0, 4), 16) / 65536 * 6.28, x: s.x, y: 0, z: s.z, turn: s.turn, pose: "stand", went: 0, t0: 0, path: null, speed: 1.25, g, seat: s, robot: g.robot, tint: g.robot ? "sky" : "body" }; this.readers.set(g.id, a);
        if (walk > 0 && this.walkers() < LEAVE && this.come(a)) walk--; else this.sit(a); this.dirty = true;
      }
      if (a.on !== on || a.key !== key) { Object.assign(a, { on, key, sign }); a.seat.site = key; if (a.home) a.pose = POSE[on]; this.dirty = true; } a.g = g;
    }
    if (this.dirty) { this.squares(); this.draw(); }
  }
  walkers() { let n = 0; for (const a of this.crew.all) if (a.g && a.path) n++; return n; }
  wake(a) { if (!this.crew.all.includes(a)) { a.now = null; this.crew.all.push(a); } }
  sit(a) { const s = a.seat; Object.assign(a, { x: s.x, z: s.z, y: 0, turn: s.turn, face: s.turn, pose: POSE[a.g.on] || "read", home: true, path: null }); if (!a.live) this.crew.drop(a); this.dirty = true; }
  // from the boulevard to before his seat. The way to a bench is looked for once, on a floor where every bench is out, so it stays good
  // whoever sits there; and one at most in a reading, since a search holds the world for a moment. No way yet: he is simply seated
  ways(s) {
    if (!s.front) return way("st", [s.x, s.z]); const row = this.seats.filter((o) => o.row === s.row), k = spot("k5"), far = (o) => Math.hypot(o.front[0] - k[0], o.front[1] - k[1]); let p = this.paths.get(s.row);
    if (p === undefined) {
      if (this.spent) return null; this.spent = true;
      if (!this.full) { const mine = new Set([...this.out.values()].flat()); this.full = new Ground(); this.full.floors = this.ground.floors; this.full.walls = this.ground.walls.filter((w) => !mine.has(w)); for (const o of this.seats) if (o.row >= 0) this.full.block(o.x, o.z, PITCH, 0.62, -1, 1, o.turn); }
      const from = far(row[0]) < far(row[ROW - 1]) ? 0 : ROW - 1, r = route(this.full, { x: k[0], z: k[1], ground: 0 }, { x: row[from].front[0], z: row[from].front[1], y: 0 }, 9000); this.paths.set(s.row, p = r && { from, way: [...way("st", "k5"), ...r.map((q) => [q[0], q[1]])] });
    }
    if (!p) return null; const out = p.way.slice(), to = row.indexOf(s), d = Math.sign(to - p.from); for (let i = p.from; i !== to;) { i += d; out.push(row[i].front.slice()); } return out;
  }
  come(a) { const path = this.ways(a.seat); if (!path) return false; [a.x, a.z] = path[0]; a.face = undefined; a.home = false; a.came = [...path, [a.seat.x, a.seat.z]]; this.wake(a); this.crew.send(a, a.came, () => { this.sit(a); }); return true; }
  leave(a) {                                                 // the way he came; and he who was still on it turns back where he is
    const s = a.seat, path = a.home ? this.walkers() < LEAVE && this.ways(s) : a.came.slice(0, a.came.length - a.path.length); this.o.gone(a); Object.assign(a, { home: false, live: false, face: undefined, pose: "stand" }); s.who = null; s.site = ""; this.set(s.row); this.dirty = true;
    if (path && path.length) { this.wake(a); this.crew.send(a, path.slice().reverse(), () => this.crew.drop(a)); } else this.crew.drop(a);
  }
  // a bench of five comes out with the first who sits on it, and goes back with the last
  set(row) {
    if (row < 0) return; const used = this.seats.some((s) => s.row === row && s.who); if (used === this.out.has(row)) return;
    if (used) { const n = this.ground.walls.length; for (const s of this.seats) if (s.row === row) this.ground.block(s.x, s.z, PITCH, 0.62, -1, 1, s.turn); this.out.set(row, this.ground.walls.slice(n)); } else { this.ground.drop(this.out.get(row)); this.out.delete(row); } this.dirty = this.moved = true;
  }

  // ── what is drawn ──────────────────────────────────────────────────────────
  squares() {                                                // each site has its square, and one nobody is on gives his to the next. With more sites than squares the last square says so, until there is room
    const on = new Map(), { sites } = this; for (const a of this.readers.values()) on.set(a.key, a.sign); for (const [k, n] of sites) if (n === REST && !on.has(k)) sites.delete(k);
    for (const [key, sign] of on) {
      const had = sites.get(key); if (had !== undefined && had !== REST) continue; const taken = new Set(sites.values()); let i = 0; while (i < REST && taken.has(i)) i++;
      if (i === REST) for (const [k, n] of sites) if (n !== REST && !on.has(k)) { i = n; sites.delete(k); break; }
      if (i === had) continue; sites.set(key, i); if (i < REST || !taken.has(REST)) { paint(this.x, i, i < REST ? sign : { name: this.o.T("עוד אתרים", "More sites") }, this.o.HE); this.map.needsUpdate = true; }
    }
  }
  mesh(name, geo, mat, squares) {
    let m = this.sets.get(name); if (m) return m; const most = this.seats.length; m = new THREE.InstancedMesh(geo(), mat, most); m.name = name; m.instanceMatrix.setUsage(THREE.DynamicDrawUsage); m.count = 0;
    if (squares) m.geometry.setAttribute("square", m.squares = new THREE.InstancedBufferAttribute(new Float32Array(most * 2), 2)); this.sets.set(name, m); this.root.add(m); return m;
  }
  draw() {
    this.dirty = false; for (const m of this.sets.values()) m.count = 0; const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), Y = new THREE.Vector3(0, 1, 0), V = new THREE.Vector3(), ONE = new THREE.Vector3(1, 1, 1), white = col("body"), sky = col("sky");
    const put = (m, tint, sq) => { const i = m.count++; m.setMatrixAt(i, M); if (tint) m.setColorAt(i, tint); if (sq !== undefined) m.squares.setXY(i, sq % SIDE / SIDE, -Math.floor(sq / SIDE) / SIDE); }; this.still = [];
    for (const row of this.out.keys()) for (const s of this.seats) if (s.row === row) { M.compose(V.set(s.x, 0, s.z), Q.setFromAxisAngle(Y, s.turn), ONE); for (const [name, m] of this.bench()) { const o = this.mesh(name, () => m[0], m[1]); o.castShadow = o.receiveShadow = true; put(o); } }
    for (const a of this.readers.values()) {
      if (!a.home) continue; const s = a.seat, sq = this.sites.get(a.key), pose = POSE[a.on]; M.compose(V.set(s.x, 0, s.z), Q.setFromAxisAngle(Y, s.turn), ONE);
      if (!a.live) { const f = this.pose(pose), c = Math.cos(s.turn), w = Math.sin(s.turn); a.head = [s.x + f.head[0] * c + f.head[2] * w, f.head[1], s.z - f.head[0] * w + f.head[2] * c]; a.top = f.head[1] + 0.15; this.still.push(a); put(this.mesh((a.robot ? "robot-" : "person-") + pose, () => figure(pose, 1.7, a.robot), this.skin), a.robot ? sky : white); put(this.mesh("shade", () => this.crew.under.geometry.clone().scale(0.95, 1, 0.95).translate(0, 0.022, 0), this.crew.under.material)); }
      if (a.on === "phone" || a.on === "tablet") { const k = a.on; put(this.mesh(k, () => this.hold(k), this.case)); put(this.mesh(k + "-glass", () => this.hold(k, true), this.shown, true), null, sq); }
      else if (a.on === "computer") { put(this.mesh("computer", () => this.lap(), this.case)); put(this.mesh("computer-glass", () => this.lap(true), this.shown, true), null, sq); }
      else if (a.on === "server") { put(this.mesh("server", () => this.rack(), this.case)); put(this.mesh("server-lights", () => this.rack(true), this.lit)); }
      else put(this.mesh("newspaper", () => pane(0.62, 0.436, PAGE, [at(0, 1.06, 0.42, -0.24), at(0, 1.06, 0.416, 0.24, Math.PI)]), this.shown, true), null, sq);
      if (s.front) { put(this.mesh("stem", () => new THREE.BoxGeometry(0.014, 0.36, 0.014).translate(PITCH / 2, 0.8, -0.07), this.case)); M.multiply(at(PITCH / 2, 1.05, -0.07)); } else M.multiply(at(0, 0.512, 0.84));      // on a short stem over the bench's back, so it is read from behind too; at the café, on the table
      put(this.mesh("sign", () => pane(0.4, 0.16, CARD, [at(0, 0, 0.004, -0.1), at(0, 0, -0.004, 0.1, Math.PI)]), this.shown, true), null, sq);
    }
    for (const m of this.sets.values()) { m.visible = m.count > 0; if (!m.count) continue; m.instanceMatrix.needsUpdate = true; if (m.instanceColor) m.instanceColor.needsUpdate = true; if (m.squares) m.squares.needsUpdate = true; m.computeBoundingSphere(); }
    if (this.moved) { this.moved = false; this.o.built(); }
  }
  bench() { return this.wood = this.wood || bench(this.mats).map((m) => ["bench-" + m[2], m]); }
  pose(p) { this.held = this.held || {}; return this.held[p] = this.held[p] || POSES[p](1.7, { seed: 1.7 }); }
  hold(kind, glass) {                                        // in his right hand, its face to his
    const f = POSES.phone(0, { seed: 0 }), k = kind === "tablet" ? 1.75 : 1, [x, y, z] = f.rh, n = [f.head[0] - x, f.head[1] - y - 0.06, f.head[2] - z], L = Math.hypot(...n), m = new THREE.Matrix4().lookAt(new THREE.Vector3(...n), new THREE.Vector3(), new THREE.Vector3(0, 1, 0)); m.setPosition(x + n[0] / L * 0.066 - (k - 1) * 0.07, y + 0.055 * k + n[1] / L * 0.03, z + n[2] / L * 0.066); const w = kind === "tablet" ? 1.2 : 1;
    return glass ? pane(0.092 * k * w, 0.197 * k, GLASS, [m.clone().multiply(at(0, 0, 0.0056))]) : new THREE.BoxGeometry(0.1 * k * w, 0.206 * k, 0.0096).applyMatrix4(m);
  }
  lap(glass) {                                               // open on his knees: the keys flat, the lid leaning away from him, its face to his
    const lid = at(0, 0.746, 0.454, -0.36, Math.PI); if (glass) return pane(0.296, 0.185, PAGE, [lid.clone().multiply(at(0, 0, 0.0052))]);
    const p = [], n = []; for (const [g, m] of [[new THREE.BoxGeometry(0.32, 0.016, 0.225), at(0, 0.64, 0.305)], [new THREE.BoxGeometry(0.32, 0.21, 0.008), lid]]) { const c = g.toNonIndexed().applyMatrix4(m); p.push(...c.attributes.position.array); n.push(...c.attributes.normal.array); } const o = new THREE.BufferGeometry(); o.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); o.setAttribute("normal", new THREE.Float32BufferAttribute(n, 3)); return o;
  }

  rack(lights) {                                             // a machine with no screen: three units of a rack on his knees, their lamps to whoever stands before him and to whoever comes from behind
    const p = [], n = [], put = (g, m) => { const c = g.toNonIndexed().applyMatrix4(m); p.push(...c.attributes.position.array); n.push(...c.attributes.normal.array); };
    for (let i = 0; i < 3; i++) {
      const y = 0.685 + i * 0.082; if (!lights) { put(new THREE.BoxGeometry(0.38, 0.072, 0.25), at(0, y, 0.31)); continue; }
      for (const z of [0.437, 0.183]) { put(new THREE.BoxGeometry(0.12, 0.012, 0.004), at(-0.09, y, z)); for (const x of [0.09, 0.12, 0.15]) put(new THREE.BoxGeometry(0.014, 0.014, 0.004), at(x, y, z)); }
    }
    const o = new THREE.BufferGeometry(); o.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); o.setAttribute("normal", new THREE.Float32BufferAttribute(n, 3)); return o;
  }

  // the nearest few move by themselves; the others are held in their pose
  tick(now, eye) {
    if (now >= this.next || now < this.next - 2) {
      this.next = now + 0.4; const most = HANDS[Math.min(2, this.o.level)], by = [...this.readers.values()].filter((a) => a.home).map((a) => [Math.hypot(a.x - eye.x, a.z - eye.z) + Math.max(0, eye.y - 4) * 2 - (a.live ? 1.5 : 0), a]).filter((p) => p[0] < NEAR).sort((p, q) => p[0] - q[0]).slice(0, most), near = new Set(by.map((p) => p[1]));
      for (const a of this.readers.values()) if (a.home && !!a.live !== near.has(a)) { a.live = near.has(a); if (a.live) this.wake(a); else this.crew.drop(a); this.dirty = true; }
      for (const row of [...this.out.keys()]) this.set(row);      // the visitor was the last on it, and got up
    }
    if (this.dirty) this.draw();
  }
}
