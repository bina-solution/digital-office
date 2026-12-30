/* street.js — the neighbours of Cloud Boulevard (DGO-4576): every other DGO of the herd is a house on its plot.

   A house is built from what is true: a bay of its front for every app the DGO gives (at least two storeys), the app's name on
   the bay, the DGO's name over the door and on the board beside it. Its lamps burn when the DGO answers now; when it does not,
   the rooms are dark and the board says so. The shape comes from the DGO's own id, so a house looks the same tomorrow. */
import * as THREE from "three";
import { Heap, sign, canvas, css, chance } from "./kit.js";

const W = 19, D = 13.5, BAYS = 6, MOST = 7, HALL = 4.8, STOREY = 3.7, IN = 1.5, FACE = "Heebo, Assistant, system-ui, sans-serif";

// The console this page stands in, and what this DGO's apps are called there. A linked DGO's console opens the page at a name of
// its own (skycity.<this DGO>.console.…), and there a bare /go/ would ask this app; any console may open it as a path (/a/skycity…).
export function consoleOf(l) {                               // → base: "" the same address, null none is known · here: ".<this DGO>" on another's console
  const far = l.host.match(/^[^.]+\.([^.]+)\.(console\..+)$/), path = l.pathname.match(/^\/a\/[^/.]+(\.[^/]+)?/);
  return far ? { base: `${l.protocol}//${far[2]}`, here: "." + far[1] } : { base: path ? "" : null, here: (path && path[1]) || "" };
}
// …and whether this page is a guest of the owner's phone: its console stands in no guest's frame (edge.go, `foreign`), and neither does another guest (link/use.go)
export const guest = (l) => /^[^.]+\.[^.]+\.console\.localhost$/.test(l.hostname);

export const number = (n, T) => (n ? T(`שדרות ענן ${n}`, `${n} Cloud Boulevard`) : T("שדרות ענן", "Cloud Boulevard"));      // a house's address; the network gives the number

export class Street {
  constructor(mats, ground, plots, words) { Object.assign(this, { mats, ground, plots, words, of: new Map(), root: new THREE.Group() }); }

  take(list) {                                                // → whether something was built: the shadows are drawn again only then
    const now = new Map(list.filter((n) => this.plots.has(n.plot)).map((n) => [n.id, n])); let changed = false;
    for (const [id, h] of this.of) if (!now.has(id)) { this.drop(h); this.of.delete(id); changed = true; }
    for (const [id, n] of now) {
      const key = JSON.stringify([n.plot, n.up, n.he, n.en, n.apps.map((a) => [a.id, a.name])]), was = this.of.get(id); if (was && was.key === key) { was.n = n; continue; }
      if (was) this.drop(was); const h = this.build(n); Object.assign(h, { n, key }); this.of.set(id, h); this.root.add(h.root); changed = true;
    }
    for (const [no, p] of this.plots) p.free.visible = ![...this.of.values()].some((h) => h.n.plot === no);
    return changed;
  }
  drop(h) { for (const w of h.walls) this.ground.walls.splice(this.ground.walls.indexOf(w), 1); this.root.remove(h.root); h.root.traverse((o) => { if (!o.isMesh) return; o.geometry.dispose(); if (o.userData.own) { o.material.map.dispose(); o.material.dispose(); } }); }
  // from where the first of them is seen: the pavement across the road, before his front
  seat() { const [h] = [...this.of.values()].sort((a, b) => a.n.no - b.n.no), { x, z } = this.plots.get(h ? h.n.plot : 4), s = z > 50 ? 1 : -1; return { at: [x + 3, 0, 50 - s * 6.6], look: [x - 0.4, 6, z - s * D / 2] }; }
  hit(ray) { const r = ray.intersectObjects([...this.of.values()].map((h) => h.box), false)[0]; return r ? { n: [...this.of.values()].find((h) => h.box === r.object).n, far: r.distance, at: r.point } : null; }

  build(n) {
    // drawn as if the street were in front of it (z grows towards the street), then turned to face the road
    const { x, z, face } = this.plots.get(n.plot), h = new Heap(this.mats), r = chance([...n.id].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7)), T = this.words.pick, root = new THREE.Group();
    const bay = W / BAYS, F = D / 2, back = 1 + Math.floor(r() * 2); let floors = 1, step, spots;
    const skin = ["slats", "concrete", "flags"][Math.floor(r() * 3)], fins = ["timber", "steel", "slats"][Math.floor(r() * 3)], up = !!n.up;
    // as many storeys as his apps fill
    const base = (f) => (f ? HALL + (f - 1) * STOREY : 0), right = (f) => (step && f >= floors - step ? W / 2 - bay * 2 : W / 2);           // the top storeys stand back, and leave a terrace
    do { floors++; step = floors > 2 ? back : 0; spots = []; for (let f = 0; f < floors; f++) for (let i = 0; i < Math.round((right(f) + W / 2) / bay); i++) if (f || Math.abs(i - (BAYS - 1) / 2) > 1) spots.push([f, i]); } while (spots.length < n.apps.length && floors < MOST);
    for (let f = 0; f < floors; f++) {
      const y = base(f), H = f ? STOREY : HALL, R = right(f), L = -W / 2, w = R - L, mx = (L + R) / 2, wall = F - IN - (f ? 0 : 0.9);
      h.box("concrete", mx, y + H - 0.32, 0, w + 0.5, 0.32, D + 0.5);                                                                   // the slab over it, out past the glass
      h.box("floor", mx, y + 0.01, 0.4, w - 0.6, 0.03, D - 1.2);
      h.box(skin, L + 0.15, y, 0, 0.3, H - 0.32, D); h.box(skin, R - 0.15, y, 0, 0.3, H - 0.32, D); h.box(skin, mx, y, -F + 0.15, w, H - 0.32, 0.3);
      h.box(up ? "white" : "black", mx, y, -F + 4.2, w - 0.6, H - 0.32, 0.15);                                                           // the rooms' far wall: what is seen through the glass
      h.box("glass", mx, y + 0.05, wall, w - 0.6, H - 0.4, 0.05); h.box("steel", mx, y + H - 0.46, wall, w - 0.6, 0.12, 0.12); h.box("steel", mx, y, wall, w - 0.6, 0.1, 0.12);
      for (let i = 0; i <= Math.round(w / bay * 2); i++) h.box("steel", L + 0.3 + (w - 0.6) * i / Math.round(w / bay * 2), y, wall, 0.06, H - 0.32, 0.11);
      for (let i = 0; i < Math.round(w / bay); i++) {
        const c = L + bay * (i + 0.5); h.box(i % 2 ? "walnut" : "timber", c - 0.5, y + 0.74, wall - 2.2, 1.7, 0.05, 0.75); for (const s of [-0.75, 0.75]) h.box("steel", c - 0.5 + s, y, wall - 2.2, 0.05, 0.74, 0.6);
        h.box("black", c - 0.5, y + 0.86, wall - 2.45, 0.72, 0.42, 0.03); h.box("walnut", c + 0.9, y, -F + 4.5, 1, 2.1, 0.4); for (let k = 0; k < 3; k++) h.box(["book1", "book2", "book3", "book4"][Math.floor(r() * 4)], c + 0.9, y + 0.42 + k * 0.56, -F + 4.72, 0.7, 0.3, 0.06);
        if (up) for (const zz of [wall - 1.4, wall - 4.2]) h.box("glow", c, y + H - 0.42, zz, 1.5, 0.05, 0.16);
      }
      if (f) {                                                                                                                             // a rail on the slab's edge, and fins from slab to slab
        h.box("glass", mx, y, F + 0.08, w, 1.02, 0.03); h.box("steel", mx, y + 1.02, F + 0.08, w, 0.05, 0.06);
        for (let i = 0; i <= BAYS * 2; i++) { const c = L + 0.12 + (W - 0.24) * i / (BAYS * 2); if (c < R && (i % 2 || r() > 0.35)) h.box(fins, c, y, F - 0.1, 0.09, H - 0.32, 0.34); }
      } else for (let i = 0; i <= BAYS; i += 2) h.tube("concrete", [L + 0.5 + (W - 1) * i / BAYS, 0, F - 0.45], [L + 0.5 + (W - 1) * i / BAYS, H - 0.3, F - 0.45], 0.24, 16);
      if (R < W / 2) for (let i = 0; i < 5; i++) if (f === floors - step) { const c = R + 0.9 + i * 1.1; h.box("walnut", c, y, F - 0.7, 0.9, 0.5, 0.6); for (let k = 0; k < 9; k++) h.beam(k % 2 ? "leaf" : "leafDark", [c - 0.35 + r() * 0.7, y + 0.45, F - 0.7], [c - 0.45 + r() * 0.9, y + 0.8 + r() * 0.5, F - 0.95 + r() * 0.5], 0.1, 0.04); }
      if (R < W / 2 && f === floors - step) { h.box("glass", (R + W / 2) / 2, y, F + 0.08, W / 2 - R, 1.02, 0.03); h.box("steel", (R + W / 2) / 2, y + 1.02, F + 0.08, W / 2 - R, 0.05, 0.06); h.box("glass", W / 2 + 0.1, y, 0, 0.03, 1.02, D); }
    }
    const roof = base(floors - 1) + STOREY, RR = right(floors - 1), top = floors > 1 ? roof : HALL;
    for (const [bx, bz, bw, bd] of [[(RR - W / 2) / 2, F, RR + W / 2 + 0.5, 0.2], [(RR - W / 2) / 2, -F, RR + W / 2 + 0.5, 0.2], [-W / 2, 0, 0.2, D], [RR, 0, 0.2, D]]) h.box("concrete", bx, top, bz, bw, 0.5, bd);
    h.box(skin === "concrete" ? "slats" : "concrete", -W / 2 + 3.4, 0, -F + 2.2, 4.4, top + 2.3, 3.6);                                    // the lift's tower
    for (let i = 0; i < Math.floor((RR + W / 2 - 7) / 2); i++) for (const zz of [-3.6, -0.6]) h.box("black", -W / 2 + 7.4 + i * 2, top + 0.42, zz, 1.7, 0.05, 1.9, 0, 0, 0.32);
    // the way in: a canopy with the DGO's name in letters of light, doors, and a path from the pavement
    h.box("walnut", 0, HALL - 1.35, F + 0.7, bay * 2.1, 0.16, 3); for (const s of [-1, 1]) h.tube("steel", [s * bay, 0, F + 2], [s * bay, HALL - 1.35, F + 2], 0.05, 10);
    h.box("paving", 0, -0.08, F + 2.4, bay * 1.7, 0.11, 6.2); for (const s of [-1, 1]) { h.box("steel", s * 0.95, 0, F - IN - 0.88, 0.08, 2.5, 0.14); h.box("walnut", s * 0.12, 1, F - IN - 0.8, 0.05, 0.9, 0.07); } if (up) for (const s of [-1, 0, 1]) h.box("glow", s * 1.6, HALL - 1.37, F + 0.9, 0.22, 0.03, 0.22);
    const name = T(n.he, n.en), over = sign([name], { w: 5.4, h: 0.95, px: 128, back: "black", ink: up ? "lamp" : "concrete" }); over.position.set(0, HALL - 0.72, F + 2.24); over.userData.own = true; root.add(over);
    // the bays' names: one picture for the whole front
    const [c, g] = canvas(1536, 64 * Math.max(1, floors)), tex = new THREE.CanvasTexture(c); g.fillStyle = css("black"); g.fillRect(0, 0, c.width, c.height); g.textAlign = "center"; g.textBaseline = "middle"; g.direction = T("rtl", "ltr"); g.fillStyle = css(up ? "paper" : "concrete");
    const extra = n.apps.length - spots.length, more = extra > 0 ? "+" + (extra + 1) : "", pos = [], uv = []; n.apps.slice(0, spots.length).forEach((a, k) => {
      const [f, i] = spots[k], u0 = i / BAYS, v0 = f / floors, cx = -W / 2 + bay * (i + 0.5), w2 = bay * 0.44, y = f ? base(f) + 0.3 : HALL - 0.86, zz = f ? F + 0.13 : F - IN - 0.8, hh = w2 * 2 * 64 / 256; let s = 40; const text = more && k === spots.length - 1 ? more : T(a.name, a.name_en); do { g.font = `600 ${s}px ${FACE}`; s -= 2; } while (g.measureText(text).width > 236 && s > 14); g.fillText(text, (i + 0.5) * 256, (f + 0.52) * 64);
      const q = [[cx - w2, y, u0, 1 - v0 - 1 / floors], [cx + w2, y, u0 + 1 / BAYS, 1 - v0 - 1 / floors], [cx + w2, y + hh, u0 + 1 / BAYS, 1 - v0], [cx - w2, y + hh, u0, 1 - v0]]; for (const j of [0, 1, 2, 0, 2, 3]) { pos.push(q[j][0], q[j][1], zz); uv.push(q[j][2], q[j][3]); }
    });
    tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 8; const names = new THREE.BufferGeometry(); names.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); names.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2)); const front = new THREE.Mesh(names, new THREE.MeshBasicMaterial({ map: tex })); front.userData.own = true; root.add(front);
    // the board by the path
    const b = sign([name, this.words.state(n)], { w: 2.2, h: 1.1, back: up ? "olive" : "steel" }); b.position.set(bay * 1.6, 1.5, F + 3.4); b.userData.own = true; root.add(b); for (const s of [-0.8, 0.8]) h.box("steel", bay * 1.6 + s, 0, F + 3.34, 0.07, 1.4, 0.07);

    root.add(h.done({ cast: ["glass", "glow"] })); root.position.set(x, 0, z); root.rotation.y = face; root.updateMatrixWorld(true);
    const box = new THREE.Mesh(new THREE.BoxGeometry(W, top, D), new THREE.MeshBasicMaterial()); box.position.set(x, top / 2, z); box.rotation.y = face; box.updateMatrixWorld(true);      // what a finger touches: never drawn
    const from = this.ground.walls.length, k = Math.cos(face), glass = F - IN - 0.9; this.ground.block(x, z + k * (glass - F) / 2, W, F + glass, -1, 30);          // the rooms, the side walls that stand out past the glass, the columns
    for (const s of [-1, 1]) this.ground.wall([x + s * (W / 2 - 0.15), z + k * glass], [x + s * (W / 2 - 0.15), z + k * F], -1, 30); for (let i = 0; i <= BAYS; i += 2) this.ground.block(x - W / 2 + 0.5 + (W - 1) * i / BAYS, z + k * (F - 0.45), 0.4, 0.4, -1, 30);
    return { root, box, top, walls: this.ground.walls.slice(from) };
  }
}
