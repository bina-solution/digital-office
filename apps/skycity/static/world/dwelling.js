/* dwelling.js — where a person's DGO lives in the real world (DGO-4577): his building, his floor in it, and the room.

   The building is the map's own, cut open at the chosen floor. How the floor divides into rooms is NOT known, so the rooms here
   are a scheme on the building's own axis, and the screen says so. What was chosen stays on this device and is sent nowhere. */
import * as THREE from "three";
import { col } from "./kit.js";

const KEPT = "sky.home", STOREY = 3.2;
export const floorsOf = (h) => Math.max(1, Math.round(h / STOREY));
export function rooms(ring) {                                 // the outline on its longest wall's axis, in squares a room's size: those whose middle is inside
  let L = 0, a = 0, area = 0; ring.forEach(([x, z], i) => { const [u, v] = ring[(i + 1) % ring.length], d = Math.hypot(u - x, v - z); area += x * v - u * z; if (d > L) { L = d; a = Math.atan2(v - z, u - x); } });
  const c = Math.cos(a), s = Math.sin(a), P = ring.map(([x, z]) => [x * c + z * s, -x * s + z * c]), U = P.map((p) => p[0]), W = P.map((p) => p[1]), u0 = Math.min(...U), v0 = Math.min(...W), w = Math.max(...U) - u0, d = Math.max(...W) - v0, by = Math.max(4.2, Math.sqrt(Math.abs(area) / 2 / 110)), nu = Math.max(1, Math.round(w / by)), nv = Math.max(1, Math.round(d / by)), su = w / nu, sv = d / nv, at = [];
  const has = (x, y) => { let r = false; for (let i = 0; i < P.length; i++) { const [ax, ay] = P[i], [bx, by2] = P[(i + 1) % P.length]; if ((ay > y) !== (by2 > y) && x < (bx - ax) * (y - ay) / (by2 - ay) + ax) r = !r; } return r; };
  for (let j = 0; j < nv; j++) for (let i = 0; i < nu; i++) { const u = u0 + (i + 0.5) * su, v = v0 + (j + 0.5) * sv; if (has(u, v)) at.push({ i, j, x: u * c - v * s, z: u * s + v * c }); }
  if (!at.length) { const u = u0 + w / 2, v = v0 + d / 2; at.push({ i: 0, j: 0, x: u * c - v * s, z: u * s + v * c }); }
  return { at, su, sv, turn: -a, find: (x, z) => { const u = x * c + z * s, v = -x * s + z * c, i = Math.floor((u - u0) / su), j = Math.floor((v - v0) / sv); return at.findIndex((r) => r.i === i && r.j === j); } };
}

export class Dwelling {
  constructor(land, T, num) {
    Object.assign(this, { land, T, num, root: new THREE.Group(), b: null, floor: -1, room: -1, up: 0, time: 0, mark: null, kept: null }); land.scene.add(this.root); this.body = new THREE.Group(); this.beam = new THREE.Group(); this.root.add(this.body, this.beam);
    const lit = (o) => new THREE.MeshLambertMaterial(o); this.m = { wall: lit({ color: col([232, 226, 214]) }), mine: lit({ color: col("lime", 0.85), emissive: col("lime", 0.32) }), plate: lit({ color: col("pale", 0.95) }), part: lit({ color: col([244, 241, 234]) }), ghost: lit({ color: col([255, 255, 255]), transparent: true, opacity: 0.16, depthWrite: false, side: THREE.DoubleSide }), pick: lit({ color: col("lime"), emissive: col("lime", 0.25) }), line: new THREE.LineBasicMaterial({ color: col("lime") }), rim: new THREE.LineBasicMaterial({ color: col("olive") }), man: lit({ color: col("lime", 1.05) }), desk: lit({ color: col("pale", 0.8) }), dark: lit({ color: col("black") }), beam: new THREE.MeshBasicMaterial({ color: col("lime"), transparent: true, opacity: 0.32, depthWrite: false, fog: false }) };
    try { this.kept = JSON.parse(localStorage.getItem(KEPT) || "null"); } catch { this.kept = null; }
  }
  shape(ring) { const s = new THREE.Shape(ring.map(([x, z]) => new THREE.Vector2(x - this.cx, -(z - this.cz)))); return s; }
  prism(ring, y0, y1, m) { const g = new THREE.ExtrudeGeometry(this.shape(ring), { depth: Math.max(0.05, y1 - y0), bevelEnabled: false }); g.rotateX(-Math.PI / 2); g.translate(0, y0, 0); const o = new THREE.Mesh(g, m); this.body.add(o); return o; }
  box(m, x, y, z, w, h, d, turn = 0) { const o = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m); o.position.set(x, y + h / 2, z); o.rotation.y = turn; this.body.add(o); return o; }
  clear() { for (const o of [...this.body.children]) { this.body.remove(o); if (o.geometry) o.geometry.dispose(); o.traverse((c) => { if (c !== o && c.geometry) c.geometry.dispose(); }); } }

  // ── the map's own building steps aside while it is open here ──
  hide() { const { n, from, to } = this.b, p = n.homes && n.homes.geometry.attributes.position; if (!p || this.gone) return; this.gone = { n, from, was: p.array.slice(from * 3, to * 3) }; for (let i = from; i < to; i++) p.array[i * 3 + 1] = this.b.y - 3; p.needsUpdate = true; }
  give() { const g = this.gone; this.gone = null; if (!g || !g.n.homes || g.n.state === "gone") return; const p = g.n.homes.geometry.attributes.position; p.array.set(g.was, g.from * 3); p.needsUpdate = true; }

  choose(b) {
    this.leave(); this.b = b; this.floors = floorsOf(b.h); this.cx = b.ring.reduce((s, p) => s + p[0], 0) / b.ring.length; this.cz = b.ring.reduce((s, p) => s + p[1], 0) / b.ring.length; this.wide = Math.max(...b.ring.map(([x, z]) => Math.hypot(x - this.cx, z - this.cz))); this.floor = -1; this.room = -1; this.plan = rooms(b.ring); this.turn = this.land.side(this.cx, this.cz, this.wide, 0.82); this.body.position.set(this.cx, 0, this.cz); this.hide(); this.draw();
  }
  leave() { this.give(); this.clear(); this.b = null; this.floor = this.room = -1; }
  toFloor(k) { if (!this.b) return; const f = Math.max(0, Math.min(this.floors - 1, k)); if (f !== this.floor) { this.floor = f; this.room = -1; this.draw(); } }
  y(f = this.floor) { return this.b.y + f * this.b.h / this.floors; }
  draw() {
    this.clear(); const { ring, y, h } = this.b, top = y + h; const edge = (o) => { const e = new THREE.LineSegments(new THREE.EdgesGeometry(o.geometry, 20), this.m.line); this.body.add(e); };
    if (this.floor < 0) { edge(this.prism(ring, y - 1, top, this.m.mine)); for (let f = 1; f < this.floors; f++) this.loop(ring, this.y(f), this.m.rim); return; }
    const at = this.y(), next = this.y(this.floor + 1); if (this.floor) this.prism(ring, y - 1, at, this.m.wall); if (next < top - 0.5) { const g = this.prism(ring, next, top, this.m.ghost); g.renderOrder = 4; edge(g); }
    const plate = new THREE.Mesh(new THREE.ShapeGeometry(this.shape(ring)), this.m.plate); plate.rotation.x = -Math.PI / 2; plate.position.y = at + 0.06; this.body.add(plate); this.loop(ring, at + 0.1);
    ring.forEach(([x, z], i) => { const [u, v] = ring[(i + 1) % ring.length], L = Math.hypot(u - x, v - z); if (L > 0.3) this.box(this.m.part, (x + u) / 2 - this.cx, at + 0.06, (z + v) / 2 - this.cz, L, 1.25, 0.24, -Math.atan2(v - z, u - x)); });
    const { at: R, su, sv, turn } = this.plan, has = new Set(R.map((r) => r.i + "," + r.j)), c = Math.cos(-turn), s = Math.sin(-turn), wall = (r, du, dv, along) => { const len = (along ? su : sv), leaf = Math.max(0.3, (len - 1) / 2); for (const e of [-1, 1]) { const q = e * (len - leaf) / 2, u = du + (along ? q : 0), v = dv + (along ? 0 : q); this.box(this.m.part, r.x + u * c - v * s - this.cx, at + 0.06, r.z + u * s + v * c - this.cz, along ? leaf : 0.1, 1.1, along ? 0.1 : leaf, turn); } };
    for (const r of R) { if (has.has(r.i + 1 + "," + r.j)) wall(r, su / 2, 0, false); if (has.has(r.i + "," + (r.j + 1))) wall(r, 0, sv / 2, true); }
    const r = R[this.room]; if (!r) return; this.box(this.m.pick, r.x - this.cx, at + 0.07, r.z - this.cz, su - 0.14, 0.05, sv - 0.14, turn); this.live(r, at + 0.12, turn);
  }
  live(r, y, turn) {                                          // Azaria at his desk, as he sits in the city above
    const g = new THREE.Group(), add = (geo, m, x, h, z, tilt = 0) => { const o = new THREE.Mesh(geo, m); o.position.set(x, h, z); o.rotation.x = tilt; g.add(o); }; add(new THREE.BoxGeometry(1.5, 0.06, 0.75), this.m.desk, 0, 0.74, -0.35); for (const x of [-0.68, 0.68]) add(new THREE.BoxGeometry(0.06, 0.72, 0.6), this.m.dark, x, 0.36, -0.35); add(new THREE.BoxGeometry(0.72, 0.42, 0.04), this.m.dark, 0, 1.06, -0.55);
    add(new THREE.CapsuleGeometry(0.17, 0.5, 6, 12), this.m.man, 0, 0.86, 0.42); add(new THREE.SphereGeometry(0.21, 20, 14), this.m.man, 0, 1.48, 0.4); for (const x of [-0.2, 0.2]) { add(new THREE.CapsuleGeometry(0.06, 0.42, 4, 8), this.m.man, x, 0.95, 0.12, 1.1); add(new THREE.CapsuleGeometry(0.075, 0.42, 4, 8), this.m.man, x * 0.6, 0.5, 0.2, 1.45); } g.position.set(r.x - this.cx, y, r.z - this.cz); g.rotation.y = turn; this.body.add(g);
  }
  loop(ring, y, m = this.m.line) { const g = new THREE.BufferGeometry().setFromPoints([...ring, ring[0]].map(([x, z]) => new THREE.Vector3(x - this.cx, y, z - this.cz))); this.body.add(new THREE.Line(g, m)); }

  touch(ray) {                                                // on the closed building a floor, on the open floor a room
    if (!this.b) return ""; if (this.floor < 0) return ""; const o = ray.ray.origin, d = ray.ray.direction, t = (this.y() + 0.1 - o.y) / d.y; if (t > 0) { const x = o.x + d.x * t, z = o.z + d.z * t, k = this.plan.find(x, z); if (k >= 0) { this.room = k; this.draw(); return "room"; } }
    const hit = ray.intersectObjects(this.body.children.filter((c) => c.isMesh), false)[0]; if (hit) { this.toFloor(Math.floor((hit.point.y - this.b.y) / (this.b.h / this.floors))); return "floor"; } return "";
  }
  lift() { return this.b ? this.up : 0; }
  view() {                                                    // the whole of it between the two edges of the screen, from high enough to see over its neighbours
    const c = this.land.cam, half = Math.tan(c.fov * Math.PI / 360) * Math.min(1, c.aspect), shut = this.floor < 0; return { x: this.cx, z: this.cz, dist: Math.max(38, this.wide / half * (shut ? 1.25 : 1.12) + this.b.h * 0.4, shut ? this.b.h * 2.1 : 0), yaw: this.turn, lean: shut ? 0.26 : 0.42 };
  }
  tick(dt) {
    this.time += dt; if (this.b && !this.b.n.homes && (this.tries = (this.tries || 0) + 1) % 30 === 0) { const b = this.land.near(this.cx, this.cz, 12); if (b) { Object.assign(this.b, { n: b.n, from: b.from, to: b.to }); this.hide(); } }      // the map came after him
    if (this.b) { const want = this.floor < 0 ? this.b.h * 0.4 : this.y() - this.b.y; this.up += (want - this.up) * Math.min(1, dt * 4); if (this.gone && this.gone.n.state === "gone") { this.gone = null; const b = this.land.near(this.cx, this.cz, 6); if (b) { Object.assign(this.b, { n: b.n, from: b.from, to: b.to }); this.hide(); } } } else this.up = 0;
    if (this.mark && this.beam.children[0]) { const o = this.beam.children[0], k = Math.max(0.5, this.land.dist / 260); o.scale.set(k, 1, k); this.m.beam.opacity = 0.26 + 0.1 * Math.sin(this.time * 2.2); }
  }

  // ── what is kept, here alone ──
  keep(name) { const r = this.plan.at[this.room]; this.save({ ring: this.b.ring.map((p) => p.map((v) => +v.toFixed(2))), y: this.b.y, h: this.b.h, guess: this.b.guess, floor: this.floor, room: this.room, x: r.x, z: r.z, name: name || "" }); }
  save(v) { this.kept = v; try { if (v) localStorage.setItem(KEPT, JSON.stringify(v)); else localStorage.removeItem(KEPT); } catch { /* a private window: it holds until it is closed */ } this.shine(); }
  shine() { for (const o of [...this.beam.children]) { this.beam.remove(o); o.geometry.dispose(); } const k = this.kept; this.mark = k ? { x: k.x, y: k.y + (k.floor + 0.5) * k.h / floorsOf(k.h), z: k.z } : null; if (!k) return; const g = new THREE.CylinderGeometry(0.5, 0.5, 600, 12, 1, true); g.translate(0, 300, 0); const o = new THREE.Mesh(g, this.m.beam); o.position.set(k.x, k.y + k.h, k.z); this.beam.add(o); }
  back() { const k = this.kept, c = [k.ring.reduce((s, p) => s + p[0], 0) / k.ring.length, k.ring.reduce((s, p) => s + p[1], 0) / k.ring.length], b = this.land.near(...c, 12) || { ring: k.ring, y: k.y, h: k.h, guess: k.guess, n: {}, from: 0, to: 0 }; this.choose(b); this.toFloor(Math.min(k.floor, this.floors - 1)); this.room = Math.max(0, this.plan.find(k.x, k.z)); this.draw(); }
}
