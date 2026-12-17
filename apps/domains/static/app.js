/* domains — חשבונות ← דומיינים ← הגדרות דומיין. Vanilla JS, כתובות יחסיות בלבד (הקונסול מגיש
 * את האפליקציה ב-/a/domains/ ומזריק <base href>).
 *
 * המסך בנוי סביב שני הניווטים שהאפליקציה באמת עושה:
 *   #/                                  → חשבונות, והדומיינים של החשבון הנבחר
 *   #/a/<account>                       → אותו מסך, עם חשבון מסוים נבחר
 *   #/a/<account>/d/<name>/<tab>        → סקירה · רשומות · תפוצה · פעולות · יומן
 *   #/a/<account>/d/<name>/records/<id> → מגירת עריכת רשומה (id או "new")
 *
 * שלוש החלטות עיצוב שהמסך הזה בנוי עליהן:
 *   1. **מגירה ולא מודאל** — עריכת רשומה היא משימה שמסתכלים בה גם על הרשימה שמאחוריה, ושמירה אחת
 *      בסוף. (הכשל הידוע בכלי DNS אחרים: מודאל שנשפך עם מחרוזת TXT ארוכה, וכפתור שמירה שדורש
 *      שמירה שנייה כדי שבאמת יישמר.)
 *   2. **diff לפני שמירה** — מה שהיה מול מה שיהיה, לפני שנוגעים במשהו.
 *   3. **תפוצה בסדר הנכון** — קודם מה שהאזור עצמו עונה, אחר כך המאחזרים, עם ה-TTL שנותר.
 */
'use strict';

const $ = (id) => document.getElementById(id);
const S = { accounts: [], active: null, domains: [], domain: null, providers: [], health: null,
            filter: '', typeFilter: '' };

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
// ONE IS SAID AS ONE (G86): a count of one is its own sentence — «1 דומיינים» is not Hebrew — and
// every other count is the number with the plural. The rule is written out in
// apps/mail/mailview/static/app.js.
// (every word below in the office's language: `L(he, en)`, the runtime inlined in index.html's head — DGO-3313)
const num = (n) => Number(n).toLocaleString(L('he-IL', 'en-US'));
const one = (n, single, many) => (Number(n) === 1 ? single : `${num(n)} ${many}`);

const esc = Store.esc;

const ACCESS = { browser: [L('מחובר בדפדפן', 'Connected in the browser'), 'warn'], api: [L('דרך API', 'Via API'), 'plain'],
                 registry: [L('רישום ציבורי', 'Public registry'), 'plain'] };
const accessChip = (a) => {
  const [txt, cls] = ACCESS[a] || [a || '—', 'plain'];
  return `<span class="chip ${cls}">${esc(txt)}</span>`;
};
function expiryCell(d) {
  const days = d.days_left;
  if (days == null) return '<span class="exp unknown">—</span>';
  const label = days < 0
    ? (-days === 1 ? L('פג לפני יום אחד', 'Expired a day ago') : L(`פג לפני ${-days} ימים`, `Expired ${-days} days ago`))
    : (days === 1 ? L('יום אחד', 'One day') : L(`${days} ימים`, `${days} days`));
  return `<span class="exp ${esc(d.expiry_state || 'unknown')}">${esc(label)}</span>
    <div class="note ltr">${esc(d.expiry_iso || '')}</div>`;
}
function out(el, text, kind) {
  if (!el) return;
  el.className = 'out ' + (kind || '');
  el.textContent = typeof text === 'string' ? text : JSON.stringify(text, null, 2);
  el.classList.remove('hidden');
}

/* ── errors: ONE renderer, ONE place, ONE vocabulary ────────────────────────────────────────────
 *
 * The same refusal used to appear in three different shapes — a browser alert() from a finished job,
 * a raw monospace box with `DomainError:` in front of it inside the drawer, and a plain string in the
 * tab — so the owner could not tell a defect from a policy, or one problem from three. Everything a
 * source refuses now goes through here: the title, what happened, why, and what to do about it,
 * including the door to do it by hand. The body comes from the server, which is the only place that
 * knows which of the three situations it is.
 */
function showError(el, body) {
  if (!el) return;
  const b = body || {};
  const message = b.error || b.message || L('הפעולה נכשלה', 'The action failed');
  const known = b.title || b.why || b.how;
  if (!known) {                                   // an unexpected failure: say so, in one line
    el.className = 'issue err';
    el.innerHTML = `<b>${esc(message)}</b>`;
    el.classList.remove('hidden');
    return;
  }
  el.className = 'issue err';
  el.innerHTML = `
    <b>${esc(b.title || message)}</b>
    ${b.title && message !== b.title ? `<div>${esc(message)}</div>` : ''}
    ${b.why ? `<div class="note">${esc(b.why)}</div>` : ''}
    ${b.how ? `<div class="note">${esc(b.how)}</div>` : ''}
    ${b.portal_url ? `<div style="margin-top:8px">
      <a class="btn" href="${esc(b.portal_url)}" target="_blank" rel="noopener">
        ${L('פתח את הפורטל ועשה זאת ידנית ↗', 'Open the portal and do it by hand ↗')}</a></div>` : ''}`;
  el.classList.remove('hidden');
}
/** The refusal a finished job carries, so a job failure reads exactly like a synchronous one. */
function refusalOf(job) {
  const body = ((job || {}).result || {}).error_body;
  return body && typeof body === 'object' ? body : null;
}
/** Where an error should be shown: the drawer when one is open, otherwise the tab's own box. */
function errorTarget() {
  return $('d-out') || $('op-out') || $('tab');
}
const go = (hash) => { location.hash = hash; };
window.addEventListener('hashchange', render);

/* ── the screen the shell hands over is a PATH, and this app's route is its hash ───────────────────
   The console's tail IS the app's own URL under its mount — `#/m/domains/a/1/d/x/records` arrives as
   `/a/domains/a/1/d/x/records` — while everything above routes on `location.hash`. So the arriving
   path is translated ONCE, on load, into the app's own grammar; from there nothing changes.
   Measured 2026-10-12: without this the deep link opened the app and IGNORED the screen it named
   (there was no reference to `location.pathname` in this file at all — gate G83 now asks for it). */
(function adoptPath() {
  try {
    const mount = new URL(document.baseURI).pathname.replace(/\/+$/, "");
    const p = location.pathname;
    const rest = mount && p.indexOf(mount) === 0 ? p.slice(mount.length) : p;
    if (rest && rest !== "/" && !location.hash) location.hash = rest;
  } catch (e) { /* no path to adopt: the app opens where it always did */ }
})();
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeDrawer(); });

// ── boot ─────────────────────────────────────────────────────────────────────────────────────────
async function boot() {
  $('btn-refresh').onclick = () => { Store.invalidate(''); render(); };
  $('btn-add').onclick = () => showAddAccount();
  Store.events((job) => renderJobs([job]));
  Store.onJob(() => renderJobs(Store.activeJobs()));
  // The provider catalogue is the SLOWEST read this app makes (measured on EXF's office: 19.7 s cold, 13.7 ms warm)
  // and the add-account screen is its ONLY consumer. Awaited here, it held the whole screen behind a bare «טוען…» for
  // 16–20 s on a first visit. So the screen paints first, and `showAddAccount` waits for the catalogue before it draws
  // (EXF's 1449704, brought home; DGO-1839).
  S.providersReady = api('providers')
    .then((p) => { if (p.ok) S.providers = p.body.providers || []; return S.providers; })
    .catch(() => S.providers);
  render();
}

/* עבודות פעילות: כל פעולה שלוקחת זמן מציגה את עצמה כאן, עם ההתקדמות — כדי שאף פעולה לא תיראה תקועה. */
function renderJobs(list) {
  const box = $('jobs');
  const active = (list && list.length ? list : Store.activeJobs()).filter(
    (j) => ['queued', 'running', 'error'].includes(j.state));
  if (!active.length) { box.classList.add('hidden'); box.innerHTML = ''; return; }
  box.classList.remove('hidden');
  box.innerHTML = active.slice(0, 3).map((j) => `
    <div class="job ${j.state === 'error' ? 'bad' : ''}" role="status">
      <div class="t"><span>${esc(j.title || j.name || L('פעולה', 'Action'))}</span>
        ${j.state === 'running' ? `<span class="note">${Math.round(j.progress || 0)}%</span>` : ''}</div>
      <div class="m">${esc(j.message || (j.state === 'queued' ? L('בתור', 'Queued') : ''))}</div>
      <div class="bar"><i style="width:${Math.round(j.progress || 0)}%"></i></div>
    </div>`).join('');
}

// ── the side menu ────────────────────────────────────────────────────────────────────────────────
// One place that knows what this app's menu contains, called by every route: the address (all the
// accounts) and, once a domain is open, that domain's sections — the pill row this replaced. The
// rows are the shared component's (.bnv-item / .bnv-ic / .bnv-label), so this app contributes ids
// and labels and nothing about size, colour or hover.
// (the table stays literal — the UI map reads it, scripts/ui-coverage/inventory.py — and its English twin is
// beside it; the label is chosen where it is shown, DGO-3313)
const DOMAIN_TABS = [['overview', 'סקירה'], ['records', 'רשומות'],
                     ['health', 'תפוצה ובריאות'], ['ops', 'פעולות'], ['activity', 'יומן']];
const DOMAIN_TABS_EN = { overview: 'Overview', records: 'Records', health: 'Propagation and health', ops: 'Actions', activity: 'Log' };
const MENU_ICONS = {
  home: 'M3 10.5 12 3l9 7.5V21a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z',
  overview: 'M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z',
  records: 'M4 4h16v16H4zM8 9h8M8 13h8M8 17h5',
  health: 'M3 12h4l2-5 4 10 2-5h6',
  ops: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8a2 2 0 1 1-2.8 2.8A1.7 1.7 0 0 0 14 21a2 2 0 1 1-4 0 1.7 1.7 0 0 0-2.9-1.2a2 2 0 1 1-2.8-2.8A1.7 1.7 0 0 0 3 14a2 2 0 1 1 0-4 1.7 1.7 0 0 0 1.2-2.9a2 2 0 1 1 2.8-2.8A1.7 1.7 0 0 0 10 3a2 2 0 1 1 4 0 1.7 1.7 0 0 0 2.9 1.2a2 2 0 1 1 2.8 2.8A1.7 1.7 0 0 0 21 10a2 2 0 1 1 0 4',
  activity: 'M3 3v18h18M7 14l3-4 3 3 5-7',
  x: 'M18 6 6 18M6 6l12 12',
};
const menuIcon = (n) =>
  `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${MENU_ICONS[n] || MENU_ICONS.home}"/></svg>`;
function menuRow(label, icon, active, onclick, tail) {
  const a = document.createElement('button');
  a.type = 'button';
  a.className = 'bnv-item' + (active ? ' is-active' : '');
  a.title = label;
  // The count rides in the TRAILING slot — the same place app-management puts its own. Inside the
  // label it would push a long label out of the row; two apps counting in two different places is
  // the inconsistency this whole pass exists to remove.
  a.innerHTML = `<span class="bnv-ic">${menuIcon(icon)}</span><span class="bnv-label">${esc(label)}</span>`
              + (tail == null ? '' : `<span class="bnv-tail"><span class="n">${esc(String(tail))}</span></span>`);
  a.onclick = onclick;
  return a;
}
function renderMenu(aid, name, tab) {
  const box = $('menu'); if (!box) return;
  box.innerHTML = '';
  const home = document.createElement('div'); home.className = 'bnv-list';
  home.appendChild(menuRow(L('כל החשבונות', 'All accounts'), 'home', !name, () => go('#/')));
  box.appendChild(home);
  if (!name) return;
  const g = document.createElement('div'); g.className = 'bnv-group'; g.textContent = name;
  box.appendChild(g);
  const list = document.createElement('div'); list.className = 'bnv-list';
  for (const [k, t] of DOMAIN_TABS) {
    list.appendChild(menuRow(
      L(t, DOMAIN_TABS_EN[k]), k, k === tab, () => go(`#/a/${aid}/d/${encodeURIComponent(name)}/${k}`),
      k === 'records' ? ((S.domain && S.domain.records) || []).length : null));
  }
  box.appendChild(list);
}

async function render() {
  const parts = (location.hash || '#/').replace(/^#/, '').split('/').filter(Boolean);
  if (parts[0] === 'a' && parts[1] && parts[2] === 'd' && parts[3]) {
    const name = decodeURIComponent(parts[3]);
    const tab = parts[4] || 'overview';
    renderMenu(parts[1], name, tab);
    const rid = parts[5] ? decodeURIComponent(parts[5]) : null;
    await domainView(parts[1], name, tab);
    if (rid) openDrawer(parts[1], name, rid);
    else closeDrawer();
    return;
  }
  closeDrawer();
  renderMenu(null, null, null);
  return homeView(parts[1] || null);
}

// ── home: accounts on the side, that account's domains in the middle ─────────────────────────────
async function homeView(accountId) {
  $('view').innerHTML = `<div class="layout"><div><section class="card"><h3>${L('חשבונות', 'Accounts')}</h3>
    ${Store.skeleton(3)}</section></div><div><section class="card"><h3>${L('הדומיינים של החשבון', "The account's domains")}</h3>
    ${Store.skeleton(4)}</section></div></div>`;
  const a = await Store.res('accounts', 'api/accounts', { ttl: 30 });
  if (!a.ok) {
    const raw = await api('api/accounts');
    if (!raw.ok) return fail(raw);
  }
  S.accounts = (a.value || {}).connections || [];
  S.active = (a.value || {}).active;
  const chosen = accountId || S.active || (S.accounts[0] || {}).id || null;
  const chosenLabel = (S.accounts.find((x) => x.id === chosen) || {}).label || '';
  $('title').textContent = L('דומיינים', 'Domains');
  $('sub').textContent = L('חשבונות של ספקי דומיינים, והדומיינים שבתוכם — עם כל מה שאפשר לעשות בכל אחד.', 'Domain registrar accounts, and the domains in them — with everything that can be done with each.');
  $('state').className = 'live';
  $('state').innerHTML = Store.fresh(a) + ' ';
  $('state').textContent = S.accounts.length
    ? `${one(S.accounts.length, L('חשבון אחד', 'One account'), L('חשבונות', 'accounts'))} · ${chosenLabel}` : L('אין חשבונות', 'No accounts');

  const cards = S.accounts.map((x) => `
    <div class="acct ${x.id === chosen ? 'active' : ''}" data-aid="${esc(x.id)}">
      <div class="top">
        <div><div class="name">${esc(x.label || x.provider)}</div>
          <div class="meta">${esc(x.login || x.account_hint || '')}</div></div>
        <span class="chip ${x.ok ? 'ok' : x.state === 'needs_action' ? 'warn' : 'bad'}">
          ${x.ok ? L('מחובר', 'Connected') : esc(x.state === 'needs_action' ? L('דורש טיפול', 'Needs attention') : (x.state || L('לא נבדק', 'Not checked')))}</span>
      </div>
      <div class="meta" style="margin-top:6px">${accessChip(x.access)}
        <span class="chip plain">${L(`${x.domains_watched || 0} דומיינים במעקב`, (x.domains_watched || 0) === 1 ? '1 domain tracked' : `${x.domains_watched || 0} domains tracked`)}</span>
        ${x.id === S.active ? `<span class="chip ok">${L('פעיל', 'Active')}</span>` : ''}</div>
      ${x.reason ? `<div class="meta" style="color:var(--red)">${esc(x.reason)}</div>` : ''}
      <div class="actions-row" style="margin-top:8px">
        ${x.id === S.active ? '' : `<span class="link" data-act="use">${L('הפעל', 'Make active')}</span>`}
        <span class="link" data-act="probe">${L('בדיקה', 'Check')}</span>
        <span class="link" data-act="drop" style="color:var(--red)">${L('נתק', 'Disconnect')}</span>
      </div>
    </div>`).join('');

  $('view').innerHTML = `
    <div class="layout">
      <div><section class="card"><h3>${L('חשבונות', 'Accounts')} <span class="hint">${L('ספקי דומיינים', 'Domain registrars')}</span></h3>
        ${cards || `<div class="note">${L('עוד אין חשבונות. „הוספת חשבון” בוחר ספק — דרך API או דרך התחברות בדפדפן.', 'No accounts yet. “Add an account” picks a provider — via API or by signing in through the browser.')}</div>`}
      </section></div>
      <div><section class="card" id="domains-card"></section></div>
    </div>`;

  document.querySelectorAll('[data-aid]').forEach((el) => {
    el.onclick = async (ev) => {
      const act = ev.target.dataset ? ev.target.dataset.act : null;
      const aid = el.dataset.aid;
      if (act === 'use') {
        await api(`api/accounts/${encodeURIComponent(aid)}/activate`, { method: 'POST' });
        return go('#/a/' + aid);
      }
      if (act === 'probe') { await api(`api/accounts/${encodeURIComponent(aid)}/probe`); return render(); }
      if (act === 'drop') {
        if (!await binaAsk({ title: L('לנתק את החשבון?', 'Disconnect the account?'), ok: L('ניתוק', 'Disconnect'), danger: true,
                             body: L('הסוד נמחק מהכספת; הדומיינים ימשיכו להיות במעקב.', 'The secret is deleted from the vault; the domains stay tracked.') })) return;
        await api(`api/accounts/${encodeURIComponent(aid)}`, { method: 'DELETE' });
        return homeView(null);
      }
      go('#/a/' + aid);
    };
  });
  if (chosen) loadAccountDomains(chosen);
  else $('domains-card').innerHTML = `<h3>${L('הדומיינים', 'The domains')}</h3><div class="note">${L('בחר חשבון.', 'Choose an account.')}</div>`;
}

async function loadAccountDomains(aid, sync) {
  const box = $('domains-card');
  if (!box) return;
  box.innerHTML = `<h3>${L('הדומיינים של החשבון', "The account's domains")} <span class="hint">${L('נקרא מהספק — עשוי לקחת רגעים', 'Read from the provider — it may take a moment')}</span></h3>
    ${Store.skeleton(4)}`;
  let r;
  if (sync) {
    const a = await api(`api/accounts/${encodeURIComponent(aid)}/domains?sync=1`);
    r = { ok: a.ok, body: a.body };
    Store.invalidate(`domains:${aid}`);
  } else {
    const cached = await Store.res(`domains:${aid}`, `api/accounts/${encodeURIComponent(aid)}/domains`,
                                   { ttl: 180 });
    r = { ok: cached.ok, body: cached.value || {} };
    if (cached.ok) r.body._fresh = Store.fresh(cached);
  }
  if (!r.ok || r.body.error) {
    box.innerHTML = `<h3>${L('הדומיינים של החשבון', "The account's domains")}</h3>
      <div class="out err">${esc(r.body.error || binaSaid(r.status))}</div>
      ${r.body.how ? `<div class="note" style="margin-top:8px">${esc(r.body.how)}</div>` : ''}`;
    return;
  }
  S.domains = r.body.domains || [];
  const src = { browser: L('נקרא מהפורטל בדפדפן של הלשכה', "Read from the portal in the office's browser"), api: L('נקרא מה-API של הספק', "Read from the provider's API"),
                registry: L('נקרא מהרישום הציבורי', 'Read from the public registry') }[r.body.source] || r.body.source;
  box.innerHTML = `
    <h3>${L('הדומיינים של החשבון', "The account's domains")} ${r.body._fresh || ''}
      <span class="hint">${esc(src)} · ${one(S.domains.length, L('דומיין אחד', 'one domain'), L('דומיינים', 'domains'))}</span>
      <button class="btn" id="do-sync">${L('סנכרן למעקב', 'Sync to tracking')}</button></h3>
    ${sync && r.body.synced ? `<div class="out ok">${L('נוספו:', 'Added:')} ${esc((r.body.synced.added || []).join(', ') || '—')} · ${L('עודכנו:', 'Updated:')} ${esc((r.body.synced.updated || []).join(', ') || '—')}</div>` : ''}
    <table class="grid-t"><thead><tr><th>${L('דומיין', 'Domain')}</th><th>${L('תוקף', 'Expiry')}</th><th>${L('שרתי שמות', 'Name servers')}</th>
      <th>${L('במעקב', 'Tracked')}</th><th></th></tr></thead><tbody>
      ${S.domains.map((d) => `<tr class="click" data-d="${esc(d.name)}">
        <td><span class="dname">${esc(d.name)}</span>
          ${d.contact || d.status ? `<div class="note">${esc(d.contact || d.status)}</div>` : ''}</td>
        <td>${expiryCell({ days_left: d.days_left, expiry_state: d.expiry_state,
                           expiry_iso: d.expiry_iso })}</td>
        <td class="ltr note">${esc((d.nameservers || []).slice(0, 2).join(', ') || '—')}</td>
        <td>${d.watched ? `<span class="chip ok">${L('כן', 'Yes')}</span>` : `<span class="chip plain">${L('לא', 'No')}</span>`}</td>
        <td class="note">${L('הגדרות ←', 'Settings →')}</td></tr>`).join('')
        || `<tr><td colspan="5" class="note">${L('לא נמצאו דומיינים בחשבון הזה.', 'No domains were found in this account.')}</td></tr>`}
    </tbody></table>`;
  if ($('do-sync')) $('do-sync').onclick = () => loadAccountDomains(aid, true);
  document.querySelectorAll('[data-d]').forEach((tr) => {
    tr.onclick = () => go(`#/a/${aid}/d/${encodeURIComponent(tr.dataset.d)}`);
  });
}

// ── one domain ──────────────────────────────────────────────────────────────────────────────────
async function domainView(aid, name, tab) {
  const url = `api/accounts/${encodeURIComponent(aid)}/domains/${encodeURIComponent(name)}`;
  if (!Store.peek('domain:' + aid + ':' + name)) {
    $('view').innerHTML = `<section class="card"><h3>${esc(name)}</h3>${Store.skeleton(5)}</section>`;
  }
  const res = await Store.res('domain:' + aid + ':' + name, url, { ttl: 180 });
  const d = res.value || {};
  if (!res.ok && !d.domain) {
    const raw = await api(url);
    if (!raw.ok) return fail(raw);
    return domainView(aid, name, tab);
  }
  d._fresh = Store.fresh(res);
  S.domain = d;
  $('title').textContent = name;
  $('sub').textContent = `${(d.account || {}).label || aid} · ${(d.account || {}).provider || ''}`;
  const errors = (d.conflicts || []).filter((c) => c.severity === 'error');
  // the chip says this view's own fact: opened by its address it went on saying «טוען…» over a loaded domain
  $('state').className = 'live' + (errors.length ? ' bad' : '');
  const many = (n, one, more) => (n === 1 ? one : `${n} ${more}`);
  $('state').textContent = errors.length ? many(errors.length, L('בעיה אחת', 'One problem'), L('בעיות', 'problems'))
    : many((d.records || []).length, L('רשומה אחת', 'One record'), L('רשומות', 'records'));
  $('view').innerHTML = `
    <section class="card">
      <h3><span class="link" id="back">${L('← חזרה לדומיינים', '← Back to the domains')}</span>
        <span class="hint">${d._fresh || ''} ${esc((d.registry || {}).registrar || '')}</span></h3>
      <div class="grid2">
        <div><div class="note">${L('תוקף', 'Expiry')}</div><div>${expiryCell({ days_left: (d.registry || {}).days_left,
          expiry_state: (d.registry || {}).expiry_state,
          expiry_iso: (d.registry || {}).expiry_date })}</div></div>
        <div><div class="note">${L('סטטוס ברישום', 'Registry status')}</div><div>${esc((d.registry || {}).status || '—')}</div></div>
        <div><div class="note">${L('מי מחזיק ב-Zone', 'Who holds the zone')}</div><div>${esc((d.zone_holder || {}).zone_holder || '—')}</div></div>
        <div><div class="note">${L('רשומות', 'Records')}</div><div>${(d.records || []).length} (${esc(d.records_source || '—')})</div></div>
      </div>
      ${errors.length ? `<div class="issues" style="margin-top:10px">${errors.map((c) => `
        <div class="issue err"><b>${esc(c.title)}</b><div class="note">${esc(c.why || '')}</div>
          <div class="note">${esc(c.fix || '')}</div></div>`).join('')}</div>` : ''}
      <div id="tab"></div>
    </section>`;
  $('back').onclick = () => go('#/a/' + aid);
  renderMenu(aid, name, tab);
  ({ overview: tabOverview, records: tabRecords, health: tabHealth, ops: tabOps,
     activity: tabActivity }[tab] || tabOverview)(d);
}

function tabOverview(d) {
  const z = d.zone_holder || {}, w = d.world_dns || {}, reg = d.registry || {};
  const zoneRows = Object.entries(z).map(([k, v]) => `<tr><td class="note">${esc(k)}</td>
     <td class="ltr">${esc(Array.isArray(v) ? v.join(', ') : (v || '—'))}</td></tr>`).join('');
  const dnsRows = Object.entries(w.records || {}).map(([t, vals]) =>
    `<tr><td>${esc(t)}</td><td class="ltr">${esc((vals || []).join(', ') || '—')}</td></tr>`).join('');
  $('tab').innerHTML = `
    <div class="grid2">
      <div><h3 style="font-size:14px">${L('הרישום (WHOIS)', 'The registration (WHOIS)')}</h3>
        <div class="kv">
          <div class="k">${L('רשם', 'Registrar')}</div><div>${esc(reg.registrar || '—')}</div>
          <div class="k">${L('תוקף', 'Expiry')}</div><div class="ltr">${esc(reg.expiry_date || '—')}</div>
          <div class="k">${L('שרתי שמות', 'Name servers')}</div><div class="ltr">${esc((reg.nameservers || []).join(', ') || '—')}</div>
          <div class="k">${L('נבדק', 'Checked')}</div><div>${esc(reg.last_whois ? new Date(reg.last_whois * 1000).toLocaleString(L('he-IL', 'en-US')) : '—')}</div>
        </div></div>
      <div><h3 style="font-size:14px">${L('ה-Zone ומי שמחזיק בו', 'The zone and who holds it')}</h3>
        <table class="grid-t"><tbody>${zoneRows || '<tr><td class="note">—</td></tr>'}</tbody></table>
        ${z.action ? `<div class="note" style="margin-top:8px">${esc(z.action)}</div>` : ''}</div>
    </div>
    <h3 style="font-size:14px;margin-top:14px">${L('מה שהעולם מקבל (1.1.1.1 — לא הספק)', 'What the world gets (1.1.1.1 — not the provider)')}</h3>
    <table class="grid-t"><tbody>${dnsRows || `<tr><td class="note">${L('אין תשובה', 'No answer')}</td></tr>`}</tbody></table>`;
}

// ── records: a table you scan, a drawer you edit in ─────────────────────────────────────────────
const TTL_PRESETS = ['300', '3600', '86400'];

/** A record's identity in the URL: its provider id when it has one, else name+type. */
function recordKey(r) {
  return r.id ? `id:${r.id}` : `nt:${r.type}:${r.name}`;
}
function findRecord(d, key) {
  if (key === 'new') return { type: 'A', name: '@', content: '', ttl: '3600', _new: true };
  const recs = d.records || [];
  if (key.startsWith('id:')) return recs.find((r) => String(r.id) === key.slice(3)) || null;
  const parts = key.split(':');
  return recs.find((r) => r.type === parts[1] && r.name === parts[2]) || null;
}
function shortName(name, domain) {
  if (!name) return '@';
  let n = String(name).replace(/\.$/, '');
  if (domain && n === domain) return '@';
  if (domain && n.endsWith('.' + domain)) n = n.slice(0, -(domain.length + 1));
  return n || '@';
}

function tabRecords(d) {
  const recs = d.records || [];
  const editable = !d.records_read_only;
  $('tab').innerHTML = `
    <div class="bar-row">
      <h3 style="font-size:14px;margin:0">${L('רשומות ה-DNS', 'The DNS records')}
        <span class="hint">${esc(d.records_source || '')}${d.records_read_only ? L(' · לקריאה בלבד', ' · read-only') : ''}</span>
      </h3>
      ${editable ? `<button class="btn primary" id="rec-new">${L('הוספת רשומה', 'Add a record')}</button>` : ''}
    </div>
    ${d.records_stale ? `<div class="issue warn"><b>${L('הקריאה האחרונה מהפאנל נכשלה — זו הרשימה שנקראה לאחרונה', 'The last read from the panel failed — this is the list read last')}</b>
      <div class="note">${esc(d.records_error || '')}</div></div>` : ''}
    ${d.records_error && !d.records_stale ? `<div class="out err">${esc(d.records_error)}</div>` : ''}
    ${writeNotice(d)}
    ${(d.conflicts || []).length ? `<div class="issues">${d.conflicts.map((c) => `
      <div class="issue ${c.severity === 'error' ? 'err' : 'warn'}"><b>${esc(c.title)}</b>
        <div class="note">${esc(c.why || '')} ${esc(c.fix || '')}</div></div>`).join('')}</div>` : ''}
    <div class="filters">
      <input id="f-text" placeholder="${L('סינון לפי שם או ערך…', 'Filter by name or value…')}" value="${esc(S.filter)}">
      <select id="f-type"><option value="">${L('כל הסוגים', 'All types')}</option>
        ${[...new Set(recs.map((r) => r.type))].sort().map((t) =>
          `<option ${S.typeFilter === t ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>
      <span class="note" id="f-count"></span>
    </div>
    <div class="scroll-x"><table class="grid-t recs"><thead><tr>
      <th>${L('סוג', 'Type')}</th><th>${L('שם', 'Name')}</th><th>${L('ערך', 'Value')}</th><th>TTL</th><th></th></tr></thead>
      <tbody id="rec-body"></tbody></table></div>`;
  const paint = () => {
    const q = S.filter.trim().toLowerCase();
    const rows = recs.filter((r) => (!S.typeFilter || r.type === S.typeFilter)
      && (!q || `${r.name} ${r.content}`.toLowerCase().includes(q)));
    $('f-count').textContent = L(`${rows.length} מתוך ${recs.length}`, `${rows.length} of ${recs.length}`);
    const body = $('rec-body');
    if (!body) return;
    body.innerHTML = rows.map((r) => `
      <tr class="click" data-key="${esc(recordKey(r))}" tabindex="0">
        <td><span class="rtype">${esc(r.type || '')}</span></td>
        <td class="ltr">${esc(shortName(r.name, d.domain))}</td>
        <td class="ltr val">${esc(r.content || '')}
          ${r.priority ? `<span class="note"> · ${L('עדיפות', 'priority')} ${esc(r.priority)}</span>` : ''}</td>
        <td class="ltr note">${esc(r.ttl || '—')}</td>
        <td class="row-actions">${editable ? `<span class="link">${L('עריכה', 'Edit')}</span>` : ''}
          <button class="copy" title="${L('העתקת הערך', 'Copy the value')}" aria-label="${L('העתקת הערך', 'Copy the value')}"
            data-copy="${esc(r.content || '')}">⧉</button></td>
      </tr>`).join('') || `<tr><td colspan="5" class="note">${L('אין רשומות שמתאימות לסינון.', 'No records match the filter.')}</td></tr>`;
    body.querySelectorAll('[data-key]').forEach((tr) => {
      const open = () => go(`#/a/${d.account.id}/d/${encodeURIComponent(d.domain)}/records/`
                            + encodeURIComponent(tr.dataset.key));
      tr.onclick = (ev) => { if (!ev.target.dataset.copy) open(); };
      tr.onkeydown = (ev) => { if (ev.key === 'Enter') open(); };
    });
    body.querySelectorAll('[data-copy]').forEach((b) => {
      b.onclick = (ev) => { ev.stopPropagation(); Store.copy(b.dataset.copy, b); };
    });
  };
  $('f-text').oninput = (e) => { S.filter = e.target.value; paint(); };
  $('f-type').onchange = (e) => { S.typeFilter = e.target.value; paint(); };
  if ($('rec-new')) $('rec-new').onclick = () =>
    go(`#/a/${d.account.id}/d/${encodeURIComponent(d.domain)}/records/new`);
  paint();
}


/** Can the office write here at all? Asked BEFORE a click, because a refusal after one reads as a bug.
 *
 * Deliberately an informational box and not an error: nothing has gone wrong, and the sentence says
 * what WOULD unlock it. It is the same three lines the server returns on a refusal, from the same
 * payload field — one situation, one wording, wherever it is met.
 */
function writeNotice(d) {
  const w = d.write || {};
  if (!w.enabled) {
    return `<div class="issue warn" id="write-notice">
      <b>${esc(w.title || L('הלשכה עוד לא כותבת במקור הזה', 'The office does not write to this source yet'))}</b>
      ${w.why ? `<div class="note">${esc(w.why)}</div>` : ''}
      ${w.how ? `<div class="note">${esc(w.how)}</div>` : ''}
      ${(w.missing || []).length ? `<div class="note">${L('עוד לא ממופה כאן:', 'Not mapped here yet:')} ${esc(w.missing.join(', '))}</div>` : ''}
      ${w.portal_url ? `<div style="margin-top:8px">
        <a class="btn" href="${esc(w.portal_url)}" target="_blank" rel="noopener">
          ${L('פתח את הפורטל ועשה זאת ידנית ↗', 'Open the portal and do it by hand ↗')}</a></div>` : ''}
    </div>`;
  }
  if ((w.missing || []).length) {
    return `<div class="issue warn" id="write-notice">
      <b>${esc(w.title)}</b>
      <div class="note">${esc(w.why)}</div>
      <div class="note">${esc(w.how)}</div></div>`;
  }
  return '';
}
/** One action's availability, so the button says it before it is pressed. */
function actionAllowed(d, action) {
  const w = d.write || {};
  if (w.enabled === undefined) return true;
  if (w.actions && w.actions[action] === false) return false;
  return !!w.enabled || (w.actions || {})[action] === true;
}
/** A write the source CAN do but whose script no person has yet watched succeed (DGO-1032). The
 * server refuses it without `allow_draft_write`; the drawer asks for that consent BEFORE the save,
 * because a refusal after the click reads as a bug. */
function needsWatch(d, action) {
  const w = d.write || {};
  return w.enabled === false && ['draft', 'observed'].includes(w.state) &&
    (w.actions || {})[action] === true && !(w.watched || {})[action];
}
/** The record types the source's writer fills whole (`write.types`); any type, when it does not say. */
function typeWritable(d, type) {
  const types = (d.write || {}).types;
  return !Array.isArray(types) || types.includes(type);
}
function watchBox() {
  return `<div class="issue warn" id="d-watch-box">
      <label style="display:flex;gap:8px;align-items:center;margin:0 0 6px">
        <input type="checkbox" id="d-watch" style="width:auto;flex:none;padding:0;margin:0">
        <span>${L('אני צופה בדפדפן של הלשכה — הרץ את השינוי הזה פעם אחת', "I am watching the office's browser — run this change once")}</span></label>
      <div class="note">${L('הפורטל נפתח בדפדפן של הלשכה והשינוי נעשה שם מול עיניך. בסוף הרשומות נקראות חזרה מהפורטל, וכך רואים אם השינוי נשמר. אחרי הצלחה אחת, הלשכה תוסיף רשומות בפורטל הזה בלי לשאול.',
        "The portal opens in the office's browser and the change is made there before your eyes. At the end the records are read back from the portal, which shows whether the change was saved. After one success, the office adds records in this portal without asking.")}</div>
      <div style="margin-top:8px"><a class="btn" href="/a/browser42/" target="_blank" rel="noopener">
        ${L('פתח את הדפדפן של הלשכה ↗', "Open the office's browser ↗")}</a></div></div>`;
}

// ── the drawer: ONE record, edited in place, saved once ─────────────────────────────────────────
function drawerEl() {
  let el = $('drawer');
  if (!el) {
    el = document.createElement('div');
    el.id = 'drawer';
    el.className = 'drawer hidden';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    document.body.appendChild(el);
  }
  return el;
}
function closeDrawer() {
  const el = $('drawer');
  if (el) { el.classList.add('hidden'); el.innerHTML = ''; }
  document.body.classList.remove('drawer-open');
}
function openDrawer(aid, domain, key) {
  const d = S.domain || {};
  if (!d.domain || d.domain !== domain) return;
  const rec = findRecord(d, key);
  if (!rec) { closeDrawer(); return; }
  const isNew = !!rec._new;
  const el = drawerEl();
  document.body.classList.add('drawer-open');
  el.className = 'drawer';
  el.innerHTML = `
    <div class="drawer-head">
      <div><div class="dtitle">${isNew ? L('רשומה חדשה', 'New record') : esc(rec.type) + ' · ' + esc(shortName(rec.name, domain))}</div>
        <div class="note">${esc(domain)} · ${esc(d.records_source || '')}</div></div>
      <button class="btn ghost" id="d-close" aria-label="${L('סגירה', 'Close')}" title="${L('סגירה (Esc)', 'Close (Esc)')}">${menuIcon('x')}</button>
    </div>
    <div class="drawer-body" id="drawer-body">
      ${writeNotice(d)}
      <label for="d-type">${L('סוג', 'Type')}</label>
      <select id="d-type" ${isNew ? '' : 'disabled'}>
        ${['A', 'AAAA', 'CNAME', 'MX', 'TXT', 'NS', 'SRV', 'CAA'].map((t) =>
          `<option ${t === rec.type ? 'selected' : ''}>${t}</option>`).join('')}</select>
      <label for="d-name">${L('שם', 'Name')} <span class="note">${L('@ = הדומיין עצמו', '@ = the domain itself')}</span></label>
      <input id="d-name" class="ltr" value="${esc(rec.name == null ? '@' : rec.name)}">
      <label for="d-content">${L('ערך', 'Value')}</label>
      <input id="d-content" class="ltr" value="${esc(rec.content || '')}">
      <div id="d-extra"></div>
      <label for="d-ttl">TTL</label>
      <input id="d-ttl" class="ltr" list="ttl-presets" value="${esc(rec.ttl || '')}">
      <datalist id="ttl-presets">${TTL_PRESETS.map((v) => `<option value="${v}">`).join('')}</datalist>
      <div class="note" id="d-ttl-why"></div>
      <div id="d-warn"></div>
      <div id="d-diff"></div>
      ${needsWatch(d, isNew ? 'create' : 'update') ? watchBox() : ''}
      <div id="d-out" class="out hidden"></div>
    </div>
    <div class="drawer-foot">
      ${isNew ? '' : `<button class="btn danger" id="d-del" ${actionAllowed(d, 'delete') ? '' : 'disabled'}
        title="${actionAllowed(d, 'delete') ? '' : L('עוד לא ממופה בפורטל הזה — ראו ההסבר למעלה', 'Not mapped in this portal yet — see the explanation above')}">${L('מחיקה…', 'Delete…')}</button>`}
      <span style="flex:1"></span>
      <button class="btn" id="d-cancel">${L('ביטול', 'Cancel')}</button>
      <button class="btn primary" id="d-save" ${actionAllowed(d, isNew ? 'create' : 'update') ? '' : 'disabled'}>${L('שמירה', 'Save')}</button>
    </div>`;
  $('d-close').onclick = closeDrawer;
  $('d-cancel').onclick = closeDrawer;
  const read = () => ({ type: $('d-type').value, name: $('d-name').value.trim() || '@',
                        content: $('d-content').value.trim(), ttl: $('d-ttl').value.trim(),
                        priority: ($('d-prio') || {}).value });
  const refresh = () => {
    const v = read();
    paintTtlWhy(v);
    paintExtra(v, d, rec, isNew, refresh);
    paintWarnings(d, rec, v, isNew);
    paintDiff(rec, v, isNew);
  };
  ['d-type', 'd-name', 'd-content', 'd-ttl'].forEach((id) => {
    $(id).oninput = refresh;
    $(id).onchange = refresh;
  });
  if ($('d-watch')) $('d-watch').onchange = refresh;
  $('d-save').onclick = async () => {
    const v = read();
    const btn = $('d-save');
    btn.disabled = true;
    const body = { action: isNew ? 'create' : 'update', type: v.type, name: v.name,
                   content: v.content, ttl: v.ttl ? Number(v.ttl) : null, id: rec.id,
                   before: isNew ? null : { id: rec.id, type: rec.type, name: rec.name,
                                            content: rec.content, ttl: rec.ttl } };
    if (v.priority) body.priority = Number(v.priority);
    if ($('d-watch') && $('d-watch').checked) body.allow_draft_write = true;
    const res = await Store.run(
      `api/accounts/${encodeURIComponent(aid)}/domains/${encodeURIComponent(domain)}/records`,
      body, { title: `${isNew ? L('הוספת רשומה', 'Adding a record') : L('עדכון רשומה', 'Updating a record')} · ${domain}` });
    if (res.queued) {
      out($('d-out'), L('הפעולה רצה כעבודה — ההתקדמות מוצגת בפינת המסך.', "The action runs as a job — its progress shows in the screen's corner."), '');
      Store.invalidate('');
      renderJobs();
      waitForJob(res.id, () => {
        Store.invalidate('');
        go(`#/a/${aid}/d/${encodeURIComponent(domain)}/records`);
      }, () => {                // a failed job says "try again": Save comes back by the rules (the reader) —
        if ($('d-save') === btn) refresh();   // in THIS drawer only: another one opened since has its own
      });
      return;
    }
    refresh();                  // every rule again — `disabled = false` ignored the watch box (the reader)
    if (res.ok && res.body.ok !== false) {
      out($('d-out'), L('נשמר — והרשומות נקראו חזרה מהספק.', 'Saved — and the records were read back from the provider.'), 'ok');
      Store.invalidate('');
      setTimeout(() => go(`#/a/${aid}/d/${encodeURIComponent(domain)}/records`), 700);
    } else {
      showError($('d-out'), res.body);
    }
  };
  if ($('d-del')) $('d-del').onclick = () => typedDelete(rec, async (why) => {
    const res = await Store.run(
      `api/accounts/${encodeURIComponent(aid)}/domains/${encodeURIComponent(domain)}/records`,
      { action: 'delete', type: rec.type, name: rec.name, content: rec.content, id: rec.id,
        before: { id: rec.id, type: rec.type, name: rec.name, content: rec.content, ttl: rec.ttl },
        reason: why },
      { title: `${L('מחיקת רשומה', 'Deleting a record')} · ${domain}` });
    if (res.queued) {
      renderJobs();
      waitForJob(res.id, () => {
        Store.invalidate('');
        go(`#/a/${aid}/d/${encodeURIComponent(domain)}/records`);
      });
      return;
    }
    if (res.ok && res.body.ok !== false) {
      Store.invalidate('');
      go(`#/a/${aid}/d/${encodeURIComponent(domain)}/records`);
    } else showError($('d-out'), res.body);
  });
  refresh();
  $('d-content').focus();
}

function paintTtlWhy(v) {
  const box = $('d-ttl-why');
  if (!box) return;
  const n = Number(v.ttl || 0);
  box.textContent = !v.ttl ? L('בלי TTL — הספק יחליט (לרוב 3600).', 'No TTL — the provider decides (usually 3600).')
    : n <= 300 ? L(`שינוי ייראה תוך עד ${Store.seconds(n)} — ובתמורה יותר שאילתות.`, `A change shows within ${Store.seconds(n)} — at the cost of more queries.`)
    : n >= 86400 ? L(`שינוי ייקח עד ${Store.seconds(n)} להתפשט לכל העולם.`, `A change takes up to ${Store.seconds(n)} to spread worldwide.`)
    : L(`שינוי ייקח עד ${Store.seconds(n)} להתפשט.`, `A change takes up to ${Store.seconds(n)} to spread.`);
}
function paintExtra(v, d, rec, isNew, refresh) {
  const box = $('d-extra');
  if (!box) return;
  const needsPrio = ['MX', 'SRV'].includes(v.type);
  if (needsPrio && !$('d-prio')) {
    box.innerHTML = `<label for="d-prio">${L('עדיפות', 'Priority')}</label>
      <input id="d-prio" class="ltr" value="${esc(v.priority || '10')}">`;
    $('d-prio').oninput = refresh;
  } else if (!needsPrio && $('d-prio')) {
    box.innerHTML = '';
  }
}
/** The same rules the server enforces (`_record_conflicts`), said BEFORE the save rather than after. */
function paintWarnings(d, rec, v, isNew) {
  const box = $('d-warn');
  if (!box) return;
  const recs = (d.records || []).filter((r) => !(!isNew && r.id != null && r.id === rec.id));
  const sameName = shortName(v.name, d.domain);
  const others = recs.filter((r) => shortName(r.name, d.domain) === sameName);
  const warn = [];
  if (v.type === 'CNAME' && others.length) {
    warn.push(['err', L(`ל-${sameName} כבר יש רשומות אחרות (${[...new Set(others.map((o) => o.type))].join(', ')}) — אסור CNAME לצדן.`,
      `${sameName} already has other records (${[...new Set(others.map((o) => o.type))].join(', ')}) — a CNAME is not allowed beside them.`)]);
  }
  if (v.type !== 'CNAME' && others.some((o) => o.type === 'CNAME')) {
    warn.push(['err', L(`ל-${sameName} יש CNAME — אי אפשר להוסיף רשומה נוספת באותו שם.`, `${sameName} has a CNAME — no other record can be added under the same name.`)]);
  }
  if (v.content && others.some((o) => o.type === v.type && (o.content || '').trim() === v.content)) {
    warn.push(['warn', L('רשומה זהה כבר קיימת — זו כפילות.', 'An identical record already exists — this is a duplicate.')]);
  }
  if (['MX', 'SRV'].includes(v.type) && !v.priority) warn.push(['warn', L('MX/SRV חייבות עדיפות.', 'MX/SRV need a priority.')]);
  if (v.type === 'A' && v.content && !/^\d{1,3}(\.\d{1,3}){3}$/.test(v.content)) {
    warn.push(['err', L('A מקבלת כתובת IPv4 בלבד.', 'A takes an IPv4 address only.')]);
  }
  if (v.type === 'AAAA' && v.content && !v.content.includes(':')) {
    warn.push(['err', L('AAAA מקבלת כתובת IPv6 בלבד.', 'AAAA takes an IPv6 address only.')]);
  }
  // a type the source's writer does not fill is said here, not refused after the click (the second
  // reader of DGO-1032: the watch box was offered for MX, NS, SRV and CAA)
  const writable = !isNew || typeWritable(d, v.type);
  if (!writable) {
    warn.push(['err', L(`רשומת ${v.type} עוד לא ממופה לכתיבה כאן — אפשר להוסיף אותה ידנית בפורטל.`, `A ${v.type} record is not mapped for writing here yet — it can be added by hand in the portal.`)]);
  }
  if ($('d-watch-box')) $('d-watch-box').style.display = writable ? '' : 'none';
  box.innerHTML = warn.map(([k, t]) =>
    `<div class="issue ${k === 'err' ? 'err' : 'warn'}">${esc(t)}</div>`).join('');
  const save = $('d-save');
  // the rules here only ever ADD a reason to wait: an action the source cannot do, or a draft write
  // nobody has said they are watching, stays disabled however valid the record is
  if (save) save.disabled = warn.some(([k]) => k === 'err') || !v.content ||
    !actionAllowed(d, isNew ? 'create' : 'update') || !!($('d-watch') && !$('d-watch').checked);
}
/** What the change will BE, before it is made — the single most useful block in a DNS editor. */
function paintDiff(rec, v, isNew) {
  const box = $('d-diff');
  if (!box) return;
  const before = isNew ? ['—', '—', '—'] : [rec.type, shortName(rec.name, ''), rec.content || ''];
  const rows = [[L('סוג', 'Type'), before[0], v.type], [L('שם', 'Name'), before[1], v.name],
                [L('ערך', 'Value'), before[2], v.content], ['TTL', isNew ? '—' : (rec.ttl || '—'), v.ttl || L('ספק', 'provider')]];
  const changed = rows.filter(([, a, b]) => String(a) !== String(b));
  box.innerHTML = `<div class="diff">
    <div class="note" style="margin-bottom:6px">${isNew ? L('הרשומה שתיווצר', 'The record to be created')
      : (changed.length ? one(changed.length, L('שדה אחד משתנה', 'One field changes'), L('שדות משתנים', 'fields change')) : L('אין שינוי', 'No change'))}</div>
    <table>${rows.map(([k, a, b]) => `<tr class="${String(a) === String(b) ? '' : 'chg'}">
      <td class="note">${esc(k)}</td><td class="ltr old">${esc(a)}</td>
      <td class="ltr new">${String(a) === String(b) ? '' : '→ ' + esc(b)}</td></tr>`).join('')}</table></div>`;
}
/** A destructive action asks for the WORD, not for a click: "מחיקה" typed by hand — «delete» in an English office,
 *  the word the label shows and the one compared (DGO-3313). */
const DELETE_WORD = L('מחיקה', 'delete');
function typedDelete(rec, run) {
  const body = $('drawer-body');
  const old = body.innerHTML;
  body.innerHTML = `
    <div class="issue err"><b>${L('מחיקת', 'Delete')} ${esc(rec.type)} ${esc(rec.name)}</b>
      <div class="note">${L('הערך:', 'The value:')} <span class="ltr">${esc(rec.content || '')}</span></div>
      <div class="note">${L('למחיקה אין ביטול אוטומטי — היא נרשמת ביומן עם הערך שהיה, ומשם אפשר להחזיר.', 'A deletion has no automatic undo — it is written in the log with the value it had, and can be put back from there.')}</div></div>
    <label for="d-why">${L('למה? (נרשם ביומן)', 'Why? (written in the log)')}</label>
    <input id="d-why" placeholder="${L('למשל: ניקוי רשומה ישנה', 'For example: cleaning up an old record')}">
    <label for="d-confirm">${L('הקלד', 'Type')} <span class="mono">${esc(DELETE_WORD)}</span> ${L('כדי לאשר', 'to confirm')}</label>
    <input id="d-confirm" class="ltr" autocapitalize="off" autocomplete="off" spellcheck="false">
    <div class="actions-row" style="margin-top:12px">
      <button class="btn danger" id="d-yes" disabled>${L('מחק', 'Delete')}</button>
      <button class="btn" id="d-no">${L('ביטול', 'Cancel')}</button></div>
    <div id="d-del-out" class="out hidden"></div>`;
  // a phone keyboard capitalises the first letter («Delete»): the word is compared without case (Hebrew has none)
  $('d-confirm').oninput = (e) => { $('d-yes').disabled = e.target.value.trim().toLowerCase() !== DELETE_WORD; };
  $('d-no').onclick = () => { body.innerHTML = old; };
  $('d-yes').onclick = async () => {
    $('d-yes').disabled = true;
    try { await run(($('d-why') || {}).value || ''); } catch (e) { body.innerHTML = old; }
  };
  $('d-confirm').focus();
}

/** Follow a job to its end, then do `then` (or `failed`, after the error is shown) — the screen never
 * guesses that a job finished. */
function waitForJob(id, then, failed) {
  const tick = setInterval(() => {
    const j = Store.jobById(id);
    if (!j) return;
    if (j.state === 'ok') { clearInterval(tick); then && then(j); }
    if (j.state === 'error' || j.state === 'cancelled') {
      clearInterval(tick);
      showError(errorTarget(), refusalOf(j) ||
        { error: j.error || j.message || L('העבודה נכשלה', 'The job failed') });
      if (failed) failed(j);
    }
  }, 800);
  return tick;
}

// ── health: the authority first, then the resolvers, then the drift ─────────────────────────────
async function tabHealth(d) {
  const aid = d.account.id, name = d.domain;
  $('tab').innerHTML = `<div class="note">${L('שואל את שרתי השמות של האזור ואת המאחזרים…', "Asking the zone's name servers and the resolvers…")}</div>
    ${Store.skeleton(4)}`;
  const key = `health:${aid}:${name}`;
  const res = await Store.res(key,
    `api/accounts/${encodeURIComponent(aid)}/domains/${encodeURIComponent(name)}/health`,
    { ttl: 45 });
  const h = res.value || {};
  if (!res.ok || !h.domain) {
    $('tab').innerHTML = `<div class="out err">${esc((res.value || {}).error || L('הבדיקה נכשלה', 'The check failed'))}</div>`;
    return;
  }
  S.health = h;
  const auth = h.authority || {}, rs = h.resolvers || {};
  const nsRows = (auth.nameservers || []).map((ns) => `<tr><td class="ltr">${esc(ns)}</td>
     <td class="ltr note">${esc((auth.ip || {})[ns] || '—')}</td>
     <td>${(auth.apex_ns || []).includes(ns)
        ? `<span class="chip ok">${L('משיב', 'Answers')}</span>` : `<span class="chip warn">${L('לא מפרסם את עצמו', 'Does not publish itself')}</span>`}</td></tr>`).join('');
  const types = [...new Set(Object.keys(auth.records || {}).concat(['A']))].sort();
  const resolverRows = (rs.resolvers || []).map((r) => {
    const row = (rs.per_resolver || {})[r] || {};
    return `<tr><td class="ltr">${esc(r)}</td>${types.map((t) => {
      const vals = (row.records || {})[t] || [];
      const ttls = ((row.ttls || {})[t]) || {};
      return `<td class="ltr">${vals.length ? vals.map((v) => `${esc(v)}
        <span class="note">${ttls[v] != null ? Store.seconds(ttls[v]) : ''}</span>`).join('<br>')
        : '<span class="note">—</span>'}</td>`;
    }).join('')}</tr>`;
  }).join('');
  const issued = (h.issues || []).map((i) => `<div class="issue ${i.level === 'error' ? 'err' : 'warn'}">
      <b>${esc(i.title)}</b><div class="note">${esc(i.detail || '')}</div>
      ${i.fix ? `<div class="note">${esc(i.fix)}</div>` : ''}</div>`).join('');
  const extraRows = [
    ...((h.world_only || []).map((x) => `<tr><td>${esc(x.type)}</td>
      <td class="note">—</td><td class="ltr">${esc((x.observed || []).join(', '))}</td>
      <td class="note">${L('קיים בעולם; הפאנל הזה לא מציג את הסוג הזה', 'Exists in the world; this panel does not show this type')}</td></tr>`)),
    ...((h.panel_only || []).map((x) => `<tr><td>${esc(x.type)}</td>
      <td class="ltr">${esc((x.expected || []).join(', '))}</td><td class="note">—</td>
      <td class="note">${L('שמור אצל הספק ואינו נענה מהעולם', 'Kept at the provider and not answered to the world')}</td></tr>`)),
  ].join('');
  const drift = (h.drift || []).map((dd) => `<tr><td>${esc(dd.type)}</td>
      <td class="ltr">${esc((dd.expected || []).join(', ') || '—')}</td>
      <td class="ltr">${esc((dd.observed || []).join(', ') || '—')}</td>
      <td class="note">${dd.missing && dd.missing.length ? L('חסר: ', 'Missing: ') + esc(dd.missing.join(', ')) : ''}
        ${dd.extra && dd.extra.length ? L('עודף: ', 'Extra: ') + esc(dd.extra.join(', ')) : ''}</td></tr>`).join('');
  $('tab').innerHTML = `
    <div class="bar-row">
      <h3 style="font-size:14px;margin:0">${L('תפוצה ובריאות', 'Propagation and health')}
        <span class="hint">${Store.fresh(res)} · ${L('נבדק', 'checked')} ${esc(new Date((h.checked_at || 0) * 1000)
          .toLocaleTimeString(L('he-IL', 'en-US')))}</span></h3>
      <button class="btn" id="h-again">${L('בדוק שוב', 'Check again')}</button>
    </div>
    ${issued || `<div class="issue ok">${L('לא נמצאו בעיות: האזור, הרישום והמאחזרים מסכימים.', 'No problems found: the zone, the registry and the resolvers agree.')}</div>`}
    <h3 style="font-size:14px;margin-top:14px">${L('1 · מה שהאזור עצמו עונה', '1 · What the zone itself answers')}
      <span class="hint">${L('האמת — נשאל ישירות לפי IP, לא דרך מטמון', 'The truth — asked directly by IP, not through a cache')}</span></h3>
    <table class="grid-t"><thead><tr><th>${L('שרת שמות', 'Name server')}</th><th>${L('כתובת', 'Address')}</th><th>${L('מצב', 'State')}</th></tr></thead>
      <tbody>${nsRows || `<tr><td colspan="3" class="note">${L('לא נמצאו שרתי שמות', 'No name servers were found')}</td></tr>`}</tbody></table>
    <h3 style="font-size:14px;margin-top:14px">${L('2 · מה שהמאחזרים משיבים', '2 · What the resolvers answer')}
      <span class="hint">${L('כל תא נושא את ה-TTL שנשאר לו', 'Each cell carries the TTL it has left')}</span></h3>
    <div class="scroll-x"><table class="grid-t"><thead><tr><th>${L('מאחזר', 'Resolver')}</th>
      ${types.map((t) => `<th>${esc(t)}</th>`).join('')}</tr></thead>
      <tbody>${resolverRows || `<tr><td class="note">${L('אין תשובה', 'No answer')}</td></tr>`}</tbody></table></div>
    <h3 style="font-size:14px;margin-top:14px">${L('3 · פער בין האזור למה שנשאל', '3 · Drift between the zone and what was asked')}
      <span class="hint">${L('מה שהפאנל מחזיק בשם הדומיין עצמו', 'What the panel holds at the domain name itself')}</span></h3>
    <table class="grid-t"><thead><tr><th>${L('סוג', 'Type')}</th><th>${L('באזור', 'In the zone')}</th><th>${L('בעולם', 'In the world')}</th><th></th></tr></thead>
      <tbody>${(drift + extraRows) || `<tr><td colspan="4" class="note">${L('אין פער.', 'No drift.')}</td></tr>`}</tbody></table>
    <div class="note" style="margin-top:10px">${esc((h.caching || {}).note || '')}
      ${(h.caching || {}).min_ttl != null ? ` · ${L('TTL מינימלי:', 'Minimum TTL:')} ${Store.seconds(h.caching.min_ttl)}` : ''}</div>`;
  $('h-again').onclick = () => { Store.invalidate(key); tabHealth(d); };
}

// ── activity: every change, with the before/after, and an undo ──────────────────────────────────
async function tabActivity(d) {
  const aid = d.account.id, name = d.domain;
  $('tab').innerHTML = Store.skeleton(4);
  const key = `activity:${aid}:${name}`;
  const res = await Store.res(key,
    `api/accounts/${encodeURIComponent(aid)}/domains/${encodeURIComponent(name)}/activity`,
    { ttl: 20 });
  const evs = ((res.value || {}).events) || [];
  const KIND = { dns_create: L('נוצרה רשומה', 'A record was created'), dns_update: L('עודכנה רשומה', 'A record was updated'), dns_delete: L('נמחקה רשומה', 'A record was deleted'),
                 dns_create_failed: L('הוספת רשומה — לבדוק בפורטל', 'Adding a record — check in the portal'), dns_update_failed: L('עדכון רשומה — לבדוק בפורטל', 'Updating a record — check in the portal'),
                 dns_delete_failed: L('מחיקת רשומה — לבדוק בפורטל', 'Deleting a record — check in the portal'),
                 dns_write: L('כתיבה ברשומות', 'A write to the records'), revert: L('בוטל שינוי', 'A change was reverted'), sync: L('סנכרון', 'Sync'),
                 account_connected: L('חיבור חשבון', 'Account connected'), whois: L('בדיקת תוקף', 'Expiry check'), remove: L('הסרה מהמעקב', 'Removed from tracking') };
  $('tab').innerHTML = `
    <div class="bar-row"><h3 style="font-size:14px;margin:0">${L('יומן שינויים', 'Change log')}
      <span class="hint">${Store.fresh(res)} · ${one(evs.length, L('רשומה אחת', 'one entry'), L('רשומות', 'entries'))}</span></h3></div>
    ${evs.length ? evs.map((e) => {
      const m = e.meta || {};
      const a = m.after || {}, b = m.before || {};
      const dns = ['dns_create', 'dns_update', 'dns_delete'].includes(e.kind);
      const diff = dns && (a.content || b.content) ? `<div class="diff-mini ltr">
          ${b.content ? `<span class="old">${esc([b.type, b.name, b.content].filter(Boolean).join(' '))}</span>` : ''}
          ${a.content ? `<span class="new">${esc([a.type, a.name, a.content].filter(Boolean).join(' '))}</span>` : ''}
        </div>` : '';
      return `<div class="ev">
        <div class="ev-t"><b>${esc(KIND[e.kind] || e.kind)}</b>
          <span class="note">${esc(new Date((e.ts || 0) * 1000).toLocaleString(L('he-IL', 'en-US')))}</span></div>
        <div class="note">${esc(e.message || '')}</div>
        ${diff}
        ${m.revertible ? `<button class="btn" data-revert="${e.id}">${L('החזר למצב הקודם', 'Revert to the previous state')}</button>` : ''}
      </div>`;
    }).join('') : `<div class="note">${L('עוד לא נרשמו שינויים לדומיין הזה.', 'No changes have been logged for this domain yet.')}</div>`}`;
  document.querySelectorAll('[data-revert]').forEach((b) => {
    b.onclick = async () => {
      if (!await binaAsk({ title: L('לבטל את השינוי הזה?', 'Revert this change?'), ok: L('החזר למצב הקודם', 'Revert'), cancel: L('השאר כך', 'Keep it'),
                           body: L('הפעולה תיכתב בחזרה לספק ותירשם ביומן.', 'It is written back to the provider and logged.') })) return;
      b.disabled = true;
      const r = await Store.run(
        `api/accounts/${encodeURIComponent(aid)}/domains/${encodeURIComponent(name)}/activity/${b.dataset.revert}/revert`,
        {}, { title: L('ביטול שינוי', 'Reverting a change') });
      Store.invalidate('');
      if (r.queued) { renderJobs(); waitForJob(r.id, () => tabActivity(d)); }
      else if (r.ok) tabActivity(d);
      else {
        b.disabled = false;
        const box = document.createElement('div');
        box.className = 'issue err';
        b.after(box);
        showError(box, r.body || { error: L('הביטול נכשל', 'The revert failed') });
      }
    };
  });
}

// ── ops ─────────────────────────────────────────────────────────────────────────────────────────
function tabOps(d) {
  const money = ['registerDomain', 'renewDomain', 'transferDomain'];
  $('tab').innerHTML = `
    <h3 style="font-size:14px">${L('מה אפשר לעשות עם הדומיין הזה', 'What can be done with this domain')}
      <span class="hint">${L('כל פעולה — או שהיא רצה, או שהיא אומרת מה חסר', 'Every action either runs, or says what is missing')}</span></h3>
    <table class="grid-t"><thead><tr><th>${L('פעולה', 'Action')}</th><th>${L('מצב', 'State')}</th><th>${L('איך / מה חסר', 'How / what is missing')}</th><th></th></tr></thead>
    <tbody>${(d.ops || []).map((o) => {
      const why = o.supported ? (o.how === 'browser' ? L('דרך הדפדפן של הלשכה', "Through the office's browser") : L('דרך ה-API', 'Through the API'))
        : (o.needs === 'connection' ? L('צריך לחבר את החשבון שמחזיק באזור', 'The account that holds the zone must be connected') : (o.reason || L('לא זמין', 'Not available')));
      return `<tr><td>${esc(o.label)}${money.includes(o.id) ? ` <span class="chip warn">${L('בתשלום', 'Paid')}</span>` : ''}</td>
        <td><span class="chip ${o.supported ? 'ok' : 'plain'}">${o.supported ? L('זמין', 'Available') : L('לא זמין', 'Not available')}</span></td>
        <td class="note">${esc(why)}</td>
        <td>${o.supported ? `<button class="btn" data-op="${esc(o.id)}">${L('הרץ', 'Run')}</button>` : ''}</td></tr>`;
    }).join('')}</tbody></table>
    <div id="op-out" class="out hidden"></div>`;
  document.querySelectorAll('[data-op]').forEach((el) => {
    el.onclick = async () => {
      const op = el.dataset.op;
      const moneyOp = money.includes(op);
      if (moneyOp && !await binaAsk({ title: L('זו פעולה בתשלום — להמשיך?', 'This is a paid action — continue?'), ok: L('המשך', 'Continue'),
                                      facts: [[L('פעולה', 'Action'), op], [L('דומיין', 'Domain'), d.domain]] })) return;
      el.disabled = true;
      const body = { op, params: {} };
      if (moneyOp) body.confirm = `${d.domain}:${op}`;
      const res = await Store.run(
        `api/accounts/${encodeURIComponent(d.account.id)}/domains/${encodeURIComponent(d.domain)}/op`,
        body, { title: `${op} · ${d.domain}` });
      el.disabled = false;
      if (res.queued) { renderJobs(); waitForJob(res.id, () => { Store.invalidate(''); tabOps(d); }); }
      else if (res.ok && res.body.ok !== false) out($('op-out'), res.body.result, 'ok');
      else showError($('op-out'), res.body);
    };
  });
}

// ── adding an account ───────────────────────────────────────────────────────────────────────────
async function showAddAccount() {
  if (S.providersReady) await S.providersReady;
  const browser = S.providers.find((p) => p.flow === 'browser') || {};
  const apiProviders = S.providers.filter((p) => p.flow !== 'browser');
  $('view').innerHTML = `
    <section class="card"><h3>${L('הוספת חשבון', 'Add an account')}
      <span class="hint">${L('בוחרים ספק — ומכאן זה או API או התחברות בדפדפן', 'Choose a provider — from there it is either an API or a sign-in in the browser')}</span></h3>
      <div class="grid2">
        ${browser.id ? `<div class="prov sel" data-prov="${esc(browser.id)}">
          <div class="name">${esc(browser.name)}</div>
          <div class="note">${esc(browser.description || '')}</div>
          <div class="meta" style="margin-top:6px">${accessChip('browser')} ${L('דרך הדפדפן של הלשכה', "through the office's browser")}</div>
        </div>` : ''}
        ${apiProviders.map((p) => `<div class="prov" data-prov="${esc(p.id)}">
          <div class="name">${esc(p.name)}</div>
          <div class="note">${esc(p.reads || p.description || '')}</div>
          <div class="meta" style="margin-top:6px">${accessChip('api')}</div>
        </div>`).join('')}
      </div>
      <div id="add-body" style="margin-top:14px"></div>
      <div class="actions-row" style="margin-top:12px"><button class="btn" id="add-cancel">${L('ביטול', 'Cancel')}</button></div>
    </section>`;
  $('add-cancel').onclick = () => go('#/');
  document.querySelectorAll('[data-prov]').forEach((el) => {
    el.onclick = () => {
      document.querySelectorAll('[data-prov]').forEach((x) => x.classList.toggle('sel', x === el));
      const p = S.providers.find((x) => x.id === el.dataset.prov);
      return p && p.flow === 'browser' ? browserFlow(p) : apiFlow(p);
    };
  });
  if (browser.id) browserFlow(browser);
}

async function browserFlow(p) {
  const body = $('add-body');
  body.innerHTML = `<div class="note">${L('בודק אם הדפדפן של הלשכה כבר מחובר לספק…', "Checking whether the office's browser is already signed in to the provider…")}</div>`;
  const r = await api('api/accounts/browser', { method: 'POST', body: JSON.stringify({ provider: p.id }) });
  const d = r.body || {};
  if (d.step === 'connected') {
    const n = (d.evidence || {}).count;
    body.innerHTML = `<div class="out ok">${L(`החשבון מחובר ומאומת${n ? (n === 1 ? ' — נקרא דומיין אחד מהחשבון' : ` — נקראו ${n} דומיינים מהחשבון`) : ''}.`,
      `The account is connected and verified${n ? (n === 1 ? ' — one domain was read from the account' : ` — ${n} domains were read from the account`) : ''}.`)}</div>`;
    setTimeout(() => go('#/'), 1200);
    return;
  }
  if (d.step === 'needs_human_login') {
    body.innerHTML = `
      <div class="out">${esc(d.hint || L('צריך התחברות בדפדפן', 'A sign-in in the browser is needed'))}${d.page && d.page.url ? '\n' + esc(d.page.url) : ''}</div>
      <div class="actions-row" style="margin-top:10px">
        <a class="btn primary" href="${esc(d.live_view || '/a/browser42/')}" target="_blank" rel="noopener">${L('פתח את הדפדפן והתחבר ↗', 'Open the browser and sign in ↗')}</a>
        <button class="btn" id="again">${L('בדקתי — בדוק שוב', 'I\'ve done it — check again')}</button>
        <span class="note">${L('אני בודק לבד כל 5 שניות…', 'Checking on my own every 5 seconds…')}</span>
      </div>`;
    $('again').onclick = () => browserFlow(p);
    let n = 0;
    // poll: transient — the sign-in's own watcher, five minutes at most
    const t = setInterval(async () => {
      n += 1;
      if (n > 60 || !document.getElementById('again')) return clearInterval(t);
      const rr = await api('api/accounts/browser', { method: 'POST', body: JSON.stringify({ provider: p.id }) });
      if (rr.body && rr.body.step === 'connected') { clearInterval(t); browserFlow(p); }
    }, 5000);
    return;
  }
  body.innerHTML = `<div class="out err">${esc(d.error || d.reason || L('החיבור לא הושלם', 'The connection was not completed'))}${d.page ? '\n' + esc(d.page.url || '') : ''}</div>
    <div class="actions-row" style="margin-top:8px"><button class="btn" id="again2">${L('נסה שוב', 'Try again')}</button></div>`;
  $('again2').onclick = () => browserFlow(p);
}

function apiFlow(p) {
  const body = $('add-body');
  const methods = p.auth_methods || [];
  body.innerHTML = `
    <div class="grid2">${methods.map((m) => `<div class="prov" data-m="${esc(m.id)}">
      <div class="name">${esc(m.label)}</div><div class="note">${esc(m.explain || '')}</div>
      <div class="meta">${esc(m.can || '')}</div>
      ${m.help_url ? `<div class="note ltr">${esc(m.help_url)}</div>` : ''}
    </div>`).join('')}</div>
    <div id="m-body"></div>`;
  document.querySelectorAll('[data-m]').forEach((el) => {
    el.onclick = () => {
      const m = methods.find((x) => x.id === el.dataset.m);
      const fields = (m.needs || []).concat(m.optional || []);
      $('m-body').innerHTML = `
        <form id="f">
          <div class="grid2">${fields.map((f) => `<div>
            <label for="f-${esc(f)}">${esc(f)}${(m.needs || []).includes(f) ? ' *' : ''}</label>
            <input id="f-${esc(f)}" class="ltr" autocomplete="off"></div>`).join('')}
            <div><label for="f-label">${L('שם לתצוגה', 'Display name')}</label><input id="f-label"></div></div>
          <div class="actions-row" style="margin-top:12px">
            <button class="btn primary" type="submit">${L('אמת ושמור', 'Verify and save')}</button></div>
        </form>
        <div id="a-out" class="out hidden"></div>`;
      $('f').onsubmit = async (ev) => {
        ev.preventDefault();
        const payload = { provider: p.id, method: m.id, label: $('f-label').value.trim() };
        fields.forEach((f) => { const el2 = $('f-' + f); if (el2 && el2.value.trim()) payload[f] = el2.value.trim(); });
        const res = await api('api/accounts', { method: 'POST', body: JSON.stringify(payload) });
        if (res.ok && res.body.stored) { out($('a-out'), L('החשבון אומת ונשמר.', 'The account was verified and saved.'), 'ok'); setTimeout(() => go('#/'), 900); }
        else showError($('a-out'), res.body);
      };
    };
  });
  if (methods.length === 1) document.querySelector('[data-m]').click();
}

// A screen that could not be read says so the way this screen says an issue - what, why, what to do - and the
// heading's chip stops saying «טוען…». It was drawn as command output (the log's box: a code font, red on red,
// under the one word «שגיאה»), and the chip went on saying «טוען…» beside it for as long as the page stayed open.
function fail(r) {
  $('state').className = 'live bad';
  $('state').textContent = L('לא נטען', 'Not loaded');
  $('view').innerHTML = `<div class="issues"><div class="issue err"><b>${L('המסך לא נטען', 'The screen did not load')}</b>
    <div class="note">${esc((r.body && (r.body.error || r.body.detail)) || binaSaid(r.status))}</div>
    <div class="note">${L('«רענון» קורא אותו שוב.', '“Refresh” reads it again.')}</div></div></div>`;
}

boot();
