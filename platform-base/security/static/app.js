/* ═══════════════════════════════════════════════════════════════════════════════════════════════
   «אבטחה» — the screen. One hash route per view, each a URL that survives a reload:
     #/            סקירה      the numbers, the map, what was opened and from where, what is working
     #/in          נכנס       every address that reached the office; #/in/<ip> one address
     #/out         יוצא       every destination the office called;    #/out/<ip> one destination
     #/signins     כניסות     sign-ins at the office and SSH keys on the machine
     #/links       קישורים    what other offices opened here, and what we opened there
     #/bans        חסימות     the built-in fail2ban: mode, jails, bans, the owner's lists
     #/net         רשת ונתב   interfaces, listening ports, the router, the sensor
     #/herd        העדר       every linked office's security, side by side
   Everything is relative (the console embeds the app at /a/<alias>/): no URL here starts with "/".
   ═══════════════════════════════════════════════════════════════════════════════════════════════ */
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
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var S = { hours: 24, view: "", arg: "", data: {}, world: null, sort: {}, q: "", kind: "", mapMode: "both", shown: {} };
  try { var h0 = Number(localStorage.getItem("sec:hours")); if ([1, 24, 168, 720].indexOf(h0) >= 0) S.hours = h0; } catch (e) { /* private window */ }

  // ── the DGO's language (context/dgo/platform-language.md) ──────────────────────────────────────
  // Every word a person reads is a pair, `L(hebrew, english)`, from the bina-lang runtime the page carries.
  var L = window.L || function (he) { return he; };
  var LANG = (window.BinaLang && window.BinaLang.lang) || "he", LOC = LANG === "en" ? "en-US" : "he-IL";
  if (window.BinaLang) window.BinaLang.onChange(function () { location.reload(); });      // the words below are read once
  // a count with its noun: English has a singular («1 address»), and the Hebrew here never had one
  function cnt(v, he, one, many) { return n(v) + " " + L(he, Number(v) === 1 ? one : many); }
  function addrs(v) { return cnt(v, "כתובות", "address", "addresses"); }
  function reqs(v) { return cnt(v, "בקשות", "request", "requests"); }
  function conns(v) { return cnt(v, "חיבורים", "connection", "connections"); }
  function signs(v) { return cnt(v, "כניסות", "sign-in", "sign-ins"); }
  var UNKNOWN = L("לא ידוע", "unknown"), HOST = L("המכונה עצמה", "the machine itself"), LOADING = L("טוען…", "Loading…");

  // ── words ──────────────────────────────────────────────────────────────────────────────────────
  var KIND = { "public": L("ציבורי", "public"), "private": L("פרטי", "private"), "remote": L("לשכה מקושרת", "linked DGO"),
               "auth": L("כניסה", "sign-in"), "door": L("דלת הקישור", "link door"),
               "none": L("ללא נתב", "no route"), "link": L("דרך הקישור", "through the link"), "acme": L("אימות תעודה", "certificate check") };
  var KIND_HINT = { "public": L("אתר או יישום בלי הכניסה של הלשכה", "A site or an app without the DGO's sign-in"),
                    "private": L("יישום מאחורי הכניסה של הלשכה", "An app behind the DGO's sign-in"),
                    "remote": L("יישום של לשכה אחרת שנפתח כאן דרך הקישור", "Another DGO's app, opened here through the link"),
                    "auth": L("דף הכניסה עצמו", "The sign-in page itself"),
                    "door": L("לשכה אחרת שמחברת את הקישור דרך 443", "Another DGO connecting the link through 443"),
                    "none": L("בקשה שאף נתב לא קיבל — סריקה של הכתובת או שם שאיש לא הגדיר", "A request no route took — a scan of the address, or a name nobody set up"),
                    "link": L("לשכה אחרת פתחה יישום שלנו", "Another DGO opened an app of ours"),
                    "acme": L("בקשת האימות של Let's Encrypt לתעודה של הלשכה — של הקצה, לא של הקורא", "Let's Encrypt checking the DGO's certificate — the edge's own, not a visitor's") };
  var STATE = { banned: [L("חסום", "banned"), "bad"], would: [L("היה נחסם", "would be banned"), "warn"], trusted: [L("מחובר", "signed in"), "ok"],
                allowed: [L("מותר", "allowed"), "ok"], herd: [L("העדר", "the herd"), "ok"], own: [L("הלשכה", "the DGO"), "ok"],
                seen: [L("נראה", "seen"), "muted"], blocked: [L("חסום", "blocked"), "bad"] };
  var JAIL = { scan: L("סריקה", "Scan"), auth: L("כניסות שנכשלו", "Failed sign-ins"), sshd: "SSH", manual: L("ידני", "By hand") };
  var VERDICT = { ok: [L("הצליחה", "succeeded"), "ok"], fail: [L("נכשלה", "failed"), "bad"], out: [L("יציאה", "signed out"), "muted"], probe: [L("ניסיון", "attempt"), "warn"] };
  var SRC = { sso: L("כניסה ללשכה", "Sign-in to the DGO"), ssh: "SSH" };
  var ACTION = { ban: L("נחסם", "banned"), unban: L("שוחרר", "released"), expire: L("פג תוקף", "expired") };
  var regions = null;
  try { regions = new Intl.DisplayNames([LANG], { type: "region" }); } catch (e) { regions = null; }
  function country(cc) { if (!cc) return ""; try { return (regions && regions.of(cc)) || cc; } catch (e) { return cc; } }
  function esc(v) { return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function n(v) { return (Number(v) || 0).toLocaleString(LOC); }
  function bytes(b) { b = Number(b) || 0; var u = ["B", "KB", "MB", "GB", "TB"], i = 0; while (b >= 1024 && i < 4) { b /= 1024; i++; } return (i ? b.toFixed(b < 10 ? 1 : 0) : b) + " " + u[i]; }
  function ago(ts) {
    if (!ts) return "—";
    var s = Math.max(0, Date.now() / 1000 - ts), v;
    if (s < 60) return L("עכשיו", "now");
    if (s < 3600) { v = Math.round(s / 60); return L("לפני " + v + " דק׳", v + " min ago"); }
    if (s < 86400) { v = Math.round(s / 3600); return L("לפני " + v + " שע׳", v + " h ago"); }
    v = Math.round(s / 86400);
    return L("לפני " + v + " ימים", v + (v === 1 ? " day ago" : " days ago"));
  }
  function when(ts) { if (!ts) return "—"; try { return new Date(ts * 1000).toLocaleString(LOC, { dateStyle: "short", timeStyle: "medium" }); } catch (e) { return String(ts); } }
  function left(ts) {
    if (!ts) return L("לצמיתות", "for good");
    var s = ts - Date.now() / 1000, v;
    if (s <= 0) return L("פג", "expired");
    if (s < 3600) { v = Math.ceil(s / 60); return L("עוד " + v + " דק׳", v + " min left"); }
    if (s < 86400) { v = Math.round(s / 3600); return L("עוד " + v + " שע׳", v + " h left"); }
    v = Math.round(s / 86400);
    return L("עוד " + v + " ימים", v + (v === 1 ? " day left" : " days left"));
  }
  function pill(label, kind, title) { return '<span class="pill ' + (kind || "muted") + '"' + (title ? ' title="' + esc(title) + '"' : "") + ">" + esc(label) + "</span>"; }
  function statePill(st) { var s = STATE[st] || [st, "muted"]; return pill(s[0], s[1]); }
  function kindPill(k) { return pill(KIND[k] || k, k === "none" || k === "public" ? "warn" : (k === "private" || k === "remote" ? "info" : "muted"), KIND_HINT[k] || k); }
  function ip(v) { return '<span class="addr">' + esc(v) + "</span>"; }
  // a country and city — or, for an address that is not on the internet, what it IS (this machine, an app
  // of the office, a linked office, the internal network): never «unknown» about the office's own
  function placeText(r) { return [country(r.cc), r.city].filter(Boolean).join(" · ") || r.local || ""; }
  function place(r) { var t = placeText(r); return t ? esc(t) : '<span class="muted">' + UNKNOWN + "</span>"; }
  function ICON(name) { return (typeof BinaNav !== "undefined" && BinaNav.svg) ? BinaNav.svg(name) : ""; }

  // ── requests ───────────────────────────────────────────────────────────────────────────────────
  async function api(path, opt) {
    var r = await fetch(path, Object.assign({ headers: { "Accept": "application/json" }, credentials: "same-origin" }, opt || {})).catch(binaNoAnswer);
    var d = await r.json().catch(function () { return {}; });
    return { ok: r.ok, status: r.status, d: d };
  }
  async function send(method, path, body) {
    var r = await api(path, { method: method, headers: { "Content-Type": "application/json", "Accept": "application/json" }, body: body ? JSON.stringify(body) : undefined });
    if (!r.ok) throw new Error((r.d && (r.d.message || r.d.error)) || binaSaid(r.status));
    return r.d;
  }
  function failed(where, r) {
    return '<div class="callout bad"><div class="txt"><b>' + esc(where) + "</b> — " + esc((r.d && (r.d.message || r.d.error)) || binaSaid(r.status)) + "</div></div>";
  }

  // ── the live chip ──────────────────────────────────────────────────────────────────────────────
  var lastLoad = 0;
  function markLive() { lastLoad = Date.now(); paintLive(); }
  function paintLive() {
    var el = $("live"), t = $("liveText");
    if (!el || !t) return;
    var age = (Date.now() - lastLoad) / 1000;
    el.setAttribute("data-stale", !lastLoad || age > 90 ? "1" : "0");
    t.textContent = !lastLoad ? LOADING : age < 15 ? L("חי", "Live") : L("עודכן ", "Updated ") + ago(lastLoad / 1000);
  }
  setInterval(paintLive, 5000);

  // ── the navigator ──────────────────────────────────────────────────────────────────────────────
  var VIEWS = [
    { id: "", label: L("סקירה", "Overview"), icon: "home", title: L("אבטחה", "Security"), sub: L("כל מי שניגש ללשכה וכל מה שהלשכה קוראת החוצה — על מפה, עם חסימה מובנית.", "Everyone who reaches the DGO and everything the DGO calls out to — on a map, with banning built in.") },
    { id: "in", label: L("נכנס", "Inbound"), icon: "users", title: L("מי ניגש ללשכה", "Who reaches the DGO"), sub: L("כל כתובת שפנתה לאתר ציבורי, ליישום פרטי או לדלת הקישור — מאיפה, דרך מי, ומה קרה.", "Every address that called a public site, a private app or the link door — from where, through whom, and what happened.") },
    { id: "out", label: L("יוצא", "Outbound"), icon: "send", title: L("לאן הלשכה פונה", "Where the DGO calls"), sub: L("כל חיבור שהמכונה והיישומים שלה פתחו החוצה — יעד, שם, מי פנה ומתי.", "Every connection the machine and its apps opened outward — the destination, its name, who called and when.") },
    { id: "signins", label: L("כניסות", "Sign-ins"), icon: "key", title: L("כניסות", "Sign-ins"), sub: L("כניסות ללשכה וכניסות SSH למכונה — מי, מאיפה, ובאיזה מפתח.", "Sign-ins to the DGO and SSH sign-ins to the machine — who, from where, and with which key.") },
    { id: "links", label: L("קישורים", "Links"), icon: "share", title: L("תנועה בין הלשכות", "Traffic between DGOs"), sub: L("מה לשכות אחרות פתחו כאן דרך הקישור, ומה נפתח מכאן אצלן.", "What other DGOs opened here through the link, and what was opened from here on theirs.") },
    { id: "bans", label: L("חסימות", "Bans"), icon: "lock", title: L("חסימות", "Bans"), sub: L("fail2ban מובנה: הכללים, החסימות שבתוקף, רשימת המותרים וחסימות היציאה.", "A built-in fail2ban: the rules, the bans in force, the allowed list and the outbound blocks.") },
    { id: "access", label: L("גישה", "Access"), icon: "id", title: L("גישה ללשכה", "Access to the DGO"), sub: L("מי רואה את דף הכניסה: הכתובות והמכשירים שאושרו, מה השער אמר, וקבוצת השליטה.", "Who sees the sign-in page: the approved addresses and devices, what the gate said, and the control group.") },
    { id: "report", label: L("דוח יומי", "Daily report"), icon: "chart", title: L("הדוח היומי", "The daily report"), sub: L("החשבון של הדלת פעם ביום: מי נכנס, מי נדחה, השימוש, היישומים הציבוריים והבריאות.", "The door's account once a day: who came in, who was refused, the use, the public apps and the health.") },
    { id: "net", label: L("רשת ונתב", "Network & router"), icon: "globe", title: L("רשת ונתב", "Network and router"), sub: L("הממשקים, הפורטים הפתוחים, הנתב שמאחורי השער, והחיישן.", "The interfaces, the open ports, the router behind the gateway, and the sensor.") },
    { id: "herd", label: L("העדר", "The herd"), icon: "grid", title: L("העדר", "The herd"), sub: L("האבטחה של כל לשכה מקושרת, אחת ליד השנייה.", "The security of every linked DGO, side by side.") }
  ];
  var NAV = null;
  function renderNav() {
    var el = $("sideNav");
    if (!el || typeof BinaNav === "undefined") return;
    var s = S.data.summary || {};
    var k = s.kpi || {};
    var items = VIEWS.map(function (v) {
      var it = { id: v.id || "home", label: v.label, icon: v.icon, href: "#/" + v.id };
      if (v.id === "bans" && (k.bans || k.would_ban)) it.badge = String((k.bans || 0) + (k.would_ban || 0));
      return it;
    });
    el.innerHTML = "";
    el.classList.remove("bnv");
    NAV = BinaNav.mount(el, {
      id: "security",
      brand: { name: L("אבטחה", "Security"), sub: s.office ? L("לשכה " + s.office, "DGO " + s.office) : "", avatar: L("א", "S"), href: "#/" },
      sections: [{ items: items }],
      footer: { text: s.mode === "enforce" ? L("אכיפה פעילה", "Enforcing") : L("מצב צפייה", "Watch mode") }
    });
    var t = $("navToggle");
    if (t && !t.innerHTML.trim()) t.innerHTML = BinaNav.svg("menu");
    if (NAV && NAV.setActive) NAV.setActive(S.view || "home");
  }

  // ── the window chips ───────────────────────────────────────────────────────────────────────────
  function paintWin() {
    var bs = $("win").querySelectorAll("button");
    for (var i = 0; i < bs.length; i++) bs[i].setAttribute("aria-pressed", Number(bs[i].getAttribute("data-h")) === S.hours ? "true" : "false");
  }
  $("win").addEventListener("click", function (e) {
    var b = e.target.closest("button[data-h]");
    if (!b) return;
    S.hours = Number(b.getAttribute("data-h"));
    try { localStorage.setItem("sec:hours", String(S.hours)); } catch (er) { /* fine */ }
    paintWin();
    route(true);
  });

  // ── a sortable table that becomes blocks on a narrow screen ────────────────────────────────────
  // `once`: a cell that is one token (a time) and does not break in two in a drawer's narrow column (index.html)
  function table(id, cols, rows, opts) {
    opts = opts || {};
    var st = S.sort[id] || { key: opts.sort || cols[0].key, dir: opts.dir || -1 };
    var col = cols.filter(function (c) { return c.key === st.key; })[0] || cols[0];
    var val = col.sortVal || function (r) { return r[col.key]; };
    var sorted = rows.slice().sort(function (a, b) {
      var x = val(a), y = val(b);
      if (x == null) x = ""; if (y == null) y = "";
      return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), LANG)) * st.dir;
    });
    var limit = S.shown[id] || 300;
    var head = cols.map(function (c) {
      var s = c.key === st.key ? (st.dir > 0 ? ' aria-sort="ascending"' : ' aria-sort="descending"') : "";
      return '<th data-sort="' + esc(c.key) + '"' + s + (c.title ? ' title="' + esc(c.title) + '"' : "") + ">" + esc(c.label) + "</th>";
    }).join("");
    var body = sorted.slice(0, limit).map(function (r, i) {
      return '<tr data-row="' + i + '"' + (opts.href ? ' data-href="' + esc(opts.href(r)) + '"' : "") + ">" + cols.map(function (c) {
        return "<td" + (c.key === "ts" || c.key === "last" ? ' class="once"' : "") + ' data-th="' + esc(c.label) + '"><div class="cell">' + c.html(r) + "</div></td>";
      }).join("") + "</tr>";
    }).join("");
    var rest = sorted.length - limit;
    var more = rest > 0 ? '<div class="more"><button class="btn ghost" type="button" data-more="' + esc(id) + '">' + L("עוד " + n(rest) + " שורות", n(rest) + " more rows") + "</button></div>" : "";
    return '<div class="tblwrap" data-table="' + esc(id) + '"><table class="table"><thead><tr>' + head + "</tr></thead><tbody>" + body + "</tbody></table></div>" + more;
  }
  document.addEventListener("click", function (e) {
    var th = e.target.closest("th[data-sort]");
    if (th) {
      var id = th.closest("[data-table]").getAttribute("data-table"), key = th.getAttribute("data-sort");
      var cur = S.sort[id] || {};
      S.sort[id] = { key: key, dir: cur.key === key ? -cur.dir : -1 };
      paint();
      return;
    }
    var more = e.target.closest("[data-more]");
    if (more) { var mid = more.getAttribute("data-more"); S.shown[mid] = (S.shown[mid] || 300) + 500; paint(); return; }
    var tr = e.target.closest("tr[data-href]");
    if (tr && !e.target.closest("a,button")) { location.hash = tr.getAttribute("data-href"); }
  });

  // ── the map ────────────────────────────────────────────────────────────────────────────────────
  var A1 = 1.340264, A2 = -0.081106, A3 = 0.000893, A4 = 0.003796, M = Math.sqrt(3) / 2;
  function ee(lon, lat) {
    var l = lon * Math.PI / 180, p = lat * Math.PI / 180, t = Math.asin(M * Math.sin(p)), t2 = t * t, t6 = t2 * t2 * t2;
    return [l * Math.cos(t) / (M * (A1 + 3 * A2 * t2 + t6 * (7 * A3 + 9 * A4 * t2))), t * (A1 + A2 * t2 + t6 * (A3 + A4 * t2))];
  }
  var XMAX = ee(180, 0)[0], YMAX = ee(0, 90)[1], SCALE = 1000 / (2 * XMAX);
  function px(lon, lat) { var q = ee(lon, lat); return [(q[0] + XMAX) * SCALE, (YMAX - q[1]) * SCALE]; }
  async function world() {
    if (S.world) return S.world;
    var r = await fetch("static/world.json").catch(binaNoAnswer);
    S.world = r.ok ? await r.json().catch(function () { return null; }) : null;
    return S.world;
  }
  function mapSvg(w, m) {
    if (!w) return '<div class="empty">' + L("המפה לא נטענה.", "The map did not load.") + "</div>";
    var hot = {};
    (m.pins || []).forEach(function (p) { if (p.dir === "in" && p.cc) hot[p.cc] = 1; });
    var land = Object.keys(w.countries).map(function (cc) {
      return '<path class="land' + (hot[cc] && S.mapMode !== "out" ? " hot" : "") + '" d="' + w.countries[cc] + '"><title>' + esc(country(cc)) + "</title></path>";
    }).join("");
    var pins = "", arcs = "";
    var me = m.me && m.me.lat != null ? px(m.me.lon, m.me.lat) : null;
    (m.pins || []).slice().reverse().forEach(function (p, i) {
      if (S.mapMode !== "both" && S.mapMode !== p.dir) return;
      var xy = px(p.lon, p.lat), r = Math.min(16, 2.5 + Math.sqrt(p.n || 1) * 0.55);
      var where = [country(p.cc), p.city].filter(Boolean).join(" · ");
      var tip, cls;
      if (p.dir === "in") {
        cls = "pin-in" + (p.banned ? " banned" : (p.private && !p.public ? " private" : ""));
        tip = where + " — " + addrs(p.ips) + ", " + reqs(p.n) + (p.fails ? ", " + n(p.fails) + L(" נכשלו", " failed") : "") + (p.banned ? ", " + n(p.banned) + L(" חסומות", " banned") : "");
      } else {
        cls = "pin-out";
        tip = where + " — " + cnt(p.ips, "יעדים", "destination", "destinations") + ", " + conns(p.n) + (p.names && p.names.length ? ": " + p.names.join(", ") : "");
        if (me) {
          var mx = (me[0] + xy[0]) / 2, my = Math.min(me[1], xy[1]) - Math.abs(me[0] - xy[0]) * 0.18 - 10;
          arcs += '<path class="arc" d="M' + me[0].toFixed(1) + "," + me[1].toFixed(1) + " Q" + mx.toFixed(1) + "," + my.toFixed(1) + " " + xy[0].toFixed(1) + "," + xy[1].toFixed(1) + '"/>';
        }
      }
      pins += '<circle class="' + cls + '" cx="' + xy[0].toFixed(1) + '" cy="' + xy[1].toFixed(1) + '" r="' + r.toFixed(1) + '" data-tip="' + esc(tip) + '"><title>' + esc(tip) + "</title></circle>";
    });
    var mine = "";
    if (me) {
      mine = '<circle class="me" cx="' + me[0].toFixed(1) + '" cy="' + me[1].toFixed(1) + '" r="6"><title>' + esc(L("הלשכה — ", "The DGO — ") + [country(m.me.cc), m.me.city].filter(Boolean).join(" · ")) + "</title></circle>" +
        '<text class="me-label" x="' + (me[0] + 9).toFixed(1) + '" y="' + (me[1] - 8).toFixed(1) + '" text-anchor="end">' + esc(m.office || L("הלשכה", "The DGO")) + "</text>";
    }
    return '<svg viewBox="0 0 1000 ' + w.h + '" role="img" aria-label="' + L("מפת הכתובות", "Map of the addresses") + '">' + land + arcs + pins + mine + "</svg>";
  }

  // ── views ──────────────────────────────────────────────────────────────────────────────────────
  async function vOverview() {
    var res = await Promise.all([api("api/summary?hours=" + S.hours), api("api/map?hours=" + S.hours), world(),
      api("api/verdict?hours=" + S.hours)]);
    if (!res[0].ok) return failed(L("הסיכום לא נקרא", "The summary was not read"), res[0]);
    var s = S.data.summary = res[0].d, k = s.kpi || {}, m = res[1].ok ? res[1].d : { pins: [] };
    S.data.map = m;
    S.data.verdict = res[3].ok ? res[3].d : null;
    renderNav();
    // THE ANSWER BEFORE THE COUNTS (DGO-1646): who the traffic is, whether anything got in, what the internet
    // tried, who signed in, every door into the machine — then the raw numbers and the map, as before
    var html = S.data.verdict ? verdictHtml(S.data.verdict, s) + '<h2 class="v-detailhead">' + L("המספרים המלאים", "The full numbers") + "</h2>" : "";
    html += modeCallout(s, k);
    var banState = k.bans ? "failed" : (k.would_ban ? "todo" : null);
    html += '<div class="pg-kpis">' +
      kpi(L("בקשות נכנסות", "Inbound requests"), n(k.requests), k.requests ? null : "zero", kindSub(k.kinds)) +
      kpi(L("כתובות", "Addresses"), n(k.addrs), k.addrs ? null : "zero", cnt(k.countries, "מדינות", "country", "countries")) +
      kpi(s.mode === "enforce" ? L("חסומות עכשיו", "Banned now") : L("היו נחסמות", "Would be banned"), n(s.mode === "enforce" ? k.bans : k.would_ban), banState, k.watching ? n(k.watching) + L(" במעקב", " being watched") : L("אין במעקב", "None being watched")) +
      kpi(L("כניסות שנכשלו", "Failed sign-ins"), n(k.signin_fail), k.signin_fail ? "todo" : null, n(k.signin_ok) + L(" הצליחו", " succeeded")) +
      kpi(L("יעדים יוצאים", "Outbound destinations"), n(k.out_dests), k.out_dests ? null : "zero", conns(k.out_conns)) +
      "</div>";
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מפה", "Map") + '</h3><span class="hint">' + mapHint(m) + '</span>' +
      '<div class="pg-actions"><div class="seg" id="mapMode" role="group" aria-label="' + L("מה מוצג במפה", "What the map shows") + '">' +
      ["both", "in", "out"].map(function (x) { return '<button type="button" data-mm="' + x + '" aria-pressed="' + (S.mapMode === x) + '">' + { both: L("שניהם", "Both"), "in": L("נכנס", "In"), out: L("יוצא", "Out") }[x] + "</button>"; }).join("") +
      "</div></div></div>" +
      '<div class="map" id="map">' + mapSvg(res[2], m) + "</div>" +
      '<div class="legend"><span><i class="in"></i>' + L("ניגשו לאתרים ולדלתות הציבוריים", "Reached the public sites and doors") + '</span><span><i class="pv"></i>' + L("נכנסו ליישומים הפרטיים", "Used the private apps") + "</span>" +
      '<span><i class="bn"></i>' + L("חסומים", "Banned") + '</span><span><i class="out"></i>' + L("הלשכה פנתה אליהם", "The DGO called them") + '</span><span class="attr">' + L("מיקום הכתובות", "Address locations") + ": DB-IP (CC BY 4.0)</span></div></section>";
    html += '<div class="cols">' + topApps(s) + topCountries(s) + "</div>";
    html += '<section class="pg-card" style="margin-top:14px"><div class="pg-cardhead"><h3>' + L("מה עובד", "What works") + '</h3><span class="hint">' + L("המקורות שהמסך הזה נשען עליהם", "The sources this screen relies on") + "</span></div>" + health(s) + "</section>";
    return html;
  }
  function kindSub(kinds) {
    kinds = kinds || {};
    var pub = (kinds["public"] || 0) + (kinds.none || 0) + (kinds.door || 0), prv = (kinds["private"] || 0) + (kinds.remote || 0) + (kinds.auth || 0);
    return n(prv) + L(" פרטי · ", " private · ") + n(pub) + L(" ציבורי", " public");
  }
  function kpi(label, value, state, sub) {
    var attr = state === "zero" ? ' class="pg-kpi is-zero"' : (state ? ' class="pg-kpi" data-state="' + state + '"' : ' class="pg-kpi"');
    return "<div" + attr + '><span class="pg-kpi-k" title="' + esc(label) + '">' + esc(label) + '</span><span class="pg-kpi-v num">' + value + "</span>" +
      (sub ? '<span class="sub">' + esc(sub) + "</span>" : "") + "</div>";
  }
  // ── the verdict (DGO-1646) ──────────────────────────────────────────────────────────────────────────
  // Each row the internet tried, said the way the owner would say it, and its five answers in the drawer:
  // who, why, what they got, what we did, and whether it needs him. One vocabulary: «סורקים», never «התקפה».
  var TRIED = {
    secrets: { t: L("חיפשו קבצי סודות", "Looked for secret files"), s: L("‎/.env, /.git, xmlrpc.php‎ ועוד", "/.env, /.git, xmlrpc.php and more"), who: L("ציידי סודות שעוברים על כל שרת באינטרנט", "Secret hunters that go over every server on the internet"),
      why: L("מחפשים שרת ששכח קובץ הגדרות פתוח", "They look for a server that left a settings file open"), did: L("נרשמו; במצב אכיפה הם נחסמים לשעה", "Recorded; when enforcing, they are banned for an hour") },
    signin: { t: L("ביקרו ביישומים ונשלחו לכניסה", "Visited apps and were sent to sign in"), s: L("כל כתובת של הלשכה שהתפרסמה", "Every address of the DGO that was published"), who: L("סורקי אינטרנט", "Internet scanners"),
      why: L("כל כתובת חדשה מתפרסמת ביומן התעודות הציבורי ונבדקת בתוך דקות", "Every new address is published in the public certificate log and checked within minutes"), did: L("כלום — זה התפקיד של הכניסה", "Nothing — that is what the sign-in is for") },
    bare: { t: L("פנו לכתובת בלי יישום", "Called an address with no app"), s: L("סריקה של הכתובת עצמה", "A scan of the address itself"), who: L("סורקי כתובות", "Address scanners"), why: L("סורקים את כל האינטרנט", "They scan the whole internet"),
      did: L("‏404, בלי שום יישום", "404, with no app at all") },
    door: { t: L("דפקו על דלת הקישור", "Knocked on the link door"), s: L("הדלת שדרכה הלשכות מתחברות", "The door the DGOs connect through"), who: L("סורקים", "Scanners"), why: L("הדלת פתוחה ב-443", "The door is open on 443"),
      did: L("בלי מפתח של לשכה אין חיבור", "Without a DGO's key there is no connection") },
    ssh: { t: L("ניסו להיכנס ב-SSH", "Tried to sign in over SSH"), s: L("השרת מקבל רק מפתחות", "The server accepts keys only"), who: L("רובוטים שמנחשים סיסמאות", "Robots that guess passwords"), why: L("פורט 22 פתוח בכל שרת", "Port 22 is open on every server"),
      did: L("נדחו", "Refused") }
  };
  function triedRow(t, s) {
    var d = TRIED[t.key], app = t.key.indexOf("public:") === 0 ? t.key.slice(7) : "";
    if (app) {
      var title = (((s.top || {}).apps || []).filter(function (a) { return a.app === app; })[0] || {}).title || app;
      d = { t: L("פתחו את ", "Opened ") + title, s: L("דף ציבורי בכוונה", "A page that is public on purpose"), who: L("סורקים וזוחלים", "Scanners and crawlers"), why: L("הדף פתוח לאינטרנט", "The page is open to the internet"),
        did: L("כלום — הדף ציבורי", "Nothing — the page is public") };
    }
    d = d || { t: t.key, s: "", who: "", why: "", did: "" };
    // the pill says what THESE requests got, from the numbers, never a fixed «stopped» (the second reader)
    var pillHtml = t["in"] ? pill(n(t["in"]) + L(" קיבלו תשובה פרטית", " got a private answer"), "bad") :
      t.key === "ssh" ? pill(L("נדחו", "refused"), "ok") : t.key === "bare" ? pill("404", "muted") : app ? pill(L("ציבורי", "public"), "info") :
      t.key === "secrets" ? (t.ok ? pill(n(t.ok) + L(" קיבלו דף ציבורי", " got a public page"), "warn") : pill(L("לא קיבלו כלום", "got nothing"), "ok")) :
      t.ok ? pill(L("קיבלו את דף הכניסה", "got the sign-in page"), "ok") : pill(L("נשלחו לכניסה", "sent to sign in"), "ok");
    return { html: '<li class="v-row" role="button" tabindex="0" data-tried="' + esc(t.key) + '"><span class="v-what">' + esc(d.t) + "<small>" + esc(d.s) + "</small></span>" +
      '<span class="v-n num">' + n(t.requests) + "<small>" + addrs(t.addrs) + "</small></span>" + pillHtml + "</li>",
      d: d, pill: pillHtml, needs: !!t["in"] };
  }
  var NOT_YET = L("לא נמדד עדיין", "not measured yet");
  var DOOR = {
    web: [L("אתר ויישומים", "Site and apps"), "443 · 80", function (d) { return d.n ? n(d.n) + L(" תשובות פרטיות יצאו החוצה", " private answers went out") : L("מאחורי הכניסה", "behind the sign-in"); }],
    ssh: ["SSH", "22", function (d) {
      return d["in"] ? L(n(d["in"]) + " כניסות שאינן שלנו", signs(d["in"]) + " not ours") : d.measured === false ? L("המפתחות לא נקראו", "the keys were not read")
        : d.unnamed ? L(n(d.unnamed) + " מפתחות בלי שם", cnt(d.unnamed, "", "key", "keys") + " with no name") : L(n(d.n) + " מפתחות, כולם עם שם", cnt(d.n, "", "key", "keys") + ", all named"); }],
    media: [L("פגישות: וידאו", "Meetings: video"), "UDP 10000", function (d) { return d.open ? L("פתוח לפגישות", "open for meetings") : L("סגור", "closed"); }],
    // a door the sensor does not watch yet says so: never «0» about what was not measured
    ipv6: ["IPv6", "", function (d) { return d.measured === false ? NOT_YET : d.open ? (d.state === "ok" ? L("אותה חומה כמו IPv4", "the same wall as IPv4") : L("פתוח, בלי חומה של השרת", "open, with no server firewall")) : L("לא בשימוש", "not in use"); }],
    closed: [L("פורטים סגורים", "Closed ports"), "", function (d) { return d.fence === "error" ? L("החומה לא נקראה", "the firewall was not read") : d.measured === false ? NOT_YET : d.fence === "absent" ? L("אין חומה של השרת", "no server firewall") : n(d.n) + L(" דפיקות נחסמו מאז ההפעלה", " knocks blocked since it started"); }],
    docker: [L("Docker בתוך הלשכה", "Docker inside the DGO"), "", function (d) { return d.value === "open" ? L("יישום יכול לקרוא סודות של אחר", "an app can read another's secrets") : d.value === "closed" ? L("יישום לא קורא סודות של אחר", "an app cannot read another's secrets") : L("לא נבדק", "not checked"); }],
    provider: [L("הסוכן של ספק השרת", "The server provider's agent"), "", function (d) {
      return d.measured === false ? NOT_YET : d.agent === false ? L("אין סוכן כזה בשרת", "no such agent on the server")
        : d.n || d.files ? L(n(d.n) + " פקודות כ-root", cnt(d.n, "", "command", "commands") + " as root") + (d.files ? " · " + L(n(d.files) + " קבצים נכתבו", cnt(d.files, "", "file", "files") + " written") : "") : L("לא הריץ כלום", "ran nothing"); }],
    console: [L("המסוף של הספק", "The provider's console"), "VNC · serial", function (d) { return d.measured === false ? NOT_YET : d.n ? L(n(d.n) + " כניסות במסוף", signs(d.n) + " at the console") : L("אין כניסות", "no sign-ins"); }]
  };
  function verdictHtml(v, s) {
    var w = v.who || {}, you = w.you || {}, off = w.office || {}, net = w.internet || {}, si = v.signins || {};
    var sshIn = ((si.ssh_in || {}).ok) || 0, inside = v.got_in > 0 || sshIn > 0;
    var say = v.got_in > 0 ? L("כתובת מבחוץ קיבלה תשובה מיישום פרטי.", "An outside address got an answer from a private app.") : sshIn ? L("מישהו שאינו מהמכונות שלנו נכנס ב-SSH.", "Someone who is not one of our machines signed in over SSH.") : L("אף אחד מבחוץ לא נכנס.", "Nobody from outside got in.");
    // the proof counts what it checked, in the window it checked — never the day table's total (the second reader)
    var raw = Math.round(v.raw_hours);
    var cover = v.raw_hours < v.hours ? L(" ב-" + n(raw) + " השעות האחרונות (הבקשות עצמן נשמרות שלושה ימים)", " in the last " + n(raw) + " hours (the requests themselves are kept for three days)") : "";
    var proof = v.got_in > 0 ? L("<b>" + n(v.got_in) + " תשובות</b> של יישום פרטי יצאו ל-" + n(v.got_in_addrs) + " כתובות מבחוץ" + cover + ". הכתובות ברשימת «נכנס».",
          "<b>" + cnt(v.got_in, "", "answer", "answers") + "</b> of a private app went to " + cnt(v.got_in_addrs, "", "outside address", "outside addresses") + cover + ". The addresses are in the “Inbound” list.")
      : sshIn ? L("<b>" + n(sshIn) + " כניסות SSH</b> מ-" + n((si.ssh_in || {}).addrs) + " כתובות, לא במפתח עם שם ולא מכתובת שלנו. הכתובות ברשימת «כניסות».",
          "<b>" + cnt(sshIn, "", "SSH sign-in", "SSH sign-ins") + "</b> from " + addrs((si.ssh_in || {}).addrs) + ", neither with a named key nor from an address of ours. The addresses are in the “Sign-ins” list.")
      : L("ביישומים הפרטיים: <b>0 תשובות</b> לכתובת מבחוץ, מתוך <b>" + n(v.checked) + "</b> בקשות של האינטרנט שנבדקו" + cover + ". כולן נעצרו בכניסה או קיבלו דף ציבורי.",
          "The private apps gave <b>0 answers</b> to an outside address, out of <b>" + n(v.checked) + "</b> internet requests checked" + cover + ". All of them were stopped at the sign-in or got a public page.");
    var day = n(Math.max(1, Math.ceil(v.age_days)));
    var learn = v.age_days < v.learning_days ? '<div class="v-learn">' + pill(L("לשכה חדשה · יום " + day, "New DGO · day " + day), "info") +
      "<span>" + L("בשבועיים הראשונים האינטרנט מגלה כתובות חדשות ביומן הציבורי של התעודות וסורק אותן. זה צפוי, ונרגע.", "For the first two weeks the internet finds new addresses in the public certificate log and scans them. This is expected, and it calms down.") + "</span></div>" : "";
    var html = '<section class="pg-card v-verdict" data-state="' + (inside ? "bad" : "ok") + '"><span class="v-mark">' + ICON(inside ? "alert" : "shield") + "</span><div>" +
      '<p class="v-say">' + say + '</p><p class="v-proof">' + proof + "</p>" + learn + "</div></section>";
    var ppl = (si.people || {}).ok, mch = (si.machines || {}).ok;
    var onceHe = ppl === 1 ? "פעם אחת" : n(ppl) + " פעמים", onceEn = ppl === 1 ? "once" : n(ppl) + " times";
    var sshHe = mch === 1 ? "בדיקת SSH אחת" : n(mch) + " בדיקות SSH";
    html += '<div class="pg-kpis v-who">' +
      kpi(L("שלך", "Yours"), n(you.requests), "done", L("מ-" + n(you.addrs) + " חיבורים שלך · נכנסת " + onceHe, "from " + conns(you.addrs) + " of yours · you signed in " + onceEn)) +
      kpi(L("של הלשכה עצמה", "The DGO's own"), n(off.requests), "running", L("ועוד " + sshHe + " של המחשבים שלנו. אלה לא כניסות של אנשים.", "and " + cnt(mch, "", "SSH check", "SSH checks") + " by our computers. These are not people signing in.")) +
      kpi(L("מהאינטרנט", "From the internet"), n(net.requests), "todo", L(n(net.addrs) + " כתובות מ-" + n(net.countries) + " מדינות · ", addrs(net.addrs) + " from " + cnt(net.countries, "", "country", "countries") + " · ") +
        (v.got_in ? n(v.got_in_addrs) + L(" קיבלו תשובה פרטית", " got a private answer") : L("אף אחת לא קיבלה תשובה פרטית", "none got a private answer"))) + "</div>";
    var rows = (v.tried || []).map(function (t) { return triedRow(t, s); });
    S.data.tried = rows;
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מה האינטרנט ניסה", "What the internet tried") + '</h3><span class="hint">' + L("לחיצה על שורה מסבירה אותה", "Press a row to have it explained") + "</span></div>" +
      (rows.length ? '<ul class="v-rows">' + rows.map(function (r) { return r.html; }).join("") + "</ul>" : '<div class="empty">' + L("אף כתובת מבחוץ בחלון הזה.", "No outside address in this window.") + "</div>") +
      '<p class="v-how">' + L("<b>איך מוצאים לשכה חדשה בתוך דקות:</b> כל יישום מקבל תעודת אבטחה, וכל תעודה מתפרסמת ביומן ציבורי. סורקים קוראים אותו ומגיעים לכל כתובת חדשה כדקה או שתיים אחרי שהתעודה שלה הונפקה. כך זה בכל שרת חדש.",
        "<b>How a new DGO is found within minutes:</b> every app gets a security certificate, and every certificate is published in a public log. Scanners read it and reach each new address a minute or two after its certificate was issued. It is the same for every new server.") + "</p></section>";
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("כניסות", "Sign-ins") + '</h3><span class="hint">' + L("אנשים, מכונות וזרים בנפרד", "People, machines and strangers apart") + '</span></div><div class="v-split">' +
      '<div><span class="pg-kpi-k">' + L("אנשים", "People") + '</span><span class="v-n num">' + n(ppl) + '</span><span class="sub">' + L("כניסות ללשכה", "sign-ins to the DGO") + ((si.people || {}).typo ? " · " + n(si.people.typo) + L(" סיסמאות שגויות שלך", " wrong passwords of yours") : "") + "</span></div>" +
      '<div><span class="pg-kpi-k">' + L("המחשבים שלנו", "Our computers") + '</span><span class="v-n num">' + n(mch) + '</span><span class="sub">' + L("בדיקות SSH במפתח עם שם", "SSH checks with a named key") + ((si.machines || {}).fail ? " · " + n(si.machines.fail) + L(" נכשלו", " failed") : "") + "</span></div>" +
      (sshIn ? '<div><span class="pg-kpi-k">' + L("נכנסו ב-SSH", "Signed in over SSH") + '</span><span class="v-n num">' + n(sshIn) + '</span><span class="sub">' + L("לא במפתח עם שם ולא מכתובת שלנו", "neither with a named key nor from an address of ours") + "</span></div>" : "") +
      '<div><span class="pg-kpi-k">' + L("זרים", "Strangers") + '</span><span class="v-n num">' + n(((si.strangers || {}).attempts || 0) + ((si.strangers || {}).sso_fail || 0)) +
      '</span><span class="sub">' + L("ניסיונות כניסה מ-" + n((si.strangers || {}).addrs) + " כתובות, כולם נדחו", "attempts from " + addrs((si.strangers || {}).addrs) + ", all refused") + "</span></div></div></section>";
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("הדלתות לשרת", "The doors to the server") + '</h3><span class="hint">' + L("כל דרך שבה אפשר לדבר עם המכונה", "Every way to talk to the machine") + '</span></div><ul class="v-rows">' +
      (v.doors || []).map(function (d) {
        var meta = DOOR[d.key] || [d.key, "", function () { return ""; }];
        var kind = { ok: "ok", warn: "warn", bad: "bad", info: "info" }[d.state] || "muted";
        return '<li class="v-row v-door"><span class="v-what">' + esc(meta[0]) + (meta[1] ? ' <span class="v-ltr">' + esc(meta[1]) + "</span>" : "") +
          (d.key === "provider" && d.last ? '<small class="v-ltr" title="' + esc(d.last) + '">' + esc(d.last) + "</small>" : "") +
          "</span><span></span>" + pill(meta[2](d), kind) + "</li>";
      }).join("") + "</ul></section>";
    function need(what, small, end) { return '<li class="v-row"><span class="v-what">' + what + "<small>" + small + "</small></span><span></span>" + end + "</li>"; }
    var needs = (v.needs || []).map(function (x) {
      if (x.key === "enforce") return need(L("מעבר לאכיפה", "Start enforcing"), L(n(x.n) + " כתובות היו נחסמות עכשיו. במצב צפייה הן נרשמות בלבד.", addrs(x.n) + " would be banned now. In watch mode they are only recorded."),
        '<a class="btn" href="#/bans">' + L("לאכיפה", "To enforcing") + "</a>");
      if (x.key === "ssh-in") return need(L("כניסות SSH שאינן שלנו", "SSH sign-ins that are not ours"), L(n(x.n) + " כניסות מ-" + n(x.addrs) + " כתובות, בלי מפתח עם שם. אם אחת מהן שלך — לתת שם למפתח; אם לא — להחליף מפתחות וסיסמאות.",
          signs(x.n) + " from " + addrs(x.addrs) + ", with no named key. If one of them is yours, name the key; if not, change the keys and passwords."),
        '<a class="btn danger" href="#/signins">' + L("לכניסות", "To the sign-ins") + "</a>");
      if (x.key === "provider") return need(L("ספק השרת מריץ פקודות כ-root בתוך המכונה", "The server provider runs commands as root inside the machine"), L(n(x.n) + " פקודות בחלון הזה. להשאיר, או להגביל לגיבויים ולכיבוי בלבד — במדיניות השרת.",
          cnt(x.n, "", "command", "commands") + " in this window. Leave it, or limit it to backups and shutdown only, in the server's policy."), pill(L("החלטה שלך", "your decision"), "need"));
      if (x.key === "keys") return need(L("מפתח SSH בלי שם", "An SSH key with no name"), L(n(x.n) + " מפתחות מורשים כ-root שאף רשומה לא מסבירה. לתת שם או להסיר.",
          cnt(x.n, "", "key", "keys") + " authorized as root that no record explains. Name or remove them."), '<a class="btn ghost" href="#/net">' + L("לרשת", "To the network") + "</a>");
      if (x.key === "docker") return need(L("הדלת של Docker פתוחה", "Docker's door is open"), L("יישום בלשכה יכול לקרוא סודות וקבצים של אחר. הלשכה צריכה את העדכון של DGO-1647.",
          "An app in the DGO can read another's secrets and files. The DGO needs the update of DGO-1647."), pill(L("דחוף", "urgent"), "bad"));
      return "";
    }).join("");
    if (needs) html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("צריך אותך", "Needs you") + '</h3></div><ul class="v-rows">' + needs + "</ul></section>";
    return html;
  }
  function openTried(key) {
    var r = (S.data.tried || []).filter(function (x) { return x.html.indexOf('data-tried="' + key + '"') >= 0; })[0];
    if (!r) return;
    openDrawer(esc(r.d.t), r.pill, '<div class="facts">' + fact(L("מי זה", "Who this is"), r.d.who) + fact(L("למה הגיע", "Why it came"), r.d.why) +
      fact(L("מה עשינו", "What we did"), r.d.did) + fact(L("צריך אותך?", "Does it need you?"), r.needs ? L("כן — כתובות מבחוץ קיבלו תשובה פרטית; הן ברשימת «נכנס»", "Yes — outside addresses got a private answer; they are in the “Inbound” list") : L("לא", "No")) +
      "</div>", "");
  }
  function mapHint(m) {
    var ins = (m.pins || []).filter(function (p) { return p.dir === "in"; }).length, outs = (m.pins || []).filter(function (p) { return p.dir === "out"; }).length;
    return L(n(ins) + " מקומות נכנסים · " + n(outs) + " מקומות יוצאים", cnt(ins, "", "inbound place", "inbound places") + " · " + cnt(outs, "", "outbound place", "outbound places"));
  }
  function modeCallout(s, k) {
    if (s.mode === "enforce") {
      return '<div class="callout ok"><div class="txt">' + L("<b>אכיפה פעילה.</b> מי שנחסם נעצר בליבת המחשב, לפני כל יישום. " + n(k.bans) + " כתובות חסומות עכשיו.",
          "<b>Enforcing.</b> Whoever is banned is stopped in the computer's kernel, before any app. " + addrs(k.bans) + " banned now.") + "</div>" +
        '<a class="btn ghost" href="#/bans">' + L("לחסימות", "To the bans") + "</a></div>";
    }
    return '<div class="callout warn"><div class="txt">' + L("<b>מצב צפייה.</b> האבטחה רואה ורושמת הכול, ומי שהיה נחסם מסומן «היה נחסם» — אף אחד לא נחסם בפועל עד שעוברים לאכיפה. ",
        "<b>Watch mode.</b> Security sees and records everything, and whoever would be banned is marked “would be banned” — nobody is really banned until you start enforcing. ") +
      (k.would_ban ? L(n(k.would_ban) + " כתובות היו נחסמות עכשיו.", addrs(k.would_ban) + " would be banned now.") : "") + "</div>" +
      '<a class="btn" href="#/bans" title="' + L("המעבר לאכיפה נעשה במסך החסימות, אחרי שרואים מי היה נחסם", "Enforcing is started on the bans screen, after you see who would be banned") + '">' + L("לאכיפה", "To enforcing") + "</a></div>";
  }
  function num(v) { return '<span class="num">' + n(v) + "</span>"; }
  function last(r) { return '<span title="' + esc(when(r.last)) + '">' + esc(ago(r.last)) + "</span>"; }
  // the column names every table shares
  var C = { addr: L("כתובת", "Address"), addrs: L("כתובות", "Addresses"), reqs: L("בקשות", "Requests"), conns: L("חיבורים", "Connections"), app: L("יישום", "App"),
    kind: L("סוג", "Kind"), place: L("מקום", "Place"), placeNet: L("מקום ורשת", "Place and network"), last: L("אחרון", "Last"), state: L("מצב", "State"), user: L("משתמש", "User"),
    port: L("פורט", "Port"), when: L("מתי", "When"), where: L("איפה", "Where"), result: L("תוצאה", "Result"), office: L("לשכה", "DGO"), request: L("בקשה", "Request"),
    answer: L("תשובה", "Answer"), rule: L("כלל", "Rule"), until: L("עד", "Until"), note: L("הערה", "Note"), dest: L("יעד", "Destination"), net: L("רשת", "Network"),
    failed: L("נכשלו", "Failed"), day: L("יום", "Day") };
  function topApps(s) {
    var rows = (s.top && s.top.apps) || [];
    var body = rows.length ? table("topapps", [
      { key: "title", label: C.app, html: function (r) { return "<b>" + esc(r.title || r.app || KIND.none) + "</b>" + (r.office ? '<span class="t2">' + L("לשכה ", "DGO ") + esc(r.office) + "</span>" : ""); }, sortVal: function (r) { return r.title || r.app; } },
      { key: "kind", label: C.kind, html: function (r) { return kindPill(r.kind); } },
      { key: "addrs", label: C.addrs, html: function (r) { return num(r.addrs); } },
      { key: "n", label: C.reqs, html: function (r) { return num(r.n); } }
    ], rows, { sort: "n", href: function () { return "#/in"; } }) : '<div class="empty">' + L("אף בקשה בחלון הזה.", "No requests in this window.") + "</div>";
    return '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מה נפתח", "What was opened") + "</h3></div>" + body + "</section>";
  }
  function topCountries(s) {
    var rows = (s.top && s.top.countries) || [];
    var body = rows.length ? table("topcc", [
      { key: "cc", label: L("מדינה", "Country"), html: function (r) { return "<b>" + esc(country(r.cc)) + "</b>"; }, sortVal: function (r) { return country(r.cc); } },
      { key: "addrs", label: C.addrs, html: function (r) { return num(r.addrs); } },
      { key: "n", label: C.reqs, html: function (r) { return num(r.n); } }
    ], rows, { sort: "n", href: function () { return "#/in"; } }) : '<div class="empty">' + noCountries(s) + "</div>";
    return '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מאיפה", "From where") + "</h3></div>" + body + "</section>";
  }
  // which of the three empty cases this is: no location database yet, only internal addresses, or nobody
  function noCountries(s) {
    var g = ((s.health || {}).geo) || {}, k = s.kpi || {};
    if (!g.files || !Object.keys(g.files).length) return L("מסד המיקום עדיין יורד — המדינות יופיעו כאן כשהוא מוכן.", "The location database is still downloading — the countries appear here when it is ready.");
    if (k.requests) return L("כל הכתובות בחלון הזה הן מהרשת הפנימית, ולכתובת פנימית אין מיקום.", "Every address in this window is from the internal network, and an internal address has no location.");
    return L("אף בקשה בחלון הזה.", "No requests in this window.");
  }
  function health(s) {
    var h = s.health || {}, parts = h.sensor_parts || {};
    function cell(k, ok, why) {
      var p = ok === true ? pill(L("עובד", "works"), "ok") : ok === false ? pill(L("לא עובד", "not working"), "bad") : pill(L("לא מוגדר", "not set up"), "muted");
      return '<div><span class="k">' + esc(k) + "</span>" + p + '<span class="why" title="' + esc(why || "") + '">' + esc(why || "") + "</span></div>";
    }
    var g = h.geo || {}, gf = Object.keys(g.files || {}), silent = (h.sensor || {}).age_s || "?";
    return '<div class="health">' +
      cell(L("יומן הכניסה ללשכה", "The DGO's entry log"), (h.edge || {}).ok, (h.edge || {}).error || (h.edge && h.edge.parsed ? L(n(h.edge.parsed) + " בקשות נקראו", reqs(h.edge.parsed) + " read") : "")) +
      cell(L("כניסות", "Sign-ins"), (h.auth || {}).ok, (h.auth || {}).error || "") +
      cell(L("החיישן", "The sensor"), (h.sensor || {}).ok, (h.sensor || {}).ok === false ? L("לא כתב " + (silent === 1 ? "שנייה אחת" : silent + " שניות"), "has not written for " + silent + (silent === 1 ? " second" : " seconds")) : "") +
      cell(L("מעקב חיבורים", "Connection tracking"), (parts.conntrack || {}).ok, (parts.conntrack || {}).error || ((parts.conntrack || {}).events ? cnt(parts.conntrack.events, "אירועים", "event", "events") : "")) +
      cell(L("שמות יעדים", "Destination names"), (parts.sniffer || {}).ok, (parts.sniffer || {}).error || ((parts.sniffer || {}).packets ? cnt(parts.sniffer.packets, "מנות", "packet", "packets") : "")) +
      cell(L("SSH במכונה", "SSH on the machine"), (parts.journal || {}).ok, (parts.journal || {}).error || "") +
      cell(L("אכיפה בליבה", "Enforcing in the kernel"), (parts.nft || {}).ok, (parts.nft || {}).error || "") +
      cell(L("נפח בליבה", "Volume in the kernel"), (parts.volume || {}).ok, (parts.volume || {}).error || ((parts.volume || {}).addrs ? addrs(parts.volume.addrs) : "")) +
      cell(L("מיקום כתובות", "Address locations"), gf.length ? true : (g.error ? false : null), g.error || (gf.length ? gf.join(" + ") : L("יורד בהפעלה הראשונה", "downloaded on the first start"))) +
      cell(L("דלת הקישור", "Link door"), (h.door || {}).ok, (h.door || {}).error || "") +
      cell(L("התראות", "Notifications"), (h.notify || {}).ok, (h.notify || {}).error || "") +
      "</div>";
  }

  async function vInbound() {
    var r = await api("api/inbound?hours=" + S.hours + (S.kind ? "&kind=" + encodeURIComponent(S.kind) : ""));
    if (!r.ok) return failed(L("רשימת הכתובות לא נקראה", "The list of addresses was not read"), r);
    S.data.inbound = r.d.rows || [];
    return filterBar(true) + '<section class="pg-card"><div class="pg-cardhead"><h3>' + C.addrs + '</h3><span class="hint" id="cnt"></span></div><div id="tbl"></div></section>';
  }
  function paintInbound() {
    var rows = filtered(S.data.inbound || []);
    $("cnt") && ($("cnt").textContent = addrs(rows.length));
    $("tbl").innerHTML = rows.length ? table("in", [
      { key: "ip", label: C.addr, html: function (r) { return ip(r.ip); } },
      { key: "cc", label: C.placeNet, html: function (r) { return place(r) + (r.org ? '<span class="t2" title="' + esc(r.asn ? "AS" + r.asn : "") + '">' + esc(r.org) + "</span>" : ""); }, sortVal: function (r) { return placeText(r); } },
      { key: "n", label: C.reqs, html: function (r) { return num(r.n); } },
      { key: "fails", label: C.failed, html: function (r) { return r.fails ? num(r.fails) : '<span class="muted">0</span>'; } },
      { key: "apps", label: L("מה נפתח", "Opened"), html: function (r) { return '<div class="chips">' + (r.apps || []).slice(0, 4).map(function (a) { return '<span class="chip" title="' + esc(a.app) + '">' + esc(a.title || a.app) + "</span>"; }).join("") + ((r.apps || []).length > 4 ? '<span class="chip">+' + ((r.apps || []).length - 4) + "</span>" : "") + "</div>"; }, sortVal: function (r) { return (r.apps || []).length; } },
      { key: "users", label: C.user, html: function (r) { return (r.users || []).length ? esc(r.users.join(", ")) : '<span class="muted">—</span>'; }, sortVal: function (r) { return (r.users || []).join(","); } },
      { key: "last", label: C.last, html: last },
      { key: "state", label: C.state, html: function (r) { return statePill(r.state); } }
    ], rows, { sort: "n", href: function (x) { return "#/in/" + x.ip; } }) : '<div class="empty">' + (S.q ? L("אף כתובת בחלון הזה שמתאימה לחיפוש.", "No address in this window matches the search.") : L("אף כתובת בחלון הזה.", "No addresses in this window.")) + "</div>";
  }
  function filtered(rows) {
    var q = (S.q || "").trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(function (r) { return JSON.stringify(r).toLowerCase().indexOf(q) >= 0 || country(r.cc).toLowerCase().indexOf(q) >= 0; });
  }
  function filterBar(withKinds) {
    var kinds = withKinds ? '<div class="seg" id="kinds" role="group" aria-label="' + C.kind + '">' + [["", L("הכול", "All")], ["public", KIND["public"]], ["private", KIND["private"]], ["remote", KIND.remote], ["auth", KIND.auth], ["door", L("דלת", "door")], ["none", KIND.none]].map(function (x) {
      return '<button type="button" data-kind="' + x[0] + '" aria-pressed="' + (S.kind === x[0]) + '" title="' + esc(KIND_HINT[x[0]] || L("כל הסוגים", "Every kind")) + '">' + x[1] + "</button>";
    }).join("") + "</div>" : "";
    return '<div class="toolbar"><input type="search" id="q" placeholder="' + L("חיפוש: כתובת, מדינה, רשת, יישום, משתמש…", "Search: address, country, network, app, user…") + '" value="' + esc(S.q) + '">' + kinds + "</div>";
  }

  async function vOutbound() {
    var r = await api("api/outbound?hours=" + S.hours);
    if (!r.ok) return failed(L("רשימת היעדים לא נקראה", "The list of destinations was not read"), r);
    S.data.outbound = r.d.rows || [];
    S.data.inports = r.d.inbound_ports || [];
    return filterBar(false) + '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("יעדים", "Destinations") + '</h3><span class="hint" id="cnt"></span></div><div id="tbl"></div></section>' +
      '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("פורטים שנפתחו מבחוץ, לא דרך הכניסה של הלשכה", "Ports opened from outside, not through the DGO's entrance") + '</h3><span class="hint">' + L("SSH, דואר, המנהרה של הקישור", "SSH, mail, the link's tunnel") + '</span></div><div id="tbl2"></div></section>';
  }
  function paintOutbound() {
    var rows = filtered(S.data.outbound || []);
    $("cnt") && ($("cnt").textContent = cnt(rows.length, "יעדים", "destination", "destinations"));
    $("tbl").innerHTML = rows.length ? table("out", [
      // the destination is its NAME when one was seen (a DNS answer, a TLS server name, its reverse
      // name), with the address under it; an address nobody named is the title itself
      { key: "names", label: C.dest, html: function (r) {
        return r.names && r.names.length
          ? '<b class="ltr" title="' + esc(r.names.join(", ")) + '">' + esc(r.names[0]) + "</b>" + '<span class="t2">' + ip(r.dst) + "</span>"
          : ip(r.dst);                  // what an unnamed address IS (r.local) is said once, in the place column
      }, sortVal: function (r) { return (r.names || [])[0] || "~" + r.dst; } },
      { key: "cc", label: C.placeNet, html: function (r) { return place(r) + (r.org ? '<span class="t2">' + esc(r.org) + "</span>" : ""); }, sortVal: function (r) { return placeText(r); } },
      { key: "apps", label: L("מי פנה", "Who called"), html: function (r) { return '<div class="chips">' + (r.apps || []).map(function (a) { return '<span class="chip">' + esc(a === "@host" ? HOST : a) + "</span>"; }).join("") + "</div>"; }, sortVal: function (r) { return (r.apps || []).join(","); } },
      { key: "n", label: C.conns, html: function (r) { return num(r.n) + (r.bytes_out || r.bytes_in ? '<span class="t2 num">↑' + bytes(r.bytes_out) + " ↓" + bytes(r.bytes_in) + "</span>" : ""); } },
      { key: "ports", label: L("פורטים", "Ports"), html: function (r) { return '<span class="num">' + esc((r.ports || []).slice(0, 4).join(" ")) + "</span>"; }, sortVal: function (r) { return (r.ports || []).join(","); } },
      { key: "last", label: C.last, html: last },
      { key: "state", label: C.state, html: function (r) { return statePill(r.state); } }
    ], rows, { sort: "n", href: function (x) { return "#/out/" + x.dst; } }) : '<div class="empty">' + (S.q ? L("אף חיבור יוצא בחלון הזה שמתאים לחיפוש.", "No outbound connection in this window matches the search.") : L("אף חיבור יוצא בחלון הזה.", "No outbound connections in this window.")) +
      L(" החיישן כותב כל חמש שניות.", " The sensor writes every five seconds.") + "</div>";
    var ports = S.data.inports || [];
    $("tbl2").innerHTML = ports.length ? table("inports", [
      { key: "port", label: C.port, html: function (r) { return '<span class="num">' + esc(r.port + "/" + r.proto) + "</span>"; } },
      { key: "addrs", label: C.addrs, html: function (r) { return num(r.addrs); } },
      { key: "n", label: C.conns, html: function (r) { return num(r.n); } },
      { key: "last", label: C.last, html: function (r) { return esc(ago(r.last)); } }
    ], ports, { sort: "n" }) : '<div class="empty">' + L("אף חיבור נכנס שלא דרך הכניסה של הלשכה.", "No inbound connection except through the DGO's entrance.") + "</div>";
  }

  async function vSignins() {
    var r = await api("api/signins?hours=" + Math.max(S.hours, 24));
    if (!r.ok) return failed(L("הכניסות לא נקראו", "The sign-ins were not read"), r);
    var d = S.data.signins = r.d;
    var keys = d.keys || [];
    var html = '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מפתחות SSH שנכנסו למכונה", "SSH keys that signed in to the machine") + '</h3><span class="hint">' + L("לפי טביעת המפתח; השם הוא ההערה שבקובץ המפתחות המורשים", "By the key's fingerprint; the name is the comment in the authorized keys file") + "</span></div>" +
      (keys.length ? table("keys", [
        { key: "label", label: L("מפתח", "Key"), html: function (r) { return "<b>" + esc(r.label || L("מפתח בלי הערה", "A key with no comment")) + "</b>" + (r.authorized ? "" : ' ' + pill(L("לא בקובץ המורשים", "not in the authorized file"), "warn")); } },
        { key: "type", label: C.kind, html: function (r) { return '<span class="mono small">' + esc(r.type || "—") + "</span>"; } },
        { key: "fp", label: L("טביעה", "Fingerprint"), html: function (r) { return '<span class="mono small ltr" title="' + esc(r.fp) + '">' + esc((r.fp || "").slice(0, 18)) + "…</span>"; } },
        { key: "n", label: L("כניסות", "Sign-ins"), html: function (r) { return num(r.n); } },
        { key: "addrs", label: C.addrs, html: function (r) { return num(r.addrs); } },
        { key: "last", label: L("אחרונה", "Last"), html: function (r) { return esc(ago(r.last)); } }
      ], keys, { sort: "n" }) : '<div class="empty">' + L("אף כניסת SSH בחלון הזה — או שלמכונה הזאת אין יומן SSH (מחשב נייד, Windows).", "No SSH sign-in in this window — or this machine keeps no SSH log (a laptop, Windows).") + "</div>") + "</section>";
    var rows = d.rows || [];
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("כל הכניסות", "Every sign-in") + '</h3><span class="hint">' + L(n(rows.length) + " אחרונות", "the last " + n(rows.length)) + "</span></div>" +
      (rows.length ? table("signins", [
        { key: "ts", label: C.when, html: function (r) { return '<span title="' + esc(when(r.ts)) + '">' + esc(ago(r.ts)) + "</span>"; } },
        { key: "src", label: C.where, html: function (r) { return esc(SRC[r.src] || r.src); } },
        { key: "verdict", label: C.result, html: function (r) { var v = VERDICT[r.verdict] || [r.verdict, "muted"]; return pill(v[0], v[1]); } },
        { key: "user", label: C.user, html: function (r) { return esc(r.user || "—") + (r.key_label ? '<span class="t2">' + esc(r.key_label) + "</span>" : ""); } },
        { key: "ip", label: C.addr, html: function (r) { return ip(r.ip); } },
        { key: "cc", label: C.place, html: function (r) { return place(r); } }
      ], rows, { sort: "ts", href: function (x) { return "#/in/" + x.ip; } }) : '<div class="empty">' + L("אף כניסה בחלון הזה.", "No sign-ins in this window.") + "</div>") + "</section>";
    return html;
  }

  async function vLinks() {
    var r = await api("api/links?hours=" + S.hours);
    if (!r.ok) return failed(L("תנועת הקישורים לא נקראה", "The links' traffic was not read"), r);
    var d = r.d, labels = d.offices || {};
    function office(o) { return esc(labels[o] || o || "—"); }
    var html = "";
    if (d.door && d.door.ok === false) html += '<div class="callout warn"><div class="txt"><b>' + L("יומן הדלת לא נקרא.", "The door's log was not read.") + "</b> " + esc(d.door.error || "") + L(" — מה שלשכות אחרות פתחו כאן לא מוצג עד שהדלת עונה.", " — what other DGOs opened here is not shown until the door answers.") + "</div></div>";
    html += '<div class="cols"><section class="pg-card"><div class="pg-cardhead"><h3>' + L("מה לשכות אחרות פתחו כאן", "What other DGOs opened here") + "</h3></div>" +
      ((d.served || []).length ? table("served", [
        { key: "office", label: C.office, html: function (x) { return "<b>" + office(x.office) + "</b>"; } },
        { key: "title", label: C.app, html: function (x) { return esc(x.title || x.app); } },
        { key: "user", label: L("בתור", "As"), html: function (x) { return esc(x.user || "—"); } },
        { key: "n", label: C.reqs, html: function (x) { return num(x.n) + (x.fails ? '<span class="t2">' + n(x.fails) + L(" נכשלו", " failed") + "</span>" : ""); } },
        { key: "last", label: C.last, html: function (x) { return esc(ago(x.last)); } }
      ], d.served, { sort: "n" }) : '<div class="empty">' + L("אף בקשה דרך דלת הקישור בחלון הזה.", "No requests through the link door in this window.") + "</div>") + "</section>" +
      '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מה נפתח מכאן אצל לשכות אחרות", "What was opened from here on other DGOs") + "</h3></div>" +
      ((d.used || []).length ? table("used", [
        { key: "office", label: C.office, html: function (x) { return "<b>" + office(x.office) + "</b>"; } },
        { key: "title", label: C.app, html: function (x) { return esc(x.title || x.app); } },
        { key: "addrs", label: C.addrs, html: function (x) { return num(x.addrs); } },
        { key: "n", label: C.reqs, html: function (x) { return num(x.n); } },
        { key: "last", label: C.last, html: function (x) { return esc(ago(x.last)); } }
      ], d.used, { sort: "n" }) : '<div class="empty">' + L("אף יישום של לשכה אחרת לא נפתח כאן בחלון הזה.", "No app of another DGO was opened here in this window.") + "</div>") + "</section></div>";
    var rec = d.recent || [];
    html += '<section class="pg-card" style="margin-top:14px"><div class="pg-cardhead"><h3>' + L("הבקשות האחרונות דרך הדלת", "The latest requests through the door") + "</h3></div>" +
      (rec.length ? table("door", [
        { key: "ts", label: C.when, html: function (x) { return '<span title="' + esc(when(x.ts)) + '">' + esc(ago(x.ts)) + "</span>"; } },
        { key: "office", label: C.office, html: function (x) { return office(x.office); } },
        { key: "title", label: C.app, html: function (x) { return esc(x.title || x.app); } },
        { key: "path", label: C.request, html: function (x) { return '<span class="mono small ltr">' + esc(x.method + " " + (x.path || "").slice(0, 80)) + "</span>"; } },
        { key: "status", label: C.answer, html: function (x) { return pill(String(x.status), x.status >= 500 ? "bad" : x.status >= 400 ? "warn" : "ok"); } },
        { key: "ms", label: L("זמן", "Time"), html: function (x) { return '<span class="num">' + n(x.ms) + " ms</span>"; } }
      ], rec, { sort: "ts" }) : '<div class="empty">' + L("אין בקשות אחרונות.", "No recent requests.") + "</div>") + "</section>";
    return html;
  }

  async function vBans() {
    var r = await api("api/bans");
    if (!r.ok) return failed(L("החסימות לא נקראו", "The bans were not read"), r);
    var d = S.data.bans = r.d;
    var rr = await api("api/rules");
    var rules = rr.ok ? rr.d : { allow: [], block: [] };
    var enforce = d.mode === "enforce";
    var html = '<section class="pg-card"><div class="pg-cardhead"><h3>' + C.state + "</h3>" +
      '<div class="pg-actions">' + (enforce ? '<button class="btn ghost" type="button" id="toObserve" title="' + L("להפסיק לאכוף: החסימות נשארות ברשימה ולא נעצרות בליבה", "Stop enforcing: the bans stay in the list and are not stopped in the kernel") + '">' + BACK + "</button>"
        : '<button class="btn" type="button" id="toEnforce" title="' + L("מכאן והלאה מי שנחסם נעצר בליבת המחשב", "From here on, whoever is banned is stopped in the computer's kernel") + '">' + START + "</button>") + "</div></div>" +
      '<div class="facts">' +
      fact(C.state, modeWord(enforce)) +
      fact(L("בתוקף בליבה", "In force in the kernel"), cnt((d.applied || {}).bans || 0, "חסימות", "ban", "bans") +
        ((d.applied || {}).stale ? L(" · לא מתעדכן מאז ", " · not updated since ") + when(d.applied.at) : "")) +
      fact(L("נעצרו בליבה", "Stopped in the kernel"), cnt(dropCount(d.applied), "מנות", "packet", "packets")) +
      fact(L("למידה עד", "Learning until"), d.learning_until && d.learning_until * 1000 > Date.now() ? when(d.learning_until) : L("הסתיימה", "over")) +
      "</div></section>";
    var jails = d.jails || {};
    function within(j) { return L(" ב־" + Math.round(j.window / 60) + " דק׳", " in " + Math.round(j.window / 60) + " min"); }
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("הכללים", "The rules") + '</h3><span class="hint">' + L("כתובת שעוברת סף נחסמת לשעה, ופי ארבעה בכל פעם חוזרת (עד שבוע)", "An address that passes a threshold is banned for an hour, and four times longer each time it returns (up to a week)") + '</span></div><div class="facts">' +
      fact(JAIL.scan, (jails.scan ? L(n(jails.scan.fails) + " כשלים או " + n(jails.scan.probes) + " נתיבי סריקה", cnt(jails.scan.fails, "", "failure", "failures") + " or " + cnt(jails.scan.probes, "", "scan path", "scan paths")) + within(jails.scan) : "—")) +
      fact(JAIL.auth, (jails.auth ? n(jails.auth.fails) + within(jails.auth) : "—")) +
      fact("SSH", (jails.sshd ? n(jails.sshd.fails) + within(jails.sshd) : "—")) +
      fact(NEVER, L("הרשת הפרטית, הלשכה עצמה, העדר, מי שנכנס בהצלחה, הרשימה למטה", "The private network, the DGO itself, the herd, whoever signed in, the list below")) +
      "</div></section>";
    var active = d.active || [];
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + (enforce ? L("חסומים עכשיו", "Banned now") : L("היו נחסמים עכשיו", "Would be banned now")) + '</h3><span class="hint">' + n(active.length) + "</span></div>" +
      (active.length ? table("bans", [
        { key: "ip", label: C.addr, html: function (b) { return ip(b.ip); } },
        { key: "cc", label: C.placeNet, html: function (b) { return place(b) + '<span class="t2">' + esc(b.org || "") + "</span>"; } },
        { key: "jail", label: C.rule, html: function (b) { return esc(JAIL[b.jail] || b.jail) + '<span class="t2" title="' + esc(b.reason) + '">' + esc(b.reason || "") + "</span>"; } },
        { key: "until", label: C.until, html: function (b) { return esc(left(b.until)); }, sortVal: function (b) { return b.until || 9e12; } },
        { key: "offences", label: L("פעמים", "Times"), html: function (b) { return num(b.offences); } },
        { key: "mode", label: C.state, html: function (b) { return b.mode === "enforce" ? statePill("banned") : statePill("would"); } },
        { key: "act", label: "", html: function (b) { return '<button class="btn ghost" type="button" data-unban="' + esc(b.ip) + '" title="' + L("להסיר את החסימה של " + esc(b.ip) + " עכשיו", "Lift the ban on " + esc(b.ip) + " now") + '">' + L("שחרור", "Release") + "</button>"; }, sortVal: function () { return 0; } }
      ], active, { sort: "since", href: function (b) { return "#/in/" + b.ip; } }) : '<div class="empty">' + (enforce ? L("אף כתובת לא חסומה עכשיו.", "No address is banned now.") : L("אף כתובת לא הייתה נחסמת עכשיו.", "No address would be banned now.")) + "</div>") + "</section>";
    var watching = d.watching || [];
    if (watching.length) {
      html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("במעקב", "Being watched") + '</h3><span class="hint">' + L("כתובות שצברו ראיות ועוד לא עברו סף", "Addresses that gathered evidence and have not passed a threshold yet") + "</span></div>" + table("watch", [
        { key: "ip", label: C.addr, html: function (w) { return ip(w.ip); } },
        { key: "fails", label: L("כשלים", "Failures"), html: function (w) { return num(w.fails); } },
        { key: "probes", label: L("נתיבי סריקה", "Scan paths"), html: function (w) { return num(w.probes); } },
        { key: "auth", label: JAIL.auth, html: function (w) { return num(w.auth); } },
        { key: "ssh", label: "SSH", html: function (w) { return num(w.ssh); } }
      ], watching, { sort: "fails", href: function (w) { return "#/in/" + w.ip; } }) + "</section>";
    }
    html += '<div class="cols">' + ruleCard("allow", L("מותרים תמיד", "Always allowed"), L("כתובת או טווח שלעולם לא נחסמים", "An address or a range that is never banned"), rules.allow || []) +
      ruleCard("block", L("חסימות יציאה", "Outbound blocks"), L("יעד שהלשכה לא תגיע אליו — המכונה והיישומים שלה", "A destination the DGO will not reach — the machine and its apps"), rules.block || []) + "</div>";
    var hist = d.history || [];
    html += '<section class="pg-card" style="margin-top:14px"><div class="pg-cardhead"><h3>' + L("היסטוריה", "History") + "</h3></div>" + (hist.length ? table("hist", [
      { key: "ts", label: C.when, html: function (x) { return '<span title="' + esc(when(x.ts)) + '">' + esc(ago(x.ts)) + "</span>"; } },
      { key: "ip", label: C.addr, html: function (x) { return ip(x.ip); } },
      { key: "action", label: L("מה", "What"), html: function (x) { return esc(ACTION[x.action] || x.action) + (x.mode && x.mode !== "enforce" && x.action === "ban" ? " " + pill(modeWord(false), "warn") : ""); } },
      { key: "jail", label: C.rule, html: function (x) { return esc(JAIL[x.jail] || x.jail || "—"); } },
      { key: "by", label: L("על ידי", "By"), html: function (x) { return esc(x.by === "jail" ? L("הכלל", "the rule") : x.by === "clock" ? L("השעון", "the clock") : (x.by || "—")); } }
    ], hist, { sort: "ts", href: function (x) { return "#/in/" + x.ip; } }) : '<div class="empty">' + L("עוד לא נחסם אף אחד.", "Nobody has been banned yet.") + "</div>") + "</section>";
    return html;
  }
  var START = L("מעבר לאכיפה", "Start enforcing"), BACK = L("חזרה לצפייה", "Back to watching"), NEVER = L("לעולם לא נחסמים", "Never banned"),
    ANY_TIME = [L("אפשר לחזור", "You can go back"), L("כן, בכל רגע", "Yes, at any moment")];
  function modeWord(enforce) { return enforce ? L("אכיפה", "enforcing") : L("צפייה", "watching"); }
  function dropCount(applied) {
    var c = (applied || {}).counters || {}, t = 0;
    Object.keys(c).forEach(function (k) { t += (c[k] || {}).packets || 0; });
    return t;
  }
  // ── «גישה»: the address gate (0.4 v040-105…109, v040-119) ─────────────────────────────────────────
  async function vAccess() {
    var r = await api("api/access");
    if (!r.ok) return failed(L("רשימת הגישה לא נקראה", "The access list was not read"), r);
    var d = S.data.access = r.d, rd = d.readiness || {}, enforce = d.mode === "enforce";
    var gs = rd.gate_seen || {}, seen = gs.mode, alive = !!rd.gate_alive;
    // the gate is said to read the list only while its heartbeat is fresh (rd.gate_alive, the server's GATE_HEARTBEAT):
    // a last word days old is a gate that stopped (reader 8)
    var gate = !d.file ? L("לא מוגדר בלשכה הזאת", "not set up in this DGO") : alive ? L("קורא את הרשימה", "reads the list") : seen === "none" ? L("אין לו רשימה", "has no list")
      : gs.at ? L("לא נשמע מאז ", "not heard from since ") + when(gs.at) : UNKNOWN;
    var html = '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("שער הכתובות", "The address gate") + '</h3><div class="pg-actions">' +
      (enforce ? '<button class="btn ghost" type="button" data-access-mode="observe" title="' + L("אף אחד לא נדחה; נרשם מי היה נדחה", "Nobody is refused; who would be refused is recorded") + '">' + BACK + "</button>"
        : d.file ? '<button class="btn" type="button" data-access-mode="enforce" title="' + L("רק כתובת מאושרת, מכשיר מאושר או קוד חי רואים את דף הכניסה", "Only an approved address, an approved device or a live code sees the sign-in page") + '">' + START + "</button>" : "") +
      "</div></div>" + (!d.file ? '<div class="callout warn"><div class="txt">' + L("<b>השער לא מוגדר בלשכה הזאת.</b> אין לו קובץ גישה (SECURITY_ACCESS_FILE), ולכן אין מה לאכוף.",
          "<b>The gate is not set up in this DGO.</b> It has no access file (SECURITY_ACCESS_FILE), so there is nothing to enforce.") + "</div></div>"
      : enforce ? (alive ? "" : '<div class="callout bad"><div class="txt"><b>' + (gs.at ? L("השער לא נשמע מאז ", "The gate has not been heard from since ") + esc(when(gs.at)) : L("השער לא נשמע", "The gate has not been heard from")) +
        "</b>" + L(" — ייתכן שהוא לא אוכף כלום.", " — it may be enforcing nothing.") + "</div></div>")
      : '<div class="callout ' + (rd.ready ? "ok" : "warn") + '"><div class="txt">' +
        (rd.ready ? L("<b>מוכן לאכיפה.</b> 48 שעות של צפייה, השער רץ, ואף אדם מהלשכה לא היה נדחה.", "<b>Ready to enforce.</b> 48 hours of watching, the gate runs, and nobody of the DGO would have been refused.")
          : L("<b>עדיין בצפייה.</b> " + n(rd.hours || 0) + " מתוך 48 שעות", "<b>Still watching.</b> " + n(rd.hours || 0) + " of 48 hours") +
            (rd.people_would_be_refused ? " · " + L(n(rd.people_would_be_refused) + " אנשים מהלשכה היו נדחים — לאשר את הכתובות שלהם לפני אכיפה", cnt(rd.people_would_be_refused, "", "person", "people") + " of the DGO would be refused — approve their addresses before enforcing") : "") +
            (alive && seen === "observe" ? "" : L(" · השער לא אמר לאחרונה שהוא קורא את הרשימה", " · the gate has not said lately that it reads the list"))) + "</div></div>") +
      '<div class="facts">' +
      fact(C.state, modeWord(enforce)) +
      fact(L("ברשימה", "In the list"), L(n(d.nets) + " כתובות וטווחים", cnt(d.nets, "", "address or range", "addresses and ranges"))) +
      fact(L("מכניסות ב־30 יום", "From sign-ins in 30 days"), addrs(d.signed_in)) +
      fact(L("הלשכה והעדר", "The DGO and the herd"), addrs((d.own || []).length + (d.herd || []).length)) +
      fact(L("מדינות פתוחות", "Open countries"), (d.countries || {}).codes && d.countries.codes.length ? d.countries.codes.join(", ") : L("אין", "none")) +
      fact(L("מכשירים מאושרים", "Approved devices"), d.devices_since ? L("מאז ", "since ") + when(d.devices_since) : L("כל מכשיר שסומן", "every marked device")) +
      fact(L("השער", "The gate"), gate) +
      "</div></section>";
    var rows = d.allowed || [];
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("כתובות שאושרו", "Approved addresses") + '</h3><span class="hint">' + n(rows.length) +
      L(" · כתובת או טווח, עם הערה ותוקף", " · an address or a range, with a note and an expiry") + "</span></div>" +
      (rows.length ? table("allowed", [
        { key: "value", label: C.addr, html: function (a) { return ip(a.value); } },
        { key: "note", label: C.note, html: function (a) { return esc(a.note || "—"); } },
        { key: "by", label: L("מי אישר", "Approved by"), html: function (a) { return esc(a.by || "—"); } },
        { key: "until", label: C.until, html: function (a) { return a.until ? esc(left(a.until)) : L("ללא הגבלה", "no limit"); }, sortVal: function (a) { return a.until || 9e12; } },
        { key: "act", label: "", html: function (a) { return '<button class="btn ghost" type="button" data-unrule="allow" data-value="' + esc(a.value) + '" title="' + L("להסיר את " + esc(a.value) + " מהרשימה", "Take " + esc(a.value) + " off the list") + '">' + L("הסרה", "Remove") + "</button>"; }, sortVal: function () { return 0; } }
      ], rows, { sort: "until" }) : '<div class="empty">' + L("אף כתובת לא אושרה ביד. מי שנכנס בהצלחה ב־30 הימים האחרונים ברשימה ממילא.", "No address was approved by hand. Whoever signed in during the last 30 days is on the list anyway.") + "</div>") +
      '<form class="formrow access-add" data-access-add>' +
      '<div class="field"><label>' + ADDR_RANGE + '</label><input name="value" class="ltr" required placeholder="' + EXAMPLE + '"></div>' +
      '<div class="field"><label>' + C.note + '</label><input name="note" placeholder="' + L("למי זה", "Who it is for") + '"></div>' +
      '<div class="field"><label>' + L("תוקף", "Expiry") + '</label><select name="hours"><option value="24">' + L("24 שעות", "24 hours") + '</option><option value="168">' + L("שבוע", "a week") + "</option>" +
      '<option value="0">' + L("ללא הגבלה", "no limit") + '</option></select></div><button class="btn" type="submit">' + L("אישור", "Approve") + "</button></form></section>";
    var days = Object.keys(d.days || {}).sort().reverse().slice(0, 14);
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("מה השער אמר", "What the gate said") + '</h3><span class="hint">' + L("לפי יום · שורה אחת לכתובת ב־10 דקות", "By day · one line per address in 10 minutes") + "</span></div>" +
      (days.length ? table("gatedays", [
        { key: "day", label: C.day, html: function (x) { return esc(x.day); } },
        { key: "refused", label: L("נדחו", "Refused"), html: function (x) { return num(x.refused); } },
        { key: "would", label: L("היו נדחים", "Would be refused"), html: function (x) { return num(x.would); } },
        { key: "requests", label: L("ביקשו אישור", "Asked for approval"), html: function (x) { return num(x.requests); } }
      ], days.map(function (k) { return Object.assign({ day: k }, d.days[k]); }), { sort: "day" }) : '<div class="empty">' + L("השער עוד לא אמר כלום.", "The gate has said nothing yet.") + "</div>") + "</section>";
    var t = await api("api/telegram"), tg = t.ok ? t.d : {};
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("קבוצת השליטה בטלגרם", "The control group on Telegram") + '</h3><div class="pg-actions">' +
      '<button class="btn ghost" type="button" data-pair title="' + L("קוד שכותבים בקבוצה: /pair ואחריו הקוד", "A code to write in the group: /pair and then the code") + '">' + L("קוד צימוד", "Pairing code") + "</button>" +
      "</div></div>" + (t.ok ? '<div class="facts">' +
        fact(L("הבוט", "The bot"), tg.bot ? tg.bot : tg.token ? L("לא מתחבר", "does not connect") : L("אין טוקן במשבצת", "no token in its slot")) +
        fact(L("הקבוצה", "The group"), tg.group ? (tg.group.title || L("קבוצה", "a group")) + (tg.group.by ? " · " + tg.group.by : "") : L("לא מחוברת", "not connected")) +
        fact(L("מחכות לקוד", "Waiting for a code"), cnt((tg.pending || []).length, "קבוצות", "group", "groups")) +
        (tg.error ? fact(L("תקלה", "Fault"), tg.error) : "") + "</div>"
        : '<div class="empty">' + L("מצב הבוט לא נקרא.", "The bot's state was not read.") + "</div>") + '<div id="pairCode"></div></section>';
    return html;
  }
  var ADDR_RANGE = L("כתובת או טווח", "Address or range"), EXAMPLE = L("203.0.113.7 או&lrm; 203.0.113.0/24", "203.0.113.7 or 203.0.113.0/24");

  // ── «דוח יומי»: the day's account (0.4 v040-118/119) ───────────────────────────────────────────────
  async function vReport() {
    S.repSeq = (S.repSeq || 0) + 1;            // a day asked for before this drawing is not drawn into it (reader 9)
    var cur = await api("api/digest");
    var kept = await api("api/report");
    var days = kept.ok ? (kept.d.days || []) : [];
    var at = kept.ok ? kept.d.at + " (" + kept.d.tz + ")" : "";
    // the account the 07:30 one will be, for the 24 hours up to now (api/digest's window) — not «today» (reader 8)
    var html = '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("24 השעות האחרונות", "The last 24 hours") + '</h3><span class="hint">' + L("נשלח כל יום ב־", "Sent every day at ") + esc(at) +
      "</span></div>" + (cur.ok ? '<pre class="report">' + esc(cur.d.title + "\n" + cur.d.body) + "</pre>" : '<div class="empty">' + L("הדוח לא נבנה.", "The report was not built.") + "</div>") + "</section>";
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("דוחות שנשלחו", "Reports that were sent") + '</h3><span class="hint">' + n(days.length) +
      L(" · הסופר נשמר 400 יום, המלא 35", " · the counting one is kept 400 days, the whole one 35") + "</span></div>" +
      (days.length ? '<div class="chips">' + days.slice(0, 31).map(function (dy) {
        return '<button class="chip" type="button" aria-pressed="false" data-report-day="' + esc(dy) + '">' + esc(dy) + "</button>";
      }).join("") + "</div>" +
      // a day further back than the chips: any kept day by its date (reader 8: 400 days kept, 31 chips)
      (days.length > 31 ? '<form class="pg-row report-pick" data-report-pick><input type="date" name="day" class="ltr" required min="' +
        esc(days[days.length - 1]) + '" max="' + esc(days[0]) + '" aria-label="' + L("יום אחר", "Another day") + '"><button class="btn ghost" type="submit">' + L("פתיחת יום", "Open a day") + "</button></form>" : "") +
      '<div id="reportDay"></div>' : '<div class="empty">' + L("עוד לא נשלח דוח — הראשון יישלח בשעה היומית.", "No report has been sent yet — the first goes out at the daily hour.") + "</div>") + "</section>";
    return html;
  }

  function fact(k, v) { return '<div><div class="k">' + esc(k) + '</div><div class="v" title="' + esc(v) + '">' + esc(v) + "</div></div>"; }
  function ruleCard(kind, title, hint, rows) {
    return '<section class="pg-card"><div class="pg-cardhead"><h3>' + esc(title) + '</h3><span class="hint">' + esc(hint) + "</span></div>" +
      (rows.length ? table("rule-" + kind, [
        { key: "value", label: kind === "allow" ? ADDR_RANGE : C.dest, html: function (r) { return ip(r.value); } },
        { key: "note", label: C.note, html: function (r) { return esc(r.note || "—"); } },
        { key: "until", label: C.until, html: function (r) { return esc(left(r.until)); } },
        { key: "act", label: "", html: function (r) { return '<button class="btn ghost" type="button" data-unrule="' + esc(kind) + '" data-value="' + esc(r.value) + '" title="' + L("להסיר את הכלל", "Remove the rule") + '">' + L("הסרה", "Remove") + "</button>"; }, sortVal: function () { return 0; } }
      ], rows, { sort: "since" }) : '<div class="empty">' + L("הרשימה ריקה.", "The list is empty.") + "</div>") +
      '<form class="formrow" data-rule="' + kind + '"><div class="field"><label>' + (kind === "allow" ? ADDR_RANGE : L("כתובת יעד", "Destination address")) + '</label><input name="value" class="ltr" required placeholder="' + (kind === "allow" ? EXAMPLE : "203.0.113.50") + '"></div>' +
      '<div class="field"><label>' + C.note + '</label><input name="note" placeholder="' + L("למה", "Why") + '"></div><button class="btn' + (kind === "block" ? " danger" : "") + '" type="submit">' + (kind === "allow" ? L("הוספה", "Add") : L("חסימה", "Block")) + "</button></form></section>";
  }

  // the volume is counted by the sensor's own kernel sets; conntrack's switch is the older, host-wide way
  function volText(v, ct) {
    if (v && v.ok) return L("נספר בליבה · ", "counted in the kernel · ") + addrs(v.addrs || 0);
    if (ct && ct.acct === 1) return L("נספר במעקב החיבורים", "counted by connection tracking");
    return v && v.error ? L("לא נספר — ", "not counted — ") + v.error : L("לא נספר — רואים חיבורים, לא נפחים", "not counted — connections are seen, volumes are not");
  }
  async function vNet() {
    var r = await api("api/network");
    if (!r.ok) return failed(L("פרטי הרשת לא נקראו", "The network's details were not read"), r);
    var f = r.d.facts || {}, ap = r.d.applied || {};
    if (!f.at) return '<div class="callout warn"><div class="txt">' + L("<b>החיישן עוד לא כתב.</b> הוא כותב את פרטי הרשת כל 30 שניות מרגע שהוא עולה.", "<b>The sensor has not written yet.</b> It writes the network's details every 30 seconds once it is up.") + "</div></div>";
    var ct = f.conntrack || {};
    var html = '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("המכונה ברשת", "The machine on the network") + '</h3><span class="hint">' + L("עודכן ", "Updated ") + esc(ago(f.at)) + "</span></div>" +
      '<div class="facts">' + fact(L("שם", "Name"), f.hostname || "—") + fact(L("ליבה", "Kernel"), f.kernel || "—") + fact(L("כתובת ציבורית", "Public address"), f.public_ip || L("לא ידועה", "unknown")) +
      fact(L("שער", "Gateway"), f.gateway || "—") + fact(L("חיבורים במעקב", "Tracked connections"), (ct.count != null ? n(ct.count) : "—") + (ct.max ? L(" מתוך ", " of ") + n(ct.max) : "")) +
      fact(L("נפח לכל כתובת", "Volume per address"), volText(f.health && f.health.volume, ct)) + "</div></section>";
    var ifs = (f.interfaces || []).filter(function (i) { return (i.addrs || []).length && !/^veth/.test(i.name); });
    var br = r.d.bridges || {}, ON = L("פעיל", "on"), OFF = L("כבוי", "off");
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("ממשקים", "Interfaces") + "</h3></div>" + table("ifaces", [
      { key: "name", label: L("ממשק", "Interface"), html: function (i) {
        return br[i.name] ? '<b class="ltr">' + esc(br[i.name]) + '</b><span class="t2 mono">' + esc(i.name) + "</span>" : '<span class="mono">' + esc(i.name) + "</span>";
      }, sortVal: function (i) { return br[i.name] || i.name; } },
      { key: "addrs", label: C.addrs, html: function (i) { return '<span class="mono small ltr">' + esc((i.addrs || []).join("  ")) + "</span>"; }, sortVal: function (i) { return (i.addrs || []).join(); } },
      { key: "state", label: C.state, html: function (i) { return pill(i.state === "UP" || i.state === "UNKNOWN" ? ON : OFF, i.state === "DOWN" ? "muted" : "ok"); } }
    ], ifs, { sort: "name", dir: 1 }) + "</section>";
    var ls = f.listen || [];
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("פורטים מאזינים", "Listening ports") + '</h3><span class="hint">' + L("פתוח לכל הרשתות = כל מי שמגיע למכונה יכול לנסות", "Open to every network = whoever reaches the machine can try") + "</span></div>" + table("listen", [
      { key: "port", label: C.port, html: function (l) { return '<span class="num">' + esc(l.port + "/" + l.proto) + "</span>"; } },
      { key: "scope", label: L("פתוח ל־", "Open to"), html: function (l) { return l.scope === "all" ? pill(L("כל הרשתות", "every network"), "warn") : l.scope === "loopback" ? pill(L("המכונה בלבד", "the machine only"), "ok") : pill(L("כתובת אחת", "one address"), "info"); } },
      { key: "addr", label: C.addr, html: function (l) { return ip(l.addr); } },
      { key: "apps", label: L("שייך ל־", "Belongs to"), html: function (l) { return (l.apps || []).length ? '<div class="chips">' + l.apps.map(function (a) { return '<span class="chip">' + esc(a) + "</span>"; }).join("") + "</div>" : '<span class="muted">' + L("שירות של המכונה", "a service of the machine") + "</span>"; }, sortVal: function (l) { return (l.apps || []).join(); } }
    ], ls, { sort: "port", dir: 1 }) + "</section>";
    html += routerCard(f.router || {});
    var hp = f.health || {};
    function part(p, good) { return (p || {}).ok ? good(p) : ((p || {}).error || L("לא עובד", "not working")); }
    var WORKS = L("עובד · ", "works · ");
    html += '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("החיישן", "The sensor") + '</h3><span class="hint">' + L("תהליך אחד ברשת של המכונה, בלי פורט ובלי מאזין; שתי הרשאות בלבד", "One process on the machine's network, with no port and no listener; two permissions only") + '</span></div><div class="facts">' +
      fact(L("מעקב חיבורים", "Connection tracking"), part(hp.conntrack, function (p) { return WORKS + cnt(p.events, "אירועים", "event", "events"); })) +
      fact(L("שמות יעדים", "Destination names"), part(hp.sniffer, function (p) { return WORKS + cnt(p.packets, "מנות", "packet", "packets"); })) +
      fact(L("יומן SSH", "SSH log"), part(hp.journal, function (p) { return WORKS + cnt(p.lines, "שורות", "line", "lines"); })) +
      fact(L("אכיפה בליבה", "Enforcing in the kernel"), part(hp.nft, function () { return L("הטבלה של החיישן פעילה", "the sensor's table is on"); })) +
      fact(L("נפח בליבה", "Volume in the kernel"), part(hp.volume, function (p) { return WORKS + addrs(p.addrs); })) +
      fact(L("מצב שנאכף", "Mode in force"), ap.stale ? L("לא מתעדכן מאז ", "not updated since ") + when(ap.at) : modeWord(ap.mode === "enforce")) + "</div></section>";
    return html;
  }
  function routerCard(r) {
    var rs = r.routers || [];
    var declared = rs.some(function (x) { return x.role === "declared"; });
    var html = '<section class="pg-card"><div class="pg-cardhead"><h3>' + (rs.length > 1 ? L("השער והנתב", "The gateway and the router") : L("הנתב", "The router")) + '</h3><span class="hint">' + (r.at ? L("נבדק ", "Checked ") + esc(ago(r.at)) : L("נבדק כל 5 דקות", "Checked every 5 minutes")) + "</span></div>";
    if (!rs.length) {
      var gws = esc((r.candidates || []).join(", "));
      return html + '<div class="empty">' + (gws ? L("השער " + gws + " לא ענה באף פורט ניהול.", "The gateway " + gws + " did not answer on any management port.") : L("השער של המכונה הזאת אינו כתובת פרטית — שרת בחוות שרתים, בלי נתב ביתי מולו.", "This machine's gateway is not a private address — a server in a data center, with no home router in front of it.")) + "</div></section>";
    }
    rs.forEach(function (x, i) {
      var hdr = x.http || {}, up = x.upnp;
      // the first hop, when the owner also declared a router behind it, is the VM host's virtual router
      var virt = x.role === "gateway" && declared, ANSWERS = L("עונה", "answers");
      if (rs.length > 1) {
        html += '<h4 class="blockhead"' + (i ? ' style="margin-top:16px"' : "") + ">" + (x.role === "declared" ? L("הנתב הפיזי", "The physical router") : virt ? L("הנתב הווירטואלי — המחשב שמריץ את המנוע", "The virtual router — the computer that runs the engine") : L("השער הראשון", "The first gateway")) + "</h4>" +
          (virt ? '<div class="pg-note" style="margin-bottom:8px">' + L("המכונה של הלשכה רצה בתוך מכונה וירטואלית, והשער שלה הוא המחשב המארח. הפורטים כאן הם שלו; הנתב שבבית הוא הבא בתור.", "The DGO's machine runs inside a virtual machine, and its gateway is the host computer. The ports here are the host's; the router at home comes next.") + "</div>" : "");
      }
      html += '<div class="facts">' + fact(C.addr, x.ip) + fact(L("דגם (לפי דף הניהול)", "Model (from its management page)"), hdr.title || "—") + fact(L("שרת", "Server"), hdr.server || "—") +
        fact(L("פורטי ניהול פתוחים", "Open management ports"), (x.open || []).join(" ")) +
        fact("UPnP", up ? (up.device ? [up.device.manufacturer, up.device.modelName].filter(Boolean).join(" ") || ANSWERS : ANSWERS) : L("כבוי — אף יישום ברשת לא יכול לפתוח פורט בנתב", "off — no app on the network can open a port on the router")) +
        fact(L("כתובת חיצונית", "Outside address"), (up && up.external_ip) || "—") + "</div>";
      if (up && (up.mappings || []).length) {
        html += '<h4 style="margin:12px 0 6px">' + L("פורטים שהנתב מעביר פנימה", "Ports the router forwards inside") + "</h4>" + table("upnp", [
          { key: "external_port", label: L("חיצוני", "Outside"), html: function (m) { return '<span class="num">' + esc(m.external_port + "/" + m.protocol) + "</span>"; } },
          { key: "client", label: L("אל", "To"), html: function (m) { return ip(m.client + ":" + m.internal_port); } },
          { key: "description", label: L("תיאור", "Description"), html: function (m) { return esc(m.description || "—"); } },
          { key: "enabled", label: L("פעיל", "On"), html: function (m) { return m.enabled === "1" ? pill(L("פעיל", "on"), "warn") : pill(L("כבוי", "off"), "muted"); } }
        ], up.mappings, { sort: "external_port", dir: 1 });
      }
      html += '<div class="pg-row" style="margin-top:10px"><a class="btn ghost" target="_blank" rel="noopener noreferrer" href="http://' + esc(x.ip) + '/" title="' + L("דף הניהול של הנתב נפתח בחלון חדש — הסיסמה מוקלדת שם, לא כאן", "The router's management page opens in a new window — its password is typed there, not here") + '">' + L("דף הניהול של הנתב", "The router's management page") + "</a>" +
        '<span class="pg-note">' + L("ניהול מלא של הנתב (מכשירים מחוברים, העברות פורטים, חומת אש) דורש את סיסמת הניהול שלו, שמורה בכספת החיבורים.", "Managing the router fully (connected devices, port forwards, firewall) needs its management password, kept in the connections vault.") + "</span></div>";
    });
    return html + "</section>";
  }

  async function vHerd() {
    var r = await api("api/herd?hours=" + S.hours);
    if (!r.ok) return failed(L("העדר לא נקרא", "The herd was not read"), r);
    var d = r.d, rows = [];
    var me = d.self || {};
    rows.push({ office: d.office, label: L("הלשכה הזאת", "This DGO"), ok: true, self: true, data: me });
    (d.offices || []).forEach(function (o) { rows.push(o); });
    function k(o) { return (o.data || {}).kpi || {}; }
    function col(key, label, val) { return { key: key, label: label, html: function (o) { return o.ok ? num(val(k(o))) : "—"; }, sortVal: function (o) { return val(k(o)) || 0; } }; }
    return '<section class="pg-card"><div class="pg-cardhead"><h3>' + L("הלשכות", "The DGOs") + '</h3><span class="hint">' + L("כל אחת קוראת את המכונה שלה; כאן נאסף מה שהן אומרות, דרך הקישור", "Each reads its own machine; what they say is gathered here, through the link") + "</span></div>" + table("herd", [
      { key: "office", label: C.office, html: function (o) { return "<b>" + esc(o.label || o.office) + '</b><span class="t2 mono">' + esc(o.office) + "</span>"; } },
      { key: "ok", label: C.state, html: function (o) { return o.ok ? (((o.data || {}).mode === "enforce") ? pill(modeWord(true), "ok") : pill(modeWord(false), "warn")) : (o.installed === false ? pill(L("לא מותקן", "not installed"), "muted", o.error) : pill(L("לא עונה", "no answer"), "bad", o.error)); }, sortVal: function (o) { return o.ok ? 1 : 0; } },
      col("req", C.reqs, function (x) { return x.requests; }),
      col("addrs", C.addrs, function (x) { return x.addrs; }),
      col("bans", L("חסימות", "Bans"), function (x) { return (x.bans || 0) + (x.would_ban || 0); }),
      col("out", L("יעדים יוצאים", "Outbound destinations"), function (x) { return x.out_dests; }),
      { key: "why", label: "", html: function (o) { return o.self ? '<a class="btn ghost" href="#/">' + L("כאן", "Here") + "</a>" : (o.ok ? '<a class="btn ghost" href="../security.' + encodeURIComponent(o.office) + '/" title="' + L("האבטחה של הלשכה הזאת, כפי שהיא רואה את עצמה", "This DGO's security, as it sees itself") + '">' + L("פתיחה", "Open") + "</a>" : '<span class="muted small">' + esc(o.error || "") + "</span>"); }, sortVal: function () { return 0; } }
    ], rows, { sort: "ok" }) + "</section>";
  }

  // ── the drawers ────────────────────────────────────────────────────────────────────────────────
  function openDrawer(title, pillHtml, body, foot) {
    $("drawerTitle").innerHTML = title;
    $("drawerPill").innerHTML = pillHtml || "";
    $("drawerBody").innerHTML = body;
    $("drawerFoot").innerHTML = foot || "";
    $("drawer").classList.remove("hidden");
    $("scrim").classList.remove("hidden");
    $("drawerClose").focus();
  }
  function closeDrawer() {
    if ($("drawer").classList.contains("hidden")) return;
    $("drawer").classList.add("hidden");
    $("scrim").classList.add("hidden");
    var base = "#/" + (S.view || "");
    if (location.hash !== base) history.replaceState(null, "", base);
  }
  $("drawerClose").addEventListener("click", closeDrawer);
  $("scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeDrawer(); });
  function h3(t) { return '<h3 style="margin:16px 0 8px;font-size:15px">' + t + "</h3>"; }
  function netOf(a) { return (a.org || "—") + (a.asn ? " · AS" + a.asn : ""); }

  async function dInbound(addr) {
    openDrawer(ip(addr), "", '<div class="skel">' + LOADING + "</div>", "");
    var r = await api("api/inbound/" + encodeURIComponent(addr));
    if (!r.ok) { $("drawerBody").innerHTML = failed(L("הכתובת לא נקראה", "The address was not read"), r); return; }
    var d = r.d, a = d.addr || {}, b = d.ban && d.ban.active ? d.ban : null;
    var st = b ? (b.mode === "enforce" ? "banned" : "would") : ({ "signed-in": "trusted", allowed: "allowed", herd: "herd", own: "own", "private": "own" }[d.trust] || "seen");
    var body = '<div class="facts">' + fact(C.place, placeText(a) || UNKNOWN) + fact(C.net, netOf(a)) +
      fact(L("נראתה לראשונה", "First seen"), when(a.first)) + fact(L("נראתה לאחרונה", "Last seen"), when(a.last)) + fact(L("משתמשים", "Users"), (a.users || []).join(", ") || "—") +
      fact(L("אמון", "Trust"), { "signed-in": L("נכנסה בהצלחה", "signed in"), allowed: L("ברשימת המותרים", "on the allowed list"), herd: L("לשכה בעדר", "a DGO of the herd"), own: L("הלשכה עצמה", "the DGO itself"), "private": L("רשת פרטית", "a private network") }[d.trust] || L("אין", "none")) + "</div>";
    if (b) body += '<div class="callout ' + (b.mode === "enforce" ? "bad" : "warn") + '" style="margin-top:12px"><div class="txt"><b>' + (b.mode === "enforce" ? L("חסומה", "Banned") : L("הייתה נחסמת", "Would be banned")) + "</b> — " + esc(JAIL[b.jail] || b.jail) + ": " + esc(b.reason || "") + " · " + esc(left(b.until)) + " · " + L("פעם ", "time ") + n(b.offences) + "</div></div>";
    var hits = d.hits || [];
    body += h3(L("הבקשות האחרונות", "The latest requests")) + (hits.length ? table("ip-hits", [
      { key: "ts", label: C.when, html: function (h) { return '<span title="' + esc(when(h.ts)) + '">' + esc(ago(h.ts)) + "</span>"; } },
      { key: "kind", label: C.kind, html: function (h) { return kindPill(h.kind); } },
      { key: "title", label: C.app, html: function (h) { return esc(h.title || h.app || "—") + (h.office ? '<span class="t2">' + L("לשכה ", "DGO ") + esc(h.office) + "</span>" : ""); } },
      { key: "path", label: C.request, html: function (h) { return '<span class="mono small ltr" title="' + esc(h.ua || "") + '">' + esc((h.method || "") + " " + (h.path || "").slice(0, 70)) + "</span>"; } },
      { key: "status", label: C.answer, html: function (h) { return pill(String(h.status), h.status >= 500 ? "bad" : h.status >= 400 ? "warn" : "ok"); } }
    ], hits, { sort: "ts" }) : '<div class="empty">' + L("אין בקשות שמורות (נשמרות שלושה ימים).", "No requests are kept (they are kept for three days).") + "</div>");
    var sig = d.signins || [];
    if (sig.length) body += h3(L("כניסות מהכתובת הזאת", "Sign-ins from this address")) + table("ip-sig", [
      { key: "ts", label: C.when, html: function (s) { return esc(ago(s.ts)); } },
      { key: "src", label: C.where, html: function (s) { return esc(SRC[s.src] || s.src); } },
      { key: "verdict", label: C.result, html: function (s) { var v = VERDICT[s.verdict] || [s.verdict, "muted"]; return pill(v[0], v[1]); } },
      { key: "user", label: C.user, html: function (s) { return esc(s.user || "—"); } }
    ], sig, { sort: "ts" });
    var trusted = d.trust === "private" || d.trust === "own", BAN = L("חסימה", "Ban");
    var foot = b ? '<button class="btn" type="button" id="dUnban">' + L("שחרור החסימה", "Lift the ban") + "</button>"
      : (trusted ? '<span class="pg-note">' + L("כתובת של הלשכה עצמה או של הרשת הפרטית — לא נחסמת.", "An address of the DGO itself or of the private network — it is never banned.") + "</span>"
        : '<select id="dMinutes" aria-label="' + L("לכמה זמן", "For how long") + '"><option value="60">' + L("לשעה", "for an hour") + '</option><option value="1440">' + L("ליום", "for a day") + '</option><option value="10080" selected>' + L("לשבוע", "for a week") + '</option><option value="0">' + L("לצמיתות", "for good") + "</option></select>" +
          '<button class="btn ghost" type="button" id="dAllow" title="' + L("הכתובת לא תיחסם לעולם", "The address will never be banned") + '">' + L("התרה תמיד", "Always allow") + "</button>" +
          '<button class="btn danger" type="button" id="dBan">' + BAN + "</button>");
    openDrawer(ip(addr), statePill(st), body, foot);
    var bb = $("dBan"), ub = $("dUnban"), al = $("dAllow");
    if (bb) bb.onclick = async function () {
      var minutes = Number($("dMinutes").value);
      var ok = await binaAsk({ title: L("לחסום את " + addr + "?", "Ban " + addr + "?"), body: S.data.summary && S.data.summary.mode !== "enforce" ? L("המסך במצב צפייה: החסימה תירשם ותיאכף רק אחרי מעבר לאכיפה.", "Watch mode is on: the ban is recorded, and is enforced only after you start enforcing.") : L("הכתובת תיעצר בליבת המחשב, לפני כל יישום.", "The address is stopped in the computer's kernel, before any app."),
        ok: BAN, danger: true, facts: [[C.addr, addr], [C.place, placeText(a) || UNKNOWN], [C.net, a.org || "—"], [L("משך", "Length"), $("dMinutes").selectedOptions[0].textContent], [L("בקשות שמורות", "Kept requests"), n(hits.length)]] });
      if (!ok) return;
      try { await send("POST", "api/bans", { ip: addr, minutes: minutes, reason: L("חסימה ידנית", "banned by hand") }); binaTell(L("הכתובת נחסמה", "The address was banned"), "ok"); dInbound(addr); }
      catch (e) { binaTell(e.message, "bad"); }
    };
    if (ub) ub.onclick = async function () {
      try { await send("DELETE", "api/bans/" + encodeURIComponent(addr)); binaTell(L("החסימה שוחררה", "The ban was lifted"), "ok"); dInbound(addr); }
      catch (e) { binaTell(e.message, "bad"); }
    };
    if (al) al.onclick = async function () {
      var ok = await binaAsk({ title: L("להתיר את " + addr + " תמיד?", "Always allow " + addr + "?"), body: L("הכללים לא יחסמו אותה לעולם, גם אם תסרוק או תיכשל בכניסה.", "The rules will never ban it, even if it scans or fails to sign in."), ok: L("התרה", "Allow"), facts: [[C.addr, addr], [C.net, a.org || "—"]] });
      if (!ok) return;
      try { await send("POST", "api/rules", { kind: "allow", value: addr, note: L("הותרה מהמסך", "allowed from the screen") }); binaTell(L("הכתובת ברשימת המותרים", "The address is on the allowed list"), "ok"); dInbound(addr); }
      catch (e) { binaTell(e.message, "bad"); }
    };
  }

  async function dOutbound(addr) {
    openDrawer(ip(addr), "", '<div class="skel">' + LOADING + "</div>", "");
    var r = await api("api/outbound/" + encodeURIComponent(addr));
    if (!r.ok) { $("drawerBody").innerHTML = failed(L("היעד לא נקרא", "The destination was not read"), r); return; }
    var d = r.d, a = d.addr || {}, BLOCK = L("חסימה", "Block");
    var title = (d.names && d.names[0] ? '<span class="ltr">' + esc(d.names[0].name) + "</span> · " : "") + ip(addr);
    var body = '<div class="facts">' + fact(C.place, placeText(a) || UNKNOWN) + fact(C.net, netOf(a)) +
      fact(L("שמות", "Names"), (d.names || []).map(function (x) { return x.name; }).join(", ") || "—") + fact(L("נראה לראשונה", "First seen"), when(a.first)) + "</div>";
    body += h3(L("מי פנה, לאן ומתי", "Who called, where and when")) + ((d.flows || []).length ? table("dst-flows", [
      { key: "app", label: L("מי", "Who"), html: function (f) { return esc(f.app === "@host" ? HOST : f.app); } },
      { key: "port", label: C.port, html: function (f) { return '<span class="num">' + esc(f.port + "/" + f.proto) + "</span>"; } },
      { key: "n", label: C.conns, html: function (f) { return num(f.n); } },
      { key: "day", label: C.day, html: function (f) { return '<span class="num">' + esc(f.day) + "</span>"; } },
      { key: "last", label: C.last, html: function (f) { return esc(ago(f.last)); } }
    ], d.flows, { sort: "last" }) : '<div class="empty">' + L("אין חיבורים שמורים.", "No connections are kept.") + "</div>");
    var foot = d.blocked ? '<button class="btn" type="button" id="dUnblock">' + L("הסרת החסימה", "Remove the block") + "</button>" : '<button class="btn danger" type="button" id="dBlock">' + L("חסימת יציאה ליעד", "Block calls to it") + "</button>";
    openDrawer(title, d.blocked ? statePill("blocked") : pill(L("פתוח", "open"), "ok"), body, foot);
    var bl = $("dBlock"), ub = $("dUnblock");
    if (bl) bl.onclick = async function () {
      var apps = Array.from(new Set((d.flows || []).map(function (f) { return f.app === "@host" ? HOST : f.app; })));
      var ok = await binaAsk({ title: L("לחסום יציאה ל־" + addr + "?", "Block calls to " + addr + "?"), body: L("אף יישום של הלשכה, וגם לא המכונה עצמה, לא יגיע ליעד הזה. מה שעובד מולו יפסיק לעבוד.", "No app of the DGO, nor the machine itself, will reach this destination. Whatever works with it stops working."),
        ok: BLOCK, danger: true, facts: [[C.dest, ((d.names || [])[0] || {}).name || addr], [C.addr, addr], [L("מי פונה אליו", "Who calls it"), apps.join(", ") || "—"]] });
      if (!ok) return;
      try { await send("POST", "api/rules", { kind: "block", value: addr, note: ((d.names || [])[0] || {}).name || "" }); binaTell(L("היציאה ליעד נחסמה", "Calls to the destination are blocked"), "ok"); dOutbound(addr); }
      catch (e) { binaTell(e.message, "bad"); }
    };
    if (ub) ub.onclick = async function () {
      try { await send("DELETE", "api/rules/block/" + encodeURIComponent(addr)); binaTell(L("החסימה הוסרה", "The block was removed"), "ok"); dOutbound(addr); }
      catch (e) { binaTell(e.message, "bad"); }
    };
  }

  // ── wiring ─────────────────────────────────────────────────────────────────────────────────────
  document.addEventListener("keydown", function (e) {
    var tr = e.target.closest && e.target.closest("[data-tried]");
    if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openTried(tr.getAttribute("data-tried")); }
  });
  document.addEventListener("click", async function (e) {
    var tr = e.target.closest("[data-tried]");
    if (tr) { openTried(tr.getAttribute("data-tried")); return; }
    var mm = e.target.closest("[data-mm]");
    if (mm) { S.mapMode = mm.getAttribute("data-mm"); var w = await world(); $("map").innerHTML = mapSvg(w, S.data.map || {}); var bs = $("mapMode").querySelectorAll("button"); for (var i = 0; i < bs.length; i++) bs[i].setAttribute("aria-pressed", bs[i] === mm ? "true" : "false"); return; }
    var kb = e.target.closest("[data-kind]");
    if (kb && kb.closest("#kinds")) { S.kind = kb.getAttribute("data-kind"); route(true); return; }
    var unb = e.target.closest("[data-unban]");
    if (unb) {
      var who = unb.getAttribute("data-unban");
      unb.disabled = true;
      try { await send("DELETE", "api/bans/" + encodeURIComponent(who)); binaTell(L("החסימה של " + who + " שוחררה", "The ban on " + who + " was lifted"), "ok"); route(true); }
      catch (er) { binaTell(er.message, "bad"); unb.disabled = false; }
      return;
    }
    var unr = e.target.closest("[data-unrule]");
    if (unr) {
      try { await send("DELETE", "api/rules/" + unr.getAttribute("data-unrule") + "/" + encodeURIComponent(unr.getAttribute("data-value"))); binaTell(L("הכלל הוסר", "The rule was removed"), "ok"); route(true); }
      catch (er) { binaTell(er.message, "bad"); }
      return;
    }
    if (e.target.id === "toEnforce") {
      var d = S.data.bans || {}, would = (d.active || []).filter(function (b) { return b.mode !== "enforce"; });
      var ok = await binaAsk({ title: L("לעבור לאכיפה?", "Start enforcing?"), body: L("מכאן והלאה כל כתובת שעוברת סף נעצרת בליבת המחשב, לפני כל יישום. הכתובות שהיו נחסמות נחסמות עכשיו.", "From here on, every address that passes a threshold is stopped in the computer's kernel, before any app. The addresses that would be banned are banned now."),
        ok: START, danger: true, facts: [[L("ייחסמו מיד", "Banned at once"), addrs(would.length)], [NEVER, L("הלשכה, העדר, מי שנכנס בהצלחה, רשימת המותרים", "The DGO, the herd, whoever signed in, the allowed list")], ANY_TIME] });
      if (!ok) return;
      try { await send("PUT", "api/settings", { mode: "enforce" }); binaTell(L("האכיפה פעילה", "Enforcing"), "ok"); route(true); } catch (er) { binaTell(er.message, "bad"); }
      return;
    }
    if (e.target.id === "toObserve") {
      try { await send("PUT", "api/settings", { mode: "observe" }); binaTell(L("חזרה למצב צפייה", "Back in watch mode"), "ok"); route(true); } catch (er) { binaTell(er.message, "bad"); }
      return;
    }
    var am = e.target.closest("[data-access-mode]");
    if (am) {
      var to = am.getAttribute("data-access-mode");
      if (to === "enforce") {
        var rd = (S.data.access || {}).readiness || {};
        var go = await binaAsk({ title: L("שער הכתובות יאכוף?", "Let the address gate enforce?"), body: L("מכאן והלאה רק כתובת מאושרת, מכשיר מאושר או קוד חי רואים את דף הכניסה. כל השאר מקבלים כרטיס «הכתובת הזו אינה מאושרת» ויכולים לבקש אישור.", "From here on, only an approved address, an approved device or a live code sees the sign-in page. Everyone else gets a card that says the address is not approved, and can ask for approval."),
          ok: START, danger: true, facts: [[L("צפייה", "Watching"), cnt(rd.hours || 0, "שעות", "hour", "hours")], [L("אנשים שהיו נדחים ב־48 השעות האחרונות", "People who would be refused, last 48 hours"), n(rd.people_would_be_refused || 0)], ANY_TIME] });
        if (!go) return;
      }
      try { await send("PUT", "api/access", { mode: to }); binaTell(to === "enforce" ? L("השער אוכף", "The gate enforces") : L("השער בצפייה", "The gate is watching"), "ok"); route(true); }
      catch (er) { binaTell(er.message, "bad"); }
      return;
    }
    if (e.target.closest("[data-pair]")) {
      try {
        var pc = await send("POST", "api/telegram/pair", {});
        $("pairCode").innerHTML = '<div class="callout ok"><div class="txt">' + L("כתבו בקבוצה: ", "Write in the group: ") + '<b class="addr" dir="ltr">/pair ' + esc(pc.code) + "</b> · " + L(n(pc.minutes) + " דקות, פעם אחת", n(pc.minutes) + " minutes, once") + "</div></div>";
      } catch (er) { binaTell(er.message, "bad"); }
      return;
    }
    var rday = e.target.closest("[data-report-day]");
    if (rday) { openReportDay(rday.getAttribute("data-report-day")); return; }
    var rs = e.target.closest("[data-report-resend]");
    if (rs && !rs.disabled) {
      var rsd = rs.getAttribute("data-report-resend");
      var again = await binaAsk({ title: L("לשלוח שוב את הדוח של " + rsd + "?", "Send the report of " + rsd + " again?"), body: L("הדוח יישלח שוב לקבוצת השליטה ולמרכז ההתראות, כמו שנשמר.", "The report goes to the control group and the notification center again, as it was kept."),
        ok: L("שליחה חוזרת", "Send again"), facts: [[C.day, rsd]] });
      if (!again) return;
      rs.disabled = true;                      // one press, one sending (reader 8: a double press sent it twice)
      try { await send("POST", "api/report/resend", { day: rsd }); binaTell(L("הדוח נשלח שוב", "The report was sent again"), "ok"); }
      catch (er) { binaTell(er.message, "bad"); }
      finally { rs.disabled = false; }
    }
  });
  // a kept day opened: the LAST one asked for is the one drawn — a slower answer for an earlier press is dropped (reader 8)
  async function openReportDay(dy) {
    var my = S.repSeq = (S.repSeq || 0) + 1;
    document.querySelectorAll("[data-report-day]").forEach(function (c) { c.setAttribute("aria-pressed", c.getAttribute("data-report-day") === dy ? "true" : "false"); });
    var rep = await api("api/report?day=" + encodeURIComponent(dy));
    if (my !== S.repSeq || !$("reportDay")) return;
    $("reportDay").innerHTML = rep.ok ? '<pre class="report">' + esc(rep.d.title + "\n" + rep.d.body) + "</pre>" + (rep.d.note ? '<div class="hint">' + esc(rep.d.note) + "</div>" : "") +
      '<div class="pg-actions"><button class="btn ghost" type="button" data-report-resend="' + esc(dy) + '">' + L("שליחה חוזרת", "Send again") + "</button></div>"
      : '<div class="callout bad"><div class="txt">' + esc((rep.d && rep.d.message) || L("הדוח לא נקרא", "The report was not read")) + "</div></div>";
  }
  document.addEventListener("submit", async function (e) {
    var rp = e.target.closest("form[data-report-pick]");
    if (rp) { e.preventDefault(); if (rp.day.value) openReportDay(rp.day.value); return; }
    var fa = e.target.closest("form[data-access-add]");
    if (fa) {
      e.preventDefault();
      try {
        await send("POST", "api/access", { value: fa.value.value.trim(), note: fa.note.value.trim(), hours: Number(fa.hours.value) });
        fa.reset();                               // done: the redraw keeps a form's values, so empty it first
        binaTell(L("הכתובת אושרה", "The address was approved"), "ok"); route(true);
      } catch (er) { binaTell(er.message, "bad"); }
      return;
    }
    var f = e.target.closest("form[data-rule]");
    if (!f) return;
    e.preventDefault();
    var kind = f.getAttribute("data-rule"), value = f.value.value.trim(), note = f.note.value.trim();
    if (kind === "block") {
      var ok = await binaAsk({ title: L("לחסום יציאה ל־" + value + "?", "Block calls to " + value + "?"), body: L("אף יישום של הלשכה לא יגיע ליעד הזה.", "No app of the DGO will reach this destination."), ok: L("חסימה", "Block"), danger: true, facts: [[C.dest, value], [C.note, note || "—"]] });
      if (!ok) return;
    }
    try { await send("POST", "api/rules", { kind: kind, value: value, note: note }); f.reset(); binaTell(kind === "allow" ? L("נוסף לרשימת המותרים", "Added to the allowed list") : L("היציאה נחסמה", "Outbound calls are blocked"), "ok"); route(true); }
    catch (er) { binaTell(er.message, "bad"); }
  });
  document.addEventListener("input", function (e) {
    if (e.target.id !== "q") return;
    S.q = e.target.value;
    clearTimeout(S._qt);
    S._qt = setTimeout(paint, 120);
  });

  function paint() {
    if (S.view === "in") paintInbound();
    else if (S.view === "out") paintOutbound();
    else route(true);   // a sort or «more» on any other view draws it again (route(false) drew nothing: reader 8)
  }

  // A view drawn again in place (a sort, «עוד», an action's result) keeps what the person was in the middle of: a
  // half-typed address, a pairing code shown once, the kept day open (reader 9: a sort wiped them).
  function keepWork() {
    var k = { fields: {}, pair: $("pairCode") ? $("pairCode").innerHTML : "", day: $("reportDay") ? $("reportDay").innerHTML : "" };
    var pressed = document.querySelector('[data-report-day][aria-pressed="true"]');
    k.pressed = pressed ? pressed.getAttribute("data-report-day") : "";
    document.querySelectorAll("#view form input, #view form select").forEach(function (el) {
      var f = el.closest("form"), key = (f && (f.getAttribute("data-rule") || (f.hasAttribute("data-access-add") ? "add" : ""))) + ":" + el.name;
      if (el.name && el.type !== "date") k.fields[key] = el.value;
    });
    return k;
  }
  function restoreWork(k) {
    if (k.pair && $("pairCode")) $("pairCode").innerHTML = k.pair;
    if (k.day && $("reportDay")) {
      $("reportDay").innerHTML = k.day;
      document.querySelectorAll("[data-report-day]").forEach(function (c) { c.setAttribute("aria-pressed", c.getAttribute("data-report-day") === k.pressed ? "true" : "false"); });
    }
    document.querySelectorAll("#view form input, #view form select").forEach(function (el) {
      var f = el.closest("form"), key = (f && (f.getAttribute("data-rule") || (f.hasAttribute("data-access-add") ? "add" : ""))) + ":" + el.name;
      if (el.name && Object.prototype.hasOwnProperty.call(k.fields, key)) el.value = k.fields[key];
    });
  }

  var routing = 0;
  async function route(refresh) {
    var parts = (location.hash || "#/").replace(/^#\/?/, "").split("/");
    var view = parts[0] || "", arg = decodeURIComponent(parts.slice(1).join("/") || "");
    if (["", "in", "out", "signins", "links", "bans", "access", "report", "net", "herd"].indexOf(view) < 0) view = "";
    var v = VIEWS.filter(function (x) { return x.id === view; })[0] || VIEWS[0];
    var changed = view !== S.view || refresh;
    var prevView = S.view;
    S.view = view;
    $("viewTitle").textContent = v.title;
    $("viewSub").textContent = v.sub;
    // the window chips (שעה…חודש) say how far back a view looks; «גישה» and «דוח יומי» have their own days (reader 8)
    $("win").style.display = STILL && STILL[view] ? "none" : "";
    if (NAV && NAV.setActive) NAV.setActive(view || "home");
    if (changed) {
      var my = ++routing;
      if (!S.data.summary) $("view").innerHTML = '<div class="skel">' + LOADING + "</div>";
      var html;
      try {
        html = await ({ "": vOverview, "in": vInbound, out: vOutbound, signins: vSignins, links: vLinks, bans: vBans,
          access: vAccess, report: vReport, net: vNet, herd: vHerd }[view])();
      } catch (er) { html = '<div class="callout bad"><div class="txt"><b>' + L("המסך לא נטען", "The screen did not load") + '</b> — ' + esc(er.message || er) + "</div></div>"; }
      if (my !== routing) return;
      var kept = view === prevView ? keepWork() : null;
      $("view").innerHTML = html;
      if (kept) restoreWork(kept);
      if (view === "in") paintInbound();
      if (view === "out") paintOutbound();
      markLive();
    }
    if (arg && view === "in") dInbound(arg);
    else if (arg && view === "out") dOutbound(arg);
    else if (!arg) { $("drawer").classList.add("hidden"); $("scrim").classList.add("hidden"); }
  }
  window.addEventListener("hashchange", function () { route(false); });
  // A view a person ACTS in is not drawn again under them: «גישה» holds a half-typed address and a pairing code shown
  // once, «דוח יומי» an open day (reader 8) — each is fetched on arrival and after each action instead.
  var STILL = { access: 1, report: 1 };
  setInterval(function () {
    if (!document.hidden && $("drawer").classList.contains("hidden") && !STILL[S.view]) route(true);
  }, 60000);

  // The console opens an app at a PATH (`#/m/security/out/93.184.216.4` is `/a/security/out/93.184.216.4`,
  // G83), and this screen keeps its views in the hash. So a path that arrives under the app's mount
  // is the view, moved into the hash before the first paint.
  (function () {
    var mount = new URL(document.baseURI).pathname.replace(/\/+$/, "");
    var p = location.pathname;
    var tail = p.indexOf(mount + "/") === 0 ? p.slice(mount.length + 1) : "";
    if (tail) history.replaceState(null, "", mount + "/#/" + tail);
  })();

  paintWin();
  renderNav();
  api("api/summary?hours=" + S.hours).then(function (r) { if (r.ok) { S.data.summary = r.d; renderNav(); } });
  route(true);
})();
