// DGO-3521 (the owner's voice msg 6657): what waits for Azaria is one strip — one state for each message, «עכשיו» and
// take back — and no message of his is lost: it was read, it waits in the strip, or it is back in his box. The screen's
// own functions, cut out of web/app.js, against a list that comes late, an answer that never comes, a message read before
// its own answer, two messages of the same words, another conversation opened meanwhile, a page that reloads, a stop.
// Run: node test_queue_strip.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const src = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web", "app.js"), "utf8");
const cut = (from, to) => {
  const i = src.indexOf(from), j = src.indexOf(to, i);
  if (i < 0 || j < 0) { console.error(`FAIL could not find «${from.trim()}» in web/app.js`); process.exit(1); }
  return src.slice(i, j);
};
const code = cut("  const lastSeq =", "  const sessionOf =") + cut("  const Q_ROWS =", "  // The button in one of its states")
  + cut("  async function send(text, mode) {", "  // A choice in the model or mode menu") + cut("  const qTouched =", "  async function stop() {");
const DEPS = ["st", "cur", "sessionOf", "working", "api", "toast", "render", "loadList", "document", "esc", "ic", "L", "setTimeout", "store", "SYSTEM_MSG",
  "composerBlocked", "loadModels", "engineChoice", "uploadAll", "updateSend", "open", "TZ", "appOfRow", "adopt", "claudeApp", "modelName", "crypto", "loadThread", "levelOf", "toFace", "choiceFor", "bodyUi"];
// the page's own state, as it is written there: a field lost in it stops the whole screen, and only the page would say so
// eslint-disable-next-line no-new-func
const state = new Function("asked", "store", "saved", "ASKED_SHEET", "location", `${cut("  const kept =", "  // The message just sent shows up")}\nreturn st;`);
// eslint-disable-next-line no-new-func
const make = new Function(...DEPS, `${code}\nreturn { paintQueue, carryQueue, queueRead, queueNow, queueBack, qTouched, send, putBack, keepDraft, boxWords, boxFiles, arrived };`);

let failed = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); if (!ok) failed += 1; };
const later = () => { let go, no; const p = new Promise((a, b) => { go = a; no = b; }); return { p, go, no }; };
const err = (m, status) => Object.assign(new Error(m), status ? { status } : {});
const tick = () => new Promise((r) => setImmediate(r));

function screen({ items = [], running = true, answer = async () => ({}), disk = {}, cur = "s1" } = {}) {
  const store = { get: (k, d) => (disk[k] ? JSON.parse(JSON.stringify(disk[k])) : d), set: (k, v) => { disk[k] = JSON.parse(JSON.stringify(v)); } };
  const st = state(null, store, null, {}, { search: "" });
  Object.assign(st, { cur, loadedFor: cur, draft: st.drafts[cur] || "", models: {}, cpick: {},
    sessions: [{ id: "s1", engine: "azaria", running, queue_items: items }, { id: "s2", engine: "azaria", running: false, queue_items: [] }] });
  const strip = { dataset: {}, hidden: true, innerHTML: "" }, boxEl = { value: "", focus() {}, setSelectionRange() {} }, said = [], asked = [];
  const sessionOf = (id) => st.sessions.find((s) => s.id === id);
  let app = null;
  const open = (id) => { app.keepDraft(st.cur || "new", app.boxWords()); st.filesOf[st.cur || "new"] = app.boxFiles(); st.cur = id; st.editing = null; st.events = []; st.loadedFor = id; st.draft = st.drafts[id] || ""; st.files = st.filesOf[id] || []; };   // app.js open(), its lines about the box
  app = make(st, () => sessionOf(st.cur), sessionOf, (s) => !!(s && s.running), (p, o) => { const b = JSON.parse(o.body); asked.push([p, b]); return answer(p, b); },
    (t) => said.push(t), () => {}, () => {}, { getElementById: (id) => (id === "qdock" ? strip : boxEl) }, (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/"/g, "&quot;"), () => "<svg>", (he) => he, (f, ms) => { if (!ms) f(); },
    store, /^$a/, () => false, async () => {}, () => ({ engine: "azaria" }), async (id, f) => f.map((x) => x.name), () => app.paintQueue(), open, "", () => ({}), () => {}, () => null, () => "", globalThis.crypto, (id) => asked.push(["read", { id }]), () => null, async () => {}, () => ({ engine: "azaria" }), null);   // (no «עזריה בגוף» here: the page without it)
  const rows = () => { app.paintQueue(); return [...strip.innerHTML.matchAll(/<div class="qrow".*?<small>(.*?)<\/small><span class="qtext" dir="auto">(.*?)<\/span><\/span>([\s\S]*?)<\/div>/g)].map((m) => [m[1].replace(/<[^>]+>/g, ""), m[2], [...m[3].matchAll(/data-act="(\w+)"/g)].map((x) => x[1]).join()]); };
  const texts = (id = "s1") => (sessionOf(id).queue_items || []).map((q) => q.text);
  const list = (queue, at = Date.now() + 1) => { const r = [{ id: "s1", queue_items: queue }, { id: "s2", queue_items: [] }]; app.carryQueue(r, at); sessionOf("s1").queue_items = r[0].queue_items; return texts(); };
  const type = (t) => { st.draft = t; app.keepDraft(st.cur, app.boxWords()); };
  const edit = (text) => { st.editing = { id: st.cur, seq: 3, text, draft: app.boxWords(), files: app.boxFiles() }; st.draft = text; st.files = []; };                // the pencil under an older message
  const late = () => { st.sessions[0].queue_items[0].at -= 31000; st.qat.s1 = 0; };              // half a minute passes over the row just sent
  return { app, st, strip, rows, texts, said, asked, list, type, open, edit, late, disk };
}
const q = (id, text, placement = "queued", files = 0) => ({ id, rid: `r-${id}`, placement, text, files });

let s = screen(); check([typeof s.st.busy, s.st.busy?.list, s.st.filesOf, s.st.readAt], ["object", false, {}, null], "the page's state is whole");
console.log("— what each row says, and what can be done with it");
s = screen({ items: [q("a", "one"), q("b", "two"), q("c", "three", "steering")] });
check(s.rows(), [["נכנסת עכשיו", "three", ""], ["הבאה בתור", "one", "qsteer,qback"], ["ממתינה", "two", "qsteer,qback"]], "one state each: going in, next, waiting; the one going in asks for nothing");
s = screen({ items: [q("local-5", "one")] }); check(s.rows(), [["נשלחת לתור", "one", ""]], "just sent, not yet named by the engine");
s = screen({ items: [q("a", "", "queued", 2), q("b", "<img src=x>", "queued", 1)] });
check(s.rows(), [["הבאה בתור", "2 קבצים", "qsteer"], ["ממתינה · קובץ אחד", "&lt;img src=x>", "qsteer,qback"]], "files alone cannot be taken back into nothing; words are words");
s = screen({ items: ["a", "b", "c", "d", "e"].map((x) => q(x, x)) });
check([s.rows().length, /ועוד 3 ממתינות/.test(s.strip.innerHTML)], [2, true], "five: two shown, three folded");
s.st.qopen = "s1"; check(s.rows().length, 5, "…and all of them when opened");
s = screen({ items: [] }); s.app.paintQueue(); check(s.strip.hidden, true, "nothing waits: no strip");

console.log("— nothing runs: he stopped her, or the run failed");
s = screen({ items: [q("a", "one"), q("b", "two")], running: false });
check(s.rows(), [["הבאה בתור", "one", "qback"], ["ממתינה", "two", "qback"]], "a moment between two turns: nothing new is offered");
s.st.qidle.at -= 3000;
check(s.rows(), [["מחכה לשליחה", "one", "qgo,qback"], ["ממתינה", "two", "qback"]], "at rest: the first says it waits to be sent, and can be");
await s.app.queueNow("a", "go");
check([s.asked[0][1], s.st.sessions[0].running, s.rows()[0][0]], [{ item_id: "a", action: "go" }, true, "נכנסת עכשיו"], "sent on its way");

console.log("— taken back");
const long = "keep me\nwhole ".repeat(400).trim();
s = screen({ items: [q("a", long)] }); s.type(" half a sentence "); await s.app.queueBack("a");
check([s.st.draft === `${long}\n\nhalf a sentence`, s.texts(), s.asked], [true, [], [["sessions/s1/queue", { item_id: "a", action: "remove" }]]], "out of the queue, and whole in the box, before what he was writing");
check(s.list([q("a", long)]), [], "…and a list that still has it does not bring it back, whenever it was asked for");
s = screen({ items: [q("a", "one")], answer: async () => { throw err("ההודעה הזאת כבר לא בתור.", 409); } }); s.type("mine"); await s.app.queueBack("a");
check([s.st.draft, s.said, s.st.qbusy.size], ["mine", ["ההודעה הזאת כבר לא בתור."], 0], "too late, she reads it already: said, and his box is as it was");
s = screen({ items: [q("a", "one")], answer: async () => { throw err("אין חיבור"); } }); await s.app.queueBack("a");
check([s.st.draft, /לא ידוע/.test(s.said[0]), s.texts()], ["one", true, ["one"]], "the answer was lost on the way: the words are in the box, and it says it does not know");
await s.app.queueBack("a"); check(s.st.draft, "one", "…a second tap does not write them twice");
let w = later(); s = screen({ items: [q("a", "one")], answer: () => w.p });
let run = s.app.queueBack("a"); s.open("s2"); s.type("other"); w.go({}); await run;
check([s.st.draft, s.st.drafts.s1], ["other", "one"], "he opened another conversation meanwhile: the words wait as that one's draft");
s = screen({ items: [q("a", "one", "queued", 1)] }); await s.app.queueBack("a"); check(/לצרף שוב/.test(s.said[0] || ""), true, "files sent from another page do not come back, and it says so");
s = screen({ items: [q("a", "", "queued", 1)] }); s.st.qfiles.set("r-a", [{ name: "x.pdf" }]); s.st.files = [{ name: "y.pdf" }];
check(s.rows()[0][2], "qsteer,qback", "files sent from this page can come back"); await s.app.queueBack("a"); check([s.st.files.map((f) => f.name), s.said], [["x.pdf", "y.pdf"], []], "…and do");
s = screen({ items: [q("a", "one")] }); s.type("half"); s.edit("old"); s.type("old, changed"); await s.app.queueBack("a");
check([s.st.draft, s.st.editing.draft], ["old, changed", "one\n\nhalf"], "while he edits an older message, it waits beside the edit and does not mix into it");

console.log("— now");
s = screen({ items: [q("a", "one"), q("b", "two")] }); await s.app.queueNow("b");
check([s.rows()[0], s.asked[0][1]], [["נכנסת עכשיו", "two", ""], { item_id: "b", action: "steer" }], "«עכשיו»: it goes in");
s = screen({ items: [q("a", "one")], answer: async () => { throw err("אי אפשר להפריע כרגע", 409); } }); await s.app.queueNow("a");
check([s.rows()[0][0], s.said.length], ["הבאה בתור", 1], "refused: it still waits, and he is told");
w = later(); s = screen({ items: [q("a", "one"), q("b", "two")], answer: (p, b) => (b.item_id === "a" ? w.p : {}) }); run = s.app.queueNow("a"); await s.app.queueBack("b");
check([s.st.draft, s.rows().map((r) => r[0])], ["two", ["נכנסת עכשיו"]], "two messages at once: one act does not hold the other"); w.go({}); await run;

console.log("— sent while she works");
s = screen(); s.type("hello"); await s.app.send();
const rid = s.asked[0][1].rid;
check([s.st.draft, s.disk["azaria.drafts"], s.rows(), typeof rid, s.st.pending], ["", {}, [["נשלחת לתור", "hello", ""]], "string", null], "out of the box, into the strip, under a name of its own");
check(s.list([], Date.now() - 5000), ["hello"], "a list asked before it does not wipe it");
check(s.list([]), ["hello"], "…nor one asked just after, while the engine has not named it");
check(s.list([{ ...q("real", "hello"), rid }]), ["hello"], "named: once"); check(s.rows()[0][0], "הבאה בתור", "…and it waits in its turn");
s = screen(); s.type("כן"); await s.app.send(); s.type("כן"); await s.app.send(); const two = s.asked.map((x) => x[1].rid);
check(s.list([{ ...q("a", "כן"), rid: two[0] }]), ["כן", "כן"], "two messages of the same words are two messages");
s.app.queueRead("s1", [{ type: "user", seq: 9, id: "a", rid: two[0], text: "כן" }]); check([s.texts(), s.st.sessions[0].queue_items[0].rid === two[1]], [["כן"], true], "…and when the first is read, the second still waits");
s = screen(); s.type("slow list"); await s.app.send(); s.st.sessions[0].queue_items[0].at -= 45000; s.st.qat.s1 = 0; s.st.readAt = { id: "s1", at: Date.now() }; check(s.list([], Date.now() - 20000), ["slow list"], "…by when it was asked for, not by when it came");
w = later(); s = screen({ answer: () => w.p }); s.type("quick"); run = s.app.send(); await tick();
s.app.queueRead("s1", [{ type: "user", seq: 4, id: "m", rid: s.asked[0][1].rid, text: "quick" }]); w.go({}); await run; check(s.rows(), [], "read before its own answer came: it is not put in the strip afterwards");
s = screen(); s.st.files = [{ name: "a.pdf" }]; s.type("look"); await s.app.send(); s.app.queueRead("s1", [{ type: "user", seq: 4, id: "m", rid: s.asked[0][1].rid, text: "look[file a.pdf]" }]);
check(s.rows(), [], "a message with a file is known when it is read");
s = screen(); s.type("go in"); await s.app.send(undefined, "steer"); check([s.rows(), s.st.pending], [[["נכנסת עכשיו", "go in", ""]], null], "Ctrl+Enter: in the strip, going in, and not in the conversation too");
s = screen({ items: [q("a", "one")] }); s.type("mine"); await s.app.send("ready phrase"); check([s.st.draft, s.asked[0][1].text], ["mine", "ready phrase"], "a ready phrase leaves his box alone");

console.log("— a send in flight");
w = later(); s = screen({ items: [q("a", "A")], answer: (p) => (/queue$/.test(p) ? {} : w.p) }); s.type("B"); run = s.app.send(); await tick(); await s.app.queueBack("a"); s.open("s2"); w.go({}); await run;
check([s.st.drafts.s1, s.disk["azaria.drafts"]], ["A", { s1: "A" }], "its answer does not empty what came back to the box meanwhile");
w = later(); s = screen({ items: [q("a", "A")], answer: (p) => (/queue$/.test(p) ? {} : w.p) }); s.type("B"); run = s.app.send(); await tick(); await s.app.queueBack("a"); w.no(err("no", 500)); await run;
check(s.st.draft, "B\n\nA", "it failed, and the box is not empty: both are in it");
w = later(); s = screen({ answer: () => w.p }); s.type("B"); run = s.app.send(); await tick(); s.open("s2"); s.open("s1"); s.type("C"); s.open("s2"); w.no(err("no")); await run;
check(s.st.drafts.s1, "B\n\nC", "it failed after he moved on, over a draft he wrote there: both are kept");
w = later(); s = screen({ answer: () => w.p }); s.type("B"); run = s.app.send(); await tick(); check(s.disk["azaria.drafts"], { s1: "B" }, "until its answer comes, the words stay on the device"); w.go({}); await run; check(s.disk["azaria.drafts"], {}, "…and then they do not");
s = screen({ answer: async () => { throw err("אין חיבור"); } }); s.type("B"); await s.app.send(); const lost = s.asked[0][1].rid; check(s.st.draft, "B", "no word from the door: the words are back");
s.list([{ ...q("m", "B"), rid: lost }]); check([s.st.draft, s.texts(), /כן נשלחה/.test(s.said[1])], ["", ["B"], true], "…and when the list shows it is in after all, they leave the box");
let deaf = true; s = screen({ answer: async () => { if (deaf) throw err("אין חיבור"); return {}; } }); s.type("B"); await s.app.send(); deaf = false; await s.app.send();
check(s.asked[0][1].rid === s.asked[1][1].rid, true, "sent again as it was: under the same name, which the engine takes once"); s.type("B"); await s.app.send(); check(s.asked[2][1].rid !== s.asked[1][1].rid, true, "…and the same words later are a new message");
deaf = true; s = screen({ items: [q("a", "x")], answer: async () => { if (deaf) throw err("אין חיבור"); return {}; } }); s.type("B"); await s.app.send(); deaf = false; const spent = s.asked[0][1].rid; s.st.sessions[0].queue_items = [{ ...q("m", "B"), rid: spent }]; await s.app.queueBack("m"); await s.app.send();
check([s.asked[2][1].text, s.asked[2][1].rid !== spent], ["B", true], "taken back out of the queue: sent again, it goes under a new name and is not swallowed");
s = screen({ answer: async () => { throw err("אין חיבור"); } }); const pdf = { name: "a.pdf" }; s.st.files = [pdf]; s.type("look"); await s.app.send(); check(s.st.files, [pdf], "with a file, no word from the door: both are back"); s.st.files.push({ name: "b.pdf" });
s.app.queueRead("s1", [{ type: "user", seq: 4, id: "m", rid: s.asked[0][1].rid, text: "look[file a.pdf]" }]); check([s.st.draft, s.st.files.map((f) => f.name)], ["", ["b.pdf"]], "…it was read after all: its words and its own file leave the box, another stays");
s = screen(); s.type("gone"); await s.app.send(); s.late(); s.list([]); check([s.st.draft, s.texts(), s.asked.at(-1)[0], s.said], ["", ["gone"], "read", []], "half a minute, and the list knows nothing of it: the conversation is read before anything is said");
s.st.readAt = { id: "s1", at: Date.now() }; s.list([]); check([s.st.draft, s.texts(), /לא הגיעה/.test(s.said[0])], ["gone", [], true], "…it is not there either: back in the box, and it says so");
const g = s.asked[0][1].rid; s.type("gone\n\nmore"); s.list([{ ...q("m", "gone"), rid: g }]); check(s.st.draft, "more", "…and should it turn up after all, only its own words leave the box");
s = screen(); s.type("gone"); await s.app.send(); s.late(); s.st.readAt = { id: "s1", at: Date.now() }; s.list([]); await s.app.send(); check(s.asked[1][1].rid !== s.asked[0][1].rid, true, "…sent again, it is a new message");
s = screen(); s.type("seen"); await s.app.send(); s.late(); s.list([]); s.app.queueRead("s1", [{ type: "user", seq: 4, id: "m", rid: s.asked[0][1].rid, text: "seen" }]); s.st.readAt = { id: "s1", at: Date.now() }; s.list([]); check([s.st.draft, s.texts(), s.said], ["", [], []], "read while the phone was locked: no false notice");
s = screen(); s.type("away"); await s.app.send(); s.open("s2"); s.late(); s.list([]); check([s.texts(), s.said], [["away"], []], "a conversation that is not open keeps it until it is");
s = screen({ answer: async () => { throw err("אין חיבור"); } }); s.type("כן"); await s.app.send(); s.st.tried.at -= 700000; await s.app.send(); check(s.asked[1][1].rid !== s.asked[0][1].rid, true, "the same words long after are a new message, never swallowed under an old name");
w = later(); s = screen({ answer: () => w.p }); s.type("LONG"); run = s.app.send(); await tick(); s.type("next"); w.no(err("אין חיבור")); await run; const ln = s.asked[0][1].rid; check(s.st.draft, "LONG\n\nnext", "no word from the door, and he wrote on: both are in the box");
s.list([{ ...q("m", "LONG"), rid: ln }]); check(s.st.draft, "next", "…it is in after all: only what he wrote on stays");
s = screen({ answer: async () => { throw err("אין חיבור"); } }); s.type("B"); await s.app.send(); s.type("B, longer"); s.list([{ ...q("m", "B"), rid: s.asked[0][1].rid }]); check(s.st.draft, "B, longer", "…unless he changed them");

w = later(); s = screen({ answer: () => w.p }); s.type("B"); run = s.app.send(); await tick(); s.open("s2"); check(s.disk["azaria.drafts"], { s1: "B" }, "…also when he opens another conversation meanwhile"); s.open("s1"); s.type("C"); check(s.disk["azaria.drafts"], { s1: "B\n\nC" }, "…or writes on"); w.go({}); await run; check([s.st.draft, s.disk["azaria.drafts"]], ["C", { s1: "C" }], "…and once it is in, only what he wrote on is there");
w = later(); s = screen({ answer: () => w.p }); s.type("half"); s.edit("old"); s.type("old, better"); run = s.app.send(); await tick(); s.type("next thought"); w.go({ id: "v2" }); await run;
check([s.st.cur, s.st.draft, s.disk["azaria.drafts"]], ["v2", "next thought\n\nhalf", { v2: "next thought\n\nhalf" }], "an edit on its way: what he writes meanwhile, and what stood there before, go on with him to the new version");
s = screen({ answer: async () => { throw err("no", 500); } }); s.type("half"); s.edit("old"); s.type("old, better"); await s.app.send(); check([s.st.draft, s.st.editing.draft, s.disk["azaria.drafts"]], ["old, better", "half", { s1: "old, better\n\nhalf" }], "an edit that failed is still an edit, and the box waits aside");
s = screen(); s.type("half"); s.edit("old"); s.type("old, better"); s.edit("older"); check(s.st.editing.draft, "old, better\n\nhalf", "an edit left for another edit is kept");
w = later(); s = screen({ cur: "new", answer: () => w.p }); s.type("first"); run = s.app.send(); await tick(); s.type("second"); w.go({ id: "n1" }); await run; check([s.st.cur, s.st.draft, s.disk["azaria.drafts"]], ["n1", "second", { n1: "second" }], "a new conversation: what he wrote while it was opened is in its own box");
s = screen(); s.st.files = [{ name: "a.pdf" }]; s.open("s2"); check(s.st.files, [], "files belong to the box they were put in"); s.open("s1"); check(s.st.files.map((f) => f.name), ["a.pdf"], "…and wait there");
w = later(); s = screen({ items: [q("a", "", "queued", 1)], answer: () => w.p }); s.st.qfiles.set("r-a", [{ name: "x.pdf" }]); run = s.app.queueBack("a"); s.open("s2"); w.go({}); await run; check([s.st.files, s.st.filesOf.s1.map((f) => f.name)], [[], ["x.pdf"]], "a file alone, taken back as he opened another conversation: it waits in its own box");

console.log("— two pages, and a page that reloads");
const one = screen(), other = screen({ disk: one.disk }); one.type("mine"); other.open("s2"); check(one.disk["azaria.drafts"], { s1: "mine" }, "another page with an empty box takes nothing away");
w = later(); s = screen({ answer: () => w.p }); s.type("B"); s.app.send(); await tick(); let re = screen({ disk: s.disk }); check(re.st.draft, "B", "reloaded while a message was on its way: its words are there");
re.app.queueRead("s1", [{ type: "user", seq: 4, id: "m", rid: s.asked[0][1].rid, text: "B" }]); check([re.st.draft, re.disk["azaria.tried"], re.disk["azaria.drafts"]], ["", null, {}], "…and when it turns out to be in, they leave");
s = screen(); s.type("half a sentence"); check(screen({ disk: s.disk }).st.draft, "half a sentence", "what he was writing is there");
s = screen({ items: [q("a", "one")] }); await s.app.queueBack("a"); check(screen({ disk: s.disk }).st.draft, "one", "…and so is what he took back");

console.log("— a version of the conversation holds the same messages");
s = screen(); s.app.queueRead("s2", [{ type: "user", seq: 1, id: "a", rid: "r-a", text: "one" }]); check(s.list([q("a", "one")]), ["one"], "read in one, waiting in the other");

console.log("— sent into a rest");
s = screen({ running: false }); s.type("C"); await s.app.send(); const c = s.asked[0][1].rid;
check([s.rows(), s.st.pending.rid === c], [[], true], "nothing runs: it shows in the conversation, as sent");
s.list([{ ...q("m", "C"), rid: c }]); check(s.rows(), [], "…and does not flash in the strip on its way in");
check([s.app.arrived([{ type: "user", seq: 5, rid: "r-a", text: "A" }], s.st.pending), s.app.arrived([{ type: "user", seq: 5, rid: c, text: "C" }], s.st.pending)], [false, true], "another message that was read is not taken for it");
s.list([q("a", "A"), { ...q("m", "C"), rid: c }]); check([s.st.pending, s.rows().map((r) => r[1])], [null, ["A", "C"]], "behind one that waited there, it waits in the strip with it");

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
