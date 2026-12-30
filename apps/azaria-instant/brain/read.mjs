// read.mjs — the reader of «עזריה ברגע» (DGO-4571): one sentence in, the act it asks for and the words that fill it out,
// in well under a millisecond, with no request and no graphics card. The kind «עזריה בגוף» is (web/body.js, DGO-4562):
// attention over a table of word pieces and nothing else, distilled from a big model (teach.mjs, train.mjs).
//
//   word  → the mean of the vectors of its pieces (the word, its 3–5 letter pieces, the pair with the word before), hashed
//   act   → every act looks at the words with a question of its own: a = softmax(Q·w), says = Σ a·(V·w) + bias
//   input → every word is weighed for every input by itself and its two neighbours on each side; an input is the RUN of
//           words that weighs most, so it is always the person's own words, never words the model made up
//
// The same file runs in the DGO and in the page, and both sides of the training use it: what was learnt is what is read.

const FINAL = { "ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ" };
const WORD = /https?:\/\/\S+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\d[\d:.\-/]*\d|\d|[A-Za-z]+(?:-\d+)?|[\u0590-\u05ea]+(?:["'׳״][\u0590-\u05ea]+)*['׳]?|[?!]/g;
export const AROUND = 2, MAX_WORDS = 48;

/** The words of a sentence as written, each with its place, and `x`, the word as it is compared. */
export function wordsOf(text) {
  const out = [];
  for (const m of String(text || "").matchAll(WORD)) {
    let x = m[0].toLowerCase().replace(/[\u0591-\u05c7"'׳״]/g, "").replace(/[ךםןףץ]/g, (c) => FINAL[c]);
    if (/^https?:/.test(x)) x = "<link>"; else if (x.includes("@")) x = "<mail>";
    else if (/^[a-z]+-\d+$/.test(x)) x = "<item>"; else if (/^\d+[:.]\d\d$/.test(x)) x = "<hour>";
    else if (/^\d/.test(x)) x = x.replace(/\D/g, "").length >= 7 ? "<phone>" : "<num>";
    if (x) out.push({ at: m.index, end: m.index + m[0].length, raw: m[0], x });
    if (out.length === MAX_WORDS) break;
  }
  return out;
}

function hash(s, n) { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } h ^= h >>> 15; h = Math.imul(h, 2246822519); h ^= h >>> 13; return (h >>> 0) % n; }

/** Every word → the places of its pieces in the table of `n` rows. */
export function piecesOf(words, n) {
  return words.map(({ x }, i) => {
    const p = [hash("w" + x, n), hash("b" + (i ? words[i - 1].x : "^") + " " + x, n)];
    if (x[0] !== "<" && x.length > 2) { const y = "<" + x + ">"; for (let k = 3; k <= 5; k++) for (let j = 0; j + k <= y.length; j++) p.push(hash("g" + y.slice(j, j + k), n)); }
    return p;
  });
}

const bytes = (b64) => { const s = atob(b64), a = new Int8Array(s.length); for (let i = 0; i < s.length; i++) a[i] = (s.charCodeAt(i) << 24) >> 24; return a; };
const wide = ({ q, s }) => { const a = bytes(q), f = new Float32Array(a.length); for (let i = 0; i < a.length; i++) f[i] = a[i] * s; return f; };

/** The weights as train.mjs writes them → a reader. */
export function open(m) {
  const { n: N, d: D, acts, inputs, of } = m, E = wide(m.E), Q = wide(m.Q), V = wide(m.V), B = Float32Array.from(m.B), U = wide(m.U), UB = Float32Array.from(m.UB), C = wide(m.C), CB = m.CB, K = acts.length, S = inputs.length, SPAN = 2 * AROUND + 1;
  /** → {act, sure, in: {input: words}, next: [the acts after it]}. `as`: the act is known already (the model on the card
   *  chose it), and only its inputs are cut out of the sentence. */
  function read(text, as = "") {
    const words = wordsOf(text), T = words.length; if (!T) return { act: "none", sure: 1, in: {}, next: [] };
    const P = piecesOf(words, N), W = new Float32Array(T * D), says = new Float32Array(K);
    for (let t = 0; t < T; t++) for (const r of P[t]) for (let d = 0; d < D; d++) W[t * D + d] += E[r * D + d] / P[t].length;
    for (let k = 0; k < K; k++) {
      let top = -1e9, z = 0, s = 0; const a = new Float32Array(T), y = new Float32Array(T);
      for (let t = 0; t < T; t++) { let q = 0, v = 0; for (let d = 0; d < D; d++) { q += Q[k * D + d] * W[t * D + d]; v += V[k * D + d] * W[t * D + d]; } a[t] = q; y[t] = v; if (q > top) top = q; }
      for (let t = 0; t < T; t++) { const e = Math.exp(a[t] - top); z += e; s += e * y[t]; }
      says[k] = s / z + B[k];
    }
    const top = Math.max(...says); let z = 0; for (let k = 0; k < K; k++) z += says[k] = Math.exp(says[k] - top);
    const order = [...says.keys()].sort((a, b) => says[b] - says[a]), act = as || acts[order[0]], got = {};
    // an input of this act: the run of words that weighs most for it, against being nothing (tag 0)
    const wanted = (of[act] || []).map((i) => inputs.indexOf(i)), weigh = new Float32Array(T * S);
    if (wanted.length) for (let t = 0; t < T; t++) for (let i = 0; i < S; i++) {
      if (i && !wanted.includes(i)) continue; let u = UB[i];
      for (let w = 0; w < SPAN; w++) { const o = t + w - AROUND; if (o >= 0 && o < T) for (let d = 0; d < D; d++) u += U[(i * SPAN + w) * D + d] * W[o * D + d]; }
      weigh[t * S + i] = u;
    }
    const taken = new Uint8Array(T);
    const runs = wanted.map((i) => { let best = 0, b = -1, e = -1; for (let s = 0; s < T; s++) { let sum = 0; for (let t = s; t < T; t++) { sum += weigh[t * S + i] - Math.max(weigh[t * S], ...wanted.filter((o) => o !== i).map((o) => weigh[t * S + o])); if (sum > best) { best = sum; b = s; e = t; } } } return { i, best, b, e }; }).filter((r) => r.b >= 0).sort((a, b) => b.best - a.best);
    for (const r of runs) {
      let { b, e } = r; while (b <= e && taken[b]) b++; while (e >= b && taken[e]) e--; if (b > e) continue;
      for (let t = b; t <= e; t++) taken[t] = 1;
      // «לאמא» is «אמא»: whether the letter glued to its first word is the input's own is learnt too
      let cut = CB; for (let d = 0; d < D; d++) cut += C[d] * W[b * D + d];
      const glued = cut > 0 && /^[\u05d0-\u05ea]{3,}/.test(words[b].raw) ? 1 : 0;
      got[inputs[r.i]] = String(text).slice(words[b].at + glued, words[e].end);
    }
    return { act, sure: +(1 / z).toFixed(3), in: got, next: order.slice(1, 5).map((k) => acts[k]) };
  }
  return { read, acts, inputs, of };
}
