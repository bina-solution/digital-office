/* hall.js — 1 Cloud Boulevard: the first building of Sky City, and the one every new office starts with.

   It follows a real place: the Town Center of Watermark (Dallas), where the coffee bar the owner sent stands (msg 9041).
   The outline, the curved wall, the gallery, the bar and the round hall behind the wall are measured off the architect's
   published plan (OMNIPLAN, phase 3), 0.125 m a pixel, so ± half a metre; heights are read off photographs. Nothing of
   theirs is copied: no photograph, no logo, no name on a wall. x is east, z is south, y is up; metres. */
import * as THREE from "three";
import { Heap, Ground, sign, canvas, css, col, chance } from "./kit.js";

export const A = [-64.4, -16.9], RW = 38.1, RG = 45, LOFT = 4.5, TOP = 11.6;                 // the round hall's middle; its wall; the gallery's edge
const a0 = -0.071, a1 = 0.70, DOORS = [0.13, 0.47], HALF = 0.036;                            // the arc that is the great hall's west wall, and its two doors
const at = (r, a) => [A[0] + r * Math.cos(a), A[1] + r * Math.sin(a)];
const arc = (r, from, to, n = 24) => [...Array(n + 1)].map((_, i) => at(r, from + (to - from) * i / n));
const NORTH = -19.6, SW = [-30, 22.1], SE = [18.75, 24.1], NE = [25.4, -6.25], FAR = 61, EDGE = -13.5, G0 = 0.0756;
const K = [-0.4, -4], KL = 1.3;                                                               // the bar: its middle, half its straight part
const STAIR = { x: 10, w: 3.6, from: -3.1, to: EDGE };
export const doorAt = (door, out) => at(RW + out, DOORS[door]);                                    // a spot in front of a door, or behind it
export const LOOKOUT = { x: -28, from: 70.4, to: 95.5, w: 9 };                                  // a deck that runs out over the edge of the island
export const PLACES = {                                                                       // where a tap takes you: the spot, and what you look at
  reception: { at: [-3.2, 0, 8.2], look: [-0.4, 1.5, 1.6] }, work: { at: [2, 0, 22], look: [3, 1, 10] }, group: { at: [-15.2, 0, 15.2], look: [-21, 1.1, 13] },
  rest: { at: [...at(37.1, 0.13), 0].map((v, i, p) => [p[0], 0, p[1]][i]), look: [A[0], -3, A[1] - 4] }, stage: { at: [A[0] + 11, -3.3, A[1] + 2], look: [A[0] + 40, 1.5, A[1] + 4] },
  gallery: { at: [at(43.4, 0.4)[0], LOFT, at(43.4, 0.4)[1]], look: [8, 0.8, 9] }, terrace: { at: [22.3, 0, 16.4], look: [30, 0.95, 18.6] }, street: { at: [-14, 0, 45], look: [-9, 5, 18] }, edge: { at: [LOOKOUT.x, 0, LOOKOUT.to - 1.5], look: [LOOKOUT.x - 260, -330, 560] }
};
export const BOWL = [...arc(RW - 0.15, -1.12, 1.12, 40), [A[0] - 14, A[1] + 26], [A[0] - 14, A[1] - 26]];      // the round hall goes down into the ground: the lawn is open there
export const DESKS = [];                                                                      // a sitter's place: x, z, the way he faces
for (const z of [18, 13.4, 8.8]) for (const x of [-6.6, -1.6, 3.4, 8.4, 13.4]) DESKS.push({ x, z, y: 0 });
for (const z of [-10.2, -14.6]) for (let x = 30; x < 58; x += 4.6) DESKS.push({ x, z, y: 0 });
// the apps' hall (DGO-4690), behind the wing: how deep it goes, the three openings it is entered by and their height, and its door out
export const APPS = { x0: NE[0], x1: FAR, z0: NORTH, z1: -44, top: 7.5, ways: [[31, 39.2], [40.4, 48.6], [49.8, 58]], over: 5.2, door: [0.465, 0.535] };
export const GROUP = { x: -21, z: 13, r: 1.75, seats: 7 };

export function stairY(z) {
  const run = 4.42, t = STAIR.from - z; if (t <= 0) return 0;
  if (t < run) return t / run * 2.25; if (t < 5.98) return 2.25; return Math.min(LOFT, 2.25 + (t - 5.98) / run * 2.25);
}
function inside(poly) { return (x, z) => { let c = false; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) { const [xi, zi] = poly[i], [xj, zj] = poly[j]; if ((zi > z) !== (zj > z) && x < (xj - xi) * (z - zi) / (zj - zi) + xi) c = !c; } return c; }; }
function across(poly, x) { const zs = []; for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) { const a = poly[j], b = poly[i]; if ((a[0] > x) !== (b[0] > x)) zs.push(a[1] + (b[1] - a[1]) * (x - a[0]) / (b[0] - a[0])); } return [Math.min(...zs), Math.max(...zs)]; }

export function hall(mats, ground) {
  const h = new Heap(mats), roof = new Heap(mats), root = new THREE.Group(), live = {}, r = chance(77);
  const OUT = [...arc(RW, a0, a1), SW, SE, NE], BIG = [...arc(RW, a0, a1), SW, SE, NE, [NE[0], NORTH]], ANNEX = [NE, [FAR, NE[1]], [FAR, NORTH], [NE[0], NORTH]], BACK = [[NE[0], NORTH], [FAR, NORTH], [FAR, APPS.z1], [NE[0], APPS.z1]];

  // ── the floor ─────────────────────────────────────────────────────────────
  h.flat("floor", BIG, 0); h.flat("floor", ANNEX, 0); h.flat("floor", BACK, 0);
  h.flat("flags", [[-34.4, 9.6], [-29.9, 21.9], [-21.4, 22.3], [-13.6, 16.5], [-14.6, 8.6], [-22.5, 6.2], [-31.5, 8]], 0.012);
  const floorIn = inside([...BIG]), annexIn = inside(ANNEX), backIn = inside(BACK);
  ground.floor((x, z) => (floorIn(x, z) || annexIn(x, z) || backIn(x, z) ? 0 : null));

  // ── the curved wall, with its doors, and the gallery that runs along it ───
  const span = (from, to, y0, y1, mat = "slats") => h.sheet(mat, arc(RW, to, from, Math.max(2, Math.round((to - from) * 34))), y0, y1);
  let from = a0; for (const d of [...DOORS, null]) { const to = d === null ? a1 : d - HALF; span(from, to, 0, LOFT); if (d !== null) { span(d - HALF, d + HALF, 2.75, LOFT); from = d + HALF; } }
  span(a0, a1, LOFT, 8.7);
  for (const d of DOORS) for (const s of [-1, 1]) {                                            // open door leaves and their frame, up and down
    const p = at(RW + 0.02, d + s * HALF), q = at(RW + 1.05, d + s * (HALF + 0.003)); h.tube("birch", [p[0], 0, p[1]], [p[0], 2.75, p[1]], 0.07, 4);
    h.beam("birch", [p[0], 1.3, p[1]], [q[0], 1.3, q[1]], 0.06, 2.6); ground.wall(p, q, 0, 2.6, 0.04);
  }
  for (const d of [0.02, 0.3, 0.6]) { const p = at(RW + 0.03, d); h.box("black", p[0], LOFT, p[1], 0.05, 2.3, 1.7, -d); }
  ground.line(arc(RW, a0, DOORS[0] - HALF, 6)); ground.line(arc(RW, DOORS[0] + HALF, DOORS[1] - HALF, 12)); ground.line(arc(RW, DOORS[1] + HALF, a1, 8)); for (const d of DOORS) ground.line(arc(RW, d - HALF, d + HALF, 2), 2.8, 14);
  h.sheet("panel", arc(RG, a1, G0, 24), 8.7, TOP); h.sheet("steel", arc(RG, a1, G0, 24), 8.3, 8.75); h.sheet("steel", arc(RG - 0.02, G0, a1, 24), 8.3, 8.75);
  const wall2 = at(RW, a1); h.sheet("concrete", [SW, wall2], 0, TOP); ground.wall(wall2, SW);
  h.sheet("slats", [[-26.4, NORTH], [NE[0], NORTH]], 0, 8.7); h.sheet("panel", [[-26.4, EDGE], [NE[0], EDGE]], 8.7, TOP); h.beam("steel", [-19.6, 8.5, EDGE], [NE[0], 8.5, EDGE], 0.3, 0.5); ground.wall([-27, NORTH], [APPS.ways[0][0], NORTH]);
  for (const x of [-14, -3, 17]) { h.box("birch", x, 0, NORTH + 0.05, 2.5, 2.6, 0.08); h.box("black", x, 0, NORTH + 0.1, 2.1, 2.4, 0.06); }

  const LOFTS = [...arc(RW, a1, a0, 24), [NE[0], NORTH], [NE[0], EDGE], ...arc(RG, G0, a1, 24)], loftIn = inside(LOFTS);
  h.flat("tread", LOFTS, LOFT); h.flat("soffit", LOFTS, LOFT - 0.42, false);
  ground.floor((x, z) => (loftIn(x, z) ? LOFT : null));
  const lip = [...arc(RG, a1, G0, 30), [STAIR.x - STAIR.w / 2, EDGE]], lip2 = [[STAIR.x + STAIR.w / 2, EDGE], [NE[0], EDGE]];
  h.sheet("steel", [...arc(RG, a1, G0, 30), [NE[0], EDGE]], LOFT - 0.55, LOFT + 0.05);
  const rail = (line, y = () => 0) => {                                                        // posts, seven cables, a wooden cap
    for (let i = 0; i + 1 < line.length; i++) {
      const [p, q] = [line[i], line[i + 1]], L = Math.hypot(q[0] - p[0], q[1] - p[1]), n = Math.max(1, Math.round(L / 1.45));
      for (let j = 0; j < n; j++) {
        const u = [p[0] + (q[0] - p[0]) * j / n, p[1] + (q[1] - p[1]) * j / n], v = [p[0] + (q[0] - p[0]) * (j + 1) / n, p[1] + (q[1] - p[1]) * (j + 1) / n], yu = y(u[1]), yv = y(v[1]);
        h.box("steel", u[0], yu, u[1], 0.045, 1.05, 0.045); for (let c = 1; c < 8; c++) h.beam("duct", [u[0], yu + c * 0.125, u[1]], [v[0], yv + c * 0.125, v[1]], 0.01, 0.01);
        h.beam("birch", [u[0], yu + 1.08, u[1]], [v[0], yv + 1.08, v[1]], 0.075, 0.055);
      }
    }
  };
  rail(lip, () => LOFT); rail(lip2, () => LOFT); ground.line(lip, LOFT - 0.2, LOFT + 1.2, 0.05); ground.line(lip2, LOFT - 0.2, LOFT + 1.2, 0.05);
  const post = (x, z, top = 8.4, sleeve = true) => { h.tube("concrete", [x, 0, z], [x, top, z], 0.42, 18); if (sleeve) { h.tube("steel", [x, LOFT - 0.6, z], [x, LOFT + 0.12, z], 0.455, 18); h.tube("steel", [x, top - 0.7, z], [x, top + 0.2, z], 0.455, 18); } ground.block(x, z, 0.62, 0.62, -1, 12); };
  for (const a of [0.0756, 0.283, 0.49, 0.695]) post(...at(RG, a)); for (const x of [-9.5, 0, 15, 24.6]) post(x, EDGE); for (let x = 30.4; x < FAR; x += 9.4) post(x, NE[1] - 1, 7.4, false);

  // ── the stair to the gallery: stone treads on steel, nothing under them ───
  for (let i = 0; i < 26; i++) { const z = STAIR.from - 0.17 - i * 0.34 - (i > 12 ? 1.56 : 0); h.box("tread", STAIR.x, (i + 1) * LOFT / 26 - 0.07, z, STAIR.w, 0.07, 0.36); }
  h.box("tread", STAIR.x, 2.18, STAIR.from - 5.2, STAIR.w, 0.07, 1.62);
  for (const s of [-1, 1]) {
    const x = STAIR.x + s * (STAIR.w / 2 + 0.05), z = STAIR.from; h.beam("steel", [x, -0.05, z + 0.1], [x, 2.15, z - 4.42], 0.08, 0.34); h.beam("steel", [x, 2.15, z - 4.4], [x, 2.15, z - 6], 0.08, 0.34); h.beam("steel", [x, 2.15, z - 5.98], [x, 4.38, EDGE], 0.08, 0.34);
    rail([[x, z], [x, z - 4.42], [x, z - 5.98], [x, EDGE]], stairY); ground.wall([x, z], [x, EDGE], -1, 6, 0.05);
  }
  ground.floor((x, z) => (Math.abs(x - STAIR.x) <= STAIR.w / 2 && z <= STAIR.from && z >= STAIR.to ? stairY(z) : null));

  // ── glass: a tight grid of thin dark bars ─────────────────────────────────
  const glass = (p, q, y1, { gap = null, rows = [0.06, 2.9, 5.8, 8.7], every = 1.5, y0 = 0 } = {}) => {
    const L = Math.hypot(q[0] - p[0], q[1] - p[1]), n = Math.round(L / every), on = (t) => [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t], turn = -Math.atan2(q[1] - p[1], q[0] - p[0]);
    for (let i = 0; i <= n; i++) { const [x, z] = on(i / n), door = gap && i / n > gap[0] + 0.001 && i / n < gap[1] - 0.001; h.box("steel", x, door ? 2.9 : y0, z, 0.06, y1 - (door ? 2.9 : y0), 0.15, turn); }
    for (const y of [...rows, y1 - 0.12]) for (const [s, e] of gap && y < 2.8 ? [[0, gap[0]], [gap[1], 1]] : [[0, 1]]) h.beam("steel", [on(s)[0], y0 + y, on(s)[1]], [on(e)[0], y0 + y, on(e)[1]], 0.11, 0.07);
    for (const [s, e, lo] of gap ? [[0, gap[0], y0], [gap[0], gap[1], 2.9], [gap[1], 1, y0]] : [[0, 1, y0]]) h.sheet("glass", [on(s), on(e)], lo, y1);
    if (gap) { ground.wall(p, on(gap[0]), -1, 12); ground.wall(on(gap[1]), q, -1, 12); } else ground.wall(p, q, y0 - 1, 12);
  };
  glass(SW, SE, TOP, { gap: [0.27, 0.36] }); glass(SE, NE, TOP, { gap: [0.4, 0.5], rows: [0.06, 2.9, 5.8, 8.7] }); glass(NE, [FAR, NE[1]], 7.5, { rows: [0.06, 2.9, 5.2] }); glass([FAR, NE[1]], [FAR, NORTH], 7.5, { rows: [0.06, 2.9, 5.2] });
  h.sheet("panel", [[NE[0], NORTH], NE], 7.5, TOP); h.beam("steel", [NE[0], 7.4, NORTH], [NE[0], 7.4, NE[1]], 0.3, 0.5);

  // ── the apps' hall: the wing's back wall is three wide openings, and behind it a room of glass with a door at its end ──
  { const { z1, top, ways, over, door } = APPS, last = ways[ways.length - 1][1], back = NORTH - 0.3, mid = (NE[0] + FAR) / 2;
    for (const [a, b, y0, y1] of [[NE[0], ways[0][0], 0, over], [last, FAR, 0, over], [NE[0], FAR, over, top]]) { h.sheet("slats", [[a, NORTH], [b, NORTH]], y0, y1); h.sheet("slats", [[b, back], [a, back]], y0, y1); }
    h.box("steel", mid, over - 0.14, NORTH - 0.15, FAR - NE[0], 0.14, 0.36); for (const x of [ways[0][0], last]) h.box("steel", x, 0, NORTH - 0.15, 0.12, over, 0.36); ground.wall([last, NORTH], [FAR, NORTH]);
    for (let i = 0; i + 1 < ways.length; i++) { const a = ways[i][1], b = ways[i + 1][0]; h.box("concrete", (a + b) / 2, 0, NORTH - 0.15, b - a, over - 0.14, 0.34); ground.block((a + b) / 2, NORTH - 0.15, b - a, 0.34, -1, 12); }
    const rows = [0.06, 2.9, 5.2]; glass([NE[0], z1], [NE[0], back], top, { rows }); glass([FAR, back], [FAR, z1], top, { rows }); glass([FAR, z1], [NE[0], z1], top, { rows, gap: door });
    for (const x of [NE[0] + 0.75, FAR - 0.75]) for (const z of [-27.8, -36]) post(x, z, top, false); for (const x of [34.3, 52.1]) post(x, z1 + 0.75, top, false); }
  for (const [x, z] of [[-19.4, 22.2], [-10.6, 22.6]]) { h.box("concrete", x, 0, z, 1.5, TOP, 0.9); ground.block(x, z, 1.5, 0.9); }
  h.box("walnut", -15, 3, 22.4, 7, 0.16, 3.4); for (let i = 0; i < 24; i++) h.box("timber", -18.3 + i * 0.29, 3.16, 22.4, 0.06, 0.14, 3.5);

  // ── the bar: a copper drum under a birch canopy, and the counter round it ─
  const ring = (R, from, to, n) => [...Array(n + 1)].map((_, i) => { const a = from + (to - from) * i / n; return [K[0] + R * Math.cos(a), K[1] + (Math.sin(a) >= 0 ? KL : -KL) + R * Math.sin(a)]; });
  const round = (R, n = 48) => { const p = ring(R, 0, Math.PI, n / 2); return [...p, ...ring(R, Math.PI + 0.0001, Math.PI * 2 - 0.0001, n / 2)]; };
  const drum = round(4).reverse(); drum.push(drum[0]); h.sheet("copper", drum, 0, 4.5); ground.line(round(4, 20).concat([round(4, 20)[0]]), 0, 5);
  h.flat("birch", round(8.1), 4.45, false); h.flat("birch", round(8.1), 4.85); const lid = round(8.1).reverse(); lid.push(lid[0]); h.sheet("birch", lid, 4.45, 4.85);
  const C0 = -0.3, C1 = Math.PI * 1.02, front = ring(6.9, C1, C0, 44), back = ring(6.15, C0, C1, 44);
  h.sheet("bar", front, 0.06, 1.0); h.sheet("black", back, 0, 1.0); h.sheet("black", front, 0, 0.06);
  h.flat("stoneTop", [...ring(7.02, C0, C1, 44), ...ring(6.0, C1, C0, 44)], 1.06); h.sheet("stoneTop", ring(7.02, C1, C0, 44), 0.99, 1.06);
  ground.line(ring(6.9, C0, C1, 24), 0, 1.3); ground.line(ring(6.15, C0, C1, 24), 0, 1.3); const e0 = ring(6.5, C0, C0, 1)[0]; h.box("bar", e0[0] + 0.3, 0, e0[1] - 0.7, 1.2, 4.45, 1.2); ground.block(e0[0] + 0.3, e0[1] - 0.7, 1.2, 1.2);
  for (const p of ring(6.5, 0.1, Math.PI * 0.95, 8)) { h.tube("black", [p[0], 2.95, p[1]], [p[0], 4.45, p[1]], 0.012, 4); h.tube("black", [p[0], 2.7, p[1]], [p[0], 2.95, p[1]], 0.17, 14, 0.045); h.tube("glow", [p[0], 2.685, p[1]], [p[0], 2.7, p[1]], 0.14, 12); }
  for (const p of [...ring(5.2, 0.1, Math.PI - 0.1, 9), ...ring(7.5, 0, Math.PI, 11)]) h.tube("glow", [p[0], 4.43, p[1]], [p[0], 4.447, p[1]], 0.085, 10);
  const cup = (x, z, y = 1.06) => h.tube("white", [x, y, z], [x, y + 0.09, z], 0.032, 9, 0.042);
  for (const a of [0.75, 1.02]) { const [x, z] = ring(6.55, a, a, 1)[0], t = -a + Math.PI / 2; h.box("black", x, 1.06, z, 0.86, 0.42, 0.52, t); h.box("duct", x, 1.48, z, 0.9, 0.03, 0.56, t); for (let i = -2; i < 3; i++) cup(x + i * 0.15 * Math.cos(t), z - i * 0.15 * Math.sin(t), 1.51); }
  for (const a of [0.62, 0.89, 1.15]) { const [x, z] = ring(6.5, a, a, 1)[0]; h.tube("black", [x, 1.06, z], [x, 1.46, z], 0.09, 10); h.tube("walnut", [x, 1.46, z], [x, 1.68, z], 0.05, 10, 0.12); }
  for (let i = 0; i < 14; i++) { const a = 1.95 + r() * 0.9, [x, z] = ring(6.4 + r() * 0.3, a, a, 1)[0]; cup(x, z); }

  // ── the ceiling: pale panels, steel, timber, the big round ducts ──────────
  roof.flat("panel", BIG, TOP, false); roof.flat("panel", ANNEX, 7.5, false);
  const big = inside(BIG), wing = inside(ANNEX); live.within = (x, z) => big(x, z) || wing(x, z) || backIn(x, z) || Math.hypot(x - A[0], z - A[1]) < RW; const EAVE = [[-35, 28], [23, 30.5], [31, -3], [31, -24], [-31, -24]];
  roof.flat("white", EAVE, TOP + 0.55); roof.flat("soffit", EAVE, TOP + 0.06, false, []); roof.sheet("steel", [...EAVE, EAVE[0]].reverse(), TOP + 0.02, TOP + 0.6); roof.sheet("steel", [...EAVE, EAVE[0]], TOP + 0.02, TOP + 0.6);
  roof.flat("white", [[NE[0], -5], [FAR + 1.5, -5], [FAR + 1.5, -21], [NE[0], -21]], 7.95); roof.sheet("steel", [[NE[0], -5], [FAR + 1.5, -5], [FAR + 1.5, -21], [NE[0], -21]].reverse(), 7.45, 7.98); roof.sheet("steel", [[NE[0], -5], [FAR + 1.5, -5], [FAR + 1.5, -21], [NE[0], -21]], 7.45, 7.98);
  { const { z1, top } = APPS, R = [[NE[0] - 1, -21], [FAR + 1.5, -21], [FAR + 1.5, z1 - 1.5], [NE[0] - 1, z1 - 1.5]]; roof.flat("panel", BACK, top, false); roof.flat("white", R, top + 0.45); roof.sheet("steel", [...R, R[0]].reverse(), top - 0.05, top + 0.48); roof.sheet("steel", [...R, R[0]], top - 0.05, top + 0.48);
    const long = (x, w, y, up) => roof.flat("daylight", [[x - w, -22.6], [x + w, -22.6], [x + w, z1 + 2.4], [x - w, z1 + 2.4]], y, up); for (let x = NE[0] + 4.45; x < FAR; x += 6.675) { long(x, 0.7, top - 0.012, false); roof.box("steel", x, top + 0.45, (z1 - 20.2) / 2, 1.7, 0.26, -20 - z1); long(x, 0.7, top + 0.72, true); }      // skylights, in and out
    for (let x = NE[0] + 7.79; x < FAR - 4; x += 6.675) { roof.beam("steel", [x, top - 0.3, NORTH - 0.3], [x, top - 0.3, z1], 0.18, 0.56); for (let z = -24; z > z1 + 1; z -= 4.5) { roof.tube("black", [x, 5.05, z], [x, top - 0.5, z], 0.012, 4); roof.tube("black", [x, 4.9, z], [x, 5.1, z], 0.2, 14, 0.06); roof.tube("glow", [x, 4.885, z], [x, 4.9, z], 0.17, 12); } } }
  for (let x = -30; x < 25; x += 4.7) { const [z0, z1] = across(BIG, x); roof.beam("steel", [x, TOP - 0.25, z0], [x, TOP - 0.25, z1], 0.2, 0.42); if (x < 20) for (const z of [-2, 10]) if (z > z0 && z + 6 < z1) roof.tube("steel", [x, TOP - 0.5, z], [x + 4.7, TOP - 1.5, z + 6], 0.03, 5); }
  for (const z of [-8, 3, 14]) { roof.beam("timber", [z > 7 ? -29 : -20, TOP - 0.85, z], [z > 0 ? 20 : 25, TOP - 0.85, z], 0.28, 0.72); for (let x = -18; x < 20; x += 6) roof.tube("glow", [x, TOP - 1.4, z + 0.5], [x, TOP - 1.36, z + 0.5], 0.13, 10); }
  const duct = (p, q, R) => { roof.tube("duct", p, q, R, 22); const L = Math.hypot(q[0] - p[0], q[2] - p[2]), n = Math.round(L / 0.9); for (let i = 0; i <= n; i++) { const t = i / n, m = p.map((v, j) => v + (q[j] - v) * t), d = [(q[0] - p[0]) / L * 0.025, 0, (q[2] - p[2]) / L * 0.025]; roof.tube("duct", m.map((v, j) => v - d[j]), m.map((v, j) => v + d[j]), R + 0.022, 22); } };
  duct([-21, 9.9, -3.2], [23, 9.9, -3.2], 0.62); duct([-28, 9.7, 8.6], [19, 9.7, 8.6], 0.66); duct([-10, 9.5, -10], [-10, 9.5, 19], 0.44); duct([7.5, 9.5, -10], [7.5, 9.5, 20], 0.44); duct([-20, 9.4, 9], [-20, 9.4, 20], 0.36);
  for (const [x, z] of [[-10, 17], [-10, 3], [7.5, 17], [7.5, 3], [-20, 18], [16, 8.6], [-3, 8.6], [15, -3.2]]) roof.box("duct", x, 8.85, z, 0.95, 0.24, 0.42);
  live.fans = [[-15.5, 14.5], [1.5, 15], [-14, -1]].map(([x, z]) => {
    const f = new Heap(mats), g = new THREE.Group(); f.tube("steel", [0, 0.1, 0], [0, 2.2, 0], 0.06, 8); f.tube("steel", [0, -0.12, 0], [0, 0.2, 0], 0.22, 16); for (let i = 0; i < 10; i++) { const a = i / 10 * Math.PI * 2; f.beam("duct", [Math.cos(a) * 0.2, 0, Math.sin(a) * 0.2], [Math.cos(a) * 2.7, 0, Math.sin(a) * 2.7], 0.17, 0.02); }
    g.add(f.done()); g.position.set(x, 8.55, z); g.traverse((o) => { o.castShadow = false; o.matrixAutoUpdate = true; }); return g;
  });

  // ── what people use: desks, the group's table, long tables, plants ─────────
  for (const d of DESKS) {
    const { x, z } = d; h.box("wood", x, 0.71, z, 1.75, 0.045, 0.82); for (const sx of [-0.8, 0.8]) for (const sz of [-0.36, 0.36]) h.box("steel", x + sx, 0, z + sz, 0.045, 0.71, 0.045);
    h.box("steel", x, 0.755, z - 0.24, 0.26, 0.015, 0.18); h.box("steel", x, 0.76, z - 0.27, 0.05, 0.2, 0.03); h.box("black", x, 0.92, z - 0.25, 0.86, 0.5, 0.035); h.box("seat", x, 0.756, z + 0.14, 0.42, 0.018, 0.14);
    h.box("seat", x, 0.43, z + 0.72, 0.46, 0.06, 0.44); h.box("seat", x, 0.55, z + 0.95, 0.42, 0.46, 0.05); h.tube("steel", [x, 0.06, z + 0.72], [x, 0.43, z + 0.72], 0.03, 8); for (let i = 0; i < 5; i++) { const a = i * 1.257; h.beam("steel", [x, 0.06, z + 0.72], [x + Math.cos(a) * 0.27, 0.05, z + 0.72 + Math.sin(a) * 0.27], 0.035, 0.03); }
    ground.block(x, z, 1.75, 0.82, -1, 1); ground.block(x, z + 0.75, 0.4, 0.4, -1, 1);
  }
  const G = GROUP; h.tube("wood", [G.x, 0.7, G.z], [G.x, 0.75, G.z], G.r, 40); h.tube("steel", [G.x, 0.02, G.z], [G.x, 0.7, G.z], 0.12, 12); h.tube("steel", [G.x, 0, G.z], [G.x, 0.03, G.z], 0.6, 24); ground.block(G.x, G.z, G.r * 1.75, G.r * 1.75, -1, 1);
  for (let i = 0; i < G.seats; i++) { const a = i / G.seats * Math.PI * 2, x = G.x + Math.cos(a) * (G.r + 0.42), z = G.z + Math.sin(a) * (G.r + 0.42); h.tube("walnut", [x, 0.4, z], [x, 0.45, z], 0.22, 16); h.tube("steel", [x, 0, z], [x, 0.4, z], 0.035, 8); }
  for (const x of [-24.5, 14]) { const z = 20.6; h.box("timber", x, 0.7, z, 3.4, 0.07, 0.95); for (const s of [-1.5, 1.5]) h.box("timber", x + s, 0, z, 0.1, 0.7, 0.8); for (const s of [-0.85, 0.85]) { h.box("timber", x, 0.4, z + s, 3.2, 0.06, 0.32); for (const e of [-1.4, 1.4]) h.box("timber", x + e, 0, z + s, 0.08, 0.4, 0.28); } ground.block(x, z, 3.4, 2, -1, 1); }
  const plant = (x, z, s = 1) => { h.tube("black", [x, 0, z], [x, 0.55 * s, z], 0.27 * s, 14, 0.33 * s); for (let i = 0; i < 15; i++) { const a = i * 2.4, l = (0.6 + r() * 0.75) * s, o = 0.12 + r() * 0.5; h.beam(i % 2 ? "leaf" : "leafDark", [x + Math.cos(a) * 0.08, 0.5 * s, z + Math.sin(a) * 0.08], [x + Math.cos(a) * o * s, 0.5 * s + l, z + Math.sin(a) * o * s], 0.11 * s, 0.012); } ground.block(x, z, 0.5 * s, 0.5 * s, -1, 1.6); };
  [[-8.2, 21], [17, 21.6], [21.8, 3], [-28.4, 19], [-33, 9], [23, -8], [-9.3, 0.5], [27.4, -17.5], [59, -8], [26.6, -42.6], [59.8, -42.6]].forEach(([x, z], i) => plant(x, z, 1 + (i % 3) * 0.22));

  // ── the round hall: every conversation that ended sits here ────────────────
  const W = 1.12, R0 = 36.2, STEP = 0.95, DROP = 0.22, ROWS = 19, AISLES = [-0.72, -0.3, DOORS[0], DOORS[1], 0.86], low = -DROP * ROWS;
  h.flat("walnut", [...arc(RW - 0.3, -W, W, 60), ...arc(R0 + STEP / 2, W, -W, 60)], 0);
  for (let i = 0; i < ROWS; i++) {
    const R = R0 - i * STEP, y = -DROP * (i + 1); h.flat("walnut", [...arc(R + STEP / 2, -W, W, 44), ...arc(R - STEP / 2, W, -W, 44)], y); h.sheet("walnut", arc(R + STEP / 2, -W, W, 44), y, y + DROP);
    for (let k = 0; k <= AISLES.length; k++) {                                                 // the benches, between the aisles
      const s = (k ? AISLES[k - 1] : -W) + 0.8 / R, e = (k < AISLES.length ? AISLES[k] : W) - 0.8 / R, n = Math.max(3, Math.round((e - s) * 22)); if (e <= s) continue;
      h.flat("timber", [...arc(R + 0.24, s, e, n), ...arc(R - 0.2, e, s, n)], y + 0.43); h.sheet("timber", arc(R - 0.2, s, e, n), y + 0.3, y + 0.43); h.sheet("timber", arc(R + 0.25, s, e, n), y + 0.43, y + 0.88); h.sheet("timber", arc(R + 0.28, e, s, n), y + 0.1, y + 0.88);
    }
  }
  h.flat("walnut", BOWL, low - 0.03);
  const stageR = 14.6; h.flat("walnut", [...arc(R0 - ROWS * STEP + STEP / 2, -W, W, 44), [A[0] - 14, A[1] + 26], [A[0] - 14, A[1] - 26]], low);
  h.tube("birch", [A[0], low, A[1]], [A[0], low + 0.88, A[1]], stageR, 60); ground.floor((x, z) => (Math.hypot(x - A[0], z - A[1]) < stageR && x > A[0] - 11 ? low + 0.88 : null));
  for (let i = 1; i < 5; i++) h.box("birch", A[0] + stageR + 0.15 + (4 - i) * 0.34, low, A[1] + 2, 0.36, i * 0.18, 3);
  ground.floor((x, z) => (Math.abs(z - A[1] - 2) < 1.5 && x > A[0] + stageR - 0.2 && x < A[0] + stageR + 1.5 ? low + Math.min(0.88, Math.max(0, (A[0] + stageR + 1.5 - x) / 1.4 * 0.88)) : null));
  ground.floor((x, z) => { const d = Math.hypot(x - A[0], z - A[1]), a = Math.atan2(z - A[1], x - A[0]); if (d > RW + 0.6 || x < A[0] - 13 || (d > 18 && Math.abs(a) > W)) return null; if (d > R0 + STEP / 2) return 0; return -DROP * Math.min(ROWS, Math.floor((R0 + STEP / 2 - d) / STEP) + 1); });
  let s0 = -W; for (const d of [...DOORS, null]) { const to = d === null ? W : d - HALF; h.sheet("slats", arc(RW - 0.3, s0, to, 24), -0.1, 8.6); if (d !== null) { h.sheet("slats", arc(RW - 0.3, d - HALF, d + HALF, 2), 2.75, 8.6); for (const s of [-1, 1]) h.sheet("birch", s < 0 ? [at(RW - 0.3, d - HALF), at(RW, d - HALF)] : [at(RW, d + HALF), at(RW - 0.3, d + HALF)], 0, 2.75); s0 = d + HALF; } }
  h.flat("walnut", [...arc(RW + 0.05, DOORS[0] - HALF, DOORS[0] + HALF, 2), ...arc(RW - 0.4, DOORS[0] + HALF, DOORS[0] - HALF, 2)], 0.004); h.flat("walnut", [...arc(RW + 0.05, DOORS[1] - HALF, DOORS[1] + HALF, 2), ...arc(RW - 0.4, DOORS[1] + HALF, DOORS[1] - HALF, 2)], 0.004);
  const c1 = at(RW - 0.3, W), c2 = at(RW - 0.3, -W), b1 = [A[0] - 14, A[1] + 26], b2 = [A[0] - 14, A[1] - 26]; h.sheet("slats", [c1, b1], low, 8.6); h.sheet("black", [b1, b2], low, 8.6); h.sheet("slats", [b2, c2], low, 8.6); ground.line([c1, b1, b2, c2]); ground.line(arc(RW - 0.1, -W, a0, 14)); ground.line(arc(RW - 0.1, a1, W, 8));
  const DOME = [...arc(RW - 0.3, -W, W, 40), b1, b2]; roof.flat("black", DOME, 8.6, false); roof.flat("white", [...arc(RW + 0.7, -W, W, 40), [b1[0] - 1, b1[1] + 1], [b2[0] - 1, b2[1] - 1]], 9.5);
  const skin = [...arc(RW, a1, W, 12), b1, b2, ...arc(RW, -W, a0, 20)]; h.sheet("concrete", skin.slice().reverse(), -0.5, 9.5);
  const rim = [...arc(RW + 0.7, -W, W, 40), [b1[0] - 1, b1[1] + 1], [b2[0] - 1, b2[1] - 1]]; rim.push(rim[0]); roof.sheet("steel", rim.reverse(), 8.9, 9.55);
  for (let i = 0; i < 3; i++) for (const p of arc(16 + i * 8, -0.95, 0.95, 5 + i * 3)) roof.tube("glow", [p[0], 8.52, p[1]], [p[0], 8.58, p[1]], 0.2, 12);
  for (const a of AISLES) for (let i = 1; i < ROWS; i += 2) for (const s of [-1, 1]) { const R = R0 - i * STEP, p = at(R - 0.2, a + s * 0.78 / R); h.box("glow", p[0], -DROP * (i + 1) + 0.05, p[1], 0.03, 0.05, 0.16, -a); }
  live.seats = []; for (let i = 0; i < ROWS; i++) { const R = R0 - i * STEP, n = Math.floor(2 * W * R / 0.62); for (let j = 0; j < n; j++) { const a = -W + (j + 0.5) / n * 2 * W; if (AISLES.some((s) => Math.abs(a - s) * R < 1.1) || W - Math.abs(a) < 0.03) continue; const p = at(R, a); live.seats.push({ x: p[0], z: p[1], y: -DROP * (i + 1), turn: Math.atan2(-Math.cos(a), -Math.sin(a)), row: i, a }); } }
  live.seats.sort((p, q) => p.row - q.row || Math.abs(p.a - DOORS[0]) - Math.abs(q.a - DOORS[0]));     // the last to end sits nearest the door

  // ── the terrace, its canopy, the pond ──────────────────────────────────────
  const DECK = [[SE[0] + 0.1, 24.1], [19.4, 34], [46, 36], [60, 26], [62, 4], [52, -4.6], [25.6, -5.4]]; h.flat("flags", DECK, 0.0); const CANOPY = [[19.2, 23.6], [36, 27.5], [41, 3], [25, -1.6]];
  roof.flat("soffit", CANOPY, 5.55, false); roof.flat("white", CANOPY, 6.0); roof.sheet("steel", [...CANOPY, CANOPY[0]].reverse(), 5.5, 6.04); roof.sheet("steel", [...CANOPY, CANOPY[0]], 5.5, 6.04);
  for (const [x, z] of [[33.5, 22], [35.6, 13], [37.4, 5]]) { h.box("steel", x, 0, z, 0.26, 5.5, 0.26); h.box("black", x, 0, z, 0.72, 0.85, 0.72); for (const [u, v] of [[-2.4, 0.4], [1.6, -0.4]]) h.beam("steel", [x, 3.6, z], [x + u, 5.5, z + v], 0.2, 0.2); ground.block(x, z, 0.72, 0.72); }
  const PX = 50, PZ = 17, pond = [...Array(40)].map((_, i) => { const a = i / 40 * Math.PI * 2, k = 1 + 0.12 * Math.sin(a * 3 + 1); return [PX + Math.cos(a) * 7.4 * k, PZ + Math.sin(a) * 10.4 * k]; }); h.flat("water", pond, 0.05); h.flat("boulder", pond.map(([x, z]) => [PX + (x - PX) * 1.07, PZ + (z - PZ) * 1.05]), 0.03); ground.line([...pond, pond[0]], -1, 0.9, 0.1);
  const rockAt = (x, y, z, s) => { const g = new THREE.DodecahedronGeometry(1, 1), p = g.attributes.position; for (let i = 0; i < p.count; i++) { const k = 0.86 + 0.24 * Math.abs(Math.sin(p.getX(i) * 7.1 + p.getY(i) * 3.7 + p.getZ(i) * 5.3 + x)); p.setXYZ(i, p.getX(i) * k, p.getY(i) * k, p.getZ(i) * k); } g.computeVertexNormals(); h.put("boulder", g, new THREE.Matrix4().compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromEuler(new THREE.Euler(0, x * 3.1, 0)), new THREE.Vector3(...s))); };
  for (let i = 0; i < 40; i += 2) if (r() < 0.8) rockAt(PX + (pond[i][0] - PX) * 1.06, 0.1, PZ + (pond[i][1] - PZ) * 1.05, [0.5 + r() * 0.7, 0.25 + r() * 0.3, 0.45 + r() * 0.5]); rockAt(38.6, 0.3, 18, [1.7, 0.5, 0.7]); rockAt(39.4, 0.3, 10, [1.5, 0.5, 0.8]);
  live.cafe = []; const chair = (x, z, t) => {                                                 // a low wooden armchair: he sits facing `t`
    const c = Math.cos(t), s = Math.sin(t), to = (u, v) => [x + u * c + v * s, z - u * s + v * c], B = (mat, u, y, v, w, hh, d, rx = 0) => { const [X, Z] = to(u, v); h.box(mat, X, y, Z, w, hh, d, t, 0, rx); };
    B("timber", 0, 0.36, 0, 0.6, 0.045, 0.6); B("timber", 0, 0.38, -0.32, 0.6, 0.62, 0.045, -0.2); for (const u of [-0.32, 0.32]) { B("timber", u, 0, 0.26, 0.06, 0.58, 0.06); B("timber", u, 0, -0.28, 0.06, 0.58, 0.06); B("timber", u, 0.58, 0, 0.1, 0.035, 0.72); }
    ground.block(x, z, 0.6, 0.6, -1, 1); live.cafe.push({ x, z, y: 0, turn: t });
  };
  for (const [x, z] of [[27, 19.5], [30, 11], [28.5, 3.4], [40.5, 26]]) { h.tube("timber", [x, 0.38, z], [x, 0.43, z], 0.62, 24); for (let i = 0; i < 4; i++) { const a = i * Math.PI / 2 + 0.5; h.box("timber", x + Math.cos(a) * 0.42, 0, z + Math.sin(a) * 0.42, 0.06, 0.38, 0.06); chair(x + Math.cos(a) * 1.3, z + Math.sin(a) * 1.3, Math.atan2(-Math.cos(a), -Math.sin(a))); } ground.block(x, z, 1, 1, -1, 1); }

  // ── what is written on the walls ───────────────────────────────────────────
  live.boards = [];
  for (const i of [-1, 0, 1]) { const [c, x] = canvas(420, 380), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; const m = new THREE.Mesh(new THREE.PlaneGeometry(1.42, 1.28), new THREE.MeshBasicMaterial({ map: t })); m.position.set(K[0] + i * 1.48, 3.25, K[1] + KL + 4.06); h.box("black", K[0] + i * 1.48, 2.59, K[1] + KL + 3.98, 1.46, 1.32, 0.12); root.add(m); live.boards.push({ x, c, t }); }
  { const [c, x] = canvas(1400, 520), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; const m = new THREE.Mesh(new THREE.PlaneGeometry(17.5, 6.5), new THREE.MeshBasicMaterial({ map: t })); m.position.set(A[0] - 13.8, 2.6, A[1]); m.rotation.y = Math.PI / 2; root.add(m); live.stage = { c, x, t }; }

  live.mats = mats; root.add(h.done({ both: ["glass"] })); const top = roof.done(); live.fans.forEach((f) => top.add(f)); root.add(top); live.roof = top; live.root = root; live.signAt = signs(root); return live;

  function signs(to) {
    const put = (words, x, y, z, turn, o) => { const s = sign(words, o); s.position.set(x, y, z); s.rotation.y = turn; to.add(s); return s; };
    return (w) => {
      put([w.reception], K[0], 4.65, K[1] + KL + 8.13, 0, { w: 2.6, h: 0.34, back: "birch", ink: "black", lit: false }); put([w.work], 3.4, 4.2, 21.4, 0, { w: 3.2, h: 0.5 }); put([w.group], G.x, 3.3, G.z, 0.75, { w: 3, h: 0.5, back: "olive" });
      for (const d of DOORS) { const p = at(RW + 0.12, d); put([w.rest], p[0], 3.15, p[1], Math.PI / 2 - d, { w: 2.5, h: 0.42 }); } put(["DGO", w.address], -14.8, 3.75, 24.25, 0, { w: 6.4, h: 1.0, back: "steel" });
    };
  }
}
