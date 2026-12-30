/* pause.js — between one job and the next (DGO-4663). Whoever has just finished does not cross the building to the rest hall:
   he sits down on the sofas by the desks, and goes back to a desk when his conversation goes on. The rest hall is for a long rest.
   And he who walks or sits here has a telephone in his hand, with the last lines of his own conversation on it: read it over his
   shoulder, or come up to him where he sits, and he turns it to you.

   The sofas are not in hall.js: the light of that file is computed once, for the building alone (light.js). */
import * as THREE from "three";
import { Heap, canvas, chance, css, col } from "./kit.js";
import { way } from "./azaria.js";

// two sofas along the glass of the east wall, on the desks' side of the terrace door; `turn` is where one who sits there looks
const RUN = [0.2139, -0.9768], IN = [-0.9768, -0.2139], TURN = Math.atan2(IN[0], IN[1]), SOFAS = [[20.16, 14.07], [19.52, 16.99]], WIDE = 0.68, FRONT = 0.8, GATE = "r2";
const on = ([x, z], along, out) => [x + RUN[0] * along + IN[0] * out, z + RUN[1] * along + IN[1] * out];
export const SEATS = SOFAS.flatMap((s) => [0, 1, -1].map((k) => { const [x, z] = on(s, k * WIDE, 0); return { x, y: 0, z, turn: TURN, front: on(s, k * WIDE, FRONT) }; }));

// the way of one who got up, or who was still on his way here
export function onward(a, to) { const f = a.first; a.first = null; return [...(f ? [f] : []), ...way(f ? GATE : [a.x, a.z], to)]; }

// a cushion: a box with round edges, a little fuller in its middle
export function cushion(w, h, d, r, puff = 0) {
  const g = new THREE.BoxGeometry(w, h, d, 9, 6, 9), p = g.attributes.position, n = g.attributes.normal, half = [w / 2, h / 2, d / 2], v = [0, 0, 0], c = [0, 0, 0];
  for (let i = 0; i < p.count; i++) {
    [p.getX(i), p.getY(i), p.getZ(i)].forEach((q, k) => { const t = q / half[k]; v[k] = Math.sign(t) * (1 - (1 - Math.min(1, Math.abs(t))) ** 2.2) * half[k]; c[k] = Math.max(r - half[k], Math.min(half[k] - r, v[k])); });      // more points toward the edges, where it is round
    const o = v.map((q, k) => q - c[k]), L = Math.hypot(...o) || 1, fat = puff * Math.cos(v[0] / w * Math.PI) * Math.cos((h > d ? v[1] / h : v[2] / d) * Math.PI), a = o.map((q, k) => c[k] + q / L * r); a[h > d ? 2 : 1] += Math.sign(o[h > d ? 2 : 1]) * fat;
    p.setXYZ(i, ...a); n.setXYZ(i, ...o.map((q) => q / L));
  }
  return g;
}
function cloth(name, k, seed) {                              // a plain weave, two threads over two, 6 cm of it on one picture
  const S = 192, r = chance(seed), [c, x] = canvas(S, S), [b, y] = canvas(S, S), n = 24, u = S / n;
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) { const over = (i + j) % 2, l = 0.86 + r() * 0.2 + (over ? 0.08 : 0); x.fillStyle = css(name, k * l); x.fillRect(i * u, j * u, u, u); for (const [q, m] of [[x, 0.72], [y, 0]]) { if (q === y) { y.fillStyle = css([255, 255, 255], over ? 0.95 : 0.6); y.fillRect(i * u, j * u, u, u); } q.fillStyle = q === x ? css(name, k * l * m) : css([255, 255, 255], 0.2); if (over) q.fillRect(i * u, (j + 1) * u - 1.5, u, 1.5); else q.fillRect((i + 1) * u - 1.5, j * u, 1.5, u); } }
  const t = (e, colour) => { const p = new THREE.CanvasTexture(e); p.wrapS = p.wrapT = THREE.RepeatWrapping; p.repeat.set(1 / 0.09, 1 / 0.09); p.anisotropy = 8; if (colour) p.colorSpace = THREE.SRGBColorSpace; return p; };
  return new THREE.MeshStandardMaterial({ map: t(c, true), bumpMap: t(b), bumpScale: 1.1, roughness: 0.96 });
}

// ── what is on the telephone: he who asked, what he answered, and the step he is at, the newest at the bottom ──
const W = 368, TALL = 788, FACE = "Heebo, Assistant, system-ui, sans-serif";
export function rows(x, text, w, most) {                     // the last rows are kept: a conversation is read from its end
  const out = []; let row = ""; for (const word of String(text || "").split(/\s+/).filter(Boolean)) { const next = row ? row + " " + word : word; if (row && x.measureText(next).width > w) { out.push(row); row = word; } else row = next; } if (row) out.push(row);
  return out.length > most ? ["…" + out[out.length - most], ...out.slice(out.length - most + 1)] : out;
}
export function screen(x, s, { T, HE, doing }) {
  const side = HE ? W - 18 : 18, start = HE ? "right" : "left"; x.direction = HE ? "rtl" : "ltr"; x.textBaseline = "alphabetic"; x.fillStyle = css("black", 1.25); x.fillRect(0, 0, W, TALL); let y = TALL - 26;
  const bubble = (text, ink, back, mine, most) => {          // from the bottom up, each beside whoever said it
    x.font = `500 39px ${FACE}`; const l = rows(x, text, W - 62, most); if (!l.length) return; const h = l.length * 47 + 24, w = Math.max(...l.map((t) => x.measureText(t).width)) + 34, left = (mine === HE) ? 8 : W - 8 - w; y -= h;
    x.fillStyle = css(back); x.beginPath(); x.roundRect(left, y, w, h, 20); x.fill(); x.fillStyle = css(ink); x.textAlign = start; l.forEach((t, i) => x.fillText(t, HE ? left + w - 17 : left + 17, y + 47 + i * 47)); y -= 14;
  };
  if (s.now && s.now !== s.said) { x.font = `400 34px ${FACE}`; const l = rows(x, s.now, W - 66, 2); y -= l.length * 42; x.textAlign = start; x.fillStyle = css("lime"); l.forEach((t, i) => x.fillText(t, HE ? side - 26 : side + 26, y + 32 + i * 42)); x.beginPath(); x.arc(HE ? side - 8 : side + 8, y + 21, 8, 0, 7); x.fill(); y -= 16; }
  bubble(s.said, "paper", "steel", true, 8); bubble(s.ask || (s.kind === "talk" ? "" : s.title), "black", "lime", false, 3);
  x.fillStyle = css(s.act === "think" ? "violet" : s.act === "read" ? "sky" : "olive", s.act === "rest" ? 0.6 : 1); x.fillRect(0, 0, W, 92); x.fillStyle = css("paper"); x.textAlign = start; x.font = `700 37px ${FACE}`; const name = s.title || (s.kind === "talk" ? T("שיחה", "A conversation") : T("תשובה בקבוצה", "An answer in the group")); let t = name; while (t.length > 3 && x.measureText(t).width > W - 40) t = t.slice(0, -2).trimEnd() + "…"; x.fillText(t, side, 43);
  x.font = `500 28px ${FACE}`; x.fillText([s.who, doing].filter(Boolean).join(" · "), side, 80);
}

export class Pause {
  constructor(mats, ground, o) {
    this.o = o; this.at = new Map(); this.phones = new Map(); this.seats = SEATS.map((s) => ({ ...s, who: null })); this.root = new THREE.Group(); this.build(mats, ground);
  }
  build(mats, ground) {
    const own = { ...mats, sofa: cloth("olive", 0.6, 5), throw: cloth("paper", 0.92, 9), rug: cloth("stone", 1.25, 13) }, h = new Heap(own), m = new THREE.Matrix4(), q = new THREE.Quaternion(), e = new THREE.Euler(), one = new THREE.Vector3(1, 1, 1);
    const put = (mat, s, along, y, out, geo, tip = 0) => { const [x, z] = on(s, along, out); h.put(mat, geo, m.compose(new THREE.Vector3(x, y, z), q.setFromEuler(e.set(tip, TURN, 0, "YXZ")), one)); };
    for (const s of SOFAS) {
      put("sofa", s, 0, 0.17, 0.0, cushion(2.36, 0.13, 0.8, 0.04)); for (const a of [-1.05, 1.05]) for (const b of [-0.3, 0.3]) { const [x, z] = on(s, a, b); h.tube("timber", [x, 0, z], [x, 0.12, z], 0.022, 8, 0.03); }
      put("sofa", s, 0, 0.45, -0.36, cushion(2.36, 0.62, 0.15, 0.065)); for (const a of [-1.11, 1.11]) put("sofa", s, a, 0.38, 0, cushion(0.17, 0.4, 0.84, 0.075));
      for (const k of [-1, 0, 1]) { put("sofa", s, k * WIDE, 0.335, 0.06, cushion(WIDE - 0.008, 0.19, 0.68, 0.055, 0.016)); put("sofa", s, k * WIDE, 0.63, -0.235, cushion(WIDE - 0.02, 0.44, 0.17, 0.075, 0.022), -0.2); }
      ground.block(...on(s, 0, -0.06), 2.36, 0.86, -1, 1, TURN);
    }
    put("throw", SOFAS[0], -0.86, 0.6, -0.04, cushion(0.4, 0.4, 0.13, 0.06, 0.03), -0.34); put("throw", SOFAS[1], 0.86, 0.6, -0.04, cushion(0.4, 0.4, 0.13, 0.06, 0.03), -0.34);
    const mid = [(SOFAS[0][0] + SOFAS[1][0]) / 2, (SOFAS[0][1] + SOFAS[1][1]) / 2], [tx, tz] = on(mid, 0, -0.04); h.tube("steel", [tx, 0, tz], [tx, 0.02, tz], 0.15, 24); h.tube("steel", [tx, 0.02, tz], [tx, 0.48, tz], 0.02, 10); h.tube("walnut", [tx, 0.48, tz], [tx, 0.51, tz], 0.24, 32);
    h.tube("white", [tx + 0.09, 0.51, tz + 0.08], [tx + 0.09, 0.6, tz + 0.08], 0.034, 14, 0.042); h.box("book1", tx - 0.06, 0.51, tz - 0.05, 0.2, 0.03, 0.15, 0.5); h.box("book3", tx - 0.055, 0.54, tz - 0.05, 0.18, 0.025, 0.135, 0.8); ground.block(tx, tz, 0.4, 0.4, -1, 1);
    const rug = on(mid, 0, 0.72); h.put("rug", new THREE.BoxGeometry(5.3, 0.016, 1.9), m.compose(new THREE.Vector3(rug[0], 0.012, rug[1]), q.setFromEuler(e.set(0, TURN, 0)), one));
    const g = h.done(); g.children.forEach((c) => { if (c.name === "rug") c.castShadow = false; }); this.root.add(g);
    // the floor's own light was computed before they stood here: what they keep off it is laid under them
    const dim = new THREE.ShaderMaterial({ transparent: true, depthWrite: false, uniforms: { wide: { value: new THREE.Vector2(1.18, 0.4) } }, vertexShader: "varying vec2 at; void main(){ at = position.xz; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }", fragmentShader: "varying vec2 at; uniform vec2 wide; void main(){ vec2 d = abs(at) - wide + 0.1; float far = length(max(d, 0.0)) + min(max(d.x, d.y), 0.0); gl_FragColor = vec4(0.03, 0.02, 0.015, 0.62 * smoothstep(0.42, -0.12, far)); }" });
    for (const s of SOFAS) { const f = new THREE.Mesh(new THREE.PlaneGeometry(3.4, 1.9).rotateX(-Math.PI / 2), dim); const [x, z] = on(s, 0, 0); f.position.set(x, 0.026, z); f.rotation.y = TURN; f.renderOrder = 1; this.root.add(f); }
  }

  // ── who sits here ──────────────────────────────────────────────────────────
  sit(crew, a, s, path, now = false) {                      // he comes along `path` and sits; false: no seat is free
    const seat = this.seats.find((d) => !d.who); if (!seat) return false; seat.who = s.id; a.seat = seat; a.home = false; a.s = { ...s, act: "rest", now: "" }; this.at.set(s.id, a);
    const down = () => Object.assign(a, { x: seat.x, z: seat.z, y: 0, face: seat.turn, pose: "phone", home: true, low: true }); a.face = undefined;
    if (now) { down(); a.turn = seat.turn; } else crew.send(a, [...path, seat.front.slice(), [seat.x, seat.z]], down); return true;
  }
  up(id) {                                                   // he gets up: his conversation goes on, or he goes to rest for long. `onward` is his way from there
    const a = this.at.get(id); if (!a) return null; this.at.delete(id); const s = a.seat; s.who = null; a.first = a.low ? s.front.slice() : null; Object.assign(a, { seat: null, low: false, home: false, face: undefined, pose: "stand" }); return a;
  }
  // first whoever does not sit here any more gets up, so his seat is free for the next. Those who are back at work (`busy`) are given back, by id
  clear(list, crew, busy, gone) {
    const here = new Set(list.map((s) => s.id)), back = new Map(); for (const id of [...this.at.keys()]) if (busy(id)) back.set(id, this.up(id)); else if (!here.has(id)) this.leave(this.up(id), crew, gone); return back;
  }
  leave(a, crew, gone) { crew.send(a, onward(a, "d1i"), () => { this.lose(a); crew.drop(a); gone(); }); }      // to the rest hall, for long
  take(list, crew, first, busy) {
    for (const s of list) {
      const a = this.at.get(s.id); if (a) { a.s = { ...s, act: "rest", now: "" }; continue; } if (busy(s.id) || !this.seats.some((d) => !d.who)) continue; const [x, z] = way("d1i", "d1i")[0];
      this.sit(crew, crew.add({ x, z, y: 0, seed: [...s.id].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 997, 7) / 997 * 6.28 }), s, way("d1i", GATE), first);
    }
  }
  free() { return this.seats.filter((d) => !d.who).map((d) => ({ x: d.x, y: 0, z: d.z, turn: d.turn, d })); }

  // ── the telephone ──────────────────────────────────────────────────────────
  phone(a) {
    let p = this.phones.get(a); if (p) return p; const [c, x] = canvas(W, TALL), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; const root = new THREE.Group(), glass = new THREE.Mesh(new THREE.PlaneGeometry(0.092, 0.197), new THREE.MeshBasicMaterial({ map: t })); glass.position.z = 0.0052;
    this.shell = this.shell || cushion(0.1, 0.206, 0.0096, 0.0046); this.back = this.back || new THREE.MeshStandardMaterial({ color: col("black", 1.1), roughness: 0.3, metalness: 0.5 }); root.add(new THREE.Mesh(this.shell, this.back), glass); this.root.add(root); this.phones.set(a, p = { root, t, x, glass, key: "" }); return p;
  }
  lose(a) { const p = this.phones.get(a); if (!p) return; this.phones.delete(a); this.root.remove(p.root); p.t.dispose(); p.glass.geometry.dispose(); p.glass.material.dispose(); }
  tick(all, dt, eye) {
    for (const [a, p] of this.phones) { p.root.visible = false; if (!all.includes(a) || (a.home && !a.low)) this.lose(a); }      // at his desk his screen says it
    for (const a of all) {
      if (!a.s || !a.hand || !(a.path || a.low)) continue; const dx = eye.x - a.x, dz = eye.z - a.z, far = Math.hypot(dx, dz); if (far > 45 || Math.abs(eye.y - a.y) > 9) continue;
      // he sits, and somebody stands before him: he holds it out, and turns it round to them
      const asks = a.low && !a.path && far < 2.4 && (dx * Math.sin(a.turn) + dz * Math.cos(a.turn)) / (far || 1) > 0.2; a.show = Math.max(0, Math.min(1, (a.show || 0) + (asks ? dt : -dt) * 2.4)); const k = a.show * a.show * (3 - 2 * a.show);
      const p = this.phone(a), s = a.s, key = [s.title, s.who, s.ask, s.said, s.now, s.act].join("|"); if (p.key !== key) { p.key = key; screen(p.x, s, { ...this.o, doing: this.o.doing(s) }); p.t.needsUpdate = true; }
      const [hx, hy, hz] = a.hand, to = [0, 1, 2].map((i) => a.head[i] * (1 - k) + [eye.x, eye.y, eye.z][i] * k), n = [to[0] - hx, to[1] - hy - 0.06, to[2] - hz], L = Math.hypot(...n) || 1;
      p.root.visible = true; p.root.position.set(hx + n[0] / L * 0.066, hy + 0.055 + n[1] / L * 0.03, hz + n[2] / L * 0.066); p.root.lookAt(...to);
    }
  }
}
