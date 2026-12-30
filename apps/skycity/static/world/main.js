/* main.js — Sky City on the screen: the world is built once, then it is walked. The phone comes first: a thumb walks, the other
   looks, a tap asks. What is true in the DGO comes from /api/world every few seconds, and the people move by it. */
import * as THREE from "three";
import { materials, photographs, Ground, col, css, sign } from "./kit.js";
import { hall, PLACES, DESKS, GROUP } from "./hall.js";
import { city, sky, telAviv, clouds, SUN } from "./city.js";
import { Crew, crowd, way, spot, desk, BAR, FRONT } from "./azaria.js";
import { light } from "./light.js";
import { Street, consoleOf, guest, number } from "./street.js";
import { Clock, nameplate, lens, ceiling } from "./place.js";
import { Self, BENCHES, route } from "./self.js";
import { Pause, onward } from "./pause.js";
import { Bubble, holder, orderOf } from "./bubble.js";
import { Post } from "./post.js";
import { Apps } from "./apps.js";
import { Tower, LEAST } from "./tower.js";

PLACES.next = { at: [25, 0, 43.4], look: [21.6, 6, 64.3] }; PLACES.apps = { at: [43.2, 0, -16.9], look: [43.2, 1.1, -30] }; PLACES.lift = { at: [59.2, 0, -21.5], look: [56, 1.3, -22.4] }; PLACES.archive = { at: [-49.33, 0, 18.7], look: [-51.1, 1.15, 24.4] }; PLACES.cliff = { at: [-50.2, 0, -56], look: [-56, -9, -90] };
const ROOT = window.SKY_ROOT, $ = (id) => document.getElementById(id), HE = (window.BinaLang ? BinaLang.lang : document.documentElement.lang) !== "en", T = (he, en) => (HE ? he : en), N = (n) => Number(n || 0).toLocaleString(HE ? "he-IL" : "en-US");
const Q = new URLSearchParams(location.search), touch = matchMedia("(pointer: coarse)").matches, calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const NAMES = { reception: T("קבלה", "Reception"), work: T("חלל עבודה", "Workspace"), console: T("הקונסולה", "The console"), apps: T("יישומי הלשכה", "The DGO's apps"), lift: T("המעלית ליישומים", "The apps' lift"), group: T("עזריה בקבוצה", "Azaria in the group"), rest: T("חלל מנוחה", "Rest hall"), archive: T("ארכיון", "Archive"), cliff: T("הדלת אל הצוק", "The door over the edge"), stage: T("הבמה", "The stage"), gallery: T("גלריה", "Gallery"), desk: T("השולחן שלי", "My desk"), terrace: T("האורחים", "The guests"), street: number(0, T), next: T("השכנים", "The neighbours"), edge: T("תצפית על תל אביב", "Tel Aviv lookout"), home: T("החדר שלי", "My room") };

// ── the picture ──────────────────────────────────────────────────────────────
let level = Q.get("q") === null ? (touch ? 1 : 2) : +Q.get("q");                           // 0 light · 1 phone · 2 full
const gl = new THREE.WebGLRenderer({ canvas: $("world"), antialias: level > 0, powerPreference: "high-performance" });
gl.toneMapping = THREE.ACESFilmicToneMapping; gl.toneMappingExposure = 1.05; gl.shadowMap.enabled = true; gl.shadowMap.type = THREE.PCFShadowMap; gl.debug.checkShaderErrors = Q.has("debug");
const scene = new THREE.Scene(), cam = new THREE.PerspectiveCamera(68, 1, 0.08, 9000); scene.fog = new THREE.Fog(col([206, 214, 216]), 700, 5200); cam.rotation.order = "YXZ";
const sun = new THREE.DirectionalLight(col([255, 226, 184]), 4.4), fill = new THREE.HemisphereLight(col([196, 216, 236]), col([176, 142, 110]), 1.25); sun.position.copy(SUN).multiplyScalar(130); sun.target.position.set(4, 0, 6); scene.add(sun, sun.target, fill);
sun.castShadow = true; sun.shadow.mapSize.set(level > 1 ? 4096 : 2048, level > 1 ? 4096 : 2048); Object.assign(sun.shadow.camera, { left: -78, right: 78, top: 60, bottom: -60, near: 10, far: 290 }); sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.06; sun.shadow.autoUpdate = false;
let ratio = 1; function size() { if (gl.xr.isPresenting) return; const w = innerWidth, h = innerHeight; ratio = Math.min(devicePixelRatio || 1, [1, 1.5, 2][level]) * scale; gl.setPixelRatio(ratio); gl.setSize(w, h, false); cam.aspect = w / h; cam.fov = w < h ? 78 : 66; cam.updateProjectionMatrix(); if (below) below.size(w, h); } let scale = 1;
addEventListener("resize", size); $("world").addEventListener("webglcontextlost", () => setTimeout(() => location.reload(), 800));      // the phone took the graphics memory back: the world is built again

// how it runs on this device, for the app's own log: pictures a second, points a pixel, and how long the world took to open. Nothing of who holds it
const pace = () => (SKY.fps ? `?fps=${SKY.fps}&points=${ratio.toFixed(2)}&opened=${Math.round((performance.getEntriesByName("compiled")[0] || {}).startTime || 0)}&hand=${touch ? "touch" : "mouse"}` : "");
const LOAD = window.SKY_LOAD, step = (t, part) => { performance.mark(t); LOAD.say(t); LOAD.bar(part); return new Promise((r) => { setTimeout(r, 200); requestAnimationFrame(() => setTimeout(r, 0)); }); };      // the line is on the screen before the work it names begins
const MOST = 76, time = { value: 0 }, ground = new Ground(); let below = null, post = null, apps = null, tower = null, built = null, shop = null, high = LEAST, H, C, clock, street, crew, people = new Map(), greeter, cloud, tlv, dome, room3d = null, seated = null, inner = [], outer = [];

async function make() {
  await step(T("בונה את שדרות ענן", "Building Cloud Boulevard"), 0.84); const mats = materials(), photos = photographs(mats, LOAD.bring).catch((e) => { if (e.updated) LOAD.broke(e); else console.warn("photographs:", e.message); }); window.SKY.photos = photos; H = hall(mats, ground);
  pause = new Pause(mats, ground, { T, HE, doing: (s) => ACT[s.act] || "" }); H.root.add(pause.root);
  clock = new Clock(mats, HE ? "he-IL" : "en-US"); H.root.add(clock.root); H.roof.add(ceiling(mats)); post = new Post(mats, ground, { src: CONSOLE === null ? null : CONSOLE + "/", T, touch, calm }); H.root.add(post.root, post.desks); PLACES.console = post.place(cam);
  apps = new Apps(mats, ground, { T, N, touch, calm, level, here: HERE, src: (id, path = "") => (CONSOLE === null ? null : `${CONSOLE}/?bare=1#/m/${encodeURIComponent(id)}${path}`) }); H.root.add(apps.root); tower = new Tower(mats, ground, { T, N, calm, apps }); scene.add(tower.root, apps.live.root);      // an app alone, without the console round it
  C = city(mats, ground, { free: T("מגרש פנוי", "Free plot"), boulevard: T("שדרות ענן", "Cloud Boulevard") }, { time, level }); street = new Street(mats, ground, C.plots, { pick: T, state: (n) => (n.up ? T("פתוח עכשיו", "Open now") : T("לא עונה עכשיו", "Does not answer now")) }); C.root.add(street.root); dome = sky(); cloud = clouds([26, 44, 70][level]); scene.add(dome, H.root, C.root, cloud);
  await step(T("מדליק את האור", "Turning the light on"), 0.9);
  if (level > 0) try { scene.add(await light(LOAD.bring, mats.floor)); } catch (e) { if (e.updated) throw e; console.warn("light:", e.message); }      // without it the sky lights the rooms, as before
  // the light that comes back off things: the sky for what stands outside, and a room of the hall's own colours for what stands inside.
  // The room is a painted box, not a picture taken of the hall: a picture would ask the phone for every material twice.
  performance.mark("built"); const pm = new THREE.PMREMGenerator(gl), only = new THREE.Scene(), hallBox = new THREE.Scene(); only.add(sky()); const day = pm.fromScene(only, 0, 1, 9000).texture; scene.environment = day; scene.environmentIntensity = 0.62; gl.shadowMap.needsUpdate = true; sun.shadow.needsUpdate = true;
  const lit = (name, k) => new THREE.MeshBasicMaterial({ color: col(name, k), side: THREE.BackSide }), walls = new THREE.Mesh(new THREE.BoxGeometry(62, 12, 44), [lit([238, 226, 206], 1), lit("cedar", 0.62), lit("panel", 0.62), lit("floor", 0.7), lit([250, 230, 200], 1.12), lit("cedar", 0.55)]); walls.position.y = 4; hallBox.add(walls);
  for (let i = 0; i < 9; i++) { const lamp = new THREE.Mesh(new THREE.PlaneGeometry(1.2, 1.2), new THREE.MeshBasicMaterial({ color: col("lamp", 5), side: THREE.DoubleSide })); lamp.position.set((i % 3 - 1) * 14, 9.9, (Math.floor(i / 3) - 1) * 11); lamp.rotation.x = Math.PI / 2; hallBox.add(lamp); }
  const room = pm.fromScene(hallBox, 0.01, 0.1, 100).texture, INSIDE = new Set(["floor", "slats", "copper", "bar", "birch", "tread", "panel", "duct", "stoneTop", "walnut", "timber", "wood", "steel", "black", "seat", "white", "sofa", "throw", "rug"]);
  H.root.traverse((o) => { if (o.isMesh && INSIDE.has(o.name)) { o.material.envMap = room; o.material.envMapIntensity = 1.3; } }); pm.dispose();
  performance.mark("lit"); crew = new Crew(MOST); crew.bars.material.envMap = crew.balls.material.envMap = crew.cubes.material.envMap = room; scene.add(crew.root);
  greeter = crew.add({ x: BAR[0], z: BAR[1], face: 0, turn: 0, pose: "talk", tint: "lime", seed: 1, name: T("עזריה, הקבלה", "Azaria, reception"), greeter: true });
  mine = new Self({ crew, ground, mats, me, seats: free, still: calm, name: () => (world.you || "").split("@")[0] || T("אני", "Me") }); scene.add(mine.root); pressed();
  await step(T("פורש את תל אביב מתחת", "Laying Tel Aviv below"), 0.93); telAviv(LOAD.bring, [16000, 32000, 1e9][level]).then((o) => { tlv = o; o.visible = !inRoom(); o.position.y = -high; scene.add(o); }).catch((e) => { if (e.updated) LOAD.broke(e); else console.warn("tel aviv:", e.message); });
}

// a file that did not come once is never asked for again by import(): the browser keeps the failure. So it is brought first, and imported once it is here
const dark = () => { sun.shadow.needsUpdate = gl.shadowMap.needsUpdate = true; };
// the world was updated under him: what was not brought yet is gone (410, shelf.py)
let old = null; const fresh = (at) => { if (at) history.replaceState(null, "", at); location.reload(); };
function newer() { const t = $("trouble"); old = new Error("updated"); t.className = "chip"; t.textContent = T("יש גרסה חדשה. נגיעה פותחת", "A new version. Touch to open"); t.style.pointerEvents = "auto"; t.onclick = () => fresh(); t.hidden = false; }
const late = (...names) => Promise.all(names.map(async (n) => { if (old) throw old; const r = await fetch(new URL(n + ".js", import.meta.url)); if (r.status === 410) newer(); if (!r.ok) throw new Error(n + " " + r.status); await r.blob(); }));
// what people built, and what stands on the floors (build.js): it comes once the world stands, and is asked for again when it did not come
let fetching = false; async function builds() {
  if (built || fetching) return; fetching = true; try { await late("build", "pieces"); const { Built } = await import("./build.js"); built = new Built({ mats: H.mats, ground, T, N, apps, tower, me, ROOT, changed: dark }); H.root.add(built.city.root); tower.root.add(built.floor.root); const f = tower.floors[tower.ride ? tower.ride.n : tower.n]; built.risen = () => { const on = apps.on; apps.sit(null); apps.leave(); apps.at = null; if (on) go(tower.n >= 0 ? "floor/" + tower.floors[tower.n].key : "reception"); }; if (f) tower.dress(f); built.note(world.built); } catch (e) { console.warn("build:", e.message); } fetching = false;
}
// who is at an app now, over its desk (active.js). It comes once the world stands, and says with each question what he has open himself
let signs = null, bringSigns = null, tiled = 0; const tiles = () => { tiled = Date.now(); if (CONSOLE !== null && parent !== window) parent.postMessage({ type: "bina:tiles" }, CONSOLE || location.origin); };
function active(now) {
  if (signs) { if (Date.now() - tiled > 30000) tiles(); signs.take(now); return $("lift").hidden || lit(); } if (!SKY.ready) return;
  bringSigns = bringSigns || late("stations", "active").then(() => import("./active.js")).then(({ Signs }) => { signs = new Signs(apps, { T, N, into: (d) => (d.y < 0 ? tower.root : H.root) }); active(world.active); tiles(); }).catch((e) => { bringSigns = null; console.warn("active:", e.message); });
}
// ── what is true now ─────────────────────────────────────────────────────────
let pause = null, world = { working: [], resting: 0, more: 0 }, names = [], first = true;
const ACT = { tool: T("עובד", "Working"), read: T("קורא", "Reading"), think: T("חושב", "Thinking"), write: T("כותב", "Writing"), rest: T("במנוחה קצרה", "Taking a short rest") }, POSE = { tool: "type", read: "read", think: "think", write: "type" };
const desks = DESKS.map((d) => ({ ...d, who: null, screen: true })), stools = [...Array(GROUP.seats)].map((_, i) => { const a = i / GROUP.seats * Math.PI * 2, r = GROUP.r + 0.42; return { x: GROUP.x + Math.cos(a) * r, z: GROUP.z + Math.sin(a) * r, y: 0, turn: Math.atan2(-Math.cos(a), -Math.sin(a)), who: null, stool: true }; });
const seatOf = (d) => (d.stool ? { x: d.x, z: d.z, turn: d.turn } : { x: d.x, z: d.z + 0.7, turn: Math.PI }), aisle = (d) => (d.stool ? spot("g") : [d.x + (d.x > 4 ? 0.7 : -0.7), d.z + (d.z > 16 ? 1.28 : d.z > 0 ? 2.35 : 2)]);
let mine = null; const filled = () => (seated ? Math.min(seated.userData.n, level ? 1e9 : 700) : 0);
function free() { return !H || greeter.apart ? [] : [...[...desks, ...stools].filter((d) => !d.who).map((d) => ({ ...seatOf(d), y: 0, d })), ...[...chairs, ...(terrace ? terrace.spare() : [])].filter((d) => !d.who).map((d) => ({ x: d.x, y: 0, z: d.z, turn: d.turn, d })), ...BENCHES, ...(myDesk ? myDesk.free() : []), ...pause.free(), ...H.seats.slice(filled()).map((s, i, all) => ({ x: s.x, y: s.y, z: s.z, turn: s.turn, hall: true, taken: () => H.seats.length - all.length + i < filled() }))]; }      // where another may sit down meanwhile, he is told so
const things = new THREE.Group(); scene.add(things);
let lies = null, bringLies = null, told = {}, desk0rev = "";                                                    // what lies on the desks (lies.js), and which of it is known here: only what changed is sent
const draw = (d, s) => {
  if (lies) return lies.lay(d, s, told[s.id]);
  bringLies = bringLies || late("lies").then(() => import("./lies.js")).then(({ Lies }) => { lies = new Lies(things, H.mats, { T, HE, ACT, group: GROUP, ROOT, CONSOLE, talk }); for (const a of people.values()) draw(a.desk, a.s); }).catch((e) => { bringLies = null; console.warn("desks:", e.message); });
};
function sit(a, d) { const s = seatOf(d); Object.assign(a, { x: s.x, z: s.z, y: 0, face: s.turn, pose: POSE[a.s.act] || "type", home: true }); }
function come(a, d) { a.home = false; crew.send(a, [...onward(a, aisle(d)), aisle(d), [seatOf(d).x, seatOf(d).z]], () => sit(a, d)); }
function take(w) {
  world = w; if (w.desks) { Object.assign(told, w.desks); desk0rev = String(w.desk_rev || ""); } clock.zone = w.zone || ""; if (!H.signed) H.signAt({ ...NAMES, address: H.signed = number(w.number, T) }); if (w.name && !H.named) H.root.add(H.named = nameplate([/DGO/i.test(w.name) ? w.name : w.name + " DGO", number(w.number, T)], HE ? "rtl" : "ltr")); if (rested !== w.resting) { rested = w.resting; names = []; } const now = new Set(w.working.map((s) => s.id));
  // who was deleted or archived goes out at his door
  if (!leave && !first) doors ||= late("leave").then(() => import("./leave.js")).then(({ Leave }) => { leave = window.SKY.leave = new Leave({ H, ground, crew, pause, T, HE, calm, ROOT, light: dark, card, ask }); leave.take(world, 1); }, () => { doors = 0; });
  leave?.take(w);
  const back = pause.clear(w.paused || [], crew, (id) => now.has(id), () => { names = []; });
  for (const [id, a] of people) if (!now.has(id)) {                                          // it ended: he gets up and sits down on the sofas, and goes to the rest hall when there is no room there
    people.delete(id); const d = a.desk; d.who = null; if (lies) lies.clear(d); delete told[id]; a.home = false; if (leave?.out(a, id, [aisle(d), ...way(aisle(d), "d1i")])) continue; const p = (w.paused || []).find((o) => o.id === id); if (p && pause.sit(crew, a, p, [aisle(d), ...way(aisle(d), "r2")])) continue; crew.send(a, [aisle(d), ...way(aisle(d), "d1i")], () => { crew.drop(a); names = []; });
  }
  for (const s of w.working) {
    s.now = s.now || ACT[s.act]; let a = people.get(s.id); if (!a) {
      const d = (s.kind === "group" ? stools.find((x) => !x.who) : null) || desks.find((x) => !x.who); if (!d) continue; d.who = s.id; const [x, z] = spot("d1i"); a = back.get(s.id); back.delete(s.id); if (a) Object.assign(a, { s, desk: d }); else a = crew.add({ x, z, y: 0, s, desk: d, seed: [...s.id].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 997, 7) / 997 * 6.28 }); people.set(s.id, a); if (first) sit(a, d); else come(a, d);
    }
    a.s = s; if (a.home) a.pose = POSE[s.act] || "type"; draw(a.desk, s);
  }
  leave?.rest(people);
  for (const a of back.values()) pause.leave(a, crew, () => { names = []; }); pause.take(w.paused || [], crew, first, (id) => people.has(id)); const rests = w.resting + (w.paused || []).length;
  if (!seated || Math.abs(seated.userData.n - w.resting) > 3) { if (seated) { scene.remove(seated); seated.traverse((o) => { if (o.isMesh) { o.geometry.dispose(); o.material.dispose(); o.dispose(); } }); } names = []; seated = crowd(H.seats, Math.min(w.resting, level ? 1e9 : 700), time); seated.userData.n = w.resting; seated.traverse((o) => { if (o.material) o.material.envMap = crew.bars.material.envMap; }); seated.visible = shown(); scene.add(seated); }
  { const b = $("to-next"); if (b) b.hidden = !(w.neighbours || []).length; }      // there are neighbours when another organisation lives here
  try { if (w.herd) { herd = w.herd_key || ""; tiles(); if (apps.take(w.herd)) { const low = tower.n >= 0 && !tower.ride; high = tower.take(apps.desks); if (tlv) tlv.position.y = -high; panel(true); dark(); for (const k in PLACES) if (/^(app|floor)\//.test(k)) delete PLACES[k]; for (const f of tower.floors) PLACES["floor/" + f.key] = tower.place(f.n); for (const d of apps.desks) { PLACES["app/" + d.id] = apps.place(d, cam); }
    /* he is on a floor and it moved, or is no more: he moves with it */ const to = apps.again() || (low && tower.n < 0 ? "apps" : ""); if (to) go(to, false); else if (low) me.y = me.ground = me.eye = tower.y; if (built && !built.on) built.city.draw(); under(); shade(); } } if (built) built.note(w.built); else if (SKY.ready) builds(); active(w.active); } catch (e) { console.error("apps:", e.message); }
  try { if (w.neighbours && street.take(w.neighbours)) { PLACES.next = street.seat(); dark(); } } catch (e) { console.error("street:", e.message); }      // a house that does not stand stops nobody
  $("to-land").hidden = !w.country; try { guests(w); myDesk?.folk.take(w.people || [], first); } catch (e) { console.error("guests:", e.message); } boards(); $("n-work").textContent = N(w.working.length + w.more); $("n-rest").textContent = N(rests); first = false; if (chosen && chosen.n) { const h = street.of.get(chosen.n.id); card(h ? { ...chosen, n: h.n } : null); } else if (chosen && (chosen.s || chosen.g)) card(chosen);
}
// who is on the sites and the apps now sits outside (terrace.js): what he holds is what he looks with, and the sign beside him is where he is
let terrace = null, bringTerrace = null, chairs = [];
const from = (g) => [g.city, g.cc && new Intl.DisplayNames([HE ? "he" : "en"], { type: "region" }).of(g.cc)].filter(Boolean).join(", "), ago = (s) => (s < 60 ? T("עכשיו", "now") : T(`לפני ${N(Math.round(s / 60))} דק׳`, `${N(Math.round(s / 60))} min ago`)), where = (p) => (p.path && p.path !== "/" ? p.site + p.path.replace(/\/$/, "") : p.site);
const called = (g) => (g.who ? g.name || T("מחובר ללשכה", "Signed in to the DGO") : g.robot ? T("רובוט", "A robot") : T("אורח", "A guest"));
// the terrace is brought, and laid out, with the first who come: everything else already stands, and where there is room is known
function guests(w) {
  const list = w.guests || []; if (!chairs.length) chairs = H.cafe.map((c) => ({ ...c, who: null })); if (terrace) return terrace.take(list, first); if (!list.length) return;
  bringTerrace = bringTerrace || late("terrace").then(() => import("./terrace.js")).then(({ Terrace }) => { terrace = new Terrace(H.mats, ground, crew, time, { T, HE, level, chairs, me, sign: board, gone: (a) => { if (chosen === a) card(null); }, built: dark }); things.add(terrace.root); terrace.take(world.guests || [], true); }).catch((e) => { bringTerrace = null; console.warn("guests:", e.message); });
}
// what is written beside him: the app with its own glyph and the DGO it runs in, or the public site by its name
const GATE = { signin: [T("דלת הכניסה", "The sign-in door"), "key"], edge: [T("כתובת השרת", "The bare server"), "server"], link: [T("דלת הקישור", "The link's door"), "link"], ssh: [T("SSH · דלת המכונה", "SSH · the machine"), "shield"], dns: ["DNS", "network"], mail: [T("דלת הדואר", "The mail door"), "mail"], port: [T("פורט סגור", "A closed port"), "shield"] };      // what a stranger knocks on that is no app (guests.py `door`)
function board(g) { const p = g.pages[0]; if (p.door) return { name: (GATE[p.door] || GATE.edge)[0], icon: (GATE[p.door] || GATE.edge)[1] }; if (!g.app) return { name: p.site }; const d = apps.desks.find((o) => o.id === (g.of ? `${g.app}.${g.of}` : g.app)), h = d || apps.desks.find((o) => (g.of ? o.id.endsWith("." + g.of) : o.here)); return { name: d ? d.name : g.pages[0].site, of: h ? h.office : g.of, icon: (d && d.icon) || "app" }; }
const invited = () => (terrace ? [...crew.all, ...terrace.still] : crew.all), visitors = () => world.guests_all || { people: (world.guests || []).filter((g) => !g.robot).length, robots: (world.guests || []).filter((g) => g.robot).length };
function boards() {
  const w = world, by = (k) => w.working.filter((s) => s.act === k).length, total = w.working.length + w.more, face = "Heebo, Assistant, system-ui, sans-serif";
  const rows = [[T("עכשיו", "Now"), [[T("עובדים", "Working"), N(total)], [T("בקבוצה", "In the group"), N(w.working.filter((s) => s.kind !== "talk").length)], [T("נחים", "Resting"), N(w.resting + (w.paused || []).length)], [T("אורחים", "Guests"), N(visitors().people + visitors().robots + (visitors().more || 0))]]], [T("מה עושים", "Doing"), [[ACT.tool, N(by("tool"))], [ACT.write, N(by("write"))], [ACT.read, N(by("read"))], [ACT.think, N(by("think"))]]], [T("הבית", "The house"), [[T("שולחנות פנויים", "Free desks"), N(desks.filter((d) => !d.who).length)], [T("מושבי מנוחה", "Rest seats"), N(H.seats.length)], [T("כתובת", "Address"), T("ענן 1", "Cloud 1")]]]];
  H.boards.forEach(({ x, c, t }, i) => { const W = c.width; x.fillStyle = css("black"); x.fillRect(0, 0, W, c.height); x.direction = HE ? "rtl" : "ltr"; x.fillStyle = css("lime"); x.textAlign = HE ? "right" : "left"; x.font = `700 40px ${face}`; x.fillText(rows[i][0], HE ? W - 26 : 26, 60); x.fillStyle = css("paper"); rows[i][1].forEach(([k, v], j) => { x.font = `500 33px ${face}`; x.textAlign = HE ? "right" : "left"; x.fillText(k, HE ? W - 26 : 26, 126 + j * 64); x.textAlign = HE ? "left" : "right"; x.font = `700 33px ${face}`; x.fillText(v, HE ? 26 : W - 26, 126 + j * 64); }); t.needsUpdate = true; });
  const { x, c, t } = H.stage; x.fillStyle = css("black"); x.fillRect(0, 0, c.width, c.height); x.direction = HE ? "rtl" : "ltr"; x.textAlign = "center"; x.fillStyle = css("lime"); x.font = `800 230px ${face}`; x.fillText(N(w.resting), c.width / 2, 260); x.fillStyle = css("paper"); x.font = `500 74px ${face}`; x.fillText(T("שיחות שהסתיימו נחות כאן", "conversations that ended rest here"), c.width / 2, 400); t.needsUpdate = true;
}
let asking = false, rested = -1, herd = "";                                                   // herd: which list of apps is known here; the same one is not sent again
const asks = () => { const q = [pace().slice(1), herd && "herd=" + herd, desk0rev && "desk=" + desk0rev, signs && signs.said()].filter(Boolean).join("&"); return q && "?" + q; };
let leave = null, doors = 0;
async function ask() {
  if (asking) return; asking = true;                                                          // one question at a time, however long it takes
  try { const early = await window.SKY_FIRST; window.SKY_FIRST = null; const r = early || await fetch(ROOT + "api/world" + asks(), { credentials: "same-origin", cache: "no-store" }), w = await r.json(); if (!r.ok || !w.ok) throw new Error(w.detail || r.status); $("trouble").hidden = !old; take(w); }
  catch (e) { $("trouble").hidden = false; console.warn("world:", e.message); if (first) { take({ working: [], resting: 0, more: 0 }); first = true; } }
  finally { asking = false; }
}
function stroll() {                                                                         // a cup of coffee: one of those who sit goes to the bar and back
  if (!crew || document.hidden) return; const free = [...people.values()].filter((a) => a.home && !a.desk.stool && a.desk.x < 20); if (!free.length || (free.length < 3 && Math.random() < 0.6) || [...people.values()].some((a) => !a.home)) return; const a = free[Math.floor(Math.random() * free.length)], d = a.desk, bar = [[-3.6, 5.0], [0.8, 5.2], [3.4, 4.6]][Math.floor(Math.random() * 3)]; a.home = false;
  crew.send(a, [aisle(d), ...way(aisle(d), bar), bar], () => { a.pose = "stand"; a.face = Math.PI; setTimeout(() => { a.face = undefined; if (a.s && people.get(a.s.id) === a) crew.send(a, [...way(bar, aisle(d)), aisle(d), [seatOf(d).x, seatOf(d).z]], () => sit(a, d)); }, 4200); });
}

// ── walking and looking ──────────────────────────────────────────────────────
const me = { x: -14.8, y: 0, z: 40, ground: 0, yaw: 0, tip: 0 }, keys = {}, stick = { x: 0, y: 0, id: null }, god = { on: false, x: 0, z: 6, turn: 0.55, tip: 0.86, far: 74 }; let fly = null, chosen = null, tour = null, bob = 0, wake = 0;
const ease = (t) => t * t * (3 - 2 * t), aim = (from, to) => ({ yaw: Math.atan2(from[0] - to[0], from[2] - to[2]), tip: Math.atan2(to[1] - from[1], Math.hypot(to[0] - from[0], to[2] - from[2])) }), near = (a, b) => ((b - a + Math.PI) % (Math.PI * 2) + Math.PI * 2) % (Math.PI * 2) - Math.PI;
function go(name, slow = true) {
  built?.stop?.();
  const floor = name.startsWith("floor/") && tower ? tower.floors.find((f) => f.key === name.slice(6)) : null; if (floor) { tower.stand(floor.n); PLACES[name] = tower.place(floor.n); }
  const app = name.startsWith("app/") && apps ? apps.get(name.slice(4)) : null;
  if (post) { if (name !== "console") post.sit(false); if (!app) apps.sit(null); if (name === "console") { PLACES.console = post.place(cam); post.sit(true); post.tall = cam.aspect < 0.85; } if (app) { post.leave(); PLACES[name] = apps.sit(app, cam); } $("rise").hidden = !seated0(); }
  if (tower && !floor && !(app && app.key)) tower.home(); under();
  const p = PLACES[name]; if (!p) return; if (mine) mine.free(); stopTour(); roof(true); god.on = false; $("god").setAttribute("aria-pressed", "false"); const e = [p.at[0], p.at[1] + 1.62, p.at[2]], a = aim(e, p.look), from = { x: cam.position.x, y: cam.position.y, z: cam.position.z, yaw: cam.rotation.y, tip: cam.rotation.x }, L = Math.hypot(e[0] - from.x, e[1] - from.y, e[2] - from.z);
  Object.assign(me, { x: p.at[0], y: p.at[1], z: p.at[2], ground: p.at[1], eye: p.at[1], ...a }); fly = slow && !calm && L > 0.5 ? { t: 0, for: Math.min(2.6, 0.7 + L / 40), from, to: { x: e[0], y: e[1], z: e[2], ...a }, arc: L > 14 ? Math.min(5, L / 9) : 0 } : null; if (location.hash !== "#/" + name) history.replaceState(null, "", "#/" + name); $("where").textContent = app ? app.name + " · " + app.office : floor ? storey(floor) : NAMES[name]; $("places").hidden = true; card(null); settle(name === "home"); wake = 1;
}
function roof(on) { if (H) H.roof.visible = on; if (cloud) cloud.visible = true; }
const seated0 = () => !!post && (post.on || apps.on);                                            // he sits at a desk whose screen is a page
// ── the way in, and his own desk in the gallery (start.js, DGO-4671): out of the sky into its chair, and on into the screen that stands there ──
let myDesk = null, bringDesk = null; const atMine = () => !!myDesk && !!mine && !!mine.sat && mine.sat.d === myDesk.desk;
const stood = () => (bringDesk = bringDesk || late("start").then(() => import("./start.js")).then(({ Start, Folk }) => { const s = new Start(H.mats, ground, { T }); s.screen({ T, post, guest: GUEST, way: () => fly }); H.root.add(s.root); PLACES.desk = s.place; s.folk = new Folk(H.mats, ground, crew, { T, calm, me, gone: (a) => { if (chosen === a) card(null); }, built: dark }); s.root.add(s.folk.root); s.folk.take(world.people || [], true); dark(); return (myDesk = window.SKY.desk = s); }).catch((e) => { bringDesk = null; throw e; }));
async function enter(sky) {
  try { await stood(); } catch (e) { if (e.updated) return LOAD.broke(e); console.warn("desk:", e.message); return go("gallery", false); }
  if (below && below.land.on) below.on(false); go("desk", !sky && !!window.SKY.ready); const sits = () => mine.sit(myDesk.seat);
  if (sky && !calm) fly = { t: 0, for: myDesk.long, at: (c, t) => myDesk.lay(c, t), then: () => { Object.assign(me, { yaw: cam.rotation.y, tip: cam.rotation.x, low: 0.38 }); sits(); post.sits = 0.6; myDesk.landed = time.value + 2.6; } }; else if (fly) fly.then = sits; else sits();
}
// ── the lift, and the floors under the city (tower.js) ──
const storey = (f) => f.name + " · " + T(`קומה ${N(f.n + 1)}`, `Floor ${N(f.n + 1)}`);
let deep = false;
function under() {                                           // down there the building above is not drawn, and the sun's shadows are those of that floor
  if (!tower || tower.deep === deep) return; deep = tower.deep; if (!inRoom() && !greeter.apart) for (const o of [H.root, crew.root, things, seated]) if (o) o.visible = !deep; shade();
}
function shade() { const y = tower.n >= 0 ? tower.y : 0, [x, z] = y ? [43, -32] : [4, 6]; sun.position.copy(SUN).multiplyScalar(130); if (y) sun.position.add(V.set(x, y, z)); sun.target.position.set(x, y, z); sun.target.updateMatrixWorld(); dark(); }
function ridden(dt) {                                        // → he is on his way: his legs rest, his eyes are his own
  if (!tower.ride) return false; const came = tower.tick(dt); me.y = me.ground = me.eye = tower.y; under(); if (!came) return true;
  const n = tower.n, f = tower.floors[n], p = tower.place(n); shade(); join([p.at[0], p.at[2]], p.look, p.at[1]); $("where").textContent = f ? storey(f) : NAMES.apps; history.replaceState(null, "", f ? "#/floor/" + f.key : "#/"); return true;
}
function ride(n) { built?.stop?.(); if (mine) mine.free(); stopTour(); card(null); $("places").hidden = true; const x = PLACES.lift.at[0], z = PLACES.lift.at[2]; if (!tower.go(n)) return; Object.assign(me, { x, z, y: tower.y, ground: tower.y, eye: tower.y }); $("where").textContent = n < 0 ? T("עולים ללשכה", "Up to the DGO") : T("יורדים: ", "Going down: ") + storey(tower.floors[n]); }
function panel(anew) {                                       // the buttons are there while he stands in the lift
  if (!tower) return; const open = !!tower.floors.length && !built?.on && !tower.ride && !fly && !god.on && !inRoom() && !greeter?.apart && !(below && below.land.on) && tower.within(me.x, me.z, -0.1) && Math.abs(me.ground - tower.y) < 0.5, box = $("lift"); if (open && box.hidden) { $("lift-in").value = ""; anew = true; $("hint").hidden = true; } if (box.hidden === open) box.hidden = !open; if (!open || !anew) return;
  const q = $("lift-in").value.trim().toLowerCase(), rows = [...(tower.n >= 0 && !q ? [{ n: -1, name: T("הלשכה, למעלה", "The DGO, up") }] : []), ...tower.floors.filter((f) => !q || f.name.toLowerCase().includes(q) || f.key.includes(q))];
  $("floors").replaceChildren(...rows.map((f) => { const b = document.createElement("button"), i = document.createElement("b"); b.type = "button"; b.className = f.n < 0 ? "btn primary" : "btn"; i.textContent = N(f.n + 1); b.append(i, f.name); if (f.n === tower.n) b.setAttribute("aria-current", "true"); b.desks = f.on || []; b.onclick = () => (f.n === tower.n ? go("floor/" + f.key) : ride(f.n)); return b; })); lit();
}
function lit() { if (signs) for (const b of $("floors").children) { const at = signs.line(b.desks); b.classList.toggle("live", !!at); b.title = at; } }      // the floors where somebody is now: said anew while the list is open
function rise0() { if (post && post.leant) return post.lean(false); if (!seated0()) return; post.sit(false); apps.sit(null); $("rise").hidden = true; $("where").textContent = ""; if (/^#\/(console$|app\/)/.test(location.hash)) history.replaceState(null, "", "#/"); }      // he leaves the desk: the page goes back behind the picture
function bird() { if (fly?.at) fly = null; built?.stop?.(); rise0(); stopTour(); if (tower) { if (tower.deep) { me.x = 43; me.z = -30; } tower.home(); under(); } god.on = !god.on; settle(false); $("god").setAttribute("aria-pressed", String(god.on)); if (god.on) { god.x = Math.max(-45, Math.min(45, me.x)); god.z = Math.max(-20, Math.min(40, me.z)); roof(false); card(null); $("where").textContent = T("מבט על", "From above"); history.replaceState(null, "", "#/above"); } else { roof(true); me.x = god.x; me.z = god.z; me.y = 0.4; const y = ground.at(me.x, me.z, 0.4); if (y === null || Math.abs(god.z) > 60) go("reception"); else { me.y = me.ground = me.eye = y; me.tip = 0; me.yaw = god.turn; $("where").textContent = ""; } } }

const pads = new Map(), two = () => { const [a, b] = [...pads.values()]; return { d: Math.hypot(a.x - b.x, a.y - b.y), a: Math.atan2(b.y - a.y, b.x - a.x), y: (a.y + b.y) / 2 }; }; const view = $("world");
// farther and nearer, one way for the wheel and for two fingers: from his own eyes up to the bird's, from there to the country below, and back (a finger that trembled opens nothing)
let grown = 1, since = 0, missed = -99; const LOW = 14, HIGH = 1500, WARM = 420, rise = (tip) => { god.tip = Math.max(0.2, Math.min(1.5, god.tip + tip)); };
function nearer(by) {
  if (!god.on) { if (by <= 1 || inRoom()) return; if (time.value - since > 0.6) grown = 1; since = time.value; grown *= by; if (grown < 1.3) return; grown = 1; god.far = LOW + 8; god.turn = me.yaw; bird(); return; }
  if (by < 1 && god.far <= LOW) return bird();
  god.far = Math.max(LOW, Math.min(HIGH, god.far * by)); if (!world.country) return;
  if (old && !below && by > 1 && god.far >= HIGH) return fresh("#/land"); if (time.value - missed < 30) return; if (god.far > WARM && !below) country().then((b) => { below = b; b.size(innerWidth, innerHeight); }, () => { missed = time.value; });                        // it is here, and stands, before one is up to it
  if (by > 1 && god.far >= HIGH) intoLand(true);
}
const risen = (far) => ({ x: god.x, z: god.z, turn: god.turn, tip: god.tip, far, high, fov: cam.fov }), aloft = () => { const d = Math.cos(god.tip) * god.far; return V.set(god.x + Math.sin(god.turn) * d, Math.sin(god.tip) * god.far, god.z + Math.cos(god.turn) * d); };      // what the map needs to go on from here (land.js), and where the bird's eye stands
view.addEventListener("pointerdown", (e) => { view.setPointerCapture(e.pointerId); if (built?.on && !pads.size && shop.grab(aimed(e.clientX, e.clientY))) { pads.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t: performance.now(), carries: true }); return; } const left = e.pointerType !== "mouse" && !god.on && e.clientX < innerWidth * 0.5 && e.clientY > innerHeight * 0.35 && stick.id === null; pads.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t: performance.now(), stick: left }); if (left) { stick.id = e.pointerId; $("stick").hidden = false; $("stick").style.transform = `translate(${e.clientX}px, ${e.clientY}px)`; $("knob").style.transform = ""; } $("hint").hidden = true; fly = null; if (pads.size === 1 && !god.on && mine && mine.shown) { const p = pads.get(e.pointerId); if (!left) p.long = setTimeout(() => { if (pads.get(e.pointerId) !== p || pads.size > 1 || god.on || !mine.shown) return; p.points = true; mine.point(aimed(p.x, p.y)); }, 420); } });
view.addEventListener("pointermove", (e) => {
  const p = pads.get(e.pointerId); if (!p) return; const dx = e.clientX - p.x, dy = e.clientY - p.y; if (p.long && !p.points && Math.hypot(e.clientX - p.x0, e.clientY - p.y0) > 9) { clearTimeout(p.long); p.long = 0; }
  if (p.carries) { if (p.went || Math.hypot(e.clientX - p.x0, e.clientY - p.y0) > 6) { p.went = true; shop.carry(aimed(e.clientX, e.clientY)); } return; }
  if (p.points) { p.x = e.clientX; p.y = e.clientY; if (mine.shown) mine.point(aimed(p.x, p.y)); return; }
  if (p.stick) { const X = e.clientX - p.x0, Y = e.clientY - p.y0, L = Math.hypot(X, Y) || 1, k = Math.min(1, L / 52); stick.x = X / L * k; stick.y = Y / L * k; $("knob").style.transform = `translate(${X / L * k * 44}px, ${Y / L * k * 44}px)`; }
  else if (below && below.land.on) return;
  else if (pads.size === 2 && stick.id === null) { const was = two(); p.x = e.clientX; p.y = e.clientY; const is = two(); if (god.on) { god.turn += near(was.a, is.a); rise((is.y - was.y) * 0.004); } nearer(was.d / Math.max(20, is.d)); return; }
  else if (god.on) { if (e.shiftKey || e.buttons === 2) { god.turn -= dx * 0.005; rise(dy * 0.004); } else { const k = god.far * 0.0016, c = Math.cos(god.turn), s = Math.sin(god.turn); god.x -= (dx * c + dy * s) * k; god.z -= (dy * c - dx * s) * k; } }
  else { const k = e.pointerType === "mouse" ? 0.0034 : 0.0056; seek = 0; me.yaw -= dx * k; me.tip = Math.max(-1.35, Math.min(1.35, me.tip - dy * k)); if (tour) tour.own = time.value + 3; }
  p.x = e.clientX; p.y = e.clientY;
});
const up = (e) => { const p = pads.get(e.pointerId); pads.delete(e.pointerId); if (!p) return; if (p.carries) return shop.put(); clearTimeout(p.long); if (p.points) mine.lower(); if (p.stick) { stick.id = null; stick.x = stick.y = 0; $("stick").hidden = true; } if (e.type === "pointerup" && performance.now() - p.t < 350 && Math.hypot(e.clientX - p.x0, e.clientY - p.y0) < 9) tap(e.clientX, e.clientY); };
view.addEventListener("pointerup", up); view.addEventListener("pointercancel", up); view.addEventListener("contextmenu", (e) => e.preventDefault()); view.addEventListener("wheel", (e) => { nearer(Math.exp(Math.max(-0.3, Math.min(0.3, e.deltaY * 0.0012)))); e.preventDefault(); }, { passive: false });
addEventListener("keydown", (e) => { if (e.target.closest && (e.target.closest("input, textarea") || (e.target.closest("button, a") && e.key === "Enter"))) return; keys[e.code] = true; if (/^(Arrow|Key[WASD])/.test(e.code)) { fly = null; $("hint").hidden = true; } if (e.code === "KeyG") bird(); if (e.code === "KeyV" && mine) { mine.toggle(); pressed(); } if (e.code === "KeyE" && mine) mine.tap(); if (e.code === "Escape") { rise0(); card(null); $("places").hidden = true; } }); addEventListener("keyup", (e) => { keys[e.code] = false; }); addEventListener("blur", () => { for (const k in keys) keys[k] = false; });

// map.js, DGO-4738
// what the DGO has, on the bar: the computers and the credit, as the apps in charge say it (tanks.js)
let tanks = null; const vessels = () => late("tanks").then(() => import("./tanks.js")).then(({ Tanks }) => { tanks = window.SKY.tanks = new Tanks(H.mats, { T, HE, ROOT, changed: dark }); H.root.add(tanks.root); }, () => setTimeout(vessels, 4000));
let atlas; const maps = () => late("map", "chart", "paths").then(() => import("./map.js")).then((m) => (atlas = m.bring({ ground, NAMES, ACT, C, street, called, from, invited, join, beside, stop() { rise0(); stopTour(); card(null); } })), () => setTimeout(maps, 4000));
const ray = new THREE.Raycaster(), P2 = new THREE.Vector2(), V = new THREE.Vector3(), aimed = (x, y) => { P2.set(x / innerWidth * 2 - 1, 1 - y / innerHeight * 2); ray.setFromCamera(P2, cam); return ray.ray; };
// he himself: seen from behind or looked out of, and what the button by him offers (self.js)
const OFFERS = { cab: T("חזרה למעלית", "Back to the lift"), desk: T("לשבת מול המחשב", "Sit at the computer"), sit: T("לשבת", "Sit down"), up: T("לקום", "Stand up"), lift: T("להרים את הכיסא", "Set the chair up") }; let offered = "";
function pressed() { $("self").setAttribute("aria-pressed", String(!!mine && mine.on)); }
function offer() { if (post) $("rise").hidden = !(seated0() || post.leant); const o = !mine || built?.on || seated0() || (post && post.leant) || god.on || fly || (tour && mine.offer !== "up") || chosen || !$("places").hidden || inRoom() || (below && below.land.on) || tower.ride || !$("lift").hidden ? "" : mine.offer === "sit" && mine.by.d && mine.by.d.screen && CONSOLE !== null && !GUEST ? "desk" : mine.offer || (tower.n >= 0 ? "cab" : ""); if (o === offered) return; offered = o; $("sit").hidden = !o; if (o) { $("sit").textContent = OFFERS[o]; $("hint").hidden = true; } }
// a telephone, a tablet or a laptop somebody put somewhere: its page opens in the air before whoever touched it
function held0(d) { const src = apps.page(d); if (!src) { $("where").textContent = d.name + " · " + T("לא מחובר עכשיו", "not connected now"); return; } apps.leave(); stopTour(); card(null); post.show(src, d.name, cam, me); }
async function build() {                                     // he builds: its screen is brought when it is first asked for (workshop.js)
  if (god.on) bird(); if (inRoom() || tower.ride || fly || greeter.apart) return; const soon = () => { $("where").textContent = T("החפצים עוד בדרך. לנסות שוב בעוד רגע", "The things are on their way. Try again in a moment"); }; if (!built) { soon(); return builds(); }
  if (!shop) { try { await late("workshop"); } catch { return soon(); } const { workshop } = await import("./workshop.js"); shop = shop || workshop({ built, apps, gl, T, N, HE, ROOT, before: () => { rise0(); stopTour(); card(null); if (mine) mine.free(); $("places").hidden = $("hint").hidden = $("sit").hidden = true; offered = ""; } }); window.SKY.shop = shop; } shop.open();
}
async function tap(x, y) {
  if (built?.on) return shop.tap(aimed(x, y));
  if (bub.hears) return;                                    // he is being spoken to: a touch of the world does not cut the recording
  P2.set(x / innerWidth * 2 - 1, 1 - y / innerHeight * 2); ray.setFromCamera(P2, cam); let best = null, by = 1e9; const free0 = post && !seated0() && !god.on && !inRoom(), desk0 = free0 ? post.hit(ray) : 1e9, app0 = free0 ? apps.hit(ray) : null;
  if (GUEST && post && seated0()) { const at = apps.on ? apps.at : null; if (Post.out(at ? apps.hit(ray)?.d === at && apps.page(at) : post.hit(ray) < 30 && CONSOLE + "/#/")) return; }      // he stands before a screen that is a picture here: a touch of it opens it
  if (greeter.apart && den.small) { V.fromArray(den.small.at).add(den.root.position); if (ray.ray.distanceToPoint(V) < 0.28) return go("reception"); }      // his DGO on the shelf: a touch goes in
  let off = 1e9; for (const a of deep ? [] : invited()) { if (!a.head || a.mine) continue; V.set(a.x, a.y + 1, a.z); const d = ray.ray.distanceToPoint(V), L = V.distanceTo(ray.ray.origin); if (d < 0.75 + L * 0.012 && L < (god.on ? 400 : 45) && L < by) { best = a; by = L; off = d; } }
  if (post && !god.on && !inRoom() && post.mine(ray)) return post.lean(true);
  const note = free0 && !post.leant && !deep && !greeter.apart ? myDesk?.paper(ray) : null; if (note) return atMine() && !Post.shut(note[2]) ? myDesk.open(note) : air(note[2], note[1]);      // what waits for him, on his own desk
  const own = !god.on && mine && !deep ? mine.pick(ray.ray) : null, lie = free0 && !post.leant && lies && !deep && !greeter.apart && CONSOLE !== null ? lies.hit(ray) : null; if (own && !own.hall && !(lie && lie.far < own.far) && !(best && off <= own.d)) return own.act();
  const house = !deep && (god.on || !H.within(me.x, me.z)) ? street.hit(ray) : null, before = (far) => !house || far < house.far; if (lie && lie.far < desk0 && !(app0 && app0.far < lie.far) && !(best && by < lie.far && (off < 0.3 || ray.ray.distanceToPoint(V.fromArray(best.head)) < 0.24)) && before(lie.far) && air(...lies.open(lie))) return; if (best && by < desk0 && before(by) && !(app0 && app0.far < by)) return card(best); if (app0 && app0.far < 30 && app0.far < desk0 && before(app0.far)) return app0.d.small ? held0(app0.d) : Post.out(apps.page(app0.d)) || go("app/" + (app0.d.key || app0.d.id)); if (desk0 < 30 && before(desk0)) return Post.out(CONSOLE + "/#/") || go("console");
  const crate = free0 && !deep && leave?.hit(ray); if (crate && before(crate.far) && !(app0 && app0.far < crate.far)) return card({ gone: crate, boxed: 1 });
  { const it = tanks && free0 && !deep && !greeter.apart ? tanks.hit(ray.ray) : null; if (it && it.far < 40 && it.far < desk0 && !(app0 && app0.far < it.far) && !(best && by < it.far) && before(it.far)) { const s = tanks.stand(it); stopTour(); return join(s.at, s.look); } }      // a touch of a tank: he goes up to it, and reads it
  if (seated) { const hit = ray.intersectObjects(seated.children, false)[0]; if (hit && hit.distance < 60 && before(hit.distance)) { const i = hit.object.userData.who[hit.instanceId]; if (!names.length) { try { names = (await (await fetch(ROOT + "api/resting", { credentials: "same-origin" })).json()).resting || []; } catch { names = []; } } const r = names[i]; if (r) return card({ gone: { id: r[0], title: r[1], at: r[2], kind: r[3] }, head: [hit.point.x, hit.point.y + 0.4, hit.point.z] }); } }
  if (own) return own.act(); card(house && house.far < (god.on ? 500 : 90) ? { n: house.n } : null);
}
function card(a) {
  const box = $("card"), own = chosen === greeter && !box.hidden && !!chat.you; chosen = a; meet(!!a && a === greeter); if (a && a === greeter && !a.apart && !chat.busy && !own && bub.meet()) { box.hidden = true; return; } bub.leave();      // he is talked to in the console's own bubble, where there is one
  box.hidden = !a; leave?.card(a); if (!a) return; const s = a.s, g = a.gone, at = (x) => new Date(/Z|\+/.test(x) ? x : x + "Z"), when = (x) => at(x).toLocaleString(HE ? "he-IL" : "en-GB", { day: "numeric", month: "numeric", hour: "2-digit", minute: "2-digit" });
  $("card-apps").hidden = !a.n; if (a.g) return visitor(a); if (a.n) return neighbour(a.n); $("card-name").textContent = a.greeter ? a.name : s ? (s.title || T("שיחה בקבוצה", "A conversation of the group")) : g.title || T("תשובה בקבוצה", "An answer in the group"); $("card-state").textContent = a.greeter ? chat.busy ? ACT[chat.act] : T("מקבל את פניך", "At your service") : s ? ACT[s.act] : g.state || T("נח", "Resting"); $("card-state").dataset.act = a.greeter ? chat.busy ? chat.act : "tool" : s ? s.act : "rest";
  $("talk").hidden = !a.greeter; if (a.greeter) $("card-now").before($("card-said")); else $("card-now").after($("card-said"));      // at the reception: what was asked, and under it the answer
  $("card-now").textContent = a.greeter ? chat.now || hello() : s ? s.now : ""; $("card-said").textContent = a.greeter ? (chat.you ? "«" + chat.you + "»" : "") : s && s.said && s.said !== s.now ? "«" + s.said + "»" : ""; const facts = s ? [s.who && T("ביקש: ", "Asked by: ") + s.who, s.since && T("מאז ", "Since ") + when(s.since), s.held ? T("על השולחן: ", "On the desk: ") + N(Math.round(s.held / 1000)) + T(" אלף טוקנים", "k tokens") : "", s.model] : g ? [T("הסתיימה ", "Ended ") + when(g.at)] : []; $("card-facts").textContent = facts.filter(Boolean).join(" · ");
  const id = s ? s.id : g ? g.id : "", l = $("card-open"); l.hidden = !id || CONSOLE === null; if (id) { l.href = talk(id); l.dataset.id = id; } $("card-tour").hidden = !a.greeter || !!chat.you;
}
// who speaks with him sees all of him: he hops over the counter, between two of its lamps, and back when the card closes
let met = false, raised = 0, seek = 0;
function meet(on) {
  if (!greeter || tour || met === on) return; met = on; seek = on ? 1 : 0; if (greeter.apart) return; const to = on ? FRONT.find(([x, z]) => Math.hypot(me.x - x, me.z - z) > 1.7) || FRONT[1] : BAR; greeter.face = on ? undefined : 0;
  if (calm) Object.assign(greeter, { x: to[0], z: to[1], path: null }); else crew.send(greeter, (on ? Math.hypot(greeter.x - BAR[0], greeter.z - BAR[1]) > 3.6 && foot(to) : sent && home()) || desk([greeter.x, greeter.z], to)); sent = false;
}
// an order to him in the world (bubble.js): he goes there on his feet, round what stands between, the eyes go with him, and what he says to it is in the bubble. "" is a no: the words go to him as words
let sent = false; const GOES = { out: ["", T("יוצא החוצה.", "Going outside.")], terrace: ["t2", T("הולך למרפסת.", "Going to the terrace.")], work: ["w2", T("הולך לחלל העבודה.", "Going to the workspace.")], group: ["g", T("הולך לשולחן הקבוצה.", "Going to the group's table.")], rest: ["d1i", T("הולך לחלל המנוחה.", "Going to the rest hall.")] };
function foot([x, z], from) {                                     // …and round whoever sent him: he is a post on the floor while the way is found
  const hop = !from && greeter.path && greeter.path[0].hop ? [greeter.path[0]] : [], a = from || hop[0] || greeter, go = () => route(ground, { x: a.x, z: a.z, ground: 0 }, { x, y: 0, z }), n = ground.walls.length; let p = null;
  if (Math.abs(me.ground) < 0.5) { const at = (k) => [me.x + Math.sin(k * Math.PI / 4) * 1.1, me.z + Math.cos(k * Math.PI / 4) * 1.1]; for (let k = 0; k < 8; k++) ground.wall(at(k), at(k + 1), 0, 2, 0.05); try { p = go(); } finally { ground.drop(ground.walls.slice(n)); } }
  p = p || go(); return p && [...hop, ...p];
}
// outside, behind the glass, where most of him is seen from here: over the desks and between the plants and the posts, whose outlines the floor knows
function seen([x, z]) {
  let n = 0; const up = me.ground + 1.62, hidden = (px, h) => ground.walls.some((w) => { if (w.r > 0.06) return false; const dx = px - me.x, dz = z - me.z; if (w.y1 === 1.6) { const mx = (w.ax + w.bx) / 2 - me.x, mz = (w.az + w.bz) / 2 - me.z, t = (mx * dx + mz * dz) / (dx * dx + dz * dz); return t > 0.03 && t < 0.98 && Math.hypot(mx - dx * t, mz - dz * t) < 0.6 && up + (h - up) * t < 1.9; } const ex = w.bx - w.ax, ez = w.bz - w.az, k = dx * ez - dz * ex; if (Math.abs(k) < 1e-9) return false; const t = ((w.ax - me.x) * ez - (w.az - me.z) * ex) / k, u = ((w.ax - me.x) * dz - (w.az - me.z) * dx) / k, y = up + (h - up) * t; return t > 0.03 && t < 0.98 && u >= 0 && u <= 1 && y > w.y0 && y < (w.y1 === 1 ? 1.42 : w.y1); });      // a desk is as high as its screen, and a plant as wide as its leaves
  for (const h of [0.35, 1, 1.65]) for (const s of [-0.3, 0, 0.3]) if (!hidden(x + s, h)) n++; return n;
}
const DOOR = [-14.8, 24.8];                                   // past the middle of the entrance, and only then along the glass
function outside() { let best = null, most = -9; for (let x = -16; x <= 9; x += 1.25) { const p = [x, 24.4 + (x + 30) * 0.041], k = ground.at(...p, 0) === null ? -9 : seen(p) - Math.hypot(p[0] - me.x, p[1] - me.z) * 0.08; if (k > most) { most = k; best = p; } } return best; }
function home() { if (Math.hypot(greeter.x - BAR[0], greeter.z - BAR[1]) < 3.6) return null; const p = foot(FRONT[0]); return p && [...p, { x: BAR[0], z: BAR[1], y: 0, hop: 1.15 }]; }
function errand(o) {
  if (!o || !met || greeter.apart || tour || god.on || inRoom() || (o.bare && Math.hypot(greeter.x - BAR[0], greeter.z - BAR[1]) < 4.5)) return "";
  if (o.do === "tour") { setTimeout(() => { if (met) startTour(); }, 900); return T("יוצאים לסיור.", "Let us go round."); }
  if (o.do === "stay") { if (!greeter.path) return ""; greeter.path = greeter.path[0].hop ? greeter.path.slice(0, 1) : null; sent = true; return T("עומד כאן.", "Standing here."); }
  if (o.do === "here" && Math.hypot(me.x - greeter.x, me.z - greeter.z) < 2.6) return T("אני כאן.", "I am here."); const by = o.do === "here" ? Math.abs(me.ground) < 0.5 && beside({ x: me.x, z: me.z, y: me.ground }, greeter) : o.do === "back" ? FRONT[0] : o.do === "out" ? outside() : spot(GOES[o.to || o.do][0]), door = o.do === "out" && foot(DOOR), on = door && foot(by, { x: DOOR[0], z: DOOR[1] }), p = by && (on ? [...door, ...on] : foot(by));
  if (!p) return T("לשם אני לא מגיע ברגל מכאן.", "I cannot get there on foot from here."); sent = true; seek = 1; greeter.face = undefined; if (calm) Object.assign(greeter, { x: by[0], z: by[1], path: null }); else crew.send(greeter, p);
  return o.do === "here" ? T("בא אליך.", "Coming to you.") : o.do === "back" ? T("חוזר לדלפק.", "Going back to the desk.") : GOES[o.to || o.do][1];
}
function raise(dt) {                                        // …and the picture stands above the card, down to his feet
  let to = 0; if (met && !greeter.path) greeter.face = Math.atan2(me.x - greeter.x, me.z - greeter.z);
  if (seek > 0 && (!greeter.path || sent) && !god.on && !fly) { if (!greeter.path) seek -= dt; const k = Math.min(1, dt * 5); me.yaw += near(me.yaw, Math.atan2(me.x - greeter.x, me.z - greeter.z)) * k; me.tip += (-0.02 - me.tip) * k; }      // the eyes go to him once, and then they are the visitor's again
  if (met && chosen === greeter && !god.on && !fly) { V.set(greeter.x, greeter.y, greeter.z).project(cam); const c = bub.box(innerWidth, innerHeight) || $("card").getBoundingClientRect(), x = (V.x + 1) / 2 * innerWidth; if (V.z < 1 && x > c.left - 40 && x < c.right + 40) to = Math.max(0, Math.min(innerHeight * 0.32, (1 - V.y) / 2 * innerHeight + raised - c.top + 14)); }
  if (built?.on) to = built.low / 2;                        // and above the catalogue of one who builds
  raised += (to - raised) * (calm ? 1 : Math.min(1, dt * 3.5)); if (to || raised > 0.5) cam.setViewOffset(innerWidth, innerHeight, 0, raised, innerWidth, innerHeight); else if (cam.view && cam.view.enabled) { raised = 0; cam.clearViewOffset(); }
}
// what is said to him at the reception, and what he answers: a real conversation, whose id and pass this device keeps
const chat = { you: "", now: "", act: "think", busy: false, turn: 0 }, KEPT = "sky.talk", kept = (v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(KEPT) || "null"); if (v) localStorage.setItem(KEPT, JSON.stringify(v)); else localStorage.removeItem(KEPT); } catch { /* a private window keeps nothing: he starts anew */ } return null; };
const wait = (ms) => new Promise((ok) => setTimeout(ok, ms)), short = (s) => (s.length > 150 ? s.slice(0, 150).replace(/\s+\S*$/, "") + "…" : s);
// his body says it with him (mien.js): it comes when somebody first speaks to him, and without it his hands talk as before
let body = null;
async function bodily(reads) { const m = await import("./mien.js"); await (reads ? m.bring : m.limbs)(new URL("../", import.meta.url).href); return body = body || (greeter.mien = new m.Mien((p) => { greeter.pose = p || "talk"; })); }
async function moved(how, text) {
  const turn = chat.turn, due = () => turn === chat.turn && (how === "answer") !== chat.busy && !tour;
  try { const b = await bodily(true); if (due()) b[how](text); } catch (e) { console.warn("body:", e.message); }
}
function mien(pose, say, more) { Object.assign(chat, more); if (!body || !body.cur || pose === "talk") greeter.pose = pose; greeter.say = say; if (chosen === greeter) card(greeter); }
async function talkTo(words) {
  if (chat.busy || !words) return; stopTour(); const turn = ++chat.turn, call = async (path, o = {}) => { const r = await fetch(ROOT + path, { credentials: "same-origin", cache: "no-store", ...o }), d = await r.json().catch(() => ({})); if (!r.ok || !d.ok) throw Object.assign(new Error(d.detail || r.status), { code: r.status }); return d; };
  const send = (k) => call("api/say", { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ text: words, id: k ? k.id : "", pass: k ? k.pass : "" }) });
  $("talk-go").disabled = true; mien("think", T("רגע, חושב…", "One moment…"), { you: words, now: T("רגע, חושב…", "One moment…"), act: "think", busy: true }); moved("hear", words);
  try {
    let k = kept(), d; try { d = await send(k); } catch (e) { if (!k || e.code !== 403) throw e; kept(null); d = await send(null); }   // a conversation that is no more: a new one
    k = { id: d.id, pass: d.pass }; kept(k); const until = Date.now() + 6 * 60e3; let quiet = 0;
    for (;;) {
      await wait(document.hidden ? 5000 : 1800); let g; try { g = await call("api/said?id=" + encodeURIComponent(k.id), { headers: { "x-sky-pass": k.pass } }); } catch (e) { if (Date.now() > until || ++quiet > 8) throw e; continue; }
      if (!g.running && g.answer) { mien("talk", short(g.answer), { now: g.answer, busy: false }); moved("answer", g.answer); break; }
      if (Date.now() > until || (!g.running && ++quiet > 25)) throw new Error("no answer"); const step = g.now && g.act !== "think" ? g.now : T("רגע, חושב…", "One moment…"); mien(g.act === "think" ? "think" : POSE[g.act], short(step), { now: step, act: g.act });
    }
  } catch (e) { console.warn("talk:", e.message); const s = T("לא הצלחתי לענות עכשיו. אפשר לשאול שוב.", "I could not answer just now. Ask me again."); mien("talk", s, { now: s, busy: false }); }
  $("talk-go").disabled = false; setTimeout(() => { if (turn === chat.turn && !chat.busy && !tour) greeter.say = ""; }, 60e3);
}
$("talk").onsubmit = (e) => { e.preventDefault(); const i = $("talk-in"), words = i.value.trim(); if (!words || chat.busy) return; i.value = ""; i.blur(); talkTo(words); };
// another organisation's house on the street, and our own on the street of all (address.js): brought at the first touch
let bringHouses = null; const houses = () => (bringHouses ||= late("address").then(() => import("./address.js")).then((m) => m.address({ T, N, ROOT, CONSOLE, HERE, state: street.words.state })).catch((e) => { bringHouses = null; throw e; }));
function neighbour(n) { $("card").hidden = true; houses().then((h) => { if (chosen && chosen.n === n) { h.card(n); $("card").hidden = false; } }).catch((e) => { if (chosen && chosen.n === n) card(null); console.warn("house:", e.message); }); }
// a guest's card, and what he shows and says on a tour (telling.js): brought at the first of the two
let bringTold = null; const telling = () => (bringTold ||= late("telling").then(() => import("./telling.js")).then((m) => m.telling({ T, N, ACT, GATE, people, visitors, spot, aisle, board, where, called, from, ago, world: () => world })).catch((e) => { bringTold = null; throw e; }));
function visitor(a) { $("card").hidden = true; telling().then((t) => { if (chosen === a) { t.visitor(a.g); $("card").hidden = false; } }).catch((e) => { if (chosen === a) card(null); console.warn("guest:", e.message); }); }
const { base: CONSOLE, here: HERE } = consoleOf(location), GUEST = guest(location); if (GUEST) Post.shut = (src) => String(src).startsWith(CONSOLE + "/");
addEventListener("message", (e) => { const d = e.data; if (apps && e.source === parent && e.origin === (CONSOLE ? new URL(CONSOLE).origin : location.origin) && d && d.type === "bina:tiles" && Array.isArray(d.tiles)) { apps.tiles = new Set(d.tiles.map(String)); if (signs && Array.isArray(d.open)) signs.heard(d.open); } });      // which of the herd's apps the console he looks from has a screen for; an older console says nothing
// …and inside the console he is talked to in the console's own bubble (bubble.js, DGO-4648). The card here is for a page that stands alone, and for when he did not open there
const limb = (f) => bodily(false).then((b) => { if (bub.open || bub.late) f(b); }).catch((e) => console.warn("body:", e.message));
const bub = new Bubble({
  can: () => { if (chosen === greeter && !$("talk-in").value) card(greeter); }, state: (does) => limb((b) => b.does(does)), body: (role, r) => limb((b) => b.show(role, r)), order: (text) => errand(orderOf(text)),
  closed: (why, words) => { if (body) body.quiet(); if (chosen !== greeter) return; if (why !== "off") return card(null); card(greeter); $("talk-in").value = words; }
}, holder(location, CONSOLE, document.referrer));
// his conversation, in the console that frames this page. The same Azaria is a tile of another name on every console, so the server says whose he is;
// `/go/` is the console's own link, and `alone` is the screen without the console round it
const talk = (id, alone) => { const a = world.agent || "bina", n = encodeURIComponent(a.includes(".") ? a : a + HERE), s = "/?s=" + encodeURIComponent(id); return CONSOLE + (alone ? "/?bare=1#/m/" : "/go/") + n + s; };
const hello = () => T(`שלום. עכשיו עובדים כאן ${N(world.working.length + world.more)}, ו־${N(world.resting)} שיחות נחות באולם. רוצה שאראה לך?`, `Hello. ${N(world.working.length + world.more)} are working now, and ${N(world.resting)} conversations rest in the hall. Shall I show you?`);

// ── he takes you round ───────────────────────────────────────────────────────
function startTour() { if (tour) return stopTour(); rise0(); tower.home(); under(); if (mine && mine.to) { if (mine.sat) mine.rise(); else mine.free(); } if (god.on) bird(); card(null); settle(false); $("places").hidden = true; tour = { i: -1, until: 0, own: 0, lost: 0 }; met = false; $("tour").setAttribute("aria-pressed", "true"); $("where").textContent = T("סיור", "A tour"); Object.assign(greeter, { pose: "talk", face: undefined, say: T("בוא איתי.", "Come with me.") });
  if (Math.hypot(me.x + 3.6, me.z - 8.4) > 7 || me.ground > 1) join([-3.6, 8.4], [greeter.x, 1.2, greeter.z]);      // whoever is far is flown to him; he himself comes out from behind his counter
  if (greeter.z > 4.6 && Math.hypot(greeter.x, greeter.z - 5) < 6) next(); else crew.send(greeter, desk([greeter.x, greeter.z], FRONT[0]), next); }
// a place to stand by somebody: round him, the side the visitor comes from first
function beside(a, by = me) { const to = Math.atan2(by.x - a.x, by.z - a.z); for (let k = 0; k < 12; k++) { const t = to + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * Math.PI / 6, x = a.x + Math.sin(t) * 1.7, z = a.z + Math.cos(t) * 1.7, y = ground.at(x, z, a.y); if (y !== null && Math.abs(y - a.y) < 0.5) { const p = ground.move({ x, z, y, ground: y }, 0, 0); if (Math.hypot(p.x - x, p.z - z) < 0.01) return [x, z, y]; } } return null; }
function join([x, z], look, y = 0) { if (mine) mine.free(); const e = [x, y + 1.62, z], a = aim(e, look), c = cam.position, L = Math.hypot(e[0] - c.x, e[2] - c.z); fly = calm ? null : { t: 0, for: Math.min(2.4, 0.8 + L / 30), from: { x: c.x, y: c.y, z: c.z, yaw: cam.rotation.y, tip: cam.rotation.x }, to: { x: e[0], y: e[1], z: e[2], ...a }, arc: L > 14 ? Math.min(4, L / 10) : 0 }; Object.assign(me, { x, z, y, ground: y, eye: y, ...a }); }
async function next() { const on = tour; if (!on) return; on.i++; const t = await telling().catch((e) => console.warn("tour:", e.message)); if (tour !== on) return; const s = t && t.stops[on.i]; if (!s) return stopTour(); const to = s.to(); greeter.say = tour.i ? "" : greeter.say; greeter.face = undefined; crew.send(greeter, [...way([greeter.x, greeter.z], to), to], () => { greeter.pose = "talk"; greeter.say = s.say(); greeter.face = Math.atan2(me.x - greeter.x, me.z - greeter.z); tour.until = time.value + 6.5; }); }
function stopTour() { if (!tour) return; tour = null; $("tour").setAttribute("aria-pressed", "false"); $("where").textContent = ""; greeter.say = ""; greeter.pose = "talk"; greeter.hold = false; greeter.face = undefined; crew.send(greeter, desk([greeter.x, greeter.z], BAR), () => { greeter.face = 0; }); if (chosen === greeter) meet(true); }      // however it ended, he walks home

// ── every frame ──────────────────────────────────────────────────────────────
const last = { t: 0, slow: 0, n: 0, sum: 0, real: 0 }, bubbles = [...Array(5)].map(() => { const b = document.createElement("div"); b.className = "say"; b.hidden = true; $("words").append(b); return b; });
function walk(dt) {
  // a tour: behind him, at his pace. Whoever looks round or walks off on his own does so, and he waits; the tour ends when it is told to
  const led = tour && greeter, busy = stick.id !== null || ["KeyW", "KeyA", "KeyS", "KeyD", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].some((k) => keys[k]); if (led && busy) tour.own = time.value + 3; const own = !led || time.value < tour.own;
  if (!led && atlas?.goes(dt, busy)) return bob += atlas.v * dt;
  if (mine && mine.goes(dt, Math.hypot(stick.x, stick.y) > 0.25 || ["KeyW", "KeyA", "KeyS", "KeyD", "ArrowUp", "ArrowDown"].some((k) => keys[k]))) { if (led) { tour.own = time.value + 1; greeter.hold = tour.i >= 0 && !!greeter.path && Math.hypot(greeter.x - me.x, greeter.z - me.z) > 5.5; } me.eye = me.eye === undefined ? me.ground : me.eye + (me.ground - me.eye) * Math.min(1, dt * 12); return; }
  if (led) {
    const L = Math.hypot(greeter.x - me.x, greeter.z - me.z), dx = greeter.x - me.x, dz = greeter.z - me.z; const out = tour.i >= 0; greeter.hold = out && !!greeter.path && L > 5.5;      // until he is out from behind his counter one stands and sees him come
    if (!own) {
      if (out && L > 2.7) { const go = Math.min(L - 2.7, dt * 1.7), x = me.x, z = me.z; me.y = me.ground; ground.move(me, dx / L * go, dz / L * go); /* nearer to him, or only along a wall? */ tour.lost = L > 5.5 && L - Math.hypot(greeter.x - me.x, greeter.z - me.z) < go * 0.4 ? tour.lost + dt : 0; if (tour.lost > 1.5) { tour.lost = 0; const by = beside(greeter); if (by) join(by, [greeter.x, 1.5, greeter.z], by[2]); else greeter.hold = false; return; } }      // a wall or a desk between them: he is brought to him
      me.yaw += near(me.yaw, Math.atan2(-dx, -dz)) * Math.min(1, dt * 2.6); me.tip += (-0.02 - me.tip) * Math.min(1, dt * 2); if (!greeter.path && tour.until && time.value > tour.until) { tour.until = 0; next(); }
    }
  }
  if (own) {
    let f = (keys.KeyW || keys.ArrowUp ? 1 : 0) - (keys.KeyS || keys.ArrowDown ? 1 : 0) - stick.y, r = (keys.KeyD ? 1 : 0) - (keys.KeyA ? 1 : 0) + stick.x; me.yaw += ((keys.ArrowLeft ? 1 : 0) - (keys.ArrowRight ? 1 : 0)) * dt * 1.9; const L = Math.hypot(f, r); if (L > 0.05) { rise0(); const v = (keys.ShiftLeft || stick.y < -0.96 ? 5.6 : 3.1) * dt / Math.max(1, L), s = Math.sin(me.yaw), c = Math.cos(me.yaw); me.y = me.ground; ground.move(me, (-f * s + r * c) * v, (-f * c - r * s) * v); bob += v * L; if (location.hash.length > 2) { history.replaceState(null, "", "#/"); if (!led) $("where").textContent = ""; } }
  }
  me.eye = me.eye === undefined ? me.ground : me.eye + (me.ground - me.eye) * Math.min(1, dt * 12);
}
function focus() {
  const near = lens(greeter && greeter.apart ? 0 : cam.position.y), far = 9000 + (god.on ? god.far * 2 : 0); if (Math.abs(near - cam.near) < cam.near * 0.12 && Math.abs(far - cam.far) < 400) return;
  cam.near = near; cam.far = far; scene.fog.near = 700 + (god.on ? god.far : 0); scene.fog.far = 5200 + (god.on ? god.far * 1.6 : 0); cam.updateProjectionMatrix();
}
function look(dt) {
  if (god.on) { cam.position.lerp(aloft(), Math.min(1, dt * 7)); const a = aim([cam.position.x, cam.position.y, cam.position.z], [god.x, 0, god.z]); cam.rotation.set(a.tip, a.yaw, 0); return; }
  if (fly?.at) { fly.t += dt; fly.at(cam, fly.t); if (fly.t >= fly.for) { const then = fly.then; fly = null; then(); } return; }
  if (fly) { fly.t += dt; const k = ease(Math.min(1, fly.t / fly.for)), { from: a, to: b } = fly; cam.position.set(a.x + (b.x - a.x) * k, a.y + (b.y - a.y) * k + Math.sin(k * Math.PI) * (fly.arc || 0), a.z + (b.z - a.z) * k); cam.rotation.set(a.tip + (b.tip - a.tip) * k, a.yaw + near(a.yaw, b.yaw) * k, 0); if (k >= 1) { const then = fly.then; fly = null; if (then) then(); } return; }
  cam.position.set(me.x, me.eye + 1.62 - (me.low || 0) + Math.sin(bob * 4.6) * 0.022, me.z); cam.rotation.set(me.tip, me.yaw, 0); if (mine && !seated0()) mine.view(cam, dt); if (post) post.lay(cam, dt, me);
}
function covers() {                                                                         // where he who is talked to is on the picture: the words of the others are never over him, near or far
  const on = (y) => { V.set(greeter.x, y, greeter.z).project(cam); return V.z > 1 ? null : [(V.x + 1) / 2 * innerWidth, (1 - V.y) / 2 * innerHeight]; }, feet = on(greeter.y), top = on(greeter.top || greeter.y + 1.74); if (!feet || !top) return []; const tall = feet[1] - top[1] + 8; return [{ x: feet[0], y: feet[1], tall, half: tall * 0.24, him: true }];
}
function speak() {                                                                          // the nearest few are heard: their words stand over their heads
  const say = invited().filter((a) => a.head && (a.say || (a.s && a.s.now && !tour) || (a.g && a.home && !tour) || (a.greeter ? !tour && !bub.open : a === chosen))).map((a) => ({ a, d: Math.hypot(a.head[0] - cam.position.x, a.head[1] - cam.position.y, a.head[2] - cam.position.z) })).filter((o) => o.d < (god.on ? 90 : o.a.say ? 30 : 11)).sort((p, q) => (q.a.say ? 1 : 0) - (p.a.say ? 1 : 0) || p.d - q.d).slice(0, 3);
  // two who talk side by side are read one above the other
  const taken = met && !greeter.apart ? covers() : []; bubbles.forEach((b, i) => { const o = say[i]; if (!o) { b.hidden = true; return; } V.set(o.a.head[0], o.a.top + 0.16, o.a.head[2]).project(cam); if (V.z > 1 || Math.abs(V.x) > 1.05 || V.y < (god.on ? -0.5 : -1) || V.y > 1.1) { b.hidden = true; return; } const t = o.a.say || (o.a.greeter ? chat.you ? T("עוד משהו?", "Anything else?") : T("שלום, איך אפשר לעזור?", "Hello, how can I help?") : o.a.g ? called(o.a.g) + (from(o.a.g) ? T(" מ־", " from ") + from(o.a.g) : "") : o.a.s ? o.a.s.now : ""); if (b.textContent !== t) b.textContent = t; b.hidden = !t; if (!t) return; const tall = b.offsetHeight, half = b.offsetWidth / 2 + 8, x = Math.max(half, Math.min(innerWidth - half, (V.x + 1) / 2 * innerWidth)); let y = Math.max(tall + 64, (1 - V.y) / 2 * innerHeight);
    for (const r of taken.sort((p, q) => q.y - p.y)) if (!(r.him && o.a.greeter) && Math.abs(r.x - x) < r.half + half - 8 && y > r.y - r.tall - 6 && y - tall < r.y + 6) y = r.y - r.tall - 8; if (y - tall < 56) { b.hidden = true; return; } taken.push({ x, y, half, tall }); b.style.transform = `translate(${x}px, ${y}px) translate(-50%, -100%)`; b.style.zIndex = String(9 - i); });
}
document.addEventListener("visibilitychange", () => { last.t = last.n = last.sum = last.real = 0; });      // while the page was hidden nothing was drawn, and that is no pace
function frame(ms, xr) {
  if (document.hidden && !xr) return; const now = ms / 1000, gone = last.t ? now - last.t : 0.016, dt = Math.min(0.06, gone); last.t = now; if (below && below.land.on) below.frame(dt); else world3d(dt, xr);
  if (post && (post.hand || apps.on)) last.n = last.sum = last.real = 0; else { last.sum += dt; last.real += gone; } if (last.sum && (++last.n === 45 || last.real > 6)) { const f = last.n / last.sum; window.SKY.fps = Math.round(last.n / Math.max(last.sum, last.real)); last.n = last.sum = last.real = 0; if (f < 29 && scale > 0.6 && !Q.has("q")) { scale -= 0.14; size(); } }   // a slow device draws fewer points, never fewer things
}
const lie = (x, z) => (H.within(x, z) || !C.laid(x, z) ? 0 : 0.05);                      // the paving outside lies on the ground
// whoever walks near what is loose pushes it too
function folk() { return crew.all.filter((a) => a.path && !a.hold && !a.mine && Math.hypot(a.x - me.x, a.z - me.z) < 40).map((a) => ({ x: a.x, y: a.y, z: a.z, vx: Math.sin(a.turn) * a.speed, vz: Math.cos(a.turn) * a.speed })); }
function world3d(dt, xr) {
  time.value += dt; if (built) built.tick(calm ? 0 : dt); if (tanks) tanks.tick(dt, cam, calm); if (leave) leave.tick(dt, me, crew); if (cloud) cloud.material.uniforms.time.value = time.value; const there = inRoom(); if (there) room3d.tick(xr); else { if (!ridden(dt) && !god.on && !fly) walk(dt); look(dt); focus(); } if (!xr) { const d = fly?.at ? myDesk.desk : mine && mine.sat && mine.sat.d; myDesk?.within(atMine(), time.value); post.busy = !!chosen || !$("places").hidden; post.lend(d && d.screen && !there && !god.on ? d : null); if (post.frame && apps.live.frame) (apps.on ? post : apps).leave();      /* one page in the world, his */ cam.updateMatrixWorld(); raise(dt); post.tick(dt, cam, innerWidth, innerHeight, !there && !god.on && H.root.visible, !fly); apps.tick(dt, cam, innerWidth, innerHeight, !there && !god.on && !greeter.apart, !fly); if (signs) signs.tick(); panel(); } if (god.on && below && god.far > WARM) below.warm(risen(HIGH)); clock.tick(); if (mine) { mine.tick(dt, { here: !there && !god.on && !fly && !seated0(), there, apart: !!greeter.apart, meets: chosen === greeter && !tour, lie, folk: greeter.apart || there ? [] : folk() }); offer(); } if (terrace) terrace.tick(time.value, cam.position);      /* first: whom it hands over is drawn by the crew in this very frame */ crew.tick(time.value, dt, there ? HOME : cam.position); pause.tick(crew.all, dt, there ? HOME : cam.position); if (greeter.apart && den.small) den.small.sync(me); if (sound?.on) hear(); if (!calm) H.fans.forEach((f, i) => { f.rotation.y += dt * (0.9 + i * 0.13); }); if (there) { gl.render(scene, cam); return; } if (tlv) tlv.visible = !greeter.apart && (god.on || tower.deep || cam.position.z > 24 || cam.position.y > 14 || !!fly); $("credit").hidden = !(god.on || (cam.position.z > 72 && !fly)); speak(); atlas?.tick(dt, time.value, fly) || post.rests() || apps.rests() || gl.render(scene, cam);
}

// ── the DGO in a real place ──────────────────────────────────────────────────
const inRoom = () => !!room3d && room3d.on, shown = () => !inRoom() || room3d.placed;
const HOME = { x: 0, y: 0, z: 0 }, framed = window.top !== window.self, elsewhere = () => framed && !!navigator.xr && /Android/.test(navigator.userAgent);   // the console's frame is not given the camera's place: there the page opens by itself first
// a telephone that puts the DGO in a room has that file (ar.js) once it is known to be able; every other one is not kept waiting for it
let Room, SIZES; const xr = async () => { try { if (!navigator.xr || !await navigator.xr.isSessionSupported("immersive-ar")) return false; ({ Room, SIZES } = await import("./ar.js")); return true; } catch { return false; } };
const model = (on) => { for (const o of [H.root, crew.root, things, seated]) if (o) o.visible = on; }, size3d = () => { const K = SIZES[room3d.size], most = room3d === survey ? SIZES.length - 2 : SIZES.length - 1; roof(K === 1); tell(K === 1 ? T("גודל אמיתי: אפשר ללכת בפנים", "Life size: walk inside") : T(`מוקטן פי ${K}`, `${K} times smaller`)); $("ar-less").disabled = room3d.size === 0; $("ar-more").disabled = room3d.size >= most; };
const tell = (t) => { if ($("ar-size").textContent !== t) $("ar-size").textContent = t; }, act = (id, words) => { $(id).hidden = !words; if (words) $(id).textContent = words; }, sized = (on) => { $("ar-less").hidden = $("ar-more").hidden = !on; };
let survey = null, plain = null;
const stage = (then) => ({ gl, scene, cam,                   // what stands in the world steps aside for the camera's picture, and comes back after it
  onStart() { document.body.classList.add("in-room"); tower.home(); under(); for (const o of [dome, cloud, tlv, C.root, tower.root]) if (o) o.visible = false; model(false); $("ar").hidden = false; act("ar-next", ""); act("ar-undo", ""); sized(true); $("ar-less").disabled = $("ar-more").disabled = true; tell(T("מכוונים את הטלפון לשולחן או לרצפה, ונוגעים", "Point the phone at a table or the floor, and touch")); },
  onPlaced() { model(true); act("ar-next", ""); sized(true); size3d(); }, onEnd() { document.body.classList.remove("in-room"); for (const o of [dome, cloud, tlv, C.root, tower.root]) if (o) o.visible = true; model(true); roof(true); $("ar").hidden = true; size(); then(); } });
async function camera(r, before) {
  rise0(); post.leave(); apps.leave(); stopTour(); card(null); $("places").hidden = true; if (god.on) bird(); if (below && below.land.on) below.on(false); const inside = greeter.apart; settle(false); room3d = r;
  try { await r.enter($("ar")); if (before) before(); } catch (e) { r.leave(); r.on = false; scene.add(cam); $("ar").hidden = true; $("trouble").textContent = T("הטלפון הזה לא פתח את המצלמה למציאות רבודה: ", "This phone did not open its camera for augmented reality: ") + e.message; $("trouble").hidden = false; if (inside) go("home", false); }
}
async function intoRoom() {
  if (elsewhere()) { window.open(ROOT + "#/room", "_top"); return; } const room = has() && (nest || (nest = await import("./nest.js"))) && await nest.kept(); if (!room || !room.spot) return camera(plain = plain || new Room(stage(() => go("reception", false))));
  const corners = T("כדי שהלשכה תחזור למקומה: נוגעים ברצפה", "To bring your DGO back to its place: touch the floor"), o = stage(() => go("reception", false)), back = new nest.Return({ ...o, room, onPlaced() { o.onPlaced(); if (back.anew) return; act("ar-next", T("זה לא המקום", "Not its place")); $("ar-next").onclick = begin; }, onTwo: (n) => tell(n === 1 ? T("עכשיו בפינה של הקיר שליד הלשכה, בכל גובה", "Now a corner of the wall by your DGO, at any height") : n ? T("ובפינה השנייה של אותו קיר", "And the other corner of the same wall") : T("זה לא הקיר שליד הלשכה. מתחילים שוב: נוגעים ברצפה.", "This is not the wall by your DGO. Once more: touch the floor.")) });
  const begin = () => { back.redo(); model(false); sized(false); tell(corners); act("ar-next", T("להניח במקום אחר", "Put it elsewhere")); $("ar-next").onclick = () => { back.anew = true; act("ar-next", ""); sized(true); tell(T("מכוונים את הטלפון לשולחן או לרצפה, ונוגעים", "Point the phone at a table or the floor, and touch")); }; };
  await camera(back, begin);
}

// ── his own room (nest.js): scanned by the phone, kept in this browser alone, and walked in like any other place ──
let nest = null, den = null; const SCANNED = "sky.room", has = () => { try { return localStorage.getItem(SCANNED) === "1"; } catch { return false; } }, mark = (yes) => { try { if (yes) localStorage.setItem(SCANNED, "1"); else localStorage.removeItem(SCANNED); } catch { /* a private window: until it is closed */ } homes(); };
let scans = false; function homes() { $("to-home").hidden = !(has() || scans); $("to-home").textContent = has() ? NAMES.home : T("לסרוק את החדר שלי", "Scan my room"); $("again").hidden = !(has() && scans); $("forget").hidden = !has(); }
async function intoScan() {
  if (elsewhere()) { window.open(ROOT + "#/scan", "_top"); return; } nest = nest || await import("./nest.js"); let room = null, save = false;
  const onStep = (s) => { const [words, next] = nest.steps(T, N)[s.step](s); if (!(s.step === "shelf" && s.placed)) tell(words); act("ar-next", next || ""); act("ar-undo", s.step === "corners" && s.corners.length ? T("למחוק פינה", "Remove a corner") : ""); sized(s.step === "shelf" && s.placed); };
  const o = stage(async () => { if (!save || !room) return go("reception", false); try { await nest.keep(room); mark(true); } catch (e) { $("trouble").textContent = T("החדר לא נשמר בדפדפן הזה: ", "This browser did not keep the room: ") + e.message; $("trouble").hidden = false; } intoNest(room); });
  survey = new nest.Survey({ ...o, onStep, onPlaced() { o.onPlaced(); onStep(survey); size3d(); } }); $("ar-undo").onclick = () => survey.undo(); $("ar-next").onclick = () => { if (survey.step !== "shelf") return survey.next(); room = survey.result(); save = true; survey.leave(); }; await camera(survey);
}
async function intoNest(given) {
  rise0(); post.leave(); apps.leave(); stopTour(); $("places").hidden = true; nest = nest || await import("./nest.js"); const room = given || (den && den.room) || await nest.kept(); if (!room) { mark(false); return go("reception"); }
  if (!den || den.room !== room) {
    strip(); const root = nest.build(room), s = nest.stand(room), [x, y, z] = nest.O; roof(false); const small = nest.small(room, H.root, crew, new THREE.MeshStandardMaterial({ color: col("floor"), roughness: 0.6 }), sign([T("הלשכה שלי", "My DGO")], { w: 0.42, h: 0.11, px: 700, dir: HE ? "rtl" : "ltr" })); roof(true); if (small) root.add(small.root, small.label); root.position.set(x, y, z); scene.add(root); const t = room.spot || [s.him.x, 1.4, s.him.z];
    den = { room, root, small, free: nest.floor(ground, room), him: { x: x + s.him.x, y, z: z + s.him.z } }; PLACES.home = { at: [x + s.you.x, y, z + s.you.z], look: [x + (s.him.x + t[0]) / 2, y + 1.15, z + (s.him.z + t[2]) / 2] };
  }
  if (below && below.land.on) below.on(false); go("home", false);
}
function strip() { if (!den) return; den.free(); if (den.small) den.small.free(); scene.remove(den.root); den.root.traverse((o) => { if (["floor", "ceiling", "wall", "things"].includes(o.name) && o.parent === den.root) { o.geometry.dispose(); if (o.material.map) o.material.map.dispose(); o.material.dispose(); } }); den = null; delete PLACES.home; }
function settle(home) {                                      // Azaria goes with him to his room and back to the reception, and only one of the two places is drawn
  if (!greeter || !!greeter.apart === home) return; met = false; greeter.apart = home; Object.assign(greeter, home ? den.him : { x: BAR[0], y: 0, z: BAR[1] }, { path: null, then: null, hold: false, lift: 0, now: null, pose: "talk", say: "", face: home ? Math.atan2(me.x - den.him.x, me.z - den.him.z) : 0 }); tower.home(); under(); for (const o of [H.root, C.root, dome, cloud, things, seated, tower.root]) if (o) o.visible = !home; if (den) den.root.visible = home;
}

// ── the country below: brought when it is entered ────────────────────────────
let entering = false, bringing = null;
const country = () => (bringing = bringing || late("country", "land", "dwelling").then(() => import("./country.js")).then((m) => m.country({ gl, root: ROOT, level, T, N, HE, calm, late, leave: outOfLand, home: { has, can: () => scans, enter: () => intoNest(), scan: intoScan } })).then((b) => { if (!b) throw new Error(T("המפה עוד לא כאן", "the map is not here yet")); return b; }).catch((e) => { bringing = null; missed = time.value; throw e; }));
async function intoLand(from) {                                                             // `from`: he rose to it out of the sky, and the map goes on from the height he is at
  if (entering) return; entering = true; rise0(); stopTour(); card(null); $("places").hidden = true; const wait = $("where").textContent; $("where").textContent = T("מביא את הארץ…", "Bringing the country…");
  try { below = await country(); window.SKY.below = below; below.size(innerWidth, innerHeight); if (from) { await below.stands(6000); if (!god.on || god.far < HIGH * 0.9) { if (god.on) $("where").textContent = T("מבט על", "From above"); entering = false; return; } } for (const id of pads.keys()) { try { view.releasePointerCapture(id); } catch { /* lifted already */ } } pads.clear(); below.on(true, from && risen(cam.position.distanceTo(V.set(god.x, 0, god.z)))); if (location.hash !== "#/land") history.replaceState(null, "", "#/land"); }
  catch (e) { if (old) return fresh("#/land"); console.warn("country:", e.message); $("trouble").textContent = T("הארץ לא נפתחה: ", "The country did not open: ") + e.message; $("trouble").hidden = false; }
  $("where").textContent = wait; entering = false;
}
function outOfLand(to) {
  const turn = below ? below.land.yaw : god.turn, was = below && below.back(); if (below) below.on(false); gl.shadowMap.needsUpdate = true; if (to !== "above") return go(to || "street", !to);
  if (!god.on) bird(); Object.assign(god, was ? { ...was, far: Math.max(HIGH * 0.2, Math.min(HIGH * 0.9, was.far)) } : { x: 0, z: 6, turn, far: HIGH * 0.8 }); cam.position.copy(aloft()); if (location.hash !== "#/above") history.replaceState(null, "", "#/above"); $("where").textContent = T("מבט על", "From above");      // he comes down the way he rose
}

// ── the start ────────────────────────────────────────────────────────────────
$("room").onclick = intoRoom; $("ar-x").onclick = () => room3d.leave(); $("ar-less").onclick = () => { room3d.resize(-1); size3d(); }; $("ar-more").onclick = () => { room3d.resize(1); size3d(); }; xr().then((yes) => { scans = yes || elsewhere(); $("room").hidden = !scans; homes(); });
let sound = null, tuning = false; const CAFE = [PLACES.terrace.look[0], PLACES.terrace.look[2]];
function hear() {
  const far = god.on || !!fly || inRoom(), x = far ? cam.position.x : me.x, z = far ? cam.position.z : me.z, inside = !far && H.within(x, z), out = Math.hypot((x - 2) / 137, (z - 12) / 70), typists = [];
  if (!far && !deep) for (const a of people.values()) if (a.home && a.pose === "type") typists.push([a.x, a.z]);
  sound.tick({ x, z }, me.yaw, { walks: !far, under: inside ? "floor" : C.laid(x, z) ? "stone" : "grass", inside, typists, guests: terrace ? terrace.readers.size : 0, cafe: CAFE, edge: far ? 1 : Math.max(0, Math.min(1, (out - 0.45) / 0.5)) });
}
$("sound").onclick = async () => {
  if (tuning) return; if (!sound) { tuning = true; const a = new (window.AudioContext || window.webkitAudioContext)(); a.resume(); try { await late("sound"); sound = new (await import("./sound.js")).Sound(a); } catch (e) { a.close(); console.warn("sound:", e.message); return; } finally { tuning = false; } }
  sound.on ? sound.stop() : sound.start(); $("sound").setAttribute("aria-pressed", String(sound.on)); };
addEventListener("visibilitychange", () => sound?.hush(document.hidden));
// a page opens before him, in the air; with a key held it is a link as any other
// a screen in the air before him: a conversation, a task; the world stays round it
function air(src, name) { if (!post || god.on || fly || inRoom() || greeter.apart || gl.xr.isPresenting) return false; if (seated0()) rise0(); apps.leave(); stopTour(); card(null); post.show(src, name || T("שיחה", "A conversation"), cam, me); return true; }
$("card-open").onclick = (e) => { const id = e.currentTarget.dataset.id; if (e.metaKey || e.ctrlKey || e.shiftKey || !id) return; if (air(talk(id, true), $("card-name").textContent)) e.preventDefault(); };
$("rise").onclick = () => { const b = 1.2; if (post.leant) return post.lean(false); rise0(); me.y = me.ground; ground.move(me, Math.sin(me.yaw) * b, Math.cos(me.yaw) * b); };
window.SKY = { fps: 0, built: () => built, build, mine: () => mine, hall: () => H, post: () => post, apps: () => apps, tower: () => tower, signs: () => signs, lies: () => lies, pause: () => pause, ride, sound: () => sound, talkTo, chat, greet: () => card(greeter), he: () => greeter, bub, intoRoom, intoScan, intoNest, den: () => den, room: () => room3d, gl, scene, THREE, go, bird, startTour, people, terrace: () => terrace, me, god, cam, info: () => gl.info.render, ready: false };
$("self").onclick = () => { if (!mine) return; if (god.on) bird(); mine.toggle(); pressed(); }; $("sit").onclick = () => { if (offered === "cab") join([PLACES.lift.at[0], PLACES.lift.at[2]], [56, tower.y + 1.3, -22.4], tower.y); else if (mine) mine.tap(); offer(); }; $("god").onclick = bird; $("make").onclick = build; $("lift-in").oninput = () => panel(true); $("tour").onclick = () => startTour(); $("card-tour").onclick = () => startTour(); $("card-x").onclick = () => card(null); $("to").onclick = () => { $("places").hidden = !$("places").hidden; };
for (const k in NAMES) { const b = document.createElement("button"); b.type = "button"; b.className = "btn"; b.textContent = NAMES[k]; b.onclick = () => (k === "desk" ? enter(false) : go(k)); if (k === "next") { b.id = "to-next"; b.hidden = true; } if (k === "home") { b.id = "to-home"; b.hidden = true; b.onclick = () => (has() ? intoNest() : intoScan()); } $("places").append(b); }
for (const [id, words, does] of [["again", T("לסרוק את החדר שוב", "Scan my room again"), intoScan], ["forget", T("למחוק את החדר מהמכשיר", "Remove my room from this device"), async () => { strip(); go("reception"); mark(false); await nest?.keep(null).catch(() => {}); if (!nest) (await import("./nest.js")).keep(null); }]]) { const b = document.createElement("button"); b.type = "button"; b.id = id; b.className = "btn"; b.hidden = true; b.textContent = words; b.onclick = does; $("places").append(b); }
{ const b = document.createElement("button"); b.type = "button"; b.id = "to-land"; b.className = "btn primary"; b.hidden = true; b.textContent = T("כל הארץ: חיפוש כתובת", "The whole country: find an address"); b.onclick = () => intoLand(); $("places").prepend(b); }
if (!GUEST) { const b = document.createElement("button"); b.type = "button"; b.className = "btn"; b.textContent = T("הבית שלנו ברחוב", "Our house on the street"); b.onclick = () => { $("places").hidden = true; houses().then((h) => h.open()).catch((e) => console.warn("house:", e.message)); }; $("places").append(b); }
addEventListener("hashchange", (e) => { const p = location.hash.slice(2); if (p === "desk" && e.oldURL.endsWith("#/desk/in")) return;      // he came out of the page, that is all: he may have risen meanwhile
  if (p === "above") { if (!god.on) bird(); } else if (p === "land") { if (!below || !below.land.on) intoLand(); } else if (p === "home") { if (has()) intoNest(); } else if (p === "start") enter(true); else if (/^desk\b/.test(p)) { if (!atMine()) enter(false); else if (p !== "desk" && !post.leant) post.lean(true); } else if (PLACES[p]) { if (below && below.land.on) below.on(false); go(p); } });
(async () => {
  try {
    size(); await make(); await step(T("קורא לכולם", "Calling everybody in"), 0.96); await ask(); performance.mark("asked"); await step(T("פותח את הדלת", "Opening the door"), 0.99); await Promise.race([gl.compileAsync(scene, cam), new Promise((r) => setTimeout(r, 20000))]); performance.mark("compiled"); sun.shadow.needsUpdate = true;
    const p = location.hash.slice(2); if (p === "above") { cam.position.set(60, 90, 120); bird(); } else if (p === "land") { go("street", false); if (world.country) intoLand(); } else if (p === "home" && has()) await intoNest(); else if (p === "start" || /^desk\b/.test(p)) await enter(p === "start"); else if (PLACES[p]) go(p, false); else { go("street", false); history.replaceState(null, "", "#/"); if (!calm) { const s = PLACES.street, e = [s.at[0], 1.62, s.at[2]], a = aim(e, s.look); fly = { t: 0, for: 6.5, from: { x: 170, y: 120, z: 330, ...aim([170, 120, 330], [0, 0, 20]) }, to: { x: e[0], y: e[1], z: e[2], ...a }, arc: 0 }; } }
    gl.setAnimationLoop(frame); setTimeout(() => { $("load").classList.add("gone"); setTimeout(() => { $("load").hidden = true; }, 700); }, 60); $("hint").hidden = false; setTimeout(() => { $("hint").hidden = true; }, 9000); setInterval(() => { if (!document.hidden) ask(); }, 5000); setInterval(stroll, 14000); setTimeout(stroll, 7000); homes(); builds(); maps(); vessels(); stood().catch((e) => console.warn("desk:", e.message)); if (p === "scan" || p === "room") { go("reception", false); $("places").hidden = p === "room"; } window.SKY.ready = true;
  } catch (e) { if (e.updated || e.out) return LOAD.broke(e); console.error(e); LOAD.fail(T("העולם לא נפתח במכשיר הזה: ", "The world did not open on this device: ") + e.message); }
})();
