/* leave.js — the two doors at the ends of the rest hall's upper walk (DGO-4668, the owner's walk of 28.12: «נגיד אם אני מוחק מישהו אז
   פשוט רואים אותו קם ויוצא»). Whoever's conversation is deleted gets up, goes to the north door, out on a plank over the edge of the
   island, and jumps. Whoever is put in the archive goes in at the south door: a room of shelves, a box for each, and a touch on a box is
   his card, with the way out of the archive. Who is where is the server's (`left` and `boxed` of /api/world, /api/boxes); nothing here
   is decided. Not in hall.js, whose light is computed ahead: the doors are cut out of its wall as it is drawn. */
import * as THREE from "three";
import { Heap, canvas, col, css, sign } from "./kit.js";
import { A, RW } from "./hall.js";
import { onward } from "./pause.js";

const W = 1.12, WALK = 37.2, AISLES = [-0.72, -0.3, 0.13, 0.47, 0.86], AT = 0.9, HALF = 0.6, TALL = 2.2, FACE = "Heebo, Assistant, system-ui, sans-serif";      // the hall's: where its rows end, its upper walk, its aisles
const on = (r, a) => [A[0] + r * Math.cos(a), A[1] + r * Math.sin(a)];
const gate = (side) => {                                       // the wall runs from the walk's end to the hall's back; `t` along it, `n` out of the hall
  const p = on(RW - 0.3, side * W), q = [A[0] - 14, A[1] + side * 26], L = Math.hypot(q[0] - p[0], q[1] - p[1]), t = [(q[0] - p[0]) / L, (q[1] - p[1]) / L], n = [-t[1] * side, t[0] * side].map((v) => -v), d = [p[0] + t[0] * AT, p[1] + t[1] * AT];
  return { p, q, t, n, d, ry: Math.atan2(-t[1], t[0]), to: (s, o) => [d[0] + t[0] * s + n[0] * o, d[1] + t[1] * s + n[1] * o], of: (x, z) => [(x - d[0]) * t[0] + (z - d[1]) * t[1], (x - d[0]) * n[0] + (z - d[1]) * n[1]] };
};
export const CLIFF = gate(-1), ARCHIVE = gate(1), PLANK = 13.4;                                    // the edge of the island is 10.3 m out of the north door
export const ROOM = { s0: -3.1, s1: 3.7, o0: 0.3, o1: 7.9, top: 2.9 }, BOX = [0.38, 0.27, 0.34], ROWS = 5, STEP = [0.45, 0.42];
const LOW = 0.06, mid = (ROOM.s0 + ROOM.s1) / 2;

// a place on the shelves for each box: the wall before you as you come in, the middle of it and the height of the eyes first
export const SLOTS = (() => {
  const out = [], far = ROOM.o1 - 0.32, put = (s, o, turn, k) => { for (let r = 0; r < ROWS; r++) out.push({ s, o, turn, y: 0.14 + r * STEP[1], w: k + Math.abs(r - 2.6) * 1.1 }); };
  for (let i = 0; i < 13; i++) put(mid + (i - 6) * STEP[0], far, 0, Math.abs(i - 6) * 0.8);
  for (const side of [-1, 1]) for (let i = 0; i < 13; i++) put(side < 0 ? ROOM.s0 + 0.32 : ROOM.s1 - 0.32, far - 0.75 - i * STEP[0], side, 8 + i * 0.8);
  return out.sort((a, b) => a.w - b.w);
})();

// the walls that stand there are not drawn where the doors are
export function cut(m) {
  const old = m.onBeforeCompile, key = m.customProgramCacheKey, name = old ? key.call(m) : "", v = (g) => `vec4(${[...g.d, ...g.t].map((x) => x.toFixed(4)).join(", ")}), vec2(${g.n.map((x) => x.toFixed(4)).join(", ")})`;
  m.customProgramCacheKey = () => name + "-gates";
  m.onBeforeCompile = (s, r) => {
    if (old) old.call(m, s, r);
    s.vertexShader = s.vertexShader.replace("void main() {", "varying vec3 gateAt;\nvoid main() {").replace("#include <project_vertex>", "#include <project_vertex>\ngateAt = (modelMatrix * vec4(transformed, 1.0)).xyz;");
    s.fragmentShader = s.fragmentShader.replace("void main() {", `varying vec3 gateAt;\nbool gate(vec4 g, vec2 n) { vec2 d = gateAt.xz - g.xy; float s = dot(d, g.zw), o = dot(d, n); return abs(s) < ${HALF.toFixed(2)} && o > -0.08 && o < 0.5 && gateAt.y > 0.0 && gateAt.y < ${TALL.toFixed(2)}; }\nvoid main() {\nif (gate(${v(CLIFF)}) || gate(${v(ARCHIVE)})) discard;`);
  };
  m.needsUpdate = true; return m;
}

// the archive has one light of its own: half of it stands inside the grid of the hall's light, and there a wall would change its colour in its middle
const alone = (m) => {
  const c = m.clone(), chunk = THREE.ShaderChunk.lights_fragment_begin.replace("probeGrid = UNROLLED_LOOP_INDEX", "probeGrid = - 1"); c.name = m.name; c.customProgramCacheKey = () => m.customProgramCacheKey() + "-alone";
  c.onBeforeCompile = (s, r) => { m.onBeforeCompile(s, r); s.fragmentShader = s.fragmentShader.replace("#include <lights_fragment_begin>", chunk).replace("#include <lights_fragment_maps>", "#include <lights_fragment_maps>\nirradiance *= 1.3;"); }; return c;
};

const OPENED = () => performance.timeOrigin + (performance.getEntriesByName?.("asked")[0]?.startTime || 0);      // when this page first saw the world

// along the upper walk, from one angle to the end where the door is, and to the spot before it
export function along(from, g) { const end = Math.atan2(g.d[1] - A[1], g.d[0] - A[0]), to = Math.sign(end) * (Math.abs(end) - 0.045), n = Math.max(1, Math.ceil(Math.abs(to - from) / 0.12)); return [...[...Array(n + 1)].map((_, i) => [...on(WALK, from + (to - from) * i / n), 0]), [...g.to(0, -0.42), 0]]; }
// from a seat of the hall: along his row to an aisle, and up its steps
export function up(s) { const r = Math.hypot(s.x - A[0], s.z - A[1]) - 0.36, a = AISLES.reduce((b, k) => (Math.abs(k - s.a) < Math.abs(b - s.a) ? k : b)), n = Math.max(1, Math.ceil(Math.abs(a - s.a) / 0.1)); return { a, path: [...[...Array(n + 1)].map((_, i) => [...on(r, s.a + (a - s.a) * i / n), s.y]), [...on(WALK, a), 0]] }; }

export class Leave {
  constructor({ H, ground, crew, pause, T, HE, calm = false, ROOT = "", light = () => {}, card, ask }) {
    const { mats } = H;
    const board = (k, name) => Object.assign(new THREE.MeshStandardMaterial({ color: col("birch", k), roughness: 0.95 }), { name });
    Object.assign(this, { H, crew, pause, gone: new Map(), mats: { ...mats, card: board(0.74, "card"), lid: board(0.62, "lid") }, T, HE, calm, ROOT, light, shut: card, ask, rev: -1, root: new THREE.Group(), roof: new THREE.Group(), seen: new Set(), falling: [], leaves: [], boxes: [], going: new Set() });
    this.room = { ...this.mats }; for (const k of ["panel", "walnut", "timber", "steel", "soffit", "card", "lid"]) this.room[k] = alone(this.mats[k]);
    for (const k of ["slats", "concrete"]) cut(mats[k]); this.open(ground); this.build(ground); H.root.add(this.root); H.roof.add(this.roof); light();
  }
  // the hall's own wall lets one through at the doors
  open(ground) {
    for (const g of [CLIFF, ARCHIVE]) {
      const w = ground.walls.find((w) => { const d = (x, z, p) => Math.hypot(x - p[0], z - p[1]); return (d(w.ax, w.az, g.p) < 0.4 && d(w.bx, w.bz, g.q) < 0.4) || (d(w.bx, w.bz, g.p) < 0.4 && d(w.ax, w.az, g.q) < 0.4); }); if (!w) continue;
      ground.drop([w]); ground.wall(g.p, g.to(-HALF, 0), w.y0, w.y1, 0.05); ground.wall(g.to(HALF, 0), g.q, w.y0, w.y1, w.r); ground.floor((x, z) => { const [s, o] = g.of(x, z); return Math.abs(s) < HALF && Math.abs(o) < 0.7 ? 0 : null; });
    }
  }
  build(ground) {
    const h = new Heap(this.mats), room = new Heap(this.room), roof = new Heap(this.room), { s0, s1, o0, o1, top } = ROOM, put = (H, g, m, s, y, o, w, hh, d) => { const [x, z] = g.to(s, o); H.box(m, x, y, z, w, hh, d, g.ry); };
    for (const [g, words] of [[CLIFF, this.T("מחיקה", "Deleted")], [ARCHIVE, this.T("ארכיון", "Archive")]]) {
      for (const s of [-1, 1]) put(h, g, "birch", s * (HALF + 0.03), 0, 0.17, 0.06, TALL + 0.06, 0.46); put(h, g, "birch", 0, TALL, 0.17, HALF * 2, 0.06, 0.46); put(h, g, "walnut", 0, 0, 0.17, HALF * 2, g === CLIFF ? 0.012 : LOW, 0.5);
      const hinge = new THREE.Group(), leaf = new Heap(this.mats), [x, z] = g.to(-HALF + 0.02, 0.02); leaf.box("birch", HALF - 0.02, 0.015, 0, HALF * 2 - 0.05, TALL - 0.03, 0.05); for (const o of [-1, 1]) { leaf.box("steel", HALF * 2 - 0.16, 1.02, o * 0.055, 0.12, 0.022, 0.02); leaf.box("steel", HALF * 2 - 0.105, 0.97, o * 0.034, 0.045, 0.12, 0.02); }
      hinge.add(leaf.done()); hinge.position.set(x, 0, z); hinge.rotation.y = g.ry; this.root.add(hinge); this.leaves.push({ g, hinge, k: 0, sign: g === CLIFF ? -1 : 1 });
      const m = sign([words], { w: 1.1, h: 0.3, px: 200, back: g === CLIFF ? "black" : "olive", dir: this.HE ? "rtl" : "ltr" }), [mx, mz] = g.to(0, -0.045); m.position.set(mx, TALL + 0.32, mz); m.rotation.y = Math.atan2(-g.n[0], -g.n[1]); this.root.add(m);
    }
    // ── the plank ──
    const C = CLIFF, P = (m, s, y, o, w, hh, d) => put(h, C, m, s, y, o, w, hh, d); for (let i = 0; i < 48; i++) P(i % 3 ? "timber" : "birch", 0, 0.0, 0.42 + (i + 0.5) * (PLANK - 0.42) / 48, 1.5, 0.05, (PLANK - 0.42) / 48 - 0.012); for (const s of [-0.6, 0.6]) P("steel", s, -0.16, PLANK / 2 + 0.2, 0.1, 0.16, PLANK - 0.4);
    for (const s of [-0.79, 0.79]) { for (let o = 0.9; o < PLANK - 1.6; o += 1.42) P("steel", s, 0, o, 0.035, 1.02, 0.035); const a = C.to(s, 0.9), b = C.to(s, PLANK - 2.2); h.beam("timber", [a[0], 1.03, a[1]], [b[0], 1.03, b[1]], 0.07, 0.045); for (const y of [0.35, 0.68]) h.tube("steel", [a[0], y, a[1]], [b[0], y, b[1]], 0.008, 6); ground.wall(a, b, -1, 2, 0.04); }
    ground.floor((x, z) => { const [s, o] = C.of(x, z); return Math.abs(s) < 0.74 && o > 0.2 && o < PLANK - 0.25 ? 0.05 : null; });
    // ── the archive ──
    const R = (m, s, y, o, w, hh, d) => put(room, ARCHIVE, m, s, y, o, w, hh, d), wide = s1 - s0, deep = o1 - o0, om = (o0 + o1) / 2;
    R("walnut", mid, LOW - 0.04, om, wide, 0.04, deep);      // higher than the hall's floor, whose own light (light.js) is read off a picture below 5 cm
    for (const [m, off, th] of [["panel", 0, 0.05], ["concrete", 0.11, 0.16]]) { R(m, mid, 0, o1 + off, wide + off * 2 + th, top + 0.1, th); for (const s of [s0 - off, s1 + off]) R(m, s, 0, om + off / 2, th, top + 0.1, deep + off); }
    for (const [a, b] of [[s0, -HALF - 0.06], [HALF + 0.06, s1]]) { R("panel", (a + b) / 2, 0, o0 + 0.13, b - a, top + 0.1, 0.05); R("concrete", (a + b) / 2, 0, o0 + 0.03, b - a, top + 0.1, 0.12); } R("panel", 0, TALL + 0.06, o0 + 0.13, HALF * 2 + 0.12, top - TALL, 0.05);
    const c = [[s0, o0], [s1, o0], [s1, o1], [s0, o1]].map(([s, o]) => ARCHIVE.to(s, o)); ground.line([ARCHIVE.to(-HALF, o0 + 0.1), c[0], c[3], c[2], c[1], ARCHIVE.to(HALF, o0 + 0.1)], -1, 4, 0.08); ground.floor((x, z) => { const [s, o] = ARCHIVE.of(x, z); return s > s0 && s < s1 && o > o0 - 0.1 && o < o1 ? LOW : null; });
    const Rf = (m, s, y, o, w, hh, d) => put(roof, ARCHIVE, m, s, y, o, w, hh, d); Rf("soffit", mid, top, om, wide, 0.04, deep); Rf("white", mid, top + 0.1, om, wide + 0.6, 0.14, deep + 0.3); for (const s of [-1.7, 0, 1.7]) Rf("glow", mid + s, top - 0.035, om, 0.09, 0.03, deep - 2.2);
    // the shelves: boards and posts, on three walls
    const far = o1 - 0.32, long = 13 * STEP[0]; for (let r = 0; r <= ROWS; r++) { const y = 0.1 + r * STEP[1]; R("timber", mid, y, far, long + 0.12, 0.03, 0.42); for (const s of [s0 + 0.32, s1 - 0.32]) R("timber", s, y, far - 0.75 - 6 * STEP[0], 0.42, 0.03, long + 0.12); }
    for (let i = 0; i <= 13; i += i === 12 ? 1 : 3) for (const d of [-0.19, 0.19]) { const k = (i - 6.5) * STEP[0]; R("steel", mid + k, 0, far + d, 0.025, 0.1 + ROWS * STEP[1] + 0.05, 0.025); for (const s of [s0 + 0.32, s1 - 0.32]) R("steel", s + d, 0, far - 0.75 - 6 * STEP[0] + k, 0.025, 0.1 + ROWS * STEP[1] + 0.05, 0.025); }
    for (const [x, z, w, d] of [[mid, far, long, 0.44], [s0 + 0.32, far - 0.75 - 6 * STEP[0], 0.44, long], [s1 - 0.32, far - 0.75 - 6 * STEP[0], 0.44, long]]) ground.block(...ARCHIVE.to(x, z), w, d, -1, 3, ARCHIVE.ry);
    this.root.add(h.done(), room.done()); this.roof.add(roof.done());
    this.count = null; this.more(0);
  }
  more(n) {                                                   // those who have no place on the shelves are said on a board
    if (this.count) { this.root.remove(this.count); this.count.material.map.dispose(); this.count.material.dispose(); this.count.geometry.dispose(); this.count = null; } if (n <= 0) return;
    const [x, z] = ARCHIVE.to(mid, ROOM.o1 - 0.05), m = sign([this.T(`ועוד ${n.toLocaleString("he-IL")}`, `and ${n.toLocaleString("en-US")} more`)], { w: 1.4, h: 0.3, px: 180, back: "olive", dir: this.HE ? "rtl" : "ltr" }); m.position.set(x, 2.55, z); m.rotation.y = Math.atan2(-ARCHIVE.n[0], -ARCHIVE.n[1]); this.root.add(this.count = m);
  }

  // ── the boxes: [[id, title, when, kind], …], the last to come first ────────
  fill(list) {
    const key = JSON.stringify(list); if (key === this.key) return false; this.key = key; if (this.shelf) { this.root.remove(this.shelf); this.shelf.traverse((o) => { if (o.isMesh) o.geometry.dispose(); }); this.page.t.dispose(); this.ink.dispose(); this.shelf = null; }
    this.boxes = list.slice(0, SLOTS.length); this.more(list.length - this.boxes.length); const n = this.boxes.length; if (!n) return true;
    const cols = Math.min(10, n), rows = Math.ceil(n / cols), CW = 200, CH = 104, [c, x] = canvas(cols * CW, rows * CH), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; this.page = { c, x, t }; this.ink = alone(new THREE.MeshStandardMaterial({ map: t, roughness: 0.9 }));
    const [w, hh, d] = BOX, h = new Heap(this.room), p = [], u = [], nn = [], ry = ARCHIVE.ry;
    this.boxes.forEach(([, title, when], i) => {
      const k = SLOTS[i], [bx, bz] = ARCHIVE.to(k.s, k.o), out = k.turn ? [ARCHIVE.t[0] * -k.turn, ARCHIVE.t[1] * -k.turn] : [-ARCHIVE.n[0], -ARCHIVE.n[1]], side = [out[1], -out[0]], turn = Math.atan2(out[0], out[1]) + Math.sin(i * 7) * 0.03;      // `out`: where its front looks
      h.box("card", bx, k.y, bz, w, hh, d, turn); h.box("lid", bx, k.y + hh - 0.06, bz, w + 0.014, 0.066, d + 0.014, turn);
      const lw = 0.29, lh = 0.151, f = d / 2 + 0.009, at = (a, b) => [bx + out[0] * f + side[0] * a * lw, k.y + 0.1 + b * lh, bz + out[1] * f + side[1] * a * lw], C = i % cols, R = Math.floor(i / cols);
      for (const [a, b] of [[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]]) { p.push(...at(a, b)); u.push((C + a + 0.5) / cols, 1 - (R + 0.5 - b) / rows); nn.push(out[0], 0, out[1]); }
      const X = C * CW, Y = R * CH; x.fillStyle = css("paper"); x.fillRect(X, Y, CW, CH); x.fillStyle = css("olive"); x.fillRect(X, Y, CW, 7); x.fillStyle = css("black"); x.direction = this.HE ? "rtl" : "ltr"; x.textAlign = this.HE ? "right" : "left"; const sx = this.HE ? X + CW - 9 : X + 9; x.font = `600 23px ${FACE}`; this.words(x, title || this.T("שיחה", "A conversation"), CW - 18, 2).forEach((l, j) => x.fillText(l, sx, Y + 34 + j * 26)); x.fillStyle = css("bark"); x.font = `500 18px ${FACE}`; const day = String(when || "").slice(0, 10).split("-").reverse().map(Number).join("."); if (/^\d+\.\d+\.\d+$/.test(day)) x.fillText(day, sx, Y + 94);
    });
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(u, 2)); g.setAttribute("normal", new THREE.Float32BufferAttribute(nn, 3)); this.label = new THREE.Mesh(g, this.ink); t.needsUpdate = true;
    this.shelf = new THREE.Group(); this.shelf.add(h.done(), this.label); this.root.add(this.shelf); return true;
  }
  card(a) {                                                   // whose card is open: one in a box has a button of his own
    const b = this.button || (this.button = Object.assign(document.createElement("button"), { id: "card-out", className: "btn", type: "button", textContent: this.T("להוציא מהארכיון", "Take out of the archive"), onclick: () => this.release(this.shown) })); if (!b.isConnected) document.getElementById("card-open").after(b); this.shown = a; b.hidden = !a?.boxed;
  }
  async look(w) {                                             // what is written on the boxes is asked for only when it changed
    if (w.boxed_rev === undefined || this.rev === w.boxed_rev) return; const was = this.rev; this.rev = w.boxed_rev;
    try { const r = await fetch(this.ROOT + "api/boxes", { credentials: "same-origin", cache: "no-store" }), d = await r.json(); if (!r.ok || !d.ok) throw new Error(d.detail || r.status); if (this.fill(d.boxes)) this.light(); } catch (e) { this.rev = was; console.warn("boxes:", e.message); }
  }
  // out of the archive: he comes out of its door and sits down in the hall
  async release(a) {
    const button = this.button, line = document.getElementById("card-said"); if (!a || !a.boxed) return; button.disabled = true; line.textContent = this.T("מוציא מהארכיון…", "Taking him out…"); let said = "";
    try { const r = await fetch(this.ROOT + "api/out", { method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" }, body: JSON.stringify({ id: a.gone.id }) }), d = await r.json().catch(() => ({})); if (!r.ok || !d.ok) said = /its app/.test(d.detail) ? this.T("היישום שלו עוד לא יודע להוציא מהארכיון.", "His app cannot take him out of the archive yet.") : /not in the archive/.test(d.detail) ? this.T("הוא כבר לא בארכיון.", "He is not in the archive any more.") : this.T("לא יצא עכשיו. אפשר לנסות שוב בעוד רגע.", "It did not work now. Try again in a moment."); } catch { said = this.T("אין תשובה מעזריה כרגע.", "Azaria does not answer now."); }
    button.disabled = false; if (this.shown !== a) return; if (said) line.textContent = said; else { this.shut(null); this.ask(); }
  }
  words(x, text, w, most) { const out = []; let row = ""; for (const k of String(text).split(/\s+/)) { const next = row ? row + " " + k : k; if (row && x.measureText(next).width > w) { out.push(row); row = k; } else row = next; } if (row) out.push(row); if (out.length > most) { out.length = most; out[most - 1] += "…"; } return out; }
  hit(ray) {                                                  // → { far, id, title, at }: the box that is touched
    if (!this.shelf) return null; let best = null; const o = ray.ray.origin, box = new THREE.Box3(), at = new THREE.Vector3(); const [s0, o0] = ARCHIVE.of(o.x, o.z), d = ray.ray.direction, k = (0.2 - o0) / (d.x * ARCHIVE.n[0] + d.z * ARCHIVE.n[1]), s1 = s0 + k * (d.x * ARCHIVE.t[0] + d.z * ARCHIVE.t[1]), y1 = o.y + k * d.y;
    if (o0 < -14 || (o0 < 0.3 && !(k > 0 && Math.abs(s1) < HALF && y1 > 0 && y1 < TALL && this.leaves[1].k > 0.5)) || s0 < ROOM.s0 && o0 > 0.3 || s0 > ROOM.s1 && o0 > 0.3 || o0 > ROOM.o1) return null;      // from in the room, or through its open door
    this.boxes.forEach(([id, title, when], i) => { const k = SLOTS[i], [x, z] = ARCHIVE.to(k.s, k.o), r = 0.25; box.min.set(x - r, k.y, z - r); box.max.set(x + r, k.y + BOX[1] + 0.02, z + r); if (ray.ray.intersectBox(box, at)) { const far = at.distanceTo(o); if (!best || far < best.far) best = { far, id, title, at: when, state: this.T("בארכיון", "In the archive") }; } });
    return best;
  }

  // ── who goes ───────────────────────────────────────────────────────────────
  // a new reading of the world: whoever sat on the sofas is on his way; one at a desk goes when his desk is taken (`out`), the others last (`rest`)
  take(w, first) {
    this.gone = this.fresh(w.left, first); this.look(w);
    for (const [id, o] of this.gone) { const a = this.pause.up(id); if (a) { this.gone.delete(id); this.go(this.crew, a, o, onward(a, "d1i")); } }
  }
  out(a, id, path) { const o = this.gone.get(id); if (!o) return false; this.gone.delete(id); this.go(this.crew, a, o, path); return true; }
  rest(people) { for (const [id, o] of this.gone) if (!people.has(id)) this.rise(this.crew, this.H.seats, id, o); this.gone.clear(); }
  // those of the list that were not seen to go yet; whoever left before the page was opened is not shown again
  fresh(list, first) { const out = new Map(); for (const o of list || []) { const k = o.id + o.to + o.at; if (this.seen.has(k)) continue; this.seen.add(k); if ((!first || o.at * 1000 > OPENED()) && !this.calm) out.set(o.id, o); } return out; }
  // he is on his way: `path` brings him to the upper walk at the angle `a`
  go(crew, him, o, path, a = 0.13) {
    const to = o.to; Object.assign(him, { s: null, gone: this.told(o), home: false, low: false, face: undefined, pose: "stand", speed: 1.5 }); const g = to === "cliff" ? CLIFF : ARCHIVE; this.going.add(him);
    if (to === "cliff") crew.send(him, [...path, ...along(a, g), [...g.to(0, 0.6), 0.05], [...g.to(0, PLANK - 0.5), 0.05]], () => { him.air = true; const [x, z] = g.to(0, PLANK + 1); crew.send(him, [{ x, z, y: 0.05, hop: 0.8 }], () => { this.going.delete(him); this.falling.push({ a: him, v: 0, t: 0 }); }); });      // `air`: nothing under him for a shadow to lie on
    else crew.send(him, [...path, ...along(a, g), [...g.to(0, 0.8), LOW], [...g.to(mid, 3.4), LOW], [...g.to(mid, ROOM.o1 - 1.15), LOW]], () => { this.going.delete(him); crew.drop(him); });
  }
  told(o) { const w = { cliff: this.T("נמחק", "Deleted"), archive: this.T("בדרך לארכיון", "On his way to the archive"), back: this.T("יצא מהארכיון", "Out of the archive") }; return { id: o.to === "cliff" ? "" : o.id, title: o.title, at: new Date((o.at || 0) * 1000).toISOString(), state: w[o.to] }; }      // his card, if he is touched on his way
  start(crew, id) { const seed = [...String(id)].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 997, 7); return { seed, add: (x, z, y) => crew.add({ x, z, y, seed: seed / 997 * 6.28 }) }; }
  rise(crew, seats, id, o) {                                  // he sat in the hall, or lay in a box
    const { seed, add } = this.start(crew, id), s = seats.length ? seats[seed % Math.min(seats.length, 220)] : null; if (!s) return;
    if (o.to === "back" || o.from === "box") {
      const [x, z] = ARCHIVE.to(mid, ROOM.o1 - 1.15), him = add(x, z, LOW), door = [[...ARCHIVE.to(mid, 3.4), LOW], [...ARCHIVE.to(0, 0.8), LOW], [...ARCHIVE.to(0, -0.42), 0]];
      if (o.to === "cliff") return this.go(crew, him, o, [...door, ...along(CLIFF_FROM, ARCHIVE).reverse().slice(1)], CLIFF_FROM);
      const { a, path } = up(s); him.gone = this.told(o); this.going.add(him); crew.send(him, [...door, ...along(a, ARCHIVE).reverse().slice(1), ...path.reverse().slice(1), [s.x, s.z, s.y]], () => { this.going.delete(him); crew.drop(him); }); return;
    }
    const { a, path } = up(s); this.go(crew, add(s.x, s.z, s.y), o, path, a);
  }
  tick(dt, me, crew) {
    for (const l of this.leaves) {                             // open for whoever comes near, and behind him who jumps until he did: from the hall one sees him go
      const near = (p, r, out = r) => { const [s, o] = l.g.of(p.x, p.z); return Math.abs(s) < 1.1 && o > -r && o < out && Math.abs(p.y - 0.02) < 1.2; }, want = near(me, 1.9) || [...this.going].some((a) => near(a, 1.7, l.g === CLIFF ? PLANK + 2 : 3.2)) ? 1 : 0, was = l.k; l.k = Math.max(0, Math.min(1, l.k + (want ? dt : -dt) * 2.2)); if (l.k !== was || l.set === undefined) { const k = l.k * l.k * (3 - 2 * l.k); l.set = k; l.hinge.rotation.y = l.g.ry + k * 1.7 * l.sign; }
    }
    for (const f of this.falling.slice()) { f.t += dt; f.v += 9.8 * dt; f.a.y -= f.v * dt; f.a.x += CLIFF.n[0] * dt; f.a.z += CLIFF.n[1] * dt; if (f.t > 6) { this.falling.splice(this.falling.indexOf(f), 1); crew.drop(f.a); } }
  }
}
const CLIFF_FROM = 0.13;                                       // from the archive to the plank: by the middle of the walk
