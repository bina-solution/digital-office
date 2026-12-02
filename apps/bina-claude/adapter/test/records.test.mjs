// node --test apps/bina-claude/adapter/test/records.test.mjs — a transcript's record never outgrows the adapter (DGO-2188).
// Synthetic records in Claude Code's own shapes; no real session's content.
import { test } from "node:test";
import assert from "node:assert/strict";
import { shrink, bounded, textOf, contextStep, windowOf, ONE_M, STRING_MAX, KEEP_MAX, TEXT_MAX } from "../records.mjs";

const toolUse = (input) => ({ type: "assistant", uuid: "u-1", timestamp: "2026-11-24T10:00:00Z",
  message: { role: "assistant", content: [{ type: "text", text: "writing it" }, { type: "tool_use", id: "toolu_1", name: "Write", input }] } });

test("a record that is not long is returned as it is — the same string, nothing copied", () => {
  const line = JSON.stringify(toolUse({ file_path: "/a/b.txt", content: "x".repeat(1000) }));
  assert.equal(shrink(line), line);
});

test("a 30 MB record: its long string is cut, and everything else of it is still there", () => {
  const big = "א".repeat(15 << 20);                          // 15M Hebrew letters: a two-byte string, as the HP's are
  const line = JSON.stringify(toolUse({ file_path: "/a/b.txt", content: big, mode: "w" }));
  assert.ok(line.length > 15 << 20);
  const small = shrink(line);
  assert.ok(small.length < STRING_MAX * 2 + 2000, `still ${small.length} chars`);
  const r = JSON.parse(small);
  assert.equal(r.type, "assistant");
  assert.equal(r.uuid, "u-1");
  assert.deepEqual(r.message.content[0], { type: "text", text: "writing it" });
  const use = r.message.content[1];
  assert.equal(use.id, "toolu_1");
  assert.equal(use.name, "Write");
  assert.equal(use.input.file_path, "/a/b.txt");
  assert.equal(use.input.mode, "w");                         // what comes AFTER the long string is read too
  assert.equal(use.input.content.length, STRING_MAX + 1);
  assert.ok(use.input.content.startsWith("אאא") && use.input.content.endsWith("…"));
});

test("several long strings in one record, and a short one between them", () => {
  const r = JSON.parse(shrink(JSON.stringify({ a: "a".repeat(200000), k: "kept", b: "b".repeat(300000), n: 7 })));
  assert.equal(r.a.length, STRING_MAX + 1);
  assert.equal(r.b.length, STRING_MAX + 1);
  assert.equal(r.k, "kept");
  assert.equal(r.n, 7);
});

test("the cut never lands inside an escape: a quote, a backslash, a newline, a \\uXXXX at the cut all parse", () => {
  for (const unit of ['"', "\\", "\n", "\u0001", "é\"\\"]) {      // JSON writes these as \" \\ \n \u0001
    for (let pad = 0; pad < 8; pad++) {
      const s = "p".repeat(pad) + unit.repeat(STRING_MAX);        // the cut falls at every phase of the escape
      const line = JSON.stringify({ type: "user", s, after: "still here" });
      const r = JSON.parse(shrink(line));                          // throws if an escape was cut in half
      assert.equal(r.after, "still here");
      assert.ok(r.s.endsWith("…") && r.s.length <= STRING_MAX + 1, `unit ${JSON.stringify(unit)} pad ${pad}`);
      assert.ok(s.startsWith(r.s.slice(0, -1)), "what is kept is the string's own beginning");
    }
  }
});

test("a long string that holds escaped quotes is one string: nothing after it is mistaken for its end", () => {
  const s = ('he said \\"yes\\" and "no" ').repeat(20000);       // quotes and backslashes all through it
  const r = JSON.parse(shrink(JSON.stringify({ s, tail: [1, "two", { three: "3" }] })));
  assert.deepEqual(r.tail, [1, "two", { three: "3" }]);
  assert.ok(s.startsWith(r.s.slice(0, -1)));
});

test("a line that is not JSON stays not JSON (the reader skips it), and never throws here", () => {
  const broken = '{"type":"user","text":"' + "x".repeat(STRING_MAX * 3);      // a write cut mid-record
  assert.doesNotThrow(() => shrink(broken));
  assert.throws(() => JSON.parse(shrink(broken)));
});

test("a 30 MB record is read in well under a second's worth of work, and without a second copy of it", () => {
  const line = JSON.stringify(toolUse({ content: "0123456789".repeat(3 << 20) }));
  global.gc?.();
  const before = process.memoryUsage().heapUsed;
  const t0 = process.hrtime.bigint();
  const small = shrink(line);
  const ms = Number(process.hrtime.bigint() - t0) / 1e6;
  const grew = process.memoryUsage().heapUsed - before;
  assert.ok(ms < 2000, `${ms.toFixed(0)} ms`);
  assert.ok(small.length < 200000);
  assert.ok(grew < 8 << 20, `the heap grew ${(grew / 1048576).toFixed(1)} MB for a 30 MB line`);
});

test("what an event keeps of a tool's arguments: every string cut to KEEP_MAX, the shape kept", () => {
  const b = bounded({ file_path: "/a", content: "c".repeat(50000), edits: [{ old: "o".repeat(9000), n: 1 }], flag: true, none: null });
  assert.equal(b.file_path, "/a");
  assert.equal(b.content.length, KEEP_MAX + 1);
  assert.equal(b.edits[0].old.length, KEEP_MAX + 1);
  assert.equal(b.edits[0].n, 1);
  assert.equal(b.flag, true);
  assert.equal(b.none, null);
  assert.equal(bounded("short"), "short");
  assert.equal(bounded(undefined), undefined);
  // a thousand arguments, or a nest with no end, is bounded too
  assert.equal(Object.keys(bounded(Object.fromEntries(Array.from({ length: 1000 }, (_, i) => [`k${i}`, i])))).length, 200);
  let deep = "leaf"; for (let i = 0; i < 50; i++) deep = { deep };
  assert.doesNotThrow(() => JSON.stringify(bounded(deep)));
});

test("what an event keeps of a text", () => {
  assert.equal(textOf("short"), "short");
  assert.equal(textOf("t".repeat(TEXT_MAX + 5)).length, TEXT_MAX + 1);
  assert.equal(textOf(undefined), undefined);
});

// ── the context a conversation uses (DGO-2575): the app's own rule, over records in Claude Code's shapes ──────────────
const answer = (usage, more = {}) => ({ type: "assistant", uuid: "a-1", isSidechain: false, timestamp: "2026-11-27T10:00:00Z",
  message: { id: "msg_1", role: "assistant", model: "claude-opus-5-5", content: [{ type: "text", text: "done" }], usage }, ...more });
const apiError = (text, more = {}) => ({ type: "assistant", uuid: "e-1", isSidechain: false, isApiErrorMessage: true,
  message: { id: "e", role: "assistant", model: "<synthetic>", content: [{ type: "text", text }],
             usage: { input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 } }, ...more });

test("an answer's context is its input: input + cache read + cache write — its output is not counted", () => {
  assert.equal(contextStep(answer({ input_tokens: 3, cache_read_input_tokens: 400000, cache_creation_input_tokens: 12000, output_tokens: 900 })), 412003);
  assert.equal(contextStep(answer({ input_tokens: 5 })), 5, "a field that is not there is nothing");
});

test("a record that says nothing leaves what was known: a synthetic zero, a subagent, a person, a tool's result, a cost line", () => {
  const zero = { input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0, cache_creation_input_tokens: 0 };
  assert.equal(contextStep(answer(zero, { message: { model: "<synthetic>", content: [{ type: "text", text: "No response requested." }], usage: zero } })), undefined);
  assert.equal(contextStep(answer({ input_tokens: 3, cache_read_input_tokens: 500000 }, { isSidechain: true })), undefined, "a subagent's context is its own");
  assert.equal(contextStep({ type: "user", message: { role: "user", content: "ותתקן" } }), undefined);
  assert.equal(contextStep({ type: "user", message: { role: "user", content: [{ type: "tool_result", tool_use_id: "t", content: "ok" }] } }), undefined);
  assert.equal(contextStep({ type: "cost-state", modelUsage: { "claude-opus-5-5": { inputTokens: 9e6 } } }), undefined);
  assert.equal(contextStep({ type: "system", subtype: "stop_hook_summary" }), undefined);
  assert.equal(contextStep(null), undefined);
  assert.equal(contextStep(apiError("API Error: Overloaded")), undefined, "an error that is not about the length says nothing");
});

test("a compaction is its postTokens, else not known; a prompt too long is not known", () => {
  assert.equal(contextStep({ type: "system", subtype: "compact_boundary", content: "Conversation compacted",
                             compactMetadata: { trigger: "auto", preTokens: 249304, postTokens: 30000 } }), 30000);
  assert.equal(contextStep({ type: "system", subtype: "compact_boundary", compactMetadata: { trigger: "manual", preTokens: 249304 } }), null);
  assert.equal(contextStep({ type: "system", subtype: "compact_boundary" }), null);
  assert.equal(contextStep({ type: "system", subtype: "compact_boundary", compact_metadata: { post_tokens: 777 } }), 777, "the snake-case shape too");
  assert.equal(contextStep(apiError("Prompt is too long")), null);
  assert.equal(contextStep(apiError("API Error: 400 prompt too long: 1012345 tokens > 1000000 maximum", { isApiErrorMessage: undefined, error: "invalid_request" })), null,
    "an error said by `error` rather than isApiErrorMessage");
});

test("a model's window: the catalog's, `[1m]` by name, and nothing for what is not known", () => {
  const models = [{ id: "claude-opus-5-5", window: 1e6 }, { id: "claude-haiku-4-5-20251001", window: 200000 }, { id: "claude-x", window: null }];
  assert.equal(windowOf("claude-opus-5-5", models), 1e6);
  assert.equal(windowOf("claude-haiku-4-5-20251001", models), 200000);
  assert.equal(windowOf("claude-opus-4-6[1m]", []), ONE_M);
  assert.equal(windowOf("claude-opus-4-6", models), null, "an id the catalog does not hold");
  assert.equal(windowOf("claude-x", models), null, "a catalog entry with no window");
  assert.equal(windowOf("claude-opus-5-5", null), null, "a catalog that could not be read");
  assert.equal(windowOf(null, models), null, "no model on the record");
  assert.equal(windowOf("", models), null);
});

test("Opus and Sonnet 4.6 run at Claude Code's 200K though the catalog says 1M: the million only by `[1m]`", () => {
  const models = [{ id: "claude-opus-4-6", window: 1000000 }, { id: "claude-sonnet-4-6", window: 1000000 }, { id: "claude-opus-4-7", window: 1000000 }];
  assert.equal(windowOf("claude-opus-4-6", models), 200000, "Claude Code's table: window 200000, maximum_window 1e6");
  assert.equal(windowOf("claude-sonnet-4-6", models), 200000);
  assert.equal(windowOf("claude-opus-4-6[1m]", models), ONE_M, "the opt-in, by its name");
  assert.equal(windowOf("claude-opus-4-7", models), 1000000, "a native 1M model is the catalog's");
  assert.equal(windowOf("claude-opus-4-6", [{ id: "claude-opus-4-6", window: 150000 }]), 150000, "a catalog that says less is believed");
  assert.equal(windowOf("claude-opus-4-6", []), null, "…and one that does not hold it still says nothing");
});
