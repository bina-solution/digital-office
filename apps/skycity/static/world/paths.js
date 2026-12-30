/* paths.js — the way on foot from any place of the island to any other (DGO-4738): round the walls and the desks, up the stairs and down
   the steps of the rest hall. self.js finds the way to a chair near by; this one crosses the whole city, so it looks in small helpings
   and no picture waits for it. The floor's own rule (`stands`) says where a body fits, and nothing here knows a wall by name. */
import { stands } from "./self.js";

const STEP = 0.4, SIDES = [[1, 0], [-1, 0], [0, 1], [0, -1], [1, 1], [1, -1], [-1, 1], [-1, -1]], FINE = 0.16, MOST = 150000;

// straight from a to b with a body's width all along it → the height at its end, or null
export function clear(ground, a, b) {
  const L = Math.hypot(b[0] - a[0], b[1] - a[1]), n = Math.max(1, Math.ceil(L / FINE)); let y = a[2];
  for (let i = 1; i <= n; i++) { y = stands(ground, a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n, y); if (y === null) return null; } return y;
}

/* What a body can stand on, cell by cell, asked of the floor once and kept for every way after it, until a wall moves. `rev`: what else
   changes a floor with no wall moving, the storey the lift is at. A cell is told by the height one comes from, so the floor under the gallery is not the gallery. */
const kept = new WeakMap(); function cells(ground, rev) {
  const v = `${ground.n}|${ground.walls.length}|${rev}`; let m = kept.get(ground); if (!m || m.v !== v) { const of = new Map(); kept.set(ground, m = { v, at: (i, j, y) => { const k = ((i + 1024) * 2048 + j + 1024) * 16384 + Math.round(y * 10) + 12288; let h = of.get(k); if (h === undefined || (h !== null && Math.abs(h - y) > 0.56)) of.set(k, h = stands(ground, i * STEP, j * STEP, y)); return h; } }); } return m.at;
}

/* The nearest spot to (x, z) one can stand on and leave again: a finger on a desk means the place beside it and not the gap by its chair, and a
   finger on a house nobody can enter means the street before it. One leaves a spot when he can go from it 28 metres, or to `me`. In helpings, as the search. */
export function* footing(ground, x, z, y, me, rev = "", far = 14) {
  const at = cells(ground, rev), shut = new Set(), key = (i, j) => (i + 1024) * 2048 + j + 1024;
  for (let r = 0; r <= far; r += r < 4 ? 0.2 : 0.4) for (let i = 0, n = Math.max(1, Math.ceil(r * 14)); i < n; i++) {
    const p = [x + Math.cos(i / n * 6.2832) * r, z + Math.sin(i / n * 6.2832) * r, y], I = Math.round(p[0] / STEP), J = Math.round(p[1] / STEP); if (shut.has(key(I, J))) continue; p[2] = stands(ground, ...p); if (p[2] === null) continue; const h = at(I, J, p[2]); if (h === null) continue;
    const seen = new Set([key(I, J)]), go = [[I, J, h]]; for (let k = 1; go.length; k++) {
      const [a, b, e] = go.pop(); if (Math.hypot(a - I, b - J) * STEP > 28 || (me && Math.abs(e - me[2]) < 0.6 && Math.hypot(a * STEP - me[0], b * STEP - me[1]) < 0.8)) return p; if (k % 60 === 0) yield k; for (const [u, v] of SIDES) { if (u && v) continue; const q = key(a + u, b + v); if (seen.has(q)) continue; const f = at(a + u, b + v, e); if (f !== null) { seen.add(q); go.push([a + u, b + v, f]); } }
    } for (const q of seen) shut.add(q);
  } return null;
}
export const whole = (g) => { for (;;) { const r = g.next(); if (r.done) return r.value; } };      // all its helpings at once

/* The search itself, a helping at a time: `next()` goes on until `done`, whose value is the corners [x, z, y] from the first to the last, or null.
   Cells of 40 cm, those nearest the end first. */
export function* search(ground, from, to, rev = "", helping = 24) {
  const at = cells(ground, rev), key = (i, j, y) => ((i + 1024) * 2048 + j + 1024) * 4096 + Math.round(y / 0.7) + 2048, left = (i, j) => { const a = Math.abs(i * STEP - to[0]), b = Math.abs(j * STEP - to[1]); return (Math.max(a, b) + 0.4143 * Math.min(a, b)) * 1.12; };      // a little more than the truth: it goes straight for the end, and the line is pulled tight anyway
  const G = new Map(), heap = [], push = (n) => { let i = heap.push(n) - 1; while (i) { const p = (i - 1) >> 1; if (heap[p].f <= n.f) break; heap[i] = heap[p]; i = p; } heap[i] = n; };
  const pop = () => { const top = heap[0], n = heap.pop(); if (heap.length) { let i = 0; for (;;) { let c = i * 2 + 1; if (c >= heap.length) break; if (c + 1 < heap.length && heap[c + 1].f < heap[c].f) c++; if (heap[c].f >= n.f) break; heap[i] = heap[c]; i = c; } heap[i] = n; } return top; };
  { const I = Math.round(from[0] / STEP), J = Math.round(from[1] / STEP); for (let r = 0; r < 4 && !heap.length; r++) for (let i = I - r; i <= I + r; i++) for (let j = J - r; j <= J + r; j++) { if (Math.max(Math.abs(i - I), Math.abs(j - J)) !== r) continue; const y = at(i, j, from[2]); if (y === null || (r > 1 && clear(ground, from, [i * STEP, j * STEP]) === null)) continue; const g = Math.hypot(i * STEP - from[0], j * STEP - from[1]), o = { i, j, y, g, f: g + left(i, j), up: null }; G.set(key(i, j, y), o); push(o); } }
  let end = null, n = 0; while (heap.length && n < MOST) {
    const c = pop(); if (c.done) continue; c.done = true; if (++n % helping === 0) yield n;
    if (Math.abs(c.y - to[2]) < 0.6 && left(c.i, c.j) < STEP * 1.8 && clear(ground, [c.i * STEP, c.j * STEP, c.y], to) !== null) { end = c; break; }
    for (const [a, b] of SIDES) {
      const i = c.i + a, j = c.j + b, y = at(i, j, c.y); if (y === null) continue; const g = c.g + (a && b ? 0.5657 : STEP) + Math.abs(y - c.y) * 0.4, k = key(i, j, y), was = G.get(k); if (was && (was.done || was.g <= g)) continue;
      if (a && b && (at(c.i + a, c.j, c.y) === null || at(c.i, c.j + b, c.y) === null)) continue; const o = { i, j, y, g, f: g + left(i, j), up: c }; G.set(k, o); push(o);
    }
  }
  if (!end) return null; const way = [to]; for (let c = end; c; c = c.up) way.unshift([c.i * STEP, c.j * STEP, c.y]); way.unshift(from);
  // pulled tight: from each corner as far as one walks straight, on the same slope: twice as far each time, and then between the last two
  const sees = (i, k) => { const y = clear(ground, way[i], way[k]); return y !== null && Math.abs(y - way[k][2]) < 0.1; }, out = [from];
  for (let i = 0; i < way.length - 1;) { let j = i + 1, step = 2, no = way.length; while (i + step < way.length && sees(i, i + step)) { j = i + step; step *= 2; yield n; } no = Math.min(way.length, i + step + (i + step < way.length ? 0 : 1)); while (no - j > 1) { const m = (no + j) >> 1; if (sees(i, m)) j = m; else no = m; yield n; } out.push(way[j]); i = j; } return out;
}
// the same from place to place, in one line: up a stair one goes by its foot and its head, and the storey below is not searched for it
export function* legs(ground, stops, rev) { const out = [stops[0]]; for (let i = 0; i + 1 < stops.length; i++) { const r = yield* search(ground, stops[i], stops[i + 1], rev); if (!r) return null; out.push(...r.slice(1)); } return out; }
export const find = (ground, from, to, rev) => whole(search(ground, from, to, rev));

/* The corners made into a line one walks: a point every quarter of a metre with its height, and the corners rounded where the floor lets them.
   → {p: [[x, z, y]…], at: [metres so far…], length} */
export function smooth(ground, corners, every = 0.25) {
  const bent = [corners[0]]; for (let i = 1; i < corners.length - 1; i++) {
    const a = corners[i - 1], b = corners[i], c = corners[i + 1], u = Math.hypot(a[0] - b[0], a[1] - b[1]), v = Math.hypot(c[0] - b[0], c[1] - b[1]); let round = null;
    for (let r = Math.min(1.6, u * 0.45, v * 0.45); r > 0.15 && !round; r *= 0.55) { const p = [b[0] + (a[0] - b[0]) / u * r, b[1] + (a[1] - b[1]) / u * r], q = [b[0] + (c[0] - b[0]) / v * r, b[1] + (c[1] - b[1]) / v * r], arc = [0, 0.2, 0.4, 0.6, 0.8, 1].map((t) => [0, 1].map((k) => p[k] * (1 - t) ** 2 + b[k] * 2 * t * (1 - t) + q[k] * t * t)); let y = stands(ground, ...p, b[2]); for (let k = 1; k < arc.length && y !== null; k++) y = clear(ground, [...arc[k - 1], y], arc[k]); if (y !== null) round = arc; }
    if (round) for (const p of round) bent.push(p); else bent.push(b);
  }
  if (corners.length > 1) bent.push(corners[corners.length - 1]); const p = [corners[0].slice()], at = [0]; let y = corners[0][2], L = 0;
  for (let i = 1; i < bent.length; i++) { const [ax, az] = bent[i - 1], [bx, bz] = bent[i], d = Math.hypot(bx - ax, bz - az), n = Math.max(1, Math.ceil(d / every)); if (d < 1e-4) continue; for (let k = 1; k <= n; k++) { const x = ax + (bx - ax) * k / n, z = az + (bz - az) * k / n; y = stands(ground, x, z, y) ?? ground.at(x, z, y) ?? y; L += d / n; p.push([x, z, y]); at.push(L); } }
  return { p, at, length: L };
}
// where on that line he is `s` metres from its start
export function along(line, s) {
  const { p, at } = line; if (s <= 0 || p.length < 2) return p[0]; if (s >= line.length) return p[p.length - 1]; let lo = 0, hi = at.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (at[m] <= s) lo = m; else hi = m; }
  const k = (s - at[lo]) / (at[hi] - at[lo] || 1), a = p[lo], b = p[hi]; return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
}
// …and the metre of it nearest to him, looked for a little behind where he was and some way ahead → [metre, how far he is from it]
export function nearest(line, x, z, y, s, back = 2, ahead = 9) {
  let best = [s, 1e9]; const { p, at } = line; for (let i = 0; i < p.length; i++) { if (at[i] < s - back) continue; if (at[i] > s + ahead) break; const d = Math.hypot(p[i][0] - x, p[i][1] - z) + Math.abs(p[i][2] - y) * 0.7; if (d < best[1]) best = [at[i], d]; } return best;
}
