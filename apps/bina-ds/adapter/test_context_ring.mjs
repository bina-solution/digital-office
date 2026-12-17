// DGO-2575 (msg 1652, COMPOSER-MAP.md «Context used»): the ring beside a Claude conversation's run mode — how much of
// its model's context window it uses. Its three functions are read out of web/app.js itself, so this tests the code the
// screen runs, not a copy: the words («חלון ההקשר: 412K מתוך 1M (41%)»), the share the ring fills (full at 100%, the
// words as they are), the warning colour from 80%, no ring for an Azaria conversation, a null or a malformed context,
// and a number that did not change is not painted again. And the phone's arithmetic, read from app.css itself: the ring
// takes exactly the room the mode's shield gives it, so the composer's bar keeps its one line (msg 1751, 3b7334c6f) —
// and the mode and its ring are one unit that wraps whole (third reader: as two items the ring fell alone to a line).
// Run: node test_context_ring.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web");
const src = readFileSync(path.join(WEB, "app.js"), "utf8");
const css = readFileSync(path.join(WEB, "app.css"), "utf8");
const part = (re, name) => {
  const m = re.exec(src)?.[0];
  if (!m) { console.error(`FAIL could not find ${name} in web/app.js`); process.exit(1); }
  return m;
};
const code = part(/\n  const kTokens = [^\n]*\n/, "kTokens") + part(/\n  function ctxRing\(c\) \{[\s\S]*?\n  \}\n/, "ctxRing")
  + part(/\n  function paintContext\(\) \{[\s\S]*?\n  \}\n/, "paintContext");

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// the composer's ring and the run-mode pill before it, as much of the DOM as paintContext touches
const classes = () => { const s = new Set(); return { toggle(c, on) { if (on) s.add(c); else s.delete(c); }, remove(c) { s.delete(c); }, has: (c) => s.has(c) }; };
function composer() {
  const mode = { classList: classes() };
  let html = "", paints = 0;
  const box = { dataset: {}, hidden: true, title: "", attrs: {}, classList: classes(), previousElementSibling: mode,
                setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; if (k === "title") this.title = ""; },
                get innerHTML() { return html; }, set innerHTML(v) { html = v; paints++; }, get paints() { return paints; } };
  return { box, mode };
}
function screen(row, withBox = true) {
  const c = composer();
  const document = { getElementById: (id) => (id === "cctx" && withBox ? c.box : null) };
  // `L`: the page's language runtime (index.html), as a Hebrew office — the checks read Hebrew words
  const api = new Function("document", "cur", "L", `${code}\nreturn { kTokens, ctxRing, paintContext };`)(document, () => row.now, (he) => he);
  return { ...c, ...api, row };
}
const claude = (context) => ({ now: { id: "local_x", engine: "claude", context } });

// a conversation at 41%
const a = screen(claude({ used: 412003, window: 1000000 }));
a.paintContext();
check([a.box.hidden, a.box.title, a.box.attrs["aria-label"]], [false, "חלון ההקשר: 412K מתוך 1M (41%)", "חלון ההקשר: 412K מתוך 1M (41%)"],
  "a Claude conversation's ring: shown, its words as title and as its name");
check([/stroke-dasharray="41 100"/.test(a.box.innerHTML), /pathLength="100"/.test(a.box.innerHTML), a.box.classList.has("hi")], [true, true, false],
  "…filled 41 of 100, in the accent (under 80%)");
check(a.mode.classList.has("withctx"), true, "…and the run mode beside it is told (on a phone its shield makes the room)");
a.paintContext(); a.paintContext();
check(a.box.paints, 1, "the same number again: nothing is painted again");
a.row.now = { ...a.row.now, context: { used: 850000, window: 1000000 } };
a.paintContext();
check([a.box.paints, /stroke-dasharray="85 100"/.test(a.box.innerHTML), a.box.classList.has("hi")], [2, true, true], "a new answer at 85%: painted, in the warning colour");
a.row.now = { ...a.row.now, context: { used: 250000, window: 200000 } };
a.paintContext();
check([/stroke-dasharray="100 100"/.test(a.box.innerHTML), a.box.title], [true, "חלון ההקשר: 250K מתוך 200K (125%)"],
  "past the window (a model switched to a smaller one): the ring full, the words as they are");
a.row.now = { ...a.row.now, context: null };
a.paintContext();
check([a.box.hidden, a.box.title, "aria-label" in a.box.attrs, a.box.classList.has("hi"), a.mode.classList.has("withctx")], [true, "", false, false, false],
  "the door no longer knows (a compaction, «Prompt is too long»): no ring, nothing said, the shield back");

for (const [what, row] of [["an Azaria conversation", { now: { id: "az_1", engine: "azaria", context: { used: 5, window: 10 } } }],
                           ["a word for a count", claude({ used: "x", window: 1000000 })], ["a window of 0", claude({ used: 5, window: 0 })],
                           ["a negative count", claude({ used: -1, window: 1000000 })], ["no context at all", claude(undefined)],
                           ["no conversation", { now: null }]]) {
  const s = screen(row);
  s.paintContext();
  check([s.box.hidden, s.box.innerHTML, s.mode.classList.has("withctx")], [true, "", false], `no ring: ${what}`);
}
const fresh = screen(claude({ used: 1, window: 2 }), false);
let threw = null;
try { fresh.paintContext(); } catch (e) { threw = e.message; }
check(threw, null, "a composer with no ring's place (a new conversation, Azaria's): nothing to paint, nothing thrown");

check([0, 850, 1000, 12500, 200000, 412003, 999499, 999500, 1000000, 1500000].map(a.kTokens),
  ["0", "850", "1K", "13K", "200K", "412K", "999K", "1M", "1M", "1.5M"], "counts said as K and M");

// the run mode and its ring are ONE unit of the bar, the ring right after the mode (paintContext's previousElementSibling):
// as two items of a wrapping bar, a line that just held the shieldless mode would drop the ring alone onto the next one
const controls = part(/\n  function claudeControls\(s, app\) \{[\s\S]*?\n  \}\n/, "claudeControls");
check(/<span class="cmodex"><button [^>]*data-act="cmode"[^>]*>[\s\S]*?<\/button>\$\{s \? `<span class="cctx" id="cctx"[^`]*<\/span>` : ""\}<\/span>/.test(controls), true,
  "the run mode and the ring's place are one .cmodex, the ring right after the mode");
check(/\n\.cmodex\{display:inline-flex;[^}]*\}/.test(css) && !/\n\.cmodex\{[^}]*flex-wrap:wrap/.test(css), true, "…a unit that never breaks between them");

// the phone's one line: ring + the unit's gap == the shield + the pill's gap, every number read from app.css — so the
// unit is exactly as wide as the mode was, and the bar breaks exactly where it did
const phone = /@container \(max-width:760px\)\{([\s\S]*?)\n\}/.exec(css)?.[1] || "";
const px = (re, where, what) => { const m = re.exec(where); if (!m) { console.log(`FAIL app.css: ${what} not found`); failed += 1; return NaN; } return Number(m[1]); };
const ring = px(/\.cctx,\.cctx svg\{width:(\d+)px;height:\1px\}/, phone, "the phone's ring size");
const unitGap = px(/\n\.cmodex\{[^}]*gap:(\d+)px/, css, "the gap between the run mode and its ring");
const shield = px(/\nsvg\.i\.sm\{width:(\d+)px/, css, "a small icon's width");
const pillGap = px(/\n\.pill\.cl\{[^}]*gap:(\d+)px/, css, "a Claude pill's inner gap");
check(ring + unitGap, shield + pillGap, `on a phone the ring takes exactly the shield's room (${ring} + ${unitGap} = ${shield} + ${pillGap}): the bar holds what it held`);
check(/\.cbar \.pill\.withctx > \.i\.sm:first-child\{display:none\}/.test(phone), true, "…the shield goes only on a phone, and only beside a shown ring");
check(/\n\.cctx\[hidden\]\{display:none\}/.test(css), true, "a hidden ring takes no room anywhere");

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
