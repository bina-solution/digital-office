// DGO-4140: Azaria keeps what a Claude conversation last said (kept.mjs) — fast when the app is slow, there when it is away.
// Run: node test_kept.mjs
import { existsSync, mkdtempSync, readdirSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createKept } from "./kept.mjs";

let failed = 0;
const check = (what, got, want) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed++;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const after = (ms, v) => new Promise((r, j) => setTimeout(() => (v instanceof Error ? j(v) : r(v)), ms));
const dir = path.join(mkdtempSync(path.join(tmpdir(), "kept-")), "claude");
const make = () => createKept({ dir, wait: 30 });
const rows = [{ id: "local_1", title: "א", running: true }], more = [{ id: "local_2", title: "ב", running: true }];

const BIG = { limit: 400 };
let k = make(), r;
check("nothing kept yet: the list waits for the app", await k.list("bina-claude", () => after(60, rows)), { rows, ok: true });
r = await k.list("bina-claude", () => after(700, more));
check("a slow app: what is kept, in time, and marked", r, { rows, ok: true, kept: true });
check("…and the read that asks for the app's own word waits for it", await k.list("bina-claude", () => after(700, more), true), { rows: more, ok: true });
r = await k.list("bina-claude", () => after(1, new Error("away")));
check("the app is away: the list stays, and says so", r, { rows: more, ok: false, error: "away" });
let asked = 0; const slow = () => { asked++; return after(120, more); };
await Promise.all([k.list("b2", slow), k.list("b2", slow), k.list("b2", slow)]);
check("three readers of a slow app ask it once", asked, 1);
await after(50); k = make();
check("a door that restarted while the app is away: the list is there, and nobody in it is said to be working", (await k.list("bina-claude", () => after(1, new Error("away")))),
  { rows: [{ id: "local_1", title: "א", running: false, waiting: null, waiting_since: null, question: null }], ok: false, error: "away" });

const doc = (n) => ({ id: "local_1", engine: "claude", app: "bina-claude", events: Array.from({ length: n }, (_, i) => ({ seq: i, type: "user", text: `${i}` })), more: false });
check("a conversation read for the first time is the app's", (await k.read("local_1", () => after(60, doc(3)), BIG)).events.length, 3);
await after(50);
r = await k.read("local_1", () => after(700, doc(5)), BIG);
check("a slow app: the kept conversation, marked", [r.kept, r.events.length], [true, 3]);
check("the read that asks for the app's own word joins the one already asked: a slow app is asked once", (await k.read("local_1", () => after(60, doc(6)), { ...BIG, fresh: true })).events.length, 5);
check("…and the next one is the app's again", (await k.read("local_1", () => after(60, doc(6)), { ...BIG, fresh: true })).events.length, 6);
check("a tail is the app's answer, and never takes the place of what is kept", [(await k.read("local_1", () => after(1, doc(2)), { limit: 200 })).events.length, (await k.read("local_1", () => after(700, doc(7)), BIG)).events.length], [2, 6]);
await after(800); k = make();
r = await k.read("local_1", () => after(1, new Error("away")), BIG);
check("a restarted door, the app away: the conversation opens (its file is written at most every 20 s)", [r.kept, r.events.length], [true, 3]);
const said = (e) => `${e.status || ""} ${e.message}`;
check("the app says it does not have it: said, never covered by a copy", await k.read("local_1", () => after(1, Object.assign(new Error("gone"), { status: 404 })), BIG).catch(said), "404 gone");
check("…and its copy goes with it", existsSync(path.join(dir, "local_1.json")), false);
check("nothing kept and the app away: its refusal, as before", await k.read("local_9", () => after(1, Object.assign(new Error("away"), { status: 502 })), BIG).catch(said), "502 away");
await k.read("local_big", () => after(1, { ...doc(900), id: "local_big" }), BIG); await after(50);
check("the last 500 events are kept", (await k.read("local_big", () => after(1, new Error("away")), BIG)).events.length, 500);
await k.read("../x", () => after(1, doc(2)), BIG); await after(50);
check("files are private, and only under their own names", [readdirSync(dir).filter((f) => !/^(list-[\w-]+|local_\w+)\.json$/.test(f)), (statSync(dir).mode & 0o777).toString(8), (statSync(path.join(dir, "local_big.json")).mode & 0o777).toString(8)], [[], "700", "600"]);

// «שומר אצלו הכל» (msg 7810): what is in the list is kept before its first open
{
  const reads = [], how = (fail) => (row) => { reads.push(row.id); return fail && row.id === fail ? after(1, new Error("away")) : after(1, { ...doc(4), id: row.id }); };
  const at = (min) => new Date(Date.now() - min * 60000).toISOString(), quick = { pause: 1, rest: 300 };
  const list = [{ id: "local_a", updated_at: at(5) }, { id: "local_run", updated_at: at(1), running: true }, { id: "local_b", updated_at: at(9) }, { id: "local_c", updated_at: at(20) }];
  await Promise.all([k.warm(list, how(), { ...quick, most: 3 }), k.warm(list, how(), quick)]); await after(60);
  check("the newest are read ahead, once each, one at work too while nothing of it is kept", reads, ["local_a", "local_run", "local_b"]);
  check("…so their first open is there though the app is away", (await k.read("local_a", () => after(700, doc(9)), BIG)).kept, true);
  list[1].updated_at = new Date(Date.now() + 1000).toISOString();
  await k.warm(list, how(), quick);
  check("what did not change is not read again, and one at work is left to its reader", reads, ["local_a", "local_run", "local_b", "local_c"]);
  list[0].updated_at = new Date(Date.now() + 1000).toISOString();
  k = make(); await k.warm(list, how("local_a"), quick); await k.warm(list, how(), quick);
  check("one that changed is; an app that does not answer is left to rest", reads.slice(4), ["local_a"]);
  await after(320); await k.warm(list, how(), quick);
  check("…and asked again after it", reads.slice(5), ["local_a"]);
  // two apps, one away: the other's are read all the same
  const two = [{ id: "local_x", app: "one", updated_at: at(1) }, { id: "local_y", app: "two", updated_at: at(2) }, { id: "local_z", app: "one", updated_at: at(3) }];
  reads.length = 0; await k.warm(two, how("local_x"), quick);
  check("an app that is away does not hold the other's back, and is not asked again", reads, ["local_x", "local_y"]);
  // somebody waits for a read: the one ahead of time comes after it
  const order = [], person = k.read("local_p", () => after(80, doc(2)).then((v) => { order.push("person"); return v; }), BIG);
  await k.warm([{ id: "local_w", updated_at: at(1) }], () => { order.push("ahead"); return after(1, doc(2)); }, quick); await person;
  check("a read ahead waits for the one somebody asked for", order, ["person", "ahead"]);
  // asked at the end of a turn and written later: it is as old as its question
  await k.read("local_late", () => after(300, { ...doc(2), id: "local_late" }), { ...BIG, fresh: true }); await after(60);
  const ended = new Date(Date.now() - 200).toISOString(); order.length = 0;
  await k.warm([{ id: "local_late", updated_at: ended }], () => { order.push("late"); return after(1, doc(3)); }, quick);
  check("a copy asked for before the last change is read again", order, ["late"]);
}

console.log(failed ? `${failed} FAILED` : "all passed");
process.exit(failed ? 1 : 0);
