// telling.js — a guest's card and the words of a tour, with no screen; and main.js brings the file only when one of the two is asked for.
//   node apps/skycity/tests/test_telling.mjs
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const at = join(dirname(fileURLToPath(import.meta.url)), "../static/world"), dir = mkdtempSync(join(tmpdir(), "telling-")), page = {};
globalThis.document = { getElementById: (id) => (page[id] ||= { textContent: "", hidden: false, dataset: {} }) };
const text = (id) => page[id].textContent.replace(/[\u2066\u2069]/g, "");
try {
  writeFileSync(join(dir, "telling.mjs"), readFileSync(join(at, "telling.js"), "utf8"));
  const { telling } = await import(join(dir, "telling.mjs"));
  let world = { working: [{ kind: "group" }, { kind: "talk" }], more: 3, resting: 7 }, guests = { people: 0, robots: 0 };
  const people = new Map(), t = telling({
    T: (he) => he, N: String, ACT: { read: "קורא" }, GATE: { signin: ["דלת הכניסה", "key"], edge: ["כתובת השרת", "server"] }, people, visitors: () => guests, spot: (k) => [k], aisle: (d) => [d.x, 1],
    board: () => ({ name: "דרייב" }), where: (p) => p.site + (p.path || ""), called: (g) => g.name, from: (g) => g.city, ago: (s) => `לפני ${s}`, world: () => world
  });

  // ── the card ──
  t.visitor({ name: "אורח", city: "חיפה", on: "phone", ip: "192.0.2.1", sure: false, pages: [{ site: "a.example", path: "/x", ago: 5 }, { door: "signin", path: "/y", did: "knock" }, { door: "nothing-known", did: "file" }] });
  assert.equal(text("card-name"), "אורח · חיפה"); assert.equal(text("card-now"), "בטלפון · קורא: a.example/x (לפני 5)");
  assert.equal(text("card-said"), "וגם: דפק: דלת הכניסה, בדרך ל/y · לקח קובץ: כתובת השרת"); assert.equal(text("card-facts"), "כתובת 192.0.2.1 · אדם או רובוט: זו הערכה, לפי הכתובת ומה שנפתח.");
  assert.ok(page.talk.hidden && page["card-open"].hidden && page["card-tour"].hidden, "nobody talks to a guest from here"); assert.deepEqual([text("card-state"), page["card-state"].dataset.act], ["אדם", "write"]);
  t.visitor({ name: "רובוט", robot: true, sure: true, app: "drive", pages: [{ site: "drive", ago: 1 }] });
  assert.equal(text("card-now"), "קורא: דרייב (לפני 1)", "an app is called by its name"); assert.deepEqual([text("card-said"), text("card-facts"), page["card-state"].dataset.act], ["", "", "read"], "nothing of the one before is left on it");

  // ── the tour: each stop says what is true when he comes to it ──
  assert.equal(t.stops.length, 5); assert.match(t.stops[0].say(), /5 שיחות/); assert.match(t.stops[2].say(), /1 יושבים/); assert.match(t.stops[3].say(), /אין אף אחד/); assert.match(t.stops[4].say(), /7 שיחות/);
  assert.deepEqual([t.stops[1].to(), t.stops[1].say()], [[-1.6, 15.7], "כרגע אין מי שעובד."]);
  people.set("a", { home: true, desk: { x: 4 }, s: { held: 1, title: "קל", now: "א" } }).set("b", { home: true, desk: { x: 9 }, s: { held: 9, title: "כבד", act: "read" } }).set("c", { home: false, desk: { x: 1 }, s: { held: 99 } });
  world = { working: [], more: 0, resting: 0 }; guests = { people: 2, robots: 1 };
  assert.deepEqual(t.stops[1].to(), [9, 1]); assert.equal(t.stops[1].say(), "השולחן הכי עמוס: כבד. עכשיו: קורא."); assert.match(t.stops[0].say(), /0 שיחות/); assert.match(t.stops[3].say(), /2 אנשים, 1 רובוטים/);

  // ── main.js: not there → he says so to nobody and stands nowhere: the card closes, and a tour ends as every tour does ──
  const main = readFileSync(join(at, "main.js"), "utf8"), line = (head) => { const l = main.split("\n").find((x) => x.startsWith(head)); assert.ok(l, head); return l; };
  assert.ok(!/^import .*telling/m.test(main), "the first screen does not wait for it");
  const say = console.warn; console.warn = () => {};
  const run = async (telling, during = () => {}) => {
    const log = [], f = new Function("telling", "log", "way", "time", "me", `
      let tour = { i: -1 }; const greeter = { x: 0, z: 0, say: "בוא איתי." }, crew = { send: (g, path, then) => { log.push(path.at(-1)); then(); } }; function stopTour() { log.push("home"); tour = null; }
      ${line("async function next()")}
      return { next, greeter, end() { tour = null; }, tour: () => tour };`)(telling, log, () => [], { value: 1 }, { x: 1, z: 1 });
    const going = f.next(); during(f); await going; return { ...f, log };
  };
  const stop = { to: () => [3, 4], say: () => "כאן" }, ok = await run(async () => ({ stops: [stop] }));
  assert.deepEqual([ok.log, ok.greeter.say, ok.tour().until], [[[3, 4]], "כאן", 7.5]); await ok.next(); assert.deepEqual(ok.log, [[3, 4], "home"], "after the last one he goes home");
  assert.deepEqual((await run(async () => { throw new Error("no network"); })).log, ["home"], "the words did not come: the tour ends");
  assert.deepEqual((await run(async () => ({ stops: [stop] }), (f) => f.end())).log, [], "it was ended while they were on their way: he is not sent anywhere");
  const card = async (telling, other) => { const box = { hidden: false }, log = [], f = new Function("telling", "$", "log", "a", "b", `let chosen = a; const card = (x) => { log.push(["card", x]); };\n${line("function visitor(")}\nvisitor(a); if (b) chosen = b;`); f(telling, () => box, log, { g: "his" }, other); await new Promise((r) => setTimeout(r, 5)); return [box.hidden, log]; };
  const seen = []; assert.deepEqual(await card(async () => ({ visitor: (g) => seen.push(g) })), [false, []]); assert.deepEqual(seen, ["his"]);
  assert.deepEqual(await card(async () => ({ visitor: (g) => seen.push(g) }), {}), [true, []], "another was touched meanwhile"); assert.equal(seen.length, 1); assert.deepEqual((await card(async () => { throw new Error("410"); }))[1], [["card", null]]);
  console.warn = say; console.log("OK");
} finally { rmSync(dir, { recursive: true, force: true }); }
