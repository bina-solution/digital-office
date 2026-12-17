#!/usr/bin/env node
/* test_frame_fallback.mjs — when the shell's frame gets the «did not answer» card, and when it is waited on.
 *
 *     node platform-base/console/test_frame_fallback.mjs
 *
 * The failure this guards, measured 2026-11-28 by the all-screens check (context/private/reports/all-screens sweep 2026-11-28.md,
 * issues/a-linked-offices-tile-on-the-public-console-ends-on-did-not-answer-when-its-host-is-slower-than-2-5-s.yaml):
 * on the public console at 390×844, `#/m/entities.hp-laptop` showed «לא ענתה» at 8.5 s and kept it, while its frame
 * went on loading behind the card. 2.5 s after showEmbed, externalFallback read the frame's FIRST about:blank, which
 * is same-origin, as an empty page. A frame is empty only once its own load has fired.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "static/app.js"), "utf8");
// a top-level function, whole, by its name — or nothing
const fnOf = (name) => {
  const start = src.indexOf(`function ${name}(`);
  const end = start < 0 ? -1 : src.indexOf("\n}\n", start);
  return start < 0 || end < 0 ? "" : src.slice(start, end + 2);
};
const constOf = (name) => (src.match(new RegExp(`^const ${name} = .*;$`, "m")) || [""])[0];
const parts = { FRAME_WAIT_MS: constOf("FRAME_WAIT_MS"), externalFallback: fnOf("externalFallback"), aimFrame: fnOf("aimFrame"), showEmbed: fnOf("showEmbed") };
const missing = Object.keys(parts).filter((k) => !parts[k]);
if (missing.length) {
  console.log(`FAIL  static/app.js has no top-level ${missing.join(", ")}`);
  process.exit(1);
}

const M = { id: "entities.hp-laptop" };
const URL_ = "https://entities.hp-laptop.console.example/";
// A frame as the shell sees it: `doc` is what contentDocument gives (null once a cross-origin page committed),
// and `load()` fires the frame's own load event: its `onload` first, then its listeners, as a browser does.
function frameOf(doc) {
  const listeners = [];
  const f = { dataset: {}, onload: null, src: "", contentDocument: doc,
              contentWindow: { location: { pathname: "/", search: "" } },
              addEventListener: (type, fn, opts) => { if (type === "load") listeners.push({ fn, once: !!(opts && opts.once) }); },
              load() { if (f.onload) f.onload(); for (const l of listeners.splice(0)) { l.fn(); if (!l.once) listeners.push(l); } } };
  return f;
}
// the shell's two panes, by their `hidden` class
const pane = () => { const cls = new Set(); return { cls, classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) } }; };
const BLANK = { location: { href: "about:blank" }, body: { childElementCount: 0 } };
const APP = { location: { href: "https://console.example/a/drive/" }, body: { childElementCount: 3 } };

// The shipped functions over one frame and a clock run by hand: `at(ms)` runs every timer due by then.
function shell(frame, { hash = M.id, refused = false } = {}) {
  const timers = []; let now = 0; const cards = [];
  const panes = { "#embedwrap": pane(), "#content": pane() };
  const env = {
    $: (sel) => (sel === "#frame" ? frame : panes[sel] || pane()),
    setTimeout: (fn, ms) => { timers.push({ at: now + ms, fn }); },
    parseModuleHash: () => (hash ? ["m", hash] : null),
    BinaModuleRef: { resolve: (_mods, id) => ({ id }) },
    MODULES: [],
    // as the shell's: what /api/frame-check said of this address's origin — kept only when it refused (#63)
    frameKnown: () => (refused ? { verdict: "refused", why: "X-Frame-Options: SAMEORIGIN" } : null),
    // as the shell's: the card in #content, the frame's pane hidden
    renderExternalNotice: (m) => { cards.push({ id: m.id, at: now }); panes["#embedwrap"].classList.add("hidden"); panes["#content"].classList.remove("hidden"); },
    watchFrameRoute() {}, syncShellSearch() {}, themeIntoFrame() {}, officeLinksIntoFrame() {}, frameAllowInto() {},
  };
  const names = Object.keys(env);
  const api = new Function(...names, `${Object.values(parts).join("\n")}\nreturn { externalFallback, showEmbed };`)(
    ...names.map((k) => env[k]));
  const at = (ms) => {
    for (;;) {
      timers.sort((a, b) => a.at - b.at);
      const t = timers[0];
      if (!t || t.at > ms) break;
      timers.shift(); now = t.at; t.fn();
    }
    now = ms;
  };
  // what openOnDomain does: the frame, then the fallback 2.5 s later
  const open = () => { api.showEmbed(URL_); env.setTimeout(() => api.externalFallback(M, URL_), 2500); };
  const framed = () => !panes["#embedwrap"].classList.contains("hidden") && panes["#content"].classList.contains("hidden");
  return { api, at, open, cards, framed, setHash: (h) => { hash = h; } };
}

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) bad++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `\n        got  ${JSON.stringify(got)}\n        want ${JSON.stringify(want)}`}`);
};

{ // the measured case: the host answers at 8 s, after the 2.5 s look
  const f = frameOf(BLANK); const s = shell(f);
  s.open(); s.at(2500);
  check("a frame still on its first about:blank at 2.5 s gets no card", s.cards, []);
  f.contentDocument = null; f.load(); s.at(30000);   // the nested host committed (cross-origin) and loaded
  check("…and none after its host answers late", s.cards, []);
  check("…and the frame is what shows", s.framed(), true);
}
{ // a same-origin page that loaded and is empty: the card, at the first look after its load
  const f = frameOf(BLANK); const s = shell(f);
  s.open(); s.at(1000); f.load(); s.at(2500);
  check("a frame that loaded and holds nothing gets the card at 2.5 s", s.cards, [{ id: M.id, at: 2500 }]);
}
{ // a host that never answers: the card comes, at the cap
  const f = frameOf(BLANK); const s = shell(f);
  s.open(); s.at(60000);
  const at = s.cards.map((c) => c.at);
  check("a frame that never loads gets the card once, by FRAME_WAIT_MS after the first look",
    at.length === 1 && at[0] > 2500 && at[0] <= 2500 + 20000 + 2500, true);
  check("…over the frame", s.framed(), false);
  f.contentDocument = null; f.load();
  check("a card raised over a frame that then loads gives way to it", s.framed(), true);
}
{ // …but not when the person went elsewhere, nor for another address's load
  const f = frameOf(BLANK); const s = shell(f);
  s.open(); s.at(60000); s.setHash("drive"); f.contentDocument = null; f.load(); s.setHash(M.id);
  check("a late load gives no frame back over another screen", s.framed(), false);
  const g = frameOf(BLANK); const t = shell(g);
  t.open(); t.at(60000); g.dataset.loaded = "https://other.example/"; g.onload = null; g.load();
  check("…nor for a load that is not this address's", t.framed(), false);
}
{ // the person moved on while the frame was waited on
  const f = frameOf(BLANK); const s = shell(f);
  s.open(); s.at(5000); s.setHash("drive"); s.at(60000);
  check("no card over another screen the person went to", s.cards, []);
}
{ // a cross-origin page that committed: nothing to read, it loaded
  const f = frameOf(null); const s = shell(f);
  s.open(); s.at(60000);
  check("a committed cross-origin frame gets no card", s.cards, []);
}
{ // the previous app's document is still there while the new one is on its way
  const f = frameOf(APP); const s = shell(f);
  s.open(); s.at(60000);
  check("a frame showing content gets no card", s.cards, []);
}
{ // an app that refuses a frame (exwpq.com, SAMEORIGIN — DGO-3321): its «open in a tab» card is the screen
  const f = frameOf(BLANK); const s = shell(f, { refused: true });
  s.open(); s.at(1000); f.load(); s.at(60000);
  check("a frame whose origin refused framing gets no «did not answer» card at 2.5 s", s.cards, []);
}
{ // showEmbed resets `loaded` for the new address, and its load names that address
  const f = frameOf(BLANK); f.dataset.loaded = "https://other.example/"; const s = shell(f);
  s.api.showEmbed(URL_);
  check("a new address starts as not loaded", f.dataset.loaded, "");
  f.load();
  check("its own load names it", f.dataset.loaded, URL_);
}

console.log(bad ? `\n${bad} FAILED` : "\nall passed");
process.exit(bad ? 1 : 0);
