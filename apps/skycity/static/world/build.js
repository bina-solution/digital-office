/* build.js — what people put in the world, and where it stands (DGO-4701, msg 9269).

   Two places are built in: the floor one is on, and the city with the DGO in it. Each is a list of records, kept by this DGO
   (built.py) and seen by everybody who comes: { i: its own id, p: which piece (pieces.js), x, z, y: above the place's floor, t: its
   turn in degrees, and what it holds: app + path, or text }. An app's floor that nobody touched is not empty: `plain` says what
   stands there by itself, and those are pieces as any other, so they too are moved, copied and taken away.

   Everything that stands still is poured into one body, a draw for each material whatever number of things there are. Only what is
   held in the hand, what turns, and pictures are bodies of their own. The hand's own screen is workshop.js. */
import * as THREE from "three";
import { Heap } from "./kit.js";
import { APPS } from "./hall.js";
import { CAB, floorY } from "./tower.js";
import { PIECE, RATIO, made, written } from "./pieces.js";
import { facing, plate } from "./stations.js";

export const MOST = 200, STEP = 15, TOP = 0.74, FLOOR = "floor/";                              // things in one place · degrees of one turn · an app's desk
const RAD = Math.PI / 180, { x0, x1, z0, z1 } = APPS, KEEP = ["i", "p", "x", "z", "y", "t", "app", "path", "name", "text", "pics"],MX = (x0 + x1) / 2, MZ = (z0 + z1) / 2;
const round = (v) => Math.round(v * 100) / 100, spin = (t) => ((Math.round(t) % 360) + 360) % 360;

// a floor its app furnished (giving.py, DGO-4700): records in metres from the floor's middle. A piece that shows an app shows this one, unless it names another
// (who: of its own DGO, else of another of the herd, and what nobody here has is left out); and whatever the app says, every computer that runs it has its desk,
// one beside the other
function furnished(f, d, list, who) {
  const at = list.find((r) => r.p === "desk") || { x: -1.8, z: 0, t: 90 }, c = Math.cos((at.t || 0) * RAD), s = Math.sin((at.t || 0) * RAD), dgo = d.id.includes(".") ? d.id.slice(d.id.indexOf(".")) : "", set = (r, more) => ({ y: 0, t: 0, ...r, ...more, i: "own:" + (more.i || r.i), x: round(MX + (more.x ?? r.x)), z: round(MZ + (more.z ?? r.z)) });
  return [...list.filter((r) => r.p !== "desk" && PIECE.has(r.p)).map((r) => { const h = PIECE.get(r.p).holds, app = r.app ? who(r.app, dgo) : r.path || ((h === "app" || h === "both") && !r.text) ? d.id : ""; return app === null ? null : set(r, app ? { app } : {}); }).filter(Boolean), ...f.on.map((q, i) => { const by = (i - (f.on.length - 1) / 2) * 2.3; return set({ p: "desk", t: at.t || 0 }, { i: "desk:" + q.id, app: q.id, x: at.x + c * by, z: at.z - s * by }); })];
}
// what stands on an app's floor by itself: what the app says, and when it says nothing its name on a wall one sees from the lift, a desk for each computer that runs it, places to sit and look out, green
export function plain(f, { floors = {}, faces = {}, who = (app, dgo) => app + dgo } = {}) {
  const says = f.on.find((d) => floors[d.id]?.length); if (says) return furnished(f, says, floors[says.id], who);
  const seen = !!faces[f.key];                               // there is how it looks: it hangs between two columns, and the bench before it
  const X = 35.4, on = f.on, one = (i, p, x, z, t = 0, more = {}) => ({ i: "own:" + i, p, x: round(x), z: round(z), y: 0, t, ...more });
  return [one("name", "plaque", X, MZ, 90, { app: on[0].id }), one("round", "disc", X + 6, MZ), ...on.map((d, i) => one("desk:" + d.id, "desk", X + 6, MZ + (i - (on.length - 1) / 2) * -2.3, 90, { app: d.id })),
    ...(seen ? [one("seen", "mural", MX, z1 + 1.2, 0, { app: on[0].id })] : []), ...[seen ? [MX, z1 + 6, 0] : [MX - 4, z1 + 2.2, 0], [MX + (seen ? 8 : 7), z1 + 2.2, 0], [x0 + 2.2, MZ, 90], [MX, z0 - 2.2, 0]].map(([x, z, t], i) => one("bench:" + i, "longbench", x, z, t)), ...[[x0 + 2, z1 + 2.2], [x0 + 2, z0 - 2.2], [x1 - 2.4, z1 + 2.2], [X + 0.6, MZ + 7.4], [X + 0.6, MZ - 7.4]].map(([x, z], i) => one("pot:" + i, "pot", x, z))];
}

// a picture an app named, once for all who show it; an app that slept, or a server that has just risen, is asked again
const pictures = new Map(), load = (url) => new Promise((ok, no) => { const i = new Image(); i.onload = () => (i.decode ? i.decode() : Promise.resolve()).then(() => ok(i), () => ok(i)); i.onerror = () => no(new Error("no picture")); i.src = url; });
export const brings = (ROOT, waits = [3000, 12000]) => (app, path) => {
  const url = `${ROOT}pic/${encodeURIComponent(app)}?at=${encodeURIComponent(path)}`; let p = pictures.get(url); if (p) return p; p = waits.reduce((q, ms) => q.catch(() => new Promise((r) => setTimeout(r, ms)).then(() => load(url))), load(url)); pictures.set(url, p); p.catch(() => pictures.delete(url)); if (pictures.size > 48) pictures.delete(pictures.keys().next().value); return p;
};
// a screen shows the app: the picture fills it, from the top down
const cover = (t, img) => { const c = t.image, k = Math.max(c.width / img.width, c.height / img.height); c.getContext("2d").drawImage(img, (c.width - img.width * k) / 2, 0, img.width * k, img.height * k); t.needsUpdate = true; };

// a shape is made once; every thing of its kind is that shape, set down and turned
const shapes = new Map();
function shape(p, make, mats, key) { let s = shapes.get(key); if (!s) { const h = new Heap(mats); make(h); shapes.set(key, s = h.of); } return s; }
// what the apps give of their own shape (giving.py `shapes`) is a piece as the core's; one that came otherwise than it was is made anew → whether anything is new
function given(list) { let any = false; const seen = new Set(); for (const s of list) { if (seen.has(s.id)) continue; seen.add(s.id); const was = PIECE.get(s.id), key = JSON.stringify(s); if (was && was.key !== undefined ? was.key === key : was) continue; PIECE.set(s.id, { ...made(s), key }); shapes.delete(s.id); any = true; } return any; }
export function pour(h, of, x, y, z, turn) {
  const c = Math.cos(turn), s = Math.sin(turn);
  for (const [mat, a] of of) { const b = h.of.get(mat) || h.of.set(mat, { p: [], n: [], u: [] }).get(mat); for (let i = 0; i < a.p.length; i += 3) { const px = a.p[i], pz = a.p[i + 2], nx = a.n[i], nz = a.n[i + 2]; b.p.push(x + px * c + pz * s, y + a.p[i + 1], z - px * s + pz * c); b.n.push(nx * c + nz * s, a.n[i + 1], nz * c - nx * s); } for (const u of a.u) b.u.push(u); }
}
export const reach = (p, t) => { const c = Math.abs(Math.cos(t * RAD)), s = Math.abs(Math.sin(t * RAD)); return [(c * p.w + s * p.d) / 2, (s * p.w + c * p.d) / 2]; };      // half of what it takes, east and north
const over = (r, p, x, z, more = 0) => { const c = Math.cos(r.t * RAD), s = Math.sin(r.t * RAD), dx = x - r.x, dz = z - r.z; return Math.abs(dx * c - dz * s) < p.w / 2 + more && Math.abs(dx * s + dz * c) < p.d / 2 + more; };      // is a spot on it

export class Place {
  constructor({ mats, ground, T, N, apps, me, pic = null, look = () => null }) {      // pic: brings a picture · look: whose pictures of an app there are, and which
    Object.assign(this, { mats, ground, T, N, apps, me, pic, look, key: "", y: 0, f: null, list: [], held: null, words: null, signs: new Map(), desks: [], fans: [], walls: [], rises: [], wait: [], root: new THREE.Group() });
    ground.floor((x, z) => { for (const [r, p] of this.rises) if (over(r, p, x, z)) return this.y + r.y + p.rise; return null; });
  }
  put(key, y, f, list) { if (this.key !== key) this.words = null; Object.assign(this, { key, y, f, list, held: null }); this.root.position.y = y; this.draw(); }
  wipe(g = this.root) { const keep = new Set(Object.values(this.mats)); for (const o of [...g.children]) { g.remove(o); o.traverse((m) => { if (!m.isMesh && !m.isLineSegments) return; m.geometry.dispose(); if (!keep.has(m.material)) { m.material.map?.dispose(); m.material.dispose(); } }); } }
  draw() {                                                   // all of it but what is held
    this.wipe(); this.signs = new Map(); this.ground.drop(this.walls); this.walls = []; this.rises = []; this.wait = []; this.fans = []; this.desks = []; const h = new Heap(this.mats), out = new Set(this.held ? [this.held, ...this.under(this.held)] : []);
    for (const r of this.list) { const p = PIECE.get(r.p); if (!p || out.has(r)) continue; this.one(h, this.root, r, p, this.desks); if (p.rise) this.rises.push([r, p]); else if (!p.flat && !p.small) { if (this.shuts(r, p)) this.wait.push([r, p]); else this.side(r, p); } }
    const g = h.done(); if (g.children.length) this.root.add(g); this.apps.lay(this, this.desks);
  }
  // the app's word of what is so now: a thing that shows it is written anew, and where one was added or taken away the place is drawn again → whether anything is seen of it
  tell(words) {
    const was = this.words || {}, ids = new Set([...Object.keys(was), ...Object.keys(words || {})]), same = (k) => JSON.stringify(was[k]) === JSON.stringify(words?.[k]), moved = [...ids].filter((k) => !same(k)); this.words = words; if (!moved.length) return false;
    if (!this.held && moved.some((k) => !!was[k] !== !!words?.[k] && this.list.some((r) => r.i === "own:" + k && !PIECE.get(r.p)?.draw))) this.draw(); else for (const k of moved) this.signs.get("own:" + k)?.again(words?.[k]); return true;
  }
  side(r, p) { const from = this.ground.walls.length; this.ground.block(r.x, r.z, p.w, p.d, this.y + r.y - 0.5, this.y + r.y + Math.max(1.2, p.h), r.t * RAD); this.walls.push(...this.ground.walls.slice(from)); }
  shuts(r, p) { return Math.abs(this.me.ground - this.y - r.y) < 2 && over(r, p, this.me.x, this.me.z, 0.36); }      // nobody is shut inside a thing that came to where he stands: it has its sides once he stepped out
  app(r) { const d = this.apps.of.get(r.app); return r.app ? { id: r.app, name: r.name || d?.name || r.app, icon: d?.icon || "box", g: d?.g || 0, up: !!d && d.up, here: !!d && d.here, office: d?.office || "" } : null; }
  one(h, root, r, p, desks) {                                // one thing, into the body of them all; what is a body of its own, beside it
    const turn = r.t * RAD, app = this.app(r), own = (o) => { const g = new THREE.Group(); g.position.set(r.x, r.y, r.z); g.rotation.y = turn; g.add(o); root.add(g); return o; };
    const face = app && !r.text ? r.pics ? { of: r.app, pics: r.pics } : r.path ? null : this.look(r.app) : null, shows = (map, F) => face && this.pic && this.pic(face.of, F.h > F.w ? face.pics.at(-1) : face.pics[0]).then((img) => cover(map, img), () => {});      // how the app looks when it is open: its own pictures, or those another app holds of it. A page of it that is no picture's says its name
    if (p.id === "desk") { if (app) own(this.apps.alone(app)).traverse((o) => { if (o.material?.map?.image?.getContext && !Object.values(this.mats).includes(o.material)) shows(o.material.map, { w: 1.6, h: 1 }); }); } else pour(h, shape(p, p.make, this.mats, p.id), r.x, r.y, r.z, turn);
    if (p.spin) { const b = new Heap(this.mats), g = new THREE.Group(); for (const [mat, a] of shape(p, p.spin.make, this.mats, p.id + "~")) b.of.set(mat, a); g.add(b.done()); g.position.set(0, p.spin.y, p.spin.z); this.fans.push(own(g)); }
    const now = this.words?.[String(r.i).replace(/^own:/, "")]; if (p.draw) this.signs.set(r.i, own(facing(p, r, { T: this.T, app, now }))); else if (now) this.signs.set(r.i, own(plate(p, { T: this.T, now })));      // what is so now with it, as its app says (standing.py)
    if (p.face && !p.draw && (app || r.text || p.holds === "app")) { const F = p.face, screen = app && p.holds === "app" && p.id !== "plaque", map = screen && F.w > F.h ? this.apps.picture(app, !face ? F.w > 1 ? 640 : 320 : F.w > 3 ? 1200 : F.w > 1 ? 960 : 512) : written(p, app || r.text ? r : { ...r, text: this.T("לבחור יישום", "Choose an app") }, { T: this.T, app, shots: face && this.pic ? face.pics.map((at) => () => this.pic(face.of, at)) : [], storey: this.f ? this.T(`קומה ${this.N(this.f.n + 1)} מתחת לעיר`, `Floor ${this.N(this.f.n + 1)} under the city`) : "" }), m = new THREE.Mesh(new THREE.PlaneGeometry(F.w, F.h), new THREE.MeshBasicMaterial({ map, toneMapped: false })); m.position.set(0, F.y, F.z); m.rotation.x = F.lean || 0; own(m); if (screen) shows(map, F); }
    if (desks && app && (p.holds === "app" || p.live) && p.id !== "plaque") { const [w, d] = reach(p, r.t).map((v) => v * 2), y = this.y + r.y; desks.push({ ...app, key: "+" + r.i, path: r.path || "", x: r.x, z: r.z, y, turn, small: !p.live, box: { w, d, from: y, to: y + p.h }, size: p.id === "desk" || !p.live ? null : { w: p.face.w, h: p.face.w / RATIO, mid: p.face.y } }); }
  }

  // ── what stands on what: a table that goes takes along what lies on it ──
  top(r) { const p = PIECE.get(r.p); return p ? p.top ?? null : null; }
  under(r) { const t = this.top(r), p = PIECE.get(r.p); if (t === null) return []; const mine = this.list.filter((k) => k !== r && Math.abs(k.y - r.y - t) < 0.02 && over(r, p, k.x, k.z, 0.02)); return [...mine, ...mine.flatMap((k) => this.under(k))]; }
  high(x, z, small, but = []) { let best = null; for (const r of this.list) { const t = this.top(r); if (t === null || but.includes(r) || (!small && !PIECE.get(r.p).rise) || !over(r, PIECE.get(r.p), x, z)) continue; if (best === null || r.y + t > best) best = r.y + t; } return best; }      // the highest there is to set a thing on
  spot(ray, small, but = []) {                               // where a finger points: a floor, or for a small thing a table
    const o = ray.origin, d = ray.direction; for (let t = 0.5; t < 42; t += t < 9 ? 0.05 : 0.2) { const x = o.x + d.x * t, y = o.y + d.y * t, z = o.z + d.z * t; let g = this.ground.at(x, z, y); if (small) { const s = this.high(x, z, true, but); if (s !== null && (g === null || this.y + s > g)) g = this.y + s; } if (g !== null && y - g < 0.05) return [x, g - this.y, z]; } return null;
  }
  pick(ray) {                                                // the thing a finger points at: its box, asked where it stands
    let best = null; const o = new THREE.Vector3(), R = new THREE.Ray(), hit = new THREE.Vector3(), b = new THREE.Box3(), up = new THREE.Vector3(0, 1, 0);
    for (const r of this.list) { const p = PIECE.get(r.p); if (!p) continue; o.set(r.x, this.y + r.y, r.z); R.origin.copy(ray.origin).sub(o).applyAxisAngle(up, -r.t * RAD); R.direction.copy(ray.direction).applyAxisAngle(up, -r.t * RAD); const pad = p.small ? 0.05 : 0; b.min.set(-p.w / 2 - pad, 0, -p.d / 2 - pad); b.max.set(p.w / 2 + pad, Math.max(p.h, 0.03) + pad, p.d / 2 + pad); if (!R.intersectBox(b, hit)) continue; const far = hit.distanceTo(R.origin) + (p.flat ? 0.5 : 0); if (!best || far < best.far) best = { r, far }; } return best;
  }
  // may it stand there: → "" or why not. A floor has edges, and the lift's door is left free
  fits(r, f = this.f) {
    const p = PIECE.get(r.p), [w, d] = reach(p, r.t); if (f && (r.x - w < x0 + 0.1 || r.x + w > x1 - 0.1 || r.z + d > z0 - 0.1 || r.z - d < z1 + 0.1)) return "edge"; if (p.flat) return ""; const c = CAB.w / 2;
    return r.x + w > CAB.x - c - 1.3 && r.x - w < CAB.x + c + 0.1 && Math.abs(r.z - CAB.z) < c + 0.1 + d ? "lift" : "";
  }
  inside(r, f = this.f) { if (!f) return; const [w, d] = reach(PIECE.get(r.p), r.t), on = (v, a, b) => round(a > b ? (a + b) / 2 : Math.min(b, Math.max(a, v))); r.x = on(r.x, x0 + 0.12 + w, x1 - 0.12 - w); r.z = on(r.z, z1 + 0.12 + d, z0 - 0.12 - d); }
  tick(dt) { for (const f of this.fans) f.rotation.z -= dt * 9; if (this.wait.length) this.wait = this.wait.filter(([r, p]) => this.shuts(r, p) || this.side(r, p)); }
}

export class Built {
  constructor({ mats, ground, T, N, apps, tower, me, ROOT, changed }) {
    Object.assign(this, { T, apps, tower, me, ROOT, changed, on: false, kept: new Map(), marks: null, asked: new Map(), risen: null, floors: {}, faces: {}, learnt: -1e9, hand: new THREE.Group() }); const alias = (id) => String(id).split(".")[0], one = { mats, ground, T, N, apps, me, pic: brings(ROOT), look: (id) => this.faces[alias(id)] || null };
    this.who = (name, dgo) => { if (name.includes(".")) return apps.of.has(name) ? name : null; if (apps.of.has(name + dgo)) return name + dgo; const same = apps.desks.filter((d) => alias(d.id) === name); return (same.find((d) => apps.page(d) !== null) || same.find((d) => d.up) || same[0])?.id || null; };      // an app by the name its DGO calls it: that DGO's own, else another's of the herd
    this.city = new Place(one); this.city.key = "city"; this.floor = new Place(one); this.mats = mats; this.edge = null;
    tower.dress = (f) => { if (this.on) this.stop?.(); if (!f) return this.floor.put("", 0, null, []); this.look(this.floor, FLOOR + f.key, floorY(f.n), f); this.need(FLOOR + f.key); this.learn(); };      // the tower says which floor is to be furnished, and when it is cleared
    this.said = -1e9; this.asks = false;
    tower.keeps = (f) => this.on && this.floor.key === FLOOR + f.key && !!(this.floor.f = f);      // the list of the apps changed under the hands of one who builds: his floor stays as it is
  }
  get here() { return this.tower.n >= 0 ? this.floor : this.city; }
  // what stands in a place: what was kept, and a desk for a computer that came since
  of(key, f) { const k = this.kept.get(key), own = f ? plain(f, this).filter((r) => { this.floor.inside(r, f); return this.floor.fits(r, f) !== "lift"; }) : []; if (!k || !(k.v || k.made)) return own; const has = new Set([...k.known, ...k.pieces.filter((r) => r.p === "desk").map((r) => r.app)]); return [...k.pieces.map((r) => ({ ...r, y: r.y || 0, t: r.t || 0 })), ...own.filter((r) => r.p === "desk" && !has.has(r.app))]; }
  look(place, key, y, f) { place.put(key, y, f, this.of(key, f)); this.changed(); if (place === this.city && this.shows) this.learn(); }
  get shows() { return !!this.floor.f || this.city.list.some((r) => r.app || !PIECE.has(r.p)); }      // there is something here that what the apps say is seen on
  // how the apps' floors begin, and how the apps look: asked when a floor is entered or a screen stands in the city, once a minute at most. The floor he is on takes what came, unless somebody built there; while one builds nothing is taken, and it is asked again after
  async learn() {
    if (performance.now() - this.learnt < 60000) return; this.learnt = performance.now();
    try { const r = await fetch(this.ROOT + "api/pieces", { credentials: "same-origin", cache: "no-store" }), d = await r.json(); if (!r.ok || !d.ok) return; if (d.asking) { this.learnt = -1e9; clearTimeout(this.again); this.again = setTimeout(() => this.shows && this.learn(), 6000); } if (this.on) return void (this.learnt = -1e9); const p = this.floor, says = () => JSON.stringify(p.f ? plain(p.f, this) : null), was = says(), seen = JSON.stringify(this.faces); this.floors = d.floors || {}; this.faces = d.faces || {}; const k = this.kept.get(p.key), other = given(Object.values(d.shapes || {}).flat()) || JSON.stringify(this.faces) !== seen;
      if (p.f && !(k && (k.v || k.made)) && says() !== was) this.look(p, p.key, p.y, p.f); else if (p.f && other) p.draw(); if (other && this.city.list.length) this.city.draw(); } catch { this.learnt = -1e9; /* asked again on the next floor */ }
  }
  // ── kept by this DGO: a version for every place that was ever built in; what is newer than what one has is brought ──
  note(marks) { if (!marks) return; this.marks = marks; this.need("city"); if (this.floor.key) this.need(this.floor.key); }
  need(key) {
    const v = this.marks ? this.marks[key] || 0 : 0, k = this.kept.get(key); if (this.asked.has(key)) return this.asked.get(key); if (this.on || (k ? k.v >= v : !v)) return Promise.resolve(); const ask = async () => {
      try { const r = await fetch(this.ROOT + "api/built?at=" + encodeURIComponent(key), { credentials: "same-origin", cache: "no-store" }), d = await r.json(); if (r.ok && d.ok && !this.on) this.take(key, d); } catch { /* asked again with the next word of who is here */ } finally { this.asked.delete(key); } }; const p = ask(); this.asked.set(key, p); return p;
  }
  async ready() { const key = this.here.key; await this.need(key); return this.here.key === key && ((this.marks?.[key] || 0) === 0 || this.kept.has(key)); }      // he begins to build on what stands there, never on what he has not seen
  take(key, d) {
    this.kept.set(key, { v: d.v, pieces: d.pieces || [], known: d.known || [] }); for (const p of [this.city, this.floor]) if (p.key === key) { if (p.held) { this.lies = []; p.wipe(this.hand); this.hand.removeFromParent(); } this.look(p, key, p.y, p.f); }
    const a = this.apps.at, d1 = a && a.key && this.apps.get(a.key); if (a && a.key && !(d1 && d1.x === a.x && d1.z === a.z && d1.id === a.id)) this.risen?.();      // the screen he sat at was taken away
  }
  // what is to be kept, as it is this moment: he may be on another floor when its turn to be sent comes, and what he did is here at once whatever the way takes
  now(place) { const k = this.kept.get(place.key), s = { key: place.key, pieces: place.list.map((r) => Object.fromEntries(KEEP.filter((n) => r[n] !== undefined && r[n] !== "").map((n) => [n, r[n]]))), known: [...new Set([...(k ? k.known : []), ...(place.f?.on || []).map((d) => d.id)])] }; this.kept.set(s.key, { v: k ? k.v : 0, pieces: s.pieces, known: s.known, made: true }); return s; }
  async save({ key, pieces, known }) {                       // → "" kept · "late" somebody else built here meanwhile, and his is what stands now · else what went wrong
    try {
      const r = await fetch(this.ROOT + "api/built", { method: "PUT", credentials: "same-origin", headers: { "content-type": "application/json" }, body: JSON.stringify({ at: key, v: this.kept.get(key)?.v || 0, pieces, known }) }), d = await r.json();
      if (r.status === 409) { this.take(key, d); return "late"; } if (!r.ok || !d.ok) return d.detail || String(r.status); this.kept.get(key).v = d.v; if (this.marks) this.marks[key] = d.v; return "";
    } catch (e) { return e.message || "?"; }
  }

  // ── the hand: one thing is held, drawn apart from the rest with a line round it, and goes where a finger says ──
  hold(r, fresh = false) {
    const p = this.here, kids = p.under(r); this.place = p; this.lies = kids.map((k) => { const c = Math.cos(r.t * RAD), s = Math.sin(r.t * RAD), dx = k.x - r.x, dz = k.z - r.z; return { k, x: dx * c - dz * s, z: dx * s + dz * c, y: k.y - r.y, t: k.t - r.t }; }); if (fresh) p.list.push(r); p.held = r; p.draw(); p.root.parent.add(this.hand); this.show(); this.changed();
  }
  show() {                                                   // what is in the hand, drawn anew: another thing, or another picture on it
    const p = this.place, r = p.held, P = PIECE.get(r.p); p.wipe(this.hand); const h = new Heap(this.mats), at = { ...r, x: 0, y: 0, z: 0, t: 0 }, fans = p.fans; p.one(h, this.hand, at, P, null); for (const l of this.lies) p.one(h, this.hand, { ...l.k, x: l.x, y: l.y, z: l.z, t: l.t }, PIECE.get(l.k.p), null); p.fans = fans;
    const box = new THREE.BoxGeometry(P.w + 0.06, Math.max(P.h, 0.04) + 0.04, P.d + 0.06), e = this.edge = new THREE.LineSegments(new THREE.EdgesGeometry(box), new THREE.LineBasicMaterial()); box.dispose(); e.position.y = Math.max(P.h, 0.04) / 2; this.hand.add(h.done(), e); this.follow();
  }
  follow() {                                                 // the hand's thing where its record says, and all that lies on it with it → "" or why it may not stay there
    const p = this.place, r = p.held, c = Math.cos(r.t * RAD), s = Math.sin(r.t * RAD); for (const l of this.lies) Object.assign(l.k, { x: round(r.x + l.x * c + l.z * s), z: round(r.z - l.x * s + l.z * c), y: round(r.y + l.y), t: spin(r.t + l.t) });
    this.hand.position.set(r.x, p.y + r.y, r.z); this.hand.rotation.y = r.t * RAD; const why = p.fits(r); this.edge.material.color.set(why ? this.no : this.yes); return why;
  }
  aim(ray) { const r = this.place.held; return this.place.spot(ray, !!PIECE.get(r.p).small, [r, ...this.lies.map((l) => l.k)]); }
  from(ray) { const s = this.aim(ray), r = this.place.held; return s && [r.x - s[0], r.z - s[2]]; }      // a finger took it by its side: it does not jump to be under it
  to(ray, [ox, oz] = [0, 0]) {
    const p = this.place, r = p.held, s = this.aim(ray); if (!s) return false; Object.assign(r, { x: round(s[0] + ox), z: round(s[2] + oz) }); p.inside(r); const g = p.ground.at(r.x, r.z, p.y + s[1] + 0.05), on = PIECE.get(r.p).small ? p.high(r.x, r.z, true, [r, ...this.lies.map((l) => l.k)]) : null; r.y = round(Math.max(g === null ? s[1] : g - p.y, on !== null && on <= s[1] + 0.8 ? on : -99)); return true;
  }
  turn(by) { const r = this.place.held; r.t = spin(r.t + by); this.place.inside(r); return this.follow(); }
  drop() { const p = this.place; if (!p || !p.held) return; p.held = null; this.lies = []; p.wipe(this.hand); this.hand.removeFromParent(); p.draw(); this.changed(); }
  away() { const p = this.place, r = p.held, t = p.top(r); for (const k of t === null ? [] : p.under(r)) k.y = round(k.y - t); p.list = p.list.filter((q) => q !== r); this.drop(); }      // what lay on it comes down to where it stood
  before(p) {                                                // where a new thing comes: a few steps before him, its face to him
    const me = this.me, far = p.small ? 1.7 : Math.max(3.4, Math.min(7, Math.max(p.w, p.h) * 1.1 + 1.6)), here = this.here, r = { x: round(me.x - Math.sin(me.yaw) * far), z: round(me.z - Math.cos(me.yaw) * far), t: spin(Math.round(me.yaw / RAD / STEP) * STEP), p: p.id }, [ax, az] = [r.x, r.z], free = () => p.small || p.flat || !here.list.some((q) => { const P = PIECE.get(q.p); if (!P || P.flat || P.rise || P.small) return false; const [a, b] = reach(p, r.t), [c, d] = reach(P, q.t); return Math.abs(q.x - r.x) < a + c && Math.abs(q.z - r.z) < b + d; });
    for (const k of [0, 1, -1, 2, -2, 3, -3]) { const by = k * (p.w + 0.3); Object.assign(r, { x: round(ax + Math.cos(me.yaw) * by), z: round(az - Math.sin(me.yaw) * by) }); here.inside(r); if (free()) break; }      // beside what stands there, not in it
    const g = here.ground.at(r.x, r.z, me.ground + 0.5), s = p.small ? here.high(r.x, r.z, true) : null; r.y = round(Math.max(g === null ? me.ground - here.y : g - here.y, s ?? -99)); return r;
  }
  // what is so now with the things of the floor he is on: asked twice a minute while he is there and looks. An app that has no such word is asked no more on this visit
  async state() {
    const p = this.floor, app = p.f?.on.find((d) => this.floors[d.id]?.length)?.id, key = app && p.key, t = performance.now(); if (this.told !== key) Object.assign(this, { told: key, mute: false, said: -1e9, turns: 0 }); if (!app) return;
    if (p.words && t - this.heard > 120000 && p.tell(null)) this.changed();      // nobody answered for so long: an old word is a lie
    if (this.mute || this.asks || document.hidden || t - this.said < (p.words || this.turns > 5 ? 30000 : 4000)) return; this.asks = true; this.said = t; this.turns++;
    try { const r = await fetch(this.ROOT + "api/now?app=" + encodeURIComponent(app), { credentials: "same-origin", cache: "no-store" }), d = await r.json(); if (p.key !== key || !r.ok) return; this.heard = performance.now(); this.mute = d.now === null; if (p.tell(d.now && Object.keys(d.now).length ? d.now : null)) this.changed(); if (p.words) this.turns = 0; } catch { /* asked again */ } finally { this.asks = false; }
  }
  tick(dt) { this.city.tick(dt); this.floor.tick(dt); this.state(); }
}
