// Any desk of the house is a computer (post.js, DGO-4660): who sits at one leans to its screen, the page lies exactly in it, and the one page goes with him.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, writeFileSync, copyFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const S = join(dirname(fileURLToPath(import.meta.url)), "../static"), src = (n) => readFileSync(join(S, n), "utf8"), D = mkdtempSync(join(tmpdir(), "desk-")); process.on("exit", () => rmSync(D, { recursive: true, force: true })); writeFileSync(join(D, "package.json"), '{"type":"module"}');
// a page of a browser, as little of it as the desk asks for
const frames = [], ctx = new Proxy({}, { get: (o, k) => (k in o ? o[k] : k === "measureText" ? () => ({ width: 10 }) : k === "createLinearGradient" ? () => ({ addColorStop() {} }) : () => {}), set: (o, k, v) => ((o[k] = v), true) }), marks = new Set();
globalThis.document = { activeElement: null, createElement: (n) => { const e = { tag: n, style: {}, setAttribute() {}, getContext: () => ctx, blur() { document.activeElement = null; }, remove() { frames.splice(frames.indexOf(e), 1); }, set src(v) { this.at = v; setTimeout(() => this.onload && this.onload(), 0); } }; return e; }, body: { prepend: (e) => frames.push(e), classList: { toggle: (n, on) => (on ? marks.add(n) : marks.delete(n)) } }, documentElement: {} };
globalThis.self = globalThis.window = globalThis; globalThis.getComputedStyle ??= () => ({ getPropertyValue: () => "#446688" });
for (const n of ["kit", "post", "hall", "azaria"]) writeFileSync(join(D, n + ".js"), src(`world/${n}.js`).replaceAll('"three"', '"./three.min.js"')); copyFileSync(join(S, "vendor/three.min.js"), join(D, "three.min.js"));
try { await import(pathToFileURL(join(S, "lineman.js"))); } catch { /* the figures are not what is asked here */ }
const THREE = await import(pathToFileURL(join(D, "three.min.js"))), { Post, BOARD, SLATE, AT, W } = await import(pathToFileURL(join(D, "post.js"))), { DESKS } = await import(pathToFileURL(join(D, "hall.js")));
const mat = new THREE.MeshBasicMaterial(), mats = new Proxy({}, { get: () => mat }), blocks = [];
const make = (src = "/") => new Post(mats, { block: (...a) => blocks.push(a) }, { src, T: (he) => he, touch: true, calm: false });
const put = (css, x, y) => { const m = css.slice(9, -1).split(",").map(Number), w = m[3] * x + m[7] * y + m[15]; return [(m[0] * x + m[4] * y + m[12]) / w, (m[1] * x + m[5] * y + m[13]) / w]; };

let n = 0, talks = 0; for (const [w, h] of [[390, 844], [360, 640], [844, 390], [1440, 900], [1920, 900], [820, 1180]]) {
  const post = make(), scene = new THREE.Scene(); scene.add(post.root, post.desks); const cam = new THREE.PerspectiveCamera(w < h ? 78 : 66, w / h, 0.08, 900);
  // the camera as the world sets it: his eyes on the chair, and then the desk has its word
  let d = null; const eyes = () => { if (d) { cam.position.set(d.x, 1.24, d.z + 0.7); cam.rotation.set(-0.06, 0, 0); } }, step = (sec) => { for (let i = 0; i < sec * 30; i++) { eyes(); post.lay(cam, 1 / 30); cam.updateMatrixWorld(); post.lend(d); post.tick(1 / 30, cam, w, h, true, true); } }, wait = async () => { for (let i = 0; i < 400 && !post.alive; i++) await new Promise((r) => setTimeout(r, 20)); assert.ok(post.alive, "the page never came"); };
  for (const at of [DESKS[0], DESKS[7], DESKS[DESKS.length - 1]]) {
    d = at; step(0.5); assert.equal(post.leant, false, "he is still sitting down"); assert.equal(marks.has("at-post"), false); step(0.1); await wait(); step(2); n++;
    assert.equal(frames.length, 1, "there is one page, not one for each desk"); assert.ok(post.leant && marks.has("at-post"), "he sits, and the page is not under his hand"); const f = frames[0], css = f.style.transform; assert.equal(f.style.visibility, "visible");
    const c = [[0, 0], [f.wide, 0], [f.wide, f.high], [0, f.high]].map(([x, y]) => put(css, x, y)), wide = c[1][0] - c[0][0], high = c[3][1] - c[0][1];
    for (const p of c) assert.ok(p[0] > -1 && p[0] < w + 1 && p[1] > h * 0.1 && p[1] < h * 0.9, `${w}×${h}: a corner is at ${p.map(Math.round)}, out of his picture or under a button`);
    assert.ok(Math.abs(c[0][1] - c[1][1]) < 0.6 && Math.abs(c[0][0] - c[3][0]) < 0.6, "the page is not straight before him");
    if (w < h * 0.85) { assert.equal(post.S, post.slate); assert.ok(Math.abs(wide / f.wide - 1) < 0.02 || f.wide === 340, `a letter on the slate is ${(wide / f.wide).toFixed(2)} of a letter`); assert.ok(wide > w * (w < 500 ? 0.78 : 0.6), "the slate is small in his picture"); } else { assert.equal(post.S, post.board); assert.ok(wide / f.wide > 0.7, `a letter on the screen is ${(wide / f.wide).toFixed(2)} of a letter`); }
    assert.ok(Math.abs(wide / high - f.wide / f.high) < 0.02, "the page is stretched");
    post.lean(false); step(1.2); assert.equal(marks.has("at-post"), false, "he leaned back, and touches still go to the page"); assert.equal(f.style.visibility, "visible", "the screen went dark when he leaned back"); assert.equal(post.leant, false, "he is pulled back to the screen he left");
    const ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2(...new THREE.Vector3(at.x, post.S.y, at.z + post.S.z).project(cam).toArray().slice(0, 2)), cam); assert.ok(post.mine(ray), "a touch on his screen does not bring him back to it"); post.lean(true); step(0.8); assert.ok(marks.has("at-post"));
  }
  // what takes him from the screen, and what does not: each from the start, seated and leant
  const again = () => { if (!post.leant) post.lean(true); step(0.8); assert.ok(marks.has("at-post")); };
  again(); post.lean(false); assert.equal(marks.size, 0, "he leaned back, and until the next picture the page has his touches");
  again(); { const c0 = [w, h]; cam.aspect = w / (h * 0.45); cam.updateProjectionMatrix(); const S = post.S; for (let i = 0; i < 6; i++) { eyes(); post.lay(cam, 1 / 30); cam.updateMatrixWorld(); post.lend(d); post.tick(1 / 30, cam, w, h * 0.45, true, true); } assert.equal(post.S, S, "the keys came up and the page went to another screen"); cam.aspect = c0[0] / c0[1]; cam.updateProjectionMatrix(); }
  again(); post.tick(1 / 30, cam, w, h, false, true); assert.ok(!post.leant && post.k === 0, "from above he is still held by the screen"); again(); post.tick(1 / 30, cam, w, h, true, false); assert.ok(!post.leant && post.k === 0, "he flies, and is still held by the screen");
  again(); { const at = d; d = null; cam.position.set(at.x + 20, 1.62, at.z + 20); cam.rotation.set(0, 1, 0); post.lay(cam, 1 / 30); assert.ok(cam.position.x === at.x + 20 && post.k === 0, "taken elsewhere, he is pulled back to the desk"); d = at; step(0.1); }
  post.leave(); post.lean(true); assert.equal(frames.length, 1, "he leans to a screen whose page was given back, and nothing brings it"); await wait(); step(1); assert.equal(frames[0].style.visibility, "visible");
  post.lend(null); post.busy = true; step(3); assert.equal(post.leant, false, "something else is open before him, and the screen comes over it"); post.busy = false; step(1.2); assert.ok(post.leant);
  // he gets up: his keys are his again, the screen stays as it was until he is off, or until somebody else sits there
  const last = d; d = null; cam.position.set(last.x, 1.62, last.z + 1.6); step(1); assert.ok(!marks.has("at-post") && post.k === 0 && post.S.desk, "he got up and the desk holds him");
  if (w === 390) { last.who = "another"; step(0.1); last.who = null; assert.equal(post.S, post.own, "somebody else's screen is hidden by his"); } else { cam.position.set(last.x - 13, 1.62, last.z + 1.6); step(0.1); assert.equal(post.S, post.own); } assert.ok(!post.board.g.visible && !post.slate.g.visible);
  // a conversation opens in the air before him, whichever way he looks: his picture does not move, the page is all in it, and it is that conversation's
  for (const [yaw, tip] of [[0, 0], [2.2, -0.5], [-1.3, 1.1], [3, -1.2]]) {
    const see = () => { cam.position.set(-9, 1.62, 12); cam.rotation.set(tip, yaw, 0, "YXZ"); }, go = async (sec) => { for (let i = 0; i < sec * 30; i++) { see(); post.lay(cam, 1 / 30); cam.updateMatrixWorld(); post.lend(null); post.tick(1 / 30, cam, w, h, true, true); } }; cam.rotation.order = "YXZ"; see(); cam.updateMatrixWorld(); const q = cam.quaternion.clone();
    post.show("/?bare=1#/m/azaria/?s=abc", "שיחה עם שם ארוך", cam); await go(0.2); await wait(); await go(0.3); talks++; assert.equal(frames.length, 1); assert.equal(frames[0].at, "/?bare=1#/m/azaria/?s=abc"); assert.ok(marks.has("at-post"), "the conversation is not under his hand"); assert.ok(cam.quaternion.angleTo(q) < 1e-3 && Math.abs(cam.position.x + 9) < 1e-3, "his picture moved"); assert.equal(frames[0].style.visibility, "visible");
    const f = frames[0], c = [[0, 0], [f.wide, 0], [f.wide, f.high], [0, f.high]].map(([x, y]) => put(f.style.transform, x, y)); for (const p of c) assert.ok(p[0] > -1 && p[0] < w + 1 && p[1] > h * 0.1 && p[1] < h * 0.9, `${w}×${h}, turned ${yaw}, ${tip}: a corner of the conversation is at ${p.map(Math.round)}`); assert.ok(Math.abs(c[0][1] - c[1][1]) < 0.6 && Math.abs(c[0][0] - c[3][0]) < 0.6, "it is not straight before him");
    if (yaw) { post.lean(false); } else { cam.position.x += 1; post.lay(cam, 1 / 30); } assert.ok(marks.size === 0 && frames.length === 0 && post.S === post.own && post.desk === null && post.k === 0, "he went back to the world, and the conversation stays"); await go(0.1); assert.ok(!post.board.g.visible && !post.slate.g.visible);
  }
  // opened by one who sits at a computer: it stays, and afterwards he sits before the console again, and is not pulled to it
  { d = DESKS[4]; step(0.5); await wait(); step(1); assert.ok(post.leant); post.show("/?bare=1#/m/azaria/?s=abc", "שיחה", cam, { x: d.x, z: d.z }); const me = { x: d.x, z: d.z }; for (let i = 0; i < 60; i++) { cam.position.set(d.x, 1.6, d.z + 0.7 + i * 0.06); cam.rotation.set(-0.06, 0, 0); cam.aspect = i < 30 ? w / h : h / w; cam.updateProjectionMatrix(); post.lay(cam, 1 / 30, me); cam.updateMatrixWorld(); post.lend(d); post.tick(1 / 30, cam, i < 30 ? w : h, i < 30 ? h : w, true, true); }
    assert.equal(frames[0] && frames[0].at, "/?bare=1#/m/azaria/?s=abc", "he sits, is seen from behind or turned his phone, and the conversation is gone"); cam.aspect = w / h; cam.updateProjectionMatrix(); post.lean(false); step(2.5); assert.equal(frames[0].at, "/"); assert.ok(post.desk === d && !post.leant && !marks.has("at-post"), "after the conversation he is pulled to the console"); d = null; step(0.6); }
  // from a conversation to a computer: the console is there, and not the conversation
  { post.show("/?bare=1#/m/azaria/?s=abc", "שיחה", cam); d = DESKS[2]; step(0.5); assert.equal(frames.length, 1); assert.equal(frames[0].at, "/"); d = null; step(0.6); }
  // and the desk by the entrance is as it was
  const p = post.place(cam); post.sit(true); assert.equal(post.S, post.own); assert.ok(p.at.length === 3); post.sit(false); assert.equal(marks.size, 0);
  cam.position.set(AT[0] + 60, 1.62, AT[1]); step(0.2); assert.equal(frames.length, 0, "far from every screen the page is still held");
}
// an address without a console: one sits down, and nothing leans
{ const post = make(null); post.lend(DESKS[3]); assert.equal(post.desk, null); assert.equal(frames.length, 0); }
// the slate stands on the desk, before the screen it hides, and behind the keys
assert.ok(SLATE.y - SLATE.h / 2 - 0.012 > 0.755 && SLATE.z > BOARD.z + 0.05 && SLATE.z < 0.07, "the slate stands in the desk"); assert.ok(W > BOARD.w);
// a conversation's address: the tile's own name on the console that is looked at, a whole console for a tab and the screen alone for the air
{ const m = src("world/main.js"), line = m.match(/^const talk = .*$/m)[0], ask = (agent, base, here) => new Function("world", "CONSOLE", "HERE", `${line} return [talk("a b"), talk("a b", true)];`)({ agent }, base, here);
  assert.deepEqual(ask("bina.hp-laptop", "", ".portable-ubuntu"), ["/go/bina.hp-laptop/?s=a%20b", "/?bare=1#/m/bina.hp-laptop/?s=a%20b"]); assert.equal(ask("bina", "https://c", ".x")[1], "https://c/?bare=1#/m/bina.x/?s=a%20b"); assert.equal(ask("bina", "", "")[0], "/go/bina/?s=a%20b");
  assert.ok(!/#\/m\/azaria/.test(m), "an app's own id is no tile on another console"); }
console.log(`desk: ok, ${n} times at a computer, ${talks} conversations in the air`);
process.exit(0);
