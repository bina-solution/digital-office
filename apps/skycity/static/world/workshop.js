/* workshop.js — the screen of whoever builds (DGO-4701): brought when it is first asked for.

   Two states and no more. With empty hands: the catalogue, by kind, every thing with its own picture; a touch of one puts it
   before him, a touch of a thing in the world takes that one. With a thing in the hand: a touch of the floor sends it there, a
   finger on it drags it, and it is turned, copied, taken away or left. Whatever was left is saved by itself, and every step back
   is one button. What stands where, and what the server keeps, is build.js. */
import * as THREE from "three";
import { Heap, canvas, css } from "./kit.js";
import { KINDS, PIECES, PIECE, EVERY } from "./pieces.js";
import { MOST, STEP } from "./build.js";
import { glyph } from "./icons.js";

const SIDE = 176;                                            // a picture's side, in points

// a thing's own picture: drawn once, small, with one plain light, in the colours of its materials
class Pictures {
  constructor(gl, place) { Object.assign(this, { gl, place, of: new Map(), plain: new Map(), line: [], busy: false }); }
  get(key, r, into) { const c = this.of.get(key); if (c) return into.replaceChildren(c); this.line.push([key, r, into]); if (!this.busy) { this.busy = true; setTimeout(() => this.next(), 30); } }
  next() { const j = this.line.shift(); if (!j) { this.busy = false; return; } const [key, r, into] = j; if (into.isConnected) try { const c = this.of.get(key) || this.draw(r); this.of.set(key, c); into.replaceChildren(c); } catch (e) { console.warn("picture:", key, e.message); } setTimeout(() => this.next(), 16); }
  skin(m) { if (m.isMeshBasicMaterial) return m; let s = this.plain.get(m); if (!s) this.plain.set(m, s = new THREE.MeshLambertMaterial({ color: m.color, map: m.map, side: m.side, transparent: m.transparent, opacity: m.transparent ? 0.35 : 1 })); return s; }
  draw(r) {
    const { gl, place } = this; if (!this.scene) { this.scene = new THREE.Scene(); const sun = new THREE.DirectionalLight(0xffffff, 2.4); sun.position.set(2, 4, 5); this.scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8a80, 1.9), sun); this.cam = new THREE.PerspectiveCamera(26, 1, 0.01, 200); this.to = new THREE.WebGLRenderTarget(SIDE, SIDE, { samples: 4 }); this.lut = Uint8ClampedArray.from({ length: 256 }, (_, i) => { const v = i / 255; return 255 * (v <= 0.0031308 ? v * 12.92 : 1.055 * v ** (1 / 2.4) - 0.055); }); }
    const g = new THREE.Group(), h = new Heap(place.mats), fans = place.fans; place.one(h, g, { i: "", x: 0, y: 0, z: 0, t: 0, ...r }, PIECE.get(r.p), null); place.fans = fans; g.add(h.done()); const was = []; g.traverse((o) => { if (o.isMesh) { was.push([o, o.material]); o.material = this.skin(o.material); } }); this.scene.add(g); g.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(g), mid = box.getCenter(new THREE.Vector3()), size = box.getSize(new THREE.Vector3()).length() / 2; this.cam.position.set(0.62, 0.42, 1).normalize().multiplyScalar(size / Math.sin(13 * Math.PI / 180) * 0.92).add(mid); this.cam.lookAt(mid); this.cam.updateMatrixWorld();
    const color = gl.getClearColor(new THREE.Color()), alpha = gl.getClearAlpha(), target = gl.getRenderTarget(), px = new Uint8Array(SIDE * SIDE * 4); gl.setRenderTarget(this.to); gl.setClearColor(0, 0); gl.clear(); gl.render(this.scene, this.cam); gl.readRenderTargetPixels(this.to, 0, 0, SIDE, SIDE, px); gl.setRenderTarget(target); gl.setClearColor(color, alpha);
    this.scene.remove(g); for (const [o, m] of was) o.material = m; place.wipe({ children: [g], remove() {} });
    const [c, x] = canvas(SIDE, SIDE), d = x.createImageData(SIDE, SIDE); for (let j = 0; j < SIDE; j++) for (let i = 0; i < SIDE; i++) { const a = (j * SIDE + i) * 4, b = ((SIDE - 1 - j) * SIDE + i) * 4; for (let k = 0; k < 3; k++) d.data[a + k] = this.lut[px[b + k]]; d.data[a + 3] = px[b + 3]; } x.putImageData(d, 0, 0); c.setAttribute("aria-hidden", "true"); return c;
  }
}

// its own screen: it comes with this file, so that whoever only visits brings none of it
function sheet(T) {
  const e = document.createElement("section"), b = (id, he, en, cls = "") => `<button id="build-${id}" class="btn ${cls}" type="button">${T(he, en)}</button>`, turn = (id, he, en, sign) => `<button id="build-${id}" class="btn turn" type="button" aria-label="${T(he, en)}">${sign}</button>`, say = (he, en) => `placeholder="${T(he, en)}" aria-label="${T(he, en)}"`; e.id = "build"; e.hidden = true; e.setAttribute("aria-label", T("לבנות", "Build"));
  e.innerHTML = `<div id="build-top"><b id="build-where" role="status"></b>${b("undo", "צעד אחורה", "Step back")}${b("end", "סיום", "Done", "primary")}</div><div id="build-kinds"></div><input id="build-find" type="search" autocomplete="off" ${say("שם של יישום", "An app’s name")} hidden><div id="build-row"></div><form id="build-held" hidden><b id="build-name"></b><textarea id="build-text" rows="2" maxlength="400" ${say("מה כתוב כאן?", "What does it say?")} hidden></textarea><div class="acts">${turn("left", "לסובב שמאלה", "Turn left", "↺")}${turn("right", "לסובב ימינה", "Turn right", "↻")}${b("app", "", "")}${b("copy", "לשכפל", "Copy")}${b("away", "להסיר", "Remove")}<button id="build-here" class="btn primary" type="submit">${T("כאן", "Here")}</button></div></form>`; return e;
}

export function workshop({ built, apps, gl, T, N, HE, ROOT, before }) {
  const $ = (id) => document.getElementById(id); document.body.append(sheet(T)); const box = $("build"), row = $("build-row"), kinds = $("build-kinds"), find = $("build-find"), held = $("build-held"), words = $("build-text"), pics = new Pictures(gl, built.city);
  let kind = "home", app = null, picks = false, past = [], start = "", off = null, own = {}, line = Promise.resolve(), hush = 0; built.yes = css("lime"); built.no = css("copper", 1.8);
  const button = (words, does, cls = "btn") => { const b = document.createElement("button"); b.type = "button"; b.className = cls; b.textContent = words; b.onclick = does; return b; }, name = (p) => T(p.he, p.en), title = () => (place().f ? T("בונים בקומה: ", "Building on the floor: ") + place().f.name : T("בונים בלשכה ובעיר", "Building in the DGO and the city")), say = (t, long = 3500) => { clearTimeout(hush); $("build-where").textContent = t || title(); if (t && long) hush = setTimeout(() => say(""), long); };      // one line: where he builds, and for a moment what is said to him
  const place = () => built.here, hand = () => built.place && built.place.held, now = () => JSON.stringify(place().list), rows = (e) => [...e.children];
  // the middle of his picture is the middle of what the catalogue leaves free, so that what he holds is before his eyes
  const middle = () => { built.low = built.on ? Math.max(built.low || 0, Math.min(box.offsetHeight + 10, innerHeight * 0.6)) : 0; }; addEventListener("resize", () => { built.low = 0; middle(); });      // main.js moves the picture there
  const WHY = { edge: T("זה מחוץ לקומה", "That is off the floor"), lift: T("כאן הפתח של המעלית. קצת הצידה", "The lift opens here. A little aside") };

  // ── saved by itself, one after the other ──
  function save() {
    const kept = built.now(built.place || place()); say(T("שומר…", "Saving…"), 0); line = line.then(() => built.save(kept)).then((e) => { if (!built.on) return void (e && ($("where").textContent = e === "late" ? T("מישהו אחר בנה שם בינתיים, ומה שהוא בנה נשאר", "Somebody else built there meanwhile, and his stands") : T("מה שבנית לא נשמר: ", "What you built was not saved: ") + e)); if (!e) return say(T("נשמר", "Saved")); if (e === "late") { past = []; show(); return say(T("מישהו אחר בנה כאן בינתיים. זה מה שעומד עכשיו", "Somebody else built here meanwhile. This is what stands now"), 7000); } say(T("לא נשמר: ", "Not saved: ") + e, 9000); });
  }
  const step = () => { past.push(start); if (past.length > 40) past.shift(); $("build-undo").disabled = false; };
  function undo() { if (hand()) { if (now() === start && !start.includes(hand().i)) return; built.drop(); } else if (!past.length) return; else start = past.pop(); const p = place(); p.list = JSON.parse(start); p.held = null; p.draw(); built.changed(); show(); save(); }

  // ── the hand ──
  function take(r, fresh) { start = now(); built.hold(r, fresh); picks = false; show(); const why = built.follow(); say(why ? WHY[why] : T("נגיעה ברצפה שולחת אותו לשם. אפשר גם לגרור", "Touch the floor to send it there, or drag it"), 6000); }
  function add(p, more = {}) { if (place().list.length >= MOST) return say(T(`יש כאן כבר ${N(MOST)} חפצים, וזה המקסימום`, `There are ${N(MOST)} things here, and that is the most`), 6000); take({ i: Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4), ...built.before(p), ...more }, true); if (p.holds === "words" || (p.holds === "both" && !more.app)) words.focus({ preventScroll: true }); }
  function leave() { const r = hand(); if (!r) return true; const why = built.follow(); if (why) { say(WHY[why], 6000); return false; } built.drop(); if (now() !== start) { step(); save(); } show(); return true; }
  const moved = () => { const why = built.follow(); say(why ? WHY[why] : "", why ? 6000 : 0); };

  // ── the two states ──
  function show() {
    const r = hand(), p = r && PIECE.get(r.p); if (!$("build-where").textContent) say(""); $("build-undo").disabled = !r && !past.length; held.hidden = !r || picks; kinds.hidden = row.hidden = !!r && !picks; find.hidden = !(kind === "apps" && !app && !r) && !picks; if (r && !picks) {
      const d = r.app && built.city.app(r); $("build-name").textContent = d ? `${name(p)} · ${d.name}` : name(p); const text = p.holds === "words" || (p.holds === "both" && !r.app); words.hidden = !text; if (text && document.activeElement !== words) words.value = r.text || ""; $("build-app").hidden = p.holds !== "app" && p.holds !== "both"; $("build-app").textContent = r.app ? T("יישום אחר", "Another app") : T("לבחור יישום", "Choose an app"); return;
    }
    kinds.replaceChildren(...(picks ? [button(T("חזרה", "Back"), () => { picks = false; show(); })] : KINDS.map(([k, he, en]) => { const b = button(T(he, en), () => { kind = k; app = null; find.value = ""; show(); }); b.setAttribute("aria-pressed", String(k === kind)); return b; }))); kinds.querySelector("[aria-pressed=true]")?.scrollIntoView({ block: "nearest", inline: "center" }); row.scrollLeft = 0;
    if (picks || (kind === "apps" && !app)) return list();
    if (kind !== "apps") return void row.replaceChildren(...PIECES.filter((p) => p.in === kind).map((p) => tile(p.id, p, name(p), { p: p.id }, () => add(p))));
    const mine = (own[app.id] || own[apps.tile?.(app)] || []).filter((o) => PIECE.has(o.on)); row.replaceChildren(button(T("כל היישומים", "All the apps"), () => { app = null; show(); }), ...mine.map((o) => { const more = { app: app.id, name: T(o.he, o.en), ...(o.path ? { path: o.path } : { text: o.text }), ...(o.pics ? { pics: o.pics } : {}) }; return tile(`${o.on}/${app.id}/${o.id}`, PIECE.get(o.on), T(o.he, o.en), { p: o.on, ...more }, () => add(PIECE.get(o.on), more)); }), ...EVERY.map((id) => { const p = PIECE.get(id); return tile(`${id}/${app.id}`, p, name(p), { p: id, app: app.id }, () => add(p, { app: app.id })); }));
  }
  function tile(key, p, words, r, does) { const b = button("", does, "piece"), i = document.createElement("i"), s = document.createElement("span"); s.textContent = words; b.append(i, s); setTimeout(() => pics.get(key, r, i)); return b; }
  function list() {                                          // every app of the herd, by its name; its things come when it is touched
    const q = find.value.trim().toLowerCase(), seen = apps.desks.filter((d) => !q || d.name.toLowerCase().includes(q) || d.id.toLowerCase().includes(q)); row.replaceChildren(...seen.map((d) => { const b = button("", () => { if (!picks) { app = d; return show(); } const r = hand(); picks = false; Object.assign(r, { app: d.id }); delete r.path; delete r.name; delete r.pics; built.show(); show(); }, "piece"), i = document.createElement("i"), s = document.createElement("span"), e = document.createElement("small"), [c, x] = canvas(96, 96); glyph(x, d.icon, 14, 14, 68, css(["lime", "sky", "copper", "violet"][d.g % 4])); s.textContent = d.name; e.textContent = d.office; i.append(c); b.append(i, s, e); return b; }));
    if (!seen.length) { const none = document.createElement("p"); none.textContent = T("אין יישום בשם הזה", "No app of that name"); row.append(none); }
  }

  words.oninput = () => { const r = hand(); if (!r) return; const t = words.value.slice(0, 400); if (t.trim()) r.text = t; else delete r.text; clearTimeout(words.wait); words.wait = setTimeout(() => { if (hand() === r) built.show(); }, 250); };
  held.onsubmit = (e) => { e.preventDefault(); leave(); }; find.oninput = list; row.addEventListener("wheel", (e) => { if (!e.deltaX) { row.scrollLeft += HE ? -e.deltaY : e.deltaY; e.preventDefault(); } }, { passive: false });
  $("build-left").onclick = () => { built.turn(STEP); moved(); }; $("build-right").onclick = () => { built.turn(-STEP); moved(); }; $("build-app").onclick = () => { picks = true; find.value = ""; show(); };
  $("build-copy").onclick = () => { const r = { ...hand() }; if (!leave()) return; delete r.i; const p = PIECE.get(r.p), c = Math.cos(r.t * Math.PI / 180), s = Math.sin(r.t * Math.PI / 180); add(p, { ...r, x: r.x + c * (p.w + 0.1), z: r.z - s * (p.w + 0.1) }); if (!hand()) return; built.place.inside(hand()); moved(); };
  $("build-away").onclick = () => { built.away(); if (now() !== start) { step(); save(); } show(); }; $("build-undo").onclick = undo; $("build-end").onclick = () => { if (leave()) stop(); };

  function stop() {                                          // he goes: what may not stay where it is goes back to where it was
    if (!built.on) return; const r = hand(); if (r) { if (built.follow()) { built.drop(); const p = built.place; p.list = JSON.parse(start); p.draw(); built.changed(); } else { built.drop(); if (now() !== start) save(); } } built.on = false; past = []; box.hidden = true; document.body.classList.remove("building"); $("make").setAttribute("aria-pressed", "false"); clearTimeout(hush); $("build-where").textContent = ""; middle();
  }
  built.stop = stop;
  return {
    stop, save: () => line,
    async open() { if (built.on) return stop(); before(); if (!await built.ready()) { $("where").textContent = T("מה שבנוי כאן לא הגיע. אפשר לנסות שוב", "What is built here did not come. Try again"); return; } if (built.on) return; built.place = null; built.on = true; past = []; app = null; kind = place().f ? "apps" : "home"; if (place().f) app = apps.of.get(place().f.on[0].id) || null; box.hidden = false; document.body.classList.add("building"); $("make").setAttribute("aria-pressed", "true"); show(); middle(); say(T("נגיעה בחפץ בקטלוג מביאה אותו. נגיעה בחפץ שעומד בוחרת אותו", "Touch a thing in the catalogue to bring it, or one that stands to take it"), 7000); fetch(ROOT + "api/pieces", { credentials: "same-origin", cache: "no-store" }).then((r) => r.json()).then((d) => { own = d.pieces || {}; if (built.on && !hand()) show(); }).catch(() => {}); },
    tap(ray) { const r = hand(); if (r) { if (built.to(ray)) moved(); return; } const hit = place().pick(ray); if (hit && hit.far < 40) take(hit.r, false); },
    grab(ray) { const r = hand(); if (!r) return false; const hit = place().pick(ray); if (!hit || hit.r !== r) return false; off = built.from(ray); return !!off; },
    carry(ray) { if (off && hand() && built.to(ray, off)) moved(); }, put() { off = null; }, rows: () => rows(row), hand
  };
}
