/* ═══════════════════════════════════════════════════════════════════════════
   bina-nav.js — the SIDE MENU as a component: an app DECLARES its menu, this file builds it.

   The menu is the one surface every screen in the office shares, and the one every screen used
   to re-invent: a rail that only worked above 900px, a "more" that was a different word in
   every app, a list that pushed a footer off the bottom, a search box that lived at the top of
   the page and disappeared on a phone. bina-ds (the DeepSeek Harness) was the one that got it
   right, so this is its structure, stated once, as DATA — the same doctrine as `bina-table`:

       BinaNav.mount(el, {
         id:       'mail',                                  // remembers the rail, names the aria
         brand:    { name:'מייל', sub:'bina', avatar:'M', href:'#/' },
         primary:  { label:'הודעה חדשה', icon:'edit', href:'#/new' },   // ONE flat action
         search:   { placeholder:'חיפוש…', onInput: fn },   // the page keeps no search box
         sections: [
           { title:'תיבות', icon:'inbox',
             actions:[{ icon:'plus', label:'תיקייה חדשה', onClick: fn }],   // ≤2
             items:[{ id:'inbox', label:'נכנס', icon:'inbox', meta:'12', badge:'3', href:'#/' }],
             showMore: 6 },                                 // Priority+: the rest behind one row
         ],
         footer:   { text:'מחובר/ת · mail' },
       });

   An item is `{id, label, icon, meta, badge, href, onClick, title, disabled, active}`. Give it `href`
   and the row is an <a>; give it `onClick` and it is a <button>; give it both and the handler
   runs first. `meta` is the second column (a count, a size, a time — tabular), `badge` is the
   tinted pill in the trailing slot.

   WHAT THE COMPONENT OWNS (so no app owns it again): the row's geometry, its hover and active
   tint, the rail, the drawer, the scrim, the collapse memory, the search box, Priority+ and the
   pinned footer. What the APP owns: the DATA above, and its own grid — `.bnv-host` + `.appgrid`
   (see the header of bina-nav.css), which is what makes the rail and the drawer happen by
   container width instead of by a media query per app.

   BACKWARD COMPATIBLE, on purpose. `mount(el)` with no config still builds the menu from the
   sections a page marked up (`<section data-nav="חשבונות" data-nav-icon="users">`), and
   `mount(el, {items, onPick})` still builds a flat list — both are what the apps converted
   first used, and neither should break because this file grew.

   The rows are the shared component's classes (.bnv-item / .bnv-ic / .bnv-label / .bnv-meta /
   .bnv-tail), so this file never sets a size, a colour or a hover state — `bina-nav.css` owns
   all of that, and the two files are copied together (gate G27,
   `python3 scripts/refactor/theme-token-lint.py --fix`).

   WHY A COPY AND NOT A SHARED FILE. An app has to stay independently installable — it cannot
   fetch a script from another container. So every app carries this block verbatim and the gate
   fails the build when a copy stops matching.
   ═══════════════════════════════════════════════════════════════════════════ */
/* @bina-nav-js:start */
var BinaNav = (function () {
  "use strict";

  // The office's language (context/dgo/platform-language.md): the page's `L` when it carries bina-lang.js,
  // the Hebrew when it does not — so a page that has not loaded the runtime yet reads exactly as before.
  function L(he, en) { try { return typeof window.L === "function" ? window.L(he, en) : he; } catch (e) { return he; } }

  // Feather glyphs, one path each — the same vocabulary the hand-written menus use, so a
  // section row and a route row are the same object to a reader. Anything unknown falls
  // back to a neutral dot rather than a missing glyph.
  var ICONS = {
    home: "M3 10.5 12 3l9 7.5V21a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z",
    users: "M17 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9.5 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
    user: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8",
    file: "M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7zM14 2v4a2 2 0 0 0 2 2h4",
    files: "M14 2H7a2 2 0 0 0-2 2v13M17 6H10a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h9a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2z",
    folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    server: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
    activity: "M3 12h4l2-5 4 10 2-5h6",
    bell: "M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0",
    database: "M12 8c4.4 0 8-1.3 8-3s-3.6-3-8-3-8 1.3-8 3 3.6 3 8 3zM4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
    git: "M6 3v12M18 9v12M6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 3a3 3 0 1 0 0 6 3 3 0 0 0 0-6",
    repo: "M4 4h16v13H4zM4 9h16M9 4v5M4 17h10l2 3h4",
    monitor: "M3 4h18v12H3zM8 20h8M12 16v4",
    key: "M7.5 15.5a5.5 5.5 0 1 0 0-11 5.5 5.5 0 0 0 0 11zM21 2l-9.6 9.6M15.5 7.5l3 3L22 7l-3-3",
    lock: "M5 11h14v10H5zM8 11V7a4 4 0 0 1 8 0v4",
    gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8a2 2 0 1 1-2.8 2.8A1.7 1.7 0 0 0 14 21a2 2 0 1 1-4 0 1.7 1.7 0 0 0-2.9-1.2a2 2 0 1 1-2.8-2.8A1.7 1.7 0 0 0 3 14a2 2 0 1 1 0-4 1.7 1.7 0 0 0 1.2-2.9a2 2 0 1 1 2.8-2.8A1.7 1.7 0 0 0 10 3a2 2 0 1 1 4 0 1.7 1.7 0 0 0 2.9 1.2a2 2 0 1 1 2.8 2.8A1.7 1.7 0 0 0 21 10a2 2 0 1 1 0 4",
    search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.35-4.35",
    plus: "M12 5v14M5 12h14",
    edit: "M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z",
    mail: "M3 5h18v14H3zM3 7l9 6 9-6",
    send: "M22 2 11 13M22 2l-7 20-4-9-9-4z",
    inbox: "M3 12h5l2 3h4l2-3h5M3 12V6a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v6v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    archive: "M3 4h18v4H3zM5 8v12h14V8M10 12h4",
    trash: "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v6M14 11v6",
    star: "M12 3l2.9 6 6.1.9-4.5 4.3 1.1 6-5.6-3-5.6 3 1.1-6L3 11.9 9.1 9z",
    tag: "M20.6 13.4 12 22l-9-9V3h10zM7.5 7.5h.01",
    clock: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 7v5l3 2",
    chevron: "M6 9l6 6 6-6",
    "chevron-end": "M9 6l6 6-6 6",
    menu: "M4 6h16M4 12h16M4 18h16",
    x: "M6 6l12 12M18 6 6 18",
    image: "M3 5h18v14H3zM8.5 11a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3M21 16l-5-5-9 8",
    id: "M3 5h18v14H3zM7 9h4M7 13h6M15 10a2 2 0 1 0 4 0 2 2 0 0 0-4 0M14 16c.5-1.5 5.5-1.5 6 0",
    text: "M4 7V4h16v3M9 20h6M12 4v16",
    share: "M18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6M6 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6M18 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6M8.6 13.5l6.8 4M15.4 6.5l-6.8 4",
    layers: "M12 2 2 7l10 5 10-5-10-5zM2 17l10 5 10-5M2 12l10 5 10-5",
    list: "M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01",
    grid: "M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z",
    chart: "M4 20V10M10 20V4M16 20v-7M22 20H2",
    filter: "M3 5h18l-7 8v6l-4 2v-8z",
    globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3 12h18M12 3c2.5 2.6 2.5 15.4 0 18-2.5-2.6-2.5-15.4 0-18z",
    cloud: "M18 17H7A4 4 0 0 1 7 9a5.5 5.5 0 0 1 10.6 1.5A3.5 3.5 0 0 1 18 17z",
    download: "M12 3v12M7 11l5 5 5-5M4 21h16",
    upload: "M12 21V9M7 13l5-5 5 5M4 4h16",
    refresh: "M21 12a9 9 0 1 1-3-6.7M21 4v4h-4",
    play: "M6 4l14 8-14 8z",
    film: "M3 4h18v16H3zM8 4v16M16 4v16M3 9h5M3 15h5M16 9h5M16 15h5",
    server2: "M5 3h14v7H5zM5 14h14v7H5zM9 6h.01M9 17h.01",
    // States and verbs a screen would otherwise reach for an emoji or a text glyph to say.
    check: "M20 6 9 17l-5-5",
    info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 16v-4M12 8h.01",
    alert: "M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0zM12 9v4M12 17h.01",
    error: "M7.86 2h8.28L22 7.86v8.28L16.14 22H7.86L2 16.14V7.86zM12 8v4M12 16h.01",
    chat: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z",
    box: "M21 8v8a2 2 0 0 1-1 1.73l-7 4a2 2 0 0 1-2 0l-7-4A2 2 0 0 1 3 16V8a2 2 0 0 1 1-1.73l7-4a2 2 0 0 1 2 0l7 4A2 2 0 0 1 21 8zM3.3 7 12 12l8.7-5M12 22V12",
    dot: "M12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2"
  };

  var LABELS = { more: L("הצג עוד", "Show more"), less: L("הצג פחות", "Show less"),
                 open: L("פתיחת התפריט", "Open the menu"), close: L("סגירת התפריט", "Close the menu"),
                 rail: L("התפריט: מלא, או פס של סמלים", "The menu: full, or a strip of icons") };

  // Every mounted menu, by `id` — so a toggle anywhere in the document can name the one it opens.
  var NAVS = {};

  function svg(name) {
    if (!name) return "";
    if (name.charAt(0) === "<") return name;            // a caller may pass its own <svg>…</svg>
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
      + 'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'
      + (ICONS[name] || ICONS.dot) + '"/></svg>';
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function el(tag, cls, html) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html != null) n.innerHTML = html;
    return n;
  }

  /** The veil under the open drawer lies in the menu's own container, not on the page's body. Before Chromium 129 (and
   *  a phone's WebView is often older) `container-type` made a stacking context of that container, so a veil on the body
   *  lay OVER the menu: it was grey, and a touch on a row only shut it — the app store could not be reached. */
  function veil(scrim, menu) {
    var home = (typeof menu.closest === "function" && menu.closest(".bnv-host")) || document.body || document.documentElement;
    if (scrim.parentElement !== home) home.appendChild(scrim);
    return scrim;
  }

  /** …and both are on the window. The same engines lay `position:fixed` out from that container, so on a page that is
   *  scrolled the menu opened above the window, out of sight. Where that is so, it is put back by what it is off. */
  function onWindow(menu, scrim) {
    [menu, scrim].forEach(function (part) {
      if (!part || !part.style || typeof part.getBoundingClientRect !== "function") return;
      part.style.top = part.style.bottom = part.style.height = "";
      if (!part.classList.contains("is-open")) return;
      var off = part.getBoundingClientRect().top;
      if (!off || typeof window === "undefined") return;
      part.style.top = -off + "px"; part.style.bottom = "auto"; part.style.height = window.innerHeight + "px";
    });
  }

  /** A line of the brand row. It is one line, cut where it does not fit — and it reads the way its own
   *  first letter does (`dir=auto`), so an address («office@…») loses its END. In the menu's own
   *  right-to-left box it lost its beginning: «…olutions.co.il · Gmail». The stylesheet keeps the line
   *  on the menu's side whichever way it reads. */
  function brandLine(tag) {
    var n = el(tag);
    n.setAttribute("dir", "auto");
    return n;
  }

  /** Is a part of the menu on the screen? A rail takes parts away in the stylesheet — the brand's text,
   *  the search's field — and what a press does there depends on which. */
  function shown(n) {
    return !!n && (typeof n.getClientRects !== "function" || n.getClientRects().length > 0);
  }

  /** A search box: its magnifier and its field. The magnifier is a BUTTON — it puts the keyboard in the
   *  field. In a rail the field is gone and the box is the magnifier alone: there a press opens the
   *  menu over the page (`reach`) and lands in the field. A rail used to have no search at all. */
  function searchBox(placeholder, value, reach) {
    var box = el("div", "bnv-search");
    var go = el("button", null, svg("search"));
    go.type = "button";
    go.title = placeholder;
    go.setAttribute("aria-label", placeholder);
    var input = el("input");
    input.type = "search";
    input.placeholder = placeholder;
    input.setAttribute("aria-label", placeholder);
    if (value) input.value = value;
    box.appendChild(go);
    box.appendChild(input);
    box.addEventListener("click", function (ev) {
      if (ev.target === input) return;
      if (!shown(input)) reach();
      input.focus({ preventScroll: true });       // (the menu may still be sliding in: the page must not chase the field)
    });
    return { box: box, input: input };
  }

  /** The element the page actually scrolls inside — the nearest scroller, or none (the window). */
  function scrollerOf(node) {
    for (var n = node && node.parentElement; n; n = n.parentElement) {
      var cs = getComputedStyle(n);
      if (/(auto|scroll)/.test(cs.overflowY) && n.scrollHeight > n.clientHeight) return n;
    }
    return null;
  }

  /* ── a row ────────────────────────────────────────────────────────────────── */
  /* The trailing slot is built as NODES, never as a string: the badge is what changes while a
     person is looking at it (`setBadge`), so it has to be an element this file can find again. */
  function tailNode(spec) {
    var has = (spec.badge !== undefined && spec.badge !== null && spec.badge !== "") || spec.tail;
    if (!has) return null;
    var tail = el("span", "bnv-tail");
    if (spec.badge !== undefined && spec.badge !== null && spec.badge !== "") {
      var badge = el("span", "bnv-badge");
      badge.setAttribute("data-bnv-badge", "");
      badge.textContent = spec.badge;
      tail.appendChild(badge);
    }
    if (spec.tail) {
      if (typeof spec.tail === "string" && spec.tail.charAt(0) === "<") tail.innerHTML += spec.tail;
      else { var t = el("span"); t.textContent = spec.tail; tail.appendChild(t); }
    }
    return tail;
  }

  function row(spec, ctx) {
    var node = el(spec.href ? "a" : "button", "bnv-item");
    if (spec.href) node.setAttribute("href", spec.href); else node.setAttribute("type", "button");
    if (spec.id !== undefined && spec.id !== null) node.setAttribute("data-bnv-id", spec.id);
    node.title = spec.title || spec.label || "";
    node.appendChild(el("span", "bnv-ic", svg(spec.icon)));
    var label = el("span", "bnv-label");
    label.textContent = spec.label == null ? "" : spec.label;
    node.appendChild(label);
    if (spec.meta !== undefined && spec.meta !== null && spec.meta !== "") {
      var meta = el("span", "bnv-meta");
      meta.textContent = spec.meta;
      node.appendChild(meta);
    }
    var tail = tailNode(spec);
    if (tail) node.appendChild(tail);
    /* `active` is how a menu with MORE THAN ONE choice says where it stands: notifications picks a
       level AND a read state AND a source, so `setActive()` (one row in the whole menu) cannot
       express it. Re-rendering the section carries the marks with it. */
    if (spec.active) node.classList.add("is-active");
    if (spec.disabled) { node.setAttribute("aria-disabled", "true"); node.setAttribute("tabindex", "-1"); }
    node.addEventListener("click", function (ev) {
      if (spec.disabled) { ev.preventDefault(); return; }
      if (spec.onClick) spec.onClick(ev, spec);
      if (ctx.onPick) ctx.onPick(spec.id, spec);
      if (!spec.keepOpen) ctx.closeDrawer();
    });
    return node;
  }

  /* ── a group: header (title · ≤2 actions · search), rows, Priority+ ───────── */
  function group(spec, ctx) {
    var g = el("div", "bnv-group");
    if (spec.id) g.setAttribute("data-bnv-group", spec.id);
    var rows = [];
    var state = { el: g, rows: rows, section: spec, spec: spec };

    var actions = (spec.actions || []).slice(0, 2);
    if (spec.title || actions.length || spec.search) {
      var head = el("div", "bnv-ghead");
      var gtitle = el("span", "bnv-gtitle");
      gtitle.textContent = spec.title == null ? "" : spec.title;
      head.appendChild(gtitle);
      actions.forEach(function (a) {
        var node = el(a.href ? "a" : "button", "bnv-act", svg(a.icon));
        if (a.href) node.setAttribute("href", a.href); else node.setAttribute("type", "button");
        node.title = a.label || a.title || ""; node.setAttribute("aria-label", a.label || a.title || "");
        node.addEventListener("click", function (ev) { if (a.onClick) a.onClick(ev, a); });
        head.appendChild(node);
      });
      if (spec.search) {
        var toggle = el("button", "bnv-act", svg("search"));
        toggle.type = "button";
        toggle.title = (spec.search.placeholder || L("חיפוש", "Search"));
        toggle.setAttribute("aria-label", toggle.title);
        toggle.setAttribute("aria-expanded", spec.search.always ? "true" : "false");
        head.appendChild(toggle);
        g.appendChild(head);

        var sb = searchBox(spec.search.placeholder || L("חיפוש", "Search"), spec.search.value, ctx.openMenu);
        var box = sb.box, input = sb.input;
        if (!spec.search.always) box.hidden = true;
        g.appendChild(box);
        state.input = input; state.box = box; state.toggle = toggle;

        toggle.addEventListener("click", function () {
          box.hidden = !box.hidden;
          toggle.setAttribute("aria-expanded", box.hidden ? "false" : "true");
          if (!box.hidden) input.focus();
          else { input.value = ""; filter(state, ""); }
        });
        var onInput = function () {
          var q = input.value;
          if (spec.search.filter !== false) filter(state, q);
          if (spec.search.onInput) spec.search.onInput(q, spec);
        };
        input.addEventListener("input", onInput);
        input.addEventListener("keydown", function (ev) {
          if (ev.key === "Escape" && input.value) { input.value = ""; onInput(); }
          ev.stopPropagation();
        });
      } else {
        g.appendChild(head);
      }
    }

    var list = el("div", "bnv-list");
    var items = spec.items || [];
    var limit = spec.showMore === true ? 8 : (typeof spec.showMore === "number" ? spec.showMore : 0);
    var head_items = limit > 0 && items.length > limit ? items.slice(0, limit) : items;
    var rest_items = limit > 0 && items.length > limit ? items.slice(limit) : [];
    head_items.forEach(function (it) { var r = row(it, ctx); rows.push(r); list.appendChild(r); });
    g.appendChild(list);

    if (rest_items.length) {
      var rest = el("div", "bnv-rest");
      rest_items.forEach(function (it) { var r = row(it, ctx); rows.push(r); rest.appendChild(r); });
      g.appendChild(rest);
      state.rest = rest;
      var more = el("button", "bnv-more");
      more.type = "button";
      var setMore = function (open) {
        rest.classList.toggle("is-open", open);
        more.textContent = open ? ctx.labels.less : ctx.labels.more + " (" + rest_items.length + ")";
      };
      setMore(false);
      more.addEventListener("click", function () { setMore(!rest.classList.contains("is-open")); });
      g.appendChild(more);
    }
    return state;
  }

  /** Client-side filtering: the label and the meta column are what a person reads. */
  function filter(state, q) {
    q = (q || "").trim().toLowerCase();
    var shown = 0;
    state.rows.forEach(function (r) {
      var on = !q || r.textContent.toLowerCase().indexOf(q) >= 0;
      r.hidden = !on;
      if (on) shown++;
    });
    if (q && !shown && !state.empty) {
      state.empty = el("div", "bnv-empty");
      state.empty.textContent = L("לא נמצאו פריטים", "No items found");
      state.el.appendChild(state.empty);
    } else if (state.empty) {
      state.empty.hidden = !!shown || !q;
    }
  }

  /* ── the way in ───────────────────────────────────────────────────────────────
     The component's own 48px button for the menu over the page: on `body`, in the corner a phone leaves
     free, and shown (`html.bnv-float` + the stylesheet's compact window) while NONE of the page's own
     `[data-nav-toggle]` is on the screen. A page that placed none always had it (sites, domains and drive
     had no way into their menu on a phone, 2026-10-12). A page that placed its own in a bar it hides on
     some screens had nothing there: mail's ☰ is in its top bar, a phone hides that bar on a message, on the
     settings and on the tag rules (19880d330), and off its list the menu — «נשלח», the settings — could not
     be opened at all (measured on vps1 2026-11-21 at 390×844, DGO-2170). So every page gets the button, and
     it looks again whenever the page may have changed what it shows: the page's own comes back and this one
     goes, so the two are never on the screen together. While a modal dialog stands over the page it goes too:
     it sits above that dialog's backdrop (mail's is at z-index 40, this at 56), and a menu opened beside a
     dialog is no way anywhere. One per document, whichever menu made it. Its press is the menu's that holds the
     page now: a MOUNTED menu's over a static one's (`adoptOne` runs first on a page whose menu is in its markup and
     is mounted later — computers), and a later mount of the same element over the earlier one (computers mounts
     its side again as its data changes) — with the stale press the button raised a scrim no close would lower. */
  var floating = null, floatPress = null, floatOwner = null;
  /** On the screen, as a person sees it: a box (`shown`), and not made invisible — a closed drawer is often
   *  `visibility:hidden` (app-management's). Not «inside the window»: a bar scrolled away is still the page's,
   *  and nothing here is asked again on a scroll. */
  function onScreen(n, doc) {
    if (!shown(n)) return false;
    try {
      var view = (doc && doc.defaultView) || (typeof window !== "undefined" ? window : null);
      var cs = view && typeof view.getComputedStyle === "function" ? view.getComputedStyle(n) : null;
      if (cs && (cs.visibility === "hidden" || cs.opacity === "0")) return false;
    } catch (e) { /* what cannot be asked is taken as shown */ }
    return true;
  }
  /** `owner`: the element a mounted menu was given, or nothing for a static one. */
  function wayIn(doc, press, owner) {
    if (press && (!floatPress || (owner && (!floatOwner || floatOwner === owner)))) { floatPress = press; floatOwner = owner || null; }
    if (floating) return floating;
    var b = el("button", "bnv-burger is-float");
    b.type = "button";
    b.setAttribute("data-nav-toggle", "menu");
    b.setAttribute("data-bnv-bound", "1");             // its one press is the one below: no `bindToggles` takes it
    b.setAttribute("aria-label", LABELS.open);
    b.setAttribute("aria-expanded", "false");
    b.innerHTML = svg("menu");
    b.addEventListener("click", function (ev) {
      if (ev && ev.preventDefault) ev.preventDefault();
      if (floatPress) b.setAttribute("aria-expanded", String(!!floatPress()));
    });
    (doc.body || doc.documentElement).appendChild(b);
    floating = b;
    var html = doc.documentElement;
    if (!html || !html.classList) return b;
    var anyOnScreen = function (sel) {
      var ns = doc.querySelectorAll(sel);
      for (var i = 0; i < ns.length; i++) if (ns[i] !== b && onScreen(ns[i], doc)) return true;
      return false;
    };
    var queued = false;
    var look = function () {
      queued = false;
      try { html.classList.toggle("bnv-float", !anyOnScreen("[data-nav-toggle]") && !anyOnScreen('[aria-modal="true"]')); }
      catch (e) { /* the last answer stands */ }
    };
    var later = function () {
      if (queued) return;
      queued = true;
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(look); else setTimeout(look, 0);
    };
    look();
    try {
      // what a page changes to hide a bar: a class, `hidden`, a style, the screen it names on `body` — or the window
      if (typeof MutationObserver === "function" && doc.body) {
        new MutationObserver(later).observe(doc.body, { subtree: true, childList: true, attributes: true,
          attributeFilter: ["class", "hidden", "style", "data-screen"] });
      }
      if (typeof window !== "undefined" && window && typeof window.addEventListener === "function") {
        window.addEventListener("resize", later);
        window.addEventListener("load", later);
      }
    } catch (e) { /* no watcher: the button keeps the first look's answer */ }
    return b;
  }

  /* ── the mounted menu ─────────────────────────────────────────────────────── */
  function build(root, cfg) {
    var ctx = {
      labels: { more: cfg.labels && cfg.labels.more || LABELS.more, less: cfg.labels && cfg.labels.less || LABELS.less,
                rail: cfg.labels && cfg.labels.rail || LABELS.rail },
      onPick: cfg.onPick || null,
      closeDrawer: function () { if (root.classList.contains("is-open")) api.close(); },
      openMenu: function () { api.open(); }
    };
    var states = [];
    var rowsById = {};
    var headName = null, headSub = null, headAvatar = null;   // setBrand() writes these
    var navSearch = null;                                      // setSearch() writes this

    // 1. the brand row — square avatar, name, one line of context, the collapse control
    if (cfg.brand) {
      var head = el("div", "bnv-head");
      var av = cfg.brand.href ? el("a", "bnv-avatar") : el("span", "bnv-avatar");
      if (cfg.brand.href) av.setAttribute("href", cfg.brand.href);
      if (cfg.brand.image) av.innerHTML = '<img src="' + esc(cfg.brand.image) + '" alt="">';
      else av.textContent = cfg.brand.avatar || (cfg.brand.name || "?").charAt(0);
      head.appendChild(av);
      var text = el("div", "bnv-head-text");
      headName = brandLine("b");
      headName.textContent = cfg.brand.name || "";
      text.appendChild(headName);
      if (cfg.brand.sub) {
        headSub = brandLine("small");
        headSub.textContent = cfg.brand.sub;
        text.appendChild(headSub);
      }
      headAvatar = av;
      head.appendChild(text);
      if (cfg.collapse !== false) {
        var cbtn = el("button", "bnv-collapse", svg("chevron-end"));
        cbtn.type = "button";
        cbtn.title = ctx.labels.rail;
        cbtn.setAttribute("aria-label", ctx.labels.rail);
        /* ONE control, and what it does is what the menu is not. An opened menu folds back. The whole
           menu becomes a rail — a person's choice, remembered. A chosen rail is the whole menu again;
           and where the frame has no room for that (a rail by WIDTH), the menu opens over the page.
           It used to be hidden in a rail: one press of it, and there was nothing left to press. */
        cbtn.addEventListener("click", function () {
          if (api.isOpen()) { api.close(); return; }
          if (shown(headName)) { api.setRail(true); return; }
          if (root.classList.contains("is-rail")) api.setRail(false);
          if (!shown(headName)) api.open();
        });
        head.appendChild(cbtn);
      }
      if (cfg.brand.onClick) {
        av.style.cursor = "pointer";
        av.addEventListener("click", function (ev) { if (!cfg.brand.href) ev.preventDefault(); cfg.brand.onClick(ev); });
      }
      root.appendChild(head);
    }

    // 2. the ONE flat primary action
    if (cfg.primary) {
      var p = el(cfg.primary.href ? "a" : "button", "bnv-primary");
      if (cfg.primary.href) p.setAttribute("href", cfg.primary.href); else p.setAttribute("type", "button");
      p.title = cfg.primary.title || cfg.primary.label || "";
      p.appendChild(el("span", "bnv-ic", svg(cfg.primary.icon)));
      var plabel = el("span", "bnv-label");
      plabel.textContent = cfg.primary.label || "";
      p.appendChild(plabel);
      var ptail = tailNode(cfg.primary);
      if (ptail) p.appendChild(ptail);
      if (cfg.primary.disabled) { p.setAttribute("aria-disabled", "true"); p.setAttribute("tabindex", "-1"); }
      p.addEventListener("click", function (ev) {
        if (cfg.primary.disabled) { ev.preventDefault(); return; }
        if (cfg.primary.onClick) cfg.primary.onClick(ev);
        if (!cfg.primary.href) ev.preventDefault();
        ctx.closeDrawer();
      });
      root.appendChild(p);
    }

    // 3. the scrolling body
    var scroll = el("div", "bnv-scroll");
    root.appendChild(scroll);

    // a nav-level search: one box that filters every group, in the menu and not on the page
    if (cfg.search) {
      var nsb = searchBox(cfg.search.placeholder || L("חיפוש", "Search"), cfg.search.value, ctx.openMenu);
      var nbox = nsb.box, ninput = nsb.input;
      navSearch = ninput;
      scroll.appendChild(nbox);
      ninput.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape" && ninput.value) { ninput.value = ""; states.forEach(function (s) { filter(s, ""); }); }
        if (ev.key === "Escape") ev.stopPropagation();
      });
      /* `filter:false` is how an app says "this box searches the WORLD, not my menu": mail's search
         queries the mailbox, and hiding every menu row because a message did not match would be the
         menu answering a question nobody asked. */
      var filters = cfg.search.filter !== false;
      ninput.addEventListener("input", function () {
        var q = ninput.value;
        if (filters) states.forEach(function (s) { filter(s, q); });
        if (cfg.search.onInput) cfg.search.onInput(q);
      });
    }

    (cfg.sections || []).forEach(function (spec) {
      var st = group(spec, ctx);
      states.push(st);
      scroll.appendChild(st.el);
      st.rows.forEach(function (r) {
        var id = r.getAttribute("data-bnv-id");
        if (id !== null) rowsById[id] = r;
      });
    });

    // 4. the pinned footer
    if (cfg.footer) {
      var foot = el("div", "bnv-foot");
      (cfg.footer.items || []).forEach(function (it) { var r = row(it, ctx); foot.appendChild(r); });
      if (cfg.footer.text) { var ft = el("div", "bnv-foot-text"); ft.textContent = cfg.footer.text; foot.appendChild(ft); }
      /* `html` is the app's own block — a settings POPUP container, say — so it is not styled as
         the footer's small print, and it is never hidden by a rail: a rail still opens popups. */
      if (cfg.footer.html) foot.appendChild(el("div", "bnv-foot-extra", cfg.footer.html));
      root.appendChild(foot);
    }

    // 4b. THE FRAME AND THE WAY IN, owned here too — an adopter can no longer lose its menu.
    //   · The size classes are CONTAINER queries (`.bnv-host` + `.appgrid`), and an app that
    //     declares neither gets the desktop menu in every frame. Measured on the live office,
    //     2026-10-12: `sites` and `domains` drew a 56px rail **127px tall** with the rest of the
    //     menu nowhere, and `drive` parked its drawer off-canvas at x=404 of a 390px phone — three
    //     apps whose navigation a phone could not reach at all. So the menu marks the element it was
    //     given as the container, which is exactly what its own sizes answer.
    //   · The way in is the component's too (`wayIn`): its own 48px button in the corner a phone
    //     leaves free, shown in the compact frame whenever none of the page's `[data-nav-toggle]` is.
    function ownFrame() {
      // A frame that cannot be asked is not a frame to fail in: every step is guarded, and losing
      // the fallback button is the most a limited host can cost.
      try {
        var parent = root.parentElement;
        if (parent && parent.classList && typeof parent.closest === "function" && !parent.closest(".bnv-host")) {
          parent.classList.add("bnv-host");
        }
        if (typeof document.querySelector !== "function") return;
        wayIn(document, function () { api.toggle(); return api.isOpen(); }, root);
      } catch (e) { /* the menu still draws: the button is the only thing that can be missing */ }
    }

    // 5. the drawer: a scrim, the toggles, Escape — all owned here, none of it in the app
    var scrim = null;
    function ensureScrim() {
      if (scrim) return veil(scrim, root);
      scrim = el("button", "bnv-scrim");
      scrim.type = "button";
      scrim.setAttribute("aria-label", ctx.labels.less === LABELS.less ? LABELS.close : "close");
      scrim.addEventListener("click", function () { api.close(); });
      return veil(scrim, root);
    }
    if (document.body) ensureScrim();

    /* The page's half of the drawer: a button it marks `data-nav-toggle` opens and shuts the menu,
       and one it marks `data-nav-find` opens the menu ON its search. The page only places them (as
       `.bnv-burger`, which the stylesheet shows where the menu is a drawer); the drawing and the
       wiring are here — two screens had each written both for themselves, and three had no button
       at all, so on a phone their menu could not be opened. */
    function bindToggles() {
      [["data-nav-toggle", "menu", L("תפריט", "Menu"), function () { api.toggle(); }],
       ["data-nav-find", "search", L("חיפוש", "Search"), function () { api.open(); if (navSearch) navSearch.focus({ preventScroll: true }); }]
      ].forEach(function (kind) {
        var nodes = document.querySelectorAll("[" + kind[0] + "]");
        for (var i = 0; i < nodes.length; i++) {
          var t = nodes[i];
          if (t.getAttribute("data-bnv-bound") === "1") continue;
          t.setAttribute("data-bnv-bound", "1");
          if (kind[0] === "data-nav-toggle") t.setAttribute("aria-expanded", "false");
          if (!t.getAttribute("aria-label")) t.setAttribute("aria-label", t.getAttribute(kind[0]) || kind[2]);
          if (!String(t.innerHTML || "").trim()) t.innerHTML = svg(kind[1]);
          t.addEventListener("click", function (ev) { ev.preventDefault(); kind[3](); });
        }
      });
    }

    ownFrame();
    bindToggles();

    var api = {
      el: root,
      id: cfg.id || null,
      sections: states,
      /** Mark one row as the current place. */
      setActive: function (id) {
        Object.keys(rowsById).forEach(function (k) {
          var on = k === String(id);
          rowsById[k].classList.toggle("is-active", on);
          if (on) rowsById[k].setAttribute("aria-current", "page");
          else rowsById[k].removeAttribute("aria-current");
        });
        return api;
      },
      /** The badge in a row's trailing slot — a count that changes under the reader. */
      setBadge: function (id, value) {
        var r = rowsById[String(id)];
        if (!r) return api;
        var tail = r.querySelector(".bnv-tail");
        var badge = tail && tail.querySelector("[data-bnv-badge]");
        if (value === null || value === undefined || value === "") {
          if (badge) badge.remove();
          return api;
        }
        if (!tail) { tail = el("span", "bnv-tail"); r.appendChild(tail); }
        if (!badge) { badge = el("span", "bnv-badge"); badge.setAttribute("data-bnv-badge", ""); tail.appendChild(badge); }
        badge.textContent = value;
        return api;
      },
      /** The second column of a row. */
      setMeta: function (id, value) {
        var r = rowsById[String(id)];
        if (!r) return api;
        var meta = r.querySelector(".bnv-meta");
        if (!meta) { meta = el("span", "bnv-meta"); r.insertBefore(meta, r.querySelector(".bnv-tail")); }
        meta.textContent = value == null ? "" : value;
        meta.hidden = !value;
        return api;
      },
      /** The brand's second line — whose mailbox, which account, which build. */
      setBrand: function (part) {
        if (!part) return api;
        if (part.name != null && headName) headName.textContent = part.name;
        if (part.sub != null) {
          if (!headSub) {
            headSub = brandLine("small");
            var box = root.querySelector(".bnv-head-text");
            if (box) box.appendChild(headSub);
          }
          headSub.textContent = part.sub;
        }
        if (part.avatar != null && headAvatar && !part.image) headAvatar.textContent = part.avatar;
        return api;
      },
      /** Mirror a URL's query into the menu's search, without firing the app's own handler. */
      setSearch: function (value) {
        if (navSearch) navSearch.value = value == null ? "" : value;
        return api;
      },
      /** Replace one group's rows in place — a menu whose lists come from the server. */
      setItems: function (sectionId, items, showMore) {
        var st = null;
        states.forEach(function (s) { if (!st && (s.spec.id === sectionId || s.spec.title === sectionId)) st = s; });
        if (!st) return api;
        var keep = st.el.querySelector(".bnv-ghead");
        var keepBox = st.box, keepToggle = st.toggle;
        st.el.innerHTML = "";
        if (keep) st.el.appendChild(keep);
        if (keepBox) st.el.appendChild(keepBox);
        var fresh = group({ id: st.spec.id, title: null, items: items, showMore: showMore === undefined ? st.spec.showMore : showMore }, ctx);
        [].slice.call(fresh.el.children).forEach(function (c) { st.el.appendChild(c); });
        st.rows = fresh.rows;
        st.rest = fresh.rest;
        st.rows.forEach(function (r) {
          var id = r.getAttribute("data-bnv-id");
          if (id !== null) rowsById[id] = r;
        });
        if (keepBox) { st.box = keepBox; st.toggle = keepToggle; }
        return api;
      },
      /** Rail (icon-only) — the state a person chooses; the size classes choose it by width. */
      setRail: function (on) {
        if (root.classList.contains("is-open")) api.close();     // (the menu over the page is not a state to be left in)
        root.classList.toggle("is-rail", !!on);
        try { if (api.id) localStorage.setItem("bnav:rail:" + api.id, on ? "1" : "0"); } catch (e) { /* private mode */ }
        if (cfg.onRail) cfg.onRail(!!on);
        return api;
      },
      isRail: function () { return root.classList.contains("is-rail"); },
      /** The menu over the page: the drawer of a phone-sized container, and a rail that is opened —
          by its collapse control, or by its search (see bina-nav.css §3 and §4). Where the menu is
          whole and in its own column nothing calls this. */
      open: function () {
        ensureScrim().classList.add("is-open");
        root.classList.add("is-open");
        onWindow(root, scrim);
        document.querySelectorAll("[data-nav-toggle]").forEach(function (t) {
          t.setAttribute("aria-expanded", "true");
        });
        return api;
      },
      close: function () {
        if (scrim) scrim.classList.remove("is-open");
        root.classList.remove("is-open");
        onWindow(root, scrim);
        document.querySelectorAll("[data-nav-toggle]").forEach(function (t) {
          t.setAttribute("aria-expanded", "false");
        });
        return api;
      },
      toggle: function () { return root.classList.contains("is-open") ? api.close() : api.open(); },
      isOpen: function () { return root.classList.contains("is-open"); },
      destroy: function () {
        if (scrim && scrim.parentElement) scrim.parentElement.removeChild(scrim);
        root.innerHTML = "";
        root.classList.remove("bnv", "is-rail", "is-open");
        if (api.id && NAVS[api.id] === api) delete NAVS[api.id];
      },
    };

    bindToggles();
    if (cfg.id) {
      NAVS[cfg.id] = api;
      try {
        if (cfg.rail === true || (cfg.rail !== false && localStorage.getItem("bnav:rail:" + cfg.id) === "1")) {
          root.classList.add("is-rail");
        }
      } catch (e) { /* private mode: no memory, no failure */ }
    } else if (cfg.rail) {
      root.classList.add("is-rail");
    }
    if (cfg.onRail) cfg.onRail(root.classList.contains("is-rail"));

    /* Escape shuts a menu that stands over the page, and the key stops there: it was for the top
       layer, not for whatever the page would close under it (so: on the way DOWN, before the page's
       own listeners). A search field with something in it keeps its first Escape — it empties itself. */
    document.addEventListener("keydown", function (ev) {
      if (ev.key !== "Escape" || !root.classList.contains("is-open")) return;
      var t = ev.target;
      if (t && t.value && t.closest && t.closest(".bnv-search")) return;
      api.close();
      ev.stopPropagation();
    }, true);
    return api;
  }

  /* ── the two older shapes, kept working ───────────────────────────────────── */
  /** Sections a page marked up itself: `<section id="x" data-nav="חשבונות" data-nav-icon="users">`.
      The SAME menu as a declared one — the brand row, the rail, the drawer, the remembered state —
      with one row per section: this shape built its rows by hand and so had none of them, and the
      one screen that uses it stood in the office as the menu with no name over it. A row scrolls to
      its section; the section in view is the one marked. */
  function mountSections(root, opts) {
    var secs = [].slice.call(document.querySelectorAll(opts.sections || "[data-nav]"));
    if (!secs.length) return null;
    /* A pressed row IS the marked one while the page travels to its section — and stays it when the
       page cannot travel that far: a last section too short to reach the top left the mark on the
       long one above it, under the finger that had just pressed another row. */
    var pressed = 0;
    var api = build(root, {
      id: opts.id, brand: opts.brand, rail: opts.rail, collapse: opts.collapse, labels: opts.labels, footer: opts.footer,
      sections: [{ items: secs.map(function (s) {
        return { id: s.id, label: s.getAttribute("data-nav") || s.id, icon: s.getAttribute("data-nav-icon"),
                 onClick: function () {
                   var sc = scrollerOf(root);
                   var top = s.getBoundingClientRect().top - (sc ? sc.getBoundingClientRect().top : 0)
                     + (sc ? sc.scrollTop : window.scrollY) - 8;
                   pressed = Date.now() + 1200;
                   api.setActive(s.id);
                   (sc || window).scrollTo({ top: top, behavior: "smooth" });
                 } };
      }) }],
    });
    if (typeof IntersectionObserver === "function") {
      /* The FIRST section in view, in the page's order — not the last one the observer happened to
         report: on load it reports them all at once, and the mark landed on whichever came last. */
      var inView = {};
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) { inView[en.target.id] = en.isIntersecting; });
        if (Date.now() < pressed) return;
        for (var i = 0; i < secs.length; i++) if (inView[secs[i].id]) { api.setActive(secs[i].id); break; }
      }, { root: scrollerOf(root), rootMargin: "-10% 0px -70% 0px", threshold: 0 });
      secs.forEach(function (s) { io.observe(s); });
    }
    return api;
  }

  function mount(root, opts) {
    if (!root) return null;
    opts = opts || {};
    root.classList.add("bnv");
    root.setAttribute("data-bnv-mounted", "1");
    if (typeof opts.sections === "string") return mountSections(root, opts);
    // the flat list an app passes when it has routes and nothing else: `{items, onPick}`
    if (!opts.sections && opts.items) opts = { id: opts.id, items: null, sections: [{ items: opts.items }], onPick: opts.onPick, rail: opts.rail, collapse: false, labels: opts.labels };
    return build(root, opts);
  }

  // ── a menu nobody mounted is still this component's menu ────────────────────────────────────────
  // WHAT WAS WRONG. Eight screens (sites, domains, drive, git, digital-assets, social-list,
  // telegram-tv, …) carry the menu's MARKUP — rows they wrote themselves — and copied only the CSS
  // block, never this script. So they had the component's looks and none of its behaviour: no
  // container, no rail geometry at the sizes it declares, no drawer, and no button to open it. On a
  // phone that is a 56px rail 127px tall and a menu that cannot be reached (measured on the live
  // office 2026-10-12, from the owner's screenshot: «חייב פיתרון אחיד לניווט צד שמתפקד אותו דבר בכל
  // האפלקציות»). The answer is not eight fixes: the script ADOPTS any `.bnv` on the page that was
  // not mounted, gives it the container its sizes answer and the way in it lacks — one mechanism,
  // the same in every app.
  function adoptStatic(doc) {
    var menus = doc.querySelectorAll(".bnv:not([data-bnv-mounted])");
    // one call per menu, so each control and each shut holds ITS menu (a loop's `var` would hand every
    // handler the last one)
    for (var i = 0; i < menus.length; i++) adoptOne(doc, menus[i]);
  }
  function adoptOne(doc, menu) {
      try {
        var parent = menu.parentElement;
        if (parent && parent.classList && typeof parent.closest === "function" && !parent.closest(".bnv-host")) {
          parent.classList.add("bnv-host");
        }
        // the drawer's own furniture, since no `build()` ran for this menu: a scrim, Escape, and a
        // button — and picking a row shuts it, like every mounted menu does
        var scrim = doc.querySelector(".bnv-scrim");
        if (!scrim) {
          scrim = el("button", "bnv-scrim");
          scrim.type = "button";
          scrim.setAttribute("aria-label", LABELS.close);
        }
        veil(scrim, menu);
        var shut = function () { menu.classList.remove("is-open"); scrim.classList.remove("is-open"); onWindow(menu, scrim); };
        scrim.addEventListener("click", shut);
        menu.addEventListener("click", function (ev) {
          var row = ev.target && ev.target.closest && ev.target.closest(".bnv-item");
          if (row) shut();
        });
        doc.addEventListener("keydown", function (ev) { if (ev.key === "Escape") shut(); });
        menu.setAttribute("data-bnv-mounted", "static");
        // …and the rail's way in, which a mounted menu has in its brand row (DGO-1591, the owner: «חצי תפריט …
        // לא נפתח, לא נסגר» — a static menu at a rail's width showed its icons and no way to their names). Its
        // head gets the same one control, where the menu stands in the component's grid (`.appgrid`: its column
        // is the grid's, so a rail is a rail's width): open → shut; a chosen rail → the whole menu again; names
        // hidden (a rail by width) → the whole menu over the page; the whole menu → a chosen rail. The same
        // steps as the mounted control's (`build()`), and a chosen rail is remembered the same way — per page,
        // since a static menu has no id of the app's: under the console every app shares one origin.
        var mhead = menu.querySelector(".bnv-head");
        if (mhead && !mhead.querySelector(".bnv-collapse") && parent && parent.classList.contains("appgrid")) {
          var railKey = "bnav:rail:static:" + ((doc.location && doc.location.pathname) || "") + "#" + (menu.id || "");
          var setRail = function (on) {
            menu.classList.toggle("is-rail", !!on);
            try { localStorage.setItem(railKey, on ? "1" : "0"); } catch (e) { /* private mode */ }
          };
          try { if (localStorage.getItem(railKey) === "1") menu.classList.add("is-rail"); } catch (e) { /* private mode */ }
          // the head's own text is THE sign of names on screen: it is there from the first paint (the rows'
          // labels come when the app renders them, and a missing node reads as "hidden")
          var nameShown = function () {
            return shown(mhead.querySelector(".bnv-head-text") || menu.querySelector(".bnv-label"));
          };
          var cbtn = el("button", "bnv-collapse", svg("chevron-end"));
          cbtn.type = "button";
          cbtn.title = LABELS.rail;
          cbtn.setAttribute("aria-label", LABELS.rail);
          cbtn.addEventListener("click", function () {
            if (menu.classList.contains("is-open")) { shut(); return; }
            if (nameShown()) { setRail(true); return; }
            if (menu.classList.contains("is-rail")) setRail(false);
            if (!nameShown()) { menu.classList.add("is-open"); veil(scrim, menu).classList.add("is-open"); onWindow(menu, scrim); }
          });
          mhead.appendChild(cbtn);
        }
        // …and the way in: the component's own 48px button, exactly as a mounted menu has it (`wayIn`)
        if (typeof doc.querySelector === "function" && typeof doc.querySelectorAll === "function") {
          wayIn(doc, function () {
            var open = !menu.classList.contains("is-open");
            menu.classList.toggle("is-open", open);
            veil(scrim, menu).classList.toggle("is-open", open);
            onWindow(menu, scrim);
            return open;
          });
        }
      } catch (e) { /* one menu that cannot be adopted is not the other menus' problem */ }
  }
  if (typeof document !== "undefined" && typeof document.querySelectorAll === "function") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", function () { adoptStatic(document); });
    else adoptStatic(document);
  }

  return { mount: mount, svg: svg, icons: ICONS, labels: LABELS, navs: NAVS, adopt: adoptStatic,
           forId: function (id) { return NAVS[id] || null; } };
})();
/* @bina-nav-js:end */
