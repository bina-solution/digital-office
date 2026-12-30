/* map.js — where one is (DGO-4738, msg 9363): a small map in the corner that turns with him, the whole map behind it, and a place marked
   on it: the way there is drawn on both and on the floor of the world, and he may be walked along it, by the stairs and by the lift.

   How it looks is chart.js; the names are the places' own. What is built, moved or let is on the map by itself.
   It comes once the world stands (`LATER` in shelf.py), and the first screen does not wait for it. */
import * as THREE from "three";
import { css, col } from "./kit.js";
import { Chart, STAGE, badge, fade, BACK, behind, deck, marked, ISLAND, FLOOR, FACE } from "./chart.js";
import { A, RW, LOFT, APPS, GROUP, LOOKOUT, DESKS, PLACES, stairY } from "./hall.js";
import { ROAD, onIsland } from "./city.js";
import { CAB, floorY } from "./tower.js";
import { legs, smooth, along, nearest, footing, whole } from "./paths.js";
import { stands } from "./self.js";

const TAU = Math.PI * 2, mid = (x, a, b) => Math.max(a, Math.min(b, x)), turned = (a, b) => ((b - a + Math.PI) % TAU + TAU) % TAU - Math.PI;
const STAIR = (() => { const x = 10; let foot = 0, head = -30; for (let z = 0; z > -30; z -= 0.1) { if (stairY(z) <= 0) foot = z; if (stairY(z) < LOFT) head = z; } return [[x, foot + 0.5, 0], [x, head - 0.9, LOFT]]; })();      // the foot and the head of the gallery's stairs, by its own rise
const SHEET = 5;                                              // points a metre on the small map's sheet
export const RUN = 5.2, NEAR = 27;                            // how fast he is walked, metres a second; how far the small map sees

/* What a place is called, from where one stands in it → {key, name}. `n` the storey of the apps he is on, −1 for the city; `names` the places' own names */
export function whereIs({ x, z, y, n }, { names, T, floors, within, laid, house }) {
  const is = (key, name) => ({ key, name: name || names[key] }), d = (px, pz) => Math.hypot(x - px, z - pz); if (Math.abs(x - CAB.x) < CAB.w / 2 && Math.abs(z - CAB.z) < CAB.w / 2) return is("lift");
  if (n >= 0 && floors[n]) return is("floor/" + floors[n].key, floors[n].name); if (y > LOFT - 0.6) return is("gallery"); if (y > 0.3 && within(x, z)) return is("stairs", T("המדרגות לגלריה", "The gallery's stairs"));
  if (d(...A) < RW && x > BACK) return d(...A) < STAGE && x > A[0] - 11 ? is("stage") : is("rest"); if (x > APPS.x0 && x < APPS.x1 && z < APPS.z0 && z > APPS.z1) return is("apps");
  if (within(x, z) && !behind(x, z)) { if (x > APPS.x0) return is("work"); const [g, r] = [d(GROUP.x, GROUP.z), d(-0.4, -4)]; return g < 7 ? is("group") : r < 12.7 ? is("reception") : z > 6.5 && x > -10 ? is("work") : is("hall", T("האולם הגדול", "The great hall")); }
  if (deck(x, z)) return is("edge"); if (Math.abs(z - ROAD) < 10 && laid(x, z)) return is("boulevard", T("שדרות ענן", "Cloud Boulevard")); const home = house(x, z); if (home) return home;
  if (x > 18 && x < 63 && z > -6 && z < 36) return is("terrace"); return laid(x, z) ? is("square", T("רחבת הכניסה", "The entrance square")) : is("lawn", T("הדשא", "The lawn"));
}

// the same floor without the places people sit in: a way over it goes by the aisles
export function aisles(ground, seats) {
  const at = new Map(), key = (x, z) => Math.floor(x) * 4096 + Math.floor(z); for (const s of seats) for (const a of [-0.5, 0.5]) for (const b of [-0.5, 0.5]) { const k = key(s.x + a, s.z + b); (at.get(k) || at.set(k, new Set()).get(k)).add(s); }
  const o = Object.create(ground); o.at = (x, z, y) => { const l = at.get(key(x, z)); if (l) for (const s of l) if (Math.abs(s.y - y) < 1.2 && Math.hypot(s.x - x, s.z - z) < 0.5) return null; return ground.at(x, z, y); }; return o;
}

// ── on the floor of the world: arrows that run the way he is to go, and a light where it ends ──
const FLOW = { transparent: true, depthWrite: false, side: THREE.DoubleSide };
class Trail {
  constructor() {
    this.root = new THREE.Group(); this.root.visible = false; const ink = { value: col("lime") }; this.now = { value: 0 }; this.done = { value: 0 };
    this.mat = new THREE.ShaderMaterial({ ...FLOW, uniforms: { now: this.now, done: this.done, ink }, vertexShader: "attribute vec2 way; varying vec2 w; void main(){ w = way; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); gl_Position.z -= 0.0006 * gl_Position.w; }",
      fragmentShader: `varying vec2 w; uniform float now, done; uniform vec3 ink; void main(){ float d = w.x - done, u = abs(w.y); if (d < 0.35) discard; float f = fract((w.x + u * 0.34 - now * 1.5) / 0.95), a = smoothstep(0.0, 0.07, f) * (1.0 - smoothstep(0.36, 0.44, f));
        a = (0.13 + 0.8 * a) * (1.0 - smoothstep(0.86, 1.0, u)) * smoothstep(0.35, 1.5, d) * (1.0 - 0.82 * smoothstep(20.0, 46.0, d)); gl_FragColor = vec4(ink * 1.25, a);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }` }); this.band = null;
    const glow = (frag) => new THREE.ShaderMaterial({ ...FLOW, blending: THREE.AdditiveBlending, uniforms: { now: this.now, ink }, vertexShader: "varying vec2 w; void main(){ w = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }", fragmentShader: `varying vec2 w; uniform float now; uniform vec3 ink; void main(){ ${frag} }` });
    this.end = new THREE.Group(); const beam = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, 7, 28, 1, true).translate(0, 3.5, 0), glow("float a = pow(1.0 - w.y, 2.2) * (0.42 + 0.1 * sin(now * 3.0)); gl_FragColor = vec4(ink, a);"));
    const ring = new THREE.Mesh(new THREE.PlaneGeometry(3, 3).rotateX(-Math.PI / 2).translate(0, 0.07, 0), glow("float r = length(w - 0.5) * 2.0, p = fract(now * 0.6); float a = smoothstep(0.05, 0.0, abs(r - p)) * (1.0 - p) + smoothstep(0.04, 0.0, abs(r - 0.3)) * 0.9; gl_FragColor = vec4(ink, a);")); this.end.add(beam, ring); for (const m of [beam, ring]) { m.renderOrder = 3; m.castShadow = false; } this.root.add(this.end);
  }
  lay(line, lie) {                                           // a band along the line, two corners a point
    this.clear(); const n = line.p.length; if (n < 2) return; const pos = new Float32Array(n * 6), way = new Float32Array(n * 4), index = [], W = 0.26;
    line.p.forEach(([x, z, y], i) => { const a = line.p[Math.max(0, i - 1)], b = line.p[Math.min(n - 1, i + 1)], L = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, nx = -(b[1] - a[1]) / L * W, nz = (b[0] - a[0]) / L * W, h = Math.max(a[2], y, b[2]) + (Math.abs(b[2] - a[2]) > 0.02 ? 0.13 : 0.035) + lie(x, z); pos.set([x + nx, h, z + nz, x - nx, h, z - nz], i * 6); way.set([line.at[i], 1, line.at[i], -1], i * 4); if (i) index.push(i * 2 - 2, i * 2 - 1, i * 2, i * 2, i * 2 - 1, i * 2 + 1); });
    const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("way", new THREE.BufferAttribute(way, 2)); g.setIndex(index); this.band = new THREE.Mesh(g, this.mat); this.band.frustumCulled = false; this.band.renderOrder = 2; this.root.add(this.band); const e = line.p[n - 1]; this.end.position.set(e[0], e[2] + lie(e[0], e[1]), e[1]);
  }
  clear() { if (this.band) { this.root.remove(this.band); this.band.geometry.dispose(); this.band = null; } }
}

const el = (tag, id, props = {}, ...kids) => { const e = document.createElement(tag); if (id) e.id = id; const { on, ...rest } = props; for (const k in rest) if (k in e) e[k] = rest[k]; else e.setAttribute(k, rest[k]); if (on) e.onclick = on; e.append(...kids); return e; };
const glyph = (d) => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); for (const [k, v] of [["viewBox", "0 0 24 24"], ["width", 22], ["height", 22], ["fill", "none"], ["stroke", "currentColor"], ["stroke-width", 1.9], ["stroke-linecap", "round"], ["stroke-linejoin", "round"], ["aria-hidden", "true"]]) s.setAttribute(k, v); const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", d); s.append(p); return s; };
const GO = "M8 5.5v13l10.5-6.5z", HOLD = "M8.5 6v12M15.5 6v12", OFF = "M6.5 6.5l11 11M17.5 6.5l-11 11", HERE = "M12 3v3.5M12 17.5V21M3 12h3.5M17.5 12H21M12 7a5 5 0 1 0 0 10 5 5 0 0 0 0-10z", MORE = "M12 5.5v13M5.5 12h13", LESS = "M5.5 12h13";

export class Atlas {
  /* {scene, ground, me, cam, tower, T, N, HE, calm, names, within, laid, seats, built, lie, plots, homes(), people(), tell(a), mine(), ride(n), jump(mark), stop()} — main.js hands over what it holds */
  constructor(o) {
    Object.assign(this, o, { open: false, auto: false, v: 0, s: 0, held: false, mark: null, line: null, seek: null, lift: null, none: false, was: "", soon: 0, looked: 0, yaw: 0, came: 0, shows: "city", pads: new Map(), view: { x: 0, z: 0, k: 6 }, glide: null, dirty: true, places: [] });
    this.trail = new Trail(); o.scene.add(this.trail.root); const { T } = this, cv = (id) => el("canvas", id);
    this.mini = el("button", "mini", { type: "button", title: T("מפה", "Map"), on: () => this.show(true) }, this.disc = cv(""), this.said = el("span", "mini-at")); this.mini.setAttribute("aria-label", T("מפה: איפה אני", "Map: where I am"));
    this.way = el("div", "way", { hidden: true }, this.goes0 = el("button", "way-go", { type: "button", on: () => this.walk(!this.auto) }), el("button", "way-x", { type: "button", "aria-label": T("להסיר את היעד", "Remove the goal"), on: () => this.clear() }, glyph(OFF)));
    this.goal = el("div", "goal", { hidden: true, "aria-hidden": "true" }, this.point = el("i"), this.goalName = el("b"), this.goalFar = el("span"));
    this.board = el("section", "map", { hidden: true, role: "dialog", "aria-modal": "true", "aria-label": T("מפה", "Map") }, this.sheet = el("canvas", "map-view", { tabIndex: 0 }),
      el("header", "map-top", {}, this.levels = el("div", "map-levels", { role: "group", "aria-label": T("קומה", "Storey") }), el("button", "map-x", { type: "button", "aria-label": T("לסגור את המפה", "Close the map"), on: () => this.show(false) }, glyph(OFF))),
      el("div", "map-side", {}, el("button", "map-me", { type: "button", "aria-label": T("להראות אותי", "Show me"), on: () => this.centre() }, glyph(HERE)), el("button", "map-in", { type: "button", "aria-label": T("לקרב", "Closer"), on: () => this.zoom(1.6) }, glyph(MORE)), el("button", "map-out", { type: "button", "aria-label": T("להרחיק", "Farther"), on: () => this.zoom(1 / 1.6) }, glyph(LESS))),
      el("section", "map-card", { "aria-live": "polite" }, this.title = el("h2"), this.about = el("p"), this.acts = el("div", "", { className: "acts" }, this.take = el("button", "map-go", { type: "button", className: "btn primary", on: () => { this.show(false); this.walk(true); } }, T("קח אותי לשם", "Take me there")), el("button", "map-jump", { type: "button", className: "btn", on: () => { const m = this.mark, n = this.floorOf(m.level), f = whole(footing(this.ground, m.at[0], m.at[1], m.at[2], null, this.tower.n)); this.show(false); this.clear(); this.jump(m, f && (n < 0 || n === this.tower.n) ? f : m.at); } }, T("לקפוץ לשם", "Jump there")), el("button", "map-off", { type: "button", className: "btn", on: () => { this.clear(); this.sheet.focus({ preventScroll: true }); } }, T("להסיר", "Remove")))));
    document.getElementById("trouble").before(this.goal, this.nav = el("div", "nav", {}, this.mini, this.way)); document.body.append(this.board); this.hands(); this.pill();
    this.V = new THREE.Vector3(); this.chart = new Chart({ ground: this.ground, within: this.within, seats: this.seats || [], hall: this.built.hall, city: this.built.city, plots: this.plots, homes: this.homes, height: (id) => this.height(id) });
  }
  get between() { return this.rows ||= aisles(this.ground, this.seats || []); }
  // ── the storeys ──
  get here() { return this.tower.n >= 0 ? "floor/" + this.tower.floors[this.tower.n].key : this.me.ground > LOFT - 0.6 ? "loft" : "city"; }
  floorOf(id) { return id.startsWith("floor/") ? this.tower.floors.findIndex((f) => f.key === id.slice(6)) : -1; }
  height(id) { return id === "loft" ? LOFT : id === "city" ? 0 : floorY(this.floorOf(id)); }
  place(x, z, y = this.me.ground, n = this.tower.n) { return whereIs({ x, z, y, n }, { names: this.names, T: this.T, floors: this.tower.floors, within: this.within, laid: this.laid, house: (a, b) => { for (const h of this.homes()) if (Math.abs(a - h.x) < 10 && Math.abs(b - h.z) < 12) return { key: "home/" + h.id, name: h.name }; for (const [n, p] of this.plots) if (Math.abs(a - p.x) < 9.5 && Math.abs(b - p.z) < 11) return { key: "plot/" + n, name: this.T("מגרש פנוי ", "Free plot ") + n }; return null; } }); }
  // the names on a storey, where each is written, and where one stands who goes there
  labels(id) {
    const { names, T } = this, at = (k) => PLACES[k] && PLACES[k].at; if (id === "loft") return [{ key: "gallery", name: names.gallery, x: at("gallery")[0], z: at("gallery")[2], to: at("gallery"), big: 1 }, { key: "stairs", name: T("המדרגות", "The stairs"), x: STAIR[1][0], z: STAIR[1][1] + 3.5 }];
    if (id !== "city") { const n = this.floorOf(id), f = this.tower.floors[n]; return f ? [{ key: id, name: f.name, x: (FLOOR.x0 + FLOOR.x1) / 2, z: (FLOOR.z0 + FLOOR.z1) / 2, to: this.tower.place(n).at, big: 1 }, { key: "lift", name: names.lift, x: CAB.x - 1.5, z: CAB.z }] : []; }
    const row = DESKS.filter((d) => d.x < 20), work = row.reduce((s, d) => [s[0] + d.x / row.length, s[1] + d.z / row.length], [0, 0]), o = [["reception", -0.4, -4, 1], ["work", ...work, 1], ["group", GROUP.x, GROUP.z], ["rest", A[0] + 22, A[1] - 14, 1], ["stage", A[0], A[1]], ["apps", (APPS.x0 + APPS.x1) / 2, (APPS.z0 + APPS.z1) / 2, 1], ["lift", CAB.x, CAB.z], ["terrace", PLACES.terrace.look[0] + 4, PLACES.terrace.look[2], 1], ["edge", LOOKOUT.x, LOOKOUT.to - 6]].map(([key, x, z, big]) => ({ key, name: names[key], x, z, big, to: at(key) }));
    if (PLACES.console) o.push({ key: "console", name: names.console, x: PLACES.console.look[0], z: PLACES.console.look[2], to: PLACES.console.at }); o.push({ key: "boulevard", name: T("שדרות ענן", "Cloud Boulevard"), x: 4, z: ROAD, big: 1 }, { key: "stairs", name: T("לגלריה", "To the gallery"), x: STAIR[0][0], z: STAIR[0][1] - 5.6, up: "loft" }); for (const h of this.homes()) o.push({ key: "home/" + h.id, name: h.name, x: h.x, z: h.z, big: 1, to: [h.x, 0, h.door] }); return o;
  }

  get stamp() { return `${this.ground.n}|${this.ground.walls.length}|${this.tower.n}`; }

  // ── a goal, and the way to it ──
  set(m) { this.mark = m; this.line = this.seek = this.lift = null; this.none = false; this.came = 0; this.s = 0; this.trail.clear(); this.look(); this.tell0(); this.pill(); this.dirty = true; }
  clear() { this.halt(); this.set(null); }
  halt() { if (this.auto) { this.auto = false; this.v = 0; this.pill(); } }
  walk(on) { if (!on) return this.halt(); if (!this.mark) return; const m = this.mine(); if (m && (m.sat || m.to)) { if (m.sat) m.rise(); else m.free(); } this.stop(); this.auto = this.led = true; this.stood = null; this.v = 0; this.yaw = this.me.yaw; this.looked = 0; this.look(); this.pill(); }
  // where this leg of the way ends: the goal itself, or the lift that goes to its storey
  end() { const m = this.mark; if (m.who) { m.at = [m.who.x, m.who.z, m.who.y]; } const n = m.level === "loft" || m.level === "city" ? -1 : this.floorOf(m.level); this.lift = n === this.tower.n ? null : n; return this.lift === null ? m.at : [CAB.x, CAB.z, this.tower.y]; }
  look(over = 0) {                                           // the way is looked for again, from where he stands now: between the rows of those who rest, and only when there is no such way over them
    if (!this.mark) return; const { me } = this, ground = over ? this.ground : this.between, rev = this.tower.n, to = this.end(), y = this.mark.level !== "loft" && this.lift === null && !this.mark.who ? this.floorAt(to) : to[2], here = [me.x, me.z, me.ground], up = (h) => h > LOFT - 0.6 && rev < 0; this.asked = to.slice(); this.over = over || (Math.hypot(me.x - A[0], me.z - A[1]) > RW && Math.hypot(to[0] - A[0], to[1] - A[1]) > RW ? 1 : 0); this.on = ground; this.from = this.tower.n;
    this.seek = (function* () { const foot = yield* footing(ground, to[0], to[1], y, here, rev); if (!foot) return null; const by = up(here[2]) === up(foot[2]) || (here[2] > 0.3 && !up(here[2])) ? [] : up(foot[2]) ? STAIR : STAIR.slice().reverse(); return yield* legs(ground, [here, ...by, foot], rev); })();
  }
  floorAt([x, z, y]) { return this.ground.at(x, z, y + 0.1) ?? y; }      // the rest hall goes down in steps, and the finger is on one of them
  lost() { this.halt(); this.line = this.seek = null; this.held = false; this.none = true; this.trail.clear(); this.tell0(); this.dirty = true; }
  think() {                                                  // a few milliseconds of every picture, until it is found
    const until = performance.now() + (this.open || (this.auto && !this.line) ? 11 : 4); while (this.seek && performance.now() < until) { const r = this.seek.next(); if (!r.done) continue; if (!r.value && !this.over) { this.look(1); continue; } this.seek = null; this.none = !r.value; this.held = false; if (r.value) { this.line = smooth(this.on, r.value); this.s = nearest(this.line, this.me.x, this.me.z, this.me.ground, 0, 0, 14)[0]; this.trail.lay(this.line, this.lie); } else this.lost(); this.stampOf = this.stamp; this.tell0(); this.pill(); this.dirty = true; }
  }
  get left() { return this.line ? Math.max(0, this.line.length - this.s) : 0; }
  follow(dt) {                                               // where on it he is, and whether it still leads there
    if (!this.mark || this.tower.ride || this.came) return; const { me } = this; if (this.from !== this.tower.n) { this.line = null; this.trail.clear(); return this.look(); } if (this.seek) this.think();
    if (this.mark.who && !this.seek && (this.soon -= dt) < 0) { this.soon = 1; const w = this.mark.who; if (!this.people().includes(w)) return this.clear(); if (Math.hypot(w.x - this.asked[0], w.z - this.asked[1]) > 1.5) this.look(); } if (!this.line) return;
    if (!this.auto) { const [s, off] = nearest(this.line, me.x, me.z, me.ground, this.s); this.s = s; if (off > 2.4 && !this.seek && (this.soon -= dt) < 0) { this.soon = 1; this.look(); } }
    if (this.stampOf !== this.stamp) { this.stampOf = this.stamp; if (this.line.p.some(([x, z, y], i) => this.line.at[i] > this.s && stands(this.ground, x, z, y) === null)) { this.held = true; this.look(); } }      // something was put in the way
    const e = this.line.p[this.line.p.length - 1], near = Math.hypot(me.x - e[0], me.z - e[1]); if (near > (this.auto ? 0.06 : 1.1) || Math.abs(me.ground - e[2]) > 0.7) return;
    if (this.lift !== null) { if (!this.auto) return; const n = this.lift; this.line = null; this.trail.clear(); this.from = NaN; this.rode = true; this.ride(n); return; } this.halt(); this.came = 2.6; this.trail.clear(); try { navigator.vibrate?.(35); } catch { /* a phone that does not */ } this.pill(); this.dirty = true;
  }
  goes(dt, asks) { const { me } = this; if (this.auto && this.stood && Math.hypot(me.x - this.stood[0], me.z - this.stood[1]) > 1.5 && !this.rode) this.halt(); this.rode = false;      // he was taken elsewhere at once
    if (!this.steps(dt, asks)) { this.stood = null; return false; } this.led = true; this.stood = [me.x, me.z]; me.eye = me.eye === undefined ? me.ground : me.eye + (me.ground - me.eye) * Math.min(1, dt * 12); this.gone?.(); return true;
  }
  steps(dt, asks) {                                          // he is walked: true, and then nobody else moves him. His own thumb takes his legs back at once
    if (!this.auto) return false; const m = this.mine(); if (asks || (m && (m.to || m.sat))) { this.halt(); return false; } if (!this.line || this.held || this.tower.ride) { this.v = 0; return true; } const { me, line } = this, dir = (s) => { const a = along(line, s), b = along(line, s + 0.7); return Math.atan2(a[0] - b[0], a[1] - b[1]); };
    const bend = this.left > 1.6 ? Math.abs(turned(dir(this.s), dir(this.s + 0.9))) : 0, want = Math.min(RUN, 0.9 + this.left * 1.5) * (1 - 0.5 * Math.min(1, bend / 1.2)); this.v += (want - this.v) * Math.min(1, dt * (want < this.v ? 6 : 2.4)); this.s = Math.min(line.length, this.s + this.v * dt);
    const p = along(line, this.s), y = this.ground.at(p[0], p[1], me.ground); if (y === null) { this.held = true; this.look(); return true; } me.x = p[0]; me.z = p[1]; me.y = me.ground = y;
    if (Math.abs(turned(this.yaw, me.yaw)) > 0.002) this.looked = 2.2; this.looked -= dt; if (this.looked <= 0 && this.left > 0.8) { const q = along(line, this.s + 2.6); me.yaw += turned(me.yaw, Math.atan2(me.x - q[0], me.z - q[1])) * Math.min(1, dt * 3.4); me.tip += (-0.05 - me.tip) * Math.min(1, dt * 2); } this.yaw = me.yaw; return true;      // he looks round while he walks, and his eyes go back to the way after it
  }

  // ── every picture. `here`: he is in this world on his feet; `air`: he is flown to another place of it; `quiet`: a page has the screen
  tick(dt, { here, air, quiet, time, w, h }) {
    const { me } = this, r = this.tower.ride; if (r && r.n === this.lift) this.rode = true; else if (quiet || (this.auto && !this.led && (r || !this.rode))) this.halt(); if (this.auto) this.led = false;      // whoever else moves him (a flight, the tour, another floor's button) ends the walk; his own ride, and the flight out of its cab, do not
    if (this.open && (!(here || air) || quiet)) this.show(false); this.mini.hidden = !(here || air) || quiet; this.trail.now.value = time % 1000;
    if (this.came && (this.came -= dt) <= 0) this.clear(); if (here) this.follow(dt); this.trail.done.value = this.s; this.trail.root.visible = !!(here && this.line && !this.tower.ride && !this.came); this.sign(here && !quiet && !this.open, w, h); if (this.way.hidden !== !(this.mark && here && !quiet && !this.came)) this.way.hidden = !this.way.hidden;
    if (this.open) this.full(dt); else if (!this.mini.hidden) this.small(dt);
  }
  metres(m) { return `${this.N(Math.max(1, Math.round(m)))} ${this.T("מ׳", "m")}`; }
  sign(on, w, h) {                                           // over the goal, and at the edge of the screen when it is behind him
    const g = this.goal, m = this.mark, e = this.line && this.line.p[this.line.p.length - 1]; if (!on || !m || !e || this.tower.ride) { if (!g.hidden) g.hidden = true; return; } const V = this.V.set(e[0], e[2] + 2.3, e[1]).project(this.cam), back = V.z > 1; let x = V.x * (back ? -1 : 1), y = V.y * (back ? -1 : 1); if (back) { const k = 1 / Math.max(1e-3, Math.abs(x), Math.abs(y) * 0.6); x *= k; y *= k; }
    const half = g.offsetWidth / 2 + 10, L = [half, w - half], Y = [this.nav.offsetTop + 60, h - 150], sx = (x + 1) / 2 * w, sy = (1 - y) / 2 * h, px = mid(sx, L[0], L[1]), py = mid(sy, Y[0], Y[1]), off = back || Math.hypot(sx - px, sy - py) > 24; g.classList.toggle("off", off); if (off) this.point.style.transform = `rotate(${Math.atan2(sy - py, sx - px) - Math.PI / 2}rad)`; else this.point.style.transform = "";
    const say = this.came ? this.T("הגעת", "You are here") : this.lift !== null ? this.T("למעלית: ", "To the lift: ") + m.name : m.name, far = this.came ? "" : this.metres(this.left); if (this.goalName.textContent !== say) this.goalName.textContent = say; if (this.goalFar.textContent !== far) this.goalFar.textContent = far; g.style.transform = `translate(${px.toFixed(1)}px, ${py.toFixed(1)}px) translate(-50%, -100%)`; g.hidden = false;
  }
  pill() { const on = this.auto, b = this.goes0; if (b.dataset.on === String(on)) return; b.dataset.on = String(on); document.body.classList?.toggle("walked", on); b.replaceChildren(glyph(on ? HOLD : GO)); b.setAttribute("aria-label", on ? this.T("לעצור", "Stop here") : this.T("קח אותי לשם", "Take me there")); }

  // ── drawing. `v`: {x, z, k, turn} what stands in the middle, points a metre, and how it is turned
  paint(x, w, h, v, id, dpr, sheet) {                        // the storey. The small map has it on a sheet that turns; the whole one is drawn as it is looked at, and stays until that changes
    const { chart } = this, put = (g) => { g.setTransform(dpr, 0, 0, dpr, w / 2 * dpr, h / 2 * dpr); if (v.turn) g.rotate(v.turn); g.scale(v.k, v.k); g.translate(-v.x, -v.z); }; x.setTransform(1, 0, 0, 1, 0, 0);
    if (sheet) { const s = chart.sheet(id, SHEET), b = s.b; x.fillStyle = chart.beyond(id); x.fillRect(0, 0, x.canvas.width, x.canvas.height); put(x); x.imageSmoothingQuality = "high"; x.drawImage(s.c, b.x0, b.z0, b.x1 - b.x0, b.z1 - b.z0); }
    else {
      const W = x.canvas.width, H = x.canvas.height, key = [v.x, v.z, v.k, W, H, id, chart.stamp(id)].join(), back = this.back ||= { c: document.createElement("canvas"), key: "" };
      if (back.key !== key) { back.key = key; if (back.c.width !== W || back.c.height !== H) { back.c.width = W; back.c.height = H; } const g = back.c.getContext("2d", { alpha: false }); g.setTransform(1, 0, 0, 1, 0, 0); g.fillStyle = chart.beyond(id); g.fillRect(0, 0, W, H); put(g); chart.draw(g, id, v.k); } x.drawImage(back.c, 0, 0);
    }
    x.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  route(x, w, h, v, id) {                                    // the way there, from where he is now
    if (!this.line || !(id === this.here || id === "loft" || this.here === "loft")) return; const p = new Path2D(), from = along(this.line, this.s); p.moveTo(...this.spot(v, w, h, from[0], from[1])); this.line.p.forEach(([a, b], i) => { if (this.line.at[i] > this.s) p.lineTo(...this.spot(v, w, h, a, b)); });
    x.lineCap = x.lineJoin = "round"; for (const [ink, m, wide, a] of [["black", 1, 9, 0.25], ["paper", 1, 7, 1], ["sky", 0.88, 4.4, 1]]) { x.globalAlpha = a; x.strokeStyle = css(ink, m); x.lineWidth = wide; x.stroke(p); } x.globalAlpha = 1;
  }
  spot(v, w, h, x, z) { const a = (x - v.x) * v.k, b = (z - v.z) * v.k, c = Math.cos(v.turn || 0), s = Math.sin(v.turn || 0); return [w / 2 + a * c - b * s, h / 2 + a * s + b * c]; }
  dot(x, [a, b], r, ink) { const ring = (y, s, c, m, o = 1) => { x.globalAlpha = o; x.beginPath(); x.arc(a, b + y, s, 0, TAU); x.fillStyle = css(c, m); x.fill(); x.globalAlpha = 1; }; ring(0.9, r + 2, "black", 1, 0.28); ring(0, r + 1.4, "paper"); ring(0, r, ink); }
  arrow(x, [a, b], turn, r) {
    const p = new Path2D(); p.moveTo(0, -r); p.lineTo(r * 0.76, r * 0.8); p.quadraticCurveTo(0, r * 0.28, -r * 0.76, r * 0.8); p.closePath(); x.lineJoin = "round"; const at = (dy) => { x.save(); x.translate(a, b + dy); x.rotate(turn); };
    at(r * 0.16); x.globalAlpha = 0.32; x.strokeStyle = x.fillStyle = css("black"); x.lineWidth = r * 0.6; x.stroke(p); x.fill(p); x.restore(); at(0); x.lineWidth = r * 0.54; x.strokeStyle = css("paper"); x.stroke(p); x.fillStyle = css("violet"); x.fill(p); x.restore();
  }
  cone(x, [a, b], turn, r) { const wide = Math.atan(Math.tan(this.cam.fov * Math.PI / 360) * this.cam.aspect) , g = x.createRadialGradient(a, b, 0, a, b, r); g.addColorStop(0, css("violet")); g.addColorStop(1, fade("violet")); x.globalAlpha = 0.5; x.fillStyle = g; x.beginPath(); x.moveTo(a, b); x.arc(a, b, r, turn - Math.PI / 2 - wide, turn - Math.PI / 2 + wide); x.fill(); x.globalAlpha = 1; }
  who(id) { const y = this.height(id), deep = id !== "city" && id !== "loft"; return this.people().filter((a) => !a.mine && !a.apart && a.x !== undefined && (deep ? Math.abs(a.y - y) < 3 : id === "loft" ? a.y > LOFT - 0.6 : a.y < LOFT - 0.6 && a.y > -5)); }
  ink(a) { return a.greeter ? "lime" : a.g ? "sky" : "olive"; }
  pin(x, [a, b], s = 1) { x.beginPath(); x.moveTo(a, b); x.bezierCurveTo(a - 4 * s, b - 8 * s, a - 9 * s, b - 11 * s, a - 9 * s, b - 17 * s); x.arc(a, b - 17 * s, 9 * s, Math.PI, 0); x.bezierCurveTo(a + 9 * s, b - 11 * s, a + 4 * s, b - 8 * s, a, b); x.closePath(); x.fillStyle = css("lime"); x.strokeStyle = css("black"); x.lineWidth = 2; x.stroke(); x.fill(); x.beginPath(); x.arc(a, b - 17 * s, 3.4 * s, 0, TAU); x.fillStyle = css("black"); x.fill(); }

  small(dt) {                                                // the way he looks is up, as he sees it. The disc stands inside its canvas with room round it for its ring, its shade and the north
    const { me, disc } = this; if ((this.tickAt = (this.tickAt || 0) - dt) > 0) return; this.tickAt = 0.045; if (!this.chart.warm(this.here)) return; const D = disc.clientWidth || 132, dpr = Math.min(2, devicePixelRatio || 1), n = Math.round(D * dpr); if (disc.width !== n) disc.width = disc.height = n;
    const id = this.here, people = this.who(id).filter((a) => Math.hypot(a.x - me.x, a.z - me.z) < NEAR), key = [me.x.toFixed(2), me.z.toFixed(2), me.yaw.toFixed(3), n, this.line ? this.s.toFixed(1) : "", id, this.chart.stamp(id), ...people.map((a) => (a.x + a.z).toFixed(1))].join(); if (key === this.was && !this.dirty) return; this.was = key; this.dirty = false;
    const x = disc.getContext("2d"), C = D / 2, R = C - 10, v = { x: me.x, z: me.z, k: R / NEAR, turn: me.yaw }, c = [C, C], ring = (r, ink, wide, a = 1) => { x.globalAlpha = a; x.beginPath(); x.arc(C, C, r, 0, TAU); x.strokeStyle = css(ink); x.lineWidth = wide; x.stroke(); x.globalAlpha = 1; };
    x.setTransform(dpr, 0, 0, dpr, 0, 0); x.clearRect(0, 0, D, D); const shade = x.createRadialGradient(C, C + 2, R, C, C + 2, R + 8); shade.addColorStop(0, css("black")); shade.addColorStop(1, "transparent"); x.globalAlpha = 0.42; x.fillStyle = shade; x.beginPath(); x.arc(C, C + 2, R + 8, 0, TAU); x.fill(); x.globalAlpha = 1;
    x.save(); x.beginPath(); x.arc(C, C, R, 0, TAU); x.clip(); this.paint(x, D, D, v, id, dpr, true); this.cone(x, c, 0, R * 0.92); this.route(x, D, D, v, id);
    for (const a of people) this.dot(x, this.spot(v, D, D, a.x, a.z), a.greeter ? 3.6 : 2.7, this.ink(a));
    const put = []; for (const l of this.labels(id)) { if (!marked(l.key)) continue; const p = this.spot(v, D, D, l.x, l.z), far = Math.hypot(p[0] - C, p[1] - C); if (far > R - 10 || far < 19 || put.some((q) => Math.hypot(q[0] - p[0], q[1] - p[1]) < 18)) continue; put.push(p); badge(x, p, l.key, 8.2); } const glass = x.createRadialGradient(C, C, R * 0.72, C, C, R); glass.addColorStop(0, "transparent"); glass.addColorStop(1, css("black")); x.globalAlpha = 0.15; x.fillStyle = glass; x.fillRect(0, 0, D, D); x.globalAlpha = 1;
    this.arrow(x, c, 0, 8.6); x.restore(); ring(R + 1.2, "paper", 3.2); ring(R + 3.2, "black", 0.9, 0.4);
    if (this.mark && this.line) { const e = this.line.p[this.line.p.length - 1], [a, b] = this.spot(v, D, D, e[0], e[1]), L = Math.hypot(a - C, b - C), k = L > R - 2 ? (R - 2) / L : 1; const g = [C + (a - C) * k, C + (b - C) * k]; this.dot(x, g, 6, "lime"); x.beginPath(); x.arc(...g, 2.2, 0, TAU); x.fillStyle = css("steel"); x.fill(); }
    const a = me.yaw - Math.PI / 2, N0 = [C + Math.cos(a) * (R + 1), C + Math.sin(a) * (R + 1)]; x.beginPath(); x.arc(...N0, 8, 0, TAU); x.fillStyle = css("paper"); x.fill(); x.beginPath(); x.arc(...N0, 6.7, 0, TAU); x.fillStyle = css("steel"); x.fill(); x.fillStyle = css("paper"); x.font = `700 9.5px ${FACE}`; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(this.T("צ", "N"), N0[0], N0[1] + 0.5);
    const say = this.place(me.x, me.z).name; if (this.said.textContent !== say) this.said.textContent = say; if (!this.seen) { this.seen = true; this.mini.classList.add("seen"); }
  }

  // ── the whole map ──
  show(on) {
    if (this.open === on) return; this.open = on; this.board.hidden = !on; for (const e of document.body.children) if (e !== this.board && e.id !== "post" && !/^(SCRIPT|STYLE)$/.test(e.tagName)) e.inert = on; this.pads.clear(); this.glide = null; if (!on) { this.dirty = true; this.mini.focus({ preventScroll: true }); return; } this.shows = this.here; this.storeys(); this.centre(true); this.tell0(); this.sheet.focus({ preventScroll: true });
  }
  toggle() { this.show(!this.open); }
  centre(first) { const { me } = this; if (this.shows !== this.here) { this.shows = this.here; this.storeys(); } const k = first ? this.fit() : Math.max(this.view.k, this.fit()); const at = this.shows.startsWith("floor/") ? { x: (FLOOR.x0 + FLOOR.x1) / 2, z: (FLOOR.z0 + FLOOR.z1) / 2 } : { x: me.x, z: me.z }; if (first && !this.calm) Object.assign(this.view, at, { k: k * 0.72 }); this.fly({ ...at, k }); }      // a floor is seen whole, and he in it
  fit() { const w = innerWidth, h = innerHeight; return this.shows.startsWith("floor/") ? Math.min(w / 40, h / 34) : Math.max(Math.min(w, h) / 62, 5.2); }
  least() { return this.shows.startsWith("floor/") ? Math.min(innerWidth / 46, innerHeight / 40) : Math.min(innerWidth / 292, innerHeight / 172); }
  fly(to) { if (this.calm) { Object.assign(this.view, to); this.dirty = true; return; } this.glide = { t: 0, from: { ...this.view }, to: { ...this.view, ...to } }; }
  zoom(by, at) { const v = this.view, k = mid(v.k * by, this.least(), 40); if (!at) return this.fly({ k }); const a = (at[0] - innerWidth / 2) / v.k + v.x, b = (at[1] - innerHeight / 2) / v.k + v.z; v.x = a - (at[0] - innerWidth / 2) / k; v.z = b - (at[1] - innerHeight / 2) / k; v.k = k; this.glide = null; this.dirty = true; }
  storeys() {
    const { T, N, tower } = this, on = (id) => String(this.shows === id), go = (id) => { this.shows = id; this.storeys(); this.tell0(); this.dirty = true; if (id.startsWith("floor/")) this.fly({ x: (FLOOR.x0 + FLOOR.x1) / 2, z: (FLOOR.z0 + FLOOR.z1) / 2, k: this.fit() }); else if (this.view.k > 0 && (this.here !== id)) this.fly(id === "loft" ? { x: 0, z: -4, k: Math.max(this.fit(), 6) } : { x: 2, z: 6, k: this.fit() }); }, b = (id, t) => el("button", "", { type: "button", className: "btn", "aria-pressed": on(id), on: () => go(id) }, t);
    const pick = el("select", "map-floor", { "aria-label": T("קומה של יישום", "An app's floor") }, el("option", "", { value: "" }, T("יישומים", "Apps")), ...tower.floors.map((f) => el("option", "", { value: "floor/" + f.key }, `${N(f.n + 1)} · ${f.name}`))); pick.value = this.shows.startsWith("floor/") ? this.shows : ""; pick.classList.toggle("on", !!pick.value); pick.onchange = () => { if (!pick.value) return; go(pick.value); const f = tower.floors[this.floorOf(this.shows)]; if (f && f.n !== tower.n && !this.mark) this.set({ at: this.stand(f.n), level: this.shows, name: f.name, key: this.shows }); };
    const had = this.levels.contains(document.activeElement); this.levels.replaceChildren(b("city", T("הלשכה", "The DGO")), b("loft", T("הגלריה", "The gallery")), ...(tower.floors.length ? [pick] : [])); if (had) (this.levels.querySelector("[aria-pressed=true]") || pick).focus({ preventScroll: true });
  }
  stand(n) { const p = this.tower.place(n).at; return [p[0], p[2], p[1]]; }
  tell0() {                                                  // the card at the foot of the map
    const { T, mark: m } = this, set = (e, t) => { if (e.textContent !== t) e.textContent = t; }; this.acts.hidden = !m; if (!m) { const n = this.who(this.shows).filter((a) => !a.g).length; set(this.title, T("אתה כאן: ", "You are here: ") + this.place(this.me.x, this.me.z).name); set(this.about, (!n ? "" : n === 1 ? T("עובד אחד נמצא בקומה הזאת. ", "One is on this storey. ") : T(`${this.N(n)} עובדים נמצאים בקומה הזאת. `, `${this.N(n)} are on this storey. `)) + T("נגיעה במקום או במישהו מציירת את הדרך אליו.", "Touch a place or a person to draw the way there.")); return; }
    const far = this.line ? this.metres(this.left) + (this.lift !== null ? T(" עד המעלית", " to the lift") : "") + " · " + T(`${this.N(Math.max(2, Math.round(this.left / (RUN * 0.86))))} שניות`, `${this.N(Math.max(2, Math.round(this.left / (RUN * 0.86))))} seconds`) : this.none ? T("אין לשם דרך ברגל. אפשר לקפוץ.", "No way leads there on foot. You can jump.") : T("מחפש את הדרך…", "Looking for the way…"); set(this.title, m.name); set(this.about, [m.now, far].filter(Boolean).join(" · ")); this.take.hidden = this.none;
  }
  full(dt) {
    if (!this.glide && !this.drift && !this.pads.size && (this.lull = (this.lull || 0) - dt) > 0) return; this.lull = 0.033; const g = this.glide, v = this.view, w = innerWidth, h = innerHeight, dpr = Math.min(2, devicePixelRatio || 1); if (g) { g.t = Math.min(1, g.t + dt / 0.34); const k = 1 - (1 - g.t) ** 3; for (const n of ["x", "z"]) v[n] = g.from[n] + (g.to[n] - g.from[n]) * k; v.k = g.from.k * (g.to.k / g.from.k) ** k; if (g.t >= 1) this.glide = null; }
    if (this.drift) { v.x -= this.drift[0] * dt / v.k; v.z -= this.drift[1] * dt / v.k; const s = Math.exp(-dt * 5); this.drift = this.drift.map((n) => n * s); if (Math.hypot(...this.drift) < 12) this.drift = null; } const b = this.shows.startsWith("floor/") ? FLOOR : ISLAND; v.x = mid(v.x, b.x0, b.x1); v.z = mid(v.z, b.z0, b.z1);
    const c = this.sheet, W = Math.round(w * dpr), H = Math.round(h * dpr); if (c.width !== W || c.height !== H) { c.width = W; c.height = H; } const x = c.getContext("2d"), at = (a, q) => this.spot(v, w, h, a, q), id = this.shows, mine = id === this.here, { me } = this; this.paint(x, w, h, v, id, dpr);
    if (mine) this.cone(x, at(me.x, me.z), -me.yaw, 74); this.route(x, w, h, v, id); const people = this.who(id); for (const a of people) this.dot(x, at(a.x, a.z), mid(v.k * 0.42, 3.2, 6.5), this.ink(a));
    if (mine) { const p = at(me.x, me.z), t = this.calm ? 0.5 : (performance.now() / 1600) % 1; x.beginPath(); x.arc(...p, 10 + t * 22, 0, TAU); x.strokeStyle = css("violet"); x.globalAlpha = 1 - t; x.lineWidth = 2.5; x.stroke(); x.globalAlpha = 1; this.arrow(x, p, -me.yaw, 12); }
    // the names: the great ones first, and one that has no room waits for a nearer look
    x.textAlign = "center"; x.textBaseline = "middle"; x.direction = this.HE ? "rtl" : "ltr"; x.lineJoin = "round"; const taken = mine ? [[...at(me.x, me.z), 15, 15]] : [], m = this.mark; this.places = []; if (m && m.level === id) { const [a, q] = at(m.at[0], m.at[1]); taken.push([a, q - 14, 14, 18]); }
    const list = this.labels(id).map((l) => ({ ...l, p: at(l.x, l.z) })).sort((p, q) => (q.big || 0) - (p.big || 0)); if (v.k > 13) for (const a of people) { const t = a.s ? a.s.title : a.greeter ? a.name : ""; if (t) list.push({ name: t.length > 24 ? t.slice(0, 23) + "…" : t, p: at(a.x, a.z).map((n, i) => n + (i ? 15 : 0)), who: a, tiny: 1 }); }
    const free = (X, Y, half, tall) => !taken.some(([A, B, R, Q]) => Math.abs(A - X) < R + half && Math.abs(B - Y) < Q + tall), shown = [];
    for (const l of list) {                                  // the marks first, so that no neighbour's name hides one
      const [a, q] = l.p; if (a < -80 || a > w + 80 || q < 40 || q > h + 20) continue; const r = !l.tiny && marked(l.key) ? (l.big ? 13 : 11) : 0; if (r) { if (!free(a, q, r - 1, r - 1)) continue; taken.push([a, q, r + 1, r + 1]); } shown.push({ ...l, r });
    }
    for (const l of shown) if (l.r) badge(x, l.p, l.key, l.r);
    for (const l of shown) {                                 // then the names, each under its mark; one that has no room waits for a nearer look, and a finger finds its mark meanwhile
      const [a, q] = l.p, { r } = l, px = l.tiny ? 12 : l.big ? mid(11 + v.k * 0.4, 13, 16) : 13, Y = r ? q + r + px * 0.78 : q; x.font = `${l.tiny ? 500 : 700} ${px}px ${FACE}`; const half = x.measureText(l.name).width / 2 + 4, tall = px * 0.55, says = free(a, Y, half, tall); if (!says && !r) continue;
      if (!l.tiny) this.places.push(says && r ? { ...l, p: [a, q + px * 0.7], half: Math.max(half, r), tall: r + px * 0.7 } : { ...l, half: r || half, tall: r || tall + 4 }); if (!says) continue; taken.push([a, Y, half, tall]);
      x.strokeStyle = css("paper"); x.lineWidth = 4; x.globalAlpha = 0.9; x.strokeText(l.name, a, Y); x.globalAlpha = 1; x.fillStyle = m && m.key === l.key ? css("olive", 0.8) : css("steel", 0.8); x.fillText(l.name, a, Y);
    }
    if (m && (m.level === id)) this.pin(x, at(m.who ? m.who.x : m.at[0], m.who ? m.who.z : m.at[1])); if (this.line && this.mark) this.tell0();
  }
  // a finger: it drags, two bring nearer, and one that never left where it came down marks, however long it rested there
  hands() {
    const c = this.sheet, P = this.pads, two = () => { const [a, b] = [...P.values()]; return [Math.hypot(a.x - b.x, a.y - b.y), (a.x + b.x) / 2, (a.y + b.y) / 2]; };
    c.addEventListener("pointerdown", (e) => { c.setPointerCapture(e.pointerId); this.glide = this.drift = null; P.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, far: 0, v: [0, 0], at: performance.now(), alone: !P.size }); if (P.size > 1) for (const p of P.values()) p.alone = false; });
    c.addEventListener("pointermove", (e) => { const p = P.get(e.pointerId); if (!p) return; const v = this.view, now = performance.now(); if (P.size === 2) { const [d, a, b] = two(); p.x = e.clientX; p.y = e.clientY; const [d2, a2, b2] = two(); v.x -= (a2 - a) / v.k; v.z -= (b2 - b) / v.k; this.zoom(d2 / Math.max(20, d), [a2, b2]); return; } const dx = e.clientX - p.x, dy = e.clientY - p.y, dt = Math.max(1, now - p.at) / 1000; v.x -= dx / v.k; v.z -= dy / v.k; p.v = [p.v[0] * 0.6 + dx / dt * 0.4, p.v[1] * 0.6 + dy / dt * 0.4]; Object.assign(p, { x: e.clientX, y: e.clientY, at: now, far: Math.max(p.far, Math.hypot(e.clientX - p.x0, e.clientY - p.y0)) }); });
    const up = (e) => { const p = P.get(e.pointerId); P.delete(e.pointerId); if (!p || !p.alone || e.type !== "pointerup") return; if (Math.max(p.far, Math.hypot(e.clientX - p.x0, e.clientY - p.y0)) < 9) this.touch(e.clientX, e.clientY); else if (!this.calm && performance.now() - p.at < 60 && Math.hypot(...p.v) > 120) this.drift = p.v.map((n) => mid(n, -2400, 2400)); };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up); c.addEventListener("contextmenu", (e) => e.preventDefault()); c.addEventListener("wheel", (e) => { this.zoom(Math.exp(-mid(e.deltaY * 0.0016, -0.4, 0.4)), [e.clientX, e.clientY]); e.preventDefault(); }, { passive: false });
    this.board.addEventListener("keydown", (e) => { e.stopPropagation(); const v = this.view, d = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[e.key]; if (d && e.target === c) { this.fly({ x: v.x + d[0] * 90 / v.k, z: v.z + d[1] * 90 / v.k }); e.preventDefault(); } else if (e.key === "+" || e.key === "=") this.zoom(1.4); else if (e.key === "-") this.zoom(1 / 1.4); else if (e.key === "Escape" || e.code === "KeyM") this.show(false); });
  }
  touch(px, py) {
    const v = this.view, w = innerWidth, h = innerHeight, id = this.shows, y = this.height(id); let best = null, by = 20; for (const a of this.who(id)) { const [X, Y] = this.spot(v, w, h, a.x, a.z), d = Math.hypot(X - px, Y - py); if (d < by) { best = a; by = d; } } const l = this.places.find((q) => Math.abs(q.p[0] - px) < q.half + 6 && Math.abs(q.p[1] - py) < q.tall + 10);
    if (best && !(l && by > 11)) { const [name, now] = this.tell(best); return this.set({ who: best, at: [best.x, best.z, best.y], level: id, name, now }); }
    if (l && l.up) { this.shows = l.up; this.storeys(); const p = PLACES.gallery.at; return this.set({ at: [p[0], p[2], p[1]], level: "loft", name: this.names.gallery, key: "gallery" }); } if (l) return this.set({ at: l.to ? [l.to[0], l.to[2], l.to[1]] : [l.x, l.z, y], level: id, name: l.name, key: l.key });
    const x = (px - w / 2) / v.k + v.x, z = (py - h / 2) / v.k + v.z, n = this.floorOf(id); if (n >= 0 && n !== this.tower.n) return this.set({ at: this.stand(n), level: id, name: this.tower.floors[n].name, key: id }); if (n < 0 && !onIsland(x, z) && !(this.within(x, z) && !behind(x, z)) && !deck(x, z)) return; if (id === "loft" && (this.ground.at(x, z, LOFT + 0.2) ?? 0) < LOFT - 0.3) return; const at = id === "city" ? this.ground.at(x, z, 0) ?? 0 : y; this.set({ at: [x, z, at], level: id, name: this.place(x, z, at, n).name });
  }
}

// ── the city's own page ── main.js hands over what it has (`window.SKY` holds the rest) and asks two things of the map in every picture: `goes` in the walk, and `tick` before it draws; true = the map covers the world
export function bring({ ground, NAMES, ACT, C, street, called, from, invited, join, beside, stop }) {
  const S = window.SKY, H = S.hall(), tower = S.tower(), { me } = S, $ = (id) => document.getElementById(id), HE = (window.BinaLang ? window.BinaLang.lang : document.documentElement.lang) !== "en", T = (he, en) => (HE ? he : en), N = (n) => Number(n || 0).toLocaleString(HE ? "he-IL" : "en-US");
  const leave = () => { stop(); $("places").hidden = true; }, plain = () => { if (location.hash.length > 2) { history.replaceState(null, "", "#/"); $("where").textContent = ""; } };
  const atlas = new Atlas({ scene: S.scene, cam: S.cam, me, ground, tower, T, N, HE, calm: matchMedia("(prefers-reduced-motion: reduce)").matches, names: NAMES, within: H.within, seats: H.seats, laid: C.laid, built: { hall: H.root, city: C.plan }, plots: C.plots, people: invited, mine: S.mine, ride: S.ride, stop: leave, gone: plain,
    lie: (x, z) => (H.within(x, z) || !C.laid(x, z) ? 0 : 0.05),
    homes: () => [...street.of.values()].map(({ n }) => { const p = C.plots.get(n.plot); return p && { id: n.id, name: T(n.he, n.en), x: p.x, z: p.z, door: p.z + Math.cos(p.face) * 11 }; }).filter(Boolean),
    tell: (a) => (a.greeter ? [a.name, T("מקבל את פניך", "At your service")] : a.g ? [[called(a.g), from(a.g)].filter(Boolean).join(" · "), ""] : a.s ? [a.s.title || T("שיחה בקבוצה", "A conversation of the group"), a.s.now || ACT[a.s.act] || ""] : [T("עזריה", "Azaria"), ""]),
    jump: (m, [x, z, y]) => {
      leave(); if (m.key && PLACES[m.key]) return S.go(m.key); if (m.level !== atlas.here) { if (m.level.startsWith("floor/")) S.go(m.level, false); else if (tower.n >= 0) S.go("reception", false); }
      const by = m.who && beside(m.who); join(by || [x, z], m.who ? [m.who.x, y + 1.3, m.who.z] : [x - Math.sin(me.yaw) * 6, y + 1.4, z - Math.cos(me.yaw) * 6], by ? by[2] : y); plain(); $("where").textContent = "";
    } });
  const tick = atlas.tick.bind(atlas); atlas.tick = (dt, time, fly) => {
    const walks = !S.god.on && !S.he().apart, post = S.post(), apps = S.apps(); if ($("tour").getAttribute("aria-pressed") === "true") atlas.halt();
    tick(dt, { here: walks && !fly, air: walks && !!fly, quiet: post.on || apps.on || !!post.leant || post.hand || !!S.built()?.on, time, w: innerWidth, h: innerHeight }); return atlas.open;
  };
  addEventListener("keydown", (e) => { if (e.code === "KeyM" && !e.repeat && (atlas.open || !document.body.classList.contains("in-room")) && !e.ctrlKey && !e.metaKey && !e.altKey && !e.target.closest?.("input, textarea, select")) atlas.toggle(); });
  return (S.atlas = atlas);
}
