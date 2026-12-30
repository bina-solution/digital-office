// «צא החוצה»: he goes there over the real floor, round the desks, and not through a wall or through whoever sent him (DGO-4648). node tests/test_errand.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "errand-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href;
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * 9 }) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) }; globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
try {
  for (const f of ["kit", "azaria", "hall", "green", "city", "self", "bubble"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const { Ground, materials } = await import(join(dir, "kit.mjs")), { hall } = await import(join(dir, "hall.mjs")), { lawnAt } = await import(join(dir, "city.mjs")), { Crew, desk, spot, BAR, FRONT } = await import(join(dir, "azaria.mjs")), { route, stands } = await import(join(dir, "self.mjs")), { orderOf } = await import(join(dir, "bubble.mjs"));
  const ground = new Ground(), mats = materials(); hall(mats, ground); ground.floor(lawnAt);
  // main.js's own lines, lifted out of the shipped file and given a world without a screen
  const src = readFileSync(join(at, "world/main.js"), "utf8"), cut = (a, b) => { const i = src.indexOf(a), j = src.indexOf(b, i); assert.ok(i > 0 && j > i, a); return src.slice(i, j); };
  const code = cut("let met = false, raised = 0, seek = 0;", "function raise(dt)") + cut("function beside(a", "function join(") + "return { errand, meet, home: () => home(), sent: () => sent, outside, seen, path: () => greeter.path };";
  const world = (me, him = FRONT[0]) => { const crew = new Crew(4), greeter = crew.add({ x: him[0], z: him[1], pose: "stand", seed: 1 }); let toured = 0;
    const f = new Function("greeter", "me", "ground", "crew", "route", "stands", "desk", "spot", "BAR", "FRONT", "T", "calm", "god", "inRoom", "tour", "startTour", "setTimeout", code)(greeter, me, ground, crew, route, stands, desk, spot, BAR, FRONT, (he) => he, false, { on: false }, () => false, null, () => { toured++; }, (g) => g());
    let t = 0; const run = (s, each = () => {}) => { const until = t + s; for (; t < until; t += 1 / 30) { crew.tick(t, 1 / 30, { x: me.x, z: me.z }); each(); } }; return { ...f, greeter, run, toured: () => toured }; };
  const by = (o) => (x, z) => Math.hypot(o.x - x, o.z - z);

  // out, with the visitor standing in his way: he passes wide of him, never where a body does not fit, and arrives
  for (const [x, z] of [[-3.2, 8.2], [-2.4, 6.6], [-6, 10], [2, 22], [-9.4, 13], [-14.8, 22]]) {
    const me = { x, z, y: 0, ground: 0 }, w = world(me); w.meet(true); w.run(3); assert.equal(w.errand(orderOf("צא החוצה")), "יוצא החוצה."); let near = 9, bad = 0; w.run(60, () => { if (w.greeter.path) { near = Math.min(near, by(w.greeter)(me.x, me.z)); if (w.greeter.lift < 0.01 && stands(ground, w.greeter.x, w.greeter.z, 0) === null) bad++; } });
    const o = w.outside(); assert.ok(o[1] > 24.8, "past the glass"); assert.ok(w.seen(o) >= 8, `from ${x},${z} he is seen whole at ${o}: ${w.seen(o)} of 9`); for (const [px, pz] of [[-8.2, 21], [17, 21.6]]) { const dx = o[0] - x, dz = o[1] - z, t = Math.max(0, Math.min(1, ((px - x) * dx + (pz - z) * dz) / (dx * dx + dz * dz))); assert.ok(Math.hypot(x + dx * t - px, z + dz * t - pz) > 0.55, `from ${x},${z} he stands behind the leaves at ${o}`); } assert.ok(by(w.greeter)(...o) < 0.05, `from ${x},${z}: he is at ${w.greeter.x.toFixed(1)},${w.greeter.z.toFixed(1)}`); assert.ok(near > 1.2 || by(me)(...FRONT[0]) < 2.4, `from ${x},${z}: ${near.toFixed(2)} m from the visitor`); assert.ok(bad < 8, `${bad} steps inside something`); console.log(`out past ${x},${z}: ${near.toFixed(2)} m`);
    // and called back he comes and stands by the visitor, not on him
    assert.equal(w.errand(orderOf("בוא אליי")), "בא אליך."); w.run(60); const L = by(w.greeter)(me.x, me.z); assert.ok(L > 1.4 && L < 2, `he stands ${L.toFixed(2)} m from ${x},${z}`); assert.equal(w.errand(orderOf("בוא")), "אני כאן.");
    w.meet(false); let over = 0; w.run(60, () => { if (w.greeter.lift > 0.5) over++; }); assert.ok(by(w.greeter)(...BAR) < 0.05 && over > 3, "put away, he goes home over his counter");
  }
  { const me = { x: -3.2, z: 8.2, y: 0, ground: 0 }, w = world(me, BAR); assert.equal(w.errand(orderOf("צא החוצה")), "", "nobody met him: no order"); w.meet(true); w.run(0.3); assert.equal(w.errand(orderOf("לך למרפסת")), "הולך למרפסת.", "told in mid-hop"); let low = 9; w.run(90, () => { const r = Math.hypot(w.greeter.x + 0.4, w.greeter.z + 2.7); if (r > 6 && r < 7 && w.greeter.z > -2) low = Math.min(low, w.greeter.lift); }); assert.ok(low > 0.4, `the hop is ended before he walks: ${low}`); assert.ok(by(w.greeter)(...spot("t2")) < 0.05);
    assert.equal(w.errand(orderOf("עצור")), "", "he stands already: these are words"); assert.equal(w.errand(orderOf("תחזור")), "חוזר לדלפק.", "away from his desk it is an order"); w.run(2); assert.equal(w.errand(orderOf("עצור")), "עומד כאן."); assert.equal(w.path(), null); w.errand(orderOf("תחזור לדלפק")); w.run(60); assert.ok(by(w.greeter)(...FRONT[0]) < 0.05); assert.equal(w.errand(orderOf("תחזור")), "", "at his desk it is «say it again»"); w.errand(orderOf("קח אותי לסיור")); assert.equal(w.toured(), 1); }
  { const me = { x: -3.2, z: 8.2, y: 6, ground: 6 }, w = world(me); w.meet(true); w.run(3); assert.equal(w.errand(orderOf("בוא")), "לשם אני לא מגיע ברגל מכאן.", "up in the gallery he says so"); }
  // tapped again on his way home from far: round what stands between, and not straight through it
  { const me = { x: 8, z: 16, y: 0, ground: 0 }, w = world(me); w.meet(true); w.run(3); w.errand(orderOf("בוא אליי")); w.run(40); w.meet(false); w.run(2); w.meet(true); let bad = 0; w.run(60, () => { if (w.greeter.path && w.greeter.lift < 0.01 && stands(ground, w.greeter.x, w.greeter.z, 0) === null) bad++; }); assert.ok(bad < 8, `${bad} steps inside something`); assert.ok(FRONT.some((f) => by(w.greeter)(...f) < 0.05)); }
  console.log("OK");
} finally { rmSync(dir, { recursive: true }); }
