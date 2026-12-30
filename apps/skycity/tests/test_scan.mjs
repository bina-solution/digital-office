// A room measured by a phone, with a pretended camera and depth sensor in a pretended room: node tests/test_scan.mjs
import assert from "node:assert/strict";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const at = dirname(fileURLToPath(import.meta.url)), { Scan, plan, sound, area, inside, lay, again, to, from, square, nearest, CELL } = await import(process.env.SCAN || join(at, "../static/world/scan.js"));
let n = 7; const rnd = () => (n = (n * 16807) % 2147483647) / 2147483647, off = (k) => (rnd() - 0.5) * 2 * k, near = (a, b, e, why) => assert.ok(Math.abs(a - b) <= e, `${why}: ${a} against ${b}`);

// ── the pretended room: an L, standing askew in the phone's world, 2.71 m high, with a bed and a shelf in it ──
const REAL = [[0, 0], [4.2, 0], [4.2, 3.4], [2.6, 3.4], [2.6, 2.2], [0, 2.2]], TALL = 2.71, turn = 0.7, W = { c: Math.cos(turn), s: Math.sin(turn), x: 3, y: -1.35, z: -2 };
const BOXES = [{ a: [0.1, 0, 0.1], b: [2, 0.55, 1.1], rgb: [180, 40, 40] }, { a: [3.9, 0.9, 1.2], b: [4.2, 1.3, 2.4], rgb: [40, 70, 190] }], paint = (k, p) => (k === "floor" ? [150, 110, 70] : k === "ceiling" ? [240, 240, 236] : k === 1 && p[2] > 0.5 && p[2] < 0.9 && p[1] > 1.4 && p[1] < 2.2 ? [250, 210, 40] : [205, 214, 200]);
const walls = new Scan(REAL, TALL);
function cast(o, d) {                                          // what is really there along a ray
  const h = walls.hit(o, d); let t = h.t, rgb = null; for (const b of BOXES) { let lo = 0, hi = 1e9; for (let k = 0; k < 3; k++) { const p = (b.a[k] - o[k]) / d[k], q = (b.b[k] - o[k]) / d[k]; lo = Math.max(lo, Math.min(p, q)); hi = Math.min(hi, Math.max(p, q)); } if (lo < hi && lo > 0.05 && lo < t) { t = lo; rgb = b.rgb; } }
  const p = [0, 1, 2].map((k) => o[k] + d[k] * t); return { t, rgb: rgb || paint(h.f.kind === "wall" ? h.f.i : h.f.kind, p) };
}
// ── the corners, as a hand touches them: up to 4 cm off, and in the phone's world ──
const touched = REAL.map(([x, z]) => { const p = to(W, x, 0, z); return [p[0] + off(0.04), p[1] + rnd() * 1.8, p[2] + off(0.04)]; }), P = plan(touched, W.y + off(0.01));      // at any height: a bed hides the floor's corner
near(area(P.ring), area(REAL), 0.45, "the room's area"); for (const [i, [x, z]] of P.ring.entries()) { near(x, REAL[i][0], 0.08, "corner " + i); near(z, REAL[i][1], 0.08, "corner " + i); }
P.ring.forEach((p, i) => { const a = P.ring[(i + 1) % 6], b = P.ring[(i + 2) % 6], u = [a[0] - p[0], a[1] - p[1]], v = [b[0] - a[0], b[1] - a[1]]; near((u[0] * v[0] + u[1] * v[1]) / Math.hypot(...u) / Math.hypot(...v), 0, 1e-6, "a right angle"); });
const slant = square([[0, 0], [4, 0], [4, 3], [2, 4.6], [0, 3]]); near(slant[3][1], 4.6, 0.05, "a wall that is meant to be slanted stays so"); near(slant[3][0], 2, 0.05, "slanted");
const back = plan([...touched].reverse(), W.y); assert.ok(area(back.ring) > 0, "touched the other way round"); near(area(back.ring), area(P.ring), 0.05, "the same room");

// ── he looks round: 56 looks from two places, a depth that errs by a hundredth and does not know here and there ──
const s = new Scan(P.ring), tan = Math.tan(0.6), asp = 9 / 16, proj = [1 / (tan * asp), 0, 0, 0, 0, 1 / tan, 0, 0, 0, 0, -1, -1, 0, 0, -0.2, 0];
const pose = (e, yaw, tip) => { const c = Math.cos(yaw), q = Math.sin(yaw), u = Math.cos(tip), v = Math.sin(tip); return [c, 0, -q, 0, q * v, u, c * v, 0, q * u, -v, c * u, 0, ...e, 1]; };
function look(e, yaw, tip) {                                   // e, yaw in the real room; what the phone reports is in its own world, and it is read in the plan's frame
  const m = pose(e, yaw, tip), w = 90, h = 160, D = new Float32Array(w * h), data = new Uint8Array(w * h * 4); for (let j = 0; j < h; j++) for (let i = 0; i < w; i++) { const x = (2 * (i + 0.5) / w - 1) * tan * asp, y = (1 - 2 * (j + 0.5) / h) * tan, c = cast(e, [m[0] * x + m[4] * y - m[8], m[1] * x + m[5] * y - m[9], m[2] * x + m[6] * y - m[10]]); D[j * w + i] = rnd() < 0.04 ? 0 : c.t * (1 + off(0.012)); const k = ((h - 1 - j) * w + i) * 4; for (let q = 0; q < 3; q++) data[k + q] = Math.max(0, Math.min(255, c.rgb[q] + off(6))); data[k + 3] = 255; }
  const g = from(P.frame, ...to(W, ...e)), t = Math.atan2(P.frame.s, P.frame.c) - turn, my = pose(g, yaw + t, tip); return s.look(my, proj, (u, v) => D[Math.min(h - 1, Math.floor(v * h)) * w + Math.min(w - 1, Math.floor(u * w))], { w, h, data }, [90, 160]);
}
for (let k = 0; k < 10; k++) look([2.9, 1.5, 1.4], k * 0.63, 0.5); near(s.ceiling(), TALL, 0.05, "the ceiling"); const had = s.seen(); assert.ok(had > 0.1); s.raise(s.ceiling()); assert.ok(s.seen() > had * 0.9, `what was painted before the ceiling was found stays: ${had} → ${s.seen()}`); let laid = 0;
for (let k = 0; k < 24; k++) laid += look([2.9, 1.5, 1.4], k * 0.5236, [0.25, -0.35, -0.75, 0.6][k % 4]); for (let k = 0; k < 22; k++) laid += look([2.4, 1.45, 1.6], k * 0.571, [-0.2, -0.6, 0.3][k % 3]);
assert.ok(laid > 1e5, "pictures laid on the walls: " + laid); assert.ok(s.seen() > 0.6, "seen " + s.seen());

const r = s.done(), tint = (i, a, b) => { const f = r.faces[i], k = (Math.min(f.h - 1, Math.floor(b * f.h)) * f.w + Math.min(f.w - 1, Math.floor(a * f.w))) * 3; return [...f.rgb.slice(k, k + 3)]; }, like = (a, b, why) => assert.ok(Math.hypot(...a.map((v, i) => v - b[i])) < 30, `${why}: ${a} against ${b}`);
like(tint(0, 0.75, 0.3), [150, 110, 70], "the floor"); like(tint(1, 0.6, 0.4), [240, 240, 236], "the ceiling"); like(tint(3, 0.7 / 3.4, 1.8 / TALL), [250, 210, 40], "the picture on the wall is where it hangs"); like(tint(3, 0.35, 0.75), [205, 214, 200], "the wall beside it");
const { xyz, rgb } = r.cells, dots = xyz.length / 3; assert.ok(dots > 1200, "cubes: " + dots); let on = 0, red = 0; for (let i = 0; i < dots; i++) { const p = [0, 1, 2].map((k) => (xyz[i * 3 + k] + 0.5) * CELL), out = Math.min(...BOXES.map((b) => Math.hypot(...p.map((v, k) => Math.max(b.a[k] - v, 0, v - b.b[k]))))); if (out < 0.12) on++; if (p[0] < 2 && rgb[i * 3] > 130 && rgb[i * 3 + 1] < 90) red++; }
assert.ok(on / dots > 0.97, `cubes that are furniture: ${on} of ${dots}`); assert.ok(red > 400, "the bed is red: " + red); assert.ok(r.faces.every((f) => f.rgb.length === f.w * f.h * 3) && xyz.length === rgb.length);

// ── tomorrow: the phone's world begins elsewhere, and two corners of one wall bring the shelf back ──
r.by = nearest(r.ring, 4.0, 1.8); assert.equal(r.by, 1, "the shelf's own wall"); const shelf = [4.02, 1.3, 1.8], T2 = { c: Math.cos(-2.1), s: Math.sin(-2.1), x: -7, y: 0.4, z: 5 }, say = (i) => { const p = to(T2, REAL[i][0], 0, REAL[i][1]); return [p[0] + off(0.03), p[1] + rnd() * 1.6, p[2] + off(0.03)]; }, eye = to(T2, 2.8, 1.5, 1.5);
for (const [a, b] of [[1, 2], [2, 1]]) { const f = again(r, T2.y, say(a), say(b), eye); assert.ok(f, "the wall is known"); const now = to(f, ...shelf), was = to(T2, ...shelf); assert.ok(Math.hypot(now[0] - was[0], now[1] - was[1], now[2] - was[2]) < 0.09, `the shelf is back in its place, touched ${a},${b}: ${Math.hypot(now[0] - was[0], now[2] - was[2]).toFixed(3)} m`); }
// he stands in the other leg of the L, on the far side of that wall's line, and it still does not come back mirrored
for (const [a, b] of [[3, 4], [4, 3]]) { const l = { ...r, by: 3 }, spot = [2.8, 0.9, 2.9], f = again(l, T2.y, say(a), say(b), to(T2, 1, 1.5, 1.7)), now = to(f, ...spot), was = to(T2, ...spot); assert.ok(Math.hypot(now[0] - was[0], now[2] - was[2]) < 0.15, `the notch wall, touched ${a},${b}: ${Math.hypot(now[0] - was[0], now[2] - was[2]).toFixed(2)} m`); }
assert.ok(sound(r.ring) && !sound([[0, 0], [3, 0], [0, 3], [3, 3]]) && !sound([[0, 0], [2, 0], [4, 0.02]]), "corners out of order, or in one line, are no room");
assert.equal(again(r, T2.y, say(0), say(5), eye), null, "another wall is not taken for it"); assert.ok(inside(r.ring, 1, 1) && !inside(r.ring, 1, 3));

// ── where one stands in it: on the floor, clear of the bed, a few steps from Azaria, and the DGO on its shelf is not behind him ──
const { mkdtempSync, readFileSync, writeFileSync, rmSync } = await import("node:fs"), { tmpdir } = await import("node:os"), { pathToFileURL } = await import("node:url"), W3 = join(at, "../static"), dir = mkdtempSync(join(tmpdir(), "scan-")); globalThis.window = globalThis;
try {
  const three = pathToFileURL(join(W3, "vendor/three.min.js")).href; for (const f of ["scan", "ar", "nest"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(W3, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const N = await import(join(dir, "nest.mjs")); r.spot = shelf; r.face = [-1, 0]; r.size = 0; const { him, you } = N.stand(r), bed = BOXES[0], out = (p) => Math.hypot(Math.max(bed.a[0] - p.x, 0, p.x - bed.b[0]), Math.max(bed.a[2] - p.z, 0, p.z - bed.b[2])), t = Math.abs(Math.atan2(him.x - you.x, him.z - you.z) - Math.atan2(shelf[0] - you.x, shelf[2] - you.z));
  for (const p of [him, you]) assert.ok(inside(r.ring, p.x, p.z, 0.25) && out(p) > 0.15, "on the floor and off the bed: " + JSON.stringify(p)); assert.ok(Math.hypot(him.x - shelf[0], him.z - shelf[2]) < 1.5, "Azaria is by his DGO"); assert.ok(Math.hypot(him.x - you.x, him.z - you.z) > 1.4, "a few steps between them"); assert.ok(Math.min(t, 6.283 - t) > 0.2 && Math.min(t, 6.283 - t) < 0.8, "both are seen: " + t);
  // built: every wall has its own picture, a cube draws only the sides that can be seen, and nothing leaves the room
  const g = N.build(r), by = Object.groupBy(g.children, (o) => o.name); assert.equal(by.wall.length, 6); const things = by.things[0].geometry; assert.ok(things.index.count / 6 < dots * 3.2, "sides: " + things.index.count / 6); things.computeBoundingBox(); assert.ok(things.boundingBox.min.y >= 0 && things.boundingBox.max.y < 1.6, JSON.stringify(things.boundingBox));
  const wall = by.wall[1].geometry.attributes, tex = by.wall[1].material.map.image; assert.deepEqual([wall.uv.getY(0), wall.position.getY(0), tex.height], [0, 0, r.faces[3].h], "the first row of a picture is the floor's");
  // the steps of the screen, touched one after the other: the floor, corners, a wrong order refused, and a sensor that misses paints nothing
  const three3 = await import(three), said = [], S = new N.Survey({ gl: { xr: { getReferenceSpace: () => null } }, scene: new three3.Scene(), cam: new three3.PerspectiveCamera(), onStep: (x) => said.push(x.step + (x.wrong ? "!" : "")), onStart() {}, onEnd() {}, onPlaced() {} }); Object.assign(S, { step: "ground", corners: [], wrong: false, blind: 0, depthAt: null, camAt: null, on: true, seen: true, n: 0 });
  const touch = (x, y, z) => { S.found = new three3.Vector3(x, y, z); S.place(); }; touch(1, -1.3, 1); assert.equal(S.low, -1.3); for (const [x, z] of [[0, 0], [3, 0], [0, 3], [3, 3]]) touch(x, 0.4, z); S.next(); assert.equal(said.at(-1), "corners!", "a crossed plan is refused"); S.undo(); S.undo(); assert.ok(!S.wrong); touch(3, 0.2, 3); touch(3.05, 1, 3.05); touch(0, 1.1, 3); assert.equal(S.corners.length, 4, "the same corner twice is one"); S.next(); assert.equal(S.step, "look"); near(area(S.scan.ring), 9, 0.3, "the plan");
  const view = { transform: { matrix: pose([1.5, 0.2, 1.5], 0.4, 0) }, projectionMatrix: proj, camera: {} }, xr = { getViewerPose: () => ({ views: [view] }), getDepthInformation: () => null }; S.session = { enabledFeatures: ["depth-sensing"] }; S.see = () => ({ w: 2, h: 2, data: new Uint8Array(16) }); S.n = 6; for (let i = 0; i < 12; i++) S.gaze(xr); assert.equal(S.scan.looks, 0, "no depth this time: nothing is painted"); for (let i = 0; i < 40; i++) S.gaze(xr); assert.ok(S.scan.looks > 0, "a phone that never gives it is not waited for"); S.over();
  const screen = readFileSync(join(W3, "world/main.js"), "utf8"); assert.ok(!/JSON\.stringify\([^;]*\b(room|den|survey)\b/.test(screen), "nor by the screen");
  // the room stands high over the city, and what is near the eye there is drawn: the height that counts is over its own floor
  const lens = new Function("return " + readFileSync(join(W3, "world/place.js"), "utf8").match(/export const lens = (.*);/)[1])(), nearest3 = new Function("lens", "greeter", "cam", "return " + screen.match(/const near = (lens\(.*?\)), far = /)[1]), eye3 = { position: { y: N.O[1] + 1.62 } };
  assert.ok(nearest3(lens, { apart: true }, eye3) < 0.1 && nearest3(lens, { apart: false }, eye3) > 20, "a room is seen from inside: " + nearest3(lens, { apart: true }, eye3));
  assert.ok(!/fetch\(|XMLHttp|sendBeacon|WebSocket/.test(readFileSync(join(W3, "world/nest.js"), "utf8") + readFileSync(join(W3, "world/scan.js"), "utf8")), "a scanned room is sent nowhere");
} finally { rmSync(dir, { recursive: true, force: true }); }

// ── a phone with no depth and no camera still gives the plan ──
const bare = new Scan(P.ring).done(); assert.equal(bare.cells.xyz.length, 0); assert.equal(bare.faces[0].rgb[0], 176); assert.equal(new Scan(P.ring).ceiling(), 0);
console.log(`OK · ${dots} cubes, ${(on / dots * 100).toFixed(1)}% furniture, seen ${(s.seen() * 100).toFixed(0)}%, ${(r.faces.reduce((m, f) => m + f.rgb.length, 0) / 1024).toFixed(0)} KB of walls`);
