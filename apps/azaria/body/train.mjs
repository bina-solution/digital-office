// train.mjs — presses the teacher's judgement (teach.mjs) into the tiny model «עזריה בגוף» runs in the page (DGO-4562).
//
//   node train.mjs <teach.jsonl…> [--out ../web/body-model.js] [--n 16384] [--d 24] [--epochs 8] [--seed 7] [--hold 8] [--misses]
//
// The reading (words, pieces, attention) is web/body.js's own, so the training sees exactly what the screen will. Plain
// JavaScript, no library: about a minute on one core. It prints its mark on exam.tsv, written by hand and never shown to it; with --hold 8
// also on an eighth of the teacher's calls, kept aside whole (hard: a call is one movement in one scene, so it is all new).
import { readFileSync, writeFileSync } from "node:fs";
import vm from "node:vm";

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const here = (f) => new URL(f, import.meta.url);
const ctx = { atob, Math }; vm.runInNewContext(readFileSync(here("../web/body.js"), "utf8"), ctx);
const { pieces } = ctx.AzariaBody;
const MOVES = JSON.parse(readFileSync(here("./moves.json"))).moves.map((m) => m.id), K = MOVES.length;
const N = +arg("n", 16384), D = +arg("d", 24), EPOCHS = +arg("epochs", 8), LR = +arg("lr", 0.004), OUT = arg("out", ""), HOLD = +arg("hold", 0);

let seed = +arg("seed", 7);
const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(6.283185 * rnd());
const pick = (a) => a[Math.floor(rnd() * a.length)];

const files = process.argv.slice(2).filter((a) => a.endsWith(".jsonl"));
const lines = files.flatMap((f) => readFileSync(f, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l)));
const calls = [...new Set(lines.map((l) => l.call))].sort();
const aside = new Set(HOLD ? calls.filter((_, i) => i % HOLD === 3) : []);
const known = new Set(), learn = [], held = [];
for (const l of lines) { const key = l.role + l.text; if (known.has(key)) continue; known.add(key); (aside.has(l.call) ? held : learn).push({ ...l, k: MOVES.indexOf(l.move), m2: MOVES.indexOf(l.meant) }); }
const count = new Array(K).fill(0); for (const l of learn) count[l.k]++;
const weight = count.map((c) => (c ? Math.min(3, Math.sqrt(learn.length / K / c)) : 0));
console.log(`${learn.length} lines to learn, ${held.length} aside; fewest: ${MOVES.map((m, i) => [count[i], m]).sort((a, b) => a[0] - b[0]).slice(0, 4).map((x) => x.join(" ")).join(", ")}`);

// ── the parameters, and Adam on each (the table's rows only when they are read)
const param = (n, sd) => ({ v: Float32Array.from({ length: n }, () => gauss() * sd), g: new Float32Array(n), m: new Float32Array(n), s: new Float32Array(n) });
const E = param(N * D, 0.12), Q = param(K * D, 0.25), V = param(K * D, 0.25), B = param(K, 0), eq = param(D, 0.1), ev = param(D, 0.1), eb = param(1, 0);
eb.v[0] = 0.35;
const seen = new Uint8Array(N);
let step = 0;
function adam(p, lr, wd, rows) {
  const c1 = 1 - Math.pow(0.9, step), c2 = 1 - Math.pow(0.999, step);
  const go = (i) => { const gi = p.g[i] + wd * p.v[i]; p.m[i] = 0.9 * p.m[i] + 0.1 * gi; p.s[i] = 0.999 * p.s[i] + 0.001 * gi * gi; p.v[i] -= lr * (p.m[i] / c1) / (Math.sqrt(p.s[i] / c2) + 1e-7); p.g[i] = 0; };
  if (rows) for (const r of rows) for (let d = 0; d < D; d++) go(r * D + d); else for (let i = 0; i < p.v.length; i++) go(i);
}

function forward(P) {
  const T = P.length, W = new Float32Array(T * D);
  for (let t = 0; t < T; t++) { const p = P[t], c = p.length; for (const r of p) for (let d = 0; d < D; d++) W[t * D + d] += E.v[r * D + d] / c; }
  return W;
}
function look(W, T, q, v, off, b) {
  const a = new Float32Array(T), y = new Float32Array(T); let top = -1e9, z = 0, s = 0;
  for (let t = 0; t < T; t++) { let x = 0, u = 0; for (let d = 0; d < D; d++) { x += q[off + d] * W[t * D + d]; u += v[off + d] * W[t * D + d]; } a[t] = x; y[t] = u; if (x > top) top = x; }
  for (let t = 0; t < T; t++) z += (a[t] = Math.exp(a[t] - top));
  for (let t = 0; t < T; t++) { a[t] /= z; s += a[t] * y[t]; }
  return { a, y, s, out: s + b };
}
function back(W, G, T, q, v, off, r, grad) {
  for (let t = 0; t < T; t++) {
    const gv = grad * r.a[t], gq = gv * (r.y[t] - r.s);
    for (let d = 0; d < D; d++) { const w = W[t * D + d]; G[t * D + d] += gv * v.v[off + d] + gq * q.v[off + d]; v.g[off + d] += gv * w; q.g[off + d] += gq * w; }
  }
}
const cuts = new Map();        // most lines come again as they were: they are cut into pieces once
function cut(role, text) { const k = role + text; let p = cuts.get(k); if (!p) { p = pieces(role, text, N).at; if (cuts.size < 60000) cuts.set(k, p); } return p; }
function learnOne(x, rows) {
  // people type badly, are polite, and call him by his name: none of that changes what they want
  let text = x.text;
  // @i18n-ok: training noise, how people call him
  if (x.role === "u" && rnd() < 0.12) text = rnd() < 0.5 ? `${pick(["עזריה", "היי עזריה", "תגיד", "עזריה תגיד", "אחי"])} ${text}` : `${text} ${pick(["בבקשה", "עזריה", "אחי", "תודה", "please"])}`;
  if (rnd() < 0.12 && text.length > 6) { const i = 1 + Math.floor(rnd() * (text.length - 2)); text = rnd() < 0.5 ? text.slice(0, i) + text.slice(i + 1) : text.slice(0, i - 1) + text[i] + text[i - 1] + text.slice(i + 1); }
  if (rnd() < 0.25) text = text.replace(/[?!.,]+$/, "");
  let P = cut(x.role, text);
  P = P.map((p, i) => (i === 0 ? (rnd() < 0.1 ? [] : p) : p.filter(() => rnd() > 0.15))).filter((p, i) => p.length && (i === 0 || P.length < 5 || rnd() > 0.06));
  if (!P.length) return 0;
  for (const p of P) for (const r of p) { rows.add(r); seen[r] = 1; }
  const T = P.length, W = forward(P), G = new Float32Array(T * D), L = []; let top = -1e9, z = 0;
  for (let k = 0; k < K; k++) { L.push(look(W, T, Q.v, V.v, k * D, B.v[k])); top = Math.max(top, L[k].out); }
  const pr = L.map((l) => { const e = Math.exp(l.out - top); z += e; return e; }).map((e) => e / z), w = weight[x.k];
  const both = x.k === x.m2 ? 0.95 : 0.72, other = x.k === x.m2 ? 0 : 0.18, rest = (1 - both - other) / K;
  for (let k = 0; k < K; k++) { const g = w * (pr[k] - (rest + (k === x.k ? both : 0) + (k === x.m2 ? other : 0))); B.g[k] += g; back(W, G, T, Q, V, k * D, L[k], g); }
  const e = look(W, T, eq.v, ev.v, 0, eb.v[0]), ge = 1.2 * (e.out - x.energy / 9); eb.g[0] += ge; back(W, G, T, eq, ev, 0, e, ge);
  for (let t = 0; t < T; t++) { const p = P[t], c = p.length; for (const r of p) for (let d = 0; d < D; d++) E.g[r * D + d] += G[t * D + d] / c; }
  return -Math.log(pr[x.k] + 1e-9);
}

// ── the marks ──
function read(role, text) {
  const P = pieces(role, text, N).at, W = forward(P), s = MOVES.map((_, k) => look(W, P.length, Q.v, V.v, k * D, B.v[k]).out);
  let b = 0; for (let k = 1; k < K; k++) if (s[k] > s[b]) b = k;
  return { b, s, e: look(W, P.length, eq.v, ev.v, 0, eb.v[0]).out };
}
const exam = readFileSync(here("./exam.tsv"), "utf8").split("\n").filter((l) => l && l[0] !== "#").map((l) => { const [role, ok, text] = l.split("\t"); return { role, ok: ok.split(","), text }; });
// a plain line («מה השעה») is one the teacher writes too: the mark that counts is on the lines it never saw
const bare = (t) => t.toLowerCase().replace(/[^\p{L}\p{N} ]/gu, "").trim(), taught = new Set(learn.map((x) => bare(x.text)));
for (const x of exam) x.fresh = !taught.has(bare(x.text));
function marks() {
  const h = held.filter((x) => MOVES[read(x.role, x.text).b] === x.move).length, good = exam.filter((x) => x.ok.includes(MOVES[read(x.role, x.text).b])), e = good.length;
  return `${held.length ? `aside ${(100 * h / held.length).toFixed(1)}%  ` : ""}exam ${(100 * e / exam.length).toFixed(1)}% (${e}/${exam.length}), of them new to it ${good.filter((x) => x.fresh).length}/${exam.filter((x) => x.fresh).length}`;
}

const BATCH = 12, total = Math.ceil(learn.length / BATCH) * EPOCHS, mean = [E, Q, V, B, eq, ev, eb].map((p) => ({ p, sum: new Float64Array(p.v.length) })); let means = 0;
const t0 = Date.now();
for (let ep = 0; ep < EPOCHS; ep++) {
  for (let i = learn.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [learn[i], learn[j]] = [learn[j], learn[i]]; }
  let loss = 0;
  for (let i = 0; i < learn.length; i += BATCH) {
    const rows = new Set(); step++;
    for (const x of learn.slice(i, i + BATCH)) loss += learnOne(x, rows);
    const lr = LR * Math.min(1, step / 100) * (0.5 + 0.5 * Math.cos(Math.PI * step / total));
    adam(E, lr, 1e-3, rows); for (const p of [Q, V, eq, ev]) adam(p, lr, 1e-3); for (const p of [B, eb]) adam(p, lr, 0);
  }
  if (ep >= EPOCHS * 0.6) { means++; for (const m of mean) for (let i = 0; i < m.sum.length; i++) m.sum[i] += m.p.v[i]; }
  if (ep % 6 === 5 || ep === EPOCHS - 1) console.log(`${ep + 1}  loss ${(loss / learn.length).toFixed(3)}  ${marks()}  ${((Date.now() - t0) / 1000).toFixed(0)} s`);
}
for (const m of mean) for (let i = 0; i < m.sum.length; i++) m.p.v[i] = m.sum[i] / means;
for (let r = 0; r < N; r++) if (!seen[r]) E.v.fill(0, r * D, r * D + D);        // a piece it never met says nothing, not noise
console.log(`averaged  ${marks()}  (${seen.reduce((a, b) => a + b, 0)} of ${N} rows met)`);

// ── eight bits a number
let top = 0; { const all = [...E.v].map(Math.abs).sort((a, b) => a - b); top = all[Math.floor(all.length * 0.9998)]; }
const scale = top / 127, bytes = Buffer.alloc(N * D);
for (let i = 0; i < N * D; i++) { const q = Math.max(-127, Math.min(127, Math.round(E.v[i] / scale))); bytes.writeInt8(q, i); E.v[i] = q * scale; }
console.log(`8 bits    ${marks()}`);
if (process.argv.includes("--misses")) for (const x of exam) { const r = read(x.role, x.text); if (!x.ok.includes(MOVES[r.b])) console.log(`  ${x.role} «${x.text}» → ${MOVES[r.b]}, wanted ${x.ok}`); }
if (OUT) {
  const r4 = (a) => [...a].map((v) => +v.toFixed(4));
  const model = { made: new Date().toISOString().slice(0, 10), lines: learn.length, params: N * D + 2 * K * D + K + 2 * D + 1, moves: MOVES, n: N, d: D, scale: +scale.toPrecision(6),
    q: r4(Q.v), v: r4(V.v), b: r4(B.v), eq_: r4(eq.v), ev_: r4(ev.v), eb: +eb.v[0].toFixed(4), table: bytes.toString("base64") };
  // @i18n-ok: a comment in the written file
  writeFileSync(OUT, `/* body-model.js — the weights of «עזריה בגוף» (DGO-4562), written by apps/azaria/body/train.mjs. Never edited by hand. */\nwindow.AzariaBodyModel = ${JSON.stringify(model)};\n`);
  console.log(`${OUT}: ${model.params} parameters`);
}
