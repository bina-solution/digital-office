/* tower.js — what is under the city: a floor for every app, one below the other, and the lift that goes down to them (DGO-4691, msg 9269).

   The city stands on a slab with a few metres of earth on it (city.js). Under the slab hang the floors, each three storeys high and
   glass on every side, so everybody has the view; the first app is the highest. A floor is an app's, whichever computers run it: it has a
   desk for each of them. The more apps the herd gives, the higher the city hangs, so that the last floor is always above the ground:
   nothing here is a number somebody typed. What nobody built on a floor is the plain one (build.js): its app's name, its desks, the view.
   Only the floor one stands on is furnished; the others are seen from outside, as floors. */
import * as THREE from "three";
import { Heap, sign } from "./kit.js";
import { APPS } from "./hall.js";
import { SOIL } from "./city.js";

export const STOREY = 12, LEAST = 620, SPARE = 10, CAB = { x: 59.2, z: -21.5, w: 2.3, h: 2.75 };      // a floor's height, the least the city hangs over the ground, what is left under the last floor, and the lift
const { x0, x1, z0, z1 } = APPS, DEEP = -2000, MX = (x0 + x1) / 2, MZ = (z0 + z1) / 2;
export const floorY = (n) => (n < 0 ? 0 : -SOIL - (n + 1) * STOREY);                                    // −1 is the hall itself
export const height = (n) => Math.max(LEAST, SOIL + n * STOREY + SPARE);                               // how high the city hangs for n floors
export const fits = (high) => Math.max(0, Math.floor((high - SOIL - SPARE) / STOREY));                  // …and how many there is room for at a height
export const last = (metres) => Math.max(3, Math.min(11, 2 + Math.sqrt(metres) / 3));                  // seconds of a ride
/* the floors, from the highest: one an app, in the order of the desks in the hall. An app of two computers is one app with two desks. */
export function floors(desks) {
  const of = new Map(); for (const d of desks) { const key = d.id.split(".")[0], f = of.get(key); if (f) f.on.push(d); else of.set(key, { key, name: d.name, icon: d.icon, g: d.g, on: [d] }); }
  return [...of.values()].map((f, n) => ({ ...f, n }));
}

export class Tower {
  constructor(mats, ground, { T, N, calm, apps }) {
    Object.assign(this, { mats, ground, T, N, calm, apps, floors: [], n: -1, y: 0, ride: null, room: null, shell: null, dress: null, keeps: null, root: new THREE.Group() });
    const { x, z, w, h: H } = CAB, r = w / 2, h = new Heap(mats), cab = this.cab = new THREE.Group();
    h.box("walnut", x, -0.02, z, w, 0.03, w); h.box("steel", x, -0.14, z, w + 0.1, 0.12, w + 0.1); h.box("steel", x, H, z, w + 0.1, 0.14, w + 0.1); h.flat("panel", [[x - r, z - r], [x + r, z - r], [x + r, z + r], [x - r, z + r]], H - 0.004, false); for (const s of [-0.5, 0.5]) h.box("glow", x + s, H - 0.03, z, 0.1, 0.02, 1.5);
    for (const [a, b] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) h.box("steel", x + a * r, 0, z + b * r, 0.07, H, 0.07); for (const [p, q] of [[[x - r, z - r], [x + r, z - r]], [[x + r, z - r], [x + r, z + r]], [[x + r, z + r], [x - r, z + r]]]) { h.sheet("glass", [p, q], 0.02, H); h.beam("birch", [p[0], 0.95, p[1]], [q[0], 0.95, q[1]], 0.05, 0.06); }
    h.box("black", x - r + 0.05, 1.05, z + r - 0.42, 0.03, 0.62, 0.34); for (let i = 0; i < 12; i++) h.box("glow", x - r + 0.07, 1.12 + Math.floor(i / 3) * 0.13, z + r - 0.52 + (i % 3) * 0.1, 0.012, 0.045, 0.045); cab.add(h.done());
    this.leaf = new THREE.Mesh(new THREE.BoxGeometry(0.03, H - 0.05, w - 0.1), mats.glass); this.leaf.position.set(x - r, H / 2, z); this.leaf.visible = false; cab.add(this.leaf); this.root.add(cab);
    { const b = new Heap(mats), R = r + 0.16, q = [[x - R, z - R], [x + R, z - R], [x + R, z + R], [x - R, z + R], [x - R, z - R]]; b.sheet("concrete", q, -SOIL, -0.03); for (let y = -1; y > -SOIL; y -= 1.3) b.sheet("glow", q, y - 0.03, y); this.root.add(b.done()); }      // through the earth it goes in a shaft
    const s = this.name = sign([T("מעלית ליישומים", "The apps' lift")], { w: 2.1, h: 0.34, back: "olive", dir: T("rtl", "ltr") }); s.position.set(x - r - 0.06, H + 0.4, z); s.rotation.y = -Math.PI / 2; cab.add(s);
    ground.floor((px, pz) => (this.within(px, pz) ? this.y : null)); ground.floor((px, pz) => (this.n >= 0 && px > x0 && px < x1 && pz < z0 && pz > z1 ? floorY(this.n) : null));
    ground.line([[x - r, z - r], [x + r, z - r], [x + r, z + r], [x - r, z + r]], DEEP, 3, 0.05); ground.line([[x0, z0], [x1, z0], [x1, z1], [x0, z1], [x0, z0]], DEEP, -SOIL);      // the cabin's three glass sides, and the glass of every floor
  }
  within(x, z, more = 0) { return Math.abs(x - CAB.x) < CAB.w / 2 + more && Math.abs(z - CAB.z) < CAB.w / 2 + more; }
  get deep() { return this.y < -SOIL || this.n >= 0; }                                   // he is under the city: nothing of the building is seen from there

  take(desks) {                                              // the herd as it is now → how high the city hangs
    const key = (n) => (n >= 0 ? this.floors[n].key : ""), was = key(this.n), to = this.ride ? key(this.ride.n) : ""; this.floors = floors(desks); const F = this.floors.length;
    if (this.shell) { this.root.remove(this.shell); this.shell.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); o.dispose?.(); } }); this.shell = null; }
    if (F) {
      const g = this.shell = new THREE.Group(), h = new Heap(this.mats), end = floorY(F - 1) - 0.5, M = new THREE.Matrix4(), many = (geo, mat, dy) => { const m = new THREE.InstancedMesh(geo, mat, F); for (let i = 0; i < F; i++) m.setMatrixAt(i, M.makeTranslation(MX, floorY(i) + dy, MZ)); m.frustumCulled = false; m.receiveShadow = m.castShadow = true; g.add(m); return m; };
      many(new THREE.BoxGeometry(x1 - x0 + 0.8, 0.5, z0 - z1 + 0.8), this.mats.concrete, -0.262); many(new THREE.BoxGeometry(x1 - x0 - 0.3, 0.05, z0 - z1 - 0.3), this.mats.panel, STOREY - 0.545).castShadow = false; const lamp = many(new THREE.BoxGeometry(x1 - x0 - 6, 0.03, 0.16), this.mats.glow, STOREY - 0.6); lamp.castShadow = false;
      for (const x of [x0 + 0.5, x0 + 12, x1 - 12, x1 - 0.5]) for (const z of [z0 - 0.5, z1 + 0.5]) h.box("concrete", x, end, z, 0.62, -SOIL - end, 0.62); for (let i = 1; i < 12; i++) for (const z of [z0, z1]) h.box("steel", x0 + (x1 - x0) * i / 12, end, z, 0.07, -SOIL - end, 0.12); for (let i = 0; i < 9; i++) for (const x of [x0, x1]) h.box("steel", x, end, z1 + (z0 - z1) * i / 8, 0.12, -SOIL - end, 0.07);
      h.sheet("glass", [[x0, z0], [x1, z0], [x1, z1], [x0, z1], [x0, z0]], end, -SOIL); g.add(h.done({ both: ["glass"] })); this.root.add(g);
    }
    const at = (k) => (k ? this.floors.findIndex((q) => q.key === k) : -1), n = at(was), r = this.ride; if (r) { const m = at(to); if (to && m < 0) this.home(); else { this.n = n; r.n = m; r.to = floorY(m); if (m >= 0) this.furnish(m); } } else if (was) { if (n < 0) this.home(); else if (n !== this.n || !this.keeps?.(this.floors[n])) this.stand(n, true); } return height(F);      // whoever is on his way comes to the floor he asked for, wherever it is now
  }

  // ── the ride: the cabin goes, and whoever stands in it goes with it ──
  go(n) { if (this.ride || n === this.n || n >= this.floors.length) return false; const from = this.y, to = floorY(n); if (n >= 0) this.furnish(n); this.ride = { n, from, to, t: 0, for: this.calm ? 0.3 : last(Math.abs(to - from)) }; this.leaf.visible = true; return true; }
  tick(dt) {                                                 // → "came" once, when it stops
    const r = this.ride; if (!r) return ""; r.t = Math.min(r.for, r.t + dt); const k = r.t / r.for, e = k * k * k * (k * (k * 6 - 15) + 10); this.set(r.from + (r.to - r.from) * e); if (r.t < r.for) return ""; this.ride = null; this.leaf.visible = false; this.n = r.n; if (r.n < 0) this.clear(); return "came";
  }
  set(y) { this.y = y; this.cab.position.y = y; }
  stand(n, again = false) { if (this.ride) { this.ride = null; this.leaf.visible = false; } if (n < 0) return this.home(); if (again || this.n !== n || !this.room) this.furnish(n); this.n = n; this.set(floorY(n)); }      // at once, with no ride
  home() { this.ride = null; this.leaf.visible = false; this.n = -1; this.set(0); this.clear(); }

  // ── the floor one stands on: its own boards, lamps and rail. What stands on it is things one builds with (build.js), its app's name and desks among them ──
  clear() { this.dress?.(null); if (!this.room) return; const keep = new Set(Object.values(this.mats)); this.room.traverse((o) => { if (!o.isMesh) return; o.geometry.dispose(); if (!keep.has(o.material)) { o.material.map?.dispose(); o.material.dispose(); } }); this.root.remove(this.room); this.room = null; }
  furnish(n) {
    this.clear(); const f = this.floors[n], y = floorY(n), h = new Heap(this.mats), room = this.room = new THREE.Group(); room.position.y = y;
    const inner = [[x0 + 0.1, z0 - 0.1], [x1 - 0.1, z0 - 0.1], [x1 - 0.1, z1 + 0.1], [x0 + 0.1, z1 + 0.1]]; h.flat("floor", inner, 0.004);
    for (let i = 0; i < 6; i++) for (const lz of [MZ - 6, MZ, MZ + 6]) { const lx = x0 + 5 + i * 5.1; h.tube("black", [lx, 7.6, lz], [lx, STOREY - 0.6, lz], 0.014, 4); h.tube("black", [lx, 7.3, lz], [lx, 7.7, lz], 0.42, 18, 0.1); h.tube("glow", [lx, 7.28, lz], [lx, 7.3, lz], 0.37, 16); }
    for (const p of [[[x0 + 0.25, z1 + 0.35], [x1 - 0.25, z1 + 0.35]], [[x0 + 0.35, z1 + 0.3], [x0 + 0.35, z0 - 0.3]]]) h.beam("birch", [p[0][0], 1.02, p[0][1]], [p[1][0], 1.02, p[1][1]], 0.08, 0.05);      // a rail to lean on, where one looks out
    room.add(h.done()); this.root.add(room); this.dress?.(f);
  }
  place(n) { const y = floorY(n); return n < 0 ? { at: [CAB.x - 2.4, 0, CAB.z], look: [CAB.x + 1, 1.5, CAB.z] } : { at: [51, y, -26], look: [36, y + 2.6, MZ] }; }      // where one stands when he has come out
}
