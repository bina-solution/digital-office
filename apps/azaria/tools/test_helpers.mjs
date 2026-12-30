// DGO-4608 («עזריה מושלם» r08): a helper (a sub-agent) takes nothing of its parent's that would let it work on its own —
// no goal, no clock — and when it fails its parent is told. Its cost is held by adapter/test_family.mjs. The harness's own
// functions are run here; the whole path, with a real helper, is tools/fence-bench/run.sh (cases 7–13).
// Run: node test_helpers.mjs   (exit 1 on a failed check; without the harness it is NOT RUN, never a pass).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const APP = path.join(path.dirname(fileURLToPath(import.meta.url)), "..");
const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";
const source = (pkg) => {
  const d = (fs.existsSync(PNPM) ? fs.readdirSync(PNPM) : []).map((x) => path.join(PNPM, x, "node_modules", "@deepseek-ai", pkg, "lib", "index.js")).find((f) => fs.existsSync(f));
  if (!d) { console.error(`No module named '@deepseek-ai/${pkg}' — the harness is not installed here; this test runs in the azaria image`); process.exit(1); }
  return fs.readFileSync(d, "utf8");
};
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};
const cut = (src, name, kind = "function") => { const m = new RegExp(`^(async )?${kind} ${name}\\([\\s\\S]*?\\n\\}\\n`, "m").exec(src)?.[0]; if (!m) { console.error(`FAIL could not find ${name}`); process.exit(1); } return m; };

// ── goals ──
const goals = source("dsh-tool-goal");
const requireDirectHuman = new Function("someOpenTurnEvent", "reject", `${cut(goals, "hasDirectHumanInput")}${cut(goals, "requireDirectHuman")}return requireDirectHuman;`)(
  (x, is) => x.events.some(is), (why) => { throw new Error(why); });
const asks = (origin) => {
  const agent = { id: "a", session: { header: { origin } } };
  try { requireDirectHuman({ agents: new Map([["a", agent]]) }, { agent, events: [{ type: "user/message", data: { source: { kind: "user" } } }] }); return "may"; } catch (e) { return e.message; }
};
check([asks(undefined), /direct human turn/.test(asks("subagent"))], ["may", true], "a conversation a person wrote to may set a goal; a helper may not, whatever its task says");
check(/execute\(args, exec\) \{\s*const execution = goalToolExecution\(ctx, exec\);\s*requireDirectHuman\(ctx, execution\);\s*const goal = ctx\.goals\.create\(/.test(goals), true, "…and the tool that sets one asks that first");

// after a restart the door sets the running goals going again: a helper's copy of one is not among them
const door = fs.readFileSync(path.join(APP, "adapter", "server.mjs"), "utf8"), resumed = [];
const now = new Date().toISOString(), items = [{ sessionId: "parent", updatedAt: now }, { sessionId: "helper", updatedAt: now, origin: "subagent", parentSessionId: "parent" }, { sessionId: "branch", updatedAt: now, parentSessionId: "parent" }];
await new Function("rpc", "stoppedByPerson", "snapshotEvents", "console", `${cut(door, "rearmGoals")}return rearmGoals;`)(async (method, p) => {
  if (method === "session/list") return { items };
  if (method === "goals/get") return { id: `g-${p.agentId}`, revision: 1, phase: "active" };
  if (method === "goals/resume") resumed.push(p.agentId);
}, () => false, async () => [], { log() {} })();
check(resumed, ["parent", "branch"], "after a restart a conversation's goal goes on, and its helper's copy does not");

// ── clocks ──
const profile = fs.readFileSync(path.join(APP, "harness", "profile", "cordis.patch.yml"), "utf8");
const off = (id) => new RegExp(`^- id: ${id}\\n  disabled: true$`, "m").test(profile);
// the agent's own tool for it is in neither bundle this profile loads (0.2.2; the switch that named it fitted nothing and
// went in 76922336a). A bundle that brings it back turns this red, until the profile switches it off again
const bundles = JSON.parse(fs.readFileSync(path.join(APP, "harness", "profile", "package.json"), "utf8")).dsh.profile.bundles;
const patchOf = (b) => fs.readdirSync(PNPM).map((x) => path.join(PNPM, x, "node_modules", ...b.split("/"), "cordis.patch.yml")).find((f) => fs.existsSync(f));
const brings = off("tool-schedule") ? [] : bundles.filter((b) => /^\s*- id: tool-schedule$/m.test(fs.readFileSync(patchOf(b), "utf8")));
check([off("schedule"), bundles.length, brings], [true, 2, []], "the harness's scheduler is off, and no agent, a helper least of all, has a tool for it");
const runForCaller = new Function("delegationDepthOf", "internalError", "ScheduleInputError", `${cut(source("dsh-tool-schedule"), "runForCaller")}return runForCaller;`)((a) => a.depth, () => ({ code: "internal_error" }), Error);
check([await runForCaller({ agent: { depth: 0 } }, [], () => "set"), (await runForCaller({ agent: { depth: 1 } }, [], () => "set")).code], ["set", "subagent_session"], "…and were it on, a helper would be refused");

// ── its failure is its parent's to know ──
const sub = source("dsh-subagent");
const told = new Function("createUserMessage", "boundContextSummary", `${cut(sub, "settlementSummary")}${cut(sub, "createSettlementMessage")}return createSettlementMessage;`)((m) => m, String);
const words = (stopReason, output = [], diagnostic) => told("h", "reader", { stopReason, output, diagnostic }).content.map((c) => c.text).join(" ");
check(["error", "aborted", "max-tokens", "completed"].map((r) => /failed before|stopped before|ran out of room before/.test(words(r))), [true, true, true, false], "a helper that failed, was stopped or ran out of room says so to its parent");
check(["half", "402 no balance"].map((w) => words("error", [{ type: "text", text: "half" }], "402 no balance").includes(w)), [true, true], "…with what it had written and with the reason");
// the reason reaches that notice (harness/customize.sh): the observer keeps it, the captured result carries it
const { observeLocalFailure, captureLocalResult } = new Function("failureMessage", "limitSubagentDiagnostic", "finalAssistantOutput", "epochStopReason",
  `${cut(sub, "observeLocalFailure")}${cut(sub, "captureLocalResult")}return { observeLocalFailure, captureLocalResult };`)((e) => e.message, String, () => [], (events) => events.at(-1)?.reason ?? "completed");
const ended = (reason, error) => {
  const heard = {}, events = [], agent = { ctx: { on: (name, f) => { heard[name] = f; } }, session: { seq: 1, snapshotEvents: () => events } }, activation = { handle: { agent } };
  observeLocalFailure(activation, () => {});
  if (error) heard["agent/error"]({ agent, error });
  const end = { type: "turn/end", seq: 2, reason }; events.push(end); heard["session/event"](agent.session, end);
  return captureLocalResult(activation);
};
check([ended("error", new Error("402 no balance")), ended("completed", new Error("one try failed")), ended("completed")].map((r) => r.diagnostic ?? ""), ["402 no balance", "", ""],
  "the reason a helper failed is in what its parent is told, and a helper that finished carries none");
if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
