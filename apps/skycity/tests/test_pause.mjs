// A short rest (DGO-4663): from the desk to the sofas and back, on the real floor, and the telephone in his hand. node tests/test_pause.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, writeFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static"), dir = mkdtempSync(join(tmpdir(), "pause-")), three = pathToFileURL(join(at, "vendor/three.min.js")).href; let said = [];
const pen = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: t.length * 15 }) : k === "fillText" ? (t, x, y) => said.push([t, x, y]) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray(w * h * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => { o[k] = v; return true; } });
globalThis.document = { createElement: () => ({ width: 1, height: 1, getContext: () => pen, addEventListener() {} }) }; globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
try {
  for (const f of ["kit", "azaria", "hall", "green", "city", "self", "pause"]) writeFileSync(join(dir, f + ".mjs"), readFileSync(join(at, "world", f + ".js"), "utf8").replace(/from "three"/g, `from "${three}"`).replace(/from "\.\/(\w+)\.js"/g, 'from "./$1.mjs"'));
  const { Ground, materials } = await import(join(dir, "kit.mjs")), { hall, DESKS } = await import(join(dir, "hall.mjs")), { lawnAt } = await import(join(dir, "city.mjs")), { Crew, way, spot } = await import(join(dir, "azaria.mjs")), { stands, off, route } = await import(join(dir, "self.mjs")), { Pause, SEATS, onward, rows, screen } = await import(join(dir, "pause.mjs"));
  const ground = new Ground(), mats = materials(); hall(mats, ground); ground.floor(lawnAt); const bare = ground.walls.length, T = (he) => he, pause = new Pause(mats, ground, { T, HE: true, doing: (s) => ({ rest: "במנוחה קצרה", tool: "עובד" })[s.act] });

  // two sofas of three, inside the glass, clear of the terrace door and of what stood there before
  assert.equal(SEATS.length, 6); assert.ok(ground.walls.length > bare); const wall = (z) => 18.75 + (24.1 - z) / 30.35 * 6.65;
  for (const s of SEATS) { assert.ok(wall(s.z) - s.x > 0.45, "between him and the glass there is the sofa's back"); assert.ok(s.z > 12.4, "the door to the terrace is free"); assert.ok(Math.sin(s.turn) < -0.9, "he looks at the desks"); assert.notEqual(stands(ground, ...s.front, 0), null, "there is where to stand before the seat"); assert.ok(off(ground, s), "a visitor gets up from it"); assert.ok(route(ground, { x: 16.2, z: 11.1, ground: 0 }, s), "a visitor finds the way to it"); }
  for (const a of SEATS) for (const b of SEATS) assert.ok(a === b || Math.hypot(a.x - b.x, a.z - b.z) > 0.6, "each has his own room");
  assert.notEqual(stands(ground, 20.9, 11.4, 0), null, "and one still walks out to the terrace");

  // one who ends goes there on his feet, through nothing; his conversation goes on, and he is back at a desk; it ends for long, and he leaves by the rest hall's door
  const crew = new Crew(40), eye = { x: 0, y: 1.6, z: 40 }, aisle = (d) => [d.x + (d.x > 4 ? 0.7 : -0.7), d.z + (d.z > 16 ? 1.28 : d.z > 0 ? 2.35 : 2)]; let t = 0, gone = 0;
  const clear = (a) => { const seat = Math.min(...SEATS.map((s) => Math.hypot(s.x - a.x, s.z - a.z))) < 0.85; return seat || ground.walls.every((w) => { if (w.y0 > 1.7 || w.y1 < 0.4) return true; const ex = w.bx - w.ax, ez = w.bz - w.az, k = Math.max(0, Math.min(1, ((a.x - w.ax) * ex + (a.z - w.az) * ez) / (ex * ex + ez * ez || 1))); return Math.hypot(a.x - w.ax - ex * k, a.z - w.az - ez * k) > 0.12; }); };
  const run = (s, each = () => {}, done = () => false) => { for (const until = t + s; t < until && !done(); t += 1 / 30) { crew.tick(t, 1 / 30, eye); pause.tick(crew.all, 1 / 30, eye); each(); } }, S = (id, o = {}) => ({ id, kind: "talk", title: "תיקון המיילים", who: "ED", ask: "תבדוק למה המייל לא יצא", said: "מצאתי: התור היה עצור, והפעלתי אותו מחדש.", now: "", ...o });
  for (const d of DESKS) {
    const id = `${d.x}/${d.z}`, [x, z] = aisle(d), a = crew.add({ x, z, pose: "stand", s: S(id, { act: "tool" }) }); let bad = null; assert.ok(pause.sit(crew, a, S(id), way([x, z], "r2"))); run(110, () => { if (!clear(a)) bad = bad || [a.x.toFixed(1), a.z.toFixed(1)]; }, () => !a.path);
    assert.equal(bad, null, `${id}: through something at ${bad}`); assert.ok(a.low && a.home && a.pose === "phone" && Math.hypot(a.x - a.seat.x, a.z - a.seat.z) < 0.01, id); assert.equal(pause.at.size, 1);
    const b = pause.up(id); assert.equal(b, a); assert.equal(pause.up(id), null); assert.ok(pause.seats.every((s) => !s.who)); crew.send(b, [...onward(b, aisle(d)), aisle(d)]); run(110, () => { if (!clear(a)) bad = bad || [a.x.toFixed(1), a.z.toFixed(1)]; }, () => !a.path); assert.equal(bad, null, `${id}: back, through something at ${bad}`); assert.ok(Math.hypot(a.x - x, a.z - z) < 0.05); crew.drop(a);
  }
  // six seats, a seventh is told there is no room; whoever is back at a desk is not seated twice; the first look finds them seated
  const list = [..."abcdefg"].map((id) => S(id)); pause.take(list, crew, true, (id) => id === "a"); assert.deepEqual([...pause.at.keys()], [..."bcdefg"]); assert.equal(new Set(SEATS.map((s) => s.x)).size, 6); assert.ok(crew.all.every((a) => a.low)); assert.equal(pause.free().length, 0); assert.equal(pause.sit(crew, {}, S("h"), []), false);
  // one more ends while all sit: the oldest gets up first, so the new one has a seat, and nobody is there twice (what take() in main.js does, in its order)
  { const w = [...list.slice(2), S("n")], a = crew.add({ x: 9.1, z: 15.7, s: S("n") }), back = pause.clear(w, crew, (id) => id === "c", () => gone++); assert.deepEqual([...back.keys()], ["c"]); assert.equal(pause.free().length, 2); assert.ok(pause.sit(crew, a, S("n"), way([9.1, 15.7], "r2"))); pause.leave(back.get("c"), crew, () => gone++); pause.take(w.filter((s) => s.id !== "c"), crew, false, () => false); assert.deepEqual([...pause.at.keys()], [..."defgn"]); assert.equal(crew.all.filter((o) => o.s.id === "n").length, 1); run(12); assert.ok(a.low); crew.drop(pause.up("n")); }
  pause.take(list.slice(3), crew, false, () => false); assert.deepEqual([...pause.at.keys()], [..."defg"]); run(90); assert.equal(gone, 2, "two rested long enough, and are in the hall"); assert.equal(crew.all.length, 4); assert.equal(pause.phones.size, 4, "what they held went with them"); assert.equal(pause.free().length, 2);
  // got up while still on his way: he turns where he is, and does not go by a seat he never reached
  { const [x, z] = spot("w1"), a = crew.add({ x, z, s: S("z") }); pause.sit(crew, a, S("z"), way([x, z], "r2")); run(4); const was = [a.x, a.z]; assert.ok(!a.low); pause.up("z"); const p = onward(a, "d1i"); assert.ok(Math.hypot(p[0][0] - was[0], p[0][1] - was[1]) < 8); crew.drop(a); }

  // the telephone: in the hand of whoever walks or sits here, toward his own face; and turned to one who stands before him, not to one behind
  const v = (a) => { const p = pause.phones.get(a), { x, y, z, w } = p.root.quaternion; return { p, n: [2 * (x * z + w * y), 1 - 2 * (x * x + y * y)] }; }, a = pause.at.get("d"), to = (n, x, z) => (n[0] * (x - a.x) + n[1] * (z - a.z)) / Math.hypot(...n) / Math.hypot(x - a.x, z - a.z), f = [Math.sin(a.turn), Math.cos(a.turn)];
  Object.assign(eye, { x: a.x + f[0] * 12, z: a.z + f[1] * 12 }); run(2); let { p, n } = v(a); assert.ok(p.root.visible); assert.ok(n[0] * f[0] + n[1] * f[1] < 0, "he reads it"); assert.ok(Math.hypot(p.root.position.x - a.hand[0], p.root.position.z - a.hand[2]) < 0.09 && Math.abs(p.root.position.y - a.hand[1]) < 0.12, "it is in his hand");
  Object.assign(eye, { x: a.x + f[0] * 1.6, z: a.z + f[1] * 1.6 }); run(2); ({ n } = v(a)); assert.ok(to(n, eye.x, eye.z) > 0.95, "he shows it"); Object.assign(eye, { x: a.x - f[0] * 1.2, z: a.z - f[1] * 1.2 }); run(2); ({ n } = v(a)); assert.ok(n[0] * f[0] + n[1] * f[1] < 0, "over his shoulder it is read as he reads it");
  const w = crew.add({ x: 0, z: 22, s: S("w", { act: "tool", now: "מריץ את הבדיקות" }) }), g = crew.add({ x: 1, z: 22 }); run(0.2); assert.ok(!pause.phones.has(w), "at a desk his screen says it"); crew.send(w, [[9, 22]]); crew.send(g, [[9, 23]]); run(2); assert.ok(v(w).p.root.visible && !pause.phones.has(g), "whoever is no conversation holds none"); w.home = true; run(12); assert.ok(!pause.phones.has(w), "put down at the desk, and its picture is given back");

  // what is on it: the newest at the bottom, a long answer from its end
  const draw = (s) => { said = []; screen(pen, s, { T, HE: true, doing: "עובד" }); return said; }, y = (l, t) => l.find((r) => r[0].includes(t))?.[2]; let l = draw(S("q", { act: "tool", now: "מריץ את הבדיקות" })); assert.ok(y(l, "תבדוק") < y(l, "מצאתי") && y(l, "מצאתי") < y(l, "מריץ") && y(l, "מריץ") < 788, JSON.stringify(l)); assert.ok(y(l, "תיקון") < 92 && l.some((r) => r[0] === "ED · עובד"));
  l = draw(S("q", { said: "מילה ".repeat(80) + "סוף" })); assert.ok(l.some((r) => r[0].endsWith("סוף")) && l.some((r) => r[0].startsWith("…"))); assert.ok(l.every((r) => r[2] < 788)); assert.deepEqual(rows(pen, "", 100, 3), []); assert.deepEqual(rows(pen, "אחת שתיים שלוש", 80, 9).length, 3); draw({ id: "x", kind: "answer" });
  console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
