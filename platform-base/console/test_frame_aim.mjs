#!/usr/bin/env node
/* test_frame_aim.mjs — a frame already on the page is re-aimed with no entry in the page's back list (DGO-2677).
 *
 *     node platform-base/console/test_frame_aim.mjs
 *
 * The failure this guards, measured 2026-12-05 on the public console at 375×812: the shell re-aimed its one kept
 * frame with `f.src = …`, and a frame on the page navigated that way is an entry in the page's one back list (HTML
 * «navigate»: a replace only for the same URL from the same origin). Every app opened after the first needed two
 * backs, and Documents → home → Files → back showed Documents under «קבצים». The desk's windows were re-aimed the
 * same way (a wake, an answer, `about:blank` on sleep). app.js `aimFrame` puts the frame back on the page at its new
 * address — a frame put on the page holds only its first about:blank, and leaving that is always a replace — after
 * sending a frame that shows a page to about:blank with `location.replace`, so that the page's own «Leave site?»
 * guard (a Files upload, a recording, Mail's unsaved rules) is asked by the browser as `src =` used to let it be.
 *
 * This holds the half a node process can, on a model page whose frames record every navigation and whether it was an
 * entry: what aimFrame does (no entry, ever; the same element, back in its place, its `src` the new address; a page
 * that stays keeps its frame; the blank in between reaches none of the frame's own listeners; the newest aim wins),
 * the shell's showEmbed going through it, and — read mechanically from every script the console serves — that no
 * other code sets a frame's address on the page. The live half (a headless Chromium, two origins, the walk the
 * owner's phone makes, the guard's dialog) is scripts/ui-coverage/frame-back.mjs.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const STATIC = path.join(HERE, "static");
const app = fs.readFileSync(path.join(STATIC, "app.js"), "utf8");
// a top-level function of app.js, whole, by its name — or nothing
const fnOf = (name) => {
  const start = app.indexOf(`function ${name}(`);
  const end = start < 0 ? -1 : app.indexOf("\n}\n", start);
  return start < 0 || end < 0 ? "" : app.slice(start, end + 2);
};

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) bad++;
  console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : `\n        got  ${JSON.stringify(got)}\n        want ${JSON.stringify(want)}`}`);
};
if (!fnOf("aimFrame") || !fnOf("showEmbed")) {
  console.log("FAIL  static/app.js has no top-level aimFrame / showEmbed");
  process.exit(1);
}
const { aimFrame } = new Function(`${fnOf("aimFrame")}\nreturn { aimFrame };`)();

// ── a page, as small as aimFrame needs it ──────────────────────────────────────────────────────────────
// Elements in a tree, with listeners; a load is dispatched as a browser does it: down through the ancestors'
// capturing listeners, then the frame's own (its `onload` first), and `stopImmediatePropagation` ends it.
class El {
  constructor(tag, page = false) { this.tag = tag; this.page = page; this.parentNode = null; this.children = []; this.ls = []; }
  get isConnected() { return this.page || (!!this.parentNode && this.parentNode.isConnected); }
  get nextSibling() { const s = this.parentNode && this.parentNode.children; return s ? s[s.indexOf(this) + 1] || null : null; }
  get listening() { return this.ls.length; }
  addEventListener(type, fn, capture) { this.ls.push({ type, fn, capture: !!capture }); }
  removeEventListener(type, fn, capture) { this.ls = this.ls.filter((l) => !(l.type === type && l.fn === fn && l.capture === !!capture)); }
  appendChild(c) { return this.insertBefore(c, null); }
  insertBefore(c, ref) {
    if (c.parentNode) c.parentNode.removeChild(c);
    const i = ref ? this.children.indexOf(ref) : this.children.length;
    if (i < 0) throw new Error("insertBefore: the reference is not a child");
    this.children.splice(i, 0, c); c.parentNode = this;
    if (c.isConnected && c.inserted) c.inserted();
    return c;
  }
  removeChild(c) {
    const i = this.children.indexOf(c);
    if (i < 0) throw new Error("removeChild: not a child");
    this.children.splice(i, 1); c.parentNode = null;
    if (c.removed) c.removed();
    return c;
  }
}
// A frame: the page it shows (`href`, and whether it is another origin's — then its location cannot be read), the
// navigation on its way, and a log of what happened. `src` set while it is on the page is a navigation that is an
// ENTRY; put on the page with an address, its first load is a replace; `location.replace` is a replace and asks the
// page first — a page with `guard` set to "stay" is one whose person answered «stay» to «Leave site?».
const SHELL = "https://console.example";
class Frame extends El {
  constructor(href = "about:blank", other = false) {
    super("iframe"); this.attr = null; this.log = []; this.shows = { href, other }; this.coming = null; this.guard = null;
    this.onload = () => this.log.push("its own load: " + this.shows.href);
  }
  get src() { return this.attr || ""; }
  set src(v) {
    this.attr = String(v);
    if (this.isConnected) { this.log.push("navigated ON the page: an entry"); this.leave(this.attr); } else this.log.push("set off the page");
  }
  getAttribute(n) { return n === "src" ? this.attr : null; }
  inserted() {                              // a new window, on its first about:blank
    this.shows = { href: "about:blank", other: false };
    if (this.attr && this.attr !== "about:blank") { this.log.push("first load: " + this.attr); this.coming = this.attr; }
    else this.load();                       // about:blank is there at once, and says so
  }
  removed() { this.log.push("off the page"); this.coming = null; }
  get contentWindow() {
    const f = this, no = () => { throw new Error("cross-origin"); };
    if (f.shows.other) return { location: { get href() { return no(); }, get pathname() { return no(); }, get search() { return no(); }, replace: (u) => f.leave(u, "replace") } };
    return { location: { href: f.shows.href, pathname: new URL(f.shows.href, SHELL).pathname, search: "", replace: (u) => f.leave(u, "replace") } };
  }
  leave(u, how) {
    if (how) this.log.push("asked to leave for " + u);
    if (this.guard === "stay") { this.log.push("the page stayed"); return; }
    this.coming = u;
  }
  commit() {                                // the browser commits what is on its way, and the load is dispatched
    if (!this.coming) return;
    const u = this.coming; this.coming = null;
    this.shows = { href: u, other: /^https?:/.test(u) && !u.startsWith(SHELL) };
    this.load();
  }
  own(href, other) { this.shows = { href, other }; this.load(); }   // the page goes somewhere by itself
  load() {
    const e = { type: "load", target: this, stopped: false, stopImmediatePropagation() { this.stopped = true; } };
    const down = []; for (let n = this.parentNode; n; n = n.parentNode) down.unshift(n);
    for (const n of down) for (const l of n.ls.slice()) { if (l.type === "load" && l.capture) l.fn(e); if (e.stopped) return; }
    if (this.onload) this.onload(e);
    for (const l of this.ls.slice()) { if (l.type === "load") l.fn(e); if (e.stopped) return; }
  }
}
// the shell's frame inside its pane, and a window's: its frame with the window's card after it
function page(frame) {
  const body = new El("body", true);
  const pane = body.appendChild(new El("div"));
  const was = frame.shows;
  pane.appendChild(frame); frame.shows = was; frame.coming = null;   // already showing its page
  const card = pane.appendChild(new El("div"));
  frame.log = [];
  return { body, pane, frame, card };
}
const entries = (f) => f.log.filter((l) => l.includes("an entry")).length;
const DOCS = "https://my-docs.example/";

{ // the very first aim: a frame still on its first about:blank
  const { pane, frame, card } = page(new Frame());
  aimFrame(frame, "/a/drive/");
  check("a frame on its about:blank is put on its address at once, with no entry", [entries(frame), frame.src], [0, "/a/drive/"]);
  check("…the same element, back in its place, before the card", [pane.children[0] === frame, frame.nextSibling === card, pane.children.length], [true, true, 2]);
  check("…loading once, as a first load", frame.log, ["off the page", "set off the page", "first load: /a/drive/"]);
}
{ // a frame that shows an app of another origin — the measured case — re-aimed at Files
  const { pane, frame } = page(new Frame(DOCS, true)); frame.attr = DOCS;
  aimFrame(frame, "/a/drive/");
  check("a frame that shows a page is first asked to leave, by a replace", frame.log, ["asked to leave for about:blank"]);
  check("…and keeps its page and its address until it has left", [frame.src, frame.shows.href], [DOCS, DOCS]);
  frame.commit();                           // it left: its about:blank
  check("…once it left, it is put on the new address: no entry, the blank's load heard by none of its own listeners",
    [entries(frame), frame.src, pane.children[0] === frame, frame.log.includes("its own load: about:blank")], [0, "/a/drive/", true, false]);
  frame.commit();
  check("…and the app's own load is its own", frame.log.slice(-1), ["its own load: /a/drive/"]);
}
{ // the page guards work and its person stays
  const { frame } = page(new Frame("/a/drive/upload")); frame.attr = "/a/drive/"; frame.guard = "stay";
  aimFrame(frame, "/a/mail/");
  check("a page whose person stays keeps its frame: no entry, the same address", [entries(frame), frame.src, frame.shows.href, frame.log], [0, "/a/drive/", "/a/drive/upload", ["asked to leave for about:blank", "the page stayed"]]);
  frame.guard = null; frame.own("/a/drive/done", false);
  check("…and its own next load is its own, never taken for the blank", [frame.src, frame.log.slice(-1)[0]], ["/a/drive/", "its own load: /a/drive/done"]);
}
{ // the page was still loading when the person moved on: its own load comes first, the blank after
  const { frame } = page(new Frame(DOCS, true)); frame.attr = DOCS;
  aimFrame(frame, "/a/drive/");
  frame.own(DOCS, true);                    // the page's own load, during the leave
  check("a load of the page itself during the leave is the page's own", frame.log.slice(-1), ["its own load: " + DOCS]);
  frame.commit();
  check("…and the frame still takes its address once it left, with no entry", [entries(frame), frame.src, frame.log.includes("its own load: about:blank")], [0, "/a/drive/", false]);
}
{ // a stay, then another aim: one wait per frame
  const { pane, frame } = page(new Frame("/a/drive/upload")); frame.attr = "/a/drive/"; frame.guard = "stay";
  aimFrame(frame, "/a/mail/"); aimFrame(frame, "/a/mail/");
  check("a frame waits for one address at a time — the newest", pane.listening, 1);
  frame.guard = null; aimFrame(frame, DOCS); frame.commit();
  check("…and leaves for it once its person lets it", [entries(frame), frame.src, pane.listening], [0, DOCS, 0]);
}
{ // a window closed while its frame waits: the wait goes with it, and a later aim off the page leaves nothing behind
  const { body, pane, frame } = page(new Frame("/a/drive/upload")); frame.attr = "/a/drive/"; frame.guard = "stay";
  aimFrame(frame, "/a/mail/");
  body.removeChild(pane);
  check("the wait is on the window's own part of the page, not on the page", [pane.listening, body.listening], [1, 0]);
  aimFrame(frame, "about:blank");
  check("…and an aim of a frame no longer on the page drops it", [pane.listening, frame.src], [0, "about:blank"]);
}
{ // the page guards work and its person leaves: as any other page
  const { frame } = page(new Frame("/a/drive/upload")); frame.attr = "/a/drive/";
  aimFrame(frame, "/a/mail/"); frame.commit();
  check("a page whose person leaves: the new address, no entry", [entries(frame), frame.src], [0, "/a/mail/"]);
}
{ // two aims while the frame is still leaving: the newest wins, the blank is swallowed once
  const { frame } = page(new Frame(DOCS, true)); frame.attr = DOCS;
  aimFrame(frame, "/a/drive/"); aimFrame(frame, "/a/mail/");
  frame.commit();
  check("two aims during one leave: the frame takes the newest, with no entry", [entries(frame), frame.src, frame.log.filter((l) => l.startsWith("first load")).length], [0, "/a/mail/", 1]);
  check("…and the blank reached none of its own listeners", frame.log.includes("its own load: about:blank"), false);
}
{ // sleep: a page let go of
  const { frame } = page(new Frame("/a/mail/")); frame.attr = "/a/mail/";
  aimFrame(frame, "about:blank"); frame.commit();
  check("about:blank is no entry either, and `src` says it", [entries(frame), frame.getAttribute("src")], [0, "about:blank"]);
}
{ // a window still being built: its pane is not on the page yet
  const pane = new El("div"); const f = new Frame(); pane.appendChild(f); f.log = [];
  aimFrame(f, "/a/drive/");
  check("a frame not on the page gets its address and nothing loads", [f.src, f.parentNode === pane, f.log], ["/a/drive/", true, ["set off the page"]]);
}
{ // no parent at all
  const f = new Frame();
  aimFrame(f, "/a/drive/");
  check("a frame with no parent gets its address", [f.src, f.parentNode, entries(f)], ["/a/drive/", null, 0]);
}
{ // the old way, on the same page: the model sees the entry the owner's phone met
  const { frame } = page(new Frame(DOCS, true)); frame.attr = DOCS;
  frame.src = "/a/drive/";
  check("(the model) `src` set on a frame on the page IS an entry", entries(frame), 1);
}

// ── the shell's frame goes through it: showEmbed, as shipped ──────────────────────────────────────────
{
  const { pane, frame } = page(new Frame(DOCS, true)); frame.attr = DOCS;
  const panes = { "#embedwrap": { classList: { remove() {}, add() {} } }, "#content": { classList: { remove() {}, add() {} } } };
  frame.dataset = {};
  const env = { $: (s) => (s === "#frame" ? frame : panes[s]), aimFrame, watchFrameRoute() {}, syncShellSearch() {}, themeIntoFrame() {}, officeLinksIntoFrame() {}, frameAllowInto() {} };
  const names = Object.keys(env);
  const { showEmbed } = new Function(...names, `${fnOf("showEmbed")}\nreturn { showEmbed };`)(...names.map((k) => env[k]));
  showEmbed("/a/drive/"); frame.commit();
  check("showEmbed: Documents → Files on the shell's one frame is no entry", [entries(frame), frame.src, pane.children[0] === frame], [0, "/a/drive/", true]);
  check("…and the shell's load handler hears Files, not the blank between", frame.dataset.loaded, "");
  frame.commit();
  check("…then Files' own load", frame.dataset.loaded, "/a/drive/");
  showEmbed(DOCS); frame.commit(); frame.commit();
  check("…and back to Documents, no entry either", [entries(frame), frame.src], [0, DOCS]);
}

// ── what the shell's frame lets an app ask for (DGO-3149): frameAllowInto, as shipped ─────────────────────────────
{
  const constLine = (name) => (app.match(new RegExp(`^const ${name} = .*;$`, "m")) || [""])[0];
  const MODULES = [
    { id: "bina-claude", embed: "/a/bina-claude/", clipboard: "read" },
    { id: "drive", embed: "/a/drive/" },
    { id: "bina-claude.mac", embed: "/a/bina-claude.mac/" },
    { id: "reader", embed: "/a/reader", clipboard: "read" },      // a mount written without its closing slash
  ];
  const location = { href: "http://console.localhost/#/m/drive" };
  const { frameAllowInto } = new Function("MODULES", "location",
    `${fnOf("joinEmbed")}\n${constLine("FRAME_ALLOW")}\n${fnOf("frameAllow")}\n${fnOf("moduleAt")}\n${fnOf("frameAllowInto")}\nreturn { frameAllowInto };`)(
    MODULES, location);
  const f = { attrs: { allow: "x" }, sets: 0, getAttribute(k) { return this.attrs[k]; }, setAttribute(k, v) { this.attrs[k] = v; this.sets++; } };
  const read = () => / clipboard-read ([^;]+)$/.exec(f.attrs.allow)?.[1];
  frameAllowInto(f, "/a/bina-claude/");
  check("an app that declares it reads the clipboard: its frame may ask", read(), "*");
  frameAllowInto(f, "/a/drive/folder/5");
  check("any other app: its frame may not (said, not left out — the console's own origin has it by default)", read(), "'none'");
  frameAllowInto(f, "/a/bina-claude.mac/");
  check("a linked office's copy of that app is another tile: it may not", read(), "'none'");
  frameAllowInto(f, "/a/reader/page");
  check("a mount without its closing slash still holds its own pages", read(), "*");
  frameAllowInto(f, "/a/reader-x/");
  check("…and not an app whose name only begins the same", read(), "'none'");
  frameAllowInto(f, "/a/bina-claude-x/");
  check("…nor a page under a name that begins like the app's", read(), "'none'");
  const n = f.sets; frameAllowInto(f, "/a/drive/");
  check("the same answer again sets nothing (a set `allow` is no navigation, but no write is cheaper)", f.sets, n);
  check("…and the rest stays as it was for every app", f.attrs.allow.startsWith("camera *; microphone *; display-capture *; fullscreen *; autoplay *; clipboard-write *"), true);
}

// ── every script the console serves: no address set on a frame on the page but through aimFrame ──────────
// What counts as setting an address: `.src =`, `.srcdoc =`, `setAttribute("src"|"srcdoc", …)`, and a frame's window
// sent somewhere (`contentWindow.location =`, `.href =`, `.assign(`, `.replace(`) — each a navigation of a frame on the
// page. Two places may: aimFrame itself, and an element MADE in the same function (`document.createElement(…)` or
// `h(…)`) that is given its address before it is put anywhere — an image is no navigation, and a new frame's first
// load is a replace (app.js silentSignIn).
const WRITE = /(\b[\w$.]+?)\.(?:src|srcdoc)\s*=(?!=)|(\b[\w$.]+?)\.setAttribute\(\s*["'](?:src|srcdoc)["']|\bcontentWindow\.location(?:\.href)?\s*=(?!=)|\bcontentWindow\.location\.(?:assign|replace)\(/g;
const code = (src) => src.replace(/\/\*[\s\S]*?\*\//g, (c) => c.replace(/[^\n]/g, " ")).replace(/(^|[^:"'])\/\/[^\n]*/g, "$1");
function scan(file, text) {
  const src = code(text);
  const found = [];
  for (const m of src.matchAll(WRITE)) {
    const line = src.slice(0, m.index).split("\n").length;
    const before = src.slice(0, m.index);
    const fnStart = Math.max(before.lastIndexOf("function "), 0);
    const fnText = src.slice(fnStart, m.index);
    if (/^function aimFrame\(/.test(src.slice(fnStart))) { found.push({ file, line, how: "aimFrame" }); continue; }
    const v = (m[1] || m[2] || "").split(".").pop();
    const made = v && new RegExp(`(?:const|let|var)\\s+${v}\\s*=\\s*(?:document\\.createElement|h)\\(`).exec(fnText);
    const put = made && new RegExp(`(?:appendChild|insertBefore|append|prepend|replaceWith|after|before)\\(\\s*${v}\\b`).test(fnText.slice(made.index));
    found.push({ file, line, how: made && !put ? "made here" : "ON THE PAGE", text: text.split("\n")[line - 1].trim() });
  }
  return found;
}
const files = fs.readdirSync(STATIC).filter((f) => f.endsWith(".js")).sort();
const writes = files.flatMap((f) => scan(f, fs.readFileSync(path.join(STATIC, f), "utf8")));
const onPage = writes.filter((w) => w.how === "ON THE PAGE");
// the callers, read from code only (a comment that names aimFrame is not a caller), the definition left out
const calls = files.reduce((n, f) => n + (code(fs.readFileSync(path.join(STATIC, f), "utf8")).match(/(?<!function )\baimFrame\(/g) || []).length, 0);
console.log(`\nread ${files.length} scripts: ${writes.length} address writes (${writes.filter((w) => w.how === "aimFrame").length} in aimFrame, ` +
  `${writes.filter((w) => w.how === "made here").length} on an element made in place), ${calls} aimFrame calls`);
check("no script sets an address on a frame that is on the page", onPage.map((w) => `${w.file}:${w.line}  ${w.text}`), []);
// the shell's frame (1) and the desk's windows (an app, an own host ×3, about:blank ×3) — fewer means the scan lost them
check("every caller goes through aimFrame (the shell's showEmbed and the desk's seven)", calls >= 8, true);
// …and the scan finds what it is for: the eight callers as they were before aimFrame (DGO-2677), verbatim
const BEFORE = `function showEmbed(url, service) {
  f.src = url;
}
function loadFrame(w) {
  if (md) openWinOnDomain(w, md, true); else if (w.ext.ask) askOwnHost(w, true); else if (w.frame) w.frame.src = extSrc(w);
  w.frame.src = urlFor(m, w.route);
}
function openWinOnDomain(w, m, opening) {
        if (was || w.frame.getAttribute("src") !== extSrc(w)) w.frame.src = extSrc(w);
}
async function askOwnHost(w, opening) {
    if (need === "ok" && !off && (was || w.frame.getAttribute("src") !== extSrc(w))) w.frame.src = extSrc(w);
}
function guardFrame(w, gesture) {
      if (w.frame && w.frame.getAttribute("src")) w.frame.src = "about:blank";
}
function sleepWin(w) {
    try { w.frame.src = "about:blank"; } catch (e) { /* ignore */ }
}
function takeOver() {
    if (f && f.getAttribute("src") && f.getAttribute("src") !== "about:blank") f.src = "about:blank";
}
function silentSignIn(src) {
    const f = document.createElement("iframe");
    f.src = src;
    document.body.appendChild(f);
}
function late() {
    const f = document.createElement("iframe");
    document.body.appendChild(f);
    f.src = "/a/x/";
    f.contentWindow.location.href = "/a/y/";
    // f.src = "/a/z/" is a comment, not a write
}`;
check("(the scan) the eight callers before aimFrame are all found, and a frame made and put first is not excused",
  scan("before", BEFORE).map((w) => w.how), [...Array(8).fill("ON THE PAGE"), "made here", "ON THE PAGE", "ON THE PAGE"]);

console.log(bad ? `\n${bad} FAILED` : "\nall passed");
process.exit(bad ? 1 : 0);
