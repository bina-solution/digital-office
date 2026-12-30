// DGO-4604 («עזריה מושלם» r05): the list says the truth of every conversation. Measured 2026-12-28 on the HP: a turn that
// failed looked in the list like one that ended, a turn that hangs like one that works, and a turn that ended an hour
// after it was asked for never read as new — the harness's `updatedAt` is the person's last MESSAGE, and every list put
// the clock back to it. stateHTML is read out of web/app.js and class Live out of server.mjs, so this tests the code that
// runs. Run: node test_list_truth.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const web = readFileSync(path.join(here, "..", "web", "app.js"), "utf8"), door = readFileSync(path.join(here, "server.mjs"), "utf8");
const part = (src, re, name) => {
  const m = re.exec(src)?.[0];
  if (!m) { console.error(`FAIL could not find ${name}`); process.exit(1); }
  return m;
};
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// ── the row ──
const stateHTML = new Function("L", `${part(web, /\n  const STILL_MIN = [^\n]*\n  const stillFor = [^\n]*\n/, "stillFor")}${
  part(web, /\n  function stateHTML\(s, fresh\) \{[\s\S]*?\n  \}\n/, "stateHTML")}\nreturn stateHTML;`)((he) => he);
const says = (s, fresh = false) => { const h = stateHTML(s, fresh); return [/class="dot (\w+)"/.exec(h)?.[1] || null, h.replace(/<[^>]*>/g, "")]; };
const ago = (min) => new Date(Date.now() - min * 60000 - 5000).toISOString();
check(says({ running: true, moved_at: ago(1) }), ["run", ""], "works: the pulse");
check(says({ running: true, moved_at: null }), ["run", ""], "works, and when it last moved is not known: nothing is claimed");
check(says({ running: true, moved_at: ago(19) }), ["run", ""], "nineteen quiet minutes: still at work");
check(says({ running: true, moved_at: ago(20) }), ["still", "20 דק׳ בלי תזוזה"], "twenty: how long nothing moved, and no pulse");
check(says({ running: true, moved_at: ago(300) }), ["still", "5 שעות בלי תזוזה"], "…in hours when it is hours");
check(says({ running: false, moved_at: ago(300) }), [null, ""], "a conversation that does not run is not stuck");
check(says({ running: true, waiting: "question", moved_at: ago(300) }), ["wait", "ממתין לך"], "it waits for him: that, not «nothing moved»");
check(says({ running: false, can_retry: true, turn_failed: true }, true), ["bad", "נכשלה, אפשר להמשיך"], "a failed turn that can go on");
check(says({ running: false, can_retry: false, turn_failed: true }, true), ["bad", "נכשלה"], "one that cannot (a key, a quota): failed, no promise");
check(says({ running: true, can_retry: true, turn_failed: true, moved_at: ago(0) }), ["run", ""], "it went on: at work again");
check(says({ running: false }, true), ["new", ""], "ended since he looked");
check(says({ running: false }, false), [null, ""], "ended, and he saw it: nothing more to say");
check(says({ failed: true, maybe: true, can_retry: true }), ["bad", "לא ידוע אם נשלח"], "his message that was not taken comes first");

// ── the door ──
let list = [];
const Live = new Function("rpc", "mux", "goOnAfterFailure", "LIST_REFRESH_MS", "LIST_SOON_MS",
  `${part(door, /const changesOf = [^\n]*\n/, "changesOf")}${part(door, /class Live \{[\s\S]*?\n}\n/, "class Live")}return Live;`)(
  () => Promise.resolve({ items: list }), {}, () => {}, 20000, 8000);
const live = new Live(), at = (id) => live.items.get(id);
const HOUR = 3600000, asked = Date.now() - HOUR;
list = [{ sessionId: "s", running: true, updatedAt: asked }];
await live.refreshList(true);
check([at("s").updatedAt, at("s").movedAt], [asked, undefined], "a list alone: the time it gives, and no word on when it moved");
live.apply({ type: "projection", sessionId: "s", seq: 5, changes: [{ key: "title", val: "x" }, { key: "modelSelection", val: {} }] });
check([at("s").updatedAt, at("s").movedAt], [asked, undefined], "a name or a model is written on it: nothing happened in it");
live.apply({ type: "projection", sessionId: "s", seq: 6, changes: [{ key: "turnBoundary", val: {} }] });
const moved = at("s").movedAt;
await live.refreshList(true);
check([moved > asked, at("s").updatedAt === moved], [true, true], "its turn moved: that is its time, and the next list does not put it back to his message");

list.push({ sessionId: "kid", origin: "subagent", parentSessionId: "s", running: true, updatedAt: asked }, { sessionId: "fork", parentSessionId: "s", updatedAt: asked });
await live.refreshList(true);
at("s").movedAt = at("s").updatedAt = asked;
live.apply({ type: "projection", sessionId: "fork", seq: 2, changes: [{ key: "turnBoundary", val: {} }] });
check(at("s").movedAt, asked, "an edited message's fork moved: that is its own, not his conversation's");
live.apply({ type: "projection", sessionId: "kid", seq: 2, changes: [{ key: "turnBoundary", val: {} }] });
check(at("s").movedAt > asked, true, "its helper works: a conversation that waits for a helper is not still");
at("s").movedAt = asked;
live.apply({ type: "jobs", sessionId: "s", jobs: [] });
check(at("s").movedAt > asked, true, "a command of it in the background said something: not still");
let first = 0;
const again = new Live(); again.onFirst = () => { first += 1; };
await again.refreshList(true); await again.refreshList(true);
check(first, 1, "after a restart the ends are read once, when the first list is in: a failed turn is still failed");

// ── what he saw is seen: he watches an answer end and leaves before the next list — the door's later time is no news to him ──
const sees = (now) => {
  const st = { seen: { s: asked }, sessions: [] }, s = { id: "s", updated_at: new Date(asked).toISOString() };
  new Function("st", "sessionOf", "store", `${part(web, /\n  function markSeen\(id, now\) \{[\s\S]*?\n  \}\n/, "markSeen")}return markSeen;`)(st, () => s, { set() {} })("s", now);
  return st.seen.s >= Date.now() - 1000;
};
check([sees(true), sees(false)], [true, false], "left while he was looking: seen to its last word; otherwise only what the list said");
check(/st\.loadedFor === st\.cur && !document\.hidden\) markSeen\(st\.cur, true\);/.test(web), true, "…and open() says so of the one he leaves");

const end = (seq, reason) => ({ type: "turn.end", seq, reason });
live.noteEnd("s", [end(7, { kind: "error", error: { code: "QUOTA", message: "m" } })]);
check(at("s").failed, { code: "QUOTA" }, "a turn that ended on an error: failed, whatever the error");
live.noteEnd("s", [end(7, { kind: "error", error: {} }), { type: "turn.start", seq: 8 }, end(9, { kind: "completed" })]);
check(at("s").failed, null, "…and the next one that answered clears it");
live.noteEnd("s", [end(10, { kind: "cancelled" })]);
check(at("s").failed, null, "a turn he stopped did not fail");
live.noteEnd("s", [end(11, { kind: "error", error: { code: "X" } }), { type: "turn.start", seq: 12 }]);
check(at("s").failed, null, "a turn that runs says nothing yet");
live.noteEnd("nobody", [end(1, { kind: "error" })]);
check(at("nobody"), undefined, "an end of a conversation it does not hold opens no row");

if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
