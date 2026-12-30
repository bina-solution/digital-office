// The clock on the wall and the name over the door, built for real without a screen: node tests/test_place.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "place-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href, said = [];
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * 9 }) : k === "fillText" ? (t) => said.push(t) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) };
try {
  for (const f of ["kit", "hall", "place"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const { hour, Clock, nameplate, lens, ceiling, over, LOW } = await import(pathToFileURL(join(dir, "place.mjs")).href), { materials } = await import(pathToFileURL(join(dir, "kit.mjs")).href);

  // the hour is the DGO's, wherever its visitor is; winter and summer; midnight is 0 and not 24
  const at0 = (iso, z) => { const { h, m, s } = hour(new Date(iso), z, "he-IL"); return [h, m, s]; };
  assert.deepEqual(at0("2026-12-28T20:53:07Z", "Asia/Jerusalem"), [22, 53, 7]); assert.deepEqual(at0("2026-07-01T20:53:07Z", "Asia/Jerusalem"), [23, 53, 7]);
  assert.deepEqual(at0("2026-12-28T22:00:00Z", "Asia/Jerusalem"), [0, 0, 0]); assert.deepEqual(at0("2026-12-28T20:53:07Z", "America/New_York"), [15, 53, 7]);
  assert.match(hour(new Date(), "Asia/Jerusalem", "he-IL").name, /ישראל/); assert.equal(hour(new Date(), "No/Where", "he-IL").name, "", "a zone nobody knows is not named");

  const clock = new Clock(materials(), "he-IL"); clock.zone = "Asia/Jerusalem"; clock.tick(new Date("2026-12-28T13:30:15Z"));      // half past three in the afternoon there
  const turn = (x) => +(((-x.rotation.z * 180 / Math.PI) % 360 + 360) % 360).toFixed(1); assert.equal(clock.hands.length, 2, "read from both sides");
  for (const side of clock.hands) assert.deepEqual(side.map(turn), [105, 181.5, 90]);
  assert.ok(said.includes("15:30") && said.some((t) => /ישראל/.test(t)), "and in figures, with the zone's name"); const n = said.length; clock.tick(new Date("2026-12-28T13:30:15.900Z")); clock.tick(new Date("2026-12-28T13:30:40Z")); assert.equal(said.length, n, "its line is drawn again only when the minute turns");
  nameplate(["Acme DGO", "1 Cloud Boulevard"], "ltr"); assert.ok(said.includes("Acme DGO"));

  // the eye: a finger from the face indoors, and never past the highest roof under it
  assert.equal(lens(1.6), 0.08); assert.equal(lens(30), 0.08); assert.ok(lens(120) > 20 && lens(120) < 120 - 36); assert.ok(lens(5000) <= 240);
  // the gallery's ceiling: over all of its floor, at the height its walls end, seen from below and from above
  { const { hall } = await import(pathToFileURL(join(dir, "hall.mjs")).href), { Ground } = await import(pathToFileURL(join(dir, "kit.mjs")).href), ground = new Ground(), H = hall(materials(), ground), o = over(), inside = (x, z) => { let c = false; for (let i = 0, j = o.length - 1; i < o.length; j = i++) { const [a, b] = o[i], [p, q] = o[j]; if ((b > z) !== (q > z) && x < (p - a) * (z - b) / (q - b) + a) c = !c; } return c; }; let on = 0;
    for (let x = -36; x < 27; x += 0.5) for (let z = -21; z < 24; z += 0.5) if (ground.at(x, z, 4.6) === 4.5) { assert.ok(inside(x, z), `no ceiling over the gallery at ${x}, ${z}`); on++; } assert.ok(on > 800, String(on)); const c = ceiling(H.mats), low = c.children.find((m) => m.name === "soffit"); assert.ok(c.children.length === 3 && low.geometry.attributes.normal.getY(0) < -0.99 && Math.abs(low.geometry.attributes.position.getY(0) - LOW) < 1e-3); }
  console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
