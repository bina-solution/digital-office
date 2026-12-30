/* pose.js — the movements of «עזריה בגוף» on a body with depth (the studio, DGO-4756).

   The movements are the chat's own (body-moves.js, every version of them), played by the chat's own engine (body.js get/at) on
   his pulse. They were drawn flat; here a hand that passes in front of him goes round his chest and not through it, the knees
   bend forward, and he breathes, leans into the wind and looks at whoever touches him. Everything he does is one row of
   numbers (where the hands, the feet and the trunk want to be), so any two things he does can be mixed. */
import { step, clamp, lerp, V } from "./cut.js";

const RAD = Math.PI / 180, S = 0.29;
const N = { x: 0, y: 1, z: 2, side: 3, lean: 4, twist: 5, nod: 6, tilt: 7, turn: 8, lh: 9, rh: 12, lf: 15, rf: 18, le: 21, re: 24, lt: 27, rt: 28, chest: 29, size: 30 };
export const AT = N;

// ── a matrix here is 9 numbers by rows, and where it stands ──
const mul = (a, b) => [a[0] * b[0] + a[1] * b[3] + a[2] * b[6], a[0] * b[1] + a[1] * b[4] + a[2] * b[7], a[0] * b[2] + a[1] * b[5] + a[2] * b[8], a[3] * b[0] + a[4] * b[3] + a[5] * b[6], a[3] * b[1] + a[4] * b[4] + a[5] * b[7], a[3] * b[2] + a[4] * b[5] + a[5] * b[8], a[6] * b[0] + a[7] * b[3] + a[8] * b[6], a[6] * b[1] + a[7] * b[4] + a[8] * b[7], a[6] * b[2] + a[7] * b[5] + a[8] * b[8]];
const go = (m, v) => [m[0] * v[0] + m[1] * v[1] + m[2] * v[2], m[3] * v[0] + m[4] * v[1] + m[5] * v[2], m[6] * v[0] + m[7] * v[1] + m[8] * v[2]];
const rx = (a) => { const c = Math.cos(a), s = Math.sin(a); return [1, 0, 0, 0, c, -s, 0, s, c]; }, ry = (a) => { const c = Math.cos(a), s = Math.sin(a); return [c, 0, s, 0, 1, 0, -s, 0, c]; }, rz = (a) => { const c = Math.cos(a), s = Math.sin(a); return [c, -s, 0, s, c, 0, 0, 0, 1]; };
const unit = (v) => { const l = V.len(v) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
// the shortest turn from one direction to another
function arc(a, b) { const c = V.dot(a, b), x = a[1] * b[2] - a[2] * b[1], y = a[2] * b[0] - a[0] * b[2], z = a[0] * b[1] - a[1] * b[0]; if (c < -0.9999) return [-1, 0, 0, 0, -1, 0, 0, 0, 1]; const k = 1 / (1 + c); return [c + x * x * k, x * y * k - z, x * z * k + y, x * y * k + z, c + y * y * k, y * z * k - x, x * z * k - y, y * z * k + x, c + z * z * k]; }
export { mul, go };
export function quat(m) { const t = m[0] + m[4] + m[8]; let q; if (t > 0) { const s = Math.sqrt(t + 1) * 2; q = [(m[7] - m[5]) / s, (m[2] - m[6]) / s, (m[3] - m[1]) / s, s / 4]; } else if (m[0] > m[4] && m[0] > m[8]) { const s = Math.sqrt(1 + m[0] - m[4] - m[8]) * 2; q = [s / 4, (m[1] + m[3]) / s, (m[2] + m[6]) / s, (m[7] - m[5]) / s]; } else if (m[4] > m[8]) { const s = Math.sqrt(1 + m[4] - m[0] - m[8]) * 2; q = [(m[1] + m[3]) / s, s / 4, (m[5] + m[7]) / s, (m[2] - m[6]) / s]; } else { const s = Math.sqrt(1 + m[8] - m[0] - m[4]) * 2; q = [(m[2] + m[6]) / s, (m[5] + m[7]) / s, s / 4, (m[3] - m[1]) / s]; } return q; }
// the joint between a and b on the side of the pole; b comes nearer when it is too far
function bend(a, b, l1, l2, pole) { let d = V.sub(b, a), L = V.len(d) || 1e-6; const most = (l1 + l2) * 0.998, least = Math.abs(l1 - l2) + 0.03; const want = clamp(L, least, most); if (want !== L) { b = V.add(a, d, want / L); d = V.sub(b, a); L = want; } const u = d.map((n) => n / L), t = (l1 * l1 - l2 * l2 + L * L) / (2 * L), h = Math.sqrt(Math.max(0, l1 * l1 - t * t)), k = V.dot(pole, u), p = unit(V.add(pole, u, -k)); return [V.add(V.add(a, u, t), p, h), b]; }

// ── what he does → where he wants his hands and his feet ─────────────────────
const zero = (m) => { const o = new Float32Array(N.size); o[N.y] = m.pelvis[1]; return o; };
const put = (o, at, v) => { o[at] = v[0]; o[at + 1] = v[1]; o[at + 2] = v[2]; };
// a pose of the flat figure, seen from the front as it was drawn
export function flat(m, p) {
  const o = zero(m), k = m.k, u = S * k, chest = Math.max(...m.trunk.slice(4, 7).map((r) => r[2])), broad = Math.max(...m.trunk.slice(4, 7).map((r) => r[1])), lean = p.sp * RAD;
  o[N.x] = p.x * u; o[N.y] += p.up * u * (p.up < 0 ? 0.82 : 1); o[N.side] = lean; o[N.tilt] = p.hd * RAD * 0.75; o[N.nod] = Math.max(0, Math.abs(p.hd) - 16) * RAD * 0.35; o[N.lean] = 0.015 + Math.max(0, Math.abs(p.sp) - 10) * RAD * 0.5;
  const top = [o[N.x] + Math.sin(lean) * (m.neck[1] - m.pelvis[1]), o[N.y] + Math.cos(lean) * (m.neck[1] - m.pelvis[1])], up = [Math.sin(lean), Math.cos(lean)];
  for (const [sgn, a, f, hand, pole] of [[-1, p.la, p.lf, N.lh, N.le], [1, p.ra, p.rf, N.rh, N.re]]) {
    const d = m.pelvis[1] + (m.Rr.sh[1] - m.pelvis[1]), sh = [o[N.x] + up[0] * (d - m.pelvis[1]) + sgn * m.Rr.sh[0] * Math.cos(lean), o[N.y] + up[1] * (d - m.pelvis[1]) - sgn * m.Rr.sh[0] * Math.sin(lean), 0];
    const el = [sh[0] + Math.sin(a * RAD) * m.UA, sh[1] - Math.cos(a * RAD) * m.UA], h = [el[0] + Math.sin(f * RAD) * m.FA, el[1] - Math.cos(f * RAD) * m.FA];
    // over the chest, the belly or the face the hand is before them, by as much as they are deep there
    const mid = o[N.x] + up[0] * (h[1] - o[N.y]), off = Math.abs(h[0] - mid), over = h[1] < top[1] ? step(broad + 0.09, broad - 0.03, off) * step(m.pelvis[1] - 0.12, m.pelvis[1], h[1]) * (chest + 0.075) : step(m.R.head + 0.08, m.R.head - 0.02, off) * step(m.head[1] + m.R.head + 0.12, m.head[1] + m.R.head - 0.02, h[1]) * (m.R.head + 0.05);
    // an arm that only hangs keeps off the hip and its cloth
    const hang = step(0.35, 0.05, Math.abs(Math.sin(a * RAD))) * (h[1] < sh[1] - 0.3 ? 1 : 0); put(o, hand, [h[0] + sgn * hang * 0.05, h[1], 0.03 + over + hang * 0.03]); put(o, pole, unit([(el[0] - sh[0]) * 2 + sgn * 0.25, (el[1] - sh[1]) * 1.2, -0.45 - over]));
  }
  for (const [sgn, x, y, foot, t] of [[-1, p.lx, p.ly, N.lf, N.lt], [1, p.rx, p.ry, N.rf, N.rt]]) { put(o, foot, [x * u * 0.95 + sgn * 0.035 * k, m.legR.an[1] + Math.max(0, y) * u, 0.01 * sgn]); o[t] = Math.max(0, y) * 0.9; }
  return o;
}
// walking where he stands (the ground goes under him): t is the way in metres
export function walk(m, t, brisk = 1) {
  const o = zero(m), k = m.k, stride = 0.62 * k * brisk, u = t / stride, leg = (q) => { const f = ((u + q) % 2 + 2) % 2; return f < 1 ? [stride * (0.5 - f), 0, f < 0.2 ? -0.35 * (1 - f / 0.2) : f > 0.7 ? (f - 0.7) * 1.6 : 0] : [stride * ((f - 1) - 0.5), Math.sin((f - 1) * Math.PI) * 0.11 * k, 0.48 * (1 - (f - 1)) - 0.35 * step(0.6, 1, f - 1)]; }, a = leg(0), b = leg(1), sw = Math.cos(u * Math.PI);
  o[N.y] += -0.028 * k + Math.abs(Math.sin(u * Math.PI)) * 0.026 * k; o[N.x] = Math.sin(u * Math.PI) * -0.014; o[N.lean] = 0.045 * brisk; o[N.twist] = sw * 0.1; o[N.side] = Math.sin(u * Math.PI) * 0.018; o[N.nod] = -0.01;
  const floor = m.legR.an[1]; put(o, N.lf, [-0.055 * k, floor + a[1], a[0]]); put(o, N.rf, [0.055 * k, floor + b[1], b[0]]); o[N.lt] = a[2]; o[N.rt] = b[2];
  const y = m.Rr.sh[1] - (m.UA + m.FA) * 0.93, out = m.Rr.sh[0] + 0.075; put(o, N.lh, [-out, y + Math.max(0, -sw) * 0.06, 0.06 - sw * 0.23 * brisk]); put(o, N.rh, [out, y + Math.max(0, sw) * 0.06, 0.06 + sw * 0.23 * brisk]); put(o, N.le, [-0.35, -0.1, -1]); put(o, N.re, [0.35, -0.1, -1]); return o;
}
// how he was cut: arms away from him. A garment is put on him so
export function fitting(m) { const o = zero(m); put(o, N.lh, m.L.wr); put(o, N.rh, m.Rr.wr); put(o, N.le, [-0.7, 0, -0.7]); put(o, N.re, [0.7, 0, -0.7]); put(o, N.lf, m.legL.an); put(o, N.rf, m.legR.an); return o; }
export function toward(from, to, k) { for (let i = 0; i < N.size; i++) from[i] += (to[i] - from[i]) * k; return from; }

// ── where he wants to be → every bone, as the turn and the shift from how he was cut ──
export function bones(m, o) {
  const P = [o[N.x], o[N.y], o[N.z]], out = [], add = (R, from, to) => { const g = go(R, from); out.push({ R, t: V.sub(to, g) }); return R; };
  const low = mul(ry(o[N.turn] + o[N.twist] * -0.6), mul(rz(-o[N.side] * 0.3), rx(o[N.lean] * 0.3))), high = mul(ry(o[N.turn] + o[N.twist]), mul(rz(-o[N.side]), rx(o[N.lean])));
  add(low, m.pelvis, P); const waist = V.add(P, go(low, V.sub(m.waist, m.pelvis))); add(high, m.waist, waist);
  const onChest = (p) => V.add(waist, go(high, V.sub(p, m.waist))), neck = onChest(m.neck), face = mul(high, mul(ry(o[N.chest]), mul(rz(-o[N.tilt]), rx(o[N.nod])))); add(face, m.neck, neck);
  for (const [a, hand, pole] of [[m.L, N.lh, N.le], [m.Rr, N.rh, N.re]]) {
    const sh = onChest(a.sh), spin = ry(o[N.turn]), want = V.add(go(spin, V.sub([o[hand], o[hand + 1], o[hand + 2]], P)), P), [el, wr] = bend(sh, want, m.UA, m.FA, go(spin, [o[pole], o[pole + 1], o[pole + 2]])), d = [a.d[0], a.d[1], a.d[2]];
    const U = add(mul(arc(go(high, d), unit(V.sub(el, sh))), high), a.sh, sh), F = add(mul(arc(go(U, d), unit(V.sub(wr, el))), U), a.el, el); add(F, a.wr, wr);
  }
  for (const [l, foot, toe] of [[m.legL, N.lf, N.lt], [m.legR, N.rf, N.rt]]) {
    const hip = V.add(P, go(low, V.sub(l.hip, m.pelvis))), spin = ry(o[N.turn]), want = V.add(go(spin, V.sub([o[foot], o[foot + 1], o[foot + 2]], [P[0], 0, P[2]])), [P[0], 0, P[2]]), side = l.hip[0] < 0 ? -1 : 1, [kn, an] = bend(hip, want, m.TH, m.SH, go(spin, [side * 0.12, 0.05, 1]));
    const T = add(mul(arc(go(low, unit(V.sub(l.kn, l.hip))), unit(V.sub(kn, hip))), low), l.hip, hip); add(mul(arc(go(T, unit(V.sub(l.an, l.kn))), unit(V.sub(an, kn))), T), l.kn, kn); add(mul(spin, rx(o[toe])), l.an, an);
  }
  return out;                                                // in the order of BONES
}
export const carry = (b, p) => { const g = go(b.R, p); return [g[0] + b.t[0], g[1] + b.t[1], g[2] + b.t[2]]; };

// ── what plays now: a movement on his pulse, his breath, his balance, the wind and whoever touches him ──
export class Mover {
  constructor(m, { use = {}, base = 72, span = 1, on = () => {} } = {}) { this.m = m; this.use = use; this.base = base; this.span = span; this.on = on; this.now = fitting(m); this.turn = 0; this.pace = 0; this.way = 0; this.walks = 0; this.bpm = base; this.phase = 0; this.want = 0.33; this.eyes = [0, 0]; this.look = [0, 0]; this.gust = [0, 0]; this.push = [0, 0]; this.speed = 1; this.t = 0; this.stay = ""; this.cur = null; this.fit = 0.5; this.held = null; this.lift = 0; }
  body(m) { this.m = m; this.fitted(); }
  fitted(s = 0.5) { this.now = fitting(this.m); this.fit = s; }
  go(id, energy = 0.33, v) { this.cur = globalThis.AzariaBody.get(id, v || this.use[id]); this.ms = 0; this.want = energy; this.on(id); }
  hold(id, v) { this.stay = id; this.stayV = v; this.go(id, 0.33, v); }
  hear(r) { this.stay = ""; const weak = r.sure < 0.2; this.go(weak ? "think" : r.move, r.energy); }
  rest() { this.stay = ""; this.cur = null; this.on(""); }
  tick(dt) {
    const B = globalThis.AzariaBody, m = this.m; this.t += dt; const to = B.pulseOf(this.cur ? this.want : 0.2, this.base, this.span); this.bpm += (to - this.bpm) * (1 - Math.exp(-dt / (to > this.bpm ? 1.6 : 6))); this.phase += dt * this.bpm / 60;
    if (this.fit > 0) { this.fit -= dt; return this.now; }     // his clothes are being put on: he stands with his arms out
    let p = { x: 0, up: 0, sp: 0, hd: 0, la: -10, lf: -5, ra: 10, rf: 5, lx: -0.3, ly: 0, rx: 0.3, ry: 0 }, strides = this.pace > 0;
    if (this.cur) {
      this.ms += dt * 1000 * this.speed * (this.cur.own ? 1 : this.cur.beat * this.bpm / 60000);
      if (this.ms >= Math.max(this.cur.ms, 900)) { if (this.stay) this.go(this.stay, null, this.stayV); else if (this.cur.id === "none") this.rest(); else { const next = this.cur.then[this.turn++ % this.cur.then.length]; this.go(next, this.want * 0.9 + 0.033); } }
      if (this.cur) { p = B.at(this.cur, Math.min(this.ms, this.cur.ms)); if (this.cur.id === "pace" || (this.cur.id === "onit" && this.ms > 900)) strides = true; }
    }
    // a movement that is a walk is a walk here, on ground that goes under him
    this.walks += ((strides ? 1 : 0) - this.walks) * (1 - Math.exp(-dt * 5)); const brisk = lerp(0.75, 1.25, clamp(this.pace || 0.45)); this.way += dt * 1.15 * brisk * this.speed * this.walks;
    const o = flat(m, p), s = this.t; if (this.walks > 0.01) toward(o, walk(m, this.way, brisk), this.walks);
    // his hands are asked for: he holds them up, straight or before him, whatever his feet do
    this.lift += ((this.held !== null && !this.cur ? 1 : 0) - this.lift) * (1 - Math.exp(-dt * 6)); if (this.held !== null) this.high = this.held;
    if (this.lift > 0.01) for (const [a, hand, pole] of [[m.L, N.lh, N.le], [m.Rr, N.rh, N.re]]) { const g = a.d[0] < 0 ? -1 : 1, up = this.high, to = [g * lerp(Math.abs(a.sh[0]) + 0.02, Math.abs(a.sh[0]) + 0.13, up), a.sh[1] + lerp(-0.2, 0.02, up) * m.k, lerp(0.3, 0.14, up) * m.k], out = [g * 0.4, -1, lerp(-0.8, -0.3, up)]; for (let c = 0; c < 3; c++) { o[hand + c] = lerp(o[hand + c], to[c], this.lift); o[pole + c] = lerp(o[pole + c], out[c], this.lift); } }
    const air = Math.sin(this.phase / 4 * Math.PI * 2), still = 1 - this.walks;      // one breath in four beats; his weight goes from foot to foot
    o[N.y] += air * 0.004; o[N.lean] += -air * 0.012; o[N.x] += Math.sin(s * 0.55) * 0.012 * still; o[N.side] += Math.sin(s * 0.55 + 0.4) * 0.012 * still; for (const h of [N.lh, N.rh]) o[h + 1] += air * 0.006;
    // the wind leans on him and he leans back; a hand that pulls his cloth turns him to it
    for (let i = 0; i < 2; i++) { this.look[i] += (this.eyes[i] - this.look[i]) * (1 - Math.exp(-dt * 5)); this.push[i] += (this.gust[i] - this.push[i]) * (1 - Math.exp(-dt * 2.5)); }
    o[N.side] += this.push[0] * -0.09; o[N.lean] += this.push[1] * -0.09; o[N.tilt] += this.push[0] * 0.06; o[N.chest] += clamp(this.look[0], -1, 1) * 0.75; o[N.nod] += clamp(-this.look[1], -1, 1) * 0.4; o[N.twist] += clamp(this.look[0], -1, 1) * 0.08;
    toward(this.now, o, 1 - Math.exp(-dt * (this.walks > 0.5 ? 18 : 11))); return this.now;
  }
}
