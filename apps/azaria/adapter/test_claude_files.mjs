#!/usr/bin/env node
/* test_claude_files.mjs — the files of a message to Claude go by name, and the screen shows it as he wrote it (DGO-3816).
 *
 *     node apps/azaria/adapter/test_claude_files.mjs
 *
 * The app's own file chooser never opens on the DGO's desktop: a message with a file never went in, and held the line.
 */
import { asWritten, plainName, plainTitle, streamAsWritten, toAzaria, withFiles } from "./ui.mjs";

let bad = 0;
const eq = (got, want, name) => { const ok = JSON.stringify(got) === JSON.stringify(want); if (!ok) bad += 1; console.log(`${ok ? "PASS" : "FAIL"}  ${name}${ok ? "" : ` — got ${JSON.stringify(got)}`}`); };
const R = [".claude/uploads/bina-door/pending-1/1d44e283-סרטון 26.12.2026 23.50.webm", ".claude/uploads/bina-door/pending-1/bba99abf-סרטון 26.12.2026 23.50 - 1.jpg"];

const sent = withFiles("🎥 שלום", R);
eq(sent.split("\n").slice(-2), R.map((r) => `~/${r}`), "each file is named on a line of its own, where the app keeps it");
eq(sent.startsWith("🎥 שלום\n\n"), true, "his words come first");
eq(withFiles("שלום", []), "שלום", "a message with no file is untouched");
eq([/אין צורך לפתוח את הסרטון/.test(sent), ...[["🎥", R], ["🎥 שלום", R.slice(0, 1)], ["תראה", R]].map(([t, r]) => /אין צורך לפתוח/.test(withFiles(t, r)))],
   [true, false, false, false], "a film with words and pictures says so; one with no words, or no pictures, or a file of his own, does not");
eq(asWritten([{ type: "user", text: withFiles("🎥", R) }])[0].text, "🎥", "a film with no words is shown as it was sent");
eq(asWritten([{ type: "user", seq: 1, text: sent }])[0], { type: "user", seq: 1, text: "🎥 שלום" }, "the screen is given his words alone");
eq(asWritten([{ type: "user", text: sent.replace(/\n\n/g, "\n") }])[0].text, "🎥 שלום", "…also when the app kept it with one line break for two");
eq(asWritten([{ type: "user", text: withFiles("", R) }])[0].text, "(קבצים מצורפים)", "files with no words say that they are files");
const mine = "תסתכל על ~/.claude/uploads/bina-door/x/00000000-a.pdf ותגיד לי";
eq(asWritten([{ type: "user", text: mine }, { type: "assistant", text: sent }]).map((e) => e.text), [mine, sent], "words that name a file, and an answer, are left as they are");

// the first message says whom he wrote to (DGO-4375)
const first = toAzaria("מי אתה?");
eq([first.startsWith("מי אתה?\n\n("), /אתה עזריה/.test(first)], [true, true], "a conversation opened here tells Claude it is Azaria's");
eq(asWritten([{ type: "user", text: first }, { type: "user", text: toAzaria(withFiles("🎥 שלום", R)) }]).map((e) => e.text), ["מי אתה?", "🎥 שלום"], "…and the screen shows neither that line nor the files'");
eq(["היי (השיחה הזאת נפתחה אצל עזריה, בלשכה: אתה עזריה, בלשון זכר, ועונה בשמו. אם שוא", "היי (השיחה הזאת נפ", "Hi (This conversation was opened with Azaria, in", "תמשיך <previous-conversation id=\"x\"> ה", "סיכום (טיוטה)", "תמחק את הקבצים", "", null].map(plainTitle),
   ["היי", "היי", "Hi", "תמשיך", "סיכום (טיוטה)", "תמחק את הקבצים", null, null], "…nor does the conversation's name hold it, whole or cut (the owner's shot, 2026-12-27)");
eq(toAzaria("/compact"), "/compact", "a command goes as it is");
eq([toAzaria("א".repeat(7900)).length, toAzaria("א\n".repeat(98)).endsWith(")")], [7900, false], "a message at the app's limit is not pushed over it");
eq([plainName("logo@2x.png"), plainName("חוזה…סופי (2).pdf"), plainName("a\nb\u200e.pdf"), plainName("סרטון 26.12.2026 23.50 - 1.jpg")],
   ["logo_2x.png", "חוזה_סופי (2).pdf", "a_b_.pdf", "סרטון 26.12.2026 23.50 - 1.jpg"], "a file is kept under a name the app's composer does not rewrite");
const t0 = Date.now(); asWritten([{ type: "user", text: `x${"\n".repeat(60000)}y` }]);
eq(Date.now() - t0 < 500, true, "a long run of blank lines is read at once");

// the live stream, cut anywhere — inside a letter too
const block = (d) => `id: 4\nevent: ${d.type}\ndata: ${JSON.stringify(d)}\n\n`;
const wire = Buffer.from(block({ type: "user", seq: 3, text: first }) + block({ type: "user", seq: 4, text: sent }) + block({ type: "snapshot", events: [{ type: "user", text: sent }] }) + block({ type: "assistant", seq: 5, text: "כן" }));
const want = block({ type: "user", seq: 3, text: "מי אתה?" }) + block({ type: "user", seq: 4, text: "🎥 שלום" }) + block({ type: "snapshot", events: [{ type: "user", text: "🎥 שלום" }] }) + block({ type: "assistant", seq: 5, text: "כן" });
let wrong = 0;
for (let cut = 1; cut < wire.length; cut += 1) { const w = streamAsWritten(); if (w(wire.subarray(0, cut)) + w(wire.subarray(cut)) !== want) wrong += 1; }
eq(wrong, 0, "the live stream says the same, wherever its pieces are cut");

console.log(bad ? `FAILED ${bad}` : "all good");
process.exit(bad ? 1 : 0);
