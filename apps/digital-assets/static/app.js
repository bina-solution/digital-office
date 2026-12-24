/* digital-assets — «זהות», the one place the business is defined (DGO-2048). Vanilla JS, relative URLs
 * only (the console serves the app at /a/digital-assets/ and injects the base).
 *
 * Routes (every screen is a URL; a drawer is `?slot=` / `?post=` / `?bp=` / `?ch=` on top of it):
 *   #/                 overview — the identity at a glance, the channels, what waits for a person's hand
 *                      (a password or a code in the office browser, a channel only a person can update)
 *   #/s/identity       identification slots, grouped      #/s/content   content slots
 *   #/media            the media timeline (phases → units), `#/media/gallery`, `#/media/posts`
 *   #/channels         where the business appears, and which account/site each one is
 *   #/blueprints       ready-made slot sets               #/activity    what changed, by whom
 *
 * The one flow the app is built around: a slot's drawer → add a version → "make active" → the PLAN
 * (every channel, what will happen there and why) → publish → each channel's delivery, live.
 */
'use strict';

/* ── the console bridge ──────────────────────────────────────────────────────────────────────
 * Inside the console this app lives at /a/<alias>/, and the shell's address bar carries the app's
 * inner route (#/m/<alias>/matrix?connect=x). The shell hands that route over as a PATH — the frame
 * loads /a/<alias>/matrix?connect=x — and mirrors whatever route the app reports (`bina:route`).
 * This app routes by hash, so a path on arrival becomes the hash, and every route is reported back
 * as a path: the console URL is always a deep link that reopens this exact screen. */
const MOUNT = (() => {
  try { const p = new URL(document.baseURI).pathname; return p.endsWith('/') ? p : p.replace(/[^/]*$/, ''); }
  catch (e) { return '/'; }
})();
(function adoptPathRoute() {
  const rest = location.pathname.startsWith(MOUNT) ? location.pathname.slice(MOUNT.length) : '';
  if ((rest && rest !== 'index.html') || location.search) {
    history.replaceState(null, '', MOUNT + '#/' + rest + location.search);
  }
})();
function reportRoute() {
  // NOTHING IS POSTED, AND THAT IS THE CHANGE (2026-10-13). The console mirrors the frame's own URL
  // by itself now (platform-base/console/static/app.js `watchFrameRoute`), and this app already
  // translates an arriving path into its own hash (`adoptPathRoute` above) — so what this function
  // used to send is exactly what the URL already holds. The call sites stay (they are where the route
  // is read), the message is gone, and the console's `bina:route` listener goes with it once every
  // sender is converted. THIS OFFICE DOES NOT RUN THIS APP: the deploy-and-measure step belongs to an
  // office that does (the source change is inert here — the app is disabled in platform.state.yaml).
  return;
}

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const S = { ov: null, route: '', query: {}, slotCache: {}, drawerKey: null };

// ONE IS SAID AS ONE (G86): a count of one is its own sentence — «1 ערוצים» is not Hebrew — and
// every other count is the number with the plural. The rule is written out in
// apps/mail/mailview/static/app.js.
const num = (n) => Number(n).toLocaleString(L('he-IL', 'en-US'));
const one = (n, single, many) => (Number(n) === 1 ? single : `${num(n)} ${many}`);

/* @bina-said:start */
// (in the office's language: the page's `L` from the bina-lang runtime when it has one, else the Hebrew — DGO-3313)
var binaSaid = (status) => ((L) => (!status ? L("אין תשובה מהשירות", "The service did not answer")
  : status < 300 ? L("התשובה אינה מה שהמסך ציפה לו — רענן את הדף", "The response wasn't what this page expected — refresh the page")
  : status === 401 ? L("הכניסה פגה — רענן את הדף", "Your sign-in expired — refresh the page")
  : status === 403 ? L("אין הרשאה לפעולה הזאת", "You don't have permission to do this")
  : status === 404 ? L("השירות לא מכיר את הבקשה הזאת", "The service doesn't recognize this request")
  : status > 501 && status < 505 ? L("השירות אינו זמין כרגע", "The service is not available right now")
  : status >= 500 ? L("השירות נתקל בשגיאה", "The service ran into an error")
  : L("הבקשה נדחתה", "The request was refused")))(
    (typeof window !== "undefined" && typeof window.L === "function") ? window.L : (he) => he);
// a request that could not even be sent answers like one that was refused, with status 0
var binaNoAnswer = () => ({ ok: false, status: 0, json: async () => ({}), text: async () => "" });
/* @bina-said:end */
/* @bina-ask:start */
var binaAsk, binaTell;
(function () {
  var doc = document;
  // the office's language (DGO-3313): the page's `L` from the bina-lang runtime when it has one, else the Hebrew
  function L(he, en) { try { return typeof window.L === "function" ? window.L(he, en) : he; } catch (e) { return he; } }
  var CSS = ".bask{position:fixed;inset:0;z-index:2147483000;display:grid;grid-template:minmax(0,1fr)/minmax(0,1fr);place-items:center;padding:16px;background:var(--scrim)}"
    + ".bask-card{display:flex;flex-direction:column;width:min(440px,100%);max-height:100%;overflow:auto;box-sizing:border-box;background:var(--surface);color:var(--ink);border:1px solid var(--line);border-radius:16px;padding:20px;box-shadow:var(--shadow-lg);font:14px/1.5 var(--font,system-ui,sans-serif);text-align:start;outline:0}"
    + ".bask-card h2{margin:0 0 8px;font-size:16px;font-weight:800;line-height:1.35}"
    + ".bask-read{overflow:auto}.bask-read:not(:empty){min-height:19px}"   // never squeezed to nothing: a line of it stays, and past that the card itself scrolls
    + ".bask-card p{margin:0 0 6px;font-size:13px;color:var(--muted)}"
    + ".bask-read p:last-child{margin:0}"
    + ".bask-facts{display:grid;grid-template-columns:auto 1fr;gap:4px 12px;margin:10px 0 0;padding:10px 12px;background:var(--surface-2);border:1px solid var(--line);border-radius:9px}"
    + ".bask-facts dt{color:var(--muted);font-size:11px;font-weight:600;line-height:1.7}"
    + ".bask-facts dd{margin:0;font-size:12.5px;font-weight:600;overflow-wrap:anywhere;unicode-bidi:plaintext;text-align:right}"
    + ".bask-card[dir=ltr] .bask-facts dd{text-align:left}"   // an English office's card (not `start`: with plaintext each value would pick its own side)
    + ".bask-field{display:grid;gap:5px;margin-top:10px;font-size:12px;font-weight:600;color:var(--muted)}"
    + ".bask-field input{font:inherit;font-size:13px;font-weight:400;height:36px;padding:0 10px;border:1px solid var(--line);border-radius:9px;background:var(--surface);color:var(--ink)}"
    + ".bask-said{margin-top:10px;padding:8px 12px;border-radius:9px;border-inline-start:4px solid var(--red);background:color-mix(in srgb,var(--red) 14%,var(--surface));font-size:12.5px;overflow-wrap:anywhere}"
    + ".bask-said:empty{display:none}"
    + ".bask-acts{display:flex;justify-content:flex-end;gap:8px;margin-top:16px}"
    + ".bask-btn{height:34px;padding:0 16px;border-radius:9px;border:1px solid var(--line);background:transparent;color:var(--ink);font:inherit;font-size:13px;font-weight:700;cursor:pointer}"
    + ".bask-btn.primary{background:var(--accent);border-color:transparent;color:var(--accent-ink)}"
    + ".bask-btn.danger{background:var(--red);border-color:transparent;color:var(--surface)}"
    + ".bask-btn:disabled{opacity:.5;cursor:default}"
    + ".bask-field input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}"
    + "@media (pointer:coarse){.bask-btn{height:44px}.bask-field input{height:44px}}"
    + "@media (max-height:399px){.bask{padding:8px}.bask-card{padding:12px}.bask-acts{margin-top:10px}}"   // the side menu's own short frame
    + "#bina-tell{position:fixed;inset-block-end:16px;inset-inline-start:16px;z-index:2147483001;display:grid;gap:8px;max-width:min(420px,calc(100vw - 32px))}"
    + "#bina-tell[data-at~=top]{inset-block-start:16px;inset-block-end:auto}#bina-tell[data-at~=end]{inset-inline-start:auto;inset-inline-end:16px}"   // where it covers nothing (place())
    + ".btell{--c:var(--ok);padding:10px 14px;border-radius:12px;background:color-mix(in srgb,var(--c) 14%,var(--surface));color:var(--ink);border:1px solid color-mix(in srgb,var(--c) 38%,var(--surface));border-inline-start:4px solid var(--c);font:13px/1.45 var(--font,system-ui,sans-serif);box-shadow:var(--shadow-lg);cursor:pointer;text-align:start}"
    + ".btell.warn{--c:var(--lime)}.btell.bad{--c:var(--red)}"   // --ok and --red, not the bare hues: they are the steps that are lifted on the dark ground
    + ".btell small{display:block;margin-top:2px;font-size:11.5px;color:var(--muted);overflow-wrap:anywhere;unicode-bidi:plaintext}"
    + ".btell button{margin-inline-start:12px;padding:0;border:0;background:none;font:inherit;font-weight:800;color:var(--blue);text-decoration:underline;cursor:pointer}";

  function el(tag, cls, text) {
    var n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function style() {
    if (doc.getElementById("bina-ask-css")) return;
    var s = el("style", "", CSS);
    s.id = "bina-ask-css";
    doc.head.appendChild(s);
  }

  binaAsk = function (q) {
    style();
    return new Promise(function (resolve) {
      var back = doc.activeElement, field = null, must = q.input && q.input.must;
      var scrim = el("div", "bask"), card = el("div", "bask-card"), read = el("div", "bask-read"), said = el("div", "bask-said");
      card.setAttribute("role", "alertdialog");
      card.setAttribute("aria-modal", "true");
      card.setAttribute("dir", (doc.documentElement && doc.documentElement.getAttribute("dir")) || "rtl");   // the page's
      card.setAttribute("tabindex", "-1");
      said.setAttribute("role", "alert");
      card.appendChild(el("h2", "", q.title));
      card.appendChild(read);
      String(q.body || "").split(/\n+/).forEach(function (line) { if (line.trim()) read.appendChild(el("p", "", line)); });
      if (q.facts && q.facts.length) {
        var dl = el("dl", "bask-facts");
        q.facts.forEach(function (f) { dl.appendChild(el("dt", "", f[0])); dl.appendChild(el("dd", "", f[1])); });
        read.appendChild(dl);
      }
      if (q.input) {
        var lab = el("label", "bask-field", q.input.label || "");
        field = el("input");
        field.value = q.input.value || "";
        if (q.input.dir) field.setAttribute("dir", q.input.dir);
        lab.appendChild(field);
        card.appendChild(lab);
      }
      var acts = el("div", "bask-acts"), no = el("button", "bask-btn", q.cancel || L("ביטול", "Cancel")),
          yes = el("button", "bask-btn " + (q.danger ? "danger" : "primary"), q.ok || L("אישור", "OK"));
      no.setAttribute("type", "button");
      yes.setAttribute("type", "button");
      acts.appendChild(no);
      acts.appendChild(yes);
      card.appendChild(said);
      card.appendChild(acts);
      scrim.appendChild(card);
      doc.body.appendChild(scrim);

      // (without case: a phone writes «Delete all» where the label shows «delete all»; Hebrew has none — a caller
      // whose service compares exactly sends its own word, not the typed one)
      function fit() { if (must) yes.disabled = field.value.trim().toLowerCase() !== String(must).toLowerCase(); }
      function home() { (field || (q.danger ? no : yes)).focus(); }
      function done(v) {
        doc.removeEventListener("keydown", key, true);
        scrim.remove();
        if (back && back.focus) back.focus();
        resolve(v);
      }
      function cancel() { if (!no.disabled) done(field ? null : false); }
      function agree() {
        if (yes.disabled) return;
        var v = field ? field.value : true;
        if (!q.run) return done(v);
        yes.disabled = no.disabled = true;                // in flight: busy, and there is nothing left to cancel
        yes.textContent = L("מבצע…", "Working…");
        said.textContent = "";
        card.focus();
        Promise.resolve(v).then(q.run).then(function () { done(v); }, function (e) {
          yes.textContent = q.ok || L("אישור", "OK");
          yes.disabled = no.disabled = false;
          fit();
          said.textContent = (e && e.message) || L("הפעולה נכשלה", "The action failed");
          home();
        });
      }
      function key(e) {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); cancel(); }
        else if (e.key === "Enter" && field && doc.activeElement === field) { e.preventDefault(); agree(); }
        else if (e.key === "Tab") {                       // the page behind is not reachable while asked
          var ring = [field, no, yes].filter(function (n) { return n && !n.disabled; });
          var i = ring.indexOf(doc.activeElement);
          e.preventDefault();
          if (ring.length) ring[(i + (e.shiftKey ? ring.length - 1 : 1)) % ring.length].focus();
        }
        else if (/^(Arrow|Page)(Up|Down)$/.test(e.key) && doc.activeElement !== field && read.scrollHeight > read.clientHeight) {
          e.preventDefault();                               // the focus lives on the buttons, outside what scrolls
          read.scrollTop += (/Up$/.test(e.key) ? -1 : 1) * (/^Page/.test(e.key) ? read.clientHeight : 40);
        }
      }
      yes.addEventListener("click", agree);
      no.addEventListener("click", cancel);
      scrim.addEventListener("mousedown", function (e) { if (e.target === scrim) cancel(); });
      if (field) field.addEventListener("input", fit);
      doc.addEventListener("keydown", key, true);
      fit();
      home();
    });
  };

  // The notice never sits on a control of the page (DGO-618): it keeps its corner while that covers nothing, and
  // otherwise takes the first corner that does — at every frame size, a desktop window of 380 x 260 included,
  // where the bottom corner is where a window keeps its buttons. With no corner free at its full width, the corners
  // again at two thirds and at half of it (a narrower notice fits over a title, beside a window's ✕); with none
  // free at all, the place that covers fewest.
  var CONTROLS = "button,a[href],input:not([type=hidden]),select,textarea,summary,[role=button],[tabindex]:not([tabindex='-1'])";
  function covered(box) {
    var b = box.getBoundingClientRect(), n = 0;
    if (b.width < 2 || b.height < 2) return 0;
    doc.querySelectorAll(CONTROLS).forEach(function (c) {
      var r = c.getBoundingClientRect();     // the cheap test first: on a screen of thousands of rows most are far away
      if (Math.min(b.right, r.right) - Math.max(b.left, r.left) <= 1 || Math.min(b.bottom, r.bottom) - Math.max(b.top, r.top) <= 1) return;
      // inside the notice, in a part of the page made inert (a window the page put over it), or not drawn: not a control here
      if (box.contains(c) || c.closest("[inert]") || (c.checkVisibility && !c.checkVisibility({ checkVisibilityCSS: true }))) return;
      n++;
    });
    return n;
  }
  function put(box, at, w) {
    if (at) box.setAttribute("data-at", at); else box.removeAttribute("data-at");
    box.style.maxWidth = w;
    // a top spot lets go of the bottom, written on the element: a page's own rule that lifts the notice off its bar
    // (`body:has(…) #bina-tell{inset-block-end:…}`) out-ranks the attribute, and the box stretched to the full height
    box.style.insetBlockEnd = at.indexOf("top") < 0 ? "" : "auto";
  }
  function place(box) {
    var best = null;
    ["", "min(280px,calc((100vw - 32px) * .66))", "min(210px,calc((100vw - 32px) * .5))"].some(function (w) {
      return ["", "end", "top", "top end"].some(function (at) {
        put(box, at, w);
        var n = covered(box);
        if (!best || n < best.n) best = { at: at, w: w, n: n };
        return n === 0;
      });
    });
    put(box, best.at, best.w);
  }
  var placing = 0;
  function replace() { var box = doc.getElementById("bina-tell"); if (box && box.firstChild) place(box); }
  window.addEventListener("resize", function () { clearTimeout(placing); placing = setTimeout(replace, 120); });

  // The third word is how long the notice stays (ms) — or what more it carries: { ms, more, act, stay }.
  //   more  the service's own sentence, on a line of its own under the notice's words
  //   act   [label, fn] — one way on from the notice (an undo, a refresh): pressing it runs fn and takes the notice down
  //   stay  no clock: the notice is there until it is pressed
  binaTell = function (text, kind, opt) {
    style();
    var o = opt && typeof opt === "object" ? opt : { ms: opt };
    var box = doc.getElementById("bina-tell");
    if (!box) { box = el("div"); box.id = "bina-tell"; doc.body.appendChild(box); }
    var n = el("div", "btell " + (kind || "ok"), text);
    n.setAttribute("role", kind === "bad" ? "alert" : "status");
    n.setAttribute("dir", "rtl");
    if (o.more) n.appendChild(el("small", "", o.more));
    if (o.act) {
      var go = el("button", "", o.act[0]);
      go.setAttribute("type", "button");
      go.addEventListener("click", function (e) { e.stopPropagation(); n.remove(); replace(); o.act[1](); });
      n.appendChild(go);
    }
    n.addEventListener("click", function () { n.remove(); replace(); });
    box.appendChild(n);
    place(box);
    if (!o.stay) setTimeout(function () { n.remove(); replace(); }, o.ms || (kind === "bad" ? 9000 : 5200));
    return n;
  };
})();
/* @bina-ask:end */
async function api(path, opts) {
  const o = Object.assign({ headers: { 'content-type': 'application/json' } }, opts || {});
  if (o.body instanceof FormData) delete o.headers;
  const r = await fetch(path, o).catch(binaNoAnswer);
  // a body that is not data is the sign-in page or the edge's own error page: named by its status
  let body = await r.json().catch(() => ({ error: binaSaid(r.status) })) || {};
  if (!r.ok && !body.error && !body.detail) body = Object.assign({}, body, { error: binaSaid(r.status) });
  return { ok: r.ok, status: r.status, body };
}
const post = (p, b) => api(p, { method: 'POST', body: JSON.stringify(b || {}) });
const put = (p, b) => api(p, { method: 'PUT', body: JSON.stringify(b || {}) });

/* ── icons (Feather, one path each) ────────────────────────────────────────────────────────── */
const ICONS = {
  home: 'M3 10.5 12 3l9 7.5V21a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z',
  id: 'M3 5h18v14H3zM7 9h4M7 13h6M15 10a2 2 0 1 0 4 0 2 2 0 0 0-4 0M14 16c.5-1.5 5.5-1.5 6 0',
  text: 'M4 7V4h16v3M9 20h6M12 4v16',
  image: 'M3 5h18v14H3zM8.5 10a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3M21 15l-5-5L5 19',
  share: 'M18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6M6 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6M18 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6M8.6 13.5l6.8 4M15.4 6.5l-6.8 4',
  layers: 'M12 2 2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5',
  activity: 'M3 12h4l2-5 4 10 2-5h6',
  plus: 'M12 5v14M5 12h14',
  check: 'M20 6 9 17l-5-5',
  x: 'M18 6 6 18M6 6l12 12',
  send: 'M22 2 11 13M22 2l-7 20-4-9-9-4z',
  upload: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12',
  link: 'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  refresh: 'M23 4v6h-6M1 20v-6h6M3.5 9a9 9 0 0 1 14.9-3.4L23 10M1 14l4.6 4.4A9 9 0 0 0 20.5 15',
  calendar: 'M3 4h18v18H3zM16 2v4M8 2v4M3 10h18',
  star: 'M12 2l3.1 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.8 21l1.2-6.8-5-4.9 6.9-1z',
  external: 'M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14 21 3',
  download: 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3',
  archive: 'M21 8v13H3V8M1 3h22v5H1zM10 12h4',
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16M21 21l-4.3-4.3',
};
const ic = (n) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONS[n] || ''}"/></svg>`;

/* ── the vocabulary: every enum the server sends has a Hebrew label here, the key in the title ── */
// …and its English beside it (DGO-3313): `L(he, en)` is the office's language, from the runtime in index.html's head
const SECTION_HE = { identity: L('זהות', 'Identity'), content: L('תוכן', 'Content'), media: L('מדיה', 'Media') };
const KIND_HE = { text: L('טקסט', 'Text'), richtext: L('טקסט ארוך', 'Long text'), image: L('תמונה', 'Image'), video: L('וידאו', 'Video'), animation: L('אנימציה', 'Animation'),
  file: L('קובץ', 'File'), document: L('מסמך', 'Document'), color: L('צבע', 'Color'), palette: L('פלטה', 'Palette'), link: L('קישור', 'Link'), handle: L('שם משתמש', 'Handle'),
  list: L('רשימה', 'List'), 'price-list': L('מחירון', 'Price list'), hours: L('שעות', 'Hours'), address: L('כתובת', 'Address'), phone: L('טלפון', 'Phone'), email: L('דוא״ל', 'Email'),
  set: L('סט מדיה', 'Media set'), page: L('עמוד', 'Page'), thread: L('שרשור', 'Thread'), email_msg: L('דוא״ל', 'Email'), livestream: L('שידור חי', 'Live stream') };
const FILE_KINDS = new Set(['image', 'video', 'animation', 'file', 'document']);
const STATE_HE = { planned: L('מתוכנן', 'Planned'), queued: L('בתור', 'Queued'), running: L('רץ', 'Running'), ok: L('בוצע', 'Done'),
  needs_owner: L('ממתין לך', 'Waiting for you'), failed: L('נכשל', 'Failed'), skipped: L('דולג', 'Skipped'), partial: L('חלקי', 'Partial'), done: L('הושלם', 'Completed') };
const STATE_CLS = { queued: '', running: 'run', ok: 'ok', done: 'ok', needs_owner: 'owner',
  failed: 'bad', partial: 'part', skipped: 'plain' };
const ACTION_HE = { push: L('אוטומטי', 'Automatic'), manual: L('ידני', 'Manual'), live: L('מיידי', 'Immediate'), skip: L('לא ישתנה', 'Will not change') };
const ACTION_CLS = { push: '', manual: 'owner', live: 'ok', skip: 'plain' };
const SOURCE_HE = { upload: L('הועלה', 'Uploaded'), agent: L('נוצר ע״י עזריה', 'Made by Azaria'), import: L('יובא', 'Imported'), url: L('מקישור', 'From a link') };
const KINDCH_HE = { social: L('רשת חברתית', 'Social network'), website: L('אתר', 'Website'), listing: L('רישום', 'Listing'), print: L('דפוס ומסמכים', 'Print and documents') };
const GROUP_HE = { logo: 'לוגו', name: 'שמות', names: 'שמות', legal: 'פרטים משפטיים', contact: 'יצירת קשר',
  hours: 'שעות פעילות', description: 'תיאורים', color: 'צבעים', theme: 'עיצוב', illustration: 'איור וסגנון',
  profile: 'פרופילים ברשתות', listing: 'רישומים ומדריכים', slug: 'מזהה', domain: 'דומיין', tagline: 'סלוגן',
  terminology: 'מונחים', 'opening-date': 'תאריך פתיחה', product: 'המוצר', handles: 'שמות משתמש', voice: 'קול וטון',
  press: 'עיתונות', people: 'אנשים', about: 'אודות', catalog: 'קטלוג ומחירים', faq: 'שאלות ותשובות',
  website: 'אתר', docs: 'מסמכים ותיעוד', reviews: 'ביקורות', gbp: 'פרופיל Google', newsletter: 'ניוזלטר',
  whatsapp: 'וואטסאפ', news: 'חדשות', vision: 'חזון', 'app-store': 'חנות היישומים', releases: 'גרסאות',
  community: 'קהילה', menu: 'תפריטים', kosher: 'כשרות', license: 'רישוי', signage: 'שילוט', table: 'שולחן',
  delivery: 'משלוחים', reservations: 'הזמנת מקומות', events: 'אירועים', specials: 'מנות היום',
  catering: 'קייטרינג', restaurant: 'המסעדה', links: 'קישורים', photo: 'צילומים', image: 'תמונות',
  video: 'וידאו', food: 'צילומי אוכל', inbox: 'לא משובץ', calendar: 'לוח שנה',
  library: 'ספריית התוכן', article: 'מאמרי עומק', project: 'כרטיסי פרויקטים', tutorial: 'מדריכים',
  comparison: 'השוואות וחלופות', directory: 'מפתחות', report: 'דוחות', post: 'פוסטים', glossary: 'מילון',
  bank: 'בנק',
  // the pages of the website blueprints (business-website, startup-website: each slot's `group:`), which stood as
  // «home», «footer», «pricing» … over «תוכן» (DGO-2101); tests/test_group_names.py fails on a group with no title
  home: 'דף הבית', footer: 'תחתית האתר', services: 'שירותים', pricing: 'מחירים', features: 'יכולות',
  projects: 'פרויקטים', apps: 'היישומים', demo: 'הדגמה', 'business-model': 'המודל העסקי',
  'how-we-work': 'איך אנחנו עובדים', careers: 'קריירה', privacy: 'פרטיות', terms: 'תנאי שימוש',
  accessibility: 'נגישות', 'not-found': 'עמוד לא נמצא', seo: 'חיפוש וקידום' };
// the same groups in English (DGO-3313); a group with no English row is said by its key, which is an English word
const GROUP_EN = { logo: 'Logo', name: 'Names', names: 'Names', legal: 'Legal details', contact: 'Contact',
  hours: 'Opening hours', description: 'Descriptions', color: 'Colors', theme: 'Design', illustration: 'Illustration and style',
  profile: 'Social profiles', listing: 'Listings and directories', slug: 'Identifier', domain: 'Domain', tagline: 'Tagline',
  terminology: 'Terms', 'opening-date': 'Opening date', product: 'The product', handles: 'Handles', voice: 'Voice and tone',
  press: 'Press', people: 'People', about: 'About', catalog: 'Catalog and prices', faq: 'Questions and answers',
  website: 'Website', docs: 'Documents and docs', reviews: 'Reviews', gbp: 'Google profile', newsletter: 'Newsletter',
  whatsapp: 'WhatsApp', news: 'News', vision: 'Vision', 'app-store': 'App store', releases: 'Releases',
  community: 'Community', menu: 'Menus', kosher: 'Kosher', license: 'Licensing', signage: 'Signage', table: 'Table',
  delivery: 'Delivery', reservations: 'Reservations', events: 'Events', specials: 'Daily specials',
  catering: 'Catering', restaurant: 'The restaurant', links: 'Links', photo: 'Photos', image: 'Images',
  video: 'Video', food: 'Food photos', inbox: 'Not placed', calendar: 'Calendar',
  library: 'Content library', article: 'In-depth articles', project: 'Project cards', tutorial: 'Guides',
  comparison: 'Comparisons and alternatives', directory: 'Directories', report: 'Reports', post: 'Posts', glossary: 'Glossary',
  bank: 'Bank', home: 'Home page', footer: 'Site footer', services: 'Services', pricing: 'Pricing', features: 'Features',
  projects: 'Projects', apps: 'The apps', demo: 'Demo', 'business-model': 'The business model',
  'how-we-work': 'How we work', careers: 'Careers', privacy: 'Privacy', terms: 'Terms of use',
  accessibility: 'Accessibility', 'not-found': 'Page not found', seo: 'Search and SEO' };
const grpHe = (g) => L(GROUP_HE[g] || g || 'כללי', GROUP_EN[g] || g || 'General');
// a label the server sends in both languages ({he, en}): the office's language first, the other one if it is missing
const lbl = (o) => (o && L(o.he || o.en, o.en || o.he)) || '';
// an English office (the runtime's own reading of the language)
const EN = ((window.BinaLang || {}).lang) === 'en';
// a slot's group in words: a media unit is in its plan's phase, which names itself (startup-tail: «טיזר», «יום ההשקה»)
const grpOf = (s) => lbl((s.plan || {}).phase_name) || grpHe(s.grp);
const fmtDate = (iso) => { if (!iso) return ''; const [y, m, d] = String(iso).split('-'); return `${d}.${m}.${String(y).slice(2)}`; };
const fmtAgo = (ts) => {
  if (!ts) return '';
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return L('עכשיו', 'now');
  if (s < 3600) return L(`לפני ${Math.round(s / 60)} דק׳`, `${Math.round(s / 60)} min ago`);
  if (s < 86400) return L(`לפני ${Math.round(s / 3600)} שע׳`, `${Math.round(s / 3600)} h ago`);
  return L(`לפני ${Math.round(s / 86400)} ימים`, Math.round(s / 86400) === 1 ? 'a day ago' : `${Math.round(s / 86400)} days ago`);
};
const chip = (text, cls, title) => `<span class="chip ${cls || ''}" ${title ? `title="${esc(title)}"` : ''}>${esc(text)}</span>`;
const stateChip = (st) => chip(STATE_HE[st] || st, STATE_CLS[st] || '', st);

/* (the one notice channel is the office's: `binaTell`, in the copied block above) */
async function busy(btn, fn) {
  if (!btn) return fn();
  const html = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spin"></span>${esc(btn.textContent.trim())}`;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = html; }
}
const errText = (b) => (b && (b.error || b.message)) || L('הפעולה נכשלה', 'The action failed');

/* ── routing ───────────────────────────────────────────────────────────────────────────────── */
function parseHash() {
  const h = location.hash.replace(/^#/, '') || '/';
  const [path, qs] = h.split('?');
  const query = {};
  (qs || '').split('&').filter(Boolean).forEach((kv) => {
    const [k, v] = kv.split('=');
    query[decodeURIComponent(k)] = decodeURIComponent(v || '');
  });
  return { path: path || '/', query };
}
function go(path, query) {
  const qs = Object.entries(query || {}).filter(([, v]) => v != null && v !== '')
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join('&');
  location.hash = path + (qs ? '?' + qs : '');
}
function withQuery(extra) {
  const { path, query } = parseHash();
  const q = Object.assign({}, query, extra);
  Object.keys(q).forEach((k) => { if (q[k] == null || q[k] === '') delete q[k]; });
  go(path, q);
}
window.addEventListener('hashchange', route);
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && $('drawer-root').innerHTML) closeDrawer(); });

const MENU = [
  { path: '/', label: L('מפה', 'Map'), icon: 'home' },
  { path: '/s/identity', label: L('זהות', 'Identity'), icon: 'id', count: 'identity' },
  { path: '/s/content', label: L('תוכן', 'Content'), icon: 'text', count: 'content' },
  { path: '/search', label: L('תוצאת חיפוש', 'Search result'), icon: 'search' },  /* DGO-3314: each site's Google result, from the slots */
  { path: '/media', label: L('מדיה', 'Media'), icon: 'image', count: 'media' },
  { path: '/gallery', label: L('גלריה', 'Gallery'), icon: 'image' },  /* OP-13: channels left the UI (a future social app) */
  { path: '/blueprints', label: L('תבניות', 'Blueprints'), icon: 'layers' },
  { path: '/activity', label: L('פעילות', 'Activity'), icon: 'activity' },
];
/* The menu is the office's shared component (BinaNav, spliced into index.html by gate G27): this
 * app DECLARES its rows. A section's fill is the row's second column; the overview's pill counts the
 * publications still on their way or waiting for a person's hand; the rail, the drawer on a phone and
 * the active tint are the component's. */
let NAV = null;
function mountNav() {
  if (NAV || typeof BinaNav === 'undefined') return NAV;
  NAV = BinaNav.mount($('sideNav'), {
    id: 'digital-assets',
    brand: { name: L('זהות', 'Identity'), avatar: L('ז', 'I') },
    sections: [{ id: 'pages', items: MENU.map((m) => ({ id: m.path, label: m.label, icon: m.icon, href: '#' + m.path, title: m.label })) }],
  });
  const t = $('navToggle');
  if (NAV && t && !t.innerHTML.trim()) t.innerHTML = BinaNav.svg('menu');
  return NAV;
}
function renderMenu(active) {
  const nav = mountNav();
  if (!nav) return;
  const ov = S.ov || {};
  const secs = ov.sections || {};
  for (const m of MENU) {
    if (secs[m.count]) nav.setMeta(m.path, `${secs[m.count].filled}/${secs[m.count].slots}`);
    else if (m.count === 'channels' && ov.channels) {
      const core = ov.channels.filter((c) => c.core);
      nav.setMeta(m.path, `${core.filter((c) => c.bound).length}/${core.length}`);
    }
  }
  nav.setBadge('/', (ov.pending || []).length ? String(ov.pending.length) : '');
  const on = MENU.find((m) => m.path !== '/' && active.startsWith(m.path));
  nav.setActive(on ? on.path : '/');
  if (nav.isOpen()) nav.close();
}

async function loadOverview() {
  const r = await api('api/overview');
  if (r.ok) S.ov = r.body;
  return r;
}

async function route() {
  if (!S.ov) await loadOverview();
  const { path, query } = parseHash();
  S.route = path;
  S.query = query;
  renderMenu(path);
  const view = $('view');
  const same = view.dataset.path === path;
  if (!same) view.innerHTML = '<div class="skel"></div><div class="skel"></div><div class="skel"></div>';
  view.dataset.path = path;
  $('actions').innerHTML = '';
  try {
    if (path === '/') await (window.pageMap || pageOverview)();  /* OP-13: the map (map.js) */
    else if (path === '/gallery') await window.pageGallery();  /* OP-13: the Drive gallery (gallery.js) */
    else if (path === '/channels') { go('/'); return; }  /* OP-13: no channels screen */
    else if (path.startsWith('/s/')) await pageSection(path.split('/')[2]);
    else if (path === '/search') await pageSearch();
    else if (path.startsWith('/media')) await pageMedia(path.split('/')[2] || 'timeline');
    else if (path === '/channels') await pageChannels();
    else if (path === '/blueprints') await pageBlueprints();
    else if (path === '/activity') await pageActivity();
    else view.innerHTML = `<div class="empty">${L('אין עמוד כזה.', 'There is no such page.')}</div>`;
  } catch (e) {
    view.innerHTML = `<div class="issue">${L('העמוד לא נטען:', 'The page did not load:')} ${esc(e.message || e)}</div>`;
  }
  renderMenu(path);
  syncDrawer(query);
  reportRoute();
}

function header(title, sub, actions) {
  $('title').textContent = title;
  $('sub').textContent = sub;
  $('actions').innerHTML = actions || '';
}

/* ── overview ─────────────────────────────────────────────────────────────────────────────── */
async function pageOverview() {
  const r = await loadOverview();
  header(L('זהות', 'Identity'), L('המקום היחיד שבו מגדירים את העסק — שם, פרטים, סמלים, צבעים, תוכן ומדיה — וכל הלשכה קוראת משם.',
    'The one place where the business is defined — name, details, marks, colors, content and media — and the whole office reads from there.'),
    `<button class="btn sm ghost" id="b-refresh" title="${L('טען מחדש את כל הנתונים', 'Reload all the data')}">${ic('refresh')}${L('רענון', 'Refresh')}</button>`);
  $('b-refresh').onclick = () => route();
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  const ov = r.body;
  const secs = ov.sections || {};
  const anyApplied = (ov.blueprints || []).some((b) => b.applied);
  const core = (ov.channels || []).filter((c) => c.core);
  const bound = core.filter((c) => c.bound).length;
  const cell = (k, v, sub, pct, href, cls) => `<button class="cell" onclick="location.hash='${href}'" title="${esc(k)}">
      <div class="k">${esc(k)}</div><div class="v ${cls || ''}">${v}${sub ? ` <small>${sub}</small>` : ''}</div>
      ${pct != null ? `<div class="bar"><i style="width:${Math.round(pct)}%"></i></div>` : ''}</button>`;
  const secCell = (key) => {
    const s = secs[key] || { slots: 0, filled: 0, required: 0, required_filled: 0 };
    return cell(SECTION_HE[key], `${s.filled}`, L(`מתוך ${s.slots}`, `of ${s.slots}`),
      s.slots ? (100 * s.filled / s.slots) : 0, `#/${key === 'media' ? 'media' : 's/' + key}`);
  };
  const waiting = (ov.pending || []).length;
  let html = `<div class="strip">
    ${secCell('identity')}${secCell('content')}${secCell('media')}
    ${cell(L('ערוצים מחוברים', 'Linked channels'), `${bound}`, L(`מתוך ${core.length}`, `of ${core.length}`), core.length ? 100 * bound / core.length : 0, '#/channels')}
    ${cell(L('ממתין לך', 'Waiting for you'), `${waiting}`, waiting ? L('פעולות', 'actions') : L('אין', 'none'), null, '#/?pending=1', waiting ? 'owner' : 'ok')}
  </div>`;
  if (!anyApplied) {
    html += `<div class="issue info"><b>${L('מתחילים מתבנית.', 'Start from a blueprint.')}</b> ${L(`תבנית יוצרת בבת אחת את כל המשבצות שעסק מהסוג שלכם צריך —
      „עסק בסיסי”, „מסעדה” או „זנב סטארט־אפ” (סדרת המדיה של מוצר צעיר, מתוך מחקר על umbrelOS, n8n ו-Notion).`,
      `A blueprint creates, in one go, every slot a business of your kind needs —
      “Basic business”, “Restaurant” or “Startup tail” (the media series of a young product, from research on umbrelOS, n8n and Notion).`)}
      <div style="margin-top:8px"><a class="btn sm primary" href="#/blueprints">${ic('layers')}${L('בחירת תבנית', 'Choose a blueprint')}</a></div></div>`;
  }
  const head = (he, en, hintHe, hintEn) => `${L(he, en)} <span class="hint">${L(hintHe, hintEn)}</span>`;
  html += `<div class="cards">
    <div class="card" id="c-brand"><h3>${head('הזהות הפעילה', 'The active identity', 'מה שכל ערוץ מציג עכשיו', 'what every channel shows now')}</h3>${brandCard(ov)}</div>
    <div class="card"><h3>${L('ערוצים', 'Channels')} <a class="btn sm ghost" href="#/channels">${L('ניהול ערוצים', 'Manage channels')}</a></h3>${channelsMini(core)}</div>
    <div class="card"><h3>${head('ממתין לך', 'Waiting for you', 'עדכונים ידניים והרצות שמחכות לך', 'manual updates and runs that wait for you')}</h3>${pendingList(ov.pending || [])}</div>
    <div class="card"><h3>${L('הבא בציר הזמן', 'Next on the timeline')} <a class="btn sm ghost" href="#/media">${L('כל ציר המדיה', 'The whole media timeline')}</a></h3>${upcomingList(ov)}</div>
    <div class="card"><h3>${L('פעילות אחרונה', 'Recent activity')} <a class="btn sm ghost" href="#/activity">${L('הכל', 'All')}</a></h3>${eventsList(ov.events || [])}</div>
  </div>`;
  if (ov.social_error) html = `<div class="issue">${esc(ov.social_error)} — ${L('חשבונות הרשתות לא נקראים עד שהוא עונה.', 'the network accounts are not read until it answers.')}</div>` + html;
  $('view').innerHTML = html;
  bindPendingActions();
}

function brandCard(ov) {
  // the brand at a glance — read from the slots, so a click goes straight to the slot's drawer
  const slots = S.slotCache.identity || [];
  const by = Object.fromEntries(slots.map((s) => [s.key, s]));
  if (!slots.length) {
    api('api/slots?section=identity').then((r) => {
      if (r.ok) { S.slotCache.identity = r.body.slots; const c = $('c-brand'); if (c) c.innerHTML = `<h3>${L('הזהות הפעילה', 'The active identity')} <span class="hint">${L('מה שכל ערוץ מציג עכשיו', 'what every channel shows now')}</span></h3>` + brandCard(ov); }
    });
    return '<div class="skel"></div>';
  }
  const pick = (...keys) => keys.map((k) => by[k]).find((s) => s && s.active) || by[keys[0]];
  const logo = pick('identity.logo.square', 'identity.logo.primary');
  const name = pick('identity.name.brand-he', 'identity.product.name', 'identity.name.brand-en');
  const desc = pick('identity.description.short', 'identity.product.one-liner', 'identity.tagline');
  const colors = ['identity.color.primary', 'identity.color.secondary', 'identity.color.neutral']
    .map((k) => by[k] && by[k].active && by[k].active.text).filter(Boolean);
  const la = logo && logo.active;
  const mark = la && la.file ? `<img src="${esc(la.thumb)}" alt="${esc(lbl(logo.label))}">` : `<div class="empty-mark">${L('אין עדיין לוגו', 'No logo yet')}</div>`;
  return `<div class="brandline">
      <button class="mark${la && la.ground ? ` on-${esc(la.ground)}` : ''}" title="${esc(lbl(logo && logo.label) || L('לוגו', 'Logo'))}" onclick="openSlot('${esc(logo ? logo.key : 'identity.logo.square')}')">${mark}</button>
      <div class="who">
        <div class="nm">${name && name.active ? esc(name.active.text) : `<span class="note">${L('שם המותג טרם נקבע', 'The brand name is not set yet')}</span>`}</div>
        <div class="ds">${desc && desc.active ? esc(desc.active.text) : L('תיאור קצר טרם נקבע', 'A short description is not set yet')}</div>
        <div class="swatches">${colors.map((c) => `<span class="swatch" style="background:${esc(c)}" title="${esc(c)}"></span>`).join('')}</div>
      </div></div>
    <div class="row" style="margin-top:12px">
      <button class="btn sm" onclick="openSlot('identity.logo.square')" title="${L('החלפת הלוגו — ותכנית פרסום לכל הערוצים', 'Replace the logo — with a publishing plan for every channel')}">${ic('image')}${L('החלפת לוגו', 'Replace the logo')}</button>
      <button class="btn sm ghost" onclick="openSlot('identity.name.brand-he')" title="${L('שינוי שם המותג', 'Change the brand name')}">${L('שם', 'Name')}</button>
      <button class="btn sm ghost" onclick="openSlot('identity.description.short')" title="${L('שינוי התיאור הקצר', 'Change the short description')}">${L('תיאור', 'Description')}</button>
      <button class="btn sm ghost" onclick="openSlot('identity.slug')" title="${L('המזהה ושמות המשתמש ברשתות', 'The identifier and the handles on the networks')}">${L('מזהה', 'Identifier')}</button>
    </div>`;
}

function monoTile(c) {
  // A network's tile is the NETWORK's colour — its own mark, the one colour here that is not the
  // office's (gate G82 allows these by name). The business's own website is the office's olive.
  const colors = { facebook: '#1877f2', instagram: '#d62976', x: '#0f1419', youtube: '#ff0000', github: '#24292f',
    discord: '#5865f2', whatsapp: '#25d366', linkedin: '#0a66c2', tiktok: '#010101',
    telegram: '#229ed9', threads: '#000000', website: 'var(--olive)' };
  const letters = { facebook: 'f', instagram: 'i', x: 'X', youtube: 'YT', github: 'G', discord: 'D', whatsapp: 'W',
    website: 'www', linkedin: 'in', tiktok: 'T', telegram: 'TG', threads: '@' };
  const id = c.platform || c.id;
  return `<span class="mono-tile" style="background:${colors[id] || 'var(--muted)'};font-size:${(letters[id] || '').length > 2 ? 10 : 13}px">${esc(letters[id] || (lbl(c.label) || c.id).slice(0, 1))}</span>`;
}

function channelsMini(core) {
  if (!core.length) return `<div class="empty">${L('אין ערוצים.', 'No channels.')}</div>`;
  return `<div class="chgrid" style="grid-template-columns:repeat(auto-fill,minmax(200px,1fr))">${core.map((c) => {
    const st = chState(c);
    return `<div class="ch" style="cursor:pointer" onclick="openChannel('${esc(c.id)}')" title="${L('חיבור / החלפת החשבון', 'Link / replace the account')}">
      <div class="top">${monoTile(c)}<div style="min-width:0;flex:1"><div class="name">${esc(lbl(c.label))}</div>
      <div class="acct" dir="auto" title="${esc(st.who)}">${esc(st.who)}</div></div>${chip(st.he, st.cls, st.tip)}</div></div>`;
  }).join('')}</div>`;
}
// ONE reading of a channel's connection, for every place that draws it. A website is connected when
// a site is chosen; a network when its account can be named. A network that is bound while the
// networks' service gave no answer is neither — the binding is there, the account cannot be read
// now — and the tile used to say both ("מחובר" beside "לא מחובר"). `who` is a NAME (the site, the
// account) or nothing: a second line that only rewords the chip is cut to "לא מח…" on a narrow tile.
// What the chip cannot say in two words is its tooltip (`tip`).
function chState(c) {
  const acc = c.account;
  if (c.kind === 'website') return c.site_id ? { he: L('מחובר', 'Linked'), cls: 'ok', who: `${L('אתר:', 'Site:')} ${c.site_id}` } : { he: L('לא מחובר', 'Not linked'), cls: 'plain', who: '', tip: L('לא נבחר אתר', 'No site chosen') };
  if (acc) return { he: kindHe(acc.kind), cls: 'ok', who: accName(acc) + (acc.test ? L(' · בדיקה', ' · test') : '') };
  return c.bound ? { he: L('לא זמין כרגע', 'Not available now'), cls: 'plain', who: '', tip: L('החשבון מחובר — שירות הרשתות לא ענה', 'The account is linked — the networks service did not answer') } : { he: L('לא מחובר', 'Not linked'), cls: 'plain', who: '' };
}
// an account's own name, without the network prefix the card already shows ("פייסבוק · Bina Solutions")
const accName = (acc) => ((acc.label || '').replace(/^[^·]*·\s*/, '') || acc.account_hint || '');
const kindHe = (k) => ({ api: 'API', browser: L('דפדפן הלשכה', "The office's browser") }[k] || L('מחובר', 'Linked'));

function pendingList(rows) {
  if (!rows.length) return `<div class="empty">${L('אין מה לעשות כרגע — כל השינויים הגיעו ליעדם.', 'Nothing to do now — every change reached its target.')}</div>`;
  return `<div class="plan">${rows.slice(0, 8).map((p) => `<div class="pi">
      ${stateChip(p.state)}
      <div style="min-width:0"><div class="c">${esc(p.slot_label)} ← ${esc(p.channel_label)}${p.field_label ? ` · ${esc(p.field_label)}` : ''}</div>
        <div class="w">${esc(pubWhy(p))}</div></div>
      <div class="row">${p.state === 'needs_owner' ? `
        <button class="btn sm" data-open="${esc(p.slot_key)}" title="${L('פתיחת המשבצת', 'Open the slot')}">${L('פתיחה', 'Open')}</button>
        <button class="btn sm ghost" data-done="${esc(p.id)}" title="${L('סימון שביצעתם את השינוי בערוץ הזה', 'Mark that you made the change in this channel')}">${ic('check')}${L('בוצע', 'Done')}</button>` : ''}</div>
    </div>`).join('')}</div>`;
}
function pubWhy(p) {
  const r = p.result || {};
  if (p.state === 'needs_owner') return r.why || r.error || L('עדכון ידני', 'A manual update');
  if (p.state === 'failed') return r.error || L('נכשל', 'Failed');
  return r.why || '';
}
function bindPendingActions(root) {
  (root || document).querySelectorAll('[data-open]').forEach((b) => b.onclick = () => openSlot(b.dataset.open));
  (root || document).querySelectorAll('[data-done]').forEach((b) => b.onclick = () => busy(b, async () => {
    const r = await post(`api/publications/${b.dataset.done}/done`, {});
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('סומן כבוצע', 'Marked as done'));
    refreshSoon();
  }));
}

function upcomingList(ov) {
  const up = ov.upcoming || [];
  if (!(ov.settings || {}).launch_date) {
    return `<div class="empty">${L('ציר הזמן מתוארך מיום ההשקה.', 'The timeline is dated from the launch day.')} ${(ov.blueprints || []).some((b) => b.id === 'startup-tail' && b.applied)
      ? `<a href="#/media">${L('קבעו את יום ההשקה', 'Set the launch day')}</a>` : L('החילו את „זנב סטארט־אפ” וקבעו יום השקה.', 'Apply “Startup tail” and set a launch day.')}</div>`;
  }
  if (!up.length) return `<div class="empty">${L('אין יחידות מדיה מתוארכות שעוד ריקות.', 'No dated media units are still empty.')}</div>`;
  return `<div>${up.map((u) => `<div class="unit" onclick="openSlot('${esc(u.key)}')">
      <div class="due ${new Date(u.due) < new Date() ? 'past' : ''}">${esc(fmtDate(u.due))}</div>
      <div style="min-width:0"><div class="nm">${esc(lbl(u.label))}</div><div class="sub">${esc(lbl(u.phase))}</div></div>
      <div class="end">${chip(L(`${(u.channels || []).length} ערוצים`, one((u.channels || []).length, 'one channel', 'channels')), 'plain')}</div></div>`).join('')}</div>`;
}

function eventsList(ev) {
  if (!ev.length) return `<div class="empty">${L('עוד לא קרה כלום.', 'Nothing has happened yet.')}</div>`;
  return `<div class="plan">${ev.map((e) => `<div class="pi" style="grid-template-columns:minmax(0,1fr) auto">
      <div style="min-width:0"><div class="c" style="font-weight:600">${esc(e.summary)}</div>
      <div class="w">${e.slot_key ? `<a href="javascript:openSlot('${esc(e.slot_key)}')">${esc(e.slot_key)}</a> · ` : ''}${esc(actorHe(e.actor))}</div></div>
      <span class="note">${esc(fmtAgo(e.at))}</span></div>`).join('')}</div>`;
}
const actorHe = (a) => !a ? '' : a.startsWith('agent') ? L('עזריה', 'Azaria') : a === 'owner' ? L('הבעלים', 'The owner') : a.startsWith('digital-assets') ? L('הלשכה', 'The office') : a;

/* ── a section: identity / content ────────────────────────────────────────────────────────── */
async function pageSection(sec) {
  const title = SECTION_HE[sec] || sec;
  const subs = { identity: L('מי העסק: לוגו, שמות, מזהה, תיאורים, מונחים, צבעים, עיצוב ואיור — כל משבצת יודעת לאן היא מגיעה.',
    'Who the business is: logo, names, identifier, descriptions, terms, colors, design and illustration — every slot knows where it goes.'),
    content: L('מה העסק אומר: אודות, תיעוד ומדריכים, חנות היישומים, האתר, פוסטים, ניוזלטר, חדשות, גרסאות וחזון.',
      'What the business says: about, docs and guides, the app store, the website, posts, newsletter, news, releases and vision.') };
  header(title, subs[sec] || '', `<input id="q" type="search" placeholder="${L('חיפוש משבצת', 'Search a slot')}" value="${esc(S.query.q || '')}" style="width:220px" aria-label="${L('חיפוש', 'Search')}">
    <button class="btn sm" id="b-add" title="${L('משבצת משלכם, שאינה בתבנית', 'A slot of your own, not in the blueprint')}">${ic('plus')}${L('משבצת חדשה', 'New slot')}</button>`);
  const r = await api(`api/slots?section=${encodeURIComponent(sec)}`);
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  S.slotCache[sec] = r.body.slots;
  const q = $('q');
  q.oninput = () => { clearTimeout(q._t); q._t = setTimeout(() => withQuery({ q: q.value }), 250); };
  $('b-add').onclick = () => newSlotDrawer(sec);
  let slots = r.body.slots;
  const needle = (S.query.q || '').trim().toLowerCase();
  if (needle) slots = slots.filter((s) => s.key.includes(needle) || lbl(s.label).toLowerCase().includes(needle));
  if (!slots.length) {
    $('view').innerHTML = `<div class="card"><div class="empty">${needle ? L('לא נמצאה משבצת כזו.', 'No such slot was found.') :
      L('אין עדיין משבצות בקטע הזה. <a href="#/blueprints">החילו תבנית</a> או הוסיפו משבצת.', 'This section has no slots yet. <a href="#/blueprints">Apply a blueprint</a> or add a slot.')}</div></div>`;
    return;
  }
  const groups = {};
  slots.forEach((s) => (groups[s.grp || ''] = groups[s.grp || ''] || []).push(s));
  $('view').innerHTML = `<div class="cards">${Object.entries(groups).map(([g, list]) => {
    const filled = list.filter((s) => s.active).length;
    return `<div class="card"><h3>${esc(grpHe(g))} <span class="hint">${L(`${filled} מתוך ${list.length} מולאו`, `${filled} of ${list.length} filled`)}</span></h3>
      <div class="slots">${list.map(slotRow).join('')}</div></div>`;
  }).join('')}</div>`;
  $('view').querySelectorAll('.slot').forEach((el) => {
    el.onclick = () => openSlot(el.dataset.key);
    el.onkeydown = (e) => { if (e.key === 'Enter') openSlot(el.dataset.key); };
  });
}

function slotThumb(s) {
  const a = s.active;
  if (a && a.file && (a.kind === 'image' || a.kind === 'animation' || /^image\//.test(a.mime || ''))) return `<img class="thumb" src="${esc(a.thumb)}" alt="">`;
  if (a && s.kind === 'color' && a.text) return `<span class="thumb color" style="background:${esc(a.text)}"></span>`;
  const icon = FILE_KINDS.has(s.kind) ? 'image' : 'text';
  return `<span class="thumb empty">${ic(icon)}</span>`;
}
function slotValue(s) {
  const a = s.active;
  if (!a) return s.count ? `${one(s.count, L('גרסה אחת', 'one version'), L('גרסאות', 'versions'))} · ${L('אין פעילה', 'none active')}` : L('ריק', 'Empty');
  if (a.text) return a.text.replace(/\s+/g, ' ').slice(0, 140);
  return a.title || KIND_HE[a.kind] || a.kind;
}
function slotRow(s) {
  const reach = (s.targets || []).filter((t) => t.channel !== 'brand').length;
  return `<div class="slot" data-key="${esc(s.key)}" tabindex="0" title="${esc(s.key)}">
    <div class="t">${slotThumb(s)}<div class="tx"><div class="lbl">${esc(lbl(s.label))}</div>
      <div class="val">${esc(slotValue(s))}</div></div></div>
    <div class="end">${s.required && !s.active ? chip(L('חובה', 'Required'), 'req') : ''}
      ${reach ? chip(one(reach, L('ערוץ אחד', 'one channel'), L('ערוצים', 'channels')), 'plain', L('לאן הנכס מגיע', 'Where the asset goes')) : ''}
      ${s.active ? chip(L('פעיל', 'Active'), 'ok') : ''}</div></div>`;
}

/* ── «תוצאת חיפוש»: how Google shows each website of the business (DGO-3314) ──────────────────
 * The owner, msg 4656: the search result «בסטאנדארט הכי גבוה … מנוהל הכל מתוך יישום זהות». A website
 * blueprint's `search:` block names the slots of the result (api/search-result): the preview is drawn from
 * them as they are typed, «שמירה» makes the typed text the slot's active version (the site reads it), and
 * the checks are read from the live home page and the site's main pages. */
const SR_ROLE = { name: L('השם שגוגל מציג', 'The name Google shows'), alternate: L('שמות נוספים (שורה לכל שם)', 'Other names (a line per name)'), title: L('כותרת דף הבית', 'Home page title'),
  description: L('תיאור דף הבית', 'Home page description'), url: L('כתובת האתר', 'Site address'), logo: L('לוגו', 'Logo'), founder: L('מייסד', 'Founder'), profiles: L('פרופילים ברשת (sameAs, שורה לכל כתובת)', 'Profiles on the web (sameAs, a line per address)') };
const SR_LINES = new Set(['alternate', 'profiles', 'description']);
const SR_MAX = { title: 60, description: 160, name: 40 };

function srPreview(site, vals) {
  const host = (() => { try { return new URL(vals.url || site.url).host; } catch (e) { return site.host || ''; } })();
  const logo = (site.fields.find((f) => f.role === 'logo') || {}).file;
  const box = 'border:1px solid var(--line);border-radius:14px;padding:14px;background:var(--surface)';
  return `<div style="${box}" dir="ltr">
    <div style="display:grid;grid-template-columns:32px minmax(0,1fr);gap:0 10px;align-items:center">
      <span style="grid-row:span 2;width:30px;height:30px;border-radius:50%;border:1px solid var(--line);overflow:hidden;display:block">${logo ? `<img src="${esc(logo)}?px=64" alt="" style="width:100%;height:100%;object-fit:contain">` : ''}</span>
      <span style="font-size:14px;unicode-bidi:plaintext">${esc(vals.name || host)}</span>
      <span style="font-size:12px;color:var(--muted)">https://${esc(host)}</span></div>
    <div style="color:var(--info);font-size:19px;line-height:1.4;margin:8px 0 4px;unicode-bidi:plaintext">${esc(vals.title || (site.live || {}).title || '')}</div>
    <div dir="auto" style="font-size:13px;line-height:1.6;color:var(--muted);display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden">${esc(vals.description || (site.live || {}).description || '')}</div>
    ${(site.pages || []).map((p) => `<div dir="auto" style="border-top:1px solid var(--line);padding:8px 0;margin-top:6px">
      <div style="color:var(--info);font-size:15px">${esc(p.short)}</div>
      <div style="font-size:12px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis">${esc(p.description || p.path)}</div></div>`).join('')}
  </div>
  <div class="hint" style="margin-top:6px">${L('קישורי המשנה הם בחירה של גוגל; אלה העמודים שהניווט מוביל אליהם.', "The sitelinks are Google's choice; these are the pages the navigation leads to.")}</div>`;
}

async function pageSearch() {
  header(L('תוצאת חיפוש', 'Search result'), L('איך גוגל מציג כל אתר של העסק — כל מילה בתוצאה היא משבצת כאן, והבדיקות נקראות מהאתר החי.',
    "How Google shows each website of the business — every word of the result is a slot here, and the checks are read from the live site."),
    `<button class="btn sm" id="b-sr">${ic('refresh')}${L('בדיקה מחדש', 'Check again')}</button>`);
  $('b-sr').onclick = () => busy($('b-sr'), pageSearch);
  const r = await api('api/search-result');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  const sites = r.body.sites || [];
  if (!sites.length) {
    $('view').innerHTML = `<div class="card"><div class="empty">${L('אין עדיין אתר עם תבנית אתר. <a href="#/blueprints">החילו «אתר תדמית לעסק» או «אתר תדמית לסטארט־אפ»</a>.',
      'No site has a website blueprint yet. <a href="#/blueprints">Apply “Business website” or “Startup website”</a>.')}</div></div>`;
    return;
  }
  const site = sites.find((s) => s.id === S.query.site) || sites[0];
  const vals = {};
  site.fields.forEach((f) => { vals[f.role] = f.text || ''; });
  const field = (f) => {
    const max = f.max || SR_MAX[f.role];
    const missing = !f.known ? chip(L('המשבצת עוד לא קיימת — החילו שוב את התבנית', 'The slot does not exist yet — apply the blueprint again'), 'bad') : '';
    const ctl = f.role === 'logo'
      ? `<button class="btn sm" data-open="${esc(f.key)}">${f.file ? `<img src="${esc(f.file)}?px=64" alt="" style="width:28px;height:28px;object-fit:contain">` : ic('image')}${L('החלפה', 'Replace')}</button>`
      : SR_LINES.has(f.role) ? `<textarea data-role="${f.role}" rows="3" ${f.known ? '' : 'disabled'}>${esc(f.text || '')}</textarea>`
        : `<input data-role="${f.role}" value="${esc(f.text || '')}" ${f.known ? '' : 'disabled'}>`;
    return `<div style="margin-bottom:12px"><label style="display:flex;justify-content:space-between;gap:8px;font-weight:700;font-size:13px">
        <span>${esc(SR_ROLE[f.role] || f.label)}</span>${max ? `<small data-count="${f.role}" data-max="${max}"></small>` : ''}</label>
      ${ctl}<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-top:3px">
        <span class="mono hint" dir="ltr" title="${L('המשבצת שממנה זה מגיע', 'The slot this comes from')}">${esc(f.key)}</span>${missing}
        ${f.role !== 'logo' && f.known ? `<button class="btn sm" data-save="${f.role}" style="display:none">${ic('check')}${L('שמירה', 'Save')}</button>` : ''}</div></div>`;
  };
  $('view').innerHTML = `${sites.length > 1 ? `<div class="tabs" style="margin:0 0 12px">${sites.map((s) =>
      `<button class="btn sm ${s.id === site.id ? 'on' : ''}" data-site="${esc(s.id)}">${esc(s.host || s.label)}</button>`).join('')}</div>` : ''}
    <div class="cards">
      <div class="card"><h3>${L('כך זה נראה בגוגל', 'How it looks on Google')} <span class="hint">${esc(site.host)}</span></h3><div id="sr-pv"></div></div>
      <div class="card"><h3>${L('מה גוגל קורא באתר', 'What Google reads on the site')} <span class="hint">${one((site.checks || []).filter((c) => !c.ok).length, L('דבר אחד לתקן', 'one thing to fix'), L('דברים לתקן', 'things to fix'))}</span></h3>
        <div class="plan">${(site.checks || []).map((c) => `<div class="pi" style="grid-template-columns:auto minmax(0,1fr)">
          ${chip(c.ok ? L('תקין', 'OK') : L('לתקן', 'To fix'), c.ok ? 'ok' : 'bad')}<div style="min-width:0;white-space:normal">
          <div class="c" style="font-weight:600">${esc(c.what)}</div>${c.fix ? `<div class="w" style="white-space:normal">← ${esc(c.fix)}</div>` : ''}</div></div>`).join('')}</div></div>
      <div class="card"><h3>${L('המשבצות של התוצאה', "The result's slots")}</h3>${site.fields.map(field).join('')}</div>
    </div>`;
  const draw = () => {
    $('sr-pv').innerHTML = srPreview(site, vals);
    $('view').querySelectorAll('[data-count]').forEach((el) => {
      const n = [...(vals[el.dataset.count] || '')].length;
      el.textContent = `${n}/${el.dataset.max}`;
      el.style.color = n > Number(el.dataset.max) ? 'var(--danger)' : 'var(--muted)';
    });
  };
  draw();
  $('view').querySelectorAll('[data-site]').forEach((b) => { b.onclick = () => withQuery({ site: b.dataset.site }); });
  $('view').querySelectorAll('[data-open]').forEach((b) => { b.onclick = () => openSlot(b.dataset.open); });
  $('view').querySelectorAll('[data-role]').forEach((el) => {
    const f = site.fields.find((x) => x.role === el.dataset.role);
    const save = $('view').querySelector(`[data-save="${el.dataset.role}"]`);
    /* `display`, not `hidden`: `.btn` sets its own display, which wins over the attribute */
    const shown = (on) => { if (save) save.style.display = on ? '' : 'none'; };
    el.oninput = () => { vals[f.role] = el.value; draw(); shown(el.value !== (f.text || '')); };
    if (save) save.onclick = () => busy(save, async () => {
      const r2 = await post(`api/slots/${encodeURIComponent(f.key)}/assets`, { text: el.value, activate: true });
      if (!r2.ok) return binaTell(errText(r2.body), 'bad');
      binaTell(L('נשמר — זו הגרסה הפעילה, והאתר קורא אותה', 'Saved — it is the active version, and the site reads it'));
      f.text = el.value; shown(false);
    });
  });
}

/* ── the slot drawer: versions → active → plan → publish ──────────────────────────────────── */
function openSlot(key) { withQuery({ slot: key, post: null, bp: null, ch: null }); }
window.openSlot = openSlot;

function drawer(title, sub, body, foot, onClose) {
  document.body.classList.add('drawer-open');
  $('drawer-root').innerHTML = `<div class="scrim" id="scrim"></div>
    <aside class="drawer" role="dialog" aria-modal="true" aria-label="${esc(title)}">
      <div class="drawer-head"><div style="min-width:0"><div class="dtitle">${title}</div><div class="note">${sub || ''}</div></div>
        <button class="icbtn" id="d-close" title="${L('סגירה (Esc)', 'Close (Esc)')}">${ic('x')}</button></div>
      <div class="drawer-body" id="d-body">${body}</div>
      ${foot ? `<div class="drawer-foot" id="d-foot">${foot}</div>` : ''}
    </aside>`;
  $('scrim').onclick = closeDrawer;
  $('d-close').onclick = closeDrawer;
  S.onClose = onClose || null;
}
function closeDrawer() {
  document.body.classList.remove('drawer-open');
  $('drawer-root').innerHTML = '';
  S.drawerKey = null;
  withQuery({ slot: null, post: null, bp: null, ch: null, plan: null });
}
function syncDrawer(q) {
  if (q.slot) { if (S.drawerKey !== 'slot:' + q.slot + (q.plan || '')) slotDrawer(q.slot, q.plan); }
  else if (q.post) { if (S.drawerKey !== 'post:' + q.post) postDrawer(q.post); }
  else if (q.bp) { if (S.drawerKey !== 'bp:' + q.bp) blueprintDrawer(q.bp); }
  else if (q.ch) { if (S.drawerKey !== 'ch:' + q.ch) channelDrawer(q.ch); }
  else if (q.pending) { if (S.drawerKey !== 'pending') pendingDrawer(); }
  else if ($('drawer-root').innerHTML) { document.body.classList.remove('drawer-open'); $('drawer-root').innerHTML = ''; S.drawerKey = null; }
}

async function slotDrawer(key, planFor) {
  S.drawerKey = 'slot:' + key + (planFor || '');
  const r = await api(`api/slots/${encodeURIComponent(key)}`);
  if (!r.ok) { binaTell(errText(r.body), 'bad'); return; }
  const s = r.body;
  const isMedia = s.section === 'media';
  const cons = s.constraints || {};
  const facts = [[L('סוג', 'Kind'), KIND_HE[s.kind] || s.kind], s.lang ? [L('שפה', 'Language'), s.lang === 'he' ? L('עברית', 'Hebrew') : L('אנגלית', 'English')] : null,
    cons.max_len ? [L('אורך מרבי', 'Maximum length'), L(`${cons.max_len} תווים`, `${cons.max_len} characters`)] : null, cons.aspect ? [L('יחס', 'Aspect'), cons.aspect] : null,
    dims(cons.rec_px) ? [L('מידות מומלצות', 'Recommended size'), dims(cons.rec_px)] : null, dims(cons.min_px) ? [L('מידות מינימום', 'Minimum size'), dims(cons.min_px)] : null,
    cons.formats ? [L('פורמט', 'Format'), (cons.formats || []).join(' · ')] : null,
    s.expires && s.expires !== 'none' ? [L('חידוש', 'Renewal'), s.expires] : null,
    (s.plan || {}).due ? [L('מועד', 'Due'), fmtDate(s.plan.due)] : null, (s.plan || {}).timing && !(s.plan || {}).due ? [L('תזמון', 'Timing'), s.plan.timing] : null,
    [L('מקור', 'Source'), (s.sources || []).length ? (s.sources || []).map(bpName).join(' · ') : L('משבצת שלכם', 'Your own slot')]].filter(Boolean);
  const active = s.active;
  // the slot's brief in the office's own language only: the other language's brief is not shown in its place
  const brief = s.brief ? (EN ? s.brief.en : s.brief.he) : '';
  const body = `
    <section>${active ? assetPreview(active) : `<div class="empty">${L('אין עדיין גרסה פעילה', 'No active version yet')}${s.required ? L(' — המשבצת הזו חובה', ' — this slot is required') : ''}.</div>`}
      <div class="kv">${facts.map(([k, v]) => `<div><div class="k">${esc(k)}</div><div class="v" title="${esc(v)}">${esc(v)}</div></div>`).join('')}</div>
      ${cons.note ? `<details class="research"><summary>${L('הערת מחקר (באנגלית)', 'Research note')}</summary><div>${esc(cons.note)}</div></details>` : ''}
      ${brief ? `<div class="note" style="margin-top:6px">${esc(brief)}</div>` : ''}</section>
    ${isMedia ? mediaUnitSection(s) : ''}
    <section id="d-plan">${planFor ? '<div class="skel"></div>' : targetsSummary(s)}</section>
    <section><h4>${L('גרסאות', 'Versions')} <span class="note">${(s.assets || []).length}</span></h4>${versionsList(s)}</section>
    <section><h4>${L('הוספת גרסה', 'Add a version')}</h4>${addForm(s)}</section>
    ${(s.publications || []).length ? `<section><h4>${L('איפה זה עכשיו', 'Where it is now')}</h4>${publicationsList(s.publications)}</section>` : ''}
    ${isMedia && (s.posts || []).length ? `<section><h4>${L('פוסטים מהמשבצת', 'Posts from the slot')}</h4>${postsList(s.posts)}</section>` : ''}`;
  const postBtn = `<button class="btn sm" id="f-post" title="${L('פוסט עם המדיה של המשבצת', "A post with the slot's media")}">${ic('share')}${L('פוסט', 'Post')}</button>`;
  const foot = active
    ? `<button class="btn sm primary" id="f-publish" title="${L('תכנית פרסום של הגרסה הפעילה לכל הערוצים', 'A publishing plan of the active version for every channel')}">${ic('send')}${L('פרסום לכל הערוצים', 'Publish to every channel')}</button>
       ${isMedia ? postBtn : ''}
       <span class="spacer"></span><span class="note" title="${esc(key)}">${esc(fmtAgo(s.active_since))}</span>`
    : `${isMedia ? postBtn : ''}<span class="note">${L('בחרו או הוסיפו גרסה כדי לפרסם', 'Choose or add a version to publish')}</span>`;
  drawer(esc(lbl(s.label)), `${esc(SECTION_HE[s.section])} · ${esc(grpOf(s))} · <span class="mono">${esc(key)}</span>`, body, foot);
  wireSlotDrawer(s);
  if (planFor) showPlan(key, planFor === '1' ? null : planFor);
}

function assetPreview(a) {
  const media = a.file ? (a.kind === 'video' || /^video\//.test(a.mime || '')
    ? `<video src="${esc(a.file)}" controls muted></video>` : (/^image\//.test(a.mime || '') ? `<img src="${esc(a.thumb)}" alt="">`
      : `<a class="btn sm" href="${esc(a.file)}" target="_blank" rel="noopener">${ic('download')}${L('פתיחת הקובץ', 'Open the file')}</a>`)) : '';
  const txt = a.text ? (a.kind === 'color' ? `<span class="swatch" style="background:${esc(a.text)};width:40px;height:40px"></span> <span class="mono">${esc(a.text)}</span>` : esc(a.text)) : '';
  return `<div class="preview">${media}<div class="txt">${txt || `<b>${esc(a.title || '')}</b>`}
    <div class="note" style="margin-top:4px">${esc(SOURCE_HE[a.source] || a.source)} · ${esc(fmtAgo(a.created_at))}${a.width ? ` · <span class="num">${a.width}×${a.height}</span>` : ''}</div></div></div>`;
}

function dims(v) {
  // only the language-neutral part of a research spec ("1024x1024 master (Apple minimum)" → 1024×1024)
  const m = String(v || '').match(/(\d{2,5})\s*[x×]\s*(\d{2,5})/);
  return m ? `${m[1]}×${m[2]}` : '';
}
function bpName(id) {
  const b = ((S.ov && S.ov.blueprints) || []).find((x) => x.id === id);
  return b ? lbl(b.name) : id;
}

function mediaUnitSection(s) {
  const p = s.plan || {};
  if (!p.unit && s.key !== 'media.inbox') return '';
  const specs = (p.assets || []).map((a) => `<div class="spec"><span class="chip plain">${esc(KIND_HE[a.kind] || a.kind)}</span>
      <span class="ltr note" title="${esc(a.spec || '')}">${esc(a.spec || '')}</span>${a.count > 1 ? `<span class="note">× ${a.count}</span>` : ''}</div>`).join('');
  const research = [p.copy ? `<b>copy:</b> ${esc(p.copy)}` : '', lbl(s.brief) ? `<b>purpose:</b> ${esc(lbl(s.brief))}` : '',
    p.timing ? `<b>timing:</b> ${esc(p.timing)}` : '',
    ...(p.examples || []).map((e) => { const m = String(e).match(/https?:\/\/\S+/); return m ? `<a href="${esc(m[0])}" target="_blank" rel="noopener">${esc(e)}</a>` : esc(e); })]
    .filter(Boolean).join('<br>');
  return `<section><h4>${L('מה היחידה הזו כוללת', 'What this unit includes')}</h4>
    ${specs ? `<div class="speclist">${specs}</div>` : ''}
    ${(p.channels || []).length ? `<div class="chips" style="margin-top:8px">${p.channels.map((c) => chip(chName(c), 'plain', c)).join('')}</div>` : ''}
    ${research ? `<details class="research"><summary>${L('מבנה הטקסט, תזמון ודוגמאות מהמחקר (באנגלית)', 'Copy structure, timing and examples from the research')}</summary><div class="examples">${research}</div></details>` : ''}</section>`;
}
function chName(id) {
  const c = ((S.ov && S.ov.channels) || []).find((x) => x.id === id);
  return c ? lbl(c.label) : id;
}

function targetsSummary(s) {
  const t = (s.targets || []);
  if (!t.length) return `<h4>${L('לאן זה מגיע', 'Where it goes')}</h4><div class="note">${L('המשבצת לא מחוברת לאף ערוץ — היא נשמרת כאן בלבד.', 'The slot is linked to no channel — it is kept here only.')}</div>`;
  // "updated automatically" only where the office can DO it: a social network or a website; a
  // listing or a printed surface with the same field is updated by hand, and says so
  const kindOf = (id) => ((S.ov && S.ov.channels) || []).find((c) => c.id === id)?.kind;
  const auto = (x) => x.field && ['social', 'website'].includes(kindOf(x.channel) || 'social');
  const pushed = t.filter(auto).map((x) => chName(x.channel));
  const manual = t.filter((x) => x.field && !auto(x)).map((x) => chName(x.channel));
  const used = t.filter((x) => !x.field && x.channel !== 'brand').map((x) => chName(x.channel));
  const brand = t.some((x) => x.channel === 'brand');
  return `<h4>${L('לאן זה מגיע', 'Where it goes')} <button class="btn sm ghost" id="b-plan" title="${L('מה ישתנה בכל ערוץ אם תפרסמו עכשיו', 'What would change in each channel if you publish now')}">${L('תכנית פרסום', 'Publishing plan')}</button></h4>
    ${pushed.length ? `<div class="note">${L('מתעדכן בפרופיל:', 'Updated on the profile:')} ${esc([...new Set(pushed)].join(' · '))}</div>` : ''}
    ${manual.length ? `<div class="note">${L('עדכון ידני:', 'Manual update:')} ${esc([...new Set(manual)].join(' · '))}</div>` : ''}
    ${used.length ? `<div class="note">${L('בשימוש גם ב:', 'Also used in:')} ${esc([...new Set(used)].join(' · '))}</div>` : ''}
    ${brand ? `<div class="note">${L('המוצרים של הלשכה קוראים אותו ישירות', "The office's products read it directly")}</div>` : ''}`;
}

function versionsList(s) {
  const list = s.assets || [];
  if (!list.length) return `<div class="note">${L('אין גרסאות עדיין.', 'No versions yet.')}</div>`;
  const act = s.active && s.active.id;
  return `<div class="versions">${list.map((a) => {
    const pic = a.file && /^image\//.test(a.mime || '') ? `<img src="${esc(a.thumb)}" alt="">` : `<span class="sq">${ic(FILE_KINDS.has(a.kind) ? 'image' : 'text')}</span>`;
    const line = a.text ? a.text.replace(/\s+/g, ' ').slice(0, 120) : (a.title || KIND_HE[a.kind]);
    return `<div class="ver ${a.id === act ? 'active' : ''}">${pic}
      <div class="body"><div class="x" title="${esc(a.text || a.title || '')}">${esc(line)}</div>
        <div class="note">${esc(SOURCE_HE[a.source] || a.source)} · ${esc(fmtAgo(a.created_at))}${a.width ? ` · <span class="num">${a.width}×${a.height}</span>` : ''}</div></div>
      <div class="row">${a.id === act ? chip(L('פעילה', 'Active'), 'ok')
        : `<button class="btn sm primary" data-activate="${esc(a.id)}" title="${L('הפיכה לגרסה הפעילה — ואז תכנית פרסום', 'Make it the active version — then a publishing plan')}">${L('הפיכה לפעילה', 'Make active')}</button>
           <button class="icbtn" data-archive="${esc(a.id)}" title="${L('העברה לארכיון', 'Move to the archive')}">${ic('archive')}</button>`}</div></div>`;
  }).join('')}</div>`;
}

function addForm(s) {
  const k = s.kind;
  const fileish = FILE_KINDS.has(k) || k === 'set';
  const textish = !FILE_KINDS.has(k);
  const cons = s.constraints || {};
  const max = cons.max_len ? `maxlength="${cons.max_len}"` : '';
  let input = '';
  if (k === 'color') input = `<div class="row"><input type="color" id="f-color" value="#56693f"><input id="f-text" class="mono" placeholder="#56693f" style="flex:1"></div>`;
  else if (['richtext', 'list', 'price-list', 'hours', 'address'].includes(k) || k === 'set') input = `<textarea id="f-text" ${max} placeholder="${k === 'list' || k === 'price-list' ? L('פריט בכל שורה', 'An item per line') : k === 'set' ? L('טקסט לפוסט / כיתוב (אופציונלי)', 'Text for the post / caption (optional)') : L('הטקסט', 'The text')}"></textarea>`;
  // a slot with a closed list of values (the kind of business: עוסק פטור / מורשה / חברה…) is chosen, not typed —
  // a typed «עוסק פטור» with another space was read as nothing, and the documents charged VAT (DGO-2048)
  else if (textish && Array.isArray(cons.enum) && cons.enum.length) input = `<select id="f-text">${cons.enum.map((v) => `<option>${esc(v)}</option>`).join('')}</select>`;
  else if (textish) input = `<input id="f-text" ${max} placeholder="${esc(KIND_HE[k] || L('ערך', 'Value'))}">`;
  return `${textish ? input : ''}
    ${fileish ? `<div class="drop" id="f-drop" tabindex="0" title="${L('בחירת קובץ', 'Choose a file')}">${ic('upload')} ${L('גררו לכאן קובץ, או לחצו לבחירה', 'Drag a file here, or click to choose')}
      <input type="file" id="f-file" hidden></div><div class="note" id="f-picked"></div>
      <button class="btn sm" type="button" onclick="gxPickFor(S.query.slot)" title="${L('פריט מהגלריה — הופך לגרסה הפעילה של המשבצת הזאת', "An item from the gallery — it becomes this slot's active version")}">${ic('image')}${L('בחירה מהגלריה', 'Choose from the gallery')}</button>` : ''}
    ${k === 'document' ? `<label for="f-exp">${L('בתוקף עד', 'Valid until')}</label><input type="date" id="f-exp">` : ''}
    ${textish && cons.max_len ? `<div class="note" id="f-count">0 / ${cons.max_len}</div>` : ''}
    <div class="row" style="margin-top:10px">
      <button class="btn sm primary" id="f-add-act" title="${L('הוספה והפיכה לפעילה — ואז תכנית פרסום', 'Add and make active — then a publishing plan')}">${ic('check')}${L('הוספה והפיכה לפעילה', 'Add and make active')}</button>
      <button class="btn sm" id="f-add" title="${L('שמירה כגרסה נוספת, בלי לשנות את הפעילה', 'Save as another version, without changing the active one')}">${L('שמירה כגרסה', 'Save as a version')}</button></div>`;
}

function wireSlotDrawer(s) {
  const d = $('d-body');
  d.querySelectorAll('[data-activate]').forEach((b) => b.onclick = () => busy(b, async () => {
    const r = await post(`api/assets/${b.dataset.activate}/activate`, {});
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('הגרסה פעילה — זו תכנית הפרסום', 'The version is active — this is the publishing plan'));
    withQuery({ slot: s.key, plan: b.dataset.activate });
  }));
  d.querySelectorAll('[data-archive]').forEach((b) => b.onclick = () => busy(b, async () => {
    const r = await api(`api/assets/${b.dataset.archive}`, { method: 'DELETE' });
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('הועבר לארכיון', 'Moved to the archive'));
    S.drawerKey = null; slotDrawer(s.key);
  }));
  const bp = $('b-plan');
  if (bp) bp.onclick = () => withQuery({ slot: s.key, plan: '1' });
  const fp = $('f-publish');
  if (fp) fp.onclick = () => withQuery({ slot: s.key, plan: '1' });
  const fpost = $('f-post');
  if (fpost) fpost.onclick = () => { S.postPrefill = { slot: s.key, assets: s.active ? [s.active.id] : [] }; withQuery({ slot: null, plan: null, post: s.key }); };
  const text = $('f-text');
  const count = $('f-count');
  if (text && count) text.oninput = () => { count.textContent = `${text.value.length} / ${(s.constraints || {}).max_len}`; };
  const color = $('f-color');
  if (color && text) { color.oninput = () => { text.value = color.value; }; text.oninput = () => { if (/^#[0-9a-f]{6}$/i.test(text.value)) color.value = text.value; }; }
  const drop = $('f-drop'), file = $('f-file');
  let picked = null;
  if (drop) {
    drop.onclick = () => file.click();
    drop.onkeydown = (e) => { if (e.key === 'Enter') file.click(); };
    file.onchange = () => { picked = file.files[0]; $('f-picked').textContent = picked ? `${L('נבחר:', 'Chosen:')} ${picked.name} (${Math.round(picked.size / 1024)}KB)` : ''; };
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); picked = e.dataTransfer.files[0]; $('f-picked').textContent = picked ? `${L('נבחר:', 'Chosen:')} ${picked.name}` : ''; };
  }
  const submit = (activate) => async () => {
    const fd = new FormData();
    if (picked) fd.append('file', picked);
    if (text && text.value.trim()) fd.append('text', text.value.trim());
    if (!picked && !(text && text.value.trim())) return binaTell(L('אין מה לשמור — הקלידו ערך או בחרו קובץ', 'Nothing to save — type a value or choose a file'), 'warn');
    const exp = $('f-exp');
    if (exp && exp.value) fd.append('expires_at', exp.value);
    if (picked) fd.append('title', picked.name.replace(/\.[^.]+$/, ''));
    if (activate) fd.append('activate', '1');
    const r = await api(`api/slots/${encodeURIComponent(s.key)}/assets`, { method: 'POST', body: fd });
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(activate ? L('נוסף והפך לפעיל — זו תכנית הפרסום', 'Added and made active — this is the publishing plan') : L('נשמר כגרסה', 'Saved as a version'));
    S.drawerKey = null;
    if (activate) withQuery({ slot: s.key, plan: r.body.asset.id }); else slotDrawer(s.key);
    refreshSoon();
  };
  const a1 = $('f-add-act'), a2 = $('f-add');
  if (a1) a1.onclick = () => busy(a1, submit(true));
  if (a2) a2.onclick = () => busy(a2, submit(false));
  bindPendingActions(d);
  d.querySelectorAll('[data-pubdone]').forEach((b) => b.onclick = () => busy(b, async () => {
    const r = await post(`api/publications/${b.dataset.pubdone}/done`, {});
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('סומן כבוצע', 'Marked as done')); S.drawerKey = null; slotDrawer(s.key);
  }));
  wireCopy(d);
  wirePostDone(d, () => { S.drawerKey = null; slotDrawer(s.key); });
}

async function showPlan(key, assetId) {
  const box = $('d-plan');
  if (!box) return;
  const r = await api(`api/slots/${encodeURIComponent(key)}/plan${assetId ? `?asset_id=${encodeURIComponent(assetId)}` : ''}`);
  if (!r.ok) { box.innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  const pl = r.body;
  const go = pl.items.filter((it) => it.action !== 'skip' && it.action !== 'manual');
  const manual = pl.items.filter((it) => it.action === 'manual').length;
  box.innerHTML = `<h4>${L('תכנית פרסום', 'Publishing plan')} <span class="note">${one(go.length, L('ערוץ אחד ישתנה', 'one channel will change'), L('ערוצים ישתנו', 'channels will change'))}${manual ? ` · ${one(manual, L('עדכון ידני אחד (סמנו כדי לעקוב)', 'one manual update (tick it to follow)'), L('עדכונים ידניים (סמנו כדי לעקוב)', 'manual updates (tick to follow)'))}` : ''} · ${L(`${pl.items.length - go.length - manual} לא`, `${pl.items.length - go.length - manual} unchanged`)}</span></h4>
    <div class="plan">${pl.items.map((it) => `<label class="pi ${it.action === 'skip' ? 'off' : ''}" style="margin:0">
      <input type="checkbox" data-i="${it.i}" ${it.action === 'skip' ? 'disabled' : (it.action === 'manual' ? '' : 'checked')} aria-label="${L('כלול', 'Include')} ${esc(it.channel_label)}">
      <div style="min-width:0"><div class="c">${esc(it.channel_label)}${it.field_label ? ` · ${esc(it.field_label)}` : ''}</div>
        <div class="w" title="${esc(it.why || '')}">${esc(it.why || (it.action === 'push' ? L('יעודכן אוטומטית ויאומת בקריאה חוזרת', 'Updated automatically and verified by reading it back') : ''))}</div></div>
      <span>${chip(ACTION_HE[it.action], ACTION_CLS[it.action], it.action)}${it.needs === 'bind' ? ` <a class="btn sm ghost" href="javascript:openChannel('${esc(it.channel)}')">${L('חיבור', 'Link')}</a>` : ''}</span>
    </label>`).join('')}</div>
    <label class="row note" style="margin:10px 0 0" title="${L('לתסריט דפדפן שעוד לא אומת: הבעלים צופה בדפדפן של הלשכה', "For a browser script not yet verified: the owner watches the office's browser")}"><input type="checkbox" id="p-watch" style="width:auto"> ${L('אני צופה בדפדפן הלשכה (לתסריט דפדפן שעוד לא אומת)', "I am watching the office's browser (for a browser script not yet verified)")}</label>`;
  // while a plan is open, the drawer's primary action IS "publish this plan" — one button, in the footer
  const foot = $('d-foot');
  if (foot) foot.innerHTML = `<button class="btn sm primary" id="p-go" title="${L('שליחה לכל הערוצים המסומנים', 'Send to every ticked channel')}">${ic('send')}${L('פרסום לערוצים המסומנים', 'Publish to the ticked channels')}</button>
    <button class="btn sm ghost" id="p-cancel" title="${L('סגירת התכנית בלי לפרסם', 'Close the plan without publishing')}">${L('לא עכשיו', 'Not now')}</button>
    <span class="spacer"></span><span class="note">${L('כל ערוץ מקבל את הגודל והמגבלות שלו', 'Each channel gets its own size and limits')}</span>`;
  const cancel = $('p-cancel');
  if (cancel) cancel.onclick = () => withQuery({ slot: key, plan: null });
  box.scrollIntoView({ block: 'start', behavior: 'smooth' });
  $('p-go').onclick = () => busy($('p-go'), async () => {
    const choose = [...box.querySelectorAll('input[data-i]:checked')].map((x) => +x.dataset.i);
    if (!choose.length) return binaTell(L('לא סומן אף ערוץ', 'No channel is ticked'), 'warn');
    const r2 = await post(`api/slots/${encodeURIComponent(key)}/publish`, { asset_id: pl.asset_id, choose, watch: $('p-watch').checked });
    if (!r2.ok) return binaTell(errText(r2.body), 'bad');
    binaTell(L(`הפרסום יצא ל-${one(choose.length, 'ערוץ אחד', 'ערוצים')} — ההתקדמות כאן`, `Publishing went out to ${one(choose.length, 'one channel', 'channels')} — the progress is here`));
    S.drawerKey = null;
    withQuery({ slot: key, plan: null });
    refreshSoon();
  });
}

function publicationsList(rows) {
  return `<div class="plan">${rows.map((p) => {
    const r = p.result || {};
    const manual = p.state === 'needs_owner' ? `<div class="row" style="margin-top:6px">${r.url ? `<a class="btn sm" href="${esc(r.url)}" target="_blank" rel="noopener">${ic('external')}${L('פתיחה', 'Open')}</a>` : ''}
      <button class="btn sm ghost" data-pubdone="${esc(p.id)}" title="${L('סימון שביצעתם את העדכון', 'Mark that you made the update')}">${ic('check')}${L('בוצע', 'Done')}</button></div>` : '';
    const verify = p.state === 'ok' && r.verify ? Object.entries(r.verify).map(([f, v]) => v && v.match ? chip(L('אומת בקריאה חוזרת', 'Verified by reading back'), 'ok', f) : '').join('') : '';
    return `<div class="pi" style="grid-template-columns:auto minmax(0,1fr)"><span>${stateChip(p.state)}</span>
      <div style="min-width:0"><div class="c">${esc(p.channel_label)}${p.field_label ? ` · ${esc(p.field_label)}` : ''} ${verify}
        ${r.url && p.state === 'ok' ? `<a href="${esc(r.url)}" target="_blank" rel="noopener" class="note">${L('צפייה', 'View')}</a>` : ''}</div>
        ${p.state === 'failed' ? `<div class="w" style="white-space:normal;color:var(--red)">${esc(r.error || L('נכשל', 'Failed'))}${r.how ? ` — ${esc(r.how)}` : ''}</div>` : ''}
        ${manual}</div></div>`;
  }).join('')}</div>`;
}

// A listing or print channel (Product Hunt, Google Business, a printed menu) has no automation yet:
// the card carries the text and the files, and the owner marks it done. Social networks never get
// this card — they go through the office browser (social-list).
function manualCard(h, postDone) {
  const files = (h.files || []).map((f) => f.file_url ? `<a class="btn sm" href="${esc(f.file_url)}" download>${ic('download')}${L('קובץ', 'File')}</a>` : '').join('');
  return `<div class="manualcard"><div class="c">${esc(h.title || L('עדכון ידני', 'A manual update'))}</div>
    <div class="note">${esc(h.instructions || '')}</div>
    ${h.text ? `<div class="copybox" style="margin:6px 0"><code>${esc(h.text)}</code><button class="icbtn" data-copy="${esc(h.text)}" title="${L('העתקה', 'Copy')}">${ic('copy')}</button></div>` : ''}
    <div class="row">${h.url ? `<a class="btn sm" href="${esc(h.url)}" target="_blank" rel="noopener">${ic('external')}${L('פתיחת העמוד', 'Open the page')}</a>` : ''}${files}
      ${postDone ? `<button class="btn sm ghost" data-postdone="${esc(postDone)}" title="${L('סימון שפרסמתם בערוץ הזה', 'Mark that you posted in this channel')}">${ic('check')}${L('בוצע', 'Done')}</button>` : ''}</div></div>`;
}
function wireCopy(root) {
  root.querySelectorAll('[data-copy]').forEach((b) => b.onclick = async () => {
    try { await navigator.clipboard.writeText(b.dataset.copy); binaTell(L('הועתק', 'Copied')); } catch (e) { binaTell(L('ההעתקה נחסמה בדפדפן', 'The browser blocked the copy'), 'bad'); }
  });
}

function postsList(posts) {
  return `<div class="plan">${posts.map((p) => `<div class="pi" style="grid-template-columns:auto minmax(0,1fr)">${stateChip(p.state)}
    <div style="min-width:0"><div class="c">${esc((p.text || '').slice(0, 90) || L('פוסט', 'Post'))}</div>
    <div class="chips" style="margin-top:4px">${Object.entries(p.results || {}).map(([c, r]) => chip(`${chName(c)}: ${STATE_HE[r.state] || r.state}`, STATE_CLS[r.state] || '', r.error || '')).join('')}</div>
    ${Object.entries(p.results || {}).filter(([, r]) => r.state === 'needs_owner' && r.manual).map(([c, r]) => manualCard(r.manual, `${p.id}|${c}`)).join('')}</div></div>`).join('')}</div>`;
}
function wirePostDone(root, after) {
  root.querySelectorAll('[data-postdone]').forEach((b) => b.onclick = () => busy(b, async () => {
    const [pid, ch] = b.dataset.postdone.split('|');
    const r = await post(`api/posts/${pid}/done`, { channel: ch });
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('סומן כבוצע', 'Marked as done'));
    after();
  }));
}

async function newSlotDrawer(sec) {
  S.drawerKey = 'new';
  drawer(L('משבצת חדשה', 'New slot'), `${L('בקטע', 'In the section')} ${esc(SECTION_HE[sec])}`, `
    <label for="n-label">${L('שם המשבצת', 'The slot name')}</label><input id="n-label" placeholder="${L('למשל: כותרת עמוד האודות', 'For example: the About page title')}">
    <label for="n-key">${L('מפתח (מופיע בעמודי האתר כ-data-da)', 'Key (appears in the site pages as data-da)')}</label><input id="n-key" class="mono" value="${esc(sec)}." >
    <label for="n-kind">${L('סוג', 'Kind')}</label><select id="n-kind">${Object.entries(KIND_HE).filter(([k]) => !['page', 'thread', 'email_msg', 'livestream'].includes(k)).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
    <label class="row" style="margin-top:12px"><input type="checkbox" id="n-site" style="width:auto" checked> ${L('מופיע באתר', 'Shown on the site')}</label>`,
  `<button class="btn sm primary" id="n-save">${ic('plus')}${L('יצירה', 'Create')}</button>`);
  $('n-save').onclick = () => busy($('n-save'), async () => {
    const r = await post('api/slots', { key: $('n-key').value.trim(), label: $('n-label').value.trim(), kind: $('n-kind').value,
      targets: $('n-site').checked ? [{ channel: 'website' }] : [] });
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('המשבצת נוצרה', 'The slot was created'));
    openSlot(r.body.key);
  });
}

/* ── media: timeline, gallery, posts ──────────────────────────────────────────────────────── */
async function pageMedia(tab) {
  header(L('מדיה', 'Media'), L('ציר הזמן של היחידות שהתבניות הגדירו, הגלריה של כל מה שנוצר — כולל מה שעזריה יצרה — והפוסטים.',
    'The timeline of the units the blueprints defined, the gallery of everything made — including what Azaria made — and the posts.'),
    `<div class="tabs" style="margin:0">
      <a class="btn sm ${tab === 'timeline' ? 'on' : ''}" href="#/media">${ic('calendar')}${L('ציר זמן', 'Timeline')}</a>
      <a class="btn sm ${tab === 'gallery' ? 'on' : ''}" href="#/media/gallery">${ic('image')}${L('גלריה', 'Gallery')}</a>
      <a class="btn sm ${tab === 'posts' ? 'on' : ''}" href="#/media/posts">${ic('send')}${L('פוסטים', 'Posts')}</a></div>`);
  if (!S.ov) await loadOverview();
  if (tab === 'gallery') return mediaGallery();
  if (tab === 'posts') return mediaPosts();
  return mediaTimeline();
}

async function mediaTimeline() {
  const r = await api('api/slots?section=media');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  const slots = r.body.slots;
  const d0 = (S.ov.settings || {}).launch_date || '';
  const tailApplied = (S.ov.blueprints || []).some((b) => b.id === 'startup-tail' && b.applied);
  const phases = {};
  slots.forEach((s) => {
    const p = s.plan || {};
    const id = p.phase || s.grp || 'other';
    const ph = phases[id] = phases[id] || { id, name: p.phase_name || { he: grpHe(id) }, order: p.phase_order || (id === 'inbox' ? -1 : id === 'calendar' ? 90 : 50), window: p.window, units: [] };
    ph.units.push(s);
  });
  const list = Object.values(phases).sort((a, b) => a.order - b.order);
  const bar = tailApplied ? `<div class="card"><div class="row"><b>${L('יום ההשקה (D0)', 'Launch day (D0)')}</b>
      <input type="date" id="d0" value="${esc(d0)}" style="width:180px" aria-label="${L('יום ההשקה', 'Launch day')}">
      <button class="btn sm primary" id="d0-save" title="${L('מתארך מחדש את כל היחידות של זנב הסטארט־אפ', "Re-dates every unit of the startup tail")}">${ic('calendar')}${L('עדכון התאריכים', 'Update the dates')}</button>
      <span class="note">${L('כל יחידה בציר מתוארכת ממנו (D−180 … D+365).', 'Every unit on the timeline is dated from it (D−180 … D+365).')}</span></div></div>` : '';
  // (no early return for an empty timeline: the date bar above it is shown either way, and its button was
  // bound only further down — shown and dead)
  $('view').innerHTML = bar + (list.map((ph) => {
    const filled = ph.units.filter((u) => u.count).length;
    return `<div class="card"><h3>${esc(lbl(ph.name))} <span class="hint">${ph.window ? `<span class="mono">${esc(ph.window)}</span> · ` : ''}${L(`${filled} מתוך ${ph.units.length} התחילו`, `${filled} of ${ph.units.length} started`)}</span></h3>
      <div>${ph.units.map((u) => {
        const p = u.plan || {};
        const due = p.due ? `<div class="due ${new Date(p.due) < new Date() && !u.count ? 'past' : ''}">${esc(fmtDate(p.due))}</div>` : `<div class="due none">${p.recurring ? L('קבוע', 'Recurring') : (p.timing ? L('לפי אירוע', 'By event') : '—')}</div>`;
        const specs = (p.assets || []).map((a) => KIND_HE[a.kind] || a.kind);
        return `<div class="unit" data-key="${esc(u.key)}" tabindex="0" title="${esc(u.key)}">${due}
          <div style="min-width:0"><div class="nm">${esc(lbl(u.label))}</div><div class="sub">${esc([...new Set(specs)].join(' · ') || (EN ? (u.brief || {}).en : (u.brief || {}).he) || '')}</div></div>
          <div class="end">${u.count ? chip(one(u.count, L('פריט אחד', 'one item'), L('פריטים', 'items')), 'ok') : chip(L('ריק', 'Empty'), 'plain')}${(p.channels || []).length ? chip(one(p.channels.length, L('ערוץ אחד', 'one channel'), L('ערוצים', 'channels')), 'plain') : ''}</div></div>`;
      }).join('')}</div></div>`;
  }).join('') || `<div class="card"><div class="empty">${L('אין עדיין יחידות מדיה. <a href="#/blueprints">החילו תבנית</a>.', 'No media units yet. <a href="#/blueprints">Apply a blueprint</a>.')}</div></div>`);
  $('view').querySelectorAll('.unit').forEach((el) => { el.onclick = () => openSlot(el.dataset.key); el.onkeydown = (e) => { if (e.key === 'Enter') openSlot(el.dataset.key); }; });
  const save = $('d0-save');
  if (save) save.onclick = () => busy(save, async () => {
    const v = $('d0').value;
    if (!v) return binaTell(L('בחרו תאריך', 'Choose a date'), 'warn');
    const r2 = await post('api/blueprints/startup-tail/apply', { params: { launch_date: v } });
    if (!r2.ok) return binaTell(errText(r2.body), 'bad');
    binaTell(L('התאריכים עודכנו', 'The dates were updated')); S.ov = null; await loadOverview(); route();
  });
}

async function mediaGallery() {
  const r = await api('api/media');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  const items = r.body.assets;
  S.sel = S.sel || new Set();
  if (!items.length) { $('view').innerHTML = `<div class="card"><div class="empty">${L('הגלריה ריקה. מדיה שעזריה יוצרת נכנסת לכאן, וכל קובץ שמעלים ליחידת מדיה.', 'The gallery is empty. Media Azaria makes lands here, and every file uploaded to a media unit.')}</div></div>`; return; }
  $('view').innerHTML = `<div class="card"><h3>${L('הגלריה', 'The gallery')} <span class="hint">${one(items.length, L('פריט אחד', 'one item'), L('פריטים', 'items'))} · ${L('סמנו כדי לפרסם יחד', 'tick to post together')}</span>
      <button class="btn sm primary" id="g-post" title="${L('פוסט עם הפריטים המסומנים', 'A post with the ticked items')}">${ic('send')}${L('פוסט עם המסומנים', 'Post the ticked')}</button></h3>
    <div class="gallery">${items.map((a) => `<button class="tile ${S.sel.has(a.id) ? 'sel' : ''}" data-id="${esc(a.id)}" data-slot="${esc(a.slot_key)}" title="${esc(a.slot_label || a.slot_key)}">
      <div class="pic">${a.file && /^image\//.test(a.mime || '') ? `<img src="${esc(a.thumb)}" alt="" loading="lazy">`
        : a.file && /^video\//.test(a.mime || '') ? `<video src="${esc(a.file)}" muted></video>` : `<div class="txt">${esc((a.text || a.title || '').slice(0, 220))}</div>`}</div>
      <div class="meta"><b>${esc(a.title || a.slot_label || KIND_HE[a.kind])}</b><span class="note">${esc(a.slot_label || '')}</span>
      <span>${chip(SOURCE_HE[a.source] || a.source, a.source === 'agent' ? 'owner' : 'plain')}</span></div></button>`).join('')}</div></div>`;
  $('view').querySelectorAll('.tile').forEach((t) => {
    t.onclick = (e) => {
      if (e.shiftKey || e.metaKey || S.sel.size) { S.sel.has(t.dataset.id) ? S.sel.delete(t.dataset.id) : S.sel.add(t.dataset.id); t.classList.toggle('sel'); return; }
      openSlot(t.dataset.slot);
    };
    t.oncontextmenu = (e) => { e.preventDefault(); S.sel.has(t.dataset.id) ? S.sel.delete(t.dataset.id) : S.sel.add(t.dataset.id); t.classList.toggle('sel'); };
  });
  $('g-post').onclick = () => {
    if (!S.sel.size) return binaTell(L('סמנו פריטים (Shift+לחיצה) או פתחו יחידה ולחצו „פוסט”', 'Tick items (Shift+click) or open a unit and press “Post”'), 'warn');
    S.postPrefill = { assets: [...S.sel] };
    withQuery({ post: 'new' });
  };
}

async function mediaPosts() {
  const r = await api('api/posts');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  const posts = r.body.posts;
  $('view').innerHTML = `<div class="card"><h3>${L('פוסטים', 'Posts')} <button class="btn sm primary" id="p-new">${ic('plus')}${L('פוסט חדש', 'New post')}</button></h3>
    ${posts.length ? postsList(posts) : `<div class="empty">${L('עוד לא פורסם פוסט.', 'No post has been published yet.')}</div>`}</div>`;
  $('p-new').onclick = () => { S.postPrefill = { assets: [] }; withQuery({ post: 'new' }); };
  wireCopy($('view'));
  wirePostDone($('view'), () => route());
}

async function postDrawer(which) {
  S.drawerKey = 'post:' + which;
  const pre = S.postPrefill || {};
  if (!S.ov) await loadOverview();
  const slotKey = which && which !== 'new' ? which : pre.slot;
  let assets = [];
  let unitChannels = new Set();
  if (slotKey) {
    const r = await api(`api/slots/${encodeURIComponent(slotKey)}`);
    if (r.ok) { assets = r.body.assets || []; unitChannels = new Set(((r.body.plan || {}).channels) || []); }
  } else if ((pre.assets || []).length) {
    const r = await api('api/media');
    if (r.ok) assets = r.body.assets.filter((a) => pre.assets.includes(a.id));
  }
  const chosen = new Set(pre.assets && pre.assets.length ? pre.assets : assets.filter((a) => a.file).slice(0, 1).map((a) => a.id));
  const textAsset = assets.find((a) => a.text && !a.file);
  const channels = (S.ov.channels || []).filter((c) => c.kind === 'social' || c.kind === 'listing');
  const socials = channels.filter((c) => c.kind === 'social');
  drawer(L('פוסט', 'Post'), slotKey ? `${L('מהמשבצת', 'From the slot')} <span class="mono">${esc(slotKey)}</span>` : L('מהגלריה', 'From the gallery'), `
    <label for="pt">${L('הטקסט', 'The text')}</label><textarea id="pt" placeholder="${L('מה לפרסם', 'What to post')}">${esc(textAsset ? textAsset.text : '')}</textarea>
    <div class="note" id="pt-n"></div>
    ${assets.filter((a) => a.file).length ? `<label>${L('מדיה', 'Media')}</label><div class="gallery" style="grid-template-columns:repeat(auto-fill,minmax(96px,1fr))">${assets.filter((a) => a.file).map((a) => `
      <button class="tile ${chosen.has(a.id) ? 'sel' : ''}" data-pick="${esc(a.id)}" title="${esc(a.title || '')}"><div class="pic">${/^image\//.test(a.mime || '') ? `<img src="${esc(a.thumb)}" alt="">` : `<div class="txt">${esc(KIND_HE[a.kind] || a.kind)}</div>`}</div></button>`).join('')}</div>` : ''}
    <label>${L('ערוצים', 'Channels')}</label>
    <div class="plan">${socials.map((c) => `<label class="pi ${c.bound ? '' : 'off'}" style="margin:0"><input type="checkbox" data-ch="${esc(c.id)}" ${c.bound && (unitChannels.size ? unitChannels.has(c.id) : true) ? 'checked' : ''} ${c.bound ? '' : 'disabled'}>
      <div style="min-width:0"><div class="c">${esc(lbl(c.label))}</div><div class="w">${esc(chState(c).he)}</div></div>${monoTile(c)}</label>`).join('')}
    ${channels.filter((c) => c.kind === 'listing' && unitChannels.has(c.id)).map((c) => `<label class="pi" style="margin:0"><input type="checkbox" data-ch="${esc(c.id)}">
      <div style="min-width:0"><div class="c">${esc(lbl(c.label))}</div><div class="w">${L('ידני — הטקסט והקבצים מוכנים בכרטיס', 'Manual — the text and the files are ready on the card')}</div></div><span></span></label>`).join('')}</div>
    <label class="row note" style="margin-top:10px"><input type="checkbox" id="p-watch2" style="width:auto"> ${L('אני צופה בדפדפן הלשכה (לתסריט דפדפן שעוד לא אומת)', "I am watching the office's browser (for a browser script not yet verified)")}</label>`,
  `<button class="btn sm primary" id="pt-go">${ic('send')}${L('פרסום', 'Publish')}</button><span class="note">${L('כל ערוץ מקבל את הגודל והמגבלות שלו', 'Each channel gets its own size and limits')}</span>`);
  const t = $('pt');
  const count = () => { $('pt-n').textContent = `${one(t.value.length, L('תו אחד', 'one character'), L('תווים', 'characters'))}${t.value.length > 280 ? L(' · ב-X ייחתך ל-280', ' · X cuts it to 280') : ''}`; };
  t.oninput = count; count();
  $('d-body').querySelectorAll('[data-pick]').forEach((b) => b.onclick = () => { chosen.has(b.dataset.pick) ? chosen.delete(b.dataset.pick) : chosen.add(b.dataset.pick); b.classList.toggle('sel'); });
  $('pt-go').onclick = () => busy($('pt-go'), async () => {
    const chans = [...$('d-body').querySelectorAll('input[data-ch]:checked')].map((x) => x.dataset.ch);
    if (!chans.length) return binaTell(L('לא נבחר ערוץ', 'No channel was chosen'), 'warn');
    const r = await post('api/posts', { slot: slotKey || null, asset_ids: [...chosen], text: t.value, channels: chans, watch: $('p-watch2').checked });
    if (!r.ok) return binaTell(errText(r.body), 'bad');
    binaTell(L('הפוסט יצא — ההתקדמות בעמוד הפוסטים', 'The post went out — the progress is on the posts page'));
    S.sel = new Set();
    closeDrawer();
    go('/media/posts');
  });
}

/* ── channels ─────────────────────────────────────────────────────────────────────────────── */
function openChannel(id) { withQuery({ ch: id, slot: null, plan: null }); }
window.openChannel = openChannel;

async function pageChannels() {
  header(L('ערוצים', 'Channels'), L('איפה העסק מופיע, ואיזה חשבון או אתר עומד מאחורי כל ערוץ. החשבונות עצמם מחוברים ביישום „רשתות חברתיות”.',
    'Where the business appears, and which account or site stands behind each channel. The accounts themselves are linked in the “Social networks” app.'),
    `<a class="btn sm" href="../social-list/" target="_top" title="${L('חיבור חשבונות ברשתות החברתיות', 'Link accounts on the social networks')}">${ic('external')}${L('רשתות חברתיות', 'Social networks')}</a>`);
  const r = await api('api/channels');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  await loadOverview();
  const all = (S.ov.channels || []);
  const core = all.filter((c) => c.core);
  const other = all.filter((c) => !c.core);
  $('view').innerHTML = `${r.body.social_error ? `<div class="issue">${esc(r.body.social_error)}</div>` : ''}
    <div class="card"><h3>${L('הערוצים הראשיים', 'The main channels')} <span class="hint">${L(`${one(core.filter((c) => c.bound).length, 'אחד', 'מתוך')} ${core.length} מחוברים`, `${core.filter((c) => c.bound).length} of ${core.length} linked`)}</span></h3>
      <div class="chgrid">${core.map((c) => channelCard(c)).join('')}</div></div>
    ${other.length ? `<div class="card"><h3>${L('עוד מקומות שהעסק מופיע בהם', 'More places the business appears')} <span class="hint">${L('רישומים, דפוס ומסמכים — הלשכה עוקבת, העדכון ידני', 'Listings, print and documents — the office tracks them, the update is manual')}</span></h3>
      <div class="tscroll"><table class="t"><thead><tr><th>${L('ערוץ', 'Channel')}</th><th>${L('סוג', 'Kind')}</th><th>${L('כתובת', 'Address')}</th><th></th></tr></thead><tbody>${other.map((c) => `<tr>
        <td><b>${esc(lbl(c.label))}</b></td><td>${esc(KINDCH_HE[c.kind] || c.kind)}</td>
        <td>${c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noopener" class="mono">${esc(c.url.replace(/^https?:\/\//, '').slice(0, 40))}</a>` : '<span class="note">—</span>'}</td>
        <td><button class="btn sm ghost" onclick="openChannel('${esc(c.id)}')">${L('עריכה', 'Edit')}</button></td></tr>`).join('')}</tbody></table></div></div>` : ''}`;
}
function channelCard(c) {
  const acc = c.account, st = chState(c);
  return `<div class="ch"><div class="top">${monoTile(c)}<div style="min-width:0;flex:1"><div class="name">${esc(lbl(c.label))}</div>
      <div class="acct" dir="auto" title="${esc(st.who)}">${esc(st.who)}</div></div>
      ${chip(st.he, st.cls, st.tip)}</div>
    <div class="row">${acc && acc.test ? chip(L('רשת בדיקה', 'Test network'), 'owner', L('חזרה גנרלית לפני החשבון האמיתי', 'A dress rehearsal before the real account')) : ''}${chip(c.lang === 'en' ? L('אנגלית', 'English') : L('עברית', 'Hebrew'), 'plain', L('שפת הערוץ', "The channel's language"))}
      <span class="spacer"></span><button class="btn sm" onclick="openChannel('${esc(c.id)}')">${c.bound ? L('החלפה', 'Replace') : L('חיבור', 'Link')}</button></div></div>`;
}

async function channelDrawer(id) {
  S.drawerKey = 'ch:' + id;
  const r = await api('api/channels');
  if (!r.ok) return binaTell(errText(r.body), 'bad');
  const c = r.body.channels.find((x) => x.id === id);
  if (!c) return binaTell(L('ערוץ לא נמצא', 'The channel was not found'), 'bad');
  let bind = '';
  if (c.kind === 'social') {
    const accs = (r.body.accounts || []).filter((a) => a.platform === c.platform || a.test);
    bind = `<label for="c-acc">${L('החשבון', 'The account')}</label><select id="c-acc"><option value="">${L('— ללא —', '— none —')}</option>${accs.map((a) => `<option value="${esc(a.id)}" ${a.id === c.account_id ? 'selected' : ''}>${esc(accName(a))} · ${esc(kindHe(a.kind))}${a.test ? L(' · רשת בדיקה', ' · test network') : ''}</option>`).join('')}</select>
      <div class="note" style="margin-top:6px">${accs.length ? '' : L('אין עדיין חשבון לפלטפורמה הזו. ', 'There is no account for this platform yet. ')}${L('חשבונות מחברים ב', 'Accounts are linked in the ')}<a href="../social-list/" target="_top">${L('רשתות חברתיות', 'Social networks')}</a> ${L('— דרך API, דרך הדפדפן של הלשכה, או כהכנה ולחיצה.', "app — through an API, through the office's browser, or as prepare-and-click.")}</div>`;
  } else if (c.kind === 'website') {
    const sites = r.body.sites || [];
    bind = `<label for="c-site">${L('האתר', 'The site')}</label><select id="c-site"><option value="">${L('— ללא —', '— none —')}</option>${sites.map((s) => `<option value="${esc(s.id)}" ${s.id === c.site_id ? 'selected' : ''}>${esc(s.name || s.id)}</option>`).join('')}</select>
      <div class="note" style="margin-top:6px">${sites.length ? '' : L('יישום האתרים לא החזיר אתרים. ', 'The Sites app returned no sites. ')}${L('כל טקסט ותמונה באתר שמסומנים ב-', 'Every text and image on the site marked with ')}<span class="mono">data-da="${L('מפתח', 'key')}"</span> ${L('מתעדכנים מהמשבצת באותו מפתח.', 'is updated from the slot with that key.')}</div>
      <label for="c-url">${L('כתובת האתר', 'Site address')}</label><div class="row"><input id="c-url" class="mono" value="${esc(c.url || '')}" placeholder="https://" style="flex:1">
      <button class="btn sm" id="c-scan" title="${L('אילו טקסטים ותמונות בעמוד כבר ממופים למשבצות, ואילו עוד כתובים ביד', 'Which texts and images on the page are already mapped to slots, and which are still written by hand')}">${L('סריקת העמוד', 'Scan the page')}</button></div>
      <div id="c-scan-out"></div>`;
  } else {
    bind = `<label for="c-url">${L('כתובת', 'Address')}</label><input id="c-url" class="mono" value="${esc(c.url || '')}" placeholder="https://">`;
  }
  drawer(esc(lbl(c.label)), esc(KINDCH_HE[c.kind] || c.kind), `${bind}
    <label for="c-lang">${L('שפת הערוץ', "The channel's language")}</label><select id="c-lang"><option value="he" ${c.lang !== 'en' ? 'selected' : ''}>${L('עברית', 'Hebrew')}</option><option value="en" ${c.lang === 'en' ? 'selected' : ''}>${L('אנגלית', 'English')}</option></select>
    <div class="note" style="margin-top:4px">${L('קובע איזו גרסת שם ותיאור (עברית או אנגלית) מגיעה לערוץ הזה.', 'Decides which version of the name and description (Hebrew or English) goes to this channel.')}</div>
    <label class="row" style="margin-top:12px"><input type="checkbox" id="c-en" style="width:auto" ${c.enabled ? 'checked' : ''}> ${L('הערוץ פעיל', 'The channel is active')}</label>`,
  `<button class="btn sm primary" id="c-save">${ic('check')}${L('שמירה', 'Save')}</button>`);
  const scanBtn = $('c-scan');
  if (scanBtn) scanBtn.onclick = () => busy(scanBtn, async () => {
    const url = $('c-url').value.trim();
    if (!url) return binaTell(L('הקלידו את כתובת האתר', 'Type the site address'), 'warn');
    const r2 = await post('api/site-kit/scan', { url });
    if (!r2.ok) return binaTell(errText(r2.body), 'bad');
    $('c-scan-out').innerHTML = siteScanView(r2.body);
  });
  $('c-save').onclick = () => busy($('c-save'), async () => {
    const body = { lang: $('c-lang').value, enabled: $('c-en').checked };
    if ($('c-acc')) body.account_id = $('c-acc').value || null;
    if ($('c-site')) body.site_id = $('c-site').value || null;
    if ($('c-url')) body.url = $('c-url').value.trim() || null;
    const r2 = await put(`api/channels/${encodeURIComponent(id)}`, body);
    if (!r2.ok) return binaTell(errText(r2.body), 'bad');
    binaTell(L('הערוץ נשמר', 'The channel was saved')); closeDrawer(); S.ov = null; route();
  });
}

function siteScanView(sc) {
  const WHAT = { text: L('טקסט', 'Text'), src: L('תמונה', 'Image'), href: L('קישור', 'Link'), content: L('מטא', 'Meta'), alt: L('טקסט חלופי', 'Alt text') };
  const mapped = sc.mapped || [];
  const un = sc.unmapped || [];
  return `<section><h4>${L('ממופה למשבצות', 'Mapped to slots')} <span class="note">${mapped.length}</span></h4>
    ${mapped.length ? `<div class="plan">${mapped.map((m) => `<div class="pi" style="grid-template-columns:auto minmax(0,1fr) auto">
      ${chip(WHAT[m.what] || m.what, 'plain')}<div style="min-width:0"><div class="c">${esc(m.label || m.key)}</div>
      <div class="w" title="${esc(m.current)}">${L('באתר:', 'On the site:')} ${esc(m.current || '—')}</div></div>
      ${!m.known ? chip(L('משבצת לא קיימת', 'No such slot'), 'bad', m.key) : m.active == null ? chip(L('אין ערך פעיל', 'No active value'), 'plain') : chip(L('יתעדכן', 'Will update'), 'ok')}</div>`).join('')}</div>`
      : `<div class="note">${L('העמוד עוד לא מסמן אף טקסט או תמונה ב-data-da.', 'The page marks no text or image with data-da yet.')}</div>`}</section>
    <section><h4>${L('עוד כתוב ביד', 'Still written by hand')} <span class="note">${one(un.length, L('טקסט/תמונה אחד שאינו משבצת', 'one text/image that is not a slot'), L('טקסטים ותמונות שאינם משבצות', 'texts and images that are not slots'))}</span></h4>
    ${un.length ? `<div class="plan">${un.slice(0, 40).map((u) => `<div class="pi" style="grid-template-columns:auto minmax(0,1fr)">
      ${chip(WHAT[u.what] || u.what, 'plain', u.tag)}<div class="w" style="white-space:normal" title="${esc(u.current)}">${esc(u.current)}</div></div>`).join('')}</div>` : `<div class="note">${L('הכל ממופה.', 'Everything is mapped.')}</div>`}</section>`;
}

async function pendingDrawer() {
  S.drawerKey = 'pending';
  await loadOverview();
  drawer(L('ממתין לך', 'Waiting for you'), L('עדכונים ידניים והרצות שמחכות לך', 'Manual updates and runs that wait for you'), pendingList(S.ov.pending || []));
  bindPendingActions($('d-body'));
}

/* ── blueprints ───────────────────────────────────────────────────────────────────────────── */
async function pageBlueprints() {
  header(L('תבניות', 'Blueprints'), L('סט מוכן של משבצות לסוג העסק — מתוך מחקר. תבנית מוסיפה משבצות וערוצים, ולעולם לא נוגעת בנכסים שכבר בחרתם.',
    "A ready set of slots for the kind of business — from research. A blueprint adds slots and channels, and never touches assets you already chose."));
  const r = await api('api/blueprints');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  $('view').innerHTML = `<div class="cards">${r.body.blueprints.map((b) => {
    const c = b.counts;
    return `<div class="card bp"><h3>${esc(lbl(b.name))} ${b.applied ? chip(L('הוחלה', 'Applied'), 'ok', L('הוחלה ', 'Applied ') + fmtAgo(b.applied.applied_at)) : ''}</h3>
      <div>${esc(lbl(b.summary))}</div>
      <div class="kv">${[[L('זיהוי', 'Identity'), c.by_section.identity || 0], [L('תוכן', 'Content'), c.by_section.content || 0], [L('מדיה', 'Media'), c.by_section.media || 0],
        c.phases ? [L('שלבים', 'Phases'), c.phases] : null, b.extends.length ? [L('מרחיבה את', 'Extends'), b.extends.join(', ')] : null].filter(Boolean)
        .map(([k, v]) => `<div><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join('')}</div>
      <div class="note">${L('מקורות:', 'Sources:')} ${b.sources.map((s) => `<span class="mono">${esc(s.replace('research/', ''))}</span>`).join(' · ')}</div>
      <div class="row" style="margin-top:10px"><button class="btn sm primary" data-apply="${esc(b.id)}" title="${L('יצירת המשבצות של התבנית', "Create the blueprint's slots")}">${ic('layers')}${b.applied ? L('החלה מחדש', 'Apply again') : L('החלת התבנית', 'Apply the blueprint')}</button>
        <button class="btn sm ghost" onclick="withQuery({bp:'${esc(b.id)}'})">${L('פרטים', 'Details')}</button></div></div>`;
  }).join('')}</div>`;
  $('view').querySelectorAll('[data-apply]').forEach((btn) => btn.onclick = () => withQuery({ bp: btn.dataset.apply }));
}
window.withQuery = withQuery;

async function blueprintDrawer(id) {
  S.drawerKey = 'bp:' + id;
  const r = await api(`api/blueprints/${encodeURIComponent(id)}`);
  if (!r.ok) return binaTell(errText(r.body), 'bad');
  const b = r.body;
  const needsD0 = (b.params || []).some((p) => p.id === 'launch_date');
  const d0 = ((b.applied || {}).params || {}).launch_date || (S.ov && S.ov.settings && S.ov.settings.launch_date) || '';
  drawer(esc(lbl(b.name)), esc(lbl(b.summary)), `
    <section><div class="kv">${[[L('משבצות', 'Slots'), b.counts.slots], [L('יחידות מדיה', 'Media units'), b.counts.units], [L('לוח שנה', 'Calendar'), b.counts.calendar], [L('שרשרת', 'Chain'), b.chain.join(L(' ← ', ' → '))]]
      .map(([k, v]) => `<div><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div></div>`).join('')}</div>
      ${needsD0 ? `<label for="bp-d0">${L('יום ההשקה (D0) — ממנו מתוארכות היחידות', 'Launch day (D0) — the units are dated from it')}</label><input type="date" id="bp-d0" value="${esc(d0)}">` : ''}</section>
    ${(b.phases || []).length ? `<section><h4>${L('השלבים', 'The phases')}</h4>${b.phases.map((p) => `<div class="pi" style="grid-template-columns:minmax(0,1fr) auto;margin-bottom:6px">
      <div style="min-width:0"><div class="c">${esc(lbl(p.name))}</div><div class="w">${esc((p.units || []).map((u) => lbl(u.name)).join(' · '))}</div></div>
      <span class="mono note">${esc(p.window || '')}</span></div>`).join('')}</section>` : ''}
    ${(b.slots || []).length ? `<section><h4>${L('המשבצות של התבנית עצמה', "The blueprint's own slots")} <span class="note">${b.slots.length}</span></h4>
      <div class="chips">${b.slots.slice(0, 60).map((s) => chip(lbl(s.label), 'plain', s.key)).join('')}${b.slots.length > 60 ? chip(L(`ועוד ${b.slots.length - 60}`, `and ${b.slots.length - 60} more`), 'plain') : ''}</div></section>` : ''}
    ${(b.calendar || []).length ? `<section><h4>${L('לוח השנה', 'The calendar')}</h4><div class="chips">${b.calendar.map((c) => chip(lbl(c.name), 'plain', c.trigger)).join('')}</div></section>` : ''}`,
  `<button class="btn sm primary" id="bp-apply">${ic('layers')}${b.applied ? L('החלה מחדש', 'Apply again') : L('החלת התבנית', 'Apply the blueprint')}</button><span class="note">${L('מוסיפה ומעדכנת הגדרות — לא מוחקת ולא משנה נכסים', 'Adds and updates definitions — deletes nothing and changes no asset')}</span>`);
  $('bp-apply').onclick = () => busy($('bp-apply'), async () => {
    const params = {};
    if ($('bp-d0') && $('bp-d0').value) params.launch_date = $('bp-d0').value;
    const r2 = await post(`api/blueprints/${encodeURIComponent(id)}/apply`, { params });
    if (!r2.ok) return binaTell(errText(r2.body), 'bad');
    binaTell(L(`התבנית הוחלה: ${r2.body.created} משבצות חדשות, ${r2.body.refreshed} עודכנו`, `The blueprint was applied: ${one(r2.body.created, 'one new slot', 'new slots')}, ${r2.body.refreshed} updated`));
    closeDrawer(); S.ov = null; S.slotCache = {}; go('/');
  });
}

/* ── activity ─────────────────────────────────────────────────────────────────────────────── */
async function pageActivity() {
  header(L('פעילות', 'Activity'), L('כל שינוי: מי, מה, ומתי — הבעלים, עזריה או הלשכה עצמה.', 'Every change: who, what and when — the owner, Azaria or the office itself.'));
  const r = await api('api/activity');
  if (!r.ok) { $('view').innerHTML = `<div class="issue">${esc(errText(r.body))}</div>`; return; }
  $('view').innerHTML = `<div class="card">${eventsList(r.body.events)}</div>`;
}

/* ── live updates: one change feed ────────────────────────────────────────────────────────── */
let refreshTimer = null;
function refreshSoon() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(async () => {
    S.ov = null; S.slotCache = {};
    await route();
    const q = parseHash().query;
    if (q.slot && !q.plan) { S.drawerKey = null; slotDrawer(q.slot); }
  }, 600);
}
function listen() {
  try {
    const es = new EventSource('api/events');
    es.onmessage = (m) => {
      let ev = {};
      try { ev = JSON.parse(m.data); } catch (e) { return; }
      if (['run', 'publication', 'post', 'asset', 'active'].includes(ev.type)) refreshSoon();
    };
  } catch (e) { /* no live feed: every action still refreshes its own screen */ }
}

route();
listen();
