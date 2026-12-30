// The background's pace (pace.mjs, DGO-3360): full on a quiet machine, and never more than a fifth of the loop on a slow one.
//   node --test apps/bina-claude/adapter/test/pace.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { pacer } from "../pace.mjs";

const MB = 1 << 20;
// a machine that reads `speed` bytes a millisecond, asked for a tick every second for `s` seconds
function run(speed, s, most = 4 * MB) {
  let t = 0, read = 0, busy = 0, longest = 0;
  const go = pacer(most, { now: () => t });
  while (t < s * 1000) {
    const from = t;
    go((bytes) => { read += bytes; t += bytes / speed; });
    busy += t - from;
    longest = Math.max(longest, s > 30 && from > 30000 ? t - from : 0);
    t = Math.max(t, (Math.floor(from / 1000) + 1) * 1000);
  }
  return { read, share: busy / t, longest };
}

test("a quiet machine reads the whole of it every second, as before", () => {
  const r = run(4 * MB / 150, 60);                       // 4 MB in 0.15 s, measured on the HP
  assert.equal(r.read, 60 * 4 * MB);
});

test("a slow one gives the background a fifth of the loop at most, in short ticks", () => {
  const r = run(4 * MB / 6000, 600);                     // 4 MB in 6 s: the HP at a load of 100
  assert.ok(r.share < 0.22, `share ${r.share}`);
  assert.ok(r.longest <= 260, `a tick of ${r.longest} ms`);
  assert.ok(r.read > 20 * MB, `still read on: ${r.read}`);
});

test("quick again, it reads all of it again", () => {
  let t = 0, speed = 4 * MB / 6000;
  const seen = [], go = pacer(4 * MB, { now: () => t });
  for (let i = 0; i < 200; i++) { if (i === 100) speed = 4 * MB / 150; go((b) => { seen.push(b); t += b / speed; }); t += 1000; }
  assert.equal(seen.at(-1), 4 * MB);
  assert.ok(Math.min(...seen) < MB / 2, "it had read less while slow");
});
