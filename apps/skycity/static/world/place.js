/* place.js — what says where one is: the clock over the reception, with the hour of the DGO itself, and the name over the entrance
   (DGO-4560, the owner's walk of 28.12). Both stand outside hall.js, whose light is computed ahead and holds for its walls alone. */
import * as THREE from "three";
import { canvas, sign, css, Heap } from "./kit.js";
import { A, RW, RG, TOP } from "./hall.js";

export const CLOCK = [-0.4, 6.55, 5.6], DOOR = [-14.8, 3.75, 24.25, 6.4, 1];      // over the bar's canopy, to be seen from the door; the board over the entrance: where it hangs, its width and height
const FACE = "Heebo, Assistant, system-ui, sans-serif";

// The depth of a picture is shared between the nearest thing and the farthest. With 8 cm by the eye and nine kilometres behind,
// two floors a finger apart fight each other from above (the owner, 28.12). From up there nothing stands by the eye:
// the nearest is the highest roof, so the share begins half the way to it.
export const lens = (y) => Math.max(0.08, Math.min(240, (y - 36) * 0.5));

// the hour in the DGO's own zone, whatever zone its visitor is in: {h, m, s} and the zone's name in his language
export function hour(now, zone, lang) {
  const read = (z) => { const p = Object.fromEntries(new Intl.DateTimeFormat("en-GB", { timeZone: z, hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).formatToParts(now).map((x) => [x.type, x.value])); return { h: +p.hour, m: +p.minute, s: +p.second }; };
  try { return { ...read(zone || undefined), name: new Intl.DateTimeFormat(lang, { timeZone: zone || undefined, timeZoneName: "longGeneric" }).formatToParts(now).find((x) => x.type === "timeZoneName").value }; }
  catch { return { ...read(undefined), name: "" }; }                      // a zone this device does not know: its own hour, and no name is claimed for it
}

export class Clock {
  constructor(mats, lang) {
    this.lang = lang; this.zone = ""; this.was = -1; this.root = new THREE.Group(); this.root.position.set(...CLOCK); const R = 0.95, add = (g, m, x, y, z) => { const o = new THREE.Mesh(g, m); o.position.set(x, y, z); this.root.add(o); return o; };
    add(new THREE.CylinderGeometry(R + 0.07, R + 0.07, 0.2, 56).rotateX(Math.PI / 2), mats.steel, 0, 0, 0); for (const s of [-0.55, 0.55]) add(new THREE.CylinderGeometry(0.018, 0.018, 3.6, 8), mats.steel, s, R + 1.65, 0);      // it hangs from the roof's beams
    const [c, x] = canvas(768, 768), W = 384; x.fillStyle = css("paper"); x.beginPath(); x.arc(W, W, W, 0, 7); x.fill(); x.fillStyle = x.strokeStyle = css("black");
    for (let i = 0; i < 60; i++) { const a = i * Math.PI / 30, big = i % 5 === 0; x.lineWidth = big ? 15 : 4; x.beginPath(); x.moveTo(W + Math.sin(a) * 358, W - Math.cos(a) * 358); x.lineTo(W + Math.sin(a) * (big ? 306 : 338), W - Math.cos(a) * (big ? 306 : 338)); x.stroke(); }
    x.font = `700 74px ${FACE}`; x.textAlign = "center"; x.textBaseline = "middle"; for (const n of [12, 3, 6, 9]) { const a = n * Math.PI / 6; x.fillText(String(n), W + Math.sin(a) * 250, W - Math.cos(a) * 250 + 4); }
    const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; const face = new THREE.MeshBasicMaterial({ map: t }); this.hands = [];
    for (const back of [0, 1]) {                                            // two faces: from the door, and from the gallery behind it
      const side = new THREE.Group(); side.rotation.y = back * Math.PI; this.root.add(side); const disc = new THREE.Mesh(new THREE.CircleGeometry(R, 56), face); disc.position.z = 0.102; side.add(disc);
      const hand = (L, w, z, m) => { const o = new THREE.Mesh(new THREE.BoxGeometry(w, L, 0.012).translate(0, L / 2 - 0.12, 0), m); o.position.z = z; side.add(o); return o; }; this.hands.push([hand(0.62, 0.062, 0.12, mats.black), hand(0.88, 0.042, 0.136, mats.black), hand(0.9, 0.014, 0.15, mats.copper)]);
      const pin = new THREE.Mesh(new THREE.CylinderGeometry(0.045, 0.045, 0.06, 20).rotateX(Math.PI / 2), mats.black); pin.position.z = 0.14; side.add(pin);
    }
    const [k, y] = canvas(640, 112); this.line = { k, y, t: new THREE.CanvasTexture(k), said: "" }; this.line.t.colorSpace = THREE.SRGBColorSpace; this.line.t.anisotropy = 8; const m = new THREE.MeshBasicMaterial({ map: this.line.t });
    add(new THREE.BoxGeometry(2.04, 0.37, 0.06), mats.black, 0, -R - 0.34, 0); for (const s of [1, -1]) add(new THREE.PlaneGeometry(2, 0.35), m, 0, -R - 0.34, s * 0.034).rotation.y = s > 0 ? 0 : Math.PI;
  }
  tick(now = new Date()) {
    const sec = Math.floor(now / 1000); if (sec === this.was) return; this.was = sec; const { h, m, s, name } = hour(now, this.zone, this.lang);
    for (const [a, b, c] of this.hands) { a.rotation.z = -((h % 12) + m / 60) * Math.PI / 6; b.rotation.z = -(m + s / 60) * Math.PI / 30; c.rotation.z = -s * Math.PI / 30; }
    const said = `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}|${name}`; if (said === this.line.said) return; this.line.said = said; const { k, y, t } = this.line, he = this.lang.startsWith("he"), [clock, zone] = said.split("|");
    y.fillStyle = css("black"); y.fillRect(0, 0, k.width, k.height); y.textBaseline = "middle"; y.font = `700 66px ${FACE}`; y.fillStyle = css("lime"); y.direction = "ltr"; y.textAlign = zone ? (he ? "right" : "left") : "center"; y.fillText(clock, zone ? (he ? k.width - 24 : 24) : k.width / 2, 60);
    if (zone) { y.fillStyle = css("paper"); y.direction = he ? "rtl" : "ltr"; y.textAlign = he ? "left" : "right"; let px = 44; do { y.font = `500 ${px}px ${FACE}`; px -= 3; } while (y.measureText(zone).width > k.width - 260 && px > 18); y.fillText(zone, he ? 24 : k.width - 24, 60); } t.needsUpdate = true;
  }
}

// the gallery's ceiling: its walls end at 8.7 m and the great roof is three metres over them, and between the two one saw the sky.
// It lifts off with the roof. Not in hall.js, whose light is baked: what it covers was lit as if it were there
export const LOW = 8.7;
export const over = () => { const ring = (r, from, to, n = 30) => [...Array(n + 1)].map((_, i) => { const a = from + (to - from) * i / n; return [A[0] + r * Math.cos(a), A[1] + r * Math.sin(a)]; }); return [...ring(RW - 0.06, 0.70, -0.0715), [25.4, -19.66], [25.4, -13.44], ...ring(RG + 0.04, 0.0756, 0.70)]; };      // the outline of the gallery's floor, a hand's width wider
export function ceiling(mats) { const h = new Heap(mats), o = over(); h.flat("soffit", o, LOW, false); h.flat("white", o, LOW + 0.12); const end = [o[0], o[o.length - 1]]; h.sheet("panel", end, LOW, TOP); h.sheet("panel", end.slice().reverse(), LOW, TOP); return h.done(); }

// the DGO's own name over the entrance, on the board that hangs there (hall.js), with its address under it
export function nameplate(words, dir) { const m = sign(words, { w: DOOR[3], h: DOOR[4], px: 170, back: "steel", dir }); m.position.set(DOOR[0], DOOR[1], DOOR[2] + 0.03); return m; }
