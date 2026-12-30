/* cut.js — the body of «עזריה בגוף» and what he wears, cut from his measures (the studio, DGO-4756).

   One idea holds all of it: the body is a distance field («how far is this point from his skin»), and a garment is the same
   field let out by its ease and cut at its hems. So whatever is changed in his shape, his clothes are cut again to it, and
   nothing here is a model somebody drew. No three.js and no page in this file: it runs in node too (adapter/test_studio.mjs).

   Metres; his feet at 0, his face to +z, his left hand (on the screen's left, as the flat figure's `la`) at -x. */

export const BONES = ["pelvis", "chest", "head", "uaL", "faL", "haL", "uaR", "faR", "haR", "thL", "shL", "ftL", "thR", "shR", "ftR"];
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
const step = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
const smax = (a, b, k) => { const h = Math.max(k - Math.abs(a - b), 0) / k; return Math.max(a, b) + h * h * k * 0.25; };
const smin = (a, b, k) => { const h = Math.max(k - Math.abs(a - b), 0) / k; return Math.min(a, b) - h * h * k * 0.25; };
const V = { add: (a, b, s = 1) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s], sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], len: (a) => Math.hypot(a[0], a[1], a[2]) };

// ── his measures ─────────────────────────────────────────────────────────────
// a table of half-widths and half-depths up the trunk, for a man of 1.74 m
const TRUNK = [[0.84, 0.13, 0.095, "hips"], [0.93, 0.166, 0.115, "hips"], [1.01, 0.15, 0.106, "hips"], [1.09, 0.13, 0.096, "waist"], [1.19, 0.146, 0.106, "chest"], [1.29, 0.163, 0.117, "chest"], [1.37, 0.158, 0.1, "chest"], [1.42, 0.115, 0.074, "chest"], [1.465, 0.06, 0.055, ""]];
const LINE = 0.045;                                          // the figure of the chat: every part of him is this thick

export function measure(shape = {}) {
  const s = { height: 1.74, fill: 1, head: 1, shoulders: 1, chest: 1, waist: 1, hips: 1, arms: 1, legs: 1, ...shape }, k = s.height / 1.74, f = s.fill, of = (full) => lerp(LINE, full, f) * k;
  const trunk = TRUNK.map(([y, w, d, part]) => { const by = part ? s[part] : 1; return [y * k, of(w * by), of(d * (1 + (by - 1) * 0.9))]; });
  const sh = 0.168 * s.shoulders * lerp(0.35, 1, f) * k, hipX = 0.088 * lerp(0.5, 1, f) * (1 + (s.hips - 1) * 0.6) * k, A = 42 * Math.PI / 180, dir = [Math.sin(A), -Math.cos(A), 0];
  const arm = (side) => { const a = [side * sh, 1.402 * k, -0.004], d = [side * dir[0], dir[1], 0], e = V.add(a, d, 0.275 * k), w = V.add(e, d, 0.245 * k); return { sh: a, el: e, wr: w, tip: V.add(w, d, 0.085 * k), d }; };
  const leg = (side) => { const h = [side * hipX, 0.9 * k, 0], kn = [side * (hipX + 0.018 * k), 0.49 * k, 0.006], an = [side * (hipX + 0.03 * k), 0.082 * k, -0.004]; return { hip: h, kn, an, toe: [an[0] + side * 0.012, 0.034 * k, 0.135 * k] }; };
  const R = { ua: [of(0.05 * s.arms), of(0.04 * s.arms)], fa: [of(0.041 * s.arms), of(0.029 * s.arms)], ha: [of(0.031 * s.arms), of(0.02 * s.arms)], th: [of(0.082 * s.legs), of(0.056 * s.legs)], shn: [of(0.056 * s.legs), of(0.037 * s.legs)], ft: [of(0.042), of(0.03)], neck: of(0.05), head: 0.108 * s.head * k };
  return { shape: s, k, f, trunk, hipX, L: arm(-1), Rr: arm(1), legL: leg(-1), legR: leg(1), R, pelvis: [0, 0.93 * k, 0], waist: [0, 1.09 * k, 0], neck: [0, 1.46 * k, -0.004], head: [0, 1.505 * k + R.head * 0.98, 0.006], UA: 0.275 * k, FA: 0.245 * k, TH: V.len(V.sub(leg(1).kn, leg(1).hip)), SH: V.len(V.sub(leg(1).an, leg(1).kn)) };
}

// ── distances ────────────────────────────────────────────────────────────────
// a limb: a line between two points with a radius at each end
const limb = (a, b, ra, rb = ra) => { const x = b[0] - a[0], y = b[1] - a[1], z = b[2] - a[2]; return { ax: a[0], ay: a[1], az: a[2], x, y, z, q: 1 / (x * x + y * y + z * z), ra, dr: rb - ra }; };
function far(p, l) { const x = p[0] - l.ax, y = p[1] - l.ay, z = p[2] - l.az; let t = (x * l.x + y * l.y + z * l.z) * l.q; t = t < 0 ? 0 : t > 1 ? 1 : t; const u = x - l.x * t, v = y - l.y * t, w = z - l.z * t; return Math.sqrt(u * u + v * v + w * w) - l.ra - l.dr * t; }
// the trunk: an ellipse that changes with the height
function wide(rows, y) { let i = 0; while (i < rows.length - 2 && y > rows[i + 1][0]) i++; const a = rows[i], b = rows[i + 1], t = step(a[0], b[0], y); return [lerp(a[1], b[1], t), lerp(a[2], b[2], t)]; }
function tube(p, rows) {
  const y = p[1], n = rows.length; let i = 0; while (i < n - 2 && y > rows[i + 1][0]) i++; const a = rows[i], b = rows[i + 1]; let t = (y - a[0]) / (b[0] - a[0]); t = t < 0 ? 0 : t > 1 ? 1 : t * t * (3 - 2 * t); const w = a[1] + (b[1] - a[1]) * t, d = a[2] + (b[2] - a[2]) * t;
  const x = p[0], z = p[2], q = Math.sqrt((x * x) / (w * w) + (z * z) / (d * d)), side = q > 1 ? Math.sqrt(x * x + z * z) * (1 - 1 / q) : (q - 1) * (w < d ? w : d), top = y - rows[n - 1][0], low = a === rows[0] ? rows[0][0] - y : -1, cap = top > low ? top : low;
  return cap > 0 ? (side > 0 ? Math.sqrt(side * side + cap * cap) : cap) : side > cap ? side : cap;
}

// from this much of a body on he has hands of his own (hands.js); nearer to the line of the chat his arm ends round, as he was drawn
export const fingered = (m) => m.f >= 0.55;
export function skin(m) {
  const { R } = m, arm = (a) => { const fa = limb(a.el, fingered(m) ? V.add(a.wr, a.d, -0.048 * m.k) : a.wr, ...R.fa); return [limb(a.sh, a.el, ...R.ua), fa, fingered(m) ? null : limb(a.wr, a.tip, ...R.ha)]; }, leg = (l) => [limb(l.hip, l.kn, ...R.th), limb(l.kn, l.an, ...R.shn), limb(l.an, l.toe, ...R.ft)], arms = [arm(m.L), arm(m.Rr)], legs = [leg(m.legL), leg(m.legR)], neck = limb(m.neck, m.head, R.neck, R.neck * 0.9), low = 0.6 * m.k, high = 1.0 * m.k, H = m.head;
  return (p) => {
    const y = p[1], side = p[0] > 0 ? 1 : 0; let d = tube(p, m.trunk);
    for (let i = 0; i < 2; i++) { if (i !== side && Math.abs(p[0]) > 0.06) continue; const a = arms[i], g = legs[i]; if (y > low) { const both = smin(far(p, a[0]), far(p, a[1]), 0.02); d = smin(d, a[2] ? smin(both, far(p, a[2]), 0.02) : both, 0.05); } if (y < high) d = smin(d, smin(smin(far(p, g[0]), far(p, g[1]), 0.02), far(p, g[2]), 0.03), 0.035); }
    if (y > 1.3 * m.k) { d = smin(d, far(p, neck), 0.04); const x = p[0] - H[0], yy = y - H[1], z = p[2] - H[2]; d = smin(d, Math.sqrt(x * x + yy * yy + z * z) - R.head, 0.025); }
    return d;
  };
}

// ── from a field to a net of even cells ──────────────────────────────────────
// which way is out, from four looks around the point; the fourth number is how far out the point is
const T4 = [0, 0, 0];
function grad(f, p, e = 0.002) { const [x, y, z] = p, at = (a, b, c) => { T4[0] = x + a * e; T4[1] = y + b * e; T4[2] = z + c * e; return f(T4); }, a = at(1, -1, -1), b = at(-1, -1, 1), c = at(-1, 1, -1), d = at(1, 1, 1), k = 1 / (4 * e); return [(a - b - c + d) * k, (c - a - b + d) * k, (b - a - c + d) * k, (a + b + c + d) / 4]; }
function onto(f, p, g = grad(f, p)) { const q = g[0] * g[0] + g[1] * g[1] + g[2] * g[2] || 1, d = clamp(g[3] / q, -0.03, 0.03); p[0] -= g[0] * d; p[1] -= g[1] * d; p[2] -= g[2] * d; return g; }

// surface nets: one point for each cell the surface passes, a square for each edge it crosses
export function net(f, lo, hi, h) {
  const n = [0, 1, 2].map((i) => Math.max(2, Math.ceil((hi[i] - lo[i]) / h) + 1)), [X, Y, Z] = n, F = new Float32Array(X * Y * Z), id = (x, y, z) => x + X * (y + Y * z);
  // by blocks of four: a block that is far from the surface is answered by its middle, and only the near ones are looked into
  const S = 4, q = [0, 0, 0], away = h * S * 0.87 * 2.4;            // an ellipse says it is farther than it is, by as much as it is flat
  for (let bz = 0; bz < Z; bz += S) for (let by = 0; by < Y; by += S) for (let bx = 0; bx < X; bx += S) {
    q[0] = lo[0] + (bx + 1.5) * h; q[1] = lo[1] + (by + 1.5) * h; q[2] = lo[2] + (bz + 1.5) * h; const mid = f(q), whole = Math.abs(mid) > away;
    for (let z = bz; z < Math.min(Z, bz + S); z++) for (let y = by; y < Math.min(Y, by + S); y++) for (let x = bx; x < Math.min(X, bx + S); x++) { if (whole) F[id(x, y, z)] = mid; else { q[0] = lo[0] + x * h; q[1] = lo[1] + y * h; q[2] = lo[2] + z * h; F[id(x, y, z)] = f(q); } }
  }
  const cell = new Int32Array(X * Y * Z).fill(-1), pts = [], quads = [], C = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0], [0, 0, 1], [1, 0, 1], [0, 1, 1], [1, 1, 1]], E = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]];
  for (let z = 0; z < Z - 1; z++) for (let y = 0; y < Y - 1; y++) for (let x = 0; x < X - 1; x++) {
    let sx = 0, sy = 0, sz = 0, c = 0;
    for (const [a, b] of E) { const A = C[a], B = C[b], va = F[id(x + A[0], y + A[1], z + A[2])], vb = F[id(x + B[0], y + B[1], z + B[2])]; if ((va < 0) === (vb < 0)) continue; const t = va / (va - vb); sx += A[0] + (B[0] - A[0]) * t; sy += A[1] + (B[1] - A[1]) * t; sz += A[2] + (B[2] - A[2]) * t; c++; }
    if (c) { cell[id(x, y, z)] = pts.length; pts.push([lo[0] + (x + sx / c) * h, lo[1] + (y + sy / c) * h, lo[2] + (z + sz / c) * h]); }
  }
  const put = (a, b, c, d, flip) => { if (a < 0 || b < 0 || c < 0 || d < 0) return; quads.push(flip ? [a, d, c, b] : [a, b, c, d]); };
  for (let z = 1; z < Z - 1; z++) for (let y = 1; y < Y - 1; y++) for (let x = 1; x < X - 1; x++) {
    const v = F[id(x, y, z)] < 0;
    if (v !== F[id(x + 1, y, z)] < 0) put(cell[id(x, y - 1, z - 1)], cell[id(x, y, z - 1)], cell[id(x, y, z)], cell[id(x, y - 1, z)], !v);
    if (v !== F[id(x, y + 1, z)] < 0) put(cell[id(x - 1, y, z - 1)], cell[id(x - 1, y, z)], cell[id(x, y, z)], cell[id(x, y, z - 1)], !v);
    if (v !== F[id(x, y, z + 1)] < 0) put(cell[id(x - 1, y - 1, z)], cell[id(x, y - 1, z)], cell[id(x, y, z)], cell[id(x - 1, y, z)], !v);
  }
  return { pts, quads };
}
function rings(quads, n) { const near = Array.from({ length: n }, () => new Set()); for (const q of quads) for (let i = 0; i < q.length; i++) { near[q[i]].add(q[(i + 1) % q.length]); near[q[(i + 1) % q.length]].add(q[i]); } return near.map((s) => [...s]); }
function edgeOnce(quads) { const c = new Map(); for (const q of quads) for (let i = 0; i < q.length; i++) { const a = q[i], b = q[(i + 1) % q.length], k = a < b ? a * 1e6 + b : b * 1e6 + a; c.set(k, (c.get(k) || 0) + 1); } return c; }
// every point goes to the middle of its neighbours, along the surface: the cells become even, and the cloth folds alike everywhere
function even(f, pts, near, times, held) {
  for (let t = 0; t < times; t++) for (let i = 0; i < pts.length; i++) {
    const p = pts[i], line = held && held[i], N = line ? line.along : near[i]; if (!N || !N.length) continue;
    const m = [0, 0, 0]; for (const j of N) { m[0] += pts[j][0]; m[1] += pts[j][1]; m[2] += pts[j][2]; }
    const g = onto(f, p), q = V.dot(g, g) || 1, d = [m[0] / N.length - p[0], m[1] / N.length - p[1], m[2] / N.length - p[2]], out = V.dot(d, g) / q;
    for (let c = 0; c < 3; c++) p[c] += (d[c] - g[c] * out) * 0.6;
    if (line) toHem(f, line.cut, p); else if (t === times - 1) onto(f, p);
  }
}
function toHem(f, cut, p) { for (let t = 0; t < 2; t++) { const g = grad(f, p), q = V.dot(g, g) || 1, c = cut(p), gc = grad(cut, p), k = V.dot(gc, g) / q, s = [gc[0] - g[0] * k, gc[1] - g[1] * k, gc[2] - g[2] * k], S = V.dot(s, s); if (S > 1e-6) { const l = Math.sqrt(S), d = clamp(c / l, -0.02, 0.02) / l; p[0] -= s[0] * d; p[1] -= s[1] * d; p[2] -= s[2] * d; } onto(f, p); } }

function halves(pts, q) { const D = (a, b) => V.len(V.sub(pts[a], pts[b])); return q.length === 3 ? [q] : D(q[0], q[2]) <= D(q[1], q[3]) ? [[q[0], q[1], q[2]], [q[0], q[2], q[3]]] : [[q[0], q[1], q[3]], [q[1], q[2], q[3]]]; }

export function body(m, h = 0.019) {
  const f = skin(m), k = m.k, reach = m.Rr.tip[0] + 0.06, depth = Math.max(...m.trunk.map((r) => r[2]), m.R.head, m.R.th[0] + 0.02) + 0.03;
  const { pts, quads } = net(f, [-reach, -0.03, -depth], [reach, m.head[1] + m.R.head + 0.04, Math.max(depth, m.legR.toe[2] + 0.07)], h * k); even(f, pts, rings(quads, pts.length), 2);
  const tri = quads.flatMap((q) => halves(pts, q)), nor = pts.map((p) => { const g = grad(f, p, 0.004), L = V.len(g) || 1; return [g[0] / L, g[1] / L, g[2] / L]; }), w = weigher(m), sk = pts.map(w);
  return { positions: new Float32Array(pts.flat()), normals: new Float32Array(nor.flat()), triangles: new Uint32Array(tri.flat()), skinIndex: new Uint16Array(sk.flatMap((s) => s.i)), skinWeight: new Float32Array(sk.flatMap((s) => s.w)) };
}

// which bones carry a point: the nearest four, the nearest most of all
export function bonesOf(m) {
  const arm = (a) => [[a.sh, a.el, m.R.ua[0]], [a.el, a.wr, m.R.fa[0]], [a.wr, a.tip, m.R.ha[0]]], leg = (l) => [[l.hip, l.kn, m.R.th[0]], [l.kn, l.an, m.R.shn[0]], [l.an, l.toe, m.R.ft[0]]], t = wide(m.trunk, m.pelvis[1]), c = wide(m.trunk, 1.3 * m.k);
  return [[[0, 0.86 * m.k, 0], [0, 1.0 * m.k, 0], t[1]], [[0, 1.16 * m.k, 0], [0, 1.42 * m.k, 0], c[1]], [V.add(m.neck, [0, 0.03 * m.k, 0]), m.head, m.R.head], ...arm(m.L), ...arm(m.Rr), ...leg(m.legL), ...leg(m.legR)];
}
export function weigher(m) {
  const B = bonesOf(m), lines = B.map(([a, b, r]) => limb(a, b, r)), W = wide(m.trunk, m.pelvis[1])[0];
  return (p) => {
    const all = B.map((_, i) => { let d = i < 2 ? 0 : Math.max(0, far(p, lines[i])); if (i < 2) d = Math.max(0, tube(p, m.trunk)) + Math.max(0, i ? 1.16 * m.k - p[1] : p[1] - 1.0 * m.k) * 0.9; if (i >= 3 && (p[0] > 0) !== (B[i][0][0] > 0)) d += Math.abs(p[0]) * 2; if (i >= 9 && p[1] > m.legL.hip[1]) d += (p[1] - m.legL.hip[1]) * 0.8; if ((i === 3 || i === 6) && Math.abs(p[0]) < m.Rr.sh[0]) d += (m.Rr.sh[0] - Math.abs(p[0])) * 0.8; return [i, 1 / (d + 0.012 + W * 0.02) ** 3]; }).sort((x, y) => y[1] - x[1]).slice(0, 4), s = all.reduce((n, x) => n + x[1], 0);
    return { i: all.map((x) => x[0]), w: all.map((x) => x[1] / s) };
  };
}

// what the cloth leans on: round bars that follow the bones. [bone, a, b, radius a, radius b]
export function bars(m) {
  const out = [], T = (bone, y) => { const [w, d] = wide(m.trunk, y * m.k), r = Math.min(w, d), l = Math.max(0.004, w - r); out.push([bone, [-l, y * m.k, 0], [l, y * m.k, 0], r, r]); }, two = (bone, a, b, ra, rb) => { const c = a.map((v, i) => (v + b[i]) / 2), r = (ra + rb) / 2; out.push([bone, a, c, ra, r], [bone, c, b, r, rb]); };
  for (const y of [0.87, 0.94, 1.02]) T(0, y); for (const y of [1.1, 1.18, 1.26, 1.33, 1.385]) T(1, y);
  const s = m.R.ua[0] * 0.98; out.push([1, m.L.sh, m.Rr.sh, s, s], [1, m.neck, V.add(m.neck, [0, 0.05 * m.k, 0]), m.R.neck, m.R.neck], [2, m.head, V.add(m.head, [0, 0.004, 0]), m.R.head, m.R.head]);
  [[3, m.L], [6, m.Rr]].forEach(([b, a]) => { two(b, a.sh, a.el, ...m.R.ua); two(b + 1, a.el, a.wr, ...m.R.fa); out.push([b + 2, a.wr, a.tip, ...m.R.ha]); });
  [[9, m.legL], [12, m.legR]].forEach(([b, l]) => { two(b, l.hip, l.kn, ...m.R.th); two(b + 1, l.kn, l.an, ...m.R.shn); out.push([b + 2, l.an, l.toe, ...m.R.ft]); });
  return out;
}

// ── the cuts ─────────────────────────────────────────────────────────────────
// each: { f: the garment as a field, lo, hi, hems: [a rule that is < 0 where there is cloth], pin: which hem is held by the body }
const LAYER = { trousers: 0.012, skirt: 0.014, shirt: 0.02, coat: 0.036, cape: 0.05 };
// how far a garment is let out from him, in metres. What is worn over another is wider than it by a finger (13 mm): two cloths that
// begin inside each other are never parted
export const easeOf = (wear, under = 0) => (wear.cut === "scarf" ? 0 : Math.max(LAYER[wear.cut] + (wear.fit ?? 0.4) * 0.045, under ? under + 0.013 : 0));
export function pattern(m, wear) {
  const { k } = m, fit = wear.fit ?? 0.4, long = wear.length ?? 0.5, arm = wear.sleeve ?? 0.5, ease = easeOf(wear, wear.under) * k, T = m.trunk, chest = Math.max(...T.slice(4, 7).map((r) => r[1])), hips = Math.max(...T.slice(0, 3).map((r) => r[1]));
  const on = (rows) => { const [y, w, d] = rows[rows.length - 1]; return [y + 0.09 * k, w, d]; };    // the neck of a garment goes on up past its hem, so the hem cuts a tube and never its lid
  const grown = (e, y0, box = 0, flare = 0, waist = 1.05 * k) => {               // the trunk let out by e, straighter as `box` grows, wider under the waist as `flare` does, down to y0
    const rows = T.map(([y, tw, td]) => { const low = y < 0.97 * k, w = low ? Math.max(tw, m.hipX + m.R.th[0]) : tw, d = low ? Math.max(td, m.R.th[0] + 0.012) : td, mid = y < 1.38 * k && y > 0.86 * k, W = mid ? lerp(w, Math.max(chest, hips), box) : w, D = mid ? lerp(d, Math.max(...T.map((r) => r[2])), box) : d, up = step(1.36 * k, 1.44 * k, y), g = e * lerp(1, 0.55, up), out = Math.max(0, waist - y) * flare; return [y, W + g + out, D + g + out]; }); rows.push(on(rows));
    const [y, w, d] = rows[0]; if (y0 < y) { const more = (y - y0) * flare; rows.unshift([y0, w + more, d + more]); } return rows;
  };
  const [armL, armR] = [m.L, m.Rr].map((a) => limb(a.sh, a.tip, m.R.ua[0] + ease * 0.95 + 0.006, m.R.fa[1] + ease * 0.95 + 0.012)), sleeves = (d, p) => smin(d, far(p, p[0] > 0 ? armR : armL), 0.045);
  const onArm = (p) => { const a = p[0] > 0 ? m.Rr : m.L, t = V.dot(V.sub(p, a.sh), a.d), q = V.add(a.sh, a.d, t); return [t, V.len(V.sub(p, q))]; }; let trunk = T;
  // a point is the sleeve's when it is nearer to the arm than to the trunk of this garment
  const edge = (p) => Math.max(far(p, p[0] > 0 ? armR : armL) - tube(p, trunk), 0.02 - onArm(p)[0]), isArm = (p) => edge(p) < 0;
  // a hem has where it holds and the line it is: which cells are cloth is asked of both, and its edge is laid on the line alone
  const hem = (line, holds) => Object.assign((p) => (holds(p) ? line(p) : -1), { line });
  const neck = (dip) => (p) => p[1] - (1.452 - dip * step(-0.01, 0.09, p[2]) + 1.2 * Math.max(0, Math.abs(p[0]) / k - 0.052)) * k, sleeve = hem((p) => onArm(p)[0] - lerp(0.13, m.UA + m.FA + 0.005, arm), isArm), hemAt = (y) => hem((p) => y - p[1], (p) => !isArm(p) || p[1] < y + 0.02);
  const slit = (half) => hem((p) => half - Math.abs(p[0]), (p) => p[2] > 0.02), R = m.Rr.tip[0] + 0.12;
  const nape = (p) => p[1] > 1.42 * k && p[2] < 0.03 && Math.abs(p[0]) < 0.12 * k;       // what sits on his neck is held behind it and on both sides
  switch (wear.cut) {
    case "shirt": { const y = lerp(0.97, 0.66, long) * k, rows = trunk = grown(ease, y - 0.06, 0.45 + fit * 0.5, fit * 0.1); return { arm: isArm, edge, f: (p) => sleeves(tube(p, rows), p), lo: [-R, y - 0.05, -0.3], hi: [R, 1.57 * k, 0.32], hems: [neck(0.045), hemAt(y), sleeve], pin: nape, on: 1 }; }
    case "coat": { const y = lerp(0.8, 0.28, long) * k, rows = trunk = grown(ease, y - 0.06, 0.55 + fit * 0.4, 0.12 + fit * 0.16); return { arm: isArm, edge, f: (p) => sleeves(tube(p, rows), p), lo: [-R, y - 0.05, -0.42], hi: [R, 1.57 * k, 0.44], hems: [neck(0.04), hemAt(y), sleeve, slit(0.012)], pin: nape, on: 1 }; }
    case "cape": { const y = lerp(0.95, 0.24, long) * k, rows = T.filter((r) => r[0] > 1.3 * k).map(([yy, w, d]) => { const up = step(1.34 * k, 1.44 * k, yy), g = ease * lerp(1.1, 0.6, up); return [yy, w + g + lerp(m.R.ua[0] * 1.6, 0, up), d + g]; }), flare = 0.2 + fit * 0.32, [y1, w1, d1] = rows[0]; rows.unshift([y - 0.06, w1 + (y1 - y) * flare, d1 + (y1 - y) * flare]); rows.push(on(rows)); const W = w1 + (y1 - y) * flare + 0.08, D = d1 + (y1 - y) * flare + 0.08;
      // over the shoulders it is as round as they are, and from the armpit down it hangs behind his arms
      const caps = [m.L, m.Rr].map((a) => limb(a.sh, V.add(a.sh, a.d, 0.09 * k), m.R.ua[0] + ease * 0.95 + 0.008)), back = Math.min(m.R.ua[0] + ease + 0.012, wide(rows, 1.25 * k)[1] * 0.65); return { f: (p) => smin(tube(p, rows), far(p, caps[p[0] > 0 ? 1 : 0]), 0.06), lo: [-W, y - 0.05, -D], hi: [W, 1.57 * k, D], hems: [neck(0.02), (p) => y - p[1], (p) => p[2] - lerp(-back, 0.05, step(1.33 * k, 1.46 * k, p[1]))], pin: (p) => p[1] > 1.41 * k, on: 1 }; }
    case "skirt": { const y = lerp(0.72, 0.12, long) * k, rows = grown(ease, y - 0.06, 0.2, 0.16 + fit * 0.36), top = 1.03 * k, D = rows[0][2] + 0.06, W = rows[0][1] + 0.06; return { f: (p) => tube(p, rows), lo: [-W, y - 0.05, -D], hi: [W, top + 0.08, D], hems: [(p) => p[1] - top, (p) => y - p[1]], pin: (p) => p[1] > top - 0.004 }; }
    case "trousers": { const top = 1.03 * k, rows = grown(ease, 0.8 * k, 0.1, 0), legs = [m.legL, m.legR], end = lerp(0.62, 0.1, long) * k, ra = m.R.th[0] + ease * 1.05, rb = lerp(m.R.shn[1] + ease * 0.9 + 0.012, ra * 0.98, fit * 0.8);
      const [one, two] = legs.map((l) => limb([l.hip[0], l.hip[1] - 0.02, 0], [l.an[0], l.an[1] - 0.09, 0], ra, rb)); // each leg stays on its own side, so between them there is air and not cloth
      const side = (p, l, s) => smax(far(p, l), 0.01 - s * p[0], 0.02); return { mid: 1, f: (p) => smin(tube(p, rows), Math.min(side(p, one, -1), side(p, two, 1)), 0.03), lo: [-0.36 * k - ease, end - 0.05, -0.3], hi: [0.36 * k + ease, top + 0.08, 0.3], hems: [(p) => p[1] - top, (p) => end - p[1]], pin: (p) => p[1] > top - 0.004 }; }
  }
  throw new Error(`no such cut: ${wear.cut}`);
}

// a garment: the net the cloth is simulated on, the same net opened along its seams for the weave to lie straight, and what holds it
export function garment(m, wear, cell = 0.024) {
  if (wear.cut === "scarf") return scarf(m, wear, cell);
  // a net laid on a corner of the surface may join three cells at one edge, which no cloth does: it is laid again a little aside
  let g; for (const aside of [0, 0.37, 0.61, 0.83]) { g = sew(m, wear, cell, aside); if (g.sound) break; } return g;
}
function sew(m, wear, cell, aside) {
  const P = pattern(m, wear), h = cell * m.k, raw = net(P.f, P.lo.map((v, i) => (P.mid && !i ? -Math.ceil(-v / h) * h : v - aside * h)), P.hi, h), worst = (p) => { let b = P.hems[0], v = -9; for (const c of P.hems) { const x = c(p); if (x > v) { v = x; b = c; } } return [v, b]; };
  even(P.f, raw.pts, rings(raw.quads, raw.pts.length), 3);
  let quads = raw.quads.filter((q) => q.every((i) => worst(raw.pts[i])[0] < h * 0.45));
  // the largest piece alone; a corner that hangs by one point is not cloth
  const root = [...raw.pts.keys()], find = (i) => { while (root[i] !== i) i = root[i] = root[root[i]]; return i; }; for (const q of quads) for (let i = 1; i < q.length; i++) root[find(q[i])] = find(q[0]);
  const size = new Map(); for (const q of quads) size.set(find(q[0]), (size.get(find(q[0])) || 0) + 1); const main = [...size].sort((a, b) => b[1] - a[1])[0]; if (!main) throw new Error("the cut left no cloth"); quads = quads.filter((q) => find(q[0]) === main[0]);
  for (let more = true; more;) { const c = edgeOnce(quads), before = quads.length; quads = quads.filter((q) => q.filter((a, i) => { const b = q[(i + 1) % 4]; return c.get(a < b ? a * 1e6 + b : b * 1e6 + a) > 1; }).length >= 2); more = quads.length < before; }
  const at = new Map(), pts = []; for (const q of quads) for (let i = 0; i < 4; i++) { if (!at.has(q[i])) { at.set(q[i], pts.length); pts.push(raw.pts[q[i]]); } q[i] = at.get(q[i]); }
  const near = rings(quads, pts.length), held = [], once = edgeOnce(quads); for (const [key, n] of once) if (n === 1) { const a = Math.floor(key / 1e6), b = key % 1e6; (held[a] ||= { along: [] }).along.push(b); (held[b] ||= { along: [] }).along.push(a); }
  held.forEach((x, i) => { if (x) { x.cut = P.hems.filter((c) => c(pts[i]) !== -1).sort((a, b) => Math.abs(a(pts[i])) - Math.abs(b(pts[i])))[0]; x.cut = x.cut.line || x.cut; toHem(P.f, x.cut, pts[i]); } }); even(P.f, pts, near, 10, held);
  const tris = quads.flatMap((q) => halves(pts, q)).filter(([a, b, c]) => a !== b && b !== c && a !== c), hem = []; held.forEach((x, i) => { if (x) hem.push(i); });
  return Object.assign(dress(m, pts, tris, hem, P.pin ? hem.filter((i) => P.pin(pts[i])) : [], pieces(m, wear, P.arm, P.edge), null, P.on), { sound: ![...once.values()].some((n) => n > 2) });
}
// which piece of the pattern a triangle belongs to, and the point laid flat on that piece in metres
function pieces(m, wear, isArm, edge) {
  const legs = wear.cut === "trousers", arms = wear.cut === "shirt" || wear.cut === "coat", axis = (a, d) => ({ a, d });
  const L = { trunk: axis([0, 0, 0], [0, 1, 0]), armL: axis(m.L.sh, m.L.d), armR: axis(m.Rr.sh, m.Rr.d), legL: axis([m.legL.hip[0], 0, 0], [0, 1, 0]), legR: axis([m.legR.hip[0], 0, 0], [0, 1, 0]) };
  const which = (c) => { if (arms && isArm(c)) return c[0] > 0 ? "armR" : "armL"; if (legs && c[1] < 0.84 * m.k) return c[0] > 0 ? "legR" : "legL"; return "trunk"; };
  const lay = (piece, p) => { const { a, d } = L[piece], s = V.sub(p, a), v = V.dot(s, d), r = V.sub(s, d.map((x) => x * v)), side = piece === "trunk" || piece[0] === "l" ? [1, 0, 0] : [d[1], -d[0], 0], x = V.dot(r, side), z = r[2]; return [Math.atan2(x, z), Math.hypot(x, z), v]; };
  // how far a point is from the nearest seam: where a sleeve is sewn in, up the back, and down both sides of a trouser leg
  const seam = (p) => {
    let d = 9; if (arms) { const g = grad(edge, p, 0.004); d = Math.abs(g[3]) / Math.max(0.5, V.len(g)); } const w = which(p), [th, r] = lay(w, p);
    if (legs) return w === "trunk" ? Math.abs(p[0]) : Math.abs(p[2]); return Math.min(d, Math.abs(th) > Math.PI / 2 ? Math.abs(Math.sin(th)) * r : 9);
  };
  // how far a point may go from where his body would carry it. What hangs free (a hem under the waist, a cape) goes where it will
  const leash = (p) => (legs ? 0.075 : arms ? (isArm(p) ? 0.06 : 0.07 + Math.max(0, 1.12 * m.k - p[1]) * 0.9) : 9);
  return { which, lay, seam, leash };
}
function dress(m, pts, tris, hem, pin, P, flat, on) {
  const n = pts.length, dist = (seeds, walls) => { const D = new Float32Array(n).fill(9), near = walls || rings(tris, n), q = seeds.slice(); seeds.forEach((i) => { D[i] = 0; }); for (let c = 0; c < q.length; c++) { const i = q[c]; for (const j of near[i]) { const d = D[i] + V.len(V.sub(pts[i], pts[j])); if (d < D[j] - 1e-5 && d < 0.12) { D[j] = d; q.push(j); } } } return D; };
  const render = [], uv = [], cut = [], toSim = [], idx = [], made = new Map(), seam = new Set(), first = new Map();
  if (flat) { pts.forEach((p, i) => { render.push(p); uv.push(...flat[i]); toSim.push(i); }); tris.forEach((t) => idx.push(...t)); }
  else {
    // around each piece the mean radius is the thread's own measure, so a check is as wide at the cuff as at the shoulder
    const name = tris.map((t) => P.which([0, 1, 2].map((c) => (pts[t[0]][c] + pts[t[1]][c] + pts[t[2]][c]) / 3))), sum = {}; tris.forEach((t, k) => { for (const i of t) { const s = (sum[name[k]] ||= [0, 0]); s[0] += P.lay(name[k], pts[i])[1]; s[1]++; } });
    tris.forEach((t, k) => { const w = name[k], r = sum[w][0] / sum[w][1], q = t.map((i) => P.lay(w, pts[i])), wrap = Math.max(...q.map((x) => x[0])) - Math.min(...q.map((x) => x[0])) > Math.PI;
      t.forEach((i, j) => { const th = wrap && q[j][0] < 0 ? q[j][0] + 2 * Math.PI : q[j][0], key = `${i}|${w}|${wrap && q[j][0] < 0 ? 1 : 0}`; if (first.has(i) && first.get(i) !== key) seam.add(i); else first.set(i, key); let v = made.get(key); if (v === undefined) { v = render.length; made.set(key, v); render.push(pts[i]); uv.push(th * r, q[j][2]); toSim.push(i); } idx.push(v); }); });
  }
  const near = rings(tris, n), H = dist(hem, near), S = flat ? new Float32Array(n).fill(9) : pts.map(P.seam); toSim.forEach((i) => cut.push(S[i], H[i]));
  const area = new Float32Array(n); let mean = 0, most = 0, c = 0; for (const t of tris) { const a = V.sub(pts[t[1]], pts[t[0]]), b = V.sub(pts[t[2]], pts[t[0]]), A = 0.5 * Math.hypot(a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]); for (const i of t) area[i] += A / 3; for (let e = 0; e < 3; e++) { const l = V.len(V.sub(pts[t[e]], pts[t[(e + 1) % 3]])); mean += l; most = Math.max(most, l); c++; } }
  const w = weigher(m), whole = flat ? [] : pts.map(w);
  return { leash: flat ? null : { most: new Float32Array(pts.map(P.leash)), i: new Uint8Array(whole.flatMap((s) => s.i)), w: new Float32Array(whole.flatMap((s) => s.w)) }, positions: new Float32Array(pts.flat()), triangles: new Uint32Array(tris.flat()), render: { positions: new Float32Array(render.flat()), triangles: new Uint32Array(idx), uv: new Float32Array(uv), cut: new Float32Array(cut) }, toSim: new Uint32Array(toSim), area, pins: pin, pinSkin: pin.map((i) => (on === undefined ? w(pts[i]) : { i: [on, on, on, on], w: [1, 0, 0, 0] })), edge: { mean: mean / c, most }, seams: seam.size };
}

// a strip that goes round the neck and falls on both sides of the chest: at rest it is flat, and it is laid on him bent
function scarf(m, wear, cell) {
  const { k } = m, half = lerp(0.42, 0.78, wear.length ?? 0.5) * k, wdt = 0.17 * k, h = cell * k, rows = Math.round((half * 2) / h), cols = Math.round(wdt / h), rn = m.R.neck + 0.05 * k, y0 = 1.47 * k, depth = wide(m.trunk, 1.3 * k)[1] + 0.055 * k, arc = Math.PI * rn, side = (rows * h - arc) / 2, flat = [], bent = [], tris = [];
  for (let j = 0; j <= rows; j++) for (let i = 0; i <= cols; i++) {
    const s = j * h, u = (i / cols - 0.5) * wdt; flat.push([u, s, 0]);
    if (s < side || s > side + arc) {                          // the two falling ends, down the front of him
      const left = s < side, d = left ? side - s : s - side - arc, sgn = left ? -1 : 1, bow = step(0, 0.14 * k, d); bent.push([sgn * (rn + 0.012 + bow * 0.02) + sgn * u * lerp(0.35, 0.92, bow), y0 - Math.max(0, d - 0.02) + u * lerp(0.6, 0, bow) * -1, lerp(0.03, depth, bow) + Math.abs(u) * lerp(0.1, 0, bow)]);
    } else { const t = (s - side) / arc, a = Math.PI * (1 - t), r = rn + 0.012 - u * 0.35; bent.push([Math.cos(a) * r, y0 + 0.012 - u * 0.6 + Math.sin(Math.PI * t) * 0.012, 0.03 - Math.sin(a) * r]); }
  }
  const id = (i, j) => j * (cols + 1) + i; for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) { const a = id(i, j), b = id(i + 1, j), c = id(i + 1, j + 1), d = id(i, j + 1); if ((i + j) % 2) tris.push([a, b, c], [a, c, d]); else tris.push([a, b, d], [b, c, d]); }
  const hem = []; for (let j = 0; j <= rows; j++) for (let i = 0; i <= cols; i++) if (!i || !j || i === cols || j === rows) hem.push(id(i, j));
  const mid = Math.round((side + arc / 2) / h), pin = [id(Math.round(cols / 2), mid)], g = dress(m, flat, tris, hem, [], null, flat.map((p) => [p[0], p[1]])); g.worn = new Float32Array(bent.flat()); g.pins = pin; g.pinSkin = pin.map(() => ({ i: [1, 1, 1, 1], w: [1, 0, 0, 0] })); return g;
}
export { wide, step, clamp, lerp, V, even, grad, rings, halves, limb, far, smin, smax };
