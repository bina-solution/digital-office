// test_studio.mjs — the studio of «עזריה בגוף» (web/studio): every garment on every build is whole cloth, his clothes stay on him
// through his movements, and only what is in the wardrobe can be kept. Run: node test_studio.mjs
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import vm from "node:vm";
import { createBody } from "./body.mjs";
import { bars, body, garment, measure } from "../web/studio/cut.js";
import { DOES, Fingers, HELD, hands } from "../web/studio/hands.js";
import { Mover, bones, carry, quat } from "../web/studio/pose.js";
import { Light } from "../web/studio/cloth.js";
import { tailor } from "../web/studio/tailor.js";

let bad = 0; const check = (name, ok, more = "") => { if (!ok) bad++; console.log(`${ok ? "ok  " : "FAIL"} ${name}${more ? ` — ${more}` : ""}`); };
const web = (f) => readFileSync(new URL(`../web/${f}`, import.meta.url), "utf8"), W = JSON.parse(web("studio/wardrobe.json"));
globalThis.window = globalThis; for (const f of ["lineman.js", "body-moves.js", "body.js"]) vm.runInThisContext(web(f));
const len = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]), at = (p, i) => [p[i * 3], p[i * 3 + 1], p[i * 3 + 2]];

// ── the wardrobe names only what it holds
check("every look is made of the wardrobe's own fabrics, dyes and cuts", W.looks.every((l) => Object.entries(l.wear).every(([s, w]) => W.slots.find((o) => o.id === s).cuts.includes(w.cut) && W.fabrics.some((f) => f.id === w.fabric) && W.dyes.some((d) => d.id === w.dye))));
check("every word on the screen is in both languages", [...W.fabrics, ...W.dyes, ...W.slots, ...W.looks, ...W.builds, ...W.air.light, ...Object.values(W.cuts), ...Object.values(W.dials), ...Object.values(W.shape)].every((o) => o.he && o.en && /[א-ת]/.test(o.he)));

// ── his body
{ const b = body(measure()), n = b.positions.length / 3, N = new Float32Array(n * 3), T = b.triangles; check("three numbers of a normal for every point of him", b.normals.length === n * 3);
  for (let t = 0; t < T.length; t += 3) { const [a, c, d] = [0, 1, 2].map((k) => at(b.positions, T[t + k])), u = c.map((v, i) => v - a[i]), v = d.map((x, i) => x - a[i]), x = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]; for (let k = 0; k < 3; k++) for (let i = 0; i < 3; i++) N[T[t + k] * 3 + i] += x[i]; }
  let off = 0; for (let i = 0; i < n; i++) { const a = at(N, i), l = Math.hypot(...a) || 1, m = at(b.normals, i); off += Math.acos(Math.max(-1, Math.min(1, (a[0] * m[0] + a[1] * m[1] + a[2] * m[2]) / l))) * 180 / Math.PI; }
  check("his skin looks the way it is turned", off / n < 8, `${(off / n).toFixed(1)}° off on average`); }

// ── every garment on every build
{ let worst = 0, where = "", nan = "", joined = [], open = ""; const EDGES = { shirt: 4, trousers: 3, skirt: 2 };
  for (const b of W.builds) for (const cut of Object.keys(W.cuts)) {
    const g = garment(measure(b.shape), { cut, fit: 0.4, length: 0.55, sleeve: 0.6 }, 0.029), id = `${cut} on ${b.id}`; if (g.positions.some(Number.isNaN) || g.area.some((a) => !(a > 0))) nan = id; if (g.edge.most > worst) { worst = g.edge.most; where = id; }
    const c = new Map(), T = g.triangles; for (let t = 0; t < T.length; t += 3) for (let e = 0; e < 3; e++) { const p = T[t + e], q = T[t + (e + 1) % 3], k = p < q ? `${p},${q}` : `${q},${p}`; c.set(k, (c.get(k) || 0) + 1); } if ([...c.values()].some((n) => n > 2)) joined.push(id);
    const next = new Map(); for (const [k, n] of c) if (n === 1) { const [p, q] = k.split(",").map(Number); for (const [x, y] of [[p, q], [q, p]]) next.set(x, [...(next.get(x) || []), y]); } let loops = 0; const seen = new Set(); for (const s of next.keys()) { if (seen.has(s)) continue; loops++; const Q = [s]; seen.add(s); while (Q.length) for (const y of next.get(Q.pop())) if (!seen.has(y)) { seen.add(y); Q.push(y); } }
    if (EDGES[cut] && loops !== EDGES[cut]) open += ` ${id}: ${loops}`;
  }
  check("no garment has a point that is nowhere, or that weighs nothing", !nan, nan); check("no thread is as long as two cells (5.8 cm)", worst < 0.058, `${(worst * 100).toFixed(1)} cm, ${where}`);
  check("no edge joins three pieces of cloth", !joined.length, joined.join(", ")); check("the openings are the neck, the cuffs, the waist and the hems, and nothing else", !open, open); }

// ── a look is cut from the inside out: nothing of a garment begins inside the one under it
for (const l of W.looks) {
  const wear = {}; for (const s of ["bottom", "top", "over"]) if (l.wear[s]) wear[s] = l.wear[s]; if (Object.keys(wear).length < 2) continue; const cut = tailor({ shape: l.shape || {}, wear, cell: 0.029 }), E = new Light(), its = Object.values(cut.worn).map((g, i) => E.add(g, W.fabrics[0], null, i)); let deep = 0, n = 0;
  for (const it of its.slice(1)) { E.under(it); for (let i = 0; i < it.n; i++) { const o = it.low[i]; if (!o) continue; n++; const j = it.near[i]; if (at(it.pos, i).reduce((s, v, a) => s + (v - o.pos[j * 3 + a]) * o.nor[j * 3 + a], 0) < 0.002) deep++; } }
  check(`${l.id}: every layer is cut outside the one under it`, !cut.failed.length && deep <= n * 0.01, `${deep} of ${n} near points are not`);
}

// ── his hands
{ const m = measure(), h = hands(m), n = h.positions.length / 3, E = new Map(); for (let i = 0; i < h.triangles.length; i += 3) for (let e = 0; e < 3; e++) { const a = h.triangles[i + e], b = h.triangles[i + ((e + 1) % 3)], k = Math.min(a, b) * 1e6 + Math.max(a, b); E.set(k, (E.get(k) || 0) + 1); }
  check("a hand is one closed skin", [...E.values()].filter((v) => v !== 2).length <= n * 0.001 && !h.positions.some(Number.isNaN), `${n} points`);
  let off = 0; for (let i = 0; i < h.triangles.length; i += 3) { const [a, b, c] = [0, 1, 2].map((k) => at(h.positions, h.triangles[i + k])), u = b.map((v, k) => v - a[k]), w = c.map((v, k) => v - a[k]), N = at(h.normals, h.triangles[i]); if ((u[1] * w[2] - u[2] * w[1]) * N[0] + (u[2] * w[0] - u[0] * w[2]) * N[1] + (u[0] * w[1] - u[1] * w[0]) * N[2] < 0) off++; } check("…and both of them are turned outwards", off < h.triangles.length / 3 * 0.01, `${off} triangles are not`);
  check("near the line of the chat he has none", tailor({ shape: { fill: 0 }, wear: {}, cell: 0.029 }).hands === null && !!tailor({ shape: {}, wear: {}, cell: 0.029 }).hands);
  const V = globalThis.AzariaMoves; check("every movement a hand is drawn for is one of his", Object.keys(DOES).every((id) => V[id]), Object.keys(DOES).filter((id) => !V[id]).join());
  // the tips of the fingers from the middle of the palm, and where the palm looks, when he is asked for a shape
  const shape = (stay) => { const F = new Fingers(), mv = new Mover(m); F.stay = stay; mv.held = stay ? HELD[stay] : null; let B, J; for (let i = 0; i < 180; i++) { B = bones(m, mv.tick(1 / 60)); J = F.tick(1 / 60, m, B, ""); }
    return [0, 1].map((side) => { const J0 = J.slice(side * 17, side * 17 + 17), arm = side ? m.Rr : m.L, s = side ? 1 : -1, put = (u, v, w) => arm.wr.map((c, k) => c + arm.d[k] * u + [s * arm.d[1], -Math.abs(arm.d[0]), 0][k] * w + (k === 2 ? v : 0)), tip = (d, u, v, w = 0) => carry(J0[4 + d * 3], put(u, v, w)), mid = carry(J0[1], put(0.06, 0, 0.02)), out = carry(J0[1], put(0.06, 0, 0.12)), D = (a, b) => Math.hypot(...a.map((x, k) => x - b[k]));
      return { index: D(tip(1, 0.177, 0.052), mid), little: D(tip(4, 0.155, -0.051), mid), palm: out.map((x, k) => (x - mid[k]) * 10), high: mid[1], thumb: carry(J0[4], put(0.094, 0.094, 0.041))[1] - mid[1] }; }); };
  const open = shape("open"), fist = shape("fist"), thumb = shape("thumb"), two = shape("two");
  check("a fist is closed and an open hand is not", [0, 1].every((s) => fist[s].index < 0.06 && fist[s].little < 0.06 && open[s].index > 0.1 && open[s].little > 0.09), `index ${fist[1].index.toFixed(3)} and ${open[1].index.toFixed(3)} m from the palm`);
  check("an open hand is held up, and its palm is to whoever looks", open.every((o) => o.palm[2] > 0.8 && o.high > 1.3), open.map((o) => `${o.palm[2].toFixed(2)} at ${o.high.toFixed(2)} m`).join(", "));
  check("a thumb is up", thumb.every((o) => o.thumb > 0.06), thumb.map((o) => o.thumb.toFixed(3)).join(", ")); check("in a V one finger is out and the little one is not", two.every((o) => o.index > 0.1 && o.little < 0.07));
  check("the left hand is the mirror of the right", Math.abs(open[0].index - open[1].index) < 0.004 && Math.abs(open[0].palm[0] + open[1].palm[0]) < 0.12); }

// ── his clothes stay on him: the look of a day, through a greeting, a jump, a walk and a storm
{ const m = measure(), rods = bars(m), E = new Light(), mv = new Mover(m), place = (B) => rods.map(([b, p, q]) => [carry(B[b], p.map((v, i) => (v + q[i]) / 2)), quat(B[b].R)]);
  E.bars(rods.map((r) => [r[1], r[2], (r[3] + r[4]) / 2]), place(bones(m, mv.now)), true); const day = W.looks.find((l) => l.id === "day").wear, [low, top] = ["bottom", "top"].map((s, i) => E.add(garment(m, day[s], 0.029), W.fabrics.find((f) => f.id === day[s].fabric), null, i));
  const held = (it, B) => { const o = new Float32Array(it.g.pins.length * 3); it.g.pins.forEach((v, k) => { const p = at(it.g.positions, v), s = it.g.pinSkin[k]; for (let j = 0; j < 4; j++) carry(B[s.i[j]], p).forEach((c, a) => { o[k * 3 + a] += c * s.w[j]; }); }); return o; };
  const run = (s) => { for (let i = 0; i < s * 60; i++) { const B = bones(m, mv.tick(1 / 60)); E.bars(null, place(B)); for (const it of [low, top]) E.hold(it, held(it, B)); E.step(1 / 60, B); } }, seen = (it) => { let lo = 9, hi = -9, st = 0; for (let i = 0; i < it.n; i++) { lo = Math.min(lo, it.pos[i * 3 + 1]); hi = Math.max(hi, it.pos[i * 3 + 1]); } for (let e = 0; e < it.ties.length; e += 3) st += Math.abs(len(at(it.pos, it.ties[e]), at(it.pos, it.ties[e + 1])) / it.ties[e + 2] - 1); return { lo, hi, st: st / (it.ties.length / 3) }; };
  const on = (what) => { const s = seen(top), t = seen(low); check(`${what}: the shirt is on his shoulders and the trousers at his waist`, s.hi > 1.35 && s.lo > 0.5 && t.hi > 0.9 && t.lo > 0.02, `shirt ${s.lo.toFixed(2)}…${s.hi.toFixed(2)} m, trousers ${t.lo.toFixed(2)}…${t.hi.toFixed(2)} m`); check("…and the cloth keeps its length", Math.max(s.st, t.st) < 0.08, `${(Math.max(s.st, t.st) * 100).toFixed(1)}% on average`); };
  check("the shirt is held at the neck and the trousers at the waist", top.g.pins.length > 4 && low.g.pins.length > 4, `${top.g.pins.length}, ${low.g.pins.length} points`);
  run(1.5); on("standing"); mv.go("hello", 0.5); run(1); mv.go("done", 0.9); run(1.5); on("after a greeting and a jump"); mv.rest(); mv.pace = 0.6; run(1.5); E.air(1, 0, 1); run(1.5); on("walking in a storm");
  let deep = 0; E.under(top); for (let i = 0; i < top.n; i++) { const o = top.low[i]; if (!o) continue; const j = top.near[i], d = at(top.pos, i).reduce((s, v, a) => s + (v - o.pos[j * 3 + a]) * o.nor[j * 3 + a], 0); if (d < -0.004) deep++; } check("the shirt is over the trousers and not in them", deep < top.n * 0.02, `${deep} of ${top.n} points are under`); }

// ── what is kept
{ const home = mkdtempSync(path.join(tmpdir(), "studio-")), B = createBody({ home }), no = (b) => { try { B.write(b); return ""; } catch (e) { return e.status === 400 ? e.message : `not a refusal: ${e.message}`; } }, look = { shape: { height: 1.8 }, wear: { top: { cut: "shirt", fabric: "silk", dye: "plum", fit: 0.5 } }, tint: "olive", air: { wind: 0.3, from: 90, light: "dusk" } };
  try {
    check("a DGO that chose nothing has no look, and no looks", B.read().look === null && B.read().looks.length === 0); B.write({ look }); check("a look is kept whole", JSON.stringify(createBody({ home }).read().look) === JSON.stringify(look));
    check("what is not in the wardrobe is refused", [{ look: { wear: { top: { cut: "shirt", fabric: "gold", dye: "plum" } } } }, { look: { wear: { top: { cut: "skirt", fabric: "silk", dye: "plum" } } } }, { look: { shape: { height: 9 } } }, { look: { shape: { __proto__x: 1 } } }, { look: [] }, { keep: { id: "../x", name: "a" } }].every((b) => no(b) && !no(b).startsWith("not"))); check("…and nothing of it was kept", B.read().look.shape.height === 1.8);
    B.write({ keep: { id: "mabc123", name: "  מראה   ראשון ", ...look } }); const l = B.read().looks[0]; check("a look that is kept has a name and a day, and not the weather", l.name === "מראה ראשון" && /^\d{4}-\d\d-\d\d$/.test(l.on) && !l.air && l.wear.top.fabric === "silk"); check("the same look is not kept twice", !!no({ keep: { id: "mabc123", name: "b", ...look } })); B.write({ look: null }); check("back to none, and the looks stay", B.read().look === null && B.read().looks.length === 1);
  } finally { rmSync(home, { recursive: true, force: true }); } }

console.log(bad ? `${bad} failed` : "all good");
process.exit(bad ? 1 : 0);
