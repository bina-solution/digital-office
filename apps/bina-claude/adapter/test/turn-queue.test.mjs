// How many turns the office's Claude runs at once (turn-queue.mjs, DGO-2126): a turn asked for at the cap waits in a
// line kept on disk, under an id its sender is given; the line never lets a newcomer jump a turn that could start,
// starts the first waiting turn that can start when a slot frees, keeps — never drops — a turn whose start pressed
// nothing (backed off, so it holds nobody), drops and reports — never resends — one that may have been delivered,
// never starts again one a restart cut in the middle, and a retry of the same message keeps its place and its id.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { capOf, mayStart, createTurnQueue, DEFAULT_CAP, OWNER_TRIES, LEFT_TRIES, leftBackoff, backoff, CRIT_HOLD_MS } from "../turn-queue.mjs";

const tmpFile = () => path.join(fs.mkdtempSync(path.join(os.tmpdir(), "turn-queue-")), "turn-queue.json");
const quiet = () => {};
const onDisk = (file) => JSON.parse(fs.readFileSync(file, "utf8")).items;
const refuse = (code) => { const e = new Error(code); e.code = code; throw e; };

test("capOf: the office's number 0–64, the default for nothing or anything else", () => {
  assert.equal(capOf(undefined), DEFAULT_CAP);
  assert.equal(capOf(""), DEFAULT_CAP);
  assert.equal(capOf("  "), DEFAULT_CAP);
  assert.equal(capOf("0"), 0);
  assert.equal(capOf("4"), 4);
  assert.equal(capOf(" 6 "), 6);
  assert.equal(capOf("64"), 64);
  const said = [];
  assert.equal(capOf("65", (m) => said.push(m)), DEFAULT_CAP);
  assert.equal(capOf("-1", (m) => said.push(m)), DEFAULT_CAP);
  assert.equal(capOf("four", (m) => said.push(m)), DEFAULT_CAP);
  assert.equal(capOf("2.5", (m) => said.push(m)), DEFAULT_CAP);
  assert.equal(said.length, 4, "every unreadable value is said");
});

test("mayStart: no cap starts always; under the cap with nobody waiting starts; a waiting line is never jumped", () => {
  assert.equal(mayStart({ cap: 0, active: 99, queued: 5 }), true);
  assert.equal(mayStart({ cap: 4, active: 3, queued: 0 }), true);
  assert.equal(mayStart({ cap: 4, active: 4, queued: 0 }), false);
  assert.equal(mayStart({ cap: 4, active: 9, queued: 0 }), false);
  assert.equal(mayStart({ cap: 4, active: 0, queued: 1 }), false);
});

test("the line: places and ids, a retry keeps both, kept on disk across a restart", () => {
  const file = tmpFile();
  let active = 4;
  const q = createTurnQueue({ file, cap: 4, active: () => active, start: async () => "x", log: quiet });
  assert.equal(q.allows(), false);
  const a = q.enqueue("new", "pending-a", "first");
  const b = q.enqueue("send", "local_b", "second");
  assert.deepEqual([a.place, b.place], [1, 2]);
  assert.match(a.qid, /^[0-9a-f-]{36}$/);
  assert.deepEqual(q.enqueue("new", "pending-a", "first"), a, "the same message asked again keeps its place and id");
  assert.equal(q.length(), 2);
  assert.equal(q.place("local_b"), 2);
  assert.equal(q.place("local_none"), 0);
  assert.deepEqual(q.qids("local_b"), [b.qid]);
  assert.equal(q.count("local_b"), 1);
  active = 0;
  assert.equal(q.allows(), false, "a free slot belongs to the waiting turn, not to a newcomer");
  const again = createTurnQueue({ file, cap: 4, active: () => 4, start: async () => "x", log: quiet });
  assert.equal(again.length(), 2, "an adapter restart keeps the line");
  assert.equal(again.place("pending-a"), 1);
  assert.deepEqual(again.qids("pending-a"), [a.qid]);
});

test("the same words for the same session while they still wait are one message, however late; once sent, a new one", async () => {
  const file = tmpFile();
  let clock = 1000, active = 1;
  const q = createTurnQueue({ file, cap: 1, active: () => active, start: async (it) => it.target, log: quiet, now: () => clock });
  const one = q.enqueue("send", "local_c", "continue");
  clock += 3 * 3600000;                            // hours later — a sender who could not see that it waits sends it again
  assert.deepEqual(q.enqueue("send", "local_c", "continue"), one, "the same message: never queued twice");
  assert.equal(q.enqueue("send", "local_other", "continue").place, 2, "another session's is another message");
  active = 0;
  await q.tick();
  const two = q.enqueue("send", "local_c", "continue");
  assert.notEqual(two.qid, one.qid, "sent: the same words now are a second message");
});

test("a start refused for the owner's own work in the app is given up after OWNER_TRIES, reported, never sent", async () => {
  const file = tmpFile();
  const failed = [];
  let clock = 0, tries = 0;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => clock,
                              retryable: () => true, owners: (e) => e.code === "not-sent",
                              failed: (it, e) => failed.push([it.target, e.code]),
                              start: async () => { tries++; refuse("not-sent"); } });
  q.enqueue("send", "local_draft", "behind his draft");
  for (let i = 0; i < 5; i++) { await q.tick(); clock += 60001; }
  assert.equal(tries, OWNER_TRIES, "tried OWNER_TRIES times, each one pulling his screen — no more");
  assert.equal(q.length(), 0);
  assert.deepEqual(failed, [["local_draft", "not-sent"]]);
});

test("the owner's refusals are counted apart: another drive before them is not his work", async () => {
  const file = tmpFile();
  const codes = ["locked", "not-sent", "locked", "not-sent"];
  let clock = 0, tries = 0;
  const failed = [];
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => clock,
                              retryable: () => true, owners: (e) => e.code === "not-sent",
                              failed: (it, e) => failed.push(e.code),
                              start: async () => { refuse(codes[tries++]); } });
  q.enqueue("send", "local_s", "x");
  for (let i = 0; i < 3; i++) { await q.tick(); clock += 60001; }
  assert.equal(q.length(), 1, "locked, his draft, locked: one refusal of his so far — still waiting");
  await q.tick();
  assert.deepEqual([q.length(), failed], [0, ["not-sent"]], "his second: given up, reported");
});

test("blocked: told when nothing can start — all wait on their sessions (one may be a dead process's file)", async () => {
  const file = tmpFile();
  let told = 0;
  const q = createTurnQueue({ file, cap: 4, active: () => 1, log: quiet, ready: () => false, blocked: () => { told++; },
                              start: async () => "x" });
  q.enqueue("send", "local_busy", "after its turn");
  await q.tick();
  assert.equal(told, 1);
});

test("tick: nothing starts at the cap (the hook is told); one turn per tick when a slot frees, the oldest first", async () => {
  const file = tmpFile();
  let active = 4, told = 0;
  const started = [];
  const q = createTurnQueue({ file, cap: 4, active: () => active, log: quiet, blocked: () => { told++; },
                              start: async (it) => { started.push(it.target); active++; return it.target; } });
  q.enqueue("new", "pending-a", "one");
  q.enqueue("new", "pending-b", "two");
  assert.equal(await q.tick(), null);
  assert.deepEqual(started, []);
  assert.equal(told, 1, "turns wait at the cap: the hook is told (the adapter asks which live files are dead)");
  active = 3;
  assert.equal(await q.tick(), "pending-a");
  assert.equal(await q.tick(), null, "the start took the free slot");
  assert.deepEqual(started, ["pending-a"]);
  active = 2;
  await q.tick();
  assert.deepEqual(started, ["pending-a", "pending-b"]);
  assert.equal(q.length(), 0);
  assert.equal(onDisk(file).length, 0, "what started leaves the file too");
});

test("the owner's turn never waits for the cap (DGO-3169, msg 4004): first in the line, whatever the count", async () => {
  // 2026-12-10 on the HP: 6 turns ran of 4, and his new chat in the console said «בתור ל-Claude · מקום 2»
  const file = tmpFile();
  let active = 4;
  const started = [];
  const q = createTurnQueue({ file, cap: 4, active: () => active, log: quiet,
                              start: async (it) => { started.push(it.target); active++; return it.target; } });
  q.enqueue("send", "local_worker1", "work");
  q.enqueue("new", "pending-worker2", "more work");
  assert.equal(q.allows(), false, "a worker never jumps the line");
  assert.equal(q.allows(true), true, "his newcomer passes the workers, at any count");
  active = 9;
  assert.equal(q.allows(true), true, "…nine running of four too");
  assert.deepEqual(q.enqueue("new", "pending-chat", "שלום", true), { place: 3, qid: onDisk(file)[2].qid });
  assert.equal(onDisk(file)[2].owner, true, "his mark is on disk: a restart keeps it first");
  q.enqueue("new", "pending-chat2", "עוד אחד", true);
  assert.equal(await q.tick(), "pending-chat", "over the cap his turn starts, ahead of both workers");
  assert.equal(await q.tick(), "pending-chat2", "…and his next one too: no limit for him");
  assert.equal(await q.tick(), null, "the workers still wait over the cap");
  active = 3;
  assert.equal(await q.tick(), "local_worker1", "a slot under the cap: the oldest worker");
  q.enqueue("send", "local_s", "first of the session");
  q.enqueue("send", "local_s", "second of the session", true);
  active = 2;
  assert.equal(await q.tick(), "pending-worker2", "his message held behind its own session's earlier one lifts nobody");
  assert.equal(await q.tick(), "local_s");
  active = 50;
  assert.equal(await q.tick(), "local_s", "…then it goes, at any count, as his");
  assert.deepEqual(started, ["pending-chat", "pending-chat2", "local_worker1", "pending-worker2", "local_s", "local_s"]);
  assert.equal(q.length(), 0);
  assert.equal(mayStart({ cap: 4, active: 40, queued: 3, owner: true }), true);
  assert.equal(mayStart({ cap: 4, active: 4, queued: 0 }), false);
  assert.equal(mayStart({ cap: 0, active: 9, queued: 3 }), true, "no cap: as before");
});

test("a group item kept on disk before DGO-3169 is the owner's after a restart", async () => {
  const file = tmpFile();
  fs.writeFileSync(file, JSON.stringify({ v: 1, items: [
    { qid: "q1", kind: "send", target: "local_w", text: "work", at: Date.now() },
    { qid: "q2", kind: "new", target: "pending-sonnet", text: "/sonnet היי", at: Date.now(), group: true }] }));
  const q = createTurnQueue({ file, cap: 4, active: () => 7, log: quiet, start: async (it) => it.target });
  assert.equal(await q.tick(), "pending-sonnet", "the group's item goes at 7 of 4, before the worker");
  assert.equal(await q.tick(), null);
});

test("the memory floor (DGO-3169): below it a worker's turn waits in the line, never the owner's", async () => {
  const file = tmpFile();
  let roomy = false;
  const q = createTurnQueue({ file, cap: 4, active: () => 0, room: () => roomy, log: quiet, start: async (it) => it.target });
  assert.equal(q.allows(), false, "a worker's newcomer waits below the floor, under the cap");
  assert.equal(q.allows(true), true, "his never does");
  q.enqueue("send", "local_w", "work");
  q.enqueue("send", "local_o", "his", true);
  assert.equal(await q.tick(), "local_o");
  assert.equal(await q.tick(), null, "the worker waits for memory");
  roomy = true;
  assert.equal(await q.tick(), "local_w", "…and goes once there is room");
  const nocap = createTurnQueue({ file: tmpFile(), cap: 0, active: () => 0, room: () => false, log: quiet, start: async () => "x" });
  assert.equal(nocap.allows(), false, "with no cap the floor still holds a worker");
});

test("own: who asked for a session's last turn — the owner's is kept on disk a day, a worker's delivery takes it back", () => {
  const file = tmpFile();
  let t = 1_000_000;
  const q = createTurnQueue({ file, cap: 4, active: () => 0, log: quiet, start: async () => "x", now: () => t });
  assert.equal(q.owned("local_a"), false);
  q.own("local_a", true);
  assert.equal(q.owned("local_a"), true);
  const again = createTurnQueue({ file, cap: 4, active: () => 0, log: quiet, start: async () => "x", now: () => t });
  assert.equal(again.owned("local_a"), true, "a restart keeps it");
  again.own("local_a", false);
  assert.equal(again.owned("local_a"), false, "a worker's message to that session makes its next turn a worker's");
  again.own("local_b", true);
  t += 86400000 + 1;
  assert.equal(again.owned("local_b"), false, "a day later it is forgotten");
});

test("tick: a message to a session still in its own turn waits without holding the line behind it", async () => {
  const file = tmpFile();
  const started = [];
  const q = createTurnQueue({ file, cap: 4, active: () => 1, log: quiet,
                              ready: (it) => it.target !== "local_busy",
                              start: async (it) => { started.push(it.target); return it.target; } });
  q.enqueue("send", "local_busy", "later");
  q.enqueue("new", "pending-c", "now");
  await q.tick();
  assert.deepEqual(started, ["pending-c"]);
  assert.equal(q.place("local_busy"), 1, "it waits for its session, first in line");
});

test("allows: a waiting turn that cannot start now — its session in its own turn, or backed off — lets a newcomer start", async () => {
  const file = tmpFile();
  let clock = 1000, busy = true;
  const q = createTurnQueue({ file, cap: 4, active: () => 1, log: quiet, now: () => clock,
                              retryable: (e) => e.code === "locked",
                              ready: (it) => !(busy && it.target === "local_busy"),
                              start: async () => refuse("locked") });
  q.enqueue("send", "local_busy", "after its turn");
  assert.equal(q.allows(), true, "its session is in its own turn: a newcomer passes");
  busy = false;
  assert.equal(q.allows(), false, "its session is free: the free slot is its");
  await q.tick();                                  // refused, pressed nothing: backed off
  assert.equal(q.allows(), true, "backed off: a newcomer passes");
  clock += backoff(1);
  assert.equal(q.allows(), false, "its back-off is over: the slot is its again");
});

test("a start that pressed nothing stays in line however long it takes, backed off, and goes once it can", async () => {
  const file = tmpFile();
  const failed = [], sent = [];
  let clock = 0, code = "no-app";
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => clock,
                              retryable: (e) => e.code !== "unknown", owners: (e) => e.code === "not-sent",
                              failed: (it, e) => failed.push([it.target, e.code]),
                              start: async (it) => { if (code) refuse(code); sent.push(it.text); return it.target; } });
  q.enqueue("send", "local_s", "while the app is away");
  for (let i = 0; i < 40; i++) {                   // forty refusals, a minute apart at most: half an hour and more
    await q.tick();
    assert.equal(q.length(), 1, "never dropped");
    assert.equal(await q.tick(), null, "backed off: not tried again at once");
    clock += 60001;
  }
  assert.deepEqual(failed, []);
  assert.deepEqual([backoff(1), backoff(2), backoff(3), backoff(9)], [3000, 6000, 12000, 60000]);
  code = null;
  await q.tick();
  assert.deepEqual(sent, ["while the app is away"], "the app is back: sent, once");
  assert.equal(q.length(), 0);
});

test("a start that may have been delivered leaves the line at once, reported — never sent twice", async () => {
  const file = tmpFile();
  const failed = [];
  let tries = 0;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet,
                              retryable: (e) => e.code === "not-sent",
                              failed: (it, e) => failed.push([it.target, it.qid, e.code]),
                              start: async () => { tries++; refuse("not-confirmed"); } });
  const { qid } = q.enqueue("send", "local_d", "hello");
  await q.tick();
  await q.tick();
  assert.equal(tries, 1);
  assert.equal(q.length(), 0);
  assert.deepEqual(failed, [["local_d", qid, "not-confirmed"]], "its sender learns it by the id it was given");
});

test("back-off: an item that pressed nothing never holds the line behind it", async () => {
  const file = tmpFile();
  const started = [];
  const q = createTurnQueue({ file, cap: 3, active: () => 0, log: quiet, now: () => 5000000,
                              retryable: (e) => e.code === "not-sent",
                              start: async (it) => { if (it.target === "local_draft") refuse("not-sent"); started.push(it.target); return it.target; } });
  q.enqueue("send", "local_draft", "behind a draft");
  q.enqueue("new", "pending-g", "after it");
  await q.tick();                                  // the draft refuses, backed off
  await q.tick();                                  // the next one passes it
  assert.deepEqual(started, ["pending-g"]);
  assert.equal(q.place("local_draft"), 1);
});

test("one session's messages keep their order: a backed-off message holds the next one for its session, not others'", async () => {
  const file = tmpFile();
  const sent = [];
  let clock = 1000, refuseB = true;
  const q = createTurnQueue({ file, cap: 3, active: () => 0, log: quiet, now: () => clock,
                              retryable: (e) => e.code === "locked",
                              start: async (it) => { if (it.text === "B" && refuseB) refuse("locked"); sent.push(it.text); return it.target; } });
  q.enqueue("send", "local_s", "B");
  q.enqueue("send", "local_s", "C");
  q.enqueue("send", "local_t", "T");
  await q.tick();                                  // B meets another drive: backed off
  await q.tick();                                  // T (another session) passes it
  await q.tick();                                  // C does not: it waits for B
  assert.deepEqual(sent, ["T"], "C never passes B; T (another session) does");
  assert.equal(q.allows(), true, "B is backed off and C waits for B: neither holds a newcomer");
  refuseB = false;
  clock += backoff(1);
  assert.equal(q.allows(), false, "B can go now: the free slot is its");
  await q.tick();
  await q.tick();
  assert.deepEqual(sent, ["T", "B", "C"]);
});

test("a restart in the middle of a start never starts it again: reported as maybe delivered", async () => {
  const file = tmpFile();
  let release;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet,
                              start: () => new Promise((r) => { release = r; }) });
  const { qid } = q.enqueue("new", "pending-h", "long start");
  const going = q.tick();                          // the start is under way: marked on disk before it left
  assert.ok(onDisk(file)[0].sent, "marked sent before the start left");
  const failed = [];
  const again = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet,   // the adapter restarted here
                                  start: async () => { throw new Error("must not start again"); },
                                  failed: (it, e) => failed.push([it.target, it.qid, e.code]) });
  assert.deepEqual(failed, [], "nothing is read before the first use");
  assert.equal(again.length(), 0, "not in the line any more");
  assert.deepEqual(failed, [["pending-h", qid, "unknown"]]);
  assert.equal(onDisk(file).length, 0);
  release("done"); await going;
});

test("keep: a promise the line kept sends what still waits for it to its session — on disk too", async () => {
  const file = tmpFile();
  const q = createTurnQueue({ file, cap: 1, active: () => 1, start: async () => "x", log: quiet });
  const first = q.enqueue("new", "pending-k", "start it");
  const later = q.enqueue("new", "pending-k", "and then this");
  q.enqueue("send", "local_other", "not this one");
  q.keep("pending-k", "local_kept");
  assert.deepEqual(q.qids("local_kept"), [first.qid, later.qid]);
  assert.equal(q.place("pending-k"), 0);
  const started = [];
  const restarted = createTurnQueue({ file, cap: 1, active: () => 0, log: quiet,
                                      start: async (it) => { started.push([it.kind, it.target, it.text]); return it.target; } });
  assert.deepEqual(onDisk(file).map((x) => [x.kind, x.target]), [["send", "local_kept"], ["send", "local_kept"], ["send", "local_other"]]);
  assert.deepEqual(restarted.qids("local_kept"), [first.qid, later.qid]);
  await restarted.tick();
  assert.deepEqual(started, [["send", "local_kept", "start it"]], "the restarted line sends to the session — never a second one");
});

test("outcomes are kept a day beside the line: after a restart, what a promise became and what the line gave up on", () => {
  const file = tmpFile();
  let clock = 1000;
  const q = createTurnQueue({ file, cap: 1, active: () => 1, start: async () => "x", log: quiet, now: () => clock });
  q.keep("pending-p", "local_p");
  q.noteFailed("local_s", "qid-1", "not-confirmed", true);
  q.noteFailed("pending-x", "qid-2", "unknown", true);
  const again = createTurnQueue({ file, cap: 1, active: () => 1, start: async () => "x", log: quiet, now: () => clock });
  assert.equal(again.keptOf("pending-p"), "local_p");
  assert.equal(again.promiseOf("local_p"), "pending-p");
  assert.deepEqual(again.failedFor("local_s"), [{ qid: "qid-1", code: "not-confirmed", maybe: true, at: 1000 }]);
  assert.deepEqual(again.failedFor("pending-x").map((x) => x.code), ["unknown"]);
  assert.deepEqual(again.failedFor("local_other"), []);
  clock += 86400001;                               // a day later: forgotten
  assert.equal(again.keptOf("pending-p"), null);
  assert.deepEqual(again.failedFor("local_s"), []);
});

test("enqueue: a line that cannot be written queues nothing", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "turn-queue-ro-"));
  const file = path.join(dir, "sub", "turn-queue.json");
  fs.writeFileSync(path.join(dir, "sub"), "a file where the folder should be");
  const q = createTurnQueue({ file, cap: 1, active: () => 1, start: async () => "x", log: quiet });
  assert.throws(() => q.enqueue("new", "pending-i", "x"));
  assert.equal(q.length(), 0, "not queued when not written");
});

test("no cap: the line still drains what an earlier cap left on disk", async () => {
  const file = tmpFile();
  const first = createTurnQueue({ file, cap: 1, active: () => 1, start: async () => "x", log: quiet });
  first.enqueue("new", "pending-e", "left over");
  const started = [];
  const q = createTurnQueue({ file, cap: 0, active: () => 50, log: quiet,
                              start: async (it) => { started.push(it.target); return it.target; } });
  assert.equal(q.allows(), true);
  await q.tick();
  assert.deepEqual(started, ["pending-e"]);
});

test("an unreadable line file is an empty line, never a crash", () => {
  const file = tmpFile();
  fs.writeFileSync(file, "{not json");
  const q = createTurnQueue({ file, cap: 4, active: () => 0, start: async () => "x", log: quiet });
  assert.equal(q.length(), 0);
  const aside = fs.readdirSync(path.dirname(file)).filter((f) => f.startsWith("turn-queue.json.unreadable-"));
  assert.equal(aside.length, 1, "what it held is kept beside it, never written over");
  assert.equal(fs.readFileSync(path.join(path.dirname(file), aside[0]), "utf8"), "{not json");
  fs.writeFileSync(file, JSON.stringify({ v: 1, items: [{ qid: "1", kind: "new", target: "pending-f", text: "ok" }, { bad: 1 }] }));
  assert.equal(createTurnQueue({ file, cap: 4, active: () => 0, start: async () => "x", log: quiet }).length(), 1);
});

test("held: refused only by another drive of the same adapter — not backed off, not counted, tried at the next look (msg 2243)", async () => {
  const file = tmpFile();
  const sent = [];
  let hand = true;                                   // another drive of this adapter holds the hand
  const q = createTurnQueue({ file, cap: 8, active: () => 0, log: quiet, now: () => 1000,
                              retryable: (e) => e.code === "locked", held: (e) => !!e.held,
                              start: async (it) => {
                                if (hand) { const e = new Error("locked"); e.code = "locked"; e.held = true; throw e; }
                                sent.push(it.text);
                              } });
  q.enqueue("send", "local_s", "היי");
  for (let i = 0; i < 5; i++) await q.tick();        // five looks while that drive runs
  const [w] = onDisk(file);
  assert.deepEqual([w.tries, w.after, w.sent], [undefined, undefined, undefined], "no back-off, no count, not «being started»");
  assert.equal(q.allows(), false, "still first: a newcomer does not pass it");
  hand = false;                                      // the drive ends: the next look sends it (the clock never moved)
  await q.tick();
  assert.deepEqual([sent, q.length()], [["היי"], 0]);
});

test("nothing waits for hours (DGO-3159, msg 3980): past the limit an item leaves the line, never driven, told «stale»", async () => {
  const file = tmpFile();
  let t = 1_000_000;
  const started = [], failed = [];
  const q = createTurnQueue({ file, cap: 1, active: () => 1, log: quiet, now: () => t, maxAge: 30 * 60000,
                              start: async (it) => { started.push(it.target); return {}; },
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("send", "local_old", "an hour-old message");
  t += 20 * 60000;
  q.enqueue("send", "local_new", "a fresh one");
  t += 11 * 60000;                                      // the first has waited 31 min, the second 11
  await q.tick();                                       // at the cap: nothing starts, but the stale one leaves
  assert.deepEqual(failed, [["local_old", "stale"]]);
  assert.deepEqual(onDisk(file).map((x) => x.target), ["local_new"], "the fresh one keeps its place");
  assert.deepEqual(started, [], "a stale item is never driven");
});

test("an item its sender asked to keep (a wake) is never stale, however long the cap stays full", async () => {
  const file = tmpFile();
  let t = 1_000_000;
  const failed = [];
  const q = createTurnQueue({ file, cap: 1, active: () => 1, log: quiet, now: () => t, maxAge: 30 * 60000,
                              start: async () => ({}), failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("send", "local_cut", "wake up", false, true);
  q.enqueue("send", "local_other", "an ordinary message");
  t += 3 * 3600000;
  await q.tick();
  assert.deepEqual(failed, [["local_other", "stale"]]);
  assert.deepEqual(onDisk(file).map((x) => [x.target, !!x.keep]), [["local_cut", true]], "the wake keeps its place");
});

test("the limit is whole minutes, 30 by default; «0» keeps the line as before; anything else is said", async () => {
  const { maxAgeOf, DEFAULT_MAX_AGE_MIN } = await import("../turn-queue.mjs");
  assert.equal(DEFAULT_MAX_AGE_MIN, 30);
  assert.equal(maxAgeOf(undefined), 30 * 60000);
  assert.equal(maxAgeOf(" 45 "), 45 * 60000);
  assert.equal(maxAgeOf("0"), 0);
  const said = [];
  assert.equal(maxAgeOf("half an hour", (m) => said.push(m)), 30 * 60000);
  assert.equal(said.length, 1);
  const file = tmpFile();
  let t = 0;
  const q = createTurnQueue({ file, cap: 1, active: () => 1, log: quiet, now: () => t, maxAge: 0, start: async () => ({}) });
  q.enqueue("send", "local_x", "kept");
  t += 9 * 3600000;
  await q.tick();
  assert.equal(onDisk(file).length, 1, "no limit: kept, as before");
});

test("an item being started is the start's own: the limit never takes it from under its driver", async () => {
  const file = tmpFile();
  let t = 1_000_000, release;                           // a clock's time: `sent` is a timestamp, never 0
  const failed = [];
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => t, maxAge: 60000,
                              start: () => new Promise((r) => { release = r; }), failed: (it, e) => failed.push(e.code) });
  q.enqueue("send", "local_a", "slow to start");
  const going = q.tick();                               // its start is under way …
  t += 5 * 60000;                                       // … past the limit meanwhile
  await q.tick();                                       // another look: busy, and the one being started is not stale
  release({});
  await going;
  assert.deepEqual(failed, [], "nothing reported stale");
});

// DGO-3670, measured on the HP 2026-12-18: the desk's worker for DGO-3642 (`pending-53002f31`, #3 in line) was dropped
// «stale» at 02:28:56Z because four workers' turns ran longer than the line's 30 min — and 8 more starts that day. A
// worker's start waits for a free slot however long the cap holds it: only the time it COULD have started counts.
test("a worker's start is never stale for waiting at the cap; a message to a session keeps the short limit (DGO-3670)", async () => {
  const file = tmpFile();
  let t = 1_000_000, running = 1;
  const started = [], failed = [];
  const q = createTurnQueue({ file, cap: 1, active: () => running, log: quiet, now: () => t, maxAge: 30 * 60000,
                              start: async (it) => { started.push(it.target); return {}; },
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-desk", "the worker's brief");
  q.enqueue("send", "local_busy", "a message to a running session");
  for (let i = 0; i < 120; i++) { t += 60000; await q.tick(); }     // two hours at the cap, a look a minute
  assert.deepEqual(failed, [["local_busy", "stale"]], "the message goes stale as before (DGO-3159); the start does not");
  const [kept] = onDisk(file);
  assert.equal(kept.target, "pending-desk");
  assert.ok(kept.capped >= 119 * 60000, `the cap's wait is kept on disk, for a restart: ${kept.capped}`);
  running = 0;                                                       // a slot frees
  await q.tick();
  assert.deepEqual(started, ["pending-desk"], "it starts the moment a slot is free");
});

test("a later word for a session a refused start made is a message: the short limit, at the cap too (DGO-3670)", async () => {
  const file = tmpFile();
  let t = 1_000_000;
  const failed = [];
  const q = createTurnQueue({ file, cap: 1, active: () => 1, log: quiet, now: () => t, maxAge: 30 * 60000,
                              starts: (it) => it.target !== "pending-refused", start: async () => ({}),
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-refused", "a later word: it goes into the session the refused start made");
  q.enqueue("new", "pending-start", "a start");
  for (let i = 0; i < 31; i++) { t += 60000; await q.tick(); }
  assert.deepEqual(failed, [["pending-refused", "stale"]]);
});

test("the memory floor holds a worker's start as the cap does: not stale for that wait (DGO-3670)", async () => {
  const file = tmpFile();
  let t = 1_000_000, roomy = false;
  const failed = [], started = [];
  const q = createTurnQueue({ file, cap: 4, active: () => 0, room: () => roomy, log: quiet, now: () => t, maxAge: 30 * 60000,
                              start: async (it) => { started.push(it.target); return {}; },
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-floor", "a brief");
  for (let i = 0; i < 90; i++) { t += 60000; await q.tick(); }
  assert.deepEqual(failed, []);
  roomy = true;
  await q.tick();
  assert.deepEqual(started, ["pending-floor"]);
});

test("a worker's start that could have gone and did not is stale after the limit, said «never started» (DGO-3670)", async () => {
  const file = tmpFile();
  let t = 1_000_000;
  const failed = [];
  const q = createTurnQueue({ file, cap: 1, active: () => 0, log: quiet, now: () => t, maxAge: 30 * 60000,
                              retryable: () => true, start: async () => refuse("no-app"),
                              failed: (it, e) => failed.push([it.target, e.code, e.message]) });
  q.enqueue("new", "pending-away", "a brief");
  for (let i = 0; i < 31; i++) { t += 60000; await q.tick(); }     // a free slot all along: the app was away
  assert.deepEqual(failed.map((f) => f.slice(0, 2)), [["pending-away", "stale"]]);
  assert.match(failed[0][2], /never started/, failed[0][2]);
});

test("a later message of a promise keeps the cap's wait when its start makes it a session's message (DGO-3670)", async () => {
  const file = tmpFile();
  let t = 1_000_000, running = 1;
  const started = [], failed = [];
  let q = null;
  q = createTurnQueue({ file, cap: 1, active: () => running, log: quiet, now: () => t, maxAge: 30 * 60000,
                        start: async (it) => {
                          started.push([it.kind, it.target, it.text]);
                          if (it.kind === "new") q.keep(it.target, "local_made");
                          return {};
                        },
                        failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-p", "the brief");
  q.enqueue("new", "pending-p", "a second word for it");
  for (let i = 0; i < 90; i++) { t += 60000; await q.tick(); }
  running = 0;
  await q.tick();                                                    // its start: the second is now a message to local_made
  t += 60000;
  await q.tick();
  assert.deepEqual(failed, [], "the second word waited for the cap too — never stale the moment its session is made");
  assert.deepEqual(started, [["new", "pending-p", "the brief"], ["send", "local_made", "a second word for it"]]);
});

// TYPED AND NOT SENT (DGO-3982): a start whose text the app took and never sent was the end of its message — 36 of 42
// refused starts on the HP, 2026-12-22 16:41Z – 12-23 11:11Z. What `resumes` names stays in line and is typed again.
test("a start typed and not sent stays in line and is typed again, backed off — sent once when the app takes it (DGO-3982)", async () => {
  const file = tmpFile();
  const failed = [], tried = [], said = [];
  let clock = 1000, code = "left-in-composer";
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: (m) => said.push(m), now: () => clock,
                              retryable: (e) => e.code === "no-app", resumes: (e, it) => e.code === "left-in-composer" && it.kind === "new",
                              failed: (it, e) => failed.push([it.target, e.code]),
                              start: async (it) => { tried.push({ ...it }); if (code) refuse(code); return "local_made"; } });
  q.enqueue("new", "pending-p", "the brief");
  await q.tick();
  assert.deepEqual([q.length(), failed], [1, []], "kept: not the end of its message");
  const [it] = onDisk(file);
  assert.deepEqual([it.left, it.leftAt, it.leftSince, it.after, it.sent], [1, 1000, 1000, 1000 + leftBackoff(1), undefined], "counted, stamped (and when that typing began), backed off — on disk");
  assert.equal(await q.tick(), null, "backed off: not typed again at once");
  assert.equal(tried.length, 1);
  clock += leftBackoff(1) + 1;
  await q.tick();                                  // typed again: left again
  assert.deepEqual([onDisk(file)[0].left, onDisk(file)[0].leftAt], [2, 1000], "the second such try; the first one's time kept");
  assert.deepEqual([tried[1].left, tried[1].leftAt], [1, 1000], "its starter is told it was left before, and since when");
  clock += leftBackoff(2) + 1;
  code = null;
  assert.equal(await q.tick(), "local_made");
  assert.deepEqual([q.length(), failed, tried.length], [0, [], 3], "sent once, at its third try");
  assert.equal(said.filter((m) => /was typed and not sent \(left-in-composer\); typed \d× of \d+ at most, the same words again in \d+ s/.test(m)).length, 2, "every such try is said");
});

// THE NEW PAGE HELD (DGO-3982, the drive's session 2026-12-24 04:29Z: 16 of 16 reads of the night found the box holding
// another start of this door's; two starts left each other's text there by turns)
test("a start whose text was left on the New page holds it: no other start is typed there, his neither, until it ends — a message to a session goes meanwhile (DGO-3982)", async () => {
  const file = tmpFile();
  const tried = [], said = [];
  let clock = 1000, leave = true;
  const q = createTurnQueue({ file, cap: 4, active: () => 0, log: (m) => said.push(m), now: () => clock,
                              resumes: (e, it) => e.code === "left-in-composer" && it.kind === "new",
                              start: async (it) => { tried.push(it.target); if (it.target === "pending-p" && leave) refuse("left-in-composer"); return it.target; } });
  q.enqueue("new", "pending-p", "the brief");
  assert.equal(q.allows(true, "new"), true, "nothing holds the page yet");
  await q.tick();                                  // typed and left: it holds the page
  q.enqueue("new", "pending-his", "his start", true);
  q.enqueue("new", "pending-w", "a worker's start");
  q.enqueue("send", "local_s", "a message to a session");
  assert.deepEqual([q.allows(true, "new"), q.allows(true)], [false, true], "a direct start — his too — goes into the line; a message does not");
  assert.equal(await q.tick(), "local_s", "the message goes meanwhile");
  assert.equal(await q.tick(), null, "the starts wait behind it");
  assert.ok(said.some((m) => /2 start\(s\) wait behind new pending-p: its text was left on the app's New page \(typed 1×\) — no other start is typed there until it ends/.test(m)), said.join("\n"));
  clock += leftBackoff(1) + 1;
  leave = false;
  assert.equal(await q.tick(), "pending-p", "its own next typing goes first");
  assert.equal(await q.tick(), "pending-his");
  assert.equal(await q.tick(), "pending-w");
  assert.deepEqual(tried, ["pending-p", "local_s", "pending-p", "pending-his", "pending-w"]);
  assert.equal(q.allows(true, "new"), true, "nothing holds it after");
});

// …a worker's holder at the cap would hold HIS start for as long as the cap stays full (the second reader): with his
// start behind it, it goes on his terms — and his right after
test("a worker's start holding the New page goes on his terms when his start waits behind it — past the cap (DGO-3982)", async () => {
  const file = tmpFile();
  const tried = [];
  let clock = 1000, leave = true;
  const q = createTurnQueue({ file, cap: 1, active: () => 1, log: quiet, now: () => clock,      // the cap is full
                              resumes: (e, it) => e.code === "left-in-composer" && it.kind === "new",
                              start: async (it) => { tried.push(it.target); if (leave) refuse("left-in-composer"); return it.target; } });
  q.enqueue("new", "pending-w", "a worker's start", false, false, { since: 900 });   // typed directly and left
  clock += leftBackoff(1) + 1;
  assert.equal(await q.tick(), null, "a worker's start at the cap waits");
  assert.deepEqual(tried, []);
  q.enqueue("new", "pending-his", "his start", true);
  leave = false;
  assert.equal(await q.tick(), "pending-w", "his start behind it: the holder goes first, past the cap");
  assert.equal(await q.tick(), "pending-his", "his right after (his never waits for the cap)");
});

test("typed and not sent LEFT_TRIES times: given up and reported as it always was — never typed for ever", async () => {
  const file = tmpFile();
  const failed = [];
  let clock = 0, tries = 0;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => clock,
                              resumes: () => true, failed: (it, e) => failed.push([it.target, e.code]),
                              start: async () => { tries++; refuse("left-in-composer"); } });
  q.enqueue("new", "pending-p", "the brief");
  for (let i = 0; i < LEFT_TRIES + 5 && q.length(); i++) { await q.tick(); clock += 120001; }
  assert.deepEqual([tries, q.length(), failed], [LEFT_TRIES, 0, [["pending-p", "left-in-composer"]]]);
  assert.deepEqual([LEFT_TRIES, [1, 2, 3, 4, 5, 6, 7].map(leftBackoff)], [6, [10000, 20000, 40000, 80000, 120000, 120000, 120000]],
                   "six typings at most, 10 s apart at first and two minutes at most: each one drives the app's screen for a whole call");
});

test("only what `resumes` names is typed again: with none named, typed-and-not-sent leaves the line at once, as before", async () => {
  const file = tmpFile();
  const failed = [];
  let tries = 0;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, failed: (it, e) => failed.push([it.kind, e.code]),
                              resumes: (e, it) => it.kind === "new",
                              start: async () => { tries++; refuse("left-in-composer"); } });
  q.enqueue("send", "local_s", "a message to a session");
  await q.tick();
  assert.deepEqual([tries, q.length(), failed], [1, 0, [["send", "left-in-composer"]]], "a message to a session: its box is its person's");
});

test("a start handed to the line already typed and left (`left`) is its first such try: backed off, then typed again", async () => {
  const file = tmpFile();
  const tried = [];
  let clock = 5000;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => clock, resumes: () => true,
                              start: async (it) => { tried.push({ ...it }); return "local_made"; } });
  q.enqueue("new", "pending-p", "the brief", false, false, { since: 4000, said: "what its caller said" });   // its own start began at 4000 and left its text
  assert.deepEqual([onDisk(file)[0].left, onDisk(file)[0].leftAt, onDisk(file)[0].leftSince, onDisk(file)[0].after], [1, 5000, 4000, 5000 + leftBackoff(1)]);
  q.enqueue("new", "pending-q", "another", false, false, true);     // handed over with no time: since now
  assert.deepEqual([onDisk(file)[1].leftSince, onDisk(file)[1].leftSaid], [5000, undefined]);
  assert.deepEqual([onDisk(file)[0].leftSaid, q.leftOf("what its caller said"), q.leftOf("another"), q.leftOf(undefined)], ["what its caller said", "pending-p", null, null],
                   "found by what its caller said — from the line itself, so after a restart too");
  assert.equal(await q.tick(), null, "not at once: the app just refused it");
  clock += leftBackoff(1) + 1;
  assert.equal(await q.tick(), "local_made");
  assert.deepEqual([tried.length, tried[0].left, tried[0].leftAt, tried[0].leftSince], [1, 1, 5000, 4000]);
});

test("typed, never sent, and past the line's age limit: given back as typed and never sent — never «stale: nothing sent»", async () => {
  const file = tmpFile();
  const failed = [], said = [];
  let clock = 0;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: (m) => said.push(m), now: () => clock, maxAge: 30 * 60000,
                              resumes: () => true, failed: (it, e) => failed.push([it.target, e.code, e.message]),
                              start: async () => refuse("left-in-composer") });
  q.enqueue("new", "pending-p", "the brief");
  await q.tick();                                  // typed and left: it waits its back-off
  clock += 30 * 60000 + 1;
  await q.tick();
  assert.deepEqual([q.length(), failed.map((f) => f.slice(0, 2))], [0, [["pending-p", "left-in-composer"]]]);
  assert.match(failed[0][2], /^typed 1× on the app's New page and never sent: it waited 30 min in the line \(the limit is 30\) — its text may rest in that box$/);
  assert.ok(!said.some((m) => /nothing sent/.test(m)), "its text was typed: never said «nothing sent»");
});

test("the same start is found by what its caller said after a restart, and while it is being typed; a kept promise's later word is no «left» item", async () => {
  const file = tmpFile();
  let t = 1000, during = "never asked";
  const mk = () => { const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => t, resumes: () => true,
    start: async () => { during = q.leftOf("S"); q.keep("pending-p", "local_made"); return "local_made"; } }); return q; };
  mk().enqueue("new", "pending-p", "the brief", false, false, { since: 1, said: "S" });
  const q = mk();                                   // a new adapter: the line as it is on disk
  assert.equal(q.leftOf("S"), "pending-p", "after a restart");
  q.enqueue("new", "pending-p", "a later word", false, false, true);
  t += leftBackoff(1) + 1;
  await q.tick();
  assert.equal(during, "pending-p", "while the line types it");
  assert.deepEqual(onDisk(file).map((x) => [x.kind, x.target, x.left, x.leftSince, x.leftSaid]), [["send", "local_made", undefined, undefined, undefined]],
    "its later word is a message to the session now: typed nowhere");
  assert.equal(q.leftOf("S"), null, "sent: no longer in the line");
});

test("a start queued with only what its caller said is no «left» item — until the line types it and leaves it: then it is found by those words", async () => {
  const file = tmpFile();
  let t = 1000;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, now: () => t, resumes: () => true,
    start: async () => { throw Object.assign(new Error("left"), { code: "left-in-composer" }); } });
  q.enqueue("new", "pending-p", "the brief", false, false, { said: "S", typed: false });
  const it = () => onDisk(file)[0];
  assert.deepEqual([it().left, it().leftAt, it().after, it().leftSaid, q.leftOf("S")], [undefined, undefined, undefined, "S", null],
    "queued as any start: goes at once, and is not «typed and left»");
  await q.tick();
  assert.deepEqual([it().left, it().leftSince, it().leftSaid, q.leftOf("S")], [1, 1000, "S", "pending-p"]);
});

// DGO-3982, measured on the HP 2026-12-24 23:00–03:03Z: not one start began from the line in four hours. Each was typed
// 5–6 times into an app the tree's own pulse refused at the model step, or given back «past its 30-min limit» after one
// typing because it had waited 28 min behind the line's other drives. While memory is critical a start waits for the
// app; its wait — and the wait behind the line's own hand — is not counted against the limit.
test("memory critical and the app not answering its pulse: no start is typed — a message to a session still goes; the start goes once the app answers (DGO-3982)", async () => {
  const file = tmpFile();
  let wait = "memory is critical, and the app's pulse said «read failed twice»";
  const started = [], said = [];
  const q = createTurnQueue({ file, cap: 4, active: () => 0, log: (m) => said.push(m), critical: () => true, appWait: () => wait,
                              start: async (it) => { started.push(it.target); return {}; } });
  q.enqueue("new", "pending-a", "a start");
  q.enqueue("send", "local_s", "a message to a session");
  await q.tick();
  await q.tick();
  assert.deepEqual(started, ["local_s"], "the start waits; the message to a session goes");
  assert.equal(said.filter((m) => /1 start\(s\) wait in the line for the app — nothing typed: memory is critical/.test(m)).length, 1, "said once, not at every look");
  assert.deepEqual([q.allows(false, "new"), q.allows(true, "new"), q.allows(true)], [false, false, true],
                   "a direct start waits in the line too — the owner's as well; a message to a session is not held");
  wait = null;
  await q.tick();
  assert.deepEqual(started, ["local_s", "pending-a"], "typed once the app answers");
});

test("memory critical: a start waits for the app as long as it takes, never given back by the line's age limit (DGO-3982)", async () => {
  const file = tmpFile();
  let t = 1_000_000, crit = true;
  const failed = [], started = [];
  const q = createTurnQueue({ file, cap: 4, active: () => 0, log: quiet, now: () => t, maxAge: 30 * 60000,
                              critical: () => crit, appWait: () => (crit ? "the app's pulse: busy" : null),
                              start: async (it) => { started.push(it.target); return {}; },
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-owner", "his start", true);
  q.enqueue("new", "pending-worker", "a worker's start");
  for (let i = 0; i < 180; i++) { t += 60000; await q.tick(); }     // three hours critical, a look a minute
  assert.deepEqual([failed, started], [[], []], "nothing given back, nothing typed");
  crit = false;
  await q.tick();
  await q.tick();
  assert.deepEqual(started, ["pending-owner", "pending-worker"], "both go once the app can take them");
});

// …a ceiling to both (the second reader: swap may stay full for good): 4 h of critical memory, LEFT_TRIES late typings
test("memory critical for longer than 4 h: what it held counts again — a start is given back past the limit (DGO-3982)", async () => {
  const file = tmpFile();
  let t = 1_000_000;
  const failed = [], said = [];
  const q = createTurnQueue({ file, cap: 4, active: () => 0, log: (m) => said.push(m), now: () => t, maxAge: 30 * 60000,
                              critical: () => true, appWait: () => "the app's pulse: busy",
                              start: async () => { throw new Error("never typed"); },
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-owner", "his start", true);
  for (let i = 0; i < CRIT_HOLD_MS / 60000 + 29; i++) { t += 60000; await q.tick(); }
  assert.deepEqual(failed, [], "4 h 29 min: inside the limit");
  for (let i = 0; i < 3; i++) { t += 60000; await q.tick(); }
  assert.deepEqual(failed, [["pending-owner", "stale"]], "past 4 h of critical memory and 30 min more: given back");
  assert.ok(said.some((m) => /memory was critical for 27\d min of its wait — 240 at most are not counted/.test(m)), said.join("\n"));
});

test("memory critical: a typing that ended late (no verdict) is not counted — LEFT_TRIES of them at most; counted again once memory is fine (DGO-3982)", async () => {
  const file = tmpFile();
  let t = 0, crit = true, takes = false, tries = 0;
  const failed = [], said = [];
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: (m) => said.push(m), now: () => t, maxAge: 30 * 60000,
                              critical: () => crit, resumes: () => true, failed: (it, e) => failed.push([it.target, e.code]),
                              start: async () => { tries++; if (takes) return "local_made";
                                                   throw Object.assign(new Error("left"), { code: "left-in-composer", late: true }); } });
  q.enqueue("new", "pending-p", "the brief");
  for (let i = 0; i < LEFT_TRIES; i++) { await q.tick(); t += 120001; }
  assert.deepEqual([tries, q.length(), failed], [LEFT_TRIES, 1, []], "typed again and again, never given back while it is the app's slowness");
  assert.deepEqual([onDisk(file)[0].left, onDisk(file)[0].lateLeft], [LEFT_TRIES, LEFT_TRIES]);
  assert.ok(said.some((m) => /typed 0× of 6 at most \(and \d+× more that ended late under critical memory, not counted\)/.test(m)), said.at(-1));
  takes = true;
  t += 120001;
  assert.equal(await q.tick(), "local_made", "and it begins the moment the app takes it");

  // past LEFT_TRIES late typings, the next ones count: LEFT_TRIES more, then given back — never typed for ever
  const file3 = tmpFile();
  takes = false; tries = 0;
  const q3 = createTurnQueue({ file: file3, cap: 2, active: () => 0, log: quiet, now: () => t, critical: () => true, resumes: () => true,
                               failed: (it, e) => failed.push([it.target, e.code]),
                               start: async () => { tries++; throw Object.assign(new Error("left"), { code: "left-in-composer", late: true }); } });
  q3.enqueue("new", "pending-r", "a third brief");
  for (let i = 0; i < 4 * LEFT_TRIES && q3.length(); i++) { await q3.tick(); t += 120001; }
  assert.deepEqual([tries, failed], [2 * LEFT_TRIES, [["pending-r", "left-in-composer"]]]);
  failed.length = 0;

  // with memory fine, the same late typings count as before: LEFT_TRIES of them, then given back
  const file2 = tmpFile();
  crit = false; takes = false; tries = 0;
  const q2 = createTurnQueue({ file: file2, cap: 2, active: () => 0, log: quiet, now: () => t, critical: () => crit, resumes: () => true,
                               failed: (it, e) => failed.push([it.target, e.code]),
                               start: async () => { tries++; throw Object.assign(new Error("left"), { code: "left-in-composer", late: true }); } });
  q2.enqueue("new", "pending-q", "another brief");
  for (let i = 0; i < LEFT_TRIES + 3 && q2.length(); i++) { await q2.tick(); t += 120001; }
  assert.deepEqual([tries, failed], [LEFT_TRIES, [["pending-q", "left-in-composer"]]]);
});

test("a start's wait behind the line's own drive of another item is not counted against the limit, the owner's neither (DGO-3982: 7806's start)", async () => {
  const file = tmpFile();
  let t = 1_000_000, release;
  const failed = [], started = [];
  const q = createTurnQueue({ file, cap: 4, active: () => 0, log: quiet, now: () => t, maxAge: 30 * 60000,
                              start: (it) => { started.push(it.target); return it.target === "pending-slow" ? new Promise((r) => { release = r; }) : Promise.resolve({}); },
                              failed: (it, e) => failed.push([it.target, e.code]) });
  q.enqueue("new", "pending-slow", "his first start: the app takes 40 minutes to type it", true);
  q.enqueue("new", "pending-owner", "his start behind it", true);
  const going = q.tick();
  for (let i = 0; i < 40; i++) { t += 60000; await q.tick(); }     // the hand is the line's own, 40 minutes
  release({});
  await going;
  t += 60000;
  await q.tick();
  assert.deepEqual([failed, started], [[], ["pending-slow", "pending-owner"]], "his start was never given back «stale»: it could not have gone");
  const file2 = tmpFile();                                           // …and a start that could have gone still goes stale
  const q2 = createTurnQueue({ file: file2, cap: 4, active: () => 0, log: quiet, now: () => t, maxAge: 30 * 60000, retryable: () => true,
                               start: async () => refuse("no-app"), failed: (it, e) => failed.push([it.target, e.code]) });
  q2.enqueue("new", "pending-away", "the app away");
  for (let i = 0; i < 31; i++) { t += 60000; await q2.tick(); }
  assert.deepEqual(failed, [["pending-away", "stale"]]);
});

test("a start handed to the line already left late under critical memory is not counted either (DGO-3982)", () => {
  const file = tmpFile();
  let crit = true;
  const q = createTurnQueue({ file, cap: 2, active: () => 0, log: quiet, critical: () => crit, start: async () => ({}) });
  q.enqueue("new", "pending-p", "a", false, false, { since: 1, said: "A", late: true });
  crit = false;
  q.enqueue("new", "pending-q", "b", false, false, { since: 1, said: "B", late: true });
  assert.deepEqual(onDisk(file).map((x) => [x.left, x.lateLeft]), [[1, 1], [1, undefined]]);
});
