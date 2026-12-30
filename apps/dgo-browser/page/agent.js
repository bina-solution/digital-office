// page/agent.js — what runs inside every page: rrweb's recorder, and the few verbs a viewer's hands need.
//
// server.mjs wraps it: RECORD is @rrweb/record's module, BIND the name of the one channel out, HANDLE the name
// the server calls back by. Both names are random for each run and the channel is taken off `window` at once.
// What a page sends through here is DATA: the server forwards it and never acts on it, and the viewer builds it
// in a frame where no script can run.
const send = globalThis[BIND];
delete globalThis[BIND];
if (globalThis[HANDLE]) return;
const later = globalThis.setTimeout.bind(globalThis);
const every = globalThis.setInterval.bind(globalThis);
const text = JSON.stringify;
// Only the page itself is recorded, and the frames of its own site through it. A frame of another site is never
// recorded: rrweb would hand its content to the page around it. It is an island (below), and no code of ours is in it.
if (window.top !== window) return;

const { record } = RECORD;
// This document's own number: a press made on the page before it must not land in this one.
const doc = Math.floor(Math.random() * 1e9);
let batch = [], due = false;
const flush = () => { due = false; const b = batch; batch = []; if (b.length) send(text([doc, b])); };
const options = {
  // the page itself goes at once: a turn of the clock waits behind the site's own scripts, up to a second on a news site
  emit(e) { batch.push(e); if (e.type === 2) flush(); else if (!due) { due = true; later(flush, 16); } },
  recordAfter: "DOMContentLoaded",
  inlineStylesheet: true,
  collectFonts: true,
  maskInputOptions: { password: true },
  slimDOMOptions: { script: true, comment: true, headMetaSocial: true, headMetaRobots: true, headMetaHttpEquiv: true, headMetaAuthorship: true, headMetaVerification: true },
  sampling: { mousemove: false, mouseInteraction: { MouseUp: false, MouseDown: false, Click: false, ContextMenu: false, DblClick: false, Focus: true, Blur: false, TouchStart: false, TouchEnd: false }, scroll: 100, media: 800 },
  errorHandler: () => true,
};
// A page is shown while it still arrives, as any browser shows it. The recorder waits for the document's end, and on
// a heavy site or a busy machine that was a minute of white. A quick page is recorded once, whole, at its end; one that
// has something to read for a fifth of a second and is not over yet begins now, and the rest of it follows as changes.
let begun = false;
const begin = () => {
  if (begun) return;
  begun = true;
  clearInterval(watch);
  const early = document.readyState === "loading";
  if (early) Object.defineProperty(document, "readyState", { value: "interactive", configurable: true });   // the recorder asks once, now
  try { record(options); } finally { if (early) delete document.readyState; }
};
const clock = performance.now.bind(performance);
const clearInterval = globalThis.clearInterval.bind(globalThis);
// …and dressed: a browser paints nothing before the page's styles are here. One that failed, or is for another medium,
// is not waited for, and none for longer than 20 s.
const failed = new WeakSet();
document.addEventListener("error", (e) => { if (e.target && e.target.nodeName === "LINK") failed.add(e.target); }, true);
const dressed = () => [...document.querySelectorAll("link[rel~=stylesheet]")].every((l) => l.sheet || l.disabled || failed.has(l) || !matchMedia(l.media || "all").matches);
// Once the browser itself has painted, it is dressed by the browser's own measure: a style that a script asked for later,
// for a corner of the page, held a news site back for seconds.
let since = 0, painted = false;
const look = () => {
  if (begun) return;
  if (!since) { if (!document.body || !document.body.innerText.trim()) return; since = clock(); }
  const waited = clock() - since;
  if (painted || dressed() ? document.readyState !== "loading" || waited > 200 : waited > 20000) begin();
};
const watch = every(look, 60);
try { new PerformanceObserver((l) => { if (l.getEntriesByName("first-contentful-paint").length) { painted = true; look(); } }).observe({ type: "paint", buffered: true }); } catch { /* then by the styles alone */ }
const ended = () => { if (painted || dressed()) begin(); else since ||= clock(); };
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ended); else ended();

const node = (id) => record.mirror.getNode(id);
const element = (id) => { const n = node(id); return !n ? null : n.nodeType === 9 ? n.documentElement : n.nodeType === 1 ? n : n.parentElement; };
const fire = (el, ...names) => { for (const n of names) el.dispatchEvent(new Event(n, { bubbles: true, composed: true })); };
// The page's own framework watches the property, so the value is written through the prototype's setter.
const write = (el, value) => {
  const own = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value");
  if (own && own.set) own.set.call(el, value); else el.value = value;
};

const api = {
  doc,
  again() { try { record.takeFullSnapshot(); } catch { /* not recording yet: the first snapshot is on its way */ } MEDIA?.again(); },
  // Where a press lands. `hits` goes from the exact element outwards; inside an island there are no elements, only
  // a place in the island itself.
  point(hits, press) {
    for (const h of hits) {
      const el = element(h.id);
      if (!el || !el.isConnected) continue;
      const win = el.ownerDocument.defaultView;
      const box = () => (h.r && el.getClientRects()[h.r]) || el.getBoundingClientRect();
      let r = box(), moved = false;
      if (r.bottom <= 0 || r.top >= win.innerHeight || r.right <= 0 || r.left >= win.innerWidth) {
        el.scrollIntoView({ block: "center", inline: "nearest", behavior: "instant" });
        r = box();
        moved = true;
      }
      let x = h.fx == null ? r.left + h.x : r.left + r.width * h.fx;
      let y = h.fy == null ? r.top + h.y : r.top + r.height * h.fy;
      if (press && h.fx != null) {
        const root = el.getRootNode();
        const seen = (root.elementFromPoint ? root : el.ownerDocument).elementFromPoint(x, y);
        // something covers it here that the viewer does not see there: the press is meant for the element
        if (seen && seen !== el && !el.contains(seen) && !seen.contains(el)) { el.click(); return { done: true }; }
      }
      for (let w = win; w !== window; w = w.parent) {
        const f = w.frameElement.getBoundingClientRect();
        x += f.left + w.frameElement.clientLeft; y += f.top + w.frameElement.clientTop;
      }
      return { x, y, moved };
    }
    return null;
  },
  // Put the caret where the viewer typed. `before` is what the viewer's field held: when this one holds
  // something else, the whole field is replaced and nothing is merged by guess.
  edit(id, from, to, before) {
    const el = element(id);
    if (!el) return null;
    if (el.getRootNode().activeElement !== el) el.focus({ preventScroll: true });
    let all = el.value !== before;
    if (!all) { try { el.setSelectionRange(from, to); } catch { all = true; } }
    if (all) el.select();
    return { all, empty: el.value === "" };
  },
  value(id) { const el = element(id); return el ? String(el.value ?? "") : null; },
  set(id, value) { const el = element(id); if (!el) return; el.focus({ preventScroll: true }); write(el, value); fire(el, "input", "change"); },
  choose(id, picked) {
    const el = element(id);
    if (!el || !el.options) return;
    [...el.options].forEach((o, i) => { o.selected = picked.includes(i); });
    fire(el, "input", "change");
  },
  caret(a, ao, f, fo) {
    const from = node(a), to = node(f);
    if (!from || !to) return false;
    const host = element(a).closest("[contenteditable]");
    if (host) host.focus({ preventScroll: true });
    try { from.ownerDocument.getSelection().setBaseAndExtent(from, ao, to, fo); return true; } catch { return false; }
  },
  scroll(id, x, y) {
    const n = node(id);
    if (!n) return false;
    (n.nodeType === 9 ? n.defaultView : n).scrollTo({ left: x, top: y, behavior: "instant" });
    return true;
  },
  text() { return document.body ? document.body.innerText : ""; },
  id: (n) => record.mirror.getId(n),
  media: MEDIA,
};
Object.defineProperty(globalThis, HANDLE, { value: api, enumerable: false });

// The islands: what HTML cannot carry — a canvas, a video, a frame of another site. Each is a place on the page, and
// the server sends pictures of that place alone, and only while it is on the screen.
// The page's name goes with them: a site changes it as it likes, and the DevTools protocol does not say so.
const closed = (f) => { try { return !f.contentDocument; } catch { return true; } };
let islands = "";
every(() => {
  if (document.hidden) return;
  const now = [];
  for (const el of document.querySelectorAll("canvas,video,embed,object[data],iframe")) {
    if (el.tagName === "IFRAME" && !closed(el)) continue;
    const id = record.mirror.getId(el);
    if (!(id > 0)) continue;
    const r = el.getBoundingClientRect();
    const x = Math.max(0, r.left), y = Math.max(0, r.top);
    const w = Math.min(innerWidth, r.right) - x, h = Math.min(innerHeight, r.bottom) - y;
    if (w < 24 || h < 24 || r.width * r.height < 1600) continue;
    // the place in the document, for the picture; and where in the element that part sits
    now.push([id, x + scrollX, y + scrollY, w, h, x - r.left, y - r.top, r.width, r.height].map((n) => Math.round(n)));
    if (now.length === 6) break;
  }
  const s = text([doc, 0, now, document.title.slice(0, 200)]);
  if (s !== islands) { islands = s; send(s); }
}, 400);
