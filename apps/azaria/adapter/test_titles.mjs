// DGO-4140: a conversation's title in the DGO's language (titles.mjs) — which titles need it, what is asked and of whom,
// what is kept. Run: node test_titles.mjs
import { mkdtempSync, readFileSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createTitles, inLanguage, requestIn, titleOf } from "./titles.mjs";
import { createOpening } from "./opening.mjs";
import { EventEmitter } from "node:events";

let failed = 0;
const check = (what, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const settle = () => new Promise((r) => setTimeout(r, 20));

check("titles of his own list that are not in Hebrew", ["Greeting", "Telegram relay desk operations", "You are Azaria («עזריה», always masculine", "DGO-4050 Android herd control",
  "עזריה לייב display simulation"].map((t) => inLanguage(t, "he")), [false, false, false, false, false]);
check("…and those that are", ["DGO-3686 — עזריה שולח SMS מהטלפון", "בדיקת תצוגה — כותרת העבודה אחרי העדכון (DGO-4096)", "עבוד על DGO-3967 עד הסוף", "DGO-4140", "EXW", "", "דיפסיק V4.1 פלאש"].map((t) => inLanguage(t, "he")),
  [true, true, true, true, true, true, true]);
check("an English DGO asks for the Hebrew ones; a language with no letters here is left alone", [inLanguage("ברכה", "en"), inLanguage("Greeting", "en"), inLanguage("Greeting", "fr")], [false, true, true]);
check("the answer's first line, bare", [titleOf("«תפעול דלפק הטלגרם».\nThat is it", "he"), titleOf("**ברכה**", "he"), titleOf("Greeting", "he"), titleOf("", "he"), titleOf("א".repeat(91), "he")],
  ["תפעול דלפק הטלגרם", "ברכה", "", "", ""]);
const BRIEF = "You are Azaria («עזריה», always masculine in Hebrew)…\n\nTG: ED 13:25 UTC msg 7178 וגם חשיבה ופעולה זה גם שייך למודל למה זה המציא פרופיל\nעוד שורה";
check("a conversation opened for one message is named by it", [requestIn("You are Azaria («עזריה», always masculine", [BRIEF]), requestIn("Greeting", [BRIEF]), requestIn("You are Azaria", ["hello"])],
  ["וגם חשיבה ופעולה זה גם שייך למודל", "", ""]);

const home = mkdtempSync(path.join(tmpdir(), "titles-")), file = path.join(home, "sub", "titles.json");
const asked = [], read = [];
let answer = (t) => (t === "Greeting" ? "ברכה" : "תפעול דלפק הטלגרם"), now = 1000;
const make = () => createTitles({ file, lang: () => "he", clock: () => now, may: (r) => r.may,
  ask: async (b) => { const d = JSON.parse(b.text); asked.push(d); const a = answer(d.title); if (a instanceof Error) throw a; return a; },
  said: async (r, first) => { read.push([r.id, first]); if (r.texts instanceof Error) throw r.texts; return r.texts || []; } });
const rows = [{ id: "a", title: "Greeting", may: "words", texts: ["שלום", "מה  המצב"] }, { id: "b", title: "Telegram relay desk operations", may: "title", texts: ["סוד"] },
  { id: "c", title: "Local thing", may: "" }, { id: "d", title: "You are Azaria («עזריה»", may: "title", texts: [BRIEF] }, { id: "e", title: "כבר בעברית", may: "words" },
  { id: "pending-1", title: "Greeting", may: "words" }];
const t = make();
check("the list does not wait: the first answer carries the titles as they are — a brief's says what it is, never its own first words", t.say(rows).map((r) => r.title),
  rows.map((r) => (r.id === "d" ? "הודעה מהקבוצה" : r.title)));
await settle();
check("only its own provider's conversation gives its words; another's gives the title alone; a computer's own, nothing", asked,
  [{ title: "Greeting", written: ["שלום", "מה המצב"] }, { title: "Telegram relay desk operations" }]);
check("a conversation is read only when its words are needed, and a brief from its first message, before any provider is asked", read, [["d", true], ["a", false]]);
check("the next answer says them in Hebrew", t.say(rows).map((r) => r.title), ["ברכה", "תפעול דלפק הטלגרם", "Local thing", "וגם חשיבה ופעולה זה גם שייך למודל", "כבר בעברית", "Greeting"]);
check("they are kept over a restart, and nothing is asked twice", [make().say(rows).map((r) => r.title)[0], asked.length, existsSync(file), Object.keys(JSON.parse(readFileSync(file, "utf8")).by).length], ["ברכה", 2, true, 3]);
answer = () => "ריצת לילה";
t.say([{ ...rows[0], title: "Night run" }]); await settle();
check("the conversation's own title changed: written again", t.say([{ ...rows[0], title: "Night run" }])[0].title, "ריצת לילה");
t.own("a", "My run"); check("a person's own name stands, in any language", t.say([{ ...rows[0], title: "My run" }])[0].title, "My run");
answer = () => new Error("the vault holds no deepseek-key"); const before = asked.length;
t.say([{ id: "x", title: "One", may: "title" }, { id: "y", title: "Two", may: "title" }]); await settle(); t.say([{ id: "x", title: "One", may: "title" }]); await settle();
check("no key: asked once, then left alone for ten minutes", asked.length - before, 1);
now += 600001; answer = () => "אחת"; t.say([{ id: "x", title: "One", may: "title" }]); await settle();
check("…and tried again after them", t.say([{ id: "x", title: "One", may: "title" }])[0].title, "אחת");
answer = () => "Not Hebrew"; t.say([{ id: "z", title: "Three", may: "title" }]); await settle(); const n = asked.length; t.say([{ id: "z", title: "Three", may: "title" }]); await settle();
check("an answer that is no title: its own title stays, and it is not asked again", [t.say([{ id: "z", title: "Three", may: "title" }])[0].title, asked.length - n], ["Three", 0]);

now += 600001; answer = () => "שם"; const cut = { id: "w", title: "אתה עזריה, הסוכן של הלשכה", may: "title", texts: new Error("late") };
t.say([cut]); await settle(); now += 600001; cut.texts = [BRIEF]; t.say([cut]); await settle();
check("a read that failed keeps nothing: the next one names it, and a Hebrew brief is a brief too", t.say([cut])[0].title, "וגם חשיבה ופעולה זה גם שייך למודל");

// DGO-4459 (msg 8762): the small model's provider had no balance, and the group's own conversations kept «You are Azaria…»
const LANE = "You are lane-1 of the group desk (the office's default model, lane-eb35), opened by the office's relay\n\nHis words (msg 8766, 2026-12-27T16:26:00Z): «התקנתי... ווידגט עזריה עדיין לא עובד לי»\nBEFORE YOU START";
const PHOTO = "You are Azaria («עזריה»\n\nTG: ED 16:37 UTC msg 8762 מה קורה פה ? [תמונה] photo 69585B chat_id=-100 message_id=8762 its file, one command — run it";
check("a lane is named by his words, and the file that came with a message is not one of them", [requestIn("You are lane-1 of the group de", [LANE]), requestIn("You are Azaria", [PHOTO]),
  requestIn("You are Azaria", ["TG: ED 16:37 UTC msg 9 [תמונה] photo 69585B chat_id=-100 message_id=9"]), requestIn("You are Azaria", ["TG: ED 1 UTC msg 9 תראה [אלבום] 2 קבצים בהודעה אחת: [1/2 photo] ./dgo telegram media -100 9"])],
  ["התקנתי... ווידגט עזריה עדיין לא עובד לי", "מה קורה פה ?", "תמונה", "תראה"]);
{
  const f2 = path.join(home, "second.json"), first = [], second = [], reads = [];
  let up = false, clock = Date.parse("2026-12-27T17:00:00Z");
  const T = (withSecond) => createTitles({ file: f2, lang: () => "he", clock: () => clock, may: (r) => (r.local ? "" : "words"),
    ask: async (b) => { first.push(JSON.parse(b.text)); throw new Error("deepseek-official: HTTP 402"); },
    second: withSecond && { has: (r) => r.claude, ask: async (b) => { second.push(JSON.parse(b.text)); if (!up) throw new Error("signed out"); return "ניהול הריצה"; } },
    said: async (r) => { reads.push(r.id); return r.texts || []; } });
  const R = [{ id: "n", title: "Night work on the relay", updated_at: "2026-12-27T16:13:00Z", texts: ["סוד"] }, { id: "o", title: "Old one", updated_at: "2026-11-01T10:00:00Z" },
    { id: "g", title: "You are Azaria («עזריה», always", texts: [PHOTO], updated_at: "2026-12-27T16:37:00Z" }, { id: "l", title: "You are lane-1 of the group de", texts: [LANE], local: true, updated_at: "2026-12-27T16:26:00Z" },
    { id: "q", title: "You are Azaria («עזריה», always", texts: ["no line of his here"], updated_at: "2026-12-27T16:20:00Z" }];
  const one = T(false); one.say(R); await settle(); one.say(R); await settle();
  check("no balance: what needs no model is named all the same, a computer's own too, and the refused provider is asked once", [one.say(R).map((r) => r.title), first.length],
    [["Night work on the relay", "Old one", "מה קורה פה ?", "התקנתי... ווידגט עזריה עדיין לא עובד לי", "הודעה מהקבוצה"], 1]);
  check("a brief with no words of his is read once in ten minutes, and never handed to a model as a title", [reads.filter((x) => x === "q").length, first.map((x) => x.title)], [1, ["Night work on the relay"]]);
  up = true; const two = T(true); two.say(R); await settle();
  check("the first provider refused: the second gives the title, from the title alone, and only for a conversation of the last two weeks", [two.say(R).map((r) => r.title).slice(0, 2), second],
    [["ניהול הריצה", "Old one"], [{ title: "Night work on the relay" }]]);
  await settle();
  const E = [{ id: "e", title: "You are Azaria («עזריה», always", texts: ["TG: ED 1 UTC msg 9 fix the login page please"], updated_at: "2026-12-27T16:37:00Z", claude: true }]; second.length = 0;
  E.push({ ...E[0], id: "e2", claude: false });
  two.say(E); await settle();
  check("his message in another language: a model says it from the message, never from the brief — and only one that already has his words", [two.say(E).map((r) => r.title), second],
    [["ניהול הריצה", "הודעה מהקבוצה"], [{ title: "fix the login page please" }]]);
}
{
  const none = createTitles({ file: path.join(home, "run.json"), lang: () => "he", ask: async () => { throw new Error("402"); }, said: async () => [] });
  check("the run's manager, whichever way it was titled, is named at once and with no model", none.say(["Run 2026-12-23 — manager", "The run 2026-12-24T18:00+02:00 → 2026", "Shabbat run manager 2026-12-27", "Run 2026-12-23 tests"].map((title, i) => ({ id: `r${i}`, title }))).map((r) => r.title),
    ["מנהל הריצה 23.12.2026", "מנהל הריצה 24.12.2026", "מנהל הריצה 27.12.2026", "Run 2026-12-23 tests"]);
  // the second reader's cases
  let clock = 1e12, give = "ניהול גרסה"; const got = [], late = [];
  const T = createTitles({ file: path.join(home, "third.json"), lang: () => "he", clock: () => clock, may: () => "words",
    ask: async (b) => { got.push(JSON.parse(b.text)); await new Promise((r) => late.push(r)); return give; }, said: async (r) => { if (r.bad) throw new Error("unread"); return r.texts || []; } });
  const go = async (rows) => { T.say(rows); await settle(); late.splice(0).forEach((r) => r()); await settle(); return T.say(rows).map((r) => r.title); };
  check("«You are the …» with no line of the group is an ordinary conversation: its title is a model's to say", await go([{ id: "m", title: "You are the release manager. Check" }]), ["ניהול גרסה"]);
  check("a conversation that cannot be read is asked about by its title, and stops no other", [await go([{ id: "u", title: "Greeting", bad: true }]), got.at(-1)], [["ניהול גרסה"], { title: "Greeting" }]);
  const P = { id: "p", title: "Some work" }; T.say([P]); await settle(); T.own("p", "My Project"); late.splice(0).forEach((r) => r()); await settle();
  check("a person's name given while the provider answers is not written over", T.say([{ ...P, title: "My Project" }])[0].title, "My Project");
  give = "Not Hebrew"; const F = [{ id: "f", title: "You are Azaria («", texts: ["TG: a msg 5 fix it please now"] }], was = got.length;
  await go(F); clock += 600001; await go(F); clock += 600001;
  check("a brief whose answer was no title is asked about once", [await go(F), got.length - was], [["הודעה מהקבוצה"], 1]);
  check("a link is not a title", [requestIn("You are Azaria", [`TG: a msg 5 https://www.example.com/${"a".repeat(80)} תבדוק את זה`]), requestIn("You are Azaria", ["TG: a msg 5 " + " ".repeat(20000) + "x"])], ["תבדוק את זה", "x"]);
}

// the app's own small ask goes over the opening's line and gives the words whole
const sent = [];
const request = (o, cb) => { const up = new EventEmitter(); up.setTimeout = () => {}; up.destroy = () => {}; up.end = (body) => { if (!body) return; sent.push([o.host, JSON.parse(body).model, JSON.parse(body).max_tokens]);
  const pr = new EventEmitter(); pr.statusCode = 200; pr.setEncoding = () => {}; pr.resume = () => {}; cb(pr);
  for (const w of ["תפעול ", "הדלפק"]) pr.emit("data", `event: content_block_delta\ndata: ${JSON.stringify({ type: "content_block_delta", delta: { type: "text_delta", text: w } })}\n\n`); pr.emit("end"); }; return up; };
const o = createOpening({ secret: async () => "k", request });
check("words(): the small model's answer, whole", [await o.words({ system: "s", text: "t", max_tokens: 60 }), sent], ["תפעול הדלפק", [["api.deepseek.com", "deepseek-flash", 60]]]);

console.log(failed ? `${failed} FAILED` : "all passed");
process.exit(failed ? 1 : 0);
