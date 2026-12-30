/* start.js — the way in, and the desk it ends at (DGO-4671, DGO-4670).

   One flight: out of the sky, through the entrance, over the heads of whoever works, up the stair to the gallery and into the
   chair of whoever looks. Then his picture goes on into the telephone that stands there, or into the computer, until the page
   fills it. It is the page that stood on the desk all along (post.js), so nothing is opened twice, and a small bubble brings him
   back the same way.

   The screen he goes into has the very shape of the one he holds, so what stands on the desk is what he then has in his hand;
   and the telephone is as large as a telephone.

   What waits for him lies there on paper: a sheet for each open task on his name, the first of them nearest, and one that says how
   many there are. His own browser asks the DGO's projects for it (book.py): this city's server never hears of a task. A touch on a
   sheet opens it on the screen that stands there. */
import * as THREE from "three";
import { Heap, sign, col } from "./kit.js";
import { LOFT } from "./hall.js";
import { face } from "./post.js";
import { Lies, picture, quads, CELL } from "./lies.js";

export const MY = { x: 4.6, y: LOFT, z: -15.7, turn: Math.PI };                               // the middle of the desk; who sits at it looks over the whole hall
export const TOP = 0.755, EYE = 1.24, SEAT = 0.7;                                              // the desk's top, the eyes of whoever sits, how far behind the middle he sits
const PHONE = { h: 0.152, w: 0.152 * 0.46, x: 0, z: -0.06, tip: -0.3, turn: 0 }, BOARD = { h: 0.46, w: 0.82, x: -0.6, z: -0.16, y: 1.19, turn: 0.55 }, UP = new THREE.Vector3(0, 1, 0);

// his sheets, from the desk's middle: two lie by the telephone, and the first says how many there are
export const PAPERS = [[-0.2, -0.13, 0.12], [0.2, -0.12, -0.1], [0.43, -0.11, 0.07], [0.7, 0.13, -0.12], [-0.42, 0.2, 0.1], [-0.7, 0.18, -0.08]], ANEW = 120;      // …and for how long what is on them is believed, in seconds
const BOOK = "/timeline/book", FINE = 2, REACH = 5;                                            // the book of what waits (apps/project-pln/book.py) · how fine a sheet is written · from how far one is touched

// when he is there (seconds), where his eyes are, and what they look at
export const PATH = [
  [0, [-150, 262, 430], [0, 0, 0]], [1.5, [-62, 96, 176], [-4, 2, 10]], [2.7, [-19, 14, 66], [-10, 3, 16]], [3.5, [-14.9, 2.6, 33], [-11, 2.3, 8]],
  [4.0, [-14.4, 2.2, 22.8], [-7, 2.1, 4]], [4.8, [-9.8, 2.2, 7.4], [5, 2.6, -1]], [5.5, [5, 2.5, 2.2], [10, 3.7, -8]], [6.1, [10, 3.9, -5.4], [10, 5.4, -15]],
  [6.9, [10, 6.35, -13], [6, 5.4, -15.8]], [7.7, [7.5, 6.25, -17.3], [4.9, 5.4, -15.7]], [8.6, [MY.x, LOFT + EYE, MY.z - SEAT], [MY.x, LOFT + 1.12, MY.z + 1]]
];

// a smooth line through values that never goes past one of them: between two heights nobody dips under a floor. It stands still at both ends
export function smooth(t, v) {
  const n = t.length, h = [], d = [], m = [0]; for (let i = 0; i + 1 < n; i++) { h.push(t[i + 1] - t[i]); d.push((v[i + 1] - v[i]) / h[i]); }
  for (let i = 1; i + 1 < n; i++) { const a = 2 * h[i] + h[i - 1], b = h[i] + 2 * h[i - 1]; m.push(d[i - 1] * d[i] <= 0 ? 0 : (a + b) / (a / d[i - 1] + b / d[i])); } m.push(0);
  return (x) => {
    if (x <= t[0]) return v[0]; if (x >= t[n - 1]) return v[n - 1]; let i = 0; while (x > t[i + 1]) i++;
    const s = (x - t[i]) / h[i], q = s * s, c = q * s; return (2 * c - 3 * q + 1) * v[i] + (c - 2 * q + s) * h[i] * m[i] + (3 * q - 2 * c) * v[i + 1] + (c - q) * h[i] * m[i + 1];
  };
}
const line = (k) => { const t = PATH.map((p) => p[0]), c = [0, 1, 2].map((i) => smooth(t, PATH.map((p) => p[k][i]))); return (x) => c.map((f) => f(x)); };
export const LONG = PATH[PATH.length - 1][0], eyes = line(1), looks = line(2);

// a desk of the gallery: a thick top on two walls of it, drawers, a lamp; the chair, as at every desk of the house
function table(mats) {
  const h = new Heap(mats);
  h.box("walnut", 0, TOP - 0.055, 0, 2.1, 0.055, 0.86); for (const x of [-1, 1]) h.box("walnut", x * 1.02, 0, 0, 0.05, 0.7, 0.8); h.box("walnut", 0, 0.28, -0.36, 1.98, 0.42, 0.03);
  h.box("birch", -0.78, 0.18, 0.02, 0.42, 0.5, 0.66); for (const y of [0.2, 0.36, 0.52]) { h.box("walnut", -0.78, y, 0.355, 0.4, 0.145, 0.02); h.box("steel", -0.78, y + 0.1, 0.37, 0.12, 0.012, 0.012); }
  for (const [y, w, high, deep, off] of [[TOP, 0.26, 0.015, 0.18, 0.05], [TOP, 0.05, 0.24, 0.03, 0.05]]) h.box("steel", BOARD.x - Math.sin(BOARD.turn) * off, y, BOARD.z - Math.cos(BOARD.turn) * off, w, high, deep, BOARD.turn); h.box("black", 0, TOP + 0.001, 0.16, 0.42, 0.016, 0.14); h.box("black", 0.44, TOP + 0.001, 0.17, 0.06, 0.022, 0.1);      // a foot for the screen, keys, a mouse
  h.tube("steel", [0.84, TOP, -0.22], [0.84, TOP + 0.02, -0.22], 0.085, 20); h.tube("steel", [0.84, TOP, -0.22], [0.84, TOP + 0.36, -0.22], 0.009, 8); h.beam("steel", [0.84, TOP + 0.355, -0.22], [0.56, TOP + 0.4, -0.12], 0.014, 0.014); h.box("glow", 0.58, TOP + 0.385, -0.13, 0.2, 0.012, 0.05);
  h.box("seat", 0, 0.43, 0.72, 0.48, 0.06, 0.46); h.box("seat", 0, 0.52, 0.96, 0.46, 0.62, 0.05); h.tube("steel", [0, 0.06, 0.72], [0, 0.43, 0.72], 0.03, 8); for (let i = 0; i < 5; i++) { const a = i * 1.257; h.beam("steel", [0, 0.06, 0.72], [Math.cos(a) * 0.29, 0.05, 0.72 + Math.sin(a) * 0.29], 0.035, 0.03); }
  return h;
}

// the DGO's sign-in, for an app's own address: as the console does it before it opens one (silentSignIn), a page that nobody sees goes
// there and comes back signed in, where he is signed in to the DGO. Nothing in it is read
const door = (base) => new Promise((done) => {
  const f = document.createElement("iframe"), end = () => { clearTimeout(late); f.remove(); done(); }, late = setTimeout(end, 9000); f.hidden = true; f.tabIndex = -1; f.title = ""; f.setAttribute("aria-hidden", "true"); f.setAttribute("sandbox", "allow-scripts allow-same-origin allow-forms"); f.onload = () => setTimeout(end, 1500); f.src = base + "/.dgo/signed-in"; document.body.append(f);
});

export class Start {
  constructor(mats, ground, { T }) {
    const root = this.root = new THREE.Group(), c = Math.cos(MY.turn), s = Math.sin(MY.turn), at = (x, y, z) => new THREE.Vector3(MY.x + x * c + z * s, MY.y + y, MY.z - x * s + z * c);
    const wood = table(mats).done(), name = sign([T("השולחן שלי", "My desk")], { w: 0.62, h: 0.13, px: 520, back: "olive", dir: T("rtl", "ltr") }); name.position.set(0, 0.5, -0.38); name.rotation.y = Math.PI; const set = new THREE.Group(); set.add(wood, name); set.position.set(MY.x, MY.y, MY.z); set.rotation.y = MY.turn; root.add(set);

    // the two screens, as post.js knows one: a glass, what it says while no page is on it, its size, its middle and its turn
    const q0 = new THREE.Quaternion().setFromAxisAngle(UP, MY.turn), one = (o, high, wide, y, q, rim, deep, part) => {
      const g = new THREE.Group(), says = face(wide, high, T("הלשכה שלי", "My DGO"), T("נגיעה פותחת", "Touch to open"), T), glass = new THREE.Mesh(new THREE.PlaneGeometry(o.w, o.h), says), b = new Heap(mats); b.box("black", 0, -o.h / 2 - rim, -deep / 2 - 0.0008, o.w + 2 * rim, o.h + 2 * rim, deep); const body = b.done(); g.add(glass, body);
      const mid = at(o.x, y, o.z); g.position.copy(mid); g.quaternion.copy(q); root.add(g); if (part) root.add(part);
      return { g, glass, body, dark: says, w: o.w, h: o.h, w0: o.w, rim, y: 0, z: 0, desk: true, fit: true, stays: true, tall: o === PHONE, rest: (dark) => (dark ? says.say("", "") : says.say(T("הלשכה שלי", "My DGO"), T("נגיעה פותחת", "Touch to open"))), x0: mid.x, z0: mid.z, d: null, mid0: mid, q0: q, mid: mid.clone(), out: new THREE.Vector3(0, 0, 1).applyQuaternion(q), q: q.clone() };
    };
    const turned = (a) => q0.clone().multiply(new THREE.Quaternion().setFromAxisAngle(UP, a)); this.board = one(BOARD, 494, 880, BOARD.y, turned(BOARD.turn), 0.015, 0.02);
    const lean = turned(PHONE.turn).multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), PHONE.tip)), foot = new Heap(mats); foot.box("steel", 0, TOP, -0.01, 0.075, 0.008, 0.09); foot.box("steel", 0, TOP + 0.004, -0.035, 0.03, 0.085, 0.006, 0, 0, PHONE.tip);
    const stand = foot.done(); stand.position.copy(at(PHONE.x, 0, PHONE.z)); stand.rotation.y = MY.turn + PHONE.turn; this.phone = one(PHONE, 1044, 480, TOP + 0.09, lean, 0.004, 0.008, stand);
    root.traverse((o) => { if (o.isMesh && o !== name && o !== this.board.glass && o !== this.phone.glass) { o.castShadow = true; o.receiveShadow = true; } });

    ground.block(MY.x, MY.z, 2.1, 0.86, LOFT - 0.2, LOFT + 1); const p = at(0, 0, SEAT + 0.05); ground.block(p.x, p.z, 0.4, 0.4, LOFT - 0.2, LOFT + 1);
    this.desk = { x: MY.x, y: MY.y, z: MY.z, turn: MY.turn, who: null, screen: true, pair: [this.board, this.phone] }; const e = at(0, 0, SEAT); this.seat = { x: e.x, y: LOFT, z: e.z, turn: MY.turn + Math.PI, d: this.desk };
    const pen = this.page = picture(CELL[0] * PAPERS.length * FINE, CELL[1] * FINE), l = this.sheets = new THREE.Mesh(quads(PAPERS.length, PAPERS), new THREE.MeshStandardMaterial({ map: pen.t, roughness: 0.92, emissive: 0xffffff, emissiveMap: pen.t, emissiveIntensity: 0.42 })); pen.x.scale(FINE, FINE); l.receiveShadow = true; l.visible = false; l.position.set(MY.x, MY.y, MY.z); l.rotation.y = MY.turn; root.add(l); Object.assign(this, { T, tasks: [], next: 0, wait: 0, doors: 0 });
    this.long = LONG; this.landed = 0; this.place = { at: [e.x, LOFT, e.z], look: [MY.x, LOFT + 1.12, MY.z + 1] };
  }
  // ── on his screen: whoever touches on the way, and the bubble that is left of the world once he is in the page. `way` is the flight he is on, or null
  screen({ T, post, guest, way }) {
    Object.assign(this, { post, guest, way, inside: false, hushed: false, entries: 0 }); const box = this.box = document.createElement("div"), one = (id, name, inner, does) => { const b = document.createElement("button"); b.type = "button"; b.id = id; b.title = name; b.setAttribute("aria-label", name); b.innerHTML = inner; b.onclick = does; box.append(b); }; box.id = "out";
    one("out-back", T("חזרה לעולם", "Back to the world"), '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 21h18M5 21V9l5-3v15M10 21V4l5-2v19M15 21V8l4 2.4V21"/><path d="M7.5 11v.01M7.5 14.5v.01M12.5 7.5v.01M12.5 11v.01M12.5 14.5v.01M17 13v.01M17 16.5v.01"/></svg>', () => post.lean(false));
    one("out-x", T("להעלים את הבועה", "Put this bubble away"), "✕", () => box.classList.add("gone")); document.body.append(box);      // until the next time; his «back» still brings him out
    for (const how of ["pointerdown", "keydown", "wheel"]) addEventListener(how, (e) => { const f = way(); if (!f?.at) return; e.stopPropagation(); if (how !== "wheel") f.t = Math.max(f.t, f.for - 0.6); }, { capture: true, passive: true });      // he does not want the way, only its end: the touch says that and nothing else
    addEventListener("popstate", () => { if (this.inside && location.hash !== "#/desk/in") post.lean(false); });
  }
  // every picture: what is over it, and one place more in his «back» while he is in the page
  within(sits, now) {
    if (now >= this.next && (sits || !this.tasks.length)) this.read(window.SKY?.apps?.(), now);
    const quiet = !!this.way()?.at || (sits && now < this.landed); if (quiet !== this.hushed) document.body.classList.toggle("flies", this.hushed = quiet);
    if (this.post.goes === this.inside) return; this.inside = this.post.goes; if (this.next !== Infinity) this.next = Math.min(this.next, now + 3); if (this.inside) { if (!this.guest && location.hash !== "#/desk/in") { if (location.hash !== "#/desk") history.replaceState(null, "", "#/desk"); history.pushState(null, "", "#/desk/in"); this.entries = history.length; } return; }
    this.box.classList.remove("gone"); if (location.hash !== "#/desk/in") return; if (history.length === this.entries) history.back(); else history.replaceState(null, "", "#/desk");      // the page he was in has its own places in the same «back»: where it added some, ours is not the last, and is only renamed
  }
  // ── what waits for him. `apps`: the herd's (apps.js), for the address of its projects on the console he looks from. Its projects may
  // sleep, or not know him, or be of another city: his desk is then without paper, and they are asked again, each time a little later
  async read(apps, now) {
    if (!apps || !apps.desks.length) return; this.next = Infinity; let ok = false; try { ok = await this.ask(apps, location); } catch { /* not let in, or no answer */ }
    this.wait = ok ? 0 : Math.min(600, this.wait * 2 || 15); this.next = now + (ok ? ANEW : this.wait);
  }
  async ask(apps, here) {
    const d = apps.desks.find((d) => d.up && /^plane(\.|$)/.test(d.id)), id = d ? apps.tile(d) : null, src = id === null ? null : apps.src(id); if (!src) return false;
    const c = new URL(src, here.href), base = id.includes(".") || new URL(here.href).origin !== c.origin ? `${c.protocol}//${id}.${c.host}` : `${c.origin}/a/${id}`, how = { credentials: "include", cache: "no-store" }, get = () => fetch(`${base}${BOOK}.json?p=me`, how);
    let r; try { r = await get(); } catch (e) { if (new URL(base).origin === c.origin || this.doors > 2) throw e; this.doors++; await door(base); r = await get(); }      // every app has a door of its own, and his browser was not through this one yet
    if (r.status === 401) { await fetch(`${base}/api/users/me/`, { ...how, mode: "no-cors" }).catch(() => 0); r = await get(); }      // Plane knows him by the DGO's own sign-in, and gives this browser its session
    if (r.status === 401) this.spread([]); if (!r.ok) return false; const w = await r.json(), n = w.doing + w.wait, { T } = this, page = (path) => `${c.origin}/${c.hash}${path}`;      // the same place as `src`, in the whole console
    this.spread(n ? [[n.toLocaleString(), n === 1 ? T("משימה אחת מחכה לך", "One task waits for you") : T("משימות מחכות לך. נגיעה פותחת הכול", "Tasks wait for you. A touch opens them all"), page(BOOK + "?p=me")], ...w.first.map((t) => [t.ref, t.name, page(t.path)])] : []); return true;
  }
  spread(tasks) {
    const was = JSON.stringify(this.tasks); this.tasks = tasks.slice(0, PAPERS.length); this.sheets.visible = !!this.tasks.length; if (JSON.stringify(this.tasks) === was) return;
    this.sheets.geometry.setDrawRange(0, this.tasks.length * 6); Lies.prototype.pages.call({ HE: this.T(true, false), size: 29 }, this);      // read from his chair, on a phone: larger than on the desks one passes
  }
  // the sheet a finger is on: [what it is, its words, its page], or null
  paper(ray) { const h = this.sheets.visible ? ray.intersectObject(this.sheets, false)[0] : null; return h && h.distance < REACH ? this.tasks[Math.floor(h.faceIndex / 2)] || null : null; }
  // …opened on the screen he sits before: the console is there already, and only goes to another place in it, in the place it has in his «back»
  open([, , src]) { const p = this.post; if (p.frame) p.frame.contentWindow.location.replace(src); else p.page0 = src; p.lean(true); }
  free() { return this.desk.who ? [] : [this.seat]; }
  // his eyes at that second of the flight
  lay(cam, t) { const p = eyes(t), l = looks(t); cam.position.set(...p); cam.rotation.set(Math.atan2(l[1] - p[1], Math.hypot(l[0] - p[0], l[2] - p[2])), Math.atan2(p[0] - l[0], p[2] - l[2]), 0); }
}

// ── the desks of the others, along the rail on both sides of his (DGO-4670): one for each person of the DGO who was here this month
// (people.py says which), with his name on it, and whoever is in the world now sits at it. The wood of all is one draw a material ──
export const ROW = [1.4, -1.8, 14.9, -5, 18.1, -8.2, 21.3, -11.4, -14.6, -17.8], WAY = -17.7, STAIR = [10, -14.2];
export class Folk {
  constructor(mats, ground, crew, { T, calm, me, gone, built }) {
    Object.assign(this, { ground, crew, T, calm, me, gone, built, of: new Map() }); const root = this.root = new THREE.Group(), h = table(mats), q = new THREE.Quaternion().setFromAxisAngle(UP, BOARD.turn), up = (o, y, turn, tip) => new THREE.Matrix4().compose(new THREE.Vector3(o.x, y, o.z), new THREE.Quaternion().setFromAxisAngle(UP, turn).multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), tip)), new THREE.Vector3(1, 1, 1));
    const back = new THREE.Vector3(0, 0, -0.012).applyQuaternion(q); h.box("black", BOARD.x + back.x, BOARD.y - BOARD.h / 2 - 0.015, BOARD.z + back.z, BOARD.w + 0.03, BOARD.h + 0.03, 0.02, BOARD.turn); h.box("black", PHONE.x, TOP, PHONE.z - 0.02, PHONE.w, PHONE.h, 0.008, 0, 0, PHONE.tip);
    const many = (g, m) => { const o = new THREE.InstancedMesh(g, m, ROW.length); o.count = 0; o.frustumCulled = false; root.add(o); return o; };
    this.wood = h.done().children.map((m) => { const o = many(m.geometry, m.material); o.castShadow = o.receiveShadow = true; return o; });
    this.glass = many(new THREE.PlaneGeometry(BOARD.w, BOARD.h).applyMatrix4(up(BOARD, BOARD.y, BOARD.turn, 0)), new THREE.MeshBasicMaterial({ map: sign([T("הלשכה הדיגיטלית", "The DGO"), T("מחובר עכשיו", "Here now")], { w: BOARD.w, h: BOARD.h, px: 500, back: "olive", dir: T("rtl", "ltr") }).material.map })); this.glass.setColorAt(0, col("black"));
  }
  // list: [{name, desk, here, ago}] · first: they are where they are, and nobody comes in
  take(list, first) {
    const M = new THREE.Matrix4(), S = new THREE.Vector3(1, 1, 1), Q = new THREE.Quaternion().setFromAxisAngle(UP, MY.turn); let more = false;
    for (const p of list) {
      const x = ROW[p.desk]; if (x === undefined) continue; let d = this.of.get(p.desk);
      if (!d) { if (Math.hypot(this.me.x - x, this.me.z - MY.z) < 2 && this.me.y > LOFT - 1) continue; d = { x, n: this.of.size, a: null, name: "" }; this.of.set(p.desk, d); this.ground.block(x, MY.z, 2.1, 0.86, LOFT - 0.2, LOFT + 1); this.ground.block(x, MY.z - SEAT - 0.05, 0.4, 0.4, LOFT - 0.2, LOFT + 1); M.compose(new THREE.Vector3(x, LOFT, MY.z), Q, S); for (const o of [...this.wood, this.glass]) { o.setMatrixAt(d.n, M); o.instanceMatrix.needsUpdate = true; o.count = this.of.size; } more = true; }      // nobody has a desk set down on him: when he moved on
      if (d.name !== p.name) {                               // his name, to the hall and, small, to whoever walks behind
        this.bare(d); if (d.a) this.off(d); d.name = p.name;
        const b = d.plate = sign([p.name], { w: 0.62, h: 0.13, px: 420, back: "black", dir: /[\u0590-\u05ff]/.test(p.name) ? "rtl" : "ltr" }), c = b.clone(); b.position.set(x, LOFT + 0.5, MY.z + 0.38); c.scale.setScalar(0.5); c.position.set(-0.7, TOP - 0.465, -0.5); c.rotation.set(0.25, Math.PI, 0, "YXZ"); b.add(c); this.root.add(b);
      }
      const g = { sure: true, on: p.on, pages: [{ site: this.T("סקיי סיטי", "Sky City"), path: "/", ago: p.ago }], ...p.g, id: "person/" + p.name, who: p.name, name: p.name }; if (d.a) d.a.g = g;
      if (p.here && (!d.a || d.a.out)) this.on(d, g, first); else if (!p.here && d.a && !d.a.out) this.out(d);
      this.glass.setColorAt(d.n, p.here ? new THREE.Color(1, 1, 1) : col("black", 0.5)); this.glass.instanceColor.needsUpdate = true;
    }
    for (const [desk, d] of this.of) if (!list.some((p) => p.desk === desk)) { if (d.a && !d.a.out) this.out(d); this.bare(d); this.glass.setColorAt(d.n, col("black", 0.5)); this.glass.instanceColor.needsUpdate = true; }
    if (more) this.built();
  }
  on(d, g, first) {
    const sits = () => Object.assign(a, { x: d.x, z: MY.z - SEAT, turn: MY.turn + Math.PI, pose: "type", home: true, path: null }), a = d.a || (d.a = this.crew.add({ x: STAIR[0], z: STAIR[1], y: LOFT, tint: "sky", seed: d.x + 20 })); Object.assign(a, { g, out: false });
    if (first || this.calm) sits(); else this.crew.send(a, [[STAIR[0], WAY], [d.x, WAY], [d.x, MY.z - SEAT - 0.5]], sits);
  }
  out(d) { const a = d.a; Object.assign(a, { out: true, home: false, pose: "stand" }); if (this.calm) return this.off(d); this.crew.send(a, [[d.x, WAY], [STAIR[0], WAY], STAIR], () => { if (d.a === a && a.out) this.off(d); }); }
  bare(d) { const b = d.plate; d.plate = null; d.name = ""; if (b) { this.root.remove(b); b.geometry.dispose(); b.material.map.dispose(); b.material.dispose(); } }      // a desk of nobody
  off(d) { const a = d.a; d.a = null; this.crew.drop(a); this.gone(a); }
}
