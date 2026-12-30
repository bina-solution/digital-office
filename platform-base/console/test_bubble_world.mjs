#!/usr/bin/env node
/* test_bubble_world.mjs — «עזריה בבועה» over a world: whoever meets Azaria in «סקיי סיטי» talks to him in the home's own
 * bubble (DGO-4648, msg 9240).
 *
 *     node platform-base/console/test_bubble_world.mjs
 *
 * Two shipped files, run with a page played by hand: static/app.js's part (WORLD) — who may ask for the bubble, and what
 * is answered — and static/azaria-bubble.js's `over` — where it stands, what the world is told of him and what it is not,
 * an order done there, and a page of his that did not come. How it looks is read from a real browser (the item's bench).
 */
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url)), read = (f) => fs.readFileSync(path.join(HERE, "static", f), "utf8");
let bad = 0;
const eq = (got, want, name) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad += 1; console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); };
const soon = (ms = 0) => new Promise((r) => setTimeout(r, ms));

/* ── the shell: who may ask ── */
const app = read("app.js"), part = app.slice(app.indexOf("const WORLD_KIND"), app.indexOf("// THE PHONE'S HOME IS A LAUNCHER"));
eq(part.length > 500, true, "the shell's part is in app.js");
function shell({ desk = false, hash = "sky.dell", can = true, assist = false } = {}) {
  const heard = [], frame = (id, src) => { const f = { src, isConnected: true, shown: true, told: [], getClientRects() { return this.shown ? [1] : []; }, getBoundingClientRect: () => ({ left: 0, top: 50, width: 400, height: 700, bottom: 750 }) }; f.contentWindow = { postMessage: (m, to) => f.told.push({ ...m, to }) }; f.id = id; return f; };
  const one = frame("frame", "https://sky.dell.console/"), mods = [{ id: "sky.dell", kind: "skycity" }, { id: "mail", kind: "mail" }, { id: "bina", kind: "bina" }];
  const wins = [{ mid: "ext:sky.dell", frame: frame("w1", "https://sky.dell.console/") }, { mid: "mail", frame: frame("w2", "https://sky.dell.console/") }], cls = new Set(), at = { hash, front: wins[0], open: null, mounted: 0, mods };
  const box = { console, URL, Map, Promise, setTimeout, clearTimeout, String, location: { href: "https://console/#/m/x" }, MODULES: mods, ASSIST: assist, HOME_BAR_AGENT: "bina", $: () => one, kindOf: (m) => m.kind, ownHerd: (m) => !m.client,
    parseModuleHash: () => (at.hash ? [0, at.hash] : null), BinaModuleRef: { resolve: (l, id) => l.find((m) => m.id === id) || null }, homeModel: () => ({ kinds: mods.map((tile) => ({ tile })) }), barHolds: () => can,
    mountHomeBar: () => { at.mounted += 1; cls.add("home-bar"); }, OPEN: [], openSave: () => {}, Date, document: { documentElement: { classList: { contains: (c) => cls.has(c), toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)) } } },
    BinaBubble: { over: (w) => { at.open = w; return true; }, isOpen: () => !!at.open, close: () => { const w = at.open; at.open = null; w.closed({}); } } };
  const moved = []; box.window = { addEventListener: (k, f) => (k === "hashchange" ? moved : heard).push(f), ...(desk ? { BinaDesktop: { isOn: () => true, wm: { wins: () => wins, focused: () => at.front, modById: (id) => mods.find((m) => m.id === id) } } } : {}) }; box.BinaDesktop = box.window.BinaDesktop;
  vm.runInNewContext(part, box); const say = (f, m, o = {}) => heard.forEach((h) => h({ source: f.contentWindow, origin: "https://sky.dell.console", data: { type: "bina:azaria", ...m }, ...o }));
  return { one, wins, at, cls, say, open: box.OPEN, go: (hash) => { at.hash = hash; moved.forEach((f) => f()); } };
}
{ const s = shell(); s.say(s.one, { op: "hello" }); eq(s.one.told, [{ type: "bina:azaria", op: "can", on: true, to: "https://sky.dell.console" }], "a world on the screen asks, and is answered at its own address alone");
  s.say(s.one, { op: "open" }); eq([s.at.mounted, s.cls.has("home-bar"), s.one.told.at(-1).op], [1, false, "opened"], "the home's own bar is brought, and the home's place in the page is not");
  eq(s.at.open.box().height, 700, "the bubble is told where the world is"); s.say(s.one, { op: "open" }); eq(s.at.mounted, 1, "asked again while it is open, nothing is opened again");
  const did = s.at.open.order("צא החוצה"), n = s.one.told.at(-1).n; eq(s.one.told.at(-1).text, "צא החוצה", "a line that may be an order goes to the world"); s.say(s.one, { op: "did", n, say: "יוצא החוצה." }); eq(await did, "יוצא החוצה.", "…and what he says to it comes back");
  s.at.hash = "mail"; eq(s.at.open.box(), null, "another app on the screen: the world is not there any more"); s.at.hash = "sky.dell"; s.say(s.one, { op: "close" }); eq([s.at.open, s.one.told.at(-1).op], [null, "closed"], "the world puts it away"); }
{ const s = shell(); s.say(s.one, { op: "open" }, { origin: "https://else" }); s.say({ contentWindow: {} }, { op: "open" }); s.one.shown = false; s.say(s.one, { op: "open" }); s.one.shown = true; s.at.hash = "mail"; s.say(s.one, { op: "open" }); eq([s.at.open, s.one.told.length], [null, 0], "not another address, not another window, not a frame out of sight, not another app"); }
{ const s = shell(); s.at.mods[0].client = true; s.say(s.one, { op: "hello" }); s.say(s.one, { op: "open" }); eq([s.at.open, s.one.told.length], [null, 0], "a client's own world is not this business's, and is told nothing"); }
{ const s = shell({ can: false }); s.say(s.one, { op: "hello" }); s.say(s.one, { op: "open" }); eq([s.one.told.map((m) => m.on ?? m.op), s.at.mounted], [[false, "no"], 0], "an Azaria that cannot stand here is a no, and the world has its own card"); }
{ const s = shell({ assist: true }); s.say(s.one, { op: "hello" }); eq(s.one.told[0].on, false, "the assistant's sheet holds no world"); }
{ const s = shell({ desk: true }); s.say(s.wins[0].frame, { op: "open" }); eq([!!s.at.open, s.wins[0].frame.told.at(-1).op], [true, "opened"], "on the desk the world is a window"); s.at.front = s.wins[1]; eq(s.at.open.box(), null, "…and the bubble is there while that window is in front"); s.at.open = null; s.say(s.wins[1].frame, { op: "open" }); eq([s.at.open, s.wins[1].frame.told.length], [null, 0], "a window of another app may not ask"); }

/* ── what is open here, for the desks of the apps in it (DGO-4678) ── */
{ const s = shell(), t = Date.now(), ask = (f) => { s.say(f, { type: "bina:tiles" }); return f.told.at(-1); }; s.at.mods.push({ id: "drive.hp", kind: "drive" }, { id: "old", kind: "old" });
  s.open.push({ id: "sky.dell" }, { id: "drive.hp", route: "/secret", left: t - 4000 }, { id: "gone", left: t - 9000 }, { id: "mail", left: t - 95000 }, { id: "old", left: t - 700000 }, { id: "bina" });
  const got = ask(s.one); eq([got.tiles.length, got.open], [5, [["drive.hp", 4], ["mail", 95]]], "what he left in the last ten minutes: not the world itself, no app this console does not show, none it is not known when he left");
  eq(/secret/.test(JSON.stringify(got)), false, "and never where in it he was"); s.one.told.length = 0; s.at.mods[0].client = true; s.say(s.one, { type: "bina:tiles" }); eq(s.one.told.length, 0, "a client's own world is told nothing of it"); }
{ const s = shell({ hash: "mail" }); s.open.push({ id: "mail" }); s.go("mail"); eq(!!s.open[0].left, false, "deeper in the app he is at it still"); s.go(""); const left = s.open[0].left; eq(left > 0, true, "the home, and he left it"); await soon(5); s.go("bina"); eq(s.open[0].left, left, "…when he did, and not when he opened another two hours later"); }
{ const s = shell({ desk: true }); s.wins[0].lastFocus = 9; s.wins[1].lastFocus = 5; s.wins.push({ mid: "ext:bina", frame: {}, lastFocus: 7 }, { mid: "mail", frame: {}, sleeping: true, lastFocus: 8 }); s.say(s.wins[0].frame, { type: "bina:tiles" });
  eq(s.wins[0].frame.told.at(-1).open, [["bina", 0], ["mail", 0]], "on the desk, every window that is open, the last he touched first"); }

/* ── the bubble: over it ── */
class El { constructor() { this.kids = new Map(); this.c = new Set(); this.style = { setProperty: (k, v) => { this.style[k] = v; } }; this.on = {}; this.value = this.textContent = this.innerHTML = ""; this.hidden = false; this.offsetHeight = 0; this.dataset = {}; this.isConnected = true; this.rect = { left: 12, top: 500, right: 388, bottom: 738, width: 376, height: 238 };
  this.classList = { add: (...x) => x.forEach((y) => this.c.add(y)), remove: (...x) => x.forEach((y) => this.c.delete(y)), contains: (x) => this.c.has(x), toggle: (x, on = !this.c.has(x)) => (on ? this.c.add(x) : this.c.delete(x)) }; }
  querySelector(q) { if (!this.kids.has(q)) this.kids.set(q, new El()); return this.kids.get(q); } querySelectorAll() { return []; } addEventListener(k, f) { (this.on[k] = this.on[k] || []).push(f); } get firstElementChild() { return this.querySelector(":first"); }
  getAttribute() { return null; } appendChild(x) { return x; } before() {} remove() { this.isConnected = false; } blur() {} focus() {} closest() { return null; } replaceChildren() {} getBoundingClientRect() { return this.rect; } get scrollHeight() { return 24; } }
function bubble({ url = "https://azaria/", v = 3 } = {}) {
  const doc = Object.assign(new El(), { documentElement: new El(), body: new El(), createElement: () => { const e = new El(); e.contentWindow = { postMessage: (m) => posted.push(m) }; made.push(e); return e; }, activeElement: null }), on = {}, posted = [], made = [], full = [], store = () => ({ getItem: () => null, setItem() {}, removeItem() {} });
  const root = { console, document: doc, URL, Map, Set, Promise, Date, JSON, Math, setTimeout, clearTimeout, setInterval, clearInterval, requestAnimationFrame: (f) => setTimeout(f, 0), performance, localStorage: store(), sessionStorage: store(), innerHeight: 800, location: { href: "https://console/" }, matchMedia: () => ({ matches: true }), getComputedStyle: () => ({}),
    history: { state: null, pushState(s) { this.state = s; }, back() { this.state = null; } }, addEventListener: (k, f) => { (on[k] = on[k] || []).push(f); }, AzariaMoves: { thanks: 1 }, navigator: {} }; root.window = root.globalThis = root;
  vm.runInNewContext(read("azaria-bubble.js"), root); const told = [], at = { left: 0, top: 50, width: 400, height: 700, bottom: 750 }, w = { here: true, answers: "", asked: [], box() { return this.here ? at : null; }, told: (m) => told.push(m), order(t) { this.asked.push(t); return Promise.resolve(this.answers); }, closed: (m) => told.push({ op: "closed", ...m }) };
  const b = root.BinaBubble.mount({ html: "<div></div>", agent: { id: "bina" }, sig: "1", t: (he) => he, can: () => true, door: async () => { if (!url) await soon(40); return url ? { url } : { why: "off" }; }, full: (id) => full.push(id), enter() {}, gesture() {} });
  const his = (m) => on.message.forEach((f) => f({ source: b.page.contentWindow, origin: "https://azaria", data: { type: "azaria:bubble", ...m } })), write = (t) => { b.box.value = t; b.send.on.click.forEach((f) => f()); };
  return { root, b, w, told, posted, full, his, write, come: async () => { await soon(5); if (b.page) his({ op: "ready", v }); } };
}
{ const { root, b, w, told, posted, his, write, come, full } = bubble(); eq(root.BinaBubble.over(w), true, "the bubble opens over the world"); eq([b.open, root.document.documentElement.classList.contains("over-world")], [true, true], "open, and over it"); await come();
  eq([b.bar.style["--ow-w"], b.bar.style["--ow-b"]], ["400px", "50px"], "at the foot of the world's frame, as wide as it"); b.height = 5000; his({ op: "state", id: "s-12345678", height: 5000, seq: 1 }); eq(parseInt(b.stage.style.height, 10) <= 700 * 0.54, true, "however long the talk, he is seen: the world keeps its upper part");
  await soon(130); eq(told.find((m) => m.op === "top"), { op: "top", top: 0.643, left: 0.03, right: 0.97 }, "the world is told where the bubble begins");
  w.answers = "יוצא החוצה."; write("צא החוצה"); await soon(20); eq([w.asked, posted.filter((m) => m.op === "send").length, b.note.textContent, b.open], [["צא החוצה"], 0, "יוצא החוצה.", true], "an order is done there, goes into no conversation, and the bubble stays");
  w.answers = ""; write("מה יש לי היום ביומן"); await soon(20); eq(posted.filter((m) => m.op === "send").map((m) => m.text), ["מה יש לי היום ביומן"], "what is no order goes to Azaria"); for (const t of ["א".repeat(300), "כמה כסף יש בחשבון?", "תכתוב לדנה שהפגישה של מחר נדחית לשעה שש"]) { write(t); await soon(20); } eq([w.asked, posted.filter((m) => m.op === "send").length], [["צא החוצה", "מה יש לי היום ביומן"], 4], "a long line, or one that asks, is told to nobody but him");
  b.rec = { kind: "audio", stream: {} }; w.here = false; await soon(130); root.BinaBubble.close(); eq(b.open, true, "in mid-word nothing of the world puts it away: what is being said is not lost"); b.rec = null; w.here = true;
  his({ op: "state", id: "s-12345678", working: true, height: 90, seq: 2, title: "יומן", said: "סוד" }); his({ op: "body", role: "a", r: { move: "thanks", energy: 0.4, sure: 0.8 } }); his({ op: "body", role: "a", r: { move: "nosuch", energy: 1 } });
  eq(told.filter((m) => m.op === "state").at(-1), { op: "state", does: "works" }, "the world is told that he works"); eq(told.filter((m) => m.op === "body"), [{ op: "body", role: "a", move: "thanks", energy: 0.4, sure: 0.8 }], "and how he moves"); eq(/סוד|יומן/.test(JSON.stringify(told)), false, "never what the two said to each other");
  root.BinaBubble.close(); eq([b.open, b.over, root.document.documentElement.classList.contains("over-world"), told.at(-1).op, full.length], [false, null, false, "closed", 0], "put away, it is the home's again"); const n = told.length; his({ op: "state", id: "s-12345678", working: false, height: 90, seq: 3 }); eq(told.length, n, "and the world is told nothing more"); root.BinaBubble.drop(); }
{ const { root, b, w, told, come } = bubble(); root.BinaBubble.over(w); await come(); w.here = false; await soon(130); eq([b.open, told.at(-1).op], [false, "closed"], "the world left the screen: the bubble goes with it"); root.BinaBubble.drop(); }
{ const { root, b, w, told, full, write } = bubble({ url: "" }); b.box.value = ""; root.BinaBubble.over(w); write("שלום עזריה"); await soon(90); eq([told.at(-1), full.length, b.open], [{ op: "closed", why: "off", words: "שלום עזריה" }, 0, false], "his page did not come: the words go to the world's own card, and his app does not take the world away"); root.BinaBubble.drop(); }
{ const { root, w } = bubble(); w.here = false; eq(root.BinaBubble.over(w), false, "over nothing it does not open"); root.BinaBubble.drop(); }
const css = read("azaria-bubble.css");
eq([/html\.over-world \.hbar\{[^}]*pointer-events:none/.test(css), /html\.over-world \.hbar \.hb-pill\{pointer-events:auto/.test(css), /html\.over-world \.hb-scrim\{display:none\}/.test(css)], [true, true, true], "round the pill the touch is the world's, and nothing is veiled");
console.log(bad ? `test_bubble_world: ${bad} FAILED` : "test_bubble_world: ok"); process.exit(bad ? 1 : 0);
