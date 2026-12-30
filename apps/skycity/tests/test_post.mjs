// The console's desk (post.js): the page lies exactly in the screen, whoever stands before it reads it, and nobody's way goes through the desk.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, writeFileSync, copyFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), src = (n) => readFileSync(join(S, n), "utf8");
// the module as it is, with the three of the app's own vendor folder
const D = mkdtempSync(join(tmpdir(), "post-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
globalThis.document ??= { createElement: () => ({ getContext: () => null }), body: {} }; globalThis.self ??= globalThis;
for (const n of ["kit", "post", "hall", "azaria"]) writeFileSync(join(D, n + ".js"), src(`world/${n}.js`).replaceAll('"three"', '"./three.min.js"'));
copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
globalThis.window ??= globalThis; try { await import(pathToFileURL(join(S, "lineman.js"))); } catch { /* the figures are not what is asked here */ }
const { bend, stand, AT, TURN, W, H, MID } = await import(pathToFileURL(join(D, "post.js")));

// a page's corner goes to the screen's corner, straight or seen from the side
const put = (css, x, y) => { const m = css.slice(9, -1).split(",").map(Number), w = m[3] * x + m[7] * y + m[15]; return [(m[0] * x + m[4] * y + m[12]) / w, (m[1] * x + m[5] * y + m[13]) / w]; };
for (const quad of [[[10, 20], [370, 20], [370, 600], [10, 600]], [[70, 345], [291, 366], [292, 487], [67, 501]]]) {
  const css = bend(1180, 738, quad), got = [[0, 0], [1180, 0], [1180, 738], [0, 738]].map(([x, y]) => put(css, x, y));
  got.forEach((p, i) => assert.ok(Math.hypot(p[0] - quad[i][0], p[1] - quad[i][1]) < 0.6, `corner ${i}: ${p} is not ${quad[i]}`));
}
assert.equal(bend(100, 100, [[5, 5], [5, 5], [5, 5], [5, 5]]), null, "a screen seen edge on has no page");

// whoever stands before it has the whole screen in his picture, on a phone and on a wide screen
for (const [w, h, fov, aspect] of [[H, W, 78, 390 / 844], [H, W, 78, 360 / 640], [W, H, 66, 1440 / 900], [W, H, 66, 1920 / 900]]) {
  const d = stand(w, h, fov, aspect), t = Math.tan(fov * Math.PI / 360); assert.ok(h / (2 * d * t) <= 0.761 && w / (2 * d * t * aspect) <= 0.941, "it does not fit"); assert.ok(d > 0.6, "his nose is on the glass");
}
assert.ok(MID - W / 2 > 0.77, "turned to stand, the screen goes into the desk");

// the desk stands on the floor by the entrance, and nobody who walks the building goes through it
const { way, spot } = await import(pathToFileURL(join(D, "azaria.js"))), c = Math.cos(TURN), s = Math.sin(TURN);
const within = (x, z) => { const dx = x - AT[0], dz = z - AT[1], u = dx * c - dz * s, v = dx * s + dz * c; return Math.abs(u) < 1.05 + 0.2 && Math.abs(v) < 0.43 + 0.2; };
let legs = 0; for (const from of ["e", "g", "o", "d2", "w0", "w1", "w2", "w3", "bar", "r2"]) for (const to of ["e", "g", "o", "d2", "w0", "w1", "w2", "w3", "bar", "r2"]) {
  const p = way(from, to); for (let i = 0; i + 1 < p.length; i++) { legs++; for (let k = 0; k <= 40; k++) { const x = p[i][0] + (p[i + 1][0] - p[i][0]) * k / 40, z = p[i][1] + (p[i + 1][1] - p[i][1]) * k / 40; assert.ok(!within(x, z), `${from}→${to} goes through the desk at ${x.toFixed(1)}, ${z.toFixed(1)}`); } }
}
assert.ok(legs > 100 && spot("e")[1] > AT[1], "the desk is not between the door and the hall");

// the page is opened with the sign-in of whoever looks, in the console this world is opened in: no address and no key is written here
const text = src("world/post.js"); assert.ok(!/https?:\/\//.test(text) && !/token|password/i.test(text)); assert.match(src("world/main.js"), /new Post\(mats, ground, \{ src: CONSOLE === null \? null : CONSOLE \+ "\/"/);
assert.match(src("index.html"), /parent\.parent\.SKY/, "the console on the desk could open the world inside the world");
console.log("post: ok");
