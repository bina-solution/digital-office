/* tanks.js — what the DGO has, on the bar (msg 9469; the owner marked the place, the straight end by the copper, in msg 9467): glass
   tanks in groups. How large a tank is says how much there is, beside the others of its kind; how full it is, how much of it is taken —
   and of a credit, how much is left. The computers stand behind, on a step; the providers of Azaria before them, lower, so both rows
   are seen from the gallery and from the floor.

   Nothing here knows a computer or a provider: the apps in charge give their groups (tanks.py, GET api/tanks), and whoever joins stands
   here by himself. Asked again while somebody is near. Everything still is one heap; the liquid is two draws, whatever there is. */
import * as THREE from "three";
import { Heap, canvas, col, css } from "./kit.js";

const AT = [-6.91, 1.06, -4.16], LONG = 3.0, STEP = 0.3, FACE = "Heebo, Assistant, system-ui, sans-serif";      // the middle of the bar's straight part, on its top · how long it is · how high the back row stands
const TINT = { cpu: ["lime", 0.95], memory: ["sky", 1], disk: ["violet", 1.05], gpu: ["olive", 1.35] }, GOLD = ["lamp", 0.92], ALARM = [226, 84, 48], NEAR = 70, AGAIN = 30, SOON = 4;
const ROWS = { back: { pitch: 0.215, gap: 0.17, z: -0.24, y: STEP }, front: { pitch: 0.2, gap: 0.15, z: 0.17, y: 0 } };

// ── the numbers, as a person says them ──
const short = (n) => (n >= 100 || Number.isInteger(n) ? Math.round(n).toLocaleString("en-US") : n.toFixed(1));
export const share = (t) => (t.in === null ? null : t.of ? Math.min(1, t.in / t.of) : 1);
export const full = (t) => { const v = share(t); return v !== null && !!t.of && (t.left ? v <= 0.1 : v >= 0.9); };
export function amount(t, T) {                               // → [large, small]
  if (t.in === null) return t.of ? ["?", T("לא מוסר", "not said")] : ["∞", T("ללא הגבלה", "no limit")];
  const per = Math.round(share(t) * 100) + "%";
  if (t.unit === "usd") return ["$" + (t.in >= 100 ? Math.round(t.in) : t.in.toFixed(2)), T("נשאר", "left")];
  if (t.unit === "percent") return [per, t.left ? T("נשאר", "left") : T("בשימוש", "taken")];
  if (t.unit === "core") return [per, `${short(t.in)} / ${short(t.of)}`];
  const big = t.of >= 1024 ** 4 * 0.98, u = 1024 ** (big ? 4 : 3); return [per, `${short(t.in / u)} / ${short(t.of / u)} ${big ? "TB" : "GB"}`];
}
// where each stands: { x, r, h } of every tank along the bar, right to left as the page reads, all of it inside LONG
export function lay(groups, row, rtl = true) {
  const R = ROWS[row], width = (g) => Math.max(1, g.holds.length) * R.pitch, all = groups.reduce((s, g) => s + width(g), 0) + R.gap * Math.max(0, groups.length - 1), k = Math.min(1, LONG / (all || 1)); let at = -all * k / 2;
  const most = {}; for (const g of groups) for (const t of g.holds) if (t.of) most[t.k] = Math.max(most[t.k] || 0, t.of);
  return groups.map((g) => {
    const w = width(g) * k, mid = at + w / 2; at += w + R.gap * k;
    const tanks = (g.holds.length ? g.holds : [null]).map((t, i, l) => { const part = t && t.of && row === "back" ? Math.sqrt(t.of / most[t.k]) : 0.35; return { t, x: (mid - w / 2 + w * (i + 0.5) / l.length) * (rtl ? -1 : 1), r: (row === "back" ? 0.058 + 0.034 * part : 0.07) * k, h: row === "back" ? 0.4 + 0.56 * part : 0.36 }; });
    return { g, x: mid * (rtl ? -1 : 1), w, tanks };
  });
}
// a computer is known by what it holds: cores. Whatever else gives a tank is a credit, and stands before them
export const parted = (list) => ({ back: list.filter((g) => !g.holds.some((t) => t.left) && !/^(plan|credit)-|^local-models$/.test(g.id)), front: list.filter((g) => g.holds.some((t) => t.left) || /^(plan|credit)-|^local-models$/.test(g.id)) });

function words(w, h, W, draw, lean = 0) {                     // a plate with words on it, drawn again whenever they change
  const H = Math.round(W * h / w), [c, x] = canvas(W, H), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8;
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: t, toneMapped: false })); m.rotation.x = lean; m.again = () => { x.textBaseline = "middle"; draw(x, W, H); t.needsUpdate = true; }; m.again(); return m;
}
const fits = (x, text, wide, size, weight) => { let s = size; for (x.font = `${weight} ${s}px ${FACE}`; s > 9 && x.measureText(text).width > wide; ) { s *= 0.93; x.font = `${weight} ${s}px ${FACE}`; } return s; };

export class Tanks {
  constructor(mats, { T, HE, ROOT = "", changed = () => {}, fetch: bring = (...a) => fetch(...a) }) {
    Object.assign(this, { mats, T, HE, ROOT, changed, bring, list: [], spots: [], key: "", since: 1e9, wait: 0, busy: false, sway: 0 });
    this.root = new THREE.Group(); this.root.name = "tanks"; this.root.position.fromArray(AT); this.root.rotation.y = -Math.PI / 2; this.root.updateMatrixWorld(true); this.still = null; this.plates = [];
    const wet = (o) => { const m = new THREE.MeshStandardMaterial({ roughness: 0.18, metalness: 0, envMap: mats.copper.envMap || null, envMapIntensity: 0.7, ...o }); m.onBeforeCompile = (s) => { s.fragmentShader = s.fragmentShader.replace("#include <emissivemap_fragment>", "#include <emissivemap_fragment>\ntotalEmissiveRadiance += diffuseColor.rgb * 0.42;"); }; return m; };      // it carries a little light of its own: a tank is read from the far end of the hall
    const body = new THREE.CylinderGeometry(1, 1, 1, 28, 1, true).translate(0, 0.5, 0), top = new THREE.CircleGeometry(1, 28).rotateX(-Math.PI / 2);
    this.body = new THREE.InstancedMesh(body, wet({}), 96); this.top = new THREE.InstancedMesh(top, wet({ roughness: 0.08 }), 96); for (const m of [this.body, this.top]) { m.count = 0; m.frustumCulled = false; m.instanceMatrix.setUsage(THREE.DynamicDrawUsage); this.root.add(m); }
  }
  async ask() {
    if (this.busy) return; this.busy = true; this.since = 0; this.wait = AGAIN;
    try { const r = await this.bring(this.ROOT + "api/tanks", { credentials: "same-origin", cache: "no-store" }), d = r.ok ? await r.json() : null; if (d && Array.isArray(d.tanks)) { this.take(d.tanks); if (d.asking) this.wait = SOON; } } catch { /* what stands, stands; asked again */ } finally { this.busy = false; }
  }
  // what the apps say now. The same things with other numbers only move the liquid; another set of things is built anew
  take(list) {
    this.list = list; const rows = parted(list), key = JSON.stringify([list.map((g) => [g.id, g.he, g.s, g.why, g.holds.map((t) => [t.k, t.of, t.in === null, full(t)])])]);
    const laid = { back: lay(rows.back, "back", this.HE), front: lay(rows.front, "front", this.HE) };
    if (key !== this.key) { this.key = key; this.build(laid); }
    const spots = []; for (const row of ["back", "front"]) for (const s of laid[row]) for (const k of s.tanks) if (k.t && share(k.t) !== null || k.t && !k.t.of) { const id = `${s.g.id}/${k.t.k}`, was = this.spots.find((o) => o.id === id); spots.push({ id, ...k, y: ROWS[row].y + 0.05, z: ROWS[row].z, to: share(k.t) ?? 1, now: was ? was.now : 0, row }); }
    this.spots = spots.slice(0, 96); this.body.count = this.top.count = this.spots.length;
    this.spots.forEach((s, i) => { const [n, k] = s.t.k in TINT && !s.t.left ? TINT[s.t.k] : GOLD, c = full(s.t) ? col(ALARM) : col(n, k); this.body.setColorAt(i, c); this.top.setColorAt(i, c.clone().lerp(new THREE.Color(1, 1, 1), 0.28)); });
    for (const m of [this.body, this.top]) if (m.instanceColor) m.instanceColor.needsUpdate = true;
    this.of = laid; for (const p of this.plates) { const g = list.find((g) => g.id === p.userData.id); if (g) { p.userData.g = g; p.again(); } } this.pour();
  }
  build({ back, front }) {
    if (this.still) { this.root.remove(this.still); this.still.traverse((o) => o.geometry && o.geometry.dispose()); } for (const p of this.plates) { this.root.remove(p); p.geometry.dispose(); p.material.map.dispose(); p.material.dispose(); } this.plates = [];
    const h = new Heap(this.mats);
    if (back.length) { h.box("walnut", 0, 0, -0.24, LONG + 0.06, STEP - 0.03, 0.42); h.box("stoneTop", 0, STEP - 0.03, -0.24, LONG + 0.1, 0.03, 0.46); h.box("glow", 0, STEP - 0.045, 0.001, LONG, 0.012, 0.012); }
    const tank = (s, y, z, off) => {
      const { x, r, h: H, t } = s, hot = t && full(t); h.tube("duct", [x, y, z], [x, y + 0.045, z], r + 0.018, 26); h.tube("copper", [x, y + 0.045, z], [x, y + 0.055, z], r + 0.013, 26);      // a foot of metal, the glass, and its lid
      h.tube("glass", [x, y + 0.05, z], [x, y + 0.05 + H, z], r + 0.008, 26); h.tube(off ? "steel" : "duct", [x, y + 0.05 + H, z], [x, y + 0.08 + H, z], r + 0.014, 26); h.tube(hot ? "glow" : "copper", [x, y + 0.08 + H, z], [x, y + 0.1 + H, z], hot ? 0.026 : 0.018, 14);
      for (const p of [0.25, 0.5, 0.75]) h.tube("duct", [x, y + 0.05 + H * p - 0.002, z], [x, y + 0.05 + H * p + 0.002, z], r + 0.0105, 26); for (const a of [0.6, 2.7, 4.7]) h.tube("duct", [x + Math.cos(a) * (r + 0.011), y + 0.05, z + Math.sin(a) * (r + 0.011)], [x + Math.cos(a) * (r + 0.011), y + 0.05 + H, z + Math.sin(a) * (r + 0.011)], 0.0035, 5);
    };
    for (const g of back) {                                   // over a computer: its name, and over every tank how full it is and of how much
      const off = g.g.s === "off" || !g.g.holds.length, y = ROWS.back.y, z = ROWS.back.z, tall = 0.96; for (const s of g.tanks) tank(s, y, z, off);
      const w = g.w + 0.06, H = 0.34, up = y + 0.05 + tall + 0.17 + H / 2; for (const s of [-1, 1]) h.tube("duct", [g.x + s * (w / 2 - 0.02), y, z - 0.14], [g.x + s * (w / 2 - 0.02), up - H / 2, z - 0.14], 0.008, 6); h.box("black", g.x, up - H / 2 - 0.012, z - 0.146, w + 0.024, H + 0.024, 0.012);
      let p = null; p = words(w, H, Math.round(w * 760), (x, W, HH) => this.head(x, W, HH, p?.userData.g || g.g, g)); p.position.set(g.x, up, z - 0.138); Object.assign(p.userData, { id: g.g.id, g: g.g }); this.plates.push(p); this.root.add(p);
    }
    for (const g of front) {
      const z = ROWS.front.z; for (const s of g.tanks) tank(s, 0, z, g.g.s === "off"); const w = g.w + 0.11, H = 0.15, lean = -0.72, zz = z + 0.2, mid = 0.072, out = 0.0085;      // the words lie on the board's face, along the way it leans
      h.box("black", g.x, mid - H / 2 - 0.008, zz, w + 0.016, H + 0.016, 0.012, 0, 0, lean);
      let p = null; p = words(w, H, Math.round(w * 900), (x, W, HH) => this.foot(x, W, HH, p?.userData.g || g.g)); p.position.set(g.x, mid - Math.sin(lean) * out, zz + Math.cos(lean) * out); p.rotation.x = lean; Object.assign(p.userData, { id: g.g.id, g: g.g }); this.plates.push(p); this.root.add(p);
    }
    this.still = h.done(); this.root.add(this.still); this.root.updateMatrixWorld(true); this.changed();
  }
  head(x, W, H, g, laid) {
    const { T, HE } = this; x.direction = HE ? "rtl" : "ltr"; x.fillStyle = css("black", 1.1); x.fillRect(0, 0, W, H); x.textAlign = "center"; x.fillStyle = css("paper"); fits(x, T(g.he, g.en), W * 0.92, H * 0.27, 700); x.fillText(T(g.he, g.en), W / 2, H * 0.18);
    if (!g.holds.length || g.s === "off") { x.fillStyle = css("copper", 1.6); const s = g.s === "off" ? T("לא עונה עכשיו", "Not answering now") : T("בלי מדידות", "Not measured"); fits(x, s, W * 0.9, H * 0.2, 500); return void x.fillText(s, W / 2, H * 0.6); }
    const n = g.holds.length, wide = laid.w / (laid.w + 0.06) * W / n; g.holds.forEach((t, i) => {
      const [a, b] = amount(t, T), at = W / 2 + ((i + 0.5) - n / 2) * wide * (HE ? -1 : 1), [c, k] = t.left ? GOLD : TINT[t.k] || GOLD;
      x.fillStyle = full(t) ? css(ALARM, 1.1) : css(c, 1.05 * k); fits(x, a, wide * 0.88, H * 0.27, 700); x.direction = "ltr"; x.fillText(a, at, H * 0.47); x.fillStyle = css("paper"); fits(x, b, wide * 0.92, H * 0.125, 600); x.fillText(b, at, H * 0.7); x.direction = HE ? "rtl" : "ltr"; x.fillStyle = css("paper", 0.72); fits(x, T(t.he, t.en), wide * 0.9, H * 0.125, 500); x.fillText(T(t.he, t.en), at, H * 0.87);
    });
  }
  foot(x, W, H, g) {
    const { T, HE } = this; x.direction = HE ? "rtl" : "ltr"; x.fillStyle = css("black", 1.1); x.fillRect(0, 0, W, H); x.textAlign = "center"; x.fillStyle = css("paper"); fits(x, T(g.he, g.en), W * 0.92, H * 0.34, 700); x.fillText(T(g.he, g.en), W / 2, H * 0.27);
    const n = Math.max(1, g.holds.length), wide = W / n; g.holds.forEach((t, i) => {
      const [a, b] = amount(t, T), at = W / 2 + ((i + 0.5) - n / 2) * wide * (HE ? -1 : 1), said = t.in === null ? b : `${a} ${n > 1 ? T(t.he, t.en) : b}`;
      x.fillStyle = full(t) ? css(ALARM, 1.1) : t.in === null && t.of ? css("paper", 0.65) : css("lamp"); fits(x, said, wide * 0.92, H * 0.3, 600); x.fillText(said, at, H * 0.7);
    });
  }
  pour() {
    const M = new THREE.Matrix4(); this.spots.forEach((s, i) => { const v = Math.max(0.004, s.now * s.h); this.body.setMatrixAt(i, M.makeScale(s.r, v, s.r).setPosition(s.x, s.y + 0.005, s.z)); this.top.setMatrixAt(i, M.makeScale(s.r, 1, s.r).setPosition(s.x, s.y + 0.005 + v, s.z)); });
    this.body.instanceMatrix.needsUpdate = this.top.instanceMatrix.needsUpdate = true;
  }
  tick(dt, cam, calm) {
    this.since += dt; const far = Math.hypot(cam.position.x - AT[0], cam.position.z - AT[2]); if (this.since > this.wait && far < NEAR && !document.hidden) this.ask();
    let moved = false; for (const s of this.spots) { const d = s.to - s.now; if (!d) continue; s.now = calm || Math.abs(d) < 0.0008 ? s.to : s.now + d * Math.min(1, dt * 1.6); moved = true; } if (moved) this.pour();
  }
  // what a ray meets: how far, and the group → for a person who wants to read it from near
  hit(ray) {
    if (!this.of) return null; const box = new THREE.Box3(), inv = this.root.matrixWorld.clone().invert(), r = ray.clone().applyMatrix4(inv), V = new THREE.Vector3(); let best = null;
    for (const row of ["front", "back"]) for (const g of this.of[row]) { const w = g.w / 2 + 0.06, [y0, y1, z0, z1] = row === "back" ? [STEP, 1.85, -0.42, 0] : [0, 0.5, 0.02, 0.5]; box.min.set(g.x - w, y0, z0); box.max.set(g.x + w, y1, z1); const p = r.intersectBox(box, V); if (p) { const far = p.distanceTo(r.origin); if (!best || far < best.far) best = { far, g: g.g, row, z: AT[2] + g.x }; } }
    return best;
  }
  stand(hit) { return { at: [AT[0] - (hit.row === "back" ? 1.75 : 1.35), hit.z], look: [AT[0], AT[1] + (hit.row === "back" ? 0.95 : 0.2), hit.z] }; }      // where one stands to read it, and what he looks at
}
