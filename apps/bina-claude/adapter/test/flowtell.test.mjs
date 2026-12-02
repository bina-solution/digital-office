// flowtell.test.mjs — a Claude turn becomes one bar on dgo:flow:<instance>, through flowpub's command line (DGO-1885).
//   node --test apps/bina-claude/adapter/test/flowtell.test.mjs
// What is asked: the first read is a baseline (a closed turn is never told, an open one only when it ends); a turn
// that opens is a `start` whose span is the turn's own id, so its `end` meets it from any process; the end carries
// the turn's true start as t0; a turn met already closed is an `end` alone — unless it ended before the store
// started watching (a 7-day read is not news); a close while the start is on its way waits for it; a turn is told
// once however many reads return it; one pass makes at most 20 calls, the rest wait; the prompt never travels;
// Esc is ok, an error is failed; no flowpub mounted is nothing; only turns are told.
import test from "node:test";
import assert from "node:assert/strict";
import { APP, createFlowTell } from "../flowtell.mjs";

const SID = (n) => `abc12345-cli-turn-${n}`;
function harness({ mounted = true, defer = false, now = 10_000 } = {}) {
  const calls = [];
  const waiting = [];
  const run = (cmd, args, opts, cb) => {
    calls.push(args.slice(1));
    const answer = () => cb(null, "", "");
    if (defer && args[1] === "start") waiting.push(answer); else answer();
  };
  const ft = createFlowTell({ flowpub: "/opt/dgo/flowpub.py", run, exists: () => mounted, now: () => now });
  return { ft, calls, release: () => waiting.splice(0).forEach((f) => f()) };
}
const turn = (n, extra = {}) => ({ id: `abc12345-cli:turn:${n}`, svc: "סשן abc12345", svcid: "abc12345-cli",
  label: `סבב ${n} · הסוד של הבעלים`, status: "running", s: 10_000 + 1000 * n, e: null, meta: { kind: "turn", turn: n }, ...extra });

test("the first read is a baseline", () => {
  const { ft, calls } = harness();
  ft.observe([turn(1, { status: "success", e: 11_500 }), turn(2)]);
  ft.observe([turn(1, { status: "success", e: 11_500 }), turn(2)]);
  assert.equal(calls.length, 0, "a closed turn is not told, an open one is not started again");
  ft.observe([turn(2, { status: "success", e: 12_600 })]);
  assert.deepEqual(calls[0].slice(0, 6), ["end", APP, "turn", SID(2), "12000", "ok"]);
});

test("a turn's start and end share the turn's own span", () => {
  const { ft, calls } = harness();
  ft.observe([]);
  ft.observe([turn(3)]);
  ft.observe([turn(3)]);
  assert.equal(calls.length, 1);
  assert.deepEqual(calls[0].slice(0, 6), ["start", APP, "turn", "סבב 3 · סשן abc12345", "--span", SID(3)]);
  assert.deepEqual(JSON.parse(calls[0][7]), { session: "abc12345", turn: 3 });
  ft.observe([turn(3, { status: "error", e: 13_900 })]);
  assert.deepEqual(calls[1].slice(0, 6), ["end", APP, "turn", SID(3), "13000", "failed"]);
  ft.observe([turn(3, { status: "error", e: 13_900 })]);
  assert.equal(calls.length, 2, "told once");
});

test("a turn met already closed is an end alone — unless it ended before the store watched", () => {
  const { ft, calls } = harness();
  ft.observe([]);
  ft.observe([turn(4, { status: "canceled", e: 14_200 }), turn(-7, { status: "success", e: 4_000, s: 3_000 })]);
  assert.deepEqual(calls.map((c) => c.slice(0, 6)), [["end", APP, "turn", SID(4), "14000", "ok"]]);
});

test("a close while the start is on its way waits for it", () => {
  const { ft, calls, release } = harness({ defer: true });
  ft.observe([]);
  ft.observe([turn(5)]);
  ft.observe([turn(5, { status: "success", e: 15_300 })]);
  assert.equal(calls.length, 1);
  release();
  assert.deepEqual(calls[1].slice(0, 6), ["end", APP, "turn", SID(5), "15000", "ok"]);
});

test("one pass makes at most 20 calls; the rest are told by the next", () => {
  const { ft, calls } = harness();
  ft.observe([]);
  const many = Array.from({ length: 25 }, (_, i) => turn(100 + i));
  ft.observe(many);
  assert.equal(calls.length, 20);
  ft.observe(many);
  assert.equal(calls.length, 25);
});

test("the prompt never travels, and only turns are told", () => {
  const { ft, calls } = harness();
  ft.observe([]);
  ft.observe([turn(6), { id: "abc12345-cli:tool:x", svc: "סשן abc12345", status: "running", s: 1, e: null, meta: { kind: "tool" } }]);
  assert.equal(calls.length, 1);
  assert.ok(!JSON.stringify(calls).includes("הסוד"));
});

test("no flowpub mounted is nothing", () => {
  const { ft, calls } = harness({ mounted: false });
  ft.observe([]);
  ft.observe([turn(7)]);
  assert.equal(calls.length, 0);
});
