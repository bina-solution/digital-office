/* «ציור» — one form for both acts: with no picture it draws from words, with pictures it edits the first of them by an
   instruction (DGO-3811). A drawing is minutes, so the screen never leans on one long request: it asks, and then
   follows /api/status. A door on the way that cuts the request, or a person who leaves and comes back, loses nothing.
   Which of the DGO's own pictures are being edited is in the address (?edit=<file>&edit=<file>); a picture from the
   person's own device has no address and is not. Every address here is relative: the app is served under a mount. */
const $ = (id) => document.getElementById(id);
const FILE = /^[\w-]+\.png$/;
let pics = [];          // what is edited: {file} — one of this app's pictures — or {blob, url}; the first is the one that changes
let recent = [];        // /api/images
let maxRefs = 10;
let mine = null;        // the drawing this page ordered, until it ends
let result = null, source = null;   // what the frame shows: the finished picture's file, and what it was made from
let since = 0;          // when the drawing now running began (this clock's), 0 when none runs
let blocked = false, own = "", around = "", timer = 0;   // the line: what this page said of its own act, then what the poll says is around it

const at = (file, w) => "images/" + encodeURIComponent(file) + (w ? "?w=" + w : "");
const src = (p, w) => (p.file ? at(p.file, w) : p.url);
const same = (a, b) => (a.file ? a.file === b.file : a === b);
const clock = (s) => Math.floor(s / 60) + ":" + String(Math.floor(s % 60)).padStart(2, "0");

function el(tag, props, ...kids) {
  const e = Object.assign(document.createElement(tag), props || {});
  e.append(...kids);
  return e;
}
function say(text) { $("status").textContent = own = text; around = ""; }
const upTo = () => "אפשר לצרף עד " + (maxRefs === 1 ? "תמונה אחת" : maxRefs + " תמונות") + ".";

/* ── the address ── */
function fromAddress() {
  const files = new URL(location.href).searchParams.getAll("edit").filter((f) => FILE.test(f));
  const own = pics.filter((p) => !p.file);
  const named = [...new Set(files)].map((file) => ({ file }));
  // the first is the one that changes: a step back never moves that from the person's own picture to another
  pics = (pics[0] && !pics[0].file ? own.concat(named) : named.concat(own)).slice(0, maxRefs);
  render();
}
function toAddress() {
  const u = new URL(location.href);
  u.searchParams.delete("edit");
  pics.forEach((p) => { if (p.file) u.searchParams.append("edit", p.file); });
  if (u.href !== location.href) history.pushState(null, "", u.href);
}

/* ── the pictures that join the request ── */
function toggle(p) {
  const had = pics.findIndex((x) => same(x, p));
  if (had >= 0) pics.splice(had, 1);
  else if (pics.length < maxRefs) {
    pics.push(p);
    if (!since) { show(p, true); $("after").hidden = true; }   // seen large, and one press opens it whole
  } else { say(upTo()); return; }
  toAddress(); render();
}
function render() {
  const edit = pics.length > 0;
  const tiles = pics.map((p, i) => {
    const x = el("button", { type: "button", className: "x", onclick: () => toggle(p) }, el("i", { textContent: "×" }));
    x.setAttribute("aria-label", i ? "להסיר את תמונת הדוגמה" : "להסיר את התמונה שתשתנה");
    const look = el("a", { href: src(p), target: "_blank", rel: "noopener", title: "לפתוח בגדול" },
      el("img", { src: src(p, 320), alt: "" }));
    return el("div", { className: "pic" + (i ? "" : " main") }, look, x,
      el("span", { textContent: i ? "דוגמה" : "זו תשתנה" }));
  });
  if (pics.length < maxRefs) {
    tiles.push(el("button", { type: "button", className: "add", onclick: () => $("file").click(),
      textContent: edit ? "+ תמונה לדוגמה" : "+ תמונה לעריכה" }));
  }
  $("pics").replaceChildren(...tiles);
  $("promptLabel").textContent = edit ? "מה לשנות, ומה להשאיר" : "מה לצייר";
  $("prompt").placeholder = edit ? "להפוך את התפוח לירוק, ולהשאיר את העלה, השולחן והאור"
    : "בית אבן קטן על גבעה בגליל בשעת בין הערביים, אור זהוב, צילום ריאלי";
  // an edit keeps the picture's own shape unless a size is asked; a drawing has no picture to be like
  $("same").hidden = $("same").disabled = !edit;
  if (edit && !render.was) $("size").value = "0";
  if (!edit && $("size").value === "0") $("size").value = "512";
  render.was = edit;
  $("go").textContent = edit ? "שנה" : "צייר";
  gallery();
}
function gallery() {
  $("gallery").replaceChildren(...recent.map((i) => {
    const p = { file: i.file };
    const b = el("button", { type: "button", title: i.prompt || "", onclick: () => toggle(p) },
      el("img", { src: at(i.file, 320), alt: "", loading: "lazy" }));
    b.setAttribute("aria-pressed", String(pics.some((x) => same(x, p))));
    b.setAttribute("aria-label", "להוסיף לעריכה: " + (i.prompt || i.file));
    return b;
  }));
}
$("file").addEventListener("change", () => {
  const all = [...$("file").files].filter((f) => f.type.startsWith("image/"));
  const room = maxRefs - pics.length;
  all.slice(0, room).forEach((blob) => pics.push({ blob, url: URL.createObjectURL(blob) }));
  $("file").value = "";
  if (all.length > room) say(upTo() + " השאר לא צורפו.");
  render();
});

/* ── the picture that came out ── */
function show(p, link) {
  const img = el("img", { src: src(p), alt: "" });
  $("frame").replaceChildren(link ? el("a", { href: src(p), target: "_blank", rel: "noopener" }, img) : img);
}
function done(file, from) {
  result = { file }; source = from || null;
  show(result, true);
  $("after").hidden = false;
  $("compare").hidden = !source;
  $("compare").setAttribute("aria-pressed", "false");
  $("compare").textContent = "להראות את המקור";
}
$("compare").addEventListener("click", () => {
  const on = $("compare").getAttribute("aria-pressed") !== "true";
  $("compare").setAttribute("aria-pressed", String(on));
  $("compare").textContent = on ? "להראות את התוצאה" : "להראות את המקור";
  show(on ? source : result, !on);
});
$("again").addEventListener("click", () => {
  pics = [result]; $("prompt").value = "";
  toAddress(); render();
  $("ask").scrollIntoView({ block: "start" });
  $("prompt").focus({ preventScroll: true });
});

/* ── asking, and following ── */
function tick() {
  if (!since) return;
  $("status").replaceChildren((mine && mine.source ? "משנה את התמונה" : "מצייר") + "… זה לוקח דקות, ואפשר לצאת ולחזור · ",
    el("b", { textContent: clock((Date.now() - since) / 1000) }));
}
function running(from) {
  if (!since) timer = setInterval(tick, 1000);
  since = from; own = around = "";
  tick();
}
function stopped() { clearInterval(timer); since = 0; }
function buttons() { $("go").disabled = !!mine || blocked; }

async function readStatus() {
  const r = await fetch("api/status", { cache: "no-store" });
  if (!r.ok) throw new Error("no status");              // never shown: loadStatus keeps what is on the screen
  return r.json();
}
async function loadStatus() {
  let s;
  try { s = await readStatus(); } catch (e) {            // unreachable for a moment: what is on the screen stays
    if (mine && mine.cut && ++mine.silent > 11) fail("היישום לא עונה. אם הציור הצליח, הוא יופיע ב«התמונות האחרונות».");
    return;
  }
  maxRefs = s.max_refs || maxRefs;
  // where it draws, as the engine found it: the GPU's own name, or the processor (never a sentence written ahead)
  $("device").textContent = s.gpu ? " על הכרטיס הגרפי, " + String(s.gpu.description || "").replace(/\s*\([^()]*\)$/, "")
                                  : " על המעבד";
  if (s.last && s.last.ok) {
    $("meta").textContent = "התמונה האחרונה: " + clock(s.last.seconds) + " דקות · " +
      (s.count === 1 ? "תמונה אחת" : s.count + " תמונות") + " בלשכה";
  }
  if (mine) { follow(s); return; }
  // a drawing ordered elsewhere (Azaria, the CLI, this page before it was left) or another app holding the card: said,
  // and the button waits. It is said after the page's own last line, and only it is cleared. A hold of 0.0 GiB is a
  // hold too: the server refuses on «not None», and so does this.
  const held = s.card ? s.card.held_by_another : null;
  const missing = (s.weights || []).filter((w) => !w.present).map((w) => w.file).join(", ");
  blocked = !s.ready || !!s.busy || held != null;
  const line = !s.ready ? "המשקולות עדיין יורדות: " + (missing || "—") + ". הציור ייפתח כשהן כאן."
    : s.busy ? "מצייר עכשיו" + (s.drawing ? ": «" + s.drawing.prompt + "»" : "") + ". אפשר לבקש ציור נוסף כשהוא נגמר."
    : held != null ? "הכרטיס הגרפי תפוס כרגע ביישום אחר (" + held + " GiB). נסו שוב בעוד כמה דקות." : "";
  if (line !== around) {
    around = line;
    $("status").textContent = [own, line].filter(Boolean).join(" ");
    if (!line) loadGallery();
  }
  buttons();
}
/* The page's own drawing, read off the status by the mark it was sent with (`order`): another's drawing — Azaria's, the
   CLI's — is never taken for it. Neither running nor finished on two looks, after it was seen or its request was cut:
   it is over, and the line says where the picture would be. */
function follow(s) {
  mine.silent = 0;
  if (s.last && s.last.order === mine.order) { finish(s.last); return; }
  if (s.busy && s.drawing && s.drawing.order === mine.order) { mine.seen = true; mine.idle = 0; return; }
  if ((mine.seen || mine.cut) && ++mine.idle > 1) {
    fail(mine.seen ? "הציור כבר לא רץ. אם הוא הצליח, הוא ב«התמונות האחרונות»." : "הבקשה לא הגיעה ליישום. אפשר ללחוץ שוב.");
    loadGallery();
  }
}
function finish(last) {
  if (!mine) return;
  const from = mine.source;
  stopped(); mine = null; blocked = false; buttons();
  if (last.ok === false || !last.file) { say(STOPPED); return; }
  say("מוכן. לקח " + clock(last.seconds) + " דקות.");
  done(last.file, from);
  loadGallery();
}
function fail(why) {
  if (!mine) return;
  stopped(); mine = null; blocked = false; buttons();
  say(why);
}
const STOPPED = "הציור נעצר בלי תמונה. אפשר לנסות שוב.";
const BUSY = "היישום מצייר עכשיו משהו אחר, או שהכרטיס הגרפי תפוס. נסו שוב בעוד כמה דקות.";

$("ask").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if (mine) return;
  // all that is asked is read here, before anything is awaited: a press while it goes out changes the next one
  const prompt = $("prompt").value.trim(), using = pics.slice(), steps = Number($("steps").value);
  const size = Number($("size").value), seed = $("seed").value.trim() === "" ? -1 : Number($("seed").value);
  if (prompt.length < 2) { say(using.length ? "כתבו מה לשנות בתמונה." : "כתבו מה לצייר."); return; }
  const ask = mine = { order: Date.now().toString(36) + Math.random().toString(36).slice(2, 10), source: using[0] || null,
                       seen: false, cut: false, idle: 0, silent: 0 };
  buttons(); running(Date.now());
  let r = null, d = null;
  try {
    if (using.length) {
      const form = new FormData();
      for (const [k, v] of Object.entries({ prompt, steps, seed, order: ask.order })) form.append(k, String(v));
      if (size) { form.append("width", String(size)); form.append("height", String(size)); }
      for (const p of using) {
        const blob = p.blob || await fetch(at(p.file)).then((x) => {
          if (!x.ok) throw Object.assign(new Error(), { gone: true });
          return x.blob();
        });
        form.append("images", blob, p.file || p.blob.name || "image");
      }
      r = await fetch("api/edit", { method: "POST", body: form });
    } else {
      r = await fetch("api/generate", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt, width: size, height: size, steps, seed, order: ask.order }) });
    }
    d = await r.json().catch(() => null);
  } catch (e) {
    if (e.gone) { if (mine === ask) fail("אחת התמונות כבר לא כאן. הסירו אותה ונסו שוב."); return; }
  }
  if (mine !== ask) return;                           // the status said how it ended before the answer came
  const said = d && d.detail;
  if (r && r.ok && d && d.file) finish({ ok: true, file: d.file, seconds: d.seconds });
  else if (r && r.status === 413) fail("התמונות גדולות מדי לשליחה. נסו תמונה קטנה יותר.");
  else if (r && r.status === 409 && said) fail(BUSY);
  else if (r && r.status === 422 && said) fail("היישום לא קיבל את הבקשה: " + (typeof said === "string" ? said : "בדקו את השדות") + ".");
  else if (r && r.status === 500 && said && said.error) fail(STOPPED);
  else { ask.cut = true; loadStatus(); }              // a door on the way closed: the drawing goes on, the status tells
});

async function loadGallery() {
  try {
    const r = await fetch("api/images", { cache: "no-store" });
    if (!r.ok) return;
    recent = (await r.json()).images || [];
    gallery();
  } catch (e) { /* the pictures that are shown stay */ }
}

window.addEventListener("popstate", fromAddress);
fromAddress(); loadStatus(); loadGallery();
// again and again: a drawing Azaria ordered, the card taken by another app, or this page's own drawing at its end
setInterval(() => { if (!document.hidden) loadStatus(); }, 10000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) loadStatus(); });
