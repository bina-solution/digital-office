/* «יומן» — the screen (DGO-3104): the month, the days beside it, and one entry's sheet. Everything comes from the
 * app's own API; this file draws it. Routes, kept in the app's own address (G83): ROOT (today) · ROOT day/<date> ·
 * ROOT event/<id>[?occ=<which>] (one entry, open over its day). */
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
(function () {
  'use strict';
  const ROOT = window.CAL_ROOT || '/';
  const $ = (id) => document.getElementById(id);
  const L = (he, en) => (window.BinaLang ? window.BinaLang.pick(he, en) : he);
  const lang = () => (window.BinaLang ? window.BinaLang.lang : 'he');
  /* a page of the office is an address of the console this screen stands in */
  const away = (l) => l.startsWith('#/') ? '/' + l : l;
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const svg = (d) => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
  const IC = {
    x: svg('<path d="M18 6 6 18"/><path d="m6 6 12 12"/>'),
    cal: svg('<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4"/><path d="M8 2v4"/><path d="M3 10h18"/>'),
    again: svg('<path d="m17 2 4 4-4 4"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><path d="m7 22-4-4 4-4"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>'),
    bell: svg('<path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/>'),
    // the day's mark in the list: two candles where Shabbat comes in, the star where it goes out (DGO-4041)
    candles: svg('<path d="M4 21h16"/><rect x="6" y="11" width="4" height="10" rx="1"/><rect x="14" y="11" width="4" height="10" rx="1"/><path d="M8 4c1.2 1.4 1.2 2.8 0 4-1.2-1.2-1.2-2.6 0-4z"/><path d="M16 4c1.2 1.4 1.2 2.8 0 4-1.2-1.2-1.2-2.6 0-4z"/>'),
    star: svg('<path d="M12 2.5 20.5 17h-17z"/><path d="M12 21.5 3.5 7h17z"/>'),
  };

  // ── days: every date here is `YYYY-MM-DD` on the office's clock, counted in UTC so no clock change moves it
  const D = (iso) => new Date(iso + 'T12:00:00Z');
  const iso = (d) => d.toISOString().slice(0, 10);
  const plus = (day, n) => iso(new Date(+D(day) + n * 864e5));
  const fmt = (o) => new Intl.DateTimeFormat(lang() === 'en' ? 'en-GB' : 'he-IL', { timeZone: 'UTC', ...o });
  const TZ = { name: 'Asia/Jerusalem' };
  const nowAt = () => {
    const p = {};
    new Intl.DateTimeFormat('en-GB', { timeZone: TZ.name, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })
      .formatToParts(new Date()).forEach((x) => { p[x.type] = x.value; });
    return `${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}`;
  };
  const today = () => nowAt().slice(0, 10);
  const wall = (s) => s.slice(0, 16);

  // ── the Hebrew day and the holidays of Israel, off the browser's own Hebrew calendar
  const HEB = new Intl.DateTimeFormat('en-u-ca-hebrew-nu-latn', { timeZone: 'UTC', day: 'numeric', month: 'long', year: 'numeric' });
  const HEB_HE = new Intl.DateTimeFormat('he-u-ca-hebrew-nu-latn', { timeZone: 'UTC', day: 'numeric', month: 'long', year: 'numeric' });
  const letters = (n) => {
    const one = ['', 'א', 'ב', 'ג', 'ד', 'ה', 'ו', 'ז', 'ח', 'ט'], ten = ['', 'י', 'כ', 'ל', 'מ', 'נ', 'ס', 'ע', 'פ', 'צ'];
    let s = '';
    for (n %= 1000; n >= 400; n -= 400) s += 'ת';
    s += ['', 'ק', 'ר', 'ש'][Math.floor(n / 100)]; n %= 100;
    s += n === 15 ? 'טו' : n === 16 ? 'טז' : ten[Math.floor(n / 10)] + one[n % 10];
    return s.length > 1 ? s.slice(0, -1) + '״' + s.slice(-1) : s + '׳';
  };
  const parts = (f, day) => { const p = {}; f.formatToParts(D(day)).forEach((x) => { p[x.type] = x.value; }); return p; };
  const heb = (day) => {
    const e = parts(HEB, day), h = parts(HEB_HE, day);
    const num = (v) => parseInt(String(v).replace(/\D/g, ''), 10);
    return { d: num(e.day), m: e.month, he: h.month.replace(/^ב/, ''), en: e.month, y: num(e.relatedYear || e.year) };
  };
  const hebDay = (day) => { const h = heb(day); return lang() === 'en' ? String(h.d) : letters(h.d); };
  const hebLong = (day) => { const h = heb(day); return lang() === 'en' ? `${h.d} ${h.en}` : `${letters(h.d)} ב${h.he}`; };
  const FIXED = {
    'Tishri 1': ['ראש השנה', 'Rosh Hashanah'], 'Tishri 2': ['ראש השנה', 'Rosh Hashanah'], 'Tishri 10': ['יום כיפור', 'Yom Kippur'],
    'Tishri 15': ['סוכות', 'Sukkot'], 'Tishri 22': ['שמחת תורה', 'Simchat Torah'], 'Shevat 15': ['ט״ו בשבט', 'Tu BiShvat'],
    'Adar 14': ['פורים', 'Purim'], 'Adar II 14': ['פורים', 'Purim'], 'Nisan 15': ['פסח', 'Passover'], 'Nisan 21': ['שביעי של פסח', 'Seventh of Passover'],
    'Iyar 18': ['ל״ג בעומר', 'Lag BaOmer'], 'Iyar 28': ['יום ירושלים', 'Jerusalem Day'], 'Sivan 6': ['שבועות', 'Shavuot'],
  };
  function holiday(day) {
    const h = heb(day), w = D(day).getUTCDay(), at = FIXED[`${h.m} ${h.d}`];
    if (at) return L(at[0], at[1]);
    if (h.m === 'Tishri' && h.d > 15 && h.d < 22) return L('חול המועד סוכות', 'Sukkot, intermediate day');
    if (h.m === 'Nisan' && h.d > 15 && h.d < 21) return L('חול המועד פסח', 'Passover, intermediate day');
    // eight days from the 25th of Kislev, whether that month has 29 days or 30
    if ((h.m === 'Kislev' && h.d >= 25) || (h.m === 'Tevet' && h.d <= 3)) {
      let n = 0;
      while (n < 8 && !(heb(plus(day, -n)).m === 'Kislev' && heb(plus(day, -n)).d === 25)) n += 1;
      return n < 8 ? L(`חנוכה, נר ${letters(n + 1)}`, `Hanukkah, day ${n + 1}`) : '';
    }
    // Independence Day keeps away from Friday, Shabbat and Sunday; the Memorial Day is the day before it
    const free = (d, wd) => (d === 5 && wd === 3) || (d === 4 && wd === 4) || (d === 3 && wd === 4) || (d === 6 && wd === 2);
    if (h.m === 'Iyar' && free(h.d, w)) return L('יום העצמאות', 'Independence Day');
    if (h.m === 'Iyar' && free(h.d + 1, (w + 1) % 7)) return L('יום הזיכרון', 'Memorial Day');
    if (h.m === 'Av' && ((h.d === 9 && w !== 6) || (h.d === 10 && w === 0))) return L('תשעה באב', 'Tisha B’Av');
    return '';
  }

  // ── the API
  async function api(method, path, body) {
    const r = await fetch(ROOT + 'api/' + path, {
      method, credentials: 'same-origin', headers: body === undefined ? {} : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    }).catch(binaNoAnswer);
    const got = await r.json().catch(() => ({}));
    if (!r.ok || got.ok !== true) {
      const said = HE[got.detail], e = new Error(said || binaSaid(r.status));
      e.more = said ? '' : got.detail || '';
      throw e;
    }
    return got.data;
  }
  // what the app refuses, in the reader's words; anything else keeps its own words under the notice
  const HE = new Proxy({}, { get: (_t, k) => ({
    'title is missing': L('חסר שם לאירוע', 'The entry has no name'), 'it ends before it starts': L('הסוף לפני ההתחלה', 'It ends before it starts'),
    'the repeat ends before the first one': L('החזרה נגמרת לפני הפעם הראשונה', 'The repeat ends before the first time'),
    'it is at work already': L('זה כבר עובד עכשיו', 'It is at work already'),
    'the address starts with https:// (or webcal://)': L('הכתובת צריכה להתחיל ב־https://', 'The address starts with https://'),
    'this address gives no calendar': L('הכתובת הזאת לא מחזירה יומן. צריך את הכתובת הסודית בפורמט iCal, לא את הקישור לשיתוף', 'This address gives no calendar. It takes the secret address in iCal format, not the sharing link'),
    'this calendar came cut short': L('היומן הגיע חתוך באמצע. אפשר לנסות שוב בעוד רגע', 'The calendar came cut short. Try again in a moment'),
    'the other side does not know this address': L('הצד השני לא מכיר את הכתובת הזאת. אולי היא הוחלפה', 'The other side does not know this address. It may have been replaced'),
    'nothing answers at this address': L('אין תשובה מהכתובת הזאת. אפשר לנסות שוב בעוד רגע', 'Nothing answers at this address. Try again in a moment'),
    'this calendar is too big': L('היומן הזה גדול מדי', 'This calendar is too big'),
    'this calendar is here already': L('היומן הזה כבר מחובר', 'This calendar is here already'),
    'link is an address: https://… or a page of the DGO (#/…)': L('הקישור צריך להתחיל ב־https://', 'The link starts with https://'),
  }[String(k)]) });
  const bad = (e) => binaTell(e.message, 'bad', e.more ? { more: e.more } : undefined);

  // ── what is shown
  const S = { day: today(), month: '', items: [], cals: [], open: null, seq: 0 };
  const first = (month) => { const d = `${month}-01`; return plus(d, -D(d).getUTCDay()); };
  const calOf = (id) => S.cals.find((c) => c.id === id) || { id, he: id, en: id, colour: 'accent', source: 'office' };
  const nameOf = (c) => L(c.he, c.en);
  const titleOf = (e) => e.title || (e.calendar === 'shabbat' ? L('שבת', 'Shabbat') : '');
  // the days an occurrence touches; one that ends at midnight does not touch the next day
  const touches = (e, day) => wall(e.start) < plus(day, 1) + 'T00:00' && (wall(e.end) > day + 'T00:00' || e.start.slice(0, 10) === day);
  const onDay = (day) => S.items.filter((e) => touches(e, day));

  async function load(quiet) {
    const seq = ++S.seq, from = first(S.month), last = [plus(from, 42), plus(S.day, 21)].sort()[1];
    try {
      const [items, cals, st] = await Promise.all([api('GET', `events?from=${from}&to=${last}`), api('GET', 'calendars'), api('GET', 'state')]);
      if (seq !== S.seq) return;
      S.items = items; S.cals = cals; TZ.name = st.tz; S.meet = st.meet || '';
      $('trouble').hidden = !st.trouble;
      if (st.trouble) $('trouble').textContent = L('השעון של היומן נתקל בתקלה, ואירועים לא יעירו אף אחד עד שתיפתר.', 'The calendar’s clock ran into a fault: until it is solved, entries wake nobody.');
      draw();
    } catch (e) {
      if (seq !== S.seq) return;
      if (!quiet) { $('trouble').hidden = false; $('trouble').textContent = L('היומן לא נטען: ', 'The calendar did not load: ') + e.message; }
      draw();
    }
  }

  function draw() {
    const mid = `${S.month}-15`, a = heb(`${S.month}-01`), b = heb(plus(`${S.month}-28`, 0));
    $('month').textContent = fmt({ month: 'long', year: 'numeric' }).format(D(mid));
    const year = lang() === 'en' ? b.y : letters(b.y), one = lang() === 'en' ? a.en : a.he, two = lang() === 'en' ? b.en : b.he;
    $('heb').textContent = `${one === two ? one : `${one}–${two}`} ${year}`;
    document.title = L('יומן', 'Calendar');
    $('week').innerHTML = [0, 1, 2, 3, 4, 5, 6].map((i) => `<span>${esc(lang() === 'en'
      ? fmt({ weekday: 'short' }).format(D(plus('2026-12-20', i))) : 'אבגדהוש'[i] + '׳')}</span>`).join('');
    const from = first(S.month), now = today();
    const rows = D(plus(from, 35)).getUTCMonth() === D(mid).getUTCMonth() ? 6 : 5;      // no week that is all another month's
    $('grid').innerHTML = Array.from({ length: rows * 7 }, (_, i) => {
      const day = plus(from, i), hol = holiday(day), all = onDay(day), shown = all.filter((e) => e.calendar !== 'shabbat');
      const chips = shown.slice(0, 3).map((e) => `<span class="chip" data-c="${esc(calOf(e.calendar).colour)}">${e.all_day || e.start.slice(0, 10) !== day ? ''
        : `<span class="num">${e.start.slice(11, 16)}</span>`}<b>${esc(titleOf(e))}</b></span>`).join('');
      const dots = [...new Set(all.map((e) => calOf(e.calendar).colour))].slice(0, 4).map((c) => `<i data-c="${esc(c)}"></i>`).join('');
      const say = [fmt({ weekday: 'long', day: 'numeric', month: 'long' }).format(D(day)), hol,
        all.length === 1 ? L('אירוע אחד', 'One entry') : all.length ? L(`${all.length} אירועים`, `${all.length} entries`) : ''].filter(Boolean).join(', ');
      return `<button type="button" class="d${day.slice(0, 7) !== S.month ? ' out' : ''}${day === now ? ' now' : ''}${day === S.day ? ' on' : ''}${hol ? ' hol' : ''}"
        data-day="${day}" aria-label="${esc(say)}"${day === S.day ? ' aria-current="date"' : ''} title="${esc(hol)}">
        <span class="d-top"><span class="d-n">${+day.slice(8)}</span><span class="d-h">${esc(hebDay(day))}</span></span>
        ${hol ? `<span class="d-hol">${esc(hol)}</span>` : ''}${chips}${shown.length > 3 ? `<span class="more">${L('ועוד', 'and')} ${shown.length - 3}${L('', ' more')}</span>` : ''}
        <span class="dots">${dots}</span></button>`;
    }).join('');
    $('legend').innerHTML = S.cals.map((c) => `<span data-c="${esc(c.colour)}"><i></i>${esc(nameOf(c))}</span>`).join('');
    if (S.open && S.open.cals && $('c-list')) $('c-list').innerHTML = calRows();
    agenda();
  }

  function dayName(day) {
    const now = today(), long = fmt({ weekday: 'long', day: 'numeric', month: 'long' }).format(D(day));
    return day === now ? L('היום, ', 'Today, ') + long : day === plus(now, 1) ? L('מחר, ', 'Tomorrow, ') + long : long;
  }
  // whichever model it opens on, it is Azaria (the owner, msg 7980): a model's provider is named only where a model is chosen
  const WHO = () => ({ azaria: L('עזריה מתעורר', 'Wakes Azaria'), claude: L('עזריה מתעורר', 'Wakes Azaria'), run: L('פרוטוקול השבת', 'The Shabbat protocol'), remind: L('תזכורת', 'Reminder') });
  const STATE = () => ({ starting: L('מתחיל', 'Starting'), running: L('עובד', 'Working'), again: L('ינסה שוב', 'Will retry'), done: L('הסתיים', 'Done'),
    failed: L('נכשל', 'Failed'), missed: L('פוספס', 'Missed'), unknown: L('לבדוק', 'To check') });

  function agenda() {
    const last = plus(S.day, 21), out = [];
    for (let day = S.day; day < last && out.length < 12; day = plus(day, 1)) {
      const all = onDay(day), hol = holiday(day);
      if (!all.length && !hol && day !== S.day) continue;
      // a day is a card of its own: its mark, its name, its Hebrew date, then its rows (the owner's mock-up, DGO-4041)
      const shab = all.filter((e) => e.calendar === 'shabbat');
      const mark = shab.some((e) => e.start.slice(0, 10) === day) ? IC.candles : shab.some((e) => e.end.slice(0, 10) === day) ? IC.star : IC.cal;
      out.push(`<section class="a-card"><div class="a-day"><span class="a-ic">${mark}</span><h2>${esc(dayName(day))}</h2><span class="a-heb">${esc(hebLong(day))}</span>${hol ? `<span class="a-hol">${esc(hol)}</span>` : ''}</div>`
        + (all.length ? all.map((e) => row(e, day)).join('') : hol ? '' : `<div class="a-none">${L('אין אירועים ביום הזה.', 'Nothing on this day.')}</div>`) + '</section>');
    }
    $('agenda').innerHTML = out.join('');
  }
  function row(e, day) {
    const s = e.start.slice(0, 10) === day, f = e.end.slice(0, 10) === day, w = e.wake;
    const when = e.all_day ? `<b>${L('כל היום', 'All day')}</b>` : s ? `<b class="num">${e.start.slice(11, 16)}</b>${f && e.end !== e.start ? `<span class="num">${e.end.slice(11, 16)}</span>` : ''}`
      : f ? `${L('עד', 'until')}<b class="num">${e.end.slice(11, 16)}</b>` : `<b>${L('נמשך', 'On')}</b>`;
    const still = e.calendar === 'shabbat';
    const title = still ? (s ? L('כניסת שבת', 'Shabbat begins') : f ? L('צאת שבת', 'Shabbat ends') : titleOf(e)) : titleOf(e);
    const meta = [e.place && esc(e.place), e.repeat && !still ? `<span class="again" title="${esc(L('חוזר', 'Repeats'))}">${IC.again}</span>` : '',
      w ? `<span class="pill" data-s="${esc(w.state || '')}">${esc(WHO()[w.who] || '')}${w.state ? ' · ' + esc(STATE()[w.state] || w.state) : ''}</span>` : ''].filter(Boolean).join('');
    return `<button type="button" class="ev${wall(e.end) < nowAt() ? ' past' : ''}" data-c="${esc(calOf(e.calendar).colour)}" ${still ? 'data-still tabindex="-1"' : `data-ev="${esc(e.id)}" data-occ="${esc(e.occ)}"`}>
      <span class="ev-w">${still && f ? `<b class="num">${e.end.slice(11, 16)}</b>` : when}</span><span class="ev-b"></span>
      <span><span class="ev-t">${esc(title)}</span>${meta ? `<span class="ev-m">${meta}</span>` : ''}</span></button>`;
  }

  // ── one entry: its form, what it wakes, and what each wake came to
  const RULES = () => [['', L('פעם אחת', 'Once')], ['FREQ=DAILY', L('כל יום', 'Every day')], ['FREQ=WEEKLY;BYDAY=SU,MO,TU,WE,TH', L('ימי חול, א׳ עד ה׳', 'Sunday to Thursday')],
    ['FREQ=WEEKLY', L('כל שבוע', 'Every week')], ['FREQ=WEEKLY;INTERVAL=2', L('כל שבועיים', 'Every two weeks')], ['FREQ=MONTHLY', L('כל חודש', 'Every month')],
    ['FREQ=YEARLY', L('כל שנה', 'Every year')], ['FREQ=SHABBAT', L('כל שבת, מהדלקת הנרות', 'Every Shabbat, from candle lighting')]];
  // the models a woken session can open on, by provider, the Claude app's among them; the DGO's own is first and stands
  // for «whatever it is then», and so does the app's own (APP alone) in its place
  const APP = 'claude/', APPS_OWN = { id: APP, name: 'Its own model', he: 'המודל הקבוע שלו' };
  async function models(sel, was) {
    if (sel.dataset.on) return;
    sel.dataset.on = '1';
    const name = (m) => (lang() === 'en' ? m.name : m.he) + (m.score ? ` · ${L('ציון', 'score')} ${m.score}` : '');
    const fill = (groups) => {
      const keep = sel.value || was, there = groups.some((g) => g.models.some((m) => m.id === keep.split('@')[0]));
      sel.innerHTML = `<option value="">${L('המודל הקבוע של הלשכה', 'The DGO’s own model')}</option>${keep && (there || !groups.length) ? `<option value="${esc(keep)}" selected>${esc(
        [APPS_OWN, ...groups.flatMap((g) => g.models)].filter((m) => m.id === keep.split('@')[0]).map(name)[0] || keep)}</option>` : ''}${groups.map((g) => `<optgroup label="${esc(lang() === 'en' ? g.name : g.he)}">${
        g.models.filter((m) => m.id !== keep.split('@')[0]).map((m) => `<option value="${esc(m.id)}">${esc(name(m))}</option>`).join('')}</optgroup>`).join('')}`;
    };
    fill([]);
    const [own, app] = await Promise.all(['azaria', 'claude'].map((who) => api('GET', `models?who=${who}`).catch(() => null)));
    if (!own || !app) sel.dataset.on = '';                         // a list that did not come is asked for again; what was chosen stays
    if (sel.isConnected && (own || app)) fill([...(own || []), ...(app || []).map((g) => ({ ...g, models: [APPS_OWN, ...g.models] }))]);
  }
  const BEFORE = () => [[0, L('בזמן עצמו', 'At its time')], [5, L('5 דקות לפני', '5 minutes before')], [15, L('רבע שעה לפני', '15 minutes before')], [30, L('חצי שעה לפני', '30 minutes before')],
    [60, L('שעה לפני', 'An hour before')], [120, L('שעתיים לפני', 'Two hours before')], [480, L('8 שעות לפני', '8 hours before')], [1440, L('יום לפני', 'A day before')]];
  const options = (list, now, extra) => (list.some(([v]) => String(v) === String(now)) ? list : [...list, [now, extra || now]])
    .map(([v, t]) => `<option value="${esc(v)}"${String(v) === String(now) ? ' selected' : ''}>${esc(t)}</option>`).join('');

  function blank(day) {
    const now = nowAt(), h = day === now.slice(0, 10) ? Math.min(23, +now.slice(11, 13) + 1) : 9, at = `${day}T${String(h).padStart(2, '0')}:00`;
    return { id: '', title: '', calendar: 'office', start: at, end: at.slice(0, 11) + (h === 23 ? '23:59' : String(h + 1).padStart(2, '0') + ':00'), all_day: false, repeat: '', place: '', link: '', notes: '', wake: null, wakes: [], next: [] };
  }

  // what each wake came to; drawn alone, so a form somebody is writing in is never drawn again under their hand
  const story = (e) => (e.wakes && e.wakes.length ? `<h3>${L('מה קרה עד עכשיו', 'What came of it so far')}</h3>${e.wakes.map((x) => `<div class="h-row"><div class="h-top">
    <span class="pill" data-s="${esc(x.state)}">${esc(STATE()[x.state] || x.state)}</span><span class="num">${esc(local(x.due))}</span></div>${x.said ? `<div class="h-said" dir="auto">${esc(x.said)}</div>` : ''}</div>`).join('')}` : '');

  // words an app wrote: its lines are lines, and an address opens, said by its site's name
  const said = (s) => esc(s).replace(/https?:\/\/(?:www\.)?([^\s/<]+)[^\s<]*/g, (u, site) => `<a href="${u}" target="_blank" rel="noopener" dir="ltr">${site}</a>`).replace(/\n/g, '<br>');

  // a meeting of the DGO's own, before it is held: its page in «פגישות», in a room whose name nobody guesses
  const isRoom = (l) => !!S.meet && l.startsWith(`/go/${S.meet}/flow/`);
  const room = (day) => `/go/${S.meet}/flow/bina-${day.slice(2).replace(/-/g, '')}-${Array.from(crypto.getRandomValues(new Uint32Array(6)), (n) => 'abcdefghijklmnopqrstuvwxyz'[n % 26]).join('')}/`;

  // ── «יומנים»: which there are, and one of an account elsewhere, added or taken away
  const HOSTS = [[/(^|\.)google\.com$/, 'Google'], [/(^|\.)(outlook|office365|office|live)\.com$/, 'Outlook'], [/(^|\.)icloud\.com$/, 'iCloud']];
  const hostOf = (h) => (HOSTS.find(([re]) => re.test(h)) || [0, h])[1];
  function calSay(c) {
    if (c.source !== 'account') return '';
    const a = c.account, n = Object.values(a.left || {}).reduce((x, y) => x + y, 0);
    return `<span>${[hostOf(a.host), a.read ? L('נקרא ב־', 'read at ') + local(a.read) : L('ייקרא בדקה הקרובה', 'read within a minute')].filter(Boolean).map(esc).join(' · ')}</span>`
      + (a.trouble ? `<span class="bad">${esc(HE[a.trouble] || L('הקריאה האחרונה לא הצליחה', 'The last reading failed'))}</span>` : '')
      + (n ? `<span>${n === 1 ? L('אירוע אחד לא הובא', 'One entry was left out') : L(`${n} אירועים לא הובאו`, `${n} entries were left out`)}</span>` : '');
  }
  const calRows = () => [...S.cals].sort((a, b) => (b.source === 'account') - (a.source === 'account')).map((c) => `<div class="c-row" data-c="${esc(c.colour)}"><i></i><div><b>${esc(nameOf(c))}</b>${calSay(c)}</div>${c.source === 'account'
    ? `<button type="button" class="btn" data-off="${esc(c.id)}" aria-label="${esc(`${L('ניתוק', 'Disconnect')}: ${nameOf(c)}`)}">${L('ניתוק', 'Disconnect')}</button>` : ''}</div>`).join('');
  function calendars() {
    S.open = { cals: true }; S.dirty = false;
    const how = (name, steps, open) => `<details${open ? ' open' : ''}><summary>${name}</summary><ol>${steps.map((s) => `<li>${s}</li>`).join('')}</ol></details>`;
    $('sheet').innerHTML = `<div class="bs-scrim" data-bs-key="calendars"><section class="bs" role="dialog" aria-modal="true" aria-labelledby="sheet-t" data-bs-open="full">
      <header class="bs-head"><span class="bs-ic">${IC.cal}</span><h2 class="bs-title" id="sheet-t">${L('יומנים', 'Calendars')}</h2>
        <button type="button" class="bs-x" data-bs-close aria-label="${esc(L('סגירה', 'Close'))}">${IC.x}</button></header>
      <div class="bs-body"><div class="c-list" id="c-list">${calRows()}</div>
        <form class="f c-add" id="c-f" autocomplete="off"><h3>${L('הוספת יומן מחשבון אחר', 'Add a calendar from another account')}</h3>
          <label class="fl w"><span>${L('כתובת היומן בפורמט iCal', 'The calendar’s address in iCal format')}</span><input name="url" type="url" dir="ltr" inputmode="url" required maxlength="2000" autocapitalize="off" spellcheck="false" placeholder="https://…/basic.ics"></label>
          <label class="fl w"><span>${L('שם ביומן (לא חובה)', 'Its name here (optional)')}</span><input name="name" maxlength="60"></label>
          <div class="c-how">
            ${how('Google', [`<a class="lnk" href="https://calendar.google.com/calendar/u/0/r/settings" target="_blank" rel="noopener">${L('הגדרות יומן Google', 'Google Calendar’s settings')}</a>${L(', בדפדפן של מחשב', ', in a computer’s browser')}`,
      L('בצד, תחת «הגדרות היומנים שלי», בוחרים את היומן', 'At the side, under “Settings for my calendars”, pick the calendar'), L('בחלק «שילוב היומן» מעתיקים את «כתובת סודית בפורמט iCal»', 'Under “Integrate calendar”, copy “Secret address in iCal format”')], true)}
            ${how('Outlook', [`<a class="lnk" href="https://outlook.live.com/calendar/0/options/calendar/SharedCalendars" target="_blank" rel="noopener">${L('הגדרות היומן ב־Outlook', 'Outlook’s calendar settings')}</a>${L(', «יומנים משותפים»', ', “Shared calendars”')}`,
      L('ב«פרסום יומן» בוחרים יומן ו«כל הפרטים», ומפרסמים', 'Under “Publish a calendar” pick it and “all details”, and publish'), L('מעתיקים את הקישור שמסתיים ב־ics', 'Copy the link that ends in ics')])}
            ${how('iPhone', [L('ביישום «לוח שנה» נכנסים ל«לוחות שנה»', 'In the Calendar app open “Calendars”'), L('לוחצים על סימן המידע ליד היומן, ומפעילים «לוח שנה ציבורי»', 'Tap the info mark beside the calendar and turn on “Public Calendar”'), L('«שתף קישור», ומעתיקים', '“Share Link”, and copy')])}
          </div>
          <div class="pg-note w">${L('לקריאה בלבד: היומן שם לא משתנה מכאן. הכתובת פותחת את היומן למי שמחזיק בה, ולכן היא נשמרת בכספת של הלשכה ולא מוצגת שוב.', 'To read only: nothing there is changed from here. Whoever has the address reads the calendar, so it is kept in the DGO’s vault and not shown again.')}</div>
        </form></div>
      <footer class="bs-foot"><button class="btn primary" type="submit" form="c-f" id="c-go">${L('חיבור', 'Connect')}</button></footer></section></div>`;
    binaSheet.mount($('sheet').firstElementChild, { onClose: shut });
    const f = $('c-f');
    f.addEventListener('input', () => { S.dirty = true; });
    f.addEventListener('submit', (ev) => {
      ev.preventDefault();
      busy($('c-go'), async () => {
        try {
          const c = await api('POST', 'accounts', { url: f.url.value.trim(), name: f.elements.name.value.trim() });
          f.reset(); S.dirty = false;
          binaTell(`${L('היומן מחובר', 'The calendar is connected')}: ${nameOf(c)} · ${c.events === 1 ? L('אירוע אחד', 'one entry') : L(`${c.events} אירועים`, `${c.events} entries`)}`, 'ok');
          await load(true);
        } catch (x) { bad(x); }
      });
    });
    $('c-list').addEventListener('click', async (ev) => {
      const b = ev.target.closest('[data-off]'), c = b && calOf(b.dataset.off);
      if (!b || !await binaAsk({ title: L('לנתק את היומן?', 'Disconnect the calendar?'), body: L('האירועים שלו יירדו מכאן, והכתובת תימחק מהכספת. בחשבון עצמו לא משתנה דבר.', 'Its entries go from here, and its address from the vault. Nothing changes in the account.'),
        ok: L('ניתוק', 'Disconnect'), danger: true, facts: [[L('יומן', 'Calendar'), nameOf(c)]] })) return;
      try { await api('DELETE', `calendars/${encodeURIComponent(c.id)}`); binaTell(L('היומן נותק', 'The calendar was disconnected'), 'ok'); await load(true); } catch (x) { bad(x); }
    });
  }

  function sheet(e, occ) {
    S.open = { e, occ }; S.dirty = false;
    const cal = calOf(e.calendar), mine = cal.source === 'office', rule = String(e.repeat || ''), until = (/;UNTIL=([\d-]+)/.exec(rule) || [])[1] || '';
    const bare = rule.replace(/;UNTIL=[\d-]+/, ''), w = e.wake;
    const day = (s) => s.slice(0, 10), hour = (s) => (s.length > 10 ? s.slice(11, 16) : '09:00');
    const facts = `<div class="facts"><div class="fact w"><span>${L('מתי', 'When')}</span><b>${esc(dayName(day(e.start)))}${e.all_day ? '' : ` · <span class="num">${hour(e.start)}–${hour(e.end)}</span>`}</b></div>
      ${e.place ? `<div class="fact w"><span>${L('איפה', 'Where')}</span><b>${esc(e.place)}</b></div>` : ''}<div class="fact w"><span>${L('יומן', 'Calendar')}</span><b>${esc(nameOf(cal))}</b></div>
      ${e.notes ? `<div class="fact w"><span>${L('הערות', 'Notes')}</span><b>${said(e.notes)}</b></div>` : ''}</div>
      <div class="pg-note">${cal.source === 'account' ? L('האירוע מגיע מחשבון מחובר, ומשתנה שם.', 'The entry comes from a connected account, and changes there.')
        : L('היישום שממלא את היומן הזה מעדכן את האירוע.', 'The app that feeds this calendar keeps this entry.')}</div>`;
    const form = `<form class="f" id="f" autocomplete="off">
      <label class="fl w"><span>${L('שם', 'Name')}</span><input class="big" name="title" maxlength="200" required value="${esc(e.title)}" placeholder="${esc(L('מה קורה?', 'What happens?'))}"></label>
      <label class="sw w"><span>${L('כל היום', 'All day')}</span><input type="checkbox" name="all_day" role="switch"${e.all_day ? ' checked' : ''}></label>
      <div class="fl when"><span>${L('מתחיל', 'Starts')}</span><div class="pair${e.all_day ? ' day' : ''}"><input type="date" name="d1" required value="${day(e.start)}" aria-label="${esc(L('יום ההתחלה', 'Start day'))}"><input type="time" name="t1" value="${hour(e.start)}" aria-label="${esc(L('שעת ההתחלה', 'Start time'))}"${e.all_day ? ' hidden' : ''}></div></div>
      <div class="fl when"><span>${L('נגמר', 'Ends')}</span><div class="pair${e.all_day ? ' day' : ''}"><input type="date" name="d2" required value="${day(e.end)}" aria-label="${esc(L('יום הסיום', 'End day'))}"><input type="time" name="t2" value="${hour(e.end)}" aria-label="${esc(L('שעת הסיום', 'End time'))}"${e.all_day ? ' hidden' : ''}></div></div>
      ${S.meet ? `<label class="sw w"><span>${L('פגישת וידאו', 'Video meeting')}</span><input type="checkbox" name="room" role="switch"${isRoom(e.link) ? ' checked' : ''}></label>` : ''}
      <label class="fl"><span>${L('חוזר', 'Repeats')}</span><select name="repeat">${options(RULES(), bare, L('כלל מיוחד', 'A rule of its own'))}</select></label>
      <label class="fl" id="until"${bare && bare !== 'FREQ=SHABBAT' && !/COUNT/.test(bare) ? '' : ' hidden'}><span>${L('עד תאריך (לא חובה)', 'Until (optional)')}</span><input type="date" name="until" value="${until}"></label>
      <div class="wakebox w">
        <label class="fl"><span>${L('מה הלשכה עושה בזמן הזה', 'What the DGO does at that time')}</span><select name="who">${options([['', L('כלום, רק רישום', 'Nothing, just the entry')], ['remind', L('שולחת תזכורת', 'Sends a reminder')],
      ['azaria', L('מעירה את עזריה', 'Wakes Azaria')], ['run', L('מתחילה את פרוטוקול השבת', 'Starts the Shabbat protocol')]], w ? (w.who === 'claude' ? 'azaria' : w.who) : '')}</select></label>
        <label class="fl" id="brief"${w && w.who !== 'run' ? '' : ' hidden'}><span id="brief-t"></span><textarea name="brief" maxlength="8000">${esc(w ? w.brief : '')}</textarea></label>
        <label class="fl" id="model" hidden><span>${L('מודל', 'Model')}</span><select name="model"></select></label>
        <label class="fl" id="before"${w ? '' : ' hidden'}><span>${L('כמה זמן לפני', 'How long before')}</span><select name="before">${options(BEFORE(), w ? w.before : 0, w ? `${w.before} ${L('דקות לפני', 'minutes before')}` : '')}</select></label>
      </div>
      <details class="rest w"${e.place || e.link || e.notes || e.calendar !== 'office' ? ' open' : ''}><summary>${L('עוד פרטים', 'More')}</summary><div class="f">
        <label class="fl"><span>${L('איפה', 'Where')}</span><input name="place" maxlength="300" value="${esc(e.place)}"></label>
        <label class="fl"><span>${L('יומן', 'Calendar')}</span><select name="calendar">${S.cals.filter((c) => c.source === 'office').map((c) => `<option value="${esc(c.id)}"${c.id === e.calendar ? ' selected' : ''}>${esc(nameOf(c))}</option>`).join('')}</select></label>
        <label class="fl w"><span>${L('קישור', 'Link')}</span><input name="link" dir="ltr" inputmode="url" maxlength="1000" value="${esc(e.link)}"></label>
        <label class="fl w"><span>${L('הערות', 'Notes')}</span><textarea name="notes" maxlength="8000">${esc(e.notes)}</textarea></label>
      </div></details>
      ${rule && e.id ? `<div class="pg-note w">${L('שינוי ומחיקה חלים על כל הפעמים.', 'A change or a deletion applies to every time.')}${occ
        ? ` <button type="button" class="lnk" id="one">${L('להוריד רק את', 'Take out only')} ${esc(dayName(occ.slice(0, 10)))}</button>` : ''}</div>` : ''}
    </form>`;
    const was = story(e), hist = `<section class="hist" id="hist"${was ? '' : ' hidden'}>${was}</section>`;
    const foot = mine ? `<footer class="bs-foot"><button class="btn primary" type="submit" form="f" id="save">${e.id ? L('שמירה', 'Save') : L('הוספה', 'Add')}</button>
      ${e.id && w ? `<button class="btn" type="button" id="wake" title="${esc(L('מפעיל עכשיו, בלי לשנות את הזמן שנקבע', 'Runs it now; its own time stays'))}">${L('להפעיל עכשיו', 'Run now')}</button>` : ''}
      ${e.id && e.link ? `<a class="btn" href="${esc(away(e.link))}" target="_blank" rel="noopener">${isRoom(e.link) ? L('כניסה לפגישה', 'Join') : L('פתיחה', 'Open')}</a>` : ''}
      ${e.id ? `<button class="btn danger end" type="button" id="drop">${L('מחיקה', 'Delete')}</button>` : ''}</footer>`
      : e.link ? `<footer class="bs-foot"><a class="btn" href="${esc(away(e.link))}" target="_blank" rel="noopener">${L('פתיחה', 'Open')}</a></footer>` : '';
    $('sheet').innerHTML = `<div class="bs-scrim" data-bs-key="event-${esc(e.id || 'new')}"><section class="bs" role="dialog" aria-modal="true" aria-labelledby="sheet-t" data-bs-open="full">
      <header class="bs-head"><span class="bs-ic">${IC.cal}</span><h2 class="bs-title" id="sheet-t">${esc(e.id ? titleOf(e) : L('אירוע חדש', 'New entry'))}</h2>
        <button type="button" class="bs-x" data-bs-close aria-label="${esc(L('סגירה', 'Close'))}">${IC.x}</button></header>
      <div class="bs-body">${mine ? form : facts}${hist}</div>${foot}</section></div>`;
    binaSheet.mount($('sheet').firstElementChild, { onClose: shut });
    if (!mine) return;
    const f = $('f');
    const shape = () => {
      const all = f.all_day.checked, who = f.who.value, rep = f.repeat.value;
      f.querySelectorAll('.pair').forEach((p) => p.classList.toggle('day', all));
      f.t1.hidden = f.t2.hidden = all;
      $('until').hidden = !rep || rep === 'FREQ=SHABBAT' || /COUNT/.test(rep);
      $('brief').hidden = !who || who === 'run'; $('before').hidden = !who;
      const agent = who === 'azaria';
      $('model').hidden = !agent;
      if (agent) models(f.model, w && w.who === 'claude' ? w.model || APP : (w && w.who === 'azaria' && w.model) || '');
      $('brief-t').textContent = who === 'remind' ? L('מה כתוב בתזכורת', 'What the reminder says') : L('מה לעשות', 'What to do');
      f.brief.placeholder = who === 'remind' ? '' : L('למשל: לסכם את המיילים של היום ולכתוב מה דחוף', 'For example: sum up today’s mail and say what is urgent');
    };
    shape();
    f.addEventListener('input', () => { S.dirty = true; });
    f.addEventListener('change', (ev) => {
      S.dirty = true;
      if (f.room && ev.target === f.room) f.link.value = f.room.checked ? room(f.d1.value) : '';
      if (f.room && ev.target === f.link) f.room.checked = isRoom(f.link.value);
      if (ev.target === f.d1 && f.d2.value < f.d1.value) f.d2.value = f.d1.value;
      if ((ev.target === f.t1 || ev.target === f.d1) && f.d1.value === f.d2.value && f.t2.value <= f.t1.value) {      // it keeps an hour's length
        const [h, m] = f.t1.value.split(':').map(Number);
        f.t2.value = h >= 23 ? '23:59' : `${String(h + 1).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
      }
      shape();
    });
    f.addEventListener('submit', (ev) => { ev.preventDefault(); save(f, e); });
    if ($('wake')) $('wake').onclick = () => wakeNow(e);
    if ($('drop')) $('drop').onclick = () => drop(e);
    if ($('one')) $('one').onclick = () => dropOne(e, occ);
    if (!e.id) f.title.focus({ preventScroll: true });
  }
  const local = (z) => new Intl.DateTimeFormat(lang() === 'en' ? 'en-GB' : 'he-IL', { timeZone: TZ.name, day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(z));

  async function busy(btn, run) {
    const was = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = '<span class="spin" aria-hidden="true"></span>' + was;
    try { return await run(); } finally { btn.disabled = false; btn.innerHTML = was; }
  }
  async function save(f, e, stay) {
    const all = f.all_day.checked, who = f.who.value, rep = f.repeat.value, model = f.model.value;
    const b = { title: f.title.value.trim(), all_day: all, start: all ? f.d1.value : `${f.d1.value}T${f.t1.value || '09:00'}`, end: all ? f.d2.value : `${f.d2.value}T${f.t2.value || f.t1.value || '10:00'}`,
      repeat: rep + (rep && !$('until').hidden && f.until.value ? `;UNTIL=${f.until.value}` : ''), place: f.place.value.trim(), link: f.link.value.trim(), notes: f.notes.value.trim(),
      wake: who ? { who: who === 'azaria' && model.startsWith(APP) ? 'claude' : who, brief: who === 'run' ? '' : f.brief.value.trim(), before: +f.before.value,
        ...(who === 'azaria' ? { model: model === APP ? '' : model } : {}) } : null };
    if (f.calendar.value) b.calendar = f.calendar.value;
    return busy($(stay ? 'wake' : 'save'), async () => {
      try {
        const got = await api(e.id ? 'PATCH' : 'POST', e.id ? `event/${encodeURIComponent(e.id)}` : 'event', b);
        S.dirty = false;
        if (stay) return true;
        const at = got.wakes_at && local(got.wakes_at);
        if (got.wake && !at) binaTell(L('נשמר, אבל הזמן להפעלה כבר עבר: לא יופעל דבר', 'Saved, but that moment has passed: nothing will run'), 'warn');
        else binaTell((e.id ? L('האירוע נשמר', 'The entry was saved') : L('האירוע נוסף', 'The entry was added')) + (at ? L('. יופעל ב־', '. It runs on ') + at : ''), 'ok');
        const next = got.next[0] ? got.next[0].start.slice(0, 10) : got.start.slice(0, 10);
        go(next, true); shut();
        return true;
      } catch (x) { bad(x); return false; }
    });
  }
  async function wakeNow(e) {
    if (S.dirty && !(await save($('f'), e, true))) return;        // it runs what is written in the form, not what was
    await busy($('wake'), async () => {
      try {
        const w = await api('POST', `event/${encodeURIComponent(e.id)}/wake`, {});
        const good = ['again', 'starting', 'running', 'done'].includes(w.state);
        binaTell(good ? L('הופעל עכשיו', 'It runs now') : (STATE()[w.state] || w.state), good ? 'ok' : 'warn');
        await reread(e.id);
      } catch (x) { bad(x); }
    });
  }
  async function dropOne(e, occ) {
    const yes = await binaAsk({ title: L('להוריד רק את הפעם הזאת?', 'Take out only this time?'), body: L('שאר הפעמים יישארו.', 'The other times stay.'), ok: L('להוריד', 'Take out'), danger: true,
      facts: [[L('אירוע', 'Entry'), titleOf(e)], [L('מתי', 'When'), dayName(occ.slice(0, 10))]] });
    if (yes) await gone(`event/${encodeURIComponent(e.id)}?occ=${encodeURIComponent(occ)}`, L('הפעם הזאת ירדה', 'This time was taken out'));
  }
  async function drop(e) {
    const yes = await binaAsk({ title: e.repeat ? L('למחוק את האירוע ואת כל הפעמים שלו?', 'Delete the entry and every time of it?') : L('למחוק את האירוע?', 'Delete the entry?'), danger: true, ok: L('מחיקה', 'Delete'),
      facts: [[L('אירוע', 'Entry'), titleOf(e)]] });
    if (yes) await gone(`event/${encodeURIComponent(e.id)}`, L('האירוע נמחק', 'The entry was deleted'));
  }
  async function gone(path, said) {
    try { await api('DELETE', path); binaTell(said, 'ok'); shut(); load(); } catch (x) { bad(x); }
  }

  // ── the address: a day, or an entry over its day
  const here = () => ({ day: (/\/day\/(\d{4}-\d\d-\d\d)\/?$/.exec(location.pathname) || [])[1], ev: decodeURIComponent((/\/event\/([^/]+)\/?$/.exec(location.pathname) || [])[1] || ''),
    occ: new URLSearchParams(location.search).get('occ') || '' });
  const push = (path, swap) => { if (location.pathname + location.search !== ROOT + path) history[swap ? 'replaceState' : 'pushState'](null, '', ROOT + path); };
  function go(day, swap) {
    S.day = day; S.month = day.slice(0, 7);
    push(day === today() ? '' : `day/${day}`, swap);
    draw(); load(true);
  }
  function shut() {
    if (!S.open) return;
    S.open = null; binaSheet.close($('sheet'));
    push(S.day === today() ? '' : `day/${S.day}`);
  }
  async function openEv(id, occ, swap) {
    try {
      const e = await api('GET', `event/${encodeURIComponent(id)}`);
      push(`event/${encodeURIComponent(id)}${occ ? `?occ=${encodeURIComponent(occ)}` : ''}`, swap);
      sheet(e, occ);
    } catch (x) { bad(x); push(S.day === today() ? '' : `day/${S.day}`, true); }
  }
  async function reread(id) {                       // the open entry's story moved: that part alone is drawn again
    const e = await api('GET', `event/${encodeURIComponent(id)}`), box = $('hist');
    if (!S.open || !S.open.e || S.open.e.id !== id || !box) return;
    S.open.e.wakes = e.wakes;
    const now = story(e);
    if (box.innerHTML !== now) { box.innerHTML = now; box.hidden = !now; }
  }
  async function route() {
    const at = here();
    if (at.ev) {
      const day = at.occ.slice(0, 10) || S.day;
      S.day = /^\d{4}-\d\d-\d\d$/.test(day) ? day : S.day; S.month = S.day.slice(0, 7);
      await load(); return openEv(at.ev, at.occ, true);
    }
    if (S.open) { S.open = null; binaSheet.close($('sheet')); }
    S.day = at.day || today(); S.month = S.day.slice(0, 7);
    return load();
  }

  const move = (n) => {
    const [y, m] = S.month.split('-').map(Number), d = new Date(Date.UTC(y, m - 1 + n, 1, 12)), month = iso(d).slice(0, 7);
    go(month === today().slice(0, 7) ? today() : `${month}-01`);
  };
  $('prev').onclick = () => move(-1); $('next').onclick = () => move(1);
  $('today').onclick = () => go(today());
  $('cals').onclick = calendars;
  $('new').onclick = () => sheet(blank(S.day < today() ? today() : S.day), '');
  $('grid').addEventListener('click', (ev) => { const b = ev.target.closest('[data-day]'); if (b) go(b.dataset.day); });
  $('grid').addEventListener('keydown', (ev) => {   // the arrows walk the days, by the side they are on
    const b = ev.target.closest('[data-day]'), rtl = document.documentElement.dir === 'rtl' ? -1 : 1;
    const n = { ArrowRight: rtl, ArrowLeft: -rtl, ArrowUp: -7, ArrowDown: 7 }[ev.key];
    if (!b || !n) return;
    ev.preventDefault();
    const day = plus(b.dataset.day, n);
    go(day);
    const to = document.querySelector(`[data-day="${day}"]`); if (to) to.focus();
  });
  let x0 = null, y0 = 0;                             // a swipe over the month turns it, as a page turns in its direction
  $('grid').addEventListener('touchstart', (ev) => { x0 = ev.touches.length === 1 ? ev.touches[0].clientX : null; y0 = ev.touches[0].clientY; }, { passive: true });
  $('grid').addEventListener('touchend', (ev) => {
    if (x0 == null) return;
    const dx = ev.changedTouches[0].clientX - x0, dy = ev.changedTouches[0].clientY - y0; x0 = null;
    if (Math.abs(dx) > 60 && Math.abs(dx) > 2 * Math.abs(dy)) move((dx > 0 ? 1 : -1) * (document.documentElement.dir === 'rtl' ? 1 : -1));
  });
  $('agenda').addEventListener('click', (ev) => { const b = ev.target.closest('[data-ev]'); if (b) openEv(b.dataset.ev, b.dataset.occ); });
  addEventListener('popstate', route);
  if (window.BinaLang) window.BinaLang.onChange(() => { draw(); if (S.open && !S.dirty) { if (S.open.cals) calendars(); else sheet(S.open.e, S.open.occ); } });

  // what changes by itself — a wake that started, an entry an agent wrote — shows within the minute; the open entry's
  // story sooner, while it works
  setInterval(() => { if (!document.hidden) load(true); }, 60000);
  setInterval(() => {
    const o = S.open;
    if (o && o.e && o.e.id && !document.hidden && (o.e.wakes || []).some((w) => ['starting', 'running', 'again'].includes(w.state))) reread(o.e.id).catch(() => {});
  }, 5000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) load(true); });
  S.month = S.day.slice(0, 7);
  route();
})();
