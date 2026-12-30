// Who is at an app now, over its desk (active.js, DGO-4678): the plate's words, where it stands, and what a page says of what he has open himself.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, writeFileSync, copyFileSync, rmSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), src = (n) => readFileSync(join(S, n), "utf8");
const D = mkdtempSync(join(tmpdir(), "active-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
const said = [], pen = () => new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: String(t).length * 9 }) : k === "fillText" ? (t) => said.push(String(t)) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray((w || 1) * (h || 1) * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => ((o[k] = v), true) });
globalThis.Path2D = class { roundRect() {} arc() {} ellipse() {} moveTo() {} lineTo() {} closePath() {} };
globalThis.document = { createElement: () => ({ style: {}, setAttribute() {}, remove() {}, getContext: pen, blur() {} }), body: { prepend() {}, classList: { toggle() {} } } }; globalThis.self ??= globalThis; globalThis.window ??= globalThis;
for (const n of readdirSync(join(S, "world"))) writeFileSync(join(D, n), src(`world/${n}`).replaceAll('"three"', '"./three.min.js"'));
copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
const at = (n) => import(pathToFileURL(join(D, n))), THREE = await at("three.min.js"), { Ground, materials } = await at("kit.js"), { Apps, W, MID, H } = await at("apps.js"), { Signs, words, MOST } = await at("active.js");

// ── the words ──
const T = (he) => he, N = String;
assert.deepEqual(words([{ who: "dana", ago: 5, you: true }, { n: 1, ago: 130 }], T, N), { s: "ok", he: "אני · עכשיו  עזריה · לפני 2 דק׳", en: "Me · now  Azaria · 2 min ago" });
assert.deepEqual(words([{ n: 3, ago: 70 }, { who: "dana", ago: 300 }, { who: "noam", ago: 400 }, { who: "ruth", ago: 500 }], T, N), { s: "quiet", he: "עזריה ב־3 שיחות · לפני דקה  dana · לפני 5 דק׳  ועוד 2", en: "Azaria in 3 conversations · a minute ago  dana · 5 min ago  and 2 more" });

// ── the plates: over the very desk, in the hall and on a floor ──
const app = (o, n) => [...Array(n)].map((_, i) => ({ id: `app${i}.${o}`, name: `יישום ${i} ${o}`, name_en: `app ${i}`, icon: "calendar" })), cam = { fov: 78, aspect: 390 / 844 };
const herd = [{ id: "white", home: true, he: "הלבן", en: "HP", up: true, here: false, apps: app("hp", 40) }, { id: "dell", home: false, he: "הדל", en: "Dell", up: true, here: true, apps: app("dell", 6).map((a) => ({ ...a, id: a.id.split(".")[0] })) }];
const apps = new Apps(materials(), new Ground(), { T, N, touch: true, calm: true, level: 1, here: ".dell", src: (id) => "/?bare=1#/m/" + id }); apps.take(herd);
const hall = new THREE.Group(), under = new THREE.Group(); let now = 1e9; const signs = new Signs(apps, { T, N, into: (d) => (d.y < 0 ? under : hall), clock: () => now }), of = (id) => apps.get(id), plates = () => hall.children.length;
signs.take({ "app3.hp": [{ n: 1, ago: 20 }], app2: [{ who: "dana", ago: 200 }] }); assert.equal(plates(), 2);
{ const d = of("app3.hp"), o = signs.of.get(d), m = o.children[0], p = m.getWorldPosition(new THREE.Vector3()); assert.ok(Math.abs(p.x - d.x) < 1e-6 && p.y - 0.15 > MID + H / 2 + 0.02 && p.y < 2.1, "the plate stands in the screen, or far over it"); assert.ok(said.some((s) => s.startsWith("עזריה")));
  assert.ok(m.geometry.parameters.width < 1.7, "it is wider than from one desk to the next"); const n = said.length; signs.take({ "app3.hp": [{ n: 1, ago: 24 }], app2: [{ who: "dana", ago: 204 }] }); assert.equal(said.length, n, "the same words are drawn again"); assert.equal(signs.of.get(d), o);
  signs.take({ "app3.hp": [{ n: 1, ago: 90 }] }); assert.ok(said.length > n && plates() === 1, "whoever left is still written there"); }
{ const laid = [{ ...of("app3.hp"), key: "+1", x: 40, z: -30, y: -30, turn: Math.PI / 2, small: false, box: { w: 1, d: 1, from: -30, to: -28.2 }, size: { w: 2.4, h: 1.35, mid: 1.6 } }, { ...of("app3.hp"), key: "+2", x: 42, z: -30, y: -30, turn: 0, small: true, box: { w: 1, d: 1, from: -30, to: -29 }, size: null }];
  apps.lay("floor", laid); signs.tick(); assert.equal(under.children.length, 1, "on the app's own floor: over its screen, and not over every small thing that carries it"); const p = under.children[0].children[0].getWorldPosition(new THREE.Vector3()); assert.ok(p.y > -28.2 && p.y < -27.7 && p.x > 40 && Math.abs(p.z + 30) < 1e-6, "it stands on the side the screen looks to"); const o = under.children[0]; signs.tick(); assert.equal(under.children[0], o); apps.lay("floor", []); signs.tick(); assert.equal(under.children.length, 0); }
{ const d = of("app3.hp"); apps.sit(d, cam); signs.tick(); assert.equal(signs.of.get(d).visible, false, "a telephone's screen stands up into the plate"); apps.sit(null); signs.tick(); assert.equal(signs.of.get(d).visible, true); }
{ const more = JSON.parse(JSON.stringify(herd)); more[1].apps.push({ id: "app9", name: "חדש", name_en: "new", icon: "calendar" }); const was = of("app3.hp"); apps.take(more); signs.tick(); assert.ok(of("app3.hp") !== was && signs.of.has(of("app3.hp")) && !signs.of.has(was) && plates() === 1, "the desks were built again, and the plate hangs where none stands"); }
signs.take(Object.fromEntries(apps.desks.map((d) => [d.id, [{ n: 1, ago: 1 }]]))); assert.equal(plates(), MOST); signs.take(undefined); assert.equal(plates(), 0, "an older server says nothing");
signs.take({ "app3.hp": [{ n: 1, ago: 100 }], app3: [{ who: "dana", ago: 10 }] }); assert.equal(signs.line([of("app3.hp"), of("app3")]), "dana · עכשיו  עזריה · לפני 2 דק׳", "a floor of two computers has one line"); assert.equal(signs.line([of("app4.hp")]), "");

// ── what he has open himself: the desk he sat at in this world, and what his console says ──
signs.was.clear(); assert.equal(signs.said(), ""); apps.sit(of("app7.hp"), cam); assert.equal(signs.said(), "at=app7.hp~0"); now += 65000; assert.equal(signs.said(), "at=app7.hp~0", "he still sits there"); apps.sit(null); now += 65000; assert.equal(signs.said(), "at=app7.hp~65");
{ const off = JSON.parse(JSON.stringify(herd)); off[0].up = false; apps.take(off); apps.again(); apps.sit(of("app9.hp"), cam); assert.ok(apps.on && !signs.said().includes("app9"), "a desk whose computer is off is an app he has open"); apps.sit(null); apps.take(herd); apps.again(); }
apps.tiles = new Set(["app5.hp", "app4.dell", "app0"]); signs.heard([["app5.hp", 30], ["app4.dell", 0], ["nosuch", 0], ["app5.hp", 9999], ["app5.hp", -1], "app5.hp", null, ["app5.hp", "2"]]); assert.equal(signs.said(), "at=app4~0,app5.hp~30,app7.hp~65", "an app is told by the name the herd has for it, and not the console's"); signs.heard([["app5.hp", 300]]); assert.ok(signs.said().includes("app5.hp~30"), "an older word takes back a newer one");
now += 601000; assert.equal(signs.said(), "", "after ten minutes he is not at it"); for (let i = 0; i < 9; i++) signs.opened("app" + i, i); assert.equal(signs.said().split(",").length, 6);
console.log("active: ok");
