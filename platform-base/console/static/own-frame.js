/* own-frame.js — an app that draws its own window bar gets no second one from the desk (DGO-3149).
 *
 * The owner, 2026-12-10: «תראה בווינדוס יישום כמו קלוד דסקטופ שיש לו ניהול חלונות משל עצמו אז הוא לא מקבל עוד אחד
 * מווינדוס תברר איך הסטאנדארט ושיהיה לנו את האפשרות הזאת גם בלשכה». The standard on Windows: such an app asks for no
 * system title bar, and for any point of its window it tells the system what is there — its caption, where the
 * window is held and dragged, or one of its window buttons (WM_NCHITTEST answers HTCAPTION, HTMINBUTTON, HTMAXBUTTON,
 * HTCLOSE) — and the system moves, maximizes, minimizes or closes the window for it.
 *
 * In the office a desktop app the office STREAMS (Selkies: Claude Desktop) says the same in its module (`frame` in
 * app.json, the schema says how): its caption's height and where its own –▢✕ are, in its display's pixels. While its
 * stream is drawn, its desk window draws no bar and no lights; a press on the app's caption moves the desk window (a
 * double press maximizes it), a click there still reaches the app, and the app's own –▢✕ minimize, maximize and close
 * the DESK window. Before this, Claude Desktop's «–» minimized its window inside its own display — two seconds of
 * black until the display's watcher brought it back — its ▢ shrank it inside the stream, and the desk's three lights
 * stood above it: two sets of controls for one window.
 *
 * The desk keeps its own bar whenever the stream is not drawn — the page still connecting, a 502, the console's card
 * — so a window always has a handle; and on a touch screen, where Selkies may drive the display as a trackpad and a
 * touch is not where the pointer is. What is NOT known here: which window of the display is in front. The display
 * runs one app; while another stands over it (the sign-in's own browser, for a minute), its top-right is still read
 * as the app's buttons.
 *
 * Pixels: the stream's — its canvas (or video) mapped as Selkies maps a pointer onto its display: the element's box,
 * fitted (contain) when it is a video. A button's [from, to] counts from the app's left edge, or from its right edge
 * when `from` is negative.
 *
 * Pure but for `hook`, which takes the page's document and the desk's hands; `platform-base/console/test_own_frame.mjs`
 * runs both without a browser.
 */
(function (root) {
  "use strict";

  const ACTS = ["min", "max", "close"];
  const DOUBLE_MS = 450, NEAR_PX = 6, CLICK_AFTER_MS = 700;

  // the module's declaration, checked: null = the app draws no bar of its own, and its window keeps the desk's
  function frameOf(m) {
    const f = m && m.frame;
    if (!f || typeof f !== "object") return null;
    const caption = Number(f.caption);
    if (!(caption > 0 && caption <= 200)) return null;
    const buttons = {};
    for (const a of ACTS) {
      const b = f.buttons && f.buttons[a];
      if (Array.isArray(b) && b.length === 2 && b.every(n => typeof n === "number" && isFinite(n)) && b[1] > b[0]) buttons[a] = [b[0], b[1]];
    }
    // without its close the window could not be closed from where it stands: such a declaration is not one
    return buttons.close ? { caption, buttons } : null;
  }

  // what is at the app's point (x, y) of a W-wide app: "min" | "max" | "close" | "caption" | null (the app's own page)
  function hit(f, x, y, W) {
    if (!f || !(y >= 0 && y < f.caption) || !(x >= 0 && x <= W)) return null;
    for (const a of ACTS) {
      const b = f.buttons[a];
      if (!b) continue;
      const from = b[0] < 0 ? W + b[0] : b[0], to = b[0] < 0 ? W + b[1] : b[1];
      if (x >= from && (x < to || (to >= W && x <= W))) return a;
    }
    return "caption";
  }

  // The stream's elements: a canvas or a video as big as a display (a fresh canvas is 300×150 before the first picture).
  const STREAMS = ["videoCanvas", "videoStream", "videoWorkerCanvas"];
  function streamEls(doc) {
    const o = [];
    for (const id of STREAMS) {
      const c = doc.getElementById && doc.getElementById(id);
      const W = c && (c.videoWidth || c.width), H = c && (c.videoHeight || c.height);
      if (W >= 320 && H >= 200) o.push({ c, W, H, r: c.getBoundingClientRect() });
    }
    return o;
  }

  // The stream as the page draws it — { el, box, left, top, sx, sy, W, H } — or null while none is drawn. Selkies' own
  // mapping (its _sinkBox): the element's box, and for a video that is not `fill` the picture fitted inside it.
  function stream(doc) {
    for (const { c, W, H, r } of streamEls(doc)) {
      if (!(r.width > 0 && r.height > 0)) continue;
      let left = r.left, top = r.top, w = r.width, h = r.height;
      const fit = c.tagName === "VIDEO" ? ((c.style && c.style.objectFit) || "contain") : "fill";
      if (fit !== "fill") {
        const s = Math.min(r.width / W, r.height / H);
        w = W * s; h = H * s; left += (r.width - w) / 2; top += (r.height - h) / 2;
      }
      return { el: c, box: r, left, top, sx: W / w, sy: H / h, W, H };
    }
    return null;
  }

  // Is `t` the stream, or a layer over ALL of it (Selkies lays an input over the whole picture, `#overlayInput`,
  // measured 2026-12-10: every press on Claude lands there)? A control of the page drawn over a piece of the picture —
  // its side menu, a notice, a button — is not, and a press on it is the page's.
  function covers(t, s) {
    if (!t || !s || !t.getBoundingClientRect) return false;
    if (t === s.el) return true;
    const r = t.getBoundingClientRect(), b = s.box;
    return r.left <= b.left + 2 && r.top <= b.top + 2 && r.left + r.width >= b.left + b.width - 2 && r.top + r.height >= b.top + b.height - 2;
  }

  // the app's point under a pointer at (cx, cy) of its page, or null while no stream is drawn
  function appPoint(doc, cx, cy) {
    const s = stream(doc);
    return s ? { x: (cx - s.left) * s.sx, y: (cy - s.top) * s.sy, W: s.W } : null;
  }

  // Is the app's own bar on the page now: a stream drawn, and nothing of the page standing over the middle of its
  // caption (Selkies' «connection lost», a dialog)? `null`: the stream is there but not laid out (its window stashed,
  // its frame hidden) — nothing to say.
  function barDrawn(doc, f) {
    const s = stream(doc);
    if (!s) return streamEls(doc).length ? null : false;
    if (!doc.elementFromPoint) return true;
    return covers(doc.elementFromPoint(s.left + s.W / 2 / s.sx, s.top + f.caption / 2 / s.sy), s);
  }

  // a press the desk took and the app should still get, given back as the browser gives one — pointer, then mouse —
  // at the point it was pressed
  function replay(doc, at) {
    const W = doc.defaultView || {};
    const t = (doc.elementFromPoint && doc.elementFromPoint(at.clientX, at.clientY)) || at.target;
    if (!t || !t.dispatchEvent) return;
    const base = {
      bubbles: true, cancelable: true, composed: true, view: W.window || null, button: 0, detail: 1,
      clientX: at.clientX, clientY: at.clientY, screenX: at.screenX, screenY: at.screenY,
      pointerId: at.pointerId, pointerType: at.pointerType || "mouse", isPrimary: true,
    };
    const P = W.PointerEvent, M = W.MouseEvent;
    if (P) t.dispatchEvent(new P("pointerdown", Object.assign({ buttons: 1 }, base)));
    if (M) t.dispatchEvent(new M("mousedown", Object.assign({ buttons: 1 }, base)));
    if (P) t.dispatchEvent(new P("pointerup", Object.assign({ buttons: 0 }, base)));
    if (M) t.dispatchEvent(new M("mouseup", Object.assign({ buttons: 0 }, base)));
  }

  // Listens on the page's window, in the capture phase, before the page's own handlers. Only a person's own press
  // (isTrusted) with a mouse or a pen, the main button, on the app's bar while it is drawn, landing on the stream (or
  // the layer over all of it) is taken; everything else — a touch, a right press, a press on the page or on a control
  // the page draws over the bar, the presses replayed here — goes to the page untouched. A press taken is the desk's to
  // its end: its moves, its release, and the browser's own click and dblclick after it (until the next press that is
  // not taken). On a screen whose main pointer is a finger (a phone, a tablet) the hook takes nothing and the desk keeps
  // its bar. On a laptop with a touch screen too, a finger on the bar is the app's: its mouse or pen is the bar's.
  // `hands`: live() → the window is still the page's; canMove() → the desk moves windows now; shown(on) → the app's
  // own bar is drawn (the desk hides its own); begin(ev) → a press on the caption: the desk starts holding the window;
  // move(ev); end() → true when it moved; act("min" | "max" | "close").
  function hook(doc, f, hands) {
    const win = doc.defaultView;
    if (!win || !f) return () => {};
    let press = null, last = null, after = 0, on = false, misses = 0;
    const touch = !!(win.matchMedia && win.matchMedia("(pointer: coarse)").matches);
    const show = (v) => { if (v !== on) { on = v; hands.shown(v); } };
    // The desk's bar goes as soon as the app's is drawn, and comes back when the app's is missing twice running (two
    // seconds): a stream replaced for a moment, a window being resized, do not make the window jump. Stashed or hidden
    // (the stream there, not laid out): as it was.
    const watch = () => {
      if (touch || !hands.live()) { misses = 0; show(false); return; }
      const d = barDrawn(doc, f);
      if (d === null) return;
      if (d) { misses = 0; show(true); } else if (++misses >= 2) show(false);
    };
    const ours = ev => ev.isTrusted && (ev.pointerType === "mouse" || ev.pointerType === "pen");
    const stop = ev => { ev.preventDefault(); ev.stopImmediatePropagation(); };
    const drop = () => {                       // a press that never got its release: the desk lets go of the window
      const was = press;
      press = null;
      if (was && was.k === "caption") hands.end();
    };
    const on_ = {
      pointerdown(ev) {
        if (!ev.isTrusted) return;                   // the presses replayed here
        if (press) drop();
        after = 0;                                   // the click after this press is the page's, unless it is taken
        if (touch || !on || !ours(ev) || ev.button !== 0 || !hands.live()) return;
        const s = stream(doc);
        if (!s || !covers(ev.target, s)) return;
        const k = hit(f, (ev.clientX - s.left) * s.sx, (ev.clientY - s.top) * s.sy, s.W);
        if (!k || (k === "caption" && !hands.canMove())) return;
        stop(ev);                                    // …and, prevented, the browser sends the page no mousedown either
        after = Date.now();
        const at = { clientX: ev.clientX, clientY: ev.clientY, screenX: ev.screenX, screenY: ev.screenY,
          pointerId: ev.pointerId, pointerType: ev.pointerType, target: ev.target };
        // held to its release even off the frame (a button's release outside it would leave the press open)
        try { ev.target.setPointerCapture(ev.pointerId); } catch (e) { /* lostpointercapture and the next press end it */ }
        if (k !== "caption") { press = { k, id: ev.pointerId, at }; return; }
        if (last && after - last.t < DOUBLE_MS && Math.hypot(ev.clientX - last.x, ev.clientY - last.y) < NEAR_PX) {
          last = null; press = { k: "double", id: ev.pointerId, at }; return;
        }
        press = { k, id: ev.pointerId, at };
        hands.begin(ev);
      },
      pointermove(ev) {
        if (!press || ev.pointerId !== press.id) return;
        ev.stopImmediatePropagation();
        if (press.k === "caption") hands.move(ev);
      },
      pointerup(ev) {
        if (!press || ev.pointerId !== press.id) return;
        const was = press;
        press = null;
        stop(ev);
        after = Date.now();
        if (was.k === "caption") {
          // not moved, and let go where it was pressed: a click, the app's — given back at the press
          if (!hands.end() && Math.hypot(ev.clientX - was.at.clientX, ev.clientY - was.at.clientY) < NEAR_PX) {
            replay(doc, was.at);
            last = { t: after, x: was.at.clientX, y: was.at.clientY };
          }
          return;
        }
        if (was.k === "double") { hands.act("max"); return; }
        const p = appPoint(doc, ev.clientX, ev.clientY);
        if (p && hit(f, p.x, p.y, p.W) === was.k) hands.act(was.k);   // released off the button: nothing, as a button does
      },
      pointercancel(ev) { if (press && ev.pointerId === press.id) drop(); },
      lostpointercapture(ev) { if (press && ev.pointerId === press.id) drop(); },
      // the browser's own click and double click after a press the desk took: the desk's too
      click(ev) { if (ev.isTrusted && after && Date.now() - after < CLICK_AFTER_MS) stop(ev); },
      dblclick(ev) { if (ev.isTrusted && after && Date.now() - after < CLICK_AFTER_MS) stop(ev); },
      // the page going away mid-press (Selkies reloading): the window is let go, and the desk's bar comes back
      pagehide() { drop(); misses = 0; show(false); },
    };
    // the page's own reading of motion while the desk holds the window: none (Selkies reads both of these)
    const quiet = ev => { if (press && ev.isTrusted) ev.stopImmediatePropagation(); };
    for (const t of Object.keys(on_)) win.addEventListener(t, on_[t], true);
    for (const t of ["pointerrawupdate", "mousemove"]) win.addEventListener(t, quiet, true);
    const timer = win.setInterval ? win.setInterval(watch, 1000) : 0;
    watch();
    return () => {
      for (const t of Object.keys(on_)) win.removeEventListener(t, on_[t], true);
      for (const t of ["pointerrawupdate", "mousemove"]) win.removeEventListener(t, quiet, true);
      if (timer && win.clearInterval) win.clearInterval(timer);
      show(false);
    };
  }

  root.BinaOwnFrame = { ACTS, frameOf, hit, stream, covers, appPoint, barDrawn, replay, hook };
})(typeof window !== "undefined" ? window : globalThis);
