#!/usr/bin/env node
/* test_bina_nav — the side menu's CONTRACT, executed.

   `platform-base/bina-ui/bina-nav.js` makes one promise: an app DECLARES a menu
   (brand · primary · sections · items · search · footer) and the component builds it — the
   same doctrine as bina-table. The promise is only worth what checks it, and the ui-map can
   only photograph the apps that have adopted the component yet, so this file checks the
   component itself: it reads the shared block out of the source (the same block gate G27
   copies into every app), runs it against a minimal DOM, and asserts the STRUCTURE the
   declaration asks for.

   It is a contract test, not a browser test: it says nothing about pixels. What it catches is
   the failure this component invites — a config key that is documented, accepted, and quietly
   ignored (a badge that never renders, a "show N more" that never appears, a search that
   filters nothing), which is exactly the class of bug that makes ten apps look like ten
   different products.

       node platform-base/bina-ui/test_bina_nav.mjs

   It lives beside the component, where gate G72 (plane-tests-lint) runs every test of a plane: for
   its first months it sat in scripts/, where nothing ran it but whoever remembered to.

   Non-zero exit on the first broken promise. */

import { existsSync, readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { basename, dirname, extname, join, relative } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..", "..");
const SRC = join(ROOT, "platform-base/bina-ui/bina-nav.js");

/* ── a DOM, just enough of one ────────────────────────────────────────────── */
class El {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase();
    this.children = [];
    this.attrs = {};
    this._cls = new Set();
    this._text = "";
    this._html = "";
    this.style = {};
    this.hidden = false;
    this.listeners = {};
    this.parentElement = null;
  }
  get className() { return [...this._cls].join(" "); }
  set className(v) { this._cls = new Set(String(v).split(/\s+/).filter(Boolean)); }
  get classList() {
    const s = this._cls;
    return {
      add: (...c) => c.forEach((x) => s.add(x)),
      remove: (...c) => c.forEach((x) => s.delete(x)),
      contains: (c) => s.has(c),
      toggle: (c, force) => {
        const on = force === undefined ? !s.has(c) : !!force;
        if (on) s.add(c); else s.delete(c);
        return on;
      },
    };
  }
  closest(sel) {
    const want = String(sel).replace(/^\./, "");
    let node = this;
    while (node) {
      if (node._cls && node._cls.has(want)) return node;
      node = node.parentElement;
    }
    return null;
  }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return k in this.attrs ? this.attrs[k] : k === "class" ? this.className : null; }
  removeAttribute(k) { delete this.attrs[k]; }
  appendChild(n) { this.children.push(n); n.parentElement = this; return n; }
  insertBefore(n, ref) {
    const i = ref ? this.children.indexOf(ref) : -1;
    if (i < 0) this.children.push(n); else this.children.splice(i, 0, n);
    n.parentElement = this; return n;
  }
  remove() {
    const p = this.parentElement;
    if (p) { const i = p.children.indexOf(this); if (i >= 0) p.children.splice(i, 1); }
  }
  set innerHTML(v) { this.children = []; this._html = String(v); this._text = String(v).replace(/<[^>]*>/g, ""); }
  get innerHTML() { return this._html; }
  set textContent(v) { this.children = []; this._text = String(v); }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  fire(t, ev = {}) {
    const e = Object.assign({ preventDefault() {}, stopPropagation() {}, key: "" }, ev);
    (this.listeners[t] || []).forEach((f) => f(e));
  }
  focus() {}
  querySelectorAll(sel) {
    const parts = sel.trim().split(/\s+/);
    return walk(this).filter((n) => {
      if (!compound(n, parts[parts.length - 1])) return false;
      let p = n.parentElement, i = parts.length - 2;
      while (i >= 0 && p) { if (compound(p, parts[i])) i--; p = p.parentElement; }
      return i < 0;
    });
  }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}

function walk(n, out = []) {
  for (const c of n.children) { out.push(c); walk(c, out); }
  return out;
}
/** One compound selector: `tag`, `.a.b`, `[attr]`, `[attr="v"]` — enough for this file's needs. */
function compound(n, sel) {
  let s = sel.trim();
  const classes = [...s.matchAll(/\.([\w-]+)/g)].map((m) => m[1]);
  const attrs = [...s.matchAll(/\[([\w-]+)(?:="([^"]*)")?\]/g)].map((m) => [m[1], m[2]]);
  const tag = s.replace(/[.\[][^\]]*\]?/g, "").trim();
  if (tag && n.tagName !== tag.toUpperCase()) return false;
  for (const c of classes) if (!n.classList.contains(c)) return false;
  for (const [k, v] of attrs) {
    const got = n.getAttribute(k);
    if (v === undefined ? got === null : got !== v) return false;
  }
  return true;
}

const document = {
  createElement: (t) => new El(t),
  body: new El("body"),
  documentElement: new El("html"),      // the component marks `html` when it draws the fallback button
  addEventListener() {},
  querySelector: (sel) => document.body.querySelector(sel),
  querySelectorAll: (sel) => document.body.querySelectorAll(sel),
};
const store = new Map();
const localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
const getComputedStyle = () => ({ overflowY: "visible" });
/* The watcher the component sets on `body` for its own way in: here, its callbacks, called when a promise
   below changes what the page shows — and the next frame is now. */
const watchers = [], observed = [];
globalThis.MutationObserver = class { constructor(f) { watchers.push(f); } observe(target, opts) { observed.push({ target, opts }); } };
globalThis.requestAnimationFrame = (f) => f();
const pageChanged = () => watchers.forEach((f) => f([]));

/* ── the component, taken out of the source the same way G27 copies it ─────── */
const text = readFileSync(SRC, "utf8");
/* The markers are SPELLED here in two halves: gate G27 holds every file that carries one whole to
   being a kept copy of the block, and this file is the block's reader, not a copy of it. */
const mark = (edge) => "/* @bina-nav-js" + ":" + edge + " */";
const start = text.indexOf(mark("start"));
const end = text.indexOf(mark("end"));
if (start < 0 || end < 0) { console.error("FAIL  bina-nav.js: markers missing"); process.exit(1); }
const block = text.slice(start, end);
const BinaNav = new Function("document", "localStorage", "getComputedStyle", `${block}; return BinaNav;`)(
  document, localStorage, getComputedStyle,
);

/* ── the promises ─────────────────────────────────────────────────────────── */
let fails = 0;
function ok(what, cond, extra = "") {
  if (cond) { console.log(`ok    ${what}`); return true; }
  fails++;
  console.log(`FAIL  ${what}${extra ? "  — " + extra : ""}`);
  return false;
}

const cfg = {
  id: "selftest",
  brand: { name: "מייל", sub: "bina", avatar: "מ" },
  primary: { label: "הודעה חדשה", icon: "edit" },
  search: { placeholder: "חיפוש…" },
  sections: [
    {
      id: "boxes",
      title: "תיבות",
      actions: [{ icon: "plus", label: "תיקייה", onClick() {} }, { icon: "gear", label: "עוד", onClick() {} }],
      search: { placeholder: "חיפוש בתיבה…" },
      items: [
        { id: "inbox", label: "נכנס", icon: "inbox", meta: "12", badge: "3" },
        { id: "sent", label: "נשלח", icon: "send" },
        ...Array.from({ length: 8 }, (_, i) => ({ id: "l" + i, label: "תווית " + i, icon: "tag" })),
      ],
      showMore: 6,
    },
    { id: "extra", title: "עוד", items: [{ id: "drafts", label: "טיוטות", icon: "file", badge: "1" }] },
  ],
  footer: { text: "מחובר/ת · mail" },
};

const root = new El("aside");
root.parentElement = new El("div");   // every real menu has one; the component marks it as its container
const nav = BinaNav.mount(root, cfg);

ok("mount adds .bnv to the host element", root.classList.contains("bnv"));
ok("the brand row carries the name, the avatar and the context line",
  root.querySelector(".bnv-head b")?.textContent === "מייל"
  && root.querySelector(".bnv-avatar")?.textContent === "מ"
  && root.querySelector(".bnv-head small")?.textContent === "bina");
ok("each brand line reads the way its own first letter does, so one that does not fit is cut at its END",
  root.querySelector(".bnv-head b")?.getAttribute("dir") === "auto"
  && root.querySelector(".bnv-head small")?.getAttribute("dir") === "auto");
ok("the collapse control exists when the host may collapse", !!root.querySelector(".bnv-collapse"));
ok("the ONE primary action renders with its label",
  root.querySelector(".bnv-primary")?.textContent.includes("הודעה חדשה"));
ok("group titles render", walk(root).filter((n) => n.classList.contains("bnv-gtitle")).length === 2);
ok("group actions render, and never more than two",
  root.querySelectorAll(".bnv-act").length === 3,
  `expected 2 actions + 1 search toggle, got ${root.querySelectorAll(".bnv-act").length}`);

const boxes = root.querySelectorAll(".bnv-search");
ok("the menu's own search is always there", boxes.length === 2 && boxes[0].hidden === false);
const box = boxes[1];
ok("a group's search box waits to be asked for", box && box.hidden === true);
const searchToggle = root.querySelectorAll(".bnv-act").filter((n) => n.getAttribute("aria-expanded") !== null)[0];
searchToggle?.fire("click");
ok("the search toggle opens the box", box && box.hidden === false);

const rows = walk(root).filter((n) => n.classList.contains("bnv-item"));
ok("Priority+ keeps the list at its limit", rows.filter((r) => !r.parentElement.classList.contains("bnv-rest")).length === 7,
  "6 promised + 1 in the second group");
const rest = root.querySelector(".bnv-rest");
ok("the rows that did not fit are grouped, not lost", rest && rest.children.length === 4);
const more = root.querySelector(".bnv-more");
ok("the reveal row names how many are hidden", more && more.textContent.includes("4"), more && more.textContent);
more?.fire("click");
ok("the reveal row opens them and becomes the way back",
  rest.classList.contains("is-open") && more.textContent === "הצג פחות");

const inbox = walk(root).find((r) => r.getAttribute("data-bnv-id") === "inbox");
ok("a row carries its icon, label, meta column and badge",
  inbox?.querySelector(".bnv-ic") && inbox.querySelector(".bnv-label").textContent === "נכנס"
  && inbox.querySelector(".bnv-meta").textContent === "12"
  && inbox.querySelector(".bnv-badge").textContent === "3");

nav.setActive("inbox");
ok("setActive marks exactly one row current",
  inbox.classList.contains("is-active") && inbox.getAttribute("aria-current") === "page"
  && walk(root).filter((n) => n.classList.contains("is-active")).length === 1);
nav.setBadge("inbox", "9");
ok("setBadge rewrites the count in place", inbox.querySelector(".bnv-badge").textContent === "9");
nav.setBadge("inbox", "");
ok("setBadge with nothing removes the pill", !inbox.querySelector(".bnv-badge"));
nav.setMeta("sent", "4.2 MB");
ok("setMeta fills the second column",
  walk(root).find((r) => r.getAttribute("data-bnv-id") === "sent").querySelector(".bnv-meta").textContent === "4.2 MB");

const input = box.querySelector("input");
const boxesGroup = walk(root).find((n) => n.getAttribute("data-bnv-group") === "boxes");
const visibleIn = (g) => walk(g).filter((r) => r.classList.contains("bnv-item") && !r.hidden).length;
input.value = "תווית 3";
input.fire("input");
ok("typing in the menu's search hides what does not match", visibleIn(boxesGroup) === 1,
  `visible ${visibleIn(boxesGroup)}`);
ok("and it leaves the menu's other groups alone", visibleIn(walk(root).find((n) => n.getAttribute("data-bnv-group") === "extra")) === 1);
input.value = "אין-כזה-דבר";
input.fire("input");
ok("a search that matches nothing says so instead of looking broken",
  !!root.querySelector(".bnv-empty") && root.querySelector(".bnv-empty").hidden === false);

nav.setBrand({ sub: "user@local.test · מקומי" });
ok("setBrand rewrites the context line under the name",
  root.querySelector(".bnv-head small").textContent === "user@local.test · מקומי");
nav.setSearch("חשבונית");
ok("setSearch mirrors a URL's query into the menu's own search",
  boxes[0].querySelector("input").value === "חשבונית");

nav.setRail(true);
ok("the rail is a state of the same element", root.classList.contains("is-rail"));
ok("the rail is remembered for the next visit", localStorage.getItem("bnav:rail:selftest") === "1");
nav.setRail(false);

nav.open();
// the way in: the page placed no `[data-nav-toggle]`, so the component drew one — and it marked the
// element it was given as the container its own size classes answer (`container-type:inline-size`).
ok("a page that placed no burger gets one from the component",
  document.body.children.some((c) => c.classList.contains("bnv-burger") && c.classList.contains("is-float")));
const fallbackBurger = document.body.children.find((c) => c.classList.contains("bnv-burger"));
ok("…wired as the menu's toggle, not a decoration",
  !!fallbackBurger && fallbackBurger.getAttribute("data-nav-toggle") === "menu");
ok("…and announced on the root, which is what shows it in a phone-sized frame",
  document.documentElement.classList.contains("bnv-float"));
ok("the element the menu was given becomes its container, so its own sizes apply",
  root.parentElement.classList.contains("bnv-host"));
const scrim = document.body.children.find((c) => c.classList.contains("bnv-scrim"));
ok("opening the drawer raises a scrim and marks the menu open",
  root.classList.contains("is-open") && scrim && scrim.classList.contains("is-open"));
// Before Chromium 129 the container is a stacking context: a scrim on the body lay over the open menu and took its touches.
ok("…and the scrim lies in the menu's own container, under the menu, whatever the engine",
  scrim.parentElement === root.parentElement);
nav.close();
ok("closing it takes both back down", !root.classList.contains("is-open") && !scrim.classList.contains("is-open"));

/* A rail takes away WORDS, never a way in. The stylesheet takes a rail's parts off the screen — the
   search's field, the brand's name — and a part off the screen is one that has no boxes, which is
   what the component asks of it too. So that is what "a rail" is in here. */
const field = boxes[0].querySelector("input"), glass = boxes[0].querySelector("button");
let focused = 0;
field.focus = () => { focused++; };
ok("the search's magnifier is a button, named as the field is",
  !!glass && glass.getAttribute("aria-label") === field.placeholder);
boxes[0].fire("click");
ok("…it puts the keyboard in the field, and opens nothing while the field is there",
  focused === 1 && !root.classList.contains("is-open"));
field.getClientRects = () => [];
boxes[0].fire("click");
ok("in a rail the box is its magnifier alone: a press opens the menu on its search",
  root.classList.contains("is-open") && focused === 2);
delete field.getClientRects;

const fold = root.querySelector(".bnv-collapse"), brandName = root.querySelector(".bnv-head b");
fold.fire("click");
ok("the collapse control folds a menu that stands over the page — and that is all it does then",
  !root.classList.contains("is-open") && !root.classList.contains("is-rail"));
fold.fire("click");
ok("it makes the whole menu a rail, and the choice is remembered",
  root.classList.contains("is-rail") && localStorage.getItem("bnav:rail:selftest") === "1");
brandName.getClientRects = () => (root.classList.contains("is-rail") ? [] : [{}]);    // a rail somebody chose
fold.fire("click");
ok("it brings the whole menu back from a rail somebody chose",
  !root.classList.contains("is-rail") && !root.classList.contains("is-open")
  && localStorage.getItem("bnav:rail:selftest") === "0");
brandName.getClientRects = () => [];                                                  // a rail by width
fold.fire("click");
ok("where the frame is too narrow for the whole menu, it opens it over the page",
  root.classList.contains("is-open") && !root.classList.contains("is-rail"));
nav.setRail(true);
ok("choosing the rail shuts a menu that stands over the page", !root.classList.contains("is-open"));
nav.setRail(false);
delete brandName.getClientRects;

/* The page's half of the drawer is two buttons it only PLACES: the component draws and wires them. */
const menuBtn = document.body.appendChild(new El("button")), findBtn = document.body.appendChild(new El("button"));
menuBtn.setAttribute("data-nav-toggle", "תפריט");
findBtn.setAttribute("data-nav-find", "חיפוש");
const paged = new El("aside");
const nav4 = BinaNav.mount(paged, { id: "toggles-selftest", brand: { name: "מסך", avatar: "מ" }, search: { placeholder: "חיפוש" },
                                    sections: [{ id: "s", items: [{ id: "a", label: "אחד" }] }] });
ok("a button the page marks as the menu's is drawn and named by the component",
  menuBtn.innerHTML.includes("<svg") && menuBtn.getAttribute("aria-label") === "תפריט"
  && menuBtn.getAttribute("aria-expanded") === "false");
menuBtn.fire("click");
const opened = paged.classList.contains("is-open");
menuBtn.fire("click");
ok("…and it opens the menu and shuts it", opened && !paged.classList.contains("is-open"));
let found = 0;
paged.querySelector(".bnv-search input").focus = () => { found++; };
findBtn.fire("click");
ok("a button the page marks as the search's opens the menu on its search",
  findBtn.innerHTML.includes("<svg") && paged.classList.contains("is-open") && found === 1);
nav4.close();
menuBtn.remove(); findBtn.remove();

/* …and the component's own stays the way in while the page's is off the screen. Mail's ☰ is in a bar its
   phone hides off the list (19880d330): from a message, the settings or the rules its menu could not be
   opened at all (DGO-2170). A part off the screen is one with no boxes, as above. */
const barBtn = document.body.appendChild(new El("button"));
barBtn.setAttribute("data-nav-toggle", "תפריט");
barBtn.getClientRects = () => [{}];
pageChanged();
ok("a page whose own ☰ is on the screen shows only its own",
  watchers.length === 1 && !document.documentElement.classList.contains("bnv-float"));
const watch = observed[0] || { opts: {} }, filterOf = watch.opts.attributeFilter || [];
ok("…and the component watches the page where a bar is hidden: body, its whole tree, the screen it names",
  watch.target === document.body && watch.opts.subtree === true && watch.opts.attributes === true
  && watch.opts.childList === true && ["class", "hidden", "style", "data-screen"].every((a) => filterOf.includes(a)),
  JSON.stringify(watch.opts));
barBtn.getClientRects = () => [];
pageChanged();
ok("…when the page hides it with its bar, the component's own is the way in",
  document.documentElement.classList.contains("bnv-float"));
const dialog = document.body.appendChild(new El("div"));
dialog.setAttribute("role", "dialog");
dialog.setAttribute("aria-modal", "true");
pageChanged();
ok("…but not while a modal dialog stands over the page: it would be above the dialog's backdrop",
  !document.documentElement.classList.contains("bnv-float"));
dialog.getClientRects = () => [];
pageChanged();
ok("…and back once the dialog is closed", document.documentElement.classList.contains("bnv-float"));
dialog.remove();
barBtn.getClientRects = () => [{}];
pageChanged();
ok("…and when the page's comes back, the component's goes: never two",
  !document.documentElement.classList.contains("bnv-float"));
ok("one way in per document, whichever menu made it",
  document.body.children.filter((c) => c.classList.contains("is-float")).length === 1);
fallbackBurger.fire("click");
const floatOpened = root.classList.contains("is-open") && fallbackBurger.getAttribute("aria-expanded") === "true";
fallbackBurger.fire("click");
ok("a press on it opens the first mounted menu and a second shuts it — one press, not two that cancel",
  floatOpened && !root.classList.contains("is-open") && fallbackBurger.getAttribute("aria-expanded") === "false");
barBtn.remove();
pageChanged();
/* …a bar scrolled away is still the page's: nothing is asked again on a scroll, so «outside the window» would stand
   while the bar came back, and both buttons would show (computers' header scrolls with its page). One made invisible
   is not on the screen. */
const seenAs = { visibility: "visible" };
document.defaultView = { getComputedStyle: () => ({ visibility: seenAs.visibility, opacity: "1" }), innerWidth: 390, innerHeight: 844 };
const scrolledBar = document.body.appendChild(new El("button"));
scrolledBar.setAttribute("data-nav-toggle", "תפריט");
scrolledBar.getClientRects = () => [{}];
scrolledBar.getBoundingClientRect = () => ({ left: 330, right: 374, top: -300, bottom: -256 });
pageChanged();
ok("a page whose ☰ is scrolled out of the window still shows only its own: nothing asks again on a scroll",
  !document.documentElement.classList.contains("bnv-float"));
seenAs.visibility = "hidden";
pageChanged();
ok("…and one made invisible (visibility:hidden) is not on the screen: the component's is the way in",
  document.documentElement.classList.contains("bnv-float"));
scrolledBar.remove();
delete document.defaultView;
pageChanged();

/* …and on a page whose menu is in its MARKUP and is mounted later (computers), the static adoption makes the button
   first. The mounted menu takes its press over: with the static one it raised a scrim of its own, which no way the
   mounted menu closes would lower. A second copy of the component, on a page of its own. */
const doc2 = {
  createElement: (t) => new El(t), body: new El("body"), documentElement: new El("html"), addEventListener() {},
  querySelector: (sel) => doc2.querySelectorAll(sel)[0] || null,
  querySelectorAll: (sel) => (sel === ".bnv:not([data-bnv-mounted])"
    ? walk(doc2.body).filter((n) => n.classList.contains("bnv") && n.getAttribute("data-bnv-mounted") === null)
    : doc2.body.querySelectorAll(sel)),
};
const BinaNav2 = new Function("document", "localStorage", "getComputedStyle", `${block}; return BinaNav;`)(
  doc2, localStorage, getComputedStyle,
);
const marked = doc2.body.appendChild(new El("div")).appendChild(new El("aside"));
marked.className = "bnv";
BinaNav2.adopt(doc2);
const float2 = doc2.body.children.find((c) => c.classList.contains("is-float"));
const nav5 = BinaNav2.mount(marked, { id: "late-selftest", brand: { name: "מחשבים", avatar: "מ" },
                                      sections: [{ id: "s", items: [{ id: "a", label: "אחד" }] }] });
const openScrims = () => walk(doc2.body).filter((c) => c.classList.contains("bnv-scrim") && c.classList.contains("is-open")).length;
float2 && float2.fire("click");
const lateOpened = marked.classList.contains("is-open") && openScrims() === 1;
nav5.close();
ok("a menu mounted after the static adoption takes the button's press: it opens that menu, and its close leaves no scrim",
  !!float2 && lateOpened && !marked.classList.contains("is-open") && openScrims() === 0,
  JSON.stringify({ float: !!float2, lateOpened, open: marked.classList.contains("is-open"), scrims: openScrims() }));
/* …and a menu mounted AGAIN on the same element (computers mounts its side again as its data changes) takes the press
   from its earlier mount: with the first one's, the button raised that mount's scrim, which the later mount's close —
   a row picked — never lowers. */
const nav6 = BinaNav2.mount(marked, { id: "late-selftest", brand: { name: "מחשבים", avatar: "מ" },
                                      sections: [{ id: "s", items: [{ id: "b", label: "שניים" }] }] });
float2 && float2.fire("click");
const againOpened = marked.classList.contains("is-open");
nav6.close();
ok("a menu mounted again on the same element takes the press from its earlier mount: its close leaves no scrim",
  !!float2 && againOpened && !marked.classList.contains("is-open") && openScrims() === 0,
  JSON.stringify({ againOpened, open: marked.classList.contains("is-open"), scrims: openScrims() }));

/* the two older shapes must keep working: an app mid-migration is not a broken app */
const flat = new El("nav");
const picked = [];
const nav2 = BinaNav.mount(flat, { items: [{ id: "a", label: "אחד" }, { id: "b", label: "שניים" }], onPick: (id) => picked.push(id) });
ok("a bare {items} list still builds rows", walk(flat).filter((n) => n.classList.contains("bnv-item")).length === 2);
nav2.setActive("b");
ok("and it still answers setActive",
  walk(flat).find((r) => r.getAttribute("data-bnv-id") === "b").classList.contains("is-active"));
walk(flat).find((r) => r.getAttribute("data-bnv-id") === "a").fire("click");
ok("and it still reports the pick to the app", picked.join(",") === "a");

/* …and the page that marks up its SECTIONS gets the same menu as a declared one. This shape built
   its rows by hand, so it had no brand row, no rail and no remembered state: the one screen that
   uses it (data-management) stood in the office as the menu with no name over it. */
const scrolled = [];
const page = document.body.appendChild(new El("main"));
for (const [id, label, icon] of [["sec-a", "סיכום", "chart"], ["sec-b", "ארכיונים", "archive"]]) {
  const s = page.appendChild(new El("section"));
  s.id = id; s.setAttribute("data-nav", label); s.setAttribute("data-nav-icon", icon);
  s.getBoundingClientRect = () => ({ top: id === "sec-b" ? 640 : 40 });
}
globalThis.window = { scrollY: 0, scrollTo: (o) => scrolled.push(o.top) };
const byPage = new El("nav");
const nav3 = BinaNav.mount(byPage, { id: "sections-selftest", sections: "[data-nav]",
                                    brand: { name: "ניהול נתונים", sub: "כל מה שהלשכה שומרת", avatar: "נ" } });
const secRows = walk(byPage).filter((n) => n.classList.contains("bnv-item"));
ok("a page's marked-up sections become rows, in the page's order",
  secRows.map((r) => r.querySelector(".bnv-label").textContent).join("|") === "סיכום|ארכיונים");
ok("…under the same brand row a declared menu has",
  byPage.querySelector(".bnv-head .bnv-avatar")?.textContent === "נ"
  && byPage.querySelector(".bnv-head-text").textContent.includes("ניהול נתונים")
  && !!byPage.querySelector(".bnv-collapse"));
secRows[1].fire("click");
ok("a row takes the page to its section", scrolled.length === 1 && scrolled[0] === 632, String(scrolled));
ok("…and is the marked one from the moment it is pressed",
  secRows[1].classList.contains("is-active") && !secRows[0].classList.contains("is-active"));
nav3.setActive("sec-a");
ok("and the menu marks the section it is told is in view",
  secRows[0].classList.contains("is-active") && !secRows[1].classList.contains("is-active"));
nav3.setRail(true);
ok("the rail is the same state, remembered under the page's id",
  byPage.classList.contains("is-rail") && localStorage.getItem("bnav:rail:sections-selftest") === "1");
page.remove();

/* ── the adopters: an app that declares its menu has NO menu markup of its own ────────────────
   This is the half of the mandate a component test cannot see: "i dont want everybody recreating
   the navigatore in diffrent wayies". An app joins this list when it moves to the declaration, and
   the list is what keeps it there — a hand-built row reappearing in an adopted app is the bug this
   catches, and it is invisible to every other check (it renders fine; it is just a second menu).

   WHO the adopters are is READ, not listed: every file under apps/ and platform-base/ that mounts
   the menu is one, the day it does. The list used to be kept here by hand, and the offices' pairing
   screen mounted the menu without ever being on it — so nothing held it to the promise. Two things
   are the adopter's own to say, and are read from its own files:
     · its PAGE — the mounting file itself when that is a page (.html, .tsx), else the page beside
       it that carries its name (`connect.js` → `connect.html`), else `index.html`;
     · `bina-nav:unsized`, written in the mounting file with the reason — a shell that is not yet
       `.bnv-host`/`.appgrid`. A remaining step for that app, said where the app is. */
const MOUNTS = (src, file) => src.includes("BinaNav.mount(")
  || (/\.tsx?$/.test(file) && src.includes("BinaNav") && /\.mount\(/.test(src));   // reached through `window`
function sources(dir, out = []) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) {
      if (!["node_modules", "dist", "build", ".git"].includes(e.name) && p !== HERE) sources(p, out);
    } else if ([".js", ".html", ".tsx", ".ts"].includes(extname(e.name))) out.push(p);
  }
  return out;
}
const ADOPTERS = ["apps", "platform-base"].flatMap((top) => sources(join(ROOT, top)))
  .filter((file) => MOUNTS(readFileSync(file, "utf8"), file))
  .map((file) => {
    const page = [".html", ".tsx"].includes(extname(file)) ? file
      : [join(dirname(file), basename(file, extname(file)) + ".html"), join(dirname(file), "index.html")].find(existsSync);
    const rel = (f) => relative(ROOT, f).split("\\").join("/");
    return { app: rel(file), js: rel(file), html: rel(page || file),
             sized: !readFileSync(file, "utf8").includes("bina-nav:unsized") };
  });
ok("the adopters are found in the tree (a search that finds none has measured nothing)", ADOPTERS.length >= 6,
  ADOPTERS.map((a) => a.app).join(" "));

/* ── …and the half that made the audit miss it ────────────────────────────────────────────────────
   WHO is audited above is derived from the `BinaNav.mount` call — so a screen that drew the menu's
   rows ITSELF was never in the set, and three of them were on a phone with no way into the menu at
   all: `sites` and `domains` drew a 56px rail 127px tall, `drive` parked its drawer off-canvas at
   x=404 of a 390px frame (measured on the live office, 2026-10-12, from the owner's screenshot).
   The component is now self-sufficient, but the way a screen can regress is by hand-rolling again:
   this promise fails the moment one carries the menu's own row classes without mounting it. */
const MENU_ROWS = /class="[^"]*\bbnv-(item|label|head|foot|group|scrim|burger)\b/;
const CARRIES_JS = (src) => MOUNTS(src) || src.includes("/* @bina-nav-js" + ":" + "start */");
/* One screen is allowed to carry the menu's rows without this script, and it says why: the CONSOLE
   hides its rail on a phone on purpose and answers with a bottom tab bar of its own — a second way
   into a menu that is deliberately not drawn there is not a fix, it is a contradiction. */
const OWN_NAV = ["platform-base/console/static/index.html"];
const HANDROLLED = ["apps", "platform-base"].flatMap((top) => sources(join(ROOT, top)))
  .filter((f) => /\.(html|tsx)$/.test(f))
  .filter((f) => MENU_ROWS.test(readFileSync(f, "utf8")))
  .filter((f) => !CARRIES_JS(readFileSync(f, "utf8")))
  .map((f) => relative(ROOT, f).split("\\").join("/"))
  .filter((f) => !OWN_NAV.includes(f));
ok("every screen that carries the side menu's rows also carries the component's script — it mounts "
  + "it, or the script ADOPTS the menu the screen drew (one behaviour, every app)",
  HANDROLLED.length === 0, HANDROLLED.join(" ") || "none missing");

/* Some apps mount into an element that is not called #sideNav — the contract is the CONTAINER and
   the mount, not the name. The check below reads the id out of the mount call instead of assuming. */
function mountTargetId(js, html) {
  const ids = [
    ...js.matchAll(/getElementById\(['"]([A-Za-z0-9_-]+)['"]\)/g),
    ...js.matchAll(/\$\("#([A-Za-z0-9_-]+)"\)/g),
  ].map((m) => m[1]);
  /* The menu mounts into the page's ONE <aside> — so the id that matters is the id that is an
     aside in the markup, not the first element the script happens to look up (notifications
     looks up a toast div long before it looks up its menu). */
  for (const id of ids) if (new RegExp(`<aside[^>]*id="${id}"`).test(html)) return id;
  /* Nothing matched an <aside>: either the page mounts into `sideNav` (the convention all five
     HTML apps follow) or the aside is reached by a ref, as a React app must. Never the first id
     the file happens to look up — that is how this check once "found" a toast div. */
  return html.includes('id="sideNav"') ? "sideNav" : (ids[0] || "sideNav");
}
const HAND_BUILT = ['class="bnv-item', "class='bnv-item", 'class="bnv-head', 'class="bnv-scroll', 'class="bnv-foot'];
for (const a of ADOPTERS) {
  const js = readFileSync(join(ROOT, a.js), "utf8");
  const html = readFileSync(join(ROOT, a.html), "utf8");
  ok(`${a.app} declares its menu through BinaNav.mount`,
    js.includes("BinaNav.mount(") || (js.includes("BinaNav") && /\.mount\(/.test(js)));
  const handJs = HAND_BUILT.filter((h) => js.includes(h));
  ok(`${a.app} builds no menu rows of its own`, handJs.length === 0, handJs.join(" "));
  const handHtml = HAND_BUILT.filter((h) => html.includes(h));
  ok(`${a.app}'s page carries no menu markup`, handHtml.length === 0, handHtml.join(" "));
  const target = mountTargetId(js, html);
  ok(`${a.app}'s page has the one element the menu is mounted into`,
    new RegExp(`id="${target}"[^>]*>\\s*</aside>`).test(html)      // plain HTML
    || new RegExp(`<aside[^>]*id="${target}"[^>]*></aside>`).test(html)
    || new RegExp(`<aside[^>]*id="${target}"[^>]*/>`).test(html), target);   // JSX, self-closing
  if (a.sized !== false) {
    ok(`${a.app}'s page lets the container decide the size (bnv-host + appgrid)`,
      html.includes('class="bnv-host"') && html.includes("appgrid"));
  }
}

console.log(fails ? `\n${fails} broken promise(s).` : "\nall promises kept.");
process.exit(fails ? 1 : 0);
