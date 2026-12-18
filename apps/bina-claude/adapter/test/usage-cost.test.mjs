// What a Claude session cost (DGO-3630, usage-cost.mjs): its tokens at the API's list prices, each answer once, and
// its share of the subscription from the week's figure the app samples. No server, no app: files in a temp folder.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { BUCKET_MS, PLANS, createTally, modelKey, planPrice, rateFrom, usdOf } from "../usage-cost.mjs";

const near = (a, b, why) => assert.ok(Math.abs(a - b) < 1e-9, `${why}: ${a} != ${b}`);
const H = 3600000;

test("an answer at the list price — the pricing page's own worked example, and a real line of the HP's", () => {
  // the page: Opus 5.5, 10,000 uncached input + 40,000 cache reads + 15,000 output = $0.04 + $0.008 + $0.30
  near(usdOf("claude-opus-5-5", { input_tokens: 10000, cache_read_input_tokens: 40000, output_tokens: 15000 }), 0.348, "worked example");
  // a line of a transcript on the HP, 2026-12-17: 1-hour cache writes are 2× the input
  near(usdOf("claude-opus-5-5", { input_tokens: 2, cache_creation_input_tokens: 26819, cache_read_input_tokens: 51928, output_tokens: 676,
                                  cache_creation: { ephemeral_1h_input_tokens: 26819, ephemeral_5m_input_tokens: 0 }, speed: "standard" }),
       (2 * 4 + 26819 * 8 + 51928 * 0.2 + 676 * 20) / 1e6, "HP line");
  // a write the breakdown does not place is a 5-minute one (1.25×)
  near(usdOf("claude-sonnet-5-5", { cache_creation_input_tokens: 1e6 }), 2.5, "5-minute write");
  near(usdOf("claude-sonnet-5-5", { cache_read_input_tokens: 1e6 }), 0.1, "Sonnet 5.5 reads at 0.05× (the page, not the skill's $0.20)");
});

test("fast mode, a long Haiku 5.5 prompt, web search and US-only inference", () => {
  near(usdOf("claude-opus-5-5", { input_tokens: 1e6, speed: "fast" }), 8, "fast input");
  near(usdOf("claude-sonnet-5-5", { input_tokens: 1e6, speed: "fast" }), 2, "no fast price: the standard one");
  near(usdOf("claude-haiku-5-5", { input_tokens: 50000, output_tokens: 1000 }), (50000 * 0.1 + 1000 * 0.5) / 1e6, "short prompt");
  near(usdOf("claude-haiku-5-5", { input_tokens: 20000, cache_read_input_tokens: 90000, output_tokens: 1000 }),
       (20000 * 0.5 + 90000 * 0.05 + 1000 * 2.5) / 1e6, "over 100,000 with its reads: the higher prices");
  near(usdOf("claude-opus-5-5", { output_tokens: 0, server_tool_use: { web_search_requests: 3, web_fetch_requests: 9 } }), 0.03, "3 searches; fetches free");
  near(usdOf("claude-opus-5-5", { input_tokens: 1e6, inference_geo: "us" }), 4.4, "US-only ×1.1");
});

test("a model the table does not price is null, never guessed; ids are read as the table names them", () => {
  assert.equal(usdOf("<synthetic>", { input_tokens: 5 }), null);
  assert.equal(usdOf("gpt-5", { input_tokens: 5 }), null);
  assert.equal(usdOf("claude-opus-5-5", null), null);
  assert.equal(modelKey("claude-opus-4-5-20251101"), "claude-opus-4-5");
  assert.equal(modelKey("claude-opus-5-5[1m]"), "claude-opus-5-5");
  assert.equal(modelKey("anthropic.claude-sonnet-5-5"), "claude-sonnet-5-5");
  near(usdOf("claude-opus-4", { input_tokens: 1e6 }), 15, "Opus 4 is not Opus 4.8");
});

const answer = (id, req, at, usage, model = "claude-opus-5-5") =>
  JSON.stringify({ type: "assistant", requestId: req, timestamp: new Date(at).toISOString(), message: { id, model, usage, content: [] } }) + "\n";

test("one answer written as many lines counts once; a transcript is read on from where it stopped", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cost-")), f = path.join(dir, "s.jsonl");
  const t0 = Date.UTC(2026, 11, 17, 10, 0, 0), u = { input_tokens: 1e6 };
  // Claude Code writes one answer as a line per content block, each with the same id and usage (measured: up to 7)
  fs.writeFileSync(f, answer("m1", "r1", t0, u).repeat(7) + JSON.stringify({ type: "user", message: { content: "x" } }) + "\n"
                     + answer("m2", "r2", t0 + 60000, { output_tokens: 1e5 }));
  const tally = createTally();
  near(tally.session([f]).usd, 4 + 2, "m1 once ($4) + m2 ($2)");
  fs.appendFileSync(f, answer("m3", "r3", t0 + BUCKET_MS, u, "claude-sonnet-5-5") + answer("m4", "r4", t0, u, "claude-unknown-9"));
  const s = tally.session([f]);
  near(s.usd, 8, "m3 added on, m1/m2 not read twice");
  assert.deepEqual(s.unpriced, ["claude-unknown-9"]);
  near(tally.spent(t0, t0 + BUCKET_MS), 6, "the first slot");
  near(tally.spent(t0, t0 + 2 * BUCKET_MS), 8, "both slots");
  near(tally.spent(t0 - BUCKET_MS, t0) + tally.spent(t0, t0 + 2 * BUCKET_MS), 8, "back-to-back spans never count a slot twice");
});

test("a session's figure is null until its transcripts are read to their end within the budget, then whole", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cost-")), f = path.join(dir, "s.jsonl");
  const t0 = Date.now();
  let text = "";
  for (let k = 0; k < 50; k++) text += answer("m" + k, "r" + k, t0, { output_tokens: 1000 });
  fs.writeFileSync(f, text);
  const tally = createTally({ chunk: 512 });
  assert.equal(tally.session([f], 1024), null, "a part is never said");
  let s = null;
  for (let k = 0; k < 100 && !s; k++) s = tally.session([f], 1024);
  near(s.usd, 50 * 1000 * 20 / 1e6, "all 50 answers, once each");
});

test("the background read takes only what was written in its window, a budget at a time", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "cost-")), old = path.join(dir, "old.jsonl"), fresh = path.join(dir, "new.jsonl");
  const now = Date.now();
  fs.writeFileSync(old, answer("o", "o", now - 10 * 24 * H, { input_tokens: 1e6 }));
  fs.utimesSync(old, new Date(now - 10 * 24 * H), new Date(now - 10 * 24 * H));
  fs.writeFileSync(fresh, answer("a", "a", now - H, { input_tokens: 1e6 }).repeat(3) + answer("b", "b", now - H / 2, { input_tokens: 1e6 }));
  const tally = createTally({ chunk: 256 });
  let done = false, ticks = 0;
  while (!done && ticks < 100) { done = tally.pump([old, fresh], now - 72 * H, 300); ticks++; }
  assert.ok(done && ticks > 1, `caught up in ${ticks} ticks`);
  near(tally.spent(now - 72 * H, now + BUCKET_MS), 8, "the fresh file's two answers, the old file unread");
});

test("the plan's price: declared, else the public price of the plan the app's figures point to", () => {
  const now = Date.UTC(2026, 11, 17, 23, 0, 0);
  assert.deepEqual(planPrice({ name: "Max", month_usd: 100 }, [], now), { name: "Max", month_usd: 100, estimate: false, why: "declared" });
  // the HP's org: no 5-hour figure since 2026-11-24 — Ultra is the one plan with no 5-hour limit
  const weekNoFive = [{ t: now - 2 * H, sd: 90 }, { t: now - H, sd: 99 }];
  assert.deepEqual(planPrice({ name: "", month_usd: 0 }, weekNoFive, now), { ...PLANS.ultra, estimate: true, why: "no-five-hour-limit" });
  assert.deepEqual(planPrice(null, [...weekNoFive, { t: now, sd: 99, fh: 12 }], now), { ...PLANS.max, estimate: true, why: "five-hour-limit" });
  assert.equal(planPrice(null, [{ t: now - 8 * 24 * H, sd: 5 }], now), null, "nothing in the last 7 days: nothing to go by");
});

test("an API dollar's share of the plan: the week's climb against what the transcripts spent in it", () => {
  const now = Date.UTC(2026, 11, 17, 23, 0, 0);
  // 0 → 50 % over ten hours while the transcripts spent $500 at list prices: the week's quota is $1,000 of API
  const samples = [];
  for (let k = 0; k <= 10; k++) samples.push({ t: now - (10 - k) * H, sd: k * 5 });
  const spent = (a, b) => (b - a) / H * 50;
  const r = rateFrom(samples, spent, 200, { now });
  near(r.quota_week_usd, 1000, "quota");
  near(r.per_api_usd, 200 * 12 * 7 / 365.25 / 1000, "a week of $200 a month over the quota");
  assert.equal(r.climbed_pct, 50);
  // a reset is no climb: its span is not counted on either side
  const reset = [{ t: now - 3 * H, sd: 80 }, { t: now - 2 * H, sd: 95 }, { t: now - H, sd: 2 }, { t: now, sd: 12 }];
  near(rateFrom(reset, spent, 200, { now }).api_usd, 100, "the two climbs' spans, $50 each");
  assert.equal(rateFrom(reset, spent, 200, { now }).climbed_pct, 25);
  assert.equal(rateFrom(samples.slice(0, 2), spent, 200, { now }), null, "5 points: too few for whole percents");
  assert.equal(rateFrom(samples, () => 0, 200, { now }), null, "nothing read: no rate");
  assert.equal(rateFrom(samples, spent, 200, { now: now + 100 * H }), null, "samples older than the window");
});
