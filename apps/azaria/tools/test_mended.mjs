// DGO-3360 («עזריה מושלם» r06): a conversation is whole before the model is asked again. A tool call that was cut off with no
// answer (a crash, a restart in the middle) gets one that says so, exactly once, and the model is told not to run it
// blindly; an empty answer is asked for (plugins/goal-guard/test/answer.test.mjs) and a picture the model cannot take is
// read for it (plugins/image-reader/test/index.test.mjs). The harness's own function is run here.
// Run: node test_mended.mjs   (exit 1 on a failed check; without the harness it is NOT RUN, never a pass).
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";
const fileOf = (pkg) => {
  const f = (fs.existsSync(PNPM) ? fs.readdirSync(PNPM) : []).map((x) => path.join(PNPM, x, "node_modules", "@deepseek-ai", pkg, "lib", "index.js"))
    .find((x) => x.includes(`+${pkg}@`) && fs.existsSync(x));
  if (!f) { console.error(`No module named '@deepseek-ai/${pkg}' — the harness is not installed here; this test runs in the azaria image`); process.exit(1); }
  return f;
};
const load = (pkg) => import(pathToFileURL(fs.realpathSync(fileOf(pkg))).href);
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  if (!ok) failed += 1;
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
};

const { interruptedTurnClosers } = await load("dsh-session");
const log = (...rows) => rows.map(([type, data, more], i) => ({ seq: i + 1, time: 1000 + i, type, data: { turn: 1, step: 1, ...data }, ...more }));
const asked = (...ids) => ["assistant/message", { message: { role: "assistant", content: ids.map((id) => ({ type: "tool-call", id, name: "bash", arguments: {} })) } }];
const ran = (callId) => ["tool/call", { callId }];
const answered = (callId) => ["tool/result", { message: { role: "tool", source: { kind: "tool", callId } } }, { surfaceOp: "append" }];
const open = [["turn/start", {}], ["step/start", {}]], end = [["step/end", {}], ["turn/end", { reason: { kind: "completed" } }]];
const brief = (events) => events.map((e) => (e.type === "tool/result" ? `${e.data.message.toolCallId} ${e.data.error.code}` : e.type));

check(brief(interruptedTurnClosers(log(...open, asked("a", "b", "c"), ran("a"), answered("a"), ran("b")))), ["b TOOL_OUTCOME_UNKNOWN", "c TOOL_NOT_STARTED", "step/end", "turn/end"],
  "cut off in the middle: every call without an answer gets one, the one that has it is left alone, and the turn is closed");
const said = interruptedTurnClosers(log(...open, asked("b"), ran("b")))[0].data.message;
check([said.isError, /Do not retry blindly/.test(said.content[0].text)], [true, true], "…a command that may have run is said to be unknown, never to be run again blindly");
const first = log(...open, asked("b"), ran("b")), whole = [...first, ...interruptedTurnClosers(first)];
check([brief(interruptedTurnClosers(whole)), brief(interruptedTurnClosers(log(...open, asked("a"), ran("a"), answered("a"), ...end))), interruptedTurnClosers([])], [[], [], []], "a whole conversation, or one that was mended already, is not touched");
check(/const closers = interruptedTurnClosers\(persisted\);\s*if \(closers\.length > 0\) await handle\.append\(closers\);/.test(fs.readFileSync(fileOf("dsh-agent-loop"), "utf8")), true, "…and that is done to every conversation as it is opened, before anything is asked");
process.exit(failed ? 1 : 0);
