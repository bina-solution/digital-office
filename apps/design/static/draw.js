/* draw.js — a design is the live page, and the changes laid over it (DGO-4451).
 *
 * The page runs no script: it stands in a frame with `sandbox="allow-same-origin"`, and this file, outside it, lays the
 * changes and answers which part is under a finger. A part is named by its path on the page AS IT WAS TAKEN — an id of
 * its own, else its place among its kind, `>>>` into a shadow root — the same path server/core.py makes, so what Azaria
 * finds by words and what a person touches are one name. When the product moved and the path leads elsewhere, the part
 * is looked for by what it was (its tag, its classes, its words); a change that finds nothing is said to be lost, never
 * laid on a stranger.
 */
(function (global) {
  "use strict";
  var ID = /^[A-Za-z][\w-]*$/;
  var born = new WeakMap();                       // an element → {up, nth}: where it stood when the page was opened

  function mark(root) {
    var seen = {}, k;
    for (k = root.firstElementChild; k; k = k.nextElementSibling) {
      var t = k.localName;
      seen[t] = (seen[t] || 0) + 1;
      born.set(k, { up: root, nth: seen[t] });
      mark(k);
      if (k.shadowRoot) mark(k.shadowRoot);
    }
  }
  function pathOf(el) {
    var out = [], n = el;
    while (n && n.nodeType !== 9) {
      if (n.nodeType === 11) { out.push(">>>"); n = n.host; continue; }
      var own = n.getAttribute("data-dnew");
      if (own) { out.push('[data-dnew="' + own + '"]'); break; }
      var b = born.get(n);
      if (!b) return "";
      if (n.id && ID.test(n.id)) {
        out.push("#" + n.id);
        while (n && n.nodeType === 1) n = (born.get(n) || {}).up;
        continue;
      }
      out.push(/^(html|body|head)$/.test(n.localName) ? n.localName : n.localName + ":nth-of-type(" + b.nth + ")");
      n = b.up;
    }
    return out.reverse().join(" > ").replace(/ > >>> > /g, " >>> ");
  }
  function words(el) { return (el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 80); }
  function classes(el) { return (el.getAttribute("class") || "").trim(); }
  function first(c) { return (c || "").split(/\s+/)[0]; }
  function hintOf(el, label) { return { tag: el.localName, cls: classes(el).slice(0, 150), text: words(el), label: label || "" }; }
  function everywhere(root, sel) {
    var out = [].slice.call(root.querySelectorAll(sel));
    root.querySelectorAll("*").forEach(function (n) { if (n.shadowRoot) out = out.concat(everywhere(n.shadowRoot, sel)); });
    return out;
  }
  function byPath(doc, sel) {
    var at = doc, parts = sel.split(" >>> ");
    for (var i = 0; i < parts.length; i++) {
      var el = null;
      try { el = at.querySelector(parts[i]); } catch (e) { return null; }
      if (!el || i === parts.length - 1) return el;
      at = el.shadowRoot;
      if (!at) return null;
    }
    return null;
  }
  /* the path's own part when it is still what it was; else the only one that is */
  function find(doc, op) {
    var el = byPath(doc, op.sel), h = op.hint || {};
    var fits = !h.tag || (el && el.localName === h.tag && first(classes(el)) === first(h.cls));
    if (fits && (!el || !h.text || words(el) === h.text)) return el;
    var all = everywhere(doc, h.tag).filter(function (n) { return first(classes(n)) === first(h.cls); });
    var same = h.text ? all.filter(function (n) { return words(n) === h.text; }) : [];
    // the part moved and took its words along; or it stayed and its words are new
    return same.length === 1 ? same[0] : fits ? el : all.length === 1 ? all[0] : null;
  }
  function textNodes(el) { return [].filter.call(el.childNodes, function (n) { return n.nodeType === 3 && n.data.trim(); }); }
  function setText(el, prop, to) {
    if (/^(INPUT|TEXTAREA)$/.test(el.tagName)) { if (el.value) el.value = to; else el.placeholder = to; return; }
    var t = textNodes(el), i = parseInt(prop || "0", 10) || 0;
    if (t[i]) t[i].data = to;
    else if (!el.children.length) el.textContent = to;
    else el.insertBefore(el.ownerDocument.createTextNode(to), el.firstChild);
  }
  function step(el, by) {
    for (var i = Math.abs(by); i > 0; i--) {
      var sib = by < 0 ? el.previousElementSibling : el.nextElementSibling;
      if (!sib) return;
      if (by < 0) sib.before(el); else sib.after(el);
    }
  }
  function lay(doc, ops) {
    var lost = [], at = {};
    // every part is found on the page as it was taken, before the first change moves anything
    ops.forEach(function (o) { if (o.sel && o.sel.indexOf("data-dnew") < 0) at[o.id] = find(doc, o); });
    ops.forEach(function (o) {
      if (o.kind === "css") {
        var s = doc.createElement("style");
        s.setAttribute("data-design", o.id);
        s.textContent = o.to;
        (doc.head || doc.documentElement).appendChild(s);
        return;
      }
      var el = at[o.id] || (o.sel.indexOf("data-dnew") >= 0 ? byPath(doc, o.sel) : null);
      if (!el) { lost.push(o.id); return; }
      if (o.kind === "style") { if (o.to) el.style.setProperty(o.prop, o.to, "important"); else el.style.removeProperty(o.prop); }
      else if (o.kind === "text") setText(el, o.prop, o.to);
      else if (o.kind === "hide") el.style.setProperty("display", "none", "important");
      else if (o.kind === "attr") el.setAttribute(o.prop, o.to);
      else if (o.kind === "order") step(el, parseInt(o.to, 10) || 0);
      else if (o.kind === "html") {
        var t = doc.createElement("template"), n = 0;
        t.innerHTML = o.to;
        t.content.querySelectorAll("*").forEach(function (x) { x.setAttribute("data-dnew", o.id + "-" + n++); });
        if (o.prop === "replace") el.replaceWith(t.content);
        else if (o.prop === "in") el.appendChild(t.content);
        else if (o.prop === "before") el.before(t.content);
        else el.after(t.content);
      }
    });
    return lost;
  }
  function scrolls(root) {
    root.querySelectorAll("*").forEach(function (n) {
      if (n.dataset && n.dataset.st) n.scrollTop = +n.dataset.st;
      if (n.dataset && n.dataset.sl) n.scrollLeft = +n.dataset.sl;
      if (n.shadowRoot) scrolls(n.shadowRoot);
    });
  }
  /* the page into its frame: its files are the app's own (`files`), and a page inside it is drawn the same way */
  var turn = new WeakMap();                       // a frame → its last drawing: one that was overtaken lays nothing
  function open(frame, text, files, ops, still) {
    var mine = (turn.get(frame) || 0) + 1;
    turn.set(frame, mine);
    return new Promise(function (ok) {
      frame.setAttribute("sandbox", "allow-same-origin");
      frame.addEventListener("load", function once() {
        frame.removeEventListener("load", once);
        if (turn.get(frame) !== mine) return ok({ doc: null, lost: [], late: true });
        var doc = frame.contentDocument;
        if (!doc || !doc.documentElement) return ok({ doc: null, lost: [] });
        mark(doc);
        doc.querySelectorAll("iframe[data-inner]").forEach(function (k) {
          fetch(files + k.dataset.inner, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.text() : ""; })
            // inside the folder of files a page names its neighbours bare
            .then(function (t) { if (t) open(k, t.replace(/(^|[^\/\w.-])([0-9a-f]{20}\.[a-z0-9]{1,5})\b/g, "$1../assets/$2"), files, [], still); }).catch(function () {});
        });
        var lost = lay(doc, ops || []);
        if (still) {
          var s = doc.createElement("style");
          s.textContent = "*,*::before,*::after{animation-play-state:paused!important;transition:none!important}";
          doc.documentElement.appendChild(s);
        }
        scrolls(doc);
        if (doc.documentElement.dataset.st) doc.scrollingElement.scrollTop = +doc.documentElement.dataset.st;
        ok({ doc: doc, lost: lost });
      });
      frame.srcdoc = text.replace(/(<iframe[^>]*?) src="\.\.\/assets\/([0-9a-f]{20}\.html)"/g, '$1 data-inner="$2"').split("../assets/").join(files);
    });
  }
  /* the deepest part under a point of the page, into shadow roots */
  function at(doc, x, y) {
    var root = doc, el = null, next;
    while ((next = root.elementFromPoint(x, y)) && next !== el) { el = next; if (!el.shadowRoot) break; root = el.shadowRoot; }
    return el && el !== doc.documentElement ? el : doc.body;
  }
  global.Draw = { open: open, at: at, pathOf: pathOf, hintOf: hintOf, find: find, byPath: byPath, lay: lay, textNodes: textNodes, words: words, mark: mark };
})(window);
