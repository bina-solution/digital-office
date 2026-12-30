// What is under the city (tower.js, DGO-4691): a floor for every app and not two, the last of them above the ground, a ride that ends where it said, and a floor one can walk.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, writeFileSync, copyFileSync, rmSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), src = (n) => readFileSync(join(S, n), "utf8");
const D = mkdtempSync(join(tmpdir(), "tower-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
const said = [], pen = () => new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? (t) => ({ width: String(t).length * 9 }) : k === "fillText" ? (t) => said.push(String(t)) : k === "createImageData" || k === "getImageData" ? (w, h) => ({ data: new Uint8ClampedArray((w || 1) * (h || 1) * 4) }) : k.startsWith?.("create") ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => ((o[k] = v), true) });
globalThis.Path2D = class { roundRect() {} arc() {} ellipse() {} moveTo() {} lineTo() {} closePath() {} };
globalThis.document = { createElement: () => ({ style: {}, setAttribute() {}, remove() {}, getContext: pen, blur() {} }), body: { prepend() {}, classList: { toggle() {} } } }; globalThis.self ??= globalThis; globalThis.window ??= globalThis;
for (const n of readdirSync(join(S, "world"))) writeFileSync(join(D, n), src(`world/${n}`).replaceAll('"three"', '"./three.min.js"'));
copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
const at = (n) => import(pathToFileURL(join(D, n))), { Ground, materials } = await at("kit.js"), { hall, APPS } = await at("hall.js"), { SOIL, BELOW, onIsland } = await at("city.js"), { Apps } = await at("apps.js"), { Tower, floors, floorY, height, fits, last, STOREY, LEAST, SPARE, CAB } = await at("tower.js"), { Built } = await at("build.js");

// ── the count the owner asked for, and the city that rises by it ──
assert.equal(LEAST, -BELOW); assert.equal(STOREY, 12, "a floor is three storeys high");
for (const n of [0, 1, 50, 51, 63, 81, 200]) { assert.ok(floorY(n - 1) >= -height(n) + SPARE - 1e-9 || n === 0, `${n} floors: the last is under the ground`); assert.ok(fits(height(n)) >= n, `${n} floors do not fit in the height they got`); }
assert.equal(height(3), LEAST, "a few floors leave the city where it was"); assert.equal(floorY(-1), 0); assert.ok(floorY(0) + STOREY <= -SOIL + 1e-9, "the first floor goes into the earth");
assert.ok(last(12) >= 2 && last(1000) <= 11, "a ride nobody waits for");

// ── an app of three computers has one floor and three desks on it ──
const T = (he) => he, app = (o, k) => ({ id: o ? `${k}.${o}` : k, name: "יישום " + k, name_en: k, icon: "calendar" }), herd = [{ id: "white", home: true, he: "הלבן", en: "HP", up: true, here: false, apps: ["bina", "calendar", "drive"].map((k) => app("hp", k)) }, { id: "dell", home: false, he: "הדל", en: "Dell", up: true, here: true, apps: ["bina", "draw"].map((k) => app("", k)) }, { id: "vps", home: false, he: "השרת", en: "vps1", up: false, here: false, apps: ["bina", "sites"].map((k) => app("vps1", k)) }];
const mats = materials(), ground = new Ground(); hall(mats, ground); const apps = new Apps(mats, ground, { T, N: String, touch: true, calm: true, level: 1, src: (id) => id }), tower = new Tower(mats, ground, { T, N: String, calm: false, apps }), built = new Built({ mats, ground, T, N: String, apps, tower, me: { x: 0, z: 0, yaw: 0, ground: 0 }, ROOT: "/", changed() {} });      // what stands on a floor is things one builds with (build.js)
apps.take(herd); const up = ground.walls.length; assert.equal(tower.take(apps.desks), LEAST); assert.deepEqual(tower.floors.map((f) => f.key).sort(), ["bina", "calendar", "draw", "drive", "sites"]); const bina = tower.floors.find((f) => f.key === "bina"); assert.equal(bina.on.length, 3);
for (const [x, z] of [[APPS.x0, APPS.z0], [APPS.x1, APPS.z0], [APPS.x1, APPS.z1], [APPS.x0, APPS.z1]]) assert.ok(onIsland(x, z), "the floors hang beyond the city's edge");

// ── down, and he who stands in it goes with it ──
const me = { x: CAB.x, z: CAB.z, y: 0, ground: 0 }; assert.equal(ground.at(me.x, me.z, 0), 0); assert.ok(tower.go(bina.n)); assert.ok(!tower.go(0), "two rides at once"); let came = "", n = 0, was = 0;
while (!came && n++ < 2000) { came = tower.tick(1 / 30); assert.ok(tower.y <= was + 1e-6, "it goes up on its way down"); was = tower.y; const under = ground.at(me.x, me.z, tower.y); assert.ok(under === tower.y || (tower.y > -0.55 && under === 0), "he falls out of the lift"); }
assert.equal(came, "came"); assert.equal(tower.n, bina.n); assert.equal(tower.y, floorY(bina.n)); assert.ok(tower.deep);
// out of the lift, to each of the app's desks, to the glass, and never through it
const y = tower.y, step = 0.25, key = (x, z) => Math.round(x / step) + "," + Math.round(z / step), seen = new Set(), todo = [[CAB.x, CAB.z]];
while (todo.length) { const [x, z] = todo.pop(); for (const [dx, dz] of [[step, 0], [-step, 0], [0, step], [0, -step]]) { const k = key(x + dx, z + dz); if (seen.has(k)) continue; const p = ground.move({ x, z, y, ground: y }, dx, dz); if (Math.hypot(p.x - x - dx, p.z - z - dz) > 0.02) continue; assert.ok(Math.abs(p.ground - y) < 0.1, "the floor is not level"); seen.add(k); todo.push([x + dx, z + dz]); assert.ok(p.x > APPS.x0 && p.x < APPS.x1 && p.z < APPS.z0 && p.z > APPS.z1, "he walked out through the glass"); } }
const near = (x, z) => { for (let i = -0.4; i <= 0.4; i += step / 2) for (let j = -0.4; j <= 0.4; j += step / 2) if (seen.has(key(x + i, z + j))) return true; return false; };
assert.equal(apps.laid.length, 3); for (const d of apps.laid) { assert.ok(near(d.x + 1, d.z), "nobody can walk to the app's desk"); assert.equal(apps.get(d.key), d); } assert.ok(near(APPS.x0 + 1, (APPS.z0 + APPS.z1) / 2 + 5), "one does not get to the window"); const p = tower.place(bina.n); assert.ok(near(p.at[0], p.at[2]) && p.at[1] === y, "he comes out where there is no room");
assert.ok(said.includes(bina.name) && said.includes(`קומה ${bina.n + 1} מתחת לעיר`));
const seat = apps.sit(apps.laid[0], { fov: 78, aspect: 0.46 }); assert.ok(seat.at[1] < y && seat.at[1] > y - 1 && seat.look[1] > y, "the desk he sits at is on another floor"); apps.sit(null);

// ── the herd changed under him; and home again: nothing of the floor stays ──
herd[0].apps.unshift(app("hp", "accounting")); apps.take(herd); tower.take(apps.desks); assert.equal(tower.floors[tower.n].key, "bina", "he was carried to another app's floor"); assert.equal(tower.y, floorY(tower.n));
herd.forEach((o) => { o.apps = o.apps.filter((a) => !a.id.startsWith("bina")); }); apps.take(herd); tower.take(apps.desks); assert.equal(tower.n, -1, "his floor is no more, and he stands on it"); assert.equal(tower.y, 0); assert.ok(!tower.deep && !tower.room && !apps.laid.length && !built.floor.root.children.length);
assert.equal(ground.walls.length, up - 7 * 4 + 5 * 4, "walls of a floor that is gone"); tower.go(2); while (!tower.tick(0.1)); tower.go(-1); while (!tower.tick(0.1)); assert.equal(tower.y, 0); assert.ok(!tower.room);
// ── the herd changed while he rides: he comes to the floor he asked for, wherever it is now; and up again when it is no more ──
{ const app2 = (k) => app("hp", k); herd[0].apps = ["accounting", "calendar", "drive"].map(app2); const put = () => { apps.take(herd); return tower.take(apps.desks); }, ends = () => { let n = 0; while (tower.ride && n++ < 5000) tower.tick(0.05); assert.ok(!tower.ride, "a ride with no end"); }; put(); tower.stand(tower.floors.find((f) => f.key === "accounting").n);
  const to = tower.floors.find((f) => f.key === "drive"); tower.go(to.n); tower.tick(0.3); herd[0].apps.splice(1, 0, app2("aaa"), app2("bbb")); put(); assert.ok(tower.ride, "the ride stopped in the shaft"); ends(); assert.equal(tower.floors[tower.n].key, "drive"); assert.equal(tower.y, floorY(tower.n)); assert.equal(apps.laid[0].id, "drive.hp"); assert.notEqual(tower.n, to.n);
  tower.go(tower.floors.length - 1); tower.tick(0.3); herd[0].apps = [app2("calendar")]; herd[1].apps = []; herd[2].apps = []; put(); ends(); assert.ok(tower.n < tower.floors.length && tower.y === floorY(tower.n)); }
console.log("tower: ok");
