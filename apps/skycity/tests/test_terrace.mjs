// Who is on the sites sits outside (DGO-4672): where, with what in his hands, and what hundreds of them cost. node tests/test_terrace.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "terrace-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href; let said = [];
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * parseFloat(o.font.split(" ")[1]) * 0.5 }) : k === "fillText" ? (t, x, y) => said.push([t, x, y]) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) }; globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} }; globalThis.Path2D = class { constructor() { return new Proxy({}, { get: () => () => {} }); } };
try {
  for (const f of ["kit", "azaria", "hall", "green", "city", "self", "icons", "terrace"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const { Ground, materials } = await import(join(dir, "kit.mjs")), { hall } = await import(join(dir, "hall.mjs")), { city } = await import(join(dir, "city.mjs")), { Crew, way, spot } = await import(join(dir, "azaria.mjs")), { stands, route } = await import(join(dir, "self.mjs")), { Terrace, rows, DECK, POND, paint, fit } = await import(join(dir, "terrace.mjs"));
  const text = readFileSync(join(at, "world/hall.js"), "utf8"); assert.ok(text.includes(`DECK = [[SE[0] + 0.1, 24.1], ${DECK.map((p) => `[${p.join(", ")}]`).join(", ")}]`) && text.includes(`PX = ${POND[0]}, PZ = ${POND[1]}`), "the terrace and the pond are where the hall says");
  const ground = new Ground(), mats = materials(), time = { value: 0 }, H = hall(mats, ground), C = city(mats, ground, { free: "", boulevard: "" }, { time, level: 0 }); const bare = ground.walls.length;

  // where they sit: rows of five on a free floor, each with room before him, and the ways of the café stay open
  const all = rows(ground), flat = all.flat(); assert.ok(all.every((r) => r.length === 5)); assert.ok(flat.length + H.cafe.length >= 224, `${flat.length} places round the pond`);
  for (const s of flat) { assert.equal(ground.at(s.x, s.z, 0), 0); assert.notEqual(stands(ground, ...s.front, 0), null, "there is where to stand before the seat"); assert.ok(Math.cos(s.turn - Math.atan2(POND[0] - s.x, POND[1] - s.z)) > 0.8, "his face is to the water"); }
  // nothing that has no wall of its own grows or lies through a bench: the pond's stones and its reeds
  const loose = []; for (const root of [H.root, C.root]) root.traverse((o) => { if (!["boulder", "leaf", "leafDark"].includes(o.name)) return; const p = o.geometry.attributes.position; for (let i = 0; i < p.count; i++) if (p.getY(i) > 0.12 && p.getY(i) < 1.2 && p.getX(i) > 28 && p.getX(i) < 64) loose.push([p.getX(i), p.getZ(i)]); }); assert.ok(loose.length > 500, `${loose.length}`);
  for (const s of flat) { const c = Math.cos(s.turn), w = Math.sin(s.turn), hit = loose.find(([x, z]) => { const dx = x - s.x, dz = z - s.z, side = dx * c - dz * w, ahead = dx * w + dz * c; return Math.abs(side) < 0.5 && ahead > -0.42 && ahead < 0.55; }); assert.equal(hit, undefined, `through the bench at ${s.x.toFixed(1)},${s.z.toFixed(1)}`); }
  for (const a of flat) for (const b of flat) assert.ok(a === b || Math.hypot(a.x - b.x, a.z - b.z) > 0.7, `${a.x},${a.z} and ${b.x},${b.z}`);

  const crew = new Crew(64), me = { x: 25, z: 10.4 }; let gone = [], built = 0; const T = (he) => he, icons = { mail: "mail" };
  const t = new Terrace(mats, ground, crew, time, { T, HE: true, level: 1, chairs: H.cafe.map((c) => ({ ...c, who: null })), me, gone: (a) => gone.push(a), built: () => built++, sign: (g) => (g.app ? { name: "דואר", of: "vps1", icon: icons[g.app] } : { name: g.pages[0].site }) });
  const G = (i, o = {}) => ({ id: (i * 7919 + 4096).toString(16).padStart(12, "0").slice(-12).split("").reverse().join(""), robot: false, who: "", on: ["phone", "computer", "tablet", ""][i % 4], app: "", of: "", pages: [{ site: ["example.co.il", "docs.example.co.il"][i % 2], path: "/", ago: 9 }], ...o }), n = (name) => t.sets.get(name)?.count ?? 0;

  // two: in the café, no bench is out; one holds a telephone and the other a computer, each with his sign
  t.take([G(0), G(1)], true); assert.deepEqual([n("phone"), n("phone-glass"), n("computer"), n("computer-glass"), n("sign"), n("person-lap"), n("shade"), t.out.size, built], [1, 1, 1, 1, 2, 1, 2, 0, 0]); assert.equal(ground.walls.length, bare); assert.equal(t.sites.size, 2); assert.ok(said.some(([w]) => w === "docs.example.co.il"));
  const [a0] = t.readers.values(); assert.ok(a0.home && a0.pose === "phone" && a0.head[1] > 1.1 && a0.top > a0.head[1]);
  // he goes on from his telephone to an app at a computer: the same place, another sign and another thing in his hands
  t.take([G(0, { on: "computer", app: "mail", of: "vps1" }), G(1)], false); assert.deepEqual([n("phone"), n("computer"), n("sign"), a0.pose, a0.key], [0, 2, 2, "lap", "דואר|vps1"]); assert.ok(said.some(([w]) => w === "vps1"));

  // two hundred at once: all are seated, each with a sign, in a few draws; the benches came out and the ground knows them
  const many = Array.from({ length: 200 }, (_, i) => G(i, { robot: i % 10 === 3 })), began = performance.now(); t.take(many, true); const took = performance.now() - began; assert.equal(n("sign"), 200); assert.equal([...t.readers.values()].filter((a) => a.home).length, 200); assert.equal(new Set([...t.readers.values()].map((a) => a.seat)).size, 200);
  assert.equal(["phone", "tablet", "computer", "newspaper"].reduce((s, k) => s + n(k), 0), 200); assert.ok(n("robot-read") + n("robot-phone") + n("robot-lap") === 20); assert.ok(t.out.size >= 36 && ground.walls.length === bare + t.out.size * 20 && built > 0); const draws = [...t.sets.values()].filter((m) => m.visible), tris = draws.reduce((s, m) => s + m.count * (m.geometry.index ? m.geometry.index.count : m.geometry.attributes.position.count) / 3, 0); assert.ok(draws.length <= 19, `${draws.length} draws`); assert.ok(tris < 160000, `${tris} triangles`); assert.equal(crew.all.length, 0, "nobody far is moved one by one");
  // beside whoever is on the same site, where there is room
  const by = [...t.readers.values()].filter((a) => a.seat.row >= 0), same = by.filter((a) => by.some((b) => b !== a && b.key === a.key && b.seat.row === a.seat.row)).length; assert.ok(same / by.length > 0.8, `${same} of ${by.length}`);

  // he who comes near: the nearest few move, the same people and not a second time, and are given back when he goes away
  let c = 0; const run = (s, eye, each) => { for (const until = c + s; c < until; c += 1 / 30) { time.value = c; t.tick(c, eye); for (const a of t.readers.values()) assert.equal(crew.all.includes(a) + t.still.includes(a), 1, "each is drawn once"); crew.tick(c, 1 / 30, eye); each?.(); } }, eye = { x: 25, y: 1.6, z: 10.4 }; run(1, eye); const live = crew.all.length; assert.ok(live > 0 && live <= 10, `${live}`); assert.equal(n("sign"), 200); assert.equal(["read", "phone", "lap"].reduce((s, k) => s + n("person-" + k) + n("robot-" + k), 0), 200 - live); assert.equal(t.still.length + live, 200); assert.equal(n("shade"), 200 - live);
  run(1, { x: -200, y: 1.6, z: 0 }); assert.equal(crew.all.length, 0); assert.equal(t.still.length, 200); assert.equal(n("shade"), 200);

  // some leave on their feet, and all of them do: the benches go back, and the ground is as it was
  t.take(many.slice(0, 190), false); assert.equal(gone.length, 10); assert.ok(crew.all.length > 0 && crew.all.length <= 8); assert.equal(n("sign"), 190); run(150, { x: -200, y: 1.6, z: 0 }); assert.equal(crew.all.length, 0, "they walked out"); t.take([], false); run(150, eye); assert.equal(t.readers.size + t.still.length + t.out.size + crew.all.length, 0); assert.equal(ground.walls.length, bare); assert.ok([...t.sets.values()].every((m) => !m.visible));

  // one who comes while the visitor looks walks in, through nothing, and sits; nobody is seated on the visitor
  const both = (i) => G(i, i > 15 ? { pages: [{ site: "example.co.il", path: "/", ago: 9 }] } : {});      // the last two come to one site, so to one bench: a bench is a site's own, and the way to one new bench is looked for in a reading
  t.take(Array.from({ length: 16 }, (_, i) => G(i)), true); t.take(Array.from({ length: 18 }, (_, i) => both(i)), false); const walks = crew.all.filter((a) => a.path); assert.equal(walks.length, 2); let bad = null;
  const inside = (a) => ground.walls.some((w) => { if (w.y0 > 1.7 || w.y1 < 0.4) return false; const ex = w.bx - w.ax, ez = w.bz - w.az, k = Math.max(0, Math.min(1, ((a.x - w.ax) * ex + (a.z - w.az) * ez) / (ex * ex + ez * ez || 1))); return Math.hypot(a.x - w.ax - ex * k, a.z - w.az - ez * k) < 0.1; }); run(140, { x: -200, y: 1.6, z: 0 }, () => { for (const a of walks) if (a.path && Math.hypot(a.x - a.seat.x, a.z - a.seat.z) > 0.85 && inside(a)) bad = bad || [a.x.toFixed(1), a.z.toFixed(1)]; });
  assert.equal(bad, null, `through something at ${bad}`); assert.ok(walks.every((a) => a.home && !a.path && a.x === a.seat.x)); assert.equal(n("sign"), 18); const s0 = t.seats.find((s) => s.row >= 0 && !t.out.has(s.row)); Object.assign(me, { x: s0.x, z: s0.z });
  const rest = t.spare(); rest.forEach((s) => { s.who = "x"; }); const next = t.free("none"); assert.ok(next && !t.out.has(next.row) && next.row !== s0.row && Math.hypot(next.x - me.x, next.z - me.z) > 5, "a bench is not set out where the visitor stands"); rest.forEach((s) => { s.who = null; });

  // one who leaves while he is still on his way turns back by the way he came, over no water
  Object.assign(me, { x: -60, z: 0 }); t.take([], true); run(200, { x: -200, y: 1.6, z: 0 }); assert.equal(crew.all.length, 0); t.take(Array.from({ length: 16 }, (_, i) => G(i)), true); t.take(Array.from({ length: 17 }, (_, i) => G(i)), false); const [back] = crew.all.filter((a) => a.path); assert.ok(back); for (let k = 0; k < 90 && back.path.length > 2; k++) run(1, { x: -200, y: 1.6, z: 0 });
  assert.ok(back.path && !back.home); t.take(Array.from({ length: 16 }, (_, i) => G(i)), false); assert.ok(crew.all.includes(back) && !back.seat.who && t.out.size === 0); bad = null; run(140, { x: -200, y: 1.6, z: 0 }, () => { if (back.path && inside(back)) bad = bad || [back.x.toFixed(1), back.z.toFixed(1)]; }); assert.equal(bad, null, `back through something at ${bad}`); assert.ok(!crew.all.includes(back));

  // the visitor sits among them: his place is not given to another, and the bench stays under him after the others left
  Object.assign(me, { x: -60, z: 0 }); t.take(Array.from({ length: 18 }, (_, i) => G(i)), true); const mine = t.spare()[0]; assert.ok(mine && mine.row >= 0); mine.who = "me"; t.take(Array.from({ length: 200 }, (_, i) => G(i)), true); assert.ok([...t.readers.values()].every((a) => a.seat !== mine)); t.take([], true); run(1, eye); assert.deepEqual([...t.out.keys()], [mine.row]); mine.who = null; run(1, eye); assert.equal(t.out.size, 0); crew.all.length = 0;

  // more sites than the picture has squares: the last square says so, and a square is given on when its site is left
  t.take(Array.from({ length: 40 }, (_, i) => G(i, { pages: [{ site: `s${i}.co.il`, path: "/", ago: 1 }] })), true); assert.equal(new Set(t.sites.values()).size, 25); assert.ok(said.some(([w]) => w === "עוד אתרים")); t.take([G(1, { pages: [{ site: "new.co.il", path: "/", ago: 1 }] })], true); assert.notEqual(t.sites.get("new.co.il|"), 24);
  t.take(Array.from({ length: 40 }, (_, i) => G(i, { pages: [{ site: `s${i}.co.il`, path: "/", ago: 1 }] })), true); const last = [...t.sites].find(([, i]) => i === 24)[0], who = [...t.readers.values()].find((a) => a.key === last); t.take([who.g], true); assert.ok(t.sites.get(last) < 24, "and when there is room he has a square of his own"); assert.ok(t.sites.size <= 25);
  // a table is one site's: four sites are four tables, and the second of a site sits with the first. A machine with no screen has its box and its lamps, and no newspaper
  t.take([], true); crew.all.length = 0; const at4 = ["a.co", "b.co", "c.co", "d.co", "a.co", "b.co"].map((site, i) => G(i + 40, { on: "server", robot: true, pages: [{ site, path: "/", ago: 9 }] })); t.take(at4, true);
  const rowOf = Object.fromEntries([...t.readers.values()].map((a) => [a.g.id, a.seat.row])), sat = at4.map((g) => rowOf[g.id]); assert.equal(new Set(sat).size, 4); assert.deepEqual([sat[4], sat[5]], [sat[0], sat[1]]); assert.deepEqual([n("server"), n("server-lights"), n("newspaper"), n("robot-lap")], [6, 6, 0, 6]);
  // a long name is cut to its place, never over the edge
  pen.font = "700 46px x"; const long = fit(pen, "a-very-long-name-of-a-site.digital-office.co.il", 252, 46, 26); assert.ok(long.endsWith("…") && pen.measureText(long).width <= 252 && fit(pen, "bina.co.il", 252, 46, 26) === "bina.co.il"); said = []; paint(pen, 7, { name: "דואר", of: "vps1", icon: "mail" }, true); assert.ok(said.every(([, x, y]) => x >= 768 && x <= 1152 && y >= 384 && y <= 768), "in its own square");
  { const f = new Terrace(mats, ground, crew, time, { ...t.o, chairs: H.cafe.map((c) => ({ ...c, who: null })) }), b = process.cpuUsage(); f.spent = false; f.ways(f.seats[20]); console.log(`a way to a bench: ${Math.round(process.cpuUsage(b).user / 1000)} ms, once for each bench`); }
  console.log(`${flat.length + H.cafe.length} places, 200 guests: ${draws.length} draws, ${Math.round(tris / 1000)}k triangles, seated in ${Math.round(took)} ms`); console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
