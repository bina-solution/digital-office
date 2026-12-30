// How many idle sessions keep a Claude Code process (server.mjs memoryNow + liveCapOf, DGO-2620, DGO-2145, DGO-3322): eight
// with room, four when the machine is tight, two when it is critical — the HP on 12-14 at 283 MB available and the swap
// full, where four idle sessions met the tight cap and nothing was ended.
import test from "node:test";
import assert from "node:assert/strict";
import { memoryNow, liveCapOf } from "../server.mjs";

const meminfo = (availMb, swapTotalMb, swapFreeMb) =>
  `MemTotal: ${8192 * 1024} kB\nMemAvailable: ${availMb * 1024} kB\nSwapTotal: ${swapTotalMb * 1024} kB\n` +
  `SwapFree: ${swapFreeMb * 1024} kB\n`;

test("with room, the full cap", () => {
  const m = memoryNow(meminfo(4000, 6144, 6000));
  assert.equal(m.tight, false);
  assert.equal(m.critical, false);
  assert.equal(liveCapOf(m, 8), 8);
});

test("tight: under the threshold, four", () => {
  const m = memoryNow(meminfo(1500, 6144, 3000));
  assert.equal(m.tight, true);
  assert.equal(m.critical, false);
  assert.equal(liveCapOf(m, 8), 4);
});

test("critical by memory: the HP at 283 MB, two", () => {
  const m = memoryNow(meminfo(283, 6144, 3000));
  assert.equal(m.critical, true);
  assert.equal(liveCapOf(m, 8), 2);
});

test("critical by a full swap on a machine that is short: more than 97% used, two", () => {
  const m = memoryNow(meminfo(1500, 6144, 1));
  assert.equal(m.critical, true);
  assert.equal(liveCapOf(m, 8), 2);
});

test("a full swap beside plenty available is tight, never critical (the Dell, 12-30): four", () => {
  const m = memoryNow(meminfo(8469, 8191, 114));
  assert.deepEqual([m.tight, m.critical, liveCapOf(m, 8)], [true, false, 4]);
});

test("a lower configured cap is never raised", () => {
  assert.equal(liveCapOf({ tight: true, critical: true }, 1), 1);
  assert.equal(liveCapOf({ tight: false, critical: false }, 0), 0);
});

test("an unreadable meminfo is not tight", () => {
  const m = memoryNow("");
  assert.equal(m.tight, false);
  assert.equal(liveCapOf(m, 8), 8);
});
