// DGO-4336 (the owner, 2026-12-26: «שאוכל לחבר את החשבון קלוד שלי בלשכה … ספק יישום יציב שעובדת תמיד בעזריה»):
// «קלוד קוד» signs in through Claude Code's own flow and runs its sessions headless, with receipts.
// Run: node apps/claude-code/adapter/test/test_claude_code.mjs
// Against fake-claude.mjs, which speaks the shapes measured on the real CLI 2.1.355: sign-in (status, a refused code, a
// good one, sign-out), a session (stream, tools, end), a steer, a stop, the line at the cap, a restart (--resume), a
// signed-out turn, a usage limit, a crash, and the two doors of server.mjs (agent.v1 and the screen).
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { fileURLToPath } from "node:url";
import { cliEnv, createHub, lowPrefix, SIGNED_OUT } from "../claude.mjs";
import { createSignin } from "../signin.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const FAKE = path.join(HERE, "fake-claude.mjs");
fs.chmodSync(FAKE, 0o755);
const roots = [];
function room() {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "claude-code-test-"));
  roots.push(d);
  for (const s of ["state", "conf", "fake", "office"]) fs.mkdirSync(path.join(d, s));
  return { d, state: path.join(d, "state"), conf: path.join(d, "conf"), fake: path.join(d, "fake"), office: path.join(d, "office"),
           env: { ...process.env, FAKE_CLAUDE_DIR: path.join(d, "fake"), CLAUDE_CONFIG_DIR: path.join(d, "conf") } };
}
const hubs = [];
after(() => {
  // every session process is ended, whatever a failed assertion skipped: none may keep the run alive
  for (const h of hubs) for (const s of h.all()) if (s.proc) { try { s.proc.kill("SIGKILL"); } catch { /* gone */ } }
  for (const d of roots) fs.rmSync(d, { recursive: true, force: true });
});
const until = async (f, ms = 8000, what = "the condition") => {
  const t = Date.now();
  while (Date.now() - t < ms) { const v = await f(); if (v) return v; await new Promise((r) => setTimeout(r, 25)); }
  throw new Error(`waited ${ms} ms for ${what}`);
};
function hubIn(r, opts = {}) {
  const notes = [];
  const signin = opts.signin === undefined ? { known: () => ({ known: true, logged_in: true }), markOut: (w) => notes.push(w) } : opts.signin;
  const hub = createHub({ bin: FAKE, env: r.env, office: r.office, configDir: r.conf, stateDir: r.state, signin, ticks: false, log: () => {}, ...opts });
  hubs.push(hub);
  return { hub, notes };
}
const types = (s) => s.events.map((e) => e.type);

test("sign-in: status, a refused code (redacted), a good code, sign-out — the CLI's own flow, its words", async () => {
  const r = room();
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0 });
  assert.equal((await s.status(true)).logged_in, false);
  const p = await s.start();
  assert.match(p.url, /^https:\/\/claude\.ai\/oauth\/authorize\?FAKE/);
  assert.equal((await s.start()).url, p.url, "a second press hands out the same sign-in");
  await assert.rejects(s.submit("short"), (e) => e.code === "bad-code");
  const bad = await s.submit("WRONG_CODE_9876543210#state");
  assert.equal(bad.ok, false);
  assert.match(bad.said, /That code wasn't accepted/);
  assert.ok(!bad.said.includes("WRONG_CODE_9876543210"), "the code is never repeated back");
  await assert.rejects(s.submit("GOOD_CODE_1234567890#state"), (e) => e.code === "no-login", "a refused code ends that sign-in");
  await s.start();
  const good = await s.submit("GOOD_CODE_1234567890#state");
  assert.equal(good.ok, true);
  assert.equal(good.status.logged_in, true);
  assert.equal(good.status.plan, "max");
  assert.ok(good.status.expires_at);
  assert.equal(s.pending(), null);
  assert.equal((await s.logout()).ok, true);
  assert.equal((await s.status(true)).logged_in, false);
  s.stop();
});

test("sign-in: two taps at once, before the URL came, are one sign-in — the second never kills the first", async () => {
  const r = room();
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0 });
  const [a, b] = await Promise.all([s.start(), s.start()]);
  assert.equal(a.url, b.url);
  const logins = fs.readFileSync(path.join(r.fake, "args.log"), "utf8").trim().split("\n").filter((l) => l.includes('"login"'));
  assert.equal(logins.length, 1, "one CLI sign-in opened");
  assert.equal((await s.submit("GOOD_CODE_1234567890#state")).ok, true, "the one opened is the one that finishes");
  s.stop();
});

test("sign-in: a check the CLI did not answer is not «signed out» — the last known answer stands, an explicit one still wins (DGO-4453)", async () => {
  const r = room();
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0 });
  const first = await s.status(true);
  assert.equal(first.known, true);
  assert.equal(first.logged_in, true);
  fs.writeFileSync(path.join(r.fake, "silent"), "1");               // the CLI says nothing (a loaded host)
  const slow = await s.status(true);
  assert.equal(slow.logged_in, true, "a check that was not answered keeps the last known answer");
  assert.equal(slow.known, true);
  assert.equal(slow.plan, "max");
  assert.ok(slow.unanswered && slow.unanswered_at, "and says that it was not answered, and when");
  assert.equal(s.known().logged_in, true, "what the health line reads");
  fs.rmSync(path.join(r.fake, "silent"));
  const back = await s.status(true);
  assert.equal(back.logged_in, true);
  assert.equal(back.unanswered, undefined, "an answer clears it");
  fs.rmSync(path.join(r.fake, "logged"));                           // an EXPLICIT «not signed in» still signs it out
  assert.equal((await s.status(true)).logged_in, false);
  fs.writeFileSync(path.join(r.fake, "silent"), "1");               // and a silence after that does not sign it back in
  const after = await s.status(true);
  assert.equal(after.logged_in, false);
  assert.equal(after.known, true, "«signed out» was answered, so it is held too (the same for both answers)");
  assert.ok(after.unanswered);
  s.stop();
});

test("sign-in: the held answer survives SEVERAL silent checks in a row (the picker flickered for about a minute), then ends after holdMs as «not known» (DGO-4453)", async () => {
  const r = room();
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  // how long it holds is measured in this machine's own checks: at load 60 one took longer than a hold of 400 ms, and three
  // silent ones never fitted in it
  const quick = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0 }), t0 = Date.now();
  await quick.status(true); quick.stop();
  const holdMs = Math.max(400, (Date.now() - t0) * 10);
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0, holdMs });
  assert.equal((await s.status(true)).logged_in, true);
  const answeredAt = s.known().checked_at;
  fs.writeFileSync(path.join(r.fake, "silent"), "1");
  for (let i = 0; i < 3; i++) {
    const x = await s.status(true);
    assert.equal(x.logged_in, true, `silent check ${i + 1}: still the last known answer`);
    assert.equal(x.checked_at, answeredAt, "…which keeps the time it was GIVEN, not the time of the silence");
  }
  await new Promise((r2) => setTimeout(r2, holdMs + 50));
  const gone = await s.status(true);
  assert.equal(gone.known, false, "past holdMs a silence is «not known», never a signed-in it cannot vouch for");
  assert.equal(gone.logged_in, false);
  fs.rmSync(path.join(r.fake, "silent"));
  assert.equal((await s.status(true)).logged_in, true, "and the first answer brings it back");
  s.stop();
});

test("sign-in: sign-out and a sign-in's end are read from an ANSWER — a held one is neither (DGO-4453)", async () => {
  const r = room();
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0 });
  assert.equal((await s.status(true)).logged_in, true);
  fs.writeFileSync(path.join(r.fake, "silent"), "1");
  const out = await s.logout();                                       // `auth logout` works; `auth status` then says nothing
  assert.equal(out.ok, true, "the owner pressed «disconnect»: it is disconnected, whatever was held");
  assert.equal(out.status.logged_in, false);
  assert.equal(s.known().logged_in, false);
  // a renewal while signed in: the CLI's login ends badly and `auth status` is silent — the held «signed in» is no success
  fs.rmSync(path.join(r.fake, "silent"));
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  assert.equal((await s.status(true)).logged_in, true);
  await s.start();
  fs.writeFileSync(path.join(r.fake, "silent"), "1");
  const bad = await s.submit("WRONG_CODE_9876543210#state");
  assert.equal(bad.ok, false, "a refused code on a held «signed in» is not a sign-in that worked");
  s.stop();
});

test("sign-in: a turn Anthropic refused signs it out, and a silent check does not bring it back (markOut stands)", async () => {
  const r = room();
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0 });
  assert.equal((await s.status(true)).logged_in, true);
  s.markOut("authentication_failed");
  assert.equal(s.known().logged_in, false);
  fs.writeFileSync(path.join(r.fake, "silent"), "1");
  assert.equal((await s.status(true)).logged_in, false, "a silence is not a sign-in");
  s.stop();
});

test("sign-in: the owner is told once before the sign-in ends, and once when it is gone", async () => {
  const r = room();
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const told = [];
  const s = createSignin({ bin: FAKE, env: r.env, configDir: r.conf, stateDir: r.state, statusMs: 0, link: "/#/m/claude-code", notify: async (n) => told.push(n) });
  await s.start(); await s.submit("GOOD_CODE_1234567890#state");          // signed in through the screen: remembered
  await s.watch(); assert.equal(told.length, 0, "30 days left: nothing to say");
  fs.rmSync(path.join(r.fake, "logged"));
  await s.watch(); await s.watch();
  assert.equal(told.length, 1);
  assert.equal(told[0].level, "error");
  assert.equal(told[0].link, "/#/m/claude-code");                      // the screen is the notice's link…
  assert.doesNotMatch(told[0].body, /\/#\/m\//);                       // …not a route written into its words
  s.stop();
});

test("a session: the turn streams, its tool call and result, the answer, the end — and the catalog from initialize", async () => {
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [st, body] = hub.create({ text: "שלום" });
  assert.equal(st, 201);
  assert.match(body.id, /^local_[0-9a-f-]{36}$/);
  const s = hub.get(body.id);
  const live = [];
  s.subs.add((e) => live.push(e.type));
  await until(() => s.rec.turns === 1, 8000, "the turn's end");
  assert.deepEqual(types(s).filter((t) => t !== "error"), ["turn.start", "user", "tool.call", "tool.result", "assistant", "turn.end"]);
  assert.ok(live.includes("delta"), "live tokens reach a reader");
  assert.ok(!types(s).includes("delta"), "…and are not kept");
  assert.equal(s.events.at(-1).reason, "done");
  assert.equal(s.events.find((e) => e.type === "assistant").text, "echo: שלום");
  await until(() => hub.initialized, 4000, "initialize");
  assert.equal(hub.resolve("opus"), "claude-opus-5-6");
  const sum = s.summary();
  assert.equal(sum.running, false);
  assert.equal(sum.model.model, "claude-opus-5-6");
  assert.equal(sum.permissions, "bypassPermissions");
  const args = fs.readFileSync(path.join(r.fake, "args.log"), "utf8").trim().split("\n").map((l) => JSON.parse(l)).find((a) => a[0] === "-p");
  for (const f of ["--input-format", "--output-format", "--session-id", "--allow-dangerously-skip-permissions", "--add-dir"]) assert.ok(args.includes(f), f);
  assert.equal(args[args.indexOf("--permission-mode") + 1], "bypassPermissions");
  assert.equal(args[args.indexOf("--session-id") + 1], s.rec.uuid);
  hub.shutdown();
});

test("signed out: no message is sent, in the app's words (never «/login»), and a turn Anthropic refused marks it", async () => {
  const r = room();
  const { hub } = hubIn(r, { signin: { known: () => ({ known: true, logged_in: false }), markOut: () => {} } });
  assert.throws(() => hub.create({ text: "hi" }), (e) => e.status === 503 && e.code === "signed-out" && !/\/login/.test(e.message));
  const [st] = hub.create({});                                  // a session with no message yet is no send
  assert.equal(st, 201);
  const r2 = room(), { hub: h2, notes } = hubIn(r2);            // the adapter thought it was signed in; the CLI says no
  const [, b] = h2.create({ text: "hi" });
  const s = h2.get(b.id);
  await until(() => s.rec.turns === 1);
  assert.equal(s.events.at(-1).reason, "signed-out");
  assert.equal(s.events.at(-1).error, SIGNED_OUT);
  assert.ok(!JSON.stringify(s.events).includes("/login"), "the CLI's «/login» never reaches a person");
  assert.ok(notes.length >= 1, "the sign-in is marked out at once");
  h2.shutdown(); hub.shutdown();
});

test("a steer joins the running turn's queue (priority next); a stop ends the turn with its receipt", async () => {
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "slow one" });
  const s = hub.get(b.id);
  await until(() => s.running);
  const [st, got] = hub.message(s, { text: "and this too", steer: true });
  assert.equal(st, 202);
  assert.equal(got.steer, true);
  assert.ok(types(s).includes("inbox"));
  const rec = await s.interrupt();
  assert.equal(rec.cancelled, true);
  assert.deepEqual(rec.receipt, { still_queued: 0 });
  await until(() => !s.running, 4000, "the stop");
  assert.equal(s.events.filter((e) => e.type === "turn.end").at(-1).reason, "cancelled");
  hub.shutdown();
});

test("what waits is in the row; «now» puts it into the running turn, once, and is said there; «remove» takes it back (DGO-4616)", async () => {
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "slow one" }), s = hub.get(b.id);
  await until(() => s.running);
  for (const text of ["first", "second"]) hub.message(s, { text });
  const items = s.summary().queue_items;
  assert.deepEqual(items.map((q) => [q.text, q.placement]), [["first", "queued"], ["second", "queued"]]);
  await until(() => s.events.some((e) => e.type === "turn.start"));
  assert.equal((await s.requeue(items[0].id, "remove")).removed, true);
  await assert.rejects(s.requeue(items[0].id, "remove"), (e) => e.status === 409);
  const both = await Promise.allSettled([s.requeue(items[1].id, "steer"), s.requeue(items[1].id, "steer")]);   // two taps
  assert.deepEqual(both.map((x) => x.status).sort(), ["fulfilled", "rejected"]);
  assert.deepEqual(s.summary().queue_items.map((q) => [q.text, q.placement]), [["second", "steering"]]);
  await until(() => !s.busy, 8000, "the turn's end");
  assert.deepEqual(s.events.filter((e) => e.type === "user").map((e) => e.text), ["slow one", "second"], "said once; the one taken back is nowhere");
  assert.equal(s.events.filter((e) => e.type === "turn.end").length, 1, "inside the turn that ran");
  assert.equal(s.summary().queue_items.length, 0);
  await assert.rejects(s.requeue(items[1].id, "steer"), (e) => e.status === 409);
  hub.shutdown();
});

test("a stop, or the end of the process, keeps what a screen sent and was never read: it waits, across a restart, and goes in order (DGO-4616)", async () => {
  const r = room(), { hub } = hubIn(r), rid = (n) => `rid-0123456789-${n}`, waits = (s) => s.summary().queue_items.map((q) => [q.text, !!q.held]), said = (s) => s.events.filter((e) => e.type === "user").map((e) => e.text);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "slow one" }), s = hub.get(b.id);
  await until(() => said(s).length === 1);
  hub.message(s, { text: "one", rid: rid(1) }); hub.message(s, { text: "two", rid: rid(2) }); hub.message(s, { text: "an app's", source: "relay" });
  await s.interrupt();
  await until(() => !s.busy, 4000, "the stop");
  assert.deepEqual(waits(s), [["one", true], ["two", true]], "his two wait; the app's is dropped by the stop, as before");
  assert.deepEqual(said(s), ["slow one"]);
  await new Promise((x) => setTimeout(x, 400));
  hub.shutdown();
  const { hub: h2 } = hubIn(r), t = h2.get(b.id);
  assert.deepEqual(waits(t), [["one", true], ["two", true]], "kept across a restart");
  assert.equal((await t.requeue(t.summary().queue_items[0].id, "go")).sent, 2);
  await until(() => !t.busy && t.events.filter((e) => e.type === "turn.end").length >= 2, 8000, "both turns");
  assert.deepEqual(t.events.filter((e) => e.type === "user" && e.rid).map((e) => [e.text, e.rid]), [["one", rid(1)], ["two", rid(2)]]);
  assert.equal(t.summary().queue_items.length, 0);
  // a crash keeps them too, and his next message goes in after them
  h2.message(t, { text: "slow crash", rid: rid(3) }); h2.message(t, { text: "three", rid: rid(4) });
  t.proc.kill("SIGKILL");
  await until(() => !t.busy, 4000, "the crash");
  assert.deepEqual(waits(t), [["three", true]]);
  h2.message(t, { text: "four", rid: rid(5) });
  await until(() => !t.busy && t.summary().queue_items.length === 0 && t.events.filter((e) => e.type === "user" && e.rid).length === 5, 8000, "the two");
  assert.deepEqual(t.events.filter((e) => e.type === "user" && e.rid).map((e) => e.text).slice(-2), ["three", "four"]);
  h2.shutdown();
});

test("a person's message says source «user»; two that wait each get a turn of their own, and no turn is left open", async () => {
  // the owner's phone, 2026-12-26: Azaria's screen held his message as «not taken in yet» under each answer — it lets go
  // only on a `user` event with no source or "user" (app.js arrived()), and «קלוד קוד» said "api". And the real CLI says
  // queued_turn_count 0 with two waiting (measured on 2.1.355): a count of our own left a turn open for good
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "slow first" });
  const s = hub.get(b.id);
  await until(() => s.running);
  s.rec.cut = { resets_at: new Date(Date.now() - 1000).toISOString(), type: "five_hour", at: new Date().toISOString(), woke: true };
  hub.message(s, { text: "second" });
  hub.message(s, { text: "third" });
  assert.equal(s.queued, 2);
  await until(() => s.rec.turns === 3 && !s.busy, 15000, "the three turns");
  await new Promise((ok) => setTimeout(ok, 300));
  assert.equal(s.running, false, "no turn stays open");
  assert.equal(s.summary().running, false);
  const ends = s.events.filter((e) => e.type === "turn.end");
  assert.deepEqual(ends.map((e) => e.reason), ["done", "done", "done"]);
  assert.equal(s.events.filter((e) => e.type === "turn.start").length, 3);
  assert.deepEqual(s.events.filter((e) => e.type === "assistant").map((e) => e.text), ["echo: slow first", "echo: second", "echo: third"]);
  const users = s.events.filter((e) => e.type === "user");
  assert.equal(users.length, 3, "each message said once");
  assert.ok(users.every((e) => e.source === "user"), JSON.stringify(users.map((e) => e.source)));
  // each one said where its turn opens, never inside the answer still running (second reader #2)
  const kept = s.events.filter((e) => e.type !== "error");
  for (const u of users) assert.equal(kept[kept.indexOf(u) - 1].type, "turn.start", JSON.stringify(kept.map((e) => e.type)));
  assert.equal(s.rec.cut, null, "a turn that went through: the limit is behind it");
  hub.shutdown();
});

test("a stop, then a message at once: the stop drops what waited before it; the new message gets its turn, seen", async () => {
  // second reader #2: the cancelled result emptied every waiting message, so the new one's turn ran with `running` off
  // (measured on 2.1.355: interrupt, then a message → the cancelled result, an init, the message's turn)
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "slow one" });
  const s = hub.get(b.id);
  await until(() => s.running);
  hub.message(s, { text: "waiting before the stop" });
  const stopped = s.interrupt();
  hub.message(s, { text: "after the stop" });
  assert.equal((await stopped).cancelled, true);
  await until(() => s.events.some((e) => e.type === "assistant" && e.text === "echo: after the stop"), 8000, "the new message's answer");
  await until(() => !s.busy, 4000, "the end");
  const kept = s.events.filter((e) => e.type !== "error" && e.type !== "inbox");
  const u = kept.findIndex((e) => e.type === "user" && e.text === "after the stop");
  const at = kept.findIndex((e) => e.type === "assistant" && e.text === "echo: after the stop");
  assert.equal(kept[u - 1].type, "turn.start", "its turn opened, seen, and it is said there");
  assert.ok(u < at && !kept.slice(u, at).some((e) => e.type === "turn.end" || e.type === "turn.start"), JSON.stringify(kept.map((e) => e.type)));
  assert.equal(kept[at + 1].type, "turn.end");
  // what waited before the stop is dropped by the router too: never said, never waiting (the fake drops its own copy)
  assert.ok(!s.events.some((e) => e.type === "user" && e.text === "waiting before the stop"), "a dropped message is never said");
  assert.equal(s.waiting.length, 0);
  assert.equal(s.events.filter((e) => e.type === "turn.end").at(-1).reason, "done");
  hub.shutdown();
});

test("the screen's gate: the edge, the console and loopback only; a name that is gone is dropped, a DNS hiccup is not", async () => {
  const { createPeerGate, screenPeers } = await import("../peers.mjs");
  assert.deepEqual(screenPeers({ DEPLOYMENT_NAME: "hp" }), ["traefik-hp", "console-hp", "dgo-net"]);
  assert.deepEqual(screenPeers({ DEPLOYMENT_NAME: "hp", CLAUDE_CODE_SCREEN_PEERS: "a, b" }), ["a", "b"]);
  let answer = { edge: ["10.0.0.5"] }, asked = 0;
  const lookup = async (name) => {
    asked++;
    const a = answer[name];
    if (a === "hiccup") throw Object.assign(new Error("again"), { code: "EAI_AGAIN" });
    if (!a) throw Object.assign(new Error("gone"), { code: "ENOTFOUND" });
    return a.map((address) => ({ address }));
  };
  const allowed = createPeerGate(["edge"], { lookup, ttlMs: -1, missMs: -1 });   // every ask asks DNS
  assert.equal(await allowed("10.0.0.5"), true);
  assert.equal(await allowed("::ffff:10.0.0.5"), true);
  assert.equal(await allowed("127.0.0.1"), true);
  assert.equal(await allowed("::1"), true);
  assert.equal(await allowed("10.0.0.9"), false, "another container on the shared network");
  // a known peer is answered at once and DNS asked behind it: two misses let the answer as it is NOW in
  const settle = async () => { await allowed("10.255.255.255"); await allowed("10.255.255.255"); };
  answer = { edge: "hiccup" }; await settle();
  assert.equal(await allowed("10.0.0.5"), true, "a lookup that failed for a moment keeps the last answer");
  answer = {}; await settle();
  assert.equal(await allowed("10.0.0.5"), false, "an edge that is gone is no peer");
  let slowAsked = 0;                                                           // a known peer never waits for DNS
  const hang = createPeerGate(["edge"], { lookup: async () => { if (slowAsked++) await new Promise(() => {}); return [{ address: "10.0.0.5" }]; }, ttlMs: -1, missMs: 60000 });
  assert.equal(await hang("10.0.0.5"), true);
  assert.equal(await Promise.race([hang("10.0.0.5"), new Promise((r) => setTimeout(() => r("waited"), 300))]), true, "answered while DNS hangs");
  answer = { edge: ["10.0.0.7"] };
  assert.equal(await allowed("10.0.0.7"), true, "a recreated edge is admitted on the next ask");
  const slow = createPeerGate(["edge"], { lookup, ttlMs: 60000, missMs: 60000 });
  await slow("10.0.0.7"); const n = asked;
  for (let i = 0; i < 20; i++) await slow("10.9.9.9");
  assert.equal(asked, n, "a stranger's flood asks DNS nothing more inside the window");
});

test("the line: at the cap a worker's message waits with its place; the owner's never waits", async () => {
  const r = room(), { hub } = hubIn(r, { maxTurns: 1 });
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, a] = hub.create({ text: "slow first" });
  const [st, b] = hub.create({ text: "second" });
  assert.equal(st, 202);
  assert.equal(b.queued, true);
  assert.equal(b.queue, 1);
  const [st3] = hub.create({ text: "the owner's", lane: "owner" });
  assert.equal(st3, 201, "the owner's turn starts at once");
  assert.equal(hub.get(b.id).summary().line, 1);
  await until(() => hub.get(b.id).rec.turns === 1, 10000, "the waiting one's turn");
  assert.equal(hub.get(a.id).rec.turns, 1);
  assert.equal(hub.get(b.id).events.filter((e) => e.type === "user").length, 1, "the waiting message is said once, not again at its turn");
  hub.shutdown();
});

test("a restart: the sessions are kept, the next message opens the same conversation with --resume", async () => {
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "first", title: "kept" });
  await until(() => hub.get(b.id).rec.turns === 1);
  hub.shutdown();
  await new Promise((ok) => setTimeout(ok, 400));                // the record is written (200 ms debounce)
  const { hub: h2 } = hubIn(r);
  assert.deepEqual(h2.models.map((m) => m.value), ["default", "opus", "haiku"], "the CLI's catalog is kept across a restart");
  const s = h2.get(b.id.slice(0, 14));                           // a unique prefix finds it
  assert.equal(s.id, b.id);
  assert.equal(s.rec.title, "kept");
  h2.message(s, { text: "again" });
  await until(() => s.rec.turns === 2);
  const last = fs.readFileSync(path.join(r.fake, "args.log"), "utf8").trim().split("\n").map((l) => JSON.parse(l)).filter((a) => a[0] === "-p").at(-1);
  assert.equal(last[last.indexOf("--resume") + 1], s.rec.uuid);
  h2.shutdown();
});

test("a usage limit: the session says when it resets; a crash is said as a crash, never as done", async () => {
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, a] = hub.create({ text: "limit please" });
  const s = hub.get(a.id);
  await until(() => s.rec.turns === 1);
  assert.equal(s.events.at(-1).reason, "usage-limit");
  assert.ok(s.summary().stopped && s.summary().stopped.resets_at, "the reset time is kept");
  assert.equal(hub.limits.five_hour.status, "rejected");
  const [, c] = hub.create({ text: "crash now" });
  const k = hub.get(c.id);
  await until(() => k.events.some((e) => e.type === "turn.end"), 8000, "the crash");
  assert.equal(k.events.find((e) => e.type === "turn.end").reason, "crashed");
  assert.equal(k.running, false);
  hub.shutdown();
});

test("model and mode: set on the live process by control request, effort reopens it", async () => {
  const r = room(), { hub } = hubIn(r);
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, b] = hub.create({ text: "hi" });
  const s = hub.get(b.id);
  await until(() => s.rec.turns === 1);
  assert.equal((await hub.model(s, { model: "haiku" })).model, "claude-haiku-5-5");
  assert.equal((await hub.mode(s, { mode: "plan" })).mode, "plan");
  await assert.rejects(hub.mode(s, { mode: "root" }), (e) => e.status === 400);
  await hub.model(s, { effort: "high" });
  await until(() => !s.proc, 6000, "the process to close for the new effort");
  hub.message(s, { text: "after" });
  await until(() => s.rec.turns === 2);
  const last = fs.readFileSync(path.join(r.fake, "args.log"), "utf8").trim().split("\n").map((l) => JSON.parse(l)).filter((a) => a[0] === "-p").at(-1);
  assert.equal(last[last.indexOf("--effort") + 1], "high");
  hub.shutdown();
});

test("server.mjs: health without a token, everything else with it, the screen's state and its guard", async () => {
  const r = room();
  fs.writeFileSync(path.join(r.state, "api-token"), "t0ken");
  const port = 20000 + Math.floor(Math.random() * 20000), screen = port + 1;
  const p = spawn(process.execPath, [path.join(HERE, "..", "server.mjs")], { stdio: ["ignore", "ignore", "pipe"],
    env: { ...r.env, CLAUDE_BIN: FAKE, CLAUDE_CODE_STATE: r.state, AGENT_TOKEN_FILE: path.join(r.state, "api-token"), HOME: r.d,
           CLAUDE_CODE_AGENT_PORT_IN: String(port), CLAUDE_CODE_SCREEN_PORT: String(screen), BBOX_REPO_HOST: r.office,
           CLAUDE_CODE_NOTIFY_URL: "http://127.0.0.1:9/none" } });
  let err = ""; p.stderr.on("data", (d) => { err += d; });
  try {
    const get = (u, h = {}) => fetch(u, { headers: h }).then(async (x) => ({ status: x.status, body: await x.json() }));
    const h = await until(() => get(`http://127.0.0.1:${port}/v1/health`).then((x) => x.body.login && x.body.login.known && x).catch(() => null), 10000, `the adapter (${err})`);
    assert.equal(h.status, 200);
    assert.equal(h.body.ok, false);
    assert.equal(h.body.code, "signed-out");
    assert.equal(h.body.harness, "claude-code");
    assert.equal(h.body.owner_outside, true);
    assert.ok(!("email" in h.body.login), "no address in the open health");
    assert.equal((await get(`http://127.0.0.1:${port}/v1/sessions`)).status, 401);
    const auth = { authorization: "Bearer t0ken" };
    const say = (b, head = auth) => fetch(`http://127.0.0.1:${port}/v1/words`, { method: "POST", headers: head, body: JSON.stringify(b) }).then(async (x) => ({ status: x.status, body: await x.json() }));
    const out = await say({ system: "s", text: "Night run" });
    assert.equal(out.status, 502, "signed out: refused, in the CLI's own words");
    assert.deepEqual((await get(`http://127.0.0.1:${port}/v1/sessions`, auth)).body, { sessions: [] });
    const shown = `http://127.0.0.1:${port}/v1/sessions/local_00000000-0000-4000-8000-000000000000/media/toolu_1`;      // what a step opened (media.mjs)
    assert.deepEqual([(await get(shown)).status, (await get(shown, auth)).status], [401, 404], "not without the token, and not of a conversation that is not here");
    const m = (await get(`http://127.0.0.1:${port}/v1/models`, auth)).body;
    assert.ok(m.models.length >= 3 && m.models.every((x) => x.id && x.name && Array.isArray(x.efforts)));
    assert.equal((await get(`http://127.0.0.1:${port}/v1/limits`)).body.headless, true);
    const st = (await get(`http://127.0.0.1:${screen}/api/state`)).body;
    assert.equal(st.login.logged_in, false);
    const forged = await fetch(`http://127.0.0.1:${screen}/api/connect`, { method: "POST", body: "{}" });
    assert.equal(forged.status, 403, "a POST from another page is refused");
    const c = await fetch(`http://127.0.0.1:${screen}/api/connect`, { method: "POST", body: "{}", headers: { "x-requested-with": "claude-code" } }).then((x) => x.json());
    assert.match(c.pending.url, /^https:\/\/claude\.ai\/oauth\/authorize\?/);
    const ok = await fetch(`http://127.0.0.1:${screen}/api/connect/code`, { method: "POST", body: JSON.stringify({ code: "GOOD_CODE_1234567890#state" }), headers: { "x-requested-with": "claude-code" } }).then((x) => x.json());
    assert.equal(ok.ok, true);
    assert.equal(ok.login.logged_in, true);
    const h2 = (await get(`http://127.0.0.1:${port}/v1/health`)).body;
    assert.equal(h2.ok, true, "signed in, the door is open");
    assert.equal((await say({ system: "s", text: "Night run" }, {})).status, 401, "words ask for the token too");
    assert.deepEqual((await say({ system: "s", text: "Night run" })).body, { text: "echo: Night run" });
    assert.equal((await say({ text: "Night run" })).status, 400);
    const two = await Promise.all([say({ system: "s", text: "a" }), say({ system: "s", text: "b" })]);
    assert.deepEqual(two.map((x) => x.status).sort(), [200, 429], "one at a time");
    const ran = fs.readFileSync(path.join(r.fake, "args.log"), "utf8").trim().split("\n").map((x) => JSON.parse(x)).findLast((a) => a[0] === "-p");
    assert.ok(ran.includes("--no-session-persistence") && ran[ran.indexOf("--tools") + 1] === "" && ran[ran.indexOf("--setting-sources") + 1] === "", "no session, no tools, no settings");
    assert.deepEqual((await get(`http://127.0.0.1:${port}/v1/sessions`, auth)).body, { sessions: [] }, "and no conversation in the list");
    const made = await fetch(`http://127.0.0.1:${port}/v1/sessions`, { method: "POST", headers: auth, body: JSON.stringify({ text: "the opening" }) }).then((x) => x.json());
    const msgs = (q) => get(`http://127.0.0.1:${port}/v1/sessions/${made.id}/messages?${q}`, auth).then((x) => x.body);
    await until(async () => (await msgs("limit=50")).events.some((e) => e.type === "turn.end"), 8000, "its turn");
    // into the archive and out of it again (DGO-4668): out of the list, in the long one with its mark, and back as it was
    const ids = (q = "") => get(`http://127.0.0.1:${port}/v1/sessions${q}`, auth).then((x) => x.body.sessions.map((s) => [s.id, !!s.archived])), shelve = (v) => fetch(`http://127.0.0.1:${port}/v1/sessions/${made.id}/${v}`, { method: "POST", headers: auth, body: "{}" }).then((x) => x.json());
    assert.deepEqual([await shelve("archive"), await ids(), await ids("?all=1")], [{ id: made.id, archived: true }, [], [[made.id, true]]]);
    assert.deepEqual([await shelve("unarchive"), await ids()], [{ id: made.id, archived: false }, [[made.id, false]]]);
    const top = await msgs("limit=3&first=1"), end = await msgs("limit=1");
    assert.ok(top.first && top.has_more && top.events.some((e) => e.type === "user" && e.text === "the opening"), "first=1: from its opening");
    assert.ok(!end.first && end.events[0].type !== "user", "without it: its end");
    // a file for a conversation (DGO-3651): kept under the CLI's HOME, its receipt in the shape every Claude app gives
    const put = (id, name, body) => fetch(`http://127.0.0.1:${port}/v1/sessions/${id}/upload?${new URLSearchParams({ name })}`, { method: "POST", headers: auth, body }).then(async (x) => ({ status: x.status, body: await x.json() }));
    const up = await put(made.id, "../a b.png", "PIC");
    assert.equal(up.status, 201);
    assert.match(up.body.receipt, /^\.claude\/uploads\/bina-door\/[A-Za-z0-9_-]{1,80}\/[0-9a-f]{8}-\.\._a b\.png$/);
    assert.equal(fs.readFileSync(path.join(r.d, up.body.receipt), "utf8"), "PIC");
    assert.equal((await put(made.id, "e.png", "")).status, 400, "an empty file is refused");
    assert.equal((await put("local_00000000-0000-0000-0000-000000000000", "a.png", "x")).status, 404, "no such conversation, nothing is kept");
    const page = await fetch(`http://127.0.0.1:${screen}/`).then((x) => x.text());
    assert.match(page, /קלוד קוד/);
    assert.equal((await fetch(`http://127.0.0.1:${screen}/../server.mjs`)).status, 404);
  } finally { p.kill("SIGTERM"); }
});

test("a start that fails (no binary) ends the turn as crashed — the adapter and its other sessions go on", async () => {
  const r = room(), { hub } = hubIn(r, { bin: path.join(r.d, "no-such-claude") });
  const [, b] = hub.create({ text: "hi" });
  const s = hub.get(b.id);
  await until(() => s.events.some((e) => e.type === "turn.end"), 4000, "the failed start's end");
  const end = s.events.find((e) => e.type === "turn.end");
  assert.equal(end.reason, "crashed");
  assert.match(end.error, /ENOENT/);
  assert.equal(s.running, false);
  hub.shutdown();
});

// DGO-4365: the app's CLAUDE_CODE_MAX_TURNS («4 workers' turns at once») reached the CLI, which reads that name as ITS cap of
// steps a message — every message stopped after 4 steps (`terminal_reason: max_turns`). The CLI gets none of the app's knobs.
test("the CLI's environment carries none of the app's CLAUDE_CODE_* knobs and no one's credential", () => {
  const e = cliEnv({ PATH: "/usr/bin", LANG: "he_IL.UTF-8", CLAUDE_CODE_MAX_TURNS: "4", CLAUDE_CODE_MAX_LIVE: "6", CLAUDE_CODE_STATE: "/data/state",
                     CLAUDE_CODE_OAUTH_TOKEN: "x", CLAUDE_CODE_ENTRYPOINT: "sdk", ANTHROPIC_API_KEY: "k", ANTHROPIC_AUTH_TOKEN: "t", CLAUDECODE: "1", AGENT_TOKEN_FILE: "/f" },
                   { HOME: "/data/home", CLAUDE_CONFIG_DIR: "/data/home/.claude", DISABLE_AUTOUPDATER: "1" });
  assert.deepEqual(Object.keys(e).sort(), ["CLAUDE_CONFIG_DIR", "DISABLE_AUTOUPDATER", "HOME", "LANG", "PATH"]);
  assert.equal(e.HOME, "/data/home");
});

// DGO-2907 (the owner, 2026-12-28, msg 8936: «המהירות פה קריטית למוצר»): a «היי» waited 214 s of its 240 for a Claude Code of
// its own to start. One waits ready, in the shape of the person's conversations, and their next one takes it.
const starts = (r) => fs.readFileSync(path.join(r.fake, "args.log"), "utf8").trim().split("\n").map((l) => JSON.parse(l)).filter((a) => a[0] === "-p");
test("ready: the person's new conversation takes the process that waits — nothing is started for it, and it was in no list", async () => {
  const r = room(), { hub } = hubIn(r, { readyFreeMb: 0 });
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  hub.shape = { model: "claude-opus-5-6", effort: "xhigh", mode: "bypassPermissions" };
  hub.warm();
  const w = await until(() => hub.ready(), 8000, "the ready one");
  assert.equal(hub.list(true).length, 0, "no conversation until it is taken");
  assert.equal(starts(r).length, 1);
  const [, other] = hub.create({ text: "a worker's", model: "claude-opus-5-6", effort: "xhigh" });
  assert.notEqual(other.id, w.id, "a worker's message starts its own");
  const [, plain] = hub.create({ text: "another effort", lane: "group", model: "claude-opus-5-6" });
  assert.notEqual(plain.id, w.id, "nor is one of another shape taken");
  const [st, b] = hub.create({ text: "היי", title: "t", lane: "owner", model: "claude-opus-5-6", effort: "xhigh" });
  assert.equal(st, 201);
  assert.equal(b.id, w.id);
  assert.equal(hub.ready(), null);
  const s = hub.get(b.id);
  await until(() => s.rec.turns === 1, 8000, "its turn");
  assert.deepEqual(types(s), ["turn.start", "user", "tool.call", "tool.result", "assistant", "turn.end"]);
  await until(() => hub.get(other.id).rec.turns === 1 && hub.get(plain.id).rec.turns === 1, 8000, "the other two");
  assert.equal(starts(r).length, 3, "the ready one, and the two that did not take it");
  assert.equal(s.summary().title, "t");
  hub.shutdown();
});

test("ready: a conversation a screen opens empty, its words sent after it (Azaria's own way), takes the one that waits", async () => {
  const r = room(), { hub } = hubIn(r, { readyFreeMb: 0 });
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  hub.warm();
  const w = await until(() => hub.ready(), 20000, "the ready one");
  const [st, b] = hub.create({});
  assert.equal(st, 201);
  assert.equal(b.id, w.id);
  const s = hub.get(b.id);
  assert.equal(s.summary().blank, true);
  assert.equal(s.rec.lane, null, "whose it is, its first message says");
  hub.message(s, { text: "היי", lane: "owner" });
  await until(() => s.rec.turns === 1, 20000, "its turn");
  assert.equal(starts(r).length, 1, "nothing was started for it");
  assert.equal(s.rec.lane, "owner");
  assert.deepEqual(hub.shape, { model: null, effort: null, mode: "bypassPermissions" }, "the next one is made in its shape");
  hub.shutdown();
});

test("ready: after a restart with no shape kept, the one that waits is in the shape of the person's last conversation", async () => {
  const r = room(), rec = (n, more) => ({ id: `local_0000000${n}-0000-4000-8000-000000000000`, uuid: `0000000${n}-0000-4000-8000-000000000000`, title: "", turns: 1, started: true, mode: "bypassPermissions", ...more });
  fs.mkdirSync(r.state, { recursive: true });
  fs.writeFileSync(path.join(r.state, "sessions.json"), JSON.stringify({ sessions: [
    rec(1, { lane: "owner", model: "opus", effort: "low", updated_at: "2026-12-28T10:00:00.000Z" }),
    rec(2, { lane: "owner", model: "claude-opus-5-6", effort: "xhigh", updated_at: "2026-12-28T11:36:16.000Z" }),
    rec(3, { lane: "worker", model: "haiku", updated_at: "2026-12-28T11:40:00.000Z" })] }));
  const { hub } = hubIn(r, { readyFreeMb: 0 });
  assert.deepEqual(hub.shape, { model: "claude-opus-5-6", effort: "xhigh", mode: "bypassPermissions" });
  hub.shutdown();
});

test("ready: it is renewed once old, the old one kept until the new one answered; none is kept signed out", async () => {
  const known = { known: true, logged_in: true };
  const r = room(), { hub } = hubIn(r, { readyFreeMb: 0, signin: { known: () => known, markOut: () => {} } });
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  hub.warm();
  const a = await until(() => hub.ready(), 8000, "the first");
  hub.warm();
  assert.equal(starts(r).length, 1, "a fresh one is not started again");
  a.madeAt -= 21 * 60000;
  hub.warm();
  assert.equal(hub.ready(), a, "the old one stands while the new one starts");
  const b = await until(() => hub.ready() !== a && hub.ready(), 8000, "the second");
  assert.equal(a.proc, null, "and is let go then");
  known.logged_in = false;
  hub.warm();
  assert.equal(hub.ready(), null);
  assert.equal(b.proc, null);
  hub.shutdown();
});

test("ready: a taken process counts under maxLive, and its long silence before the message is not a hung turn", async () => {
  const r = room(), { hub } = hubIn(r, { readyFreeMb: 0, maxLive: 1 });
  fs.writeFileSync(path.join(r.fake, "logged"), "1");
  const [, first] = hub.create({ text: "first", lane: "owner" });
  await until(() => hub.get(first.id).rec.turns === 1, 20000, "the first turn");
  hub.round();                                            // too early for the next one (it leaves the message its cores)
  assert.equal(hub.ready(), null);
  const clock = Date.now;
  try { Date.now = () => clock() + 9000; hub.warm(); } finally { Date.now = clock; }
  const w = await until(() => hub.ready(), 20000, "the ready one");
  w.lastOut -= 25 * 60000;                                 // it said nothing for 25 minutes
  const [, b] = hub.create({ text: "slow second", lane: "owner" });
  assert.equal(b.id, w.id);
  assert.equal(hub.get(first.id).proc, null, "the idle one made room");
  hub.round();
  assert.equal(w.interrupting, 0, "its turn is not stopped as hung");
  await until(() => w.rec.turns === 1, 20000, "its turn");
  assert.equal(w.rec.last_end.reason, "done");
  hub.shutdown();
});

test("a session's commands run at nice 10, behind the answer; a hook, which has a deadline, keeps its place", () => {
  const { CLAUDE_CODE_SHELL_PREFIX: low } = lowPrefix();
  assert.ok(low, "low.sh is executable");
  const env = { ...process.env }; delete env.CLAUDE_PROJECT_DIR;
  const here = Number(execFileSync("nice", { env }).toString());
  assert.equal(execFileSync(low, ["echo \"$(nice) a  b\""], { env }).toString(), `${Math.min(19, here + 10)} a  b\n`);
  assert.equal(execFileSync(low, ["nice"], { env: { ...env, CLAUDE_PROJECT_DIR: "/x" } }).toString(), `${here}\n`);
  assert.deepEqual(lowPrefix("/nowhere/low.sh"), {}, "no such file: commands run as before");
});
