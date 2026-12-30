/* there.js — any other place of the Earth from near: its streets and houses (DGO-4694, msg 9269).

   The country below Sky City has a map of its own, measured and baked (land.js). Everywhere else the same engine draws what
   OpenStreetMap knows: the picture and the heights are the globe's (earth.py), the houses, roads and waters come as OpenMapTiles
   packs them, and are read here into the very outlines the country's tiles have. country.js decides when one is near enough. */
import { Land, chart } from "./land.js";

const FULL = 8192, SEA = 0, WATER = 1, WOOD = 2, GREEN = 3, FARM = 4, HOMES = 5, SAND = 6, WORKS = 7, ROCK = 8, STONE = 9;      // the kinds of ground, in the order of land.js' PAINT
const WAY = { motorway: 0, trunk: 1, primary: 2, secondary: 3, tertiary: 4, raceway: 4, minor: 5, busway: 7, service: 7, track: 8, path: 9 };
const COVER = { grass: GREEN, wood: WOOD, farmland: FARM, sand: SAND, rock: ROCK, wetland: GREEN }, USE = { residential: HOMES, commercial: WORKS, retail: WORKS, industrial: WORKS, railway: WORKS, garages: WORKS, bus_station: WORKS, cemetery: GREEN, pitch: GREEN, playground: GREEN, track: GREEN, zoo: GREEN, theme_park: GREEN, stadium: WORKS };
const PLACE = { city: [5, 2e6], town: [4, 60000], village: [3, 9000], suburb: [2, 5000], quarter: [2, 2500], neighbourhood: [1, 900], hamlet: [1, 500], island: [2, 3000] };

// ── a vector tile, as Mapbox' specification says it: only what is asked for is read ──
export function layers(buf, wanted) {
  const b = new Uint8Array(buf), view = new DataView(b.buffer, b.byteOffset, b.byteLength), words = new TextDecoder(), out = {}; let at = 0;
  const num = () => { let v = 0, k = 1, c; do { if (at >= b.length) throw new Error("a tile that is cut short"); c = b[at++]; v += (c & 127) * k; k *= 128; } while (c > 127); return v; };
  const each = (end, f) => { while (at < end) { const t = num(), w = t & 7, n = t >>> 3; if (w === 2) { const e = num() + at; if (e > b.length) throw new Error("a tile that is cut short"); f(n, e); at = e; } else if (w === 0) f(n, num()); else if (w === 5) { f(n, at); at += 4; } else if (w === 1) { f(n, at); at += 8; } else throw new Error("no vector tile"); } };
  const text = (e) => words.decode(b.subarray(at, e)), list = (e) => { const a = []; while (at < e) a.push(num()); return a; };
  each(b.length, (n, e) => {
    if (n !== 3) return; const from = at, keys = [], values = [], heads = []; let name = "", extent = 4096; each(e, (m, v) => { if (m === 1) name = text(v); else if (m === 5) extent = v; }); if (!wanted.includes(name)) return; at = from;
    each(e, (m, v) => { if (m === 2) heads.push([at, v]); else if (m === 3) keys.push(text(v)); else if (m === 4) { let is = null; each(v, (k, q) => { is = k === 1 ? text(q) : k === 2 ? view.getFloat32(q, true) : k === 3 ? view.getFloat64(q, true) : k === 6 ? (q % 2 ? -(q + 1) / 2 : q / 2) : k === 7 ? !!q : q; }); values.push(is); } });
    out[name] = heads.map(([a, z]) => { const f = { kind: 0, tags: {}, lines: [] }; at = a; each(z, (m, v) => { if (m === 3) f.kind = v; else if (m === 2) { const t = list(v); for (let i = 0; i + 1 < t.length; i += 2) f.tags[keys[t[i]]] = values[t[i + 1]]; } else if (m === 4) f.lines = drawn(list(v), FULL / extent); }); return f; });
  });
  return out;
}
function drawn(g, k) { const out = []; let x = 0, y = 0, line = null; for (let i = 0; i < g.length;) { const c = g[i] & 7, n = g[i++] >>> 3; if (c === 7) continue; for (let j = 0; j < n; j++) { const a = g[i++], b = g[i++]; x += a % 2 ? -(a + 1) / 2 : a / 2; y += b % 2 ? -(b + 1) / 2 : b / 2; if (c === 1) out.push(line = []); line.push([Math.round(x * k), Math.round(y * k)]); } } return out; }

const area = (r) => { let s = 0; for (let i = 0, j = r.length - 1; i < r.length; j = i++) s += r[j][0] * r[i][1] - r[i][0] * r[j][1]; return s / 2; };
// a shape and its holes as one line: from the shape in to a hole, round it, and back by the same way
function pierced(ring, hole, close) {
  let a = 0, b = 0, best = 1e18; if (close) ring.forEach((p, i) => hole.forEach((q, j) => { const d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2; if (d < best) { best = d; a = i; b = j; } }));
  return [...ring.slice(0, a + 1), ...hole.slice(b), ...hole.slice(0, b + 1), ...ring.slice(a)];
}
function shapes(lines, close) { const out = []; for (const r of lines) { if (r.length < 3) continue; const s = area(r); if (s > 0 || !out.length) out.push(s > 0 ? r : [...r].reverse()); else if (s < 0) out[out.length - 1] = pierced(out[out.length - 1], r, close); } return out; }
// what goes over the edge of the tile is the next one's
function cut(ring) {
  let r = ring; for (const [i, lim, s] of [[0, 0, 1], [0, FULL, -1], [1, 0, 1], [1, FULL, -1]]) { const out = [], ok = (p) => (p[i] - lim) * s >= 0; for (let k = 0; k < r.length; k++) { const a = r[k], b = r[(k + 1) % r.length], A = ok(a), B = ok(b); if (A) out.push(a); if (A !== B) { const t = (lim - a[i]) / (b[i] - a[i]); out.push([0, 1].map((q) => (q === i ? lim : Math.round(a[q] + (b[q] - a[q]) * t)))); } } r = out; if (r.length < 3) return null; } return r;
}
// a house whose height nobody wrote: by the ground it stands on (m²), and never two neighbours exactly alike
const guess = (m2, seed) => (m2 < 45 ? 3.2 : m2 < 170 ? 6.4 : m2 < 420 ? 9.6 : m2 < 2200 ? 14 : 9) * (0.86 + 0.28 * seed);

/** a tile of OpenMapTiles → what land.js draws: {built, roads, land}, and the names on it. `metre`: how many metres the tile is wide */
export function town(buf, metre) {
  const L = layers(buf, ["building", "transportation", "landcover", "landuse", "water", "aeroway", "place"]), k = (metre / FULL) ** 2, homes = [], ways = [], ground = [];
  const put = (kind, f) => { if (kind !== undefined && f.kind === 3) for (const r of shapes(f.lines)) ground.push([kind, r]); };
  for (const f of L.landcover || []) put(COVER[f.tags.class], f); for (const f of L.landuse || []) put(USE[f.tags.class], f); ground.sort((a, b) => (a[0] === HOMES ? 0 : 1) - (b[0] === HOMES ? 0 : 1)); for (const f of L.aeroway || []) { put(WORKS, f); if (f.kind === 2 && (f.tags.class === "runway" || f.tags.class === "taxiway")) for (const r of f.lines) ways.push([f.tags.class === "runway" ? 0 : 4, r]); } for (const f of L.water || []) if (f.tags.brunnel !== "tunnel") put(f.tags.class === "ocean" ? SEA : WATER, f);
  for (const f of L.transportation || []) { const { class: c, brunnel } = f.tags; if (brunnel === "tunnel") continue; if (f.kind === 3) { put(STONE, f); continue; } const w = f.tags.subclass === "pedestrian" ? 6 : WAY[c]; if (w !== undefined && f.kind === 2) for (const r of f.lines) if (r.length > 1) ways.push([w, r]); }
  for (const f of L.building || []) {
    if (f.kind !== 3 || f.tags.hide_3d) continue; const known = Number(f.tags.render_height); if (f.tags.render_height !== undefined && known < 1) continue; const sure = known > 0 && known !== 5;      // five is what the maker writes when nobody knows
    for (let r of shapes(f.lines, true)) {
      let x0 = 1e9, z0 = 1e9, x1 = -1e9, z1 = -1e9; for (const [x, z] of r) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); z0 = Math.min(z0, z); z1 = Math.max(z1, z); } if (x0 > FULL || z0 > FULL || x1 < 0 || z1 < 0) continue;
      if (x0 < 0 || z0 < 0 || x1 > FULL || z1 > FULL) { if (x0 <= -90 || z0 <= -90 || x1 >= FULL + 90 || z1 >= FULL + 90) { r = cut(r); if (!r) continue; } else { const cx = (x0 + x1) / 2, cz = (z0 + z1) / 2; if (cx < 0 || cz < 0 || cx >= FULL || cz >= FULL) continue; } }      // on the edge a house is in both tiles, and one of them draws it
      const m2 = Math.abs(area(r)) * k; if (m2 < 4) continue; const seed = Math.abs(Math.sin(r[0][0] * 12.98 + r[0][1] * 78.2) * 43758.5) % 1, h = sure ? known : guess(m2, seed); homes.push([Math.round(h * 10) * (sure ? 1 : -1), r, m2 * h]);
    }
  }
  homes.sort((a, b) => b[2] - a[2]);
  const names = (L.place || []).filter((f) => PLACE[f.tags.class] && f.lines[0]).map(({ tags: t, lines }) => { const [kind, people] = PLACE[t.class], en = t["name:en"] || t["name:latin"] || t.name; return { he: t["name:he"] || en, en, kind, people: people / (Number(t.rank) || 1), at: lines[0][0] }; }).filter((p) => p.en);
  const pack = (rows) => { const n = rows.length, head = new Int16Array(n), many = new Int16Array(n), pts = new Int16Array(rows.reduce((s, r) => s + r[1].length, 0) * 2); let p = 0; rows.forEach(([h, r], i) => { head[i] = h; many[i] = r.length; for (const [x, z] of r) { pts[p++] = x; pts[p++] = z; } }); return { n, head, many, pts }; };
  return { built: pack(homes), roads: pack(ways), land: pack(ground), names };
}

// ── the heights of a picture of 512 × 512 as land.js counts them: 65 × 65 points, the edges included, in decimetres ──
export function heights(px, x0 = 0, y0 = 0, w = 512) {
  const at = (i, j) => { const o = (Math.max(0, Math.min(511, j)) * 512 + Math.max(0, Math.min(511, i))) * 4; return px[o] * 256 + px[o + 1] + px[o + 2] / 256 - 32768; }, line = (f, p) => (p < 1 ? 1.5 * f(0) - 0.5 * f(1) : p > 511 ? 1.5 * f(511) - 0.5 * f(510) : (f(p - 1) + f(p)) / 2), a = new Float32Array(65 * 65), s = w / 64;      // a point of the ground lies between two of the picture's
  for (let j = 0; j < 65; j++) for (let i = 0; i < 65; i++) a[j * 65 + i] = 10 * line((q) => line((p) => at(p, q), x0 + i * s), y0 + j * s); return a;
}

export class There extends Land {
  constructor(o, lon, lat) { super({ ...o, map: chart([lon, lat]) }); this.abroad = true; this.home.kept = null; /* his home is kept in the country's own metres */ this.pictures = new Map(); this.told = new Map(); this.zero = [lon, lat]; const d = 0.55 / Math.max(0.2, Math.cos(lat * Math.PI / 180)); this.about = { box: [Math.max(-180, lon - d), Math.max(-84, lat - 0.55), Math.min(179.999, lon + d), Math.min(84, lat + 0.55)] }; this.places = []; this.top = 9; this.fine = 12; this.ready = true; }
  async open() { return true; }
  async ask1(path, how) { for (let again = 0; ; again++) { try { const r = await fetch(this.root + path, { credentials: "same-origin" }); if (r.status === 204) return null; if (!r.ok) throw new Error(r.status); return await how(r); } catch (e) { if (again > 2) throw e; await new Promise((ok) => setTimeout(ok, 700 * (again + 1))); } } }
  bring(layer, z, x, y) { return layer === "ground" ? this.ask1(`earth/photo/${z}/${x}/${y}.webp`, async (r) => createImageBitmap(await r.blob())) : this.ask1(`earth/town/${z}/${x}/${y}.pbf`, async (r) => town(await r.arrayBuffer(), this.map.side(z))).then((t) => { if (t && t.names.length) this.hear(z, x, y, t.names); return t; }); }
  hear(z, x, y, names) { const k = `${z}/${x}/${y}`; if (this.told.has(k)) return; this.told.set(k, 1); const [cx, cz] = this.map.corner(z, x, y), s = this.map.side(z) / FULL; for (const p of names) { const q = { ...p, x: cx + p.at[0] * s, z: cz + p.at[1] * s, weight: p.people + p.kind * 6000 }; if (!this.places.some((o) => o.en === q.en && Math.hypot(o.x - q.x, o.z - q.z) < 4000)) this.places.push(q); } this.places.sort((a, b) => b.weight - a.weight); }
  picture(z, x, y) { const k = `${z}/${x}/${y}`; let p = this.pictures.get(k); if (!p) { p = this.ask1(`earth/high/${k}.webp`, async (r) => { const b = await createImageBitmap(await r.blob(), { colorSpaceConversion: "none", premultiplyAlpha: "none" }), c = document.createElement("canvas"); c.width = c.height = 512; const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(b, 0, 0, 512, 512); b.close(); return g.getImageData(0, 0, 512, 512).data; }); p.catch(() => this.pictures.delete(k)); this.pictures.set(k, p); if (this.pictures.size > 12) this.pictures.delete(this.pictures.keys().next().value); } return p; }
  dem(z, x, y) { const k = `${z}/${x}/${y}`; let d = this.dems.get(k); if (!d) { d = { a: null, p: null }; const s = Math.max(0, z - 12), w = 512 >> s; d.p = this.picture(z - s, x >> s, y >> s).then((px) => (d.a = px ? heights(px, (x & ((1 << s) - 1)) * w, (y & ((1 << s) - 1)) * w, w) : new Float32Array(65 * 65))); d.p.catch(() => this.dems.delete(k)); this.dems.set(k, d); } return d; }
  zoom(by) { super.zoom(by); if (by < 1) this.lean *= by ** 0.8; }                    // the globe is looked at from above; the nearer the ground, the more one looks along it
  keep() { const far = Math.hypot(this.at.x, this.at.z), most = this.map.C / 900; this.edge = far > most; if (far > most * 1.2) { this.at.x *= most * 1.2 / far; this.at.z *= most * 1.2 / far; } }      // the flat map is true for some forty kilometres round; beyond them the globe takes him on (country.js)
  stands() { const { C, HX, HY } = this.map, k = `14/${Math.floor((this.at.x / C + HX) * 16384)}/${Math.floor((this.at.z / C + HY) * 16384)}`, n = this.nodes.get(k); return !!(n && n.mesh) || [...(this.seen || [])].some((q) => q.z >= 12 && this.at.x >= q.cx && this.at.x <= q.cx + q.s && this.at.z >= q.cz && this.at.z <= q.cz + q.s); }
  free() { this.on = false; this.home.leave(); for (const n of [...this.nodes.values()]) this.drop(n); this.line = []; this.built = []; for (const e of this.names) e.remove(); this.names = []; this.stone.dispose(); }
}
