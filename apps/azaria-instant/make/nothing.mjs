// nothing.mjs — what people say to Azaria that asks for no act, for the reader to learn to leave alone (DGO-4571).
//
//   node nothing.mjs <the body's sentences .jsonl> >> teach.jsonl
//
// They were written for his body language (role, text, move), by a teacher that knew of no act here: «תעצור שנייה, אני חוזר
// אליך» is no word about music. Only the movements that no act stands behind are taken; an order, a search, the clock, a thing
// to show, a song and a recording are left out, for an act may well be meant there. Every third call is the exam's (mark.mjs).
import { readFileSync } from "node:fs";
const NONE = new Set(["jacks", "tap", "think", "guard", "sorry", "rest", "scratch", "stretch", "hello", "wait", "thanks", "meditate", "none", "done", "pace", "yoga", "ask"]);
const ASKS = /^(?:עזריה\s+)?(?:ת?שלחי?|תכתבי?|תכתוב|תזכירי?|תזכיר|תתקשרי?|send|call|remind)(?=\s)|(?:מוזיק|מוסיק|(?:^|\s)ה?שיר(?:ים)?(?=\s|$)|music|song)/i;
const calls = new Map(), seen = new Set(), out = [];
for (const l of readFileSync(process.argv[2], "utf8").split("\n").filter(Boolean).map((x) => JSON.parse(x))) {
  if (l.role !== "u" || !NONE.has(l.move) || ASKS.test(l.text) || seen.has(l.text)) continue; seen.add(l.text);
  if (!calls.has(l.call)) calls.set(l.call, calls.size + 1);
  out.push(JSON.stringify({ act: "none", text: l.text, in: {}, call: `said#${calls.get(l.call)}` }));
}
process.stdout.write(out.join("\n") + "\n");
