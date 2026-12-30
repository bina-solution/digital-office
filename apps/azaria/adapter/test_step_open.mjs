// DGO-4001 (the owner's voice msg 6657): «אני פותח, אני רואה בדיוק את הפקודות שהוא הריץ, אני רואה את התוצאה של הפקודות».
// A step of Azaria's work opens: the whole of what was asked and of what came back. The events are run through the
// screen's own toBlocks and the opened row is read as it is drawn (the code is cut out of web/app.js itself).
// Run: node test_step_open.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const src = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web", "app.js"), "utf8");
const cut = (from, to) => {
  const i = src.indexOf(from), j = src.indexOf(to, i);
  if (i < 0 || j < 0) { console.error(`FAIL could not find «${from.trim()}» in web/app.js`); process.exit(1); }
  return src.slice(i, j);
};
const code = cut("  const isPic = ", "  // …and his own files before") + cut("  const TOOL_KIND = [", "  // a «work» row in words") + cut("  const opened = (key)", "  function sigOf(b)") + cut("  function sigOf(b) {", "      case \"sum\"") + "default: return ''; } }\n"
  + cut("  const STEP_IC =", "  function blockHTML(b)");
// the tap on a work row, as the screen's click handler runs it
const tapCode = `function tapped(k, on) {\n${cut('      const rows = toBlocks(st.events).filter((x) => x.k === "work")', "      if (b.dataset.step) {")}\n}\n`;
const make = new Function("esc", "ic", "L", "st", "workLabel", "BASE", `${code}\n${tapCode}return { tapped, toBlocks, stepRow, stepKey, stepWords, sigOf, openedWork, plainOut };`);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const st = { cur: "s1", openTools: new Set(), events: [] };
const app = make(esc, (n) => `<svg ${n}>`, (he) => he, st, () => ({ text: "w" }), new URL("https://console.example/a/bina/"));

let failed = 0;
const check = (ok, what, got = "") => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — ${JSON.stringify(got).slice(0, 600)}`}`); if (!ok) failed += 1; };
let seq = 0;
const call = (id, name, args) => ({ type: "tool.call", seq: ++seq, id, name, args });
const result = (id, text, ok = true) => ({ type: "tool.result", seq: ++seq, id, ok, text });
const draw = (events, i = 0, open = true, part = "") => {
  st.events = events; st.openTools.clear();
  const b = app.toBlocks(events).find((x) => x.k === "work"), key = app.stepKey(b.steps[i]);
  if (open) st.openTools.add(`s1:${key}`);
  if (part) st.openTools.add(`s1:${key}+${part}`);
  return { b, key, html: app.stepRow(b.steps[i], key, b.live) };
};
const words = (html) => html.replace(/<[^>]+>/g, "\u0001").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&amp;/g, "&");

const CMD = "cd /workspace/office && for f in a b; do\n  echo \"$f <x>\"\ndone";
let d = draw([call("1", "Bash", { command: CMD, description: "list" }), result("1", "a <x>\nb <x>\n")]);
check(CMD.split("\n").every((l) => d.html.includes(esc(l))), "the whole command, as it was run: every line, its `cd` too", d.html);
check(d.html.includes("a &lt;x&gt;") && d.html.includes("b &lt;x&gt;") && !d.html.includes("<x>"), "its result under it, escaped", d.html);
check(app.stepWords(`${d.key}+a`) === CMD && app.stepWords(`${d.key}+o`) === "a <x>\nb <x>", "each box copies its own words", [app.stepWords(`${d.key}+a`), app.stepWords(`${d.key}+o`)]);
check(!draw([call("1", "Bash", { command: CMD }), result("1", "SECRET-OUT")], 0, false).html.includes("SECRET-OUT"), "closed: the row alone, no result in the page");

d = draw([call("1", "Bash", { command: "x" }), result("1", "sh: 1: x: not found", false)]);
check(/מה נכשל/.test(d.html) && /not found/.test(d.html), "a failure says what the command said", d.html);
check(/נכשל, בלי להגיד למה/.test(draw([call("1", "Bash", { command: "x" }), result("1", "", false)]).html), "a failure with no words says so");
check(/לא חזר שום טקסט/.test(draw([call("1", "Bash", { command: "true" }), result("1", "\n")]).html), "no output is said, not an empty box");

const forty = Array.from({ length: 40 }, (_, i) => `line ${i + 1}`).join("\n");
d = draw([call("1", "Bash", { command: "seq" }), result("1", forty)]);
check(d.html.includes("line 12<") && !d.html.includes("line 13<") && /הצג הכל · 40 שורות/.test(d.html), "a long result: its first 12 lines, and how many there are", d.html);
check(app.stepWords(`${d.key}+o`) === forty, "…copied whole, also while it is folded");
d = draw([call("1", "Bash", { command: "seq" }), result("1", forty)], 0, true, "o");
check(d.html.includes("line 40<") && /הצג פחות/.test(d.html), "…and all of it after «הצג הכל»");
d = draw([call("1", "Bash", { command: "x" }), result("1", "y".repeat(5000))]);
check(!d.html.includes("y".repeat(401)) && />הצג הכל</.test(d.html), "one very long line is cut too");
d = draw([call("1", "Bash", { command: "x" }), result("1", "\u001b[32mok\u001b[0m done\r\nnext")]);
check(/>ok done</.test(d.html) && />next</.test(d.html), "a terminal's colours are not words", d.html);

d = draw([call("1", "Edit", { file_path: "/w/a/b.css", old_string: "x{\n  a:1\n}", new_string: "x{\n  a:2\n}" }), result("1", "done")]);
check(/מה השתנה/.test(d.html) && d.html.includes("/w/a/b.css") && /class="del">− {3}a:1</.test(d.html) && /class="add">\+ {3}a:2</.test(d.html), "an edit: its file, the lines taken away and the lines put in", d.html);
d = draw([call("1", "MultiEdit", { file_path: "f", edits: [{ old_string: "a", new_string: "b" }, { old_string: "c", new_string: "" }] }), result("1", "done")]);
check((d.html.match(/class="del"/g) || []).length === 2 && (d.html.match(/class="add"/g) || []).length === 1 && /class="gap"/.test(d.html), "several edits, one of them only a removal", d.html);
d = draw([call("1", "apply_patch", { patch: "--- a/x\n+++ b/x\n-old\n+new" }), result("1", "done")]);
check((d.html.match(/class="del"/g) || []).length === 1 && (d.html.match(/class="add"/g) || []).length === 1, "a patch: its own signs, its two header lines are neither", d.html);
check(/מה נכתב/.test(draw([call("1", "Write", { file_path: "f.txt", content: "hello" }), result("1", "ok")]).html), "a file written: what was put in it");
check(/pattern: foo/.test(words(draw([call("1", "Grep", { pattern: "foo", head: 3 }), result("1", "x")]).html)), "any other tool: what it was asked, field by field");
check(/ls -la/.test(draw([call("1", "shell", "ls -la"), result("1", "x")]).html), "arguments that came as one string");
check(/התוצאה/.test(draw([call("1", "todo", {}), result("1", "x")]).html), "a tool that was given nothing still shows its result");

const run = [call("1", "Bash", { command: "sleep 9" })];
st.events = run; st.openTools.clear();
let b = app.toBlocks(run)[0]; const k0 = app.stepKey(b.steps[0]); st.openTools.add(`s1:${k0}`); b.live = true;
check(/עוד רץ/.test(app.stepRow(b.steps[0], k0, true)), "still running: said, with no empty result");
check(/התור נעצר/.test(app.stepRow(b.steps[0], k0, false)), "stopped before it ended: said");
const before = app.sigOf(b), after = app.toBlocks([...run, result("1", "hi")])[0]; after.live = true;
check(before !== app.sigOf(after), "the result of an opened step that arrives draws the row again");
const longer = app.toBlocks([...run, result("1", "hi there")])[0]; longer.live = true; st.openTools.clear();
const shut = app.toBlocks([...run, result("1", "hi")])[0]; shut.live = true;
check(app.sigOf(longer) === app.sigOf(shut), "a closed step's result does not");

// the second reader's (each one was wrong before)
const one = (events) => app.toBlocks(events).filter((x) => x.k === "work").flatMap((x) => x.steps);
let twice = one([call("1", "bash", { command: "a" }), call("2", "bash", { command: "b" }), call("1", "bash", { command: "a" }), result("1", "A"), call("2", "bash", { command: "b" }), result("2", "B")]);
check(twice.length === 2 && twice.every((x) => x.ok === true) && twice.map((x) => x.out).join() === "A,B", "a call the harness tells twice is one row, with its result", twice);
twice = one([{ type: "turn.start" }, call("call_0", "bash", { command: "a" }), { type: "turn.end", reason: "cancelled" }, { type: "turn.start" }, call("call_0", "bash", { command: "b" }), result("call_0", "B")]);
check(twice.length === 2 && twice[0].ok === null && twice[1].out === "B", "a model that numbers its calls anew each turn: two calls, each its own", twice);
check(app.plainOut("first\n\u001b]8;;u\u001b\\a\u001b]8;;\u001b\\\nERROR: kept\n\u001b]8;;v\u001b\\b\u001b]8;;\u001b\\\nlast") === "first\na\nERROR: kept\nb\nlast", "what stands between two links of a terminal stays");
check(app.plainOut("10%\r20%\rdone\r\n") === "10%\n20%\ndone", "a progress line's returns are lines, nothing is lost");
let t0 = Date.now(); app.plainOut("a" + " ".repeat(200000) + "b"); check(Date.now() - t0 < 1000, "a long run of blanks is quick", Date.now() - t0);
check(/חתוכה/.test(draw([call("1", "Bash", { command: "x" }), { ...result("1", "abc"), cut: true }]).html) && /חתוכה/.test(draw([call("1", "Bash", { command: "x" }), result("1", "y".repeat(8000))]).html)
  && !/חתוכה/.test(draw([call("1", "Bash", { command: "x" }), result("1", "abc")]).html), "a result that came cut says so, and a whole one does not");
d = draw([call("1", "Bash", { command: "x" }), result("1", "z\n".repeat(9000))], 0, true, "o");
check((d.html.match(/<span>z</g) || []).length === 2000 && /זה החלק הראשון/.test(d.html), "a huge result is drawn in part, and says so");
check(/הצג הכל · 9000 שורות/.test(draw([call("1", "Bash", { command: "x" }), result("1", "z\n".repeat(9000))]).html), "…and its button counts all of it");
d = draw([call("1", "Write", { file_path: "f", content: "q\n".repeat(9000) }), result("1", "ok")], 0, true, "a");
check((d.html.match(/<span>q</g) || []).length === 2000, "…a huge file written too");
d = draw([call("1", "editor", { command: "str_replace", path: "f.py", old_str: "aa", new_str: "bb" }), result("1", "ok")]);
check(/f\.py/.test(d.html) && /class="del">− aa</.test(d.html) && /class="add">\+ bb</.test(d.html), "an editor whose `command` is a verb: the lines it changed", d.html);
check(/path: f\.py/.test(draw([call("1", "editor", { command: "view", path: "f.py" }), result("1", "ok")]).html), "…and with no lines, all it was asked");
// what he opened stays open when the loaded window moves
const long = [call("1", "Bash", { command: "a" }), result("1", "A"), call("2", "Bash", { command: "b" }), result("2", "B"), call("3", "Bash", { command: "c" }), result("3", "C")];
st.openTools.clear();
let w = app.toBlocks(long.slice(2))[0]; for (const x of w.steps) st.openTools.add(`s1:w${x.seq}`); st.openTools.add(`s1:${app.stepKey(w.steps[1])}`);
let all = app.toBlocks(long)[0], less = app.toBlocks(long.slice(4))[0];
check(all.key !== w.key && app.openedWork(all) && app.openedWork(less), "the row stays open when older steps load above it, and when the first ones go");
check(/class="st open"/.test(app.stepRow(all.steps[2], app.stepKey(all.steps[2]))) && /class="st open"/.test(app.stepRow(less.steps[0], app.stepKey(less.steps[0]))) && !/class="st open"/.test(app.stepRow(all.steps[1], app.stepKey(all.steps[1]))), "…and so does the step, and no other");

// one event of the harness, told as thinking, words and a call
const same = app.toBlocks([{ type: "reasoning", seq: 700, text: "hm" }, { type: "assistant", seq: 700, text: "hello" }, { type: "tool.call", seq: 700, id: "z", name: "bash", args: { command: "a" } }]);
check(same.length === 3 && new Set(same.map((x) => x.key)).size === 3, "thinking, words and a call under one number: three rows, three keys", same.map((x) => x.key));
st.openTools.clear(); st.openTools.add(`s1:${same[2].key}`);
check(app.openedWork(same[2]) && !app.openedWork(same[0]), "…and one tap opens one of them");

// opened while its first steps are loaded, closed when they are not, and all of it loaded again
const ten = Array.from({ length: 10 }, (_, i) => ({ type: "tool.call", seq: 2 * i + 2, id: `n${i}`, name: "bash", args: { command: `c${i}` } }));
st.openTools.clear(); st.events = ten.slice(0, 5); app.tapped(`s1:${app.toBlocks(st.events)[0].key}`, true);
st.events = ten.slice(4); check(app.openedWork(app.toBlocks(st.events)[0]), "opened, and still open when its first steps left the window");
app.tapped(`s1:${app.toBlocks(st.events)[0].key}`, false); st.events = ten;
check(!app.openedWork(app.toBlocks(ten)[0]) && st.openTools.size === 0, "closed, and closed still when they load again", [...st.openTools]);
const two = [...ten, { type: "assistant", seq: 30, text: "words" }, { type: "tool.call", seq: 32, id: "q", name: "bash", args: { command: "q" } }];
st.events = two; const [r1, , r2] = app.toBlocks(two); app.tapped(`s1:${r1.key}`, true); app.tapped(`s1:${r2.key}`, true); app.tapped(`s1:${r2.key}`, false);
check(app.openedWork(r1) && !app.openedWork(r2), "closing one row leaves the row above it open");

// a picture a step brought back (a browser's screenshot) is drawn under its row, its marker out of the result (DGO-3651)
{
  const pic = { kind: "image", id: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", name: "page.png", w: 800, h: 600, marker: "[image page.png]" };
  const { b, html } = draw([call("p1", "browser_shot", { url: "x" }), { ...result("p1", "done[image page.png]"), files: [pic] }], 0, false);
  check(html.includes("ui/files/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa") && b.steps[0].out === "done", "a step's picture is drawn under its row, folded too, and its marker is not in its words", [b.steps[0].out, html]);
}

// a turn that ended with nothing written says so (DGO-3360, r06): it stood there like one that was answered
{
  const at = "2026-12-28T10:00:00.000Z", start = { type: "turn.start", seq: 1, at }, asked = { type: "user", seq: 2, at, text: "?", source: "user" }, end = { type: "turn.end", seq: 9, at, reason: { kind: "stop" } };
  const says = (...mid) => app.toBlocks([start, ...mid, end]).filter((x) => x.k === "warn").map((x) => x.text);
  check(says(asked).length === 1 && says(asked, { type: "assistant", seq: 3, at, text: "  \n" }).length === 1, "no answer, and one of spaces only, are said", says(asked));
  check(!says(asked, { type: "assistant", seq: 3, at, text: "כן" }).length && !says(asked, { type: "given", seq: 3, at, files: [{ path: "a" }] }).length, "an answer, or files handed over, are an answer");
  check(!says({ type: "user", seq: 2, at, text: "tick", source: "schedule" }).length && !says().length, "a turn no person asked for owes nobody an answer");
  check(app.toBlocks([start, asked, { ...end, reason: { kind: "aborted", reason: { kind: "user" } } }]).filter((x) => x.k === "warn").length === 1, "a stopped turn says only that it was stopped");
}

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
