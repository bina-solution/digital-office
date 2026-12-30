/* country.js — the screen of the country (DGO-4577): the fingers, the search, the card. The land itself is land.js, the choosing
   of a home dwelling.js. An address is asked of this DGO alone, in the body of a POST, and is written nowhere. */
import { Land, xz, lonlat } from "./land.js";
import { There } from "./there.js";
import { floorsOf } from "./dwelling.js";

export async function country({ gl, root, level, T, N, HE, calm, late, leave, home: own }) {
  const $ = (id) => document.getElementById(id), israel = new Land({ gl, root, level, T, N, calm }), view = $("land-view"); let land = israel, home = land.home; if (!await land.open())      // land: the one he looks at now, the country or any other place (there.js)
    return null; home.shine();
  let named = "", step = "", asked = 0, lands = null; try { lands = new Intl.DisplayNames([HE ? "he" : "en"], { type: "region" }); } catch { /* a town is told by its name alone */ }
  $("land-credit").textContent = land.about.from.join(" · ");
  const post = async (body) => { const r = await fetch(root + "api/find", { method: "POST", credentials: "same-origin", headers: { "content-type": "application/json" }, body: JSON.stringify(body) }), d = await r.json(); if (!r.ok || !d.ok) throw new Error(d.detail || r.status); return d.found; };
  const title = (f) => f.kind === "world" ? [HE ? f.name : f.en, f.what === "town" && lands ? lands.of(f.cc) : ""].filter(Boolean).join(", ") : [[HE ? f.name : f.en, f.number].filter(Boolean).join(" "), HE ? f.town : f.town_en].filter(Boolean).join(", "), say = (t) => { $("land-say").textContent = t; $("land-say").hidden = !t; };

  // ── the card: a building, its floor, its room, and then: here I live ──
  function card(to) {
    step = to; const b = home.b, box = $("land-card"); box.hidden = !to; if (!to) return; const floors = b ? home.floors : 0, tall = b ? T(`${N(floors)} קומות, ${N(Math.round(b.h))} מ׳`, `${N(floors)} floors, ${N(Math.round(b.h))} m`) + (b.guess ? T(". הגובה הוא הערכה", ". The height is an estimate") : "") : "", nth = (f) => (f ? T(`קומה ${N(f)}`, `Floor ${N(f)}`) : T("קומת קרקע", "Ground floor"));
    $("land-name").textContent = named || T("בניין", "A building"); $("land-floor").hidden = to !== "floor"; $("land-drop").hidden = to !== "mine"; const inner = $("land-room"); inner.hidden = to !== "mine" || !(own.has() || own.can()); inner.textContent = own.has() ? T("להיכנס לחדר שלי", "Enter my room") : T("לסרוק את החדר", "Scan the room"); const go = $("land-go"); go.hidden = !!land.abroad; go.disabled = false;
    if (to === "building") { $("land-about").textContent = tall; go.textContent = T("כאן הלשכה שלי", "My DGO lives here"); }
    if (to === "floor") { $("floor-now").textContent = nth(home.floor); $("floor-up").disabled = home.floor >= floors - 1; $("floor-down").disabled = home.floor < 1; $("land-about").textContent = home.room < 0 ? T("נגיעה בחדר בוחרת אותו. החלוקה לחדרים היא סכמה, עד שהבית ייסרק.", "Touch a room to choose it. The rooms are a scheme until the home is scanned.") : T("עזריה כבר יושב שם.", "Azaria already sits there."); go.textContent = T("זה החדר", "This is the room"); go.disabled = home.room < 0; }
    if (to === "mine") { const k = home.kept; $("land-name").textContent = T("הלשכה שלי", "My DGO"); $("land-about").textContent = [k.name, nth(Math.min(k.floor, floorsOf(k.h) - 1))].filter(Boolean).join(" · ") + T(". נשמר במכשיר הזה בלבד.", ". Kept on this device alone."); go.textContent = T("להיכנס ללשכה", "Enter the DGO"); }
    $("land-mine").hidden = !israel.home.kept;
  }
  async function open(b, name) { home.choose(b); named = name || ""; card("building"); land.goTo(home.view()); if (name || land.abroad) return; const turn = ++asked, [lon, lat] = lonlat(home.cx, home.cz); try { const [f] = await post({ at: [lon, lat] }); if (f && turn === asked && home.b === b && step) { named = title(f); card(step); } } catch { /* the building stands with no address */ } }
  // he is there; his building comes a moment later, and that is said when it is not at once
  async function there(x, z, turn) { const slow = setTimeout(() => { if (turn === asked) say(T("מביא את הבניינים…", "Bringing the buildings…")); }, 900); await land.reach(x, z, () => turn === asked); clearTimeout(slow); if (turn !== asked) return false; say(""); return true; }
  function shut() { asked++; home.leave(); card(""); }
  async function mine() { shut(); hits([]); const k = home.kept, turn = ++asked; named = k.name; await land.goTo({ x: k.x, z: k.z, dist: 160, lean: 0.2 }); if (turn !== asked || !await there(k.x, k.z, turn) || home.b || !home.kept) return; named = k.name; home.back(); land.goTo(home.view()); card("mine"); }

  // ── the search ──
  function hits(list) { const box = $("land-hits"); box.hidden = !list.length; box.replaceChildren(...list.map((f) => { const li = document.createElement("li"), e = document.createElement("button"); e.type = "button"; e.textContent = title(f); e.onclick = () => to(f); li.append(e); return li; })); }
  async function to(f) {
    hits([]); say(""); shut(); $("land-q").blur(); if (f.kind === "world") return void far(f); const way = ++trip; if (!await overland(f.lon, f.lat) || way !== trip) return; const [x, z] = xz(f.lon, f.lat), turn = ++asked; if (f.kind === "place") return void land.goTo({ x, z, yaw: 0, dist: { 5: 9000, 4: 5200, 3: 2300 }[f.size] || 2600 });
    await land.goTo({ x, z, yaw: 0, dist: f.number ? 300 : 760 }); if (turn !== asked || (f.number && !await there(x, z, turn))) return; const b = f.number ? land.near(x, z) : null; if (b && f.exact) return void open(b, title(f));
    say(f.number && f.exact ? T(`זה ${title(f)}. נגיעה בבניין בוחרת אותו.`, `This is ${title(f)}. Touch a building to choose it.`) : f.number ? T(`המספר המדויק לא מופיע במפה. זה ${title(f)}, הקרוב ביותר.`, `That number is not on the map. This is ${title(f)}, the nearest.`) : T("זה הרחוב. נגיעה בבניין בוחרת אותו.", "This is the street. Touch a building to choose it.")); if (b) { const p = $("land-say").textContent; await open(b, title(f)); say(p); }
  }
  $("land-find").onsubmit = async (e) => { e.preventDefault(); const text = $("land-q").value.trim(); if (!text) return; say(T("מחפש…", "Looking…")); try { const list = await post({ text }); const part = list.length && list[0].part; say(part ? T("לא נמצא בדיוק. אלה הקרובים:", "Not found as it is written. The nearest:") : list.length ? "" : T("לא נמצא. אפשר לכתוב רחוב, מספר ועיר.", "Not found. Write a street, a number and a town.")); if (list.length && !part && (list.length === 1 || (list[0].size >= 3 && (list[0].exact || !list.slice(1).some((f) => f.size >= 3))) || (list[0].exact && list[0].number && !(list[1] && list[1].exact && list[1].name === list[0].name)))) to(list[0]); else { shut(); hits(list); } } catch { say(T("החיפוש לא ענה. אפשר לנסות שוב.", "The search did not answer. Try again.")); } };
  $("land-q").oninput = () => { if (!$("land-q").value) { hits([]); say(""); } };

  $("land-x").onclick = shut; $("floor-up").onclick = () => { home.toFloor(home.floor + 1); card("floor"); }; $("floor-down").onclick = () => { home.toFloor(home.floor - 1); card("floor"); };
  $("land-go").onclick = () => { if (step === "building") { home.toFloor(Math.min(1, home.floors - 1)); land.goTo(home.view(), 1.4); card("floor"); say(""); } else if (step === "floor") { home.keep(named); card("mine"); } else if (step === "mine") { shut(); leave("reception"); } };
  $("land-room").onclick = () => { const enter = own.has(); shut(); if (enter) own.enter(); else own.scan(); };
  $("land-drop").onclick = () => { home.save(null); shut(); card(""); $("land-mine").hidden = true; }; $("land-mine").onclick = mine; $("land-all").onclick = () => { shut(); hits([]); say(""); land.whole(); }; $("land-home").onclick = () => leave("");

  // ── the fingers: one moves the land, two turn, tip and bring it nearer; a mouse does the same with its wheel and its right button ──
  const touch = new Map(); let moved = 0, since = 0, last = null, both = false;
  const two = () => { const [a, b] = [...touch.values()]; return { d: Math.hypot(a.x - b.x, a.y - b.y), a: Math.atan2(b.y - a.y, b.x - a.x), y: (a.y + b.y) / 2 }; };
  view.onpointerdown = (e) => { view.setPointerCapture(e.pointerId); land.held(); touch.set(e.pointerId, { kind: e.pointerType, x: e.clientX, y: e.clientY, turn: e.button === 2 || e.shiftKey }); if (touch.size === 1) { moved = 0; both = false; since = performance.now(); } else both = true; last = touch.size === 2 ? two() : null; };
  view.onpointermove = (e) => { const p = touch.get(e.pointerId); if (!p) return; const x = e.clientX, y = e.clientY; moved += Math.hypot(x - p.x, y - p.y); if (touch.size === 1) { if (p.turn) land.turn((p.x - x) * 0.006, (y - p.y) * 0.005); else if (moved > 6) land.pan(p.x, p.y, x, y); } p.x = x; p.y = y; if (touch.size === 2 && last) { const n = two(); if (n.d > last.d) home0(); if (!land.on) { touch.clear(); return; } land.zoom(last.d / Math.max(20, n.d)); land.turn(Math.atan2(Math.sin(n.a - last.a), Math.cos(n.a - last.a)), (n.y - last.y) * 0.004); last = n; } };
  view.onpointerup = view.onpointercancel = (e) => { const one = touch.size === 1 && !both && moved < 9 && performance.now() - since < 450 && e.type === "pointerup"; touch.delete(e.pointerId); last = null; if (one) tap(e.clientX, e.clientY); };
  let rose = null; const home0 = () => { const o = rose ? rose.at : { x: 0, z: 0 }; if (!land.abroad && !step && Math.hypot(land.at.x - o.x, land.at.z - o.z) < 40 && land.dist < (rose ? rose.dist * 0.8 : 1900)) leave("above"); };      // right under Sky City, where he rose from it: nearer is back up in it
  view.onwheel = (e) => { e.preventDefault(); land.held(); if (e.deltaY < 0) home0(); if (land.on) land.zoom(Math.exp(Math.max(-0.4, Math.min(0.4, e.deltaY * 0.0016)))); }; view.oncontextmenu = (e) => e.preventDefault();
  view.onkeydown = (e) => { const k = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key]; if (k) { const s = land.dist * 0.08, c = Math.cos(land.yaw), n = Math.sin(land.yaw); land.held(); land.at.x += (k[0] * c + k[1] * n) * s; land.at.z += (-k[0] * n + k[1] * c) * s; land.keep(); } else if (e.key === "+" || e.key === "=") land.zoom(0.8); else if (e.key === "-") land.zoom(1.25); else return; e.preventDefault(); };
  function tap(x, y) {
    hits([]); if (step === "floor") { land.hit(x, y); if (home.touch(land.ray)) card("floor"); return; } if (land.dist > 6500) { const p = land.over(x, y); if (p) land.goTo({ x: p[0], z: p[1], dist: Math.max(1400, land.dist * 0.3) }); return; }
    const b = land.hit(x, y); if (home.b && land.ray.intersectObjects(home.body.children, false).length) return; if (b) { say(""); open(b, ""); } else if (home.b) shut();
  }

  // ── beyond the land: the whole Earth (earth.js), brought when the land is left upwards, and left when somebody comes down over the land ──
  const OUT = 820000, IN = 12000, BACK = 17000, near = land.zoom.bind(land), out = () => (land.abroad ? BACK : OUT), credit = $("land-credit").textContent; let globe = null, bringing = null, frames = 0, sank = null, trip = 0, idle = 0, short = false; const inside = (lon, lat) => { const [a, b, c, d] = land.about.box; return lon >= a && lon <= c && lat >= b && lat <= d; }; const from = () => { const [lon, lat] = land.map.lonlat(land.at.x, land.at.z), tip = land.tip(); return { lon, lat, dist: land.dist + (land.abroad ? land.high(land.at.x, land.at.z) / Math.max(0.3, Math.sin(tip)) : 0), yaw: land.yaw, tip }; };
  const bring = () => (bringing = bringing || late("earth").then(() => import("./earth.js")).then((m) => m.earth({ gl, root, at: new URL("../", import.meta.url).href, view, T, HE, level, calm, down, home: inside })).then((g) => { g.size(land.w, land.h); return (globe = g); }).catch((e) => { bringing = null; throw e; }));
  const above = () => !!globe && globe.on, soon = () => bring().catch((e) => console.warn("earth:", e.message));
  const rising = (by) => { if (by > 1 && land.dist > out() * (land.abroad ? 0.5 : 0.35)) { soon(); if (land.dist > out()) up(); } }; land.zoom = (by) => { near(by); rising(by); };
  function swap(to) { if (land === to) return; for (const e of land.names) e.hidden = true; land.on = false; land = to; home = to.home; to.on = true; }
  const rest = () => { clearTimeout(idle); idle = setTimeout(() => { if (!globe || globe.on) return; if (land.abroad) return void rest(); if (land.on && land.dist > out() * (land.abroad ? 0.5 : 0.35)) return void rest(); globe.free(); globe = bringing = null; }, 45000); };      // left alone: its memory goes back to the phone
  // trip: every going to somewhere has a number, and an older one that still waits for its tiles does not take the screen from it
  async function up(sure, mine = trip) {                                   // the Earth takes the picture exactly where the land leaves it, with the fingers that are on the glass
    clearTimeout(idle); if (above()) return true; if (!globe) { say(T("מביא את כדור הארץ…", "Bringing the Earth…")); try { await bring(); say(""); } catch { say(T("כדור הארץ לא הגיע. אפשר לנסות שוב.", "The Earth did not come. Try again.")); return false; } }
    for (let i = 0; i < 80 && land.on && mine === trip && !globe.warm(from()); i++) { if (i === 8) say(T("מביא את כדור הארץ…", "Bringing the Earth…")); await new Promise((r) => setTimeout(r, 120)); } say("");
    if (above()) return true; if (!land.on || mine !== trip || (!sure && land.dist < out() * 0.97)) { rest(); return false; } shut(); hits([]); land.held(); land.frame(0); globe.ghost(); for (const e of land.names) e.hidden = true;
    $("land").classList.add("earth"); globe.enter(from(), [...touch]); swap(israel); last = null; $("land-credit").textContent = "Copernicus Sentinel-2 · NASA · © Mapterhorn · Natural Earth · GeoNames"; return true;
  }
  function down(w) {
    if (!inside(w.lon, w.lat)) return; globe.ghost(); globe.leave(); rest(); $("land").classList.remove("earth"); [land.at.x, land.at.z] = xz(w.lon, w.lat); Object.assign(land, { dist: Math.min(w.dist, OUT * 0.9), yaw: w.yaw, lean: 0 }); land.keep(); last = touch.size === 2 ? two() : null; $("land-credit").textContent = credit; if (sank) { const f = sank; sank = null; f(); }
  }
  // ── the streets of any other place: while he comes down over it they are brought, and once they stand they take the picture from the globe ──
  let away = null, looks = 0;
  function coming() {
    const w = globe.where(); if (!w.hit || w.dist > IN * 2.2 || Math.abs(w.lat) > 78 || inside(w.lon, w.lat)) return; if (away && Math.hypot(...away.map.xz(w.lon, w.lat)) > 24000) { away.free(); away = null; }
    if (!away) { const t = away = new There({ gl, root, level, T, N, calm }, w.lon, w.lat), zoom = t.zoom.bind(t); t.zoom = (by) => { zoom(by); rising(by); }; t.size(land.w, land.h); }
    const t = away; [t.at.x, t.at.z] = t.map.xz(w.lon, w.lat); const up = t.under = t.high(t.at.x, t.at.z); t.edge = false; Object.assign(t, { dist: Math.max(250, w.dist - up / Math.max(0.3, Math.sin(w.tip))), yaw: w.yaw, lean: 0 }); t.lean = Math.max(-1.2, Math.min(1, w.tip - t.tip())); t.frameNo++; t.aim(); t.pick(); t.serve();
    if (w.dist > IN || globe.flying || !t.stands()) return; globe.ghost();      /* on his way somewhere he is not stopped by what he flies over */  globe.leave(); rest(); $("land").classList.remove("earth"); swap(t); t.stir = t.frameNo; last = touch.size === 2 ? two() : null; $("land-credit").textContent = "© OpenStreetMap · OpenMapTiles · OpenFreeMap · Copernicus Sentinel-2 · © Mapterhorn";
  }
  const overland = async (lon, lat) => { if (!above()) { if (!land.abroad) return true; if (!await up(true)) return false; } await globe.goTo({ lon, lat, dist: 500000 }); if (above()) down(globe.where()); return !above(); };      // false: a finger stopped him on the way
  async function far(f) {
    const turn = ++trip; if (!above()) { soon(); if (!land.abroad && land.dist < 500000) await land.goTo({ x: land.at.x, z: land.at.z, dist: 700000 }); if (turn !== trip || !await up(true, turn)) return; } await globe.goTo({ lon: f.lon, lat: f.lat, dist: f.far });
    if (turn === trip && land.on && !above()) { const [x, z] = land.map.xz(f.lon, f.lat); land.goTo({ x, z, yaw: 0, dist: f.far }); }
  }
  const whole = $("land-all").onclick, round = $("land-all").cloneNode(false); $("land-all").onclick = async () => { if (await overland(35.02, 31.35)) whole(); }; $("land-mine").onclick = async () => { const k = israel.home.kept; if (k && await overland(...lonlat(k.x, k.z))) mine(); };
  round.id = "land-earth"; for (const k of [...round.attributes]) if (k.name.startsWith("data-lang") || k.name === "aria-label") round.removeAttribute(k.name); round.textContent = T("כל העולם", "The Earth"); round.onclick = async () => { shut(); hits([]); say(""); const turn = ++trip; if (await up(true, turn)) { const w = globe.where(); globe.goTo({ lon: w.lon, lat: Math.max(-50, Math.min(50, w.lat)), dist: land.w < land.h ? 2.9e7 : 1.9e7, tip: 1.5 }); } }; $("land-all").after(round);
  // while the Earth is there the fingers are its own (GlobeControls, on this same element); here only where they stand is kept, for the way back
  for (const k of ["onpointerdown", "onpointermove", "onpointerup", "onpointercancel", "onwheel", "onkeydown"]) {
    const f = view[k]; view[k] = (e) => {
      if (!above()) return f(e); if (k === "onpointerdown") { if (e.isTrusted) { hits([]); view.setPointerCapture(e.pointerId); } touch.set(e.pointerId, { kind: e.pointerType, x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, at: performance.now() }); return; } const p = touch.get(e.pointerId); if (!p) return; if (k === "onpointermove") { p.x = e.clientX; p.y = e.clientY; return; }
      if (k === "onpointercancel") globe.controls.resetState(); if (k === "onpointerup" || k === "onpointercancel") { touch.delete(e.pointerId); if (k === "onpointerup" && !touch.size && p.at && performance.now() - p.at < 350 && Math.hypot(p.x - p.x0, p.y - p.y0) < 8) { const n = globe.named(e.clientX, e.clientY); if (n) globe.goTo(n); } }
    };
  }

  return {
    get land() { return land; }, find: post, to, tap, mine, up, bring, get globe() { return globe; },
    // on the way up to it: the tiles of where he will come out are asked for and built, and nothing of it is drawn
    warm(sky, now) { if (land.on && !now) return; if (!now) land.left = land.left || { at: { ...land.at }, dist: land.dist, yaw: land.yaw, lean: land.lean }; const r = land.fromSky(sky); if (now) rose = r; land.frameNo++; land.aim(); land.pick(); land.serve(); if (land.line.length || land.busy || land.built.length) land.stir = land.frameNo; }, stands: (most) => land.whenStill(most),
    back: () => (rose && !land.abroad ? land.toSky(rose) : null),
    on(yes, from) { if (yes) rose = null; if (land.abroad) { swap(israel); $("land-credit").textContent = credit; } if (!yes) { trip++; rest(); if (away) { away.free(); away = null; } } if (!yes && above()) { globe.leave(); $("land").classList.remove("earth"); $("land-credit").textContent = credit; } land.on = yes; if (yes && from) { land.held(); shut(); this.warm(from, true); } else if (yes && land.left) { const w = land.left; Object.assign(land.at, w.at); Object.assign(land, { dist: w.dist, yaw: w.yaw, lean: w.lean }); } if (yes) land.left = null; $("land").hidden = !yes; document.body.classList.toggle("in-land", yes); if (yes) { $("land-mine").hidden = !home.kept; view.focus({ preventScroll: true }); if (!from && !land.shown) { land.shown = true; land.dist = 2600; land.lean = -0.1; land.whole(7); } } else shut(); },
    size(w, h) { for (const l of new Set([israel, land, away])) if (l) l.size(w, h); if (globe) globe.size(w, h); }, frame(dt) { if (above()) { globe.frame(dt); if (above() && looks++ % 2 === 0) coming(); if (above() && frames++ % 2 === 0) globe.label($("land-names")); if (above() && short !== globe.lost()) { short = !short; say(short ? T("חלק מהתמונה לא הגיע, מנסה שוב.", "Part of the picture did not come; asking again.") : ""); } return; } land.frame(dt); if (land.edge && !land.fly) { land.edge = false; up(true); } if (globe && land.dist > out() * 0.5) globe.warm(from()); if (land.frameNo % 2 === 0) land.label($("land-names")); if (land.lost) { land.lost = false; say(T("חלק מהמפה לא הגיע, מנסה שוב.", "Part of the map did not come; asking again.")); setTimeout(() => { if (!land.lost) say(""); }, 5000); } }
  };
}
