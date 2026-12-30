// The Earth, without a screen: the Sun and the Moon stand where they are seen, and all that it brings is there. node tests/test_earth.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "earth-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href;
try {
  const own = (s) => s.replace(/from ?"three"/g, `from "${three}"`).replace(/"\.\.\/vendor\/earth-tiles\.min\.js"/, '"./tiles.mjs"'), text = readFileSync(join(at, "world/earth.js"), "utf8");
  writeFileSync(join(dir, "tiles.mjs"), own(readFileSync(join(at, "vendor/earth-tiles.min.js"), "utf8"))); writeFileSync(join(dir, "earth.mjs"), own(text)); const { heavens } = await import(join(dir, "earth.mjs"));

  // the longest day, the equal day, and noon where it is noon
  assert.ok(Math.abs(heavens(Date.UTC(2026, 5, 21, 8, 24)).sun.dec - 23.44) < 0.05); assert.ok(Math.abs(heavens(Date.UTC(2026, 2, 20, 14, 46)).sun.dec) < 0.05);
  const over = (b, turn) => ((b.ra - turn + 540) % 360) - 180, noon = heavens(Date.UTC(2026, 3, 15, 12, 0)); assert.ok(Math.abs(over(noon.sun, noon.turn)) < 0.4, "in the middle of April the Sun stands over Greenwich at noon");
  // 12 August 2026, 17:46: the Moon covers the Sun. 24 December 2026, 01:28: it is full, straight across from it
  const apart = (a, b) => Math.acos(Math.sin(a.dec * Math.PI / 180) * Math.sin(b.dec * Math.PI / 180) + Math.cos(a.dec * Math.PI / 180) * Math.cos(b.dec * Math.PI / 180) * Math.cos((a.ra - b.ra) * Math.PI / 180)) * 180 / Math.PI;
  const dark = heavens(Date.UTC(2026, 7, 12, 17, 46)), full = heavens(Date.UTC(2026, 11, 24, 1, 28)); assert.ok(apart(dark.sun, dark.moon) < 1.4, `the eclipse: ${apart(dark.sun, dark.moon)}`); assert.ok(apart(full.sun, full.moon) > 173, `the full Moon: ${apart(full.sun, full.moon)}`);
  for (let d = 0; d < 60; d++) { const { moon } = heavens(Date.UTC(2026, 0, 1) + d * 864e5); assert.ok(moon.far > 3.55e8 && moon.far < 4.08e8, `the Moon is ${moon.far} m away`); }

  // every picture it asks for is here, all of them together under a megabyte and a half; the shader's text has no note that swallows its own line
  const asks = [...text.matchAll(/pic\("([\w.]+)"\)|baked\/([\w.-]+)"/g)].map((m) => m[1] || m[2]); assert.ok(asks.length >= 5, String(asks)); assert.ok(asks.reduce((n, f) => n + statSync(join(at, "baked", f)).size, 0) < 1.5e6);
  const air = text.slice(text.indexOf("const AIR = `"), text.indexOf("}`;")); for (const line of air.split("\n")) { const note = line.split("//")[1]; assert.ok(!note || !/(float|vec[234]) \w+ ?=|[;{]\s*$/.test(note), `a note swallows code: ${line.slice(0, 80)}`); }
  assert.ok(!/https?:\/\//.test(text), "the visitor's own device asks nobody but this DGO");
  // a flight lets go of the point the wheel was nearing: the library keeps it by these two names (a newer version may not)
  const lib = readFileSync(join(at, "vendor/earth-tiles.min.js"), "utf8"); for (const f of ["zoomPointSet", "zoomDirectionSet"]) assert.ok(lib.includes(f) && text.includes(f), f);
  console.log("earth: ok");
} finally { rmSync(dir, { recursive: true, force: true }); }
