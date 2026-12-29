// DGO-4537 (the owner, 2026-12-28, msg 8944: «למה עזריה חזר להריץ מעל 6 פקודות בלי הסבר … שלא יקרה שוב»): the model's line
// between commands reaches the person as words, live and read back, and a session silent past three commands is told to speak.
// Run: node apps/claude-code/adapter/test/test_between.mjs
// Against a stand-in CLI that writes the shapes measured on the real 2.1.355 (thinking_display on stdout, thinkingDisplay in
// the transcript) and, as it does, asks the PostToolBatch hook of its --settings after each batch.
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { after, test } from "node:test";
import { isUpdate, reminder } from "../between.mjs";
import { createHub } from "../claude.mjs";

const d = fs.mkdtempSync(path.join(os.tmpdir(), "between-test-"));
for (const s of ["state", "conf", "office"]) fs.mkdirSync(path.join(d, s));
const FAKE = path.join(d, "claude.mjs");
// a message is a JSON list of steps: "word" (an update after empty reasoning), "first" (one with nothing before it), "think" (reasoning, summarized), a number (a batch of that many
// calls), "helper" (a sub-agent's batch), "text"
fs.writeFileSync(FAKE, `#!/usr/bin/env node
import fs from "node:fs"; import readline from "node:readline";
const argv = process.argv.slice(2), flag = (n) => argv[argv.indexOf(n) + 1];
const out = (o) => process.stdout.write(JSON.stringify(o) + "\\n"), sid = flag("--session-id");
const hook = JSON.parse(flag("--settings")).hooks.PostToolBatch[0].hooks[0];
const said = (block, more = {}) => out({ type: "assistant", message: { role: "assistant", content: [block] }, parent_tool_use_id: null, ...more });
const delta = (delta) => out({ type: "stream_event", event: { type: "content_block_delta", delta } });
const ask = async (n, agent) => { const r = await fetch(hook.url, { method: "POST", body: JSON.stringify({ session_id: sid, ...(agent ? { agent_id: "a1" } : {}), hook_event_name: "PostToolBatch", tool_calls: [{ n, note: '"agent_id":"inside a call"', big: "x".repeat(200000) }] }) });
  fs.appendFileSync(${JSON.stringify(path.join(d, "hook.log"))}, (await r.text()) + "\\n"); };
readline.createInterface({ input: process.stdin }).on("line", async (l) => {
  const m = JSON.parse(l);
  if (m.type === "control_request") return out({ type: "control_response", response: { subtype: "success", request_id: m.request_id, response: {} } });
  out({ type: "system", subtype: "init", session_id: sid, model: "claude-opus-5-6" });
  out({ type: "user", message: { role: "user", content: m.message.content }, parent_tool_use_id: null, uuid: m.uuid, isReplay: true });
  for (const s of JSON.parse(m.message.content)) {
    if (s === "word") { said({ type: "thinking", thinking: "", signature: "s" }, { thinking_display: "updates" }); delta({ type: "thinking_delta", thinking: "found it" }); said({ type: "thinking", thinking: "found it\\n\\n", signature: "s" }, { thinking_display: "updates" }); }
    else if (s === "first") { delta({ type: "thinking_delta", thinking: "at once" }); said({ type: "thinking", thinking: "at once", signature: "s" }, { thinking_display: "updates" }); }
    else if (s === "think") said({ type: "thinking", thinking: "private", signature: "s" }, { thinking_display: "summarized" });
    else if (s === "text") said({ type: "text", text: "done" });
    else if (s === "helper") await ask(1, true);
    else { for (let i = 0; i < s; i++) said({ type: "tool_use", id: "t" + Math.random(), name: "Bash", input: { command: "true" } }); await ask(s); }
  }
  out({ type: "result", subtype: "success", is_error: false, result: "done" });
});
`);
fs.chmodSync(FAKE, 0o755);
const hub = createHub({ bin: FAKE, env: { ...process.env, CLAUDE_CONFIG_DIR: path.join(d, "conf") }, office: path.join(d, "office"),
                        configDir: path.join(d, "conf"), stateDir: path.join(d, "state"), ticks: false });
after(() => { hub.shutdown(); hub.between.close(); for (const s of hub.all()) if (s.proc) s.proc.kill("SIGKILL"); fs.rmSync(d, { recursive: true, force: true }); });

async function run(steps) {
  await hub.between.ready;
  fs.writeFileSync(path.join(d, "hook.log"), "");
  const deltas = [], [, made] = hub.create({ lane: "owner" }), s = hub.get(made.id);
  s.subs.add((e) => { if (e.type === "delta") deltas.push(e); });
  hub.message(s, { text: JSON.stringify(steps) });
  for (let i = 0; i < 800 && !s.events.some((e) => e.type === "turn.end"); i++) await new Promise((r) => setTimeout(r, 25));
  assert.ok(s.events.some((e) => e.type === "turn.end"), "the turn ended");
  const told = fs.readFileSync(path.join(d, "hook.log"), "utf8").trim().split("\n").map((l) => JSON.parse(l).hookSpecificOutput?.additionalContext || "");
  return { s, deltas, told };
}

test("the line between commands is words to the person, as it is written and once it is whole", async () => {
  const { s, deltas } = await run(["word", 2, "word", 3, "text"]);
  const shown = s.events.filter((e) => ["assistant", "reasoning", "tool.call"].includes(e.type)).map((e) => (e.type === "assistant" ? (e.update ? "word" : "text") : e.type));
  assert.deepEqual(shown, ["word", "tool.call", "tool.call", "word", "tool.call", "tool.call", "tool.call", "text"]);
  assert.equal(s.events.find((e) => e.update).text, "found it", "without the blank lines it ends with");
  assert.deepEqual(deltas.map((x) => x.kind), ["text", "text"], "live, it is words too — never «חושב»");
  assert.deepEqual((await run(["first", 1, "text"])).deltas.map((x) => x.kind), ["text"], "also when it is the first thing the process writes");
});

test("reasoning that came with its text stays reasoning, and is no word to the person", async () => {
  const { s, told } = await run([2, "think", 2, "text"]);
  assert.deepEqual(s.events.filter((e) => e.type === "reasoning").map((e) => e.text), ["private"]);
  assert.ok(!s.events.some((e) => e.update));
  assert.deepEqual(told, ["", reminder(4)], "two and two more with only a thought between them are four silent ones");
});

test("past three silent commands the next step is told to speak; a word starts the count again", async () => {
  const { told } = await run([3, 1, "word", 3, "helper", 3, "text"]);
  assert.deepEqual(told, ["", reminder(4), "", "", reminder(6)], "never at three, never to a sub-agent, and told again while it stays silent");
  assert.match(reminder(4), /4 commands[\s\S]*do not stop/, "a reminder, never a refusal (msg 6765)");
  assert.deepEqual((await run([3, "text"])).told, [""], "a new turn starts from nothing");
});

test("a conversation read back from the transcript shows the same words", () => {
  const uuid = "11111111-2222-3333-4444-555555555555", dir = path.join(d, "conf", "projects", "x");
  fs.mkdirSync(dir, { recursive: true });
  const row = (block, more) => JSON.stringify({ type: "assistant", message: { role: "assistant", content: [block] }, ...more });
  fs.writeFileSync(path.join(dir, `${uuid}.jsonl`), [row({ type: "thinking", thinking: "" }, { thinkingDisplay: "updates" }), row({ type: "thinking", thinking: "found it\n\n" }, { thinkingDisplay: "updates" }),
    row({ type: "tool_use", id: "t", name: "Bash", input: {} }), row({ type: "thinking", thinking: "private" }, { thinkingDisplay: "summarized" })].join("\n"));
  assert.deepEqual(hub.transcriptEvents({ uuid }).map((e) => [e.type, e.text, e.update]), [["assistant", "found it", true], ["tool.call", undefined, undefined], ["reasoning", "private", undefined]]);
  assert.equal(isUpdate("words", undefined), false, "a display nobody named is not taken for words");
});
