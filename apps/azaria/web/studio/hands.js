/* hands.js — the hands of «עזריה בגוף»: a palm, four fingers and a thumb, and what they do (the studio, DGO-4756).

   Cut the way the rest of him is (cut.js): one distance field from his measures, a finer net, and bones that follow it. A
   hand is drawn once, for his right side; the left one is its mirror. What a hand does is asked in words a person would use:
   how far each finger is closed, how far apart they are, and where the palm looks. The turn of the wrist comes from that and
   from where the arm already is, so a movement drawn flat, with no hands in it, gives them a place that is a person's.

   Near the plain line of the chat he has no hands (cut.js, fingered), as he was drawn. */
import { clamp, lerp, step, V, net, even, grad, rings, halves, limb, far, smin, smax } from "./cut.js";
import { mul, go } from "./pose.js";

const unit = (v) => { const l = V.len(v) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
// a turn by an angle around a line
const around = (u, a) => { const c = Math.cos(a), s = Math.sin(a), t = 1 - c, [x, y, z] = u; return [t * x * x + c, t * x * y - s * z, t * x * z + s * y, t * x * y + s * z, t * y * y + c, t * y * z - s * x, t * x * z - s * y, t * y * z + s * x, t * z * z + c]; };

// ── the measures: along the hand, to the thumb's side, out of the palm; metres for a man of 1.74 m ──
// [where it begins, which way it goes, its three lengths, its radius at the root and at the tip]
const DIGITS = [
  [[0.026, 0.024, 0.008], [0.66, 0.68, 0.32], [0.044, 0.033, 0.026], 0.0135, 0.0095],
  [[0.091, 0.031, 0], [Math.cos(0.24), Math.sin(0.24), 0.03], [0.042, 0.026, 0.021], 0.0098, 0.0076],
  [[0.096, 0.0105, -0.002], [Math.cos(0.07), Math.sin(0.07), 0.03], [0.046, 0.029, 0.022], 0.0099, 0.0077],
  [[0.092, -0.0105, -0.001], [Math.cos(0.1), -Math.sin(0.1), 0.03], [0.043, 0.027, 0.022], 0.0096, 0.0075],
  [[0.084, -0.03, 0.001], [Math.cos(0.29), -Math.sin(0.29), 0.03], [0.034, 0.02, 0.02], 0.0087, 0.0068],
];
const SPLAY = [0, 0.24, 0.07, -0.1, -0.29];                 // how far apart the fingers were cut, so the net keeps them apart
const CUFF = -0.072;                                         // the hand begins here on the forearm, over the end of his arm

function plan(m) {
  const k = m.k, thick = lerp(1, m.shape.arms, 0.5) * lerp(0.86, 1, m.f), at = (p) => p.map((v) => v * k), P = [0, 0, 0];
  const digits = DIGITS.map(([from, way, long, ra, rb], i) => {
    const d = unit(way), pts = [at(from)]; for (const l of long) pts.push(V.add(pts[pts.length - 1], d, l * k)); const r = (t) => lerp(ra, rb, t) * thick * k;
    // a finger closes towards the palm; the thumb comes out before it and then goes across it
    const line = (to) => cross(d, unit(V.add(to, d, -V.dot(to, d)))), one = line(i ? [0, 0, 1] : [0.3, -0.5, 0.8]), two = i ? one : line([-0.2, -0.95, 0.1]);
    return { pts, d, axis: [one, two, two], bones: long.map((_, j) => limb(pts[j], pts[j + 1], r(j / 3), r((j + 1) / 3))) };
  });
  const roots = digits.slice(1).map((g, i) => limb(at([0.004, [0.012, 0.004, -0.005, -0.012][i], 0]), g.pts[0], 0.0165 * thick * k, 0.0112 * thick * k)), heel = limb(at([0.02, -0.018, 0.004]), at([0.06, -0.027, 0.005]), 0.0135 * thick * k, 0.0115 * thick * k);
  const arm = limb([-m.FA, 0, 0], [0.004 * k, 0, 0], m.R.fa[0] + 0.0007, m.R.fa[1] * 0.93 + 0.0007), K = 0.014 * k;
  const palm = (p) => { let d = far(p, roots[0]); for (let i = 1; i < 4; i++) d = smin(d, far(p, roots[i]), K); return smin(smin(d, far(p, heel), K), smax(far(p, arm), CUFF * k - p[0], 0.004), 0.02 * k); };
  // fingers beside each other stay two; each one alone grows out of the palm
  const f = (p) => { const own = palm(p); let d = smin(own, Math.min(far(p, digits[0].bones[0]), far(p, digits[0].bones[1]), far(p, digits[0].bones[2])), 0.012 * k); for (let i = 1; i < 5; i++) { const b = digits[i].bones; d = Math.min(d, smin(own, Math.min(far(p, b[0]), far(p, b[1]), far(p, b[2])), 0.006 * k)); } return d; };
  return { k, digits, palm, f, arm, P };
}
// from the hand's own measures to where it was cut on him: along the arm, to the front, and the palm to his side
const frame = (a) => { const s = a.d[0] < 0 ? -1 : 1, d = [Math.abs(a.d[0]), a.d[1], 0], n = [a.d[1], -Math.abs(a.d[0]), 0], w = [Math.abs(a.wr[0]), a.wr[1], a.wr[2]]; return { s, d, n, dir: (p) => [s * (d[0] * p[0] + n[0] * p[2]), d[1] * p[0] + n[1] * p[2], p[1]], out: (p) => [s * (w[0] + d[0] * p[0] + n[0] * p[2]), w[1] + d[1] * p[0] + n[1] * p[2], w[2] + p[1]] }; };

// both hands as one net. Its bones: for each hand the forearm, the hand, and three for each of the five
export const COUNT = 34;
export function hands(m, h = 0.0036) {
  const G = plan(m), k = G.k, wide = m.R.fa[0] + 0.008, { pts, quads } = net(G.f, [CUFF * k - 0.006, -Math.max(0.068 * k, wide), -Math.max(0.045 * k, wide)], [0.215 * k, 0.118 * k, 0.068 * k], h * k); even(G.f, pts, rings(quads, pts.length), 2);
  const tri = quads.flatMap((q) => halves(pts, q)), nor = pts.map((p) => unit(grad(G.f, p, 0.0012).slice(0, 3)));
  const skin = pts.map((p) => {
    const all = [[1, 1 / (Math.max(0, G.palm(p)) + 0.0028) ** 4]]; G.digits.forEach((g, i) => g.bones.forEach((b, j) => all.push([2 + i * 3 + j, 1 / (Math.max(0, far(p, b)) + 0.0028) ** 4]))); all.sort((a, b) => b[1] - a[1]);
    const three = all.slice(0, 3), sum = three.reduce((n, x) => n + x[1], 0), up = step(0.012 * k, -0.04 * k, p[0]); return [[0, up], ...three.map(([i, w]) => [i, (w / sum) * (1 - up)])];
  });
  const n = pts.length, out = { positions: new Float32Array(n * 6), normals: new Float32Array(n * 6), triangles: new Uint32Array(tri.length * 6), skinIndex: new Uint16Array(n * 8), skinWeight: new Float32Array(n * 8) };
  [m.L, m.Rr].forEach((a, side) => { const F = frame(a), o = side * n; pts.forEach((p, i) => { out.positions.set(F.out(p), (o + i) * 3); out.normals.set(F.dir(nor[i]), (o + i) * 3); skin[i].forEach(([b, w], j) => { out.skinIndex[(o + i) * 4 + j] = side * 17 + b; out.skinWeight[(o + i) * 4 + j] = w; }); }); tri.forEach((t, i) => out.triangles.set((side ? t : [t[0], t[2], t[1]]).map((v) => v + o), (side * tri.length + i) * 3)); });
  return out;
}

// ── what they do ─────────────────────────────────────────────────────────────
// closed: thumb, then the four, from 0 (straight) to 1 (in the palm). apart: 0 beside each other, 1 spread. palm: where it looks:
// to the front, to him, up, down, or in (to the middle of him); with none said the hand goes as the arm does
const as = (closed, apart = 0.25, palm = "") => ({ closed: Array.isArray(closed) ? closed : [closed, closed, closed, closed, closed], apart, palm });
const LOOSE = as([0.3, 0.2, 0.28, 0.34, 0.4], 0.3);
const THUMB = [-0.25, 0.94, 0.97, 1, 1], HIP = as([0.55, 0.85, 0.9, 0.92, 0.95], 0);
export const SHAPES = { open: as(0.02, 1, "front"), fist: as(1, 0, "in"), thumb: as(THUMB, 0, "in"), point: as([0.85, 0, 0.96, 1, 1], 0.2, "down"), two: as([1, 0, 0, 1, 1], 1, "front") };
export const DOES = {
  clock: as([0.45, 0.6, 0.65, 0.7, 0.72], 0, "down"), look: as([0.25, 0.05, 0.03, 0.05, 0.08], 0, "down"), hello: SHAPES.open, thanks: as([0.15, 0.08, 0.06, 0.08, 0.1], 0.1, "him"), sorry: as(0.1, 0.35, "up"),
  onit: as([0.5, 0.55, 0.6, 0.62, 0.65], 0), think: as([0.25, 0.12, 0.85, 0.92, 0.95], 0.1, "him"), scratch: as([0.35, 0.42, 0.45, 0.48, 0.5], 0.6, "in"), show: as([0.05, 0.05, 0.08, 0.12, 0.16], 0.4, "up"), done: as(1, 0),
  ask: as(0.12, 0.45, "up"), wait: HIP, guard: as(0, 0.3, "front"), tap: HIP, listen: as([0.1, 0.2, 0.22, 0.25, 0.3], 0, "front"),
  meditate: as([0.62, 0.62, 0.14, 0.18, 0.22], 0.4, "up"), yoga: as(0, 0, "in"), stretch: as(0.04, 0.6), jacks: as(0.03, 0.9, "front"), wave: as([0.1, 0.06, 0.08, 0.1, 0.12], 0.2, "down"),
};
// where he holds his hands up to be looked at: straight up, or before him. 1 is up (pose.js, Mover.held)
export const HELD = { open: 1, two: 1, fist: 0, thumb: 0, point: 0 };
const WAY = { front: [0, 0, 1], him: [0, 0, -1], up: [0, 1, 0.25], down: [0, -1, 0.1] };
const CLOSE = [[0.55, 0.95, 1], [1.45, 1.75, 1.15]];        // the three joints of the thumb and of a finger, closed, in radians
const N = 8;                                                 // five fingers, how far apart, the turn of the wrist and its bend

export class Fingers {
  constructor() { this.now = [new Float32Array(N), new Float32Array(N)]; this.stay = ""; this.t = 0; this.first = true; }
  // B: his bones (pose.js), does: the movement that plays
  tick(dt, m, B, does) {
    this.t += dt; const out = [], quick = this.first ? 1 : 1 - Math.exp(-dt * 9); this.first = false;
    [m.L, m.Rr].forEach((a, side) => {
      const F = frame(a), fore = B[side ? 7 : 4], arm = go(fore.R, a.d), palm = go(fore.R, F.dir([0, 0, 1])), thumb = go(fore.R, F.dir([0, 1, 0])), at = V.add(go(fore.R, a.wr), fore.t), chest = B[1], mid = V.add(go(chest.R, m.waist), chest.t);
      // a hand that hangs is loose, whatever the other one does
      const up = this.stay ? 1 : step(m.pelvis[1] - m.waist[1] - 0.02, 0.02, at[1] - mid[1]), S = this.stay ? SHAPES[this.stay] : DOES[does] || LOOSE, go_ = this.now[side], want = new Float32Array(N);
      for (let i = 0; i < 5; i++) want[i] = lerp(LOOSE.closed[i], S.closed[i], up) + Math.sin(this.t * 0.9 + i * 0.7 + side * 2) * 0.018; want[5] = lerp(LOOSE.apart, S.apart, up);
      const way = S.palm === "in" ? go(chest.R, [-F.s, 0, 0]) : WAY[S.palm]; if (way && up > 0.01) { const x = V.dot(way, palm), y = V.dot(way, thumb), flat = Math.hypot(x, y); want[6] = clamp(Math.atan2(y, x), -1.75, 1.75) * up * step(0.1, 0.45, flat); want[7] = clamp(Math.atan2(V.dot(way, arm), Math.max(flat, 0.05)), -0.7, 0.9) * up * 0.6; }
      for (let i = 0; i < N; i++) go_[i] += (want[i] - go_[i]) * quick; out.push(...this.bones(m, a, F, fore, go_));
    });
    return out;
  }
  bones(m, a, F, fore, s) {
    const G = this.of === m ? this.plan : (this.of = m, this.plan = plan(m)), out = [fore];
    // a turn around a line of the hand, at a point of it, after everything before it. In the mirrored hand it turns the other way
    const joint = (from, line, angle, point) => { const w = F.dir(line), R = around(w, angle * F.s), p = F.out(point), R2 = mul(from.R, R); return { R: R2, t: V.add(V.sub(go(from.R, p), go(R2, p)), from.t) }; };
    const wrist = joint(joint(fore, [1, 0, 0], -s[6], [0, 0, 0]), [0, 1, 0], s[7], [0, 0, 0]); out.push(wrist);
    G.digits.forEach((g, i) => { let from = i ? joint(wrist, [0, 0, 1], -SPLAY[i] * lerp(0.92, 0.12, s[5]) * (1 - s[i] * 0.1), g.pts[0]) : wrist; for (let j = 0; j < 3; j++) { from = joint(from, g.axis[j], s[i] * CLOSE[i ? 1 : 0][j], g.pts[j]); out.push(from); } });
    return out;
  }
}
