/* scan.js — a real room, measured by the phone that looks at it (DGO-4580). No three.js and no screen here: numbers in, a room out.

   A person touches the floor once, and then the corners between the walls, at any height: a bed or a table hides the floor's own
   corners in every real room. That is the plan. Then he looks round: every picture of the camera is laid on
   the walls it shows, and what the depth sensor sees standing in the room becomes small cubes in their own colour. Everything is
   kept in the room's own frame: the first corner is 0, x runs along the first wall, z into the room, y up, metres. */

export const CELL = 0.05, TEXEL = 0.02, TALL = 2.6;
const RIGHT = 14 * Math.PI / 180;

export const area = (ring) => ring.reduce((s, [x, z], i) => { const [u, v] = ring[(i + 1) % ring.length]; return s + x * v - u * z; }, 0) / 2;
export function inside(ring, x, z, off = 0) {                  // off: how far from every wall it must be too
  let r = false, near = 1e9; for (let i = 0; i < ring.length; i++) { const [ax, az] = ring[i], [bx, bz] = ring[(i + 1) % ring.length]; if ((az > z) !== (bz > z) && x < (bx - ax) * (z - az) / (bz - az) + ax) r = !r; if (off) { const ex = bx - ax, ez = bz - az, t = Math.max(0, Math.min(1, ((x - ax) * ex + (z - az) * ez) / (ex * ex + ez * ez))); near = Math.min(near, Math.hypot(x - ax - ex * t, z - az - ez * t)); } }
  return r && near >= off;
}
export function square(ring) {                                 // a hand misses a corner by some centimetres: walls that nearly stand at right angles do
  let L = 0, a = 0; ring.forEach(([x, z], i) => { const [u, v] = ring[(i + 1) % ring.length], d = Math.hypot(u - x, v - z); if (d > L) { L = d; a = Math.atan2(v - z, u - x); } });
  const c = Math.cos(a), s = Math.sin(a), P = ring.map(([x, z]) => [x * c + z * s, -x * s + z * c]), n = P.length, tie = [0, 1].map(() => P.map((_, i) => i)), top = (t, i) => { while (t[i] !== i) i = t[i]; return i; };
  P.forEach((p, i) => { const j = (i + 1) % n, q = P[j], w = Math.atan2(q[1] - p[1], q[0] - p[0]), off = Math.abs(Math.sin(w)), up = Math.abs(Math.cos(w)); if (off < Math.sin(RIGHT)) tie[1][top(tie[1], i)] = top(tie[1], j); else if (up < Math.sin(RIGHT)) tie[0][top(tie[0], i)] = top(tie[0], j); });
  const Q = P.map((p, i) => [0, 1].map((k) => { const g = P.filter((_, j) => top(tie[k], j) === top(tie[k], i)); return g.reduce((m, q) => m + q[k], 0) / g.length; }));
  return Q.map(([u, v]) => [u * c - v * s, u * s + v * c]);
}

// ── two points of the floor and the two they were: how the kept room lies in today's (yaw, and where its 0 is) ──
export const to = (f, x, y, z) => [f.x + x * f.c - z * f.s, f.y + y, f.z + x * f.s + z * f.c];            // the room's → the world's
export const from = (f, x, y, z) => { const u = x - f.x, v = z - f.z; return [u * f.c + v * f.s, y - f.y, -u * f.s + v * f.c]; };
export function lay(a, b, A, B, low) {                         // a, b: touched now [x, y, z], at any height; A, B: the same two in the room [x, z]
  const t = Math.atan2(b[2] - a[2], b[0] - a[0]) - Math.atan2(B[1] - A[1], B[0] - A[0]), c = Math.cos(t), s = Math.sin(t), mx = (A[0] + B[0]) / 2, mz = (A[1] + B[1]) / 2;
  return { c, s, x: (a[0] + b[0]) / 2 - (mx * c - mz * s), y: low, z: (a[2] + b[2]) / 2 - (mx * s + mz * c) };
}
export function again(room, low, a, b, eye) {                       // the two corners of the wall the DGO stands by, in any order: he stands inside, and that says which is which
  const i = room.by, A = room.ring[i], B = room.ring[(i + 1) % room.ring.length], long = Math.hypot(B[0] - A[0], B[1] - A[1]), now = Math.hypot(b[0] - a[0], b[2] - a[2]);
  if (Math.abs(now - long) > Math.max(0.2, long * 0.12)) return null;
  const f = lay(a, b, A, B, low), g = lay(b, a, A, B, low), at = (k) => { const [x, , z] = from(k, ...eye); return [inside(room.ring, x, z), ((B[0] - A[0]) * (z - A[1]) - (B[1] - A[1]) * (x - A[0])) * Math.sign(area(room.ring)) > 0]; }, [p, side] = at(f), [q] = at(g);
  return p !== q ? (p ? f : g) : side ? f : g;               // in a room with a notch he may stand on the far side of that wall's line, and still inside
}

// ── the corners → a room, and its walls, floor and ceiling as empty pictures ──
export function plan(corners, low) {                           // corners: touched points, [x, y, z], one after the other along the walls; low: how high the floor is
  let ring = square(corners.map((p) => [p[0], p[2]])); if (area(ring) < 0) ring = [ring[0], ...ring.slice(1).reverse()];
  const y = low, [A, B] = ring, t = Math.atan2(B[1] - A[1], B[0] - A[0]), f = { c: Math.cos(t), s: Math.sin(t), x: A[0], y, z: A[1] };
  return { frame: f, ring: ring.map(([x, z]) => { const p = from(f, x, y, z); return [p[0], p[2]]; }) };
}
export function sound(ring) {                                  // a room: a square metre at least, and no wall crosses another
  if (Math.abs(area(ring)) < 1) return false; const n = ring.length, o = (a, b, c) => Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]));
  for (let i = 0; i < n; i++) for (let j = i + 2; j < n; j++) { if (!i && j === n - 1) continue; const a = ring[i], b = ring[i + 1], c = ring[j], d = ring[(j + 1) % n]; if (o(a, b, c) !== o(a, b, d) && o(c, d, a) !== o(c, d, b)) return false; } return true;
}
export function shell(ring, tall) {
  const xs = ring.map((p) => p[0]), zs = ring.map((p) => p[1]), x0 = Math.min(...xs), z0 = Math.min(...zs), W = Math.max(...xs) - x0, D = Math.max(...zs) - z0, face = (o, w, h) => ({ ...o, wide: w, high: h, w: Math.max(2, Math.round(w / TEXEL)), h: Math.max(2, Math.round(h / TEXEL)) });
  const list = [face({ kind: "floor", x: x0, z: z0 }, W, D), face({ kind: "ceiling", x: x0, z: z0 }, W, D), ...ring.map(([ax, az], i) => { const [bx, bz] = ring[(i + 1) % ring.length], L = Math.hypot(bx - ax, bz - az); return face({ kind: "wall", i, x: ax, z: az, u: (bx - ax) / L, v: (bz - az) / L }, L, tall); })];
  for (const f of list) f.sum = new Float32Array(f.w * f.h * 4); return list;
}

export class Scan {
  constructor(ring, tall = TALL) { this.ring = ring; this.cells = new Map(); this.tops = new Uint32Array(64); this.looks = 0; this.raise(tall); }
  raise(tall) {                                               // the ceiling was found: what is painted already stays where it is
    const was = this.faces; this.tall = tall; this.faces = shell(this.ring, tall); if (was) this.faces.forEach((f, i) => { const o = was[i]; if (f.kind === "ceiling") return; for (let r = 0; r < f.h; r++) { const q = Math.floor((r + 0.5) / f.h * f.high / o.high * o.h); if (q < o.h) f.sum.set(o.sum.subarray(q * o.w * 4, (q + 1) * o.w * 4), r * f.w * 4); } });
  }
  // where a ray from inside the room leaves it: the face, the distance along the ray, and the spot on the face
  hit(o, d) {
    let t = 1e9, at = null; const F = this.faces;
    if (d[1] < -1e-6) { t = -o[1] / d[1]; at = F[0]; } else if (d[1] > 1e-6) { t = (this.tall - o[1]) / d[1]; at = F[1]; }
    for (let i = 2; i < F.length; i++) { const f = F[i], den = d[0] * f.v - d[2] * f.u; if (Math.abs(den) < 1e-7) continue; const x = f.x - o[0], z = f.z - o[2], k = (x * f.v - z * f.u) / den; if (k <= 0.05 || k >= t) continue; const s = (o[0] + d[0] * k - f.x) * f.u + (o[2] + d[2] * k - f.z) * f.v; if (s >= -0.01 && s <= f.wide + 0.01) { t = k; at = f; } }
    if (!at || t > 60) return null; const x = o[0] + d[0] * t, y = o[1] + d[1] * t, z = o[2] + d[2] * t; return at.kind === "wall" ? { f: at, t, s: (x - at.x) * at.u + (z - at.z) * at.v, r: y } : { f: at, t, s: x - at.x, r: z - at.z };
  }
  /* one look. pose: the camera's 16 numbers in the room's frame (columns, as WebXR gives them); proj: its projection matrix;
     depth(u, v) → metres straight ahead, or 0 where it does not know (u, v from the picture's upper left corner); null: no sensor
     color: { w, h, data } RGBA, its first row the lowest one; null: no camera */
  look(pose, proj, depth, color, size = depth ? [160, 90] : [0, 0]) {
    this.looks++; const m = pose, o = [m[12], m[13], m[14]], ray = (u, v) => { const x = (2 * u - 1 + proj[8]) / proj[0], y = (1 - 2 * v + proj[9]) / proj[5]; return [m[0] * x + m[4] * y - m[8], m[1] * x + m[5] * y - m[9], m[2] * x + m[6] * y - m[10]]; };
    if (!inside(this.ring, o[0], o[2])) return 0; let laid = 0; const pick = (u, v) => { const i = Math.min(color.w - 1, Math.floor(u * color.w)), j = Math.min(color.h - 1, Math.floor((1 - v) * color.h)); return (j * color.w + i) * 4; };
    if (color) for (let j = 0; j < color.h; j++) for (let i = 0; i < color.w; i++) {                     // the picture, laid on the walls it shows
      const u = (i + 0.5) / color.w, v = 1 - (j + 0.5) / color.h, d = ray(u, v), h = this.hit(o, d); if (!h) continue; const far = depth ? depth(u, v) : 0; if (depth && (!far || Math.abs(far - h.t) > 0.07 + 0.04 * h.t)) continue;
      const f = h.f, q = Math.min(f.w - 1, Math.max(0, Math.floor(h.s / f.wide * f.w))), r = Math.min(f.h - 1, Math.max(0, Math.floor(h.r / f.high * f.h))), k = (r * f.w + q) * 4, c = (j * color.w + i) * 4, edge = 1 - 0.7 * Math.max(Math.abs(u - 0.5), Math.abs(v - 0.5)) * 2, w = edge / (0.3 + h.t * h.t); f.sum[k] += color.data[c] * w; f.sum[k + 1] += color.data[c + 1] * w; f.sum[k + 2] += color.data[c + 2] * w; f.sum[k + 3] += w; laid++;
    }
    if (depth) for (let j = 0; j < size[1]; j++) for (let i = 0; i < size[0]; i++) {                      // what stands in the room
      const u = (i + 0.5) / size[0], v = (j + 0.5) / size[1], far = depth(u, v); if (!far || far > 6) continue; const d = ray(u, v), x = o[0] + d[0] * far, y = o[1] + d[1] * far, z = o[2] + d[2] * far; if (y > 1.9 && y < 4.4 && d[1] > 0.35) this.tops[Math.floor((y - 1.9) / 0.04)]++;
      if (y < 0.05 || y > this.tall - 0.07 || !inside(this.ring, x, z, 0.07)) continue; const key = (Math.floor(x / CELL) + 512) * 1048576 + (Math.floor(y / CELL) + 8) * 1024 + Math.floor(z / CELL) + 512; let c = this.cells.get(key); if (!c) this.cells.set(key, c = [0, 0, 0, 0, 0, 0]);
      if (c[5] !== this.looks) { c[5] = this.looks; c[4]++; } if (color) { const p = pick(u, v); c[0] += color.data[p]; c[1] += color.data[p + 1]; c[2] += color.data[p + 2]; c[3]++; }
    }
    return laid;
  }
  ceiling() {                                                 // where most of what is high up was seen, when enough of it was
    let b = 0, all = 0; for (let i = 0; i < this.tops.length; i++) { all += this.tops[i]; if (this.tops[i] > this.tops[b]) b = i; } if (all < 400) return 0; let s = 0, n = 0; for (let i = Math.max(0, b - 2); i <= Math.min(63, b + 2); i++) { s += this.tops[i] * (1.9 + (i + 0.5) * 0.04); n += this.tops[i]; } return n > all * 0.3 ? s / n : 0;
  }
  seen() {                                                    // how much of the walls and the floor was looked at, 0…1
    let n = 0, all = 0; for (const f of this.faces) { if (f.kind === "ceiling") continue; const step = 7; for (let k = 3; k < f.sum.length; k += 4 * step) { all++; if (f.sum[k]) n++; } } return all ? n / all : 0;
  }
  done() {                                                    // → what is kept: pictures with no holes, and the cubes that were seen more than by chance
    const faces = this.faces.map((f) => ({ kind: f.kind, i: f.i, w: f.w, h: f.h, rgb: whole(f) })), xyz = [], rgb = [], C = this.cells, least = Math.min(3, Math.max(1, Math.floor(this.looks / 12)));
    for (const [key, c] of C) { if (c[4] < least) continue; const x = Math.floor(key / 1048576), y = Math.floor(key / 1024) % 1024, z = key % 1024; let near = 0; for (const d of [1048576, -1048576, 1024, -1024, 1, -1, 1048577, 1048575, -1048577, -1048575]) { const n = C.get(key + d); if (n && n[4] >= least) near++; } if (near < 2) continue; xyz.push(x - 512, y - 8, z - 512); const n = c[3] || 1; for (let k = 0; k < 3; k++) rgb.push(c[3] ? Math.round(c[k] / n) : 190); }
    return { v: 1, ring: this.ring, tall: this.tall, faces, cells: { xyz: Int16Array.from(xyz), rgb: Uint8Array.from(rgb) } };
  }
}
// a picture with holes → a picture without: each hole takes the colour round it, found on ever smaller copies
function whole(f) {
  const up = [{ w: f.w, h: f.h, a: f.sum }]; while (up.at(-1).w > 1 || up.at(-1).h > 1) { const p = up.at(-1), w = Math.max(1, p.w + 1 >> 1), h = Math.max(1, p.h + 1 >> 1), a = new Float32Array(w * h * 4); for (let j = 0; j < p.h; j++) for (let i = 0; i < p.w; i++) { const k = (j * p.w + i) * 4, n = p.a[k + 3]; if (!n) continue; const q = ((j >> 1) * w + (i >> 1)) * 4; a[q] += p.a[k] / n; a[q + 1] += p.a[k + 1] / n; a[q + 2] += p.a[k + 2] / n; a[q + 3] += 1; } up.push({ w, h, a }); }
  const out = new Uint8Array(f.w * f.h * 3), none = !up.at(-1).a[3]; for (let j = 0; j < f.h; j++) for (let i = 0; i < f.w; i++) { const o = (j * f.w + i) * 3; if (none) { out[o] = out[o + 1] = out[o + 2] = f.kind === "floor" ? 176 : 224; continue; } let L = 0, x = i, y = j; for (;;) { const p = up[L], k = (Math.min(p.h - 1, y) * p.w + Math.min(p.w - 1, x)) * 4; if (p.a[k + 3]) { for (let c = 0; c < 3; c++) out[o + c] = Math.max(0, Math.min(255, Math.round(p.a[k + c] / p.a[k + 3]))); break; } L++; x >>= 1; y >>= 1; } } return out;
}
export const nearest = (ring, x, z) => { let b = 0, by = 1e9; ring.forEach(([ax, az], i) => { const [bx, bz] = ring[(i + 1) % ring.length], ex = bx - ax, ez = bz - az, L = ex * ex + ez * ez, t = Math.max(0, Math.min(1, ((x - ax) * ex + (z - az) * ez) / L)), d = Math.hypot(x - ax - ex * t, z - az - ez * t) - (L > 1 ? 0 : -1); if (d < by) { by = d; b = i; } }); return b; };
