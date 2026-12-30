// he is talked to in the console's own bubble (DGO-4648): what the world asks, what it is told, and what is an order to him. node tests/test_bubble.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const at = process.env.AT || join(dirname(fileURLToPath(import.meta.url)), "../static"); globalThis.window = globalThis;
const { Bubble, holder, orderOf } = await import(join(at, "world/bubble.js"));

// an order is one plain thing, as it is said to a person who stands there
const is = { out: ["צא החוצה", "עזריה, צא החוצה!", "היי עזריה תצא החוצה בבקשה", "לצאת החוצה", "לך החוצה", "בוא נצא החוצה", "צא לרחוב", "go outside", "Azaria, step out please"], here: ["בוא", "בוא אליי", "בוא הנה", "תבוא לפה", "תתקרב", "בוא איתי", "come here", "Follow me"],
  back: ["חזור פנימה", "תחזור לדלפק", "תחזור לקבלה", "חזור למקום שלך", "תיכנס פנימה", "go back to the desk", "come back"], stay: ["עצור", "חכה רגע", "תישאר כאן", "stop", "wait here"], tour: ["קח אותי לסיור", "תעשה לי סיור", "בוא נצא לסיור", "תראה לי את הלשכה", "show me around"] };
for (const [name, list] of Object.entries(is)) for (const t of list) assert.deepEqual(orderOf(t), { do: name }, t);
for (const [t, to] of [["לך למרפסת", "terrace"], ["תלך לשולחן הקבוצה", "group"], ["בוא נלך לחלל המנוחה", "rest"], ["גש אל אזור העבודה", "work"], ["go to the terrace", "terrace"]]) assert.deepEqual(orderOf(t), { do: "to", to }, t);
for (const t of ["תחזור", "עזריה חזור"]) assert.deepEqual(orderOf(t), { do: "back", bare: true }, "an order only to one who is away from his desk");
for (const t of ["", "צא החוצה ותגיד לי מה יש שם", "אל תצא החוצה", "צא החוצה?", "תצא מהפרויקט הזה", "בוא נדבר על התקציב", "בוא נתחיל", "חזור אליי עם תשובה", "לך לאתר של רמי לוי", "עצור את הקונטיינר", "מה יש היום ביומן", "תחזור למייל של דנה", "תראה לי את המשימות", "stop the build", "go to the second page", "תכתוב לו: צא החוצה", "לך לעבודה", "תעבור לקבוצה", "שוב פנימה", "צא\nהחוצה", "x".repeat(300)]) assert.equal(orderOf(t), null, t);

// who holds this page: the browser's word, then the console this address is of, then where it came from
assert.equal(holder({ ancestorOrigins: ["https://console.a.b"], origin: "https://sky" }, null, ""), "https://console.a.b"); assert.equal(holder({ origin: "https://sky" }, "https://console.a.b", "https://auth"), "https://console.a.b");
assert.equal(holder({ origin: "https://one" }, "", ""), "https://one"); assert.equal(holder({ origin: "x" }, null, "https://c.d/e?f"), "https://c.d"); assert.equal(holder({ origin: "x" }, null, ""), "");

// a console that is there, played by hand
const make = (to = "https://console") => {
  const sent = [], told = [], on = {}, up = { postMessage: (m, o) => { assert.equal(o, to, "to the console alone"); assert.equal(m.type, "bina:azaria"); sent.push(m); } }, here = { addEventListener: (k, f) => { (on[k] = on[k] || []).push(f); } };
  const b = new Bubble({ can: () => told.push(["can"]), closed: (...a) => told.push(["closed", ...a]), state: (x) => told.push(["state", x]), body: (r, x) => told.push(["body", r, x]), order: (t) => (orderOf(t) ? "יוצא החוצה." : "") }, to, up, here);
  return { b, sent, told, on, say: (m, e = {}) => on.message.forEach((f) => f({ source: up, origin: to, data: { type: "bina:azaria", ...m }, ...e })) };
};
{ const w = make(); assert.deepEqual(w.sent.map((m) => m.op), ["hello"]); assert.equal(w.b.meet(), false, "nobody answered yet: the card here"); w.say({ op: "can", on: true }); assert.deepEqual(w.told, [["can"]]);
  assert.equal(w.b.meet(), true); assert.equal(w.b.meet(), true); assert.equal(w.sent.filter((m) => m.op === "open").length, 1, "asked for once"); w.say({ op: "state", does: "works" }); assert.deepEqual(w.told.at(-1), ["state", "works"], "he was at work when it opened"); w.say({ op: "opened" }); assert.ok(w.b.open);
  assert.equal(w.b.box(1000, 800), null, "where it is is not known yet"); w.say({ op: "top", top: 0.55, left: 0.2, right: 1.4 }); assert.deepEqual(w.b.box(1000, 800), { top: 440.00000000000006, left: 200, right: 1000 });
  w.say({ op: "body", role: "a", move: "thanks", energy: 9, sure: "x" }); assert.deepEqual(w.told.at(-1), ["body", "a", { move: "thanks", energy: 1, sure: 0 }]);
  w.say({ op: "do", n: 7, text: "צא החוצה" }); assert.deepEqual(w.sent.at(-1), { type: "bina:azaria", op: "did", n: 7, say: "יוצא החוצה." }); w.say({ op: "do", n: 8, text: "מה השעה" }); assert.equal(w.sent.at(-1).say, "", "words are not an order");
  const n = w.told.length; w.say({ op: "closed", why: "", words: "" }, { origin: "https://else" }); w.say({ op: "closed" }, { source: {} }); assert.equal(w.told.length, n, "heard from the console alone"); w.say({ op: "closed" }); assert.deepEqual(w.told.at(-1), ["closed", "", ""]); assert.equal(w.b.open, false); w.say({ op: "do", n: 9, text: "צא החוצה" }); assert.equal(w.sent.at(-1).say, "", "put away, nothing is an order"); }
{ const w = make(); w.say({ op: "can", on: true }); w.b.meet(); w.say({ op: "opened" }); w.say({ op: "closed", why: "off", words: "מה קורה" }); assert.deepEqual(w.told.at(-1), ["closed", "off", "מה קורה"], "his page did not come: the words are the card's"); const n = w.sent.length; assert.equal(w.b.meet(), false); assert.equal(w.sent.length, n, "and it is not tried again at once, or the two would open each other for ever"); }
{ const w = make(); w.say({ op: "can", on: true }); w.b.meet(); w.b.leave(); assert.equal(w.sent.at(-1).op, "close"); w.say({ op: "opened" }); assert.equal(w.b.open, false); assert.equal(w.sent.at(-1).op, "close", "left before it came: put away"); w.b.meet(); w.say({ op: "opened" }); w.on.pagehide.forEach((f) => f()); assert.equal(w.sent.at(-1).op, "close", "a page that goes takes it along"); }
{ const w = make(); w.say({ op: "can", on: true }); w.b.meet(); w.say({ op: "opened" }); w.say({ op: "state", does: "hears" }); w.b.leave(); assert.ok(w.b.open && w.sent.at(-1).op !== "close", "somebody is being recorded: nothing of it is cut"); w.say({ op: "state", does: "" }); assert.equal(w.sent.at(-1).op, "close", "sent, and then it is put away"); assert.equal(w.b.open, false); }
{ const w = make(); w.say({ op: "can", on: true }); w.b.meet(); w.say({ op: "opened" }); w.say({ op: "state", does: "hears" }); w.b.leave(); w.b.meet(); w.say({ op: "state", does: "" }); assert.ok(w.b.open, "he came back to him meanwhile: it stays"); }
{ const w = make(); w.say({ op: "can", on: false }); assert.equal(w.b.meet(), false); assert.equal(w.told.length, 0); }
{ const alone = {}, b = new Bubble({}, "https://console", alone, alone); assert.equal(b.meet(), false, "a page that stands alone has its own card"); b.leave(); }

// told how he moves, he moves: a person's words go on until there is an answer, his own once
for (const f of ["lineman", "body-moves", "body"]) (0, eval)(readFileSync(join(at, f + ".js"), "utf8"));
const { Mien } = await import(join(at, "world/mien.js")); const poses = [], m = new Mien((p) => poses.push(p)), run = (s, t0) => { for (let t = t0; t < t0 + s; t += 1 / 30) if (poses.at(-1) === "body") m.pose(t); return t0 + s; };
let t = 1; m.does("hears"); assert.equal(poses.at(-1), "body"); t = run(8, t); assert.ok(m.cur, "he listens as long as he is spoken to"); m.does("works"); m.show("u", { move: "thanks", energy: 0.5, sure: 0.9 }); t = run(20, t); assert.ok(m.cur, "nobody answered yet");
m.show("a", { move: "nosuch", energy: 0.5, sure: 1 }); assert.ok(m.cur, "a movement he has not is not made"); m.show("a", { move: "thanks", energy: 0.5, sure: 0.9 }); m.does(""); assert.ok(m.cur, "the answer is played to its end"); t = run(20, t); assert.equal(m.cur, null); assert.equal(poses.at(-1), "");
m.does("works"); t = run(3, t); m.does(""); assert.equal(m.cur, null, "done with no word: he is his own again");
console.log("OK");
