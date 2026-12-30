// Azaria over the counter, played for real without a screen: node tests/test_crew.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "crew-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href;
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * 9 }) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) };
try {
  for (const f of ["kit", "azaria", "hall"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const { Crew, BAR, FRONT, desk, spot } = await import(join(dir, "azaria.mjs")), HOP = desk(BAR, FRONT[0])[0].hop, eye = { x: -3, z: 8 };
  // the counter, as hall.js builds it: two rings round the bar's front half, 1.06 m high, a lamp over it every 20 degrees down to 2.7 m
  const K = [-0.4, -2.7], far = (a) => Math.hypot(a.x - K[0], a.z - K[1]), lamps = [...Array(9)].map((_, i) => { const t = 0.1 + (Math.PI * 0.95 - 0.1) * i / 8; return [K[0] + 6.5 * Math.cos(t), K[1] + 6.5 * Math.sin(t)]; });
  for (const fps of [60, 20]) for (const to of FRONT) for (const [from, end] of [[BAR, to], [to, BAR]]) {
    const crew = new Crew(4), a = crew.add({ x: from[0], z: from[1], pose: "stand", seed: 1 }); let t = 0, over = 0, top = 0, landed = false; for (; t < 1; t += 1 / fps) crew.tick(t, 1 / fps, eye);
    crew.send(a, [{ x: end[0], z: end[1], y: 0, hop: HOP }], () => { landed = true; }); const began = t;
    for (; t < began + 6 && !landed; t += 1 / fps) {
      crew.tick(t, 1 / fps, eye); const foot = a.y + a.lift + Math.min(a.now.lf[1], a.now.rf[1]) - 0.066, r = far(a); top = Math.max(top, a.lift);
      if (r > 6.0 && r < 7.02) { over++; assert.ok(foot > 1.06, `a foot through the counter: ${foot.toFixed(2)} m at ${r.toFixed(2)}, ${fps} fps`); }
      for (const [x, z] of lamps) assert.ok(Math.hypot(a.x - x, a.z - z) > 0.17 + 0.2, "his head in a lamp");
    }
    assert.ok(landed && over > 2 && t - began < 1.6, `he is over in ${(t - began).toFixed(2)} s`); assert.ok(Math.hypot(a.x - end[0], a.z - end[1]) < 0.05); for (let i = 0; i < fps; i++) crew.tick(t += 1 / fps, 1 / fps, eye); assert.equal(a.lift, 0, "on the floor"); assert.ok(far({ x: to[0], z: to[1] }) > 7.4, "clear of the counter");
  }
  // from anywhere in the building, out to the visitor and back: over the counter's top or round it, never through it
  for (const k of ["w1", "g", "r2", "t2", "d1i", "bar", "bar2"]) for (const to of [BAR, ...FRONT]) {
    const crew = new Crew(4), [x, z] = spot(k), a = crew.add({ x, z, pose: "stand", seed: 1 }); let t = 0, there = false; crew.send(a, desk([x, z], to), () => { there = true; });
    for (; t < 90 && !there; t += 1 / 30) { crew.tick(t, 1 / 30, eye); const r = far(a), foot = a.lift + Math.min(a.now.lf[1], a.now.rf[1]) - 0.066; if (a.z > K[1] && r > 6.0 && r < 7.02) assert.ok(foot > 1.06, `${k} → ${to}: through the counter at ${foot.toFixed(2)} m`); }
    assert.ok(there && Math.hypot(a.x - to[0], a.z - to[1]) < 0.05, `${k} → ${to}`);
  }
  // called back in the air: no fall, no jump of his height
  const crew = new Crew(4), a = crew.add({ x: BAR[0], z: BAR[1], pose: "stand", seed: 1 }); let t = 0, was = 0; crew.send(a, [{ x: FRONT[0][0], z: FRONT[0][1], y: 0, hop: HOP }]);
  for (let i = 0; i < 200; i++) { if (i === 30) { assert.ok(a.lift > 0.5); crew.send(a, [{ x: BAR[0], z: BAR[1], y: 0, hop: HOP }]); } crew.tick(t += 1 / 60, 1 / 60, eye); assert.ok(Math.abs(a.lift - was) < 0.16, `${was} → ${a.lift}`); was = a.lift; }
  assert.equal(a.lift, 0); assert.ok(Math.hypot(a.x - BAR[0], a.z - BAR[1]) < 0.05);
  console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
