// DGO-4096 (the owner's msgs 7588, 7591): Azaria at work is his line man — the mark, one standing line, opens into a
// figure, does one small thing and closes into the mark again; ten loops, «כל אחד מתחיל ומסתיים בקו עומד בודד ככה
// שאפשר להחליף רנדומלית ואף פעם לא יהיה קפיצה של פריימים». What is tested is the code the screen runs: web/lineman.js
// whole, and `work` + `seatLineman` read out of web/app.js itself.
//   1. every loop's first and last frame ARE the mark, no value is broken, nothing leaves the box;
//   2. the hand-over inside the opening cannot be seen: at the end of the slim the line is gone and the skeleton
//      stands exactly where it was;
//   3. the round: all ten before one returns, never the same one twice in a row, and each loop begins on the mark;
//   4. ONE figure for the page: a redrawn row gets the same node back, a screen with no working row stops it, Claude's
//      row and a page without the engine keep the dot;
//   5. the page loads the engine before app.js, the adapter serves it, and the empty seat is the mark's own box.
// Run: node test_lineman.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url)), WEB = path.join(HERE, "..", "web");
const read = (f) => readFileSync(path.join(WEB, f), "utf8");
const engine = read("lineman.js"), app = read("app.js"), css = read("app.css"), page = read("index.html");
const ui = readFileSync(path.join(HERE, "ui.mjs"), "utf8");
let failed = 0;
const check = (name, ok, got) => { if (!ok) failed++; console.log(`${ok ? "ok  " : "FAIL"} ${name}${ok || got === undefined ? "" : ` — got ${JSON.stringify(got)}`}`); };

// ── a page small enough to hold him: elements that keep their attributes, and a clock the test turns by hand
const el = (tag) => ({ tag, attrs: {}, childNodes: [], parentNode: null,
  setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; },
  appendChild(c) {      // as a browser does it: a node has one parent, and moving it takes it out of the old one
    if (c.parentNode) c.parentNode.childNodes = c.parentNode.childNodes.filter((x) => x !== c);
    c.parentNode = this; this.childNodes.push(c); return c;
  },
  replaceChildren(...cs) { this.childNodes.forEach((c) => { c.parentNode = null; }); this.childNodes = []; cs.forEach((c) => this.appendChild(c)); },
  set textContent(_) { this.replaceChildren(); },
  set innerHTML(_) { this.replaceChildren(el("path"), el("rect"), el("rect")); } });
let frames = [], rafs = 0, rnd = Math.random;           // a frame is cancelled by ITS id, as a browser does: a stale handle cancels nothing
const win = { document: { createElementNS: (_, t) => el(t), createElement: (t) => el(t) },
  requestAnimationFrame: (f) => { frames.push({ id: ++rafs, f }); return rafs; }, cancelAnimationFrame: (id) => { frames = frames.filter((x) => x.id !== id); },
  matchMedia: () => ({ matches: false }) };
win.window = win;
vm.runInNewContext(engine, Object.assign(win, { Math: Object.assign(Object.create(Math), { random: () => rnd() }) }));
const L = win.Lineman;
const tick = (now) => { const f = frames; frames = []; f.forEach((x) => x.f(now)); };
// a shuffle turned against the rule: the first round comes out in the list's own order (no swap), and the SECOND
// shuffle's first draw puts the loop that was just played at the head of the new round — the one case the engine's
// guard exists for. (A shuffle held still for ever never gets there: the second reader took the guard out and the
// checks stayed green.) Nine draws a shuffle; the tenth draw is the second shuffle's first.
const against = () => { let n = 0; return () => (n++ === 9 ? 0 : 0.999999); };

// ── 1, 2. the loops
const mark = JSON.stringify(L.shapes(L.at(L.LOOPS[0], 0), L.W));
check("there are ten loops, each with its own id", L.LOOPS.length === 10 && new Set(L.LOOPS.map((l) => l.id)).size === 10, L.LOOPS.map((l) => l.id));
for (const l of L.LOOPS) {
  const first = JSON.stringify(L.shapes(L.at(l, 0), L.W)), last = JSON.stringify(L.shapes(L.at(l, l.ms), L.W));
  let broken = 0, out = 0;
  for (let t = 0; t <= l.ms; t += 1000 / 60) {
    const sh = L.shapes(L.at(l, t), L.W), n = (sh.body.match(/-?\d+(\.\d+)?/g) || []).map(Number);
    if (/NaN|Infinity/.test(sh.body + JSON.stringify(sh.head))) broken++;
    for (let i = 0; i < n.length; i += 2) {
      if (n[i] - L.W / 2 < L.VIEW[0] || n[i] + L.W / 2 > L.VIEW[0] + L.VIEW[2] || n[i + 1] - L.W / 2 < L.VIEW[1] || n[i + 1] + L.W / 2 > L.VIEW[1] + L.VIEW[3]) out++;
    }
  }
  check(`«${l.id}» starts and ends on the mark, whole and inside the box (${(l.ms / 1000).toFixed(1)} s)`, first === mark && last === mark && !broken && !out, { first: first === mark, last: last === mark, broken, out });
}
const m = JSON.parse(mark);
check("the mark is the line of logo.py: 1 × 6, ends 0.27, and the head lies inside it", m.line.width === 1 && m.line.height === 6 && m.line.rx === 0.27 && m.head.rx === 0.27 && m.head.y === 0, m);
const slim = L.shapes(L.at(L.LOOPS[0], 260 + 210), L.W), stand = L.shapes(L.at(L.LOOPS[0], 0), L.W);
check("after the slim the line is gone, the skeleton stands where it stood, and the head is a dot", slim.line === null && slim.body === stand.body && slim.head.rx === 0.5, slim);
const mid = L.shapes(L.at(L.LOOPS[0], 260 + 105), L.W);
check("while it slims the line is between the figure's stroke and the mark's width", mid.line && mid.line.width > L.W && mid.line.width < 1, mid.line);

// ── 2b. no frame that jumps INSIDE a loop either (the measure is the group desk's, from its own draft for DGO-4096)
// Every number that is drawn — each joint, the head's centre and corner, the line's width — from one frame to the next.
// A move, however fast, shrinks as the frames get denser; a jump does not. So the loops are walked twice: at a
// phone's 60 frames a second, where the fastest thing he does is an arm dropped from overhead in 0.3 s, and at 960,
// where what is left of any step is the jump in it. The knee that locks as a leg straightens is the largest: 0.085.
const drawn = (l, t) => { const s = L.shapes(L.at(l, t), L.W); return [...(s.body.match(/-?\d+(\.\d+)?/g) || []).map(Number), s.head.x + s.head.width / 2, s.head.y + s.head.height / 2, s.head.rx, s.line ? s.line.width : L.W]; };
const fastest = (l, fps) => {
  const F = 1000 / fps, rest = drawn(l, 0); let before = rest, step = 0, far = 0, bad = 0;
  for (let t = F; t < l.ms + F; t += F) {
    const now_ = drawn(l, Math.min(t, l.ms));
    if (now_.length !== rest.length || now_.some((v) => !Number.isFinite(v))) bad++;
    for (let i = 0; i < now_.length; i++) { step = Math.max(step, Math.abs(now_[i] - before[i])); far = Math.max(far, Math.abs(now_[i] - rest[i])); }
    before = now_;
  }
  return { step, far, bad };
};
const at60 = L.LOOPS.map((l) => ({ id: l.id, ...fastest(l, 60) })), at960 = L.LOOPS.map((l) => ({ id: l.id, ...fastest(l, 960) }));
const top = (rows) => rows.reduce((a, b) => (b.step > a.step ? b : a));
check("every frame of every loop is the same thirty-odd numbers, all of them real", at60.every((r) => !r.bad) && at960.every((r) => !r.bad), at60.filter((r) => r.bad));
check(`at 60 frames a second nothing moves more than 1.1 of his 6 in a frame (the fastest: «${top(at60).id}», ${top(at60).step.toFixed(2)})`, top(at60).step < 1.1, at60.map((r) => `${r.id} ${r.step.toFixed(2)}`));
check(`at 960 frames a second nothing moves more than 0.1 — no jump is hidden in any loop (the most: «${top(at960).id}», ${top(at960).step.toFixed(3)})`, top(at960).step < 0.1, at960.map((r) => `${r.id} ${r.step.toFixed(3)}`));
check("every loop takes him at least 0.8 away from the standing line: none is a still", at60.every((r) => r.far > 0.8), at60.map((r) => `${r.id} ${r.far.toFixed(2)}`));

// ── 3. the round, on a clock turned by hand
const seen = [], firstFrame = [];
const man = L.mount(el("span"), { onloop: (l) => seen.push(l.id) });
let now = 0;
while (seen.length < 31 && now < 400000) {
  tick(now);
  if (firstFrame.length < seen.length) firstFrame.push(JSON.stringify({ body: man.el.childNodes[0].attrs.d, w: man.el.childNodes[1].attrs.width, rx: man.el.childNodes[2].attrs.rx }));
  now += 16;
}
const rounds = [seen.slice(0, 10), seen.slice(10, 20), seen.slice(20, 30)];
check("three rounds: all ten before one returns", rounds.every((r) => new Set(r).size === 10), rounds);
check("never the same loop twice in a row", seen.every((id, i) => !i || id !== seen[i - 1]), seen);
check("every loop begins on the mark", firstFrame.every((f) => f === JSON.stringify({ body: m.body, w: "1", rx: "0.27" })), firstFrame.find((f) => f !== firstFrame[0]));
man.stop();
rnd = against();                                         // a shuffle that leaves the last loop of a round first in the next
const again = [], man2 = L.mount(el("span"), { onloop: (l) => again.push(l.id) });
for (now = 0; again.length < 21 && now < 400000; now += 16) tick(now);
check("…also when the shuffle would put it first again", again.length === 21 && again[9] === L.LOOPS[0].id && again.every((id, i) => !i || id !== again[i - 1]), again);
man2.stop(); rnd = Math.random;
// a working row goes when the answer's words come and returns with the next step, and each return is a new figure
// (the real screen, DGO-4096's sixth proof run: the figure after the text opened with the loop the one before it was
// on). One round for them all: the next figure goes on where the last stopped
const shared = {}, order = [];
const figA = L.mount(el("span"), { round: shared, onloop: (l) => order.push(l.id) });
for (now = 0; order.length < 3 && now < 400000; now += 16) tick(now);
figA.stop();
const cut = order.length;
const figB = L.mount(el("span"), { round: shared, onloop: (l) => order.push(l.id) });
for (now = 0; order.length < 10 && now < 400000; now += 16) tick(now);
figB.stop();
check("a figure that follows another goes on with its round: all ten before one returns", cut === 3 && new Set(order.slice(0, 10)).size === 10, order);
rnd = against();
const one = {}, each = [];
for (let i = 0; i < 23; i++) { const f = L.mount(el("span"), { round: one, onloop: (l) => each.push(l.id) }); tick(i * 16); f.stop(); }
check("23 figures of one loop each, the shuffle against it: never the loop that was just on the screen", each.length === 23 && each[9] === L.LOOPS[0].id && each.every((id, i) => !i || id !== each[i - 1]), each);
rnd = () => 0.999999;                                    // the shuffle held still: a round of its own opens on the list's last loop
const lone = [];
for (let i = 0; i < 2; i++) { const f = L.mount(el("span"), { onloop: (l) => lone.push(l.id) }); tick(i * 16); f.stop(); }
check("a figure with no round keeps its own, as before: two of them both open their round", lone.length === 2 && lone[0] === lone[1] && lone[0] === L.LOOPS[L.LOOPS.length - 1].id, lone);
rnd = Math.random;

// ── 4. one figure for the page — app.js's own lines
const part = (re, name) => { const x = re.exec(app)?.[0]; if (!x) { console.error(`FAIL could not find ${name} in web/app.js`); process.exit(1); } return x; };
// the whole of it as the screen runs it: the flag, work(), the figure, its round, the seating, and the observer's own line
const code = part(/\n  const linemanOn = [\s\S]*?\n  if \(linemanOn\) new MutationObserver\(seatLineman\)\.observe\(el\.body, \{ childList: true, subtree: true \}\);\n/, "the line man's block");
let seat = null, mounted = 0, stopped = 0;
const handed = [];                                       // the round each figure was mounted with
const fig = () => ({ el: el("svg"), stop() { stopped++; } });
const watched = [];                                      // what a page asked a MutationObserver to watch, and how
class Watcher { constructor(cb) { this.cb = cb; } observe(target, opts) { watched.push({ cb: this.cb, target, opts }); } }
const pageOf = (engineObj, body, watcher = Watcher, doc = { createElement: (t) => el(t) }, HOST = "") => vm.runInNewContext(`${code}; ({ work, seatLineman, man: () => lineman })`, {
  el: { body }, document: doc, MutationObserver: watcher, HOST,
  window: Object.assign({}, engineObj ? { Lineman: engineObj } : {}, watcher ? { MutationObserver: watcher } : {}) });
const counting = { mount: (_, o) => { mounted++; handed.push(o && o.round); return fig(); } };
const oneSeat = { querySelector: (q) => (q === ".lm" ? seat : null) };
const p = pageOf(counting, oneSeat);
check("Azaria's working row carries the seat", p.work() === `<span class="lm" aria-hidden="true"></span>`, p.work());
// DGO-4140, msg 7810: «למה פה אני לא רואה את ההנפשה של עזריה?» on a conversation that ran on a Claude model
check("…on whatever model he runs: no row asks which engine it is", !/\bwork\([^)\s]/.test(app), app.match(/\bwork\([^)\s][^\n]{0,60}/));
check("a page without the engine keeps the dot", pageOf(null, oneSeat).work() === `<span class="dot run"></span>`);
check("a page that cannot watch its redraws keeps the dot too: nobody would seat him", pageOf(counting, oneSeat, null).work() === `<span class="dot run"></span>`);
// DGO-4441, msg 8714: «עדיין יש שתי הנפשות של עזריה בווידגט». The bubble's bar is him at work (the console's
// azaria-bubble.js); the conversation it frames says it in words, with no second figure and no dot in his place
const held2 = watched.length, framed = pageOf(counting, oneSeat, Watcher, undefined, "https://console.example");
check("inside the bubble the rows draw no figure and no dot: the bar's own is the one", framed.work() === "" && pageOf(null, oneSeat, null, undefined, "https://console.example").work() === "", framed.work());
watched.length = held2;
check("the screen watches the conversation's body for redraws, and only where rows are added or taken", watched.length === 1 && watched[0].target === oneSeat
  && watched[0].opts.childList === true && watched[0].opts.subtree === true && Object.keys(watched[0].opts).length === 2, watched.length);
p.seatLineman();
check("no working row: nothing is mounted", mounted === 0 && p.man() === null);
seat = el("span"); p.seatLineman();
const born = p.man().el;
check("a working row appears: he is mounted and seated", mounted === 1 && seat.childNodes[0] === born);
const old = seat; seat = el("span"); p.seatLineman();     // the stream moved: the row is a new node
check("the row is redrawn: the SAME figure moves to the new seat", mounted === 1 && seat.childNodes[0] === born && old.childNodes.length === 0, { mounted });
p.seatLineman();
check("seated already: nothing moves", mounted === 1 && seat.childNodes.length === 1 && seat.childNodes[0] === born);
seat = null; p.seatLineman();
check("the turn ended: he is stopped", stopped === 1 && p.man() === null, { stopped });
seat = el("span"); p.seatLineman();
check("the next turn: a new figure, from the mark", mounted === 2 && seat.childNodes[0] !== born);
check("…and it is handed the round the first one had", handed.length === 2 && handed[0] && typeof handed[0] === "object" && handed[0] === handed[1]);
check("his status rows use it: thinking, working, sending (twice), listening to a recording, and handing over to the official app", (app.match(/\$\{work\(/g) || []).length === 6, (app.match(/\$\{work\(/g) || []).length);
// the row that stands for most of a working turn is the live work block's header (a real turn showed it, DGO-4096's
// fifth proof run: a tool ran for 13 s with the dot still there). Only the LIVE block takes him; a finished one keeps its icon
// — and in the bubble, where work() is nothing, a live one has that icon too, so its words do not jump when it ends (DGO-4441)
check("the live work block's header carries him, a finished one keeps its tool icon", app.includes('${b.live ? work() || ic("tool", "sm") : ic("tool", "sm")}<span class="wl">'));

// ── 4b. the same lines with the REAL engine, called as the browser calls them: after every change in the body
const body = { seats: [], querySelector: (q) => (q === ".lm" ? body.seats[0] || null : null) };
frames = []; rnd = () => 0.999999;                       // the shuffle held still: the first loop is the last of the list
const real = pageOf(L, body, Watcher, win.document);
const changed = watched[watched.length - 1].cb;          // the observer's callback
const s1 = el("span"), s2 = el("span"), s3 = el("span");
body.seats = [s1]; changed();
const him = real.man().el;
check("the real figure is seated: an svg, in the row's seat", him.tag === "svg" && s1.childNodes.length === 1 && s1.childNodes[0] === him && him.parentNode === s1);
changed();                                               // seating him changed the body, so the browser calls again
check("…and the call his own seating causes changes nothing: it settles", s1.childNodes.length === 1 && s1.childNodes[0] === him && real.man().el === him && frames.length === 1, { frames: frames.length });
tick(0); const d0 = him.childNodes[0].attrs.d; tick(1500);
check("he moves while he sits", !!d0 && !!him.childNodes[0].attrs.d && him.childNodes[0].attrs.d !== d0);
body.seats = [s1, s2]; changed();                        // a message sent while he works: a second working row under the first
check("two working rows: he stays in the first, the second stands empty (the mark, app.css)", s1.childNodes[0] === him && s2.childNodes.length === 0);
body.seats = [s3, s2]; changed();                        // the first row is redrawn
check("the first is redrawn: the same figure, still running, in its new node", s3.childNodes[0] === him && s1.childNodes.length === 0 && real.man().el === him && frames.length === 1, { frames: frames.length });
body.seats = []; changed();
check("no working row is left: he is stopped, and no frame is pending", real.man() === null && frames.length === 0, { frames: frames.length });
rnd = Math.random;

// ── 4c. a work block patched in place (patchWork): a header that did not change is left alone, with him in it
const N = (tag, cls = "", kids = [], text = "") => {
  const n = { tag, className: cls, text, attrs: {}, children: [], parentNode: null,
    get firstChild() { return this.children[0] || null; },
    setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return this.attrs[k] ?? null; },
    appendChild(c) { c.parentNode = this; this.children.push(c); return c; },
    replaceChildren(...cs) { this.children = []; cs.forEach((c) => this.appendChild(c)); },
    cloneNode() { const c = N(this.tag, this.className, this.children.map((k) => k.cloneNode(true)), this.text); Object.assign(c.attrs, this.attrs); return c; },
    isEqualNode(o) { return !!o && o.tag === this.tag && o.className === this.className && o.text === this.text && JSON.stringify(o.attrs) === JSON.stringify(this.attrs)
      && o.children.length === this.children.length && this.children.every((k, i) => k.isEqualNode(o.children[i])); },
    querySelector(q) { for (const k of this.children) { if (q === `.${k.className}`) return k; const d = k.querySelector(q); if (d) return d; } return null; },
    get innerHTML() { return this.children.map((k) => k.cloneNode(true)); }, set innerHTML(ks) { this.replaceChildren(...ks.map((k) => k.cloneNode(true))); } };
  kids.forEach((k) => n.appendChild(k));
  return n;
};
const patchWork = vm.runInNewContext(`(${part(/\n  function patchWork\(el, fresh\) \{[\s\S]*?\n  \}\n/, "patchWork").trim()})`, {});
const header = (label, mark) => N("button", "", [mark, N("span", "wl", [], label)]);
const blockOf = (label, mark) => N("div", "tools work live", [header(label, mark), N("ol")]);
const standing = blockOf("הריץ פקודה", N("span", "lm", [N("svg")])), hisSeat = standing.children[0].children[0];
check("patchWork takes a work block", patchWork(standing, blockOf("הריץ פקודה", N("span", "lm"))) === true);
check("a step that leaves the header as it was leaves him where he sits", standing.children[0].children[0] === hisSeat && hisSeat.children.length === 1);
patchWork(standing, blockOf("הריץ 2 פקודות", N("span", "lm")));
check("a header that changed is drawn again, with an empty seat for the screen to fill", standing.children[0].children[0] !== hisSeat
  && standing.children[0].children[0].children.length === 0 && standing.children[0].children[1].text === "הריץ 2 פקודות");
const dotted = blockOf("x", N("span", "dot run")), theDot = dotted.children[0].children[0];
patchWork(dotted, blockOf("x", N("span", "dot run")));
check("a header with the dot (Claude's) is compared as it always was", dotted.children[0].children[0] === theDot);

// ── 5. the page, the door, the seat's own mark
check("index.html loads the engine before app.js", page.indexOf('<script src="app/lineman.js"></script>') > 0 && page.indexOf("app/lineman.js") < page.indexOf("app/app.js"));
check("the adapter serves lineman.js", /"lineman\.js": "text\/javascript; charset=utf-8"/.test(ui));
const box = L.VIEW[2], pct = (v) => Math.round((v / box) * 10000) / 100;
const emptyRule = /\.lm:empty::before\{[^}]*\}/.exec(css)?.[0] || "";
check("the empty seat is the mark standing in the engine's box", emptyRule.includes(`width:${pct(1)}%`) && emptyRule.includes(`height:${pct(6)}%`) && emptyRule.includes(`margin:${pct(-L.VIEW[1])}% auto 0`), { emptyRule, want: [pct(1), pct(6), pct(-L.VIEW[1])] });
check("he takes the palette's ink, and no colour is named", /\.lm\{[^}]*color:var\(--olive-d\)/.test(css) && !/#[0-9a-f]{3,8}\b|rgb\(/i.test(engine));

// ── 6. the words stand on his floor (the owner, msg 7707: «מוצמד ללמטה, כאילו על הרצפה שעזריה עומד עליה»)
// He and the words are aligned by the baseline; he has no text, so his baseline is his box's bottom edge — and his
// floor is above that edge by what the engine's box leaves under the mark. The CSS brings him down by exactly that.
// `--font` is the device's own face, so no rule here may be a distance that is right in one face only: the second
// reader of e51ffbd46 found the chevron brought down by a 5.8px that held in the proof browser's face alone, and the
// words of a live header 2.2px under a finished one's. The rules are read whole, not searched for a fragment: every
// check below was run against the CSS it must refuse (ci-artifacts/dgo-4096/floor/mutate.mjs).
const rules = [...css.replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g)].map((m) => ({ sel: m[1].trim().split(",").map((s) => s.trim()), body: m[2].trim() }));
const ruleOf = (...sel) => rules.filter((r) => r.sel.join(",") === sel.join(","));
const px = (body, prop) => Number((new RegExp(`(?:^|;)${prop}:(-?[\\d.]+)px`).exec(body) || [])[1]);
const HELD = [".typing", ".thinking .wl", ".tools>button"];                        // the three kinds of row that seat him
const tall = L.shapes(L.at(L.LOOPS[0], 0), L.W).line.height;                       // the mark's height, from the engine
const underFloor = Math.round((1 - (tall - L.VIEW[1]) / L.VIEW[3]) * 10000) / 100; // % of the box under his feet
// his own two rules are read whole: a second reader showed `.lm{…;align-self:center}`, a positive end margin and a
// transform on his svg all green while only a fragment was looked for
const lmRule = ruleOf(".lm"), svgRule = ruleOf(".lm svg");
check("he comes down onto his box's bottom edge by what the engine's box leaves under his feet, and by nothing else",
  underFloor > 0 && lmRule.length === 1 && lmRule[0].body === `display:inline-block;width:28px;height:28px;flex:none;margin-block:-11px -4px;margin-inline:-8px;color:var(--olive-d);transform:translateY(${underFloor}%)`
  && svgRule.length === 1 && svgRule[0].body === "display:block;width:100%;height:100%;overflow:visible", { lmRule, svgRule, underFloor });
const held = rules.filter((r) => r.sel.some((s) => s.includes(":has(") && s.includes(".lm")));
check("a status row and the thinking row go by the baseline when they hold him — those two, and no other row",
  held.length === 1 && held[0].sel.join(",") === ".typing:has(>.lm),.thinking .wl:has(>.lm)" && held[0].body === "align-items:baseline;align-items:last baseline", held);
check("a row with the dot (no engine on the page) keeps its centre: one rule aligns each bare row, and to the centre",
  HELD.every((s) => { const a = rules.filter((r) => r.sel.includes(s) && /(^|;)align-items:/.test(r.body)); return a.length === 1 && /(^|;)align-items:center(;|$)/.test(a[0].body); }));
const calls = (app.match(/\bwork\(/g) || []).length;                                // every call, however it is written
const inRows = (app.match(/<div class="typing" role="status">\$\{work\(/g) || []).length + (app.match(/<div class="thinking" role="status"><span class="wl">\$\{work\(/g) || []).length + (app.match(/<div class="tools work[^\n]*?<button [^\n]*?>\$\{b\.live \? work\(/g) || []).length;
check("every place that seats him is the first child of one of those rows", calls === 7 && inRows === calls, { calls, inRows });
// a work header is the same row live and finished, in any face: only he and the label leave the centre
const base = ruleOf(".tools>button"), hdr = base[0]?.body || "";                    // ONE rule gives the header its box, at-rules included
const minH = px(hdr, "min-height"), pad = Number((/(?:^|;)padding:([\d.]+)px 0(?:;|$)/.exec(hdr) || [])[1]), inner = minH - 2 * pad;   // its height less its padding
const both = ruleOf(".tools>button>.lm", ".tools>button>.lm+.wl"), label = ruleOf(".tools>button>.lm+.wl"), room = ruleOf(".tools>button>.lm");
check("in a work header he and the label go by the baseline, and the label has the header's whole height with its words centred",
  base.length === 1 && inner > 0 && both.length === 1 && both[0].body === "align-self:baseline;align-self:last baseline" && label.length === 1 && label[0].body === `display:inline-flex;align-items:center;min-height:${inner}px`, { base: base.length, inner, both, label });
check("the label follows him in the header's markup, as that rule reads it", /\$\{b\.live \? work\([^\n]*?\) : ic\("tool", "sm"\)\}<span class="wl">/.test(app));
const over = px(lmRule[0]?.body || "", "height") + px(room[0]?.body || "", "margin-block-start");                      // what he takes of the header
check("he takes no more of the header than half the label's height, so the label alone decides it", room.length === 1 && /^margin-block-start:-[\d.]+px$/.test(room[0].body) && over > 0 && over <= inner / 2, { over, inner, room });
const about = rules.flatMap((r) => r.sel).filter((s) => s.includes(".lm")).sort();
check("no other rule names him: the «+N» and the chevron have no rule of his",
  JSON.stringify(about) === JSON.stringify([".lm", ".lm svg", ".lm:empty::before", ".thinking .wl:has(>.lm)", ".tools>button>.lm", ".tools>button>.lm", ".tools>button>.lm+.wl", ".tools>button>.lm+.wl", ".typing:has(>.lm)"].sort()), about);
// …and no rule reaches a header (or a live block) to place something in it without naming him: e51ffbd46's two faults
// come back as `.tools.live>button{align-items:last baseline}` or `.tools.live>button .chev{top:5.8px}` just as well.
// Every declaration that can move or size a box, in every rule whose selector reaches a header, is listed here.
const MOVE = /^(align-(items|self|content)|display|position|top|bottom|left|right|inset[\w-]*|translate|scale|rotate|zoom|transform|margin[\w-]*|padding[\w-]*|(min-|max-)?(height|width)|line-height|font|font-size|vertical-align|flex[\w-]*|gap|order|float):/;
const placing = rules.filter((r) => r.sel.some((s) => s.includes(".tools") && /(>button|\.live(?![\w-]))/.test(s)))
  .map((r) => [r.sel.join(","), r.body.split(";").filter((d) => MOVE.test(d.trim())).join(";")]).filter(([, d]) => d);
// The thumb's area (DGO-4534, G132) reaches a header too and lays out nothing in it: the header is only made the box its
// ::after is measured from, and that ::after is out of the row (absolute). These two and no other; anything more is placing.
const thumb = ([sel, d]) => d === "position:relative"
  || (sel.split(",").every((s) => s.endsWith("::after")) && d === "position:absolute;inset-inline:0;inset-block:min(0px,calc((100% - 44px)/2))");
check("the thumb's area of a work header is its two rules, and neither is in the row", placing.filter(thumb).length === 2, placing.filter(thumb));
check("nothing else places anything in a work header: the same rules lay out the live one and the finished one",
  JSON.stringify(placing.filter((r) => !thumb(r))) === JSON.stringify([
    [".tools>button", `display:inline-flex;align-items:center;gap:6px;padding:${pad}px 0;min-height:${minH}px`],
    [".tools.open>button .chev", "transform:rotate(-90deg)"],                       // the chevron's turn, by the block's state, not by him
    ['[dir="ltr"] .tools:not(.open)>button .chev', "transform:scaleX(-1)"],
    [".tools>button>.lm,.tools>button>.lm+.wl", "align-self:baseline;align-self:last baseline"],
    [".tools>button>.lm+.wl", `display:inline-flex;align-items:center;min-height:${inner}px`],
    [".tools>button>.lm", "margin-block-start:-18px"],
  ]), placing);

if (failed) { console.error(`\n${failed} check(s) failed`); process.exit(1); }
console.log("\nall checks passed");
