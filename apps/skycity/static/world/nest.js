/* nest.js — a person's own room, scanned by his phone, with his DGO standing in it (DGO-4580). scan.js does the measuring; this is
   what the phone gives it (WebXR: the floor under a finger, the camera's picture, the depth) and what is built out of it.
   The room is kept in this browser (IndexedDB) and is sent nowhere: no request in this file carries any of it. */
import * as THREE from "three";
import { Room, SIZES } from "./ar.js";
import { Scan, plan, sound, inside, nearest, again, to, from, CELL } from "./scan.js";

export const O = [0, 200, 0];                                 // where it stands in the world: closed on all sides, high over the reception, inside the circle where people are drawn

// ── kept here alone ──
const base = () => new Promise((ok, no) => { const r = indexedDB.open("sky", 1); r.onupgradeneeded = () => r.result.createObjectStore("room"); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
const ask = async (mode, does) => { const d = await base(); try { return await new Promise((ok, no) => { const t = d.transaction("room", mode), r = does(t.objectStore("room")); t.oncomplete = () => ok(r.result); t.onerror = t.onabort = () => no(t.error); }); } finally { d.close(); } };
export const kept = () => ask("readonly", (s) => s.get("mine")).then((v) => (v && v.v === 1 ? v : null)).catch(() => null);
export const keep = (room) => ask("readwrite", (s) => (room ? s.put(room, "mine") : s.delete("mine")));

// ── the room as it was seen ──
const SIDES = [[1, 0, 0, 0.86], [-1, 0, 0, 0.86], [0, 1, 0, 1], [0, -1, 0, 0.66], [0, 0, 1, 0.93], [0, 0, -1, 0.93]];
function picture(f) {
  const a = new Uint8Array(f.w * f.h * 4); for (let i = 0; i < f.w * f.h; i++) { a[i * 4] = f.rgb[i * 3]; a[i * 4 + 1] = f.rgb[i * 3 + 1]; a[i * 4 + 2] = f.rgb[i * 3 + 2]; a[i * 4 + 3] = 255; }
  const t = new THREE.DataTexture(a, f.w, f.h); t.colorSpace = THREE.SRGBColorSpace; t.magFilter = t.minFilter = THREE.LinearFilter; t.needsUpdate = true; return new THREE.MeshBasicMaterial({ map: t, side: THREE.DoubleSide });
}
export function build(room) {
  const g = new THREE.Group(), { ring, tall, faces, cells } = room, xs = ring.map((p) => p[0]), zs = ring.map((p) => p[1]), x0 = Math.min(...xs), z0 = Math.min(...zs), W = Math.max(...xs) - x0, D = Math.max(...zs) - z0;
  for (const f of faces) {
    let geo; if (f.kind === "wall") { const [a, b] = [ring[f.i], ring[(f.i + 1) % ring.length]]; geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute([a[0], 0, a[1], b[0], 0, b[1], b[0], tall, b[1], a[0], tall, a[1]], 3)); geo.setAttribute("uv", new THREE.Float32BufferAttribute([0, 0, 1, 0, 1, 1, 0, 1], 2)); geo.setIndex([0, 1, 2, 0, 2, 3]); }
    else { geo = new THREE.ShapeGeometry(new THREE.Shape(ring.map(([x, z]) => new THREE.Vector2(x, z)))); const p = geo.attributes.position, uv = geo.attributes.uv; for (let i = 0; i < p.count; i++) { const x = p.getX(i), z = p.getY(i); p.setXYZ(i, x, f.kind === "floor" ? 0 : tall, z); uv.setXY(i, (x - x0) / W, (z - z0) / D); } }
    const m = new THREE.Mesh(geo, picture(f)); m.name = f.kind; g.add(m);
  }
  // what stands in it: only the sides of a cube that can be seen
  const { xyz, rgb } = cells, key = (x, y, z) => (x + 512) * 1048576 + (y + 8) * 1024 + z + 512, has = new Set(), pos = [], tint = [], idx = [], c = new THREE.Color(); for (let i = 0; i < xyz.length; i += 3) has.add(key(xyz[i], xyz[i + 1], xyz[i + 2]));
  for (let i = 0; i < xyz.length; i += 3) for (const [dx, dy, dz, lit] of SIDES) {
    const x = xyz[i], y = xyz[i + 1], z = xyz[i + 2]; if (has.has(key(x + dx, y + dy, z + dz))) continue; const n = pos.length / 3, at = [x + 0.5 + dx / 2, y + 0.5 + dy / 2, z + 0.5 + dz / 2], u = dx ? [0, 1, 0] : [1, 0, 0], v = dz ? [0, 1, 0] : [0, 0, 1]; c.setRGB(rgb[i] / 255 * lit, rgb[i + 1] / 255 * lit, rgb[i + 2] / 255 * lit, THREE.SRGBColorSpace);
    for (const [p, q] of [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]]) { for (let k = 0; k < 3; k++) pos.push((at[k] + u[k] * p + v[k] * q) * CELL); tint.push(c.r, c.g, c.b); } idx.push(n, n + 1, n + 2, n, n + 2, n + 3);
  }
  if (pos.length) { const geo = new THREE.BufferGeometry(); geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setAttribute("color", new THREE.Float32BufferAttribute(tint, 3)); geo.setIndex(idx); const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ vertexColors: true, side: THREE.DoubleSide })); m.name = "things"; g.add(m); }
  return g;
}
// where one can stand in it: the spots with the most room round them; Azaria by his DGO, and whoever comes in a few steps from both
export function stand(room) {
  const { ring, cells: { xyz }, spot } = room, xs = ring.map((p) => p[0]), zs = ring.map((p) => p[1]), full = new Set(); for (let i = 0; i < xyz.length; i += 3) { const y = xyz[i + 1] * CELL; if (y > 0.12 && y < 1.75) full.add(Math.floor(xyz[i] * CELL / 0.25) + "," + Math.floor(xyz[i + 2] * CELL / 0.25)); }
  const put = [...full].map((k) => k.split(",").map((v) => (+v + 0.5) * 0.25)), all = []; for (let x = Math.min(...xs) + 0.15; x < Math.max(...xs); x += 0.25) for (let z = Math.min(...zs) + 0.15; z < Math.max(...zs); z += 0.25) { if (!inside(ring, x, z, 0.3)) continue; let free = 1.2; for (const [u, v] of put) free = Math.min(free, Math.hypot(u - x, v - z) - 0.12); all.push({ x, z, free }); }
  if (!all.length) all.push({ x: ring.reduce((s, p) => s + p[0], 0) / ring.length, z: ring.reduce((s, p) => s + p[1], 0) / ring.length, free: 0.3 });
  const far = (a, b) => Math.hypot(a.x - b.x, a.z - b.z), clear = all.filter((a) => a.free > 0.36), at = clear.length > 1 ? clear : all, mid = { x: (Math.min(...xs) + Math.max(...xs)) / 2, z: (Math.min(...zs) + Math.max(...zs)) / 2 }, s = spot ? { x: spot[0], z: spot[2] } : mid; let him = at[0], you = at.at(-1), top = -1e9;
  for (const h of at) { const by = far(h, s); if (by < 0.55 || by > 2) continue; for (const y of at) {           // both are seen at once on a narrow screen: not too near, and he is beside the DGO, not before it
    const d = far(y, h), e = far(y, s); if (d < 0.8) continue; const t = Math.abs(Math.atan2(h.x - y.x, h.z - y.z) - Math.atan2(s.x - y.x, s.z - y.z)), score = 2 * Math.min(d, 2.6) + 1.2 * Math.min(e, 2.6) - 2 * Math.max(0, d - 3.2) - 2 * Math.max(0, e - 3.4) - 8 * Math.abs(Math.min(t, 2 * Math.PI - t) - 0.36) - 1.2 * Math.max(0, by - 0.8) + 0.5 * Math.min(h.free, y.free, 0.6); if (score > top) { top = score; him = h; you = y; } } }
  return { him, you, blocks: put };
}
export function floor(ground, room) {                         // his walls stop a person, and so does what stands in the room; the floor is there and only there
  const [x, y, z] = O, was = ground.walls.length, { blocks } = stand(room); ground.line([...room.ring, room.ring[0]].map((p) => [p[0] + x, p[1] + z]), y - 1, y + 4, 0.02); for (const [u, v] of blocks) ground.block(u + x, v + z, 0.25, 0.25, y, y + 1.8);
  const mine = ground.walls.splice(was), is = (u, v, h) => (h > y - 5 && inside(room.ring, u - x, v - z) ? y : null); ground.walls.push(...mine); ground.floor(is); return () => { ground.walls = ground.walls.filter((w) => !mine.includes(w)); ground.floors = ground.floors.filter((f) => f !== is); };
}

// the DGO on his shelf: the hall and its people as they are now, as many times smaller as he chose
export function small(room, hall, crew, floorOf, label) {
  if (!room.spot) return null; const g = new THREE.Group(), K = SIZES[Math.min(room.size ?? 0, SIZES.length - 2)], people = crew.small(), copy = hall.clone(); copy.traverse((o) => { if (o.isMesh && o.name === "floor") o.material = floorOf; }); const all = new THREE.Group(); all.add(copy, people.root); all.position.set(6, K > 100 ? 0.4 : 0, -6); g.add(all);
  const [x, y, z] = room.spot, { xyz } = room.cells; let on = y; for (let i = 0; i < xyz.length; i += 3) { const h = (xyz[i + 1] + 1) * CELL; if (h > on && h < y + 0.17 && Math.abs((xyz[i] + 0.5) * CELL - x) < 0.3 && Math.abs((xyz[i + 2] + 0.5) * CELL - z) < 0.3) on = h; }      // on the shelf as it was drawn, not inside it
  g.scale.setScalar(1 / K); g.position.set(x, on, z); g.rotation.y = Math.atan2(room.face[0], room.face[1]); label.position.set(x, on + 12 / K + 0.1, z); const free = () => { for (const o of [label.geometry, label.material.map, label.material, floorOf]) o.dispose(); }; return { root: g, label, free, at: [x, on + 0.05, z], sync(me) { people.sync(); label.rotation.y = Math.atan2(me.x - O[0] - x, me.z - O[2] - z); } };
}

// ── the phone comes back to a room it knows: the floor, two corners of the wall by the DGO, and the DGO is where it was ──
export class Return extends Room {
  constructor(o) { super(o); this.room = o.room; this.onTwo = o.onTwo; this.two = []; }
  enter(overlay) { this.redo(); this.anew = false; return super.enter(overlay); }
  redo() { this.two = []; this.placed = false; }
  over() { this.ring.geometry.dispose(); this.ring.material.dispose(); }
  place() {
    if (this.anew || this.placed) return super.place(); if (!this.found || !this.seen || !this.eyeAt) return; this.two.push(this.found.toArray()); if (this.two.length < 3) return this.onTwo(this.two.length);
    const [low, a, b] = this.two, f = again(this.room, low[1], a, b, this.eyeAt); this.two = []; if (!f) return this.onTwo(0); const { spot, face, size } = this.room; this.hit.fromArray(to(f, ...spot)); const [x, , z] = to({ ...f, x: 0, y: 0, z: 0 }, face[0], 0, face[1]); this.yaw = Math.atan2(x, z); this.size = size; this.placed = true; this.set(); this.onPlaced(true);
  }
}

// ── the phone goes round the room ──
const STILL = 0.9;                                            // turning faster than this (radians a second) smears the picture
export class Survey extends Room {
  constructor(o) { super(o); this.onStep = o.onStep; const line = new THREE.Line(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: "white", depthTest: false })); line.renderOrder = 9; line.frustumCulled = false; this.line = line; }
  async enter(overlay) {
    Object.assign(this, { step: "ground", low: 0, corners: [], scan: null, frame: null, turned: null, n: 0, raised: false, fast: 0, depthAt: null, camAt: null, blind: 0, wrong: false }); this.draw(); this.rig.add(this.line);
    await super.enter(overlay, { optionalFeatures: ["dom-overlay", "depth-sensing", "camera-access"], depthSensing: { usagePreference: ["cpu-optimized"], dataFormatPreference: ["luminance-alpha", "float32"] } }); this.onStep(this);
  }
  over() { this.rig.remove(this.line); for (const o of [this.line, this.quad, this.ring]) if (o) { o.geometry.dispose(); o.material.dispose(); } if (this.rt) this.rt.dispose(); this.rt = this.quad = null; }
  place() {
    if (this.step === "shelf") return super.place(); if (!this.found || !this.seen) return; if (this.step === "ground") { this.low = this.found.y; this.step = "corners"; return this.onStep(this); } if (this.step !== "corners") return; const p = [this.found.x, this.low, this.found.z], first = this.corners[0]; if (this.corners.length > 2 && Math.hypot(p[0] - first[0], p[2] - first[2]) < 0.3) return this.next();
    if (this.corners.some((q) => Math.hypot(p[0] - q[0], p[2] - q[2]) < 0.25)) return; this.wrong = false; this.corners.push(p); this.draw(); this.onStep(this);
  }
  undo() { if (this.step === "corners") { this.wrong = false; this.corners.pop(); this.draw(); this.onStep(this); } }
  next() {
    if (this.step === "corners") { if (this.corners.length < 3) return; const p = plan(this.corners, this.low); this.wrong = !sound(p.ring); if (this.wrong) return this.onStep(this); this.frame = p.frame; this.scan = new Scan(p.ring); this.step = "look"; this.corners = p.ring.map(([x, z]) => to(p.frame, x, 0, z)); this.draw(); }
    else if (this.step === "look") { this.step = "shelf"; this.line.visible = false; }
    this.onStep(this);
  }
  draw(live) { const p = [...this.corners]; if (this.step !== "corners" && p.length) p.push(p[0]); else if (live && p.length) p.push(live); this.line.visible = p.length > 1; if (p.length > 1) { this.line.geometry.dispose(); this.line.geometry = new THREE.BufferGeometry().setFromPoints(p.map((q) => new THREE.Vector3(q[0], q[1] + 0.01, q[2]))); } }
  get length() { const a = this.corners.at(-1), b = this.found; return this.step === "corners" && a && b ? Math.hypot(b.x - a[0], b.z - a[2]) : 0; }
  tick(xr) {
    super.tick(xr); if (!this.on || !xr) return; this.n++; this.ring.visible = !!this.seen && (this.step === "ground" || this.step === "corners" || (this.step === "shelf" && !this.placed));
    if (this.step === "corners" && this.n % 6 === 0) { this.draw(this.found && [this.found.x, this.low, this.found.z]); this.onStep(this); } if (this.step === "look") this.gaze(xr);
  }
  gaze(xr) {                                                  // a look every sixth picture, when the hand is still
    const p = xr.getViewerPose(this.gl.xr.getReferenceSpace()), v = p && p.views[0]; if (!v) return; const m = v.transform.matrix, now = performance.now(), was = this.turned, ahead = [m[8], m[9], m[10]]; this.turned = { ahead, now };
    if (was) { const a = Math.acos(Math.max(-1, Math.min(1, ahead[0] * was.ahead[0] + ahead[1] * was.ahead[1] + ahead[2] * was.ahead[2]))) / Math.max(1e-3, (now - was.now) / 1000); this.fast += (a - this.fast) * 0.3; } if (this.n % 6) return; if (this.fast > STILL) return void this.onStep(this);
    const depth = this.deep(xr, v); this.blind = depth ? 0 : this.blind + 1; if (!depth && (this.depthAt || ((this.session.enabledFeatures || []).includes("depth-sensing") && this.blind < 40))) return;      // the sensor missed this one: without it the sofa would be painted on the wall
    const color = this.see(v), f = this.frame, turn = (x, y, z) => { const [a, , c] = from({ ...f, x: 0, y: 0, z: 0 }, x, y, z); return [a, y, c]; }, o = from(f, m[12], m[13], m[14]), P = [...turn(m[0], m[1], m[2]), 0, ...turn(m[4], m[5], m[6]), 0, ...turn(m[8], m[9], m[10]), 0, ...o, 1];
    this.scan.look(P, v.projectionMatrix, depth, color, color ? [color.w, color.h] : [90, 160]); if (!this.raised && this.scan.looks >= 14) { const h = this.scan.ceiling(); if (h || this.scan.looks > 60) { this.raised = true; if (h) this.scan.raise(h); } } this.onStep(this);
  }
  deep(xr, v) {                                               // the sensor's own numbers, read as the standard says; a phone without them gives null
    if (!xr.getDepthInformation) return null; let d; try { d = xr.getDepthInformation(v); } catch { return null; } if (!d || !d.data) return null; const float = this.session.depthDataFormat === "float32", a = float ? new Float32Array(d.data) : new Uint16Array(d.data), m = d.normDepthBufferFromNormView.matrix, k = d.rawValueToMeters, w = d.width, h = d.height; this.depthAt = [w, h];
    return (x, y) => { const c = Math.min(w - 1, Math.max(0, Math.floor((m[0] * x + m[4] * y + m[12]) * w))), r = Math.min(h - 1, Math.max(0, Math.floor((m[1] * x + m[5] * y + m[13]) * h))); return a[r * w + c] * k; };
  }
  see(v) {                                                    // the camera's picture, made small on the graphics card and read back
    if (!v.camera || !this.gl.xr.getCameraTexture) return null; const tex = this.gl.xr.getCameraTexture(v.camera); if (!tex) return null; const gl = this.gl, tall = v.projectionMatrix[0] > v.projectionMatrix[5], w = tall ? 108 : 192, h = tall ? 192 : 108; this.camAt = [w, h];
    if (!this.rt || this.rt.width !== w) { if (this.rt) this.rt.dispose(); this.rt = new THREE.WebGLRenderTarget(w, h, { depthBuffer: false }); this.data = new Uint8Array(w * h * 4); }
    if (!this.quad) { this.quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), new THREE.ShaderMaterial({ uniforms: { t: { value: null } }, depthTest: false, depthWrite: false, vertexShader: "varying vec2 u; void main(){ u = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }", fragmentShader: "uniform sampler2D t; varying vec2 u; void main(){ gl_FragColor = vec4(texture2D(t, u).rgb, 1.0); }" })); this.quad.frustumCulled = false; this.flat = new THREE.Scene(); this.flat.add(this.quad); this.eye = new THREE.Camera(); }
    this.quad.material.uniforms.t.value = tex; const was = gl.getRenderTarget(); gl.xr.enabled = false; gl.setRenderTarget(this.rt); gl.render(this.flat, this.eye); gl.readRenderTargetPixels(this.rt, 0, 0, w, h, this.data); gl.setRenderTarget(was); gl.xr.enabled = true; return { w, h, data: this.data };
  }
  result() {                                                  // the room, with the DGO where it was put: its spot, the wall beside it, and which way it looks
    if (!this.scan) return null; const r = this.scan.done(), f = this.frame; if (this.placed) { r.spot = from(f, ...this.hit.toArray()); r.by = nearest(r.ring, r.spot[0], r.spot[2]); const [x, , z] = from({ ...f, x: 0, y: 0, z: 0 }, Math.sin(this.yaw), 0, Math.cos(this.yaw)); r.face = [x, z]; r.size = this.size; } return r;
  }
}

// ── what is said at every step of the scan, and the button that ends the step ──
export const steps = (T, N) => ({
  ground: () => [T("מכוונים את העיגול לרצפה, ונוגעים. הסריקה נשמרת במכשיר הזה בלבד.", "Point the ring at the floor, and touch. The scan stays on this device alone.")],
  corners: (s) => [s.wrong ? T("הפינות האלה לא סוגרות חדר. מוחקים את האחרונה וממשיכים לפי הסדר.", "These corners do not close a room. Remove the last one and go on in order.") : s.corners.length ? T(`${N(+s.length.toFixed(2))} מ׳. ממשיכים לפינה הבאה, לאורך הקירות`, `${N(+s.length.toFixed(2))} m. On to the next corner, along the walls`) : T("עכשיו לפינה שבין שני קירות, בכל גובה, ונוגעים", "Now at a corner between two walls, at any height, and touch"), s.corners.length > 2 && T("הקפתי את החדר", "That is the whole room")],
  look: (s) => [s.fast > 0.9 ? T("לאט יותר, כדי שהתמונה תהיה חדה", "Slower, so that the picture is sharp") : s.scan.looks > 8 && !s.camAt ? s.depthAt ? T("הטלפון לא נותן את תמונת המצלמה: נשמרים המידות והרהיטים, בלי הצבעים", "This phone does not give the camera's picture: the measures and the furniture are kept, without colours") : T("הטלפון לא נותן תמונה ועומק: נשמרות המידות בלבד", "This phone gives neither picture nor depth: only the measures are kept") : T(`מסתובבים לאט ומראים קירות ורהיטים: ${N(Math.round(s.scan.seen() * 100))}%`, `Turn slowly and show the walls and the furniture: ${N(Math.round(s.scan.seen() * 100))}%`), T("זה מספיק", "That is enough")],
  shelf: (s) => [T("נוגעים במקום שבו הלשכה תעמוד: מדף, שולחן או רצפה", "Touch where your DGO will stand: a shelf, a table or the floor"), s.placed && T("לשמור", "Keep it")]
});
