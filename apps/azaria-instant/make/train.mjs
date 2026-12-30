// train.mjs — presses the teacher's sentences (teach.mjs) into the reader of «עזריה ברגע» (read.mjs, DGO-4571).
//
//   node train.mjs <teach.jsonl…> [--out reader.json] [--n 16384] [--d 32] [--epochs 10] [--seed 7] [--hold 8] [--misses]
//
// Plain JavaScript, no library, one core. It prints its mark on exam.tsv, written by hand and never shown to it, and with
// --hold 8 on an eighth of the teacher's calls, kept aside whole (never of our own patterns, say.mjs).
import { readFileSync, writeFileSync } from "node:fs";
import { AROUND, open, piecesOf, wordsOf } from "../brain/read.mjs";
import { inExam } from "./mark.mjs";

const arg = (k, d) => { const i = process.argv.indexOf(`--${k}`); return i < 0 ? d : process.argv[i + 1]; };
const N = +arg("n", 16384), D = +arg("d", 32), EPOCHS = +arg("epochs", 10), LR = +arg("lr", 0.004), HOLD = +arg("hold", 0), OUT = arg("out", ""), DROP = +arg("drop", 0.3), TEACH = +arg("teach", 2), SPAN = 2 * AROUND + 1;
let seed = +arg("seed", 7);
const rnd = () => { seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(6.283185 * rnd());

const lines = process.argv.slice(2).filter((a) => a.endsWith(".jsonl")).flatMap((f) => readFileSync(f, "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l))).filter((l) => !inExam(l.call));   // the exam's days are never learnt from (mark.mjs)
const calls = [...new Set(lines.map((l) => l.call))].sort(), aside = new Set(HOLD ? calls.filter((c) => !c.includes("#p")).filter((_, i) => i % HOLD === 3) : []);   // the teacher's alone: a pattern of ours proves nothing
const acts = [...new Set(lines.map((l) => l.act))].sort(), of = {};
for (const l of lines) for (const k of Object.keys(l.in)) (of[l.act] ||= new Set()).add(k);
for (const k of Object.keys(of)) of[k] = [...of[k]].sort();
const inputs = ["", ...new Set(Object.values(of).flat())], K = acts.length, S = inputs.length;

const seen = new Set(), learn = [], held = [];
for (const l of lines) {
  if (seen.has(l.text)) continue; seen.add(l.text);
  const words = wordsOf(l.text), tag = new Uint8Array(words.length); if (!words.length) continue; let cut = [];
  for (const [k, v] of Object.entries(l.in)) {
    const at = l.text.indexOf(v), end = at + v.length, i = inputs.indexOf(k); let first = -1;
    words.forEach((w, t) => { if (w.at < end && w.end > at) { tag[t] = i; if (first < 0) first = t; } });
    if (first >= 0 && /^[\u05d0-\u05ea]{3,}/.test(words[first].raw)) cut.push([first, at === words[first].at + 1 ? 1 : at === words[first].at ? 0 : -1]);
  }
  (aside.has(l.call) ? held : learn).push({ ...l, k: acts.indexOf(l.act), P: piecesOf(words, N), tag, cut: cut.filter((c) => c[1] >= 0) });
}
// the teacher's sentences are read TEACH times for each of a pattern's: they are how people say it, ours are its frame
for (let i = learn.length - 1; i >= 0; i--) if (!learn[i].call.includes("#p")) for (let t = 1; t < TEACH; t++) learn.push(learn[i]);
const count = new Array(K).fill(0); for (const l of learn) count[l.k]++;
const weight = count.map((c) => (c ? Math.min(3, Math.sqrt(learn.length / K / c)) : 0));
console.log(`${learn.length} sentences to learn, ${held.length} aside, ${K} acts, ${S - 1} inputs`);

const param = (n, sd) => ({ v: Float32Array.from({ length: n }, () => gauss() * sd), g: new Float32Array(n), m: new Float32Array(n), s: new Float32Array(n) });
const E = param(N * D, 0.12), Q = param(K * D, 0.25), V = param(K * D, 0.25), B = param(K, 0), U = param(S * SPAN * D, 0.1), UB = param(S, 0), C = param(D, 0.1), CB = param(1, 0);
let step = 0; const touched = new Uint8Array(N);
function adam(p, lr, wd, rows) {
  const c1 = 1 - 0.9 ** step, c2 = 1 - 0.999 ** step;
  const go = (i) => { const g = p.g[i] + wd * p.v[i]; p.m[i] = 0.9 * p.m[i] + 0.1 * g; p.s[i] = 0.999 * p.s[i] + 0.001 * g * g; p.v[i] -= lr * (p.m[i] / c1) / (Math.sqrt(p.s[i] / c2) + 1e-7); p.g[i] = 0; };
  if (rows) for (const r of rows) for (let d = 0; d < D; d++) go(r * D + d); else for (let i = 0; i < p.v.length; i++) go(i);
}

function learnOne(l) {
  const T = l.P.length, keep = l.P.map((p) => { const q = p.filter(() => rnd() > DROP); return q.length ? q : p; });   // pieces dropped at random: a word is known by more than one
  const W = new Float32Array(T * D), G = new Float32Array(T * D);
  for (let t = 0; t < T; t++) for (const r of keep[t]) for (let d = 0; d < D; d++) W[t * D + d] += E.v[r * D + d] / keep[t].length;
  // the act
  const A = [], says = new Float32Array(K);
  for (let k = 0; k < K; k++) {
    const a = new Float32Array(T), y = new Float32Array(T); let top = -1e9, z = 0, s = 0;
    for (let t = 0; t < T; t++) { let q = 0, v = 0; for (let d = 0; d < D; d++) { q += Q.v[k * D + d] * W[t * D + d]; v += V.v[k * D + d] * W[t * D + d]; } a[t] = q; y[t] = v; if (q > top) top = q; }
    for (let t = 0; t < T; t++) z += a[t] = Math.exp(a[t] - top); for (let t = 0; t < T; t++) { a[t] /= z; s += a[t] * y[t]; }
    A.push({ a, y, s }); says[k] = s + B.v[k];
  }
  const top = Math.max(...says); let z = 0; for (let k = 0; k < K; k++) z += Math.exp(says[k] - top);
  for (let k = 0; k < K; k++) {
    const g = (Math.exp(says[k] - top) / z - (k === l.k ? 0.96 : 0.04 / (K - 1))) * weight[l.k]; if (Math.abs(g) < 1e-5) continue; B.g[k] += g; const r = A[k];
    for (let t = 0; t < T; t++) { const gv = g * r.a[t], gq = gv * (r.y[t] - r.s); for (let d = 0; d < D; d++) { const w = W[t * D + d]; G[t * D + d] += gv * V.v[k * D + d] + gq * Q.v[k * D + d]; V.g[k * D + d] += gv * w; Q.g[k * D + d] += gq * w; } }
  }
  // the inputs, among this act's own
  const mine = [0, ...(of[l.act] || []).map((i) => inputs.indexOf(i))];
  if (mine.length > 1) for (let t = 0; t < T; t++) {
    const u = mine.map((i) => { let x = UB.v[i]; for (let w = 0; w < SPAN; w++) { const o = t + w - AROUND; if (o >= 0 && o < T) for (let d = 0; d < D; d++) x += U.v[(i * SPAN + w) * D + d] * W[o * D + d]; } return x; });
    const m = Math.max(...u), zz = u.reduce((s, x) => s + Math.exp(x - m), 0);
    mine.forEach((i, j) => { const g = 0.5 * (Math.exp(u[j] - m) / zz - (i === l.tag[t] ? 1 : 0)); UB.g[i] += g; for (let w = 0; w < SPAN; w++) { const o = t + w - AROUND; if (o >= 0 && o < T) for (let d = 0; d < D; d++) { G[o * D + d] += g * U.v[(i * SPAN + w) * D + d]; U.g[(i * SPAN + w) * D + d] += g * W[o * D + d]; } } });
  }
  for (const [t, is] of l.cut) { let x = CB.v[0]; for (let d = 0; d < D; d++) x += C.v[d] * W[t * D + d]; const g = 0.3 * (1 / (1 + Math.exp(-x)) - is); CB.g[0] += g; for (let d = 0; d < D; d++) { G[t * D + d] += g * C.v[d]; C.g[d] += g * W[t * D + d]; } }
  for (let t = 0; t < T; t++) for (const r of keep[t]) { touched[r] = 1; for (let d = 0; d < D; d++) E.g[r * D + d] += G[t * D + d] / keep[t].length; }
}

const small = (p) => { let m = 0; for (const x of p.v) m = Math.max(m, Math.abs(x)); const s = m / 127 || 1; return { s, q: Buffer.from(Int8Array.from(p.v, (x) => Math.round(x / s)).buffer).toString("base64") }; };
const packed = () => ({ of, acts, inputs, n: N, d: D, E: small(E), Q: small(Q), V: small(V), B: [...B.v].map((x) => +x.toFixed(4)), U: small(U), UB: [...UB.v].map((x) => +x.toFixed(4)), C: small(C), CB: +CB.v[0].toFixed(4) });
const flat = (s) => String(s || "").toLowerCase().replace(/[׳״'"`\s-]/g, "");
function mark(m, show) {
  const r = open(m), exam = readFileSync(new URL("./exam.tsv", import.meta.url), "utf8").split("\n").filter((l) => l && l[0] !== "#").map((l) => l.split("\t")); let act = 0, five = 0;
  for (const [said, ok, holds = ""] of exam) { const g = r.read(said), good = ok.split("|"), hit = good.includes(g.act); act += hit; five += hit || g.next.some((a) => good.includes(a)); if (show && (!hit || holds)) console.log(hit ? " " : "✗", said, "→", g.act, g.sure, JSON.stringify(g.in), hit ? "" : ok); }
  let h = 0, whole = 0; for (const l of held) { const g = r.read(l.text), hit = g.act === l.act; h += hit; whole += hit && Object.entries(l.in).every(([k, v]) => flat(g.in[k]) === flat(v)); }
  return `exam ${act}/${exam.length} (in five ${five})` + (held.length ? ` · aside ${(100 * h / held.length).toFixed(1)}% act, ${(100 * whole / held.length).toFixed(1)}% with every input` : "");
}

const BATCH = 16, total = Math.ceil(learn.length / BATCH) * EPOCHS, t0 = Date.now();
for (let e = 0; e < EPOCHS; e++) {
  for (let i = learn.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [learn[i], learn[j]] = [learn[j], learn[i]]; }
  for (let i = 0; i < learn.length; i += BATCH) {
    const some = learn.slice(i, i + BATCH); for (const l of some) learnOne(l); step++;
    for (const p of [E, Q, V, B, U, UB, C, CB]) for (let j = 0; j < p.g.length && p !== E; j++) p.g[j] /= some.length;
    const rows = []; for (let r = 0; r < N; r++) if (touched[r]) { rows.push(r); touched[r] = 0; for (let d = 0; d < D; d++) E.g[r * D + d] /= some.length; }
    const lr = LR * (1 - 0.9 * step / total); adam(E, lr, 1e-5, rows); for (const p of [Q, V, U, C]) adam(p, lr, 1e-5); for (const p of [B, UB, CB]) adam(p, lr, 0);
  }
  console.log(`${e + 1}/${EPOCHS} ${Math.round((Date.now() - t0) / 1000)} s · ${mark(packed(), false)}`);
}
const m = packed(); if (process.argv.includes("--misses")) console.log(mark(m, true));
if (OUT) { writeFileSync(OUT, JSON.stringify({ about: "the reader of «עזריה ברגע»: written by train.mjs, never by hand (DGO-4571)", sentences: learn.length, ...m }) + "\n"); console.log("written", OUT); }
