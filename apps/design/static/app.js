/* «עיצוב» (DGO-4451) — a project for every product and app, its live screens on one canvas, and any part of a screen
   changed by hand or by Azaria. The address is the state (G83): <project>, <project>/<screen>/<profile>.

   Three things on one page: the shelf (#home), the canvas of a project, and one screen of it open for a change; the last
   two are the same stage — it moves under one finger and grows under two — with one screen in it or all of them. */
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
  var ROOT = window.DESIGN_ROOT, FILES = ROOT + "f/";
  var L = function (he, en) { return typeof window.L === "function" ? window.L(he, en) : he; };
  var say = function (n) { return n ? L(n.he || n.en || "", n.en || n.he || "") : ""; };
  var ic = function (n) { return '<svg class="i" aria-hidden="true"><use href="#i-' + n + '"/></svg>'; };
  var esc = function (s) { return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); };
  var wide = function () { return innerWidth >= 900; };
  var clamp = function (v, a, b) { return Math.min(b, Math.max(a, v)); };

  // ── the API ────────────────────────────────────────────────────────────────────────────────────
  function api(path, body) {
    var o = body ? { method: "POST", headers: { "Content-Type": "application/json", "X-Requested-With": "design" }, body: JSON.stringify(body) } : {};
    return fetch(ROOT + "api/" + path, Object.assign({ credentials: "same-origin" }, o)).catch(binaNoAnswer).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (d) {
        if (r.ok && d.ok) return d.data;
        var e = new Error((L(d.detail || "", d.detail_en || d.detail || "")) || binaSaid(r.status));
        e.status = r.status;
        throw e;
      });
    });
  }
  function oops(e) { binaTell(e.message, "bad"); }
  var pages = {};                                  // a screen's page as text, kept while the project is open
  function page(pid, key) {
    var k = pid + "|" + key + "|" + (frame(key) || {}).at;
    if (!pages[k]) pages[k] = fetch(ROOT + "api/projects/" + pid + "/page?key=" + encodeURIComponent(key), { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) { delete pages[k]; throw new Error(binaSaid(r.status)); }
      return r.text();
    });
    return pages[k];
  }

  // ── where we are ───────────────────────────────────────────────────────────────────────────────
  var S = { list: null, p: null, key: "", prof: innerWidth < 900 ? "phone" : "desktop", x: 0, y: 0, k: 1, sel: null, doc: null, mode: "", lost: [], asked: null, group: "", used: false };
  var frame = function (key) { return S.p && S.p.frames.find(function (f) { return f.key === key; }); };
  function route() {
    var parts = decodeURI(location.pathname).slice(ROOT.length).split("/").filter(Boolean);
    return { pid: parts[0] || "", key: parts.length > 2 ? parts[1] + "/" + parts[2] : "" };
  }
  function go(pid, key, instead) {
    history[instead ? "replaceState" : "pushState"]({}, "", ROOT + (pid ? pid + (key ? "/" + key : "") : ""));
    return show();
  }
  function show() {
    var r = route();
    sheet("");
    S.sel = null;
    if (!r.pid) { S.p = null; S.key = ""; $("work").hidden = true; $("home").hidden = false; $("world").innerHTML = ""; return home(); }
    $("home").hidden = true; $("work").hidden = false;
    var ready = S.p && S.p.id === r.pid ? Promise.resolve() : api("projects/" + encodeURIComponent(r.pid)).then(function (p) { S.p = p; pages = {}; S.used = false; });
    return ready.then(function () {
      S.key = r.key && frame(r.key) ? r.key : "";
      if (S.key) S.prof = frame(S.key).profile;
      else if (!S.p.frames.some(function (f) { return f.profile === S.prof; })) S.prof = S.prof === "phone" ? "desktop" : "phone";
      draw();
    }).catch(gate);
  }
  function gate(e) {
    if (e.status === 404) { binaTell(L("אין פרויקט כזה", "There is no such project"), "warn"); return go("", "", true); }
    $("home").hidden = $("work").hidden = true;
    $("gate").hidden = false;
    $("gate").innerHTML = "<p>" + esc(e.message) + '</p><button class="ds-btn" type="button">' + L("לנסות שוב", "Try again") + "</button>";
    $("gate").querySelector("button").onclick = function () { $("gate").hidden = true; show(); };
  }

  // ── the shelf ──────────────────────────────────────────────────────────────────────────────────
  function home() {
    document.title = L("עיצוב", "Design");
    if (!S.list) $("h-list").innerHTML = '<div class="ds-shelf">' + new Array(7).join('<div class="ds-card"><span class="ds-cover"></span><b class="ds-wait"></b></div>') + "</div>";
    return api("projects").then(function (d) { S.list = d.projects; shelf(); }).catch(function (e) { S.list ? oops(e) : gate(e); });
  }
  function shelf() {
    var q = $("h-find").value.trim().toLowerCase(), groups = [], by = {};
    var rows = S.list.filter(function (p) { return !q || (say(p.name) + " " + (p.name.he || "") + " " + p.id).toLowerCase().indexOf(q) >= 0; });
    rows.forEach(function (p) { var g = say(p.group) || L("יישומים", "Apps"); if (!by[g]) { by[g] = []; groups.push(g); } by[g].push(p); });
    var n = S.list.reduce(function (a, p) { return a + p.frames; }, 0), c = S.list.reduce(function (a, p) { return a + p.changes; }, 0);
    $("h-sub").textContent = L((S.list.length === 1 ? "פרויקט אחד, " : S.list.length + " פרויקטים, ") + n + " מסכים" + (c ? (c === 1 ? ", שינוי אחד שעוד לא במוצר" : ", " + c + " שינויים שעוד לא במוצר") : ""), S.list.length + " projects, " + n + " screens" + (c ? ", " + c + " changes not in the product yet" : ""));
    $("h-list").innerHTML = rows.length ? groups.map(function (g) {
      return "<h2>" + esc(g) + '</h2><div class="ds-shelf">' + by[g].map(card).join("") + "</div>";
    }).join("") : '<p class="pg-empty">' + (q ? L("אין פרויקט בשם הזה.", "No project by that name.") : L("עוד אין פרויקטים: המסכים נאספים מהמוצר בפעם הראשונה.", "No projects yet: the screens are being taken from the product for the first time.")) + "</p>";
  }
  function card(p) {
    var pic = function (key, c) { return key ? '<img class="' + c + '" alt="" loading="lazy" decoding="async" src="' + FILES + "thumb/" + p.id + "/" + key + "?" + encodeURIComponent(p.at) + '">' : ""; };
    return '<a class="ds-card" href="' + ROOT + p.id + '" data-p="' + p.id + '"><span class="ds-cover" data-tone="' + tone(p) + '">' + pic(p.cover[1], "d") + pic(p.cover[0], "p") + "</span><b>" + esc(say(p.name)) + "</b><small>"
      + p.frames + " " + L("מסכים", "screens") + (p.changes ? ' · <span class="ds-lime">' + (p.changes === 1 ? L("שינוי אחד", "1 change") : p.changes + " " + L("שינויים", "changes")) + "</span>" : "") + "</small></a>";
  }
  function tone(p) { return p.kind === "product" ? "accent" : ["olive", "sky", "lime", "plum"][Math.abs([].reduce.call(p.id, function (a, c) { return a * 31 + c.charCodeAt(0) | 0; }, 7)) % 4]; }
  $("h-find").addEventListener("input", function () { if (S.list) shelf(); });
  $("h-list").addEventListener("click", function (e) {
    var a = e.target.closest("a[data-p]");
    if (a && !e.metaKey && !e.ctrlKey && e.button === 0) { e.preventDefault(); go(a.dataset.p); }
  });

  // ── the stage: one plane, moved and grown ──────────────────────────────────────────────────────
  var stage = $("stage"), world = $("world"), spots = [], size = { w: 1, h: 1 }, drawn = 0;
  function put(soft) {
    world.style.transition = soft ? "transform .28s cubic-bezier(.2,.8,.2,1)" : "none";
    world.style.transform = "translate(" + S.x + "px," + S.y + "px) scale(" + S.k + ")";
    if (S.z !== S.k) world.style.setProperty("--z", 1 / (S.z = S.k));       // the names stay readable at every zoom
    if (soft) { box(true); setTimeout(function () { box(); cull(); }, 300); } else box();
    cancelAnimationFrame(drawn);
    drawn = requestAnimationFrame(cull);
  }
  function zoom(k, cx, cy, soft) {
    k = clamp(k, .03, 4); S.fit = false;
    S.x = cx - (cx - S.x) * k / S.k; S.y = cy - (cy - S.y) * k / S.k; S.k = k;
    keepIn(); put(soft);
  }
  function keepIn() {                              // the plane is never lost off the glass
    var W = stage.clientWidth, H = stage.clientHeight, m = 90;
    S.x = clamp(S.x, m - size.w * S.k, W - m); S.y = clamp(S.y, m - size.h * S.k, H - m);
  }
  function fit(x, y, w, h, soft, top) {
    var W = stage.clientWidth, H = stage.clientHeight, g = W < 600 ? 14 : 40, free = room();
    var k = Math.min((W - free.side - 2 * g) / w, top && h < 2 ? 9 : (H - free.end - 2 * g) / h, S.key ? 1.6 : 1);
    S.fit = true;
    S.k = clamp(k, .03, 4);
    S.x = (W - free.side - w * S.k) / 2 - x * S.k + (free.start || 0); S.y = (top ? g : Math.max(g, (H - free.end - h * S.k) / 2)) - y * S.k;
    put(soft);
  }
  function room() {                                // what the panel and the bar cover
    var open = !$("sheet").hidden, side = open && wide() ? $("sheet").offsetWidth : 0;
    return { side: side, start: document.documentElement.dir === "ltr" ? side : 0, end: open && !wide() ? $("sheet").offsetHeight : 76 };
  }

  // ── the canvas ─────────────────────────────────────────────────────────────────────────────────
  function laid(key) {
    var f = frame(key);
    return S.p.ops.filter(function (o) { return o.state !== "undone" && (o.key === key || o.key === "*") && !(o.state === "done" && f && f.at >= (o.done_at || "")); });
  }
  function draw() {
    var p = S.p, f = S.key && frame(S.key);
    document.title = (f ? f.name + " · " : "") + say(p.name) + " · " + L("עיצוב", "Design");
    $("b-name").textContent = f ? f.name : say(p.name);
    $("b-prof").querySelectorAll("button").forEach(function (b) {
      var has = f ? twin(f, b.dataset.p) : p.frames.some(function (x) { return x.profile === b.dataset.p; });
      b.disabled = !has; b.setAttribute("aria-pressed", S.prof === b.dataset.p);
    });
    $("work").classList.toggle("one", !!f);
    S.doc = null; S.lost = [];
    world.innerHTML = ""; spots = [];
    if (f) one(f); else canvas();
    sub(); dock();
  }
  function sub() {
    var f = S.key && frame(S.key), w = S.p.wanted, t = "";
    if (w) t = w.state === "running" ? L("נלקח שוב מהמוצר", "Being taken from the product again") + (w.of ? " · " + Math.min(99, Math.round(100 * w.done / w.of)) + "%" : "") : w.state === "failed" ? L("לא נלקח שוב מהמוצר: ", "Not taken again: ") + w.why : L("מחכה להילקח שוב מהמוצר", "Waiting to be taken again") + (w.why ? " · " + w.why : "");
    else if (f) t = say(S.p.name) + (f.stale ? " · " + L("כבר לא במוצר", "no longer in the product") : f.kind === "live" || f.kind === "site" ? " · " + L("מהמוצר, ", "from the product, ") + when(f.at) : "");
    else t = S.p.frames.length + " " + L("מסכים", "screens") + (openOps().length ? " · " + (openOps().length === 1 ? L("שינוי אחד שעוד לא במוצר", "1 change not in the product yet") : openOps().length + " " + L("שינויים שעוד לא במוצר", "changes not in the product yet")) : "");
    $("b-sub").textContent = t;
  }
  function openOps() { return S.p.ops.filter(function (o) { return o.state === "open"; }); }
  function when(at) {
    var d = new Date(at), m = (Date.now() - d) / 6e4;
    return m < 2 ? L("עכשיו", "just now") : m < 60 ? L("לפני " + Math.round(m) + " דק׳", Math.round(m) + " min ago") : d.toLocaleString(L("he-IL", "en-GB"), m < 1200 ? { hour: "2-digit", minute: "2-digit" } : { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
  }
  function twin(f, prof) {                         // the same screen at the other size
    var base = f.key.split("/")[0];
    return S.p.frames.find(function (x) { return x.key === base + "/" + prof; });
  }
  function canvas() {
    var gap = S.prof === "phone" ? 90 : 160, across = S.prof === "phone" ? (stage.clientWidth < 600 ? 3 : 8) : (stage.clientWidth < 600 ? 2 : 4);
    // a small project is not a corner of an empty board: its widest row is the board, and that row is seen whole
    var many = {}; S.p.frames.forEach(function (f) { if (f.profile === S.prof) many[f.section] = (many[f.section] || 0) + 1; });
    var most = Math.max.apply(0, [1].concat(Object.values(many))), few = most < across;
    if (few) across = most;
    var unit = S.prof === "phone" ? 412 : 1440, W = across * unit + (across - 1) * gap, y = 0, html = "", first = 1;
    S.p.sections.forEach(function (s) {
      var rows = S.p.frames.filter(function (f) { return f.section === s.id && f.profile === S.prof; }).sort(function (a, b) { return a.order - b.order || (a.name < b.name ? -1 : 1); });
      if (!rows.length) return;
      var top = y, x = 0, tall = 0, head = unit * (S.prof !== "phone" ? .26 : few ? .28 : .42);
      y += head;
      rows.forEach(function (f) {
        var w = f.w, h = Math.min(f.h, w * 3);
        if (x && x + w > W) { x = 0; y += tall + gap + head * .5; tall = 0; }
        spots.push({ key: f.key, x: x, y: y, w: w, h: h, f: f });
        x += w + gap; tall = Math.max(tall, h);
      });
      y += tall;
      if (few && first === 1) first = y;
      y += gap * 2.2;
      html += '<h2 class="ds-sec" data-s="' + s.id + '" style="top:' + top + "px;width:" + W + 'px">' + esc(say(s.name)) + "</h2>";
      spots.push({ s: s.id, x: 0, y: top, w: W, h: y - top - gap });
    });
    // the first screen stands where reading starts
    var rtl = document.documentElement.dir !== "ltr";
    spots.forEach(function (t) { if (t.key && rtl) t.x = W - t.x - t.w; });
    html += spots.filter(function (t) { return t.key; }).map(function (t) {
      var n = laid(t.key).length;
      return '<div class="ds-frame' + (t.f.stale ? " stale" : "") + '" data-k="' + t.key + '" style="left:' + t.x + "px;top:" + t.y + "px;width:" + t.w + "px;height:" + t.h + 'px"><span class="ds-tag">'
        + esc(t.f.name) + (n ? "<i>" + n + "</i>" : "") + "</span></div>";
    }).join("");
    world.innerHTML = html;
    size = { w: W, h: Math.max(1, y), first: first };
    world.style.width = W + "px"; world.style.height = y + "px"; world.dataset.p = S.prof;
    var tabs = spots.filter(function (t) { return t.s; });
    $("secs").innerHTML = tabs.map(function (t) { var s = S.p.sections.find(function (x) { return x.id === t.s; }); return '<button type="button" data-s="' + t.s + '">' + esc(say(s.name)) + "</button>"; }).join("");
    $("secs").hidden = tabs.length < 2;
    if (S.used && S.used.p === S.prof) { S.x = S.used.x; S.y = S.used.y; S.k = S.used.k; put(); }
    else fit(0, 0, W, first, false, true);
    if (!spots.length) world.innerHTML = '<p class="ds-none">' + L("אין כאן מסכים בגודל הזה.", "No screens of this size here.") + "</p>";
  }
  var alive = 0;
  function cull() {                                // only what is near the glass is drawn
    if (S.key || !S.p) return;
    if (!spots.some(function (t) { return t.on; })) alive = 0;     // a canvas that was just drawn
    var W = stage.clientWidth, H = stage.clientHeight, m = 300;
    spots.forEach(function (t) {
      if (!t.key) return;
      var x = S.x + t.x * S.k, y = S.y + t.y * S.k, near = x < W + m && y < H + m && x + t.w * S.k > -m && y + t.h * S.k > -m;
      if (!near || t.on) return;
      t.on = true;
      var el = world.querySelector('[data-k="' + CSS.escape(t.key) + '"]'), img = new Image();
      img.alt = ""; img.decoding = "async"; img.draggable = false;
      img.src = FILES + "thumb/" + S.p.id + "/" + (t.f.of || t.key) + "?" + encodeURIComponent(t.f.at);
      el.appendChild(img);
      var ops = laid(t.key);
      if (ops.length && alive < 14) {              // a changed screen is drawn as it is now, not as it was taken
        alive++;
        page(S.p.id, t.key).then(function (text) {
          var fr = document.createElement("iframe");
          fr.tabIndex = -1; fr.width = t.w; fr.height = t.h; fr.title = t.f.name;
          fr.style.visibility = "hidden";
          el.appendChild(fr);
          return Draw.open(fr, text, FILES, ops, true).then(function () { fr.style.visibility = ""; img.remove(); });
        }).catch(function () {});
      }
    });
    var mid = (H * .4 - S.y) / S.k, here = spots.filter(function (t) { return t.s && t.y <= mid; }).pop() || spots.find(function (t) { return t.s; });
    $("secs").querySelectorAll("button").forEach(function (b) { var on = here && b.dataset.s === here.s; if (on && !b.classList.contains("on")) b.scrollIntoView({ block: "nearest", inline: "center" }); b.classList.toggle("on", !!on); });
  }
  $("secs").addEventListener("click", function (e) {
    var b = e.target.closest("button"), t = b && spots.find(function (x) { return x.s === b.dataset.s; });
    if (t) fit(0, t.y, t.w, 1, true, true);
  });

  // ── one screen ─────────────────────────────────────────────────────────────────────────────────
  function one(f) {
    $("secs").hidden = true;
    size = { w: f.w, h: f.h };
    world.style.width = f.w + "px"; world.style.height = f.h + "px";
    world.innerHTML = '<div class="ds-frame one" style="left:0;top:0;width:' + f.w + "px;height:" + f.h + 'px"><img alt="" src="' + FILES + "thumb/" + S.p.id + "/" + (f.of || f.key) + "?" + encodeURIComponent(f.at) + '"><iframe tabindex="-1"></iframe><div class="ds-glass"></div></div>';
    var fr = world.querySelector("iframe");
    fr.title = f.name; fr.width = f.w; fr.height = f.h; fr.style.visibility = "hidden";
    whole();
    return lay(fr, f);
  }
  /* the whole screen when it can still be read so, else as wide as the glass */
  function whole(soft) {
    var g = stage.clientWidth < 600 ? 14 : 40, wide_ = (stage.clientWidth - room().side - 2 * g) / size.w, all = (stage.clientHeight - 76 - 2 * g) / size.h;
    var tall = size.h > size.w && all < wide_ * .72;
    fit(0, 0, size.w, tall ? 1 : size.h, soft, tall);
  }
  function lay(fr, f, keep) {
    var path = keep && S.sel ? Draw.pathOf(S.sel) : "", key = f.key, tops = keep && S.doc ? marks(S.doc) : null;
    return page(S.p.id, key).then(function (text) {
      if (S.key !== key) return;
      return Draw.open(fr, text, FILES, laid(key)).then(function (got) {
        if (S.key !== key || got.late) return;
        S.doc = got.doc; S.lost = got.lost; fr.style.visibility = "";
        var img = world.querySelector(".one>img");
        if (img) img.remove();
        if (tops) tops.forEach(function (t) { var n = Draw.byPath(S.doc, t[0]); if (n) n.scrollTop = t[1]; });
        S.sel = path ? Draw.byPath(S.doc, path) : null;
        if (S.mode === "part" && !S.sel) sheet(""); else sheet(S.mode);
        box();
      });
    }).catch(oops);
  }
  function marks(doc) { var out = []; doc.querySelectorAll("*").forEach(function (n) { if (n.scrollTop > 1) out.push([Draw.pathOf(n), n.scrollTop]); }); return out; }
  function relay() {                               // the changes moved: the screen, or the canvas, says so
    if (S.key) { var fr = world.querySelector("iframe"); if (fr) return lay(fr, frame(S.key), true); }
    else { S.used = { p: S.prof, x: S.x, y: S.y, k: S.k }; draw(); }
  }

  // ── fingers ────────────────────────────────────────────────────────────────────────────────────
  var held = new Map(), was = null, drag = null;
  var pt = function (e) { var r = stage.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
  function two() { var a = Array.from(held.values()); return { x: (a[0].x + a[1].x) / 2, y: (a[0].y + a[1].y) / 2, d: Math.hypot(a[0].x - a[1].x, a[0].y - a[1].y) }; }
  stage.addEventListener("pointerdown", function (e) {
    if (e.button > 1) return;
    var p = pt(e), grip = e.target.id;
    held.set(e.pointerId, p);
    stage.setPointerCapture(e.pointerId);
    if (held.size === 2) { was = two(); drag = { pinch: true }; return; }
    if (held.size > 2) return;
    drag = { x: p.x, y: p.y, sx: p.x, sy: p.y, at: performance.now(), moved: false, target: e.target };
    if ((grip === "grip" || grip === "size") && S.sel) {
      var cs = S.sel.ownerDocument.defaultView.getComputedStyle(S.sel), t = /^(-?[\d.]+)px(?: (-?[\d.]+)px)?/.exec(cs.translate) || [0, 0, 0];
      drag.part = grip; drag.from = { tx: +t[1] || 0, ty: +t[2] || 0, w: S.sel.offsetWidth || S.sel.getBoundingClientRect().width, h: S.sel.offsetHeight || S.sel.getBoundingClientRect().height };
      drag.rtl = cs.direction === "rtl";
    } else if (S.key && S.doc) drag.scroll = scrollerAt(p);
  });
  stage.addEventListener("pointermove", function (e) {
    if (!held.has(e.pointerId) || !drag) return;
    var p = pt(e);
    held.set(e.pointerId, p);
    if (drag.pinch) {
      if (held.size < 2) return;
      var n = two();
      S.x += n.x - was.x; S.y += n.y - was.y;
      zoom(S.k * n.d / (was.d || 1), n.x, n.y);
      was = n;
      return;
    }
    var dx = p.x - drag.x, dy = p.y - drag.y;
    if (!drag.moved && Math.hypot(p.x - drag.sx, p.y - drag.sy) < 7) return;
    drag.moved = true; drag.x = p.x; drag.y = p.y;
    if (drag.part) return pull((p.x - drag.sx) / S.k, (p.y - drag.sy) / S.k);
    if (drag.scroll && Math.abs(p.y - drag.sy) >= Math.abs(p.x - drag.sx)) {
      var before = drag.scroll.scrollTop;
      drag.scroll.scrollTop = before - dy / S.k;
      if (drag.scroll.scrollTop !== before) return box();
    }
    S.x += dx; S.y += dy; S.fit = false;
    keepIn(); put();
  });
  function up(e) {
    if (!held.delete(e.pointerId) || !drag) return;
    if (drag.pinch) { if (!held.size) drag = null; else was = null; if (held.size === 1) drag = { x: 0, y: 0, sx: -1e4, sy: 0, moved: true, dead: true }; var a = held.values().next().value; if (a && drag) { drag.x = a.x; drag.y = a.y; } return; }
    var d = drag;
    drag = null;
    if (d.part && d.moved) return drop(d);
    if (!d.moved && e.type === "pointerup" && performance.now() - d.at < 900) tap(d, e);
  }
  stage.addEventListener("pointerup", up);
  stage.addEventListener("pointercancel", up);
  stage.addEventListener("wheel", function (e) {
    e.preventDefault();
    var p = pt(e), unit = e.deltaMode ? 16 : 1;
    if (e.ctrlKey || e.metaKey) return zoom(S.k * Math.exp(-e.deltaY * unit * .0025 * (Math.abs(e.deltaY) < 30 ? 4 : 1)), p.x, p.y);
    var sc = S.key && S.doc && scrollerAt(p);
    if (sc) { var b = sc.scrollTop; sc.scrollTop += e.deltaY * unit / S.k; if (sc.scrollTop !== b) return box(); }
    S.x -= (e.shiftKey ? e.deltaY : e.deltaX) * unit; S.y -= (e.shiftKey ? 0 : e.deltaY) * unit;
    keepIn(); put();
  }, { passive: false });
  function inside(p) { var x = (p.x - S.x) / S.k, y = (p.y - S.y) / S.k; return x >= 0 && y >= 0 && x < size.w && y < size.h ? { x: x, y: y } : null; }
  function scrollerAt(p) {
    var q = inside(p), n = q && Draw.at(S.doc, q.x, q.y);
    for (; n && n.nodeType === 1; n = n.parentElement || (n.getRootNode().host || null)) {
      if (n.scrollHeight > n.clientHeight + 2 && (n === S.doc.scrollingElement || /auto|scroll/.test(S.doc.defaultView.getComputedStyle(n).overflowY))) return n;
    }
    return null;
  }
  function tap(d) {
    if (!S.key) {
      var el = d.target.closest && d.target.closest("[data-k]");
      if (!el) { var p = { x: (d.sx - S.x) / S.k, y: (d.sy - S.y) / S.k }, t = spots.find(function (s) { return s.key && p.x >= s.x && p.x <= s.x + s.w && p.y >= s.y - 60 && p.y <= s.y + s.h; }); if (!t) return; el = { dataset: { k: t.key } }; }
      S.used = { p: S.prof, x: S.x, y: S.y, k: S.k };
      return go(S.p.id, el.dataset.k);
    }
    if (!S.doc) return;
    var q = inside({ x: d.sx, y: d.sy });
    if (!q) { S.sel = null; sheet(""); return box(); }
    var n = Draw.at(S.doc, q.x, q.y);
    // the same place again: the part around it, as far as the page
    if (S.sel && S.sel.contains(n) && d.sx === S.tx && d.sy === S.ty && S.sel.parentElement) n = S.sel.parentElement;
    else if (S.sel === n && n.parentElement && n !== S.doc.body) n = n.parentElement;
    S.tx = d.sx; S.ty = d.sy;
    pick(n);
  }
  function pick(n) {
    S.sel = n;
    if (S.mode !== "ask") S.mode = "part";
    sheet(S.mode);
    requestAnimationFrame(function () { seen(); box(); });
  }
  function seen() {                                // the part that was touched stays above the panel
    if (!S.sel || wide() || $("sheet").hidden) return;
    var r = S.sel.getBoundingClientRect(), H = stage.clientHeight - $("sheet").offsetHeight - 20, top = S.y + r.top * S.k, bottom = S.y + Math.min(r.bottom, r.top + 200) * S.k;
    if (bottom > H) { S.y -= bottom - H; keepIn(); put(true); } else if (top < 8) { S.y += 8 - top; keepIn(); put(true); }
  }
  function box(hide) {
    var b = $("box"), n = S.sel;
    b.hidden = !!hide || !n || !n.isConnected || !S.key;
    if (b.hidden) return;
    var r = n.getBoundingClientRect(), x = S.x + r.left * S.k, y = S.y + r.top * S.k;
    b.style.left = x + "px"; b.style.top = y + "px"; b.style.width = r.width * S.k + "px"; b.style.height = r.height * S.k + "px";
    b.classList.toggle("low", y < 30);
    b.firstElementChild.textContent = labelOf(n);
  }

  // ── a change ───────────────────────────────────────────────────────────────────────────────────
  var KIND = { h1: ["כותרת", "Heading"], h2: ["כותרת", "Heading"], h3: ["כותרת", "Heading"], h4: ["כותרת", "Heading"], button: ["כפתור", "Button"], a: ["קישור", "Link"], img: ["תמונה", "Picture"], svg: ["סמל", "Icon"], input: ["שדה", "Field"], textarea: ["שדה כתיבה", "Text field"],
    nav: ["ניווט", "Navigation"], header: ["כותרת עליונה", "Header"], footer: ["תחתית", "Footer"], ul: ["רשימה", "List"], ol: ["רשימה", "List"], li: ["שורה", "Row"], p: ["פסקה", "Paragraph"], table: ["טבלה", "Table"], tr: ["שורת טבלה", "Table row"], td: ["תא", "Cell"], th: ["תא כותרת", "Header cell"],
    label: ["תווית", "Label"], form: ["טופס", "Form"], section: ["אזור", "Section"], main: ["התוכן", "Content"], aside: ["צד", "Side"], select: ["בחירה", "Select"], video: ["סרטון", "Film"], body: ["כל המסך", "The whole screen"], path: ["קו בסמל", "A line of an icon"], iframe: ["מסך פנימי", "An inner screen"] };
  function labelOf(n) {
    var k = KIND[n.localName], t = (n.getAttribute("aria-label") || (Draw.textNodes(n)[0] || {}).data || n.getAttribute("placeholder") || n.getAttribute("alt") || "").replace(/\s+/g, " ").trim();
    if (!t && n.localName !== "body") t = Draw.words(n);
    t = t.length > 26 ? t.slice(0, 25) + "…" : t;
    return (k ? L(k[0], k[1]) : t ? L("חלק", "Part") : L("מסגרת", "Frame")) + (t ? " · " + t : "");
  }
  var line = Promise.resolve(), waits = 0;
  function change(o) {                             // laid at once, kept in the background, in order
    var n = o.el || S.sel, body = { key: o.key || S.key, kind: o.kind, prop: o.prop || "", to: String(o.to == null ? "" : o.to), from: String(o.from == null ? "" : o.from), note: o.note || "" };
    if (n && o.kind !== "css") { body.sel = Draw.pathOf(n); body.hint = Draw.hintOf(n, labelOf(n)); if (o.was) body.hint.text = o.was; }
    var pid = o.pid || S.p.id;
    waits++;
    line = line.then(function () { return api("projects/" + pid + "/changes", body); }).then(function (op) {
      if (!S.p || S.p.id !== pid) return;
      var i = S.p.ops.findIndex(function (x) { return x.id === op.id; });
      if (i < 0) S.p.ops.push(op); else S.p.ops[i] = op;
      S.p.rev++; sub(); dock();
    }).catch(oops).then(function () { waits--; });
    return line;
  }
  var pend = {};                                   // a slide of a thumb is one request at its end, and drawn at every step
  function slide(prop, to, unit) {
    var n = S.sel, v = to === "" ? "" : to + (unit || "");
    if (!pend[prop] || pend[prop].n !== n) pend[prop] = { n: n, key: S.key, pid: S.p.id, from: n.ownerDocument.defaultView.getComputedStyle(n).getPropertyValue(prop) };
    n.style.setProperty(prop, v, "important");
    box();
    clearTimeout(pend[prop].t);
    pend[prop].t = setTimeout(function () { var p = pend[prop]; delete pend[prop]; change({ el: p.n, key: p.key, pid: p.pid, kind: "style", prop: prop, to: v, from: p.from }); }, 420);
  }
  function pull(dx, dy) {
    var f = drag.from;
    if (drag.part === "grip") S.sel.style.setProperty("translate", Math.round(f.tx + dx) + "px " + Math.round(f.ty + dy) + "px", "important");
    else {
      S.sel.style.setProperty("width", Math.max(8, Math.round(f.w + (drag.rtl ? -dx : dx))) + "px", "important");
      S.sel.style.setProperty("height", Math.max(8, Math.round(f.h + dy)) + "px", "important");
    }
    box();
  }
  function drop(d) {
    if (d.part === "grip") change({ kind: "style", prop: "translate", to: S.sel.style.getPropertyValue("translate"), from: d.from.tx + "px " + d.from.ty + "px" });
    else ["width", "height"].forEach(function (p) { change({ kind: "style", prop: p, to: S.sel.style.getPropertyValue(p), from: Math.round(d.from[p[0]]) + "px" }); });
    sheet(S.mode);
  }
  function turn(ids, state) {
    return api("projects/" + S.p.id + "/turn", { ids: ids, state: state }).then(function (d) {
      d.changes.forEach(function (op) { var i = S.p.ops.findIndex(function (x) { return x.id === op.id; }); if (i >= 0) S.p.ops[i] = op; });
      S.p.rev++; sub(); dock(); relay();
    }).catch(oops);
  }
  function undo() {
    line.then(function () {
      var o = S.p.ops.filter(function (x) { return x.state === "open" && (!S.key || x.key === S.key); }).pop();
      if (o) turn([o.id], "undone");
    });
  }

  // ── the panel ──────────────────────────────────────────────────────────────────────────────────
  var TONES = [["accent", "ירוק הלשכה", "The DGO's green"], ["olive", "זית", "Olive"], ["lime", "ליים", "Lime"], ["sky", "שמיים", "Sky"], ["sky-d", "כחול", "Blue"], ["plum", "שזיף", "Plum"], ["ink", "דיו", "Ink"], ["muted", "אפור", "Muted"], ["line", "קו", "Line"],
    ["accent-soft", "מנטה", "Mint"], ["olive-soft", "זית בהיר", "Soft olive"], ["lime-soft", "ליים בהיר", "Soft lime"], ["sky-soft", "שמיים בהירים", "Soft sky"], ["plum-soft", "שזיף בהיר", "Soft plum"], ["bg", "רקע", "Ground"], ["surface", "לבן", "Surface"]];
  function tokenIn(doc, name) {                    // the design's own variable when it has one, else the DGO's value
    var own = doc.defaultView.getComputedStyle(doc.documentElement).getPropertyValue("--" + name).trim();
    return own ? { css: "var(--" + name + ")", is: own } : { css: getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim(), is: getComputedStyle(document.documentElement).getPropertyValue("--" + name).trim() };
  }
  var probe = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  function rgba(c) { probe.clearRect(0, 0, 1, 1); probe.fillStyle = "transparent"; probe.fillStyle = c; probe.fillRect(0, 0, 1, 1); return Array.from(probe.getImageData(0, 0, 1, 1).data); }
  function hex(c) { var p = rgba(c); return "#" + p.slice(0, 3).map(function (v) { return v.toString(16).padStart(2, "0"); }).join(""); }
  function swatches(prop, now) {
    var is = rgba(now), clear = is[3] < 10, h = hex(now);
    return '<div class="ds-sw" data-prop="' + prop + '">' + (prop === "background-color" ? '<button type="button" class="none" data-c="transparent" aria-pressed="' + clear + '" title="' + L("בלי רקע", "No background") + '"></button>' : "")
      + TONES.map(function (t) { var v = tokenIn(S.doc, t[0]); return '<button type="button" data-c="' + esc(v.css) + '" style="background:' + esc(v.is) + '" aria-pressed="' + (!clear && hex(v.is) === h) + '" title="' + L(t[1], t[2]) + '" aria-label="' + L(t[1], t[2]) + '"></button>'; }).join("")
      + '<label title="' + L("צבע אחר", "Another colour") + '">' + ic("drop") + '<input type="color" value="' + h + '" aria-label="' + L("צבע אחר", "Another colour") + '"></label></div>';
  }
  function row(name, body) { return '<div class="ds-row"><span>' + name + "</span>" + body + "</div>"; }
  function range(prop, name, v, a, b, unit, step) { return row(name, '<div class="ds-range"><input type="range" data-prop="' + prop + '" data-unit="' + unit + '" min="' + a + '" max="' + Math.max(b, Math.ceil(v)) + '" step="' + (step || 1) + '" value="' + v + '" aria-label="' + name + '"><input type="number" data-prop="' + prop + '" data-unit="' + unit + '" step="' + (step || 1) + '" value="' + v + '" aria-label="' + name + '"></div>'); }
  function choose(prop, name, now, opts) { return row(name, '<div class="ds-chips" data-prop="' + prop + '">' + opts.map(function (o) { return '<button type="button" data-v="' + o[0] + '" aria-pressed="' + (String(now) === o[0]) + '">' + L(o[1], o[2]) + "</button>"; }).join("") + "</div>"); }
  function headOf(t, more) { return '<div class="ds-sh"><h2>' + esc(t) + "</h2>" + (more || "") + '<button type="button" class="ds-ic" data-x aria-label="' + L("סגירה", "Close") + '">' + ic("x") + "</button></div>"; }
  function part() {
    var n = S.sel, cs = n.ownerDocument.defaultView.getComputedStyle(n), px = function (p) { return Math.round((parseFloat(cs.getPropertyValue(p)) || 0) * 10) / 10; };
    var texts = /^(INPUT|TEXTAREA)$/.test(n.tagName) ? [{ data: n.value || n.placeholder }] : Draw.textNodes(n), up = [], a = n.parentElement;
    while (a && up.length < 5 && a.localName !== "html") { up.push(a); a = a.parentElement; }
    var svg = n.namespaceURI.indexOf("svg") > 0, flex = /flex|grid/.test(cs.display), h = headOf(labelOf(n));
    if (up.length) h += '<div class="ds-up">' + up.map(function (x, i) { return '<button type="button" data-up="' + i + '">' + esc(labelOf(x)) + "</button>"; }).join("") + "</div>";
    texts.slice(0, 4).forEach(function (t, i) { h += row(i ? "" : L("טקסט", "Text"), '<textarea rows="1" data-t="' + i + '" dir="auto">' + esc(t.data.trim()) + "</textarea>"); });
    if (texts.length) h += range("font-size", L("גודל", "Size"), px("font-size"), 8, 72, "px") + choose("font-weight", L("משקל", "Weight"), cs.fontWeight, [["400", "רגיל", "Regular"], ["600", "חצי", "Semi"], ["700", "עבה", "Bold"], ["800", "כבד", "Heavy"]]);
    if (texts.length || svg) h += row(svg ? L("קו", "Stroke") : L("אותיות", "Letters"), swatches("color", cs.color));
    if (!svg) h += row(L("רקע", "Fill"), swatches("background-color", cs.backgroundColor)) + range("border-radius", L("פינות", "Corners"), px("border-top-left-radius"), 0, 40, "px") + range("padding", L("אוויר", "Padding"), px("padding-top"), 0, 60, "px");
    if (flex) h += range("gap", L("מרווח", "Gap"), px("row-gap") || px("column-gap"), 0, 60, "px");
    if (texts.length && !svg) h += choose("text-align", L("יישור", "Align"), cs.textAlign, [["start", "התחלה", "Start"], ["center", "אמצע", "Centre"], ["end", "סוף", "End"]]);
    h += range("width", L("רוחב", "Width"), Math.round(n.getBoundingClientRect().width), 8, S.key ? frame(S.key).w : 1440, "px") + range("height", L("גובה", "Height"), Math.round(n.getBoundingClientRect().height), 8, 900, "px")
      + range("opacity", L("אטימות", "Opacity"), px("opacity"), 0, 1, "", .05);
    h += '<div class="ds-acts"><button type="button" data-o="-1">' + ic("up") + L("לפני", "Earlier") + '</button><button type="button" data-o="1">' + ic("down") + L("אחרי", "Later") + '</button><button type="button" data-hide>' + ic("hide") + L("להסתיר", "Hide") + "</button></div>";
    return h;
  }
  function changesPanel() {
    var ops = S.p.ops.filter(function (o) { return !S.key || o.key === S.key || o.key === "*"; }).slice(-120).reverse(), open = openOps().length;
    var say_ = { open: L("עוד לא במוצר", "Not in the product"), sent: L("אצל עזריה, למימוש", "With Azaria, to build"), done: L("במוצר", "In the product"), undone: L("בוטל", "Undone") };
    var h = headOf(L("שינויים", "Changes"), open ? '<button type="button" class="ds-btn" data-ship title="' + L("עזריה יממש בקוד את כל השינויים הפתוחים בפרויקט", "Azaria builds every open change of the project") + '">' + ic("build") + L("לממש במוצר", "Build it") + " · " + open + "</button>" : "");
    if (!ops.length) return h + '<p class="pg-empty">' + L("עוד לא שונה כאן דבר. נוגעים בחלק של המסך, או כותבים לעזריה מה לשנות.", "Nothing was changed here yet. Touch a part of the screen, or tell Azaria what to change.") + "</p>";
    return h + '<ul class="ds-ops">' + ops.map(function (o) {
      var f = frame(o.key), lost = S.lost.indexOf(o.id) >= 0;
      return '<li data-st="' + (lost ? "lost" : o.state) + '"><div><b>' + esc(o.note || (o.hint.label || (o.key === "*" ? L("כל המסכים", "Every screen") : L("כללי עיצוב", "Style rules")))) + "</b><small>" + esc(told(o)) + "</small><small>"
        + esc((S.key || !f ? "" : f.name + " · ") + o.by + " · " + when(o.at) + " · " + (lost ? L("החלק לא נמצא במסך של היום", "Its part is not on today's screen") : say_[o.state])) + "</small></div>"
        + (o.state === "open" ? '<button type="button" class="ds-ic" data-un="' + o.id + '" title="' + L("לבטל", "Undo") + '" aria-label="' + L("לבטל", "Undo") + '">' + ic("undo") + "</button>" : o.state === "undone" ? '<button type="button" class="ds-link" data-re="' + o.id + '">' + L("להחזיר", "Restore") + "</button>" : "") + "</li>";
    }).join("") + "</ul>";
  }
  var PROPS = { "font-size": ["גודל", "Size"], "font-weight": ["משקל", "Weight"], color: ["צבע", "Colour"], "background-color": ["רקע", "Fill"], "border-radius": ["פינות", "Corners"], padding: ["אוויר", "Padding"], gap: ["מרווח", "Gap"], width: ["רוחב", "Width"], height: ["גובה", "Height"], opacity: ["אטימות", "Opacity"], translate: ["מקום", "Place"], "text-align": ["יישור", "Align"] };
  function told(o) {
    if (o.kind === "hide") return L("הוסתר", "Hidden");
    if (o.kind === "order") return +o.to < 0 ? L("הוקדם", "Moved earlier") : L("הוזז אחורה", "Moved later");
    if (o.kind === "html") return L("נוסף חלק", "A part was added");
    if (o.kind === "css") return o.to.slice(0, 90);
    if (o.kind === "text") return "«" + o.from.slice(0, 40) + "» ← «" + o.to.slice(0, 40) + "»";
    var name = PROPS[o.prop], v = o.to, t = /^var\(--([\w-]+)\)$/.exec(v), tone_ = t && TONES.find(function (x) { return x[0] === t[1]; });
    return (name ? L(name[0], name[1]) : o.prop) + ": " + (tone_ ? L(tone_[1], tone_[2]) : v ? "\u2066" + v + "\u2069" : "—");
  }
  function askPanel() {
    var a = S.asked, target = S.sel ? L("על ", "On ") + labelOf(S.sel) : L("על כל המסך", "On the whole screen");
    return headOf(L("עזריה", "Azaria")) + '<p class="ds-on">' + esc(target) + (S.sel ? '<button type="button" class="ds-link" data-all>' + L("על כל המסך", "The whole screen") + "</button>" : "") + "</p>"
      + (a ? '<div class="ds-said" data-run="' + (a.running ? 1 : 0) + '"><i></i><span>' + esc(a.failed ? L("עזריה נעצר באמצע, והבקשה לא הושלמה. אפשר לשלוח שוב.", "Azaria stopped in the middle, and the request was not finished. Send it again.") : a.words || (a.running ? L("עובד על זה. השינויים יופיעו כאן על המסך.", "On it. The changes appear here on the screen.") : L("סיים.", "Done."))) + "</span></div>" : "")
      + '<form class="ds-ask"><textarea rows="2" dir="auto" placeholder="' + L("מה לשנות?", "What to change?") + '" aria-label="' + L("מה לשנות", "What to change") + '"></textarea><button type="submit" aria-label="' + L("שליחה", "Send") + '">' + ic("up") + "</button></form>";
  }
  function stylePanel() {
    var doc = S.doc, root = getComputedStyle(document.documentElement), now = {};
    S.p.ops.forEach(function (o) { var m = o.key === "*" && o.kind === "css" && o.state !== "undone" && /^:root\{--([\w-]+):([^!}]+)/.exec(o.to); if (m) now[m[1]] = m[2].trim(); });
    return headOf(L("סגנון הפרויקט", "The project's style")) + '<p class="ds-on">' + L("צבע שמשתנה כאן משתנה בכל המסכים של הפרויקט.", "A colour changed here changes on every screen of the project.") + '</p><div class="ds-tokens">'
      + TONES.map(function (t) { var v = now[t[0]] || (doc && tokenIn(doc, t[0]).is) || root.getPropertyValue("--" + t[0]).trim(); return "<label" + (now[t[0]] ? ' class="on"' : "") + '><input type="color" data-token="' + t[0] + '" value="' + hex(v) + '"><span>' + L(t[1], t[2]) + "</span></label>"; }).join("") + "</div>";
  }
  function sheet(mode) {
    var el = $("sheet"), top = el.scrollTop, same = S.mode === mode, opened = !el.hidden, typing = same && el.querySelector(".ds-ask textarea");
    var typed = typing && { v: typing.value, on: document.activeElement === typing, a: typing.selectionStart, z: typing.selectionEnd };
    S.mode = mode;
    if (mode === "part" && !S.sel) mode = S.mode = "";
    el.hidden = !mode;
    $("work").classList.toggle("open", !!mode);
    el.innerHTML = mode === "part" ? part() : mode === "changes" ? changesPanel() : mode === "ask" ? askPanel() : mode === "style" ? stylePanel() : "";
    if (same) el.scrollTop = top;
    var box_ = typed && el.querySelector(".ds-ask textarea");      // what is being written to Azaria stays under the fingers
    if (box_ && (typed.v || typed.on)) { box_.value = typed.v; if (typed.on) { box_.focus(); box_.setSelectionRange(typed.a, typed.z); } }
    if (S.key && S.fit && wide() && !!mode !== opened) whole(true);
    el.querySelectorAll("textarea").forEach(grow);
    if (S.p) dock();
    box();
  }
  function grow(t) { t.style.height = "auto"; t.style.height = Math.min(150, t.scrollHeight + 2) + "px"; }
  $("sheet").addEventListener("input", function (e) {
    var t = e.target, d = t.dataset;
    if (t.tagName === "TEXTAREA") grow(t);
    if (d.t != null && S.sel) {
      var n = S.sel, i = d.t, nodes = Draw.textNodes(n), field = /^(INPUT|TEXTAREA)$/.test(n.tagName), was_ = pend["t" + i];
      if (!was_ || was_.n !== n) pend["t" + i] = was_ = { n: n, key: S.key, pid: S.p.id, from: field ? n.value || n.placeholder : nodes[i] ? nodes[i].data : "", was: Draw.words(n) };
      if (field) { if (n.value) n.value = t.value; else n.placeholder = t.value; } else if (nodes[i] && t.value) nodes[i].data = t.value;
      box();
      clearTimeout(was_.t);
      was_.t = setTimeout(function () { delete pend["t" + i]; change({ el: n, key: was_.key, pid: was_.pid, kind: "text", prop: String(i), to: t.value || " ", from: was_.from.trim(), was: was_.was }); }, 600);
    } else if (t.type === "range" || t.type === "number") {
      if (t.value === "" || !S.sel) return;
      t.parentNode.querySelectorAll("input").forEach(function (x) { if (x !== t) x.value = t.value; });
      slide(d.prop, t.value, d.unit);
    } else if (t.type === "color" && d.token) {
      clearTimeout(pend.token);
      pend.token = setTimeout(function () { change({ key: "*", kind: "css", to: ":root{--" + d.token + ":" + t.value + "!important}", note: L("בכל הפרויקט: ", "Everywhere: ") + t.nextSibling.textContent }).then(relay); }, 500);
    } else if (t.type === "color") slide(t.closest("[data-prop]").dataset.prop, t.value);
  });
  $("sheet").addEventListener("click", function (e) {
    var b = e.target.closest("button"), d = b && b.dataset;
    if (!b) return;
    if ("x" in d) { S.sel = null; return sheet(""); }
    if (d.up) { var n = S.sel; for (var i = 0; i <= +d.up; i++) n = n.parentElement; return pick(n); }
    var g = b.closest("[data-prop]");
    if (g && (d.c || d.v)) { slide(g.dataset.prop, d.c || d.v); g.querySelectorAll("button").forEach(function (x) { x.setAttribute("aria-pressed", x === b); }); return; }
    if (d.o) { change({ kind: "order", to: d.o }).then(relay); return; }
    if ("hide" in d) { var el = S.sel; change({ el: el, kind: "hide" }); el.style.setProperty("display", "none", "important"); S.sel = null; return sheet(""); }
    if (d.un) return turn([d.un], "undone").then(function () { sheet("changes"); });
    if (d.re) return turn([d.re], "open").then(function () { sheet("changes"); });
    if ("all" in d) { S.sel = null; sheet("ask"); return box(); }
    if ("ship" in d) return ship();
  });
  $("sheet").addEventListener("submit", function (e) {
    e.preventDefault();
    var t = e.target.querySelector("textarea"), words = t.value.trim(), b = e.target.querySelector("button");
    if (!words || b.disabled) return;
    b.disabled = true;
    var body = { key: S.key, words: words };
    if (S.sel) { body.sel = Draw.pathOf(S.sel); body.label = labelOf(S.sel); }
    api("projects/" + S.p.id + "/ask", body).then(function (a) { t.value = ""; S.asked = { id: a.session, running: true, words: "" }; if (S.mode === "ask") sheet("ask"); }).catch(function (x) { b.disabled = false; oops(x); });
  });
  $("sheet").addEventListener("keydown", function (e) { if (e.key === "Enter" && !e.shiftKey && e.target.closest(".ds-ask") && wide()) { e.preventDefault(); e.target.form.requestSubmit(); } });
  function ship() {
    var open = openOps(), on = new Set(open.map(function (o) { return o.key; })).size;
    binaAsk({ title: L("לממש את העיצוב במוצר?", "Build the design in the product?"), body: L("עזריה פותח פריט ומממש את השינויים בקוד של היישום. מה שממומש עולה לכל מי שמשתמש בו.", "Azaria opens a work item and builds the changes in the app's code. What is built goes live for everyone who uses it."),
      facts: [[L("שינויים", "Changes"), String(open.length)], [L("מסכים", "Screens"), String(on)]], ok: L("לממש", "Build"), cancel: L("עוד לא", "Not yet") }).then(function (yes) {
      if (!yes) return;
      api("projects/" + S.p.id + "/ship", {}).then(function (a) {
        S.asked = { id: a.session, running: true, words: "" };
        binaTell(L("עזריה קיבל את השינויים ומתחיל לממש.", "Azaria has the changes and is starting."), "ok");
        return reload();
      }).catch(oops);
    });
  }

  // ── the bar under the thumb ────────────────────────────────────────────────────────────────────
  function dock() {
    var f = S.key && frame(S.key), n = openOps().length, mine = f ? S.p.ops.some(function (o) { return o.state === "open" && o.key === S.key; }) : n;
    var b = function (id, icon, words, more) { return '<button type="button" data-d="' + id + '" title="' + words + '" aria-label="' + words + '"' + (more || "") + ">" + ic(icon) + "</button>"; };
    var on = function (m) { return ' aria-pressed="' + (S.mode === m) + '"'; };
    $("dock").innerHTML = (f ? '<button type="button" class="az" data-d="ask"' + on("ask") + ">" + ic("az") + L("עזריה", "Azaria") + "</button>" : "")
      + b("undo", "undo", L("לבטל את השינוי האחרון", "Undo the last change"), mine ? "" : " disabled")
      + '<button type="button" data-d="changes" title="' + L("שינויים", "Changes") + '" aria-label="' + L("שינויים", "Changes") + '"' + on("changes") + ">" + ic("list") + (n ? "<i>" + n + "</i>" : "") + "</button>"
      + (f ? (f.play ? b("play", "play", L("הפעלה", "Play")) : "") + b("copy", "copy", L("גרסה נוספת של המסך", "Another version of this screen")) : b("style", "drop", L("סגנון הפרויקט", "The project's style"), on("style")) + b("sync", "sync", L("לקחת שוב מהמוצר", "Take it again from the product"), S.p.wanted && S.p.wanted.state !== "failed" ? " disabled" : ""))
      + b("fit", "fit", L("להתאים למסך", "Fit"));
  }
  $("dock").addEventListener("click", function (e) {
    var b = e.target.closest("button"), d = b && b.dataset.d;
    if (!d) return;
    if (d === "undo") return undo();
    if (d === "fit") return S.key ? whole(true) : fit(0, 0, size.w, size.first, true, true);
    if (d === "play") {
      $("play").hidden = false;
      return fetch(FILES + frame(S.key).play, { credentials: "same-origin" }).then(function (r) { return r.text(); }).then(function (t) { $("play").firstElementChild.srcdoc = t; }).catch(oops);
    }
    if (d === "copy") return binaAsk({ title: L("גרסה נוספת של המסך", "Another version of this screen"), body: L("עותק ליד המקור, עם השינויים שכבר נעשו. מכאן כל אחד משתנה לבד.", "A copy beside it, with the changes made so far. From here each changes on its own."), input: { label: L("שם", "Name"), value: frame(S.key).name + " · 2" }, ok: L("ליצור", "Create"), cancel: L("ביטול", "Cancel") })
      .then(function (name) { if (name) return api("projects/" + S.p.id + "/copy", { of: S.key, name: name }).then(function (f) { return reload(true).then(function () { go(S.p.id, f.key); }); }).catch(oops); });
    if (d === "sync") return api("projects/" + S.p.id + "/refresh", {}).then(function (w) { S.p.wanted = w; sub(); dock(); }).catch(oops);
    sheet(S.mode === d ? "" : d);
    if (S.mode === "ask" && wide()) $("sheet").querySelector("textarea").focus();
  });
  $("play").querySelector("button").onclick = function () { $("play").hidden = true; $("play").firstElementChild.removeAttribute("srcdoc"); };
  $("b-back").onclick = function () { if (S.key) go(S.p.id); else go(""); };
  $("b-prof").addEventListener("click", function (e) {
    var b = e.target.closest("button");
    if (!b || b.disabled) return;
    if (S.key) { var t = twin(frame(S.key), b.dataset.p); if (t) go(S.p.id, t.key, true); return; }
    S.prof = b.dataset.p; S.used = null; alive = 0; draw();
  });
  addEventListener("keydown", function (e) {
    if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || $("work").hidden || document.querySelector(".bask")) return;
    if (e.key === "Escape") { if (!$("play").hidden) $("play").querySelector("button").click(); else if (S.mode || S.sel) { S.sel = null; sheet(""); } else $("b-back").click(); }
    else if ((e.ctrlKey || e.metaKey) && e.code === "KeyZ") { e.preventDefault(); undo(); }
    else if ((e.key === "Delete" || e.key === "Backspace") && S.sel) { var h = $("sheet").querySelector("[data-hide]"); if (h) h.click(); }
    else if (e.key === "+" || e.key === "=") zoom(S.k * 1.25, stage.clientWidth / 2, stage.clientHeight / 2, true);
    else if (e.key === "-") zoom(S.k / 1.25, stage.clientWidth / 2, stage.clientHeight / 2, true);
    else if (/^Arrow/.test(e.key) && S.sel) {
      e.preventDefault();
      var by = e.shiftKey ? 10 : 1, cs = S.sel.ownerDocument.defaultView.getComputedStyle(S.sel), t = /^(-?[\d.]+)px(?: (-?[\d.]+)px)?/.exec(cs.translate) || [0, 0, 0];
      slide("translate", (+t[1] || 0) + (e.key === "ArrowRight" ? by : e.key === "ArrowLeft" ? -by : 0) + "px " + ((+t[2] || 0) + (e.key === "ArrowDown" ? by : e.key === "ArrowUp" ? -by : 0)) + "px");
    }
  });

  // ── what moves by itself ───────────────────────────────────────────────────────────────────────
  function reload(quiet) {
    var pid = S.p.id;
    return api("projects/" + pid).then(function (p) {
      if (!S.p || S.p.id !== pid) return;
      S.p = p;
      if (!quiet) { relay(); sub(); dock(); if (S.mode === "changes") sheet("changes"); }
    });
  }
  function look() {
    if (document.hidden || !S.p || drag || waits || Object.keys(pend).some(function (k) { return pend[k] && pend[k].n; })) return;
    var pid = S.p.id;
    api("projects/" + pid + "/rev").then(function (r) {
      if (!S.p || S.p.id !== pid || waits) return;
      var moved = r.rev !== S.p.rev || (r.live !== S.p.live && !(r.wanted && r.wanted.state === "running")), run = JSON.stringify(r.wanted) !== JSON.stringify(S.p.wanted);
      if (run) { S.p.wanted = r.wanted; sub(); dock(); }
      if (moved) return reload();
    }).catch(function () {});
    if (S.asked && S.asked.running) {
      var id = S.asked.id;
      api("asked/" + encodeURIComponent(id)).then(function (a) {
        if (!S.asked || S.asked.id !== id || (a.words === S.asked.words && a.running === S.asked.running && !a.failed === !S.asked.failed)) return;
        S.asked = a;
        if (S.mode === "ask") sheet("ask");
        else if (!a.running && a.words) binaTell(a.words.slice(0, 200), "ok");
      }).catch(function () {});
    }
  }
  setInterval(look, 3000);
  addEventListener("popstate", show);
  var was_w = innerWidth;
  addEventListener("resize", function () { if (S.p && innerWidth !== was_w) { was_w = innerWidth; S.used = null; if (S.key) whole(); else draw(); } else box(); });
  show();
})();
