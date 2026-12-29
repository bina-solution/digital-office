/* «מוצרים» (DGO-4345) — every product of the organization, and in each its sections and their items. The address is
   the state (G83): <product>/<section>, <product>/+ (a new section), + (a new product) — under the app's root (/a/<alias>/
   in the console, / alone), so a section can be linked and sent. */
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
  var ROOT = window.PRODUCT_ROOT || "/";
  var Lx = function (he, en) { return typeof window.L === "function" ? window.L(he, en) : he; };
  var $ = function (id) { return document.getElementById(id); };
  var STATES = ["live", "draft", "plan", "missing"];
  var STATE = { live: ["חי", "Live"], draft: ["טיוטה", "Draft"], plan: ["מתוכנן", "Planned"], missing: ["חסר", "Missing"] };
  var KIND = { file: ["קובץ", "File"], link: ["קישור", "Link"], item: ["פריט", "Work item"], text: ["", ""] };
  var REF_HINT = {
    file: ["נתיב בריפו או בכונן, לדוגמה /מיתוג/סמל.png", "A path in the repo or the drive, e.g. /brand/mark.png"],
    link: ["https://…", "https://…"],
    item: ["מזהה פריט, לדוגמה DGO-4345", "A work item, e.g. DGO-4345"]
  };
  var st = { list: null, product: null, viewer: null, open: "", casts: [], busy: false };

  function lang() { return (document.documentElement.lang || "he").slice(0, 2); }
  function named(n) { return n ? (lang() === "en" ? n.en || n.he : n.he || n.en) || "" : ""; }
  function said(pair) { return Lx(pair[0], pair[1]); }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }
  function button(cls, text, onclick) {
    var b = el("button", cls, text);
    b.type = "button";
    if (onclick) b.addEventListener("click", onclick);
    return b;
  }

  // ── the address ──────────────────────────────────────────────────────────────────────────────────────────────
  function route() {
    var tail = location.pathname.indexOf(ROOT) === 0 ? location.pathname.slice(ROOT.length) : "";
    var parts = tail.split("/").filter(Boolean).map(function (p) {
      try { return decodeURIComponent(p); } catch (e) { return p; }
    });
    if (parts[0] === "+") return { view: "new" };
    return { p: parts[0] || "", s: parts[1] || "" };
  }
  function address(r) {
    if (r.view === "new") return ROOT + "+";
    if (!r.p) return ROOT;
    return ROOT + encodeURIComponent(r.p) + (r.s ? "/" + (r.s === "+" ? "+" : encodeURIComponent(r.s)) : "");
  }
  function go(r, push) {
    var url = address(r);
    if (url !== location.pathname) history[push ? "pushState" : "replaceState"](null, "", url);
    st.open = "";
    show();
  }

  // ── the service ──────────────────────────────────────────────────────────────────────────────────────────────
  async function api(path, opt) {
    opt = Object.assign({ credentials: "same-origin" }, opt || {});
    if (opt.body !== undefined) {
      opt.body = JSON.stringify(opt.body);
      // a header no form can send: the service takes a browser's change only with it (server.py)
      opt.headers = { "Content-Type": "application/json", "X-Requested-With": "product" };
    }
    var r = await fetch(ROOT + path, opt).catch(binaNoAnswer);
    var body = await r.json().catch(function () { return {}; });
    if (!r.ok || body.ok === false) {
      var e = new Error(body.detail || binaSaid(r.status));
      e.status = r.status;
      throw e;
    }
    return body.data;
  }

  // ── a work item opens where it lives: the console's own address of it ──────────────────────────────────────
  // Not framed (opened on its own host), or framed by a page that is not this screen's console: no console to open it
  // in, so no link — the ref is shown as it is («חיפוש»'s rule, apps/search/static/app.js consoleHref).
  function consoleHref(link) {
    if (window.top === window) return "";
    try {
      if (window.top.location.origin === location.origin) return window.top.location.pathname + link;
    } catch (e) { /* another origin frames us: the link's door, on another DGO's console */ }
    var anc = location.ancestorOrigins, top = anc && anc.length ? anc[anc.length - 1] : "", host = "";
    try { top = top || new URL(document.referrer).origin; host = new URL(top).hostname; } catch (e) { return ""; }
    // that console frames this screen on a host of its own UNDER its own: `product.<DGO>.<console host>`
    return host && location.hostname.slice(-(host.length + 1)) === "." + host ? top + "/" + link : "";
  }

  // ── what is shown ────────────────────────────────────────────────────────────────────────────────────────────
  function say(text) {
    var p = $("said");
    p.textContent = text || "";
    p.hidden = !text;
  }

  async function show() {
    var r = route();
    try {
      if (!st.list) {
        st.list = await api("api/products");
        st.viewer = st.list.viewer;
      }
      var pid = r.p || (st.list.products[0] || {}).id || "";
      if (r.view !== "new" && pid && (!st.product || st.product.id !== pid)) st.product = await api("api/products/" + encodeURIComponent(pid));
      say("");
    } catch (e) {
      say(e.status === 401 ? Lx("צריך להיכנס ללשכה כדי לראות את המוצרים", "Sign in to the DGO to see the products")
        : e.message);
      // a product that is not there (a link to one renamed or removed) opens the first — once: never when the first
      // itself is what answered 404, or the screen would ask forever
      var first = st.list && st.list.products.length ? st.list.products[0].id : "";
      if (e.status === 404 && r.p && first && r.p !== first) { st.product = null; go({ p: first }, false); return; }
      st.list = null;
      ["head", "tabs", "sect", "add", "new"].forEach(function (id) { $(id).hidden = true; });
      return;
    }
    draw(r);
  }

  async function reload() {
    st.list = null;
    st.product = null;
    await show();
  }

  // a tile's mark: the DGO's own, or the product's first letter (one: two cut a Hebrew word into another — «עזריה»
  // would read «עז»). A figure is never drawn here: Azaria's line man lives in his «דמות» section only (drawSection,
  // s-cast), so a screen never shows him twice (msg 8533)
  function mark(q) {
    var box = el("div", "mk");
    if ((q.mark || {}).kind === "office") box.appendChild(document.importNode($("office-mark").content, true));
    else box.textContent = Array.from(q.short || named(q.name) || "?")[0];
    return box;
  }

  function draw(r) {
    var list = st.list, may = !!(st.viewer && st.viewer.may_change);
    var org = list.organization && list.organization.name;
    $("org").textContent = org ? named(org) : "";
    $("org").hidden = !org;

    // the products
    var p = r.view === "new" ? null : st.product, tiles = $("tiles");
    tiles.textContent = "";
    list.products.forEach(function (q) {
      var b = button("prd-tile", null, function () { go({ p: q.id }, true); });
      if (p && q.id === p.id) b.setAttribute("aria-current", "page");
      b.appendChild(mark(q));
      b.appendChild(el("b", "", named(q.name)));
      tiles.appendChild(b);
    });
    if (may) {
      var nw = button("prd-tile new", null, function () { go({ view: "new" }, true); });
      nw.id = "new-product";
      if (r.view === "new") nw.setAttribute("aria-current", "page");
      nw.appendChild(el("div", "mk", "+"));
      nw.appendChild(el("b", "", Lx("מוצר חדש", "New product")));
      tiles.appendChild(nw);
    }

    st.casts.forEach(function (c) { c.stop(); });
    st.casts = [];
    $("new").hidden = r.view !== "new" || !may;
    ["head", "tabs"].forEach(function (id) { $(id).hidden = !p; });
    if (!p) {
      $("sect").hidden = $("add").hidden = true;
      if (r.view === "new" && !may) say(Lx("מוצר חדש מוסיפים מנהלי הלשכה", "A new product is added by the DGO's admins"));
      if (r.view !== "new" && !list.products.length) say(Lx("אין עדיין מוצרים", "No products yet"));
      return;
    }

    // the product
    $("p-name").textContent = named(p.name) + (p.short && p.short !== named(p.name) ? " · " + p.short : "");
    $("p-line").textContent = p.line;
    $("p-line").hidden = !p.line;
    var meter = $("p-meter"), tot = { live: 0, draft: 0, plan: 0, missing: 0 }, full = 0;
    meter.textContent = "";
    p.sections.forEach(function (s) {
      meter.appendChild(el("i", s.as));
      STATES.forEach(function (k) { tot[k] += s.counts[k]; });
      if (s.as === "live") full++;
    });
    var fullText = full + " " + Lx("מתוך", "of") + " " + p.sections.length;
    meter.setAttribute("aria-label", fullText + " " + Lx("מדורים מלאים", "sections full"));
    var counts = $("p-counts");
    counts.textContent = "";
    // a count says its noun in the number it counts: «1 חסר», never «1 חסרים» (the phone proof, 2026-12-27)
    function many(n, one, more) { return n === 1 ? one : more; }
    [[fullText, Lx("מדורים מלאים", "sections full")],
     [tot.live, Lx(many(tot.live, "חי", "חיים"), "live")],
     [tot.draft, Lx(many(tot.draft, "טיוטה", "טיוטות"), many(tot.draft, "draft", "drafts"))],
     [tot.plan, Lx(many(tot.plan, "מתוכנן", "מתוכננים"), "planned")],
     [tot.missing, Lx(many(tot.missing, "חסר", "חסרים"), "missing")]].forEach(function (c) {
      var s = el("span");
      s.appendChild(el("b", "", String(c[0])));
      s.appendChild(document.createTextNode(" " + c[1]));
      counts.appendChild(s);
    });

    // the sections
    var adding = r.s === "+" && may;
    var sec = adding ? null : p.sections.filter(function (s) { return s.kind === r.s; })[0] || p.sections[0];
    var tabs = $("tabs");
    tabs.textContent = "";
    p.sections.forEach(function (s) {
      var t = button("prd-tab", null, function () { go({ p: p.id, s: s.kind }, true); });
      t.setAttribute("role", "tab");
      t.setAttribute("aria-selected", s === sec ? "true" : "false");
      t.appendChild(el("span", "prd-dot " + s.as));
      t.appendChild(document.createTextNode(named(s.name)));
      tabs.appendChild(t);
    });
    if (may) {
      var plus = button("prd-tab add", Lx("+ מדור", "+ Section"), function () { go({ p: p.id, s: "+" }, true); });
      plus.id = "tab-add";
      plus.setAttribute("role", "tab");
      plus.setAttribute("aria-selected", adding ? "true" : "false");
      tabs.appendChild(plus);
    }
    var on = tabs.querySelector('[aria-selected="true"]');
    if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest", inline: "nearest" });

    $("add").hidden = !adding;
    $("sect").hidden = adding || !sec;
    if (adding) return drawAdd(p);
    if (sec) drawSection(p, sec, may);
  }

  function drawSection(p, sec, may) {
    $("s-name").textContent = named(sec.name);
    $("s-what").textContent = sec.what || "";
    $("s-what").hidden = !sec.what;
    var cast = $("s-cast");
    cast.textContent = "";
    var loops = (sec.cast || []).filter(function (id) { return window.Lineman && window.Lineman.loop(id); });
    cast.hidden = !loops.length;
    loops.forEach(function (id) {
      var d = el("div");
      cast.appendChild(d);
      st.casts.push(window.Lineman.mount(d, { only: id }));
    });
    var ul = $("s-items");
    ul.textContent = "";
    sec.items.forEach(function (i) {
      var li = el("li"), t = el("div", "prd-it-t");
      var href = i.u || (i.link ? consoleHref(i.link) : "");
      if (href) {
        var a = el("a", "", i.t);
        a.href = href;
        a.target = i.u ? "_blank" : "_top";
        a.rel = "noopener";
        t.appendChild(a);
      } else {
        t.textContent = i.t;
      }
      li.appendChild(t);
      var label = said(STATE[i.s]);
      if (may) {
        var chip = button("prd-chip " + i.s, label, function () { st.open = st.open === i.id ? "" : i.id; drawSection(p, sec, may); });
        chip.setAttribute("aria-expanded", st.open === i.id ? "true" : "false");
        chip.setAttribute("aria-label", Lx("מצב הפריט: ", "The item's state: ") + label);
        li.appendChild(chip);
      } else {
        li.appendChild(el("span", "prd-chip " + i.s, label));
      }
      if (i.ref) {
        var k = KIND[i.k] ? said(KIND[i.k]) : "";
        li.appendChild(el("div", "prd-it-r", (k ? k + " · " : "") + i.ref));
      }
      if (may && st.open === i.id) li.appendChild(states(p, sec, i));
      ul.appendChild(li);
    });
    $("s-empty").hidden = sec.items.length > 0;
    var form = $("item-form");
    form.hidden = !may;
    form.dataset.product = p.id;
    form.dataset.section = sec.kind;
  }

  function states(p, sec, i) {
    var row = el("div", "prd-states");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", Lx("מצב הפריט", "The item's state"));
    STATES.forEach(function (s) {
      var b = button("", null, async function () {
        if (s === i.s || st.busy) { st.open = ""; drawSection(p, sec, true); return; }
        st.busy = true;
        try {
          await api("api/products/" + encodeURIComponent(p.id) + "/sections/" + encodeURIComponent(sec.kind) + "/items/"
            + encodeURIComponent(i.id), { method: "PATCH", body: { s: s } });
          binaTell("«" + i.t + "» — " + said(STATE[s]), "ok");
          st.open = "";
          await reload();
        } catch (e) {
          binaTell(e.message, "bad");
        } finally {
          st.busy = false;
        }
      });
      b.setAttribute("aria-pressed", s === i.s ? "true" : "false");
      b.appendChild(el("span", "prd-dot " + s));
      b.appendChild(document.createTextNode(said(STATE[s])));
      row.appendChild(b);
    });
    return row;
  }

  function drawAdd(p) {
    var have = {};
    p.sections.forEach(function (s) { have[s.kind] = true; });
    var box = $("add-kinds");
    box.textContent = "";
    (st.list.kinds || []).filter(function (k) { return !have[k.id]; }).forEach(function (k) {
      var b = button("", "+ " + (lang() === "en" ? k.en || k.he : k.he), function () { addSection(p, { kind: k.id }); });
      b.title = k.what || "";
      box.appendChild(b);
    });
    box.hidden = !box.children.length;
  }

  async function addSection(p, body) {
    if (st.busy) return;
    st.busy = true;
    var before = {};
    p.sections.forEach(function (s) { before[s.kind] = true; });
    try {
      var got = await api("api/products/" + encodeURIComponent(p.id) + "/sections", { method: "POST", body: body });
      var made = got.sections.filter(function (s) { return !before[s.kind]; })[0];
      binaTell(Lx("נוסף המדור ", "Section added: ") + "«" + (made ? named(made.name) : "") + "»", "ok");
      $("add-name").value = "";
      st.list = null;
      st.product = got;
      go({ p: p.id, s: made ? made.kind : "" }, true);
    } catch (e) {
      binaTell(e.message, "bad");
    } finally {
      st.busy = false;
    }
  }

  $("add-form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    var name = $("add-name").value.trim();
    if (!name) { $("add-name").focus(); return; }
    if (st.product) addSection(st.product, { name: name });
  });

  function refHint() {
    var k = $("i-k").value, ref = $("i-ref");
    ref.hidden = k === "text";
    ref.required = k !== "text";
    if (REF_HINT[k]) {
      ref.placeholder = said(REF_HINT[k]);
      ref.setAttribute("aria-label", said(REF_HINT[k]));
    }
  }
  $("i-k").addEventListener("change", refHint);
  refHint();

  $("item-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    if (st.busy) return;
    var f = ev.target, k = $("i-k").value, ref = $("i-ref").value.trim();
    var body = { t: $("i-t").value.trim(), k: k, s: $("i-s").value };
    if (k === "link") body.u = ref; else if (k !== "text") body.ref = ref;
    var btn = f.querySelector("button[type=submit]");
    st.busy = true;
    btn.disabled = true;
    try {
      var got = await api("api/products/" + encodeURIComponent(f.dataset.product) + "/sections/"
        + encodeURIComponent(f.dataset.section) + "/items", { method: "POST", body: body });
      binaTell(Lx("נוסף הפריט ", "Item added: ") + "«" + got.item.t + "»", "ok");
      $("i-t").value = "";
      $("i-ref").value = "";
      await reload();
    } catch (e) {
      binaTell(e.message, "bad");
    } finally {
      st.busy = false;
      btn.disabled = false;
    }
  });

  $("new-form").addEventListener("submit", async function (ev) {
    ev.preventDefault();
    if (st.busy) return;
    var name = $("new-name").value.trim(), id = $("new-id").value.trim().toLowerCase();
    var btn = ev.target.querySelector("button[type=submit]");
    st.busy = true;
    btn.disabled = true;
    try {
      var got = await api("api/products", { method: "POST",
        body: { id: id, name: { he: name, en: name }, line: $("new-line").value.trim() } });
      binaTell(Lx("נוסף המוצר ", "Product added: ") + "«" + named(got.name) + "»", "ok");
      ev.target.reset();
      st.list = null;
      st.product = got;
      go({ p: got.id, s: "base" }, true);
    } catch (e) {
      binaTell(e.message, "bad");
    } finally {
      st.busy = false;
      btn.disabled = false;
    }
  });

  window.addEventListener("popstate", function () { st.open = ""; show(); });
  show();
})();
