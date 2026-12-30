// What lies before whoever works is his conversation's own, stands on his desk and not in it, and a touch on it says what it is of.
import assert from "node:assert/strict";
import { readFileSync, writeFileSync, copyFileSync, mkdtempSync, rmSync } from "node:fs";
import { dirname, join } from "node:path"; import { tmpdir } from "node:os"; import { fileURLToPath, pathToFileURL } from "node:url";
const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), src = (n) => readFileSync(join(S, n), "utf8"), D = mkdtempSync(join(tmpdir(), "lies-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
let wrote = []; const made = [];                               // every word that was drawn, and on which picture
globalThis.document = { createElement: () => { const c = { width: 0, height: 0, words: [] }, x = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: String(t).length * 11 }) : k === "fillText" ? (t, a, b) => { wrote.push(t); c.words.push([t, a, b]); } : () => {}), set: (o, k, v) => ((o[k] = v), true) }); c.getContext = () => x; made.push(c); return c; } };
globalThis.self = globalThis.window = globalThis;
for (const n of ["kit", "lies", "hall"]) writeFileSync(join(D, n + ".js"), src(`world/${n}.js`).replaceAll('"three"', '"./three.min.js"')); copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
const THREE = await import(pathToFileURL(join(D, "three.min.js"))), { Lies, SHEETS, SHEET, SIDE, REACH, CUBE, rows } = await import(pathToFileURL(join(D, "lies.js"))), { DESKS, GROUP } = await import(pathToFileURL(join(D, "hall.js")));
const mat = new THREE.MeshBasicMaterial(), mats = new Proxy({}, { get: () => mat }), root = new THREE.Group(), lies = new Lies(root, mats, { T: (he) => he, HE: true, ACT: { tool: "עובד", write: "כותב" }, group: GROUP });
const d = DESKS[4], s = { id: "a", title: "השולחן", now: "מריץ בדיקה", act: "tool", model: "claude-x", held: 400000 }, more = { log: [["you", "ED: תבנה שולחן"], ["him", "מתחיל לבנות את השולחן"]], steps: ["קורא את הקוד", "מריץ בדיקה"], tasks: [["DGO-4662", "השולחן של כל עזריה"], ["MEET-106", ""]], media: [["picture", "a.png"], ["film", "b.mp4"]] };

// the words are his, and all of them are there
lies.lay(d, s, more); for (const w of ["עובד", "x", "השולחן", "ED: תבנה שולחן", "מתחיל לבנות את השולחן", "קורא את הקוד", "DGO-4662", "MEET-106", "השולחן של כל", "עזריה"]) assert.ok(wrote.includes(w), "not on the desk: " + w);
// nothing is drawn again while nothing changed, and a server of before (no `desks`) still has a screen
wrote = []; lies.lay(d, s, structuredClone(more)); assert.equal(wrote.length, 0, "drawn again for nothing"); lies.lay(d, s, { ...more, log: [...more.log, ["him", "סיימתי"]] }); assert.ok(wrote.includes("סיימתי")); assert.ok(!wrote.includes("DGO-4662"), "a sheet is drawn again for a word");
const e = DESKS[1]; lies.lay(e, { ...s, id: "b" }, undefined); const q = lies.of.get(e); assert.ok(!q.sheets.visible && !q.cubes.visible); assert.ok(wrote.includes("מריץ בדיקה"));

// on the desk: over its top, inside its edges, and none in another's place
root.updateMatrixWorld(true); const p = lies.of.get(d), box = (o) => new THREE.Box3().setFromObject(o, true), top = 0.755, P = p.sheets.geometry.attributes.position, sheet = (i) => { const b = new THREE.Box3(), v = new THREE.Vector3(); for (let j = i * 6; j < i * 6 + 6; j++) b.expandByPoint(v.fromBufferAttribute(P, j)); return b; };
const flat = (b) => [b.min.x, b.max.x, b.min.z, b.max.z], apart = (a, b) => a[1] <= b[0] || b[1] <= a[0] || a[3] <= b[2] || b[3] <= a[2], keys = [-0.21, 0.21, 0.07, 0.21], foot = [-0.13, 0.13, -0.33, -0.15], glass = [-0.43, 0.43, -0.27, -0.23];
const side = box(p.g.children[1]), books = box(p.pile), cubes = box(p.cubes), local = (b) => [b.min.x - d.x, b.max.x - d.x, b.min.z - d.z, b.max.z - d.z], all = { keys, foot, side: local(side), books: local(books), cubes: local(cubes) }; SHEETS.forEach((_, i) => (all["sheet" + i] = flat(sheet(i))));
for (const [n, b] of Object.entries(all)) assert.ok(b[0] > -0.875 && b[1] < 0.875 && b[2] > -0.42 && b[3] < 0.41, `${n} hangs over the desk's edge: ${b.map((x) => x.toFixed(3))}`);
for (const [n, b] of [["side", side], ["books", books], ["cubes", cubes]]) assert.ok(b.min.y > top - 0.002 && b.min.y < top + 0.01, `${n} does not stand on the desk: ${b.min.y}`); assert.ok(sheet(0).min.y > top);
const names = Object.keys(all); for (const a of names) for (const b of names) if (a < b && !(/sheet/.test(a) && /sheet/.test(b))) assert.ok(apart(all[a], all[b]), `${a} is in ${b}`); assert.ok(apart(all.side, glass) && apart(all.books, glass), "beside the big screen, not in it");
for (const [a, b] of [[0, 2], [1, 3]]) assert.ok(all["sheet" + a][0] !== all["sheet" + b][0]); assert.ok(sheet(1).min.y > sheet(0).min.y, "sheets that touch lie one over the other, and do not flicker");
// a sheet is read from where he sits: its words begin at the far side and go to the right of whoever looks there
{ const uv = p.sheets.geometry.attributes.uv, near = (i) => [P.getX(i) - SHEETS[0][0], P.getZ(i) - SHEETS[0][1]]; const [ax, az] = near(0), [bx] = near(1), [, cz] = near(2); assert.ok(uv.getY(0) === 0 && az > 0 && uv.getY(2) === 1 && cz < 0, "upside down"); assert.ok(bx > ax && uv.getX(1) > uv.getX(0), "mirrored"); }

// a touch says what is under it
const ray = (to, from = [d.x + 0.3, 1.7, d.z + 1.5]) => new THREE.Raycaster(new THREE.Vector3(...from), new THREE.Vector3(...to).sub(new THREE.Vector3(...from)).normalize()), on = (i) => [d.x + SHEETS[i][0], top, d.z + SHEETS[i][1]];
assert.deepEqual([0, 1].map((i) => lies.hit(ray(on(i))).task), more.tasks); assert.equal(lies.hit(ray(on(2))), null, "a sheet that is not there"); assert.equal(lies.hit(ray(on(3))), null);
for (const to of [[d.x - 0.2, 1.2, d.z - 0.229], [d.x + SIDE.x, SIDE.y, d.z + SIDE.z], [d.x - 2 * 0.1, top + CUBE / 2, d.z - 0.05]]) { const h = lies.hit(ray(to)); assert.ok(h && h.task === null && h.id === "a" && h.title === "השולחן", "a touch on " + to); }
assert.equal(lies.hit(ray(on(0), [d.x, 1.7, d.z + REACH + 1])), null, "from across the hall"); assert.equal(lies.hit(ray([d.x, 1.2, d.z - 0.229], [d.x, 1.6, d.z - 3])), null, "through the back of his screen");

// at the group's table there is a screen alone; whoever leaves takes his things with him
const stool = { stool: true, x: GROUP.x + 1.6, z: GROUP.z, turn: -Math.PI / 2 }; lies.lay(stool, { ...s, id: "g" }, more); assert.equal(lies.of.get(stool).sheets, undefined);
let gone = 0; for (const m of [p.m, p.sheets, p.steps]) m.geometry.addEventListener("dispose", () => gone++); const kids = root.children.length; lies.clear(d); lies.clear(d); assert.equal(gone, 3); assert.equal(root.children.length, kids - 2); assert.equal(lies.hit(ray(on(0))), null);
lies.lay(d, { ...s, id: "c", title: "" }, { ...more, tasks: Array.from({ length: 9 }, (_, i) => ["DGO-" + i, "x"]) }); assert.equal(lies.of.get(d).tasks.length, SHEETS.length);
assert.deepEqual(rows({ measureText: (t) => ({ width: t.length }) }, "אחת שתיים שלוש ארבע", 9, 2), ["אחת שתיים", "שלוש ארבע"]); assert.deepEqual(rows({ measureText: (t) => ({ width: t.length }) }, "אחת שתיים שלוש ארבע חמש", 9, 1), ["אחת שתיים…"]);
assert.deepEqual(rows({ measureText: (t) => ({ width: t.length }) }, "a very-long-name.jpg b", 6, 9), ["a", "very-l", "ong-na", "me.jpg", "b"]);
// a cube shows the picture itself, once it came; it is then what a touch on it opens, and before that the conversation is
{ const asked = []; globalThis.Image = class { constructor() { this.naturalWidth = 90; this.naturalHeight = 160; asked.push(this); } }; const L = new Lies(root, mats, { T: (he) => he, HE: true, ACT: { tool: "עובד" }, group: GROUP, src: (id, key) => `media/${id}/${key}` }), at = DESKS[6];
  L.lay(at, { ...s, id: "e" }, { ...more, media: [["sound", "b.ogg"], ["picture", "far.png"], ["film", "c.mp4", "k3"], ["picture", "a.jpg", "k1"]] }); root.updateMatrixWorld(true); const v = L.of.get(at), touch = (i) => L.hit(ray([at.x + (i - 2) * 0.1, top + CUBE / 2, at.z - 0.05], [at.x + (i - 2) * 0.1, 1.7, at.z + 1.2])).media;
  assert.deepEqual(asked.map((i) => i.src), ["media/e/k1?small=1"], "a picture that can be had is asked for, and nothing else"); assert.equal(touch(0), null); const was = v.film.t.version; asked[0].onload(); assert.ok(v.film.t.version > was);
  assert.deepEqual([0, 1, 2, 3].map(touch), [["picture", "a.jpg", "k1"], ["film", "c.mp4", "k3"], null, null]);
  L.lay(at, { ...s, id: "e" }, { ...more, media: [["picture", "z.png", "k9"]] }); const drawn = v.film.t.version; asked[0].onload(); assert.equal(v.film.t.version, drawn, "a picture that came late is not of the cube that stands there now"); const waits = [], real = globalThis.setTimeout; globalThis.setTimeout = (f, ms) => waits.push([f, ms]); const z = asked[1]; for (let k = 0; k < 5; k++) { z.src = ""; z.onerror(); if (waits.length > k) { waits[k][0](); assert.equal(z.src, "media/e/k9?small=1", "asked for again"); } }
  assert.deepEqual(waits.map((w) => w[1]), [60000, 60000, 60000], "three times and no more"); L.clear(at); z.src = ""; waits[0][0](); globalThis.setTimeout = real; assert.equal(z.src, "", "nobody asks for a desk that is gone"); z.onload(); }
// what is opened: a task by the console's own link, a conversation by its screen alone
{ const L = new Lies(root, mats, { T: (he) => he, HE: true, ACT: {}, group: GROUP, ROOT: "/a/skycity/", CONSOLE: "https://c", talk: (id, alone) => `talk:${id}:${alone}` }), a = { id: "a/b", title: "שיחה" };
  assert.deepEqual([L.open({ ...a, task: ["DGO-1", "כותרת"] }), L.open({ ...a, media: ["picture", "p.png", "k 1"] }), L.open(a)], [["https://c/go/DGO-1", "DGO-1 · כותרת"], ["/a/skycity/media/a%2Fb/k%201?see=1", "p.png"], ["talk:a/b:true", "שיחה"]], "the task's page, the picture whole, and his conversation alone"); assert.match(src("world/main.js"), /air\(\.\.\.lies\.open\(lie\)\)/); }
console.log("lies: ok, " + names.length + " things on a desk, none in another"); process.exit(0);
