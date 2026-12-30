/* apps.js — «יישומי הלשכה»: the hall behind the wing, a desk for every app of the herd (DGO-4690, msg 9269).

   Nobody writes an app down here: whoever is in `herd` of GET /api/world has a desk, whichever computer runs him, and he who is
   given no more has none. A computer's desks stand together under its name, this DGO's first. On a desk's screen: the app's own
   glyph, his name, his computer, and whether it answers now. That is the display every app gets by itself. Whoever goes to a desk
   sits down to it, and the app itself opens on its screen, with the sign-in of whoever looks (post.js: one page at a time, given
   back when he goes away). All desks are three draws: what they are made of, their screens, and the names above them. */
import * as THREE from "three";
import { Heap, sign, css, canvas } from "./kit.js";
import { APPS } from "./hall.js";
import { Post } from "./post.js";
import { glyph } from "./icons.js";

export const W = 1.2, H = 0.75, MID = 1.22, LIFT = 0.2, DESK = [1.4, 0.7];                  // a desk's screen and its middle, how much it rises when it is turned to stand, and the desk
const FACE = "Heebo, Assistant, system-ui, sans-serif", TINT = ["book1", "book2", "book3", "book4"], INK = ["lime", "sky", "copper", "violet"], GLASS = -0.262;

/* where every desk stands. groups: how many apps each computer gives → for each a list of { x, z }, from the front row to the last,
   the first of a row on the side one reads from. A computer goes on in a row another began only when all of it fits there. */
export function plan(groups, { x0, x1, z0, z1 } = APPS, rtl = true) {
  const SIDE = 1.6, AISLE = 2.4, FRONT = 4.3, END = 2.6, long = z0 - z1 - FRONT - END;
  for (let half = 7; ; half++) {
    const row = half * 2, used = [], out = groups.map((n) => {
      const seats = []; let r = n < row ? used.findIndex((u) => u + n <= row) : -1; if (r < 0) { r = used.length; used.push(0); }
      for (let i = 0; i < n; i++) { if (used[r] === row) { r = used.length; used.push(0); } seats.push([used[r]++, r]); } return seats;
    });
    const step = Math.min(3.4, long / Math.max(1, used.length - 1)), pitch = (x1 - x0 - 2 * SIDE - AISLE) / row; if (step < 2.2 && pitch > 1.7) continue;
    return out.map((seats) => seats.map(([c, r]) => { const off = SIDE + pitch * (c + 0.5) + (c < half ? 0 : AISLE); return { x: rtl ? x1 - off : x0 + off, z: z0 - FRONT - r * step }; }));
  }
}

export class Apps {
  constructor(mats, ground, { T, N, touch, calm, level, src, here = "" }) {      // src: the address of a screen, by its name on the console he looks from · here: what that console adds to this DGO's own
    Object.assign(this, { mats, ground, T, N, level, src, here, tiles: null, key: "", desks: [], placed: new Map(), large: new Map(), of: new Map(), at: null, walls: [], built: null, root: new THREE.Group() });
    this.live = new Post(mats, ground, { src: null, T, touch, calm, own: false, w: W, h: H, mid: MID, lift: LIFT, auto: false }); this.live.root.visible = false; this.first = this.live; this.root.add(this.live.root);
    const s = sign([T("יישומי הלשכה", "The DGO's apps")], { w: 5.2, h: 0.86, back: "olive", dir: T("rtl", "ltr") }); s.position.set((APPS.x0 + APPS.x1) / 2, 6.35, APPS.z0 + 0.05); this.root.add(s);
  }
  get on() { return this.live.on; }

  take(herd) {                                               // → whether desks were built: the shadows are drawn again only then
    const list = [...herd].sort((a, b) => (b.home ? 1 : 0) - (a.home ? 1 : 0) || b.apps.length - a.apps.length).filter((h) => h.apps.length), key = JSON.stringify(list.map((h) => [h.id, h.he, h.up, h.apps.map((a) => [a.id, a.name, a.icon])])); if (key === this.key) return false; this.key = key;
    const { T, ground, mats } = this, spots = plan(list.map((h) => h.apps.length), APPS, T(true, false)); this.clear(); const h = new Heap(mats), root = this.built = new THREE.Group(), from = ground.walls.length;
    list.forEach((o, g) => o.apps.forEach((a, i) => { const { x, z } = spots[g][i], d = { id: a.id, name: T(a.name, a.name_en), icon: a.icon, x, z, g, up: o.up, here: o.here, office: T(o.he, o.en) }; this.desks.push(d); this.of.set(d.id, d); this.desk(h, d); }));
    root.add(h.done(), this.screens(this.desks)); for (const m of root.children[0].children) { m.castShadow = true; m.receiveShadow = true; }
    list.forEach((o, g) => {                                  // the computer's name hangs over the front row of its desks
      const front = spots[g].filter((p) => p.z === spots[g][0].z), x = (front[0].x + front[Math.min(front.length, 7) - 1].x) / 2, z = front[0].z - 0.2, w = 3.6, n = o.apps.length;
      const s = sign([T(o.he, o.en), o.up ? T(n === 1 ? "יישום אחד" : `${this.N(n)} יישומים`, n === 1 ? "one app" : `${this.N(n)} apps`) : T("לא מחובר עכשיו", "Not connected now")], { w, h: 0.72, back: o.up ? "black" : "steel", dir: T("rtl", "ltr") }); s.position.set(x, 3.05, z + 0.03); const b = new Heap(mats); b.box("black", x, 2.66, z, w + 0.06, 0.78, 0.05); for (const e of [-1.5, 1.5]) b.tube("steel", [x + e, 3.42, z], [x + e, APPS.top, z], 0.012, 5); root.add(s, b.done());
    });
    this.walls = ground.walls.slice(from); this.root.add(root); return true;
  }
  // the list is another one, and all the desks were built again: the one his page is on stays if it stands where it stood → where he is to be set down, when it does not
  again() {
    const a = this.at; if (!a) return ""; const d = this.get(a.key || a.id); if (d && d.x === a.x && d.z === a.z && (d.y || 0) === (a.y || 0) && (d.up === a.up || a.up)) { this.at = d; return ""; }      // a computer that went off leaves him the page he has
    const on = this.on; this.live.sit(false); this.leave(); this.at = null; return !on ? "" : d ? "app/" + (d.key || d.id) : "apps";
  }
  clear() {
    this.desks = []; this.of.clear(); if (!this.built) return; this.ground.drop(this.walls); this.walls = [];
    this.root.remove(this.built); this.built.traverse((o) => { if (!o.isMesh) return; o.geometry.dispose(); if (o.material.map && !Object.values(this.mats).includes(o.material)) { o.material.map.dispose(); o.material.dispose(); } }); this.built = null;
  }
  // what stands elsewhere and carries an app (build.js): a desk or a screen with a key, a height, a turn and maybe a size of its own
  lay(place, desks) { this.placed.set(place, desks); }
  get laid() { return [...this.placed.values()].flat(); }
  get(key) { return this.of.get(key) || this.laid.find((d) => d.key === key) || null; }
  alone(d) { const h = new Heap(this.mats), o = new THREE.Group(), at = { ...d, x: 0, z: 0 }; this.desk(h, at, false); o.add(h.done(), this.screens([at])); return o; }
  desk(h, { x, z, g }, stands = true) {                                     // a board on two steel legs, its edge in the colour of its computer, a screen, keys
    const [w, deep] = DESK; h.box("wood", x, 0.7, z, w, 0.04, deep); h.box(TINT[g % 4], x, 0.7, z + deep / 2 + 0.006, w, 0.04, 0.012); for (const s of [-1, 1]) { h.box("steel", x + s * (w / 2 - 0.08), 0.02, z, 0.05, 0.68, 0.05); h.box("steel", x + s * (w / 2 - 0.08), 0, z, 0.07, 0.02, deep - 0.08); }
    h.box("steel", x, 0.74, z - 0.27, 0.34, 0.012, 0.2); h.box("steel", x, 0.75, z - 0.31, 0.07, MID - 0.75, 0.03); h.box("black", x, MID - H / 2 - 0.02, z + GLASS - 0.02, W + 0.04, H + 0.04, 0.034); h.box("black", x, 0.74, z + 0.16, 0.4, 0.014, 0.13);
    if (stands) this.ground.block(x, z, w, deep, -1, 1.2);
  }
  picture(d, wide) { const [c, x] = canvas(wide, wide * H / W); this.paint(x, d, 0, 0, wide / 320); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return t; }      // the same face, for a screen of any size
  screens(desks) {                                                // all the screens are one picture, a piece of it each
    const n = desks.length, cw = this.level > 1 ? 400 : 320, ch = cw * H / W, cols = Math.min(n, Math.floor(4096 / cw)), [c, x] = canvas(cols * cw, Math.ceil(n / cols) * ch), pos = [], uv = [];
    desks.forEach((d, i) => {
      const u = i % cols, v = Math.floor(i / cols); this.paint(x, d, u * cw, v * ch, cw / 320);
      const u0 = u * cw / c.width, u1 = u0 + cw / c.width, v1 = 1 - v * ch / c.height, v0 = v1 - ch / c.height, q = [[-1, -1, u0, v0], [1, -1, u1, v0], [1, 1, u1, v1], [-1, 1, u0, v1]]; for (const j of [0, 1, 2, 0, 2, 3]) { pos.push(d.x + q[j][0] * W / 2, MID + q[j][1] * H / 2, d.z + GLASS); uv.push(q[j][2], q[j][3]); }
    });
    const t = new THREE.CanvasTexture(c), geo = new THREE.BufferGeometry(); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; geo.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); geo.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2)); const m = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ map: t, toneMapped: false })); m.name = "screens"; return m;
  }
  paint(x, d, px, py, k) {
    const X = 320, Y = 200, ink = d.up ? "paper" : "concrete", tint = INK[d.g % 4], fit = (text, s, w, weight) => { do { x.font = `${weight} ${s}px ${FACE}`; s -= 1; } while (x.measureText(text).width > w && s > 10); x.fillText(text, X / 2, 0); };
    x.save(); x.translate(px, py); x.scale(k, k); x.beginPath(); x.rect(0, 0, X, Y); x.clip(); x.fillStyle = css("black", 1.15); x.fillRect(0, 0, X, Y); x.fillStyle = css(tint, d.up ? 1 : 0.4); x.fillRect(0, 0, X, 7); glyph(x, d.icon, X / 2 - 29, 26, 58, css(d.up ? tint : "concrete", d.up ? 1 : 0.6));
    x.direction = this.T("rtl", "ltr"); x.textAlign = "center"; x.textBaseline = "middle"; x.fillStyle = css(ink); x.save(); x.translate(0, 122); fit(d.name, 34, X - 28, 700); x.restore(); x.fillStyle = css("concrete", d.up ? 0.95 : 0.7); x.translate(0, 166); fit(d.up ? d.office : d.office + this.T(" · לא מחובר עכשיו", " · not connected now"), 19, X - 28, 500); x.restore();
  }

  hit(ray) {                                                 // the desk a finger points at: the screen, and the board it stands on
    let best = null; const b = Apps.box, p = Apps.point; for (const d of [...this.laid, ...this.desks]) { const { w, d: deep, from, to } = d.box || { w: DESK[0], d: DESK[1], from: 0.6, to: MID + H / 2 + 0.03 }; b.min.set(d.x - w / 2, from, d.z - deep / 2); b.max.set(d.x + w / 2, to, d.z + deep / 2); if (!ray.ray.intersectBox(b, p)) continue; const far = p.distanceTo(ray.ray.origin); if (!best || far < best.far) best = { d, far }; } return best;
  }
  // the app's name on that console; null: it has no screen for it. A console that says nothing (tiles: null) is asked by the name the herd knows
  tile(d) {
    const id = d.id + (d.here ? this.here : ""), has = this.tiles; if (!has || has.has(id)) return id; const i = id.indexOf("."); return i > 0 && has.has(id.slice(0, i)) && id.slice(i + 1) === this.owner() ? id.slice(0, i) : null;
  }
  owner() {                                                  // whose console it is: its own apps stand in it by their bare name, and never by its name
    const of = new Map(); for (const d of this.desks) { const [, a, o] = (d.id + (d.here ? this.here : "")).match(/^([^.]+)\.(.+)$/) || []; if (!o) continue; const q = of.get(o) || of.set(o, { n: 0, far: 0 }).get(o); if (this.tiles.has(a)) q.n++; if (this.tiles.has(`${a}.${o}`)) q.far++; } return ([...of].filter(([, q]) => q.n && !q.far).sort((a, b) => b[1].n - a[1].n)[0] || [""])[0];
  }
  // the live screen that fits it: an app's own desk has one, and a wall or a screen on a stand one of its size, made when it is first asked for
  screen(d) {
    const s = d.size; if (!s) return this.first; const key = [s.w, s.h, s.mid].join(); let p = this.large.get(key); if (p) return p; p = new Post(this.mats, this.ground, { src: null, T: this.T, touch: this.first.touch, calm: this.first.calm, own: false, w: s.w, h: s.h, mid: s.mid, lift: Math.max(0, s.w / 2 + 0.12 - s.mid), auto: false }); p.root.visible = false; this.first.root.parent.add(p.root); this.large.set(key, p); return p;
  }
  page(d) { const id = d.up ? this.tile(d) : null; return id === null ? null : this.src(id, d.path || ""); }      // its address, or null where it has none now
  place(d, cam) { return this.screen(d).place(cam, [d.x, d.z], d.turn || 0, d.y || 0); }      // where one sits at it, for the picture he has now
  sit(d, cam) {                                                  // he sits down to a desk, or gets up from the one he sat at
    this.live.sit(false); if (!d) return null; const S = this.screen(d); if (S !== this.live) { this.leave(); this.live = S; this.at = null; } if (this.at !== d || !this.live.frame) { const id = d.up ? this.tile(d) : null, src = id === null ? null : this.src(id, d.path || ""); this.at = d; this.live.root.visible = true; this.live.move([d.x, d.z], d.turn || 0, { y: d.y || 0, src, title: d.name, words: src === null ? d.up ? id === null ? this.T("הלשכה שדרכה נכנסת לא מציגה אותו", "The DGO you came through does not show it") : this.T("אין קונסולה בכתובת הזאת", "No console at this address") : this.T("המחשב שלו לא מחובר עכשיו", "Its computer is not connected now") : this.T("נפתח…", "Opening…") }); }
    this.live.sit(true); this.live.tall = cam.aspect < 0.85; return this.place(d, cam);
  }
  leave() { this.live.leave(); this.live.root.visible = false; }
  tick(dt, cam, w, h, here, free) { if (!this.at) return; this.live.tick(dt, cam, w, h, here, free); if (!this.live.on && !this.live.frame) this.live.root.visible = false; }      // nobody sits there and no page is on it: the desk's own screen is seen again
  rests() { return this.live.rests(); }
}
Apps.box = new THREE.Box3(); Apps.point = new THREE.Vector3();
