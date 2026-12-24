/* sites — the sites screen. Vanilla JS on purpose: the app owns one list, one detail view with
   five tabs, and two small wizards, and a framework would be a dependency to keep patched for no
   surface. Every URL is RELATIVE — the console serves the app at /a/sites/ and injects <base href>. */
'use strict';

/* ── the screen the shell hands over is a PATH, and this app's route is its hash ───────────────────
   The console's tail IS the app's own URL under its mount — `#/m/sites/s/<id>/<tab>` arrives as
   `/a/sites/s/<id>/<tab>` — while this screen routes on `location.hash` (`#/s/<id>/<tab>`). So the
   arriving path is translated ONCE, on load, into the app's own grammar; from there nothing changes.
   Measured 2026-10-12: without this the deep link opened the app and IGNORED the screen it named
   (there was no reference to `location.pathname` in this file at all — gate G83 now asks for it). */
(function adoptPath() {
  try {
    const mount = new URL(document.baseURI).pathname.replace(/\/+$/, "");
    const p = location.pathname;
    const rest = mount && p.indexOf(mount) === 0 ? p.slice(mount.length) : p;
    // the screen's query is part of its address (`presence?page=…&tab=…`): it rides along
    if (rest && rest !== "/" && !location.hash) location.hash = rest + (location.search || "");
  } catch (e) { /* no path to adopt: the app opens where it always did */ }
})();

const $ = (id) => document.getElementById(id);
const S = { overview: null, site: null, tab: 'overview', machines: [], checks: [], stack: null,
            files: null, file: null, scanSel: null, logs: null, wizard: null };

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
  const r = await fetch(path, Object.assign({ headers: { 'content-type': 'application/json' } },
    opts || {})).catch(binaNoAnswer);
  // a body that is not data is the sign-in page or the edge's own error page: named by its status
  let body = await r.json().catch(() => ({ error: binaSaid(r.status) })) || {};
  if (!r.ok && !body.error && !body.detail) body = Object.assign({}, body, { error: binaSaid(r.status) });
  return { ok: r.ok, status: r.status, body };
}
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g,
  (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

// ONE IS SAID AS ONE (G86): a count of one is its own sentence — «1 אתרים» is not Hebrew — and
// every other count is the number with the plural. The rule is written out in
// apps/mail/mailview/static/app.js.
const num = (n) => Number(n).toLocaleString(L('he-IL', 'en-US'));
const one = (n, single, many) => (Number(n) === 1 ? single : `${num(n)} ${many}`);
// a count beside its noun in the office's language: the Hebrew as it always read («3 שגיאות»), the English with
// its singular («1 error», «3 errors») — `n` may come already formatted by num()
const cnt = (n, he, en1, enN) => L(`${n} ${he}`, Number(n) === 1 ? `1 ${en1}` : `${n} ${enN}`);

function bytes(n) {
  n = Number(n || 0);
  if (n < 1024) return n + ' B';
  if (n < 1048576) return (n / 1024).toFixed(1) + ' KB';
  if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
  return (n / 1073741824).toFixed(2) + ' GB';
}
// One of a unit is said as one, never «1 דקות» (Exampleu's «סבב אחרון», 2026-11-09, DGO-1502) — the same
// `one()` every other count on this screen goes through.
// A stay, in words a person reads: seconds under a minute, «2:31» above it, an hour as «1:04:09».
// The number comes from the server's own sessions (checks/sessions.py) — nothing here guesses.
function dur(secs) {
  if (secs == null || secs === '' || !isFinite(secs)) return '—';
  const s = Math.max(0, Math.round(Number(secs)));
  if (s < 60) return s + L(' שנ׳', ' s');
  const m = Math.floor(s / 60), rest = s % 60;
  if (m < 60) return m + ':' + String(rest).padStart(2, '0');
  const h = Math.floor(m / 60);
  return h + ':' + String(m % 60).padStart(2, '0') + ':' + String(rest).padStart(2, '0');
}
function ago(ts) {
  if (!ts) return '—';
  const d = Math.max(0, Math.floor(Date.now() / 1000) - ts);
  // the office's language (`L`, the runtime inlined in index.html's head): «לפני דקה» / «a minute ago»
  const said = (n, he1, heN, en1, enN) => L('לפני ' + one(n, he1, heN), one(n, en1, enN) + ' ago');
  if (d < 60) return said(d, 'שנייה', 'שניות', 'a second', 'seconds');
  if (d < 3600) return said(Math.floor(d / 60), 'דקה', 'דקות', 'a minute', 'minutes');
  if (d < 86400) return said(Math.floor(d / 3600), 'שעה', 'שעות', 'an hour', 'hours');
  return said(Math.floor(d / 86400), 'יום', 'ימים', 'a day', 'days');
}
// A site's kind and where its declaration came from are codes (`static`, `office`); the list says them in the
// office's language (DGO-3313: a Hebrew office read «static · office» on every card). A code with no word is shown as is.
const kindWord = (k) => ({ static: L('סטטי', 'Static'), 'static-built': L('נבנה מקוד', 'Built from code'),
  proxy: L('פרוקסי', 'Proxy') })[k] || k;
const sourceWord = (s) => ({ office: L('נוצר בלשכה', 'Made in the office') })[s] || s;
function stateChip(site) {
  const st = site.last_state || 'unknown';
  const map = { up: ['ok', L('עולה', 'Up')], down: ['bad', L('לא עונה', 'Not answering')], unknown: ['', L('לא נבדק', 'Not checked')] };
  const [cls, txt] = map[st] || ['', st];
  return `<span class="chip ${cls}">${txt}</span>`;
}
function sevChip(s) {
  const map = { error: ['bad', L('שגיאה', 'Error')], warn: ['warn', L('אזהרה', 'Warning')], info: ['', L('מידע', 'Info')],
                ok: ['ok', L('תקין', 'OK')] };
  const [cls, txt] = map[s] || ['', s];
  return `<span class="chip ${cls}">${txt}</span>`;
}
function scoreClass(n, min) {
  if (n == null) return '';
  if (n >= (min || 70)) return 'good';
  if (n >= (min || 70) - 20) return 'mid';
  return 'bad';
}

// ── routing ──────────────────────────────────────────────────────────────────────────────────────
function go(hash) { location.hash = hash; }
window.addEventListener('hashchange', render);

async function boot() {
  $('btn-refresh').onclick = () => render(true);
  $('btn-new').onclick = () => go('#/new');
  $('btn-adopt').onclick = () => go('#/adopt');
  const m = await api('api/machines?probe=0');
  if (m.ok) S.machines = m.body.machines || [];
  const c = await api('ops');
  if (c.ok) S.checks = c.body.checks || [];
  render();
}

async function render(force) {
  const h = (location.hash || '#/').replace(/^#/, '').split('?')[0];     // a section's query is its own (presence)
  const drawer = $('sp-layer');                         // a page editor belongs to its section: leaving closes it
  if (drawer) drawer.remove();
  const parts = h.split('/').filter(Boolean);          // ['', 's', '<id>', '<tab>']
  $('title').textContent = L('אתרים', 'Sites');
  $('sub').textContent = L('האתרים של העסק — מי רץ, מי לא עונה, ומה צריך תיקון.', "The business's sites — which run, which do not answer, and what needs fixing.");
  // The chip is the address's, not the last screen's: a measuring screen shows «טוען…» until its own number
  // arrives, a form measures nothing and hides it. Otherwise «טוען…» (the first paint's word) sits beside the
  // wizard and the adoption screen for as long as they stay open — two screens that had already drawn.
  const form = parts[0] === 'new' || parts[0] === 'adopt';
  setState(form ? '' : L('טוען…', 'Loading…'));
  if (parts[0] === 's' && parts[1]) return detail(parts[1], parts[2] || 'overview', force);
  renderMenu(null, null);                 // the address, with no site open
  if (form && parts[0] === 'new') return wizard();
  if (form && parts[0] === 'adopt') return adopt();
  return overview(force);
}

// ── overview ─────────────────────────────────────────────────────────────────────────────────────
async function overview(force) {
  const r = await api('api/overview');
  if (!r.ok) return fail(r);
  const d = r.body;
  S.overview = d;
  const sites = d.sites || [];
  const down = sites.filter((s) => s.last_state === 'down').length;
  setState(sites.length
    ? `${one(sites.length, L('אתר אחד', 'One site'), L('אתרים', 'sites'))} · ${down ? one(down, L('אחד לא עונה', 'one not answering'), L('לא עונים', 'not answering')) : L('הכל עונה', 'all answering')}`
    : L('אין אתרים עדיין', 'No sites yet'), down > 0);

  const machErr = d.machines_error
    ? `<div class="finding warn"><div class="ft">${L('שירות המחשבים אינו זמין', 'The computers service is not available')}</div>
         <div class="fd">${esc(d.machines_error)}</div></div>` : '';
  const cards = sites.map((s) => {
    const up = s.uptime || {};
    const f = s.findings || {};
    const v = s.visits || {};
    const open = siteHref(s);
    return `<div class="site ${esc(s.last_state || 'unknown')}" data-id="${esc(s.id)}">
      <div class="top">
        <div>
          <div class="name">${esc(s.label || s.id)}</div>
          <div class="host">${esc((s.hosts || []).join(' · ') || L('ללא דומיין', 'No domain'))}</div>
        </div>
        ${stateChip(s)}
      </div>
      <div class="stats">
        <div><b>${num(v.visitors || 0)}</b>${L('מבקרים ייחודיים 7 ימים', 'unique visitors, 7 days')}</div>
        <div><b>${dur(v.avg_secs)}</b>${L('זמן ממוצע באתר', 'average time on site')}</div>
        <div><b>${up.uptime_pct == null ? '—' : up.uptime_pct + '%'}</b>${L('זמינות 24ש׳', 'uptime, 24 h')}</div>
        <div><b>${up.avg_ms == null ? '—' : up.avg_ms + L(' מ״ש', 'ms')}</b>${L('זמן תגובה', 'response time')}</div>
        <div><b>${num(v.hits || 0)}</b>${L('פניות 7 ימים', 'requests, 7 days')}</div>
        <div><b>${f.error || 0}</b>${L('שגיאות פתוחות', 'open errors')}</div>
        <div><b>${f.warn || 0}</b>${L('אזהרות', 'warnings')}</div>
      </div>
      <div class="stats"><span class="badge">${esc(kindWord(s.kind))}</span>
        <span class="badge">${esc(sourceWord(s.source))}</span>
        <span class="badge ltr">${esc(s.machine)}</span>
        <span class="badge">${esc(ago(s.last_checked))}</span></div>
      ${s.last_error ? `<div class="finding error" style="margin:0"><div class="fd">${esc(s.last_error)}</div></div>` : ''}
      ${open ? `<div class="actions-row"><a class="btn" href="${esc(open)}" target="_blank" rel="noopener">${L('פתח אתר ↗', 'Open the site ↗')}</a></div>` : ''}
    </div>`;
  }).join('');

  $('view').innerHTML = `
    ${machErr}
    ${sites.length ? `<div class="grid">${cards}</div>` : emptyState()}
    <section class="card" style="margin-top:16px">
      <h3>${L('מה היישום עושה מעצמו', 'What the app does by itself')}
        <span class="hint">${L('הבדיקות רצות ברקע; אפשר להריץ ידנית בכל אתר', 'The checks run in the background; each site can be run by hand')}</span></h3>
      <div class="kv">
        <div class="k">${L('בדיקת זמינות', 'Uptime check')}</div><div>${L('כל דקה, מכל שם אתר — התראה נשלחת רק כשהמצב משתנה', 'Every minute, from every site name — an alert is sent only when the state changes')}</div>
        <div class="k">${L('איסוף ביקורים', 'Visit collection')}</div><div>${L('כל 5 דקות, מתוך לוג השרת של האתר עצמו', "Every 5 minutes, from the site's own server log")}</div>
        <div class="k">${L('סריקות', 'Scans')}</div><div>${L('פעם ביום (03:00): אבטחה, SEO וציון יופי — כל אחת בקצב שלה', 'Once a day (03:00): security, SEO and a beauty score — each at its own pace')}</div>
        <div class="k">${L('סבב אחרון', 'Last round')}</div><div class="ltr">${esc(ago((d.scheduler || {}).last_uptime))} · ${L('איסוף', 'collected')} ${esc(ago((d.scheduler || {}).last_collect))}</div>
        <div class="k">${L('הבדיקות', 'The checks')}</div><div>${(d.checks || []).map((c) => `<span class="badge">${esc(c.title)}</span>`).join(' ')}</div>
      </div>
    </section>`;
  [...document.querySelectorAll('.site')].forEach((el) => {
    el.onclick = (e) => { if (!e.target.closest('a')) go('#/s/' + el.dataset.id); };
  });
}

// Where «פתח אתר» goes: for a site the office serves, the office's own copy of it (`public/<id>/`,
// relative, so it is `/a/sites/public/<id>/` in the console, behind its sign-in) — what the office
// built, whatever a domain resolves to today; for a site its machine serves, its own address. Before
// DGO-1591 a site with no domain had no way to be opened at all.
function siteHref(s) { return s.preview || s.url || ''; }

function emptyState() {
  return `<section class="card">
    <h3>${L('עוד אין אתרים בניהול', 'No managed sites yet')}</h3>
    <p class="note">${L(`אפשר ליצור אתר חדש (הלשכה תפרוס אותו על מחשב שתבחר), או לאמץ אתר קיים —
      קונטיינר שכבר רץ על אחד המחשבים — ואז לראות אותו כאן עם זמינות, ביקורים וסריקות.`,
      `You can create a new site (the office deploys it on a computer you choose), or adopt an existing one —
      a container already running on one of the computers — and then see it here with uptime, visits and scans.`)}</p>
    <div class="actions-row"><button class="btn primary" onclick="location.hash='#/new'">${L('אתר חדש', 'New site')}</button>
      <button class="btn" onclick="location.hash='#/adopt'">${L('אימוץ אתר קיים', 'Adopt an existing site')}</button></div>
  </section>`;
}

// The chip beside the heading states what the OPEN SCREEN measured, so it belongs to the router and not to
// whichever screen wrote it last: `setState` is the one writer, `null` hides it (a form measures nothing),
// and the router calls it before dispatching. Left to each screen, the two that never wrote it (the new-site
// wizard and adoption) kept the first paint's word, and «טוען…» sat beside a form that had already drawn.
function setState(text, bad) {
  const el = $('state');
  if (!el) return;
  // `hidden` cannot do this: `.live{display:inline-flex}` outranks the `[hidden]` rule in the browser's sheet.
  el.style.display = text ? '' : 'none';
  el.className = 'live' + (bad ? ' bad' : '');
  el.textContent = text || '';
}

// A screen that could not be read says so the way this screen says a finding - what, why, what to do - and the
// heading's chip stops saying «טוען…». It was drawn as command output (the log's box: a code font, red on red,
// under the one word «שגיאה»), and the chip went on saying «טוען…» beside it for as long as the page stayed open.
function fail(r) {
  setState(L('לא נטען', 'Not loaded'), true);
  $('view').innerHTML = `<div class="finding error"><div class="ft">${L('המסך לא נטען', 'The screen did not load')}</div>
    <div class="fd">${esc((r.body && (r.body.error || r.body.detail)) || binaSaid(r.status))}</div>
    <div class="fx">${L('«רענון» קורא אותו שוב.', '“Refresh” reads it again.')}</div></div>`;
}

// ── site detail ──────────────────────────────────────────────────────────────────────────────────
// ── the side menu ────────────────────────────────────────────────────────────────────────────────
// One place that knows what this app's menu contains, called by every route: the address (all the
// sites) and, when a site is open, that site's sections. The rows are the shared component's
// (.bnv-item / .bnv-ic / .bnv-label), so this app contributes ids and labels — never a size.
// (the table stays literal — the UI map reads it, scripts/ui-coverage/inventory.py — and its English twin is
// beside it; the label is chosen where it is shown, DGO-3313)
const SITE_TABS = [['overview', 'סקירה'], ['presence', 'חיפוש ושיתוף'], ['scans', 'סריקות'], ['visits', 'ביקורים'],
                   ['ops', 'פריסה ולוגים'], ['settings', 'הגדרות']];
const SITE_TABS_EN = { overview: 'Overview', presence: 'Search and sharing', scans: 'Scans', visits: 'Visits',
                       ops: 'Deploy and logs', settings: 'Settings' };
// The app's own glyphs (Feather paths), so the menu never paints a Unicode character where an
// icon belongs — those render in whatever font the browser finds and sit off-baseline in Hebrew.
const ICONS = {
  home: 'M3 10.5 12 3l9 7.5V21a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z',
  eye: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  search: 'M21 21l-4.35-4.35M19 11a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  share: 'M18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM8.6 13.5l6.8 4M15.4 6.5l-6.8 4',
  chart: 'M3 3v18h18M7 15l3-4 3 3 5-7',
  server: 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01',
  gear: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2 2 2 0 1 1-4 0 1.7 1.7 0 0 0-2.9-1.2l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3 15a2 2 0 1 1 0-4 1.7 1.7 0 0 0 1.2-2.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.7 1.7 0 0 0 10 4.6a2 2 0 1 1 4 0 1.7 1.7 0 0 0 2.9 1.2l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1A1.7 1.7 0 0 0 21 11a2 2 0 1 1 0 4z',
};
const MENU_ICONS = { overview: 'eye', presence: 'share', scans: 'search', visits: 'chart', ops: 'server', settings: 'gear' };
const menuIcon = (n) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${ICONS[n] || ICONS.home}"/></svg>`;
function menuRow(label, icon, active, onclick) {
  const a = document.createElement('button');
  a.type = 'button';
  a.className = 'bnv-item' + (active ? ' is-active' : '');
  a.title = label;
  a.innerHTML = `<span class="bnv-ic">${menuIcon(icon)}</span><span class="bnv-label">${esc(label)}</span>`;
  a.onclick = onclick;
  return a;
}
function renderMenu(siteId, tab) {
  const box = $('menu'); if (!box) return;
  box.innerHTML = '';
  const home = document.createElement('div'); home.className = 'bnv-list';
  home.appendChild(menuRow(L('כל האתרים', 'All sites'), 'home', !siteId, () => go('#/')));
  box.appendChild(home);
  if (!siteId) return;
  const g = document.createElement('div'); g.className = 'bnv-group'; g.textContent = L('האתר', 'The site');
  box.appendChild(g);
  const list = document.createElement('div'); list.className = 'bnv-list';
  for (const [k, t] of SITE_TABS) {
    list.appendChild(menuRow(L(t, SITE_TABS_EN[k]), MENU_ICONS[k], k === tab, () => go(`#/s/${siteId}/${k}`)));
  }
  box.appendChild(list);
}

async function detail(id, tab, force) {
  const r = await api('api/sites/' + encodeURIComponent(id));
  if (!r.ok) return fail(r);
  const s = r.body;
  S.site = s;
  S.tab = tab;
  const st = s.status || {};
  $('title').textContent = s.label || id;
  $('sub').textContent = (s.hosts || []).join(' · ') || L('ללא דומיין', 'No domain');
  if (tab === 'presence') {
    // one screen of its own, as the owner drove it in the simulation: its line under the name, no vitals card
    $('sub').textContent = L('חיפוש ושיתוף — מה גוגל, וואטסאפ וטלגרם מראים מהאתר ומכל עמוד שלו, ומאיפה זה בא',
      'Search and sharing — what Google, WhatsApp and Telegram show of the site and of every page, and where it comes from');
    $('view').innerHTML = '<div id="tab"></div>';
    renderMenu(id, tab);
    return tabPresence(s);
  }
  const up = s.uptime || {};
  setState(s.last_state === 'down' ? L('לא עונה', 'Not answering')
    : (up.uptime_pct == null ? L('אין דגימות', 'No samples') : up.uptime_pct + L('% זמינות', '% uptime')), s.last_state === 'down');

  $('view').innerHTML = `
    <section class="card">
      <h3>${esc(s.label || s.id)}
        <span class="hint">${esc(s.machine)} · ${esc(s.container)} ·
          ${st.present ? (st.running ? L('הקונטיינר רץ', 'The container runs') : L('הקונטיינר כבוי', 'The container is off')) : L('הקונטיינר לא נמצא', 'The container was not found')}</span></h3>
      <div class="vitals">
        <div class="vital"><div class="k">${L('זמינות 24 שעות', 'Uptime, 24 hours')}</div>
          <div class="v">${up.uptime_pct == null ? '—' : up.uptime_pct + '%'}</div>
          <div class="note">${L(`${up.up || 0} עונה · ${up.down || 0} לא`, `${up.up || 0} answered · ${up.down || 0} not`)}</div></div>
        <div class="vital"><div class="k">${L('זמן תגובה ממוצע', 'Average response time')}</div>
          <div class="v">${up.avg_ms == null ? '—' : up.avg_ms + L(' מ״ש', 'ms')}</div></div>
        <div class="vital"><div class="k">${L('מבקרים ייחודיים · 7 ימים', 'Unique visitors · 7 days')}</div>
          <div class="v">${num((s.visits || {}).visitors || 0)}</div>
          <div class="note">${cnt(num((s.visits || {}).sessions || 0), 'ביקורים', 'visit', 'visits')} · ${cnt(num((s.visits || {}).bots || 0), 'בוטים', 'bot', 'bots')}</div>
          ${(() => { const c = (s.visits || {}).countries || {};
            if (!((c.IL || 0) + (c.other || 0) + (c.unknown || 0))) return '';
            return `<div class="note">${L('מישראל', 'Israel')} ${num(c.IL || 0)} · ${L('משאר המדינות', 'other countries')} ${num(c.other || 0)}` +
              ((c.unknown || 0) ? ` · ${L('לא זוהה', 'unidentified')} ${num(c.unknown || 0)}` : '') + '</div>'; })()}</div>
        <div class="vital"><div class="k">${L('זמן ממוצע באתר', 'Average time on site')}</div>
          <div class="v">${dur((s.visits || {}).avg_secs)}</div>
          <div class="note">${(s.visits || {}).bounce_pct == null ? L('אין די ביקורים עדיין', 'Not enough visits yet') : L('ביקור של עמוד אחד: ', 'One-page visits: ') + (s.visits || {}).bounce_pct + '%'}</div></div>
        <div class="vital"><div class="k">${L('פניות 7 ימים', 'Requests, 7 days')}</div>
          <div class="v">${num((s.visits || {}).hits || 0)}</div>
          <div class="note">${cnt(num((s.visits || {}).errors || 0), 'שגיאות', 'error', 'errors')} · ${bytes((s.visits || {}).bytes)}</div></div>
        <div class="vital"><div class="k">${L('ממצאים פתוחים', 'Open findings')}</div>
          <div class="v">${cnt((s.findings || {}).error || 0, 'שגיאות', 'error', 'errors')}</div>
          <div class="note">${cnt((s.findings || {}).warn || 0, 'אזהרות', 'warning', 'warnings')} · ${(s.findings || {}).info || 0} ${L('מידע', 'info')}</div></div>
      </div>
      <div class="actions-row" style="margin-top:12px">
        ${siteHref(s) ? `<a class="btn" href="${esc(siteHref(s))}" target="_blank" rel="noopener">${L('פתח אתר ↗', 'Open the site ↗')}</a>` : ''}
        <button class="btn" data-act="probe">${L('בדוק עכשיו', 'Check now')}</button>
        <button class="btn" data-act="collect">${L('אסוף ביקורים', 'Collect visits')}</button>
        <button class="btn" data-act="scan">${L('הרץ סריקות', 'Run scans')}</button>
        ${st.running ? `<button class="btn" data-act="stop">${L('כבה', 'Stop')}</button>`
                     : `<button class="btn" data-act="start">${L('הפעל', 'Start')}</button>`}
        <button class="btn" data-act="restart">${L('הפעל מחדש', 'Restart')}</button>
        ${s.managed ? `<button class="btn primary" data-act="deploy">${L('פרוס מחדש', 'Redeploy')}</button>` : ''}
      </div>
      <div id="act-out" class="out hidden"></div>
    </section>
    <div id="tab"></div>`;

  renderMenu(id, tab);
  document.querySelectorAll('[data-act]').forEach((b) => { b.onclick = () => act(b.dataset.act, b); });
  await { overview: tabOverview, scans: tabScans, visits: tabVisits, ops: tabOps,
          settings: tabSettings }[tab]?.(s);
}

async function act(action, btn) {
  if (action === 'deploy' && !await binaAsk({ title: L('לפרוס את האתר מחדש?', 'Redeploy the site?'), ok: L('פריסה', 'Deploy'),
      body: L('הפעולה כותבת את קבצי הדפוס על המחשב ומרימה את הקונטיינר.', "It writes the template's files on the computer and brings the container up.") })) return;
  btn.disabled = true;
  const out = $('act-out');
  out.className = 'out';
  out.classList.remove('hidden');
  out.textContent = L('פועל…', 'Working…');
  const r = await api(`api/sites/${encodeURIComponent(S.site.id)}/${action}`, { method: 'POST',
    body: JSON.stringify({}) });
  out.className = 'out ' + (r.ok ? 'ok' : 'err');
  out.textContent = r.ok ? JSON.stringify(r.body.result || r.body, null, 2)
                         : ((r.body && r.body.error) || binaSaid(r.status));
  btn.disabled = false;
}

// ── tab: overview ────────────────────────────────────────────────────────────────────────────────
async function tabOverview(s) {
  const u = await api(`api/sites/${encodeURIComponent(s.id)}/uptime?hours=24`);
  const samples = (u.ok && u.body.samples) || [];
  const byCheck = {};
  (s.runs || []).forEach((r) => { if (!byCheck[r.check]) byCheck[r.check] = r; });
  const events = (s.events || []).map((e) => `<tr><td class="ltr">${esc(ago(e.ts))}</td>
      <td>${esc(e.kind)}</td><td>${esc(e.message)}</td></tr>`).join('');
  $('tab').innerHTML = `
    <section class="card"><h3>${L('זמינות — 24 השעות האחרונות', 'Uptime — the last 24 hours')}
      <span class="hint">${samples.length === 1 ? L('דגימה אחת', 'one sample') : L(`${samples.length} דגימות`, `${samples.length} samples`)}</span></h3>
      ${sparkline(samples)}
      <div class="note">${L('כל עמודה = דקה. אדום = לא ענה.', 'Each bar = a minute. Red = did not answer.')}</div>
      <div class="kv" style="margin-top:10px">
        <div class="k">${L('7 ימים', '7 days')}</div><div>${(s.uptime_7d || {}).uptime_pct == null ? '—'
          : (s.uptime_7d || {}).uptime_pct + '%'} (${cnt((s.uptime_7d || {}).samples || 0, 'דגימות', 'sample', 'samples')})</div>
        <div class="k">${L('דגימה אחרונה', 'Last sample')}</div><div class="ltr">${esc(ago((s.uptime || {}).last_sample))}</div>
        <div class="k">${L('מקור הביקורים', 'Visits source')}</div><div>${esc((s.log_source || '') === 'file'
          ? L('לוג ה-JSON של האתר (', "The site's JSON log (") + s.root + '/logs/access.log)'
          : L('לוג הקונטיינר — האתר טרם הועבר לדפוס הקבוע', "The container's log — the site has not moved to the standard template yet"))}</div>
      </div>
    </section>
    <section class="card"><h3>${L('מצב הבדיקות', 'Check status')}</h3>
      <table class="grid-t"><thead><tr><th>${L('בדיקה', 'Check')}</th><th>${L('מצב', 'State')}</th><th>${L('מתי', 'When')}</th><th>${L('סיכום', 'Summary')}</th></tr></thead>
      <tbody>${(S.checks || []).map((c) => {
        const r = byCheck[c.name];
        return `<tr><td>${esc(c.title)}</td>
          <td>${r ? sevChip(r.state === 'warn' ? 'warn' : r.state) : `<span class="chip">${L('טרם רצה', 'Not run yet')}</span>`}</td>
          <td class="ltr">${esc(r ? ago(r.finished_at) : '—')}</td>
          <td>${esc(r ? summaryLine(r.summary) : c.question)}</td></tr>`;
      }).join('')}</tbody></table>
    </section>
    <section class="card"><h3>${L('יומן', 'Log')}</h3>
      <table class="grid-t"><tbody>${events || `<tr><td class="note">${L('אין אירועים', 'No events')}</td></tr>`}</tbody></table>
    </section>`;
}

function summaryLine(sum) {
  if (!sum) return '';
  const bits = [];
  if (sum.scores) bits.push(L('ציונים: ', 'Scores: ') + Object.entries(sum.scores).map(([k, v]) => `${k} ${v}`).join(', '));
  if (sum.worst) bits.push(L('הגרוע: ', 'Worst: ') + sum.worst + ' (' + sum.worst_viewport + ')');
  if (sum.pages_crawled != null) bits.push(cnt(sum.pages_crawled, 'עמודים נסרקו', 'page crawled', 'pages crawled'));
  if (sum.errors != null) bits.push(cnt(sum.errors, 'שגיאות', 'error', 'errors') + ', ' + cnt(sum.warnings || 0, 'אזהרות', 'warning', 'warnings'));
  if (sum.exposed && sum.exposed.length) bits.push(L('חשוף: ', 'Exposed: ') + sum.exposed.join(', '));
  if (sum.tls) bits.push('TLS ' + (sum.tls.verified ? L('תקף', 'valid') : L('לא תקף', 'not valid'))
    + (sum.tls.days_left != null ? L(` (${sum.tls.days_left} ימים)`, ` (${sum.tls.days_left} days)`) : ''));
  if (sum.unavailable) bits.push(sum.unavailable);
  return bits.join(' · ');
}

function sparkline(samples) {
  if (!samples.length) return `<div class="note">${L('אין דגימות עדיין.', 'No samples yet.')}</div>`;
  const w = 600, h = 40, n = samples.length;
  const bw = Math.max(1, w / n);
  const rects = samples.map((s, i) => {
    const x = i * bw;
    const hh = s.ok ? h : h;
    return `<rect x="${x.toFixed(1)}" y="0" width="${Math.max(0.6, bw - 0.4).toFixed(1)}"
      height="${hh}" fill="${s.ok ? 'var(--accent)' : 'var(--red)'}" opacity="${s.ok ? 0.75 : 1}"></rect>`;
  }).join('');
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">${rects}</svg>`;
}

// ── tab: scans ───────────────────────────────────────────────────────────────────────────────────
async function tabScans(s) {
  const r = await api(`api/sites/${encodeURIComponent(s.id)}/findings`);
  const findings = (r.ok && r.body.findings) || [];
  const runs = (r.ok && r.body.runs) || [];
  const groups = {};
  findings.forEach((f) => { (groups[f.check] = groups[f.check] || []).push(f); });
  const names = { security: L('אבטחת האתר', 'Site security'), seo: 'SEO', beauty: L('ציון יופי', 'Beauty score') };
  const beautyRun = runs.find((x) => x.check === 'beauty' && x.state !== 'error');
  const shots = (beautyRun && beautyRun.summary && beautyRun.summary.views) || [];

  $('tab').innerHTML = `
    <section class="card"><h3>${L('הרצת סריקה', 'Run a scan')}
      <span class="hint">${L('חלק מהבדיקות איטיות: היופי מריץ דפדפן, ה-SEO סורק עד 20 עמודים', 'Some checks are slow: beauty runs a browser, SEO crawls up to 20 pages')}</span></h3>
      <div class="actions-row" id="scan-row">
        ${(S.checks || []).filter((c) => c.kind === 'scan').map((c) =>
          `<label class="row" style="gap:6px"><input type="checkbox" data-check="${esc(c.name)}"
            ${c.name === 'security' ? 'checked' : ''} style="width:auto"> ${esc(c.title)}</label>`).join('')}
        <button class="btn primary" id="scan-go">${L('הרץ', 'Run')}</button>
      </div>
      <div id="scan-out" class="out hidden"></div>
    </section>
    ${shots.length ? `<section class="card"><h3>${L('הצילומים של סריקת היופי האחרונה', 'Screenshots from the last beauty scan')}</h3>
      <div class="shots">${shots.map((v) => v.screenshot ? `
        <div class="shot"><img loading="lazy" alt="${esc(v.viewport)}"
            src="api/sites/${encodeURIComponent(s.id)}/shot?file=${encodeURIComponent(v.screenshot)}">
          <div class="cap"><span>${esc(v.viewport)}</span>
            <span class="score ${scoreClass(v.score, (beautyRun.summary || {}).min)}">${v.score}</span></div>
        </div>` : '').join('')}</div></section>` : ''}
    ${Object.keys(groups).length ? Object.entries(groups).map(([check, list]) => `
      <section class="card"><h3>${esc(names[check] || check)}
        <span class="hint">${cnt(list.filter((f) => f.severity === 'error').length, 'שגיאות', 'error', 'errors')} ·
          ${cnt(list.filter((f) => f.severity === 'warn').length, 'אזהרות', 'warning', 'warnings')}</span></h3>
        ${list.map(findingHtml).join('')}</section>`).join('')
      : `<section class="card"><h3>${L('אין ממצאים פתוחים', 'No open findings')}</h3>
          <p class="note">${L('או שהבדיקות עוד לא רצו. לחץ „הרץ” כדי לסרוק את האתר עכשיו.', 'Or the checks have not run yet. Press “Run” to scan the site now.')}</p></section>`}
    <section class="card"><h3>${L('היסטוריה', 'History')}</h3>
      <table class="grid-t"><thead><tr><th>${L('בדיקה', 'Check')}</th><th>${L('מתי', 'When')}</th><th>${L('מצב', 'State')}</th><th>${L('סיכום', 'Summary')}</th></tr></thead>
      <tbody>${runs.map((x) => `<tr><td>${esc(names[x.check] || x.check)}</td>
        <td class="ltr">${esc(ago(x.finished_at || x.started_at))}</td><td>${sevChip(x.state)}</td>
        <td>${esc(x.error || summaryLine(x.summary))}</td></tr>`).join('')}</tbody></table></section>`;

  $('scan-go').onclick = async (e) => {
    const picked = [...document.querySelectorAll('[data-check]')]
      .filter((c) => c.checked).map((c) => c.dataset.check);
    if (!picked.length) return;
    const out = $('scan-out');
    out.className = 'out';
    out.classList.remove('hidden');
    out.textContent = L('סורק… (היופי מריץ דפדפן, זה לוקח עד דקה)', 'Scanning… (beauty runs a browser, it takes up to a minute)');
    e.target.disabled = true;
    const res = await api(`api/sites/${encodeURIComponent(s.id)}/scan`, { method: 'POST',
      body: JSON.stringify({ checks: picked }) });
    e.target.disabled = false;
    out.className = 'out ' + (res.ok ? 'ok' : 'err');
    out.textContent = res.ok ? JSON.stringify(res.body.result.checks, null, 2)
                             : ((res.body && res.body.error) || L('שגיאה', 'Error'));
    if (res.ok) render(true);
  };
}

function findingHtml(f) {
  return `<div class="finding ${esc(f.severity)}">
    <div class="ft"><span>${esc(f.title)}</span>
      <span>${sevChip(f.severity)} <span class="badge">${esc(f.check)}</span></span></div>
    ${f.detail ? `<div class="fd">${esc(f.detail)}</div>` : ''}
    ${f.fix ? `<div class="fx">${L('תיקון:', 'Fix:')} ${esc(f.fix)}</div>` : ''}
    ${f.url ? `<div class="fd ltr">${esc(f.url)}</div>` : ''}
  </div>`;
}

// ── tab: visits ──────────────────────────────────────────────────────────────────────────────────
async function tabVisits(s) {
  const r = await api(`api/sites/${encodeURIComponent(s.id)}/visits?days=7`);
  if (!r.ok) return fail(r);
  const d = r.body;
  const series = d.series || [];
  const max = Math.max(1, ...series.map((x) => x.hits));
  const bars = series.length ? series.map((x) => {
    const h = Math.max(2, Math.round((x.hits / max) * 90));
    return `<div class="b" style="height:${h}px" title="${new Date(x.hour * 1000).toLocaleString(L('he-IL', 'en-US'))} — ${cnt(x.hits, 'פניות', 'request', 'requests')}"></div>`;
  }).join('') : '';
  const t = d.totals || {};
  const note = (d.source || {}).kind === 'file' ? L('לוג האתר', "the site's log") : L('לוג הקונטיינר', "the container's log");
  $('tab').innerHTML = `
    <section class="card"><h3>${L('ביקורים — 7 ימים', 'Visits — 7 days')}
      <span class="hint">${L('מתוך', 'from')} ${esc(note)}</span></h3>
      <div class="vitals">
        <div class="vital"><div class="k">${L('מבקרים ייחודיים', 'Unique visitors')}</div><div class="v">${num(t.visitors || 0)}</div>
          <div class="note">${L('כתובת מגובבת, לא נשמרת · 7 ימים', 'A hashed address, not stored · 7 days')}</div></div>
        <div class="vital"><div class="k">${L('ביקורים (סשנים)', 'Visits (sessions)')}</div><div class="v">${num(t.sessions || 0)}</div>
          <div class="note">${t.bounce_pct == null ? L('עוד אין נתונים', 'No data yet') : L('ביקור של עמוד אחד: ', 'One-page visits: ') + t.bounce_pct + '%'}</div></div>
        <div class="vital"><div class="k">${L('זמן באתר (ממוצע)', 'Time on site (average)')}</div><div class="v">${dur(t.avg_secs)}</div>
          <div class="note">${L('מהכניסה ועד הבקשה האחרונה בביקור', "From the entry to the visit's last request")}</div></div>
        <div class="vital"><div class="k">${L('עמודים לביקור', 'Pages per visit')}</div><div class="v">${t.pages_per_visit == null ? '—' : t.pages_per_visit}</div>
          <div class="note">${L('אדם שפתח עמוד אחד — לא נכנס לזמן', 'A person who opened one page — not counted in the time')}</div></div>
        <div class="vital"><div class="k">${L('פניות (hits)', 'Requests (hits)')}</div><div class="v">${num(t.hits || 0)}</div></div>
        <div class="vital"><div class="k">${L('בוטים וסורקים', 'Bots and crawlers')}</div><div class="v">${num(t.bots || 0)}</div>
          <div class="note">${L('נספרים בנפרד — לא נכנסים לספירת האנשים', 'Counted apart — not in the count of people')}</div></div>
        <div class="vital"><div class="k">${L('שגיאות 4xx/5xx', '4xx/5xx errors')}</div><div class="v">${num(t.errors || 0)}</div></div>
        <div class="vital"><div class="k">${L('תעבורה', 'Traffic')}</div><div class="v">${bytes(t.bytes)}</div></div>
      </div>
      <div class="bars">${bars}</div>
      <div class="note">${L('כל עמודה = שעה.', 'Each bar = an hour.')} ${series.length ? L('מ-', 'From ') + new Date(series[0].hour * 1000).toLocaleString(L('he-IL', 'en-US')) : L('אין נתונים עדיין.', 'No data yet.')}</div>
    </section>
    <div class="grid">
      <section class="card"><h3>${L('העמודים הנצפים', 'The pages viewed')}</h3>
        <table class="grid-t"><tbody>${(d.paths || []).map((p) =>
          `<tr><td class="ltr">${esc(p.path)}</td><td style="width:70px">${p.hits}</td></tr>`).join('')
          || `<tr><td class="note">${L('אין נתונים', 'No data')}</td></tr>`}</tbody></table></section>
      <section class="card"><h3>${L('מאיפה הגיעו', 'Where they came from')}</h3>
        <table class="grid-t"><tbody>${(d.refs || []).map((p) =>
          `<tr><td class="ltr">${esc(p.ref)}</td><td style="width:70px">${p.hits}</td></tr>`).join('')
          || `<tr><td class="note">${L('אין נתוני הפניות', 'No referrer data')}</td></tr>`}</tbody></table></section>
    </div>`;
}

// ── tab: ops (the pattern, the stack, the logs) ───────────────────────────────────────────────────
async function tabOps(s) {
  $('tab').innerHTML = `
    <section class="card"><h3>${L('הדפוס שעל המחשב', 'The template on the computer')}</h3>
      <div class="kv">
        <div class="k">${L('מחשב', 'Computer')}</div><div class="ltr">${esc(s.machine)}</div>
        <div class="k">${L('תיקייה', 'Folder')}</div><div class="ltr">${esc(s.root)}</div>
        <div class="k">${L('פרויקט compose', 'compose project')}</div><div class="ltr">${esc(s.project)}</div>
        <div class="k">${L('קונטיינר', 'Container')}</div><div class="ltr">${esc(s.container)}</div>
        <div class="k">${L('סוג', 'Type')}</div><div>${esc(kindWord(s.kind))} · ${esc((s.content || {}).type || '')}
          ${s.managed ? '' : `<span class="chip warn">${L('נלקח כמו שהוא — לא מנוהל על ידי הלשכה', 'Taken as is — not managed by the office')}</span>`}</div>
        <div class="k">${L('קצה', 'Edge')}</div><div class="ltr">${esc(JSON.stringify(s.edge || {}))}</div>
      </div>
      <div class="actions-row" style="margin-top:12px">
        <button class="btn" id="show-stack">${L('הצג את הקבצים שייכתבו', 'Show the files to be written')}</button>
        <button class="btn" id="show-logs">${L('לוג הקונטיינר', "The container's log")}</button>
        <button class="btn" id="show-audit">${L('אבטחת המחשב שמארח את האתר', "The security of the site's host computer")}</button>
      </div>
      <div id="audit-box"></div>
      <div id="ops-out" class="out hidden"></div>
    </section>`;
  /* The SITE's security is one question and the HOST's is another — a perfectly hardened site on a
     server that accepts SSH passwords is still a business about to have a bad week. The second
     answer belongs to the computers app; this asks it there and shows it here, because the person
     looking at a site is the person who needs it. */
  $('show-audit').onclick = async (e) => {
    e.target.disabled = true;
    $('audit-box').innerHTML = `<div class="note">${L('בודק את המחשב…', 'Checking the computer…')}</div>`;
    const r = await api('api/machines/' + encodeURIComponent(s.machine) + '/audit');
    e.target.disabled = false;
    if (!r.ok) {
      $('audit-box').innerHTML = `<div class="out err">${esc((r.body && r.body.error) || L('שגיאה', 'Error'))}</div>`;
      return;
    }
    const d = r.body;
    const he = { error: L('שגיאה', 'Error'), warn: L('אזהרה', 'Warning'), info: L('מידע', 'Info'), ok: L('תקין', 'OK') };
    const must = (d.findings || []).filter((f) => f.severity === 'error' || f.severity === 'warn');
    $('audit-box').innerHTML = `
      <div class="finding ${d.counts.error ? 'error' : d.counts.warn ? 'warn' : 'ok'}" style="margin-top:12px">
        <div class="ft"><span>${L('המחשב', 'The computer')} ${esc(d.label || d.host)} — ${cnt(d.counts.error, 'שגיאות', 'error', 'errors')},
          ${cnt(d.counts.warn, 'אזהרות', 'warning', 'warnings')}</span>
          <span class="btn" style="cursor:default">${L('נבדק', 'Checked')} ${esc(ago(d.checked_at))}</span></div>
        ${must.map((f) => `<div class="fd"><b>${esc(he[f.severity])}:</b> ${esc(f.title)}
          ${f.fix ? ` — <span class="fx">${esc(f.fix)}</span>` : ''}</div>`).join('')
          || `<div class="fd">${L('לא נמצאו בעיות אבטחה במחשב.', 'No security problems were found on the computer.')}</div>`}
        <div class="fd">${L('הפירוט המלא במסך „מחשבים” → אבטחה.', 'The full detail is on the “Computers” screen → Security.')}</div>
      </div>`;
  };
  $('show-stack').onclick = async () => {
    const r = await api(`api/sites/${encodeURIComponent(s.id)}/stack`);
    const out = $('ops-out');
    out.classList.remove('hidden');
    if (!r.ok) { out.className = 'out err'; out.textContent = r.body.error; return; }
    S.stack = r.body.files;
    out.className = 'out ok';
    out.innerHTML = '';
    const box = document.createElement('div');
    box.innerHTML = `<div class="files">${Object.keys(S.stack).map((f) =>
      `<button class="btn" data-f="${esc(f)}">${esc(f)}</button>`).join('')}</div>
      <pre class="code" id="file-body"></pre>`;
    out.appendChild(box);
    const show = (f) => { $('file-body').textContent = S.stack[f]; };
    box.querySelectorAll('[data-f]').forEach((b) => { b.onclick = () => show(b.dataset.f); });
    show(Object.keys(S.stack)[0]);
  };
  $('show-logs').onclick = async () => {
    const r = await api(`api/sites/${encodeURIComponent(s.id)}/logs?lines=200`);
    const out = $('ops-out');
    out.classList.remove('hidden');
    out.className = 'out ' + (r.ok ? '' : 'err');
    out.textContent = r.ok ? r.body.logs : (r.body.error || L('שגיאה', 'Error'));
  };
}

// ── tab: settings ────────────────────────────────────────────────────────────────────────────────
async function tabSettings(s) {
  const cfg = s.checks || {};
  $('tab').innerHTML = `
    <section class="card"><h3>${L('הגדרות האתר', "The site's settings")}</h3>
      <div class="grid">
        <div><label>${L('שם', 'Name')}</label><input id="f-label" value="${esc(s.label || '')}"></div>
        <div><label>${L('דומיינים (שורה לכל אחד, הראשון הוא הראשי)', 'Domains (one per line, the first is the main one)')}</label>
          <textarea id="f-hosts">${esc((s.hosts || []).join('\n'))}</textarea></div>
        <div><label>${L('מחשב', 'Computer')}</label><select id="f-machine">
          ${(S.machines.length ? S.machines : [{ id: s.machine, label: s.machine }]).map((m) =>
            `<option value="${esc(m.id)}" ${m.id === s.machine ? 'selected' : ''}>${esc(m.label || m.id)}</option>`).join('')}
        </select></div>
        <div><label>${L('תיקייה על המחשב', 'Folder on the computer')}</label><input id="f-root" class="ltr" value="${esc(s.root)}"></div>
        <div><label>${L('נתיב בדיקת חיים', 'Health-check path')}</label><input id="f-health" class="ltr" value="${esc(s.health_path)}"></div>
        <div><label>${L('סף ציון יופי', 'Beauty score threshold')}</label><input id="f-bmin" type="number" value="${esc(cfg.beauty_min || 70)}"></div>
        <div><label>${L('עמודי SEO בסריקה (לפחות; ה-sitemap נקרא כולו)', 'SEO pages per scan (at least; the sitemap is read whole)')}</label><input id="f-seopages" type="number" value="${esc(cfg.seo_pages || 20)}"></div>
        <div><label>${L('תדירות סריקת אבטחה (שעות)', 'Security scan interval (hours)')}</label><input id="f-sech" type="number" value="${esc(cfg.security_hours || 24)}"></div>
      </div>
      <label class="row" style="margin-top:12px"><input type="checkbox" id="f-monitor"
        ${s.monitor ? 'checked' : ''} style="width:auto"> ${L('לנטר זמינות כל דקה', 'Monitor uptime every minute')}</label>
      <div class="actions-row" style="margin-top:12px">
        <button class="btn primary" id="save">${L('שמור', 'Save')}</button>
        <button class="btn" id="redetect">${L('זהה קצה מחדש', 'Detect the edge again')}</button>
        ${s.managed ? '' : `<button class="btn" id="migrate">${L('העבר לדפוס הקבוע', 'Move to the standard template')}</button>`}
      </div>
      <div id="set-out" class="out hidden"></div>
    </section>
    <section class="card"><h3>${L('נתיב ציבורי', 'Public path')}</h3>
      <p class="note">${L(`הנתיב הציבורי הוא הכתובת שהעולם רואה: דומיין (מתוך „דומיינים”) ונתיב בתוכו.
        במצב <b>הלשכה</b> האתר מוגש מהלשכה עצמה — בלי SSO, ישירות מהקצה — והקונטיינר של האתר
        במכונה נעצר. במצב <b>המכונה</b> החבילה שעל המכונה ממשיכה להגיש אותו כמו היום.
        הטקסטים, התמונות והלוגו נאספים תמיד מ„זהות”.`,
        `The public path is the address the world sees: a domain (from “Domains”) and a path inside it.
        In <b>office</b> mode the site is served by the office itself — without SSO, straight from the edge — and the
        site's container on the machine is stopped. In <b>machine</b> mode the bundle on the machine keeps serving it as today.
        The texts, images and logo are always gathered from “Identity”.`)}</p>
      <div class="grid">
        <div><label>${L('מי מגיש את האתר', 'Who serves the site')}</label><select id="f-pmode">
          <option value="container" ${(s.public || {}).mode === 'office' ? '' : 'selected'}>${L('המכונה (הקונטיינר של האתר)', "The machine (the site's container)")}</option>
          <option value="office" ${(s.public || {}).mode === 'office' ? 'selected' : ''}>${L('הלשכה (הנתיב הציבורי)', 'The office (the public path)')}</option>
        </select></div>
      </div>
      <div id="pub-entries" style="margin-top:10px"></div>
      <datalist id="datalist-domains"></datalist>
      <div class="actions-row" style="margin-top:10px">
        <button class="btn" id="pub-add">${L('הוסף נתיב', 'Add a path')}</button>
        <button class="btn primary" id="pub-save">${L('שמור נתיב ציבורי', 'Save the public path')}</button>
        <button class="btn" id="pub-sync">${L('אסוף את התוכן ללשכה', 'Gather the content into the office')}</button>
        <button class="btn" id="pub-slots">${L('מה כבר נכס דיגיטלי', 'What is already a digital asset')}</button>
      </div>
      <div id="pub-out" class="out hidden"></div>
      <div id="pub-slots-out"></div>
    </section>
    <section class="card"><h3>${L('הסרה מהניהול', 'Remove from management')}</h3>
      <p class="note">${L(`הסרה מוציאה את האתר מהמסך. הפעולה <b>לא</b> מוחקת את תוכן האתר ולא את
        הפריסה שלו — אלא אם תבחר במפורש למחוק.`, `Removing takes the site off this screen. It does <b>not</b> delete the site's content or
        its deployment — unless you explicitly choose to delete.`)}</p>
      <div class="actions-row">
        <button class="btn danger" id="del">${L('הסר מהניהול', 'Remove from management')}</button>
        <button class="btn danger" id="del-purge">${L('הסר ומחק את תיקיית האתר', "Remove and delete the site's folder")}</button>
      </div>
      <div id="del-out" class="out hidden"></div>
    </section>`;
  $('save').onclick = async () => {
    const payload = {
      label: $('f-label').value.trim(),
      hosts: $('f-hosts').value.split(/\s*[,\n]\s*/).filter(Boolean),
      machine: $('f-machine').value,
      root: $('f-root').value.trim(),
      health_path: $('f-health').value.trim() || '/',
      monitor: $('f-monitor').checked,
      checks: { ...cfg, beauty_min: Number($('f-bmin').value) || 70,
                seo_pages: Number($('f-seopages').value) || 20,
                security_hours: Number($('f-sech').value) || 24 },
    };
    const r = await api(`api/sites/${encodeURIComponent(s.id)}`, { method: 'PATCH',
      body: JSON.stringify(payload) });
    showOut('#set-out', r, L('נשמר. שינוי שנגע בקצה או בדומיין דורש „פרוס מחדש”.', 'Saved. A change to the edge or a domain needs “Redeploy”.'));
  };
  $('redetect').onclick = async () => {
    const r = await api(`api/machines/${encodeURIComponent($('f-machine').value)}/edge`);
    if (!r.ok) return showOut('#set-out', r, '');
    const e = (r.body.edges || [])[0];
    showOut('#set-out', { ok: true, body: { found: !!e, edge: e } },
      L('אם נמצא קצה — שמור אותו ב„הגדרות” ואז פרוס מחדש.', 'If an edge was found — save it in “Settings” and then redeploy.'));
  };
  if ($('migrate')) $('migrate').onclick = async () => {
    if (!await binaAsk({ title: L('להעביר את האתר לדפוס הקבוע?', 'Move the site to the standard template?'), ok: L('העברה', 'Move'), facts: [[L('תיקייה', 'Folder'), s.root]],
      body: L('הלשכה תרנדר חבילת אתר ותרים אותה לצד הפריסה הקיימת. הפריסה הישנה לא נעצרת עד שתאשר.', 'The office renders a site bundle and brings it up beside the existing deployment. The old deployment is not stopped until you approve.') })) return;
    const r = await api(`api/sites/${encodeURIComponent(s.id)}/deploy`, { method: 'POST',
      body: JSON.stringify({}) });
    showOut('#set-out', r, L('אם האתר החדש עולה — אפשר לעצור את הפריסה הקיימת ולעדכן source.', 'If the new site comes up — the existing deployment can be stopped and source updated.'));
  };
  // ── the public path ────────────────────────────────────────────────────────────────────────────
  // The record's own default (one entry per host, the www twin as a redirect) is mirrored here so
  // the screen shows what would be published even before anyone edits it.
  const pub = s.public || {};
  let entries = (Array.isArray(pub.entries) && pub.entries.length) ? pub.entries.map((e) => ({ ...e }))
    : (s.hosts || []).map((h, i) => ({
        domain: h, path: '/',
        redirect: !!(s.edge && s.edge.canonical_redirect) && i > 0 &&
          h === ((s.hosts[0] || '').startsWith('www.') ? s.hosts[0].slice(4) : 'www.' + s.hosts[0]),
      }));
  let domainNames = (s.hosts || []).slice();
  const paintEntries = () => {
    const list = domainNames.map((d) => `<option value="${esc(d)}"></option>`).join('');
    $('datalist-domains').innerHTML = list;
    $('pub-entries').innerHTML = entries.map((e, i) => `
      <div class="grid" style="margin-top:6px">
        <div><label>${L('דומיין', 'Domain')} ${i === 0 ? L('(ראשי)', '(main)') : ''}</label>
          <input class="ltr pub-domain" data-i="${i}" list="datalist-domains" value="${esc(e.domain || '')}"></div>
        <div><label>${L('נתיב', 'Path')}</label>
          <input class="ltr pub-path" data-i="${i}" value="${esc(e.path || '/')}"></div>
        <div><label>${L('הפניה לדומיין הראשי', 'Redirect to the main domain')}</label>
          <label class="row" style="margin-top:6px"><input type="checkbox" class="pub-redirect"
            data-i="${i}" ${e.redirect ? 'checked' : ''} style="width:auto"> 301</label></div>
        <div><label>&nbsp;</label><button class="btn pub-del" data-i="${i}">${L('הסר', 'Remove')}</button></div>
      </div>`).join('');
    document.querySelectorAll('.pub-domain').forEach((el) => el.oninput = () => {
      entries[+el.dataset.i].domain = el.value.trim().toLowerCase(); });
    document.querySelectorAll('.pub-path').forEach((el) => el.oninput = () => {
      entries[+el.dataset.i].path = el.value.trim(); });
    document.querySelectorAll('.pub-redirect').forEach((el) => el.onchange = () => {
      entries[+el.dataset.i].redirect = el.checked; });
    document.querySelectorAll('.pub-del').forEach((el) => el.onclick = () => {
      entries.splice(+el.dataset.i, 1); paintEntries(); });
  };
  paintEntries();
  api('api/domains').then((r) => {
    const names = (r.ok && (r.body.domains || []).map((d) => d.name)) || [];
    domainNames = [...new Set([...(s.hosts || []), ...names])];
    paintEntries();
  });
  $('pub-add').onclick = () => { entries.push({ domain: '', path: '/', redirect: false }); paintEntries(); };
  $('pub-save').onclick = async () => {
    if (!entries.length) return showOut('#pub-out', { ok: false, body: { error: L('צריך לפחות נתיב אחד', 'At least one path is needed') } }, '');
    const r = await api(`api/sites/${encodeURIComponent(s.id)}`, { method: 'PATCH',
      body: JSON.stringify({ public: { mode: $('f-pmode').value, entries } }) });
    const conv = (r.body && r.body.public) || {};
    const hint = conv.mode === 'office'
      ? L('הלשכה מגישה את האתר. אם הקונטיינר נעצר והקצה פורסם — האתר זמין בכתובת שבדומיין.', "The office serves the site. If the container stopped and the edge is published — the site is live at the domain's address.")
      : L('האתר נשאר מוגש מהמכונה; הראוטרים של הלשכה הוסרו.', "The site stays served from the machine; the office's routers were removed.");
    showOut('#pub-out', r, hint);
  };
  $('pub-sync').onclick = async () => {
    const r = await api(`api/sites/${encodeURIComponent(s.id)}/sync`, { method: 'POST',
      body: JSON.stringify({ force: true }) });
    showOut('#pub-out', r, L('התוכן נאסף מהמכונה למטמון של הלשכה.', "The content was gathered from the machine to the office's cache."));
  };
  $('pub-slots').onclick = async () => {
    const r = await api(`api/sites/${encodeURIComponent(s.id)}/slots`);
    if (!r.ok) return showOut('#pub-out', r, '');
    const b = r.body || {};
    const mapped = (b.pages || []).reduce((n, p) => n + (p.mapped || []).length, 0);
    const free = (b.unmapped || []).length;
    $('pub-slots-out').innerHTML = `<p class="note">${mapped === 1 ? L('ערך אחד כבר בא מ„זהות”', 'One value already comes from “Identity”') : L(`${mapped} ערכים כבר באים מ„זהות”`, `${mapped} values already come from “Identity”`)} ·
      ${free === 1 ? L('טקסט/תמונה אחד שעוד כתוב ביד', 'one text/image still written by hand') : L(`${free} טקסטים/תמונות שעוד כתובים ביד`, `${free} texts/images still written by hand`)} · ${L('עודכן', 'updated')} ${esc(ago(b.synced_at))}</p>`;
  };
  $('del').onclick = () => del(s, false);
  $('del-purge').onclick = () => del(s, true);
}

// ── tab: search and sharing («חיפוש ושיתוף», DGO-3589) ───────────────────────────────────────────────────────────
// What Google, WhatsApp and Telegram show of the site and of every page, and where each word comes from — drawn as
// the simulation the owner drove (digital-office/sim/site-presence-mock.src.html). The server reads, checks and
// saves (presence.py); this screen draws, measures a title's width as it is typed (the server's own width table,
// so the meter and the server's rule are one number), and asks the server's rules again for the words being typed.
// The address is the state: `#/s/<id>/presence?page=…&tab=…&filter=…` — a link to a page's editor opens it.
const SP = { sid: '', d: null, edits: {}, ident: null, page: null, tab: 'google', filter: 'all', q: '', shown: 30,
             prev: 'gmobile', live: {}, typed: {}, saved: {}, timer: 0, reading: '' };
const SP_PREV = [['gmobile', 'גוגל בטלפון', 'Google, phone'], ['gdesk', 'גוגל במחשב', 'Google, computer'],
                 ['wa', 'וואטסאפ', 'WhatsApp'], ['tg', 'טלגרם', 'Telegram']];
const SP_TABS = [['google', 'בגוגל', 'In Google'], ['share', 'בשיתוף', 'When shared'], ['adv', 'מתקדם', 'Advanced'],
                 ['live', 'באוויר', 'Live']];
const SP_STATE = { ok: ['תקין', 'OK'], warn: ['לבדיקה', 'To check'], bad: ['חסר', 'Missing'], folded: ['מאוחד', 'Folded'] };
const SP_LANG = { he: ['עברית', 'Hebrew'], en: ['אנגלית', 'English'], ar: ['ערבית', 'Arabic'], ru: ['רוסית', 'Russian'] };
const spLang = (l) => (SP_LANG[l] ? L(SP_LANG[l][0], SP_LANG[l][1]) : l);
const spSaid = (x) => L(x.he, x.en);
const spApi = (tail) => `api/sites/${encodeURIComponent(SP.sid)}/presence${tail || ''}`;
const spRow = (path) => ((SP.d && SP.d.pages) || []).find((p) => p.path === path);
const spVal = (p, k) => (SP.edits[p.path] && SP.edits[p.path][k] !== undefined ? SP.edits[p.path][k] : p[k]);
// the card follows Google: its title and description read the Google fields' slots, or say the same words
const spSameNow = (p) => (p.slots.og_title ? p.slots.og_title === p.slots.title && p.slots.og_desc === p.slots.desc
  : (!p.og_title || p.og_title === p.title) && (!p.og_desc || p.og_desc === p.desc));
const spSame = (p) => { const e = SP.edits[p.path] || {}; return e.og_same !== undefined ? e.og_same : spSameNow(p); };
const spName = (p) => { const n = ((SP.d.identity || {}).names || []).find((x) => x.lang === p.lang);
  return n ? (SP.ident.names[n.lang] ?? n.value) : (p.og_site || ''); };

let spW = null;
function spWidth(text) {
  if (!spW) {
    const t = (SP.d && SP.d.widths) || { table: {}, other: 11 };
    spW = { _: Number(t.other) || 11 };
    for (const [w, chars] of Object.entries(t.table || {})) for (const ch of chars) spW[ch] = Number(w);
  }
  let n = 0;
  for (const ch of String(text || '')) n += spW[ch] !== undefined ? spW[ch] : spW._;
  return Math.round(n);
}
function spQuery() { return new URLSearchParams((location.hash.split('?')[1]) || ''); }
function spToHash() {
  const q = new URLSearchParams();
  if (SP.page) { q.set('page', SP.page); q.set('tab', SP.tab); }
  if (SP.filter !== 'all') q.set('filter', SP.filter);
  const h = `#/s/${encodeURIComponent(SP.sid)}/presence` + (q.toString() ? '?' + q : '');
  // the query changes without a hashchange: opening a page's editor is not a new screen to read again. The frame's
  // own query goes: a link that arrived as `…/presence?page=x` has been read into the hash, and the console mirrors
  // a frame's path and query into its address — a closed editor must not reopen at the next reload.
  if (location.hash !== h || location.search) {
    try { history.replaceState(null, '', location.pathname + h); } catch (e) { /* framed without an address */ }
  }
}
function spChip() {
  const ats = [...Object.values(SP.live), ...Object.values((SP.d && SP.d.live) || {})].map((v) => v.at || 0);
  const at = ats.length ? Math.max(...ats) : 0;
  setState(SP.reading || (at ? L('האתר החי נקרא ', 'The live site was read ') + ago(at) : L('לא נקרא באוויר', 'Not read live')));
}

async function tabPresence(s) {
  if (SP.sid !== s.id) Object.assign(SP, { sid: s.id, d: null, edits: {}, ident: null, live: {}, typed: {}, saved: {}, shown: 30, q: '' });
  const q = spQuery();
  SP.page = q.get('page');
  SP.tab = SP_TABS.some(([k]) => k === q.get('tab')) ? q.get('tab') : 'google';
  SP.filter = q.get('filter') || 'all';
  if (!SP.d) $('tab').innerHTML = `<div class="pg-empty">${L('קורא את העמודים של האתר…', "Reading the site's pages…")}</div>`;
  if (!await spLoad()) return;
  spDraw();
  spEditor();
}
async function spLoad() {
  const r = await api(spApi());
  if (!r.ok) { fail(r); return false; }
  spTake(r.body);
  return true;
}
// a save's second half runs in the office's background (the sync, then IndexNow): wait for it, then read again
async function spSettle() {
  let job = {};
  for (let i = 0; i < 40; i++) {
    await new Promise((res) => setTimeout(res, 1500));
    const r = await api(spApi());
    if (!r.ok) return job;
    job = r.body.job || {};
    if (job.done !== false) { spTake(r.body); spDraw(); return job; }
  }
  return job;
}
// what the other engines were told — from IndexNow's own answer, never assumed
function spEngines(job) {
  if (job.indexnow) return L(`Bing ו־Yandex קיבלו ${one(job.indexnow, 'כתובת אחת', 'כתובות')} (IndexNow)`,
    `Bing and Yandex got ${one(job.indexnow, 'one address', 'addresses')} (IndexNow)`);
  return job.skipped ? 'IndexNow: ' + job.skipped : '';
}
// what a save will really do, as the server says it (at_once: the office applies «זהות» as it serves this site)
const spSaveHint = (identity) => !SP.d.at_once
  ? (SP.d.built || identity
    ? L('שומר ב«זהות»; האתר יגיש את המילים החדשות בפרסום הבא של «זהות»', 'Saves in «Identity»; the site serves the new words at the next «Identity» publish')
    : L('שומר ב«זהות» וכותב את המילים בעמוד; הן עולות לאתר אחרי הסנכרון', 'Saves in «Identity» and writes the words into the page; they go up after the sync'))
  : ((SP.d.google || {}).indexnow || {}).enabled
    ? L('שומר ב«זהות»; האתר מגיש את המילים החדשות מיד, ו־Bing ו־Yandex מקבלים הודעה', 'Saves in «Identity»; the site serves the new words at once, and Bing and Yandex are told')
    : L('שומר ב«זהות»; האתר מגיש את המילים החדשות מיד', 'Saves in «Identity»; the site serves the new words at once');
function spTake(body) {
  SP.d = body;
  spW = null;
  const id = SP.d.identity || {};
  SP.ident = { names: {}, alternate: [...((id.alternate || {}).value || [])] };
  for (const n of id.names || []) SP.ident.names[n.lang] = n.value;
}
// a page's last live read: this screen's own (the whole comparison), else the office's note of one ({at, same})
function spLiveOf(path) {
  const lv = SP.live[path] || ((SP.d && SP.d.live) || {})[path];
  return lv ? { at: lv.at, differs: lv.same_all !== undefined ? lv.same_all === false : lv.same === false } : null;
}
function spIdentChanged() {
  const id = SP.d.identity || {};
  const names = {};
  for (const n of id.names || []) if ((SP.ident.names[n.lang] || '') !== (n.value || '')) names[n.lang] = SP.ident.names[n.lang];
  const alt = JSON.stringify(SP.ident.alternate) !== JSON.stringify((id.alternate || {}).value || []);
  return { names, alt };
}

// ── the meter: the zone a field should be in, where it stands, and the number ──────────────────────────────────
function spMeter(n, lo, hi, max, unit) {
  const cls = !n ? 'bad' : (n > hi || n < lo) ? 'warn' : '';
  return `<div class="sp-meter ${cls}"><span class="sp-bar"><b style="inset-inline-start:${lo / max * 100}%;width:${(hi - lo) / max * 100}%"></b>
    <i style="width:${Math.min(100, n / max * 100)}%"></i></span><span class="num">${n}/${hi} ${unit}</span></div>`;
}
const spTitleMeter = (t) => spMeter(spWidth(t), 300, SP.d.rules.title_px, 700, 'px');
const spDescMeter = (d) => spMeter(String(d || '').length, SP.d.rules.desc[0], SP.d.rules.desc[1], 220, L('תווים', 'chars'));

// ── the previews: drawn as the real thing, from what is saved and what is being typed ──────────────────────────
function spCut(text, px) {
  if (spWidth(text) <= px) return esc(text);
  let s = String(text);
  while (s && spWidth(s + ' …') > px) s = s.slice(0, -1);
  return esc(s.trimEnd()) + ' <span class="g-cut">…</span>';
}
function spFavicon() {
  const id = SP.d.identity || {};
  const icon = (id.icons || []).find((i) => i.found && /svg|png/.test(i.type + i.href)) || id.favicon || {};
  return icon.found ? icon.src : '';
}
function spGoogle(p, mode) {
  const path = p.url.replace(/^https?:\/\/[^/]+\/?/, '').replace(/\/$/, '').split('/').filter(Boolean).join(' › ');
  const t = spVal(p, 'title') || L('(גוגל ימציא כותרת)', '(Google makes one up)');
  const d = spVal(p, 'desc') || L('…גוגל ייקח משפט מתוך העמוד', '…Google takes a sentence from the page');
  const lim = SP.d.rules.desc[1];
  const title = mode === 'desktop' ? spCut(t, SP.d.rules.title_px) : esc(t);
  const desc = mode === 'desktop' && d.length > lim ? esc(d.slice(0, lim - 2).trimEnd()) + ' <span class="g-cut">…</span>' : esc(d);
  const fav = spFavicon();
  return `<div class="g-res ${mode}"><div class="g-site"><span class="g-fav">${fav ? `<img src="${esc(fav)}" alt="">` : ''}</span>
    <div class="g-who"><div class="g-name">${esc(spName(p))}</div><div class="g-url">${esc(SP.d.base)}${path ? ' › ' + esc(path) : ''}</div></div></div>
    <div class="g-title">${title}</div><div class="g-desc">${desc}</div></div>`;
}
function spCard(p, kind) {
  const same = spSame(p);
  const t = (same ? '' : spVal(p, 'og_title')) || spVal(p, 'title');
  const d = (same ? '' : spVal(p, 'og_desc')) || spVal(p, 'desc');
  const img = p.og_image_src ? `<img src="${esc(p.og_image_src)}" alt="">` : '';
  if (kind === 'tg') return `<div class="tg"><div class="tg-link">${esc(p.url)}</div><div class="tg-card">
    <div class="tg-s">${esc(spName(p))}</div><div class="tg-t">${esc(t)}</div><div class="tg-d">${esc(d)}</div>${img}</div></div>`;
  return `<div class="wa"><div class="wa-card">${img}<div class="wa-t">${esc(t)}</div><div class="wa-d">${esc(d)}</div>
    <div class="wa-h">${esc(SP.d.host.replace(/^www\./, ''))}</div></div><div class="wa-link">${esc(p.url)}</div></div>`;
}
const spPreview = (p, which) => (which === 'gmobile' ? spGoogle(p, 'mobile') : which === 'gdesk' ? spGoogle(p, 'desktop') : spCard(p, which));
const spChipOf = (st, text) => `<span class="chip ${st === 'folded' ? 'muted' : st}">${esc(text || L(...SP_STATE[st]))}</span>`;
function spChecks(p) {
  const typed = SP.typed[p.path];
  return SP.edits[p.path] && typed ? typed : p.checks;
}

// ── the screen ───────────────────────────────────────────────────────────────────────────────────────────────────
function spDraw() {
  const wrap = document.querySelector('.shell .content .wrap');
  const y = wrap ? wrap.scrollTop : 0;
  spChip();
  const d = SP.d;
  if (!d.pages.length) {
    $('tab').innerHTML = `<div class="finding info"><div class="ft">${L('אין עמודים לקרוא', 'No pages to read')}</div>
      <div class="fd">${L('לאתר אין עותק בלשכה. אתר שהלשכה מגישה בעצמה (נתיב ציבורי) נקרא מהעותק שלה.',
        'The office holds no copy of this site. A site the office serves itself (a public path) is read from its copy.')}</div></div>`;
    return;
  }
  $('tab').innerHTML = spKpis() + spIdentity() + spGoogleCard() + spPages();
  if (wrap) wrap.scrollTop = y;
}
function spKpis() {
  const c = SP.d.counts;
  const tile = (k, v, st) => `<div class="pg-kpi${v ? '' : ' is-zero'}"${v && st ? ` data-state="${st}"` : ''}><span class="pg-kpi-k">${k}</span><span class="pg-kpi-v num">${num(v)}</span></div>`;
  return `<div class="pg-kpis sp-kpis">${tile(L('עמודים בגוגל', 'Pages in Google'), c.in_google)}${tile(L('תקינים', 'OK'), c.ok, 'done')}
    ${tile(L('לבדיקה', 'To check'), c.warn, 'todo')}${tile(L('חסר בהם משהו', 'Missing something'), c.bad, 'failed')}
    ${tile(L('מאוחדים או מוסתרים', 'Folded or hidden'), c.folded)}</div>`;
}
function spIdentity() {
  const d = SP.d, id = d.identity || {};
  const home = spRow(id.home) || d.pages[0];
  const ch = spIdentChanged();
  const names = (id.names || []).map((n, i) => {
    const edited = ch.names[n.lang] !== undefined;
    const src = edited ? `<span class="sp-src edited">${L('נערך — יעלה בשמירה', 'Edited — goes up on save')}</span> <button type="button" class="sp-reset" data-sp-name-reset="${esc(n.lang)}">${L('חזרה', 'Undo')}</button>`
      : n.key ? `<span class="sp-src" title="${esc(n.key)}">${L('מתוך «זהות»', 'From «Identity»')}</span>`
        : `<span class="sp-src" title="${esc(L('שמירה יוצרת לו משבצת ב«זהות»', 'Saving makes it a slot in «Identity»'))}">${L('כתוב בעמוד', 'Written in the page')}</span>`;
    const conn = n.key && n.pages ? `<div class="pg-hint">${L(`עמודים ב${esc(spLang(n.lang))} שקוראים אותו מ«זהות»: ${num(n.mapped)} מתוך ${num(n.pages)}`,
      `${esc(spLang(n.lang))} pages that read it from «Identity»: ${num(n.mapped)} of ${num(n.pages)}`)}
      ${n.mapped < n.pages && !d.built ? ` <button type="button" class="sp-reset" data-sp-connect="${esc(n.lang)}" title="${esc(L('כל עמוד בשפה הזו יקרא את שם האתר מ«זהות» — שינוי שם יגיע לכל כרטיס שיתוף', 'Every page in this language reads the site name from «Identity» — a new name reaches every share card'))}">${L('חבר את כולם', 'Connect them all')}</button>` : ''}</div>` : '';
    // a site's name is one per language: the pages that SAY another, and WebSite nodes that name the domain
    // otherwise (DGO-3973) — never a call for one name in all languages
    const other = n.other ? `<div class="finding warn sp-gap"><div class="ft">${L(
      `${one(n.other, 'עמוד אחד', 'עמודים')} ב${esc(spLang(n.lang))} ${n.other === 1 ? 'אומר' : 'אומרים'} בכרטיס השיתוף שם אחר: «${esc(n.other_name)}»`,
      `${n.other === 1 ? 'One' : num(n.other)} ${esc(spLang(n.lang))} ${n.other === 1 ? 'page says' : 'pages say'} another name on the share card: «${esc(n.other_name)}»`)}</div></div>` : '';
    const ws = n.website || {};
    const node = i === 0 && ws.other ? `<div class="finding warn sp-gap"><div class="ft">${L(
      `${one(ws.other, 'עמוד אחד', 'עמודים')} ${ws.other === 1 ? 'קורא' : 'קוראים'} לאתר בנתונים המובנים (WebSite) «${esc(ws.other_name)}» — האתר כולו נקרא «${esc(ws.name)}»`,
      `${ws.other === 1 ? 'One page names' : num(ws.other) + ' pages name'} the site «${esc(ws.other_name)}» in their structured data (WebSite) — the whole site is «${esc(ws.name)}»`)}</div></div>` : '';
    return `<div class="sp-field"><label for="sp-name-${esc(n.lang)}">${i === 0 ? L('שם האתר', 'Site name') : L(`שם האתר בעמודים ב${esc(spLang(n.lang))}`, `Site name on ${esc(spLang(n.lang))} pages`)} <span class="src">${src}</span></label>
      <input class="sp-in" id="sp-name-${esc(n.lang)}" data-sp-name="${esc(n.lang)}" dir="${n.lang === 'he' || n.lang === 'ar' ? 'rtl' : 'ltr'}" value="${esc(SP.ident.names[n.lang] || '')}">
      ${i === 0 ? `<div class="pg-hint">${L('גוגל מציג אותו מעל הכתובת בכל תוצאה, ווואטסאפ וטלגרם מעל כרטיס הקישור. נקרא מדף הבית.', 'Google shows it above the address of every result, and WhatsApp and Telegram above the link card. Read from the home page.')}</div>` : ''}${conn}${other}${node}</div>`;
  }).join('');
  const alt = id.alternate || {};
  const alts = `<div class="sp-field"><label>${L('שמות נוספים שאנשים מחפשים', 'Other names people search for')} ${ch.alt ? `<span class="src"><span class="sp-src edited">${L('נערך — יעלה בשמירה', 'Edited — goes up on save')}</span></span>` : ''}</label>
    <div class="sp-chips">${SP.ident.alternate.map((a, i) => `<span class="sp-chip-x">${esc(a)}<button type="button" data-sp-alt-x="${i}" title="${esc(L('הסרה', 'Remove'))}" aria-label="${esc(L('הסרה', 'Remove'))}">×</button></span>`).join('')}
      <span class="sp-add"><input class="sp-in" id="sp-alt-new" placeholder="${esc(L('שם נוסף…', 'Another name…'))}" aria-label="${esc(L('שם נוסף', 'Another name'))}">
      <button type="button" class="btn sm" id="sp-alt-add">${L('הוסף', 'Add')}</button></span></div>
    <div class="pg-hint">${alt.website ? L('בנתונים המובנים של דף הבית (WebSite.alternateName) — גוגל לומד מהם שאלה אותו אתר.', "In the home page's structured data (WebSite.alternateName) — Google learns from them that these are one site.")
      : L('בדף הבית אין WebSite בנתונים המובנים — אין לאן לכתוב אותם.', "The home page's structured data has no WebSite — there is nowhere to write them.")}</div></div>`;
  const fav = spFavicon();
  const files = (id.icons || []).filter((i) => i.found).map((i) => (i.type || i.href.split('?')[0].split('.').pop()).replace('image/', '').toUpperCase() + (i.sizes ? ' ' + i.sizes : '')).join(' · ');
  const lh = SP.live[id.home] || {};
  const mark = `<div class="sp-field"><label>${L('סמל האתר', 'Site icon')}</label>
    <div class="sp-asset">${fav ? `<img src="${esc(fav)}" width="64" height="64" alt="${esc(L('הסמל', 'The icon'))}">` : `<span class="sp-noimg">—</span>`}
      <div class="kv"><span class="k">${L('קבצים', 'Files')}</span><span class="v mono ltr">${esc(files || L('אין', 'None'))}</span>
        <span class="k">${L('באוויר', 'Live')}</span><span class="v">${lh.favicon ? (lh.favicon.status === 200 ? (lh.favicon.same ? L('favicon.ico זהה לקובץ — נבדק ', 'favicon.ico matches the file — checked ') + esc(spAgo(lh.at)) : L('favicon.ico באוויר שונה מהקובץ', 'The live favicon.ico differs from the file')) : L('favicon.ico לא ענה', 'favicon.ico did not answer')) : L('לא נבדק — «באוויר» בדף הבית', 'Not checked — «Live» on the home page')}</span>
        <span class="k">${L('גוגל', 'Google')}</span><span class="v">${L('מחליף סמל בסריקה הבאה — לפעמים כמה שבועות', 'Changes the icon at its next crawl — sometimes weeks')}</span></div></div></div>`;
  const pic = id.picture || {};
  const picture = `<div class="sp-field"><label>${L('תמונת השיתוף של האתר', "The site's share picture")}</label>
    <div class="sp-asset">${pic.found ? `<img src="${esc(pic.src)}" width="152" height="80" alt="${esc(L('תמונת השיתוף', 'The share picture'))}">` : `<span class="sp-noimg">—</span>`}
      <div><div class="kv"><span class="k">${L('מידות', 'Size')}</span><span class="v num">${pic.found ? `${pic.w}×${pic.h} · ${Math.round(pic.bytes / 1024)}KB` : L('לא נמצאה בעותק', 'Not in the copy')}</span>
        <span class="k">${L('משמשת', 'Used by')}</span><span class="v">${pic.used_by ? L(one(pic.used_by, 'עמוד אחד', 'עמודים'), one(pic.used_by, 'one page', 'pages')) : '—'}</span></div>
        <div class="sp-chips sp-gap">${(pic.checks || []).map((c) => spChipOf(c.sev === 'ok' ? 'ok' : c.sev, spSaid(c))).join('')}</div></div></div></div>`;
  const pt = id.pattern || {};
  const example = d.pages.find((p) => p.own && pt.sep && p.title.includes(pt.sep) && p.path !== id.home);
  const pattern = pt.sep ? `<div class="sp-field"><label>${L('תבנית הכותרת של כל עמוד', "Every page's title pattern")}</label>
    <div class="sp-tpl"><span class="sp-tok">${L('כותרת העמוד', 'Page title')}</span><span class="sp-sep">${esc(pt.sep.trim())}</span><span class="sp-tok">${L('שם האתר', 'Site name')}</span>
      <span class="pg-hint">${L(`עמודים בתבנית: ${num(pt.pages)} מתוך ${num(pt.of)}`, `Pages in the pattern: ${num(pt.pages)} of ${num(pt.of)}`)}${example ? ' · ' + L('למשל: ', 'e.g. ') + esc(example.title) : ''}</span></div></div>` : '';
  const dirty = Object.keys(ch.names).length || ch.alt;
  return `<section class="pg-card"><div class="pg-cardhead"><h2>${L('זהות האתר — השם והסמל שמעל כל תוצאה', 'The site — the name and icon above every result')}</h2>
      <span class="pg-hint">${L('נשמר ב«זהות», המקור שממנו האתר נבנה — שינוי כאן מגיע לכל העמודים', 'Saved in «Identity», the source the site is built from — a change here reaches every page')}</span></div>
    <div class="sp-two"><div class="sp-fields">${names}${alts}${mark}${picture}${pattern}</div>
      <div class="sp-prev"><div class="tabs sp-strip">${SP_PREV.map(([k, he, en]) => `<button type="button" class="tab${SP.prev === k ? ' on' : ''}" data-sp-prev="${k}">${L(he, en)}</button>`).join('')}</div>
        <div class="sp-stage">${spPreview(home, SP.prev)}</div>
        <div class="sp-cap">${SP.prev.startsWith('g') ? L('דף הבית בתוצאה של גוגל, ממה שנשמר כאן. גוגל מעדכן אחרי שסרק אותו.', "The home page in Google's result, from what is saved here. Google updates after it crawls it.")
          : L('כך נראה קישור לדף הבית כשמשתפים אותו.', 'How a link to the home page looks when it is shared.')}</div></div></div>
    <div class="pg-row sp-gap"><button type="button" class="btn primary" id="sp-save-id" ${dirty ? '' : 'disabled'} title="${esc(spSaveHint(true))}">${L('שמור ב«זהות»', 'Save in «Identity»')}</button>
      <button type="button" class="btn ghost" id="sp-undo-id" ${dirty ? '' : 'disabled'}>${L('בטל שינויים', 'Undo changes')}</button></div>
  </section>`;
}
function spGoogleCard() {
  const g = SP.d.google || {};
  const ix = g.indexnow || {};
  const step = (n, cls, title, hint, right) => `<div class="sp-step ${cls}"><span class="sp-n">${n}</span><div><b>${title}</b><span class="pg-hint">${hint}</span></div><div>${right}</div></div>`;
  const after = `<span class="chip muted">${L('אחרי הכניסה', 'After the sign-in')}</span>`;
  const last = ix.last || {};
  const ixRight = ix.enabled ? (last.at ? `<span class="chip ${last.ok ? 'ok' : 'warn'}">${last.ok ? L(`${one(last.count || 0, 'כתובת אחת התקבלה', 'כתובות התקבלו')} ${ago(last.at)}`, `${one(last.count || 0, 'one address received', 'addresses received')} ${ago(last.at)}`) : L('לא התקבל — ניסיון חוזר', 'Not received — trying again')}</span>`
    : `<span class="chip muted">${L('עוד לא נשלח', 'Not sent yet')}</span>`) : `<span class="chip muted" title="${esc(ix.reason || '')}">${L('כבוי כאן', 'Off here')}</span>`;
  return `<section class="pg-card"><div class="pg-cardhead"><h2>${L('גוגל — לבקש שיסרוק שוב', 'Google — asking it to crawl again')}</h2>
      <span class="pg-hint">${L('גוגל משנה תוצאה רק אחרי שסרק את העמוד: שם האתר — בדרך כלל תוך ימים, הסמל — עד כמה שבועות', 'Google changes a result only after it crawls the page: the site name usually within days, the icon up to a few weeks')}</span></div>
    <div class="sp-steps">
      ${step(1, 'person', L('כניסה לחשבון הגוגל שלך בדפדפן הלשכה', 'Sign in to your Google account in the office browser'),
        L('הצעד היחיד שלך — סיסמה ואימות דו־שלבי. הדף נפתח ישר על Search Console.', 'Your one step — password and two-step check. It opens right on Search Console.'),
        g.handoff ? `<a class="btn primary sm" href="${esc(g.handoff)}" target="_blank" rel="noopener" title="${esc(L('פותח את דפדפן הלשכה על הכניסה לגוגל', 'Opens the office browser on the Google sign-in'))}">${L('פתח את הכניסה', 'Open the sign-in')}</a>`
          : `<span class="chip muted" title="${esc(L('ללשכה הזו אין דפדפן לשכה, ולא אחד מקושר', 'This office has no office browser, nor a linked one'))}">${L('אין דפדפן לשכה', 'No office browser')}</span>`)}
      ${step(2, '', L('אימות הבעלות על האתר', 'Proving the site is yours'), L('תג אימות בדף הבית, ואישור ב־Search Console.', 'A verification tag on the home page, confirmed in Search Console.'), after)}
      ${step(3, '', L(`הגשת מפת האתר — ${one(g.sitemap || 0, 'עמוד אחד', 'עמודים')}`, `Submitting the sitemap — ${one(g.sitemap || 0, 'one page', 'pages')}`), L('אותה מפה שהאתר מגיש היום.', 'The same map the site serves today.'), after)}
      ${step(4, '', L('בקשת סריקה לדף הבית ולכל עמוד שהשתנה', 'Asking for a crawl of the home page and every changed page'), L('ב־Search Console, עמוד אחר עמוד.', 'In Search Console, page by page.'), after)}
      ${step(ix.enabled && last.ok ? '✓' : 5, ix.enabled && last.ok ? 'done' : '', L('Bing, Yandex ועוד (IndexNow)', 'Bing, Yandex and more (IndexNow)'),
        ix.enabled ? L('מקבלים כל עמוד שנשמר כאן מיד, בלי חשבון.', 'They get every page saved here at once, with no account.') : esc(ix.reason || ''), ixRight)}
    </div></section>`;
}
function spRows() {
  let rows = SP.d.pages.map((p) => ({ p, c: spChecks(p) }));
  const q = SP.q.trim().toLowerCase();
  if (q) rows = rows.filter(({ p }) => (spVal(p, 'title') + ' ' + p.path).toLowerCase().includes(q));
  if (SP.filter === 'todo') rows = rows.filter(({ c }) => c.state === 'warn' || c.state === 'bad');
  else if (SP.filter !== 'all') rows = rows.filter(({ p }) => p.lang === SP.filter);
  const rank = { bad: 0, warn: 1, ok: 2, folded: 3 };
  const home = (SP.d.identity || {}).home;
  rows.sort((a, b) => rank[a.c.state] - rank[b.c.state] || (a.p.path === home ? -1 : b.p.path === home ? 1 : a.p.path.localeCompare(b.p.path)));
  return rows;
}
function spRowState(p, c) {
  const s = SP.saved[p.path];
  if (s === 'saving') return `<span class="chip info">${L('נשמר · עולה לאתר', 'Saved · going up')}</span>`;
  if (s === 'live') return `<span class="chip ok">${L('באוויר', 'Live')}</span>`;
  if (s === 'late') return `<span class="chip warn" title="${esc(L('הבדיקה באוויר עוד לא מראה את המילים החדשות', 'The live read does not show the new words yet'))}">${L('עוד לא באוויר', 'Not live yet')}</span>`;
  const lv = spLiveOf(p.path);
  if (lv && lv.differs && c.state !== 'folded') return `<span class="chip warn" title="${esc(L('מה שבאוויר שונה ממה שהלשכה מגישה', 'What is live differs from what the office serves'))}">${L('שונה באוויר', 'Differs live')}</span>`;
  return spChipOf(c.state);
}
function spPages() {
  const all = spRows();
  const langs = [...new Set(SP.d.pages.map((p) => p.lang).filter(Boolean))];
  const filters = [['all', L('הכל', 'All')], ['todo', L('לבדיקה', 'To check')], ...(langs.length > 1 ? langs.map((l) => [l, spLang(l)]) : [])];
  const count = (f) => { const keep = SP.filter; SP.filter = f; const n = spRows().length; SP.filter = keep; return n; };
  const rows = all.slice(0, SP.shown).map(({ p, c }) => {
    const t = spVal(p, 'title'), d = spVal(p, 'desc');
    return `<button type="button" class="sp-row" data-sp-page="${esc(p.path)}" title="${esc(c.items.map(spSaid).join(' · ') || L('הכל תקין', 'All good'))}">
      <span class="c-page"><span class="t">${esc(t || L('(בלי כותרת)', '(no title)'))}</span><span class="p">/${esc(p.path.replace(/index\.html$/, ''))}</span></span>
      <span class="c-meter">${spTitleMeter(t)}</span><span class="c-meter">${spDescMeter(d)}</span>
      <span class="c-img">${p.og_image_src ? `<img src="${esc(p.og_image_src)}" alt="" loading="lazy">` : '<span class="sp-noimg">—</span>'}</span>
      <span class="c-state">${spRowState(p, c)}</span></button>`;
  }).join('');
  return `<section class="pg-card"><div class="pg-cardhead"><h2>${L('כל העמודים', 'All pages')}</h2>
      <span class="pg-hint">${L('הבעיות קודם; לחיצה על עמוד פותחת אותו לעריכה', 'Problems first; a page opens for editing')}</span>
      <div class="pg-actions"><button type="button" class="btn sm" id="sp-checkall" title="${esc(L('קורא עכשיו כל עמוד מהאתר החי ומשווה למה שהלשכה מגישה', 'Reads every page from the live site now and compares it with what the office serves'))}">${L('בדוק הכל באוויר', 'Check all live')}</button></div></div>
    <div class="sp-tools"><input class="sp-in" id="sp-q" placeholder="${esc(L('חיפוש עמוד…', 'Find a page…'))}" value="${esc(SP.q)}" aria-label="${esc(L('חיפוש עמוד', 'Find a page'))}">
      <div class="tabs sp-strip">${filters.map(([k, t]) => `<button type="button" class="tab${SP.filter === k ? ' on' : ''}" data-sp-filter="${esc(k)}">${esc(t)} <span class="num">${num(count(k))}</span></button>`).join('')}</div></div>
    <div class="sp-rows"><div class="sp-row head"><span>${L('עמוד', 'Page')}</span><span>${L('כותרת בגוגל (רוחב)', 'Google title (width)')}</span><span>${L('תיאור', 'Description')}</span><span>${L('שיתוף', 'Share')}</span><span>${L('מצב', 'State')}</span></div>
      ${rows || `<div class="pg-empty">${L('אין עמוד כזה', 'No such page')}</div>`}</div>
    ${all.length > SP.shown ? `<button type="button" class="btn ghost sp-more" id="sp-more">${L(`הצג עוד ${num(Math.min(30, all.length - SP.shown))} מתוך ${num(all.length - SP.shown)}`, `Show ${num(Math.min(30, all.length - SP.shown))} more of ${num(all.length - SP.shown)}`)}</button>` : ''}
    ${SP.d.truncated ? `<div class="pg-hint">${L('מוצגים העמודים הראשונים בלבד — לאתר יש יותר.', 'Only the first pages are shown — the site has more.')}</div>` : ''}
  </section>`;
}

// ── a page's editor: a drawer at the reading end, the list stays in view ───────────────────────────────────────
// where a field's words come from: its slot in «זהות», the page's own file, or what is being typed here
function spSrc(p, k) {
  const e = SP.edits[p.path] || {};
  return e[k] !== undefined ? `<span class="sp-src edited">${L('נערך בעמוד הזה', 'Edited on this page')}</span> <button type="button" class="sp-reset" data-sp-undo="${k}">${L('חזרה', 'Undo')}</button>`
    : `<span class="sp-src"${p.slots[k] ? ` title="${esc(p.slots[k])}"` : ''}>${p.slots[k] ? L('מתוך «זהות»', 'From «Identity»') : L('כתוב בעמוד', 'Written in the page')}</span>`;
}
function spField(p, k, label, area) {
  const v = spVal(p, k) || '';
  const box = area ? `<textarea class="sp-in" data-sp-k="${k}" rows="3" id="sp-f-${k}">${esc(v)}</textarea>` : `<input class="sp-in" data-sp-k="${k}" id="sp-f-${k}" value="${esc(v)}">`;
  return `<div class="sp-field"><label for="sp-f-${k}">${label} <span class="src" id="sp-s-${k}">${spSrc(p, k)}</span></label>${box}
    <div id="sp-m-${k}">${k === 'title' || k === 'og_title' ? spTitleMeter(v) : spDescMeter(v)}</div></div>`;
}
// «לפני 0 שניות» is not said: a read of the last moments is «עכשיו»
const spAgo = (at) => (Date.now() / 1000 - at < 10 ? L('עכשיו', 'just now') : ago(at));
function spFindings(p) {
  return spChecks(p).items.map((x) => `<div class="finding ${x.sev === 'bad' ? 'error' : x.sev}"><div class="ft">${esc(spSaid(x))}</div></div>`).join('');
}
function spEditor() {
  let layer = $('sp-layer');
  const p = SP.page ? spRow(SP.page) : null;
  if (!p) { if (layer) layer.remove(); return; }
  if (!layer) { layer = document.createElement('div'); layer.id = 'sp-layer'; document.body.appendChild(layer); }
  const e = SP.edits[p.path] || {};
  const readOnly = SP.d.built && ['title', 'desc', 'og_title', 'og_desc'].some((k) => !p.slots[k]);
  let body = '';
  if (SP.tab === 'google') {
    body = `<div class="sp-stage" id="sp-pv">${spGoogle(p, 'mobile')}</div>
      <div class="sp-cap">${L('התצוגה נבנית ממה שכתוב למטה, כפי שגוגל יקבל אותו. גוגל לפעמים משכתב כותרת — כותרת ייחודית וברורה מקטינה את זה.', 'Drawn from the fields below, as Google will get them. Google sometimes rewrites a title — a unique, clear one makes that rarer.')}</div>
      <div id="sp-fx">${spFindings(p)}</div>
      ${spField(p, 'title', L('הכותרת בגוגל', 'The title in Google'), false)}
      ${spField(p, 'desc', L('התיאור בגוגל', 'The description in Google'), true)}
      <div class="kv"><span class="k">${L('הכתובת', 'Address')}</span><span class="v mono ltr">${esc(p.url)}</span></div>`;
  } else if (SP.tab === 'share') {
    const same = spSame(p);
    body = `<div class="sp-stage sp-cards" id="sp-pv">${spCard(p, 'wa')}${spCard(p, 'tg')}</div>
      <div class="sp-cap">${L('וואטסאפ, טלגרם ופייסבוק קוראים את אותם שלושה דברים: כותרת, תיאור ותמונה. כרטיס שכבר נשלח נשאר כמו שהיה — שיתוף חדש מראה את החדש.', 'WhatsApp, Telegram and Facebook read the same three things: a title, a description and a picture. A card already sent stays as it was — a new share shows the new one.')}</div>
      <label class="sp-sw"><input type="checkbox" id="sp-same" ${same ? 'checked' : ''}> ${L('כמו בגוגל — אותה כותרת ואותו תיאור', 'As in Google — the same title and description')}</label>
      ${same ? '' : spField(p, 'og_title', L('הכותרת בכרטיס', 'The card title'), false) + spField(p, 'og_desc', L('התיאור בכרטיס', 'The card description'), true)}
      <div class="sp-field"><label>${L('התמונה בכרטיס', 'The card picture')}</label><div class="sp-asset">${p.og_image_src ? `<img src="${esc(p.og_image_src)}" width="152" height="80" alt="">` : '<span class="sp-noimg">—</span>'}
        <div class="kv"><span class="k">${L('מאיפה', 'From')}</span><span class="v">${!p.og_image ? L('אין לעמוד תמונה', 'The page has none') : p.og_image.split('?')[0] === (((SP.d.identity || {}).picture || {}).url || '').split('?')[0] ? L('התמונה של האתר', "The site's picture") : L('תמונה של העמוד הזה', "This page's own picture")}</span>
          <span class="k">${L('אם אין', 'If none')}</span><span class="v">${L('של העמוד ← של האתר ← בלי תמונה', "The page's ← the site's ← none")}</span></div></div></div>`;
  } else if (SP.tab === 'adv') {
    const twin = (p.hreflang || []).filter((h) => h.lang !== p.lang && h.lang !== 'x-default');
    body = `<div class="kv"><span class="k">${L('בגוגל', 'In Google')}</span><span class="v">${p.noindex ? L('מוסתר (noindex)', 'Hidden (noindex)') : p.own ? L('מוצג', 'Shown') : L('מאוחד לעמוד המקורי', 'Folded into the original')}</span>
        <span class="k">${L('העמוד המקורי', 'Original page')}</span><span class="v mono ltr">${esc(p.canonical || p.url)}</span>
        <span class="k">${L('שפה', 'Language')}</span><span class="v">${esc(spLang(p.lang || '—'))}</span>
        ${twin.map((h) => `<span class="k">${L('עמוד תאום', 'Twin page')} · ${esc(spLang(h.lang))}</span><span class="v mono ltr">${esc(h.href)}</span>`).join('')}
        <span class="k">${L('שם האתר בכרטיס', 'Site name on the card')}</span><span class="v">${esc(p.og_site || '—')}</span>
        <span class="k">${L('מקורות', 'Sources')}</span><span class="v mono ltr">${esc(Object.entries(p.slots).map(([k, v]) => `${k}=${v}`).join(' · ') || L('אין — הכל כתוב בעמוד', 'None — all written in the page'))}</span></div>
      <div class="pg-hint">${L('העמוד המקורי, השפה והעמוד התאום כתובים בקובץ העמוד. להסתיר עמוד מגוגל — שם, עם הדגמה ואישור, כי זה מוריד אותו מהחיפוש.', "The original page, the language and the twin are written in the page's file. Hiding a page from Google is done there, with a demo and a yes, because it takes it out of search.")}</div>`;
  } else {
    const lv = SP.live[p.path];
    const FIELDS = [['title', L('כותרת', 'Title')], ['desc', L('תיאור', 'Description')], ['canonical', L('העמוד המקורי', 'Original page')],
      ['og_title', L('כותרת בכרטיס', 'Card title')], ['og_desc', L('תיאור בכרטיס', 'Card description')], ['og_site', L('שם האתר', 'Site name')], ['og_image', L('תמונה בכרטיס', 'Card picture')]];
    const row = (k, label) => `<div class="k">${label}</div><div>${esc(lv.saved[k] || '—')}</div><div>${esc(lv.live[k] || '—')}</div><div>${spChipOf(lv.same[k] ? 'ok' : 'warn', lv.same[k] ? L('זהה', 'Same') : L('שונה', 'Differs'))}</div>`;
    body = !lv ? `<div class="pg-empty">${L('העמוד עוד לא נקרא מהאתר החי. «בדוק עכשיו» קורא אותו כמו שזחלן של גוגל או וואטסאפ מקבל אותו.', 'The page has not been read from the live site yet. «Check now» reads it as a Google or WhatsApp crawler gets it.')}</div>`
      : lv.status === 0 || lv.error ? `<div class="finding error"><div class="ft">${esc(lv.reason || L('האתר לא ענה', 'The site did not answer'))}</div><div class="fd ltr">${esc((lv.chain || []).map((c) => c.status + ' ' + c.url).join(' → '))}</div></div>`
      : `<div class="pg-hint">${L(`נקרא מהאתר החי ${spAgo(lv.at)}, תוך ${num(lv.ms)} מ״ש — כמו שזחלן מקבל אותו.`, `Read from the live site ${spAgo(lv.at)}, in ${num(lv.ms)} ms — as a crawler gets it.`)} ${lv.status !== 200 ? `<b>${L(`הכתובת ענתה ${lv.status}, לא עמוד תקין`, `The address answered ${lv.status}, not a page`)}</b>` : ''}</div>
        <div class="sp-live"><div class="h">${L('מה', 'What')}</div><div class="h">${L('הלשכה מגישה', 'The office serves')}</div><div class="h">${L('באוויר', 'Live')}</div><div class="h"></div>
        ${FIELDS.map(([k, label]) => row(k, label)).join('')}</div>
        ${lv.image ? `<div class="pg-hint">${lv.image.error ? esc(lv.image.reason || '') : L(`תמונת הכרטיס באוויר: ${lv.image.w}×${lv.image.h} · ${Math.round(lv.image.bytes / 1024)}KB`, `The card picture live: ${lv.image.w}×${lv.image.h} · ${Math.round(lv.image.bytes / 1024)}KB`)}</div>` : ''}`;
    body += `<div class="pg-row"><button type="button" class="btn sm" id="sp-recheck" title="${esc(L('קורא את העמוד מהאתר החי עכשיו', 'Reads the page from the live site now'))}">${L('בדוק עכשיו', 'Check now')}</button>
      <a class="btn ghost sm" target="_blank" rel="noopener" href="https://developers.facebook.com/tools/debug/?q=${encodeURIComponent(p.url)}" title="${esc(L('הכלי של פייסבוק: קורא את הכרטיס מחדש ומרענן אותו', "Facebook's tool: reads the card again and refreshes it"))}">${L('הכלי של פייסבוק', "Facebook's tool")}</a>
      <a class="btn ghost sm" target="_blank" rel="noopener" href="https://search.google.com/test/rich-results?url=${encodeURIComponent(p.url)}" title="${esc(L('הבדיקה של גוגל לנתונים המובנים של העמוד', "Google's test of the page's structured data"))}">${L('הבדיקה של גוגל', "Google's test")}</a></div>`;
  }
  const dirty = Object.keys(e).length > 0;
  layer.innerHTML = `<div class="sp-scrim" id="sp-scrim"></div><aside class="sp-drawer" role="dialog" aria-modal="true" aria-label="${esc(L('עריכת עמוד', 'Editing a page'))}">
    <div class="sp-dh"><div class="sp-dt"><h2>${esc(p.title || p.path)}</h2><div class="p">${esc(p.url)}</div></div>
      <button type="button" class="sp-x" id="sp-close" title="${esc(L('סגירה (Esc)', 'Close (Esc)'))}" aria-label="${esc(L('סגירה', 'Close'))}">×</button></div>
    <div class="sp-dtabs"><div class="tabs">${SP_TABS.map(([k, he, en]) => `<button type="button" class="tab${SP.tab === k ? ' on' : ''}" data-sp-tab="${k}">${L(he, en)}</button>`).join('')}</div></div>
    <div class="sp-db">${readOnly && SP.tab !== 'live' && SP.tab !== 'adv' ? `<div class="finding info"><div class="ft">${L('האתר נבנה מקוד המקור שלו', 'The site is built from its source')}</div><div class="fd">${L('שדה שעוד לא מחובר ל«זהות» מתחברים במקור של האתר — הבנייה הבאה הייתה מוחקת חיבור שנכתב כאן.', "A field not yet connected to «Identity» is connected in the site's source — the next build would drop one written here.")}</div></div>` : ''}${body}</div>
    <div class="sp-df"><button type="button" class="btn primary" id="sp-save-page" ${dirty ? '' : 'disabled'} title="${esc(spSaveHint())}">${L('שמור ב«זהות»', 'Save in «Identity»')}</button>
      <button type="button" class="btn ghost" id="sp-close2">${dirty ? L('סגור בלי לשמור', 'Close without saving') : L('סגור', 'Close')}</button></div></aside>`;
  if (SP.tab === 'live' && !SP.live[p.path]) spRead(p.path).then(() => { if (SP.page === p.path && SP.tab === 'live') spEditor(); });
}
// the words being typed: the preview and the meter at once, the server's rules after a breath
function spTyped(k) {
  const p = spRow(SP.page); if (!p) return;
  const pv = $('sp-pv');
  if (pv) pv.innerHTML = SP.tab === 'share' ? spCard(p, 'wa') + spCard(p, 'tg') : spGoogle(p, 'mobile');
  const m = $('sp-m-' + k);
  if (m) m.innerHTML = k === 'title' || k === 'og_title' ? spTitleMeter(spVal(p, k)) : spDescMeter(spVal(p, k));
  const src = $('sp-s-' + k); if (src) src.innerHTML = spSrc(p, k);
  const save = $('sp-save-page'); if (save) save.disabled = !SP.edits[p.path];
  const close = $('sp-close2'); if (close) close.textContent = SP.edits[p.path] ? L('סגור בלי לשמור', 'Close without saving') : L('סגור', 'Close');
  clearTimeout(SP.timer);
  SP.timer = setTimeout(async () => {
    const e = SP.edits[p.path];
    if (!e) { delete SP.typed[p.path]; const fx = $('sp-fx'); if (fx) fx.innerHTML = spFindings(p); return; }
    const fields = {}; for (const f of ['title', 'desc', 'og_title', 'og_desc']) if (e[f] !== undefined) fields[f] = e[f];
    const r = await api(spApi('/check'), { method: 'POST', body: JSON.stringify({ path: p.path, fields }) });
    if (r.ok && SP.edits[p.path] === e) { SP.typed[p.path] = r.body; const fx = $('sp-fx'); if (fx) fx.innerHTML = spFindings(p); }
  }, 350);
}
async function spRead(path) {
  const r = await api(spApi('/live?path=' + encodeURIComponent(path)));
  if (r.ok) SP.live[path] = r.body;
  return r;
}
function spClose() { SP.page = null; spToHash(); spEditor(); }

async function spSavePage() {
  const p = spRow(SP.page); if (!p) return;
  const e = SP.edits[p.path] || {};
  const fields = {};
  for (const f of ['title', 'desc', 'og_title', 'og_desc']) if (e[f] !== undefined) fields[f] = e[f];
  const same = spSame(p);
  if (same) {
    delete fields.og_title; delete fields.og_desc;
    if (e.og_same !== undefined || fields.title !== undefined || fields.desc !== undefined) fields.og_same = true;
  } else if (e.og_same === false) fields.og_same = false;
  const btn = $('sp-save-page'); if (btn) { btn.disabled = true; btn.textContent = L('שומר…', 'Saving…'); }
  const r = await api(spApi(), { method: 'POST', body: JSON.stringify({ path: p.path, fields }) });
  if (!r.ok) {
    if (btn) { btn.disabled = false; btn.textContent = L('שמור ב«זהות»', 'Save in «Identity»'); }
    binaTell(r.body.error || binaSaid(r.status), 'bad');
    return;
  }
  delete SP.edits[p.path]; delete SP.typed[p.path];
  SP.saved[p.path] = 'saving';
  spClose();
  spDraw();
  if (r.body.live === 'publish') {                  // the server said where the words are: «זהות» alone, until a publish
    SP.saved[p.path] = 'late';
    spDraw();
    binaTell(L('נשמר ב«זהות» — העמוד יעלה לאתר בפרסום הבא של «זהות»', 'Saved in «Identity» — the page goes up at the next «Identity» publish'), 'ok');
    return;
  }
  binaTell(L('נשמר ב«זהות» — העמוד עולה לאתר', 'Saved in «Identity» — the page is going up'), 'ok');
  const job = await spSettle();
  if (job.error) binaTell(L('הסנכרון אחרי השמירה נכשל: ', 'The sync after saving failed: ') + job.error, 'bad');
  spWatch(p.path, fields, job);
}
// after a save: read the page from the live site until it says the new words (the office serves them at once;
// a sync or an edge between can take a moment), then say so — or say it is not there yet
async function spWatch(path, fields, job) {
  const want = Object.entries(fields).filter(([k]) => ['title', 'desc', 'og_title', 'og_desc'].includes(k));
  const norm = (s) => String(s || '').split(/\s+/).filter(Boolean).join(' ');     // as the server saves and reads
  for (let i = 0; i < 12; i++) {
    await new Promise((res) => setTimeout(res, i ? 5000 : 1500));
    const r = await spRead(path);
    const lv = r.ok ? r.body : null;
    if (lv && lv.live && want.every(([k, v]) => norm(lv.live[k]) === norm(v))) {
      SP.saved[path] = 'live';
      spDraw();
      binaTell(L('באוויר — נקרא מהאתר החי. גוגל יראה בסריקה הבאה', 'Live — read from the live site. Google sees it at its next crawl'), 'ok',
        { more: spEngines(job || {}) });
      return;
    }
  }
  SP.saved[path] = 'late';
  spDraw();
  binaTell(L('נשמר, אבל הבדיקה באוויר עוד לא מראה את המילים החדשות — «באוויר» בעמוד מראה מה שונה', 'Saved, but the live read does not show the new words yet — «Live» on the page shows what differs'), 'warn');
}
async function spSaveIdentity() {
  const ch = spIdentChanged();
  const body = { identity: {} };
  if (Object.keys(ch.names).length) body.identity.names = ch.names;
  if (ch.alt) body.identity.alternate = SP.ident.alternate;
  const btn = $('sp-save-id'); if (btn) { btn.disabled = true; btn.textContent = L('שומר…', 'Saving…'); }
  const r = await api(spApi(), { method: 'POST', body: JSON.stringify(body) });
  if (!r.ok) { binaTell(r.body.error || binaSaid(r.status), 'bad'); spDraw(); return; }
  // the language's other pages are written in the background (DGO-3973): said with their number, then followed
  const pages = r.body.pages ? ' · ' + L(`${one(r.body.pages, 'עמוד אחד נוסף', 'עמודים נוספים')} ${r.body.pages === 1 ? 'מקבל' : 'מקבלים'} את השם עכשיו, ברקע`,
    `${r.body.pages === 1 ? 'one more page gets' : num(r.body.pages) + ' more pages get'} the name now, in the background`) : '';
  binaTell((r.body.live === 'now' ? L('נשמר ב«זהות» — האתר מגיש את השם החדש', 'Saved in «Identity» — the site serves the new name')
    : r.body.live === 'sync' ? L('נשמר ב«זהות» ונכתב בעמוד הבית — השם עולה לאתר אחרי הסנכרון', 'Saved in «Identity» and written into the home page — the name goes up after the sync')
      : L('נשמר ב«זהות» — השם יעלה לאתר בפרסום הבא של «זהות»', 'Saved in «Identity» — the name goes up at the next «Identity» publish')) + pages, 'ok');
  const job = await spSettle();
  if (job.done === false) { binaTell(L('הכתיבה בעמודים ממשיכה ברקע — רעננו את המסך כדי לראות כמה נכתבו', 'Writing the pages goes on in the background — refresh the screen to see how many are written'), 'ok'); return; }
  if (job.error) binaTell(L('הסנכרון אחרי השמירה נכשל: ', 'The sync after saving failed: ') + job.error, 'bad');
  else if ((job.failed || []).length) binaTell(L(`${one(job.failed.length, 'עמוד אחד לא נכתב', 'עמודים לא נכתבו')}: ${job.failed[0].page} — ${job.failed[0].why}`, `${job.failed.length === 1 ? 'One page was' : num(job.failed.length) + ' pages were'} not written: ${job.failed[0].page} — ${job.failed[0].why}`), 'warn');
  else if (spEngines(job)) binaTell(spEngines(job), job.indexnow ? 'ok' : 'warn');
}
async function spConnect(lang) {
  const n = ((SP.d.identity || {}).names || []).find((x) => x.lang === lang) || {};
  if (!await binaAsk({ title: L('לחבר את כל העמודים לשם האתר?', 'Connect every page to the site name?'), ok: L('חיבור', 'Connect'),
      body: L(`${one(n.pages - n.mapped, 'עמוד אחד', 'עמודים')} ב${spLang(lang)} — כל אחד יקרא את שם האתר מ«זהות» (og:site_name). הקבצים נכתבים על המחשב של האתר, עמוד אחר עמוד, ואז העותק של הלשכה מתעדכן.`,
        `${n.pages - n.mapped === 1 ? 'One' : num(n.pages - n.mapped)} ${spLang(lang)} ${n.pages - n.mapped === 1 ? 'page reads' : 'pages read'} the site name from «Identity» (og:site_name). The files are written on the site's computer page by page, then the office's copy is refreshed.`) })) return;
  const r = await api(spApi(), { method: 'POST', body: JSON.stringify({ connect: { lang } }) });
  if (!r.ok) { binaTell(r.body.error || binaSaid(r.status), 'bad'); return; }
  for (let i = 0; i < 400; i++) {                   // 20 minutes: a site of thousands of pages, one door call each
    await new Promise((res) => setTimeout(res, 3000));
    if (!SP.d || location.hash.indexOf('/presence') < 0) return;
    const g = await api(spApi());
    if (!g.ok) continue;
    const job = g.body.job || {};
    if (job.what !== 'connect') {                    // the office restarted and the job went with it
      SP.reading = ''; spChip();
      binaTell(L('הלשכה כבר לא מחזיקה את החיבור — רענן וראה כמה עמודים מחוברים', 'The office no longer holds the job — refresh to see how many pages are connected'), 'warn');
      return;
    }
    SP.reading = job.done ? '' : L(`מחבר עמודים: ${num(job.count || 0)} מתוך ${num(job.total || 0)}`, `Connecting pages: ${num(job.count || 0)} of ${num(job.total || 0)}`);
    spChip();
    if (job.done) {
      spTake(g.body); spDraw();
      binaTell(job.error ? L('החיבור נעצר: ', 'Connecting stopped: ') + job.error
        : L(one(job.changed || 0, 'עמוד אחד מחובר לשם האתר', 'עמודים מחוברים לשם האתר'), one(job.changed || 0, 'One page connected to the site name', 'pages connected to the site name')),
        job.error ? 'bad' : 'ok');
      return;
    }
  }
  SP.reading = ''; spChip();
}
async function spCheckAll(btn) {
  const pages = SP.d.pages.filter((p) => p.own);
  btn.disabled = true;
  let done = 0, differ = 0, failed = 0, next = 0;
  const work = async () => {
    while (next < pages.length && SP.d) {
      const p = pages[next++];
      const r = await spRead(p.path);
      done++;
      if (!r.ok || !r.body.status) failed++; else if (!r.body.same_all) differ++;
      SP.reading = L(`קורא את האתר החי: ${num(done)} מתוך ${num(pages.length)}`, `Reading the live site: ${num(done)} of ${num(pages.length)}`);
      spChip();
    }
  };
  await Promise.all([work(), work(), work()]);
  SP.reading = '';
  spDraw();
  binaTell(L(`נקראו מהאתר החי ${one(done, 'עמוד אחד', 'עמודים')} — ${differ ? `${one(differ, 'אחד שונה', 'שונים')} ממה שהלשכה מגישה` : 'הכל זהה למה שהלשכה מגישה'}${failed ? `, ${one(failed, 'אחד לא ענה', 'לא ענו')}` : ''}`,
    `Read ${one(done, 'one page', 'pages')} from the live site — ${differ ? `${one(differ, 'one differs', 'differ')} from what the office serves` : 'all match what the office serves'}${failed ? `, ${one(failed, 'one did not answer', 'did not answer')}` : ''}`),
    differ || failed ? 'warn' : 'ok');
}

// one listener per kind for the whole section, on the document: the screen and its drawer are drawn again often
document.addEventListener('click', (ev) => {
  if (!SP.d || S.tab !== 'presence') return;
  const t = ev.target.closest('button,[id=sp-scrim]');
  if (!t) return;
  const ds = t.dataset;
  if (ds.spPrev) { SP.prev = ds.spPrev; spDraw(); }
  else if (ds.spFilter) { SP.filter = ds.spFilter; SP.shown = 30; spToHash(); spDraw(); }
  else if (t.id === 'sp-more') { SP.shown += 30; spDraw(); }
  else if (ds.spPage) { SP.page = ds.spPage; SP.tab = 'google'; spToHash(); spEditor(); }
  else if (ds.spTab) { SP.tab = ds.spTab; spToHash(); spEditor(); }
  else if (t.id === 'sp-close' || t.id === 'sp-close2' || t.id === 'sp-scrim') spClose();
  else if (ds.spUndo) { const e = SP.edits[SP.page] || {}; delete e[ds.spUndo]; if (!Object.keys(e).length) delete SP.edits[SP.page]; spEditor(); spDraw(); }
  else if (t.id === 'sp-save-page') spSavePage();
  else if (t.id === 'sp-recheck') { t.disabled = true; t.textContent = L('קורא…', 'Reading…'); const path = SP.page; spRead(path).then(() => { if (SP.page === path) spEditor(); spDraw(); }); }
  else if (ds.spNameReset) { SP.ident.names[ds.spNameReset] = (((SP.d.identity || {}).names || []).find((n) => n.lang === ds.spNameReset) || {}).value || ''; spDraw(); }
  else if (ds.spAltX !== undefined) { SP.ident.alternate = SP.ident.alternate.filter((_, i) => i !== Number(ds.spAltX)); spDraw(); }
  else if (t.id === 'sp-alt-add') { const v = ($('sp-alt-new').value || '').trim(); if (v && !SP.ident.alternate.includes(v)) { SP.ident.alternate = [...SP.ident.alternate, v]; spDraw(); } }
  else if (t.id === 'sp-undo-id') { spLoad().then(spDraw); }
  else if (t.id === 'sp-save-id') spSaveIdentity();
  else if (ds.spConnect) spConnect(ds.spConnect);
  else if (t.id === 'sp-checkall') spCheckAll(t);
});
document.addEventListener('input', (ev) => {
  if (!SP.d || S.tab !== 'presence') return;
  const el = ev.target;
  if (el.dataset.spK) {
    const p = spRow(SP.page); if (!p) return;
    const k = el.dataset.spK;
    const e = (SP.edits[p.path] = SP.edits[p.path] || {});
    if (el.value === (p[k] || '')) delete e[k]; else e[k] = el.value;
    if (!Object.keys(e).length) delete SP.edits[p.path];
    spTyped(k);
  } else if (el.dataset.spName) {
    SP.ident.names[el.dataset.spName] = el.value;
    const pos = el.selectionStart; spDraw();
    const again = document.querySelector(`[data-sp-name="${el.dataset.spName}"]`);
    if (again) { again.focus(); again.setSelectionRange(pos, pos); }
  } else if (el.id === 'sp-q') {
    SP.q = el.value; SP.shown = 30; spDraw();
    const q = $('sp-q'); if (q) { q.focus(); q.setSelectionRange(SP.q.length, SP.q.length); }
  }
});
document.addEventListener('change', (ev) => {
  if (!SP.d || S.tab !== 'presence' || ev.target.id !== 'sp-same') return;
  const p = spRow(SP.page); if (!p) return;
  const e = (SP.edits[p.path] = SP.edits[p.path] || {});
  if (ev.target.checked === spSameNow(p)) delete e.og_same; else e.og_same = ev.target.checked;
  if (ev.target.checked) { delete e.og_title; delete e.og_desc; }       // the card follows Google's words now
  if (!Object.keys(e).length) delete SP.edits[p.path];
  spEditor();
});
document.addEventListener('keydown', (ev) => {
  if (ev.key === 'Escape' && SP.page && S.tab === 'presence') spClose();
  if (ev.key === 'Enter' && ev.target.id === 'sp-alt-new') { ev.preventDefault(); $('sp-alt-add').click(); }
});

async function del(s, purge) {
  let confirmToken = '';
  if (purge) {
    // the action is not offered until the site's id is typed: deleting a directory is for good
    const typed = await binaAsk({ title: L('למחוק את תיקיית האתר?', "Delete the site's folder?"), body: L('המחיקה אינה הפיכה.', 'The deletion cannot be undone.'), ok: L('מחיקה לצמיתות', 'Delete for good'),
      danger: true, facts: [[L('תיקייה', 'Folder'), s.root], [L('מחשב', 'Computer'), s.machine]],
      input: { label: L('להמשך, הקלד את מזהה האתר: ', "To go on, type the site's ID: ") + s.id, must: s.id, dir: 'ltr' } });
    if (typed == null) return;
    confirmToken = s.id;
  } else if (!await binaAsk({ title: L('להסיר את האתר מהניהול?', 'Remove the site from management?'), ok: L('הסרה', 'Remove'), danger: true,
                             body: L('הקונטיינר ייעצר, התוכן יישאר.', 'The container stops, the content stays.') })) return;
  const r = await api(`api/sites/${encodeURIComponent(s.id)}?purge_files=${purge ? 1 : 0}` +
    `&confirm=${encodeURIComponent(confirmToken)}&stop=1`, { method: 'DELETE' });
  if (r.ok) { go('#/'); return; }
  showOut('#del-out', r, '');
}

function showOut(sel, r, okMsg) {
  const el = $(sel);
  el.classList.remove('hidden');
  el.className = 'out ' + (r.ok ? 'ok' : 'err');
  el.textContent = r.ok ? (okMsg || JSON.stringify(r.body, null, 2))
                        : ((r.body && (r.body.error || r.body.detail)) || binaSaid(r.status));
}

// ── new site wizard ──────────────────────────────────────────────────────────────────────────────
async function wizard() {
  if (!S.machines.length) {
    const m = await api('api/machines?probe=1');
    if (m.ok) S.machines = m.body.machines || [];
  }
  $('title').textContent = L('אתר חדש', 'New site');
  $('sub').textContent = L('הלשכה תרנדר חבילת אתר על המחשב שתבחר ותרים אותה.', 'The office renders a site bundle on the computer you choose and brings it up.');
  if (!S.machines.length) {
    $('view').innerHTML = `<section class="card"><h3>${L('אין מחשבים זמינים', 'No computers available')}</h3>
      <p class="note">${L(`כדי להרים אתר צריך מחשב ברשימת „מחשבים”. הוסף מחשב שם (ואשר את המפתח),
        ואז חזור לכאן.`, 'A site needs a computer in the “Computers” list. Add a computer there (and approve the key), then come back here.')}</p></section>`;
    return;
  }
  const kinds = [['static', L('אתר סטטי', 'Static site'), L('קבצים שיושבים בתיקייה ונמסרים על ידי nginx', 'Files that sit in a folder and are served by nginx')],
                 ['static-built', L('אתר שנבנה מקוד', 'Site built from code'), L('מאגר git שנבנה (Eleventy/Vite/…) ואז נמסר', 'A git repository that is built (Eleventy/Vite/…) and then served')],
                 ['proxy', L('פרוקסי', 'Proxy'), L('האתר רץ במקום אחר וה-nginx של הלשכה מגיש אותו', "The site runs elsewhere and the office's nginx serves it")]];
  $('view').innerHTML = `
    <section class="card"><h3>${L('פרטי האתר', "The site's details")}</h3>
      <div class="grid">
        <div><label>${L('מזהה (אנגלית, מקפים)', 'ID (Latin letters, hyphens)')}</label><input id="n-id" class="ltr" placeholder="my-site"></div>
        <div><label>${L('שם', 'Name')}</label><input id="n-label" placeholder="${L('האתר שלי', 'My site')}"></div>
        <div><label>${L('דומיינים (שורה לכל אחד; הראשון ראשי)', 'Domains (one per line; the first is the main one)')}</label>
          <textarea id="n-hosts" class="ltr" placeholder="example.co.il\nwww.example.co.il"></textarea></div>
        <div><label>${L('מחשב', 'Computer')}</label><select id="n-machine">${S.machines.map((m) =>
          `<option value="${esc(m.id)}">${esc(m.label || m.id)} — ${esc(m.host || '')}</option>`).join('')}</select></div>
        <div><label>${L('תיקייה על המחשב (ריק = /opt/bina-sites/&lt;id&gt;)', 'Folder on the computer (empty = /opt/bina-sites/&lt;id&gt;)')}</label>
          <input id="n-root" class="ltr"></div>
      </div>
      <label style="margin-top:14px">${L('סוג האתר', "The site's kind")}</label>
      <div class="grid" id="n-kinds">${kinds.map(([k, t, d], i) =>
        `<div class="prov ${i === 0 ? 'sel' : ''}" data-kind="${k}">
          <div class="name">${t}</div><div class="meta">${d}</div></div>`).join('')}</div>
      <div id="n-content" style="margin-top:10px"></div>
      <div class="actions-row" style="margin-top:14px">
        <button class="btn primary" id="n-create">${L('צור אתר', 'Create the site')}</button>
        <label class="row" style="gap:6px"><input type="checkbox" id="n-deploy" checked
          style="width:auto"> ${L('ופרוס אותו על המחשב מיד', 'and deploy it on the computer at once')}</label>
        <button class="btn ghost" onclick="location.hash='#/'">${L('ביטול', 'Cancel')}</button>
      </div>
      <div id="n-out" class="out hidden"></div>
    </section>`;
  let kind = 'static';
  const contentFor = (k) => {
    if (k === 'static') return `<label>${L('תיקיית התוכן בתוך תיקיית האתר', "The content folder inside the site's folder")}</label>
      <input id="n-dir" class="ltr" value="site">`;
    if (k === 'static-built') return `<div class="grid">
      <div><label>${L('מאגר git', 'git repository')}</label><input id="n-repo" class="ltr" placeholder="https://github.com/…"></div>
      <div><label>${L('ענף', 'Branch')}</label><input id="n-branch" class="ltr" value="main"></div>
      <div><label>${L('פקודת הבנייה (בתוך הקונטיינר)', 'The build command (inside the container)')}</label>
        <input id="n-build" class="ltr" value="npm ci && npm run build"></div></div>`;
    return `<label>${L('כתובת ה-upstream', 'The upstream address')}</label>
      <input id="n-upstream" class="ltr" placeholder="http://host:port">`;
  };
  $('n-content').innerHTML = contentFor('static');
  document.querySelectorAll('[data-kind]').forEach((el) => {
    el.onclick = () => {
      kind = el.dataset.kind;
      document.querySelectorAll('[data-kind]').forEach((x) => x.classList.toggle('sel', x === el));
      $('n-content').innerHTML = contentFor(kind);
    };
  });
  $('n-create').onclick = async (e) => {
    const id = $('n-id').value.trim().toLowerCase();
    const body = {
      id, label: $('n-label').value.trim() || id, kind,
      hosts: $('n-hosts').value.split(/\s*[,\n]\s*/).filter(Boolean),
      machine: $('n-machine').value,
      root: $('n-root').value.trim() || undefined,
      deploy: $('n-deploy').checked,
      content: kind === 'static'
        ? { type: 'dir', dir: $('n-dir').value.trim() || 'site' }
        : kind === 'static-built'
          ? { type: 'git', repo: $('n-repo').value.trim(), branch: $('n-branch').value.trim() || 'main',
              build: { command: $('n-build').value.trim() } }
          : { type: 'dir', upstream: $('n-upstream').value.trim() },
    };
    e.target.disabled = true;
    const r = await api('api/sites', { method: 'POST', body: JSON.stringify(body) });
    e.target.disabled = false;
    showOut('#n-out', r, '');
    if (r.ok) go('#/s/' + id);
  };
}

// ── adoption ─────────────────────────────────────────────────────────────────────────────────────
async function adopt() {
  if (!S.machines.length) {
    const m = await api('api/machines?probe=0');
    if (m.ok) S.machines = m.body.machines || [];
  }
  $('title').textContent = L('אימוץ אתר קיים', 'Adopt an existing site');
  $('sub').textContent = L('קונטיינר שכבר מגיש אתר על אחד המחשבים — הלשכה תנהל אותו כמו את שלה.', 'A container already serving a site on one of the computers — the office manages it like its own.');
  $('view').innerHTML = `
    <section class="card"><h3>${L('מה לאמץ', 'What to adopt')}</h3>
      <div class="grid">
        <div><label>${L('מחשב', 'Computer')}</label><select id="a-machine">${S.machines.map((m) =>
          `<option value="${esc(m.id)}">${esc(m.label || m.id)} — ${esc(m.host || '')}</option>`).join('')}</select></div>
        <div><label>${L('שם הקונטיינר', 'Container name')}</label><input id="a-container" class="ltr" placeholder="my-site-web"></div>
      </div>
      <div class="actions-row" style="margin-top:12px">
        <button class="btn" id="a-inspect">${L('בדוק מה רץ שם', 'Check what runs there')}</button>
        <button class="btn ghost" onclick="location.hash='#/'">${L('ביטול', 'Cancel')}</button>
      </div>
      <div id="a-out" class="out hidden"></div>
    </section>
    <div id="a-form"></div>`;
  $('a-inspect').onclick = async (e) => {
    e.target.disabled = true;
    const r = await api(`api/machines/${encodeURIComponent($('a-machine').value)}/inspect`,
      { method: 'POST', body: JSON.stringify({ container: $('a-container').value.trim() }) });
    e.target.disabled = false;
    showOut('#a-out', r, '');
    if (!r.ok) return;
    const c = r.body;
    if (!c.found) { $('a-form').innerHTML = ''; return; }
    $('a-form').innerHTML = `
      <section class="card"><h3>${L('מה נמצא', 'What was found')}</h3>
        <div class="kv">
          <div class="k">image</div><div class="ltr">${esc(c.image)}</div>
          <div class="k">${L('פרויקט', 'Project')}</div><div class="ltr">${esc(c.project || '—')}</div>
          <div class="k">${L('תיקייה', 'Folder')}</div><div class="ltr">${esc(c.working_dir || '—')}</div>
          <div class="k">${L('דומיינים בתוויות', 'Domains in the labels')}</div><div class="ltr">${esc((c.hosts || []).join(' · ') || '—')}</div>
          <div class="k">mounts</div><div class="ltr">${esc((c.mounts || []).map((m) => m.source + ' → ' + m.dest).join('\n'))}</div>
        </div>
        <div class="grid" style="margin-top:12px">
          <div><label>${L('מזהה האתר בלשכה', "The site's ID in the office")}</label><input id="a-id" class="ltr"></div>
          <div><label>${L('שם', 'Name')}</label><input id="a-label"></div>
        </div>
        <div class="actions-row" style="margin-top:12px">
          <button class="btn primary" id="a-create">${L('אמץ את האתר', 'Adopt the site')}</button>
        </div>
        <div id="a-2" class="out hidden"></div>
      </section>`;
    $('a-create').onclick = async (ev) => {
      const id = $('a-id').value.trim().toLowerCase();
      const body = {
        id, label: $('a-label').value.trim() || id,
        machine: $('a-machine').value, hosts: c.hosts || [], kind: 'static',
        source: 'adopted', monitor: true,
        legacy: { container: c.container, project: c.project, dir: c.working_dir,
                  compose: c.compose_files },
        root: c.working_dir || (`/opt/bina-sites/` + id), project: c.project || ('site-' + id),
        notes: L('נלקח כמו שהוא — הפריסה נשארת אצל מי שהקים אותה עד שמועבר לדפוס הקבוע',
          'Taken as is — the deployment stays with whoever set it up until it moves to the standard template'),
      };
      ev.target.disabled = true;
      const r2 = await api('api/sites', { method: 'POST', body: JSON.stringify(body) });
      ev.target.disabled = false;
      showOut('#a-2', r2, '');
      if (r2.ok) go('#/s/' + id);
    };
  };
}

boot();
