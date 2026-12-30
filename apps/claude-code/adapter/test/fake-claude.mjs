#!/usr/bin/env node
// fake-claude.mjs — a stand-in for the Claude Code CLI in the adapter's tests (DGO-4336), speaking the shapes measured on
// the real 2.1.355 (ci-artifacts/dgo-4336/NOTES.md): `auth status --json`, `auth login --claudeai` on a terminal (the URL,
// «Paste code here if prompted >», the CLI's words for a refused code), `auth logout`, and `-p` stream-json with the control
// protocol (initialize, set_model, set_permission_mode, interrupt) and the CLI's own queue (priority next/later).
// Its state is a folder: FAKE_CLAUDE_DIR/logged (present = signed in), args.log (one line per start).
// A message's words steer it: «slow» takes 4 s (an interrupt ends it), «crash» exits mid-turn, «limit» is refused 429.
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";

const DIR = process.env.FAKE_CLAUDE_DIR || "/tmp/fake-claude";
fs.mkdirSync(DIR, { recursive: true });
const LOGGED = path.join(DIR, "logged");
const argv = process.argv.slice(2);
fs.appendFileSync(path.join(DIR, "args.log"), JSON.stringify(argv) + "\n");
const out = (o) => process.stdout.write(JSON.stringify(o) + "\n");
const signedIn = () => fs.existsSync(LOGGED);

if (argv[0] === "--version") { console.log("2.1.355 (Claude Code)"); process.exit(0); }
if (argv[0] === "auth" && argv[1] === "status") {
  // a CLI that does not answer in time (a loaded host, DGO-4453): a file named `silent` makes it exit without a word
  if (fs.existsSync(path.join(DIR, "silent"))) process.exit(1);
  console.log(JSON.stringify(signedIn()
    ? { loggedIn: true, authMethod: "claude.ai", apiProvider: "firstParty", email: "owner@example.test", subscriptionType: "max", loginExpiresAt: new Date(Date.now() + 30 * 86400000).toISOString() }
    : { loggedIn: false, authMethod: "none", apiProvider: "firstParty" }));
  process.exit(0);
}
if (argv[0] === "auth" && argv[1] === "logout") { fs.rmSync(LOGGED, { force: true }); console.log("Successfully logged out"); process.exit(0); }
if (argv[0] === "auth" && argv[1] === "login") {
  if (!process.stdout.isTTY) { console.log("Couldn't start the local listener"); process.exit(1); }
  process.stdout.write("Opening browser to sign in…\r\nIf the browser didn't open, visit: https://claude.ai/oauth/authorize?FAKEabcdefghijklmnopqrstuvwxyz0123456789ABCDE\r\n\r\nPaste code here if prompted > ");
  const rl = readline.createInterface({ input: process.stdin });
  rl.on("line", (code) => {
    if (code.trim() === "GOOD_CODE_1234567890#state") {
      fs.writeFileSync(LOGGED, "1");
      process.stdout.write("\r\nFinishing sign-in…\r\nLogin successful.\r\n");
      process.exit(0);
    }
    process.stdout.write("\r\nFinishing sign-in…\r\nCouldn't log in: That code wasn't accepted. It may be incomplete, expired, already used, or from an earlier sign-in attempt. Sign in again to get a new code.\r\n");
    process.exit(1);
  });
  setTimeout(() => process.exit(1), 60000);
} else if (argv[0] === "-p" && argv[argv.indexOf("--output-format") + 1] === "json") {
  // one answer and out (words.mjs): the text on stdin, one JSON object on stdout
  const text = fs.readFileSync(0, "utf8");
  out(signedIn() ? { type: "result", is_error: false, result: `echo: ${text}` } : { type: "result", is_error: true, result: "Not logged in · Please run /login" });
} else if (argv[0] === "-p") {
  const flag = (n) => { const i = argv.indexOf(n); return i >= 0 ? argv[i + 1] : null; };
  const sid = flag("--session-id") || flag("--resume");
  let model = flag("--model") === "sonnet" ? "claude-sonnet-5-6" : "claude-opus-5-6";
  let mode = flag("--permission-mode") || "default";
  const replay = argv.includes("--replay-user-messages");
  // as measured on 2.1.355: every turn opens with an init, then (with --replay-user-messages) the echo of the message it
  // took in, its uuid as sent; the result's queued_turn_count is 0 even with messages waiting
  const queue = [];                         // [{ text, uuid }]
  let turn = null;                          // { text, timer, done }
  // a file named `left` in its folder: a resumed conversation first ends a turn of its own, over a background task's
  // notice, with nothing said — before it takes in the message (measured on 2.1.355, 2026-12-29 18:04Z)
  let left = argv.includes("--resume") && fs.existsSync(path.join(DIR, "left"));
  const startNext = () => {
    if (turn || !queue.length) return;
    if (left) {
      left = false;
      out({ type: "system", subtype: "init", session_id: sid, model, permissionMode: mode, claude_code_version: "2.1.355" });
      out({ type: "result", subtype: "success", is_error: false, result: "", duration_ms: 20, usage: { input_tokens: 0, output_tokens: 0 }, queued_turn_count: 0 });
      return void setTimeout(startNext, 200);
    }
    const { text, uuid } = queue.shift();
    turn = { text };
    out({ type: "system", subtype: "init", session_id: sid, model, permissionMode: mode, claude_code_version: "2.1.355" });
    if (replay) out({ type: "user", message: { role: "user", content: text }, parent_tool_use_id: null, uuid, isReplay: true });
    if (!signedIn()) {
      out({ type: "assistant", message: { role: "assistant", content: [{ type: "text", text: "Not logged in · Please run /login" }] }, error: "authentication_failed", api_error: "no_credential", parent_tool_use_id: null });
      return finish({ is_error: true, result: "Not logged in · Please run /login", api_error: "no_credential", terminal_reason: "api_error" });
    }
    if (/limit/.test(text)) {
      const resets = Math.floor(Date.now() / 1000) + 3600;
      out({ type: "rate_limit_event", rate_limit_info: { status: "rejected", resetsAt: resets, rateLimitType: "five_hour", utilization: 1 } });
      return finish({ is_error: true, result: "You've hit your session limit", api_error_status: 429 });
    }
    if (/crash/.test(text)) { out({ type: "stream_event", event: { type: "content_block_delta", delta: { type: "text_delta", text: "…" } } }); setTimeout(() => process.exit(3), 100); return; }
    const answer = `echo: ${text}`;
    const speak = () => {
      out({ type: "stream_event", event: { type: "content_block_delta", delta: { type: "text_delta", text: answer.slice(0, 4) } } });
      out({ type: "stream_event", event: { type: "content_block_delta", delta: { type: "text_delta", text: answer.slice(4) } } });
      out({ type: "assistant", message: { role: "assistant", content: [{ type: "tool_use", id: "tu1", name: "Bash", input: { command: "true" } }], usage: { input_tokens: 10, cache_read_input_tokens: 5 } }, parent_tool_use_id: null });
      out({ type: "user", message: { role: "user", content: [{ type: "tool_result", tool_use_id: "tu1", content: "ok", is_error: false }] }, parent_tool_use_id: null });
      // a steer is taken in at the tool's end, inside the turn (measured on 2.1.355, 2026-12-29)
      for (const q of queue.filter((x) => x.next)) { queue.splice(queue.indexOf(q), 1); if (replay) out({ type: "user", message: { role: "user", content: q.text }, parent_tool_use_id: null, uuid: q.uuid, isReplay: true }); }
      out({ type: "assistant", message: { role: "assistant", content: [{ type: "text", text: answer }], usage: { input_tokens: 12, output_tokens: 3 } }, parent_tool_use_id: null });
      // a Stop hook sends it back after its answer, and it adds nothing (the shape read off the real CLI, 2026-12-29)
      if (/sent back/.test(text)) {
        out({ type: "user", message: { role: "user", content: [{ type: "text", text: "Stop hook feedback:\n[stop.sh]: Work left to do" }] }, parent_tool_use_id: null, isSynthetic: true, hook_feedback: true });
        out({ type: "assistant", message: { role: "assistant", content: [{ type: "text", text: "." }], usage: { input_tokens: 12, output_tokens: 1 } }, parent_tool_use_id: null });
      }
      finish({ is_error: false, result: answer });
    };
    turn.timer = setTimeout(speak, /slow/.test(text) ? 4000 : 30);
  };
  const finish = (r) => {
    if (!turn) return;
    clearTimeout(turn.timer);
    turn = null;
    out({ type: "result", subtype: "success", duration_ms: 30, usage: { input_tokens: 12, output_tokens: 3 }, queued_turn_count: 0, ...r });
    setImmediate(startNext);
  };
  readline.createInterface({ input: process.stdin }).on("line", (line) => {
    let m; try { m = JSON.parse(line); } catch { return; }
    if (m.type === "control_request") {
      const r = m.request || {}, ok = (response) => out({ type: "control_response", response: { subtype: "success", request_id: m.request_id, response } });
      if (r.subtype === "initialize") return ok({ models: [
        { value: "default", resolvedModel: "claude-opus-5-6", displayName: "Default", supportsEffort: true, supportedEffortLevels: ["low", "medium", "high", "xhigh", "max"] },
        { value: "opus", resolvedModel: "claude-opus-5-6", displayName: "Opus 5.6", supportsEffort: true, supportedEffortLevels: ["low", "medium", "high", "xhigh", "max"] },
        { value: "haiku", resolvedModel: "claude-haiku-5-5", displayName: "Haiku 5.5", supportsEffort: false } ],
        account: { email: "owner@example.test", subscriptionType: "max" } });
      if (r.subtype === "set_model") { model = r.model === "haiku" ? "claude-haiku-5-5" : r.model; return ok({ model }); }
      if (r.subtype === "set_permission_mode") { mode = r.mode; return ok({ mode }); }
      if (r.subtype === "interrupt") {
        const still = r.cancel_queued ? 0 : queue.length;
        if (r.cancel_queued) queue.length = 0;
        ok({ still_queued: still });
        return finish({ is_error: false, result: "", terminal_reason: "interrupted" });
      }
      if (r.subtype === "cancel_async_message") {            // measured: true with its uuid once, then false
        const i = queue.findIndex((x) => x.uuid === r.message_uuid);
        if (i >= 0) queue.splice(i, 1);
        return ok(i >= 0 ? { cancelled: true, message_uuid: r.message_uuid } : { cancelled: false });
      }
      return out({ type: "control_response", response: { subtype: "error", request_id: m.request_id, error: `unknown ${r.subtype}` } });
    }
    if (m.type === "user") {
      const text = typeof m.message.content === "string" ? m.message.content : "", item = { text, uuid: m.uuid, next: m.priority === "next" };
      if (turn && m.priority === "next") { queue.unshift(item); return; }
      queue.push(item);
      startNext();
    }
  }).on("close", () => { setTimeout(() => process.exit(0), turn ? 200 : 0); });
} else {
  console.error(`fake-claude: ${argv.join(" ")} is not faked`);
  process.exit(2);
}
