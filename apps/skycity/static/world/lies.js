// lies.js — what lies before whoever works (DGO-4662). His conversation goes by on his screen; on the small one beside it the steps he
// took; a sheet for each task he is at; a cube for each picture, film and recording he handles; and the books are the context he holds.
// All of it is read off the conversation by desk.py: nothing here is set dressing. A touch on a sheet opens the task, on a cube with a
// picture the picture, on anything else the conversation (`hit`; what it opens on is main.js's).
import * as THREE from "three";
import { canvas, css, Heap } from "./kit.js";

const CUBES = 5, SIDEPX = 128, FACE = "Heebo, Assistant, system-ui, sans-serif", BOX = new THREE.BoxGeometry(1, 1, 1), TOP = 0.7555, KINDS = ["picture", "film", "sound"];
export const REACH = 7, CELL = [208, 292], SHEETS = [[-0.35, 0.17, 0.07], [0.36, 0.18, -0.09], [-0.6, 0.19, 0.15], [0.61, 0.17, -0.13]], SHEET = [0.2, 0.28], CUBE = 0.068, SIDE = { x: -0.64, y: 0.965, z: -0.2, turn: 0.6, w: 0.38, h: 0.28 };

export function rows(x, text, w, most) {                       // the words in rows of this width; the last one that fits says that there was more
  const out = []; let row = ""; const cut = (word) => { const p = []; while (word.length > 1 && x.measureText(word).width > w) { let n = Math.max(1, Math.floor(word.length * w / x.measureText(word).width)); while (n > 1 && x.measureText(word.slice(0, n)).width > w) n--; p.push(word.slice(0, n)); word = word.slice(n); } return [...p, word]; };      // a file's long name is one word
  for (const word of String(text || "").split(" ").flatMap(cut)) { const next = row ? row + " " + word : word; if (row && x.measureText(next).width > w) { out.push(row); row = word; } else row = next; }
  if (row) out.push(row); if (out.length > most) { out.length = most; out[most - 1] += "…"; } return out;
}
export const picture = (w, h) => { const [c, x] = canvas(w, h), t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; return { c, x, t }; };
export const quads = (n, places = SHEETS) => {                 // n sheets side by side in one picture, each on its place, one drawing for them all
  const p = [], u = [], at = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  for (let i = 0; i < n; i++) { const [x, z, turn] = places[i], [w, h] = SHEET; for (const [a, b] of [[0, 0], [1, 0], [1, 1], [0, 0], [1, 1], [0, 1]]) { at.set((a - 0.5) * w, 0, (0.5 - b) * h).applyAxisAngle(up, turn); p.push(at.x + x, TOP + 0.002 + i * 0.0015, at.z + z); u.push((i + a) / n, b); } }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(u, 2)); g.setAttribute("normal", new THREE.Float32BufferAttribute(p.map((_, i) => (i % 3 === 1 ? 1 : 0)), 3)); return g;
};
function cubes(n0) {                                           // the newest first, in a row between the screen's foot and the keys; each has its cell of the desk's own picture
  const p = [], n = [], u = [], g = new THREE.BufferGeometry(), one = BOX.toNonIndexed(), P = one.attributes.position, N = one.attributes.normal, U = one.attributes.uv, at = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  for (let i = 0; i < n0; i++) { const turn = Math.sin(i * 5) * 0.35; for (let j = 0; j < P.count; j++) { at.fromBufferAttribute(P, j).multiplyScalar(CUBE).applyAxisAngle(up, turn); p.push(at.x + (i - 2) * 0.1, at.y + TOP + CUBE / 2, at.z - 0.05); at.fromBufferAttribute(N, j).applyAxisAngle(up, turn); n.push(at.x, at.y, at.z); u.push((i + U.getX(j)) / CUBES, U.getY(j)); } }
  g.setAttribute("position", new THREE.Float32BufferAttribute(p, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(n, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(u, 2)); one.dispose(); return g;
}

export class Lies {
  constructor(root, mats, { T, HE, ACT, group, ROOT, CONSOLE = "", talk, src = ROOT === undefined ? null : (id, key) => `${ROOT}media/${encodeURIComponent(id)}/${encodeURIComponent(key)}` }) {      // src: where the picture of a cube is
    Object.assign(this, { root, mats, T, HE, ACT, group, src, CONSOLE, pageOf: talk, of: new Map() }); this.X = (w) => (HE ? w - 26 : 26);
    const s = new Heap(mats); s.box("black", 0, -SIDE.h / 2 - 0.012, -0.012, SIDE.w + 0.024, SIDE.h + 0.024, 0.018); s.box("steel", 0, TOP - SIDE.y, -0.02, 0.17, 0.012, 0.12); s.box("steel", 0, TOP - SIDE.y, -0.03, 0.035, 0.1, 0.02); this.stand = s.done();
    const [signs, x] = canvas(384, 128); this.signs = signs; ["sky", "violet", "lime"].forEach((k, i) => { const X = i * 128; x.fillStyle = css(k); x.fillRect(X, 0, 128, 128); x.fillStyle = css(k === "lime" ? "black" : "paper"); x.beginPath();
      if (i === 0) { x.moveTo(X + 18, 100); x.lineTo(X + 52, 44); x.lineTo(X + 74, 78); x.lineTo(X + 86, 62); x.lineTo(X + 110, 100); x.arc(X + 92, 36, 11, 0, 7); } else if (i === 1) { x.moveTo(X + 44, 30); x.lineTo(X + 98, 64); x.lineTo(X + 44, 98); } else [26, 60, 84, 48, 22].forEach((h, k) => x.rect(X + 20 + k * 19, 64 - h / 2, 11, h)); x.fill(); });
  }
  // his place, made when he first sits at it. At the group's table there is room for a small screen alone
  at(d) {
    let p = this.of.get(d); if (p) return p; const flat = (o, w, h) => new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.MeshBasicMaterial({ map: o.t }));
    p = { ...picture(640, 370), held: -1, said: "", tasks: [], g: new THREE.Group() }; p.m = flat(p, 0.82, 0.474); const G = this.group;
    if (d.stool) { const k = 0.98, a = Math.atan2(G.z - d.z, G.x - d.x); p.m.position.set(d.x + Math.cos(a) * k, 0.99, d.z + Math.sin(a) * k); p.m.rotation.set(-0.25, d.turn + Math.PI, 0, "YXZ"); p.m.scale.setScalar(0.72); }
    else {
      p.m.position.set(d.x, 1.17, d.z - 0.229); p.g.position.set(d.x, 0, d.z); p.pile = new THREE.Group(); p.side = picture(420, 310); p.steps = flat(p.side, SIDE.w, SIDE.h); const b = new THREE.Group(); b.position.set(SIDE.x, SIDE.y, SIDE.z); b.rotation.y = SIDE.turn; b.add(this.stand.clone(), p.steps);
      p.page = picture(CELL[0] * SHEETS.length, CELL[1]); p.sheets = new THREE.Mesh(quads(SHEETS.length), new THREE.MeshStandardMaterial({ map: p.page.t, roughness: 0.92 })); p.sheets.receiveShadow = true; p.sheets.visible = false; p.film = picture(SIDEPX * CUBES, SIDEPX); p.seen = new Set(); p.cubes = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshStandardMaterial({ map: p.film.t, roughness: 0.7 })); p.cubes.visible = false; p.g.add(p.pile, b, p.sheets, p.cubes);
    }
    this.root.add(p.m, p.g); this.of.set(d, p); return p;
  }
  // s: who sits there and what he does this minute; more: what desk.py read off his conversation, nothing yet from a server of before
  lay(d, s, more) {
    const p = this.at(d), m = more || {}, key = JSON.stringify([s.title, s.now, s.act, m]); p.id = s.id; p.title = s.title || ""; if (p.said === key) return this.books(d, p, s); p.said = key; this.talk(p, s, m.log || []);
    if (p.side) {
      this.walk(p, m.steps || []); const tasks = (m.tasks || []).slice(0, SHEETS.length), k = JSON.stringify(tasks); if (p.k !== k) { p.k = k; p.tasks = tasks; p.sheets.visible = !!tasks.length; p.sheets.geometry.setDrawRange(0, tasks.length * 6); this.pages(p); }
      const media = [...(m.media || [])].reverse().slice(0, CUBES), c = JSON.stringify(media); if (p.kinds !== c) { p.kinds = c; if ((p.media || []).length !== media.length) { p.cubes.geometry.dispose(); p.cubes.geometry = cubes(media.length); } p.media = media; p.cubes.visible = !!media.length; this.faces(p); }
    }
    this.books(d, p, s);
  }
  begin(x, w, h) { x.fillStyle = css("black", 1.1); x.fillRect(0, 0, w, h); x.direction = this.HE ? "rtl" : "ltr"; x.textAlign = this.HE ? "right" : "left"; x.textBaseline = "alphabetic"; }
  talk(p, s, log) {
    const { x, c, t } = p, W = c.width, H = c.height, X = this.X(W), HE = this.HE; this.begin(x, W, H);
    x.save(); x.beginPath(); x.rect(0, 98, W, H - 98); x.clip(); let y = H - 16; const word = (text, y) => x.fillText(text, X, y);
    if (s.now && s.act !== "write") { x.fillStyle = css("lime"); x.font = `400 22px ${FACE}`; const r = rows(x, s.now, W - 52, 2); y -= (r.length - 1) * 27; r.forEach((l, i) => word(l, y + i * 27)); y -= 40; }
    for (const [who, text] of [...log].reverse()) {                                                // the newest is at the bottom, and what was before it goes up and out
      if (y < 98) break; x.font = `${who === "you" ? 600 : 400} 24px ${FACE}`; const r = rows(x, text, W - (who === "you" ? 84 : 52), 3), h = r.length * 30, top = y - h + 6;
      if (who === "you") { const w = Math.max(...r.map((l) => x.measureText(l).width)) + 32; x.fillStyle = css("olive"); x.fillRect(HE ? W - 14 - w : 14, top - 8, w, h + 14); x.fillStyle = css("paper"); r.forEach((l, i) => x.fillText(l, HE ? W - 30 : 30, top + 22 + i * 30)); } else { x.fillStyle = css("paper"); r.forEach((l, i) => word(l, top + 22 + i * 30)); }
      y = top - (who === "you" ? 22 : 14);
    }
    if (!log.length && s.act === "write" && s.now) { x.fillStyle = css("paper"); x.font = `400 26px ${FACE}`; rows(x, s.now, W - 52, 5).forEach((l, i) => word(l, 136 + i * 34)); } x.restore();
    x.fillStyle = css(s.act === "think" ? "violet" : s.act === "read" ? "sky" : "olive"); x.fillRect(0, 0, W, 54); x.fillStyle = css("paper"); x.font = `700 30px ${FACE}`; word(this.ACT[s.act] || "", 38); x.textAlign = HE ? "left" : "right"; x.font = `500 22px ${FACE}`; x.fillText(String(s.model || "").replace(/^claude-/, ""), HE ? 26 : W - 26, 36);
    x.textAlign = HE ? "right" : "left"; x.fillStyle = css("concrete"); x.font = `600 23px ${FACE}`; word(rows(x, s.title || this.T("שיחה", "A conversation"), W - 52, 1)[0] || "", 86); t.needsUpdate = true;
  }
  // (one that did not come is asked for again, three times: on a busy machine the door says «none» of what it has)
  // a cube is of wood, and on each side of it the picture itself; of a film, a recording, or a picture the door does not hand over, a sign
  faces(p) {
    const { x, t } = p.film, S = SIDEPX; p.media.forEach(([kind, , key], i) => {
      const L = i * S; x.fillStyle = css("cedar"); x.fillRect(L, 0, S, S); x.fillStyle = css("cedarDark"); for (let j = 0; j < 6; j++) x.fillRect(L, 9 + j * 22, S, 2); const k = Math.max(0, KINDS.indexOf(kind)), at = [L + 12, 12, S - 24, S - 24]; x.drawImage(this.signs, k * 128, 0, 128, 128, ...at);
      if (!key || kind !== "picture" || !this.src) return; const img = new Image(), src = this.src(p.id, key) + "?small=1", his = () => !p.gone && p.media[i] && p.media[i][2] === key; let left = 3; img.onerror = () => { if (left-- > 0) setTimeout(() => { if (his()) img.src = src; }, 60000); }; img.onload = () => {
        if (!his()) return; const w = img.naturalWidth, h = img.naturalHeight, s = Math.min(w, h); if (!s) return; x.drawImage(img, (w - s) / 2, h > w ? 0 : (h - s) / 2, s, s, L + 8, 8, S - 16, S - 16); t.needsUpdate = true; p.seen.add(key); };      // of a tall screen, its top
      img.src = src;
    }); t.needsUpdate = true;
  }
  walk(p, steps) {
    const { x, c, t } = p.side, W = c.width, X = this.HE ? W - 40 : 40, arrow = this.HE ? W - 14 : 14; this.begin(x, W, c.height); x.font = `500 21px ${FACE}`; x.fillStyle = css("lime"); let y = c.height - 20;
    for (const step of [...steps].reverse()) { const r = rows(x, step, W - 60, 2); y -= (r.length - 1) * 26; if (y < 24) break; x.fillText(this.HE ? "‹" : "›", arrow, y); r.forEach((l, i) => x.fillText(l, X, y + i * 26)); y -= 37; x.fillStyle = css("concrete"); } t.needsUpdate = true;      // the last one is lit
  }
  pages(p) {
    const { x, t } = p.page, [w, h] = CELL; p.tasks.forEach(([key, name], i) => { const L = i * w; x.save(); x.beginPath(); x.rect(L, 0, w, h); x.clip(); x.fillStyle = css("paper"); x.fillRect(L, 0, w, h); x.fillStyle = css("olive"); x.fillRect(L, 0, w, 10); x.textBaseline = "alphabetic"; x.fillStyle = css("black"); x.textAlign = "center"; x.direction = "ltr"; let s = 40; do { x.font = `800 ${s}px ${FACE}`; s -= 2; } while (x.measureText(key).width > w - 24 && s > 16); x.fillText(key, L + w / 2, 58); x.fillRect(L + 14, 72, w - 28, 2);
      x.direction = this.HE ? "rtl" : "ltr"; x.textAlign = this.HE ? "right" : "left"; const z = this.size || 21, d = Math.round(z * 1.24); x.font = `${z > 21 ? 600 : 500} ${z}px ${FACE}`; const r = rows(x, name, w - 30, Math.floor(182 / d)); r.forEach((l, j) => x.fillText(l, this.HE ? L + w - 15 : L + 15, 76 + d + j * d)); x.fillStyle = css("concrete", 0.85); for (let y = 76 + d + r.length * d; y < h - 16; y += 24) x.fillRect(L + 15, y, y > h - 44 ? w * 0.5 : w - 30, 3); x.restore(); }); t.needsUpdate = true;
  }
  books(d, p, s) {                                             // two piles behind the sheets on his right: the left is the small screen's
    const n = Math.min(22, Math.round((s.held || 0) / 18000)); if (n === p.held || !p.pile) return; p.held = n; p.pile.clear();
    for (let i = 0; i < n; i++) { const b = new THREE.Mesh(BOX, this.mats[`book${(i * 7 + Math.round(Math.abs(d.x))) % 4 + 1}`]); b.scale.set(0.25 - (i % 3) * 0.02, 0.036, 0.17); b.position.set(0.66 + Math.sin(i * 3) * 0.012, TOP + 0.019 + (i >> 1) * 0.037, (i % 2 ? -0.1 : -0.3) + Math.cos(i * 5) * 0.008); b.rotation.y = Math.sin(i * 9) * 0.1; p.pile.add(b); }
  }
  clear(d) {
    const p = this.of.get(d); if (!p) return; this.of.delete(d); p.gone = true; this.root.remove(p.m, p.g);
    for (const m of [p.m, p.steps, p.sheets, p.cubes]) if (m) { m.geometry.dispose(); m.material.map.dispose(); m.material.dispose(); }
  }
  // what the finger is on, of what may be opened: → { far, id, title, task: [key, name] | null, media: [kind, name, key] | null: one that can be opened }
  open(l) { return l.task ? [this.CONSOLE + "/go/" + l.task[0], l.task.filter(Boolean).join(" · ")] : l.media ? [this.src(l.id, l.media[2]) + "?see=1", l.media[1]] : [this.pageOf(l.id, true), l.title]; }      // what a touch opens: its page, and its name
  hit(ray) {
    let best = null; for (const p of this.of.values()) for (const m of [p.sheets, p.cubes, p.steps, p.m]) {
      if (!m || !m.visible) continue; m.updateWorldMatrix(true, false); const h = ray.intersectObject(m, false)[0]; if (h && h.distance < REACH && (!best || h.distance < best.far)) best = { far: h.distance, id: p.id, title: p.title, task: m === p.sheets ? p.tasks[Math.floor(h.faceIndex / 2)] : null, media: (m === p.cubes && p.media.slice(Math.floor(h.faceIndex / 12), Math.floor(h.faceIndex / 12) + 1).find(([kind, , key]) => key && (kind !== "picture" || p.seen.has(key)))) || null };
    } return best;
  }
}
