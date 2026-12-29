/* computers — the fleet screen. Hebrew RTL, relative URLs only.
 *
 * Two rules this file follows because breaking them is invisible until it is expensive:
 *
 *   · EVERY request is RELATIVE (`api/computers`, not `/api/computers`). The console embeds this app
 *     at /a/computers/ and injects <base href>; an absolute path addresses the CONSOLE's origin, so
 *     the app would silently talk to the shell's routes instead of its own.
 *   · a machine's state is never optimistic. Nothing here paints green because a POST returned 200:
 *     green is what the SSH probe answered, and the probe is re-run after every change.
 */
"use strict";

const $ = (id) => document.getElementById(id);
// numbers and times in the office's locale (context/dgo/platform-language.md)
const LOC = L("he-IL", "en-US");
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g,
  (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// `herd`: every office's computer (api/herd) · `hd`: what each one's services said, by where ·
// `sshOf`/`matched`: the SSH machine that IS a herd computer, folded into its row (one row per computer)
const S = { computers: [], key: null, local: null, execId: null, authId: null, busy: false, at: 0,
            herd: [], hd: {}, office: "", herdErr: "", sshOf: {}, matched: new Set(), view: "fleet", where: "", tab: "res" };

// `he` is the word a person reads, in the office's language (L, bina-lang.js — loaded first by index.html)
const STATE = {
  ok: { cls: "ok", he: L("מחובר", "Connected") },
  needs_action: { cls: "need", he: L("ממתין לאישור", "Awaiting approval") },   // waits for a PERSON: violet, as its figure above is
  error: { cls: "bad", he: L("שגיאה", "Error") },
  no_ssh: { cls: "unset", he: L("ללא SSH", "No SSH") },        // the office's own machine, by the office's choice
  missing: { cls: "bad", he: L("לא זמין", "Unavailable") },
  unknown: { cls: "unset", he: L("לא נבדק", "Not checked") },
};
const stateOf = (c) => STATE[c.state] || (c.ok ? STATE.ok : STATE.unknown);
// the SSH table's columns: each cell repeats its column's name for the phone's stacked rows (data-th)
const TH = { state: L("מצב", "State"), computer: L("מחשב", "Computer"), system: L("מערכת", "System"), load: L("עומס", "Load"),
             memory: L("זיכרון", "Memory"), disk: L("דיסק", "Disk"), actions: L("פעולות", "Actions") };
// A machine is read by its NAME; where it is reached (user@address:port) and what it calls itself are one
// hover away (UI law 3, DGO-387). A machine added without a name was labelled `user@address`: its own
// hostname reads better, once it has answered.
const bareLabel = (c) => !c.label || c.label === `${c.user}@${c.host}`;
const nameOf = (c) => (bareLabel(c) && c.hostname ? c.hostname : c.label || c.host);
// …and the built-in machine has no address to give: its `host` is the engine network's gateway, which
// local_computer() (app.py) keeps out of what a person reads
const whereTip = (c) => [c.builtin ? "" : `${c.user}@${c.host}:${c.port}`,
  c.hostname && c.hostname !== nameOf(c) ? L("שם במחשב: ", "Name on the computer: ") + c.hostname : ""].filter(Boolean).join(" · ");

function bytes(n) {
  if (n == null) return "—";
  const g = n / 1073741824;
  if (g >= 1) return g.toFixed(1).replace(/\.0$/, "") + " GB";
  return Math.round(n / 1048576) + " MB";
}
const pct = (n) => (n == null ? "" : Number(n).toFixed(0) + "%");
// (one is said as one: a machine of one core read «1 ליבות»)
const cores = (n) => (Number(n) === 1 ? L("ליבה אחת", "one core") : `<bdi>${n}</bdi> ${L("ליבות", "cores")}`);
function bar(percent) {
  if (percent == null) return "";
  const cls = percent >= 90 ? "bad" : percent >= 75 ? "warn" : "";
  return `<div class="bar"><i class="${cls}" style="width:${Math.min(100, percent)}%"></i></div>`;
}
/** "up 13 weeks, 6 days, 19 hours" -> "13 ש׳ 6 י׳ 19 ש׳" — Hebrew, abbreviated.
 *
 * The raw value is `uptime -p` (or /proc/uptime seconds) and it is ENGLISH on every machine, because
 * it is a program's output and not a fact: a Hebrew screen printing "1 hour, 17 minutes" is showing
 * the operator a language the rest of the page is not in. So the string is PARSED and re-rendered,
 * and one we cannot parse is passed through unchanged rather than blanked — a machine whose uptime we
 * cannot name is still a machine with an uptime.
 *
 * The output is returned as HTML with EACH value+unit wrapped in .num (direction:ltr, isolate),
 * never the whole string: the cell is Hebrew, and setting `direction:ltr` on the cell itself is what
 * turns "1 ש׳ 20 דק׳" into a reordered jumble. Isolation per pair keeps every number intact and the
 * reading order Hebrew.
 */
// (in an English office the same short units, in English: the parse is the point, not the language)
const U = { y: L("שנים", "y"), mo: L("חוד׳", "mo"), w: L("שב׳", "w"), d: L("ימ׳", "d"), h: L("שע׳", "h"),
            m: L("דק׳", "min"), s: L("שנ׳", "s") };
const HE_UNITS = [[/^years?/, U.y], [/^months?/, U.mo], [/^weeks?/, U.w], [/^days?/, U.d],
                  [/^hours?/, U.h], [/^minutes?/, U.m], [/^mins?/, U.m], [/^seconds?/, U.s]];
const hePart = (n, unit) => `<bdi>${n} ${unit}</bdi>`;
function uptimeHe(raw) {
  const s = (raw == null ? "" : String(raw)).trim();
  if (!s) return "—";
  // `uptime` prints a CLOCK before the interesting part (" 14:13:55 up 97 days, 19:47, 1 user, load
  // average: …"), and the fields after it are not durations either. So the uptime is defined as what
  // sits between `up` and the first of `user`/`load average` — reading the first HH:MM in the whole
  // string instead reported the time of day as "hours of uptime".
  let n = s.replace(/^up\s+/i, "").split(/\d+\s*users?|load\s+average/i)[0].trim();
  const afterUp = s.match(/(?:^|\sup)\s+(.+)$/i);
  if (afterUp) n = afterUp[1].split(/\d+\s*users?|load\s+average/i)[0].trim();
  if (/^\d+$/.test(n)) {                        // bare seconds: the /proc/uptime fallback
    const secs = +n, d = Math.floor(secs / 86400), h = Math.floor((secs % 86400) / 3600),
          mi = Math.floor((secs % 3600) / 60);
    if (d) return `${hePart(d, U.d)} ${hePart(h, U.h)}`;
    return h ? `${hePart(h, U.h)} ${hePart(mi, U.m)}` : hePart(mi, U.m);
  }
  const parts = [];
  // A unit can arrive with punctuation welded to it ("days,") — match letters only. Matching the
  // comma makes the unit unrecognisable and the field then vanishes with no error anywhere.
  const re = /(\d+)\s*([A-Za-z]+)/g;
  let m;
  while ((m = re.exec(n))) {
    const unit = HE_UNITS.find(([rx]) => rx.test(m[2].toLowerCase()));
    if (unit) parts.push(hePart(m[1], unit[1]));
  }
  const hm = n.match(/(\d+):(\d{2})/);          // "19:47" — hours and minutes in one token
  if (hm) parts.push(hePart(+hm[1], U.h), hePart(+hm[2], U.m));
  return parts.length ? parts.slice(0, 2).join(" ") : esc(s);      // the two leading units say it
}
const shortLoad = (l) => (l == null || l === "" ? "—" : String(l).trim().split(/\s+/).slice(0, 3).join(" · "));

function alertBox(kind, html) {
  const cls = kind === "bad" ? "bad" : kind === "warn" ? "warn" : kind === "ok" ? "ok" : "";
  return `<div class="callout ${cls}">${html}</div>`;
}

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
async function api(path, opt) {
  const r = await fetch(path, opt).catch(binaNoAnswer);
  const body = await r.json().catch(() => null);
  return { ok: r.ok, status: r.status, d: r.status ? body : { error: binaSaid(0) } };
}
const postJson = (path, body) => api(path,
  { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

// What a row can do. The FIRST action of a row's state is worded and the rest are icon buttons
// whose title says what will happen: four worded buttons stood in three lines beside one-line cells.
const ACTS = {
  exec: { he: L("הרצת פקודה", "Run a command"), tip: L("הרצת פקודה במחשב הזה ב־SSH", "Run a command on this computer over SSH") },
  // the terminal screen, served by this app (DGO-1800): a live shell on this machine, as the person who opened it
  term: { he: L("טרמינל", "Terminal"), tip: L("שורת פקודה חיה על המחשב הזה — נפתחת במסך הטרמינל", "A live command line on this computer — opens in the terminal screen"), d: "M4 6l5 6-5 6M12 18h7" },
  auth: { he: L("אישור המפתח", "Approve the key"), tip: L("הפקודה שמאשרת את מפתח הלשכה במחשב הזה", "The command that approves the DGO's key on this computer"),
          d: "M21 2l-2 2m-7.6 7.6a5.5 5.5 0 1 1-7.8 7.8 5.5 5.5 0 0 1 7.8-7.8zm0 0L15.5 7.5m0 0l3 3L22 7l-3-3m-3.5 3.5L19 4" },
  audit: { he: L("אבטחה", "Security"), tip: L("בדיקת האבטחה של המחשב עצמו: SSH, חומת אש, עדכונים ופורטים פתוחים", "A security check of the computer itself: SSH, firewall, updates and open ports"),
           d: "M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" },
  probe: { he: L("בדיקה", "Check"), tip: L("קריאה מחודשת של מצב המחשב הזה עכשיו", "Read this computer's state again now"), d: "M21 12a9 9 0 1 1-3-6.7M21 4v4h-4" },
  del: { he: L("מחיקה", "Remove"), tip: L("הסרת המחשב מהרשימה — המחשב עצמו לא נגע", "Remove the computer from the list — the computer itself is not touched"), cls: "danger",
         d: "M3 6h18M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M10 11v6M14 11v6" },
};

// ── the herd: one row per computer ──────────────────────────────────────────────────────────────
const herdComputer = (where) => (S.herd || []).find((c) => c.where === where) || null;
// a herd computer's name as a person reads it: `label` is the data (an SSH machine is matched by it), `label_en` the
// office's English name beside it (herd.py)
const herdName = (c) => (c ? L(c.label, c.label_en) : "");
const sshOf = (where) => (S.sshOf || {})[where] || null;
const norm = (s) => String(s == null ? "" : s).trim().toLowerCase();

/** Which SSH machine IS which herd computer. The office's own machine is the built-in instance; a linked
 *  office's computer is the SSH machine with its hostname (as its machine service reports it), or whose
 *  label is the office's name or id. A machine matched here leaves the SSH list and lives in the herd row
 *  — the owner's «every dgo shows his computer», once, not as a herd row and an SSH row of one machine. */
function match() {
  const ssh = S.computers || [];
  S.sshOf = {};
  S.matched = new Set();
  const own = ssh.find((x) => x.builtin);
  if (own) { S.sshOf.local = own; S.matched.add(own.id); }
  for (const c of S.herd || []) {
    if (c.local) continue;
    const h = S.hd[c.where] || {}, hn = norm(h.ov && h.ov.host && h.ov.host.hostname);
    const hit = ssh.find((x) => !x.builtin && !S.matched.has(x.id) &&
      ((hn && norm(x.hostname) === hn) || norm(x.label) === norm(c.label) || norm(x.label) === norm(c.office)));
    if (hit) { S.sshOf[c.where] = hit; S.matched.add(hit.id); }
  }
}

async function loadHerd() {
  const r = await api("api/herd");
  if (r.ok && r.d && Array.isArray(r.d.computers)) {
    S.herd = r.d.computers;
    S.office = r.d.office || "";
    S.herdErr = "";
  } else {
    S.herdErr = (r.d && r.d.error) || binaSaid(r.status);
    if (!S.herd.length) S.herd = [{ where: "local", office: "", label: L("המחשב הזה", "This computer"), local: true, gives: {} }];
  }
  match();
  renderNav();
  if (S.view === "fleet") render();
  else paintHeader();                 // a page opened by its address names its computer once the herd is known
  await pulse();
}

/** Every herd computer's figures (machine, or security's reading) and its network numbers, at once. */
async function pulse() {
  if (typeof Host === "undefined" || !(S.herd || []).length) return;
  // on a computer's own page its own tick reads it whole: a brief read here, newer, would replace that answer with
  // the brief one — no services, no disk (the second reader, DGO-2886: the herd now starts with the page)
  const own = S.view === "fleet" ? "" : S.where;
  await Promise.all(S.herd.filter((c) => c.where !== own).map(async (c) => {
    if (c.kind === "phone") {
      const r = await api(`api/hosts/${encodeURIComponent(c.where)}/phone/api/status`);
      S.hd[c.where] = { at: Date.now(), ph: r.ok ? r.d : null, err: r.ok ? "" : (r.d && r.d.error) || binaSaid(r.status) };
      return;
    }
    await Host.overview(c.where, true);
    if (!c.gives || c.gives.security) await Host.summary(c.where);
  }));
  match();
  renderNav();
  if (S.view === "fleet") { render(); setLive(true); }
}

// a phone given to this office is one of its computers: how it stands here, and one press to its screen — the phone's
// own app, where its owner's switch «מי שולט בטלפון» decides (DGO-4437)
function phoneRow(c) {
  const h = S.hd[c.where] || {}, p = h.ph, can = (p && p.allowed) || {};
  const cell = (k, v) => `<div class="hcell"><div class="k">${k}</div><div class="v">${v}</div></div>`, none = '<span class="muted">—</span>';
  const does = [[can.control, L("מסך ויישומים", "Screen and apps")], [can.sms, L("הודעות", "Messages")], [can.calls, L("שיחות", "Calls")]].filter((x) => x[0]).map((x) => x[1]);
  const state = p ? `<span class="pill ok">${L("עונה", "Answering")}</span>` : h.at
    ? `<span class="pill unset" title="${esc(h.err || "")}">${L("לא מחובר", "Not connected")}</span>` : `<span class="pill unset">${L("בודק…", "Checking…")}</span>`;
  return `<a class="hrow phone" href="/#/m/phone.${encodeURIComponent(c.office)}" target="_top" title="${L("פתיחת המסך של הטלפון", "Open the phone's screen")}">
    <div class="hname"><div class="ht"><b>${esc(herdName(c))}</b><span class="pill unset">${L("טלפון", "Phone")}</span>${state}</div>
      <div class="small muted">${p && p.model ? `${esc(p.model)}${p.android ? ` · ${L("אנדרואיד", "Android")} ${esc(p.android)}` : ""}` : `${L("לשכה", "DGO")} ${esc(c.office)}`}</div></div>
    ${cell(L("סוללה", "Battery"), p && p.battery != null ? `<span class="num">${pct(p.battery)}</span>` : none)}
    ${cell(L("רשת", "Network"), p && p.network ? esc(p.network) : none)}
    <div class="hcell does"><div class="k">${L("מה אפשר לעשות בו", "What it can do")}</div><div class="v">${does.length ? esc(does.join(" · ")) : none}</div></div>
  </a>`;
}

function herdRow(c) {
  if (c.kind === "phone") return phoneRow(c);
  const h = S.hd[c.where] || {}, d = h.ov, ssh = sshOf(c.where);
  const answering = Boolean(d) && !h.err;
  const meter = (label, v, sub, under) => `<div class="hcell"><div class="k">${label}</div>` +
    (v == null || !answering ? '<div class="v muted">—</div>' : `<div class="v"><span class="num">${pct(v)}</span>${sub ? `<span class="small muted nw"> ${sub}</span>` : ""}</div>${bar(v)}${under || ""}`) + "</div>";
  // On WSL the disk that fills is the Windows drive its virtual disk and swap are files on (machine's storage.windows),
  // and memory is not full until swap is: the HP read «81%, 16%» while swap was 94% and C: 91% (group msgs 2308, 2300)
  const disk = d && d.storage && (d.storage.windows || d.storage.root);
  const swap = d && d.memory && d.memory.swap_total ? Math.round(d.memory.swap_used * 100 / d.memory.swap_total) : null;
  const dk = (d && d.docker) || {};
  const k = h.sum && h.sum.kpi;
  const net = !k ? `<div class="v muted" title="${esc(h.sumErr || "")}">${c.gives && c.gives.security === false ? L("אין אבטחה", "No security") : "—"}</div>`
    : `<div class="v"><span class="num">${Number(k.requests || 0).toLocaleString(LOC)}</span> <span class="small muted">${L("נכנסו", "came in")}</span></div>` +
      `<div class="small muted nw"><span class="num">${Number(k.out_dests || 0).toLocaleString(LOC)}</span> ${L("יעדים יוצאים", "outbound destinations")}` +
      `${(k.bans || 0) + (k.would_ban || 0) ? ` · <span class="num">${(k.bans || 0) + (k.would_ban || 0)}</span> ${L("חסימות", "blocks")}` : ""}</div>`;
  const st = ssh ? stateOf(ssh) : null;
  // an office that is mostly off by its nature is «not connected», never a fault (herd.yaml `tier: other`, DGO-4045)
  const state = answering ? `<span class="pill ok">${L("עונה", "Answering")}</span>` : h.at || h.err
    ? `<span class="pill ${c.tier === "other" ? "unset" : "bad"}" title="${esc(h.err || "")}">${c.tier === "other" ? L("לא מחובר", "Not connected") : L("לא עונה", "Not answering")}</span>` : `<span class="pill unset">${L("בודק…", "Checking…")}</span>`;
  return `<a class="hrow" href="c/${encodeURIComponent(c.where)}" data-where="${esc(c.where)}" title="${ssh ? L("פתיחת המחשב: משאבים, רשת, אחסון וגישה", "Open the computer: resources, network, storage and access") : L("פתיחת המחשב: משאבים, רשת, אחסון", "Open the computer: resources, network, storage")}">
    <div class="hname"><div class="ht"><b>${esc(herdName(c))}</b>${c.local ? `<span class="pill ok">${L("הלשכה הזאת", "This DGO")}</span>` : `<span class="pill unset" title="${L("לשכה", "DGO")} ${esc(c.office)}">${L("לשכה מקושרת", "Linked DGO")}</span>`}${state}</div>
      <div class="small muted"${d ? ` title="${esc(d.host.hostname)} · ${esc(d.host.os)}"` : ""}>${c.local ? L("המחשב שמריץ את הלשכה", "The computer that runs the DGO") : `${L("לשכה", "DGO")} ${esc(c.office)}`}</div></div>
    ${meter(L("מעבד", "CPU"), d ? d.cpu.percent : null, d && d.cpu.cores ? `<span class="num">${d.cpu.cores}</span> ${L("ליבות", "cores")}` : "")}
    ${meter(L("זיכרון", "Memory"), d ? d.memory.percent : null, d ? `<span class="num">${bytes(d.memory.total)}</span>` : "",
      swap == null ? "" : `<div class="small nw ${swap >= 90 ? "bad-t" : swap >= 75 ? "warn-t" : "muted"}">${L("זיכרון החלפה", "swap")} <span class="num">${swap}%</span></div>`)}
    ${meter(disk && disk.label ? `${L("דיסק", "Disk")} ${esc(disk.label)}` : L("דיסק", "Disk"), disk ? disk.percent : null, disk ? `<span class="num">${bytes(disk.free)}</span> ${L("פנוי", "free")}` : "")}
    <div class="hcell"><div class="k">${L("מכולות", "Containers")}</div>${answering ? `<div class="v"><span class="num">${dk.containers_running || 0}/${dk.containers_total || 0}</span></div>` +
      `<div class="small ${dk.containers_unhealthy ? "bad-t" : "muted"} nw">${dk.containers_unhealthy ? `${dk.containers_unhealthy} ${L("לא תקינות", "unhealthy")}` : L("כולן תקינות", "all healthy")}</div>` : '<div class="v muted">—</div>'}</div>
    <div class="hcell"><div class="k">${L("רשת · יממה", "Network · 24 h")}</div>${net}</div>
    <div class="hcell"><div class="k">SSH</div><div class="v">${st ? `<span class="pill ${st.cls}">${esc(st.he)}</span>` : `<span class="small muted">${L("אין", "None")}</span>`}</div></div>
  </a>`;
}

function renderHerd() {
  const mount = $("herdMount");
  const herd = S.herd || [];
  $("herdHint").textContent = herd.length > 1 ? L(`${herd.length} מחשבים · המחשב הזה ו${herd.length === 2 ? "לשכה מקושרת אחת" : `־${herd.length - 1} לשכות מקושרות`}`,`${herd.length} computers · this one and ${herd.length - 1} linked DGO${herd.length === 2 ? "" : "s"}`) : herd.length ? L("המחשב הזה", "This computer") : "";
  if (!herd.length) { mount.innerHTML = `<div class="spin">${esc(S.herdErr || L("טוען את מחשבי הלשכות…", "Loading the DGOs' computers…"))}</div>`; return; }
  mount.innerHTML = (S.herdErr ? alertBox("warn", L("<b>רשימת הלשכות לא נקראה.</b> ", "<b>The list of DGOs was not read.</b> ") + esc(S.herdErr)) : "") +
    `<div class="herd">${herd.map(herdRow).join("")}</div>`;
}

// a computer that does not answer is a fault, unless it is mostly off by its nature (herd.yaml `tier: other`, DGO-4045)
const failed = (c) => !!(S.hd[c.where] || {}).err && c.tier !== "other" && c.kind !== "phone";   // a phone sleeps, and that is no fault

// ── the navigator: one item per computer (the one navigator rule — bina-nav, never a menu of our own) ──
let NAV = null, navSig = "";
function renderNav() {
  const host = $("sideNav");
  if (!host || typeof BinaNav === "undefined") return;
  const others = (S.computers || []).filter((x) => !S.matched.has(x.id)).length;
  const items = (S.herd || []).filter((c) => c.kind !== "phone").map((c) => {   // (its page is «הטלפון», opened from its row)
    return { id: "c:" + c.where, label: herdName(c), icon: c.local ? "monitor" : "server", href: "c/" + encodeURIComponent(c.where),
             title: c.local ? L("המחשב שמריץ את הלשכה", "The computer that runs the DGO") : L("המחשב של לשכה ", "The computer of DGO ") + c.office, badge: failed(c) ? "!" : "" };
  });
  const sig = JSON.stringify([S.office, others, items]);
  if (sig !== navSig) {
    navSig = sig;
    host.innerHTML = "";
    host.classList.remove("bnv");
    NAV = BinaNav.mount(host, {
      id: "computers",
      brand: { name: L("מחשבים", "Computers"), sub: S.office ? L("לשכה ", "DGO ") + S.office : "", avatar: L("מ", "C"), href: "./" },
      sections: [{ items: [{ id: "all", label: L("כל המחשבים", "All computers"), icon: "grid", href: "./" }] },
                 { title: L("מחשבי הלשכות", "The DGOs' computers"), items }],
      footer: { text: others ? L(`ועוד ${others} ${others === 1 ? "שרת" : "שרתים"} ב־SSH`, `and ${others} more ${others === 1 ? "server" : "servers"} over SSH`) : "" },
    });
    const t = $("navToggle");
    if (t && !t.innerHTML.trim()) t.innerHTML = BinaNav.svg("menu");
  }
  if (NAV && NAV.setActive) NAV.setActive(S.view === "host" ? "c:" + S.where : "all");
}

// ── where we are: the fleet (`/`) or one computer (`/c/<where>/<tab>`), in the path ───────────────────
const FLEET_SUB = L("כל מחשבי הלשכות — המחשב הזה ומחשבי הלשכות המקושרות, עם המשאבים והרשת שלהם בזמן אמת; ושרתים נוספים ב־SSH.",
                    "Every computer of the DGOs — this one and the linked DGOs' computers, with their resources and network in real time; and more servers over SSH.");
function paintView() {
  const parts = routeOf().split("/");
  const isHost = parts[0] === "c" && Boolean(parts[1]);
  S.view = isHost ? "host" : "fleet";
  $("vFleet").classList.toggle("hidden", isHost);
  $("vHost").classList.toggle("hidden", !isHost);
  $("tabs").classList.toggle("hidden", !isHost);
  $("btnAdd").classList.toggle("hidden", isHost);
  if (isHost) {
    S.where = decodeURIComponent(parts[1]);
    S.tab = ["res", "net", "disk", "ssh"].indexOf(parts[2]) >= 0 ? parts[2] : "res";
    // the network tab's window and the address opened over it: `net[/1h|/7d][/in|/out/<ip>]`
    const rest = S.tab === "net" ? parts.slice(3) : [];
    const win = /^(1h|24h|7d)$/.test(rest[0] || "") ? rest.shift() : "24h";
    const detail = (rest[0] === "in" || rest[0] === "out") && rest[1] ? { dir: rest[0], ip: rest[1] } : null;
    paintHeader();
    if (typeof Host !== "undefined") Host.open(S.where, S.tab, { win, detail });
  } else {
    if (typeof Host !== "undefined") Host.close();
    $("viewTitle").textContent = L("מחשבים", "Computers");
    $("viewSub").textContent = FLEET_SUB;
    $("viewSub").title = "";   // a computer's page left its hostname here
    render();
    pulse();
  }
  renderNav();
}
function paintHeader() {
  // a deep link can paint before the herd answered: this office's computer has its name already
  const c = herdComputer(S.where) || (S.where === "local" ? { label: L("המחשב הזה", "This computer"), local: true, office: S.office }
                                                          : { label: S.where, office: S.where });
  const h = S.hd[S.where] || {}, d = h.ov;
  $("viewTitle").textContent = herdName(c);
  // whose computer it is, in words; what it calls itself and its system are the line's hover (UI law 3, DGO-387)
  $("viewSub").textContent = c.local ? L("הלשכה הזאת", "This DGO") : L("לשכה ", "DGO ") + c.office;
  $("viewSub").title = [d && d.host.hostname, d && d.host.os].filter(Boolean).join(" · ");
  document.querySelectorAll("#tabs [data-tab]").forEach((b) => {
    b.setAttribute("aria-selected", b.dataset.tab === S.tab ? "true" : "false");
    b.classList.toggle("hidden", b.dataset.tab === "ssh" && !sshOf(S.where));
  });
}
/** host.js calls this after every paint: the header names what it read, the live chip says when. */
function onHostPainted(where) {
  if (where !== S.where || S.view !== "host") return;
  paintHeader();
  const h = S.hd[where] || {};
  // the network tab is the security app's answer; the others are the resource reading's
  const at = S.tab === "net" ? h.nsumAt : h.at, err = S.tab === "net" ? h.nsumErr : h.err;
  const el = $("live");
  el.dataset.stale = at && !err && Date.now() - at < 75000 ? "0" : "1";
  $("liveText").textContent = at ? (err ? L("לא ענה · ", "No answer · ") : L("עודכן ", "Updated ")) + new Date(at).toLocaleTimeString(LOC) : (err ? L("לא ענה", "No answer") : L("אין תשובה מהמחשב", "No answer from the computer"));
}

// ── the table ───────────────────────────────────────────────────────────────────
function render() {
  // the SSH list holds only the machines that are NOT a herd computer — those live in their herd row
  const list = (S.computers || []).filter((c) => !S.matched.has(c.id));
  const herd = S.herd || [];
  const up = (c) => { const h = S.hd[c.where] || {}; return Boolean(h.ov) && !h.err; };
  const ready = herd.filter((c) => up(c) || !!(S.hd[c.where] || {}).ph).length + list.filter((c) => c.ok).length;
  const cpu = herd.reduce((n, c) => n + (up(c) ? (S.hd[c.where].ov.cpu.cores || 0) : 0), 0) +
              list.reduce((n, c) => n + (c.ok && c.ncpu ? c.ncpu : 0), 0);
  const ram = herd.reduce((n, c) => n + (up(c) ? (S.hd[c.where].ov.memory.total || 0) : 0), 0) +
              list.reduce((n, c) => n + (c.ok && c.memory && c.memory.total ? c.memory.total : 0), 0);
  // the office's tile: a state only when there is something in it (a zero is grey, with no bar)
  const figure = (id, n, state) => {
    const tile = $(id).parentNode;
    $(id).textContent = n;
    tile.classList.toggle("is-zero", !n);
    if (n) tile.dataset.state = state; else delete tile.dataset.state;
  };
  figure("kOk", ready, "done");
  figure("kWait", (S.computers || []).filter((c) => c.state === "needs_action").length, "person");
  figure("kErr", herd.filter(failed).length + list.filter((c) => c.state === "error" || c.state === "missing").length, "failed");
  $("kRes").innerHTML = ready ? `${cores(cpu)} · <bdi>${bytes(ram)}</bdi>` : `<span class="none">${L("אין מחשב שעונה", "No computer answers")}</span>`;
  $("tblHint").textContent = list.length === 1 ? L("שרת אחד", "one server") : list.length ? `${list.length} ${L("שרתים", "servers")}` : "";
  renderHerd();

  const alerts = [];
  if (S.key && !S.key.public_key) {
    alerts.push(alertBox("warn", L("<b>מפתח הלשכה עדיין לא נוצר.</b> הוא נוצר עם עליית השירות — רענן את הדף בעוד רגע.",
      "<b>The DGO's key has not been made yet.</b> It is made when the service starts — refresh the page in a moment.")));
  }
  if (S.vaultError) {
    alerts.push(alertBox("bad", L("<b>כספת החיבורים אינה זמינה.</b> ", "<b>The connections vault is unavailable.</b> ") + esc(S.vaultError) +
      L(" — רשימת המחשבים נשמרת שם, ולכן היא לא תוצג עד שהשירות יחזור.", " — the list of computers is kept there, so it is not shown until the service is back.")));
  }
  if (list.some((c) => c.state === "needs_action")) {
    alerts.push(alertBox("warn", L("<b>יש מחשב שממתין לאישור המפתח.</b> לחץ על „אישור המפתח” בשורה שלו — תוצג הפקודה המדויקת שמריצים בתוך המחשב.",
      "<b>A computer is waiting for the key to be approved.</b> Press “Approve the key” on its row — the exact command to run inside the computer is shown.")));
  }
  const folded = Object.entries(S.sshOf || {}).filter(([, c]) => c.state === "needs_action");
  if (folded.length) {
    const c = herdComputer(folded[0][0]);
    alerts.push(alertBox("warn", `<b>${esc(herdName(c) || folded[0][1].label)} ${L("ממתין לאישור מפתח ה־SSH של הלשכה.", "is waiting to approve the DGO's SSH key.")}</b> ` +
      L("פתח אותו ובחר „גישה” — שם הפקודה המדויקת שמריצים בתוך המחשב.", "Open it and choose “Access” — the exact command to run inside the computer is there.")));
  }
  $("alerts").innerHTML = alerts.join("");

  const mount = $("tableMount");
  if (!list.length && !S.vaultError) {
    mount.innerHTML = `<div class="spin">${L("אין שרתים נוספים. מחשב שמחובר ב־SSH ואינו לשכה מקושרת יופיע כאן.", "No more servers. A computer connected over SSH that is not a linked DGO shows here.")}</div>`;
    return;
  }
  const rows = list.map((c) => {
    const st = stateOf(c);
    const mem = c.memory || {}, disk = c.disk || {};
    const uptime = c.ok ? uptimeHe(c.uptime) : "—";
    const names = c.state === "no_ssh" ? ["probe"] : c.state === "needs_action" ? ["auth", "probe"]
      : c.ok ? ["exec", "term", "audit", "probe"] : ["probe", "auth"];
    if (c.removable) names.push("del");
    const acts = names.map((name, i) => {
      const a = ACTS[name], lead = !i, filled = lead && c.state === "needs_action";
      return `<button type="button" class="btn sm ${filled ? "" : "ghost"} ${a.cls || ""} ${lead ? "" : "ic"}" data-act="${name}"
        data-id="${esc(c.id)}" title="${a.tip}"${lead ? "" : ` aria-label="${a.he}"`}>${lead ? a.he
        : `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${a.d}"/></svg>`}</button>`;
    });
    const cpuCell = c.ok ? shortLoad(c.load) : "—";
    // the share, then used / total on a line of its own that never breaks inside a value
    const use = (m) => (c.ok && m.total
      ? `<span class="num">${pct(m.used_percent)}</span><div class="small muted nw"><span class="num">${bytes(m.used)} / ${bytes(m.total)}</span></div>${bar(m.used_percent)}`
      : "—");
    return `<tr data-id="${esc(c.id)}">
      <td data-th="${TH.state}"><div class="cell"><span class="pill ${st.cls}">${esc(st.he)}</span></div></td>
      <td data-th="${TH.computer}"><div class="cell"><span class="name" title="${esc(whereTip(c))}"><bdi>${esc(nameOf(c))}</bdi></span>
        ${c.builtin && c.note ? `<div class="small muted">${esc(c.note)}</div>` : ""}</div></td>
      <td data-th="${TH.system}"><div class="cell">${c.ok && c.os ? `<bdi>${esc(c.os)}</bdi>` : "—"}
        ${c.ok ? `<div class="small muted">${L("פועל", "up")} ${uptime}</div>` : ""}</div></td>
      <td data-th="${TH.load}"><div class="cell"><span class="num nw">${cpuCell}</span>
        ${c.ok && c.ncpu ? `<div class="small muted">${cores(c.ncpu)}</div>` : ""}</div></td>
      <td data-th="${TH.memory}"><div class="cell">${use(mem)}</div></td>
      <td data-th="${TH.disk}"><div class="cell">${use(disk)}</div></td>
      <td data-th="${TH.actions}"><div class="cell rowacts">${acts.join("")}</div></td>
    </tr>`;
  }).join("");
  mount.innerHTML = `<table class="table"><thead><tr>
      <th>${TH.state}</th><th>${TH.computer}</th><th>${TH.system}</th><th>${TH.load}</th>
      <th>${TH.memory}</th><th>${TH.disk}</th><th>${TH.actions}</th>
    </tr></thead><tbody>${rows}</tbody></table>`;

  // a machine that is not ok carries its own explanation and its own next step — never a raw error
  const broken = list.filter((c) => !c.ok && c.reason);
  if (broken.length) {
    mount.insertAdjacentHTML("beforeend", broken.map((c) =>
      alertBox(c.state === "no_ssh" ? "" : c.state === "needs_action" ? "warn" : "bad",
        `<b title="${esc(whereTip(c))}">${esc(nameOf(c))}:</b> ${esc(c.reason)}` +
        (c.action ? `<div class="small">${esc(c.action)}</div>` : "") +
        (c.stderr ? `<details class="raw"><summary>${L("הפלט של SSH", "SSH's output")}</summary><pre class="out err">${esc(c.stderr)}</pre></details>` : ""))).join(""));
  }
}

function renderKey() {
  const k = S.key || {};
  $("pubKey").textContent = k.public_key || "—";
  // the fingerprint is how a person checks the key on the other side: not body text, but one move away — a hover
  // on the key and on its copy button, and a disclosure a touch screen can open
  $("keyFp").innerHTML = k.fingerprint
    ? `<details><summary>${L("טביעת אצבע", "Fingerprint")}</summary><span class="mono">${esc(k.fingerprint)}</span></details>` : "";
  $("pubKey").title = k.fingerprint ? L("טביעת אצבע: ", "Fingerprint: ") + k.fingerprint : "";
  $("btnCopyKey").title = k.fingerprint ? L("מעתיק את המפתח הציבורי · טביעת אצבע: ", "Copies the public key · fingerprint: ") + k.fingerprint : "";
  $("btnCopyKey").disabled = !k.public_key;
  $("keyState").textContent = k.public_key ? L("מוכן", "Ready") : L("טרם נוצר", "Not made yet");
}

async function load(probe) {
  const r = await api("api/computers" + (probe ? "" : "?probe=0"));
  if (!r.ok) {
    S.vaultError = (r.d && r.d.error) || L("שגיאה בקריאת רשימת המחשבים", "The list of computers could not be read");
    if (!S.computers.length) $("tableMount").innerHTML = `<div class="spin">${esc(S.vaultError)}</div>`;
    render();
    setLive(false);
    return;
  }
  S.vaultError = null;
  S.computers = r.d.computers || [];
  S.key = r.d.office_key || {};
  S.at = Date.now();
  match();
  render();
  renderNav();                        // the herd may have drawn first: the nav's SSH count is the SSH list's (DGO-2886)
  if (S.view !== "fleet") paintHeader();   // …and a computer's page shows its «גישה» tab once its SSH machine is known
  renderKey();
  if (S.view === "fleet") setLive(true);
}

function setLive(fresh) {
  const el = $("live");
  // the shared page-chrome chip reads `data-stale`, not a class: one attribute an app can set
  // without knowing any of the component's CSS (see platform-base/bina-ui/bina-page.css)
  el.dataset.stale = fresh ? "0" : "1";
  const t = S.at ? new Date(S.at).toLocaleTimeString(LOC) : "";
  $("liveText").textContent = fresh ? L("עודכן ", "Updated ") + t : L("אין תשובה מהשרת", "No answer from the server");
}

// ── actions ─────────────────────────────────────────────────────────────────────
const findComputer = (id) => (S.computers || []).find((c) => c.id === id);

async function probeOne(id) {
  const r = await api("api/computers/" + encodeURIComponent(id) + "/status?fresh=1");
  if (r.d && r.d.id) {
    S.computers = S.computers.map((c) => (c.id === id ? Object.assign({}, c, r.d) : c));
    match();
    render();
    // a machine folded into a computer's page is redrawn there too (its «גישה» tab)
    if (S.view === "host" && S.tab === "ssh" && typeof Host !== "undefined") Host.tick();
  }
  return r;
}

async function del(id) {
  const c = findComputer(id) || {};
  if (!await binaAsk({ title: L("להסיר את המחשב מהרשימה?", "Remove the computer from the list?"), ok: L("הסרה", "Remove"), danger: true,
                       body: L("המחשב עצמו לא נגע — רק הרשומה נמחקת מכספת החיבורים. אפשר להוסיף אותו שוב בכל רגע.",
                               "The computer itself is not touched — only its record is removed from the connections vault. It can be added again at any time."),
                       facts: [[L("מחשב", "Computer"), nameOf(c) || id], [L("כתובת", "Address"), c.host || "—"]] })) return;
  const r = await api("api/computers/" + encodeURIComponent(id), { method: "DELETE" });
  if (!r.ok) { binaTell((r.d && r.d.error) || L("המחיקה נכשלה", "The removal failed"), "bad"); return; }
  await load(true);
}

function openModal(id) { $(id).classList.remove("hidden"); }
function closeModal(id) { $(id).classList.add("hidden"); }

/* ── the screen in the address bar (the console's route contract) ────────────────────────────────
   The tail of the console's hash is this app's own URL — `#/m/computers/<id>` is `/a/computers/<id>`
   — and the shell mirrors whatever this page's URL says, so nothing here talks to the console. One
   screen of this app is worth an address: a MACHINE. "Look at this machine" — its command box, or
   the key it is still waiting for — is what a person sends to a colleague, and the fleet table is
   `/`. See context/dgo/build-your-first-app.md § "the address is the state". */
const MOUNT = new URL(document.baseURI).pathname.replace(/\/+$/, "");   // "" or "/a/computers"
const routeOf = () => {
  const p = location.pathname;
  if (!MOUNT) return p === "/" ? "" : p.replace(/^\/+/, "");
  if (p === MOUNT || p === MOUNT + "/") return "";
  return p.startsWith(MOUNT + "/") ? decodeURIComponent(p.slice(MOUNT.length + 1)) : "";
};
const showRoute = (id, replace) => {
  const next = MOUNT + "/" + (id ? String(id).split("/").map(encodeURIComponent).join("/") : "");
  const now = location.pathname + location.search;
  if (now !== next) history[replace ? "replaceState" : "pushState"]({}, "", next);
};
/** The one reader. The path names the screen — the fleet (`/`), a computer of the herd
 *  (`/c/<where>/<tab>`), or an SSH machine whose dialog opens over the fleet (`/<id>`). */
function applyDialog() {
  const id = S.view === "fleet" ? routeOf() : "";
  const c = id ? findComputer(id) : null;
  if (c) { if (c.state === "needs_action") openAuth(id); else openExec(id); return; }
  closeModal("execModal"); closeModal("authModal");
}
function applyRoute() { paintView(); applyDialog(); }
/** Go somewhere in this app: write the address, then draw what it names. */
function go(r) { showRoute(r); applyRoute(); }
window.addEventListener("popstate", applyRoute);
// A link inside this app is a move in this app: drawn in place, with the address written. A new
// tab (a modifier, the middle button) is left to the browser — the server answers every path here.
document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("a[href]");
  if (!a || e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || a.target) return;
  const u = new URL(a.getAttribute("href"), document.baseURI);
  if (u.origin !== location.origin || !(u.pathname === MOUNT + "/" || u.pathname.startsWith(MOUNT + "/"))) return;
  e.preventDefault();
  go(decodeURIComponent(u.pathname.slice(MOUNT.length + 1)));
});

document.addEventListener("click", (e) => {
  const closer = e.target.closest("[data-close]");
  if (closer) {
    closeModal(closer.dataset.close);
    if ((closer.dataset.close === "execModal" || closer.dataset.close === "authModal") && S.view === "fleet") showRoute("");
  }
  if (e.target.classList && e.target.classList.contains("modal-ov")) {
    e.target.classList.add("hidden");
    if ((e.target.id === "execModal" || e.target.id === "authModal") && S.view === "fleet") showRoute("");
  }
  const act = e.target.closest("[data-act]");
  if (!act) return;
  const id = act.dataset.id;
  if (act.dataset.act === "exec") openExec(id);
  // relative to this app's base, as every path here: /a/computers/terminal under the console, /terminal alone
  else if (act.dataset.act === "term") location.href = "terminal?machine=" + encodeURIComponent(id);
  else if (act.dataset.act === "auth") openAuth(id);
  else if (act.dataset.act === "del") del(id);
  else if (act.dataset.act === "probe") {
    const worded = !act.querySelector("svg");
    act.disabled = true; act.classList.add("busy");
    if (worded) act.textContent = L("בודק…", "Checking…");
    probeOne(id).finally(() => {             // a row that answered was redrawn; one that did not gets its button back
      act.disabled = false; act.classList.remove("busy");
      if (worded) act.textContent = ACTS.probe.he;
    });
  }
  else if (act.dataset.act === "audit") openAudit(id);
});
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  const open = document.querySelector(".modal-ov:not(.hidden)");
  if (open) { open.classList.add("hidden"); e.preventDefault(); }
});

async function copyText(text, label, el) {
  try {
    await navigator.clipboard.writeText(text);
    const old = el.textContent; el.textContent = L("הועתק", "Copied");
    setTimeout(() => { el.textContent = old; }, 1600);
  } catch (err) {
    binaTell(L("ההעתקה האוטומטית נחסמה בדפדפן — סמן את הטקסט והעתק ידנית.", "The browser blocked the automatic copy — select the text and copy it by hand."), "warn");
  }
}

// ── exec ────────────────────────────────────────────────────────────────────────
function openExec(id) {
  const c = findComputer(id) || {};
  S.execId = id;
  $("execTitle").textContent = L("הרצת פקודה ב־", "Run a command on ") + nameOf(c);
  $("execStatus").textContent = "";
  $("execResult").innerHTML = "";
  $("fCmd").value = "";
  openModal("execModal");
  if (S.view === "fleet") showRoute(String(id));
  $("fCmd").focus();
}

async function run() {
  if (S.busy) return;
  const cmd = $("fCmd").value;
  if (!cmd.trim()) { $("execStatus").textContent = L("צריך לכתוב פקודה.", "Write a command first."); return; }
  S.busy = true;
  $("btnRun").disabled = true;
  $("execStatus").textContent = L("מריץ…", "Running…");
  $("execResult").innerHTML = "";
  const timeout = parseInt($("fTimeout").value, 10) || 60;
  const r = await postJson("api/computers/" + encodeURIComponent(S.execId) + "/exec",
                           { command: cmd, timeout: timeout });
  S.busy = false;
  $("btnRun").disabled = false;
  const d = r.d || {};
  if (!r.ok) {
    $("execStatus").textContent = "";
    $("execResult").innerHTML = alertBox("bad", esc(d.error || L("ההרצה נכשלה", "The run failed")));
    return;
  }
  const code = d.code == null ? "—" : d.code;
  $("execStatus").textContent = `${L("קוד יציאה", "Exit code")} ${code}` + (d.elapsed != null ? ` · ${d.elapsed}s` : "");
  const body = [];
  if (d.reason) body.push(alertBox(d.state === "needs_action" ? "warn" : "bad", esc(d.reason) +
    (d.action ? `<div class="small">${esc(d.action)}</div>` : "")));
  body.push(`<div class="small muted">stdout</div><pre class="out">${esc(d.stdout || L("(ריק)", "(empty)"))}</pre>`);
  if (d.stderr) body.push(`<div class="small muted" style="margin-top:10px">stderr</div><pre class="out err">${esc(d.stderr)}</pre>`);
  $("execResult").innerHTML = body.join("");
  // the command may have changed the machine (a reboot, a service restart) — re-probe it
  probeOne(S.execId);
}

// ── approve the key ─────────────────────────────────────────────────────────────
async function openAuth(id) {
  const c = findComputer(id) || {};
  S.authId = id;
  $("authTitle").textContent = L("אישור המפתח ב־", "Approve the key on ") + nameOf(c);
  $("authStatus").textContent = "";
  $("authKey").textContent = L("טוען…", "Loading…");
  $("authCmd").textContent = "";
  openModal("authModal");
  if (S.view === "fleet") showRoute(String(id));
  const r = await postJson("api/computers/" + encodeURIComponent(id) + "/authorize-command");
  if (!r.ok) {
    $("authKey").textContent = "—";
    $("authCmd").textContent = (r.d && r.d.error) || L("לא ניתן להפיק את הפקודה", "The command could not be made");
    return;
  }
  $("authKey").textContent = r.d.public_key || "—";
  $("authCmd").textContent = r.d.command || "—";
}

// ── add a computer ──────────────────────────────────────────────────────────────
async function add() {
  if (S.busy) return;
  const host = $("fHost").value.trim();
  if (!host) { $("addErr").innerHTML = alertBox("bad", L("צריך כתובת.", "An address is needed.")); return; }
  S.busy = true;
  $("btnAddGo").disabled = true;
  $("addStatus").textContent = L("מוסיף ובודק…", "Adding and checking…");
  $("addErr").innerHTML = "";
  const r = await postJson("api/computers", {
    host: host,
    user: $("fUser").value.trim() || "root",
    port: parseInt($("fPort").value, 10) || 22,
    label: $("fLabel").value.trim(),
    private_key: $("fKey").value,
  });
  S.busy = false;
  $("btnAddGo").disabled = false;
  $("addStatus").textContent = "";
  if (!r.ok) {
    $("addErr").innerHTML = alertBox("bad", esc((r.d && r.d.error) || L("ההוספה נכשלה", "Adding it failed")));
    return;
  }
  const id = r.d.id;
  closeModal("addModal");
  ["fHost", "fLabel", "fKey"].forEach((f) => { $(f).value = ""; });
  await load(true);
  const c = findComputer(id);
  if (c && !c.ok) openAuth(id);        // the useful next step, not a dead end
}

// ── wiring ──────────────────────────────────────────────────────────────────────
$("btnRefresh").onclick = () => {
  if (S.view === "host" && typeof Host !== "undefined") { Host.tick(); return; }
  setLive(false);
  load(true).then(pulse);
};
$("tabs").addEventListener("click", (e) => {
  const b = e.target.closest("[data-tab]");
  if (b) go("c/" + encodeURIComponent(S.where) + "/" + b.dataset.tab);
});
$("btnAdd").onclick = () => { $("addErr").innerHTML = ""; openModal("addModal"); $("fHost").focus(); };
$("btnAddGo").onclick = add;
$("btnRun").onclick = run;
$("btnCopyKey").onclick = (e) => copyText(S.key && S.key.public_key || "", "key", e.target);
$("btnCopyAuth").onclick = (e) => copyText($("authCmd").textContent || "", "cmd", e.target);
$("btnAuthProbe").onclick = async () => {
  $("authStatus").textContent = L("בודק…", "Checking…");
  const r = await probeOne(S.authId);
  const ok = r.d && r.d.ok;
  $("authStatus").textContent = ok ? L("המחשב מחובר", "The computer is connected") : ((r.d && r.d.reason) || L("עדיין לא", "Not yet"));
  if (ok) setTimeout(() => closeModal("authModal"), 1200);
};
$("fCmd").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); run(); }
});

// the herd's figures do not wait for the SSH list: its probes took 4.4 s on the HP, and every figure of the herd waited
// behind them (DGO-2886). load() and loadHerd() each match the two lists when their own arrives.
load(true).then(() => applyDialog());
loadHerd();
// the fleet is polled, not watched: one SSH round trip per machine per cycle (the server caches it
// for 20s), and NOTHING while the tab is hidden — a background dashboard must not keep waking
// remote machines. The herd's figures move faster (machine samples every ten seconds), and only
// while the list is the screen: a computer's own page polls its own.
setInterval(() => { if (!document.hidden) load(true); }, 30000);
setInterval(() => { if (!document.hidden && S.view === "fleet") pulse(); }, 15000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(true); });
// where we are is the address: after every script ran (host.js comes after this file)
document.addEventListener("DOMContentLoaded", paintView);

/* ── the machine's OWN security ────────────────────────────────────────────────────────────────────
 *
 * The sites app asks whether a WEBSITE is safe to expose; this asks whether the MACHINE it runs on
 * is. The two are different questions with different fixes, and this one is the half nobody looks at
 * until an SSH password or an open Redis has already been found by somebody else.
 *
 * Every finding carries what it means and what to do; the raw facts stay one click away because an
 * audit you cannot argue with is an audit people learn to ignore.
 */
async function openAudit(id) {
  const c = (S.computers || []).find((x) => x.id === id) || {};
  $("auditTitle").textContent = L("אבטחת המחשב — ", "The computer's security — ") + (nameOf(c) || id);
  $("auditBody").innerHTML = `<div class="spin">${L("בודק את המחשב… (סריקה של הגדרות, חומת אש, עדכונים ופורטים)", "Checking the computer… (its settings, firewall, updates and ports)")}</div>`;
  openModal("auditModal");
  const r = await api("api/computers/" + encodeURIComponent(id) + "/audit");
  if (!r.ok) {
    $("auditBody").innerHTML = alertBox("bad", L("<b>הבדיקה לא רצה.</b> ", "<b>The check did not run.</b> ") +
      esc((r.d && (r.d.error || r.d.reason)) || binaSaid(r.status)) +
      (r.d && r.d.stderr ? `<details class="raw"><summary>${L("הפלט של SSH", "SSH's output")}</summary><pre class="out err">${esc(r.d.stderr)}</pre></details>` : ""));
    return;
  }
  const d = r.d;
  const order = { error: 0, warn: 1, info: 2, ok: 3 };
  const he = { error: L("שגיאה", "Error"), warn: L("אזהרה", "Warning"), info: L("מידע", "Info"), ok: L("תקין", "OK") };
  const cls = { error: "bad", warn: "warn", info: "unset", ok: "ok" };
  const rows = (d.findings || []).slice().sort((a, b) => order[a.severity] - order[b.severity])
    .map((f) => `<div class="audit-row ${esc(f.severity)}">
      <div class="audit-top"><span class="pill ${cls[f.severity]}">${esc(he[f.severity] || f.severity)}</span>
        <b>${esc(f.title)}</b></div>
      ${f.detail ? `<div class="small muted">${esc(f.detail)}</div>` : ""}
      ${f.fix ? `<div class="small fix">${L("מה עושים:", "What to do:")} ${esc(f.fix)}</div>` : ""}
    </div>`).join("");
  const facts = Object.entries(d.facts || {}).map(([k, v]) =>
    `<tr><td class="mono small">${esc(k)}</td><td class="mono small">${esc(v)}</td></tr>`).join("");
  $("auditBody").innerHTML = `
    <div class="callout ${d.state === "ok" ? "" : d.state === "warn" ? "warn" : "bad"}">
      <b>${esc(d.label || d.host)}</b> — ${[["error", L("שגיאה אחת", "one error"), L("שגיאות", "errors")], ["warn", L("אזהרה אחת", "one warning"), L("אזהרות", "warnings")],
        ["info", L("הערה אחת", "one note"), L("הערות", "notes")]].map(([k, one, many]) => (d.counts[k] === 1 ? one : `${d.counts[k]} ${many}`)).join(", ")}.
      ${d.cached ? L("תוצאה מהבדיקה האחרונה (עד 5 דקות).", "The result of the last check (up to 5 minutes old).") : ""}
    </div>
    ${rows}
    <details><summary>${L("הנתונים הגולמיים מהמחשב", "The raw facts from the computer")}</summary>
      <table class="table small"><tbody>${facts}</tbody></table></details>`;
}

window.openAudit = openAudit;
