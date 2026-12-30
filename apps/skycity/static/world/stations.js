/* stations.js — what an app's own station is made of (DGO-4674, the owner in dgo103: «כל אחד מהמחשבים», «ספר לכל פרויקט»): a book on its
   stand, a computer in its cabinet; and what is so NOW, on them and on every other thing of an app's floor.

   A piece here draws its own face (`draw`), for its shape is its meaning: a book is known by its cover, a computer by its name and its light.
   What is so now is the app's word, asked again and again while somebody is on its floor (standing.py): { s: ok · look · off · quiet, he, en }.
   A piece that draws its face shows it there; any other thing the app spoke of gets a small plate over it, and loses it when the word is gone. */
import * as THREE from "three";
import { canvas, css } from "./kit.js";
import { glyph } from "./icons.js";

const FACE = "Heebo, Assistant, system-ui, sans-serif", SERIF = '"Frank Ruhl Libre", "David Libre", "Noto Serif Hebrew", Georgia, serif', DOTS = 520;
export const LIGHT = { ok: "lime", look: "copper", off: "concrete", quiet: "sky" };
const RAD = Math.PI / 180, LEAN = -54 * RAD, UP = [Math.sin(-LEAN), Math.cos(-LEAN)], MID = [1.16, 0.02];      // how far back a book lies on its stand · where its cover looks (up, out) · its middle
const lying = (h, mat, x, w, tall, thick, off) => h.box(mat, x, MID[0] + UP[0] * off - tall / 2, MID[1] + UP[1] * off, w, tall, thick, 0, 0, LEAN);

// whole words, as many lines as they take, at the largest size that fits → { size, rows }
export function fit(x, text, wide, high, from, font, least = 15) {
  const words = String(text).split(/\s+/).filter(Boolean); for (let s = from; ; s = s * 0.92) {
    x.font = font(s); const rows = []; let now = ""; for (const w of words) { const next = now ? now + " " + w : w; if (!now || x.measureText(next).width <= wide) now = next; else { rows.push(now); now = w; } } if (now) rows.push(now);
    if (s <= least || (rows.length * s * 1.2 <= high && rows.every((r) => x.measureText(r).width <= wide))) return { size: s, rows: rows.slice(0, Math.max(1, Math.floor(high / (s * 1.2)))) };
  }
}
const said = (now, T) => now ? T(now.he, now.en || now.he) : "";

export const STATIONS = [
  { id: "book", in: "home", he: "ספר על דוכן", en: "Book on a stand", holds: "app", w: 0.86, d: 0.9, h: 1.62, face: { w: 0.58, h: 0.8, y: MID[0] + UP[0] * 0.064, z: MID[1] + UP[1] * 0.064, lean: LEAN },
    make(h) {
      h.box("walnut", 0, 0, 0, 0.56, 0.05, 0.5); h.box("walnut", 0, 0.05, -0.02, 0.13, 0.98, 0.13); h.box("birch", 0, 0.98, -0.02, 0.3, 0.05, 0.26);
      lying(h, "walnut", 0, 0.82, 0.96, 0.03, -0.09); h.box("walnut", 0, MID[0] - Math.cos(LEAN) * 0.46 - 0.03, MID[1] + Math.sin(-LEAN) * 0.46 + 0.02, 0.82, 0.1, 0.03, 0, 0, LEAN);      // the board it lies on, and its lip
      lying(h, "book2", 0, 0.62, 0.86, 0.014, -0.062); lying(h, "paper", -0.008, 0.588, 0.82, 0.1, -0.004); lying(h, "book2", 0, 0.62, 0.86, 0.014, 0.053); lying(h, "book2", 0.306, 0.016, 0.86, 0.126, -0.004);      // boards, leaves, and the spine on the right: it is a Hebrew book
    },
    draw(x, W, H, { name, app, T, now }) {
      x.fillStyle = css("olive", 0.72); x.fillRect(0, 0, W, H); x.strokeStyle = css("lime", 0.9); x.lineWidth = W * 0.008; x.strokeRect(W * 0.06, W * 0.06, W * 0.88, H - W * 0.12); x.lineWidth = W * 0.003; x.strokeRect(W * 0.085, W * 0.085, W * 0.83, H - W * 0.17);
      const { size, rows } = fit(x, name, W * 0.72, H * 0.42, W * 0.17, (s) => `700 ${s}px ${SERIF}`); x.font = `700 ${size}px ${SERIF}`; x.textAlign = "center"; x.fillStyle = css("paper"); const y0 = H * 0.4 - (rows.length - 1) * size * 0.6; rows.forEach((r, i) => x.fillText(r, W / 2, y0 + i * size * 1.2));
      const y = H * 0.69; x.fillStyle = css("lime"); x.fillRect(W * 0.2, y, W * 0.24, 1.5); x.fillRect(W * 0.56, y, W * 0.24, 1.5); x.save(); x.translate(W / 2, y); x.rotate(Math.PI / 4); x.fillRect(-W * 0.018, -W * 0.018, W * 0.036, W * 0.036); x.restore();
      if (now) { x.fillStyle = css("paper"); const f = fit(x, said(now, T), W * 0.74, H * 0.1, W * 0.06, (s) => `500 ${s}px ${FACE}`); x.font = `500 ${f.size}px ${FACE}`; f.rows.forEach((r, i) => x.fillText(r, W / 2, H * 0.78 + i * f.size * 1.2)); } else glyph(x, app ? app.icon : "book", W / 2 - W * 0.07, H * 0.75, W * 0.14, css("lime"));
    } },
  { id: "rack", in: "tech", he: "ארון מחשב", en: "Computer cabinet", holds: "app", w: 1.3, d: 0.9, h: 2.5, face: { w: 1.14, h: 0.62, y: 2.02, z: 0.442 },
    make(h) {
      h.box("black", 0, 0, 0, 1.3, 2.5, 0.86); for (const s of [-0.63, 0.63]) h.box("steel", s, 0.04, 0.435, 0.03, 2.42, 0.02); h.box("glow", 0, 0.02, 0.436, 1.2, 0.02, 0.01);
      for (let i = 0; i < 9; i++) { const y = 0.12 + i * 0.17; h.box("duct", 0, y, 0.43, 1.16, 0.145, 0.02); h.box("black", -0.2, y + 0.045, 0.442, 0.62, 0.05, 0.004); for (let k = 0; k < 3; k++) h.box(k === i % 3 ? "glow" : "steel", 0.34 + k * 0.07, y + 0.06, 0.443, 0.026, 0.026, 0.004); }      // what it is built of, and its small lights
    },
    draw(x, W, H, { name, T, now }) {
      const r2l = T("rtl", "ltr") === "rtl", pad = W * 0.06, light = css(LIGHT[now?.s] || "steel"); x.fillStyle = css("black", 1.1); x.fillRect(0, 0, W, H); x.fillStyle = light; x.fillRect(0, H * 0.93, W, H * 0.07); x.beginPath(); x.arc(r2l ? W - pad - H * 0.05 : pad + H * 0.05, H * 0.74, H * 0.05, 0, 7); x.fill();
      x.textAlign = "start"; x.fillStyle = css("paper", now?.s === "off" ? 0.6 : 1); const at = r2l ? W - pad : pad, big = fit(x, name, W - 2 * pad, H * 0.5, H * 0.3, (s) => `700 ${s}px ${FACE}`); x.font = `700 ${big.size}px ${FACE}`; big.rows.forEach((r, i) => x.fillText(r, at, H * 0.33 + (i - (big.rows.length - 1) / 2) * big.size * 1.16));
      if (now) { const f = fit(x, said(now, T), W - 2 * pad - H * 0.16, H * 0.2, H * 0.115, (s) => `500 ${s}px ${FACE}`); x.font = `500 ${f.size}px ${FACE}`; x.fillStyle = css("paper", 0.85); f.rows.forEach((r, i) => x.fillText(r, r2l ? at - H * 0.16 : at + H * 0.16, H * 0.74 + (i - (f.rows.length - 1) / 2) * f.size * 1.2)); }
    } }
];

function plane(w, h, W, H, draw, own = {}) {
  const [c, x] = canvas(W, H), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; x.textBaseline = "middle";
  const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: t, toneMapped: false, ...own })); m.again = (now) => { x.clearRect(0, 0, W, H); draw(x, W, H, now); t.needsUpdate = true; }; return m;
}
// the face of a piece that draws its own: `again(now)` draws it anew when the word changed
export function facing(p, r, { T, app, now }) {
  const F = p.face, H = Math.round(DOTS * F.h / F.w), m = plane(F.w, F.h, DOTS, H, (x, w, h, now) => { x.direction = T("rtl", "ltr"); p.draw(x, w, h, { name: r.name || (app ? app.name : T("לבחור יישום", "Choose an app")), app, T, now }); }); m.position.set(0, F.y, F.z); m.rotation.x = F.lean || 0; m.again(now); return m;
}
// a plate over any other thing of the floor: the light, and the word
export function plate(p, { T, now }) {
  const w = Math.min(2.6, Math.max(1.5, p.w * 0.6)), W = Math.round(w * 300), m = plane(w, 0.3, W, 90, (x, W, H, now) => { const r2l = T("rtl", "ltr") === "rtl"; x.direction = T("rtl", "ltr"); x.fillStyle = css("black"); x.beginPath(); x.roundRect(0, 0, W, H, H / 2); x.fill(); x.fillStyle = css(LIGHT[now?.s] || "steel"); x.beginPath(); x.arc(r2l ? W - H / 2 : H / 2, H / 2, H * 0.19, 0, 7); x.fill();
    x.textAlign = "start"; x.fillStyle = css("paper"); const f = fit(x, said(now, T), W - H * 1.5, H * 0.8, H * 0.42, (s) => `600 ${s}px ${FACE}`); x.font = `600 ${f.size}px ${FACE}`; f.rows.forEach((r, i) => x.fillText(r, r2l ? W - H * 0.95 : H * 0.95, H / 2 + (i - (f.rows.length - 1) / 2) * f.size * 1.15)); }, { transparent: true, side: THREE.DoubleSide });
  m.position.set(0, p.h + 0.28, p.d / 2 - 0.05); m.again(now); return m;
}
