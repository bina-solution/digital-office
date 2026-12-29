/* מייל SPA — reading + tagging over the gmail-imap abstraction, the rules editor, the mailbox settings.
   URL = state: / (inbox) · /attention · /v/<view> · /label/<name> · /?q= · /message/<id> · /organizer ·
   /settings[/<section>]. Every route is served by mailview/app.py and re-read by applyUrl() on load,
   so a refresh lands on the same screen — standalone at mail.localhost and mounted under the
   console's /a/mailview/ (see MOUNT).

   Honesty rules this file follows (RELEASE-DECISIONS N11): nothing is faked in memory — archive,
   read/unread, star and importance are requests to api/mark and the undo is the INVERSE request;
   the rail shows no counts because the service reports none; every failure carries the service's
   own sentence to ONE notice channel; every action has a busy state. */
"use strict";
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
const $ = s => document.querySelector(s);
const enc = encodeURIComponent;

/* ── the mount ─────────────────────────────────────────────────────────────────────────────────
   index.html guarantees a <base>: "/" standalone, "/a/mailview/" when the console proxies this app.
   Every path this file pushes or parses is MOUNT-relative, and the inner route (what comes after the
   mount) is what the console shell mirrors into its own address bar (bina:route). */
const MOUNT = (() => {
  try {
    const p = new URL(document.baseURI).pathname;
    return p.endsWith("/") ? p : p.replace(/[^/]*$/, "");
  } catch (e) { return "/"; }
})();
const EMBEDDED = (() => { try { return window.parent !== window; } catch (e) { return false; } })();
/* WHICH MAILBOX this window shows (DGO-1390): every mailbox of the office is in the menu, and choosing one
   shows it HERE — the address names it (`?mailbox=`, absent for the office's default) and every call about
   mail carries it (`connection_id`, which mailview takes as the screen's own choice). Nothing moves on the
   server: the default the agents and automations use is its own act (selectConn, with a question). */
let MAILBOX = new URLSearchParams(location.search).get("mailbox") || "";
const href = inner => {
  const u = MOUNT + String(inner || "/").replace(/^\//, "");
  return MAILBOX ? u + (u.includes("?") ? "&" : "?") + "mailbox=" + encodeURIComponent(MAILBOX) : u;
};
const MB_SCOPED = /^api\/(messages|message\/|thread\/|attachment\/|labels|tag|mark|send|account|doc-context\/)/;
const mbUrl = u => (MAILBOX && MB_SCOPED.test(u) && !/[?&]connection_id=/.test(u)
  ? u + (u.includes("?") ? "&" : "?") + "connection_id=" + encodeURIComponent(MAILBOX) : u);
function innerPath() {
  let p = location.pathname;
  if (p === MOUNT.replace(/\/$/, "")) return "/";
  if (p.startsWith(MOUNT)) p = "/" + p.slice(MOUNT.length);
  return p || "/";
}

/* ── state ── */
let LABELS = [], MSGS = [], CURLABEL = "", QUERY = "", OPEN = null, VIEW = "", SCREEN = "list";
let MODE = "gmail";                                 // local | gmail — decides what read-state means
let TESTSHOW = null, TESTTOTAL = 0, TESTHIDDEN = false;   // null = backend-mode default
let TOTAL = 0, HASMORE = false, CURSOR = 0, LOADING = false;   // cursor pagination
const SELECTED = new Set();
/* Rows removed from the CURRENT scope by an action that succeeded (archive from the inbox, unstar
   in the starred view). The server is the truth on the next load; this set only keeps the list
   consistent between the action and that load, and undo empties it. */
const HIDDEN = new Set();
const BUSY_IDS = new Set();                         // rows with a request in flight
/* Message bodies already fetched: the reader, the neighbour prefetch and the rules preview share
   it, so a message opened twice costs one IMAP round trip. Bounded — see cacheSet. */
const MSGCACHE = new Map();
const CACHE_MAX = 60;
function cacheSet(id, m) {
  if (MSGCACHE.has(id)) MSGCACHE.delete(id);
  MSGCACHE.set(id, m);
  while (MSGCACHE.size > CACHE_MAX) MSGCACHE.delete(MSGCACHE.keys().next().value);
}
let _tagBusy = false;   // re-entrancy guard: a label add/remove in flight

const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
/* ONE IS SAID AS ONE, AND A NUMBER READS ONE WAY. A count was the number and the plural whatever the number —
   «1 הודעות», «1 שיחות», «1 שגיאות» — and a mailbox of «4421» stood a tile away from an archive of «13,811».
   A count of one is its own sentence, which only the place that says it knows; any other is the number, written
   as the office writes a number, and the plural. */
// numbers and dates in the office's locale; the words through L (bina-lang.js, inlined first by index.html)
const LOC = L("he-IL", "en-US");
// words a row, the toolbar and the reader all say
const W = { pick: L("בחירה", "Select"), unpick: L("ביטול הבחירה", "Clear the selection"), star: L("סימון בכוכב", "Star"),
            imp: L("סימון כחשוב", "Mark important"), archive: L("העברה לארכיון", "Archive"), read: L("סימון כנקרא", "Mark as read"),
            unread: L("סימון כלא נקרא", "Mark as unread"), nosubj: L("(ללא נושא)", "(no subject)") };
const num = n => Number(n).toLocaleString(LOC);
const one = (n, single, many) => (Number(n) === 1 ? single : `${num(n)} ${many}`);
/* A left-to-right token inside a Hebrew line where markup cannot go (a placeholder): the two isolate marks
   around it, written by their numbers — a mark nobody can see is not left lying in the source. */
const ltr = s => String.fromCharCode(0x2066) + s + String.fromCharCode(0x2069);
const post = body => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
const put = body => ({ method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

/* ── ONE notice channel: the office's (`binaTell`, the copied block above) ─────────────────────
   Success: a short line that fades. Failure: a line that STAYS until it is pressed and carries the
   service's own sentence (mailview/app.py forwards {error, upstream_status, upstream_path}), because
   "שגיאה (500)" is a number and the sentence behind it is the diagnosis.
   One failure at a time: a notice that stays would otherwise pile up, one per request, while the
   service is down — the newest takes the place of the one before it. */
let FAIL_N = null;
const fail = (t, detail) => { if (FAIL_N) FAIL_N.remove(); FAIL_N = binaTell(t, "bad", { more: detail, stay: true }); };

/* The upstream sentence, when there is one. `upstream_status` differs from the hop's own status
   when mailview translated it (a 5xx becomes a 502 gateway answer), and then both are shown. */
function errText(body, status) {
  const m = body && (body.error || body.message);
  if (m) return String(m);
  return binaSaid(status);               // (it said «שגיאה (502)»: a number, where the office has words)
}
function errDetail(body, status) {
  if (!body) return `${L("קוד", "Code")} ${status}`;
  const parts = [];
  if (body.upstream_status) parts.push(`${L("שירות המייל השיב", "The mail service answered")} ${body.upstream_status}`);
  if (body.upstream_path) parts.push(String(body.upstream_path));
  if (!parts.length) parts.push(`${L("קוד", "Code")} ${status}`);
  return parts.join(" · ");
}
async function jf(u, opt) {
  opt = opt || {};
  let r;
  try { r = await fetch(mbUrl(u), opt); }
  catch (e) {
    const err = new Error(binaSaid(0)); err.network = true;        // the office's one name for it (it said «שגיאת רשת — …»)
    if (!opt.silent) fail(err.message);
    throw err;
  }
  let body = null;
  const ct = r.headers.get("content-type") || "";
  if (ct.includes("json")) body = await r.json().catch(() => null);
  if (!r.ok) {
    const err = new Error(errText(body, r.status)); err.status = r.status; err.body = body;
    err.detail = errDetail(body, r.status);
    if (!opt.silent) fail(err.message, err.detail);
    throw err;
  }
  if (body === null) {
    const t = await r.text().catch(() => "");
    try { body = JSON.parse(t); } catch (e) { body = {}; }
  }
  return body;
}
/* disable a control while its request is in flight — a double-click must never send twice */
async function busy(btn, fn) {
  if (!btn) return fn();
  if (btn.disabled) return undefined;
  btn.disabled = true; btn.setAttribute("aria-busy", "true");
  try { return await fn(); }
  finally { btn.disabled = false; btn.removeAttribute("aria-busy"); }
}

/* Mail is a MAIL app. It has no opinion about INDOX. The pipeline's labels are filtered out of every
   surface by ONE namespace rule (isMachineLabel) — not by a state machine. */
const SYS = new Set(["INBOX", "SENT", "DRAFT", "DRAFTS", "SPAM", "TRASH", "STARRED", "IMPORTANT", "UNREAD", "SENT-COPY"]);
/* `/^\\+/` — leading BACKSLASHES: Gmail hands its system labels over IMAP as `\Starred` / `\Inbox`. */
const nonSys = ls => (ls || []).filter(l => !SYS.has(String(l).replace(/^\\+/, "").toUpperCase()) && !String(l).startsWith("[Gmail]") && !/^Label_\d+$/.test(l));
const INDOX_NS = /^אינדוקס(\s|-|$)/;   /* @i18n-ok: the label names INDOX writes, matched — data, not words */
const SYNC_NS = /^(sv3s[_-]|SENT-COPY$)/i;
const isMachineLabel = l => INDOX_NS.test(String(l)) || SYNC_NS.test(String(l));
/* Mail's own triage state — "did the label engine get to this yet". KEY -> name resolved through
   /api/label-map (mailapi's /organizer/settings), the exact lookup the engine uses; never a literal. */
const TRIAGE_KEYS = {
  failed:    ["FAILED_DOC", "FAILED_BS", "ACTION_FAILED", "FOUND_UNKNOWN"],
  processed: ["SYNCED_DOC", "SYNCED_BS", "SAVED_INVOICE", "SAVED_SHIPMENT", "ACTION_DONE"],
  waiting:   ["DOC_TO_SYNC", "BS_TO_SYNC", "DOC_LINK_TO_SYNC", "IN_PROGRESS"],
};
const TRIAGE_ORDER = ["failed", "processed", "waiting"];
const TRIAGE_TITLE = { waiting: L("ממתין למנוע התוויות", "Waiting for the label engine"), processed: L("טופל על ידי מנוע התוויות", "Handled by the label engine"),
                       failed: L("נכשל במנוע התוויות", "Failed in the label engine") };
let TRIAGE_NAMES = { failed: new Set(), processed: new Set(), waiting: new Set() };
let TRIAGE_ALL_NAMES = new Set();
async function loadLabelMap() {
  try {
    const L = ((await jf("api/label-map", { silent: true })).gmail || {}).labels || {};
    const nameOf = k => (L[k] || {}).name;
    TRIAGE_ALL_NAMES = new Set();
    for (const state of TRIAGE_ORDER) {
      const names = new Set(TRIAGE_KEYS[state].map(nameOf).filter(Boolean));
      TRIAGE_NAMES[state] = names;
      for (const n of names) TRIAGE_ALL_NAMES.add(n);
    }
  } catch (e) { /* label-map unavailable — rows simply render with no triage dot */ }
}
function triageState(m) {
  const ls = m.labels || [];
  for (const state of TRIAGE_ORDER)
    if (ls.some(l => TRIAGE_NAMES[state].has(l))) return state;
  return "";
}
/* the year is dropped ONLY for the current year — where it would be noise — and shown otherwise */
const fmtDate = s => {
  if (!s) return "";
  const d = new Date(s);
  if (isNaN(d)) return String(s).slice(0, 16);
  const today = new Date(), y = new Date(); y.setDate(today.getDate() - 1);
  const hm = d.toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" });
  if (d.toDateString() === today.toDateString()) return L("היום ", "Today ") + hm;
  if (d.toDateString() === y.toDateString()) return L("אתמול ", "Yesterday ") + hm;
  if (d.getFullYear() !== today.getFullYear())
    return d.toLocaleDateString(LOC, { day: "numeric", month: "short", year: "numeric" });
  return d.toLocaleDateString(LOC, { day: "numeric", month: "short" }) + " " + hm;
};
/* a ROW's date is the short one (Gmail's): today the hour, this year the day and month, else the day as
   a number; the full one is the row's title. «7 בנוב׳ 07:37» on every row cost a phone its date line. */
const fmtShort = s => {
  if (!s) return "";
  const d = new Date(s);
  if (isNaN(d)) return esc(String(s).slice(0, 10));      // (it goes into the row's markup as it is)
  const today = new Date();
  if (d.toDateString() === today.toDateString())
    return d.toLocaleTimeString(LOC, { hour: "2-digit", minute: "2-digit" });
  if (d.getFullYear() === today.getFullYear())
    return d.toLocaleDateString(LOC, { day: "numeric", month: "short" });
  return d.toLocaleDateString(LOC, { day: "numeric", month: "numeric", year: "2-digit" });
};
// a group's month is the office's locale's own name for it (it was a Hebrew list of twelve)
const monthName = d => d.toLocaleDateString(LOC, { month: "long" });
function dayKey(s) {
  const d = new Date(s);
  if (isNaN(d)) return L("מוקדם יותר", "Earlier");
  const now = new Date();
  const sod = x => { const c = new Date(x); c.setHours(0, 0, 0, 0); return c.getTime(); };
  const diff = Math.round((sod(now) - sod(d)) / 864e5);
  if (diff <= 0) return L("היום", "Today");
  if (diff === 1) return L("אתמול", "Yesterday");
  if (diff < 7) return L("השבוע", "This week");
  if (diff < 31 && d.getMonth() === now.getMonth() && d.getFullYear() === now.getFullYear()) return L("החודש", "This month");
  return monthName(d) + (d.getFullYear() === now.getFullYear() ? "" : " " + d.getFullYear());
}
const fromName = f => (f || "").replace(/<[^>]*>/, "").replace(/^["']|["']$/g, "").trim() || (f || "");
const addrOf = f => (String(f || "").match(/<([^>]+)>/) || [null, String(f || "").trim()])[1];
/* A DELIVERY FAILURE is the mail system's answer to a message of ours, not a letter: by its sender
   (MAILER-DAEMON, postmaster, «Mail Delivery System/Subsystem») or by the subject every server gives it.
   On the owner's phone two of the first three rows were these (staging, 2026-11-09). */
const BOUNCE_FROM = /mailer-daemon|postmaster@|mail delivery (system|subsystem)/i;
const BOUNCE_SUBJ = /^(undelivered mail returned to sender|undeliverable|delivery status notification \((failure|delay)\)|mail delivery failed|returned mail|failure notice|delivery failure)/i;
const isBounce = m => BOUNCE_FROM.test(m.from || "") || BOUNCE_SUBJ.test(String(m.subject || "").trim());
/* the first address of a To: line, by its name — a quoted name may hold a comma («"Cohen, Dana" <d@x>») */
function firstRecipient(to) {
  const t = String(to || "").trim();
  const first = (t.match(/^\s*(?:"[^"]*"\s*<[^>]*>|[^,]+)/) || [t])[0];
  return fromName(first.trim()).replace(/^"|"$/g, "");
}

/* ── icons (Lucide line paths, never emoji) ── */
const ICONS = {
  inbox:    '<polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
  star:     '<path d="m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>',
  clock:    '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
  send:     '<path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/>',
  pencil:   '<path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/>',
  alert:    '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  flag:     '<path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/>',
  mail:     '<rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/>',
  'mail-open': '<path d="M21.2 8.4c.5.38.8.97.8 1.6v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V10a2 2 0 0 1 .8-1.6l8-6a2 2 0 0 1 2.4 0z"/><path d="m22 10-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 10"/>',
  ban:      '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
  trash:    '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  archive:  '<rect width="20" height="5" x="2" y="3" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/><path d="M10 12h4"/>',
  paperclip:'<path d="m21.44 11.05-9.19 9.19a6 6 0 0 1-8.49-8.49l8.57-8.57A4 4 0 1 1 18 8.84l-8.59 8.57a2 2 0 0 1-2.83-2.83l8.49-8.48"/>',
  tag:      '<path d="M12.586 2.586A2 2 0 0 0 11.172 2H4a2 2 0 0 0-2 2v7.172a2 2 0 0 0 .586 1.414l8.704 8.704a2.426 2.426 0 0 0 3.42 0l6.58-6.58a2.426 2.426 0 0 0 0-3.42z"/><circle cx="7.5" cy="7.5" r=".5"/>',
  search:   '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
  check:    '<path d="M20 6 9 17l-5-5"/>',
  'check-circle': '<path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><polyline points="22 4 12 14.01 9 11.01"/>',
  chevron:  '<path d="m6 9 6 6 6-6"/>',
  back:     '<path d="m9 18 6-6-6-6"/>',
  prev:     '<path d="m15 18-6-6 6-6"/>',
  reply:    '<polyline points="9 17 4 12 9 7"/><path d="M20 18v-2a4 4 0 0 0-4-4H4"/>',
  'reply-all': '<polyline points="7 17 2 12 7 7"/><polyline points="12 17 7 12 12 7"/><path d="M22 18v-2a4 4 0 0 0-4-4H7"/>',
  forward:  '<polyline points="15 17 20 12 15 7"/><path d="M4 18v-2a4 4 0 0 1 4-4h12"/>',
  print:    '<polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect width="12" height="8" x="6" y="14"/>',
  refresh:  '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
  settings: '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
  x:        '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
  plus:     '<path d="M5 12h14"/><path d="M12 5v14"/>',
  'arrow-up': '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
  'arrow-down': '<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>',
  play:     '<polygon points="6 3 20 12 6 21 6 3"/>',
  info:     '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
  server:   '<rect width="20" height="8" x="2" y="2" rx="2"/><rect width="20" height="8" x="2" y="14" rx="2"/><line x1="6" y1="6" x2="6.01" y2="6"/><line x1="6" y1="18" x2="6.01" y2="18"/>',
  key:      '<path d="m15.5 7.5 2.3 2.3a1 1 0 0 0 1.4 0l2.1-2.1a1 1 0 0 0 0-1.4L19 4"/><path d="m21 2-9.6 9.6"/><circle cx="7.5" cy="15.5" r="5.5"/>',
  external: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
  copy:     '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
  shield:   '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  menu:     '<line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>',
  folder:   '<path d="M20 20a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2Z"/>',
  list:     '<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>',
  book:     '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/>',
  'chevron-right': '<path d="m9 18 6-6-6-6"/>',
};
const ic = n => ICONS[n]
  ? `<svg class="ic-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
       stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[n]}</svg>`
  : "";

/* ── modal ── */
function modal(title, bodyHtml, footBtns, opt) {
  opt = opt || {};
  $("#mTitle").textContent = title;
  $("#mBody").innerHTML = bodyHtml;
  const foot = $("#mFoot"); foot.innerHTML = "";
  for (const b of footBtns || []) {
    const el = document.createElement("button");
    el.type = "button";
    el.className = b.cls || "ghost"; el.innerHTML = (b.icon ? ic(b.icon) + " " : "") + esc(b.label);
    el.onclick = e => b.onclick && b.onclick(e);
    foot.appendChild(el);
  }
  foot.classList.toggle("hidden", !(footBtns || []).length);
  $("#modal").classList.toggle("wide", !!opt.wide);
  $("#modal").classList.remove("hidden"); $("#overlay").classList.remove("hidden");
}
function closeModal() {
  $("#modal").classList.add("hidden");
  $("#overlay").classList.add("hidden");
}
$("#mClose").innerHTML = ic("x");
$("#mClose").onclick = closeModal;
$("#overlay").onclick = closeModal;
/* A question is the office's (`binaAsk`, the copied block above) — never window.confirm, and no longer a
   dialog of this screen's own. Where the answer is a request that cannot be taken back (a mailbox, an
   account) the question sends it (`run`): its action is busy while the request is out and the service's
   refusal is said IN the question, with the action offered again. */
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  /* Escape dismisses the TOPMOST layer and nothing else — a question, when one is asked, is that layer
     and takes the key itself. */
  if (document.querySelector(".bask, .mlc-ov")) return;
  if (GEAR_OPEN) { setGear(false); return; }
  if (NAV && NAV.isOpen()) return;              // the menu, standing over the page, is that layer — and shuts itself
  if (SELMENU) { SELMENU = false; renderList(); return; }
  if (!$("#modal").classList.contains("hidden")) { closeModal(); return; }
  if (SCREEN === "reader") closeReader();
}, true);
document.addEventListener("click", e => {
  if (SELMENU && !e.target.closest(".gm-selwrap")) { SELMENU = false; renderList(); }
  if (GEAR_OPEN && !e.target.closest(".gearwrap")) setGear(false);
}, true);

/* ── URL routing ─────────────────────────────────────────────────────────────────────────────── */
const pathFor = () =>
    SCREEN === "organizer" ? "/organizer"
  : SCREEN === "settings"  ? "/settings" + (SETTINGS_SECTION ? "/" + SETTINGS_SECTION : "")
  : OPEN ? "/message/" + enc(OPEN)
  : VIEW === "attention" ? "/attention"
  : VIEW ? "/v/" + enc(VIEW)
  : CURLABEL ? "/label/" + enc(CURLABEL)
  : QUERY ? "/?q=" + enc(QUERY) : "/";
function reportRoute(inner) {
  // NOTHING IS POSTED, AND THAT IS THE CHANGE (2026-10-13). The console mirrors the frame's own URL
  // by itself now (platform-base/console/static/app.js `watchFrameRoute`), so this app — like every
  // other one — has no one to tell: its address IS its route and the shell reads it. The function and
  // its calls stay because the route they compute is what the address holds; the `bina:route`
  // postMessage they used to send is gone, and the console's listener goes with it once `incoming`
  // (the last other carrier) is converted too.
  void inner;
}
const nav = replace => {
  const inner = pathFor();
  const target = href(inner);
  if (location.pathname + location.search !== target)
    history[replace ? "replaceState" : "pushState"]({}, "", target);
  reportRoute(inner);
};
/* Leaving the rules editor with unsaved changes asks first — every navigation entry point goes
   through here (rail, gear menu, search, back buttons, browser history). */
async function leaveGuard() {
  if (SCREEN !== "organizer" || !orgDirty()) return true;
  return binaAsk({ danger: true, ok: L("עזיבה בלי שמירה", "Leave without saving"), cancel: L("הישארות", "Stay"),
                   title: L("לעזוב את העורך בלי לשמור?", "Leave the editor without saving?"), body: L("יש שינויים בחוקי התיוג שלא נשמרו.", "There are unsaved changes to the labeling rules.") });
}
window.addEventListener("beforeunload", e => {
  if (SCREEN === "organizer" && orgDirty()) { e.preventDefault(); e.returnValue = ""; }
});
window.addEventListener("popstate", async () => {
  if (!(await leaveGuard())) { history.pushState({}, "", href("/organizer")); return; }
  const mb = new URLSearchParams(location.search).get("mailbox") || "";
  if (mb !== MAILBOX) { MAILBOX = mb; rebootData(); return; }   // back to another mailbox: its whole world
  applyUrl();
});
async function applyUrl() {
  closeModal();
  const p = innerPath();
  const mm = p.match(/^\/message\/([^/]+)$/);
  const ml = p.match(/^\/label\/([^/]+)$/);
  const mv = p.match(/^\/v\/([^/]+)$/);
  const ms = p.match(/^\/settings(?:\/([^/]+))?$/);
  if (p === "/organizer") { reportRoute(p); return openOrganizer(false); }
  if (ms) { reportRoute(p); return openSettings(ms[1] ? decodeURIComponent(ms[1]) : "", false); }
  const v = mv ? decodeURIComponent(mv[1]) : "";
  VIEW = p === "/attention" ? "attention"
       : v && v !== "inbox" && SYS_VIEWS.some(x => x.id === v) ? v : "";
  QUERY = new URLSearchParams(location.search).get("q") || "";
  CURLABEL = ml ? decodeURIComponent(ml[1]) : "";
  if (NAV) NAV.setSearch(QUERY);
  reportRoute(p);
  if (mm) {
    OPEN = decodeURIComponent(mm[1]);
    /* the list behind the message loads in the background — the reader must not wait for it; once
       it is there, the bar learns its position and its neighbours */
    loadList().then(() => {
      if (SCREEN === "reader" && OPEN) { renderReadBar(MSGCACHE.get(OPEN) || { id: OPEN, labels: [] }); prefetchNeighbours(OPEN); }
    }).catch(() => {});
    return openMessage(OPEN, false);
  }
  OPEN = null;
  showScreen("list");
  await loadList();
}
function showScreen(s) {
  SCREEN = s;
  document.body.dataset.screen = s;          // a phone shows the list's header on the list only (index.html)
  $("#msgTable").classList.toggle("hidden", s !== "list");
  $("#reader").classList.toggle("hidden", s !== "reader");
  $("#orgPane").classList.toggle("hidden", s !== "organizer");
  $("#setPane").classList.toggle("hidden", s !== "settings");
  $("#statusbar").classList.toggle("hidden", s !== "list");
  markActive(); renderSide();
}
/* the one way to change scope from the UI: guard, set, push, load */
/* `goList` is every entry point's way to the list, and asks first when rules are unsaved. `showList` is
   the list itself, for the one caller that has already asked: the editor's back button, which stops a
   running preview between the two. While it went through `goList` as well, leaving took two yeses. */
async function goList(o) { if (await leaveGuard()) await showList(o); }
async function showList(o) {
  VIEW = o.view || ""; CURLABEL = o.label || ""; QUERY = o.q || ""; OPEN = null;
  if (NAV) NAV.setSearch(QUERY);
  SELECTED.clear(); HIDDEN.clear();
  showScreen("list"); nav(); await loadList();
}

/* ── system views ──────────────────────────────────────────────────────────────────────────────
   Fixed, frequency-ordered. NO counts: the mail service reports none, and a number computed from
   the loaded page of a N-message box is a plausible-looking lie. No "snoozed": there is no
   snooze in the backend model, so there is no such place for mail to be. */
// (`he` is the word a person reads, in the office's language — L; `id` is the value)
const SYS_VIEWS = [
  { id: 'inbox',   he: L('דואר נכנס', 'Inbox'),       icon: 'inbox', primary: true },
  { id: 'starred', he: L('מסומן בכוכב', 'Starred'),   icon: 'star' },
  { id: 'sent',    he: L('נשלח', 'Sent'),             icon: 'send' },
  { id: 'drafts',  he: L('טיוטות', 'Drafts'),         icon: 'pencil' },
  { id: 'attention', he: L('דורש טיפול', 'Needs attention'), icon: 'alert' },
  { id: 'important', he: L('חשוב', 'Important'),      icon: 'flag', more: true },
  { id: 'all',     he: L('כל הדואר', 'All mail'),     icon: 'mail', more: true },
  { id: 'spam',    he: L('ספאם', 'Spam'),             icon: 'ban',  more: true },
  { id: 'trash',   he: L('אשפה', 'Trash'),            icon: 'trash', more: true },
];
let SELMENU = false;                       // select-all predicate menu open?
let DENSITY = "cozy";                      // comfortable · cozy · compact
let GEAR_OPEN = false;
let SETTINGS_SECTION = "";

/* ── the time window — SERVER-SIDE (an IMAP SINCE term), `tz` = the browser's own offset ── */
const WINDOWS = [
  { id: 'all',   he: L('הכל', 'All') },
  { id: '30m',   he: L('30 דק׳', '30 min') },
  { id: '1h',    he: L('שעה', '1 hour') },
  { id: 'today', he: L('היום', 'Today') },
  { id: 'month', he: L('החודש', 'This month') },
];
const WIN_KEY = "win";
function loadWin() {
  try {
    const v = localStorage.getItem(WIN_KEY);
    return WINDOWS.some(w => w.id === v) ? v : "all";
  } catch (e) { return "all"; }
}
let WIN = loadWin();
let WINBUSY = false;

/* Labels are compared in their CANONICAL form: local reports `UNREAD`, Gmail hands `\Starred`. */
const canonLbl = l => String(l == null ? '' : l).replace(/^\\+/, '').toUpperCase();
const hasLbl = (m, l) => (m.labels || []).some(x => canonLbl(x) === canonLbl(l));
const isUnread = m => hasLbl(m, 'UNREAD');
const isStarred = m => hasLbl(m, 'STARRED');
const isImportant = m => hasLbl(m, 'IMPORTANT');
/* Read state exists only where the backend can report AND write it: the local backend reports \Seen
   as UNREAD and honours UNREAD on add/remove; the Gmail backend exposes neither (X-GM-LABELS carries
   no read flag), so on Gmail the controls are not offered rather than offered and broken. */
const canReadState = () => MODE === "local";

/* ── the side menu — DECLARED, not drawn ───────────────────────────────────────────────────────
   The menu is the office's shared component (BinaNav, spliced into index.html by gate G27). This
   app states WHAT the menu holds — brand, the one primary action, its sections, its search — and
   the component owns how a row looks, what a rail shows instead, and what a phone gets. The seven
   things this screen used to get wrong by itself — a brand row of its own, a compose button of its
   own, a list with no second column, a search box on the PAGE instead of in the menu, a
   hand-rolled "עוד", rows that wrapped, a footer that could be pushed off the bottom — are none of
   them this file's business any more: mailview carries no sidebar markup at all. */
let NAV = null;
let ACCOUNT_LINE = "…";                        // the brand's second line: whose mailbox this is
let LABELS_ERROR = "";                         // set when the label list could not be read
let LABELS_READ = false;                       // …and until it WAS read nothing is said of it: unread is not empty
const SYS_TAIL = SYS_VIEWS.filter(v => !v.more).length;   // the rest is the component's "הצג עוד"

function mountSide() {
  if (NAV || typeof BinaNav === "undefined") return NAV;
  const el = $("#sideNav"); if (!el) return null;
  NAV = BinaNav.mount(el, {
    id: "mail",
    brand: { name: L("מייל", "Mail"), sub: ACCOUNT_LINE, avatar: L("מ", "M") },
    /* the one action that is always in the same place, at finger size */
    primary: { label: L("כתיבה", "Compose"), icon: ic("pencil"), onClick: () => compose() },
    /* The search lives in the MENU and it searches MAIL (`filter:false` is how it says so): the top
       bar belongs to the reader, and a 260px input up there was the first thing a narrow window
       lost. Enter runs it — the same grammar as before, label:"…" from: and all. */
    search: {
      /* (each operator is its own left-to-right token inside the Hebrew hint — ltr(): written bare, the
         line reordered them and the box read «'וכו :label:"…" from חיפוש… (גם», cut at its end) */
      placeholder: L(`חיפוש… (גם ${ltr("label:")} ו־${ltr("from:")})`, `Search… (also ${ltr("label:")} and ${ltr("from:")})`),
      filter: false,
      value: QUERY,
      onInput: q => { QUERY = q.trim(); },
    },
    sections: [
      { id: "boxes",  title: L("חשבונות", "Accounts"), items: boxItems() },
      { id: "views",  title: L("תיבות", "Mailboxes"), items: viewItems(),  showMore: SYS_TAIL },
      { id: "labels", title: L("תוויות", "Labels"), items: labelItems(), showMore: 8,
        actions: [{ icon: ic("refresh"), label: L("רענון תוויות", "Refresh labels"), onClick: () => loadLabels() }] },
    ],
    footer: {
      items: [{
        id: "settings", label: L("הגדרות", "Settings"), icon: ic("settings"), keepOpen: true,
        onClick: e => { e.stopPropagation(); setGear(!GEAR_OPEN); },
      }],
      /* the popup itself: the component owns rows, and an app still owns a menu that opens over them */
      html: '<div class="gearwrap"><div class="gearmenu hidden" id="gearMenu" role="menu"></div></div>',
    },
  });
  if (!NAV) return null;
  const si = el.querySelector(".bnv-search input");
  if (si) si.addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    if (NAV.isOpen()) NAV.close();            // the answer is on the page — behind a menu that stands over it
    goList({ q: si.value.trim() });
  });
  /* The top bar keeps two controls, and only where the menu is a drawer (the component's own
     container query shows them there and nowhere else): the hamburger opens the menu, the magnifier
     opens it ON the search, because on a phone the search cannot live on the page — it would be a
     stub next to the title, and it can be a whole drawer instead. The page only places them
     (`data-nav-toggle`, `data-nav-find`); the component draws and wires them. */
  return NAV;
}

/* every mailbox of the office — Gmail accounts and the office's own addresses — then «חיבור חשבון». The one
   shown here carries the check; the agents' default is said in its title (DGO-1390). */
function boxItems() {
  const cur = MAILBOX || CONN.active;
  const rows = CONN.list.map(c => ({
    id: "mb:" + c.id,
    label: c.account_hint || connName(c),
    icon: ic(isLocalConn(c) ? "server" : "mail"),
    title: [isLocalConn(c) ? L("תיבה של הלשכה", "The DGO's mailbox") : "Gmail", c.id === CONN.active ? L("ברירת המחדל של הסוכנים", "The agents' default") : ""].filter(Boolean).join(" · "),
    tail: c.id === cur ? `<span class="mb-on" aria-label="${L("מוצגת עכשיו", "Shown now")}">${ic("check")}</span>` : "",
    onClick: e => { e.preventDefault(); openMailbox(c); },
  }));
  rows.push({ id: "mb:connect", label: L("חיבור חשבון", "Connect an account"), icon: ic("plus"), title: L("Gmail, או תיבה של הלשכה", "Gmail, or a mailbox of the DGO"),
              onClick: e => { e.preventDefault(); if (NAV && NAV.isOpen()) NAV.close(); openSettings("connect", true); } });
  return rows;
}
/* show another mailbox in this window: its account line, its labels, its inbox */
async function openMailbox(c) {
  if (!(await leaveGuard())) return;
  if (NAV && NAV.isOpen()) NAV.close();
  const want = c.id === CONN.active ? "" : c.id;
  if (want === MAILBOX && SCREEN === "list") return;
  MAILBOX = want;
  OPEN = null; VIEW = ""; CURLABEL = ""; QUERY = "";
  history.pushState({}, "", href("/"));
  rebootData();
}

/* where mail can be — a fixed, frequency-ordered list, the tail kept behind "הצג עוד". No counts:
   the mail service reports none, and a number computed from the loaded page of a N-message box
   is a plausible-looking lie. No "snoozed": there is no snooze in the backend model. */
function viewItems() {
  return SYS_VIEWS.map(v => ({
    id: v.id,
    label: v.he,
    icon: ic(v.icon),
    href: href(v.id === 'inbox' ? '/' : v.id === 'attention' ? '/attention' : '/v/' + v.id),
    onClick: e => { e.preventDefault(); goList({ view: v.id === 'inbox' ? '' : v.id }); },
  }));
}

/* the reader's OWN labels, flat; the dot rides in the row's TRAILING slot so a long label keeps the
   whole width and the dot can never be what pushes it out of the row. */
function labelItems() {
  if (LABELS_ERROR) return [{ id: "labels-error", label: L("לא ניתן לטעון תוויות", "The labels could not be loaded"), icon: ic("alert"), disabled: true, title: LABELS_ERROR }];
  // (a mailbox that could not be reached said «אין תוויות עדיין» under «לא ניתן להתחבר לתיבה»: its labels were never asked)
  if (!LABELS_READ) return [];
  if (!LABELS.length) return [{ id: "labels-empty", label: L("אין תוויות עדיין", "No labels yet"), disabled: true }];
  return LABELS.slice().sort().map(name => ({
    id: "label:" + name,
    label: name,
    href: href("/label/" + enc(name)),
    tail: '<span class="dot n"></span>',
    onClick: e => { e.preventDefault(); goList({ label: name }); },
  }));
}

function renderSide() {
  const nav = mountSide(); if (!nav) return;
  nav.setBrand({ sub: ACCOUNT_LINE });
  nav.setItems("boxes", boxItems());
  nav.setItems("views", viewItems(), SYS_TAIL);
  nav.setItems("labels", labelItems(), 8);
  markActive();
}

/* ── the settings menu ── */
function setGear(open) {
  GEAR_OPEN = open;
  const menu = $("#gearMenu"); if (!menu) return;
  menu.classList.toggle("hidden", !open);
  const row = document.querySelector('#sideNav [data-bnv-id="settings"]');
  if (row) row.setAttribute("aria-expanded", String(open));
}
function renderGear() {
  if (!mountSide()) return;
  const menu = $("#gearMenu"); if (!menu) return;
  menu.innerHTML = `
    <a href="${esc(href('/organizer'))}" data-go="organizer" role="menuitem"><span class="ic">${ic('tag')}</span>
      <span><span>${L("חוקי תיוג", "Labeling rules")}</span><span class="sub">${L("מה מתויג אוטומטית, לפי אילו חוקים, באיזה סדר", "What is labeled automatically, by which rules, in what order")}</span></span></a>
    <a href="${esc(href('/settings'))}" data-go="settings" role="menuitem"><span class="ic">${ic('server')}</span>
      <span><span>${L("הגדרות תיבה", "Mailbox settings")}</span><span class="sub">${L("כתובות בחברה · דואר פרטי · חיבור חשבון", "Company addresses · private mail · connect an account")}</span></span></a>`;
  menu.querySelectorAll("[data-go]").forEach(a => a.onclick = async e => {
    e.preventDefault(); setGear(false);
    /* The row that opens this menu keeps the drawer open (`keepOpen`: the menu lives inside it), so a
       choice made here has to close it — on a phone the screen just chosen opened BEHIND the drawer. */
    if (NAV && NAV.isOpen()) NAV.close();
    if (a.dataset.go === "organizer") openOrganizer(true); else openSettings("", true);
  });
}

/* ── undo — act now, offer the REAL reversal for a few seconds. The offer is the office's notice with
   «ביטול» in it, and there is one offer at a time: a new action takes the place of the last one's. ── */
let UNDO_N = null;
function snack(text, undoFn) {
  if (UNDO_N) UNDO_N.remove();
  // (a reversal that fails is said by its own request — `jf` — so nothing is left to catch but the rejection)
  UNDO_N = binaTell(text, "ok", undoFn ? { ms: 7000, act: [L("ביטול", "Undo"), () => { Promise.resolve(undoFn()).catch(() => {}); }] } : 7000);
}

/* ── sidebar: the reader's own labels, flat (the rows are the component's) ── */
async function loadLabels() {
  try {
    LABELS = nonSys((await jf("api/labels", { silent: true })).labels || []).filter(n => !isMachineLabel(n));
    LABELS_ERROR = ""; LABELS_READ = true;
  } catch (e) {
    LABELS_ERROR = e.message || L("שגיאה", "Error");
  }
  renderSide();
}
/* ONE row is current, and which one it is has exactly three answers: a label, a view, or nothing
   while a search is what the list is showing. */
function markActive() {
  if (!NAV) return;
  const inList = SCREEN === "list" || SCREEN === "reader";
  NAV.setActive(!inList ? null
    : CURLABEL ? "label:" + CURLABEL
    : QUERY ? null
    : VIEW === "attention" ? "attention"
    : (VIEW || "inbox"));
}

/* ── message list ── */
function listQuery(limit, cursor) {
  return "api/messages?limit=" + limit
    + (VIEW ? "&view=" + enc(VIEW) : "")
    + (CURLABEL ? "&label=" + enc(CURLABEL) : "")
    + (QUERY ? "&q=" + enc(QUERY) : "")
    + (cursor ? "&before_uid=" + cursor : "")
    /* `tz` rides along only WITH a window: the calendar windows are cut in the reader's own day */
    + (WIN !== "all" ? "&win=" + WIN + "&tz=" + new Date().getTimezoneOffset() : "")
    + (TESTSHOW === null ? "" : "&test=" + (TESTSHOW ? "1" : "0"))
    /* the row's preview line (DGO-1507): the mail service reads the start of each text part in one
       FETCH per page and keeps it; a service that does not know the word answers without one */
    + "&snippets=1";
}
let LIST_SEQ = 0;
async function fetchPage(seq) {
  if (LOADING) return;
  LOADING = true;
  try {
    const d = await jf(listQuery(100, CURSOR), { silent: true });
    if (seq !== LIST_SEQ) return;               // an abandoned scope's page must not land
    MSGS.push(...d.messages);
    TOTAL = d.total ?? MSGS.length;
    HASMORE = !!d.has_more; CURSOR = d.next_cursor || 0;
    TESTTOTAL += d.test_total || 0; TESTHIDDEN = !!d.test_hidden;
  } finally { LOADING = false; }
}
function viewTitleHtml() {
  const sv = SYS_VIEWS.find(v => v.id === (VIEW || "inbox"));
  return CURLABEL ? `${ic("tag")} <bdi>${esc(CURLABEL)}</bdi>`
    : QUERY   ? `${ic("search")} ${L("חיפוש:", "Search:")} <bdi>${esc(QUERY)}</bdi>`
    : sv      ? `${ic(sv.icon)} ${esc(sv.he)}` : `${ic("inbox")} ${SYS_VIEWS[0].he}`;
}
let LIST_ERR = null;
async function loadList() {
  const seq = ++LIST_SEQ;
  $("#viewTitle").innerHTML = viewTitleHtml();
  markActive();
  MSGS = []; TOTAL = 0; HASMORE = false; CURSOR = 0; TESTTOTAL = 0; LIST_ERR = null;
  EXPTHREADS.clear(); SHOWCHIPS.clear();
  if (SCREEN === "list") $("#msgTable").innerHTML = `<div class="empty">${L("טוען…", "Loading…")}</div>`;
  $("#statusbar").textContent = L("טוען…", "Loading…");
  try {
    await fetchPage(seq);
    // pages can come back mostly test-filtered — keep pulling until the screen has content
    for (let i = 0; seq === LIST_SEQ && HASMORE && MSGS.length < 30 && i < 8; i++) await fetchPage(seq);
  } catch (e) {
    if (seq !== LIST_SEQ) return;
    LIST_ERR = e;
  }
  if (seq !== LIST_SEQ) return;
  renderList(); renderSide();
}
let DIGGING = false;
async function digMore(target = 25) {
  if (DIGGING || LIST_ERR) return;
  DIGGING = true;
  const seq = LIST_SEQ, start = MSGS.length;
  try {
    for (let i = 0; seq === LIST_SEQ && HASMORE && MSGS.length - start < target && i < 20; i++) {
      await fetchPage(seq);
      $("#statusbar").textContent = L(`טוען עוד… (${one(MSGS.length, "הודעה אחת", "הודעות")}, נסרקו עד ${num(TOTAL)})`,
                                      `Loading more… (${one(MSGS.length, "one message", "messages")}, scanned up to ${num(TOTAL)})`);
    }
  } catch (e) { /* the notice already carries the reason; the list keeps what it has */ }
  finally { DIGGING = false; }
  if (seq === LIST_SEQ) renderList();
}
$("#msgTable").addEventListener("scroll", () => {
  const el = $("#msgTable");
  if (!HASMORE || DIGGING) return;
  if (el.scrollTop + el.clientHeight < el.scrollHeight - 500) return;
  digMore();
});

const EXPTHREADS = new Set(), SHOWCHIPS = new Set();
function initials(name) {
  const t = String(name || '?').trim().replace(/^["']+/, '');
  return (t[0] || '?').toUpperCase();
}
function avatarColor(name) {
  // the office palette's line steps: they turn with the theme, so the initial written on them in the
  // surface's colour reads on a light ground and on a dark one
  const P = ['sky-d', 'olive-d', 'plum-d', 'lime-d', 'violet', 'muted'].map(n => `var(--${n})`);
  let h = 0; const t = String(name || '');
  for (let i = 0; i < t.length; i++) h = (h * 31 + t.charCodeAt(i)) >>> 0;
  return P[h % P.length];
}
/* Row: checkbox · star · important · avatar · sender · subject — preview · attachment · triage dot ·
   date, and on hover the date is REPLACED by the quick actions that the backend can actually perform.
   On a phone the same cells are a three-line grid (index.html, «THE PHONE ROW»). A message of OURS
   (a sent copy in the box) is «אני», and with no preview of its own says whom it went to — the
   office's own address as the sender read as a stranger's letter on his phone. */
function rowHtml(m, cls, threadKey, threadN) {
  const chips = nonSys(m.labels).filter(l => !isMachineLabel(l) && !TRIAGE_ALL_NAMES.has(l));
  const chipHtml = SHOWCHIPS.has(m.id)
    ? chips.map(l => `<span class="chip"><bdi>${esc(l)}</bdi></span>`).join("")
    : (chips.length ? `<span class="plusn" data-chips="${esc(m.id)}">+${chips.length}</span>` : "");
  const unread = isUnread(m);
  const triage = triageState(m);
  const mine = hasLbl(m, "SENT");
  const to = mine ? firstRecipient(m.to) : "";
  /* (in «נשלח» every row is ours, so the row names whom it went to — Gmail's «אל:»; elsewhere it is «אני») */
  const who = !mine ? fromName(m.from) : VIEW === "sent" && to ? L("אל: ", "To: ") + to : L("אני", "Me");
  const preview = m.snippet || (mine && to && VIEW !== "sent" ? L("אל: ", "To: ") + to : "");
  const snip = preview ? `<span class="gm-dash"> — </span><bdi class="gm-snip">${esc(preview)}</bdi>` : "";
  const picked = SELECTED.has(m.id);
  const rowBusy = BUSY_IDS.has(m.id);
  const av = picked ? `<span class="gm-av" data-pick="${esc(m.id)}" title="${W.unpick}">${ic("check")}</span>`
    : mine ? `<span class="gm-av me" data-pick="${esc(m.id)}" title="${W.pick}">${ic("send")}</span>`
    : `<span class="gm-av" data-pick="${esc(m.id)}" title="${W.pick}" style="background:${avatarColor(who)}">${esc(initials(who))}</span>`;
  const thx = threadN > 1
    ? `<span class="thx" data-th="${esc(threadKey)}" title="${L("הודעות בשיחה", "Messages in the conversation")}">${EXPTHREADS.has(threadKey) ? ic("chevron") : num(threadN)}</span>` : "";
  return `<div class="gm-row ${cls || ""} ${unread ? "unread" : ""} ${picked ? "sel" : ""} ${rowBusy ? "busy" : ""}"
               data-id="${esc(m.id)}" role="listitem" tabindex="0" aria-selected="${picked}" ${rowBusy ? 'aria-busy="true"' : ""}>
    <span class="gm-cb ${picked ? "on" : ""}" data-cb="${esc(m.id)}" role="checkbox"
          aria-checked="${picked}" aria-label="${W.pick}"></span>
    <button class="gm-star ${isStarred(m) ? "on" : ""}" data-star="${esc(m.id)}" type="button" aria-label="${W.star}" title="${W.star}">${ic("star")}</button>
    <button class="gm-imp ${isImportant(m) ? "on" : ""}" data-imp="${esc(m.id)}" type="button" aria-label="${W.imp}" title="${W.imp}">${ic("flag")}</button>
    ${av}
    <span class="gm-from"><bdi>${esc(who)}</bdi>${thx}</span>
    <span class="gm-main">
      <bdi class="gm-sub">${esc(m.subject || W.nosubj)}</bdi>${snip}
      ${chipHtml}
    </span>
    ${m.hasAttachment ? `<span class="gm-att" title="${L("קובץ מצורף", "Attachment")}">${ic("paperclip")}</span>` : `<span class="gm-att"></span>`}
    ${triage
      ? `<span class="gm-triage ${triage}" role="img" aria-label="${TRIAGE_TITLE[triage]}" title="${TRIAGE_TITLE[triage]}"></span>`
      : `<span class="gm-triage"></span>`}
    <span class="gm-when" title="${esc(fmtDate(m.date))}">${fmtShort(m.date)}</span>
    <span class="gm-acts">
      <button class="gm-act" data-act="archive" data-id="${esc(m.id)}" type="button" title="${W.archive}" aria-label="${W.archive}">${ic("archive")}</button>
      ${canReadState() ? `<button class="gm-act" data-act="read" data-id="${esc(m.id)}" type="button" title="${unread ? W.read : W.unread}" aria-label="${unread ? W.read : W.unread}">${ic(unread ? "mail-open" : "mail")}</button>` : ""}
    </span>
  </div>`;
}
function emptyText() {
  if (WIN !== "all") {
    const w = WINDOWS.find(x => x.id === WIN);
    return L(`אין הודעות בטווח „${w ? w.he : WIN}” · <a class="testline" data-win="all">הצג את הכל</a>`,
             `No messages in “${w ? w.he : WIN}” · <a class="testline" data-win="all">Show all</a>`);
  }
  if (QUERY) return L("לא נמצאו הודעות תואמות", "No matching messages");
  if (CURLABEL) return L("אין הודעות בתווית זו", "No messages with this label");
  const done = L("סיימת! אין דואר חדש", "All done! No new mail");
  return { "": done, inbox: done,
           attention: L("אין מסמכים שדורשים טיפול", "No documents need attention"),
           starred: L("לא סימנת הודעות בכוכב", "You have not starred any messages"),
           sent: L("לא נשלחו הודעות", "No messages were sent"), drafts: L("אין טיוטות", "No drafts"),
           important: L("אין הודעות שסומנו כחשובות", "No messages marked important"), spam: L("אין ספאם", "No spam"), trash: L("האשפה ריקה", "The trash is empty")
         }[VIEW] || L("אין הודעות", "No messages");
}
/* every scope is server-side; only rows an action just removed are hidden here until the next load */
function visibleMsgs() { return MSGS.filter(m => !HIDDEN.has(m.id)); }

function winSeg() {
  return `<span class="seg gm-win${WINBUSY ? " busy" : ""}" role="radiogroup" aria-label="${L("טווח זמן", "Time range")}">`
    + WINDOWS.map(w => `<button role="radio" type="button" aria-checked="${w.id === WIN}"`
        + ` class="${w.id === WIN ? "on" : ""}" data-win="${w.id}">${w.he}</button>`).join("")
    + `</span>`;
}
async function setWin(id) {
  if (id === WIN || WINBUSY) return;
  if (!WINDOWS.some(w => w.id === id)) return;
  WIN = id;
  try { localStorage.setItem(WIN_KEY, id); } catch (e) { /* storage disabled — the window still works */ }
  WINBUSY = true;
  renderList();
  try { await loadList(); } finally { WINBUSY = false; renderList(); }
}

let REFRESHING = false;
/* DELIVERY FAILURES ARE ONE ROW. In the inbox (and «כל הדואר"), with no search and no label, two or more
   of them are gathered into one row where the newest stands — «לא נמסרו · 2» in the palette's «failed» —
   and a tap opens them under it. A search for them, a label, any other view: each is its own row, as
   asked. Nothing is hidden: the row says how many, and the status line counts them with the rest. */
const BUNDLE_KEY = "bounces";
function bundlesOn() { return !QUERY && !CURLABEL && (!VIEW || VIEW === "inbox" || VIEW === "all"); }
function bundleHtml(items) {
  const head = items[0], open = EXPTHREADS.has(BUNDLE_KEY);
  const unread = items.some(isUnread);
  return `<div class="gm-row gm-bundle ${unread ? "unread" : ""}" data-bundle="${BUNDLE_KEY}" role="listitem" tabindex="0"
               aria-expanded="${open}" title="${open ? L("סגירה", "Close") : L("הצגת ההודעות שלא נמסרו", "Show the messages that were not delivered")}">
    <span class="gm-cb" aria-hidden="true"></span><span class="gm-star" aria-hidden="true"></span><span class="gm-imp" aria-hidden="true"></span>
    <span class="gm-av" aria-hidden="true">${ic("alert")}</span>
    <span class="gm-from"><bdi>${L("לא נמסרו", "Not delivered")}</bdi><span class="gm-n">${num(items.length)}</span></span>
    <span class="gm-main"><bdi class="gm-sub">${L(one(items.length, "הודעה אחת חזרה לשולח", "הודעות חזרו לשולח"), one(items.length, "one message returned to sender", "messages returned to sender"))}</bdi><span class="gm-dash"> — </span><bdi class="gm-snip">${esc(fromName(head.from))}</bdi></span>
    <span class="gm-att"></span><span class="gm-triage"></span>
    <span class="gm-when" title="${esc(fmtDate(head.date))}">${fmtShort(head.date)}</span>
    <span class="gm-chev" aria-hidden="true">${ic("chevron")}</span>
  </div>`;
}
function renderList() {
  if (SCREEN !== "list") return;
  const order = [], byThread = new Map();
  const vis = visibleMsgs();
  const bounces = bundlesOn() ? vis.filter(isBounce) : [];
  const bundled = bounces.length >= 2 ? new Set(bounces.map(m => m.id)) : new Set();
  for (const m of vis) {
    if (bundled.has(m.id)) {
      if (!byThread.has(BUNDLE_KEY)) { byThread.set(BUNDLE_KEY, []); order.push(BUNDLE_KEY); }
      byThread.get(BUNDLE_KEY).push(m);
      continue;
    }
    const k = m.threadId || m.id;
    if (byThread.has(k)) byThread.get(k).push(m);
    else { byThread.set(k, [m]); order.push(k); }
  }
  let html = "", lastDay = null;
  for (const k of order) {
    const items = byThread.get(k), head = items[0];
    const day = dayKey(head.date);
    if (day !== lastDay) { html += `<div class="gm-day">${day}</div>`; lastDay = day; }
    if (k === BUNDLE_KEY) {
      html += bundleHtml(items);
      if (EXPTHREADS.has(BUNDLE_KEY)) for (const b of items) html += rowHtml(b, "subrow inbundle");
      continue;
    }
    html += rowHtml(head, "", k, items.length);
    if (items.length > 1 && EXPTHREADS.has(k))
      for (const sub of items.slice(1)) html += rowHtml(sub, "subrow");
  }
  const nSel = SELECTED.size;
  const shown = visibleMsgs().length;
  const selMenu = SELMENU ? `<div class="gm-selmenu" role="menu">
      ${[["all", L("הכל", "All")], ["none", L("כלום", "None")], ...(canReadState() ? [["read", L("נקראו", "Read")], ["unread", L("לא נקראו", "Unread")]] : []),
         ["starred", L("מסומנים בכוכב", "Starred")], ["unstarred", L("ללא כוכב", "Unstarred")]]
        .map(([k, t]) => `<button data-sel="${k}" type="button" role="menuitem">${t}</button>`).join("")}
    </div>` : "";
  /* the window and the refresh stay visible during a bulk selection — a selection is not a mode */
  const toolbar = `<div class="gm-tools">
      <span class="gm-selwrap">
        <span class="gm-cb ${nSel ? (nSel === shown ? "on" : "some") : ""}" id="gmAll"
              role="checkbox" aria-checked="${nSel > 0}" aria-label="${L("בחירת הכל", "Select all")}"></span>
        <button class="gm-caret" id="gmAllCaret" type="button" aria-haspopup="menu" aria-expanded="${SELMENU}" aria-label="${L("אפשרויות בחירה", "Selection options")}">${ic("chevron")}</button>
        ${selMenu}
      </span>
      ${nSel ? `<span class="gm-selinfo">${L(nSel === 1 ? "נבחרה" : "נבחרו", "Selected")} ${num(nSel)}</span>
           <span class="gm-bulk">
           <button class="gm-tbtn" data-bulk="archive" type="button" title="${W.archive}">${ic("archive")}<span class="tl">${L("ארכיון", "Archive")}</span></button>
           ${canReadState() ? `<button class="gm-tbtn" data-bulk="read" type="button" title="${W.read}">${ic("mail-open")}<span class="tl">${W.read}</span></button>
           <button class="gm-tbtn" data-bulk="unread" type="button" title="${W.unread}">${ic("mail")}<span class="tl">${W.unread}</span></button>` : ""}
           <button class="gm-tbtn" data-bulk="clear" type="button" title="${W.unpick}">${ic("x")}<span class="tl">${W.unpick}</span></button></span>` : ""}
      <button class="gm-tbtn" id="gmRefresh" type="button" title="${L("רענון", "Refresh")}" aria-label="${L("רענון", "Refresh")}" ${REFRESHING ? 'disabled aria-busy="true"' : ""}>${ic("refresh")}</button>
      <button class="gm-tbtn" id="gmDensity" type="button" title="${L("צפיפות התצוגה", "Display density")}" aria-label="${L("צפיפות התצוגה", "Display density")}">${ic("menu")}</button>
      ${winSeg()}
      <span class="gm-count">${shown ? `${num(shown)} ${L("מתוך", "of")} ${num(TOTAL)}` : ""}</span>
    </div>`;
  const convs = order.filter(k => k !== BUNDLE_KEY).length + (byThread.get(BUNDLE_KEY) || []).length;
  const status = LIST_ERR ? "" :
    (TOTAL > shown ? L(`מציג ${num(shown)} מתוך ${num(TOTAL)}`, `Showing ${num(shown)} of ${num(TOTAL)}`) : L(one(shown, "הודעה אחת", "הודעות"), one(shown, "one message", "messages")))
    + (convs !== shown ? ` · ${L(one(convs, "שיחה אחת", "שיחות"), one(convs, "one conversation", "conversations"))}` : "")
    + (HASMORE ? ` · <a class="testline" data-foot="more" role="button" tabindex="0">${L("טען עוד", "Load more")}</a>` : "")
    + (TESTTOTAL
      ? ` · <a class="testline" data-foot="test" role="button" tabindex="0">${TESTHIDDEN ? L(`דואר בדיקה מוסתר (${num(TESTTOTAL)}) — הצג`, `Test mail hidden (${num(TESTTOTAL)}) — show`) : L(`הסתר דואר בדיקה (${num(TESTTOTAL)})`, `Hide test mail (${num(TESTTOTAL)})`)}</a>` : "");
  let body;
  if (LIST_ERR) {
    body = `<div class="failbox">${ic("alert")}<b>${L("לא ניתן לטעון את ההודעות", "The messages could not be loaded")}</b>
      <span class="why"><bdi>${esc(LIST_ERR.message)}</bdi>${LIST_ERR.detail ? ` · <bdi>${esc(LIST_ERR.detail)}</bdi>` : ""}</span>
      <button class="btn" id="listRetry" type="button">${ic("refresh")} ${L("נסה שוב", "Try again")}</button></div>`;
  } else {
    /* (a phone has no status bar under the list: its words are the list's last row) */
    body = order.length ? `<div class="gm-list" role="list">${html}</div><div class="gm-foot">${status}</div>`
      : `<div class="empty">${emptyText()}</div>`;
  }
  $("#msgTable").innerHTML = toolbar + body;
  $("#msgTable").classList.toggle("selecting", nSel > 0);
  const retry = $("#listRetry"); if (retry) retry.onclick = () => busy(retry, refreshView);
  $("#statusbar").innerHTML = status;
  syncTopTools();
  reportWidget();
}
/* the status line's two links, wherever they are drawn (the bar on a wide screen, the list's end on a phone) */
function footAct(e) {
  const a = e.target.closest("[data-foot]");
  if (!a || (e.type === "keydown" && e.key !== "Enter" && e.key !== " ")) return false;
  e.preventDefault();
  if (a.dataset.foot === "more") digMore();
  else if (a.dataset.foot === "test") { TESTSHOW = TESTHIDDEN; loadList(); }
  return true;
}
$("#statusbar").addEventListener("click", footAct);
$("#statusbar").addEventListener("keydown", footAct);
/* The phone's top-bar tools mirror the list's: the window as a select, the refresh with its busy state. */
function syncTopTools() {
  const sel = $("#winSel");
  if (sel) {
    if (!sel.options.length) sel.innerHTML = WINDOWS.map(w => `<option value="${w.id}">${w.he}</option>`).join("");
    sel.value = WIN;
    sel.closest(".top-win").classList.toggle("busy", WINBUSY);
  }
  const rb = $("#topRefresh");
  if (rb) {
    if (!rb.firstChild) rb.innerHTML = ic("refresh");
    rb.disabled = REFRESHING;
    if (REFRESHING) rb.setAttribute("aria-busy", "true"); else rb.removeAttribute("aria-busy");
  }
}
$("#winSel").addEventListener("change", e => setWin(e.target.value));
$("#topRefresh").addEventListener("click", () => refreshView());
/* The console's desktop mode draws a window pushed far to the side as a small widget; this is what
   that widget says about the list on screen. A label only — no action — and nothing if not embedded. */
function reportWidget() {
  if (!EMBEDDED) return;
  const n = visibleMsgs().filter(isUnread).length;
  try { window.parent.postMessage({ type: "bina:widget", label: n ? L(one(n, "1 לא נקראה", "לא נקראו"), one(n, "1 unread", "unread")) : L("אין חדשות", "Nothing new") }, location.origin); }   // (it said «1 לא נקראו»; the words the notifications' widget says, which has no room for «אחת»)
  catch (e) { /* opaque parent — nothing to report */ }
}
function toggleSet(set, id) { set.has(id) ? set.delete(id) : set.add(id); }

/* ── marks: the ONE path every state change takes ─────────────────────────────────────────────
   Optimistic paint, then the request, then either the undo offer (a real inverse request) or the
   revert. `leavesScope` says whether the message no longer belongs to the list being shown (archive
   from the inbox, unstar in the starred view) — then the row is hidden until the next load. */
const MARK_LABEL = { starred: "STARRED", important: "IMPORTANT", unread: "UNREAD", archived: "INBOX" };
function setLocalLabel(m, label, present) {
  m.labels = (m.labels || []).filter(l => canonLbl(l) !== label);
  if (present) m.labels.push(label);
}
function leavesScope(mark, on) {
  const scope = CURLABEL || QUERY ? "" : (VIEW || "inbox");
  return (scope === "inbox" && mark === "archived" && on)
      || (scope === "starred" && mark === "starred" && !on)
      || (scope === "important" && mark === "important" && !on);
}
// what was done, for one message and for many — in the office's language (English says it once: «archived»)
const MARK_TEXT = {
  "archived:on": L(["הועברה לארכיון", "הועברו לארכיון"], ["archived", "archived"]), "archived:off": L(["הוחזרה לדואר הנכנס", "הוחזרו לדואר הנכנס"], ["moved back to the inbox", "moved back to the inbox"]),
  "unread:off": L(["סומנה כנקראה", "סומנו כנקראו"], ["marked as read", "marked as read"]), "unread:on": L(["סומנה כלא נקראה", "סומנו כלא נקראו"], ["marked as unread", "marked as unread"]),
  "starred:on": L(["סומנה בכוכב", "סומנו בכוכב"], ["starred", "starred"]), "starred:off": L(["הכוכב הוסר", "הכוכב הוסר"], ["unstarred", "unstarred"]),
  "important:on": L(["סומנה כחשובה", "סומנו כחשובות"], ["marked important", "marked important"]), "important:off": L(["סימון החשיבות הוסר", "סימון החשיבות הוסר"], ["no longer marked important", "no longer marked important"]),
};
async function applyMark(ids, mark, on, o) {
  o = o || {};
  ids = ids.filter(id => !BUSY_IDS.has(id));
  if (!ids.length) return false;
  const label = MARK_LABEL[mark];
  const present = mark === "archived" ? !on : on;
  const prev = ids.map(id => { const m = MSGS.find(x => x.id === id); return { id, labels: m ? (m.labels || []).slice() : null, hidden: HIDDEN.has(id) }; });
  for (const id of ids) {
    const m = MSGS.find(x => x.id === id);
    if (m) setLocalLabel(m, label, present);
    const cached = MSGCACHE.get(id); if (cached) setLocalLabel(cached, label, present);
    if (leavesScope(mark, on)) HIDDEN.add(id); else if (leavesScope(mark, !on)) HIDDEN.delete(id);
    SELECTED.delete(id); BUSY_IDS.add(id);
  }
  renderList(); if (SCREEN === "reader" && ids.includes(OPEN)) renderReadBar(MSGCACHE.get(OPEN) || MSGS.find(x => x.id === OPEN) || { id: OPEN, labels: [] });
  try {
    await jf("api/mark", post({ ids, mark, on }));
  } catch (e) {
    for (const p of prev) {
      const m = MSGS.find(x => x.id === p.id);
      if (m && p.labels) m.labels = p.labels;
      const cached = MSGCACHE.get(p.id); if (cached && p.labels) cached.labels = p.labels.slice();
      if (p.hidden) HIDDEN.add(p.id); else HIDDEN.delete(p.id);
    }
    ids.forEach(id => BUSY_IDS.delete(id));
    renderList(); if (SCREEN === "reader") renderReadBar(MSGCACHE.get(OPEN) || { id: OPEN, labels: [] });
    return false;
  }
  ids.forEach(id => BUSY_IDS.delete(id));
  renderList();
  if (!o.quiet) {
    const t = MARK_TEXT[mark + ":" + (on ? "on" : "off")] || L(["בוצע", "בוצע"], ["done", "done"]);
    const text = ids.length === 1 ? L("ההודעה ", "The message was ") + t[0] : L(`${ids.length} הודעות ${t[1]}`, `${ids.length} messages were ${t[1]}`);
    snack(text, () => applyMark(ids, mark, !on, { quiet: true }));
  }
  return true;
}

$("#msgTable").addEventListener("click", e => {
  if (Date.now() < SUPPRESS_UNTIL) { SUPPRESS_UNTIL = 0; e.preventDefault(); return; }   // the click that ends a long-press or a swipe
  if (footAct(e)) return;
  const pn = e.target.closest(".plusn");
  if (pn) { SHOWCHIPS.add(pn.dataset.chips); renderList(); return; }
  const th = e.target.closest(".thx");
  if (th) { EXPTHREADS.has(th.dataset.th) ? EXPTHREADS.delete(th.dataset.th) : EXPTHREADS.add(th.dataset.th); renderList(); return; }
  const bundle = e.target.closest("[data-bundle]");
  if (bundle) { toggleSet(EXPTHREADS, bundle.dataset.bundle); renderList(); return; }
  /* the avatar is the row's checkbox (Gmail's): a tap on it picks the row, and while anything is
     picked a tap anywhere on a row picks or drops it instead of opening it */
  const pick = e.target.closest("[data-pick]");
  const pickRow = e.target.closest(".gm-row[data-id]");
  if (pick || (SELECTED.size && NARROW() && pickRow && !e.target.closest(".gm-star,.gm-imp,.gm-act,.gm-cb"))) {
    toggleSet(SELECTED, pick ? pick.dataset.pick : pickRow.dataset.id); renderList(); return;
  }

  const star = e.target.closest("[data-star]");
  if (star) { const m = MSGS.find(x => x.id === star.dataset.star); if (m) applyMark([m.id], "starred", !isStarred(m)); return; }
  const imp = e.target.closest("[data-imp]");
  if (imp) { const m = MSGS.find(x => x.id === imp.dataset.imp); if (m) applyMark([m.id], "important", !isImportant(m)); return; }
  const cb = e.target.closest("[data-cb]");
  if (cb) { toggleSet(SELECTED, cb.dataset.cb); renderList(); return; }

  const act = e.target.closest(".gm-act");
  if (act) {
    const id = act.dataset.id, m = MSGS.find(x => x.id === id);
    if (!m) return;
    if (act.dataset.act === "archive") applyMark([id], "archived", true);
    else if (act.dataset.act === "read") applyMark([id], "unread", !isUnread(m));
    return;
  }

  const all = e.target.closest("#gmAll");
  if (all) {
    const vis = visibleMsgs();
    /* (on a phone the box is in the selection's own bar, so something is always picked there: it fills
       the selection, and clears it only once everything is picked; a wide screen clears a partial one) */
    if (SELECTED.size && (!NARROW() || SELECTED.size >= vis.length)) SELECTED.clear(); else vis.forEach(m => SELECTED.add(m.id));
    SELMENU = false; renderList(); return;
  }
  if (e.target.closest("#gmAllCaret")) { SELMENU = !SELMENU; renderList(); return; }
  const sel = e.target.closest("[data-sel]");
  if (sel) {
    const vis = visibleMsgs(), k = sel.dataset.sel;
    const pred = { all: () => true, none: () => false,
                   read: m => !isUnread(m), unread: isUnread,
                   starred: isStarred, unstarred: m => !isStarred(m) }[k];
    SELECTED.clear();
    vis.filter(pred).forEach(m => SELECTED.add(m.id));
    SELMENU = false; renderList(); return;
  }

  const bulk = e.target.closest("[data-bulk]");
  if (bulk) {
    const ids = Array.from(SELECTED), k = bulk.dataset.bulk;
    if (k === "clear") { SELECTED.clear(); renderList(); return; }
    if (k === "read")    applyMark(ids, "unread", false);
    if (k === "unread")  applyMark(ids, "unread", true);
    if (k === "archive") applyMark(ids, "archived", true);
    return;
  }
  const winBtn = e.target.closest("[data-win]");
  if (winBtn) { setWin(winBtn.dataset.win); return; }
  if (e.target.closest("#gmRefresh")) { refreshView(); return; }
  if (e.target.closest("#gmDensity")) {
    DENSITY = DENSITY === "cozy" ? "compact" : DENSITY === "compact" ? "comfortable" : "cozy";
    document.body.dataset.density = DENSITY;
    binaTell({ comfortable: L("צפיפות: נוחה", "Density: comfortable"), cozy: L("צפיפות: רגילה", "Density: regular"), compact: L("צפיפות: צפופה", "Density: compact") }[DENSITY]);
    renderList(); return;
  }

  const row = e.target.closest(".gm-row[data-id]");
  if (row) openMessage(row.dataset.id);
});
$("#msgTable").addEventListener("keydown", e => {
  if (footAct(e)) return;
  if (e.key !== "Enter") return;
  const bundle = e.target.closest("[data-bundle]");
  if (bundle) { toggleSet(EXPTHREADS, bundle.dataset.bundle); renderList(); return; }
  const row = e.target.closest(".gm-row[data-id]");
  if (row) openMessage(row.dataset.id);
});

/* ── a finger on a row (DGO-1507): a long press picks it, a sideways swipe archives it ───────────
   Gmail's two gestures, on touch only (a mouse has the hover actions and the checkbox). The swipe
   engages only once the finger has gone clearly sideways (12 px, and 1.4× more than down), so the
   list still scrolls under a thumb; the row's `touch-action:pan-y` hands vertical moves to the page.
   Past a third of the row the archive is the same request as the button's, with its undo; short of
   that the row springs back. A long press is 480 ms without moving. Both swallow the click that ends
   them. In a view where archiving does not remove a row (the archive itself) the swipe is not offered. */
const NARROW = () => window.matchMedia("(max-width:820px)").matches;
/* The click a browser may send when the finger lifts is not a tap: it is swallowed — only within a
   moment of that lift, because after a long press a browser may send no click at all, and a flag left
   standing ate the next real tap (the selection bar's «×», found by the mock, 2026-11-09). */
let SUPPRESS_UNTIL = 0;
const SWIPE = { row: null, id: "", x: 0, y: 0, dx: 0, on: false, pressed: false, timer: 0, pointer: -1 };
function swipeReset(row) {
  if (!row) return;
  row.classList.remove("swiping");
  row.style.removeProperty("--dx");
  const bg = row.querySelector(".gm-swipe-bg"); if (bg) bg.remove();
}
/* only where an archive takes the row out of the list being shown (the inbox) — anywhere else the row
   would slide away and come straight back */
function swipeAllowed() { return leavesScope("archived", true); }
$("#msgTable").addEventListener("pointerdown", e => {
  /* a phone's gesture: its row is the grid that gives the swipe its layer and the page its pan (≤820) */
  if (e.pointerType === "mouse" || !e.isPrimary || !NARROW()) return;
  const row = e.target.closest(".gm-row[data-id]");
  if (!row || row.classList.contains("busy") || e.target.closest(".gm-star,[data-pick]")) return;
  clearTimeout(SWIPE.timer);
  Object.assign(SWIPE, { row, id: row.dataset.id, x: e.clientX, y: e.clientY, dx: 0, on: false, pressed: false, pointer: e.pointerId });
  SWIPE.timer = setTimeout(() => {
    if (!SWIPE.row || SWIPE.on) return;
    try { if (navigator.vibrate) navigator.vibrate(12); } catch (err) { /* no vibration here */ }
    SWIPE.pressed = true;
    SUPPRESS_UNTIL = Date.now() + 10000;     // held: whatever click the lift brings is not a tap (the lift shortens this)
    toggleSet(SELECTED, SWIPE.id); SWIPE.row = null; renderList();
  }, 480);
}, { passive: true });
$("#msgTable").addEventListener("pointermove", e => {
  const s = SWIPE;
  if (!s.row || e.pointerId !== s.pointer) return;
  const dx = e.clientX - s.x, dy = e.clientY - s.y;
  if (!s.on) {
    if (Math.abs(dx) > 8 || Math.abs(dy) > 8) clearTimeout(s.timer);
    if (Math.abs(dx) < 12 || Math.abs(dx) < Math.abs(dy) * 1.4 || SELECTED.size || !swipeAllowed()) {
      if (Math.abs(dy) > 12) s.row = null;            // a scroll: this finger is the page's
      return;
    }
    s.on = true;
    s.row.classList.add("swiping");
    s.row.insertAdjacentHTML("afterbegin", `<span class="gm-swipe-bg" aria-hidden="true">${ic("archive")} ${L("ארכיון", "Archive")}</span>`);
  }
  s.dx = dx;
  s.row.style.setProperty("--dx", dx + "px");
  /* the action's mark sits on the side the row uncovers */
  const bg = s.row.querySelector(".gm-swipe-bg");
  if (bg) bg.classList.toggle("end", (dx < 0) === (document.dir !== "rtl"));
}, { passive: true });
function swipeEnd(e) {
  const s = SWIPE;
  if (e && e.pointerId !== s.pointer) return;     // (another finger's lift ends nothing of this one's)
  clearTimeout(s.timer);
  if (s.pressed) { s.pressed = false; SUPPRESS_UNTIL = Date.now() + 450; return; }   // the long press's lift
  if (!s.row) return;
  const row = s.row, id = s.id, dx = s.dx, was = s.on;
  s.row = null; s.on = false;
  if (!was) return;
  SUPPRESS_UNTIL = Date.now() + 450;
  if (e && e.type === "pointerup" && Math.abs(dx) > row.offsetWidth / 3) {
    row.classList.add("swiped");
    row.style.setProperty("--dx", (dx > 0 ? 1 : -1) * row.offsetWidth + "px");
    setTimeout(() => applyMark([id], "archived", true), 160);
    return;
  }
  row.classList.add("swiped");
  row.style.setProperty("--dx", "0px");
  setTimeout(() => { row.classList.remove("swiped"); swipeReset(row); }, 190);
}
/* (on the document: a long press re-draws the list under the finger, and the lift may reach no row) */
document.addEventListener("pointerup", swipeEnd);
document.addEventListener("pointercancel", swipeEnd);
/* (the press-and-hold menu of the browser itself would cover the row a long press picks) */
$("#msgTable").addEventListener("contextmenu", e => { if (e.target.closest(".gm-row[data-id]") && NARROW()) e.preventDefault(); });

async function refreshView() {
  if (REFRESHING) return;
  REFRESHING = true; renderList();
  try { await loadList(); } finally { REFRESHING = false; renderList(); }
  renderSide();
}

/* ── reader ──────────────────────────────────────────────────────────────────────────────────── */
let OPEN_SEQ = 0;
function readerState(kind, text, retry) {
  const st = $("#rState");
  if (!kind) { st.classList.add("hidden"); $("#rContent").classList.remove("hidden"); return; }
  $("#rContent").classList.add("hidden");
  st.className = "rp-state" + (kind === "err" ? " err" : "");
  st.innerHTML = kind === "loading"
    ? `<div class="skel"><div style="width:52%"></div><div style="width:34%"></div><div style="width:88%"></div><div style="width:76%"></div><div style="width:81%"></div></div><span>${L("טוען הודעה…", "Loading the message…")}</span>`
    : `${ic("alert")}<b>${L("לא ניתן לטעון את ההודעה", "The message could not be loaded")}</b><span class="why"><bdi>${esc(text)}</bdi></span>
       <button class="btn" id="rRetry" type="button">${ic("refresh")} ${L("נסה שוב", "Try again")}</button>`;
  st.classList.remove("hidden");
  const b = $("#rRetry"); if (b && retry) b.onclick = () => busy(b, retry);
}
async function fetchMessage(id, silent) {
  const cached = MSGCACHE.get(id);
  if (cached) return cached;
  const m = await jf("api/message/" + enc(id), { silent: !!silent });
  cacheSet(id, m);
  return m;
}
async function openMessage(id, push = true) {
  OPEN = id;
  showScreen("reader");
  if (push) nav();
  const seq = ++OPEN_SEQ;
  const listRow = MSGS.find(x => x.id === id);
  renderReadBar(listRow || { id, labels: [] });
  $("#rSubject").innerHTML = listRow ? `<bdi>${esc(listRow.subject || W.nosubj)}</bdi>` : "";
  let m = MSGCACHE.get(id);
  if (!m) {
    readerState("loading");
    try { m = await fetchMessage(id, true); }
    catch (e) { if (seq !== OPEN_SEQ) return; readerState("err", e.detail ? `${e.message} · ${e.detail}` : e.message, () => openMessage(id, false)); return; }
  }
  if (seq !== OPEN_SEQ) return;
  readerState(null);
  renderMessage(m, seq);
}
function renderMessage(m, seq) {
  $("#rSubject").innerHTML = `<bdi>${esc(m.subject || W.nosubj)}</bdi>`;
  $("#rMeta").innerHTML =
    `<div>${L("מאת:", "From:")} <b><bdi>${esc(m.from || "")}</bdi></b></div>` +
    `<div>${L("אל:", "To:")} <bdi>${esc(m.to || "")}</bdi> · ${esc(fmtDate(m.date))}</div>`;
  renderReadBar(m);
  renderTags(m);
  const doc = $("#rDoc"); doc.className = "rp-doc hidden";
  jf("api/doc-context/" + enc(m.id), { silent: true })
    .then(d => { if (seq === OPEN_SEQ) renderDocPanel(d); })
    .catch(e => { if (seq === OPEN_SEQ) renderDocPanel({ found: 0, docs: [], unavailable: true, error: e.message }); });
  const body = $("#rBody");
  if (m.body_html) {
    body.innerHTML = "";
    const f = document.createElement("iframe");
    f.sandbox = ""; f.srcdoc = m.body_html; f.title = L("תוכן ההודעה", "The message's content");
    body.appendChild(f);
  } else {
    body.innerHTML = `<pre>${esc(m.body_text || "")}</pre>`;
  }
  $("#rAtts").innerHTML = attCards(m, m.id);
  renderThread(m, seq);
  $("#rReply").innerHTML =
    `<button data-r="reply" type="button">${ic("reply")} ${L("השב", "Reply")}</button>
     <button data-r="replyall" type="button">${ic("reply-all")} ${L("השב לכולם", "Reply all")}</button>
     <button data-r="forward" type="button">${ic("forward")} ${L("העבר", "Forward")}</button>
     <button data-r="print" type="button">${ic("print")} ${L("הדפס", "Print")}</button>`;
  $("#rReply").querySelectorAll("[data-r]").forEach(b => b.onclick = () => readAction(b.dataset.r, b));
  $("#rScroll").scrollTop = 0;
  /* the message the reader is likeliest to open next is already on its way — after this one has
     painted, sequentially, so the prefetch never competes with the open on the mailbox's one lock */
  if (listRowIndex(m.id) !== -1) setTimeout(() => prefetchNeighbours(m.id), 150);
  /* opening a message is reading it — a real write, where the backend can take it */
  if (canReadState() && isUnread(m)) applyMark([m.id], "unread", false, { quiet: true });
}
const listRowIndex = id => visibleMsgs().findIndex(x => x.id === id);
let PREFETCH_CHAIN = Promise.resolve();
function prefetchNeighbours(id) {
  const vis = visibleMsgs(), at = vis.findIndex(x => x.id === id);
  if (at === -1) return;
  for (const n of [vis[at + 1], vis[at - 1]]) {
    if (!n || MSGCACHE.has(n.id)) continue;
    PREFETCH_CHAIN = PREFETCH_CHAIN.then(() => MSGCACHE.has(n.id) ? null : fetchMessage(n.id, true)).catch(() => {});
  }
}
/* Bar state depends on the message: the ← always goes back, the actions act on THIS message, and
   ‹ › walk the same list the user was reading. RTL: "previous" sits on the right and points right. */
function renderReadBar(m) {
  const vis = visibleMsgs(), at = vis.findIndex(x => x.id === m.id);
  $("#rClose").innerHTML = ic("back");
  $("#rPos").textContent = at === -1 ? "" : `${num(at + 1)} ${L("מתוך", "of")} ${num(vis.length)}`;
  const b = (k, icon, title, cls) => `<button class="gm-act ${cls || ""}" data-r="${k}" type="button" title="${title}" aria-label="${title}">${ic(icon)}</button>`;
  $("#rActs").innerHTML =
    b("archive", "archive", W.archive)
    + (canReadState() ? b("unread", "mail", W.unread) : "")
    + b("star", "star", isStarred(m) ? L("הסרת הכוכב", "Unstar") : W.star, isStarred(m) ? "on" : "")
    + b("print", "print", L("הדפסה", "Print"));
  $("#rActs").querySelectorAll("[data-r]").forEach(x => x.onclick = () => readAction(x.dataset.r, x));
  const prev = $("#rPrev"), next = $("#rNext");
  prev.innerHTML = ic("back"); next.innerHTML = ic("prev");
  prev.disabled = at <= 0; next.disabled = at === -1 || at >= vis.length - 1;
  prev.onclick = () => readAction("prev"); next.onclick = () => readAction("next");
}
async function readAction(k, btn) {
  const id = OPEN; if (!id) return;
  const vis = visibleMsgs(), at = vis.findIndex(x => x.id === id);
  if (k === "prev" && vis[at - 1]) return openMessage(vis[at - 1].id);
  if (k === "next" && vis[at + 1]) return openMessage(vis[at + 1].id);
  const m = MSGCACHE.get(id) || vis[at] || { id, labels: [] };
  if (k === "star") return busy(btn, () => applyMark([id], "starred", !isStarred(m)));
  if (k === "print") return printMessage(MSGCACHE.get(id));
  if (k === "reply" || k === "replyall" || k === "forward") return busy(btn, () => composeFrom(k));
  if (k === "unread") {
    /* mark unread and go back: a message you just marked unread is one you are done with */
    const ok = await busy(btn, () => applyMark([id], "unread", true));
    if (ok) closeReader();
    return;
  }
  if (k === "archive") {
    const ok = await busy(btn, () => applyMark([id], "archived", true));
    if (ok) closeReader();
  }
}
/* Print = a real print of the open message: a fresh window with only the headers and the body
   (scripts and remote content locked out by its own CSP), then the browser's print dialog. When
   the window is blocked, the page prints itself with the print stylesheet instead. */
function printMessage(m) {
  if (!m) return binaTell(L("ההודעה עדיין לא נטענה", "The message has not loaded yet"), "warn");
  let w = null;
  try { w = window.open("about:blank", "_blank", "width=900,height=720"); } catch (e) { w = null; }
  if (!w) { window.print(); return; }
  const html = m.body_html
    ? (String(m.body_html).match(/<body[^>]*>([\s\S]*)<\/body>/i) || [null, m.body_html])[1].replace(/<script[\s\S]*?<\/script>/gi, "")
    : `<pre style="white-space:pre-wrap;font:inherit">${esc(m.body_text || "")}</pre>`;
  const csp = "default-src 'none'; style-src 'unsafe-inline'; img-src data: https: http:; font-src data:";
  const atts = (m.attachments || []).map(a => esc(a.filename || "")).filter(Boolean).join(" · ");
  const doc = `<!doctype html><html lang="${L("he", "en")}" dir="${L("rtl", "ltr")}"><head><meta charset="utf-8">
    <meta http-equiv="Content-Security-Policy" content="${csp}"><title>${esc(m.subject || L("הודעה", "Message"))}</title>
    <style>body{font:14px/1.6 "Segoe UI",system-ui,"Noto Sans Hebrew",Arial,sans-serif;color:#000;margin:24px}
      h1{font-size:19px;margin:0 0 8px}.h{color:#444;font-size:12.5px;border-bottom:1px solid #ccc;padding-bottom:10px;margin-bottom:14px}
      .h div{margin:2px 0}img{max-width:100%;height:auto}table{max-width:100%}</style></head>
    <body><h1><bdi>${esc(m.subject || W.nosubj)}</bdi></h1>
    <div class="h"><div>${L("מאת:", "From:")} <bdi>${esc(m.from || "")}</bdi></div><div>${L("אל:", "To:")} <bdi>${esc(m.to || "")}</bdi></div>
    <div>${L("תאריך:", "Date:")} ${esc(m.date || "")}</div>${atts ? `<div>${L("קבצים מצורפים:", "Attachments:")} ${atts}</div>` : ""}</div>
    <div dir="auto">${html}</div></body></html>`;
  try {
    w.document.open(); w.document.write(doc); w.document.close();
    w.focus();
    setTimeout(() => { try { w.print(); } catch (e) { /* the window is open — the user can print it */ } }, 350);
  } catch (e) { fail(L("ההדפסה נכשלה", "Printing failed"), e.message); }
}
async function composeFrom(kind) {
  if (!OPEN) return;
  let m;
  try { m = await fetchMessage(OPEN); } catch (e) { return; }
  const subj = m.subject || "";
  const plain = m.body_text != null && m.body_text !== "" ? m.body_text
    : (() => { const d = document.createElement("div"); d.innerHTML = m.body_html || ""; return d.textContent || ""; })();
  const when = String(m.date || "").replace("T", " ").slice(0, 16);
  if (kind === "forward") {
    compose({ to: "", subject: /^fwd:/i.test(subj) ? subj : "Fwd: " + subj,
      body: L(`\n\n---------- הודעה שהועברה ----------\nמאת: ${m.from || ""}\nתאריך: ${when}\n` +
              `אל: ${m.to || ""}\nנושא: ${subj}\n\n${plain}`,
              `\n\n---------- Forwarded message ----------\nFrom: ${m.from || ""}\nDate: ${when}\n` +
              `To: ${m.to || ""}\nSubject: ${subj}\n\n${plain}`) });
    return;
  }
  let to = addrOf(m.from);
  if (kind === "replyall" && m.to && addrOf(m.to) !== to) to += ", " + m.to;
  compose({ to, subject: /^re:/i.test(subj) ? subj : "Re: " + subj,
    body: L(`\n\nבתאריך ${when}, ${fromName(m.from)} כתב/ה:\n`, `\n\nOn ${when}, ${fromName(m.from)} wrote:\n`) +
          plain.split("\n").map(l => "> " + l).join("\n") });
}

/* ── attachments: cards, type first, size second ── */
const ATT_KIND = m => {
  m = String(m || "");
  // a kind's colour is a NAME in the office's palette (the same five the drive's file icons use)
  if (m === "application/pdf" || /\.pdf$/i.test(m)) return ["pdf", "var(--red)", "PDF"];
  if (/^image\//.test(m)) return ["img", "var(--blue)", L("תמונה", "Image")];
  if (/spreadsheet|excel|csv/.test(m)) return ["sheet", "var(--accent-d)", L("גיליון", "Spreadsheet")];
  if (/word|document/.test(m)) return ["doc", "var(--violet)", L("מסמך", "Document")];
  if (/presentation|powerpoint/.test(m)) return ["slide", "var(--amber)", L("מצגת", "Presentation")];
  if (/zip|rar|tar|gzip/.test(m)) return ["zip", "var(--muted)", L("ארכיון", "Archive")];
  if (/rfc822/.test(m)) return ["mail", "var(--muted)", L("הודעה", "Message")];
  return ["file", "var(--muted)", L("קובץ", "File")];
};
const attSize = n => !n ? "" : n >= 1048576 ? (n / 1048576).toFixed(1) + " MB"
  : Math.max(1, Math.round(n / 1024)) + " kB";
function attCards(m, id) {
  const list = m.attachments || [];
  if (!list.length) return "";
  return `<div class="att-h">${list.length === 1 ? L("קובץ מצורף אחד", "One attachment") : list.length + L(" קבצים מצורפים", " attachments")}</div>`
    + list.map((a, i) => {
      const [, color, word] = ATT_KIND(a.mimeType || a.mime || a.filename || "");
      return `<a class="attcard" href="${esc(mbUrl("api/attachment/" + enc(id) + "/" + i))}" target="_blank" rel="noopener"
                 title="${esc(a.filename)}">
        <span class="attic" style="background:color-mix(in srgb,${color} 10%,transparent);color:${color}">${ic("paperclip")}</span>
        <span class="attx"><b><bdi>${esc(a.filename)}</bdi></b>
          <span>${esc(word)}${a.size ? " · " + attSize(a.size) : ""}</span></span></a>`;
    }).join("");
}

/* ── the conversation ────────────────────────────────────────────────────────────────────────────
   Headers only (`bodies=false`): the earlier turns collapse to one line each and a turn's body is
   fetched when it is opened. Skipped entirely when the loaded list knows of no other message in
   this thread — the most common case, and the one that used to cost a full RFC822 fetch. */
async function renderThread(head, seq) {
  const box = $("#rThread");
  box.innerHTML = "";
  const tid = head.threadId || head.id;
  const known = MSGS.filter(x => (x.threadId || x.id) === tid && x.id !== head.id);
  if (!known.length) return;
  box.innerHTML = `<div class="th-h">${L("טוען את השיחה…", "Loading the conversation…")}</div>`;
  let chain = [];
  try { chain = (await jf("api/thread/" + enc(tid) + "?bodies=false", { silent: true })).messages || []; }
  catch (e) { if (seq === OPEN_SEQ) box.innerHTML = `<div class="th-h">${L("השיחה לא נטענה", "The conversation did not load")} — <bdi>${esc(e.message)}</bdi></div>`; return; }
  if (seq !== OPEN_SEQ) return;
  const earlier = chain.filter(x => x.id !== head.id);
  if (!earlier.length) { box.innerHTML = ""; return; }
  box.innerHTML = `<div class="th-h">${L(one(earlier.length, "הודעה נוספת אחת בשיחה", "הודעות נוספות בשיחה"), one(earlier.length, "One more message in the conversation", "more messages in the conversation"))}</div>` + earlier.map(x =>
    `<div class="thmsg" data-tid="${esc(x.id)}">
       <div class="thm-h" role="button" tabindex="0">
         <span class="gm-av" style="background:${avatarColor(fromName(x.from))}">${esc(initials(fromName(x.from)))}</span>
         <b><bdi>${esc(fromName(x.from))}</bdi></b>
         <span class="thm-snip"><bdi>${esc(x.snippet || x.subject || "")}</bdi></span>
         <span class="thm-when">${esc(fmtDate(x.date))}</span>
       </div>
       <div class="thm-b hidden"></div>
     </div>`).join("");
  box.querySelectorAll(".thmsg").forEach(el => {
    const open = async () => {
      el.classList.toggle("open");
      const b = el.querySelector(".thm-b");
      b.classList.toggle("hidden");
      if (b.dataset.loaded || b.classList.contains("hidden")) return;
      b.innerHTML = `<div class="muted">${L("טוען…", "Loading…")}</div>`;
      try {
        const full = await fetchMessage(el.dataset.tid, true);
        b.innerHTML = (full.body_html
          ? `<iframe sandbox srcdoc="${esc(full.body_html)}" title="${L("הודעה קודמת", "An earlier message")}"></iframe>`
          : `<pre>${esc(full.body_text || "")}</pre>`) + attCards(full, full.id);
        b.dataset.loaded = "1";
      } catch (e) {
        b.innerHTML = `<div class="muted">${L("ההודעה לא נטענה", "The message did not load")} — <bdi>${esc(e.message)}</bdi> · <a class="testline" data-retry>${L("נסה שוב", "Try again")}</a></div>`;
        b.querySelector("[data-retry]").onclick = () => { b.classList.add("hidden"); el.classList.remove("open"); open(); };
      }
    };
    el.querySelector(".thm-h").onclick = open;
    el.querySelector(".thm-h").onkeydown = e => { if (e.key === "Enter") open(); };
  });
}

/* the document system's answer about this message — three different answers, three renderings */
/* A document's TYPE in the words the document system itself shows it in (INDOX: webapp/src/vocab.ts,
   TYPE_LABEL) — the panel printed the enum, `BALANCE_SHEET` beside a Hebrew name. A type nobody has
   named yet stays the enum, as a token: raw and seen to be raw, never passed off as a word. */
const DOC_TYPE_HE = { INVOICE: L("חשבונית", "Invoice"), BALANCE_SHEET: L("דוח גיול", "Aging report"), SHIPMENT: L("תעודת משלוח", "Delivery note"),
                      ORDER: L("הזמנה", "Order"), RECEIPT: L("קבלה", "Receipt"), UNKNOWN: L("לא מזוהה", "Unidentified") };
const docType = t => !t ? "" : DOC_TYPE_HE[t]
  ? `<span class="muted" title="${esc(t)}">${DOC_TYPE_HE[t]}</span>` : `<span class="muted mono"><bdi>${esc(t)}</bdi></span>`;
function renderDocPanel(d) {
  const el = $("#rDoc");
  if (!d || d.unavailable) {
    // the line says what happened; the service's own words for why (an exception's text) are one hover away
    el.className = "rp-doc err";
    el.innerHTML = `<div class="docline" title="${esc((d && d.error) || "")}">${ic("alert")} ${L("לא ניתן היה לבדוק מול מערכת המסמכים", "The document system could not be checked")}</div>`;
    return;
  }
  if (!d.found) {
    el.className = "rp-doc none";
    el.innerHTML = `${ic("info")} ${L("לא מזוהה כמסמך במערכת המסמכים", "Not identified as a document in the document system")}`;
    return;
  }
  el.className = "rp-doc";
  el.innerHTML = `<div class="dochead">${L("מסמך במערכת", "A document in the system")} (${d.found})</div>` + d.docs.map(doc => {
    const s = String(doc.STATUS || "?");
    const stCls = /COMPLETED|DONE/.test(s) ? "g" : /FAIL|NEEDS_REVIEW|MISSING/.test(s) ? "r" : "a";
    const stHe = /COMPLETED|DONE/.test(s) ? L("הושלם", "Done") : /NEEDS_REVIEW/.test(s) ? L("דורש בדיקה", "Needs review") : /FAIL/.test(s) ? L("נכשל", "Failed")
      : /MISSING/.test(s) ? L("חסר", "Missing") : L("בתהליך", "In progress");
    let err = "";
    if (doc.ERROR) { try { err = String(JSON.parse(doc.ERROR).message || "").slice(0, 140); } catch (e) { err = String(doc.ERROR).slice(0, 140); } }
    return `<div class="docrow">
      <div class="docline"><span class="badge ${stCls}" title="${esc(s)}">${stHe}</span>
        <b><bdi>${esc(doc.NAME || doc.ID || "")}</bdi></b>${docType(doc.TYPE)}</div>
      <div class="docline muted">${doc.COMPANY_NAME ? `${L("ספק:", "Supplier:")} <bdi>${esc(doc.COMPANY_NAME)}</bdi> · ` : ""}${doc.DOC_TOTAL_AMOUNT ? `${L("סכום:", "Total:")} ₪${esc(doc.DOC_TOTAL_AMOUNT)} · ` : ""}${doc.DOC_ID ? `${L("מס׳ מסמך:", "Document no.:")} ${esc(doc.DOC_ID)}` : ""}</div>
      ${err && stCls === "r" ? `<div class="docline docerr"><bdi>${esc(err)}</bdi></div>` : ""}
      ${doc.LINK ? `<div class="docline"><a class="doclink" href="${esc(doc.LINK)}" target="_blank" rel="noopener">${ic("folder")} ${L("פתח בדרייב", "Open in Drive")}</a></div>` : ""}
    </div>`;
  }).join("");
}

function renderTags(m) {
  const tags = nonSys(m.labels).filter(l => !isMachineLabel(l));
  $("#rTags").innerHTML = ""
    + tags.map(l =>
      `<span class="chip"><bdi>${esc(l)}</bdi><button class="rm" data-rm="${esc(l)}" type="button" title="${L("הסרת התווית", "Remove the label")}" aria-label="${L("הסרת התווית", "Remove the label")} ${esc(l)}">${ic("x")}</button></span>`).join("")
    + `<span class="chip addtag" id="addTag" role="button" tabindex="0">${ic("plus")} ${L("תווית", "Label")}</span>`;
  $("#rTags").querySelectorAll(".rm").forEach(x => x.onclick = () => busy(x, async () => {
    if (_tagBusy) return; _tagBusy = true;
    try { await jf("api/tag", post({ id: m.id, remove: [x.dataset.rm] })); binaTell(L("התווית הוסרה", "The label was removed")); await reloadOpen(); }
    catch (e) { /* jf already surfaced the error */ }
    finally { _tagBusy = false; }
  }));
  $("#addTag").onclick = () => tagPicker(m);
  $("#addTag").onkeydown = e => { if (e.key === "Enter") tagPicker(m); };
}
/* The picker lists the reader's labels and can CREATE one: POST api/labels — the mail app is the one
   place a tag is made. */
function tagPicker(m) {
  const have = new Set(m.labels || []);
  const opts = LABELS.filter(l => !have.has(l));
  modal(L("הוספת תווית", "Add a label"),
    `<input type="search" id="mSearch" placeholder="${L("חיפוש תווית…", "Search a label…")}" aria-label="${L("חיפוש תווית", "Search a label")}">
     <div class="pick-list" id="pickList">` +
    (opts.length ? opts.map(l => `<div class="pick" data-t="${esc(l)}" role="button" tabindex="0"><span class="dot n"></span><bdi>${esc(l)}</bdi></div>`).join("")
                 : `<div class="empty small">${L("אין תוויות נוספות להוספה", "No more labels to add")}</div>`) +
    `</div>
     <div class="pick-new"><input type="text" id="mNew" placeholder="${L("שם לתווית חדשה", "A name for a new label")}" aria-label="${L("שם לתווית חדשה", "A name for a new label")}" dir="auto">
       <button class="btn" id="mCreate" type="button">${ic("plus")} ${L("צור תווית", "Create a label")}</button></div>`,
    [{ label: L("ביטול", "Cancel"), onclick: closeModal }]);
  $("#mSearch").oninput = () => {
    const q = $("#mSearch").value.trim();
    document.querySelectorAll("#pickList .pick").forEach(p =>
      p.style.display = !q || p.dataset.t.includes(q) ? "" : "none");
  };
  const add = async name => {
    if (_tagBusy) return; _tagBusy = true;
    try { await jf("api/tag", post({ id: m.id, add: [name] })); closeModal(); binaTell(L("התווית נוספה", "The label was added")); await reloadOpen(); }
    catch (e) { /* jf already surfaced the error */ }
    finally { _tagBusy = false; }
  };
  $("#pickList").onclick = e => { const p = e.target.closest(".pick"); if (p) add(p.dataset.t); };
  $("#pickList").onkeydown = e => { const p = e.target.closest(".pick"); if (p && e.key === "Enter") add(p.dataset.t); };
  const create = () => busy($("#mCreate"), async () => {
    const name = $("#mNew").value.trim();
    if (!name) { $("#mNew").focus(); return; }
    try { await jf("api/labels", post({ name })); }
    catch (e) { return; }
    binaTell(L("התווית נוצרה", "The label was created"));
    loadLabels();
    await add(name);
  });
  $("#mCreate").onclick = create;
  $("#mNew").onkeydown = e => { if (e.key === "Enter") create(); };
  $("#mSearch").focus();
}
async function reloadOpen() {
  if (OPEN) {
    MSGCACHE.delete(OPEN);
    try { const m = await fetchMessage(OPEN); renderTags(m); const row = MSGS.find(x => x.id === OPEN); if (row) row.labels = (m.labels || []).slice(); }
    catch (e) { /* the notice carries it */ }
  }
}
function closeReader() {
  if (SCREEN !== "reader") return;
  OPEN = null;
  showScreen("list"); nav();
  renderList();
}
$("#rClose").onclick = () => closeReader();
document.addEventListener("keydown", e => {
  if (SCREEN !== "reader" || !OPEN || e.target.matches("input,textarea,select")) return;
  /* RTL: LEFT points at the NEXT message, because the list reads right-to-left */
  if (e.key === "ArrowLeft") { e.preventDefault(); readAction("next"); }
  if (e.key === "ArrowRight") { e.preventDefault(); readAction("prev"); }
});

/* ── compose ─────────────────────────────────────────────────────────────────────────────────────
   ONE window, four entry points: the platform's one sheet (bina-sheet.js, at the end of this file; DGO-3875) — from
   the bottom on a phone, in the corner beside the list on a wide screen. Sending disables the button (aria-busy) and,
   on success, the client goes to נשלח and opens the sent message — the proof that it left.
   A sheet closes by a drag, and what was typed in it is not lost to one: it is kept, and the next «כתיבה» opens on it. */
let KEPT = null;
function compose(pre) {
  if (!pre && KEPT) pre = KEPT;
  pre = pre || {};
  const ov = document.createElement("div");
  ov.className = "mlc-ov";
  ov.innerHTML =
    `<div class="bs-scrim" data-bs-key="compose"><section class="bs mlc-win" role="dialog" aria-modal="true" aria-labelledby="mlcT" data-bs-detents="">
      <header class="bs-head"><span class="bs-ic">${ic("pencil")}</span><h2 class="bs-title" id="mlcT">${L("הודעה חדשה", "New message")}</h2>
        <button class="bs-x" data-x data-bs-close type="button" title="${L("סגירה", "Close")}" aria-label="${L("סגירה", "Close")}">${ic("x")}</button></header>
      <div class="bs-body mlc-b">
        <div class="mlc-f"><label for="mlcTo">${L("אל", "To")}</label><input id="mlcTo" data-to dir="ltr" value="${esc(pre.to || "")}"></div>
        <div class="mlc-f"><label for="mlcSubj">${L("נושא", "Subject")}</label><input id="mlcSubj" data-subj value="${esc(pre.subject || "")}"></div>
        <textarea class="mlc-body" data-body placeholder="${L("כתוב הודעה…", "Write a message…")}" aria-label="${L("תוכן ההודעה", "The message's content")}">${esc(pre.body || "")}</textarea>
      </div>
      <footer class="bs-foot"><button class="mlc-send" data-send type="button">${ic("send")} ${L("שליחה", "Send")}</button>
        <span class="mlc-err" data-err></span></footer></section></div>`;
  document.body.appendChild(ov);
  const typed = () => ({ to: ov.querySelector("[data-to]").value, subject: ov.querySelector("[data-subj]").value, body: ov.querySelector("[data-body]").value });
  const was = JSON.stringify(typed());
  let shut = false;
  function close(sent) {
    if (shut) return;
    shut = true;
    const now = typed();
    if (sent) KEPT = null;
    else if (pre === KEPT || JSON.stringify(now) !== was) {
      KEPT = now.to.trim() || now.subject.trim() || now.body.trim() ? now : null;
      if (KEPT) binaTell(L("מה שכתבת נשמר — «כתיבה» פותחת אותו שוב", "What you wrote is kept — “Compose” opens it again"));
    }
    document.removeEventListener("keydown", onkey, true);
    binaSheet.close(ov, () => ov.remove());
  }
  // before the reader's own Escape under it: one key closes one thing
  const onkey = e => { if (e.key === "Escape") { e.preventDefault(); close(); } };
  document.addEventListener("keydown", onkey, true);
  binaSheet.mount(ov.firstElementChild, { onClose: () => close() });
  const sendBtn = ov.querySelector("[data-send]");
  sendBtn.onclick = () => busy(sendBtn, async () => {
    const to = ov.querySelector("[data-to]").value.trim();
    const subject = ov.querySelector("[data-subj]").value.trim();
    if (!to) { ov.querySelector("[data-err]").textContent = L("יש למלא נמען", "Fill in a recipient"); ov.querySelector("[data-to]").focus(); return; }
    ov.querySelector("[data-err]").textContent = "";
    sendBtn.innerHTML = `${ic("send")} ${L("שולח…", "Sending…")}`;
    try { await jf("api/send", post({ to, subject, body: ov.querySelector("[data-body]").value })); }
    catch (e) { sendBtn.innerHTML = `${ic("send")} ${L("שליחה", "Send")}`; ov.querySelector("[data-err]").textContent = e.message; return; }
    close(true);
    binaTell(L("ההודעה נשלחה", "The message was sent"));
    /* show it: the sent view, and the message itself when the mailbox already lists it */
    await goList({ view: "sent" });
    const hit = MSGS.find(x => (x.subject || "") === subject);
    if (hit) openMessage(hit.id);
    else binaTell(L("ההודעה נשלחה — תופיע ב„נשלח” ברגע שהתיבה תרשום אותה", "The message was sent — it shows in “Sent” as soon as the mailbox records it"), "ok", { ms: 8000, act: [L("רענון", "Refresh"), refreshView] });
  });
  const to = ov.querySelector("[data-to]");
  if (to && !pre.to) to.focus(); else ov.querySelector("[data-body]").focus();
}

/* ══ the rules editor (/organizer) ══════════════════════════════════════════════════════════════
   Grid over the organizer defaults singleton (mailapi /organizer/defaults →
   defaults.mail.organizer.rules[]: EVENT/KEY/LABEL/RULE/TYPE/row_number/enabled). Everything is
   edited in place; one save PUTs the whole document, renumbered in grid order, and re-reads. */
const NEVER_MATCH = 'contains(email.text, "__NEVER_MATCH_SYNC_STATE__")';
const RULE_FIELDS = ["EVENT", "KEY", "LABEL", "RULE", "TYPE", "label_id", "row_number", "enabled"];
let ORG = null;
let ORG_UID = 0;
const isSysRule = r => r.EVENT === "SYSTEM" || (r.TYPE && r.TYPE !== "ON_CREATE_EVENT");
const labelName = r => String(r.LABEL || "").replace(/^-/, "");
const labelRemoves = r => String(r.LABEL || "").startsWith("-");
function cleanRule(r) {
  const o = {};
  for (const k of RULE_FIELDS) if (k in r && r[k] !== undefined) o[k] = r[k];
  return o;
}
function orgSnapshot(rules) { return JSON.stringify(rules.map(cleanRule)); }
function orgDirty() { return !!ORG && orgSnapshot(ORG.rules) !== ORG.snapshot; }
function orgNotice(kind, html) {
  const el = $("#orgNotice");
  if (!kind) { el.className = "org-notice hidden"; el.innerHTML = ""; return; }
  el.className = "org-notice " + kind; el.innerHTML = html;
}
async function openOrganizer(push) {
  if (push && !(await leaveGuard())) return;
  showScreen("organizer");
  $("#viewTitle").innerHTML = `${ic("tag")} ${L("חוקי תיוג", "Labeling rules")}`;
  if (push) nav();
  if (!ORG) await loadOrganizer();
  else drawOrgGrid();
}
async function loadOrganizer() {
  $("#orgGrid").innerHTML = `<div class="empty">${L("טוען…", "Loading…")}</div>`;
  orgNotice(null);
  try {
    const [d, l] = await Promise.all([jf("api/organizer/defaults", { silent: true }),
                                      jf("api/labels", { silent: true }).catch(() => ({ labels: [] }))]);
    const doc = d.defaults || {};
    const org = ((doc.mail || {}).organizer) || {};
    /* `enabled` is a REAL boolean or absent — the engine honours only `=== false`, so a legacy
       string "false" is coerced here and saved back as a boolean, never echoed as text. */
    const rules = (Array.isArray(org.rules) ? org.rules : []).map((r, i) => {
      const o = Object.assign({ _uid: ++ORG_UID, _i: i, _origKey: r.KEY }, r);
      if ("enabled" in o) o.enabled = !(o.enabled === false || String(o.enabled).trim().toLowerCase() === "false" || o.enabled === 0);
      return o;
    });
    rules.sort((a, b) => ((a.row_number || 0) - (b.row_number || 0)) || (a._i - b._i));
    ORG = { doc, org, rules, snapshot: orgSnapshot(rules), problems: {},
            labels: ((l.labels || []).filter(x => !/^\\/.test(x) && !String(x).startsWith("[Gmail]"))).sort() };
    drawOrgGrid();
  } catch (e) {
    ORG = null;
    $("#orgGrid").innerHTML = `<div class="failbox">${ic("alert")}<b>${L("לא ניתן לטעון את חוקי התיוג", "The labeling rules could not be loaded")}</b>
      <span class="why"><bdi>${esc(e.message)}</bdi>${e.detail ? ` · <bdi>${esc(e.detail)}</bdi>` : ""}</span>
      <button class="btn" id="orgRetry" type="button">${ic("refresh")} ${L("נסה שוב", "Try again")}</button></div>`;
    $("#orgRetry").onclick = () => busy($("#orgRetry"), loadOrganizer);
  }
  updateSaveState();
}
function updateSaveState() {
  const dirty = orgDirty();
  $("#orgSave").disabled = !dirty;
  $("#orgSave").textContent = dirty ? L("שמירה", "Save") : L("נשמר", "Saved");
}
/* ── inList([...]) arrays as chips: found by a small scanner that respects strings and nesting,
   rewritten only when a chip is edited — an untouched RULE string stays byte-identical. ── */
const ARRAY_FNS = /\b(inList|containsAny|containsAll|includesAny|includesAll|isAnyDomain)\s*\(/g;
function parseStringItems(inner) {
  const items = []; let i = 0;
  while (i < inner.length) {
    while (i < inner.length && /[\s,]/.test(inner[i])) i++;
    if (i >= inner.length) break;
    const q = inner[i]; if (q !== '"' && q !== "'") return null;
    let j = i + 1, s = "";
    for (; j < inner.length; j++) {
      const c = inner[j];
      if (c === "\\" && j + 1 < inner.length) { s += inner[j + 1]; j++; continue; }
      if (c === q) break;
      s += c;
    }
    if (inner[j] !== q) return null;
    items.push(s); i = j + 1;
  }
  return items;
}
function findArrays(rule) {
  const out = []; let m;
  ARRAY_FNS.lastIndex = 0;
  while ((m = ARRAY_FNS.exec(rule))) {
    let i = m.index + m[0].length, depth = 0, inStr = null;
    for (; i < rule.length; i++) {
      const c = rule[i];
      if (inStr) { if (c === "\\") { i++; continue; } if (c === inStr) inStr = null; continue; }
      if (c === '"' || c === "'" || c === "`") { inStr = c; continue; }
      if (c === "(" || c === "[" || c === "{") depth++;
      else if (c === ")" || c === "]" || c === "}") { if (depth === 0) break; depth--; }
      else if (c === "," && depth === 0) break;
    }
    if (rule[i] !== ",") continue;
    i++;
    while (i < rule.length && /\s/.test(rule[i])) i++;
    if (rule[i] !== "[") continue;
    const start = i; let j = i + 1; inStr = null; depth = 0;
    for (; j < rule.length; j++) {
      const c = rule[j];
      if (inStr) { if (c === "\\") { j++; continue; } if (c === inStr) inStr = null; continue; }
      if (c === '"' || c === "'" || c === "`") { inStr = c; continue; }
      if (c === "[") depth++;
      else if (c === "]") { if (depth === 0) break; depth--; }
    }
    if (rule[j] !== "]") continue;
    const items = parseStringItems(rule.slice(start + 1, j));
    if (!items) continue;
    out.push({ fn: m[1], start, end: j + 1, items });
  }
  return out;
}
const serializeItems = items => "[" + items.map(s => JSON.stringify(s)).join(", ") + "]";
const replaceArray = (rule, arr, items) => rule.slice(0, arr.start) + serializeItems(items) + rule.slice(arr.end);

const TYPE_HE = { ON_CREATE_EVENT: L("בהגעת מייל", "When mail arrives"), SYSTEM: L("תווית מערכת", "System label") };
function problemsFor(i, field) {
  const p = (ORG.problems[i] || []).filter(x => !field || x.field === field);
  return p.length ? p.map(x => `<div class="org-prob">${ic("alert")}<bdi>${esc(x.message)}</bdi></div>`).join("") : "";
}
function drawOrgGrid() {
  if (!ORG) return;
  const rows = ORG.rules;
  if (!rows.length) {
    $("#orgGrid").innerHTML = `<div class="empty">${L("אין חוקים עדיין", "No rules yet")} · <a class="testline" id="orgFirst">${L("הוספת החוק הראשון", "Add the first rule")}</a></div>`;
    $("#orgFirst").onclick = addOrgRow;
    updateSaveState(); return;
  }
  let h = `<table class="org"><thead><tr>
    <th title="${L("סדר ההרצה — חוק מאוחר רואה את התוויות שחוקים מוקדמים הוסיפו", "The order they run in — a later rule sees the labels earlier rules added")}">${L("סדר", "Order")}</th>
    <th>${L("אירוע", "Event")}</th><th title="${L("מזהה קבוע של החוק — האוטומציות מתייחסות אליו, לא לשם התווית", "The rule's fixed id — the automations refer to it, not to the label's name")}">${L("מפתח", "Key")}</th>
    <th>${L("תווית", "Label")}</th><th>${L("חוק", "Rule")}</th><th>${L("פעיל", "On")}</th><th></th></tr></thead><tbody>`;
  rows.forEach((r, i) => {
    const sys = isSysRule(r);
    const off = !sys && r.enabled === false;
    const bad = !!(ORG.problems[i] || []).length;
    const rm = labelRemoves(r), name = labelName(r);
    const arrays = sys ? [] : findArrays(String(r.RULE || ""));
    h += `<tr class="${sys ? "sys" : ""} ${off ? "off" : ""} ${bad ? "bad" : ""}" data-i="${i}">
      <td class="org-ord"><span class="ord-n">${i + 1}</span>
        <button class="ord-b" data-move="up" data-i="${i}" type="button" title="${L("העלאה", "Move up")}" aria-label="${L("העלאה", "Move up")}" ${i === 0 ? "disabled" : ""}>${ic("arrow-up")}</button>
        <button class="ord-b" data-move="down" data-i="${i}" type="button" title="${L("הורדה", "Move down")}" aria-label="${L("הורדה", "Move down")}" ${i === rows.length - 1 ? "disabled" : ""}>${ic("arrow-down")}</button>
        ${problemsFor(i, "row_number")}</td>
      <td class="org-type">${sys
        ? `<span class="org-ro" title="${L("שורת מערכת: התווית ניתנת על ידי האוטומציה, לא על ידי חוק", "A system row: the label is given by the automation, not by a rule")}">${ic("server")} ${TYPE_HE.SYSTEM}</span>`
        : `<select class="org-in" data-f="TYPE" data-i="${i}" aria-label="${L("אירוע", "Event")}">
             <option value="ON_CREATE_EVENT" selected>${TYPE_HE.ON_CREATE_EVENT}</option>
             <option value="SYSTEM">${TYPE_HE.SYSTEM}</option></select>`}
        ${problemsFor(i, "TYPE")}${problemsFor(i, "EVENT")}</td>
      <td class="org-key"><input class="org-in ltr ${bad && (ORG.problems[i] || []).some(x => x.field === "KEY") ? "bad" : ""}" data-f="KEY" data-i="${i}" value="${esc(r.KEY || "")}" placeholder="MY_RULE" aria-label="${L("מפתח", "Key")}" spellcheck="false">
        ${r._origKey === "PROCESSED" ? `<div class="org-ro small" style="margin-top:4px">${ic("shield")} ${L("סימון „טופל” של המנוע", "The engine's “handled” mark")}</div>` : ""}
        ${problemsFor(i, "KEY")}</td>
      <td class="org-label"><div class="org-lbl">
        <button class="pickbtn" data-pick="${i}" type="button" aria-label="${L("בחירת תווית", "Choose a label")}">
          ${name ? `<bdi>${esc(name)}</bdi>` : `<span class="none">${L("בחירת תווית…", "Choose a label…")}</span>`}${ic("chevron")}</button>
        ${sys ? "" : `<label class="org-rm ${rm ? "on" : ""}"><input type="checkbox" data-f="REMOVE" data-i="${i}" ${rm ? "checked" : ""}> ${L("הסר תווית (במקום להוסיף)", "Remove the label (instead of adding it)")}</label>`}
        ${problemsFor(i, "LABEL")}</div></td>
      <td class="org-rule">${sys
        ? `<span class="org-ro">${L("— אין חוק: התווית נכתבת על ידי האוטומציה", "— no rule: the automation writes the label")}</span>`
        : `<textarea class="org-in ltr org-rule ${(ORG.problems[i] || []).some(x => x.field === "RULE") ? "bad" : ""}" data-f="RULE" data-i="${i}" aria-label="${L("חוק", "Rule")}" spellcheck="false" dir="ltr">${esc(r.RULE || "")}</textarea>`
          + arrays.map((a, k) => `<div class="chips" data-arr="${k}" data-i="${i}">
              <span class="chh">${esc(a.fn)}(…, [${a.items.length}])</span>
              ${a.items.map((it, j) => `<span class="chip"><bdi>${esc(it)}</bdi><button class="rm" type="button" data-chip-rm="${j}" aria-label="${L("הסרה", "Remove")}">${ic("x")}</button></span>`).join("")}
              <input type="text" data-chip-add placeholder="${L("הוספה… (Enter)", "Add… (Enter)")}" aria-label="${L("הוספת פריט", "Add an item")}" dir="ltr"></div>`).join("")}
        ${problemsFor(i, "RULE")}</td>
      <td class="org-on">${sys ? `<span class="org-ro">—</span>` : `<label class="org-onl"><input type="checkbox" data-f="enabled" data-i="${i}" ${r.enabled === false ? "" : "checked"} aria-label="${L("פעיל", "On")}"></label>`}
        ${problemsFor(i, "enabled")}</td>
      <td class="org-acts"><div class="org-rowacts">
        ${sys ? "" : `<button class="btn ghost" data-preview="${i}" type="button" title="${L("להריץ את החוק על ההודעות האחרונות בתצוגה הנוכחית", "Run the rule on the latest messages of the current view")}">${ic("play")} ${L("תצוגה מקדימה", "Preview")}</button>`}
        <button class="btn ghost" data-del="${i}" type="button">${ic("trash")} ${L("מחיקה", "Delete")}</button></div></td>
    </tr>`;
  });
  h += "</tbody></table>";
  $("#orgGrid").innerHTML = h;
  updateSaveState();
}
function orgSet(i, f, v) { ORG.rules[i][f] = v; updateSaveState(); }
$("#orgGrid").addEventListener("input", e => {
  const el = e.target.closest("[data-f]"); if (!el || !ORG) return;
  const i = +el.dataset.i, f = el.dataset.f;
  if (f === "RULE") orgSet(i, "RULE", el.value);
  if (f === "KEY") orgSet(i, "KEY", el.value.trim());
});
$("#orgGrid").addEventListener("change", async e => {
  const el = e.target.closest("[data-f]"); if (!el || !ORG) return;
  const i = +el.dataset.i, f = el.dataset.f, r = ORG.rules[i];
  if (f === "KEY") {
    const v = el.value.trim();
    if (r._origKey === "PROCESSED" && v !== "PROCESSED") {
      const ok = await binaAsk({ danger: true, ok: L("שינוי", "Change"), title: L("לשנות את המפתח PROCESSED?", "Change the PROCESSED key?"),
        body: L("המפתח PROCESSED מסמן את התווית „טופל” של מנוע התיוג; המנוע מחפש אותו בשם הזה.", "The PROCESSED key marks the labeling engine's “handled” label; the engine looks for it by this name.") });
      if (!ok) { el.value = "PROCESSED"; orgSet(i, "KEY", "PROCESSED"); return; }
      ORG.processedOk = true;                  // the answer travels with the save — see saveOrganizer
    }
    orgSet(i, "KEY", v);
    if (isSysRule(r)) orgSet(i, "TYPE", v || "SYSTEM");
    return;
  }
  if (f === "TYPE") {
    if (el.value === "SYSTEM") {
      orgSet(i, "EVENT", "SYSTEM"); orgSet(i, "TYPE", r.KEY || "SYSTEM"); orgSet(i, "RULE", NEVER_MATCH);
      if (labelRemoves(r)) orgSet(i, "LABEL", labelName(r));
    } else { orgSet(i, "EVENT", "ON_CREATE"); orgSet(i, "TYPE", "ON_CREATE_EVENT"); }
    drawOrgGrid(); return;
  }
  if (f === "REMOVE") { orgSet(i, "LABEL", (el.checked ? "-" : "") + labelName(r)); drawOrgGrid(); return; }
  if (f === "enabled") { orgSet(i, "enabled", el.checked ? true : false); drawOrgGrid(); return; }
});
$("#orgGrid").addEventListener("keydown", e => {
  const add = e.target.closest("[data-chip-add]");
  if (add && e.key === "Enter") {
    e.preventDefault();
    const box = add.closest(".chips"), i = +box.dataset.i, k = +box.dataset.arr;
    const v = add.value.trim(); if (!v) return;
    const arrays = findArrays(String(ORG.rules[i].RULE || "")); const a = arrays[k]; if (!a) return;
    orgSet(i, "RULE", replaceArray(ORG.rules[i].RULE, a, a.items.concat([v])));
    drawOrgGrid();
    const again = $(`#orgGrid .chips[data-i="${i}"][data-arr="${k}"] [data-chip-add]`); if (again) again.focus();
  }
});
$("#orgGrid").addEventListener("click", async e => {
  if (!ORG) return;
  const rm = e.target.closest("[data-chip-rm]");
  if (rm) {
    const box = rm.closest(".chips"), i = +box.dataset.i, k = +box.dataset.arr;
    const arrays = findArrays(String(ORG.rules[i].RULE || "")); const a = arrays[k]; if (!a) return;
    const items = a.items.slice(); items.splice(+rm.dataset.chipRm, 1);
    orgSet(i, "RULE", replaceArray(ORG.rules[i].RULE, a, items)); drawOrgGrid(); return;
  }
  const mv = e.target.closest("[data-move]");
  if (mv) {
    const i = +mv.dataset.i, j = mv.dataset.move === "up" ? i - 1 : i + 1;
    if (j < 0 || j >= ORG.rules.length) return;
    const t = ORG.rules[i]; ORG.rules[i] = ORG.rules[j]; ORG.rules[j] = t;
    ORG.rules.forEach((r, k) => r.row_number = k + 1);
    ORG.problems = {}; drawOrgGrid(); return;
  }
  const pk = e.target.closest("[data-pick]");
  if (pk) return orgLabelPicker(+pk.dataset.pick);
  const pv = e.target.closest("[data-preview]");
  if (pv) return previewRule(+pv.dataset.preview, pv);
  const del = e.target.closest("[data-del]");
  if (del) {
    const i = +del.dataset.del, r = ORG.rules[i];
    const isProcessed = r._origKey === "PROCESSED" || r.KEY === "PROCESSED";
    const ok = await binaAsk(isProcessed
      ? { danger: true, ok: L("מחיקה", "Delete"), title: L("למחוק את שורת PROCESSED?", "Delete the PROCESSED row?"),
          body: L("זו שורת „טופל” של מנוע התיוג — בלעדיה המנוע לא יסמן הודעות שעבר עליהן, ויעבור עליהן שוב ושוב.",
                  "This is the labeling engine's “handled” row — without it the engine does not mark the messages it went over, and goes over them again and again.") }
      : { danger: true, ok: L("מחיקה", "Delete"), title: L(`למחוק את החוק «${r.KEY || labelName(r) || "(ללא שם)"}»?`, `Delete the rule «${r.KEY || labelName(r) || "(no name)"}»?`),
          body: L("המחיקה נכנסת לתוקף בשמירה.", "The deletion takes effect when you save.") });
    if (!ok) return;
    if (isProcessed) ORG.processedOk = true;
    ORG.rules.splice(i, 1); ORG.problems = {}; drawOrgGrid();
  }
});
function addOrgRow() {
  if (!ORG) return;
  ORG.rules.push({ _uid: ++ORG_UID, EVENT: "ON_CREATE", KEY: "", LABEL: "", RULE: "", TYPE: "ON_CREATE_EVENT",
                   row_number: ORG.rules.length + 1, enabled: true });
  drawOrgGrid();
  const rows = $("#orgGrid").querySelectorAll("tbody tr");
  const last = rows[rows.length - 1];
  if (last) { last.scrollIntoView({ block: "nearest" }); const k = last.querySelector('[data-f="KEY"]'); if (k) k.focus(); }
}
$("#orgAddRow").onclick = addOrgRow;
/* The way back is DRAWN. The reader's ← gets its arrow each time a message opens (renderReadBar); the
   rules' and the settings' never got one — a round button with nothing in it, beside a title that hid
   the gap. A person had the side menu and nothing else to leave these two screens by. */
$("#orgClose").innerHTML = ic("back");
$("#orgClose").onclick = async () => { if (!(await leaveGuard())) return; ORG_PREVIEW_SEQ++; showList({}); };
$("#orgReload").onclick = async () => {
  if (orgDirty() && !(await binaAsk({ danger: true, ok: L("טעינה מחדש", "Reload"), title: L("לטעון מחדש מהשרת?", "Reload from the server?"), body: L("השינויים שלא נשמרו יאבדו.", "Unsaved changes will be lost.") }))) return;
  ORG = null; await loadOrganizer();
};
/* the label picker: every label the mailbox has (system flags and Gmail folders aside), search,
   and "צור תווית" — the leading "-" remove form is the checkbox under the cell, never typed */
function orgLabelPicker(i) {
  const r = ORG.rules[i];
  const cur = labelName(r);
  const draw = q => (ORG.labels.filter(l => !q || l.includes(q)).map(l =>
    `<div class="pick" data-t="${esc(l)}" role="button" tabindex="0"><span class="dot n"></span><bdi>${esc(l)}</bdi>${l === cur ? ic("check") : ""}</div>`).join("")
    || `<div class="empty small">${L("אין תווית כזו", "No such label")}</div>`);
  modal(L("בחירת תווית", "Choose a label"),
    `<input type="search" id="mSearch" placeholder="${L("חיפוש תווית…", "Search a label…")}" aria-label="${L("חיפוש תווית", "Search a label")}" value="">
     <div class="pick-list" id="pickList">${draw("")}</div>
     <div class="pick-new"><input type="text" id="mNew" placeholder="${L("שם לתווית חדשה", "A name for a new label")}" aria-label="${L("שם לתווית חדשה", "A name for a new label")}" dir="auto">
       <button class="btn" id="mCreate" type="button">${ic("plus")} ${L("צור תווית", "Create a label")}</button></div>`,
    [{ label: L("ביטול", "Cancel"), onclick: closeModal }]);
  const choose = name => { orgSet(i, "LABEL", (labelRemoves(r) ? "-" : "") + name); closeModal(); drawOrgGrid(); };
  $("#mSearch").oninput = () => { $("#pickList").innerHTML = draw($("#mSearch").value.trim()); };
  $("#pickList").onclick = e => { const p = e.target.closest(".pick"); if (p) choose(p.dataset.t); };
  $("#pickList").onkeydown = e => { const p = e.target.closest(".pick"); if (p && e.key === "Enter") choose(p.dataset.t); };
  const create = () => busy($("#mCreate"), async () => {
    const name = $("#mNew").value.trim();
    if (!name) { $("#mNew").focus(); return; }
    try { await jf("api/labels", post({ name })); } catch (e) { return; }
    binaTell(L("התווית נוצרה", "The label was created"));
    if (!ORG.labels.includes(name)) { ORG.labels.push(name); ORG.labels.sort(); }
    loadLabels();
    choose(name);
  });
  $("#mCreate").onclick = create;
  $("#mNew").onkeydown = e => { if (e.key === "Enter") create(); };
  $("#mSearch").focus();
}
/* client-side checks mirror the server's (unique non-empty KEY, non-empty LABEL, a parse of RULE),
   so most problems are caught at the keyboard; the server's 400 still stands behind them */
function orgValidate() {
  const problems = {}, seen = new Map();
  const add = (i, field, message) => { (problems[i] = problems[i] || []).push({ field, message }); };
  ORG.rules.forEach((r, i) => {
    const key = String(r.KEY || "").trim();
    if (!key) add(i, "KEY", L("מפתח חסר", "The key is missing"));
    else if (seen.has(key)) add(i, "KEY", L(`המפתח ${key} כבר בשימוש בשורה ${seen.get(key) + 1}`, `The key ${key} is already used on row ${seen.get(key) + 1}`));
    else seen.set(key, i);
    if (!labelName(r).trim()) add(i, "LABEL", L("תווית חסרה", "The label is missing"));
    if (!isSysRule(r)) {
      const rule = String(r.RULE || "").trim();
      if (!rule) add(i, "RULE", L("חוק חסר", "The rule is missing"));
      else { try { RulesLib.compileRule(rule); } catch (e) { add(i, "RULE", L("החוק אינו תקין: ", "The rule is not valid: ") + e.message); } }
    }
  });
  return problems;
}
/* busy() re-enables the button when it is done; the save state (disabled when clean) is re-derived
   right after, so a successful save leaves the button reading "נשמר" and disabled */
$("#orgSave").onclick = async () => { await busy($("#orgSave"), saveOrganizer); updateSaveState(); };
async function saveOrganizer() {
  if (!ORG) return;
  ORG.problems = orgValidate();
  if (Object.keys(ORG.problems).length) {
    drawOrgGrid();
    orgNotice("err", `${ic("alert")} ${L("יש לתקן את השורות המסומנות לפני השמירה", "Fix the marked rows before saving")}`);
    return;
  }
  ORG.rules.forEach((r, i) => { r.row_number = i + 1; r.EVENT = isSysRule(r) ? "SYSTEM" : "ON_CREATE"; if (isSysRule(r)) r.TYPE = r.KEY; else r.TYPE = "ON_CREATE_EVENT"; });
  const doc = JSON.parse(JSON.stringify(ORG.doc || {}));
  doc.mail = doc.mail || {};
  doc.mail.organizer = Object.assign({}, ORG.org, { mode: ORG.org.mode || "default", rules: ORG.rules.map(cleanRule) });
  $("#orgSave").textContent = L("שומר…", "Saving…");
  /* The service guards the engine's one cursor: a document that drops the PROCESSED row, or renames its
     label, is refused (409) until the request says it is meant (`confirm_processed`). Where the change was
     asked about when it was made, that answer travels with the save — it used to stay here, and the save
     the person had just agreed to was refused, in English. Where it was not asked (a new label picked for
     the row), it is asked now, and the save is sent again. */
  const send = meant => jf("api/organizer/defaults",
    Object.assign(put(meant ? Object.assign({ confirm_processed: true }, doc) : doc), { silent: true }));
  try {
    try { await send(ORG.processedOk); }
    catch (e) {
      if (e.status !== 409 || !(e.body && e.body.confirm_with)) throw e;
      if (!await binaAsk({ danger: true, ok: L("שמירה בכל זאת", "Save anyway"), title: L("לשמור שינוי בשורת PROCESSED?", "Save a change to the PROCESSED row?"),
            body: L("זו השורה שמנוע התיוג מסמן בה כל הודעה שסיים. בלי השורה, או תחת תווית אחרת, המנוע יעבור שוב על כל התיבה.",
                    "This is the row the labeling engine marks every message it finished with. Without it, or under another label, the engine goes over the whole mailbox again.") })) { updateSaveState(); return; }
      await send(true);
    }
  } catch (e) {
    const probs = e.body && Array.isArray(e.body.problems) ? e.body.problems : null;
    if (probs && probs.length) {
      ORG.problems = {};
      for (const p of probs) {
        let i = Number.isInteger(p.index) ? p.index : Number.isInteger(p.row) ? p.row : -1;
        if ((i < 0 || i >= ORG.rules.length) && p.key) i = ORG.rules.findIndex(r => r.KEY === p.key);
        if (i < 0 || i >= ORG.rules.length) i = 0;
        (ORG.problems[i] = ORG.problems[i] || []).push({ field: p.field || "RULE", message: p.message || String(p) });
      }
      drawOrgGrid();
      orgNotice("err", `${ic("alert")} ${L("השרת דחה את השמירה", "The server refused the save")} — <bdi>${esc(e.message)}</bdi>. ${L("הבעיות מסומנות בשורות.", "The problems are marked on the rows.")}`);
    } else {
      orgNotice("err", `${ic("alert")} ${L("השמירה נכשלה", "The save failed")} — <bdi>${esc(e.message)}</bdi>${e.detail ? ` · <bdi>${esc(e.detail)}</bdi>` : ""}`);
    }
    updateSaveState();
    return;
  }
  binaTell(L("חוקי התיוג נשמרו", "The labeling rules were saved"));
  ORG = null;
  await loadOrganizer();
  orgNotice("ok", `${ic("check-circle")} ${L("נשמר. המנוע מריץ את החוקים המעודכנים מהמחזור הבא.", "Saved. The engine runs the updated rules from its next cycle.")}`);
  loadLabelMap();
}
/* ── legend ── */
$("#orgLegendBtn").onclick = () => {
  const el = $("#orgLegend");
  if (!el.innerHTML) {
    const LG = RulesLib.LEGEND;          // (not `L`: that is the office's language, used right below)
    const block = (title, rows) => `<div><h3>${title}</h3>${rows.map(([c, t]) => `<div class="l"><code>${esc(c)}</code><span>${esc(t)}</span></div>`).join("")}</div>`;
    el.innerHTML = block(L("פונקציות עזר", "Helper functions"), LG.helpers) + block(L("email — ההודעה", "email — the message"), LG.email)
      + block(L("thread — השיחה", "thread — the conversation"), LG.thread) + block(L("attachments — קבצים מצורפים", "attachments — the attached files"), LG.attachments)
      + `<div><h3>${L("כללי", "General")}</h3><div class="l"><span>${L(`החוק הוא ביטוי JavaScript שמחזיר אמת/שקר. אפשר לשלב: <code dir="ltr">&amp;&amp;</code> וגם, <code dir="ltr">||</code> או, <code dir="ltr">!</code> לא. מחרוזות בגרשיים כפולים; רשימות בסוגריים מרובעים.`,
        `A rule is a JavaScript expression that returns true/false. You can combine: <code dir="ltr">&amp;&amp;</code> and, <code dir="ltr">||</code> or, <code dir="ltr">!</code> not. Strings in double quotes; lists in square brackets.`)}</span></div></div>`;
  }
  el.classList.toggle("hidden");
};
/* ── preview: the rule over the last N messages of the CURRENT list scope, evaluated in the browser
   with the engine's own helper library (rules-lib.js). Exceptions are shown, never swallowed. ── */
let ORG_PREVIEW_SEQ = 0;
const PREVIEW_N = 50;
async function previewRule(i, btn) {
  const r = ORG.rules[i];
  const rule = String(r.RULE || "").trim();
  const seq = ++ORG_PREVIEW_SEQ;
  const panel = $("#orgPreview");
  panel.classList.remove("hidden");
  const scope = CURLABEL ? L(`תווית „${CURLABEL}”`, `the label “${CURLABEL}”`) : QUERY ? L(`חיפוש „${QUERY}”`, `the search “${QUERY}”`) : (SYS_VIEWS.find(v => v.id === (VIEW || "inbox")) || {}).he;
  const winHe = (WINDOWS.find(w => w.id === WIN) || {}).he;
  const head = (sumHtml, running) => `<div class="pv-h"><b>${L("תצוגה מקדימה:", "Preview:")} <bdi>${esc(labelName(r) || r.KEY || "")}</bdi></b>
      <span class="pv-rule" title="${esc(rule)}">${esc(rule)}</span>
      <span class="pv-sum">${sumHtml}</span>
      ${running ? `<button class="btn ghost" data-pv-cancel type="button">${ic("x")} ${L("עצירה", "Stop")}</button>` : ""}
      <button class="btn ghost" data-pv-close type="button">${ic("x")} ${L("סגירה", "Close")}</button></div>
    <div class="pv-bar"><i style="width:0%"></i></div>
    <div class="pv-empty">${L(`${PREVIEW_N} ההודעות האחרונות ב־${esc(scope || "")}${WIN !== "all" ? ` · טווח „${esc(winHe)}”` : ""} — כדי לבדוק תצוגה אחרת, בחר אותה בסרגל וחזור לכאן.`,
      `The last ${PREVIEW_N} messages in ${esc(scope || "")}${WIN !== "all" ? ` · range “${esc(winHe)}”` : ""} — to check another view, choose it in the menu and come back here.`)}</div>
    <div class="pv-list"></div>`;
  panel.innerHTML = head(L("מכין…", "Preparing…"), true);
  panel.scrollIntoView({ block: "nearest" });
  const wire = () => {
    const c = panel.querySelector("[data-pv-cancel]"); if (c) c.onclick = () => { ORG_PREVIEW_SEQ++; panel.querySelector(".pv-sum").textContent += L(" · נעצר", " · stopped"); c.remove(); };
    panel.querySelector("[data-pv-close]").onclick = () => { ORG_PREVIEW_SEQ++; panel.classList.add("hidden"); panel.innerHTML = ""; };
  };
  wire();
  try { RulesLib.compileRule(rule); }
  catch (e) {
    panel.querySelector(".pv-list").innerHTML = `<div class="pv-row exc"><span class="pv-res">${ic("alert")}</span><span class="pv-subj">${L("החוק אינו מתקמפל", "The rule does not compile")}</span><span class="pv-err">${esc(e.message)}</span></div>`;
    panel.querySelector(".pv-sum").textContent = L("לא ניתן להריץ", "It cannot run"); const c = panel.querySelector("[data-pv-cancel]"); if (c) c.remove();
    return;
  }
  let list;
  try { list = (await jf(listQuery(PREVIEW_N, 0), { silent: true })).messages || []; }
  catch (e) {
    if (seq !== ORG_PREVIEW_SEQ) return;
    panel.querySelector(".pv-list").innerHTML = `<div class="pv-row exc"><span class="pv-res">${ic("alert")}</span><span class="pv-subj">${L("רשימת ההודעות לא נטענה", "The list of messages did not load")}</span><span class="pv-err">${esc(e.message)}</span></div>`;
    return;
  }
  if (seq !== ORG_PREVIEW_SEQ) return;
  const listEl = panel.querySelector(".pv-list"), sum = panel.querySelector(".pv-sum"), bar = panel.querySelector(".pv-bar i");
  if (!list.length) { listEl.innerHTML = `<div class="pv-empty">${L("אין הודעות בתצוגה הנוכחית", "No messages in the current view")}</div>`; sum.textContent = L("0 הודעות", "0 messages"); const c = panel.querySelector("[data-pv-cancel]"); if (c) c.remove(); return; }
  const needThread = /\bthread\b/.test(rule);
  const name = labelName(r);
  let done = 0, hits = 0, excs = 0;
  const row = (m, res, err, already) => {
    const cls = err ? "exc" : res ? "hit" : "miss";
    listEl.insertAdjacentHTML("beforeend", `<div class="pv-row ${cls}">
      <span class="pv-res">${err ? ic("alert") : res ? ic("check") : ic("x")}</span>
      <span class="pv-from"><bdi>${esc(fromName(m.from))}</bdi></span>
      <span class="pv-subj"><bdi>${esc(m.subject || W.nosubj)}</bdi>${already ? ` <span class="chip info">${L("כבר מתויג", "Already labeled")}</span>` : ""}</span>
      <span class="pv-when">${esc(fmtDate(m.date))}</span>
      ${err ? `<span class="pv-err">${esc(err)}</span>` : ""}</div>`);
  };
  /* (named `tryOne`, not `one`: the page's `one(n, single, many)` is what words the count of errors below — a
     local of that name took its place, and one error asked the trial of a number, which failed and asked again) */
  const tryOne = async m => {
    let meta, threadJson = null, res = false, err = null, already = false;
    try {
      meta = await fetchMessage(m.id, true);
      if (needThread) {
        const tid = meta.threadId || meta.id;
        threadJson = MSGCACHE.get("thread:" + tid);
        if (!threadJson) { threadJson = await jf("api/thread/" + enc(tid), { silent: true }); cacheSet("thread:" + tid, threadJson); }
      }
    } catch (e) { err = L("ההודעה לא נטענה: ", "The message did not load: ") + e.message; }
    if (!err) {
      try {
        const ctx = RulesLib.contextFor(meta, threadJson);
        already = !!name && ctx.email.labels.includes(name);
        res = RulesLib.evaluateRuleStrict(rule, ctx.email, ctx.thread, ctx.attachments);
      } catch (e) { err = (e && e.name ? e.name + ": " : "") + (e && e.message ? e.message : String(e)); }
    }
    if (seq !== ORG_PREVIEW_SEQ) return;
    done++; if (err) excs++; else if (res) hits++;
    row(m, res, err, already);
    bar.style.width = Math.round(done / list.length * 100) + "%";
    sum.innerHTML = `${L("יתאימו", "Would match")} <b>${num(hits)}</b> ${L("מתוך", "of")} ${num(done)}/${num(list.length)}${excs ? ` · <span style="color:var(--red)">${L(one(excs, "שגיאה אחת", "שגיאות"), one(excs, "one error", "errors"))}</span>` : ""}`;
  };
  /* two at a time: enough to overlap, not enough to queue the whole preview on the mailbox lock */
  const queue = list.slice();
  const worker = async () => { while (queue.length && seq === ORG_PREVIEW_SEQ) await tryOne(queue.shift()); };
  await Promise.all([worker(), worker()]);
  if (seq !== ORG_PREVIEW_SEQ) return;
  const c = panel.querySelector("[data-pv-cancel]"); if (c) c.remove();
  sum.innerHTML = `${L("יתאימו", "Would match")} <b>${num(hits)}</b> ${L("מתוך", "of")} ${num(list.length)}${excs ? ` · <span style="color:var(--red)">${L(one(excs, "שגיאה אחת", "שגיאות"), one(excs, "one error", "errors"))}</span>` : ""}`;
}

/* ══ mailbox settings (/settings) ═══════════════════════════════════════════════════════════════
   Three sections, one pane: the company's addresses (mailboxes), the private-mail readiness
   checklist (setup), and connecting an existing account (connect). Ported from the mail
   service's own UI so there is ONE client. */
const SET_SECTIONS = [
  { id: "mailboxes", he: L("כתובות בחברה", "Company addresses") },
  { id: "setup",     he: L("דואר פרטי — בדיקת הגדרות", "Private mail — settings check") },
  { id: "connect",   he: L("חיבור חשבון", "Connect an account") },
];
let CONN = { active: null, list: [] };
let SET_SEQ = 0;
async function openSettings(section, push) {
  if (push && !(await leaveGuard())) return;
  SETTINGS_SECTION = SET_SECTIONS.some(s => s.id === section) ? section : "mailboxes";
  showScreen("settings");
  $("#viewTitle").innerHTML = `${ic("server")} ${L("הגדרות תיבה", "Mailbox settings")}`;
  nav(!push);
  $("#setTabs").innerHTML = SET_SECTIONS.map(s =>
    `<a href="${esc(href('/settings/' + s.id))}" data-sec="${s.id}" class="${s.id === SETTINGS_SECTION ? "active" : ""}">${s.he}</a>`).join("");
  $("#setTabs").querySelectorAll("[data-sec]").forEach(a => a.onclick = e => { e.preventDefault(); openSettings(a.dataset.sec, true); });
  const seq = ++SET_SEQ;
  $("#setBody").innerHTML = `<div class="empty">${L("טוען…", "Loading…")}</div>`;
  try { await loadConnections(); } catch (e) { /* each section says what it could not load */ }
  if (seq !== SET_SEQ) return;
  if (SETTINGS_SECTION === "mailboxes") return renderMailboxes(seq);
  if (SETTINGS_SECTION === "setup") return renderSetup(seq);
  return renderConnect(seq);
}
$("#setClose").innerHTML = ic("back");
$("#setClose").onclick = () => goList({});
async function loadConnections() {
  const d = await jf("api/connections", { silent: true });
  CONN = { active: d.active || null, list: d.connections || [], reason: d.reason || "" };
}
const isLocalConn = c => (c && c.protocol) === "mail_imap_local";
const connName = c => !c ? L("לא נבחר חשבון", "No account chosen") : (c.label || c.account_hint || c.id);
const activeConn = () => CONN.list.find(c => c.id === CONN.active) || null;
function copyBtn(text) {
  const b = document.createElement("button");
  b.type = "button"; b.className = "st-copy"; b.title = L("העתקה", "Copy"); b.setAttribute("aria-label", L("העתקה", "Copy")); b.innerHTML = ic("copy");
  b.onclick = async () => {
    try { await navigator.clipboard.writeText(text); binaTell(L("הועתק", "Copied")); }
    catch (e) { fail(L("ההעתקה נכשלה — העתק ידנית מהשדה", "Copying failed — copy it from the field by hand")); }
  };
  return b;
}
const failBox = (title, e, retryId) => `<div class="failbox">${ic("alert")}<b>${esc(title)}</b>
  <span class="why"><bdi>${esc(e.message)}</bdi>${e.detail ? ` · <bdi>${esc(e.detail)}</bdi>` : ""}</span>
  <button class="btn" id="${retryId}" type="button">${ic("refresh")} ${L("נסה שוב", "Try again")}</button></div>`;
// the settings' recurring words
const SW = { addrs: L("כתובות הדואר של החברה", "The company's mail addresses"), mbdown: L("שירות ניהול התיבות אינו זמין", "The mailbox service is unavailable"),
             unaffected: L("קריאת הדואר אינה מושפעת.", "Reading mail is not affected."), retry: L("נסה שוב", "Try again") };

/* ── mailboxes at this domain: adding a person is one row on the server and ZERO DNS work ── */
const genPw = () => {
  // Ambiguity-free alphabet: no O/0, no l/1/I — these get read off a screen and typed into a phone.
  const A = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  return Array.from(crypto.getRandomValues(new Uint32Array(16)), n => A[n % A.length]).join("");
};
async function renderMailboxes(seq) {
  const body = $("#setBody");
  let d;
  try { d = await jf("api/mailboxes", { silent: true }); }
  catch (e) {
    if (seq !== SET_SEQ) return;
    body.innerHTML = `<div class="set-h">${SW.addrs}</div>` + failBox(SW.mbdown, e, "mbRetry")
      + `<div class="cw-msg soft">${ic("info")}<div>${L("קריאת הדואר אינה מושפעת. השירות mailboxd הוא זה שיוצר ומוחק תיבות.", "Reading mail is not affected. The mailboxd service is what creates and deletes mailboxes.")}</div></div>`;
    $("#mbRetry").onclick = () => busy($("#mbRetry"), () => renderMailboxes(seq));
    return;
  }
  if (seq !== SET_SEQ) return;
  if (d.available === false) {
    body.innerHTML = `<div class="set-h">${SW.addrs}</div>
      <div class="cw-msg err">${ic("alert")}<div><b>${SW.mbdown}</b><span class="sub"><bdi>${esc(d.error || "")}</bdi> · ${SW.unaffected}</span></div></div>
      <div class="set-acts"><button class="btn ghost" id="mbRetry" type="button">${ic("refresh")} ${SW.retry}</button></div>`;
    $("#mbRetry").onclick = () => busy($("#mbRetry"), () => renderMailboxes(seq));
    return;
  }
  const list = d.mailboxes || [];
  const act = activeConn();
  body.innerHTML = `<div class="set-h">${SW.addrs}</div>
    <div class="set-sub">${L(`הרשומות של <bdi class="ltr">${esc(d.domain || "")}</bdi> — MX, SPF, DKIM ו-DMARC — חלות על <b>כל</b> כתובת בדומיין, ולכן תיבה חדשה היא רק שורה בשרת: בלי רשומת DNS, בלי תעודה ובלי הפעלה מחדש.`,
      `The records of <bdi class="ltr">${esc(d.domain || "")}</bdi> — MX, SPF, DKIM and DMARC — apply to <b>every</b> address in the domain, so a new mailbox is only a row on the server: no DNS record, no certificate and no restart.`)}</div>
    ${act && !isLocalConn(act) ? `<div class="cw-msg soft">${ic("info")}<div>${L(`יצירה ומחיקה של תיבות נעשות כפרופיל מנהל של שרת הדואר המקומי. החשבון הפעיל כרגע הוא <bdi>${esc(connName(act))}</bdi> — השרת ידחה שינוי עד שייבחר חשבון מקומי (בלשונית „חיבור חשבון”).`,
      `Mailboxes are created and deleted as the local mail server's admin profile. The active account now is <bdi>${esc(connName(act))}</bdi> — the server refuses a change until a local account is chosen (on the “Connect an account” tab).`)}</div></div>` : ""}
    <div class="set-acts"><button class="btn" id="mbAdd" type="button">${ic("plus")} ${L("הוספת כתובת", "Add an address")}</button>
      <button class="btn ghost" id="mbRefresh" type="button">${ic("refresh")} ${L("רענון", "Refresh")}</button></div>
    <div id="mbForm"></div>
    <div class="st-list" id="mbList"></div>`;
  const box = $("#mbList");
  if (!list.length) box.innerHTML = `<div class="cw-msg">${ic("alert")}<div>${L("לא הוגדרה אף תיבה.", "No mailbox is set up.")}</div></div>`;
  for (const m of list) {
    const row = document.createElement("div");
    row.className = "st-row";
    const head = document.createElement("div");
    head.className = "mb-row";
    head.innerHTML = `<span class="dot ${m.maildir_exists ? "healthy" : "muted"}" title="${m.maildir_exists ? L("התיבה קיימת על הדיסק", "The mailbox exists on disk") : L("עדיין לא התקבל דואר", "No mail received yet")}"></span>
      <span class="mb-a">${esc(m.address)}</span>
      ${m.primary ? `<span class="st-badge ok">${L("ראשית", "Primary")}</span>` : ""}
      <span class="mb-meta">${m.size_bytes ? esc(attSize(m.size_bytes)) : L("ריקה", "Empty")}</span>`;
    row.appendChild(head);
    if (!m.primary) {
      const del = document.createElement("button");
      del.type = "button"; del.className = "mb-del"; del.title = L("מחיקת התיבה", "Delete the mailbox"); del.setAttribute("aria-label", L("מחיקת התיבה ", "Delete the mailbox ") + m.address); del.innerHTML = ic("trash");
      del.onclick = async () => {
        if (!await binaAsk({
          danger: true, ok: L("מחיקה", "Delete"), title: L("למחוק את התיבה?", "Delete the mailbox?"),
          body: L("הדואר עצמו לא נמחק.\nהכתובת תפסיק לקבל דואר ולא יהיה ניתן להתחבר אליה, אך ההודעות נשארות על השרת וניתן להחזיר גישה ביצירת התיבה מחדש.",
                  "The mail itself is not deleted.\nThe address stops receiving mail and cannot be signed in to, but the messages stay on the server and access comes back when the mailbox is created again."),
          facts: [[L("תיבה", "Mailbox"), m.address]].concat(m.size_bytes ? [[L("דואר שנשאר", "Mail kept"), attSize(m.size_bytes)]] : []),
          run: () => jf("api/mailboxes/" + enc(m.address), { method: "DELETE", silent: true }),
        })) return;
        binaTell(L("התיבה נמחקה — הדואר נשמר", "The mailbox was deleted — the mail is kept"));
        try { await loadConnections(); } catch (e) { /* the list below still refreshes */ }
        renderMailboxes(seq);
      };
      head.appendChild(del);
    }
    box.appendChild(row);
  }
  $("#mbRefresh").onclick = () => busy($("#mbRefresh"), () => renderMailboxes(seq));
  $("#mbAdd").onclick = () => {
    const pw = genPw();
    $("#mbForm").innerHTML = `<div class="set-form">
      <div class="field"><label for="mbLocal">${L("שם המשתמש בתיבה", "The mailbox's user name")}</label>
        <input id="mbLocal" type="text" dir="ltr" autocomplete="off" placeholder="user2">
        <span class="h">${L("הכתובת שתיווצר:", "The address to be created:")} <bdi class="ltr" id="mbPrev">user2@${esc(d.domain || "")}</bdi> · ${L("אותיות לטיניות קטנות, ספרות, נקודה, מקף.", "lower-case Latin letters, digits, dot, hyphen.")}</span></div>
      <div class="field"><label for="mbPw">${L("סיסמה", "Password")}</label>
        <input id="mbPw" type="text" dir="ltr" autocomplete="off" value="${esc(pw)}">
        <span class="h">${L("הסיסמה נשמרת מוצפנת ולא ניתן יהיה להציג אותה שוב — העתק אותה לפני הסגירה.", "The password is kept encrypted and cannot be shown again — copy it before closing.")}</span></div>
      <div class="row"><button class="btn" id="mbCreate" type="button">${ic("plus")} ${L("יצירה", "Create")}</button>
        <button class="btn ghost" id="mbCancel" type="button">${L("ביטול", "Cancel")}</button></div></div>`;
    const li = $("#mbLocal"), pv = $("#mbPrev");
    li.oninput = () => { pv.textContent = (li.value.trim().toLowerCase() || "user2") + "@" + (d.domain || ""); };
    li.focus();
    $("#mbCancel").onclick = () => { $("#mbForm").innerHTML = ""; };
    $("#mbCreate").onclick = () => busy($("#mbCreate"), async () => {
      const local = (li.value || "").trim().toLowerCase();
      const password = ($("#mbPw").value || "").trim();
      if (!local) { li.focus(); binaTell(L("יש להזין שם תיבה", "Enter a mailbox name"), "warn"); return; }
      let r;
      try { r = await jf("api/mailboxes", post({ local, password })); }
      catch (e) { return; }
      binaTell(L("התיבה נוצרה", "The mailbox was created"));
      try { await loadConnections(); } catch (e) { /* shown on the next open */ }
      $("#mbForm").innerHTML = `<div class="set-form">
        <div class="cw-msg ok">${ic("check-circle")}<div><b><bdi class="ltr">${esc(r.address || local + "@" + (d.domain || ""))}</bdi></b>
          <span class="sub">${L("מקבלת דואר כבר עכשיו, והחיבור אליה נוצר באותה פעולה. לא נדרשה שום פעולה בדומיין.", "It receives mail right now, and its connection was made in the same step. Nothing had to be done at the domain.")}</span></div></div>
        <div class="field"><label>${L("סיסמה — מוצגת פעם אחת בלבד", "Password — shown this once only")}</label><div class="mb-pw"><code id="mbNewPw">${esc(password)}</code></div></div>
        <div class="row"><button class="btn ghost" id="mbDone" type="button">${L("סגירה", "Close")}</button></div></div>`;
      $(".mb-pw").appendChild(copyBtn(password));
      $("#mbDone").onclick = () => renderMailboxes(seq);
      renderMailboxList(seq);
    });
  };
}
/* the list half only — used after a create so the password panel above it stays on screen */
async function renderMailboxList(seq) {
  try {
    const d = await jf("api/mailboxes", { silent: true });
    if (seq !== SET_SEQ) return;
    const box = $("#mbList"); if (!box) return;
    box.innerHTML = (d.mailboxes || []).map(m => `<div class="st-row"><div class="mb-row">
      <span class="dot ${m.maildir_exists ? "healthy" : "muted"}"></span><span class="mb-a">${esc(m.address)}</span>
      ${m.primary ? `<span class="st-badge ok">${L("ראשית", "Primary")}</span>` : ""}<span class="mb-meta">${m.size_bytes ? esc(attSize(m.size_bytes)) : L("ריקה", "Empty")}</span></div></div>`).join("");
  } catch (e) { /* the full render on סגירה retries */ }
}

/* ── private-mail setup: every red line is ACTIONABLE — the record to publish, with a copy button ── */
const SETUP_DOT = { ok: "healthy", propagating: "checking", missing: "needs_action", bad: "degraded", unknown: "muted" };
const SETUP_WORD = { ok: L("תקין", "OK"), propagating: L("מתעדכן", "Propagating"), missing: L("חסר", "Missing"), bad: L("שגוי", "Wrong"), unknown: L("לא ידוע", "Unknown") };
function setupRow(c) {
  const row = document.createElement("div");
  row.className = "st-row " + (c.status || "");
  const head = document.createElement("div");
  head.className = "st-head";
  head.innerHTML = `<span class="dot ${SETUP_DOT[c.status] || "muted"}"></span>
    <span class="st-t">${esc(c.title)}</span>
    <span class="st-badge ${esc(c.status || "")}">${SETUP_WORD[c.status] || esc(c.status || "")}</span>`;
  row.appendChild(head);
  const d = document.createElement("div");
  d.className = "st-d"; d.textContent = c.detail || "";
  row.appendChild(d);
  if (c.status !== "ok" && (c.expected || c.observed)) {
    const kv = document.createElement("div");
    kv.className = "st-kv";
    kv.innerHTML = `<div><span>${L("נדרש", "Expected")}</span><code><bdi>${esc(c.expected || "—")}</bdi></code></div>
                    <div><span>${L("נמצא", "Found")}</span><code><bdi>${esc(c.observed || "—")}</bdi></code></div>`;
    row.appendChild(kv);
  }
  /* a `propagating` record is ALREADY published — no copy button, re-publishing resets its TTL */
  if (c.status !== "ok" && c.status !== "propagating" && c.record) {
    const rec = document.createElement("div");
    rec.className = "st-rec";
    rec.innerHTML = `<div class="st-rec-h">${ic("info")} ${L("רשומת DNS להוספה אצל רשם הדומיין", "A DNS record to add at the domain's registrar")}</div>
      <div class="st-rec-g">
        <div><span>${L("סוג", "Type")}</span><code>${esc(c.record.type)}</code></div>
        <div><span>${L("שם", "Name")}</span><code><bdi>${esc(c.record.name)}</bdi></code></div>
      </div>
      <div class="st-rec-v"><span>${L("ערך", "Value")}</span><code class="st-val"><bdi>${esc(c.record.value)}</bdi></code></div>`;
    rec.querySelector(".st-rec-v").appendChild(copyBtn(c.record.value));
    row.appendChild(rec);
  }
  if (c.fix) {
    const f = document.createElement("div");
    f.className = "st-fix"; f.innerHTML = ic("alert") + `<span>${esc(c.fix)}</span>`;
    row.appendChild(f);
  }
  return row;
}
async function renderSetup(seq) {
  const body = $("#setBody");
  const title = SET_SECTIONS[1].he;
  body.innerHTML = `<div class="set-h">${title}</div><div class="cw-msg wait"><span class="spin">${ic("clock")}</span><div>${L("בודק את הדומיין, רשומות ה-DNS וחתימת השולח…", "Checking the domain, the DNS records and the sender's signature…")}</div></div>`;
  let s;
  try { s = await jf("api/setup/status", { silent: true }); }
  catch (e) {
    if (seq !== SET_SEQ) return;
    body.innerHTML = `<div class="set-h">${title}</div>` + failBox(L("לא ניתן לבדוק את ההגדרות כרגע", "The settings cannot be checked right now"), e, "stRetry");
    $("#stRetry").onclick = () => busy($("#stRetry"), () => renderSetup(seq));
    return;
  }
  if (seq !== SET_SEQ) return;
  const checks = s.checks || [];
  const bad = checks.filter(c => c.status === "missing" || c.status === "bad").length;
  const prop = checks.filter(c => c.status === "propagating").length;
  const propNote = !prop ? "" : " · " + (prop === 1
    ? L("רשומה אחת עדיין מתעדכנת אצל חלק משרתי ה-DNS בעולם", "one record is still propagating to some DNS servers in the world")
    : L(`${prop} רשומות עדיין מתעדכנות אצל חלק משרתי ה-DNS בעולם`, `${prop} records are still propagating to some DNS servers in the world`));
  const sel = L("מזהה חתימה", "signing selector");
  const head = s.mode === "local"
    ? `<div class="cw-msg soft">${ic("info")}<div><b>${L("התקנה מקומית", "A local install")}</b><span class="sub">${L("הדואר עובד במלואו בתוך המערכת. כדי לקבל ולשלוח דואר מהאינטרנט נדרש דומיין אמיתי.", "Mail works fully inside the system. Receiving and sending mail over the internet needs a real domain.")}</span></div></div>`
    : bad === 0
      ? `<div class="cw-msg ok">${ic("check-circle")}<div><b>${L("הדואר הפרטי מוגדר במלואו", "Private mail is fully set up")}</b><span class="sub"><bdi class="ltr">${esc(s.domain)}</bdi> · ${sel} <bdi class="ltr">${esc(s.selector)}</bdi>${propNote}</span></div></div>`
      : `<div class="cw-msg err">${ic("alert")}<div><b>${L(`נותרו ${one(bad, 'דבר אחד', 'דברים')} להשלמה`, `${one(bad, 'One thing', 'things')} left to complete`)}</b><span class="sub"><bdi class="ltr">${esc(s.domain)}</bdi> · ${sel} <bdi class="ltr">${esc(s.selector)}</bdi>${s.public_ip ? " · " + esc(s.public_ip) : ""}${propNote}</span></div></div>`;
  body.innerHTML = `<div class="set-h">${title}</div>
    <div class="set-sub">${L("האם שרת הדואר הפרטי באמת יכול לשלוח ולקבל דואר מהאינטרנט — ואם לא, מה חסר. כל שורה אדומה מציינת את הרשומה שיש לפרסם.", "Whether the private mail server can really send and receive mail over the internet — and if not, what is missing. Every red row names the record to publish.")}</div>
    ${head}
    <div class="set-acts"><button class="btn ghost" id="stAgain" type="button">${ic("refresh")} ${L("בדיקה מחדש", "Check again")}</button>
      <button class="btn ghost" id="stMb" type="button">${ic("plus")} ${L("הוספת כתובת בחברה", "Add a company address")}</button></div>
    <div class="st-list" id="stList"></div>`;
  const list = $("#stList");
  for (const c of checks) list.appendChild(setupRow(c));
  if (!checks.length) list.innerHTML = `<div class="cw-msg soft">${ic("info")}<div>${L("לא הוחזרו בדיקות.", "No checks came back.")}</div></div>`;
  $("#stAgain").onclick = () => busy($("#stAgain"), () => renderSetup(seq));
  $("#stMb").onclick = () => openSettings("mailboxes", true);
}

/* ── guided connect: provider → method → provide → VERIFY → activate. A connection is never
   "added", it is verified; every step is a visible state with a way back. ── */
const STEPS = [L("ספק", "Provider"), L("אופן החיבור", "How to connect"), L("פרטי גישה", "Access details"), L("בדיקה", "Check"), L("פתיחה", "Open")];
const stepsHtml = n => `<div class="cw-steps">` + STEPS.map((l, i) =>
  `<span class="cw-step ${i + 1 === n ? "cur" : i + 1 < n ? "done" : ""}">${i + 1 < n ? ic("check") : ""} ${esc(l)}</span>`).join("") + `</div>`;
const NEEDLBL = { username: L("כתובת המייל", "The email address"), password: L("סיסמת היישום", "The app password") };
let CW_TIMER = 0, CW_MSG = null;   // the consent's poll, and its return page's message (waitOauth)
function cwStop() {
  if (CW_TIMER) { clearInterval(CW_TIMER); CW_TIMER = 0; }
  if (CW_MSG) { window.removeEventListener("message", CW_MSG); CW_MSG = null; }
}
function connectFrame(inner) {
  cwStop();
  $("#setBody").innerHTML = `<div class="set-h">${L("חיבור חשבון דואר", "Connect a mail account")}</div>
    <div class="set-sub">${L("מסך זה מחבר תיבה שכבר קיימת (Gmail, או תיבה מקומית) כמקור לקריאה — הוא אינו יוצר כתובת. יצירת כתובת חדשה בחברה נעשית בלשונית „כתובות בחברה”.",
      "This screen connects a mailbox that already exists (Gmail, or a local mailbox) as a source to read — it does not create an address. A new company address is created on the “Company addresses” tab.")}</div>
    <div id="cwConns"></div><h3 class="set-cap">${L("חיבור חשבון חדש", "Connect a new account")}</h3><div id="cwBody">${inner}</div>`;
  renderConnList();
}
function renderConnList() {
  const box = $("#cwConns"); if (!box) return;
  if (!CONN.list.length) { box.innerHTML = `<div class="cw-msg soft">${ic("info")}<div>${L("עדיין אין חשבונות מחוברים.", "No accounts are connected yet.")}</div></div>`; return; }
  box.innerHTML = `<h3 class="set-cap">${L("חשבונות מחוברים", "Connected accounts")}</h3>` + (CONN.reason ? `<div class="cw-msg err">${ic("alert")}<div><bdi>${esc(CONN.reason)}</bdi></div></div>` : "")
    + `<div class="acct-list">` + CONN.list.map(c => `<div class="acct-row" data-cid="${esc(c.id)}">
        <span class="dot ${c.id === CONN.active ? "healthy" : "muted"}"></span>
        <span class="nm"><bdi>${esc(connName(c))}</bdi></span>
        ${c.account_hint ? `<span class="hint"><bdi class="ltr">${esc(c.account_hint)}</bdi></span>` : ""}
        ${c.id === CONN.active ? `<span class="chip healthy" title="${L("תיבה שלא צוינה — לסוכנים, לאוטומציות ולפקודות — היא זו", "The mailbox used when none is named — by agents, automations and commands")}">${L("ברירת מחדל", "Default")}</span>` : ""}
        <span class="sp">
          <button class="btn ghost" data-open="${esc(c.id)}" type="button" title="${L("להציג את התיבה בחלון הזה", "Show the mailbox in this window")}">${L("פתיחה", "Open")}</button>
          ${c.id !== CONN.active ? `<button class="btn ghost" data-sel="${esc(c.id)}" type="button" title="${L("התיבה שסוכנים ואוטומציות עובדים מולה כשלא ציינו תיבה", "The mailbox agents and automations work on when they name none")}">${L("ברירת מחדל", "Default")}</button>` : ""}
          <button class="btn ghost" data-probe="${esc(c.id)}" type="button">${L("בדיקה", "Check")}</button>
          ${!/-env$/.test(c.id) && !isLocalConn(c) ? `<button class="btn ghost" data-rm="${esc(c.id)}" type="button">${ic("trash")} ${L("הסרה", "Remove")}</button>` : ""}
        </span></div>`).join("") + `</div>`;
  box.querySelectorAll("[data-open]").forEach(b => b.onclick = () => openMailbox(CONN.list.find(x => x.id === b.dataset.open)));
  box.querySelectorAll("[data-sel]").forEach(b => b.onclick = () => busy(b, () => selectConn(b.dataset.sel)));
  box.querySelectorAll("[data-probe]").forEach(b => b.onclick = () => busy(b, async () => {
    let r; try { r = await jf("api/connections/" + enc(b.dataset.probe) + "/probe"); } catch (e) { return; }
    if (r.ok) binaTell(L("החיבור תקין", "The connection works") + (r.account_hint ? " · " + r.account_hint : ""));
    else fail(L("החיבור אינו עובד", "The connection does not work"), r.reason || "");
  }));
  box.querySelectorAll("[data-rm]").forEach(b => b.onclick = async () => {
    const c = CONN.list.find(x => x.id === b.dataset.rm);
    if (!await binaAsk({
      danger: true, ok: L("הסרה", "Remove"), title: L(`להסיר את החיבור «${connName(c)}»?`, `Remove the connection «${connName(c)}»?`),
      body: L("הדואר בחשבון עצמו לא נמחק — רק החיבור אליו מוסר.", "The mail in the account itself is not deleted — only the connection to it is removed."),
      facts: c.account_hint && c.account_hint !== connName(c) && [[L("חשבון", "Account"), c.account_hint]],
      run: () => jf("api/connections/" + enc(c.id), { method: "DELETE", silent: true }),
    })) return;
    binaTell(L("החיבור הוסר", "The connection was removed"));
    try { await loadConnections(); } catch (e) { /* the list re-renders with what it has */ }
    renderConnList();
    if (c.id === MAILBOX) { MAILBOX = ""; history.replaceState({}, "", href("/settings/connect")); }
    renderSide();
    if (c.id === CONN.active || !MAILBOX) rebootData();
  });
}
/* the agents' default: what an agent, an automation or a command that names no mailbox works on. A shared,
   lasting choice — asked, with what it was and what it becomes; this window keeps showing what it showed. */
async function selectConn(id) {
  const c = CONN.list.find(x => x.id === id), was = activeConn();
  if (!(await binaAsk({ title: L("ברירת המחדל של הסוכנים?", "The agents' default?"), ok: L("הגדרה", "Set"),
    body: L("סוכן, אוטומציה או פקודה שלא ציינו תיבה יעבדו מול התיבה הזו. מה שמוצג בחלון הזה לא משתנה.", "An agent, automation or command that names no mailbox works on this one. What this window shows does not change."),
    facts: [[L("תיבה", "Mailbox"), connName(c)], ...(was ? [[L("עד עכשיו", "Until now"), connName(was)]] : [])],
    run: () => jf("api/connections/select", Object.assign(post({ id }), { silent: true })) }))) return false;
  const shown = MAILBOX || (was && was.id) || "";
  binaTell(L("ברירת המחדל של הסוכנים: ", "The agents' default: ") + connName(c));
  try { await loadConnections(); } catch (e) { /* shown on the next open */ }
  MAILBOX = shown === CONN.active ? "" : shown;              // the same mailbox stays on screen
  history.replaceState({}, "", href(innerPath()));
  renderConnList(); renderSide();
  return true;
}
async function renderConnect(seq) {
  connectFrame(stepsHtml(1) + `<div class="cw-msg soft">${L("טוען ספקים…", "Loading providers…")}</div>`);
  let provs = [];
  try { provs = (await jf("api/providers", { silent: true })).providers || []; }
  catch (e) {
    if (seq !== SET_SEQ) return;
    $("#cwBody").innerHTML = failBox(L("רשימת הספקים לא נטענה", "The list of providers did not load"), e, "cwRetry");
    $("#cwRetry").onclick = () => busy($("#cwRetry"), () => renderConnect(seq));
    return;
  }
  if (seq !== SET_SEQ) return;
  if (!provs.length) { $("#cwBody").innerHTML = `<div class="cw-msg err">${ic("alert")}<div>${L("לא נמצאו ספקים.", "No providers were found.")}</div></div>`; return; }
  stepProvider(provs);
}
const BACK = L("חזרה", "Back");
function stepProvider(provs) {
  cwStop();
  $("#cwBody").innerHTML = stepsHtml(1) + `<div class="cw-msg soft">${L("בחר את הספק שבו נמצא הדואר.", "Choose the provider where the mail is.")}</div><div class="cw-grid">` + provs.map((p, i) =>
    `<button class="cw-card" data-i="${i}" type="button">
       <span class="cw-ic">${ic(ICONS[p.icon] ? p.icon : "mail")}</span>
       <span class="cw-t">${esc(p.name)}${p.builtin ? `<span class="chip healthy">${L("מובנה", "Built in")}</span>` : ""}</span>
       <span class="cw-d">${esc(p.description || "")}</span></button>`).join("") + `</div>`;
  $("#cwBody").querySelectorAll(".cw-card").forEach(b => b.onclick = () => stepMethod(provs, provs[+b.dataset.i]));
}
function stepMethod(provs, prov) {
  cwStop();
  const ms = prov.auth_methods || [];
  $("#cwBody").innerHTML = stepsHtml(2) + `<div class="cw-msg soft">${L(`חיבור ${esc(prov.name)} — כל אפשרות מסבירה מה היא דורשת ומה היא תאפשר.`, `Connecting ${esc(prov.name)} — each option says what it needs and what it allows.`)}</div>` +
    ms.map((m, i) => `<button class="cw-m" data-i="${i}" type="button">
       <span class="cw-m-h">${ic(m.start_url ? "external" : "key")} ${esc(m.label)}${m.recommended ? `<span class="chip healthy">${L("מומלץ", "Recommended")}</span>` : ""}</span>
       <span class="cw-m-d">${esc(m.can || "")}</span>
       ${m.needs && m.needs.length ? `<span class="cw-m-need">${m.needs.map(n => `<span>${esc(NEEDLBL[n] || n)}</span>`).join("")}</span>` : ""}</button>`).join("")
    + `<div class="set-acts"><button class="btn ghost" data-back type="button">${BACK}</button></div>`;
  $("#cwBody").querySelector("[data-back]").onclick = () => stepProvider(provs);
  $("#cwBody").querySelectorAll(".cw-m").forEach(b => b.onclick = () => {
    const m = ms[+b.dataset.i];
    if (m.protocol === "mail_imap_local") return stepBuiltin(provs, prov);
    if (m.start_url) return stepOauth(provs, prov, m);
    return stepForm(provs, prov, m);
  });
}
function stepBuiltin(provs, prov) {
  const locals = CONN.list.filter(isLocalConn);
  $("#cwBody").innerHTML = stepsHtml(5) +
    `<div class="cw-msg ok">${ic("check-circle")}<div>${L("תיבות שרת הדואר המקומי מובנות במערכת ואינן דורשות חיבור.", "The local mail server's mailboxes are built into the system and need no connection.")}<span class="sub">${L("אין מה למלא כאן: השרת נמצא בתוך המערכת, וכל תיבה שנוצרת בו מקבלת את החיבור שלה באותה פעולה.", "Nothing to fill in here: the server is inside the system, and every mailbox created on it gets its connection in the same step.")}</span></div></div>` +
    (locals.length
      ? `<div class="st-list">` + locals.map((c, i) => `<button class="cw-m" data-i="${i}" type="button"><span class="cw-m-h">${esc(connName(c))}${c.id === CONN.active ? `<span class="chip healthy">${L("פעיל", "Active")}</span>` : ""}</span>
             <span class="cw-m-d ltr"><bdi>${esc(c.account_hint || c.id)}</bdi></span></button>`).join("") + `</div>`
      : `<div class="cw-msg">${ic("alert")}<div>${L("עדיין אין תיבה מקומית.", "No local mailbox yet.")}</div></div>`)
    + `<div class="set-acts"><button class="btn ghost" data-mb type="button">${ic("plus")} ${L("הוספת כתובת בחברה", "Add a company address")}</button><button class="btn ghost" data-back type="button">${BACK}</button></div>`;
  $("#cwBody").querySelectorAll(".cw-m").forEach(b => b.onclick = () => openMailbox(locals[+b.dataset.i]));
  $("#cwBody").querySelector("[data-back]").onclick = () => stepMethod(provs, prov);
  $("#cwBody").querySelector("[data-mb]").onclick = () => openSettings("mailboxes", true);
}
function stepOauth(provs, prov, m) {
  cwStop();
  const before = new Set(CONN.list.map(c => c.id));
  $("#cwBody").innerHTML = stepsHtml(3) +
    `<div class="cw-msg">${ic("info")}<div>${esc(m.explain || "")}</div></div>
     <div class="cw-msg soft">${L("החלון נפתח אצל ספק הזהות, לא כאן — הסיסמה שלך לעולם אינה עוברת דרך המערכת הזו.", "The window opens at the identity provider, not here — your password never passes through this system.")}</div>
     <div class="set-acts"><button class="btn" data-open type="button">${ic("external")} ${L("פתיחת חלון האישור", "Open the approval window")}</button><button class="btn ghost" data-back type="button">${BACK}</button></div>`;
  $("#cwBody").querySelector("[data-back]").onclick = () => stepMethod(provs, prov);
  $("#cwBody").querySelector("[data-open]").onclick = () => openOauth(provs, prov, m, before);
}
/* Google's window (DGO-1390): opened by the click itself (a window opened later is a blocked pop-up), then
   sent to the address the office's credential plane signed — or closed, when Google would refuse it, and
   the refusal is said here, in Hebrew. It comes back to this screen's return page, which tells this window
   (a message); the list is asked too, in case the window could not say it. */
function openOauth(provs, prov, m, before) {
  const ret = new URL("oauth/google/return", document.baseURI).href;
  const w = window.open("", "dgo-google", "popup,width=520,height=720");
  waitOauth(provs, prov, m, before);
  jf(m.start_url + "?check=1&ret=" + enc(ret), { silent: true }).then(r => {
    // the consent is this browser's (DGO-1418): the return page — this origin — hands this back to finish it.
    // One slot per consent (its state), so a second one at once — the drive's, another tab — never takes this one.
    try {
      for (let i = localStorage.length - 1; i >= 0; i--) {   // an abandoned consent's slot goes once its state expired
        const k = localStorage.key(i) || "";
        if (k.indexOf("dgo-oauth-bind:") !== 0) continue;
        try {
          const p = (k.slice(15).split(".")[1] || "").replace(/-/g, "+").replace(/_/g, "/");
          const t = JSON.parse(atob(p + "===".slice(0, (4 - p.length % 4) % 4))).t;
          if (!(t * 1000 > Date.now())) localStorage.removeItem(k);
        } catch (e) { localStorage.removeItem(k); }
      }
      if (r.bind) localStorage.setItem("dgo-oauth-bind:" + (new URL(r.authorize_url, location.href).searchParams.get("state") || ""), r.bind);
    } catch (e) { /* the return page says it then */ }
    if (w && !w.closed) w.location.href = r.authorize_url;
    else {
      const box = $("#cwBody").querySelector(".cw-msg.wait");
      if (box) box.insertAdjacentHTML("afterend", `<div class="cw-msg">${ic("external")}<div><b>${L("הדפדפן חסם את החלון", "The browser blocked the window")}</b><span class="sub"><a class="link" href="${esc(r.authorize_url)}" target="_blank" rel="opener">${L("פתיחת החלון של Google", "Open Google's window")}</a></span></div></div>`);
    }
  }).catch(e => {
    if (w && !w.closed) w.close();
    cwStop();
    $("#cwBody").innerHTML = stepsHtml(3) + `<div class="cw-msg err">${ic("alert")}<div><b>${L("ההתחברות ל־Google לא נפתחה", "The Google sign-in did not open")}</b><span class="sub"><bdi>${esc(e.message)}</bdi></span></div></div>
      <div class="set-acts"><button class="btn ghost" data-back type="button">${BACK}</button></div>`;
    $("#cwBody").querySelector("[data-back]").onclick = () => stepMethod(provs, prov);
  });
}
function waitOauth(provs, prov, m, before) {
  cwStop();
  let tries = 0;
  $("#cwBody").innerHTML = stepsHtml(3) +
    `<div class="cw-msg wait"><span class="spin">${ic("clock")}</span><div><b>${L(`ממתין לאישור בחלון של ${esc(prov.name)}…`, `Waiting for the approval in ${esc(prov.name)}'s window…`)}</b><span class="sub">${L("אם סגרת את החלון או ביטלת — לא נוצר חיבור, אפשר לנסות שוב.", "If you closed the window or cancelled, no connection was made — you can try again.")}</span></div></div>
     <div class="set-acts"><button class="btn ghost" data-again type="button">${ic("external")} ${L("פתיחה מחדש", "Open again")}</button><button class="btn ghost" data-cancel type="button">${L("ביטול", "Cancel")}</button></div>`;
  $("#cwBody").querySelector("[data-again]").onclick = () => openOauth(provs, prov, m, before);
  $("#cwBody").querySelector("[data-cancel]").onclick = () => { cwStop(); stepMethod(provs, prov); };
  /* the mailbox the consent made — or, for an account connected again, the one it refreshed (the return
     page names it: `made`, with `again`); the list's newcomer is the fallback when no message came */
  const done = async made => {
    let d; try { d = await jf("api/connections", { silent: true }); } catch (e) { return; }
    const list = d.connections || [];
    const ids = new Set((made || []).map(x => x.id));
    const fresh = list.find(c => ids.has(c.id)) || list.find(c => !before.has(c.id) && c.protocol === m.protocol);
    if (fresh) { cwStop(); CONN.list = list; CONN.active = d.active || CONN.active; renderConnList(); renderSide(); stepVerify(provs, prov, m, fresh); }
  };
  CW_MSG = ev => {
    if (ev.origin !== location.origin || !ev.data || ev.data.type !== "dgo:oauth") return;
    if (ev.data.ok) return done(ev.data.made);
    cwStop();
    $("#cwBody").innerHTML = stepsHtml(3) + `<div class="cw-msg err">${ic("alert")}<div><b>${L("החשבון לא חובר", "The account was not connected")}</b><span class="sub"><bdi>${esc(ev.data.error || "")}</bdi></span></div></div>
      <div class="set-acts"><button class="btn" data-retry type="button">${L("ניסיון נוסף", "Try again")}</button><button class="btn ghost" data-back type="button">${BACK}</button></div>`;
    $("#cwBody").querySelector("[data-retry]").onclick = () => stepOauth(provs, prov, m);
    $("#cwBody").querySelector("[data-back]").onclick = () => stepMethod(provs, prov);
  };
  window.addEventListener("message", CW_MSG);
  // A failing ask counts too, and the last one falls through to «no approval came» (a lapsed sign-in or a mail
  // service down used to keep it asking forever, DGO-2229) —
  // poll: transient — the account's sign-in, about three minutes at most
  CW_TIMER = setInterval(async () => {
    tries++;
    let d; try { d = await jf("api/connections", { silent: true }); } catch (e) { if (tries <= 60) return; d = {}; }
    const list = d.connections || [];
    const fresh = list.find(c => !before.has(c.id) && c.protocol === m.protocol);
    if (fresh) { cwStop(); CONN.list = list; CONN.active = d.active || CONN.active; renderConnList(); return stepVerify(provs, prov, m, fresh); }
    if (tries > 60) {          // ~3 minutes
      cwStop();
      $("#cwBody").innerHTML = stepsHtml(3) + `<div class="cw-msg err">${ic("alert")}<div><b>${L("לא התקבל אישור", "No approval came")}</b><span class="sub">${L("החלון נסגר, האישור בוטל, או שהחיבור לספק נכשל. אפשר לנסות שוב.", "The window closed, the approval was cancelled, or the connection to the provider failed. You can try again.")}</span></div></div>
        <div class="set-acts"><button class="btn" data-retry type="button">${L("ניסיון נוסף", "Try again")}</button><button class="btn ghost" data-back type="button">${BACK}</button></div>`;
      $("#cwBody").querySelector("[data-retry]").onclick = () => stepOauth(provs, prov, m);
      $("#cwBody").querySelector("[data-back]").onclick = () => stepMethod(provs, prov);
    }
  }, 3000);
}
function stepForm(provs, prov, m) {
  cwStop();
  $("#cwBody").innerHTML = stepsHtml(3) +
    (m.explain ? `<div class="cw-msg">${ic("info")}<div>${esc(m.explain)}</div></div>` : "") +
    `<div class="set-form">` + (m.needs || []).map(n => `<div class="field"><label for="cw_${esc(n)}">${esc(NEEDLBL[n] || n)}</label>
      <input id="cw_${esc(n)}" type="${n === "password" ? "password" : "text"}" data-need="${esc(n)}" dir="ltr" autocomplete="off"></div>`).join("") +
    (m.help_url ? `<a class="link" href="${esc(m.help_url)}" target="_blank" rel="noopener">${ic("external")} ${L("מהיכן משיגים את הערך הזה?", "Where do I get this value?")}</a>` : "") +
    `<div class="row"><button class="btn" data-go type="button">${L("המשך לבדיקה", "Continue to the check")}</button><button class="btn ghost" data-back type="button">${BACK}</button></div></div>`;
  $("#cwBody").querySelector("[data-back]").onclick = () => stepMethod(provs, prov);
  const go = $("#cwBody").querySelector("[data-go]");
  go.onclick = () => busy(go, async () => {
    const secret = {};
    for (const i of $("#cwBody").querySelectorAll("[data-need]")) secret[i.dataset.need] = i.value.trim();
    if (Object.values(secret).some(v => !v)) return binaTell(L("יש למלא את כל השדות", "Fill in every field"), "warn");
    let r;
    try { r = await jf("api/connections", post({ protocol: m.protocol, label: prov.name, secret, account_hint: secret.username || "" })); }
    catch (e) { return; }
    if (!r || !r.id) return fail(L("יצירת החיבור נכשלה — השירות לא החזיר מזהה", "Making the connection failed — the service returned no id"));
    try { await loadConnections(); } catch (e) { /* verify still runs on the id we have */ }
    renderConnList();
    stepVerify(provs, prov, m, CONN.list.find(c => c.id === r.id) || { id: r.id });
  });
}
async function stepVerify(provs, prov, m, conn) {
  cwStop();
  $("#cwBody").innerHTML = stepsHtml(4) + `<div class="cw-msg wait"><span class="spin">${ic("clock")}</span><div>${L(`בודק את החיבור מול ${esc(prov.name)}…`, `Checking the connection with ${esc(prov.name)}…`)}</div></div>`;
  let r;
  try { r = await jf("api/connections/" + enc(conn.id) + "/probe", { silent: true }); }
  catch (e) { r = { ok: false, reason: e.message }; }
  const ok = !!(r && r.ok);
  const hint = (r && r.account_hint) || conn.account_hint;
  if (!ok) {
    $("#cwBody").innerHTML = stepsHtml(4) + `<div class="cw-msg err">${ic("alert")}<div><b>${L("החיבור נוצר אך אינו עובד", "The connection was made but does not work")}</b><span class="sub"><bdi>${esc((r && r.reason) || L("הבדיקה נכשלה", "The check failed"))}</bdi></span></div></div>
      <div class="set-acts"><button class="btn" data-again type="button">${ic("refresh")} ${L("בדיקה חוזרת", "Check again")}</button><button class="btn danger" data-rm type="button">${ic("trash")} ${L("הסרת החיבור", "Remove the connection")}</button></div>`;
    $("#cwBody").querySelector("[data-again]").onclick = () => stepVerify(provs, prov, m, conn);
    const rm = $("#cwBody").querySelector("[data-rm]");
    rm.onclick = () => busy(rm, async () => {
      try { await jf("api/connections/" + enc(conn.id), { method: "DELETE" }); } catch (e) { return; }
      binaTell(L("החיבור הוסר", "The connection was removed"));
      try { await loadConnections(); } catch (e) { /* list re-renders with what it has */ }
      renderConnList(); stepProvider(provs);
    });
    return;
  }
  $("#cwBody").innerHTML = stepsHtml(5) + `<div class="cw-msg ok">${ic("check-circle")}<div><b>${L("הבדיקה עברה", "The check passed")}</b><span class="sub">${esc(conn.label || prov.name)}${hint ? " · " : ""}${hint ? `<bdi class="ltr">${esc(hint)}</bdi>` : ""}</span></div></div>
    <div class="cw-msg soft">${L("התיבה בתפריט עכשיו, עם כל התיבות של הלשכה — ובשורת הפקודה, לסוכנים ולאוטומציות שיציינו אותה.", "The mailbox is in the menu now, with all the DGO's mailboxes — and on the command line, for agents and automations that name it.")}</div>
    <div class="set-acts"><button class="btn" data-act type="button">${ic("mail")} ${L("פתיחת התיבה", "Open the mailbox")}</button><button class="btn ghost" data-keep type="button">${L("חיבור חשבון נוסף", "Connect another account")}</button></div>`;
  renderSide();
  $("#cwBody").querySelector("[data-act]").onclick = () => openMailbox(CONN.list.find(c => c.id === conn.id) || conn);
  $("#cwBody").querySelector("[data-keep]").onclick = () => stepProvider(provs);
}

/* ── boot ─────────────────────────────────────────────────────────────────────────────────────── */
function bootFailed(e) {
  ACCOUNT_LINE = L("לא מחובר", "Not connected"); renderSide();
  $("#viewTitle").innerHTML = `${ic("mail")} ${L("מייל", "Mail")}`;
  showScreen("list");
  $("#msgTable").innerHTML = `<div class="failbox">${ic("alert")}<b>${L("לא ניתן להתחבר לתיבה", "The mailbox could not be reached")}</b>
    <span class="why"><bdi>${esc(e.message)}</bdi>${e.detail ? ` · <bdi>${esc(e.detail)}</bdi>` : ""}</span>
    <button class="btn" id="bootRetry" type="button">${ic("refresh")} ${SW.retry}</button></div>`;
  $("#statusbar").textContent = "";
  $("#bootRetry").onclick = () => busy($("#bootRetry"), boot);
}
async function loadAccount() {
  const acct = await jf("api/account", { silent: true });
  MODE = acct.mode === "local" ? "local" : "gmail";
  ACCOUNT_LINE = acct.user + (MODE === "local" ? L(" · מקומי", " · local") : " · Gmail");
  renderSide();
}
/* re-read the whole world for the (possibly new) active connection, keeping the screen */
async function rebootData() {
  MSGCACHE.clear(); HIDDEN.clear(); SELECTED.clear(); BUSY_IDS.clear(); ORG = null;
  try { await loadAccount(); } catch (e) { bootFailed(e); return; }
  await Promise.all([loadLabels(), loadLabelMap()]);
  await applyUrl();
}
async function boot() {
  renderGear();
  document.body.dataset.density = DENSITY;
  loadConnections().then(renderSide).catch(() => { /* the menu lists none; the settings screen says why */ });
  try { await loadAccount(); } catch (e) { bootFailed(e); return; }
  await Promise.all([loadLabels(), loadLabelMap()]);
  await applyUrl();
}
/* (THE SHELL'S ACCOUNT CONTRACT is gone: since DGO-1624 the console's bar carries no app's account and sends no
   «platform:connection-changed» / «platform:reload» — this screen's own mailbox menu switches mailboxes, and an older
   console that still sends one reloads the frame when no ack comes. The listener that answered it was removed —
   issues/apps-still-answer-the-shells-account-switch-message-nobody-sends.yaml.) */
/* ONE SEARCH ON THE SCREEN (DGO-1507). Under the console the shell's bar has a search of its own; this
   app offers its search to it, and a shell that takes it answers — from then on the shell's search IS
   this one («חיפוש בדואר» there opens the menu on its search here) and the page's magnifier steps aside.
   A shell that does not answer (an office on an older console) leaves the magnifier where it is.
     out  { type: 'bina:search-offer', app: 'mail', label }
     in   { type: 'bina:search-taken' }  ·  { type: 'bina:search-released' }  ·  { type: 'bina:find', q? } */
function openFind(q) {
  if (!NAV) return;
  if (NAV.open) NAV.open();
  const si = document.querySelector("#sideNav .bnv-search input");
  if (!si) return;
  if (typeof q === "string" && q) { si.value = q; QUERY = q.trim(); }
  si.focus({ preventScroll: true });
}
window.addEventListener("message", ev => {
  if (ev.origin !== location.origin || ev.source !== window.parent) return;
  const d = ev.data;
  if (!d || typeof d !== "object") return;
  if (d.type === "bina:search-taken") document.documentElement.classList.add("shell-search");
  /* the console went full screen: its bar, and the search on it, are gone — the magnifier comes back */
  else if (d.type === "bina:search-released") document.documentElement.classList.remove("shell-search");
  else if (d.type === "bina:find") openFind(d.q);
});
if (EMBEDDED) {
  try { window.parent.postMessage({ type: "bina:search-offer", app: "mail", label: L("חיפוש בדואר", "Search mail") }, location.origin); }
  catch (e) { /* an opaque parent: the page keeps its own search */ }
}
/* @bina-sheet:start */
(function (global) {
  "use strict";
  if (global.binaSheet) return;
  var doc = global.document;
  var CSS = [
    /* the layer over the screen; its dim is a layer of its own, so the sheet never fades with it */
    ".bs-scrim{position:fixed;inset:0;z-index:var(--bs-z,50);display:flex;flex-direction:column;justify-content:flex-end;align-items:center;overscroll-behavior:contain;-webkit-tap-highlight-color:transparent}",
    ".bs-scrim::before{content:\"\";position:absolute;inset:0;background:var(--scrim);opacity:var(--bs-dim,1);transition:opacity .32s ease}",
    ".bs-scrim.bs-out::before{opacity:0}",
    ".bs{--bs-r:22px;--bs-gap:32px;position:relative;box-sizing:border-box;width:100%;max-width:640px;max-height:calc(100% - var(--bs-gap));display:flex;flex-direction:column;background:var(--surface);color:var(--ink);border-radius:var(--bs-r) var(--bs-r) 0 0;box-shadow:var(--shadow-lg);padding-bottom:env(safe-area-inset-bottom,0px);outline:none;touch-action:none;transition:height .32s cubic-bezier(.2,.85,.25,1),transform .32s cubic-bezier(.2,.85,.25,1),opacity .2s ease}",
    ".bs.bs-out{transform:translateY(calc(100% + 40px))}",
    ".bs.bs-drag,.bs.bs-still,.bs-scrim.bs-drag::before,.bs-scrim.bs-still::before{transition:none}",
    /* the grabber: the pill is what the eye finds, the whole strip is what the thumb takes */
    ".bs-grab{display:flex;align-items:center;justify-content:center;flex:none;width:100%;height:22px;margin:0;padding:0;border:0;border-radius:var(--bs-r) var(--bs-r) 0 0;background:none;color:inherit;font:inherit;cursor:grab;touch-action:none}",
    ".bs-grab::before{content:\"\";width:36px;height:4px;border-radius:999px;background:var(--muted);opacity:.5}",
    ".bs-grab:active{cursor:grabbing}",
    ".bs-head{display:flex;align-items:center;gap:10px;flex:none;min-height:48px;padding:0 16px 6px;padding-inline-end:10px;cursor:grab}",
    ".bs.bs-scrolled .bs-head{box-shadow:0 1px 0 var(--line)}",
    ".bs-ic{display:inline-flex;flex:none;color:var(--accent-d)}",
    ".bs-title{flex:1 1 auto;min-width:0;margin:0;font-size:16px;font-weight:700;line-height:1.3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}",
    ".bs-head>:not(.bs-title){flex:none}",
    ".bs-x{display:inline-flex;align-items:center;justify-content:center;width:40px;height:40px;margin:0;padding:0;border:0;border-radius:999px;background:var(--surface-2);color:var(--ink);cursor:pointer}",
    ".bs-x:hover{background:var(--line)}",
    /* ONE track that may shrink below its content: a long line is a grid item's min-content, and an auto track drew it
       past the sheet's own box on a phone (Azaria, group msg 3631) */
    ".bs-body{flex:1 1 auto;min-height:0;overflow:hidden;overscroll-behavior:contain;touch-action:none;display:grid;grid-template-columns:minmax(0,1fr);gap:12px;align-content:start;padding:4px 16px 16px}",
    ".bs-body>*{min-width:0}",
    ".bs.bs-top .bs-body{overflow-y:auto;touch-action:pan-y}",
    ".bs-foot{flex:none;display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:10px 16px 12px;border-top:1px solid var(--line);background:var(--surface);border-radius:0}",
    "@media (pointer:coarse){.bs-x{width:44px;height:44px}}",
    /* a wide screen with a mouse: a dialog in the middle */
    "@media (min-width:761px) and (hover:hover) and (pointer:fine){" +
      ".bs-scrim{justify-content:center;padding:16px;box-sizing:border-box}" +
      ".bs{width:min(480px,100%);height:auto!important;max-height:86%;border-radius:16px;padding-bottom:0;touch-action:auto}" +
      ".bs.bs-small{width:min(380px,100%)}" +
      ".bs.bs-out{transform:translateY(10px) scale(.98);opacity:0}" +
      ".bs-grab{display:none}" +
      ".bs-head{padding-top:12px;cursor:auto}" +
      ".bs-body{overflow-y:auto;touch-action:auto}" +
      ".bs-foot{border-radius:0 0 16px 16px}}",
    /* where a hand drags the sheet closed, the X is one control too many (group msg 7647: «האיקס מיותר אם אפשר
       לגרור»): the drag, a tap beside the sheet and «back» close it. It stays for a screen reader and a keyboard —
       and is drawn the moment a key reaches it. The query is the dialog's own, turned over: one rule or the other */
    "@media not all and (min-width:761px) and (hover:hover) and (pointer:fine){" +
      ".bs-x:not(:focus-visible){position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}}",
    "@media (prefers-reduced-motion:reduce){.bs,.bs-scrim::before{transition:none!important}}",
  ].join("\n");

  var mq = function (q) { return global.matchMedia ? global.matchMedia(q) : { matches: false }; };
  var RM = mq("(prefers-reduced-motion: reduce)");
  var WIDE = mq("(min-width: 761px) and (hover: hover) and (pointer: fine)");
  var still = function () { return !!RM.matches; };
  var sheetMode = function () { return !WIDE.matches; };
  var L = function (he, en) { return typeof global.L === "function" ? global.L(he, en) : he; };
  var now = function () { return global.performance && performance.now ? performance.now() : Date.now(); };
  var live = new WeakMap();          // scrim -> its state
  var memo = new WeakMap();          // container -> what the open sheet was (a re-render keeps it)
  var opened = [];                   // the open sheets, the newest last (Esc closes the newest)
  var FIELD = "input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=button]):not([type=submit]),textarea,select,[contenteditable=true]";
  var FOCUSABLE = "a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),iframe,summary,[tabindex]:not([tabindex='-1'])";

  function style() {
    if (doc.getElementById("bina-sheet-style")) return;
    var s = doc.createElement("style");
    s.id = "bina-sheet-style";
    s.textContent = CSS;
    (doc.head || doc.documentElement).appendChild(s);
  }

  // ── heights, measured off the sheet's own layout ───────────────────────────────────────────────
  // what the body's content takes: the lowest edge of what it shows, not its scrollHeight — that never drops below the
  // body's own box, so a sheet whose content shrank (a fold closed) would never come back down to it
  function contentH(b) {
    if (!b) return 0;
    var cs = global.getComputedStyle(b), top = b.getBoundingClientRect().top, low = 0;
    var walk = function (el) {
      for (var c = el.firstElementChild; c; c = c.nextElementSibling) {
        if (global.getComputedStyle(c).display === "contents") { walk(c); continue; }
        var r = c.getBoundingClientRect();
        if (r.height > 0 && r.bottom - top > low) low = r.bottom - top;
      }
    };
    walk(b);
    return Math.ceil((low ? low + b.scrollTop : parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0));
  }
  function measure(s) {
    var H = s.scrim.clientHeight;
    var gap = parseFloat(global.getComputedStyle(s.bs).getPropertyValue("--bs-gap")) || 32;
    var full = Math.max(0, H - gap);
    var chrome = 0, kids = s.bs.children;
    for (var i = 0; i < kids.length; i++) if (kids[i] !== s.body) chrome += kids[i].offsetHeight;
    var cs = global.getComputedStyle(s.bs);
    chrome += (parseFloat(cs.paddingTop) || 0) + (parseFloat(cs.paddingBottom) || 0);
    var natural = chrome + contentH(s.body);
    var fit = Math.min(full, Math.ceil(natural));
    var half = Math.round(H * 0.5);
    // PEEK: everything that stays in sight (the grabber, the head, the footer) and the body's first row whole — with the
    // footer left out, it took the row's room and the peek showed half a search box (the simulation's own picture)
    var first = s.body && s.body.firstElementChild;
    var pad = s.body ? parseFloat(global.getComputedStyle(s.body).paddingTop) || 0 : 0;
    var peek = Math.max(96, Math.ceil(chrome + pad + (first ? Math.min(first.offsetHeight, 56) : 40) + 12));
    var allow = s.bs.hasAttribute("data-bs-detents") ? s.bs.getAttribute("data-bs-detents") : "peek half";
    var d = {};
    if (fit <= half + 48) d.fit = fit;                 // a short sheet: its own height, and down closes it
    else {
      if (/\bpeek\b/.test(allow) && peek < half - 48) d.peek = peek;
      if (/\bhalf\b/.test(allow) && half < fit - 48) d.half = half;
      d[fit >= full - 1 ? "full" : "fit"] = fit;
    }
    s.d = d; s.H = H;
    s.top = names(s).pop();
  }
  function names(s) {
    return Object.keys(s.d).sort(function (a, b) { return s.d[a] - s.d[b]; });
  }
  function openName(s) {
    var o = s.bs.getAttribute("data-bs-open") || "half";
    if (o === "full" || o === "top") return s.top;
    return s.d[o] != null ? o : s.d.half != null ? "half" : s.top;
  }
  function nearest(s, h) {
    var best = s.top, dist = Infinity;
    names(s).forEach(function (n) { var x = Math.abs(s.d[n] - h); if (x < dist) { dist = x; best = n; } });
    return best;
  }
  function dim(s, h) {
    var ref = s.d.half != null ? s.d.half : s.d[s.top] || 1;
    s.scrim.style.setProperty("--bs-dim", Math.max(0, Math.min(1, h / ref)).toFixed(3));
  }

  // ── settle on a height ─────────────────────────────────────────────────────────────────────────
  function set(s, name, anim) {
    if (!sheetMode()) { s.cur = ""; s.bs.style.height = ""; s.bs.classList.add("bs-top"); s.scrim.style.removeProperty("--bs-dim"); remember(s); return; }
    if (s.d[name] == null) name = s.top;
    s.cur = name; s.h = s.d[name];
    if (!anim) { s.bs.classList.add("bs-still"); s.scrim.classList.add("bs-still"); }
    s.bs.style.height = s.h + "px";
    s.bs.classList.toggle("bs-top", name === s.top);
    s.bs.setAttribute("data-bs-at", name);
    if (name !== s.top && s.body && s.body.scrollTop) { s.body.scrollTop = 0; s.bs.classList.remove("bs-scrolled"); }
    dim(s, s.h);
    if (!anim) { void s.bs.offsetHeight; s.bs.classList.remove("bs-still"); s.scrim.classList.remove("bs-still"); }
    remember(s);
    s.scrim.dispatchEvent(new CustomEvent("bina-sheet", { bubbles: true, detail: { at: name, h: s.h, d: s.d } }));
  }
  function relayout(s) {
    if (s.raf || s.closing) return;
    s.raf = global.requestAnimationFrame(function () {
      s.raf = 0;
      if (s.closing || !s.scrim.isConnected || (s.g && s.g.mode === "drag")) return;
      // while a field is being typed in, the sheet keeps its height: a search that hides rows must not pull it down
      // under the keyboard
      var a = doc.activeElement;
      if (a && s.bs.contains(a) && a.matches && a.matches(FIELD) && s.cur) return;
      // a sheet at its top stays at its top: a fold opened in a short sheet (only FIT) gives it new heights, and the
      // nearest to the old one was PEEK — it shrank and hid the rows just opened (the second reader's finding)
      var was = s.cur, h = s.h, wasTop = !!was && was === s.top;
      measure(s);
      // no height yet: it was the dialog of a wide window until now, and opens as a sheet does
      set(s, !was ? openName(s) : wasTop ? s.top : s.d[was] != null ? was : nearest(s, h), true);
    });
  }
  function remember(s) {
    var m = s.box && memo.get(s.box);
    if (!m || m.s !== s) return;
    // «at its top» is a choice only where there was another height: a one-row «checking…» sheet has just its own, and
    // when its list arrives it opens as a list does, at half
    m.cur = s.cur; m.top = !!s.cur && s.cur === s.top && names(s).length > 1; m.scroll = s.body ? s.body.scrollTop : 0; m.ret = s.ret;
  }
  // what takes the focus is brought into sight: a chosen row far down the list, a field under the fold. Below the top the
  // content does not scroll, so the sheet goes to its top first. Never under a finger: a tapped row is in sight already
  function bring(s, el) {
    var b = s.body;
    if (!b || el === b || !b.contains(el)) return;
    var r = el.getBoundingClientRect(), v = b.getBoundingClientRect();
    if (!r.height || (r.top >= v.top - 1 && r.bottom <= v.bottom + 1)) return;
    if (sheetMode() && s.cur !== s.top) set(s, s.top, !still());
    b.scrollTop += r.top - v.top - Math.max(0, (Math.min(v.height, b.clientHeight) - r.height) / 3);
  }

  // ── the person's hand: a touch anywhere on the sheet, a mouse or a pen on its grabber or head ────
  function begin(s, x, y, target, touch) {
    s.g = { x0: x, y0: y, h0: s.h, touch: touch, mode: "", target: target, pts: [], pid: null };
  }
  function decide(s, g, dy) {
    var t = g.target;
    if (t && t.closest && t.closest("[data-bs-nodrag],input[type=range],textarea")) return "no";
    var b = s.body;
    if (!b || !b.contains(t)) return "drag";                        // the grabber, the head, the footer
    if (s.cur !== s.top) return "drag";                             // below the top the content does not scroll
    if (b.scrollHeight <= b.clientHeight + 1) return "drag";        // nothing to scroll: the sheet moves
    if (dy > 0 && b.scrollTop <= 0) return "drag";                  // at its own top, a pull down is the sheet's
    return "scroll";
  }
  // `t` is the EVENT's own time (`e.timeStamp`), never the time this code ran: a busy page receives a phone's touches
  // in batches, and timed by its handler a flick read as a slow drag (measured on the HP at load 37: six moves over
  // 517 ms, the release 119 ms after the last, for a gesture of under 100 ms)
  var at = function (e) { return e && e.timeStamp > 0 ? e.timeStamp : now(); };
  function move(s, x, y, t) {
    var g = s.g;
    if (!g || g.mode === "no" || g.mode === "scroll") return false;
    var dx = x - g.x0, dy = y - g.y0;
    if (!g.mode) {
      if (Math.abs(dy) < 6 && Math.abs(dx) < 6) return false;
      if (Math.abs(dx) > Math.abs(dy)) { g.mode = "no"; return false; }
      g.mode = decide(s, g, dy);
      if (g.mode !== "drag") return false;
      // from where the hand is now, so the sheet does not jump by the few pixels it took to decide
      g.h0 = s.bs.getBoundingClientRect().height; g.y0 = y;
      s.bs.classList.add("bs-drag"); s.scrim.classList.add("bs-drag");
      if (doc.activeElement && s.bs.contains(doc.activeElement) && doc.activeElement.matches(FIELD)) doc.activeElement.blur();
    }
    var top = s.d[s.top], h = g.h0 - (y - g.y0);
    if (h > top) h = top + Math.min(24, (h - top) * 0.2);           // past the top it resists, and stops
    if (h < 0) h = 0;
    s.h = h; s.bs.style.height = h + "px"; dim(s, h);
    g.pts.push([y, t]); if (g.pts.length > 8) g.pts.shift();
    return true;
  }
  function velocity(pts, tEnd) {                                   // px a ms over the last 100 ms; + is down
    if (pts.length < 2) return 0;
    var last = pts[pts.length - 1], i = pts.length - 2;
    if (tEnd - last[1] > 100) return 0;                             // the hand stopped before it let go: no flick
    while (i > 0 && last[1] - pts[i - 1][1] <= 100) i--;
    var dt = last[1] - pts[i][1];
    return dt > 0 ? (last[0] - pts[i][0]) / dt : 0;
  }
  function end(s, cancelled, t) {
    var g = s.g; s.g = null;
    if (!g || g.mode !== "drag") return;
    s.bs.classList.remove("bs-drag"); s.scrim.classList.remove("bs-drag");
    // the browser may still send the tap's click after a short drag (under its own tap slop), and later than a
    // zero timer: it is swallowed by the next click, or forgotten after 400 ms
    s.swallow = true; global.clearTimeout(s.swT); s.swT = global.setTimeout(function () { s.swallow = false; }, 400);
    var v = cancelled ? 0 : velocity(g.pts, t), h = s.h, ns = names(s), target = null;
    if (cancelled) target = s.cur;
    else if (v > 0.5) {                                             // a flick down: one height lower, closed from the lowest
      for (var i = ns.length - 1; i >= 0; i--) if (s.d[ns[i]] < h - 4) { target = ns[i]; break; }
    } else if (v < -0.5) {                                          // a flick up: one height higher
      target = s.top;
      for (var j = 0; j < ns.length; j++) if (s.d[ns[j]] > h + 4) { target = ns[j]; break; }
    } else {
      target = nearest(s, h);
      if (h < s.d[ns[0]] * 0.5) target = null;                      // let go well below the lowest: closed
    }
    if (target) set(s, target, true); else dismiss(s);
  }
  function cycle(s) {                                               // the grabber's tap, Enter, Space: one height up
    if (!sheetMode() || s.closing) return;
    var ns = names(s), i = ns.indexOf(s.cur);
    set(s, i >= 0 && i < ns.length - 1 ? ns[i + 1] : openName(s), true);
  }
  function trap(s, e) {
    // what can take the focus NOW: a row inside a closed fold is not laid out (content-visibility), yet has a parent
    var all = [].filter.call(s.bs.querySelectorAll(FOCUSABLE), function (el) {
      return el === doc.activeElement || (el.checkVisibility ? el.checkVisibility() : el.offsetParent !== null);
    });
    if (!all.length) { e.preventDefault(); return; }
    var first = all[0], last = all[all.length - 1], a = doc.activeElement;
    if (e.shiftKey && (a === first || !s.bs.contains(a))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (a === last || !s.bs.contains(a))) { e.preventDefault(); first.focus(); }
  }
  function dismiss(s) {
    if (s.closing) return;
    if (s.opts.onClose) s.opts.onClose();
    // an app that forgot to close it after its own state changed still sees it go
    if (!s.closing && s.scrim.isConnected) close(s.scrim);
  }

  // the sheet a hand is moving NOW: an app that re-renders its container mid-drag mounts a new sheet, while the
  // finger's events keep going to the one it touched — they are passed on to its successor
  function latest(s) { while (s.next) s = s.next; return s; }
  function wire(s) {
    var bs = s.bs;
    // a new touch is a new act: what a drag left to swallow is over, or the tap right after it was lost
    var fresh = function () { s.swallow = false; global.clearTimeout(s.swT); };
    bs.addEventListener("touchstart", function (e) {
      fresh();
      if (e.touches.length !== 1 || !sheetMode() || s.closing) {
        // a second finger ends the first one's drag on a height, never left between two
        if (s.g && s.g.mode === "drag") end(s, true, at(e)); else s.g = null;
        return;
      }
      begin(s, e.touches[0].clientX, e.touches[0].clientY, e.target, true);
    }, { passive: true });
    bs.addEventListener("touchmove", function (e) {
      var c = latest(s);
      if (!c.g || !c.g.touch || e.touches.length !== 1) return;
      if (move(c, e.touches[0].clientX, e.touches[0].clientY, at(e)) && e.cancelable) e.preventDefault();
    }, { passive: false });
    bs.addEventListener("touchend", function (e) { var c = latest(s); if (c.g && c.g.touch) end(c, false, at(e)); });
    bs.addEventListener("touchcancel", function (e) { var c = latest(s); if (c.g && c.g.touch) end(c, true, at(e)); });
    bs.addEventListener("pointerdown", function (e) {
      if (e.pointerType === "touch" || e.button !== 0 || !sheetMode() || s.closing) return;
      fresh();
      var t = e.target, hold = t.closest(".bs-grab,.bs-head");
      if (!hold || t.closest(".bs-head button,.bs-head a,.bs-head input,.bs-head select")) return;
      begin(s, e.clientX, e.clientY, t, false);
      s.g.pid = e.pointerId;
      // held by the grabber (or the head) itself: a pointer held by the sheet sends its click to the sheet, and a
      // mouse's click on the grabber did nothing
      try { hold.setPointerCapture(e.pointerId); } catch (_) { /* a pointer already gone */ }
    });
    bs.addEventListener("pointermove", function (e) {
      var c = latest(s);
      if (!c.g || c.g.touch || e.pointerId !== c.g.pid) return;
      // no button is held: it was let go where this sheet could not hear it (a re-render mid-drag drops the capture)
      if (!e.buttons) { end(c, true, at(e)); return; }
      move(c, e.clientX, e.clientY, at(e));
    });
    bs.addEventListener("pointerup", function (e) { var c = latest(s); if (c.g && !c.g.touch && e.pointerId === c.g.pid) end(c, false, at(e)); });
    bs.addEventListener("pointercancel", function (e) { var c = latest(s); if (c.g && !c.g.touch && e.pointerId === c.g.pid) end(c, true, at(e)); });
    // a mouse's wheel in a narrow window: below the top the content does not scroll, so the wheel down raises the
    // sheet to its top, where it does
    bs.addEventListener("wheel", function (e) {
      if (sheetMode() && !s.closing && s.cur && s.cur !== s.top && e.deltaY > 0) { e.preventDefault(); set(s, s.top, !still()); }
    }, { passive: false });
    // a drag that moved the sheet is not also a tap on what it began on
    bs.addEventListener("click", function (e) {
      if (s.swallow) { s.swallow = false; e.preventDefault(); e.stopPropagation(); return; }
      if (e.target.closest("[data-bs-close]")) { e.preventDefault(); dismiss(s); }
    }, true);
    s.grab.addEventListener("click", function (e) { e.preventDefault(); cycle(s); });
    s.scrim.addEventListener("click", function (e) { if (e.target === s.scrim && !s.closing) dismiss(s); });
    if (s.body) s.body.addEventListener("scroll", function () {
      s.bs.classList.toggle("bs-scrolled", s.body.scrollTop > 0); remember(s);
    }, { passive: true });
    // what changes the sheet's own height: a fold opened or closed
    bs.addEventListener("toggle", function () { relayout(s); }, true);
    bs.addEventListener("focusin", function (e) {
      var field = e.target.matches && e.target.matches(FIELD);
      if (field && sheetMode() && s.cur && s.cur !== s.top) set(s, s.top, !still());
      // a field always; another focus when the app gives it as the sheet opens, or the keyboard moves it — not the one
      // a re-render gives back (he may have scrolled on), nor a finger's
      if (field || s.first || s.tab) bring(s, e.target);
    });
    bs.addEventListener("keydown", function (e) {
      if (e.key !== "Tab") return;
      s.tab = true; global.setTimeout(function () { s.tab = false; }, 0);
      trap(s, e);
    });
  }

  var ro = global.ResizeObserver ? new ResizeObserver(function (es) {
    es.forEach(function (en) { var s = live.get(en.target); if (s) relayout(s); });
  }) : null;
  function watch(box) {
    // the container lost its sheet without `close` (the app emptied it): the next one is a new opening
    if (!global.MutationObserver) return null;
    var mo = new MutationObserver(function () {
      var m = memo.get(box);
      if (m && m.open && !box.querySelector(":scope > .bs-scrim")) m.open = false;
    });
    mo.observe(box, { childList: true });
    return mo;
  }

  function mount(scrim, opts) {
    if (!scrim || !scrim.querySelector) return null;
    style();
    var had = live.get(scrim);
    if (had) { if (opts) had.opts = opts; return had.api; }
    var bs = scrim.querySelector(".bs");
    if (!bs) return null;
    var s = { scrim: scrim, bs: bs, box: scrim.parentNode, opts: opts || {}, d: {}, cur: "", h: 0, top: "",
              body: bs.querySelector(".bs-body"), head: bs.querySelector(".bs-head"), grab: bs.querySelector(".bs-grab") };
    if (!s.grab) {
      s.grab = doc.createElement("button");
      s.grab.type = "button"; s.grab.className = "bs-grab";
      bs.insertBefore(s.grab, bs.firstChild);
    }
    s.grab.setAttribute("aria-label", L("שינוי גובה החלון", "Resize the sheet"));
    s.grab.title = L("גרירה לשינוי הגובה, הקשה להגדלה", "Drag to resize, tap to grow");
    if (!bs.hasAttribute("tabindex")) bs.tabIndex = -1;
    s.api = {
      el: bs, snap: function (n) { set(s, n, !still()); }, close: function () { close(scrim); },
      at: function () { return s.cur; }, heights: function () { var o = {}; for (var k in s.d) o[k] = s.d[k]; o.screen = s.H; return o; },
    };
    live.set(scrim, s);
    wire(s);
    var key = scrim.getAttribute("data-bs-key") || "";
    var m = s.box && memo.get(s.box);
    var again = !!(key && m && m.open && m.key === key);
    // what the open sheet was, read BEFORE this one's first `set` writes the memo over it (it wrote the new, empty
    // list's scroll 0 there, and the re-render lost the place — the second reader's finding)
    var was = again ? { cur: m.cur, top: m.top, scroll: m.scroll, ret: m.ret } : null, old = m && m.s;
    s.ret = again ? was.ret : doc.activeElement;
    if (s.box) {
      if (!m) { m = { mo: watch(s.box) }; memo.set(s.box, m); }
      m.key = key; m.open = true; m.s = s; m.ret = s.ret;
    }
    // the sheet this one replaced (the app re-rendered its container) is let go
    if (old && old !== s && !old.scrim.isConnected) { if (ro) ro.unobserve(old.scrim); live.delete(old.scrim); }
    opened = opened.filter(function (o) { return o.scrim.isConnected; }); opened.push(s);
    measure(s);
    if (ro) ro.observe(scrim);
    s.first = !again; global.setTimeout(function () { s.first = false; }, 0);       // the app's own focus follows at once
    if (again) {
      // at its top it stays at its top, whatever that is now: more rows turn a FIT sheet into a FULL one
      set(s, was.top ? s.top : sheetMode() && s.d[was.cur] != null ? was.cur : openName(s), false);
      if (s.body && was.scroll && (!sheetMode() || s.cur === s.top)) {
        s.body.scrollTop = was.scroll; s.bs.classList.toggle("bs-scrolled", s.body.scrollTop > 0); remember(s);
      }
      // a hand still on the sheet it replaced goes on moving this one, from where it is
      if (old && old !== s && old.g && !old.closing) {
        s.g = old.g; old.next = s;
        if (s.g.mode === "drag") {
          s.h = old.h; s.bs.style.height = s.h + "px"; dim(s, s.h);
          s.bs.classList.add("bs-drag"); s.scrim.classList.add("bs-drag");
        }
      }
    } else {
      set(s, openName(s), false);
      // the dialog takes the focus (no ring: .bs draws no outline), so Tab walks the sheet and never the page behind
      // it; a focus the app gives its own content after mounting (a field, the chosen row) comes later and wins
      if (!bs.contains(doc.activeElement)) { try { bs.focus({ preventScroll: true }); } catch (_) { /* an old engine */ } }
      if (!still()) {                                               // in from below (a dialog: in place)
        s.bs.classList.add("bs-still", "bs-out"); s.scrim.classList.add("bs-still", "bs-out");
        void s.bs.offsetHeight;
        s.bs.classList.remove("bs-still", "bs-out"); s.scrim.classList.remove("bs-still", "bs-out");
      }
    }
    return s.api;
  }

  function close(target, then) {
    var scrim = target && target.classList && target.classList.contains("bs-scrim") ? target
      : target && target.querySelector ? target.querySelector(":scope > .bs-scrim") : null;
    if (!scrim) { if (then) then(); return; }
    var s = live.get(scrim), box = scrim.parentNode, m = box && memo.get(box);
    if (m && (!s || m.s === s)) m.open = false;
    if (!s) { scrim.remove(); if (then) then(); return; }
    if (s.closing) return;
    s.closing = true; s.g = null;
    scrim.style.pointerEvents = "none";
    opened = opened.filter(function (o) { return o !== s; });
    var ret = s.ret;
    if (ret && ret.isConnected && ret.focus && s.bs.contains(doc.activeElement)) { try { ret.focus({ preventScroll: true }); } catch (_) { /* gone */ } }
    var done = function () {
      if (s.gone) return;
      s.gone = true;
      if (ro) ro.unobserve(scrim);
      live.delete(scrim);
      scrim.remove();
      if (then) then();
    };
    if (still() || !scrim.isConnected) return done();
    s.bs.classList.remove("bs-drag", "bs-still"); scrim.classList.remove("bs-drag", "bs-still");
    s.bs.classList.add("bs-out"); scrim.classList.add("bs-out");
    s.bs.addEventListener("transitionend", function (e) { if (e.target === s.bs && e.propertyName === "transform") done(); });
    global.setTimeout(done, 400);
  }

  doc.addEventListener("keydown", function (e) {
    if (e.key !== "Escape" || e.defaultPrevented) return;
    for (var i = opened.length - 1; i >= 0; i--) {
      var s = opened[i];
      // handled: an app's own Escape (one that checks defaultPrevented) does not also act on this key
      if (s.scrim.isConnected && !s.closing) { e.preventDefault(); dismiss(s); return; }
    }
  });
  if (doc.head) style();

  global.binaSheet = {
    mount: mount,
    close: close,
    snap: function (scrim, name) { var s = live.get(scrim); if (s) set(s, name, !still()); },
    state: function (scrim) { var s = live.get(scrim); return s ? { at: s.cur, h: s.h, heights: s.api.heights(), top: s.top } : null; },
  };
})(window);
/* @bina-sheet:end */

boot();
