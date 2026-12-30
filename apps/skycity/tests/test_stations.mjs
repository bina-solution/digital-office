// An app's own station (stations.js, build.js, DGO-4674): a book is known by its cover and a computer by its name and light, what is so now is written on them without drawing the floor anew, and it is asked only while somebody is there.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, writeFileSync, copyFileSync, rmSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), D = mkdtempSync(join(tmpdir(), "stations-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
let said = [], fills = []; const pen = () => { const o = {}; return new Proxy(o, { get: (_, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: String(t).length * parseFloat(String(o.font || "").match(/([\d.]+)px/)?.[1] || 10) * 0.5 }) : k === "fillText" ? (t) => said.push(String(t)) : /^create|^get/.test(String(k)) ? (...a) => { const [w, h] = a.slice(-2); return { data: new Uint8ClampedArray(k === "getImageData" || k === "createImageData" ? w * h * 4 : 4), addColorStop() {} }; } : () => {}), set: (_, k, v) => { o[k] = v; if (k === "fillStyle") fills.push(v); return true; } }); };
globalThis.Path2D = class { roundRect() {} arc() {} ellipse() {} moveTo() {} lineTo() {} closePath() {} }; globalThis.document = { hidden: false, createElement: () => ({ style: {}, setAttribute() {}, getContext: pen }), body: { prepend() {}, classList: { toggle() {} } } };
for (const n of readdirSync(join(S, "world"))) writeFileSync(join(D, n), readFileSync(join(S, "world", n), "utf8").replaceAll('"three"', '"./three.min.js"')); copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
const at = (n) => import(pathToFileURL(join(D, n))), THREE = await at("three.min.js"), { Ground, materials, css } = await at("kit.js"), { STATIONS, LIGHT, fit } = await at("stations.js"), { PIECE } = await at("pieces.js"), { Built } = await at("build.js");
const T = (he) => he, mats = materials(), ground = new Ground();

// ── each is in the catalogue as any other piece, holds an app, and draws its own face ──
for (const p of STATIONS) { assert.equal(PIECE.get(p.id), p); assert.equal(p.holds, "app"); assert.equal(typeof p.draw, "function"); }
{ const x = { measureText: (t) => ({ width: t.length * parseFloat(x.font) * 0.5 }) }, font = (s) => `${s}px a`; const one = fit(x, "הלשכה הדיגיטלית", 300, 200, 60, font); assert.ok(one.rows.length * one.size * 1.2 <= 200 && one.rows.every((r) => r.length * one.size * 0.5 <= 300)); const long = fit(x, "Ashcenazi Zilberberg – Height jobs and more ".repeat(6), 200, 90, 60, font); assert.ok(long.size >= 13 && long.rows.length <= Math.max(1, Math.floor(90 / (long.size * 1.2)))); assert.deepEqual(fit(x, "", 10, 10, 20, font).rows, []); }

// ── a floor its app furnished, with a book, a computer, and a wall that is neither ──
const apps = { of: new Map(), desks: [], lay() {}, picture: () => new THREE.Texture(), alone: () => new THREE.Group() }, d = { id: "pcs", name: "מחשבים", icon: "box", up: true, here: true, x: 0, z: 0 }; apps.of.set("pcs", d);
const tower = { n: 3 }, me = { x: 900, z: 900, y: 0, ground: 0, yaw: 0 }; let changed = 0, gives = { ok: true, pieces: {}, floors: { pcs: [{ i: "pc-a", p: "rack", x: -4, z: 0, t: 0, path: "/c/a", name: "המחשב הלבן" }, { i: "book-x", p: "book", x: 0, z: 0, t: 0, path: "/b?p=X", name: "הלשכה הדיגיטלית" }, { i: "wall", p: "wall", x: 6, z: 0, t: 90, path: "/" }] } }, word = {}, asked = [];
globalThis.fetch = async (u) => { asked.push(u); return { ok: true, status: 200, json: async () => (u.includes("api/now") ? { ok: true, now: word } : u.includes("api/pieces") ? gives : { ok: true, v: 0, pieces: [] }) }; };
let clock = 1e6; performance.now = () => clock; const rest = () => new Promise((r) => setTimeout(r, 5));
const b = new Built({ mats, ground, T, N: String, apps, tower, me, ROOT: "/", changed: () => changed++ }), F = { key: "pcs", n: 3, on: [d] }; tower.dress(F); await rest(); b.tick(0.1);
const P = b.floor; assert.deepEqual(P.list.filter((r) => r.p !== "desk").map((r) => r.i).sort(), ["own:book-x", "own:pc-a", "own:wall"]); assert.deepEqual([...P.signs.keys()].sort(), ["own:book-x", "own:pc-a"], "the two draw their own faces, and nothing is said of the wall yet");
assert.ok(said.join(" ").includes("הלבן")); assert.ok(said.join(" ").includes("הדיגיטלית")); assert.ok(fills.includes(css("steel")), "a computer nobody spoke of yet does not pretend to work");

// ── what is so now: written on the thing itself, and the floor is not poured again for it ──
const count = () => asked.filter((u) => u.includes("api/now")).length; await rest(); assert.equal(count(), 1); assert.equal(asked.find((u) => u.includes("api/now")), "/api/now?app=pcs"); let pours = 0; const draw = P.draw.bind(P); P.draw = () => { pours++; draw(); };
word = { "pc-a": { s: "off", he: "לא עונה", en: "not answering" } }; said = []; fills = []; clock += 5000; b.tick(0.1); await rest(); assert.ok(said.join(" ").includes("לא עונה")); assert.ok(fills.includes(css(LIGHT.off))); assert.equal(pours, 0); const seen = changed;
clock += 5000; b.tick(0.1); await rest(); assert.equal(count(), 2, "with a word in hand it is asked twice a minute"); said = []; clock += 26000; b.tick(0.1); await rest(); assert.equal(count(), 3); assert.deepEqual(said, [], "the same word is not drawn twice"); assert.equal(changed, seen);
word = { ...word, wall: { s: "ok", he: "פגישה עכשיו · 3 משתתפים" } }; said = []; clock += 31000; b.tick(0.1); await rest(); assert.equal(pours, 1, "a plate is added where there was none"); assert.ok(said.join(" ").includes("פגישה עכשיו")); assert.ok(P.signs.has("own:wall"));
word = { "pc-a": word["pc-a"] }; clock += 31000; b.tick(0.1); await rest(); assert.equal(pours, 2); assert.ok(!P.signs.has("own:wall"), "the word is gone, and its plate with it");
word = {}; said = []; clock += 31000; b.tick(0.1); await rest(); assert.ok(!said.join(" ").includes("לא עונה"), "an app that went away says nothing, and its last word does not stand"); assert.equal(P.words, null);

// ── nobody asks for him who does not look, on a floor that has no such word, or when he left ──
{ let n = count(); document.hidden = true; clock += 90000; b.tick(0.1); await rest(); assert.equal(count(), n); document.hidden = false; word = null; b.tick(0.1); await rest(); assert.equal(count(), ++n); for (let i = 0; i < 4; i++) { clock += 60000; b.tick(0.1); await rest(); } assert.equal(count(), n, "an app that has no such word is asked once a visit"); tower.dress(null); clock += 60000; b.tick(0.1); await rest(); assert.equal(count(), n); word = {}; tower.dress(F); await rest(); b.tick(0.1); await rest(); assert.equal(P.words, null); }
// ── an old word is no word (the second reader): the server forgot the app, or nobody answers at all; and a word that comes late is not told on another floor ──
{ const wait = async (ms) => { clock += ms; b.tick(0.1); await rest(); }; word = { "pc-a": { s: "ok", he: "עובד" } }; await wait(5000); await wait(31000); assert.ok(P.words); word = null; await wait(31000); assert.equal(P.words, null, "the last word stands after there is none"); assert.ok(b.mute);
  tower.dress(null); b.tick(0.1); word = { "pc-a": { s: "ok", he: "עובד" } }; tower.dress(F); await rest(); await wait(10); assert.ok(P.words, "who comes back is not asked for"); const was = globalThis.fetch; globalThis.fetch = async (u) => (u.includes("api/now") ? { ok: false, status: 401, json: async () => ({}) } : was(u)); await wait(60000); assert.ok(P.words); await wait(61000); assert.equal(P.words, null, "a word nobody answers for stands for ever");
  let give; globalThis.fetch = (u) => (u.includes("api/now") ? new Promise((r) => { give = () => r({ ok: true, status: 200, json: async () => ({ ok: true, now: { "pc-a": { s: "off", he: "לא עונה" } } }) }); }) : was(u)); await wait(31000); tower.dress({ key: "other", n: 4, on: [{ ...d, id: "other" }] }); give(); await rest(); assert.equal(P.words, null, "one floor's word was told on another"); globalThis.fetch = was; }
console.log("stations ok");
