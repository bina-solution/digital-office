/* studio.js — the studio of «עזריה בגוף» (DGO-4756, msg 9386): his shape, his clothes, his body language and the air around him, on one
   stage where everything answers: the cloth to his movement, to the wind and to a finger; he to words, to a touch and to the wind.

   The page opens it (body-ui.js) and gives it: L, esc, ic, base (where these files are), cfg() (the DGO's choices), save(part),
   ask(words) (a request to Azaria), names, when, tries, toast, left() (it was closed). What he looks like is kept for the whole
   DGO (`look`, adapter/body.mjs), as his movements are. Everything heavy comes only when the studio is opened. */
import { measure, bars, clamp, fingered } from "./cut.js";
import { Mover, bones, carry, quat } from "./pose.js";
import { Fingers, HELD, COUNT } from "./hands.js";
import { Neural, Light } from "./cloth.js";
import { material, dyeOf, swatch } from "./fabric.js";
import { tailor } from "./tailor.js";

const TABS = [["wear", "לבוש", "Clothes"], ["shape", "צורה", "Shape"], ["moves", "שפת גוף", "Body language"], ["air", "סביבה", "Around him"]];
const START = "day";

export async function open(host, x) {
  const { L, esc, ic, base } = x, name = (o) => esc(L(o.he, o.en)), W = await fetch(new URL("studio/wardrobe.json", base)).then((r) => r.json());
  const by = (list, id) => list.find((o) => o.id === id), fresh = (o) => JSON.parse(JSON.stringify(o));
  const look = Object.assign({ shape: {}, wear: fresh(by(W.looks, START).wear), tint: "olive", air: {} }, fresh(x.cfg().look || {})), mine = (x.cfg().looks || []).slice();
  look.air = Object.assign({ wind: 0.12, from: 40, light: "studio" }, look.air);
  let tab = "wear", slot = "top", pick = "", alive = true, saved = 0, closing = false;

  // ── the frame of it ──
  host.innerHTML = `<div class="bst" role="dialog" aria-modal="true" aria-label="${L("הסטודיו של עזריה", "Azaria's studio")}" tabindex="-1">
    <div class="bst-stage"><canvas aria-label="${L("עזריה בשלושה ממדים. גוררים כדי לסובב, ומושכים בד כדי להזיז אותו", "Azaria in three dimensions. Drag to turn, pull a cloth to move it")}"></canvas>
      <header class="bst-top"><button type="button" class="icbtn" data-st="close" title="${L("חזרה להגדרות", "Back to the settings")}" aria-label="${L("חזרה להגדרות", "Back to the settings")}">${ic("left", "bk")}</button><h2>${L("הסטודיו של עזריה", "Azaria's studio")}</h2><span class="bst-kept" data-kept role="status"></span></header>
      <div class="bst-now" data-now></div>
      <div class="bst-eyes" role="group" aria-label="${L("המבט", "The view")}"><button type="button" class="cchip" data-st="eye:all" aria-pressed="true">${L("כל הגוף", "All of him")}</button><button type="button" class="cchip" data-st="eye:near" aria-pressed="false">${L("מקרוב", "Close")}</button><button type="button" class="cchip" data-st="eye:cloth" aria-pressed="false">${L("הבד", "The cloth")}</button><button type="button" class="cchip" data-st="spin" aria-pressed="false">${L("סיבוב", "Turn")}</button></div>
      <div class="bst-load" data-load role="status"><b>${L("פותח את הסטודיו", "Opening the studio")}</b><span data-step>${L("טוען את מנוע הבד", "Loading the engine of the cloth")}</span></div></div>
    <section class="bst-sheet"><nav class="bst-tabs" role="tablist">${TABS.map(([id, he, en]) => `<button type="button" role="tab" id="bst-t-${id}" aria-controls="bst-in" data-st="tab:${id}">${L(he, en)}</button>`).join("")}</nav><div class="bst-in" id="bst-in" role="tabpanel"></div></section></div>`;
  const root = host.firstElementChild, q = (s) => root.querySelector(s), canvas = q("canvas"), stage = q(".bst-stage"), pane = q(".bst-in"), put = (sel, t) => { const e = q(sel); if (e && e.textContent !== t) e.textContent = t; };
  root.focus({ preventScroll: true });

  // ── the drawer ──
  const css = (id) => { const d = by(W.dyes, id) || W.dyes[0]; return d.token ? `var(${d.token})` : `rgb(${d.rgb.map((v) => Math.round(v * 255)).join(" ")})`; };
  const chips = (list, at, on, act) => `<div class="bst-row">${list.map((o) => `<button type="button" class="cchip" data-st="${act}:${esc(o.id)}" aria-pressed="${on === o.id}">${o.name ? esc(o.name) : name(o)}</button>`).join("")}</div>`;
  const slide = (key, o, v, said) => `<label class="bd-sl"><span class="bd-top"><b>${name(o)}</b><span data-said="${key}">${said}</span></span><input type="range" data-sl="${key}" min="${o.min}" max="${o.max}" step="${o.step}" value="${v}"${o.ends ? ` aria-valuetext="${esc(said)}"` : ""}>${o.ends ? `<span class="bst-ends"><small>${esc((o.ends.he ? L(o.ends.he, o.ends.en) : o.ends)[0])}</small><small>${esc((o.ends.he ? L(o.ends.he, o.ends.en) : o.ends)[1])}</small></span>` : ""}</label>`;
  const dots = (on, act) => `<div class="bst-row bst-dyes">${W.dyes.map((d) => `<button type="button" class="bst-dye" data-st="${act}:${d.id}" aria-pressed="${on === d.id}" aria-label="${name(d)}" title="${name(d)}"><i style="background:${css(d.id)}"></i></button>`).join("")}</div>`;
  const part = (t, html) => `<div class="bst-part"><h3>${t}</h3>${html}</div>`;
  const shapeSaid = (k, v) => (W.shape[k].unit ? `${(+v).toFixed(2)} ${L("מ׳", "m")}` : `${Math.round(v * 100)}%`), dialSaid = (v) => `${Math.round(v * 100)}%`;
  const same = (a, b) => JSON.stringify(Object.entries(a || {}).sort()) === JSON.stringify(Object.entries(b || {}).sort());
  const DRAW = {
    wear() {
      const all = [...W.looks, ...mine], on = (all.find((l) => same(l.wear, look.wear) && (!l.shape || same(l.shape, look.shape))) || {}).id, s = by(W.slots, slot), w = look.wear[slot], cuts = [{ id: "", he: "בלי", en: "None" }, ...s.cuts.map((id) => ({ id, ...W.cuts[id] }))];
      let h = part(L("מראה שלם", "A whole look"), chips(all, 0, on, "look") + `<button type="button" class="btn sm ghost" data-st="keep" title="${L("שומר את הצורה והבגדים של עכשיו כמראה חדש. מראה לא נמחק", "Keeps the shape and the clothes of now as a new look. A look is never deleted")}">${L("לשמור את המראה הזה", "Keep this look")}</button>`);
      h += `<div class="bst-seg" role="group" aria-label="${L("איזה בגד", "Which garment")}">${W.slots.map((o) => `<button type="button" data-st="slot:${o.id}" aria-pressed="${slot === o.id}">${name(o)}${look.wear[o.id] ? '<i aria-hidden="true"></i>' : ""}</button>`).join("")}</div>` + part(L("גזרה", "Cut"), chips(cuts, 0, w ? w.cut : "", "cut"));
      if (!w) return h;
      h += part(L("בד", "Fabric"), `<div class="bst-row bst-cloths">${W.fabrics.map((f) => `<button type="button" class="bst-cloth" data-st="fabric:${f.id}" aria-pressed="${w.fabric === f.id}"><img alt="" data-swatch="${f.id}"><span>${name(f)}</span></button>`).join("")}</div>`) + part(L("צבע", "Colour"), dots(w.dye, "dye"));
      return h + W.cuts[w.cut].dials.map((d) => slide(`dial.${d}`, { ...W.dials[d], min: 0, max: 1, step: 0.05 }, w[d] ?? 0.5, dialSaid(w[d] ?? 0.5))).join("");
    },
    shape() { const on = (W.builds.find((b) => same(b.shape, look.shape)) || {}).id; return part(L("מבנה", "Build"), chips(W.builds, 0, on, "build")) + part(L("הצבע שלו", "His colour"), dots(look.tint, "tint")) + Object.entries(W.shape).map(([k, o]) => slide(`shape.${k}`, o, look.shape[k] ?? o.def, shapeSaid(k, look.shape[k] ?? o.def))).join(""); },
    moves() {
      const V = globalThis.AzariaMoves, B = globalThis.AzariaBody, use = x.cfg().use || {}, ids = Object.keys(x.names).filter((id) => V[id]);
      let h = part(L("לדבר אליו", "Speak to him"), `<input class="field" type="text" dir="auto" maxlength="300" data-say autocomplete="off" placeholder="${L("כתבו לו משהו, והוא מגיב", "Write him something, and he answers")}"><div class="bst-row">${x.tries.map(([he, en]) => `<button type="button" class="cchip" data-st="try:${esc(L(he, en))}">${esc(L(he, en))}</button>`).join("")}</div>`);
      h += part(L("הליכה", "Walking"), slide("pace", { he: "קצב", en: "Pace", min: 0, max: 1, step: 0.05, ends: [L("עומד", "Stands"), L("ממהר", "Hurries")] }, mover ? mover.pace : 0, mover && mover.pace ? `${Math.round(mover.pace * 100)}%` : L("עומד", "Stands")));
      h += part(L("התנועות שלו", "His movements"), `<div class="bd-mvs">${ids.map((id) => { const d = B.versionOf(id, use[id]); return `<button type="button" class="bd-mv" data-st="move:${id}" aria-pressed="${pick === id}"><i class="bd-f">${B.still(id, d.v)}</i><span>${esc(L(...x.names[id]))}</span><small>${L("גרסה ", "Version ")}${d.v}</small></button>`; }).join("")}</div>`);
      if (pick && V[pick]) { const now = B.versionOf(pick, use[pick]).v; h += part(esc(L(...x.names[pick])), `<p class="bst-p">${esc(L(...x.when[pick]))}.</p><div class="bst-row">${V[pick].versions.map((d) => `<button type="button" class="cchip" data-st="version:${d.v}" aria-pressed="${d.v === now}">${L("גרסה ", "Version ")}${d.v} · ${esc(L(d.he, d.en))}</button>`).join("")}</div><button type="button" class="btn sm ghost" data-st="better">${L("לבקש שינוי בתנועה", "Ask to change it")}</button>`); }
      if (fingered(m)) h += part(L("כפות הידיים", "His hands"), chips([{ id: "auto", he: "לפי התנועה", en: "As he moves" }, { id: "open", he: "פתוחות", en: "Open" }, { id: "fist", he: "אגרוף", en: "Fists" }, { id: "thumb", he: "אגודל למעלה", en: "Thumbs up" }, { id: "point", he: "מצביעות", en: "Pointing" }, { id: "two", he: "ניצחון", en: "Victory" }], 0, fingers.stay || "auto", "fingers"));
      return h + part(L("דופק", "Pulse"), slide("base", { he: "במנוחה", en: "At rest", min: 50, max: 100, step: 1 }, x.cfg().base, `${x.cfg().base} ${L("בדקה", "a minute")}`)) + `<button type="button" class="btn sm ghost" data-st="newmove">${L("לבקש תנועה חדשה", "Ask for a new movement")}</button>`;
    },
    air() {
      const a = look.air; return part(L("אור", "Light"), chips(W.air.light, 0, a.light, "light")) + part(L("רוח", "Wind"), slide("wind", { he: "עוצמה", en: "Strength", min: 0, max: 1, step: 0.02, ends: [L("שקט", "Still"), L("סופה", "A storm")] }, a.wind, dialSaid(a.wind)) + slide("from", { he: "כיוון", en: "Direction", min: 0, max: 360, step: 5 }, a.from, `${a.from}°`) + `<button type="button" class="btn sm" data-st="gust">${L("משב", "A gust")}</button>`)
        + part(L("מנוע הבד", "The cloth's engine"), chips([{ id: "neural", he: "מלא", en: "Full" }, { id: "light", he: "קל", en: "Light" }], 0, engine ? engine.name : "", "engine") + `<p class="bst-p">${L("המלא הוא רשת לומדת שמחשבת את הבד בכרטיס הגרפי ומחזיקה שכבות בלי שיעברו זו דרך זו. הקל רץ במעבד, לכל מכשיר.", "The full one is a learned network that works the cloth out in the graphics card and holds layers apart. The light one runs on the processor of any device.")}</p>`)
        + part(L("נמדד עכשיו", "Measured now"), `<dl class="bst-facts"><div><dt>${L("ציורים בשנייה", "Drawings a second")}</dt><dd data-n="fps">…</dd></div><div><dt>${L("נקודות בד", "Points of cloth")}</dt><dd data-n="pts">…</dd></div><div><dt>${L("גזירה אחרונה", "The last cut")}</dt><dd data-n="cut">…</dd></div></dl>`) + `<button type="button" class="btn sm ghost" data-st="idea">${L("לבקש שינוי בסטודיו", "Ask for a change in the studio")}</button>`;
    },
  };
  function draw() {
    const top = pane.dataset.tab === tab ? pane.scrollTop : 0, rows = [...pane.querySelectorAll(".bst-row,.bst-seg")].map((r) => r.scrollLeft), keep = pane.dataset.tab === tab, said = (pane.querySelector("[data-say]") || {}).value || "", at = document.activeElement && pane.contains(document.activeElement) ? document.activeElement.dataset.st || "" : "";
    pane.innerHTML = DRAW[tab](); pane.dataset.tab = tab; pane.setAttribute("aria-labelledby", `bst-t-${tab}`); pane.scrollTop = top; if (keep) pane.querySelectorAll(".bst-row,.bst-seg").forEach((r, i) => { r.scrollLeft = rows[i] || 0; });
    const box = pane.querySelector("[data-say]"); if (box) box.value = said; if (at) { const b = [...pane.querySelectorAll("[data-st]")].find((e) => e.dataset.st === at); if (b) b.focus({ preventScroll: true }); }
    root.querySelectorAll("[role=tab]").forEach((b) => b.setAttribute("aria-selected", b.dataset.st === `tab:${tab}`));
    const w = look.wear[slot]; if (tab === "wear" && w) { const probe = document.createElement("i"); probe.style.color = css(w.dye); root.append(probe); const c = getComputedStyle(probe).color; probe.remove(); pane.querySelectorAll("[data-swatch]").forEach((i) => { i.src = swatch(by(W.fabrics, i.dataset.swatch), c); }); }
  }

  // ── what is kept ──
  let keeping = 0;
  function keep() { clearTimeout(keeping); put("[data-kept]", ""); keeping = setTimeout(store, 700); }
  function store() { clearTimeout(keeping); keeping = 0; return x.save({ look: fresh(look) }).then(() => { saved++; put("[data-kept]", L("נשמר", "Kept")); }); }

  // ── the stage ──
  let lib = null, THREE = null, renderer = null, scene = null, camera = null, controls = null, engine = null, mover = null, m = measure(look.shape), rods = bars(m), skin = null, joints = [], palms = null, knuckles = [], fingers = new Fingers(), worn = {}, floor = null, key = null, fill = null, rim = null, raf = 0, last = 0, frames = 0, since = 0, slow = 0, cutMs = 0, eye = "all", forced = "", gust = 0, fps = 0, hands = null, spin = false;
  const cell = () => (Math.min(innerWidth, innerHeight) < 700 ? 0.029 : 0.024);
  let worker = null, order = 0; const wait = new Map();
  function cutting(what) {
    if (worker === null) try { worker = new Worker(new URL("studio/tailor.js", base), { type: "module" }); worker.onmessage = (e) => { const f = wait.get(e.data.id); wait.delete(e.data.id); if (f) f(e.data.out); }; worker.onerror = () => { worker = false; for (const [id, f] of wait) { wait.delete(id); f(null); } }; } catch { worker = false; }
    if (!worker) return Promise.resolve(tailor(what)); const id = ++order; return new Promise((ok) => { wait.set(id, ok); worker.postMessage({ id, order: what }); }).then((out) => out || tailor(what));
  }
  const place = (B) => rods.map(([bone, a, b]) => [carry(B[bone], [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2]), quat(B[bone].R)]);
  function held(it, B) { const g = it.g, out = new Float32Array(g.pins.length * 3); g.pins.forEach((v, k) => { const p = [0, 1, 2].map((c) => (g.worn || g.positions)[v * 3 + c]), s = g.pinSkin[k]; for (let j = 0; j < 4; j++) { if (!s.w[j]) continue; const c = carry(B[s.i[j]], p); for (let a = 0; a < 3; a++) out[k * 3 + a] += c[a] * s.w[j]; } }); return out; }
  function pose(B, on = joints) { on.forEach((j, i) => { const { R, t } = B[i]; j.matrixWorld.set(R[0], R[1], R[2], t[0], R[3], R[4], R[5], t[1], R[6], R[7], R[8], t[2], 0, 0, 0, 1); }); }
  const LAYERS = ["bottom", "top", "over", "neck"];
  let round = 0, busy = null;
  // he is measured and his clothes are cut again; while they are cut he goes on in what he had
  async function dress() { const tell = setTimeout(() => put("[data-kept]", L("גוזר את הבגדים…", "Cutting the clothes…")), 350); try { await cutAndDress(); } finally { clearTimeout(tell); if (q("[data-kept]") && /^(גוזר|Cutting)/.test(q("[data-kept]").textContent)) put("[data-kept]", ""); } }
  async function cutAndDress() {
    const mineRound = ++round, wear = {}; for (const s of LAYERS) if (look.wear[s]) wear[s] = look.wear[s];
    const out = await cutting({ shape: look.shape, wear, cell: cell() }); if (!alive || mineRound !== round) return; if (out.error) throw new Error(out.error); cutMs = out.ms;
    for (const s in worn) { engine.drop(worn[s].it); scene.remove(worn[s].mesh); worn[s].mesh.geometry.dispose(); worn[s].mesh.material.dispose(); } worn = {};
    m = measure(look.shape); rods = bars(m); mover.body(m); const g = new THREE.BufferGeometry(), b = out.body; g.setAttribute("position", new THREE.BufferAttribute(b.positions, 3)); g.setAttribute("normal", new THREE.BufferAttribute(b.normals, 3)); g.setAttribute("skinIndex", new THREE.BufferAttribute(b.skinIndex, 4)); g.setAttribute("skinWeight", new THREE.BufferAttribute(b.skinWeight, 4)); g.setIndex(new THREE.BufferAttribute(b.triangles, 1)); if (skin.geometry) skin.geometry.dispose(); skin.geometry = g; skin.visible = true; handsOn(out.hands);
    const B = bones(m, mover.now); pose(B); engine.bars(rods.map((r) => [r[1], r[2], Math.max(r[3], r[4]) * 0.75 + Math.min(r[3], r[4]) * 0.25 + 0.003]), place(B), true);
    LAYERS.forEach((s, layer) => { const cutOut = out.worn[s], w = wear[s]; if (!cutOut || !w) return; const f = by(W.fabrics, w.fabric) || W.fabrics[0], geo = new THREE.BufferGeometry(), r = cutOut.render; geo.setAttribute("position", new THREE.BufferAttribute(r.positions, 3)); geo.setAttribute("normal", new THREE.BufferAttribute(new Float32Array(r.positions.length), 3)); geo.setAttribute("uv", new THREE.BufferAttribute(r.uv, 2)); geo.setAttribute("cut", new THREE.BufferAttribute(r.cut, 2)); geo.setIndex(new THREE.BufferAttribute(r.triangles, 1)); geo.computeVertexNormals();
      const skinOf = material(lib, f, dyeOf(THREE, W.dyes, w.dye), f.undyed ? dyeOf(THREE, W.dyes, f.undyed) : null), mesh = new THREE.Mesh(geo, skinOf.mat); Object.assign(skinOf.mat, { polygonOffset: true, polygonOffsetFactor: 3 - layer, polygonOffsetUnits: 3 - layer }); mesh.castShadow = mesh.receiveShadow = true; mesh.frustumCulled = false; scene.add(mesh); worn[s] = { mesh, skinOf, it: null, cutOut, f, layer }; });
    // the graphics card makes room for a mesh when it is first drawn, and only then can the engine write into it
    if (engine.name === "neural") { await renderer.compileAsync(scene, camera); if (!alive || mineRound !== round) return; renderer.render(scene, camera); }
    for (const s in worn) worn[s].it = engine.add(worn[s].cutOut, worn[s].f, worn[s].mesh, worn[s].layer);
    if (out.failed.length) x.toast(L("בגד אחד לא נגזר במידות האלה, והוא ירד", "One garment could not be cut to these measures, and is off"));
  }
  // his hands are a net of their own, finer than he is, and stay as they are while only his clothes change
  function handsOn(c) {
    palms.visible = !!c; if (!c || palms.geometry.userData.of === c.positions.length + JSON.stringify(m.shape)) return; const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(c.positions, 3)); g.setAttribute("normal", new THREE.BufferAttribute(c.normals, 3)); g.setAttribute("skinIndex", new THREE.BufferAttribute(c.skinIndex, 4)); g.setAttribute("skinWeight", new THREE.BufferAttribute(c.skinWeight, 4)); g.setIndex(new THREE.BufferAttribute(c.triangles, 1));
    g.userData.of = c.positions.length + JSON.stringify(m.shape); palms.geometry.dispose(); palms.geometry = g; pose(fingers.tick(0, m, bones(m, mover.now), ""), knuckles);
  }
  function again(ms = 160) { clearTimeout(busy); busy = setTimeout(() => dress().catch(broke), ms); }
  function broke(e) { if (!alive) return; globalThis.console.error("[studio]", e); const l = q("[data-load]"); l.hidden = false; l.dataset.bad = "1"; l.innerHTML = `<b>${L("הסטודיו לא נפתח", "The studio did not open")}</b><span>${L("במכשיר הזה אין לדפדפן גישה לציור בתלת־ממד, או שקובץ לא הגיע.", "This device's browser cannot draw in three dimensions, or a file did not come.")}</span><code dir="ltr">${esc(String(e && e.message || e).slice(0, 160))}</code><button type="button" class="btn sm" data-st="retry">${L("לנסות שוב", "Try again")}</button>`; }

  const LIGHTS = { studio: { env: 0.62, key: 2.6, warm: 0.12, high: 2.6, side: 1.6, fill: 0.5, rim: 1.6, dark: 0 }, dusk: { env: 0.34, key: 3.4, warm: 1, high: 0.75, side: 2.6, fill: 0.35, rim: 2.2, dark: 0.35 }, night: { env: 0.16, key: 1.5, warm: -0.6, high: 3, side: -1.4, fill: 0.2, rim: 3, dark: 0.82 } };
  function lights() {
    const o = LIGHTS[look.air.light] || LIGHTS.studio, st = getComputedStyle(root), tok = (n) => new THREE.Color(st.getPropertyValue(n).trim()); scene.environmentIntensity = o.env; key.intensity = o.key; key.color.setRGB(1, 1 - 0.32 * Math.max(0, o.warm) - 0.12 * Math.max(0, -o.warm), 1 - 0.62 * Math.max(0, o.warm)); key.position.set(o.side, o.high, 2.2); fill.intensity = o.fill; rim.intensity = o.rim; rim.color.copy(tok("--sky"));
    const ground = tok("--bg").lerp(tok("--media"), o.dark); if (o.warm === 1) ground.lerp(tok("--lime"), 0.12); scene.background = ground.clone(); scene.fog = new THREE.Fog(ground.clone(), 5, 11); floor.tone.value.copy(ground).multiplyScalar(o.dark > 0.5 ? 1.5 : 0.94); floor.mark.value.copy(tok("--olive")).lerp(ground, 0.55); skin.material.color.copy(dyeOf(THREE, W.dyes, look.tint));
  }
  function aim(quick) {                                      // where one looks from, by what one wants to see
    const k = m.k, tall = m.head[1] + m.R.head, w = look.wear[slot], mid = { top: 1.2, bottom: 0.62, over: 0.95, neck: 1.42 }[slot] * k, to = eye === "near" ? [0, 1.45 * k, 1.6 * k] : eye === "cloth" && w ? [0, mid, 1.15 * k] : [0, tall * 0.5, 0], half = Math.tan(camera.fov * Math.PI / 360), far = eye === "all" ? Math.max(tall * 0.66 / half, 0.62 * k / (half * camera.aspect)) : to[2];
    const dir = camera.position.clone().sub(controls.target); if (dir.lengthSq() < 0.01 || quick) dir.set(0.35, 0.12, 1); dir.normalize().multiplyScalar(far); goal = { target: new THREE.Vector3(to[0], to[1], 0), at: new THREE.Vector3(to[0], to[1], 0).add(dir) }; if (quick) { controls.target.copy(goal.target); camera.position.copy(goal.at); goal = null; }
    root.querySelectorAll('[data-st^="eye:"]').forEach((b) => b.setAttribute("aria-pressed", b.dataset.st === `eye:${eye}`));
  }
  let goal = null;

  async function begin() {
    lib = await import(new URL("vendor/cloth.min.js", base)); THREE = lib.THREE; const T = lib.TSL; if (!alive) return;
    renderer = new THREE.WebGPURenderer({ canvas, antialias: true, forceWebGL: !!x.safe }); renderer.onDeviceLost = lost; renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap; await renderer.init(); if (!alive) return;
    scene = new THREE.Scene(); camera = new THREE.PerspectiveCamera(28, 1, 0.05, 30); controls = new lib.OrbitControls(camera, canvas); Object.assign(controls, { enableDamping: true, dampingFactor: 0.08, enablePan: false, minDistance: 0.55, maxDistance: 7, minPolarAngle: 0.25, maxPolarAngle: 1.62, autoRotateSpeed: 1.6 }); controls.addEventListener("start", () => { goal = null; });
    const pm = new THREE.PMREMGenerator(renderer); scene.environment = pm.fromScene(new lib.RoomEnvironment(), 0.03).texture;
    key = new THREE.DirectionalLight(); key.castShadow = true; key.shadow.mapSize.set(1536, 1536); Object.assign(key.shadow.camera, { left: -1.3, right: 1.3, top: 2.2, bottom: -0.4, near: 0.5, far: 9 }); key.shadow.bias = -0.0006; key.shadow.normalBias = 0.012; key.shadow.radius = 5; key.target.position.set(0, 0.8, 0); fill = new THREE.HemisphereLight(); rim = new THREE.DirectionalLight(); rim.position.set(-2.2, 2.4, -2.6); scene.add(key, key.target, fill, rim);
    // the ground he stands on: it goes under him when he walks
    const mat = new THREE.MeshStandardNodeMaterial({ roughness: 0.92 }), tone = T.uniform(new THREE.Color()), mark = T.uniform(new THREE.Color()), way = T.uniform(0), at = T.positionWorld.xz.add(T.vec2(0, way)).mul(3), dot = T.smoothstep(T.float(0.055), T.float(0.035), T.length(T.fract(at).sub(0.5))), away = T.smoothstep(T.float(3.2), T.float(0.8), T.length(T.positionWorld.xz)); mat.colorNode = T.mix(tone, mark, dot.mul(away).mul(0.7)); const disc = new THREE.Mesh(new THREE.CircleGeometry(12, 64).rotateX(-Math.PI / 2), mat); disc.receiveShadow = true; scene.add(disc); floor = { tone, mark, way };
    const chain = (n) => Array.from({ length: n }, () => { const b = new THREE.Bone(); b.matrixAutoUpdate = b.matrixWorldAutoUpdate = false; return b; }); joints = chain(15); knuckles = chain(COUNT); skin = new THREE.SkinnedMesh(new THREE.BufferGeometry(), new THREE.MeshPhysicalMaterial({ roughness: 0.48, clearcoat: 0.25, clearcoatRoughness: 0.4, polygonOffset: true, polygonOffsetFactor: 6, polygonOffsetUnits: 6 })); skin.bind(new THREE.Skeleton(joints, joints.map(() => new THREE.Matrix4())), new THREE.Matrix4()); skin.castShadow = skin.receiveShadow = true; skin.frustumCulled = false; skin.visible = false; palms = new THREE.SkinnedMesh(new THREE.BufferGeometry(), skin.material); palms.bind(new THREE.Skeleton(knuckles, knuckles.map(() => new THREE.Matrix4())), new THREE.Matrix4()); palms.castShadow = palms.receiveShadow = true; palms.frustumCulled = palms.visible = false; scene.add(skin, palms);
    mover = new Mover(m, { use: x.cfg().use, base: x.cfg().base, span: x.cfg().span, on: said }); lights(); size(); aim(true); await motor(forced || "neural"); put("[data-step]", L("גוזר את הבגדים", "Cutting the clothes")); await dress(); if (!alive) return; q("[data-load]").hidden = true; mover.go("hello", 0.4); last = performance.now(); raf = requestAnimationFrame(frame); draw();
  }
  // the graphics card let go of the page in the middle: the studio opens again without it, on the light engine, with what he wears
  function lost(info) {
    if (!alive || (info && info.reason === "destroyed")) return; globalThis.console.warn("[studio] the graphics card let go", info && info.message); if (x.safe) { broke(new Error("the graphics card let go twice")); return; }
    const kept = fresh(look), cfg = x.cfg; if (keeping) store(); end(); x.toast(L("הכרטיס הגרפי עצר באמצע. הסטודיו נפתח שוב במנוע הקל", "The graphics card stopped in the middle. The studio opens again on the light engine")); open(host, { ...x, safe: true, cfg: () => ({ ...cfg(), look: kept }) });
  }
  async function motor(want) {
    let next = null; if (want === "neural" && !renderer.backend.isWebGLBackend) try { next = await Neural.make(lib, renderer, new URL("studio/", base)); } catch (e) { globalThis.console.warn("[studio] the full engine did not start", e); }
    if (want === "neural" && !next && !x.safe) x.toast(L("במכשיר הזה אין WebGPU, ולכן הבד רץ במנוע הקל", "This device has no WebGPU, so the cloth runs on the light engine"));
    if (engine) { for (const s in worn) { if (worn[s].it) engine.drop(worn[s].it); scene.remove(worn[s].mesh); } worn = {}; engine.dispose(); } engine = next || new Light(); wind();
  }
  function wind(extra = 0) { const a = look.air.from * Math.PI / 180, s = Math.min(1.25, look.air.wind + extra), x_ = Math.sin(a), z = -Math.cos(a); engine.air(x_, z, s); mover.gust = [x_ * s, z * s]; }
  function said(id) { const n = x.names[id]; put("[data-now]", id && n && id !== "none" ? L(...n) : ""); }
  function size() { const r = stage.getBoundingClientRect(); if (!r.width || !r.height || !camera) return; renderer.setPixelRatio(Math.min(devicePixelRatio || 1, slow ? 1.25 : 2)); renderer.setSize(r.width, r.height, false); camera.aspect = r.width / r.height; camera.updateProjectionMatrix(); }
  const watch = new ResizeObserver(() => { size(); if (camera && !goal && eye === "all" && mover) aim(false); }); watch.observe(stage);

  function frame(now) {
    if (!alive) return; raf = requestAnimationFrame(frame); if (document.hidden) { last = now; return; } const dt = Math.min(0.05, (now - last) / 1000); last = now; if (dt <= 0) return; frames++; since += dt;
    if (gust > 0) { gust = Math.max(0, gust - dt); const k = 1.4 - gust; wind(1.3 * (k / 0.25) * Math.exp(1 - k / 0.25)); if (!gust) wind(); }
    const B = bones(m, mover.tick(dt)); pose(B); if (palms.visible) pose(fingers.tick(dt, m, B, mover.cur ? mover.cur.id : ""), knuckles); engine.bars(null, place(B)); for (const s in worn) { const it = worn[s].it; if (it && it.g.pins.length) engine.hold(it, held(it, B)); } engine.step(dt, B); floor.way.value = mover.way; key.target.position.x = mover.now[0];
    if (goal) { const k = 1 - Math.exp(-dt * 5); controls.target.lerp(goal.target, k); camera.position.lerp(goal.at, k); if (camera.position.distanceTo(goal.at) < 0.01) goal = null; } controls.autoRotate = spin && !hands; controls.update(dt); renderer.render(scene, camera);
    if (since >= 1) { fps = Math.round(frames / since); frames = 0; since = 0; facts(); if (fps < 24 && !slow) { slow = 1; size(); } if (fps < 9 && engine.name === "neural" && !forced && ++slow > 6) { forced = "light"; x.toast(L("ההדמיה המלאה כבדה למכשיר הזה. עברתי לקלה, ואפשר להחזיר בלשונית «סביבה»", "The full simulation is heavy for this device. It is on the light one now; «Around him» brings it back")); motor("light").then(dress).then(draw).catch(broke); } }
  }
  function facts() { put('[data-n="fps"]', String(fps)); put('[data-n="pts"]', Object.values(worn).reduce((n, w) => n + w.cutOut.positions.length / 3, 0).toLocaleString("he-IL")); put('[data-n="cut"]', `${cutMs} ${L("אלפיות שנייה", "ms")}`); }

  // ── a finger: on the cloth it pulls, on him it is felt, beside him it turns the stage ──
  const ray = () => { const r = canvas.getBoundingClientRect(); return (e) => { const c = new THREE.Raycaster(); c.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera); return c.ray; }; };
  function touched(R) {
    let best = null, score = 9; for (const s in worn) { const it = worn[s].it; if (!it) continue; const p = engine.points(it); for (let i = 0; i < p.length; i += 3) { const a = p[i] - R.origin.x, b = p[i + 1] - R.origin.y, c = p[i + 2] - R.origin.z, t = a * R.direction.x + b * R.direction.y + c * R.direction.z; if (t <= 0) continue; const d = Math.sqrt(Math.max(0, a * a + b * b + c * c - t * t)); if (d > 0.012 + 0.009 * t) continue; const v = t + d * 2.5; if (v < score) { score = v; best = { it, vertex: i / 3, at: [p[i], p[i + 1], p[i + 2]] }; } } } return best;
  }
  function on(R) { const B = bones(m, mover.now); let best = null; for (const [bone, a, b, ra] of rods) { const A = carry(B[bone], a), Z = carry(B[bone], b); for (let t = 0; t <= 1; t += 0.25) { const p = new THREE.Vector3(A[0] + (Z[0] - A[0]) * t, A[1] + (Z[1] - A[1]) * t, A[2] + (Z[2] - A[2]) * t), d = R.distanceToPoint(p); if (d < ra + 0.03 && (!best || p.distanceTo(R.origin) < best.far)) best = { bone, far: p.distanceTo(R.origin) }; } } return best; }
  canvas.addEventListener("pointerdown", (e) => {
    if (!engine || !mover || hands || e.button) return; const R = ray()(e), c = touched(R); hands = { id: e.pointerId, x: e.clientX, y: e.clientY, t: performance.now(), body: on(R) }; if (!c) return; e.stopImmediatePropagation(); canvas.setPointerCapture(e.pointerId); controls.enabled = false;
    hands.pull = engine.grab(c.it, c.vertex, c.at); hands.plane = new THREE.Plane().setFromNormalAndCoplanarPoint(camera.getWorldDirection(new THREE.Vector3()), new THREE.Vector3(...c.at)); stage.dataset.pull = "1";
  }, { capture: true });
  canvas.addEventListener("pointermove", (e) => {
    if (!mover) return; const R = ray()(e), side = Math.atan2(camera.position.x, camera.position.z), r = canvas.getBoundingClientRect(); mover.eyes = [clamp(((e.clientX - r.left) / r.width - 0.5) * 2 * Math.cos(side) + Math.sin(side), -1, 1), clamp(0.5 - (e.clientY - r.top) / r.height, -1, 1)];
    if (hands && hands.pull && e.pointerId === hands.id) { const p = R.intersectPlane(hands.plane, new THREE.Vector3()); if (p) hands.pull.to([p.x, Math.max(0.02, p.y), p.z]); }
  });
  const letGo = (e) => {
    if (!hands || e.pointerId !== hands.id) return; const h = hands; hands = null; if (h.pull) { h.pull.end(); controls.enabled = true; delete stage.dataset.pull; } if (e.pointerType !== "mouse") mover.eyes = [0, 0];
    if (e.type === "pointerup" && performance.now() - h.t < 260 && Math.hypot(e.clientX - h.x, e.clientY - h.y) < 8 && h.body) mover.hear({ move: h.body.bone === 2 ? "scratch" : h.body.bone > 8 ? "tap" : h.body.bone > 2 ? "hello" : "ask", sure: 1, energy: 0.5 });      // a touch is felt where it is
  };
  canvas.addEventListener("pointerup", letGo); canvas.addEventListener("pointercancel", letGo);

  // ── what is pressed ──
  function speak(text) { if (!mover) return; if (!String(text).trim()) { mover.rest(); return; } pick = ""; mover.hear(globalThis.AzariaBody.run(globalThis.AzariaBodyModel, "u", String(text))); }
  const today = () => new Date().toLocaleDateString("he-IL", { day: "numeric", month: "numeric" });
  const DO = {
    close: () => shut(), retry: () => { alive = false; end(); open(host, x); },
    tab: (v) => { tab = v; draw(); facts(); }, slot: (v) => { slot = v; draw(); if (eye === "cloth") aim(); },
    look: (v) => { const l = [...W.looks, ...mine].find((o) => o.id === v); look.wear = fresh(l.wear); if (l.shape) look.shape = fresh(l.shape); if (l.tint) look.tint = l.tint; if (scene) lights(); again(0); keep(); draw(); },
    keep: () => { const l = { id: `m${Date.now().toString(36)}`, name: `${L("המראה שלי", "My look")} ${mine.length + 1} · ${today()}`, wear: fresh(look.wear), shape: fresh(look.shape), tint: look.tint }; x.save({ keep: l }).then(() => { mine.push(l); x.toast(L("המראה נשמר. הוא מחכה בשורה «מראה שלם»", "The look is kept, in the row «A whole look»")); draw(); }); },
    cut: (v) => { if (!v) delete look.wear[slot]; else { const was = look.wear[slot] || {}; look.wear[slot] = { fabric: "cotton", dye: "ecru", fit: 0.4, length: 0.55, sleeve: 0.6, ...was, cut: v }; } again(0); keep(); draw(); },
    fabric: (v) => { const w = look.wear[slot]; w.fabric = v; cloth(); keep(); draw(); }, dye: (v) => { look.wear[slot].dye = v; cloth(); keep(); draw(); },
    build: (v) => { look.shape = fresh(by(W.builds, v).shape); again(0); keep(); draw(); }, tint: (v) => { look.tint = v; if (scene) lights(); keep(); draw(); },
    light: (v) => { look.air.light = v; if (scene) lights(); keep(); draw(); }, gust: () => { gust = 1.4; }, engine: (v) => { forced = v; slow = 0; if (engine && engine.name !== v) motor(v).then(dress).then(draw).catch(broke); },
    eye: (v) => { eye = v; if (camera) aim(); }, spin: () => { spin = !spin; q('[data-st="spin"]').setAttribute("aria-pressed", spin); },
    try: (v) => { const b = q("[data-say]"); if (b) b.value = v; speak(v); draw(); }, fingers: (v) => { fingers.stay = v === "auto" ? "" : v; if (mover) { mover.held = fingers.stay ? HELD[v] : null; if (fingers.stay) { pick = ""; mover.rest(); } } draw(); }, move: (v) => { pick = pick === v ? "" : v; if (mover) { if (pick) mover.hold(v); else mover.rest(); } draw(); },
    version: (v) => { x.save({ use: { [pick]: +v } }).then(() => { mover.use = x.cfg().use; mover.hold(pick, +v); draw(); }); }, better: () => leave(() => x.ask(L(`עזריה בגוף: לדייק את התנועה «${x.names[pick][0]}», לפי ההליך, כגרסה חדשה. מה לשנות: `, `Azaria's body: refine the movement “${x.names[pick][1]}”, by the procedure, as a new version. What to change: `))),
    newmove: () => leave(() => x.ask(L("עזריה בגוף: תנועה חדשה, לפי ההליך. מה הוא עושה, ועל אילו מילים: ", "Azaria's body: a new movement, by the procedure. What he does, and on which words: "))), idea: () => leave(() => x.ask(L("הסטודיו של עזריה בגוף (apps/azaria/web/studio): מה להוסיף או לשנות: ", "The studio of Azaria's body (apps/azaria/web/studio): what to add or change: "))),
  };
  function cloth() { const w = look.wear[slot], o = worn[slot], f = by(W.fabrics, w.fabric); if (!o || !o.it) return; o.f = f; o.skinOf.wear(f, dyeOf(THREE, W.dyes, w.dye), f.undyed ? dyeOf(THREE, W.dyes, f.undyed) : null); engine.fabric(o.it, f); }
  root.addEventListener("click", (e) => { const b = e.target.closest("[data-st]"); if (!b) return; const v = b.dataset.st, i = v.indexOf(":"), k = i < 0 ? v : v.slice(0, i); if (DO[k]) DO[k](i < 0 ? "" : v.slice(i + 1)); });
  let typing = 0; root.addEventListener("input", (e) => {
    const t = e.target; if (t.dataset.say !== undefined) { clearTimeout(typing); typing = setTimeout(() => speak(t.value), 240); return; } const k = t.dataset.sl; if (!k) return; const v = +t.value, tell = (s) => { put(`[data-said="${k}"]`, s); t.setAttribute("aria-valuetext", s); };
    if (k.startsWith("shape.")) { const n = k.slice(6); if (v === W.shape[n].def) delete look.shape[n]; else look.shape[n] = v; tell(shapeSaid(n, v)); again(); keep(); } else if (k.startsWith("dial.")) { look.wear[slot][k.slice(5)] = v; tell(dialSaid(v)); again(); keep(); }
    else if (k === "wind" || k === "from") { look.air[k] = v; tell(k === "wind" ? dialSaid(v) : `${v}°`); if (engine) wind(); keep(); } else if (k === "pace") { if (mover) mover.pace = v; tell(v ? `${Math.round(v * 100)}%` : L("עומד", "Stands")); } else if (k === "base") { if (mover) mover.base = v; tell(`${v} ${L("בדקה", "a minute")}`); clearTimeout(typing); typing = setTimeout(() => x.save({ base: v }), 500); }
  });
  const esc_ = (e) => { if (e.key === "Escape") { e.stopImmediatePropagation(); e.preventDefault(); shut(); } }; addEventListener("keydown", esc_, true);

  function end() { alive = false; cancelAnimationFrame(raf); clearTimeout(busy); watch.disconnect(); removeEventListener("keydown", esc_, true); if (worker) worker.terminate(); try { if (engine) engine.dispose(); if (controls) controls.dispose(); if (renderer) renderer.dispose(); } catch (e) { globalThis.console.warn("[studio]", e); } }
  function shut() { if (closing) return; closing = true; if (keeping) store(); end(); host.innerHTML = ""; x.left(); }
  function leave(then) { shut(); then(); }
  draw(); begin().catch(broke);
  return { shut, look: () => look, state: () => ({ engine: engine && engine.name, fps, cutMs, points: Object.fromEntries(Object.entries(worn).map(([s, w]) => [s, w.cutOut.positions.length / 3])), move: mover && mover.cur && mover.cur.id, saved }), engine: () => engine, mover: () => mover, worn: () => worn, view: () => ({ camera, controls }) };
}
