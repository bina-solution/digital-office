// inbox.test.mjs — the driver's inside route (DGO-3982): inbox.mjs against the REAL scripts/claude-hooks/driver-inbox
// and driver-inbox-hook, on a temporary folder (DRIVER_INBOX), with no app and no docker.
//
//   node --test apps/bina-claude/adapter/test/inbox.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parseStatus, routeOf, markOf, wrapFor, seenIn, dockerExec, createInbox } from "../inbox.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const HOOKS = path.resolve(HERE, "../../../../scripts/claude-hooks");
const SCRIPT = path.join(HOOKS, "driver-inbox"), HOOK = path.join(HOOKS, "driver-inbox-hook");
const SID = "sess-1";

function office() {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-test-"));
  const box = path.join(tmp, "inbox");
  const env = { ...process.env, DRIVER_INBOX: box, HOME: tmp };
  const kids = [];
  const exec = (args, stdin = null) => new Promise((resolve) => {
    const p = spawn(args[0], args.slice(1), { env, stdio: ["pipe", "pipe", "pipe"] });
    let out = "", err = "";
    p.stdout.on("data", (d) => { out += d; });
    p.stderr.on("data", (d) => { err += d; });
    p.on("close", (code) => resolve({ code, out, err }));
    p.stdin.on("error", () => {});
    p.stdin.end(stdin == null ? "" : stdin);
  });
  // the session's own Stop hook, as Claude Code runs it: {code, message}
  const stop = (sid = SID) => {
    const r = spawnSync("bash", [HOOK], { env, input: JSON.stringify({ session_id: sid, hook_event_name: "Stop" }) + "\n", encoding: "utf8" });
    return { code: r.status, message: r.stderr };
  };
  const NOW = () => ({ busy: true, lastStopAt: Math.floor(Date.now() / 1000) });   // a busy session whose last turn ended just now
  // the row Claude Code writes for a Stop hook's message (measured 2026-12-22 in this office's own transcripts)
  const hookRow = (message) => ({ type: "user", isMeta: true, rowSource: "hook", hookText: true,
    message: { role: "user", content: `Stop hook feedback: [command hook]: ${message}` } });
  const waiter = (sid = SID) => {
    const p = spawn("bash", [SCRIPT, "rewake", sid], { env, stdio: ["ignore", "pipe", "pipe"] });
    kids.push(p);
    let err = "";
    p.stderr.on("data", (d) => { err += d; });
    const ended = new Promise((resolve) => p.on("close", (code) => resolve({ code, message: err })));
    return { p, ended };
  };
  const names = (sub, sid = SID) => fs.readdirSync(path.join(box, sid, sub)).sort();
  const done = () => { for (const k of kids) { try { k.kill("SIGKILL"); } catch { /* gone */ } } fs.rmSync(tmp, { recursive: true, force: true }); };
  return { tmp, box, env, exec, stop, hookRow, waiter, names, done, NOW, inbox: createInbox({ exec, script: SCRIPT }) };
}

const until = async (what, ms = 45000) => {
  const end = Date.now() + ms;
  for (;;) {
    const v = await what();
    if (v) return v;
    if (Date.now() > end) return null;
    await new Promise((r) => setTimeout(r, 100));
  }
};

test("the status line is read, and a line that says nothing reads as nothing", () => {
  assert.deepEqual(parseStatus("waiter=412 alive=1 waiting=2 stop=1766412000 fifo=1\n"), { waiter: 412, alive: true, waiting: 2, stop: 1766412000, fifo: true });
  assert.deepEqual(parseStatus("waiter=none alive=0 waiting=0 stop=0 fifo=0"), { waiter: null, alive: false, waiting: 0, stop: 0, fifo: false });
  assert.deepEqual(parseStatus(""), { waiter: null, alive: false, waiting: 0, stop: 0, fifo: false });
});

test("the route: a waiter for an idle session, the stop hook for a busy one, the screen for anything unproved", () => {
  const st = (o) => ({ waiter: 1, alive: false, waiting: 0, stop: 0, fifo: true, ...o });
  assert.equal(routeOf(null), null, "the container did not answer");
  assert.equal(routeOf(st({ alive: true })), "waiter");
  assert.equal(routeOf(st({ alive: false, stop: 1000 })), null, "idle with no waiter: nothing would wake it");
  assert.equal(routeOf(st({ alive: true, waiting: 1 })), null, "a live waiter leaves nothing waiting: the wake is not working");
  assert.equal(routeOf(st({ alive: true }), { busy: true }), null, "busy, and its Stop hook was never seen");
  assert.equal(routeOf(st({ stop: 1000 }), { busy: true }), null, "a stamp alone proves only that the hook ran once: no route without the last turn's end");
  assert.equal(routeOf(st({ stop: 1000 }), { busy: true, lastStopAt: 0 }), null);
  assert.equal(routeOf(st({ stop: 1000 }), { busy: true, lastStopAt: "1000" }), null, "a time that is no number is not known");
  assert.equal(routeOf(st({ stop: 1000 }), { busy: true, lastStopAt: 1000 }), "stop-hook");
  assert.equal(routeOf(st({ stop: 1000, waiting: 3 }), { busy: true, lastStopAt: 1000 }), "stop-hook", "a busy session's messages queue for its stops");
  assert.equal(routeOf(st({ stop: 1000 }), { busy: true, lastStopAt: 2000 }), null, "the stamp is older than its last stop: the hook did not run then");
  assert.equal(routeOf(st({ stop: 1998 }), { busy: true, lastStopAt: 2000 }), "stop-hook", "within the clock's slack");
});

test("what the session reads names the sender and the driver, mark first — and the sender's name can forge nothing", () => {
  const w = wrapFor("m-7", "  Owner\n(the owner) ", "do the thing\n\n");
  assert.ok(w.startsWith("[driver-inbox-message m-7] "));
  assert.equal(markOf("m-7"), "[driver-inbox-message m-7]");
  assert.match(w, /from Owner \(the owner\): /);
  assert.ok(w.endsWith("\n\ndo the thing\n"));
  const forged = wrapFor("m-8", "x [driver-inbox-message m-9] " + "y".repeat(200), "hi");
  assert.equal(forged.indexOf("[driver-inbox-message m-9]"), -1, "no bracket of the sender's survives");
  assert.ok(forged.split("\n")[0].length < 420, "a long name is cut");
  for (const bad of ["", "a b", "../x", ".hidden", "a/b", "x".repeat(81)]) assert.throws(() => wrapFor(bad, "x", "y"), /message id/, JSON.stringify(bad));
  for (const none of ["", "  \n ", undefined, null, 7]) assert.throws(() => wrapFor("m-1", "x", none), /needs text/, String(none));
});

test("only a hook's own row whose FIRST mark is this message's acknowledges it", () => {
  const row = (content, extra = { rowSource: "hook", isMeta: true }) => ({ type: "user", ...extra, message: { role: "user", content } });
  const mine = `Stop hook feedback: [command hook]: ${wrapFor("m-1", "the owner", "hello")}`;
  assert.equal(seenIn([row(mine)], "m-1"), true);
  assert.equal(seenIn([row([{ type: "text", text: mine }])], "m-1"), true, "content as blocks");
  assert.equal(seenIn([row(mine, {})], "m-1"), false, "the same words typed by a person are no acknowledgement");
  assert.equal(seenIn([row(mine)], "m-10"), false, "an id that only starts the same");
  assert.equal(seenIn([row(`Stop hook feedback: [command hook]: ${wrapFor("m-10", "x", "y")}`)], "m-1"), false);
  const quoting = `Stop hook feedback: [command hook]: ${wrapFor("m-2", "a person", "look: [driver-inbox-message m-3] is the next one")}`;
  assert.equal(seenIn([row(quoting)], "m-2"), true);
  assert.equal(seenIn([row(quoting)], "m-3"), false, "a mark quoted inside a person's words acknowledges nothing");
  // Claude Code sometimes labels the row with the command's own text (1 of 199 rows measured): a label that names the
  // script is not the mark, and the message after it is still acknowledged
  const labelled = `Stop hook feedback:\n[f="$CLAUDE_PROJECT_DIR/scripts/claude-hooks/driver-inbox-hook"; bash -n "$f" || exit 0; exec bash "$f"]: ${wrapFor("m-4", "x", "y")}`;
  assert.equal(seenIn([row(labelled)], "m-4"), true);
  assert.equal(seenIn([row(`Stop hook feedback:\n[driver-inbox rewake]: ${wrapFor("m-5", "x", "y")}`)], "m-5"), true, "nor a label that begins with the script's name");
  assert.equal(seenIn([], "m-1"), false);
  assert.equal(seenIn(null, "m-1"), false);
});

test("a session with no inbox, or whose hooks were never seen, is left to the screen — and nothing is put", async () => {
  const o = office();
  try {
    assert.deepEqual(await o.inbox.deliver(SID, "m-1", "the owner", "hi"), { via: null, why: "no waiter is alive" });
    assert.equal(fs.existsSync(o.box), false, "nothing was made");
    assert.equal(await o.inbox.open(SID), true);
    assert.deepEqual(await o.inbox.deliver(SID, "m-1", "the owner", "hi", o.NOW()), { via: null, why: "its hooks were never seen to run" });
    o.stop();
    assert.deepEqual(await o.inbox.deliver(SID, "m-1", "the owner", "hi", { busy: true }), { via: null, why: "the end of its last turn is not known" });
    assert.deepEqual(await o.inbox.deliver(SID, "m-1", "the owner", "hi", { busy: true, lastStopAt: Math.floor(Date.now() / 1000) + 3600 }),
      { via: null, why: "its Stop hook has not run since its last turn ended" });
    assert.deepEqual(o.names("new"), []);
    assert.equal(await o.inbox.open("not a session"), false);
    assert.equal(await o.inbox.status("../x"), null);
    assert.deepEqual(await o.inbox.put("../x", "m-1", "x", "y"), { state: "refused", why: "inbox: not a session id" });
    assert.equal((await o.inbox.put(SID, "m-1", "x", "   ")).state, "refused");
    assert.equal((await o.inbox.put(SID, "bad id", "x", "y")).state, "refused");
    assert.deepEqual(o.names("ids"), [], "a refused put claims no id");
  } finally { o.done(); }
});

test("a busy session whose Stop hook was seen gets the message at its next stop, whole, and its row acknowledges it", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    assert.deepEqual(o.stop(), { code: 0, message: "" }, "its first stop: nothing waits, the stamp is written");
    const text = "שלום — «quotes», $(nothing runs), `ticks`\nsecond line";
    const d = await o.inbox.deliver(SID, "m-1", "the owner", text, { busy: true, lastStopAt: Math.floor(Date.now() / 1000) });
    assert.equal(d.via, "stop-hook");
    assert.match(d.name, /^\d+-m-1\.msg$/);
    assert.equal(seenIn([], "m-1"), false);
    const s = o.stop();
    assert.equal(s.code, 2);
    assert.equal(s.message, wrapFor("m-1", "the owner", text));
    assert.equal(seenIn([o.hookRow(s.message)], "m-1"), true);
    assert.equal(await o.inbox.withdraw(SID, "m-1"), "taken");
    assert.deepEqual(await o.inbox.settle(SID, "m-1", { seen: async () => true, waitMs: 1000 }), { delivered: true });
  } finally { o.done(); }
});

test("an idle session with a live waiter is woken with the message", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    const w = o.waiter();
    assert.ok(await until(async () => (await o.inbox.status(SID))?.alive), "the waiter armed");
    const d = await o.inbox.deliver(SID, "m-1", "Azaria", "wake up");
    assert.equal(d.via, "waiter");
    const end = await w.ended;
    assert.deepEqual(end, { code: 2, message: wrapFor("m-1", "Azaria", "wake up") });
    assert.equal((await o.inbox.status(SID)).alive, false, "a waiter that left is not alive");
    assert.deepEqual(await o.inbox.deliver(SID, "m-2", "Azaria", "again"), { via: null, why: "no waiter is alive" });
  } finally { o.done(); }
});

test("a message taken back before its hook ran is never handed over: the screen may carry it", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    o.stop();
    assert.equal((await o.inbox.deliver(SID, "m-1", "x", "one", o.NOW())).via, "stop-hook");
    assert.deepEqual(await o.inbox.settle(SID, "m-1", { seen: async () => false, waitMs: 300, graceMs: 2000, everyMs: 100 }),
      { delivered: false, screen: true, state: "withdrawn" });
    assert.deepEqual(o.stop(), { code: 0, message: "" }, "the hook finds nothing");
    assert.deepEqual(await o.inbox.deliver(SID, "m-1", "x", "one", o.NOW()), { via: null, why: "this message was taken back from the inbox before (withdrawn)" });
    assert.deepEqual(o.names("new"), []);
  } finally { o.done(); }
});

test("a transcript that cannot be read is one that does not show it yet: the message is taken back, never left for two routes", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    o.stop();
    assert.equal((await o.inbox.deliver(SID, "m-1", "x", "one", o.NOW())).via, "stop-hook");
    const broken = async () => { throw new Error("the files door: HTTP 502"); };
    assert.deepEqual(await o.inbox.settle(SID, "m-1", { seen: broken, waitMs: 200, graceMs: 2000, everyMs: 100 }),
      { delivered: false, screen: true, state: "withdrawn" });
    assert.deepEqual(o.names("new"), [], "nothing is left for the next stop to hand over beside the screen's copy");
  } finally { o.done(); }
});

test("a put that died on its way is settled whole: there is no state that waits for good", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    o.stop();
    // what a put killed between its claim and its landing leaves (the second reader's «flying for good»)
    const name = "1766400000000000000-m-1.msg";
    fs.writeFileSync(path.join(o.box, SID, "tmp", name), "from a put that died\n");
    fs.mkdirSync(path.join(o.box, SID, "ids", "m-1"));
    fs.writeFileSync(path.join(o.box, SID, "ids", "m-1", "name"), name + "\n");
    assert.deepEqual(await o.inbox.put(SID, "m-1", "x", "again"), { state: "have", was: "flying", name });
    assert.equal((await o.inbox.deliver(SID, "m-1", "x", "again", o.NOW())).via, "unknown");
    assert.deepEqual(await o.inbox.settle(SID, "m-1", { seen: async () => false, waitMs: 100, graceMs: 2000, everyMs: 100 }),
      { delivered: false, screen: true, state: "withdrawn" });
    assert.deepEqual(o.stop(), { code: 0, message: "" });
  } finally { o.done(); }
});

test("a driver that restarted takes back what waits in an inbox it no longer follows", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    o.stop();
    for (const id of ["m-1", "m-2", "m-3"]) assert.equal((await o.inbox.deliver(SID, id, "x", `words of ${id}`, o.NOW())).via, "stop-hook");
    assert.equal(o.stop().code, 2, "the session took the first at its stop");
    assert.deepEqual(await o.inbox.waiting(SID), ["m-2", "m-3"]);
    assert.deepEqual(await o.inbox.reclaim(SID), [{ id: "m-2", state: "withdrawn" }, { id: "m-3", state: "withdrawn" }]);
    assert.deepEqual(await o.inbox.waiting(SID), []);
    assert.deepEqual(o.stop(), { code: 0, message: "" }, "nothing is handed over beside the screen's copy");
    assert.deepEqual(await o.inbox.waiting("no-inbox"), []);
    const mute = createInbox({ script: SCRIPT, exec: async () => ({ code: 124, out: "", err: "" }) });
    assert.equal(await mute.reclaim(SID), null, "an inbox that does not answer is not «nothing waits»");
  } finally { o.done(); }
});

test("a message a hook took but the transcript never shows is NOT settled, and never the screen's", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    o.stop();
    assert.equal((await o.inbox.deliver(SID, "m-1", "x", "one", o.NOW())).via, "stop-hook");
    assert.equal(o.stop().code, 2);
    assert.deepEqual(await o.inbox.settle(SID, "m-1", { seen: async () => false, waitMs: 200, graceMs: 600, everyMs: 100 }),
      { delivered: false, screen: false, state: "taken" });
    let looks = 0;
    assert.deepEqual(await o.inbox.settle(SID, "m-1", { seen: async () => ++looks > 3, waitMs: 100, graceMs: 5000, everyMs: 50 }), { delivered: true },
      "a row that shows late is still its delivery");
  } finally { o.done(); }
});

test("a put whose call was lost is «unknown», never «not put» — and withdraw settles it", async () => {
  const o = office();
  try {
    await o.inbox.open(SID);
    o.stop();
    // the put runs to its end inside, but this side's call is cut at its limit (docker's client ended: code 124)
    const lossy = createInbox({ script: SCRIPT, exec: async (args, stdin) => { const r = await o.exec(args, stdin); return args[2] === "put" ? { code: 124, out: "", err: "" } : r; } });
    const d = await lossy.deliver(SID, "m-1", "x", "may be there", o.NOW());
    assert.equal(d.via, "unknown");
    assert.equal(o.names("new").length, 1, "it IS there: typing it now would deliver it twice");
    assert.deepEqual(await lossy.settle(SID, "m-1", { seen: async () => false, waitMs: 100, graceMs: 2000, everyMs: 100 }),
      { delivered: false, screen: true, state: "withdrawn" });
    assert.deepEqual(o.stop(), { code: 0, message: "" });
    // a put that never ran at all: the id is voided, so a late copy can never land
    const dead = createInbox({ script: SCRIPT, exec: async (args, stdin) => (args[2] === "put" ? { code: 124, out: "", err: "" } : o.exec(args, stdin)) });
    assert.equal((await dead.deliver(SID, "m-2", "x", "never left", o.NOW())).via, "unknown");
    assert.deepEqual(await dead.settle(SID, "m-2", { seen: async () => false, waitMs: 100, graceMs: 2000, everyMs: 100 }),
      { delivered: false, screen: true, state: "void" });
    assert.deepEqual(await o.inbox.put(SID, "m-2", "x", "the late copy"), { state: "have", was: "void", name: null });
    assert.deepEqual(o.names("new"), []);
    // an inbox that does not answer at all settles nothing
    const mute = createInbox({ script: SCRIPT, exec: async () => ({ code: 124, out: "", err: "" }) });
    assert.deepEqual(await mute.settle(SID, "m-3", { seen: async () => false, waitMs: 100, graceMs: 300, everyMs: 100 }),
      { delivered: false, screen: false, state: "unknown" });
  } finally { o.done(); }
});

test("a call into the app's container is cut at its limit with code 124, and runs as the app's own user", async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "inbox-docker-"));
  try {
    const slow = path.join(tmp, "docker-slow"), echo = path.join(tmp, "docker-echo");
    fs.writeFileSync(slow, "#!/bin/sh\nexec sleep 30\n", { mode: 0o755 });
    fs.writeFileSync(echo, "#!/bin/sh\nprintf '%s\\n' \"$@\"\ncat\n", { mode: 0o755 });
    const t0 = Date.now();
    const r = await dockerExec("app-1", { bin: slow, timeoutMs: 400 })(["bash", "x"], "in");
    assert.equal(r.code, 124);
    assert.ok(Date.now() - t0 < 15000, "it did not wait the command's 30 s");
    const e = await dockerExec("app-1", { bin: echo })(["bash", "/s", "status", "sid"], "the stdin");
    assert.deepEqual(e, { code: 0, out: "exec\n-i\n-u\nabc\n-e\nHOME=/config\napp-1\nbash\n/s\nstatus\nsid\nthe stdin", err: "" });
    const gone = await dockerExec("app-1", { bin: path.join(tmp, "no-such-docker") })(["x"]);
    assert.equal(gone.code, 127);
  } finally { fs.rmSync(tmp, { recursive: true, force: true }); }
});
