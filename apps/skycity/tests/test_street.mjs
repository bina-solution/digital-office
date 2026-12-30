// The neighbours' houses, built for real without a screen: node tests/test_street.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "street-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href;
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * 9 }) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) };
try {
  for (const f of ["kit", "street", "city", "green", "hall"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const THREE = await import(three), { materials, Ground } = await import(join(dir, "kit.mjs")), { Street, consoleOf, guest } = await import(join(dir, "street.mjs")), { city, ROAD } = await import(join(dir, "city.mjs"));
  const seen = (u) => Object.values(consoleOf(new URL(u)));
  assert.deepEqual(seen("https://skycity.old.console.example.co.il/#/next"), ["https://console.example.co.il", ".old"], "a door goes to the console, never to this app's own address");
  assert.deepEqual(seen("https://console.example.co.il/a/skycity.old/"), ["", ".old"]); assert.deepEqual(seen("http://console.localhost/a/skycity/"), ["", ""]); assert.deepEqual(seen("http://skycity.localhost/"), [null, ""]);
  assert.deepEqual(["http://skycity.vps1.console.localhost:8080/", "https://skycity.old.console.example.co.il/", "http://console.localhost/a/skycity.old/", "http://skycity.localhost/"].map((u) => guest(new URL(u))), [true, false, false, false], "the phone alone keeps its console out of a guest's frame");
  const mats = materials(), ground = new Ground(), said = [], C = city(mats, ground, { free: "free", boulevard: "b" }, { time: { value: 0 }, level: 0 }), walls = ground.walls.length;
  const street = new Street(mats, ground, C.plots, { pick: (he) => { said.push(he); return he; }, state: (n) => (n.up ? "up" : "down") });
  const house = (id, plot, apps, up = true) => ({ id, plot, up, he: id, en: id, here: false, apps: [...Array(apps)].map((_, i) => ({ id: `${id}${i}`, name: `${id}-${i}`, name_en: "" })) });
  assert.deepEqual([...C.plots.keys()].sort(), [2, 3, 4, 5, 6, 8], "the numbers neighbours.py gives are the plots there are");

  const list = [house("macbook", 2, 3, false), house("dell", 3, 26), house("vps1", 4, 12)];
  assert.equal(street.take(list), true); assert.equal(street.take(structuredClone(list)), false, "the same street is not built again");
  { const other = structuredClone(list); other[2].apps[0].name = "אחר"; assert.equal(street.take(other), true, "an app that was replaced keeps the old name on the front"); street.take(list); }
  // «השכנים» stands before the first of them, wherever he is: on the pavement across the road, and looks at his front
  for (const [plot, no] of [[4, 4], [2, 1], [3, 3], [5, 9]]) { street.take([{ ...house("first", plot, 1), no }, { ...house("later", 8, 1), no: 40 }]); const { at, look } = street.seat(), { x, z } = C.plots.get(plot); assert.ok(Math.abs(at[0] - x) < 4 && Math.abs(look[0] - x) < 1 && (at[2] - ROAD) * (z - ROAD) < 0 && Math.abs(at[2] - ROAD) > 5 && Math.abs(at[2] - ROAD) < 9 && Math.abs(look[2] - z) < 8, `plot ${plot}`); }
  street.take(list);
  assert.deepEqual([...C.plots].filter(([, p]) => p.free.visible).map(([n]) => n).sort(), [5, 6, 8]);
  for (const n of list) for (const a of n.apps) assert.ok(said.includes(a.name), `${a.name} is on the front`);
  assert.ok(street.of.get("dell").top > street.of.get("macbook").top, "more apps, a taller house");
  const lamps = (id) => { let k = 0; street.of.get(id).root.traverse((o) => { if (o.name === "glow") k = o.geometry.attributes.position.count; }); return k; };
  assert.equal(lamps("macbook"), 0); assert.ok(lamps("vps1") > 0, "lit only when he answers");

  // the door looks at the road, a finger on the front finds him, and nobody walks into the rooms from any side
  for (const [id, h] of street.of) {
    const { x, z } = C.plots.get(h.n.plot), to = Math.sign(ROAD - z), ray = new THREE.Raycaster(new THREE.Vector3(x, 1.7, ROAD), new THREE.Vector3(0, 0, -to));
    assert.equal(street.hit(ray).n.id, id); assert.ok(Math.abs(street.hit(ray).far - (Math.abs(z - ROAD) - 6.75)) < 0.01);
    for (const [dx, dz] of [[0, 1], [0, -1], [1, 0], [-1, 0]]) { const p = { x: x - dx * 14, z: z - dz * 12, y: 0 }; ground.floors.length = 0; ground.floor(() => 0); for (let i = 0; i < 400; i++) ground.move(p, dx * 0.08, dz * 0.08); assert.ok(Math.abs(p.x - x) > 9 || Math.abs(p.z - z) > 4, `${id}: walked in from ${dx},${dz} to ${p.x.toFixed(1)},${p.z.toFixed(1)}`); }
  }
  assert.equal(street.take([house("vps1", 4, 60)]), true); assert.ok(said.includes("vps1-0")); assert.equal(street.of.size, 1);
  street.take([]); assert.equal(ground.walls.length, walls, "who left leaves no wall behind"); assert.equal(street.root.children.length, 0); assert.ok([...C.plots.values()].every((p) => p.free.visible));
  console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
