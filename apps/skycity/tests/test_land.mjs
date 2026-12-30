// The country, without a screen: places, the tile's outlines, a building raised from them, and its rooms. node tests/test_land.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "land-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href;
try {
  for (const f of ["kit", "land", "dwelling"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const THREE = await import(three), { xz, lonlat, outlines, relief, blocks } = await import(join(dir, "land.mjs")), { rooms, floorsOf } = await import(join(dir, "dwelling.mjs"));

  // a place and back; a kilometre is a kilometre
  assert.deepEqual(xz(34.7785, 32.0775).map((v) => Math.round(v * 100) || 0), [0, 0]);
  for (const p of [[34.95, 29.55], [35.21, 31.78], [35.57, 33.21]]) lonlat(...xz(...p)).forEach((v, i) => assert.ok(Math.abs(v - p[i]) < 1e-9));
  const [x] = xz(34.7785 + 1 / 94.32, 32.0775); assert.ok(Math.abs(x - 1000) < 12, `a kilometre east of Tel Aviv is ${x}`);

  // the tile the tool writes: two buildings, a road, a park
  const square = [100, 100, 260, 100, 260, 220, 100, 220], ell = [1000, 1000, 1000, 1400, 1200, 1400, 1200, 1200, 1400, 1200, 1400, 1000], road = [0, 500, 8192, 500], park = [0, 0, 800, 0, 800, 800];
  const body = new Int16Array([320, -90, 4, 6, ...square, ...ell, 6, 2, ...road, 3, 3, ...park]), buf = new ArrayBuffer(24 + body.byteLength); new Uint32Array(buf, 0, 6).set([2, 10, 1, 2, 1, 3]); new Int16Array(buf, 24).set(body);
  const t = outlines(buf); assert.deepEqual([...t.built.head], [320, -90]); assert.deepEqual([...t.roads.pts], road); assert.deepEqual([...t.land.pts], park); assert.equal(t.land.head[0], 3);

  // raised: closed, every wall looks out and every roof up, its foot on the ground
  const { g, first, ground } = blocks(t.built, 2048, () => 50), p = g.attributes.position, ix = g.index, hits = (o, d) => { const m = new THREE.Mesh(g, new THREE.MeshBasicMaterial()); return new THREE.Raycaster(new THREE.Vector3(...o), new THREE.Vector3(...d).normalize()).intersectObject(m); };
  assert.equal(first[2], ix.count); assert.deepEqual([...ground], [50, 50]); let volume = 0; const A = new THREE.Vector3(), B = new THREE.Vector3(), D = new THREE.Vector3(); for (let i = 0; i < ix.count; i += 3) { [A, B, D].forEach((v, k) => v.fromBufferAttribute(p, ix.getX(i + k))); volume += A.dot(B.clone().cross(D)) / 6; }
  const roofs = (o) => hits(o, [0, -1, 0]); assert.equal(Math.round(roofs([45, 200, 40])[0].point.y), 82); assert.equal(Math.round(roofs([260, 200, 330])[0].point.y), 59); assert.equal(roofs([330, 200, 330]).length, 0, "the court of an L is open");
  assert.ok(hits([0, 60, 40], [1, 0, 0]).length && hits([200, 60, 40], [-1, 0, 0]).length && hits([45, 60, 0], [0, 0, 1]).length && hits([45, 60, 100], [0, 0, -1]).length, "seen from all four sides");
  assert.equal(relief(new Int16Array(65 * 65).fill(1).buffer)[64], 65);

  // his rooms: inside the walls, each found by its own middle, and none outside
  const ring = [[0, 0], [22, 0], [22, 11], [10, 11], [10, 25], [0, 25]].map(([a, b]) => [a * 0.8 - b * 0.6 + 900, a * 0.6 + b * 0.8 - 400]), plan = rooms(ring); assert.ok(plan.at.length > 9 && plan.at.length < 40, String(plan.at.length)); plan.at.forEach((r, i) => assert.equal(plan.find(r.x, r.z), i)); assert.equal(plan.find(900 + 20 * 0.8 - 22 * 0.6, -400 + 20 * 0.6 + 22 * 0.8), -1);
  assert.equal(rooms([[0, 0], [2, 0], [2, 2], [0, 2]]).at.length, 1, "a hut has one room"); assert.equal(floorsOf(2.6), 1); assert.equal(floorsOf(32), 10); assert.ok(volume !== 0);
  // the eye: over a whole country and over one house the air is as clear as it should be, and the picture is one a camera can take
  const { Land } = await import(join(dir, "land.mjs")), gl = { domElement: { width: 390, height: 844 }, render() {}, capabilities: { getMaxAnisotropy: () => 1 } }, land = new Land({ gl, root: "/", level: 0, T: (a) => a, N: String, calm: true });
  land.size(390, 844); for (const dist of [120, 1500, 640000]) { land.dist = dist; for (let i = 0; i < 40; i++) land.aim(); assert.equal(land.scene.fog.far, dist * 7 + 16000, `the air at ${dist} m`); assert.ok(land.cam.projectionMatrix.elements.concat(land.cam.matrixWorld.elements).every(Number.isFinite)); }
  land.home.choose({ ring: [[0, 0], [30, 0], [30, 14], [0, 14]], y: 0, h: 16, guess: false, n: {}, from: 0, to: 0 }); const see = land.home.view(); Object.assign(land, { dist: see.dist, lean: see.lean, at: { x: see.x, z: see.z } }); land.under = 0; for (let i = 0; i < 60; i++) { land.home.tick(0.1); land.aim(); }
  for (const [px, pz] of [[0, 0], [30, 0], [30, 14], [0, 14]]) for (const h of [0, 16]) { const p = new THREE.Vector3(px, h, pz).project(land.cam); assert.ok(Math.abs(p.x) < 0.98 && p.y < 0.75 && p.y > -0.3, `the whole house is on the screen, above the card: ${p.x.toFixed(2)}, ${p.y.toFixed(2)}`); }
  // out of the sky onto the map and back: the same ground in the middle, as large, from the same side, and he comes back over the place he left
  for (const [w, h, fov] of [[412, 915, 78], [1280, 720, 66]]) for (const s of [{ x: 15, z: 33, turn: 0.84, tip: 0.84 }, { x: -90, z: 40, turn: -2.1, tip: 0.3 }, { x: 0, z: 6, turn: 0, tip: 1.5 }]) {
    const eye = new THREE.PerspectiveCamera(fov, w / h, 1, 1e6), far = 1500, high = 700, m = new Land({ gl, root: "/", level: 0, T: (a) => a, N: String, calm: true }); m.size(w, h); eye.position.set(s.x + far * Math.cos(s.tip) * Math.sin(s.turn), far * Math.sin(s.tip), s.z + far * Math.cos(s.tip) * Math.cos(s.turn)); eye.lookAt(s.x, 0, s.z); eye.updateMatrixWorld();
    const r = m.fromSky({ ...s, far, high, fov }); m.aim(); m.cam.updateMatrixWorld(); const both = (x, z) => [new THREE.Vector3(x, -high, z).project(eye), new THREE.Vector3(x, 0, z).project(m.cam)], mid = both(m.at.x, m.at.z); for (const p of mid) assert.ok(Math.hypot(p.x, p.y) < 0.004, `the middle stays in the middle: ${p.x} ${p.y}`);
    const side = [Math.cos(s.turn) * 200, -Math.sin(s.turn) * 200], [a, b] = both(m.at.x + side[0], m.at.z + side[1]); assert.ok(a.x > 0.02 && Math.abs(b.x / a.x - 1) < 0.01, `as large as it was: ${b.x / a.x}`);
    const back = m.toSky(r); for (const k of ["x", "z", "turn", "tip"]) assert.ok(Math.abs(back[k] - s[k]) < 1e-9, k); assert.ok(Math.abs(back.far - far) < 1e-6); assert.equal(r.dist, m.dist, "the way back opens by how near he came (country.js), not by how he tilts the map"); m.zoom(0.8); const near = m.toSky(r).far; assert.ok(near > far * 0.2 && near < far * 0.9, `nearer, and still over the city: ${near}`);
  }
  // a neighbour stands between him and the eye: the eye goes round, no further than it must; and a tile that leaves takes nothing of the others
  const wall = (z0, z1) => { const k = 8192 / 2048, r = [[-20, z0], [50, z0], [50, z1], [-20, z1]].flatMap(([x, z]) => [Math.round((x + 1000) * k), Math.round((z + 1000) * k)]); return { homes: 1, cx: -1000, cz: -1000, s: 2048, town: { built: { n: 1, head: [400], many: [4], pts: r } } }; };
  land.yaw = 0; assert.equal(land.side(15, 7, 17, 0.8), 0, "nobody is in the way: no turn"); land.nodes.set("a", wall(20, 40)); const turned = Math.abs(land.side(15, 7, 17, 0.8)); assert.ok(turned > 1 && turned < 3.2, `round the wall: ${turned}`); land.nodes.set("a", wall(-40, -20)); assert.equal(land.side(15, 7, 17, 0.8), 0, "a wall behind him hides nothing"); land.nodes.clear();
  const uv = new THREE.BufferAttribute(new Float32Array(6), 2), tile = () => ({ k: "t", mesh: new THREE.Mesh(new THREE.BufferGeometry().setAttribute("uv", uv).setAttribute("position", new THREE.BufferAttribute(new Float32Array(9), 3)), new THREE.MeshBasicMaterial()) }), gone = tile(); let had = 0; gone.mesh.geometry.addEventListener("dispose", (e) => { had = Object.keys(e.target.attributes).length; }); land.drop(gone); assert.equal(had, 1, "only what is its own is thrown away");
  // his building is waited for as long as something is on its way, and no longer
  const spot = [0, 0], id = (() => { let got = ""; const was = land.nodes.get.bind(land.nodes); land.nodes.get = (k) => { got = k; return was(k); }; land.reach(...spot, () => !got); land.nodes.get = was; return got; })(); assert.match(id, /^14\/\d+\/\d+$/);
  const frames = setInterval(() => { land.frameNo++; if (land.busy) land.stir = land.frameNo; }, 5); land.nodes.clear(); land.busy = 1; const from = Date.now(); setTimeout(() => land.nodes.set(id, { mesh: 1 }), 700); assert.equal(await land.reach(...spot), true); assert.ok(Date.now() - from > 600, "it came late, and he waited"); land.nodes.clear(); land.busy = 0; assert.equal(await land.reach(...spot), false, "nothing is coming"); clearInterval(frames);
  console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
