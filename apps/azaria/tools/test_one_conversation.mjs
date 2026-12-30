// DGO-4617 («עזריה מושלם» r07, r11): a conversation has one writer, and what stands before it stays the same from turn to
// turn, so the provider reads it from its cache (measured 2026-12-28 on the live conversations: 97.2% of deepseek-flash's
// input, 95.5% of Opus 5.5's). The harness's own functions are run: its writer's claim, its tool order, and its clock.
// The clock tells seconds and not minutes, which costs nothing: it is a message at the END, never a word of the opening.
// Run: node test_one_conversation.mjs   (exit 1 on a failed check; without the harness it is NOT RUN, never a pass).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const APP = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";
const fileOf = (pkg) => {
  const d = (fs.existsSync(PNPM) ? fs.readdirSync(PNPM) : []).find((x) => x.startsWith(`@deepseek-ai+${pkg}@`));
  if (!d) { console.error(`No module named '@deepseek-ai/${pkg}' — the harness is not installed here; this test runs in the azaria image`); process.exit(1); }
  return path.join(PNPM, d, "node_modules", "@deepseek-ai", pkg, "lib", "index.js");
};
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const cut = (src, re, name) => { const m = re.exec(src)?.[0]; if (!m) { console.error(`FAIL could not find ${name} in the harness`); process.exit(1); } return m; };

// ── one writer (r07) ──
const store = fs.readFileSync(fileOf("dsh-session-persistence-jsonl"), "utf8");
class Owned extends Error {} class Exists extends Error {}
const Tracker = new Function("SessionAlreadyOwnedError", "SessionAlreadyExistsError", "SessionPersistenceRevision",
  `${cut(store, /var JsonlBackendTracker = class \{[\s\S]*?\n\};\n/, "the writers' tracker")}return JsonlBackendTracker;`)(Owned, Exists, String);
const t = new Tracker("t"), says = (f) => { try { f(); return "taken"; } catch (e) { return e.constructor.name; } };
check([says(() => t.claimWrite("s")), says(() => t.claimWrite("s")), says(() => t.claimWrite("other"))], ["taken", "Owned", "taken"],
  "a second writer of the same conversation is refused; another conversation is not touched");
t.release({ id: "s", access: "write" }, true);
check(says(() => t.claimWrite("s")), "taken", "…and once the first let go, it can be taken");
check(/acquireWriteLease/.test(store) && /tryLockExclusive\(/.test(store), true, "another process is held off by a lock on the conversation's own file");
const door = ["adapter/server.mjs", "adapter/ui.mjs"].map((f) => fs.readFileSync(path.join(APP, f), "utf8"));
check(door.map((s) => (s.match(/rpc\("session\/fork"/g) || []).length), [1, 1], "the door splits a conversation in two places only: when asked by name, and when he edits a message of his");

// ── the same opening every turn (r11) ──
const prompt = fs.readFileSync(fileOf("dsh-system-prompt"), "utf8");
const { orderTools } = new Function("TOOL_ORDER_REST", `${cut(prompt, /function orderTools\([\s\S]*?\n\}\n/, "orderTools")}${cut(prompt, /function compareNames\([\s\S]*?\n\}\n/, "compareNames")}${
  cut(prompt, /function compareToolNames\([\s\S]*?\n\}\n/, "compareToolNames")}return { orderTools };`)("<unlisted-tools>");
const names = ["write_file", "bash", "read_file", "Zed", "ask"], order = (l) => orderTools(l.map((name) => ({ name })), undefined, new Set(l)).map((x) => x.name);
check(order([...names].reverse()), order(names), "the tools stand in one order, whichever was registered first");

const clock = await import(pathToFileURL(fileOf("dsh-time-context")).href);
let step = null, state = { lastMessageTime: null, lastInjectionTime: null, lastTurnInjectionTime: null, browserTurn: 1, browserTimeZones: [] };
const ctx = { sessionProjections: { register: async () => ({ stateOf: () => state }) }, on: (_, f) => { step = f; }, fiber: { assertActive() {} } };
await clock.apply(ctx, { timeZone: "Asia/Jerusalem" });
const said = [{ role: "user", content: [{ type: "text", text: "hi" }], source: { kind: "user" } }];
const go = () => step({ agent: { session: {} }, turn: 1, step: 1, signal: { aborted: false } }, async () => ({ kind: "accept", system: "SYSTEM", messages: said }));
const one = await go();
check([one.system, one.messages.length, one.messages[0] === said[0], one.messages.at(-1).role], ["SYSTEM", 2, true, "user"], "the time is a message after everything said, and the opening is as it was");
state = { ...state, lastInjectionTime: Date.now() - 60000 };
check((await go()).messages.length, 1, "…and it is not said again a minute later");
if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
