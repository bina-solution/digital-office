/* chart.js — how the map looks (DGO-4738, msg 9437): an island in the sky, drawn as a game draws one. Clean floors with a colour for each part,
   walls that throw a shade, trees, water and the road, and a mark for every place. map.js says what is on it and where he stands.

   No picture of the world is taken for it: it is lines and fills alone, the same from the first second to the last, sharp at every distance, and
   the phone's graphics are not asked for anything. And it is still the world's own: the edges are asked of the floor (`ground`), the walls are
   the ones he is stopped by, the terrace and the water are read off the floors that were laid, and the road and the trees are handed over by whoever built them (`plan` of city.js). */
import { css, chance } from "./kit.js";
import { A, LOFT, APPS, LOOKOUT, BOWL } from "./hall.js";
import { ROAD, onIsland } from "./city.js";
import { CAB } from "./tower.js";

const TAU = Math.PI * 2, box = (x0, z0, x1, z1) => ({ x0, z0, x1, z1 });
export const ISLAND = box(-142, -62, 146, 98), HOUSE = box(-104, -57, 64, 30), LOFTS = box(-34, -22, 28, 16), FLOOR = box(APPS.x0 - 1, APPS.z1 - 1, APPS.x1 + 1, APPS.z0 + 1), FACE = "Heebo, Assistant, system-ui, sans-serif";
export const STAGE = 14.6;                                    // how wide the stage of the rest hall is, from its middle
const ROUND = 34; export const BACK = A[0] - 14;                          // how much sky there is round the island on the small map's sheet; the rest hall ends at its back wall
export const behind = (x, z) => x < BACK && Math.hypot(x - A[0], z - A[1]) < 39.1, deck = (x, z) => Math.abs(x - LOOKOUT.x) < LOOKOUT.w / 2 && z > LOOKOUT.from && z < LOOKOUT.to;

// the rest hall is a circle cut by three straight walls; past them is the lawn
const inBowl = (x, z) => { let c = false; for (let i = 0, j = BOWL.length - 1; i < BOWL.length; j = i++) { const [a, b] = BOWL[i], [p, q] = BOWL[j]; if ((b > z) !== (q > z) && x < (p - a) * (z - b) / (q - b) + a) c = !c; } return c; };
export const housed = (within, x, z) => within(x, z) && !(x < A[0] + 19 && !inBowl(x, z));

/* The edge of any shape, asked only «is this spot in it»: squares of `step`, and on every side that is crossed the crossing itself, to a centimetre.
   → closed lines [[x, z]…]. It reads the floor's own rules, so no outline is written here a second time. A square of `by` steps whose corners and
   middle all say the same is not asked further: only what is near an edge is looked at closely. */
export function outline(holds, b, step, by = 4) {
  const W = Math.ceil((b.x1 - b.x0) / step) + 2, H = Math.ceil((b.z1 - b.z0) / step) + 2, X = (i) => b.x0 + (i - 1) * step, Z = (j) => b.z0 + (j - 1) * step, on = new Uint8Array((W + 1) * (H + 1)), id = (i, j) => j * (W + 1) + i;
  const ask = (i, j) => (i > 0 && j > 0 && i < W && j < H && holds(X(i), Z(j)) ? 1 : 0), far = Math.ceil(W / by) + 1, big = new Uint8Array(far * (Math.ceil(H / by) + 1)).map((_, n) => ask((n % far) * by, Math.floor(n / far) * by));
  for (let j = 0; j < H; j += by) for (let i = 0; i < W; i += by) { const n = j / by * far + i / by, v = big[n], same = by > 1 && v === big[n + 1] && v === big[n + far] && v === big[n + far + 1] && v === ask(i + (by >> 1), j + (by >> 1)); for (let q = j; q < Math.min(H, j + by); q++) for (let p = i; p < Math.min(W, i + by); p++) on[id(p, q)] = p && q ? (same ? v : p === i && q === j ? v : ask(p, q)) : 0; }
  const spot = new Map(), side = new Map(), cross = (i, j, down) => { const k = id(i, j) * 2 + down; if (!spot.has(k)) { let [ax, az, bx, bz] = down ? [X(i), Z(j), X(i), Z(j + 1)] : [X(i), Z(j), X(i + 1), Z(j)]; const first = on[id(i, j)]; for (let n = 0; n < 8; n++) { const mx = (ax + bx) / 2, mz = (az + bz) / 2; if ((holds(mx, mz) ? 1 : 0) === first) { ax = mx; az = mz; } else { bx = mx; bz = mz; } } spot.set(k, [(ax + bx) / 2, (az + bz) / 2]); side.set(k, []); } return k; }, join = (p, q) => { side.get(p).push(q); side.get(q).push(p); };
  for (let j = 0; j < H; j++) for (let i = 0; i < W; i++) {
    const a = on[id(i, j)], q = on[id(i + 1, j)], c = on[id(i + 1, j + 1)], d = on[id(i, j + 1)], cut = []; if (a + q + c + d === 0 || a + q + c + d === 4) continue;
    if (a !== q) cut.push(cross(i, j, 0)); if (q !== c) cut.push(cross(i + 1, j, 1)); if (d !== c) cut.push(cross(i, j + 1, 0)); if (a !== d) cut.push(cross(i, j, 1)); join(cut[0], cut[1]); if (cut.length > 2) join(cut[2], cut[3]);
  }
  const loops = [], seen = new Set(); for (const k of spot.keys()) { if (seen.has(k)) continue; const loop = []; for (let at = k, was = -1; !seen.has(at);) { seen.add(at); loop.push(spot.get(at)); const [p, q] = side.get(at), to = p !== was && !seen.has(p) ? p : q; was = at; at = to; } loops.push(loop); } return loops;
}
/* The rim of a floor that was laid: its triangles, and of their sides those that no other triangle shares → closed lines, one for each piece */
export function rims(mesh) {
  const p = mesh.geometry.attributes.position, key = (i) => `${p.getX(i).toFixed(2)},${p.getZ(i).toFixed(2)}`, sides = new Map(); for (let i = 0; i < p.count; i += 3) for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) { const u = key(i + a), v = key(i + b); if (u === v) continue; if (sides.get(v)?.has(u)) sides.get(v).delete(u); else (sides.get(u) || sides.set(u, new Set()).get(u)).add(v); }
  const loops = []; for (const [from] of sides) { let at = from; const loop = []; for (let n = 0; n < 9999; n++) { const next = sides.get(at), to = next && next.values().next().value; if (!to) break; next.delete(to); loop.push(at.split(",").map(Number)); at = to; } if (loop.length > 2) loops.push(loop); } return loops;
}
const path = (loops, shut = true) => { const p = new Path2D(); for (const l of loops) { l.forEach(([x, z], i) => (i ? p.lineTo(x, z) : p.moveTo(x, z))); if (shut) p.closePath(); } return p; };
const dots = (list, r) => { const p = new Path2D(); for (const [x, z, s = 1] of list) { p.moveTo(x + r * s, z); p.arc(x, z, r * s, 0, TAU); } return p; };
export const fade = (ink) => css(ink).replace("rgb(", "rgba(").replace(")", ",0)");      // the same colour, and nothing of it: «transparent» is black that is not there, and what fades to it turns grey
const slab = (x, z, w, d, r = 0) => { const p = new Path2D(); if (p.roundRect && r) p.roundRect(x - w / 2, z - d / 2, w, d, r); else p.rect(x - w / 2, z - d / 2, w, d); return p; };

/* The walls of one storey, for the eye: what stops one at the chest is a wall, what is lower is a thing one goes round. Four that close on each
   other are a solid: a column, a desk. → {walls, solids, low} lists of lines */
export function storey(all, y) {
  const o = { walls: [], solids: [], low: [] }; for (let i = 0; i < all.length; i++) {
    const w = all[i]; if (w.y0 > y + 1.6 || w.y1 < y + 0.5) continue; const q = all.slice(i, i + 4), shut = q.length === 4 && q.every((v, k) => v.r === w.r && v.y1 === w.y1 && Math.hypot(v.bx - q[(k + 1) % 4].ax, v.bz - q[(k + 1) % 4].az) < 1e-6), tall = w.y1 >= y + 1.9;
    if (shut) { i += 3; const wide = Math.max(Math.hypot(w.ax - w.bx, w.az - w.bz), Math.hypot(q[1].ax - q[1].bx, q[1].az - q[1].bz)); if (wide > 0.45) o[tall ? "solids" : "low"].push(q.map((v) => [v.ax, v.az])); continue; }      // a lamp post and a tree's foot are not worth a mark
    if (tall) o.walls.push([[w.ax, w.az], [w.bx, w.bz]]); else o.low.push([[w.ax, w.az], [w.bx, w.bz]]);
  } return o;
}

// ── the marks: a round one for every kind of place, drawn in a square of 24 ──
const MARKS = {
  reception: ["olive", "M5.5 16.5h13M7 16.5a5 5 0 0 1 10 0M12 11.5V9M10.5 9h3"], work: ["olive", "M6.5 7.5h11v7.5h-11zM4.5 18h15"], group: ["sky", "M12 8.6a2 2 0 1 0 0-.1M7 17.5c0-6 10-6 10 0M5.6 12.4a1.6 1.6 0 1 0 0-.1M18.4 12.4a1.6 1.6 0 1 0 0-.1"],
  rest: ["violet", "M16.8 14.2A6 6 0 0 1 9.8 7.2 6 6 0 1 0 16.8 14.2z"], stage: ["copper", "M12 5.5a2 2 0 0 1 2 2v4a2 2 0 0 1-4 0v-4a2 2 0 0 1 2-2zM7.5 11.5a4.5 4.5 0 0 0 9 0M12 16v2.5"], apps: ["sky", "M6.5 6.5h4v4h-4zM13.5 6.5h4v4h-4zM6.5 13.5h4v4h-4zM13.5 13.5h4v4h-4z"],
  lift: ["patina", "M8.7 14.5v-6M6 11l2.7-2.7L11.4 11M15.3 9.5v6M12.6 13l2.7 2.7L18 13"], terrace: ["leaf", "M5.5 12a6.5 6.5 0 0 1 13 0zM12 5.5V18.5M9.5 18.5h5"], edge: ["patina", "M4.5 12c4-6 11-6 15 0-4 6-11 6-15 0zM12 10.2a1.8 1.8 0 1 0 .01 0"],
  console: ["olive", "M5.5 6.5h13v9h-13zM9.5 18.5h5M12 15.5v3"], gallery: ["copper", "M5.5 6.5h13v11h-13zM6 15.5l3.5-4 3 3 2-2 3.5 3.5"], stairs: ["patina", "M5.5 17.5h3.3v-3.4h3.3v-3.4h3.3V7.3h3.3"], home: ["olive", "M5.5 11.5L12 6l6.5 5.5M7.5 10.5v7h9v-7"], floor: ["sky", "M12 5.5l7 3.6-7 3.6-7-3.6zM5 13l7 3.6 7-3.6"]
};
const kind = (key = "") => key.split("/")[0]; export const marked = (key) => !!MARKS[kind(key)];
export function badge(x, [a, b], key, r) {                   // → false: such a place has no mark of its own
  const m = MARKS[kind(key)]; if (!m) return false; const g = m.path ||= new Path2D(m[1]); x.save(); x.translate(a, b); x.fillStyle = css("black"); x.globalAlpha = 0.2; x.beginPath(); x.arc(0, r * 0.16, r * 1.16, 0, TAU); x.fill(); x.globalAlpha = 1;
  x.beginPath(); x.arc(0, 0, r, 0, TAU); x.fillStyle = css("paper"); x.fill(); x.beginPath(); x.arc(0, 0, r * 0.86, 0, TAU); x.fillStyle = css(m[0], 0.86); x.fill(); x.scale(r / 14.5, r / 14.5); x.translate(-12, -12); x.strokeStyle = css("paper"); x.lineWidth = 1.9; x.lineCap = x.lineJoin = "round"; x.stroke(g); x.restore(); return true;
}

const wide = (l) => Math.max(...l.map(([x]) => x)) - Math.min(...l.map(([x]) => x)) > 8 || Math.max(...l.map(([, z]) => z)) - Math.min(...l.map(([, z]) => z)) > 8;      // four walls round a room, and not a thing that stands in it

export class Chart {
  /* {ground, within, seats, hall, city, plots, homes(), height(id)} — `hall`: the house as it was built; `city`: the plan its builder hands over */
  constructor(o) { Object.assign(this, o, { edges: {}, kept: new Map(), prints: new Map() }); }
  edge(name) {                                               // what does not change: asked for once
    const e = this.edges; if (e[name]) return e[name]; const { ground, hall, city } = this, laid = (mat) => { const l = []; hall.traverse((o) => { if (o.name === mat && o.geometry) l.push(...rims(o)); }); return l; }, make = {
      land: () => path(outline(onIsland, ISLAND, 2)), house: () => path(outline((x, z) => housed(this.within, x, z), HOUSE, 1)), loft: () => path(outline((x, z) => (ground.at(x, z, LOFT + 0.2) ?? 0) > LOFT - 0.3, LOFTS, 0.5)),
      tiles: () => { const l = []; for (let u = -34; u <= APPS.x1; u += 3) l.push([[u, APPS.z1], [u, 28]]); for (let v = APPS.z1; v < 28; v += 3) l.push([[-34, v], [APPS.x1, v]]); return path(l, false); }, bowl: () => path([BOWL]), deck: () => path(laid("flags").filter((l) => l.some(([x]) => x > 30))), rug: () => path(laid("flags").filter((l) => l.every(([x]) => x < 0))), pond: () => path(laid("water")), apron: () => path([city.apron]), seats: () => dots(this.seats.map((s) => [s.x, s.z]), 0.24), crowns: () => dots(city.grove, 2.5), lights: () => dots(city.grove.map(([x, z, s]) => [x - 0.6 * s, z - 0.7 * s, s]), 1.5)
    }; return e[name] = make[name]();
  }
  /* The edges a storey needs, one in a picture, so that he who walks does not feel them being found → true: they are all here */
  warm(id) { if (id.startsWith("floor/")) return true; for (const n of id === "loft" ? ["land", "house", "loft", "seats"] : ["land", "house", "seats"]) if (!this.edges[n]) { this.edge(n); return false; } if (!this.kept.has(id)) { this.lines(id); return false; } return true; }
  print(id) {                                                // which walls stand on a storey, as one number: a chair moved on another one is no news here
    const y = this.height(id), { ground } = this, k = `${ground.n}|${ground.walls.length}|${y}`, was = this.prints.get(id); if (was && was.k === k) return was.v; let v = 7; for (const w of ground.walls) if (w.y0 <= y + 1.6 && w.y1 >= y + 0.5) v = (v * 31 + Math.round((w.ax + w.bz * 3.1) * 50)) | 0; this.prints.set(id, { k, v }); return v;
  }
  stamp(id) { return `${this.print("city")}|${id === "city" ? "" : this.print(id)}|${this.homes().map((h) => h.id)}`; }
  lines(id) {
    const v = this.print(id), was = this.kept.get(id); if (was && was.v === v) return was; const w = storey(this.ground.walls, this.height(id)), rooms = w.solids.filter(wide), shut = w.low.filter((l) => l.length > 2), o = { v, walls: path([...w.walls, ...rooms.map((l) => [...l, l[0]])], false), solids: path(w.solids.filter((l) => !wide(l))), low: path(shut), rails: path(w.low.filter((l) => l.length < 3), false) }; this.kept.set(id, o); return o;
  }

  /* One storey whole, in the world's own metres. `px`: points a metre, so a line is never thinner than the eye sees */
  draw(x, id, px) {
    const fill = (p, ink, m, a = 1, rule = "evenodd") => { x.globalAlpha = a; x.fillStyle = css(ink, m); x.fill(p, rule); x.globalAlpha = 1; }, line = (p, ink, w, m, a = 1) => { x.globalAlpha = a; x.strokeStyle = css(ink, m); x.lineWidth = w; x.stroke(p); x.globalAlpha = 1; }, off = (dx, dz, f) => { x.save(); x.translate(dx, dz); f(); x.restore(); }, least = (m, p) => Math.max(m, p / px);
    x.lineCap = x.lineJoin = "round";
    const things = (s) => {                                  // what stands on a floor: its shade first, then itself, then the walls over all
      const w = this.lines(s); off(0.18, 0.3, () => { fill(w.low, "black", 1, 0.2, "nonzero"); fill(w.solids, "black", 1, 0.26, "nonzero"); }); fill(w.low, "birch", 1.02, 1, "nonzero"); line(w.low, "cedar", least(0.07, 0.5), 0.9, 0.7); line(w.rails, "cedar", least(0.16, 0.8), 0.95);
      off(0.3, 0.5, () => line(w.walls, "black", least(0.5, 1.3), 1, 0.26)); fill(w.solids, "patina", 0.95, 1, "nonzero"); line(w.walls, "steel", least(0.5, 1.7)); line(w.walls, "patina", least(0.2, 0.7), 1.35);
    };
    if (id.startsWith("floor/")) {
      const cx = (APPS.x0 + APPS.x1) / 2, cz = (APPS.z0 + APPS.z1) / 2, w = APPS.x1 - APPS.x0, d = APPS.z0 - APPS.z1; fill(slab(cx + 0.5, cz + 1.4, w + 1, d + 1, 1), "black", 1, 0.3); fill(slab(cx, cz + 0.7, w + 0.8, d + 0.8, 0.8), "rock", 0.8); const top = slab(cx, cz, w + 0.8, d + 0.8, 0.8); fill(top, "panel"); x.save(); x.clip(top); line(this.edge("tiles"), "cedar", least(0.05, 0.5), 1, 0.13); x.restore(); line(top, "cedar", least(0.3, 1.2), 0.9); this.lifts(x); return things(id);
    }
    const { city } = this, land = this.edge("land"), r = chance(11);
    // under it: the clouds it hangs over, and the rock that carries it
    for (let i = 0; i < 30; i++) {
      const a = i * 2.4 + r() * 0.5, k = 1.12 + (i % 5) * 0.2 + r() * 0.08, u = 2 + Math.cos(a) * 146 * k, v = 16 + Math.sin(a) * 84 * k, s = 5 + r() * 6, p = new Path2D(), puff = (dx, dy, t) => { p.moveTo(u + dx * s + t * s, v + dy * s); p.arc(u + dx * s, v + dy * s, t * s, 0, TAU); }; puff(-1.5, 0.1, 0.62); puff(-0.6, -0.4, 0.92); puff(0.5, -0.2, 1.05); puff(1.5, 0.15, 0.6); p.roundRect?.(u - 2.1 * s, v - 0.1 * s, 4.2 * s, 0.9 * s, 0.45 * s);
      off(1.4, 3.2, () => fill(p, "black", 1, 0.07, "nonzero")); fill(p, "cloud", 1, 0.4 + r() * 0.26, "nonzero");
    }
    off(3, 9, () => fill(land, "black", 1, 0.16)); off(0, 5.2, () => fill(land, "rock", 0.62)); off(0, 3, () => fill(land, "rock", 0.86)); off(0, 1.1, () => fill(land, "concrete", 0.96)); fill(land, "grass", 1.14);
    x.save(); x.clip(land, "evenodd"); for (let i = 0; i < 60; i++) { const u = -140 + r() * 284, v = -58 + r() * 142, s = 5 + r() * 12; x.globalAlpha = 0.09; x.fillStyle = css(i % 2 ? "leaf" : "lime", i % 2 ? 1.05 : 0.95); x.beginPath(); x.ellipse(u, v, s, s * 0.62, r() * 3, 0, TAU); x.fill(); } x.globalAlpha = 1;
    // the ways: their kerb, then themselves
    const [L0, L1, half, side] = city.road, mid = (L0 + L1) / 2, long = L1 - L0, ways = [slab(mid, ROAD, long, side * 2, 1.2), ...city.ways.map((w) => slab(...w)), this.edge("apron"), ...[...this.plots.values()].map((p) => slab(p.x, p.z + (p.z > ROAD ? -10.6 : 10.6), 3, 5))];
    for (const w of ways) line(w, "concrete", least(0.7, 1.2), 0.82); for (const w of ways) fill(w, "paving", 1.1); fill(slab(mid, ROAD, long, half * 2, 0.8), "road", 1.12);
    x.setLineDash([2.4, 3.6]); line(path([[[L0 + 2.8, ROAD], [L1 - 1, ROAD]]], false), "paper", least(0.2, 0.6), 1, 0.85); x.setLineDash([]); for (let i = 0; i < 9; i++) fill(slab(-14.8, ROAD - 3.9 + i * 0.98, 3.4, 0.5), "paper", 1, 0.95); x.restore();
    // the lookout runs out over the edge
    { const { x: a, from, to, w } = LOOKOUT, p = slab(a, (from + to) / 2, w, to - from, 0.4); off(1.2, 3.4, () => fill(p, "black", 1, 0.2)); fill(p, "paving", 1.12); line(p, "concrete", least(0.3, 0.8), 0.8); fill(slab(a, to - 3.75, 5.2, 5.7, 0.3), "sky", 1.05, 0.85); line(slab(a, to - 3.75, 5.2, 5.7, 0.3), "steel", least(0.12, 0.6), 1, 0.6); }
    // the terrace and its water
    fill(this.edge("deck"), "paving", 1.16); line(this.edge("deck"), "concrete", least(0.35, 0.9), 0.84); const pond = this.edge("pond"); line(pond, "rock", least(1.5, 2), 1.3); fill(pond, "sky", 0.92); x.save(); x.clip(pond); off(0.9, 1.4, () => line(pond, "water", 1.6, 1, 0.35)); x.globalAlpha = 0.5; x.strokeStyle = css("cloud"); x.lineWidth = least(0.16, 0.6); for (const [u, v, s] of [[48, 12, 2.6], [52, 16, 2], [48.6, 21, 2.3]]) { x.beginPath(); x.arc(u, v + s, s * 1.4, -2.1, -1.05); x.stroke(); } x.restore();
    // the plots: a house has a roof, and a free one is a line of dashes
    const taken = this.homes(); for (const p of this.plots.values()) { const at = slab(p.x, p.z, 18.4, 15.6, 0.7), home = taken.find((h) => h.x === p.x && h.z === p.z); if (!home) { fill(at, "lime", 1, 0.2); x.setLineDash([1.7, 1.3]); line(at, "lime", least(0.4, 1.2), 1.05); x.setLineDash([]); continue; } off(1, 1.9, () => fill(at, "black", 1, 0.28)); fill(at, "copper", 1.25); fill(slab(p.x, p.z - 3.9, 18.4, 7.8, 0.7), "copper", 1.5); line(at, "paper", least(0.35, 1), 1, 0.85); }
    // the house: it stands on the lawn, so its shade is long
    const house = this.edge("house"); off(1.3, 2.4, () => fill(house, "black", 1, 0.3)); fill(house, "panel", 1.02); x.save(); x.clip(house, "evenodd"); fill(this.edge("rug"), "stone", 1.25, 0.4); line(this.edge("tiles"), "cedar", least(0.05, 0.5), 1, 0.13);
    fill(slab((APPS.x0 + APPS.x1) / 2, (APPS.z0 + APPS.z1) / 2, APPS.x1 - APPS.x0, APPS.z0 - APPS.z1), "sky", 1.02, 0.42); const bowl = this.edge("bowl"); fill(bowl, "violet", 1.05, 0.34); off(0, 0, () => line(bowl, "violet", least(0.4, 1), 0.8, 0.4)); fill(this.edge("seats"), "violet", 0.72, 0.62);
    x.beginPath(); x.arc(...A, STAGE, 0, TAU); x.save(); x.clip(); x.fillStyle = css("birch", 1.02); x.fillRect(A[0] - 11, A[1] - 20, 40, 40); x.restore(); x.beginPath(); x.arc(...A, STAGE, -2.42, 2.42); x.closePath(); x.lineWidth = least(0.35, 1); x.strokeStyle = css("cedar"); x.stroke(); x.restore(); this.lifts(x);
    if (id === "loft") { x.save(); fill(house, "black", 1, 0.55); const loft = this.edge("loft"); off(1, 1.7, () => fill(loft, "black", 1, 0.4)); fill(loft, "panel", 1.06); x.restore(); things("loft"); line(loft, "cedar", least(0.3, 0.9), 0.9); } else things("city");
    off(0.8, 1.3, () => fill(this.edge("crowns"), "black", 1, 0.24)); fill(this.edge("crowns"), "leafDark", 1.12); fill(this.edge("lights"), "leaf", 1.22);
  }
  lifts(x) { const p = slab(CAB.x, CAB.z, CAB.w, CAB.w, 0.3); x.fillStyle = css("patina", 1.15); x.fill(p); }
  beyond(id) { return id.startsWith("floor/") ? css("patina", 0.62) : css("sky", 0.86); }      // what is past the edge: the sky, and under the island its shade

  /* The small map turns twenty times a second, so for it a storey is drawn once, on a sheet of its own, and again when something in it has moved */
  sheet(id, k) {
    const was = this.sheets?.get(id), v = this.stamp(id); if (was && was.v === v && was.k === k) return was; if (was && performance.now() - was.t < 1500) return was; const deep = id.startsWith("floor/"), b = deep ? box(FLOOR.x0 - 40, FLOOR.z0 - 40, FLOOR.x1 + 40, FLOOR.z1 + 40) : box(ISLAND.x0 - ROUND, ISLAND.z0 - ROUND, ISLAND.x1 + ROUND, ISLAND.z1 + ROUND);
    const c = was?.c || document.createElement("canvas"); c.width = Math.round((b.x1 - b.x0) * k); c.height = Math.round((b.z1 - b.z0) * k); const x = c.getContext("2d", { alpha: false }); x.setTransform(1, 0, 0, 1, 0, 0); x.fillStyle = this.beyond(id); x.fillRect(0, 0, c.width, c.height); x.setTransform(k, 0, 0, k, -b.x0 * k, -b.z0 * k); this.draw(x, id, k);
    const o = { c, b, k, v, t: performance.now() }; (this.sheets ||= new Map()).set(id, o); if (this.sheets.size > 2) this.sheets.delete([...this.sheets.keys()].find((n) => n !== id && n !== "city") ?? "city"); return o;
  }
}
