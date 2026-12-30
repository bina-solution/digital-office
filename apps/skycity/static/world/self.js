/* self.js — the person himself in the world (DGO-4658, DGO-4659): his own figure, which he looks out of or sees from behind;
   the chairs, every one of which is for sitting on; and the few things that stand loose and move when they are pushed.

   What is loose is not in the hall's baked light and not in its walls: it is drawn and reckoned here alone. */
import * as THREE from "three";
import { col, Heap } from "./kit.js";
import { POSES, bend, build } from "./azaria.js";

const G = 9.81, ARM = 0.31, HIP = 0.87, TAU = Math.PI * 2;
const turned = (a, b) => ((b - a + Math.PI) % TAU + TAU) % TAU - Math.PI, mid = (x, a, b) => Math.max(a, Math.min(b, x));

// ── his steps: one gait from a stroll to a run; a foot that stands does not slide ──
export const cycle = (v) => 1.32 + mid((v - 1.6) / 1.4, 0, 1) * 0.68 + Math.max(0, v - 3) * 0.35;      // metres of two steps, at v metres a second
export function gait(u, v) {                                 // u: how many times he has taken two steps
  const run = mid((v - 1.6) / 1.4, 0, 1), long = cycle(v), S = 0.66 + run * 0.06, duty = S / long, lift = 0.13 + run * 0.15;
  const leg = (x, k) => { const f = ((u + k) % 1 + 1) % 1; if (f < duty) return [x, 0.06, S * (0.5 - f / duty)]; const g = (f - duty) / (1 - duty); return [x, 0.06 + Math.sin(g * Math.PI) * lift, S * (g - 0.5)]; };
  const sw = Math.cos(u * TAU), y = HIP - 0.035 - run * 0.05 + Math.abs(Math.sin(u * TAU)) * (0.03 + run * 0.02), h = y + 0.6 - 0.5 + run * 0.16, far = 0.27 + run * 0.05;
  return build({ hip: [0, y, 0], lean: 0.07 + run * 0.12, nod: -0.05 - run * 0.07, side: Math.sin(u * TAU) * 0.02, lf: leg(-0.075, 0), rf: leg(0.075, 0.5), lh: [-0.2, h + Math.max(0, -sw) * 0.06, 0.09 + run * 0.08 - sw * far], rh: [0.2, h + Math.max(0, sw) * 0.06, 0.09 + run * 0.08 + sw * far], elbowL: [-0.3, -0.2, -1], elbowR: [0.3, -0.2, -1] });
}
// his right arm goes out to a spot of the world, whatever the rest of him does
export function reach(w, o) {
  if (!o.at) return w; const c = Math.cos(o.turn), s = Math.sin(o.turn), X = o.at[0] - o.x, Z = o.at[2] - o.z, d = [X * c - Z * s - w.sh[0], o.at[1] - o.y - w.sh[1], X * s + Z * c - w.sh[2]], L = Math.hypot(...d) || 1;
  [w.re, w.rh] = bend(w.sh, w.sh.map((n, i) => n + d[i] / L * ARM * 1.98), ARM, ARM, [0.5, -0.8, 0]); return w;
}
Object.assign(POSES, { mine: (t, o) => reach(POSES.stand(t, o), o), stride: (t, o) => reach(gait(o.went, o.v || 0), o), seat: (t, o) => reach(POSES.rest(t, o), o) });

// ── what stands in the way of a look: how far along it goes before a wall or a floor ──
export function sees(ground, p, d, far, stride = 0.35) {
  let t = far; for (const w of ground.walls) {
    const ex = w.bx - w.ax, ez = w.bz - w.az, den = d[0] * ez - d[2] * ex; if (Math.abs(den) < 1e-9) continue;
    const X = w.ax - p[0], Z = w.az - p[2], a = (X * ez - Z * ex) / den, b = (X * d[2] - Z * d[0]) / den; if (a <= 0 || a >= t || b < 0 || b > 1) continue; const y = p[1] + d[1] * a; if (y >= w.y0 && y <= w.y1) t = a;
  }
  if (d[1] < -1e-4) for (let a = 0, was = 0; a < t; was = a) {
    a = Math.min(t, a + stride); const under = (k) => { const y = p[1] + d[1] * k, h = ground.at(p[0] + d[0] * k, p[2] + d[2] * k, y); return h !== null && y <= h; };
    if (under(a)) { let lo = was, hi = a; for (let i = 0; i < 6; i++) { const m = (lo + hi) / 2; if (under(m)) hi = m; else lo = m; } return hi; } if (a >= t) break;
  }
  return t;
}
// the way over the floor from where he stands to a step from a chair, round whatever stands between: the cells he fits in, the
// nearest first, and then as straight as a body can walk. null: no way leads there
const STEP = 0.4, NEAR = 1.3, REACH = 2.7, SIDE = 2, BODY = 0.32;
const walls = new WeakMap(); function around(ground, x, z) {   // the walls by where they stand, so that a step asks a few of them and not every wall of the house
  let m = walls.get(ground); if (!m || m.n !== ground.n || m.all !== ground.walls.length) {
    walls.set(ground, m = { n: ground.n, all: ground.walls.length, of: new Map() }); for (const w of ground.walls) for (let i = Math.floor((Math.min(w.ax, w.bx) - 0.6) / SIDE); i <= Math.floor((Math.max(w.ax, w.bx) + 0.6) / SIDE); i++) for (let j = Math.floor((Math.min(w.az, w.bz) - 0.6) / SIDE); j <= Math.floor((Math.max(w.az, w.bz) + 0.6) / SIDE); j++) { const k = i * 4099 + j; (m.of.get(k) || m.of.set(k, []).get(k)).push(w); }
  } return m.of.get(Math.floor(x / SIDE) * 4099 + Math.floor(z / SIDE)) || [];
}
export function stands(ground, x, z, y) {                    // the floor he would stand on there, or null: a wall, no floor, or too high a step. It is Ground.move's own rule
  for (const w of around(ground, x, z)) { if (y + 1.7 < w.y0 || y + 0.4 > w.y1) continue; const ex = w.bx - w.ax, ez = w.bz - w.az, t = mid(((x - w.ax) * ex + (z - w.az) * ez) / (ex * ex + ez * ez || 1), 0, 1); if (Math.hypot(x - w.ax - ex * t, z - w.az - ez * t) < BODY + w.r - 0.005) return null; }
  const h = ground.at(x, z, y); return h === null || Math.abs(h - y) > 0.56 ? null : h;
}
export function route(ground, from, s, most = 6000) {
  const at = new Map(), known = new Map(), key = (i, j) => i * 100003 + j, X = (i) => from.x + i * STEP, Z = (j) => from.z + j * STEP, left = (i, j) => Math.hypot(X(i) - s.x, Z(j) - s.z), heap = [];
  const push = (n) => { let i = heap.push(n) - 1; while (i) { const p = (i - 1) >> 1; if (heap[p].f <= n.f) break; heap[i] = heap[p]; i = p; } heap[i] = n; }, pop = () => { const top = heap[0], n = heap.pop(); if (heap.length) { let i = 0; for (;;) { let c = i * 2 + 1; if (c >= heap.length) break; if (c + 1 < heap.length && heap[c + 1].f < heap[c].f) c++; if (heap[c].f >= n.f) break; heap[i] = heap[c]; i = c; } heap[i] = n; } return top; };
  const fits = (i, j, y) => { const k = key(i, j); let h = known.get(k); if (h === undefined || (h !== null && Math.abs(h - y) > 0.56)) known.set(k, h = stands(ground, X(i / 2), Z(j / 2), y)); return h; };      // in half steps: the places, and the middles between them
  const open = (a, b) => { const dx = b[0] - a[0], dz = b[1] - a[1], L = Math.hypot(dx, dz); return L < 1e-3 || [0, 0.4, -0.4].every((k) => sees(ground, [a[0] - dz / L * k, a[2] + 0.6, a[1] + dx / L * k], [dx / L, 0, dz / L], L) >= L); };
  const first = { i: 0, j: 0, y: from.ground, g: 0, f: left(0, 0), up: null }; at.set(key(0, 0), first); push(first); let end = null, best = REACH, last = most;
  for (let n = 0; heap.length && n < last; n++) {
    const c = pop(); if (c.done) continue; c.done = true; const L = left(c.i, c.j); if (L < best - 1e-6 && Math.abs(c.y - s.y) < 0.6 && sees(ground, [X(c.i), c.y + 1.2, Z(c.j)], [(s.x - X(c.i)) / L, 0, (s.z - Z(c.j)) / L], L) >= L) { end = c; best = L; if (L < NEAR) break; last = Math.min(last, n + 1200); }      // a seat squeezed between a table and the glass: from the nearest place there is
    for (let i = -1; i < 2; i++) for (let j = -1; j < 2; j++) {
      if (!i && !j) continue; const k = key(c.i + i, c.j + j), g = c.g + STEP * Math.hypot(i, j), was = at.get(k); if (was === null || (was && (was.done || was.g <= g))) continue;
      const y = fits((c.i + i) * 2, (c.j + j) * 2, c.y); if (y === null) { if (!was) at.set(k, null); continue; } if (fits(c.i * 2 + i, c.j * 2 + j, c.y) === null) continue; const n2 = { i: c.i + i, j: c.j + j, y, g, f: g + left(c.i + i, c.j + j), up: c }; at.set(k, n2); push(n2);
    }
  }
  if (!end) return null; const way = []; for (let c = end; c.up; c = c.up) way.unshift([X(c.i), Z(c.j), c.y]);
  const out = []; for (let i = 0, a = [from.x, from.z, from.ground]; i < way.length; i++) { let j = way.length - 1; while (j > i && !(Math.abs(way[j][2] - a[2]) < 0.05 && open(a, way[j]))) j--; out.push(a = way[j]); i = j; } return [...out, [s.x, s.z]];
}
// a place to stand on by a chair: before it, beside it, behind it — the first that is free
export function off(ground, s) {
  for (const L of [0.62, 0.8, 1]) for (const k of [0, 2, -2, 4, -4, 5, -5, 3, -3, 1, -1, 6, -6, 7, -7, 8]) {
    const a = s.turn + k * Math.PI / 8, x = s.x + Math.sin(a) * L, z = s.z + Math.cos(a) * L, y = ground.at(x, z, s.y); if (y === null || Math.abs(y - s.y) > 0.56) continue;
    const p = ground.move({ x, z, y, ground: y }, 0, 0); if (Math.hypot(p.x - x, p.z - z) < 0.01) return { x, z, y };
  }
  return null;
}
export const BENCHES = [-24.5, 14].flatMap((x) => [-1, 1].flatMap((s) => [-1.05, -0.35, 0.35, 1.05].map((u) => ({ x: x + u, y: 0, z: 20.6 + s * 0.85, turn: s > 0 ? Math.PI : 0 }))));      // the two long tables of the hall

// ── what is loose: round on the floor, each with its weight ───────────────────
// m: kilograms · r: metres · slow: what the floor takes off its speed, m/s² · bounce: what is left of it after a wall · by: how much of him is behind the push (a leg behind a ball, all of him behind a chair)
export const KINDS = {
  ball: { m: 0.43, r: 0.16, slow: 0.55, bounce: 0.62, by: 8, lift: 0.32 },
  heavy: { m: 6, r: 0.19, slow: 1.6, bounce: 0.22, by: 8, lift: 0 },
  chair: { m: 13, r: 0.33, slow: 1.4, bounce: 0.3, by: 70, lift: 0, tips: true }
};
const BASE = 0.27, TALL = 0.6, FALLS = Math.atan(BASE / TALL), DOWN = Math.PI / 2;      // a chair stands on a base of 27 cm with its weight at 60: tipped past `FALLS` it goes over
export class Loose {
  constructor(ground) { this.ground = ground; this.all = []; }
  add(kind, x, z, y = 0, turn = 0) { const b = { ...KINDS[kind], kind, x, y, z, vx: 0, vy: 0, vz: 0, turn, spin: 0, tip: 0, tipv: 0, dx: 0, dz: 1, down: false, held: false, awake: false, from: { x, y, z, turn }, roll: new THREE.Quaternion() }; this.all.push(b); return b; }
  back(b) { Object.assign(b, b.from, { vx: 0, vy: 0, vz: 0, spin: 0, tip: 0, tipv: 0, down: false, awake: false }); }
  at(b) { const k = b.tips ? Math.sin(b.tip) * 0.45 : 0; return [b.x + b.dx * k, b.z + b.dz * k]; }      // a chair that lies is beside where it stood
  // a push along (nx, nz), out of what pushes; `m` its weight, `v` its speed. What it gives goes by the two weights
  push(b, nx, nz, v, m, tall = true) {
    const closing = v[0] * nx + v[1] * nz - (b.vx * nx + b.vz * nz); if (closing <= 0) return 0; const dv = (1 + b.bounce) * closing * m / (m + b.m); b.vx += nx * dv; b.vz += nz * dv; b.awake = true;
    if (b.lift && dv > 3) b.vy = Math.max(b.vy, (dv - 2) * b.lift);
    if (b.tips) { b.spin += mid((v[0] * nz - v[1] * nx) * 1.6, -5, 5); if (!b.down && tall) this.shove(b, nx, nz, dv); } return dv;
  }
  shove(b, nx, nz, dv) { if (b.tip < 0.02) { b.dx = nx; b.dz = nz; } b.tipv += dv * 0.42 * (b.dx * nx + b.dz * nz); }
  tick(dt, who = []) {                                        // `who`: whoever walks — { x, z, y, vx, vz, m? }
    for (const b of this.all) {
      if (b.held) { b.awake = false; continue; }
      for (const p of who) {
        const [x, z] = this.at(b), R = b.r + 0.24; let nx = x - p.x, nz = z - p.z, d = Math.hypot(nx, nz); if (d >= R || p.y > b.y + 1 || p.y + 1.7 < b.y) continue; if (d < 1e-4) { nx = Math.sin(p.turn || 0); nz = Math.cos(p.turn || 0); d = 1; }
        nx /= d; nz /= d; this.push(b, nx, nz, [p.vx, p.vz], p.m || b.by); const was = [b.x, b.z]; this.shift(b, nx * (R - Math.min(R, d)), nz * (R - Math.min(R, d))); const left = R - Math.min(R, d) - Math.hypot(b.x - was[0], b.z - was[1]); if (left > 0.02 && p.stop) p.stop(-nx * left, -nz * left);      // it has nowhere to go: he is the one who is held
      }
      if (b.awake) this.go(b, dt);
    }
    for (let i = 0; i < this.all.length; i++) for (let j = i + 1; j < this.all.length; j++) this.meet(this.all[i], this.all[j]);
  }
  meet(a, b) {                                              // two of them: what one loses the other gains
    if (!a.awake && !b.awake) return; const [ax, az] = this.at(a), [bx, bz] = this.at(b), R = a.r + b.r, X = bx - ax, Z = bz - az, d = Math.hypot(X, Z); if (d >= R || d < 1e-4 || Math.abs(a.y - b.y) > 0.8) return;
    const nx = X / d, nz = Z / d, v = (a.vx - b.vx) * nx + (a.vz - b.vz) * nz, ma = a.held ? 80 : a.m, mb = b.held ? 80 : b.m, all = ma + mb; if (!a.held) this.shift(a, -nx * (R - d) * mb / all, -nz * (R - d) * mb / all); if (!b.held) this.shift(b, nx * (R - d) * ma / all, nz * (R - d) * ma / all); if (v <= 0) return;
    const j = (1 + Math.min(a.bounce, b.bounce)) * v * ma * mb / all; if (!a.held) { a.vx -= nx * j / ma; a.vz -= nz * j / ma; a.awake = true; } if (!b.held) { b.vx += nx * j / mb; b.vz += nz * j / mb; b.awake = true; }
  }
  // moved, and pushed off the walls; says where it struck
  shift(b, dx, dz) {
    const [cx, cz] = this.at(b), ox = cx - b.x, oz = cz - b.z; let x = cx + dx, z = cz + dz, hit = null;
    for (let again = 0; again < 2; again++) for (const w of around(this.ground, x, z)) {
      if (b.y + b.r * 2 < w.y0 || b.y + 0.12 > w.y1) continue; const ex = w.bx - w.ax, ez = w.bz - w.az, t = mid(((x - w.ax) * ex + (z - w.az) * ez) / (ex * ex + ez * ez || 1), 0, 1), qx = x - (w.ax + ex * t), qz = z - (w.az + ez * t), d = Math.hypot(qx, qz), R = b.r + w.r;
      if (d < R && d > 1e-5) { x += qx / d * (R - d); z += qz / d * (R - d); hit = [qx / d, qz / d]; }
    }
    const h = this.ground.at(x, z, b.y); if (h === null || h > b.y + b.r * 0.6) { const L = Math.hypot(b.vx, b.vz) || 1; return [-b.vx / L, -b.vz / L]; }      // no floor there, or a step up
    b.x = x - ox; b.z = z - oz; return hit;
  }
  go(b, dt) {
    const v0 = Math.hypot(b.vx, b.vz), n = Math.max(1, Math.ceil(v0 * dt / (b.r * 0.5)));
    for (let i = 0; i < n; i++) {
      const hit = this.shift(b, b.vx * dt / n, b.vz * dt / n); if (!hit) continue; const v = b.vx * hit[0] + b.vz * hit[1]; if (v >= 0) continue;
      const dv = -(1 + b.bounce) * v; b.vx += hit[0] * dv; b.vz += hit[1] * dv; if (b.tips && !b.down) { this.shove(b, -hit[0], -hit[1], -v); b.spin *= -0.5; }      // its base is stopped, and its back goes on
    }
    const h = this.ground.at(b.x, b.z, b.y) ?? b.y; b.vy -= G * dt; b.y += b.vy * dt; const lies = b.y <= h; if (lies) { b.y = h; b.vy = b.vy < -1 ? -b.vy * b.bounce : 0; }
    const v = Math.hypot(b.vx, b.vz), slow = (b.down ? 5 : b.slow + (5 - b.slow) * mid((b.tip - 0.15) / 0.5, 0, 1)) * dt; if (lies && v) { const k = Math.max(0, v - slow) / v; b.vx *= k; b.vz *= k; }
    if (b.tips) {
      b.turn += b.spin * dt; b.spin *= Math.exp(-dt * (b.down ? 6 : 1.7));
      if (b.up) { b.tip -= dt * 2.6; if (b.tip <= 0) Object.assign(b, { tip: 0, tipv: 0, up: false, down: false }); }
      else if (!b.down && (b.tip > 0 || b.tipv > 0)) {
        b.tipv += G / TALL * Math.sin(b.tip - FALLS) * dt; b.tip += b.tipv * dt; if (b.tip <= 0) { b.tip = 0; b.tipv = 0; } if (b.tip >= DOWN) { b.tip = DOWN; if (b.tipv > 1.2) b.tipv *= -0.24; else { b.tipv = 0; b.down = true; } }
      }
    } else if (v > 1e-3) { TURN.setFromAxisAngle(AXIS.set(b.vz / v, 0, -b.vx / v), v * dt / b.r); b.roll.premultiply(TURN).normalize(); }      // it rolls exactly as far as it goes
    if (lies && !b.vy && Math.hypot(b.vx, b.vz) < 0.03 && Math.abs(b.spin) < 0.05 && !b.up && (b.tip === 0 || b.down)) { b.vx = b.vz = b.spin = 0; b.awake = false; this.still = true; } if (!Number.isFinite(b.x + b.y + b.z)) this.back(b);
  }
  // where each was left, for the next time; what no longer stands on a floor goes back to its place
  keep() { return this.all.map((b) => [b.kind, ...[b.x, b.y, b.z, b.turn, b.dx, b.dz].map((n) => +n.toFixed(3)), b.down ? 1 : 0]); }
  put(list) { if (Array.isArray(list)) this.all.forEach((b, i) => { const k = list[i]; if (!Array.isArray(k) || k[0] !== b.kind || !k.slice(1, 7).every(Number.isFinite)) return; const h = this.ground.at(k[1], k[3], k[2]); if (h === null || Math.abs(h - k[2]) > 0.3) return; Object.assign(b, { x: k[1], y: h, z: k[3], turn: k[4], dx: k[5], dz: k[6], down: !!k[7] && !!b.tips, tip: k[7] && b.tips ? DOWN : 0 }); }); }
}
const TURN = new THREE.Quaternion(), AXIS = new THREE.Vector3(), UP = new THREE.Vector3(0, 1, 0), AT = new THREE.Vector3(), LEAN = new THREE.Quaternion(), M4 = new THREE.Matrix4();

function chairOf(mats) {                                     // the hall's own work chair, its face to +z
  const h = new Heap(mats); h.box("seat", 0, 0.43, 0, 0.46, 0.06, 0.44); h.box("seat", 0, 0.55, -0.23, 0.42, 0.46, 0.05); h.beam("steel", [0, 0.44, -0.18], [0, 0.6, -0.235], 0.05, 0.02); h.tube("steel", [0, 0.09, 0], [0, 0.43, 0], 0.03, 10);
  for (let i = 0; i < 5; i++) { const a = i * TAU / 5, x = Math.sin(a) * 0.26, z = Math.cos(a) * 0.26; h.beam("steel", [0, 0.1, 0], [x, 0.07, z], 0.035, 0.03); h.tube("black", [x - Math.cos(a) * 0.02, 0.035, z + Math.sin(a) * 0.02], [x + Math.cos(a) * 0.02, 0.035, z - Math.sin(a) * 0.02], 0.035, 10); } return h.done();
}
function ballOf(kind, env) {                                 // what is painted on it is how one sees that it rolls
  const r = KINDS[kind].r, g = new THREE.SphereGeometry(r, 40, 28), p = g.attributes.position, c = new Float32Array(p.count * 3), ico = new THREE.IcosahedronGeometry(1, 0).attributes.position, spots = []; for (let i = 0; i < ico.count; i++) { const v = new THREE.Vector3().fromBufferAttribute(ico, i).normalize(); if (!spots.some((s) => s.distanceTo(v) < 0.1)) spots.push(v); }
  const [back, mark] = kind === "ball" ? [col("paper"), col("black")] : [col("olive"), col("lime")]; for (let i = 0; i < p.count; i++) { AT.fromBufferAttribute(p, i).normalize(); (kind === "ball" ? spots.some((s) => s.dot(AT) > 0.93) : Math.abs(AT.y) < 0.13 || Math.abs(AT.x) < 0.13) ? mark.toArray(c, i * 3) : back.toArray(c, i * 3); }
  g.setAttribute("color", new THREE.BufferAttribute(c, 3)); return new THREE.Mesh(g, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: kind === "ball" ? 0.45 : 0.7, envMap: env || null }));
}

// ── the person ───────────────────────────────────────────────────────────────
export const FAR = 3.5, KEEP = "sky.self", LEFT = "sky.loose";
const read = (k) => { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch { return null; } }, write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* a private window keeps nothing */ } };
export class Self {
  constructor({ crew, ground, mats, me, seats, name = () => "", still = false }) {
    Object.assign(this, { crew, ground, me, seats, name, calm: still, on: read(KEEP) === true, back: 0, sat: null, path: null, to: null, offer: "", since: 0, spoke: 0, v: 0, was: null, soon: 0, asked: [0, 0], high: 0.3, over: 0, meets: false, root: new THREE.Group(), stuff: new THREE.Group(), lie: 0 }); this.root.add(this.stuff);
    crew.c.me = col("violet"); this.a = crew.add({ tint: "me", pose: "mine", mine: true, seed: 2, v: 0 }); crew.drop(this.a); this.shown = false; me.low = 0;
    this.loose = new Loose(ground); this.ball = this.loose.add("ball", -13.1, 34); this.heavy = this.loose.add("heavy", -12.6, 21.6); this.chair = this.loose.add("chair", -12.4, 17.6, 0, 2.4); this.loose.put(read(LEFT));
    const env = crew.bars.material.envMap; this.mesh = new Map([[this.ball, ballOf("ball", env)], [this.heavy, ballOf("heavy", env)], [this.chair, chairOf(mats)]]); for (const m of this.mesh.values()) { m.traverse((o) => { o.castShadow = false; o.matrixAutoUpdate = true; }); this.stuff.add(m); }
    this.under = new THREE.InstancedMesh(new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), crew.under.material, 3); this.under.frustumCulled = false; this.under.renderOrder = 1; this.stuff.add(this.under);
    this.dot = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), new THREE.MeshBasicMaterial({ color: col("lime") })); this.dot.visible = false; this.root.add(this.dot); this.draw();
  }
  toggle(on = !this.on) { this.on = on; write(KEEP, on); if (on) this.hello(); return on; }
  hello() { this.spoke = 4; }
  // ── his eyes: from his head, or three and a half metres behind it and never through a wall
  view(cam, dt) {
    const { me } = this; this.back += ((this.on ? FAR : 0) - this.back) * (this.calm ? 1 : Math.min(1, dt * 5)); if (this.back < 0.05) { this.back = this.on ? this.back : 0; if (!this.on) return; }
    const c = Math.cos(me.tip), d = [Math.sin(me.yaw) * c, -Math.sin(me.tip), Math.cos(me.yaw) * c], p = [cam.position.x, cam.position.y + (this.high += ((this.sat && this.sat.hall ? 1.9 : 0.3) - this.high) * Math.min(1, dt * 4)) * this.back / FAR, cam.position.z]; this.over += ((this.meets ? 0.85 : 0) - this.over) * Math.min(1, dt * 4);      // whom he talks with is seen past his shoulder
    if (this.over > 0.01) { const r = [Math.cos(me.yaw), 0, -Math.sin(me.yaw)], k = Math.max(0, Math.min(this.over * this.back / FAR, sees(this.ground, p, r, this.over + 0.3) - 0.3)); p[0] += r[0] * k; p[2] += r[2] * k; }
    const room = Math.max(0, sees(this.ground, p, d, this.back + 0.3, 1.3) - 0.3); if (room < this.back) this.back = room; cam.position.set(p[0] + d[0] * this.back, p[1] + d[1] * this.back, p[2] + d[2] * this.back);
  }
  // ── on his way to a chair, or on it: true, and then nobody else moves him
  goes(dt, asks) {
    const { me } = this; if (this.path) {
      if (asks || (this.to.taken && this.to.taken())) { this.free(); return false; } const p = this.path[0], X = p[0] - me.x, Z = p[1] - me.z, L = Math.hypot(X, Z), go = Math.min(L, dt * 3.1), into = this.path.length === 1;
      if (L > 1e-3) {
        if (into) { me.x += X / L * go; me.z += Z / L * go; const y = this.ground.at(me.x, me.z, me.ground); if (y !== null) me.y = me.ground = y; }      // the last step is into the chair itself
        else { me.y = me.ground; this.ground.move(me, X / L * go, Z / L * go); if (L - Math.hypot(p[0] - me.x, p[1] - me.z) < go * 0.25 && L > 0.05) { if ((this.stuck += dt) > 0.4) { const again = this.tries++ < 4 && route(this.ground, me, this.to); if (!again) { this.free(); return true; } this.path = again; this.stuck = 0; return true; } } else this.stuck = 0; }      // held by a corner: another way from here, and when there is none he stays
        if (L > 0.3) me.yaw += turned(me.yaw, Math.atan2(-X, -Z)) * Math.min(1, dt * 4); } me.tip += (-0.05 - me.tip) * Math.min(1, dt * 2);
      if (Math.hypot(p[0] - me.x, p[1] - me.z) < (this.path.length > 1 ? 0.06 : 0.03)) { this.path.shift(); if (!this.path.length) this.down(); } return true;
    }
    if (!this.sat) return false; if (asks && this.since > 0.4) { this.rise(); return true; } if (this.look) { const L = turned(me.yaw, this.look[0]); me.yaw += L * Math.min(1, dt * 5); me.tip += ((this.on && this.sat.hall ? -0.32 : -0.06) - me.tip) * Math.min(1, dt * 5);      // in the rows one looks over the heads of those behind
      if ((this.look[1] -= dt) < 0) this.look = null; } return true;
  }
  sit(s) {                                                  // near: at once; farther: he walks there, round whatever stands between
    if (this.sat) this.rise(); else this.free(); if (!this.claim(s)) return; const { me } = this, L = Math.hypot(s.x - me.x, s.z - me.z); if (L < 1.6 && Math.abs(s.y - me.ground) < 0.6) return this.down();
    this.stuck = this.tries = 0; this.path = route(this.ground, me, s); if (!this.path) this.free();
  }
  claim(s) {                                                // one chair at a time is his, from the moment he sets out for it; not one that somebody took, and not one that lies
    if ((s.taken && s.taken()) || (s.d && s.d.who && s.d.who !== "me") || (s.b && (s.b.tip || s.b.down))) return false; this.to = s; if (s.d) s.d.who = "me"; if (s.b) { s.b.held = true; Object.assign(s, { x: s.b.x, y: s.b.y, z: s.b.z, turn: s.b.turn }); } return true;
  }
  down() { const { me, to: s } = this; this.path = null; this.sat = s; this.since = 0; this.look = [s.turn + Math.PI, 0.9]; Object.assign(me, { x: s.x, z: s.z, y: s.y, ground: s.y }); this.stood(); }
  free() { const s = this.to; this.to = this.sat = this.path = this.look = null; if (s && s.d && s.d.who === "me") s.d.who = null; if (s && s.b) s.b.held = false; return s; }      // he is taken elsewhere, or changed his mind: the chair is anybody's
  rise() { const s = this.free(), p = s && off(this.ground, s); if (p) Object.assign(this.me, { x: p.x, z: p.z, y: p.y, ground: p.y }); this.stood(); }
  stood() { this.was = [this.me.x, this.me.z]; this.v = 0; }
  // ── a finger: on himself, on a chair that lies, or on one that is free
  pick(ray) {
    const o = ray.origin, off = (x, y, z) => ray.distanceToPoint(AT.set(x, y, z)), far = (x, y, z) => Math.hypot(x - o.x, y - o.y, z - o.z); if (this.shown && off(this.a.x, this.a.y + 1, this.a.z) < 0.45) return { d: 0, far: far(this.a.x, this.a.y + 1, this.a.z), act: () => this.hello() };
    const b = this.chair, [bx, bz] = this.loose.at(b); if (b.down && off(bx, b.y + 0.3, bz) < 0.5 && far(bx, b.y, bz) < 14) return { d: 0, far: far(bx, b.y, bz), act: () => this.lift() };
    let best = null; for (const s of this.all()) { const L = far(s.x, s.y + 0.5, s.z); if (L > 22) continue; const d = Math.min(off(s.x, s.y + 0.5, s.z), s.d && s.d.screen ? off(s.d.x, 1.17, s.d.z - 0.23) - 0.16 : 9); if (d < 0.3 + L * 0.012 && (!best || d + L * 0.03 < best.k)) best = { s, d, L, k: d + L * 0.03 }; }
    if (!best) return null; const { s, d, L } = best, u = [(s.x - o.x) / L, (s.y + 0.6 - o.y) / L, (s.z - o.z) / L]; if (sees(this.ground, [o.x, o.y, o.z], u, L) < L - 0.9) return null; return { d, far: L, hall: s.hall, act: () => this.sit(s) };
  }
  all() { const b = this.chair, l = this.seats(); return b.tip || b.held ? l : [...l, { x: b.x, y: b.y, z: b.z, turn: b.turn, b }]; }
  lift() { const b = this.chair; if (b.down) Object.assign(b, { up: true, awake: true }); }
  tap() { if (this.offer === "up") this.rise(); else if (this.offer === "lift") this.lift(); else if (this.offer === "sit" && this.by) this.sit(this.by); this.soon = 0; this.offer = ""; }
  // ── pointing: where the finger is, there his arm goes, and his face when he stands
  point(ray) { const o = ray.origin, d = ray.direction, from = this.back * 0.9, p = [o.x + d.x * from, o.y + d.y * from, o.z + d.z * from], u = [d.x, d.y, d.z], t = sees(this.ground, p, u, 60); this.a.at = p.map((n, i) => n + u[i] * t); this.lowers = 0; this.dot.visible = true; this.dot.position.set(...this.a.at); this.dot.scale.setScalar(0.05 + t * 0.006); }
  lower() { this.lowers = 1.6; }
  // ── every frame. `here`: he is in this world on his feet, not over it, not on his way through the air and not in his own room
  // `there`: a room of the camera's, where none of this stands. `lie`: how high the paving lies on the ground where he is
  tick(dt, { here, there = false, apart = false, meets = false, folk = [], lie = () => 0 }) {
    this.meets = meets;
    const { me, a } = this; if (!this.was) this.stood(); let vx = (me.x - this.was[0]) / (dt || 1), vz = (me.z - this.was[1]) / (dt || 1), far = Math.hypot(vx, vz) * dt; if (far > 1.2 || !here) { vx = vz = far = 0; if (!here) { this.back = 0; this.a.at = null; this.dot.visible = false; this.lowers = 0; } } this.was = [me.x, me.z];
    if (this.to && !here) this.free(); if (this.sat && Math.hypot(me.x - this.sat.x, me.z - this.sat.z) > 0.1) this.free(); if (this.sat && this.sat.taken && this.sat.taken()) this.rise();
    this.since += dt; me.low += ((this.sat ? 0.38 : 0) - me.low) * (this.calm ? 1 : Math.min(1, dt * 6)); if (!here) me.low = 0;
    this.lie += (lie(me.x, me.z) - this.lie) * Math.min(1, dt * 12); const v = Math.hypot(vx, vz); this.v += (v - this.v) * Math.min(1, dt * 10); const goes = v > 0.15 && !this.sat;
    if (this.lowers > 0 && (this.lowers -= dt) <= 0) { a.at = null; this.dot.visible = false; }
    Object.assign(a, { x: me.x, z: me.z, y: (this.sat ? this.sat.y : me.eye ?? me.ground) + this.lie, v: this.v, apart, pose: this.sat ? (this.sat.d && this.sat.d.screen ? "type" : "seat") : goes ? "stride" : "mine", quick: goes ? 34 : 0 }); if (goes) a.went += v * dt / cycle(this.v);
    if (this.sat) a.face = this.sat.turn; else if (goes) a.face = Math.atan2(vx, vz); else if (a.at) a.face = Math.atan2(a.at[0] - me.x, a.at[2] - me.z); else if (a.face === undefined) a.face = me.yaw + Math.PI;
    const shown = here && this.back > 0.7; if (shown !== this.shown) { this.shown = shown; if (shown) { a.turn = goes || this.sat ? a.face : me.yaw + Math.PI; a.face = a.turn; a.now = null; this.crew.all.push(a); } else this.crew.drop(a); } if (this.spoke > 0) this.spoke -= dt; a.say = this.spoke > 0 ? this.name() : "";
    this.root.visible = !there; this.stuff.visible = !apart; this.lies = lie; if (here && !apart) {
      const stop = (x, z) => { if (!this.sat) { me.y = me.ground; this.ground.move(me, x, z); this.was = [me.x, me.z]; } }; this.loose.tick(dt, [...(this.sat ? [] : [{ x: me.x, z: me.z, y: me.ground, vx, vz, turn: me.yaw + Math.PI, stop }]), ...folk]); if (this.loose.all.some((b) => b.awake) || this.moved) { this.moved = this.loose.all.some((b) => b.awake); this.draw(); } else if (!this.laid) { this.laid = true; this.draw(); } if (this.loose.still) { this.loose.still = false; write(LEFT, this.loose.keep()); }
      if ((this.soon -= dt) < 0 || (this.soon < 0.75 && Math.hypot(me.x - this.asked[0], me.z - this.asked[1]) > 0.15)) { this.soon = 1; this.asked = [me.x, me.z]; this.near(); }
    } else this.offer = "";
  }
  near() {                                                  // what the button by him offers now
    const { me } = this; this.by = null; if (this.sat) { this.offer = "up"; return; } if (this.path) { this.offer = ""; return; } const b = this.chair, [bx, bz] = this.loose.at(b); if (b.down && !b.up && Math.hypot(bx - me.x, bz - me.z) < 1.4) { this.offer = "lift"; return; }
    let L = 1.35; for (const s of this.all()) { const d = Math.hypot(s.x - me.x, s.z - me.z); if (d < L && Math.abs(s.y - me.ground) < 0.6) { L = d; this.by = s; } } this.offer = this.by ? "sit" : "";
  }
  draw() {
    let i = 0; for (const [b, m] of this.mesh) {
      const up = this.lies ? this.lies(b.x, b.z) : 0;
      if (b.tips) { AXIS.set(b.dz, 0, -b.dx); LEAN.setFromAxisAngle(AXIS, b.tip); m.quaternion.setFromAxisAngle(UP, b.turn).premultiply(LEAN); AT.set(b.dx * BASE, 0, b.dz * BASE); m.position.set(b.x + AT.x, b.y + up, b.z + AT.z).sub(AT.applyQuaternion(LEAN)); } else { m.position.set(b.x, b.y + up + b.r, b.z); m.quaternion.copy(b.roll); }
      const [x, z] = this.loose.at(b), w = b.r * (b.tips ? 2.6 : 2.4); this.under.setMatrixAt(i++, M4.makeScale(w, 1, w).setPosition(x, (this.ground.at(b.x, b.z, b.y) ?? b.y) + up + 0.021, z));
    } this.under.instanceMatrix.needsUpdate = true;
  }
}
