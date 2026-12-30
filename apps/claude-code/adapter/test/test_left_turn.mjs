// test_left_turn.mjs — a turn the CLI runs by itself, before it takes a message in, is not that message's end (DGO-3683).
// 2026-12-29 18:04Z, msg 9419: a conversation resumed after hours first ended an empty turn over a background task's
// notice; the door said «turn.end» for his message, and the group was told «ended with nothing said» a minute after he
// asked, while Claude had just begun. The real hub, the fake CLI.   node --test adapter/test/test_left_turn.mjs
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createHub } from "../claude.mjs";

const FAKE = path.join(path.dirname(fileURLToPath(import.meta.url)), "fake-claude.mjs");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const until = async (fn) => { for (const end = Date.now() + 120000; Date.now() < end; await sleep(20)) if (fn()) return true; return false; };

function hubIn(d) {
  const dir = (n) => { fs.mkdirSync(path.join(d, n), { recursive: true }); return path.join(d, n); };
  fs.chmodSync(FAKE, 0o755);
  fs.writeFileSync(path.join(dir("fake"), "logged"), "1");
  return createHub({ bin: FAKE, env: { ...process.env, FAKE_CLAUDE_DIR: dir("fake"), CLAUDE_CONFIG_DIR: dir("conf") }, office: dir("office"),
    configDir: path.join(d, "conf"), stateDir: dir("state"), signin: { known: () => ({ known: true, logged_in: true }), markOut: () => {} }, ticks: false });
}

test("a Stop hook that sends Claude back is said as `hook`, inside the same turn, live and read back — never as his message", async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "hook-")), hub = hubIn(d);
  try {
    const id = (await hub.create({ text: "be sent back" }))[1].id, s = hub.all().find((x) => x.id === id);
    assert.ok(await until(() => s.events.some((e) => e.type === "turn.end")));
    const got = s.events.filter((e) => e.type !== "delta");
    assert.deepEqual(got.map((e) => e.type), ["turn.start", "user", "tool.call", "tool.result", "assistant", "hook", "assistant", "turn.end"]);
    assert.match(got[5].text, /Work left to do/);
    const dir = path.join(d, "conf", "projects", "p"); fs.mkdirSync(dir, { recursive: true });
    fs.writeFileSync(path.join(dir, `${s.rec.uuid}.jsonl`), [{ type: "user", message: { role: "user", content: "his words" } },
      { type: "user", isMeta: true, message: { role: "user", content: "Stop hook feedback:\n[stop.sh]: Work left to do" } }].map((x) => JSON.stringify(x)).join("\n"));
    assert.deepEqual(hub.transcriptEvents(s.rec).map((e) => e.type), ["user", "hook"], "read back from the transcript, the same");
  } finally { hub.shutdown(); for (const s of hub.all()) if (s.proc) s.proc.kill("SIGKILL"); await sleep(50); fs.rmSync(d, { recursive: true, force: true }); }
});

test("a resumed conversation that first ends a turn of its own: the message's turn ends once, with its answer", async () => {
  const d = fs.mkdtempSync(path.join(os.tmpdir(), "left-")), hub = hubIn(d);
  try {
    const id = (await hub.create({ text: "first words" }))[1].id, s = hub.all().find((x) => x.id === id);
    const ends = () => s.events.filter((e) => e.type === "turn.end").length;
    assert.ok(await until(() => ends() === 1), "an ordinary turn ends as it always did");
    assert.equal(s.unread, null, "its message was taken in");
    s.close();
    fs.writeFileSync(path.join(d, "fake", "left"), "1");
    const from = s.events.length;
    s.send("what about the backup");
    assert.ok(await until(() => s.events.slice(from).some((e) => e.type === "assistant" && /what about the backup/.test(e.text))));
    assert.ok(await until(() => ends() === 2));
    const got = s.events.slice(from).map((e) => e.type).filter((t) => t !== "delta");
    assert.deepEqual(got, ["turn.start", "user", "tool.call", "tool.result", "assistant", "turn.end"], "one turn, and nothing of the one before it");
    assert.equal(s.busy, false);
    assert.equal(s.early, null);
  } finally { hub.shutdown(); for (const s of hub.all()) if (s.proc) s.proc.kill("SIGKILL"); await sleep(50); fs.rmSync(d, { recursive: true, force: true }); }
});
