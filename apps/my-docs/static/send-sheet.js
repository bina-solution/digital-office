/* «מסמכים» — SENDING A LINK (DGO-2169; the simulation ci-artifacts/dgo-2169/docs-2026.html, «שליחה»).

   A link was handed over in a card with «העתקה» first and WhatsApp last, opened on no number: the owner copied, went
   to WhatsApp, found the customer and pasted. The customers live in WhatsApp, so it comes first — to the customer's
   own number when the document holds one, the words ready — then the phone's own share sheet (any app), the mail,
   and the link to copy. It is the platform's one sheet (bina-sheet.js, at the end of this file; DGO-3875): from the bottom on
   a phone, a dialog on a wide screen. Nothing is sent by the office itself: each way opens the owner's own app with the message ready, and he sends it.

   window.SendSheet.open({ title, link, to, phone, email, subject, note, facts }) -> Promise (resolves when closed)
   Needs window.DocPanel.waLink; binaTell for the copy's answer when it is there. */
(function () {
  'use strict';
  const WA = '<svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor" aria-hidden="true"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm5.3 14.2c-.2.6-1.3 1.2-1.8 1.2-.5.1-1 .2-3.3-.7-2.8-1.1-4.6-4-4.7-4.2-.1-.2-1.1-1.5-1.1-2.9s.7-2.1 1-2.4c.3-.3.6-.3.8-.3h.6c.2 0 .4 0 .6.5l.9 2.1c.1.2.1.4 0 .6l-.4.6-.4.4c-.1.2-.3.3-.1.6.2.3.8 1.4 1.8 2.2 1.2 1.1 2.2 1.4 2.5 1.6.3.1.5.1.7-.1l.9-1.1c.2-.3.4-.2.7-.1l2 1c.3.1.5.2.6.3.1.2.1.8-.1 1.4Z"/></svg>';
  const SHARE = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><path d="m8.6 13.5 6.8 4M15.4 6.5l-6.8 4"/></svg>';
  const MAIL = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 7 9 6 9-6"/></svg>';
  const COPY = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>';

  const X = '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18"/></svg>';

  // its own escaper: app.js's `esc` is a top-level const — no property of window
  const e = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function open(o) {
    const words = (o.subject ? o.subject + '\n' : '') + o.link;
    const wa = DocPanel.waLink(o.phone, words);
    const toNumber = /^https:\/\/wa\.me\/\d/.test(wa);   // the number is said only when WhatsApp opens on it
    const canShare = typeof navigator.share === 'function';
    return new Promise(resolve => {
      const box = document.createElement('div');
      box.className = 'ss-box';
      box.innerHTML =
        `<div class="bs-scrim" data-bs-key="send"><section class="bs ss" role="dialog" aria-modal="true" aria-labelledby="ssT" dir="rtl" data-bs-detents="">
          <header class="bs-head"><span class="bs-ic">${SHARE}</span><h2 class="bs-title" id="ssT">${e(o.title)}</h2>
            <button type="button" class="bs-x" data-bs-close data-s="close" aria-label="סגירה">${X}</button></header>
          <div class="bs-body">
          ${o.note ? `<p class="ss-note">${e(o.note)}</p>` : ''}
          ${o.facts && o.facts.length ? `<dl class="ss-facts">${o.facts.map(f => `<dt>${e(f[0])}</dt><dd><bdi>${e(f[1])}</bdi></dd>`).join('')}</dl>` : ''}
          <div class="ss-opts">
            <a class="ss-opt ss-wa" data-s="wa" target="_blank" rel="noopener" href="${e(wa)}">
              <span class="ss-ic">${WA}</span><span><b>${o.to ? 'וואטסאפ ' + DocPanel.to('ל', o.to, e) : 'וואטסאפ'}</b>
              <span class="${toNumber ? 'num' : ''}">${toNumber ? e(o.phone) : 'בוחרים את השיחה בוואטסאפ'}</span></span></a>
            ${canShare ? `<button type="button" class="ss-opt" data-s="share"><span class="ss-ic">${SHARE}</span><span><b>שיתוף…</b><span>כל יישום בטלפון</span></span></button>` : ''}
            <a class="ss-opt" data-s="mail" href="mailto:${encodeURIComponent(o.email || '')}?subject=${encodeURIComponent(o.subject || '')}&body=${encodeURIComponent(words)}">
              <span class="ss-ic">${MAIL}</span><span><b>מייל</b><span class="${o.email ? 'num' : ''}">${o.email ? e(o.email) : 'בוחרים את הנמען בתוכנת המייל'}</span></span></a>
            <button type="button" class="ss-opt" data-s="copy"><span class="ss-ic">${COPY}</span><span><b>העתקת הקישור</b><span>להדבקה בכל מקום</span></span></button>
          </div>
          <input class="ss-link num" readonly dir="ltr" value="${e(o.link)}" aria-label="הקישור"/>
          </div>
          <footer class="bs-foot ss-foot"><a class="ghost sm btn" target="_blank" rel="noopener" href="${e(o.link)}">פתיחת הקישור</a></footer>
        </section></div>`;
      document.body.appendChild(box);
      const input = box.querySelector('.ss-link');
      let shut = false;
      const done = () => {
        if (shut) return;
        shut = true; document.removeEventListener('keydown', key, true); binaSheet.close(box, () => box.remove()); resolve();
      };
      // before the drawer's own Escape under it: one key closes one thing
      const key = ev => { if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); done(); } };
      document.addEventListener('keydown', key, true);
      input.addEventListener('focus', () => input.select());
      const tell = (t, k) => (window.binaTell ? window.binaTell(t, k) : null);
      box.querySelector('[data-s=copy]').onclick = async () => {
        try { await navigator.clipboard.writeText(o.link); tell('הקישור הועתק'); done(); }
        catch (err) { input.focus(); input.select(); tell('ההעתקה נחסמה — הקישור מסומן, העתיקו אותו', 'warn'); }
      };
      const sh = box.querySelector('[data-s=share]');
      if (sh) sh.onclick = async () => {
        try { await navigator.share({ title: o.subject || o.title, text: o.subject || '', url: o.link }); done(); }
        catch (err) { /* the owner closed the phone's sheet: this one stays */ }
      };
      // WhatsApp and the mail open the owner's own app — and the sheet stays: when the app did not open (no mail
      // client, no WhatsApp on this computer) the link is still here to copy (the reader: it closed, and a lost link
      // can only be minted again, which kills the one sent)
      binaSheet.mount(box.firstElementChild, { onClose: done });
    });
  }

  window.SendSheet = { open };
})();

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
