#!/usr/bin/env node
/* test_own_frame.mjs — an app that draws its own window bar (static/own-frame.js, DGO-3149), without a browser.
 *
 *     node platform-base/console/test_own_frame.mjs
 *
 * The numbers are Claude Desktop's, measured on its display (920×816) on 2026-12-10: a caption 44 px high, and three
 * round 24-px buttons whose centres stand at 823, 860 and 897 — 97, 60 and 23 px from the right edge, 37 apart. The
 * declaration in apps/bina-claude/app.json gives each button its 37-px column, the close one out to the edge.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "static/own-frame.js"), "utf8");
const win = {};
new Function("window", "globalThis", src)(win, win);
const { frameOf, hit, appPoint, hook } = win.BinaOwnFrame;

let bad = 0;
const check = (name, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) bad++;
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok ? "" : `\n     got  ${JSON.stringify(got)}\n     want ${JSON.stringify(want)}`}`);
};

// the declaration, as the app gives it
const app = JSON.parse(fs.readFileSync(path.join(HERE, "../../apps/bina-claude/app.json"), "utf8"));
const mod = (app.routing || []).map(r => r && r.module).find(m => m && m.id === "bina-claude");
const F = frameOf(mod);
check("Claude Desktop declares its own bar", !!F, true);
check("…its caption is 44 px", F && F.caption, 44);

// what is where, on its 920-px display
const W = 920;
check("its «–» (centre 823)", hit(F, 823, 25, W), "min");
check("its «▢» (centre 860)", hit(F, 860, 25, W), "max");
check("its «✕» (centre 897)", hit(F, 897, 25, W), "close");
check("the corner is the ✕ (as on Windows)", [hit(F, 919, 0, W), hit(F, 920, 43, W)], ["close", "close"]);
check("between two buttons: the column's own", [hit(F, 841, 25, W), hit(F, 842, 25, W)], ["min", "max"]);
check("left of the «–»: the caption (Share, the title, the menu)", [hit(F, 790, 25, W), hit(F, 400, 25, W), hit(F, 0, 0, W)], ["caption", "caption", "caption"]);
check("below the bar: the app's own page", [hit(F, 897, 44, W), hit(F, 400, 300, W)], [null, null]);
check("off the app: nothing", [hit(F, -1, 10, W), hit(F, 921, 10, W), hit(F, 10, -1, W)], [null, null, null]);
check("a wider display: the buttons follow its right edge", [hit(F, 1600 - 23, 20, 1600), hit(F, 1600 - 97, 20, 1600), hit(F, 1600 - 140, 20, 1600)], ["close", "min", "caption"]);

// declarations that are not one
check("no frame: the desk's own bar", frameOf({ id: "x" }), null);
check("no close: not a declaration", frameOf({ frame: { caption: 40, buttons: { min: [-80, -40] } } }), null);
check("a caption of 0: not a declaration", frameOf({ frame: { caption: 0, buttons: { close: [-40, 0] } } }), null);
check("a reversed button is dropped", frameOf({ frame: { caption: 30, buttons: { close: [-40, 0], max: [-40, -80] } } }), { caption: 30, buttons: { close: [-40, 0] } });
check("a left-side set", hit(frameOf({ frame: { caption: 30, buttons: { close: [0, 30], min: [30, 60] } } }), 45, 10, 500), "min");

// the page's pixels → the stream's, as Selkies maps a pointer onto its display (its _sinkBox)
const el = (tag, w, h, box, style = {}) => ({ tagName: tag, width: w, height: h, videoWidth: tag === "VIDEO" ? w : 0, videoHeight: tag === "VIDEO" ? h : 0, style, getBoundingClientRect: () => box });
const docOf = (c, id = "videoCanvas") => ({ getElementById: x => (x === id ? c : null) });
check("a canvas drawn at three quarters, from x 10, y 5",
  appPoint(docOf(el("CANVAS", 920, 816, { left: 10, top: 5, width: 690, height: 612 })), 10 + 823 * 0.75, 5 + 25 * 0.75), { x: 823, y: 25, W: 920 });
check("a video fitted inside a wider box: the picture's own band (letterboxed 100 px each side)",
  appPoint(docOf(el("VIDEO", 920, 816, { left: 0, top: 0, width: 1120, height: 816 }), "videoStream"), 100 + 897, 25), { x: 897, y: 25, W: 920 });
check("…unless it says `fill`: the box, stretched",
  appPoint(docOf(el("VIDEO", 920, 816, { left: 0, top: 0, width: 1840, height: 816 }, { objectFit: "fill" }), "videoStream"), 1794, 25), { x: 897, y: 25, W: 920 });
check("a fresh canvas (300×150, before the first picture) is no stream", appPoint(docOf(el("CANVAS", 300, 150, { left: 0, top: 0, width: 900, height: 600 })), 880, 20), null);
check("a page with no stream: nothing is the app's bar", appPoint({ getElementById: () => null }, 30, 12), null);

// the hook, on a page whose stream is drawn 1:1. Plain stand-ins, not Node's Event: Node marks every event it did not
// dispatch itself untrusted, and a person's press is a trusted one.
const target = () => {
  const L = {};
  return {
    addEventListener(t, f) { (L[t] = L[t] || []).push(f); },
    removeEventListener(t, f) { L[t] = (L[t] || []).filter(x => x !== f); },
    dispatchEvent(e) { for (const f of (L[e.type] || []).slice()) { f(e); if (e.stopped) break; } return !e.defaultPrevented; },
  };
};
const ev = (type, o) => Object.assign({
  type, isTrusted: true, stopped: false, defaultPrevented: false,
  preventDefault() { this.defaultPrevented = true; }, stopImmediatePropagation() { this.stopped = true; },
}, o);
function page({ size = [920, 816], coarse = false, canMove = true } = {}) {
  const w = target();
  const got = [];
  const at = [];
  const captured = [];
  // the stream's box, and Selkies' input layer over all of it (`#overlayInput`: where every press on Claude lands)
  const box = { left: 0, top: 0, width: 920, height: 816 };
  const node = target();
  node.getBoundingClientRect = () => box;
  node.setPointerCapture = id => captured.push(id);
  // a control of the page drawn over a piece of the bar (its side menu's button)
  const control = target();
  control.getBoundingClientRect = () => ({ left: 0, top: 0, width: 40, height: 40 });
  let over = node;                         // what stands at the middle of the caption
  for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup"]) node.addEventListener(t, e => { got.push(`${t}${e.isTrusted ? "" : "*"}`); if (!e.isTrusted) at.push([e.clientX, e.clientY]); });
  w.PointerEvent = function (t, o) { return ev(t, Object.assign({}, o, { isTrusted: false })); };
  w.MouseEvent = w.PointerEvent;
  w.window = w;
  let tick = null;
  w.setInterval = fn => { tick = fn; return 1; }; w.clearInterval = () => {};
  if (coarse) w.matchMedia = q => ({ matches: q === "(pointer: coarse)" });
  const c = el("CANVAS", size[0], size[1], box);
  const doc = { defaultView: w, getElementById: id => (id === "videoCanvas" ? c : null), elementFromPoint: () => over };
  // the page's own handler sees what reaches it: dispatched at the window here (the hook listens there first), the
  // stream's layer its target
  const fire = (type, o) => { const e = ev(type, Object.assign({ pointerType: "mouse", button: 0, pointerId: 1, target: node }, o)); w.dispatchEvent(e); if (!e.stopped) got.push(type); return e; };
  const log = [];
  let moving = null;
  const hands = {
    live: () => true, canMove: () => canMove,
    shown: v => log.push(`shown:${v}`),
    begin: () => { log.push("begin"); moving = false; },
    move: () => { log.push("move"); moving = true; },
    end: () => { log.push("end"); return moving; },
    act: a => log.push(`act:${a}`),
  };
  hook(doc, F, hands);
  return { fire, got, log, at, captured, box, control, tick: () => tick(), cover: e => { over = e; } };
}
{
  const p = page();
  check("a drawn stream: the desk hides its own bar", p.log, ["shown:true"]);
  p.log.length = 0;
  p.fire("pointerdown", { clientX: 897, clientY: 20 });
  p.fire("pointerup", { clientX: 899, clientY: 22 });
  p.fire("click", { clientX: 899, clientY: 22 });
  check("the app's ✕ closes the desk window — and nothing of it reaches the app, the browser's own click included",
    [p.log, p.got], [["act:close"], []]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 823, clientY: 20 });
  p.fire("pointerup", { clientX: 600, clientY: 300 });
  check("pressed on «–», released elsewhere: nothing, as a button does", p.log, []);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 400, clientY: 20 });
  p.fire("pointermove", { clientX: 450, clientY: 40 });
  p.fire("pointerup", { clientX: 450, clientY: 40 });
  check("held on the caption and moved: the desk moves the window, the app sees no press", [p.log, p.got], [["begin", "move", "end"], []]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 160, clientY: 20 });
  p.fire("pointerup", { clientX: 162, clientY: 21 });
  p.fire("click", { clientX: 162, clientY: 21 });
  check("a click on the caption (the app's own menu, Share…) still reaches the app, once, at the point pressed",
    [p.log, p.got, p.at[0]], [["begin", "end"], ["pointerdown*", "mousedown*", "pointerup*", "mouseup*"], [160, 20]]);
  p.fire("pointerdown", { clientX: 161, clientY: 21 });
  p.fire("pointerup", { clientX: 161, clientY: 21 });
  p.fire("dblclick", { clientX: 161, clientY: 21 });
  check("…and a second one at once is a double press: the desk window maximizes, the app gets no second click and no dblclick",
    [p.log.slice(2), p.got.length], [["act:max"], 4]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 160, clientY: 20 });
  p.fire("pointerup", { clientX: 160, clientY: 400 });
  check("pressed on the caption, released far below without the window moving: no click is made up", [p.log, p.got], [["begin", "end"], []]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 400, clientY: 20 });
  p.fire("pointermove", { clientX: 420, clientY: 30 });
  p.fire("pagehide", {});
  check("the page going away mid-drag: the desk lets go of the window, and its own bar comes back", p.log, ["begin", "move", "end", "shown:false"]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 400, clientY: 20 });
  p.fire("pointerdown", { clientX: 897, clientY: 20 });
  p.fire("pointerup", { clientX: 897, clientY: 20 });
  check("a release that never came: the next press lets go first, and is itself taken", p.log, ["begin", "end", "act:close"]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 400, clientY: 300 });
  p.fire("pointerup", { clientX: 400, clientY: 300 });
  p.fire("pointerdown", { clientX: 400, clientY: 20, button: 2 });
  p.fire("pointerdown", { clientX: 897, clientY: 20, pointerType: "touch" });
  check("the page, a right press, a touch: the app's, untouched", [p.log, p.got], [[], ["pointerdown", "pointerup", "pointerdown", "pointerdown"]]);
}
{
  const p = page({ size: [300, 150] });
  p.fire("pointerdown", { clientX: 897, clientY: 20 });
  p.fire("pointerup", { clientX: 897, clientY: 20 });
  check("no stream drawn yet (the page connecting, a 502): the desk keeps its bar and takes nothing", [p.log, p.got], [[], ["pointerdown", "pointerup"]]);
}
{
  const p = page({ coarse: true });
  p.fire("pointerdown", { clientX: 897, clientY: 20, pointerType: "pen" });
  check("a touch screen: the desk keeps its bar, and the app's presses are its own", [p.log, p.got], [[], ["pointerdown"]]);
}
{
  const p = page({ canMove: false }); p.log.length = 0;
  p.fire("pointerdown", { clientX: 400, clientY: 20 });
  p.fire("pointerdown", { clientX: 897, clientY: 20 });
  p.fire("pointerup", { clientX: 897, clientY: 20 });
  check("while the desk moves no window (compact, the overview): the caption is the app's, its ✕ is still the desk's", [p.log, p.got], [["act:close"], ["pointerdown"]]);
}

{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 20, clientY: 20, target: p.control });
  p.fire("pointerup", { clientX: 20, clientY: 20, target: p.control });
  check("a control the page draws over the bar (Selkies' side menu): its press is the page's", [p.log, p.got], [[], ["pointerdown", "pointerup"]]);
}
{
  const p = page(); p.log.length = 0;
  p.cover(p.control);                       // Selkies' «connection lost», a dialog: over the caption's middle
  p.tick();
  check("something of the page over the app's bar: one second, the bar stays as it is", p.log, []);
  p.tick();
  check("…two: the desk's bar comes back", p.log, ["shown:false"]);
  p.fire("pointerdown", { clientX: 897, clientY: 20 });
  check("…and the app's ✕ is the app's again", [p.log, p.got], [["shown:false"], ["pointerdown"]]);
}
{
  const p = page(); p.log.length = 0;
  p.box.width = 0; p.box.height = 0;        // the window stashed: the stream there, not laid out
  p.tick(); p.tick(); p.tick();
  check("a stashed window keeps what it had: no bar flickers back while it is away", p.log, []);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 897, clientY: 20 });
  p.fire("pointerup", { clientX: 897, clientY: 20 });
  p.fire("pointerdown", { clientX: 400, clientY: 300 });
  p.fire("pointerup", { clientX: 400, clientY: 300 });
  p.fire("click", { clientX: 400, clientY: 300 });
  check("a click on the page right after a press the desk took is the page's (the swallowing ends at the next press)",
    p.got, ["pointerdown", "pointerup", "click"]);
}
{
  const p = page(); p.log.length = 0;
  p.fire("pointerdown", { clientX: 860, clientY: 20, pointerId: 7 });
  p.fire("lostpointercapture", { pointerId: 7 });
  p.fire("pointerup", { clientX: 860, clientY: 20, pointerId: 7 });
  p.fire("pointermove", { clientX: 500, clientY: 300, pointerId: 7 });
  check("a button press is held (pointer capture) and let go when the hold is lost: nothing acts, the page moves again",
    [p.captured, p.log, p.got], [[7], [], ["lostpointercapture", "pointerup", "pointermove"]]);
}

if (bad) { console.log(`\n${bad} FAILED`); process.exit(1); }
console.log("\nall passed");
