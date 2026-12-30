// The apps' hall (apps.js, DGO-4690): every app of the herd has a desk of its own, one reaches each of them on foot, and the page on it is the app alone.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, writeFileSync, copyFileSync, rmSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), src = (n) => readFileSync(join(S, n), "utf8");
const D = mkdtempSync(join(tmpdir(), "apps-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
// a canvas that keeps what was written on it, and nothing else of a browser
const said = [], pen = () => new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: String(t).length * 9 }) : k === "fillText" ? (t) => said.push(String(t)) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray((w || 1) * (h || 1) * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => ((o[k] = v), true) });
const frames = []; globalThis.Path2D = class { roundRect() {} arc() {} ellipse() {} moveTo() {} lineTo() {} closePath() {} };
globalThis.document = { createElement: (t) => { const e = { style: {}, setAttribute() {}, remove() { this.gone = true; }, getContext: pen, blur() {} }; if (t === "iframe") frames.push(e); return e; }, body: { prepend() {}, classList: { toggle() {} } } }; globalThis.self ??= globalThis; globalThis.window ??= globalThis;
for (const n of readdirSync(join(S, "world"))) writeFileSync(join(D, n), src(`world/${n}`).replaceAll('"three"', '"./three.min.js"'));
copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
const at = (n) => import(pathToFileURL(join(D, n))), THREE = await at("three.min.js"), { Ground, materials } = await at("kit.js"), { hall, APPS, DESKS } = await at("hall.js"), { plan, Apps, DESK, W, H, MID, LIFT } = await at("apps.js"), { known } = await at("icons.js");

// ── where they stand: inside the hall, a step between them, whatever number the herd gives ──
for (const groups of [[1], [40, 26, 12, 3], [40, 26, 12, 3, 1, 1], [3, 3], [30, 30, 30, 20], [60, 40, 20]]) {
  const all = plan(groups); assert.deepEqual(all.map((g) => g.length), groups); const flat = all.flat();
  for (const [i, p] of flat.entries()) {
    assert.ok(p.x - DESK[0] / 2 > APPS.x0 + 1.2 && p.x + DESK[0] / 2 < APPS.x1 - 1.2 && p.z < APPS.z0 - 3 && p.z > APPS.z1 + 2, `${groups}: a desk stands in the wall`);
    for (const q of flat.slice(i + 1)) assert.ok(Math.abs(p.x - q.x) > DESK[0] + 0.2 || Math.abs(p.z - q.z) > DESK[1] + 1.4, `${groups}: two desks, one place`);
  }
  for (const g of all) for (let i = 1; i < g.length; i++) assert.ok(g[i].z < g[i - 1].z || (g[i].z === g[i - 1].z && g[i].x < g[i - 1].x), "from the front to the back, and from the right");
}
assert.ok(plan([4], APPS, false)[0][1].x > plan([4], APPS, false)[0][0].x, "in English a row is read from the left");

// ── the hall as it is built, with a herd in it ──
const mats = materials(), ground = new Ground(), T = (he) => he, app = (o, n) => [...Array(n)].map((_, i) => ({ id: `app${i}.${o}`, name: `יישום ${i} ${o}`, name_en: `app ${i}`, icon: "calendar" })), cam = { fov: 78, aspect: 390 / 844 };
const herd = [{ id: "mac", home: false, he: "המקבוק", en: "Mac", up: false, here: false, apps: app("mac", 3) }, { id: "white", home: true, he: "המחשב הלבן", en: "HP", up: true, here: false, apps: app("hp", 40) }, { id: "dell", home: false, he: "הדל", en: "Dell", up: true, here: true, apps: app("dell", 26).map((a) => ({ ...a, id: a.id.split(".")[0] })) }, { id: "vps", home: false, he: "השרת", en: "vps1", up: true, here: false, apps: app("vps1", 12) }];
const house = hall(mats, ground), before = ground.walls.length, apps = new Apps(mats, ground, { T, N: String, touch: true, calm: true, level: 1, here: ".dell", src: (id) => "/?bare=1#/m/" + id });
assert.ok(apps.take(herd)); assert.equal(apps.desks.length, 81); assert.equal(apps.desks[0].office, "המחשב הלבן", "the DGO whose house it is stands first");
for (const d of apps.desks) assert.ok(said.includes(d.name), `${d.name} is written on no screen`); for (const o of herd) assert.ok(said.includes(o.he), `${o.he} is written nowhere`); assert.ok(said.some((s) => s === "המקבוק · לא מחובר עכשיו"), "a computer that is off is said so on its desks");
assert.equal(apps.take(JSON.parse(JSON.stringify(herd))), false, "the same herd is not built twice");

// ── on foot: from the wing's aisle to a place before every desk, and out by the door ──
const step = 0.25, key = (x, z) => Math.round(x / step) + "," + Math.round(z / step), seen = new Map(), todo = [[43.25, -17]]; seen.set(key(43.25, -17), 1);
while (todo.length) { const [x, z] = todo.pop(); for (const [dx, dz] of [[step, 0], [-step, 0], [0, step], [0, -step]]) { const k = key(x + dx, z + dz); if (seen.has(k) || x + dx < 24 || x + dx > 63 || z + dz < -50 || z + dz > -15) continue; const p = ground.move({ x, z, y: 0, ground: 0 }, dx, dz); if (Math.hypot(p.x - x - dx, p.z - z - dz) > 0.02) continue; seen.set(k, 1); todo.push([x + dx, z + dz]); } }
const near = (x, z, r = 0.3) => { for (let i = -r; i <= r; i += step / 2) for (let j = -r; j <= r; j += step / 2) if (seen.has(key(x + i, z + j))) return true; return false; };
for (const d of apps.desks) assert.ok(near(d.x, d.z + 1), `nobody can walk to ${d.name}`);
assert.ok(house.within(43.2, -40) && !house.within(43.2, -46)); { const g = new Ground(); hall(mats, g); g.floor(() => 0); let p = { x: 61 - 35.6 * 0.5, z: -42, y: 0, ground: 0 }; for (let i = 0; i < 40; i++) p = g.move(p, 0, -0.1); assert.ok(p.z < APPS.z1 - 1, "the door at the end does not open"); p = { x: 50, z: -42, y: 0, ground: 0 }; for (let i = 0; i < 40; i++) p = g.move(p, 0, -0.1); assert.ok(p.z > APPS.z1, "one walks out through the glass"); }

// ── a desk one sits down to: the app alone, one page at a time, and nothing of a computer that is off ──
const d0 = apps.desks[0], d1 = apps.desks[50], off = apps.desks.find((d) => !d.up), p0 = apps.sit(d0, cam); assert.ok(apps.on && frames.length === 1 && frames[0].src === "/?bare=1#/m/" + d0.id && frames[0].title === d0.name);
assert.ok(p0.at[1] < 0 && Math.abs(p0.at[1] + 1.62 - (MID + LIFT)) < 1e-9, "his eyes are not at the screen's middle"); assert.ok(p0.at[2] > d0.z + DESK[1] / 2, "he sits inside the desk"); assert.ok(MID + LIFT - W / 2 > 0.77, "turned to stand, the screen goes into the desk");
apps.sit(d1, cam); assert.ok(frames.length === 2 && frames[0].gone && !frames[1].gone, "two pages live at once"); apps.sit(null); assert.ok(!apps.on && !frames[1].gone, "whoever gets up leaves the app on its screen"); apps.sit(d1, cam); assert.equal(frames.length, 2, "coming back to it opens nothing again");
apps.sit(off, cam); assert.equal(frames.length, 2, "a page was opened of a computer that is off"); assert.ok(said.includes("המחשב שלו לא מחובר עכשיו"));
const ray = new THREE.Raycaster(new THREE.Vector3(d1.x, 1.6, d1.z + 2.2), new THREE.Vector3(0, -0.12, -1).normalize()); assert.equal(apps.hit(ray).d, d1, "a touch goes to another desk");

// ── the console he looks from: what it shows is opened by the name it has there, and what it does not show is said, and not opened ──
{ const one = (id) => apps.get(id), n = frames.length; assert.equal(apps.tile(one("app3.hp")), "app3.hp"); assert.equal(apps.tile(one("app3")), "app3.dell", "this DGO's own app has its DGO's name on another's console");
  apps.tiles = new Set(["app0", "app1", "app5", "app3.hp", "app4.hp", "app3.dell", "app0.mac"]); assert.equal(apps.owner(), "vps1"); assert.deepEqual(["app3.hp", "app5.hp", "app3", "app4", "app1.vps1", "app7.vps1"].map((id) => apps.tile(one(id))), ["app3.hp", null, "app3.dell", null, "app1", null]);
  apps.sit(one("app5.hp"), cam); assert.equal(frames.length, n, "a page was opened that the console does not have"); assert.ok(said.includes("הלשכה שדרכה נכנסת לא מציגה אותו")); apps.sit(null); apps.tiles = null; }

// ── the herd changed while he sits: his page stays if his desk stands where it stood; a desk that moved, he is set down at again ──
{ const put = (l) => { apps.take(l); return apps.again(); }, all = JSON.parse(JSON.stringify(herd)), last = apps.desks[39], page = () => frames.at(-1); apps.sit(last, cam); const f = page(), old = apps.at; all[0].up = true; assert.equal(put(all), ""); assert.ok(apps.on && !f.gone && apps.at !== old && apps.at === apps.get(last.id), "a computer came back, and the page he works in was closed");
  all[1].apps.shift(); const to = put(all); assert.equal(to, "app/" + last.id); assert.ok(f.gone && !apps.on && !apps.live.root.visible, "the screen he sat at hangs where his desk is not"); apps.sit(apps.get(last.id), cam); assert.ok(!page().gone && page() !== f);
  all[1].apps = all[1].apps.filter((a) => a.id !== last.id); assert.equal(put(all), "apps", "his desk is no more, and nobody takes him from there"); assert.ok(page().gone); assert.equal(put(herd), "", "whoever sits nowhere is taken somewhere"); }

// ── on the owner's phone the console stands in no frame of a guest's page (msg 9358): no page is asked for, the glass says to touch it, and a touch opens it round the world ──
{ const { Post } = await at("post.js"), d = apps.desks[0], n = frames.length, there = globalThis.top; globalThis.top = { location: {} }; assert.equal(Post.out(apps.page(d)), false, "elsewhere a screen leaves the world");
  Post.shut = (s) => s.startsWith("/?bare=1#"); apps.leave(); said.length = 0; apps.sit(d, cam); assert.ok(apps.on && frames.length === n, "a page the phone refuses was asked for"); assert.ok(said.includes("נגיעה פותחת במסך מלא"), "the glass does not say what to do");
  apps.live.bring(); assert.ok(apps.live.tall && apps.live.up, "on a screen that stands the words lie on their side"); const k = said.length; apps.live.bring(); assert.equal(said.length, k, "the glass is written again in every picture"); assert.ok(Post.out(apps.page(d)) && globalThis.top.location.href === "/#/m/" + d.id, "a touch does not open the app"); assert.equal(Post.out(null), false);
  const desk = new Post(mats, new Ground(), { src: "/?bare=1#/", T, touch: true, calm: true }); desk.lend({ x: 0, z: 0 }); assert.ok(!desk.desk && frames.length === n, "a computer on a desk asks for the console"); desk.show("/?bare=1#/m/bina.hp/?s=7", "x", { position: {} }); assert.equal(globalThis.top.location.href, "/#/m/bina.hp/?s=7", "a conversation does not open"); assert.equal(frames.length, n);
  apps.sit(null); Post.shut = () => false; globalThis.top = there; apps.sit(d, cam); assert.equal(frames.length, n + 1, "on a computer it is in the world, as it was"); apps.sit(null); }

// ── the herd changed: what stood is gone, with its walls ──
apps.sit(apps.desks[50], cam); assert.ok(apps.take([{ ...herd[1], apps: herd[1].apps.slice(0, 5) }])); assert.equal(apps.again(), "apps"); assert.ok(!apps.on && frames.at(-1).gone, "he sits at a desk that is no more"); assert.equal(ground.walls.length, before + 5 * 4); apps.take([]); assert.equal(ground.walls.length, before);
for (const d of DESKS.filter((q) => q.x > APPS.x0)) assert.ok(d.z > APPS.z0 + 3, "a conversation's desk stands in the way in");
assert.ok(known("calendar") && known("app"));
assert.match(src("world/main.js"), /\?bare=1#\/m\//, "an app opens on its desk with the whole console round it");
console.log("apps: ok");
