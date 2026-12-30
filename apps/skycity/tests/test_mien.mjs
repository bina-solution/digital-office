// «עזריה בגוף» in the world: the chat's own reader and movements, played here. node tests/test_mien.mjs
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
const at = process.env.AT || join(dirname(fileURLToPath(import.meta.url)), "../static"), W = process.env.WEB || at; globalThis.window = globalThis;
for (const f of ["lineman", "body-moves", "body", "body-model"]) (0, eval)(readFileSync(join(W, f + ".js"), "utf8"));
const { Mien, sentences } = await import(process.env.MIEN || join(at, "world/mien.js"));

assert.deepEqual(sentences("**בוצע.** הקובץ נשלח! `x`\n```\nrm -rf\n```\n- - -\nרוצה שאמשיך?"), ["בוצע.", "הקובץ נשלח!", "רוצה שאמשיך?"]);
const said = [], m = new Mien((p) => said.push(p)); assert.equal(m.pose(1), null, "at rest the body is the world's");

// asked: he moves at once, and goes on until there is an answer
const r = m.hear("תודה רבה עזריה, אתה אלוף"); assert.equal(r.move, "thanks"); assert.equal(said.at(-1), "body");
let t = 1; const seen = new Set(), keys = ["hip"]; for (; t < 40; t += 1 / 30) { const p = m.pose(t); assert.ok(p && ["x", "up", "sp", "hd", "la", "lf", "ra", "rf", "lx", "ly", "rx", "ry", "lk", "rk"].every((k) => Number.isFinite(p[k])), "a whole pose"); seen.add(JSON.stringify(p)); }
assert.ok(seen.size > 100, "he moves"); assert.ok(m.cur, "nobody answered yet");

// answered: a movement a sentence, and then he is his own again
const l = m.answer("שלום! בדקתי את זה. הכל מוכן ונשלח ללקוח. סליחה על העיכוב."); assert.equal(l.length, 4); assert.ok(new Set(l.map((x) => x.move)).size > 1, l.map((x) => x.move).join()); console.log(l.map((x) => x.move + " " + x.sure.toFixed(2)).join(" | "));
const draw = (x, t) => { if (said.at(-1) === "body") x.pose(t); };                    // the world asks him only while his body is the pose (azaria.js)
for (const end = t + 60; t < end && m.cur; t += 1 / 30) draw(m, t); assert.equal(m.cur, null, "the answer ended"); assert.equal(said.at(-1), "");
// a sentence his hands say does not hold the ones after it
{ const l = m.answer("הטמפרטורה בחוץ היא 14 מעלות. הכל מוכן ונשלח ללקוח. סליחה על העיכוב."), ids = new Set(); assert.ok(["none", "listen", "show"].includes(l[0].move), "the first is said with his hands: " + l[0].move); for (const end = t + 60; t < end && m.cur; t += 1 / 30) { ids.add(m.cur.id || "hands"); draw(m, t); } assert.equal(m.cur, null, "stuck at his hands"); assert.ok(ids.has("hands") && ids.has("done") && ids.has("sorry"), [...ids].join()); }
m.answer(""); assert.equal(m.cur, null); m.hear("בוא נתחיל"); m.pose(t + 500); assert.ok(m.cur, "a tab that slept does not jump him to the end");
// a slow device (three pictures a second) says it in the time a fast one does, not ten times later
const long = (fps) => { const x = new Mien(() => {}); let t = 5; x.pose(t); x.answer("שלום! בדקתי את זה. הכל מוכן ונשלח ללקוח. סליחה על העיכוב."); while (x.cur && t < 200) x.pose(t += 1 / fps); return t - 5; };
const fast = long(60), slow = long(3); console.log("seconds:", fast.toFixed(1), slow.toFixed(1)); assert.ok(slow < fast * 1.35, `${slow} against ${fast}`);
console.log("OK");
