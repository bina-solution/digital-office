/* «חיפוש» (DGO-4127) — one box over every app of the DGO. The address is the state (G83): q/<words>, q/<words>/<app>,
   sources — under the app's root (/a/<alias>/ in the console, / alone), so a search can be linked and sent. */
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
(function () {
  "use strict";
  var ROOT = window.SEARCH_ROOT || "/";
  var Lx = function (he, en) { return typeof window.L === "function" ? window.L(he, en) : he; };
  var $ = function (id) { return document.getElementById(id); };
  var input = $("q"), list = $("list"), chips = $("chips"), said = $("said"), more = $("more");
  var state = { q: "", app: "", offset: 0, seq: 0, viewer: null, timer: 0 };

  function lang() { return (document.documentElement.lang || "he").slice(0, 2); }
  function named(t) { return t ? (t[lang()] || t.he || t.en || "") : ""; }

  // ── the address ──────────────────────────────────────────────────────────────────────────────────────────────
  function route() {
    var tail = location.pathname.indexOf(ROOT) === 0 ? location.pathname.slice(ROOT.length) : "";
    var parts = tail.split("/").filter(Boolean).map(function (p) {
      try { return decodeURIComponent(p); } catch (e) { return p; }
    });
    if (parts[0] === "sources") return { view: "sources" };
    if (parts[0] === "q") return { view: "find", q: parts[1] || "", app: parts[2] || "" };
    return { view: "find", q: "", app: "" };
  }
  function address(r) {
    if (r.view === "sources") return ROOT + "sources";
    if (!r.q) return ROOT;
    return ROOT + "q/" + encodeURIComponent(r.q) + (r.app ? "/" + encodeURIComponent(r.app) : "");
  }
  function go(r, push) {
    var url = address(r);
    if (url !== location.pathname) history[push ? "pushState" : "replaceState"](null, "", url);
    show(r);
  }

  // ── the service ──────────────────────────────────────────────────────────────────────────────────────────────
  async function api(path, opt) {
    var r = await fetch(ROOT + path, Object.assign({ credentials: "same-origin" }, opt || {})).catch(binaNoAnswer);
    var body = await r.json().catch(function () { return {}; });
    if (!r.ok || body.ok === false) {
      var e = new Error(body.detail || binaSaid(r.status));
      e.status = r.status;
      throw e;
    }
    return body.data;
  }

  // ── a result opens where it lives: the console's own address of it ──────────────────────────────────────────
  // Not framed (opened on its own host), or framed by a page that is not this screen's console: no console to open it
  // in, so no link — a referrer alone is whoever sent the visitor, and every result would point at that site
  // (azaria-group's siblingHref is the same rule).
  function consoleHref(link) {
    if (window.top === window) return "";
    try {
      if (window.top.location.origin === location.origin) return window.top.location.pathname + link;
    } catch (e) { /* another origin frames us: the link's door, on another DGO's console */ }
    var anc = location.ancestorOrigins, top = anc && anc.length ? anc[anc.length - 1] : "", host = "";
    try { top = top || new URL(document.referrer).origin; host = new URL(top).hostname; } catch (e) { return ""; }
    // that console frames this screen on a host of its own UNDER its own: `search.<DGO>.<console host>`
    return host && location.hostname.slice(-(host.length + 1)) === "." + host ? top + "/" + link : "";
  }
  function opener(link) {
    return function (ev) {
      try {
        if (window.top !== window && window.top.location.origin === location.origin) {
          ev.preventDefault();
          window.top.location.hash = link.slice(1);
        }
      } catch (e) { /* the anchor's own target=_top does it */ }
    };
  }

  // ── what was found ───────────────────────────────────────────────────────────────────────────────────────────
  var FINAL = { "ך": "כ", "ם": "מ", "ן": "נ", "ף": "פ", "ץ": "צ" };
  var BASE = { "כ": "[כך]", "מ": "[מם]", "נ": "[נן]", "פ": "[פף]", "צ": "[צץ]" };
  function pattern(q) {
    // each word of the query, its letters final-or-not and marks between them — what the service matched, roughly
    var words = (q || "").replace(/[\u0591-\u05C7׳״'"`]/g, "").split(/[^\p{L}\p{N}]+/u).filter(function (w) {
      return w.length > 1;
    });
    if (!words.length) return null;
    var alt = [];
    words.forEach(function (w) {
      // the word as written, and without one and two prefix letters while four stay — the forms hebrew.py matches
      w = w.toLowerCase();
      var forms = [w];
      for (var i = 0; i < 2 && w.length > 4 && "והבכלמש".indexOf(w[0]) >= 0; i++) { w = w.slice(1); forms.push(w); }
      forms.forEach(function (f) {
        alt.push(Array.from(f).map(function (ch) {
          ch = FINAL[ch] || ch;
          return (BASE[ch] || ch.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")) + "[\u0591-\u05C7׳״'\"`]*";
        }).join(""));
      });
    });
    return new RegExp("(" + alt.join("|") + ")", "giu");
  }
  function marked(el, text, re) {
    if (!re || !text) { el.textContent = text || ""; return el; }
    var last = 0, m;
    re.lastIndex = 0;
    while ((m = re.exec(text)) !== null) {
      if (m.index > last) el.appendChild(document.createTextNode(text.slice(last, m.index)));
      var mk = document.createElement("mark");
      mk.textContent = m[0];
      el.appendChild(mk);
      last = m.index + m[0].length;
      if (!m[0].length) re.lastIndex++;
    }
    if (last < text.length) el.appendChild(document.createTextNode(text.slice(last)));
    return el;
  }
  function when(at) {
    if (!at) return "";
    var d = new Date(at);
    if (isNaN(d)) return "";
    return d.toLocaleDateString(lang() === "en" ? "en-GB" : "he-IL", { day: "numeric", month: "short", year: "numeric" });
  }
  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  }

  function drawChips(data) {
    chips.textContent = "";
    var apps = Object.keys(data.by_app || {}).sort(function (a, b) { return data.by_app[b] - data.by_app[a]; });
    if (!apps.length) return;
    var capped = data.capped || [];
    var plus = function (n, cut) { return String(n) + (cut ? "+" : ""); };   // a count that stopped at its cap
    var all = el("button", "srch-chip", Lx("הכול", "All"));
    all.type = "button";
    all.appendChild(el("b", "", plus(data.total, capped.length)));
    all.setAttribute("aria-pressed", state.app ? "false" : "true");
    all.onclick = function () { go({ view: "find", q: state.q, app: "" }, true); };
    chips.appendChild(all);
    apps.forEach(function (a) {
      var c = el("button", "srch-chip", named((data.apps || {})[a]) || a);
      c.type = "button";
      c.appendChild(el("b", "", plus(data.by_app[a], capped.indexOf(a) >= 0)));
      c.setAttribute("aria-pressed", state.app === a ? "true" : "false");
      c.onclick = function () { go({ view: "find", q: state.q, app: state.app === a ? "" : a }, true); };
      chips.appendChild(c);
    });
  }

  function drawHits(data, append) {
    if (!append) list.textContent = "";
    var re = pattern(state.q);
    (data.results || []).forEach(function (r) {
      var li = el("li", "srch-hit");
      var a = el("a");
      var href = r.link ? consoleHref(r.link) : "";
      if (href) {
        a.href = href;
        a.target = "_top";
        a.onclick = opener(r.link);
      }
      a.appendChild(marked(el("div", "t"), r.title, re));
      if (r.snippet) a.appendChild(marked(el("div", "s"), r.snippet, re));
      var m = el("div", "m");
      m.appendChild(el("span", "app", named(r.source_title) || r.app));
      if (r.at) m.appendChild(el("span", "", when(r.at)));
      a.appendChild(m);
      li.appendChild(a);
      list.appendChild(li);
    });
  }

  async function find(append) {
    var seq = ++state.seq;
    if (!append) state.offset = 0;
    said.className = "srch-said";
    if (state.q.trim().length < 2) {
      list.textContent = ""; chips.textContent = ""; more.hidden = true;
      said.textContent = state.viewer ? Lx("אפשר לחפש בכל היישומים בבת אחת: מילה אחת, שתיים, או מספר.",
        "Search every app at once: a word, two, or a number.") : "";
      return;
    }
    try {
      var qs = "api/search?q=" + encodeURIComponent(state.q) + (state.app ? "&app=" + encodeURIComponent(state.app) : "")
        + "&limit=20&offset=" + state.offset;
      var data = await api(qs);
      if (seq !== state.seq) return;                       // a newer search is already on its way
      drawChips(data);
      drawHits(data, append);
      var shown = list.children.length;
      var total = state.app ? (data.by_app || {})[state.app] || 0 : data.total;
      var cut = (data.capped || []).length && (!state.app || (data.capped || []).indexOf(state.app) >= 0) ? "+" : "";
      more.hidden = !(data.results || []).length || shown >= total;
      said.textContent = total
        ? Lx((total === 1 && !cut ? "נמצאה תוצאה אחת" : "נמצאו " + num(total) + cut) + " · " + data.took_ms + " ms",
             (total === 1 && !cut ? "1 result" : num(total) + cut + " found") + " · " + data.took_ms + " ms")
        : Lx("לא נמצא דבר עבור «" + state.q + "»", "Nothing found for “" + state.q + "”");
    } catch (e) {
      if (seq !== state.seq) return;
      said.className = "srch-said bad";
      said.textContent = e.message;
    }
  }

  // ── the sources ──────────────────────────────────────────────────────────────────────────────────────────────
  // ONE IS SAID AS ONE (G89, mailview's rule): a count of one is its own words, any other the number and the plural
  function num(n) { return Number(n).toLocaleString(lang() === "he" ? "he-IL" : "en-US"); }
  function one(n, single, many) { return Number(n) === 1 ? single : num(n) + " " + many; }
  function ago(t) {
    if (!t) return Lx("עוד לא נקרא", "not read yet");
    var s = Math.max(0, Math.round(Date.now() / 1000 - t)), m = Math.round(s / 60), h = Math.round(s / 3600);
    if (s < 90) return Lx("לפני " + one(s, "שנייה", "שניות"), one(s, "1 second", "seconds") + " ago");
    if (s < 5400) return Lx("לפני " + one(m, "דקה", "דקות"), one(m, "1 minute", "minutes") + " ago");
    return Lx("לפני " + one(h, "שעה", "שעות"), one(h, "1 hour", "hours") + " ago");
  }
  async function sources() {
    var box = $("source-list"), prob = $("problems");
    box.textContent = "";
    try {
      var d = await api("api/sources");
      state.viewer = d.viewer;
      (d.sources || []).forEach(function (s) {
        var li = el("li", "srch-src");
        // the app by its name, never its id («calendar · יומן» read as noise on his phone); once when they are one word
        var app = named(s.app_title) || s.app, own = named(s.title);
        li.appendChild(el("span", "n", own && own !== app ? app + " · " + own : app));
        li.appendChild(el("span", "c", s.rows == null ? "—"
          : Lx(one(s.rows, "רשומה אחת", "רשומות"), one(s.rows, "1 record", "records"))));
        var w = el("span", "w" + (s.error ? " bad" : s.reading ? " live" : ""),
          s.reading ? Lx("נקרא עכשיו", "being read now")
            : s.error ? Lx("הקריאה האחרונה לא הצליחה: ", "The last read failed: ") + s.error
              + " · " + Lx("השורות הקודמות נשמרו", "the earlier rows are kept")
              : Lx("נקרא ", "read ") + ago(s.last_ok) + " · "
                + Lx("כל " + one(Math.round(s.every / 60), "דקה", "דקות"),
                     "every " + one(Math.round(s.every / 60), "minute", "minutes"))
              + " · " + (s.audience === "office" ? Lx("כל מי שבלשכה", "everyone in the DGO")
                : s.audience === "admins" ? Lx("מנהלים", "admins") : Lx("כל אחד את שלו", "each their own")));
        li.appendChild(w);
        box.appendChild(li);
      });
      prob.className = "srch-said" + ((d.problems || []).length ? " bad" : "");
      prob.textContent = (d.problems || []).join(" · ") ||
        Lx(one(d.rows, "רשומה אחת", "רשומות") + " באינדקס, "
             + ((d.sources || []).length === 1 ? "ממקור אחד" : "מ־" + one((d.sources || []).length, "", "מקורות")),
           one(d.rows, "1 record", "records") + " in the index, from "
             + one((d.sources || []).length, "1 source", "sources"));
    } catch (e) {
      prob.className = "srch-said bad";
      prob.textContent = e.message;
    }
  }

  function show(r) {
    var find_ = r.view !== "sources";
    $("find").hidden = !find_;
    $("sources").hidden = find_;
    $("to-sources").setAttribute("aria-current", find_ ? "false" : "page");
    $("to-sources").href = find_ ? ROOT + "sources" : ROOT;
    $("to-sources").textContent = find_ ? Lx("המקורות", "Sources") : Lx("חזרה לחיפוש", "Back to search");
    if (!find_) return sources();
    state.app = r.app || "";
    if (input.value !== r.q) input.value = r.q || "";
    state.q = r.q || "";
    find(false);
  }

  input.addEventListener("input", function () {
    clearTimeout(state.timer);
    state.timer = setTimeout(function () { go({ view: "find", q: input.value.trim(), app: state.app }, false); }, 180);
  });
  $("form").addEventListener("submit", function (ev) {
    ev.preventDefault();
    clearTimeout(state.timer);
    go({ view: "find", q: input.value.trim(), app: state.app }, true);
    input.blur();
  });
  $("to-sources").addEventListener("click", function (ev) {
    ev.preventDefault();
    go(route().view === "sources" ? { view: "find", q: state.q, app: state.app } : { view: "sources" }, true);
  });
  more.addEventListener("click", function () { state.offset += 20; find(true); });
  window.addEventListener("popstate", function () { show(route()); });

  // who is asking, once: the empty screen says what it can do only to someone it can do it for
  api("api/sources").then(function (d) { state.viewer = d.viewer; if (!state.q) find(false); })
    .catch(function (e) { said.className = "srch-said bad"; said.textContent = e.message; });
  show(route());
  // the box takes the keys where there is a mouse; on a phone the keyboard would cover half the screen unasked, and
  // the `autofocus` attribute is refused in another origin's frame, logged as an error (the hub's tile, measured)
  if (window.matchMedia && window.matchMedia("(pointer: fine)").matches) {
    try { input.focus({ preventScroll: true }); } catch (e) { /* a frame that may not take the focus: no matter */ }
  }
})();
