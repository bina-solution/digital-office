"use strict";
// The recipes screen: on a phone one thing at a time (list, form, progress, result); from 1000px all of it side by side,
// and ComfyUI's own node editor in the middle. Paths are relative: the console serves the app under /a/comfyui/.
const ICON = {
  box: '<path d="M4 8l8-4 8 4v8l-8 4-8-4z"/><path d="M4 8l8 4 8-4M12 12v8"/>',
  up: '<path d="M4 20h6M4 20v-6M4 20l7-7M20 4h-6M20 4v6M20 4l-7 7"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 20c1-4 4-6 8-6s7 2 8 6"/>',
  film: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M10 9l5 3-5 3z"/>',
  note: '<path d="M9 18V6l10-2v12"/><circle cx="6.500" cy="18" r="2.500"/><circle cx="16.500" cy="16" r="2.500"/>',
  cam: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.500"/>',
  back: '<path d="M9 5l7 7-7 7"/>'};
const svg = k => `<svg viewBox="0 0 24 24" aria-hidden="true">${ICON[k] || ""}</svg>`;
const esc = t => String(t).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const $ = id => document.getElementById(id);
const wide = matchMedia("(min-width:1000px)");
const S = {recipes: [], waiting: [], images: [], rec: null, scr: "list", opts: {}, file: null, thumb: "", job: null, bad: "", view: "result", editor: false};
const rec = () => S.recipes.find(r => r.id === S.rec);
const STEPS = [["waiting", "ממתין בתור"], ["starting", "מעלה את המנוע"], ["running", "עובד על התמונה"], ["done", "שומר בקבצים"]];

async function get(url, opt) {
  const r = await fetch(url, opt);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || "ComfyUI לא ענה כרגע. אפשר לנסות שוב בעוד רגע.");
  return d;
}

const row = (r, off) => {
  const inner = `<span class="ic">${svg(r.icon)}</span><span><b>${esc(r.title)}</b><span class="d">${esc(r.text)}</span></span>`;
  return off ? `<div class="card rec off">${inner}</div>`
    : `<button class="card rec" data-rec="${r.id}" ${r.id === S.rec && wide.matches ? 'aria-current="true"' : ""}>${inner}</button>`;
};
const gallery = () => S.images.length ? `<h2>מה כבר נוצר</h2><div class="gal">${S.images.slice(0, 12).map(i =>
  `<a href="${i.url}" target="_blank" rel="noopener"><img src="${i.url}?w=320" alt="תמונה שנוצרה" loading="lazy"></a>`).join("")}</div>` : "";
const list = () => `<div class="top"><h1>ComfyUI</h1></div><p class="muted sm">בוחרים מתכון, נותנים תמונה ומקבלים תוצאה. הכול רץ אצלנו.</p>
  <div class="list">${S.recipes.map(r => row(r)).join("")}</div>
  <h2>מחכים למחשב עם כרטיס מסך חזק</h2><div class="list">${S.waiting.map(r => row(r, true)).join("")}</div>${gallery()}`;
const head = t => `<div class="top"><button class="back" data-home aria-label="חזרה לרשימה">${svg("back")}</button><h1>${esc(t)}</h1></div>`;
const form = () => {
  const r = rec();
  return `${head(r.title)}<label class="card drop" id="drop"><input type="file" id="file" accept="image/*">
    ${S.thumb ? `<img src="${S.thumb}" alt="התמונה שנבחרה" data-mine>` : `<span class="none">${svg("cam")}</span>`}
    <span><h2>${S.file ? "התמונה שלך" : "לבחור תמונה"}</h2><span class="muted sm">${S.file ? "אפשר להחליף בלחיצה" : "מהמצלמה או מהגלריה"}</span></span></label>
    ${r.options.map(o => `<div class="opt"><h2>${esc(o.title)}</h2><div class="chips">${o.choices.map(c =>
      `<button data-opt="${o.id}" data-val="${c[0]}" aria-pressed="${S.opts[o.id] === c[0]}">${esc(c[1])}</button>`).join("")}</div></div>`).join("")}
    ${S.bad ? `<p class="say bad" role="alert">${esc(S.bad)}</p>` : ""}
    <button class="btn main" data-run ${S.file ? "" : "disabled"}>להריץ</button>`;
};
const progress = () => {
  const at = STEPS.findIndex(s => s[0] === S.job.state);
  const secs = Math.max(0, Math.round(Date.now() / 1000 - S.job.at));
  return `${head(rec().title)}<div class="card steps">${STEPS.map((s, i) => `<div class="${i < at ? "done" : i === at ? "run" : ""}"><i class="dot"></i>${s[1]}</div>`).join("")}</div>
    <p class="muted sm" role="status">${secs === 1 ? "שנייה אחת" : `${secs} שניות`}. אפשר לצאת, התוצאה תישמר.</p>`;
};
const facts = j => `${j.size[0]}×${j.size[1]} פיקסלים · ${Math.round(j.seconds)} שניות${j.drive && j.drive.ok ? " · נשמר בקבצים, בתיקייה «ציור»" : ""}`;
const picture = j => `<img class="pic ${j.options.ground === "none" ? "see" : ""}" src="${j.url}?w=900" alt="${esc(rec().title)}: התוצאה"><p class="muted sm">${facts(j)}</p>`;
const result = () => `${head("מוכן")}${wide.matches ? `<p class="muted sm">${facts(S.job)}</p>` : picture(S.job)}
  <a class="btn main" href="${S.job.url}" download="${esc(S.job.id)}.png">להוריד בגודל מלא</a>
  <div class="two"><button class="btn" data-again>לשנות משהו</button><button class="btn" data-home>מתכון אחר</button></div>`;

const work = () => S.scr === "run" ? progress() : S.scr === "done" ? result() : form();
function draw() {
  if (!wide.matches) { $("side").innerHTML = S.scr === "list" ? list() : work(); $("side").hidden = false; $("work").hidden = true; return; }
  if (!S.rec && S.recipes.length) pick(S.recipes[0].id);
  $("work").hidden = false;
  $("side").innerHTML = list();
  $("work").innerHTML = S.rec ? work() : "";
  $("name").textContent = S.rec ? rec().title : "";
  for (const b of document.querySelectorAll("[data-view]")) b.setAttribute("aria-pressed", b.dataset.view === S.view);
  if (S.view === "graph") { if (!$("editor") && !S.editor) openEditor(); return; }
  $("view").innerHTML = `<div class="one">${S.scr === "done" ? picture(S.job) : S.thumb ? `<img class="pic" src="${S.thumb}" alt="התמונה שנבחרה" data-mine>`
    : '<p class="muted">כאן תופיע התוצאה.</p>'}</div>`;
}
function pick(id) { S.rec = id; S.bad = ""; S.opts = Object.fromEntries(rec().options.map(o => [o.id, o.default])); }

// ComfyUI's editor, in our own page: the engine first (it rests when nobody uses it), then the recipe's graph into it
async function openEditor() {
  S.editor = true;
  $("view").innerHTML = '<p class="say" role="status">מעלה את ComfyUI. זה לוקח עד חצי דקה.</p>';
  try {
    await get("api/wake", {method: "POST"});
    if (S.view !== "graph") return;
    $("view").style.padding = "0";
    $("view").innerHTML = '<iframe id="editor" title="התרשים של ComfyUI" src="graph/"></iframe>';
    $("editor").addEventListener("load", () => {
      for (const kind of ["pointerdown", "keydown", "wheel"]) $("editor").contentWindow.addEventListener(kind, wakeByHand, {capture: true, passive: true});
    });
    await intoEditor();
  } catch (e) { if (S.view === "graph") $("view").innerHTML = `<p class="say bad" role="alert">${esc(e.message)}</p>`; }
  finally { S.editor = false; }
}
// Left to right by who feeds whom, so the picture's way through the graph is read in one look.
function layOut(g, graph) {
  const depth = id => Math.max(0, ...Object.values(g[id].inputs).filter(Array.isArray).map(v => depth(v[0]) + 1));
  const next = {};
  for (const id of Object.keys(g)) {
    const n = graph.getNodeById(id) || graph.getNodeById(+id);
    if (!n) continue;
    const col = depth(id), y = next[col] || 0;
    n.pos = [col * 330, y];
    next[col] = y + (g[id].class_type === "LoadImage" ? 380 : n.size[1] + 70);
  }
  graph.setDirtyCanvas(true, true);
}
// The engine rests after five idle minutes, an open tab or not. A press in the editor wakes it, and ComfyUI's page finds it
// again by itself; while somebody works, the same press says so once a minute.
let woke = 0;
function wakeByHand() { if (Date.now() - woke > 60000) { woke = Date.now(); fetch("api/wake", {method: "POST"}).catch(() => 0); } }
async function intoEditor() {
  const q = new URLSearchParams(S.opts);
  if (S.file) {                                                    // the person's own picture in the graph, not the sample
    const body = new FormData();
    body.set("image", S.file, `mine-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}.${(S.file.name.match(/\.(\w{2,5})$/) || [0, "png"])[1]}`);
    const up = await get("graph/api/upload/image", {method: "POST", body}).catch(() => null);
    const im = new Image(); im.src = S.thumb; await im.decode().catch(() => 0);
    if (up && im.naturalWidth) { q.set("image", up.name); q.set("width", im.naturalWidth); q.set("height", im.naturalHeight); }
  }
  const g = await get(`api/recipes/${S.rec}/graph?${q}`);
  for (let i = 0; i < 120; i++) {
    const w = $("editor") && $("editor").contentWindow;
    if (!w) return;
    if (w.app && w.app.graph && w.app.loadApiJson && w.app.extensionManager) {
      await new Promise(r => setTimeout(r, 1200));                 // its own first graph is drawn before ours replaces it
      // made of ITS page's arrays: loadApiJson tells a link by «instanceof Array», and ours are another page's
      await w.app.loadApiJson(w.JSON.parse(JSON.stringify(g)), rec().title);
      layOut(g, w.app.graph);
      await w.app.extensionManager.command.execute("Comfy.Canvas.FitView");
      return;
    }
    await new Promise(r => setTimeout(r, 500));
  }
}

function take(file) {
  if (!file) return;
  if (S.thumb) URL.revokeObjectURL(S.thumb);
  S.file = file; S.thumb = URL.createObjectURL(file); S.bad = ""; S.scr = "form"; S.view = "result"; draw();
}
let timer;
async function follow() {
  clearTimeout(timer);
  try { S.job = await get(`api/jobs/${S.job.id}`); }
  catch (e) { S.scr = "form"; S.bad = e.message; draw(); return; }
  if (S.job.state === "done") { S.scr = "done"; S.view = "result"; draw(); images(); return; }
  if (S.job.state === "failed") { S.scr = "form"; S.bad = "זה לא הצליח הפעם. אפשר לנסות שוב, או תמונה קטנה יותר."; draw(); return; }
  if (S.scr === "run") draw();
  timer = setTimeout(follow, 1000);
}
async function run() {
  const body = new FormData();
  body.set("recipe", S.rec);
  for (const [k, v] of Object.entries(S.opts)) body.set(k, v);
  body.set("image", S.file);
  S.bad = "";
  try { S.job = await get("api/run", {method: "POST", body}); }
  catch (e) { S.bad = e.message; draw(); return; }
  S.scr = "run"; draw(); follow();
}
async function images() { try { S.images = (await get("api/images")).images; if (S.scr === "list" || wide.matches) draw(); } catch (e) { void e; } }

document.addEventListener("click", e => {
  const b = e.target.closest("button"); if (!b) return;
  const d = b.dataset;
  if (d.rec) { pick(d.rec); S.scr = "form"; if (S.view === "graph" && $("editor")) intoEditor(); }
  else if (d.opt) S.opts[d.opt] = d.val;
  else if (d.view) { S.view = d.view; if (d.view === "result") $("view").style.padding = ""; }
  else if ("run" in d) { b.disabled = true; run(); return; }
  else if ("home" in d) { S.scr = wide.matches ? "form" : "list"; S.file = null; S.thumb = ""; }
  else if ("again" in d) S.scr = "form";
  else return;
  draw(); if (d.rec || "home" in d) scrollTo(0, 0);
});
document.addEventListener("change", e => { if (e.target.id === "file") take(e.target.files[0]); });
document.addEventListener("error", e => {                           // a file no browser draws: the camera's mark, not a torn picture
  if (e.target.dataset && "mine" in e.target.dataset) e.target.outerHTML = `<span class="none">${svg("cam")}</span>`;
}, true);
document.addEventListener("dragover", e => { e.preventDefault(); if ($("drop")) $("drop").classList.add("over"); });
document.addEventListener("dragleave", () => { if ($("drop")) $("drop").classList.remove("over"); });
document.addEventListener("drop", e => { e.preventDefault(); if (S.rec) take([...e.dataTransfer.files].find(f => f.type.startsWith("image/"))); });
wide.addEventListener("change", draw);
(async () => {
  try { Object.assign(S, await get("api/recipes")); draw(); images(); }
  catch (e) { $("side").innerHTML = `<h1>ComfyUI</h1><p class="say bad" role="alert">${esc(e.message)}</p>`; }
})();
