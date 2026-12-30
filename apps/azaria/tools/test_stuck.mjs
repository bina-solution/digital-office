// DGO-3360 («עזריה מושלם» r04): a provider that falls silent in the middle of an answer, or drops the line, does not hold
// a conversation for ever — the line is given up, the provider is asked again a bounded number of times, and then the turn
// ends with the reason. The harness's own functions are run here; the whole path, on a scripted provider that really goes
// silent, cuts an answer and cuts a tool call, is tools/fence-bench/run.sh (cases 16–19).
// Run: node test_stuck.mjs   (exit 1 on a failed check; without the harness it is NOT RUN, never a pass).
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

// ── a line that says nothing is given up ──
const { idleWatchdog, timeoutOf } = await load("dsh-timeout");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
{
  const dog = idleWatchdog(undefined, 250, "SILENT"), said = [];
  const line = (async function* () { yield "one"; await sleep(20); yield "two"; await sleep(60000); yield "never"; })();
  const t = Date.now(); let why = null;
  try { for (;;) { const r = await dog.next(line); if (r.done) break; said.push(r.value); } } catch (e) { why = e; }
  check([said, !!why && timeoutOf(dog.signal, "SILENT") !== undefined, Date.now() - t < 20000], [["one", "two"], true, true], "a line that fell silent is given up, and what it had said was heard");
}
{
  const dog = idleWatchdog(undefined, 1500, "SILENT"), said = [];
  const line = (async function* () { for (let i = 0; i < 5; i++) { await sleep(400); yield i; } })();
  try { for (;;) { const r = await dog.next(line); if (r.done) break; said.push(r.value); } } catch { said.push("given up"); }
  check(said, [0, 1, 2, 3, 4], "a slow line that keeps speaking is not: the clock starts again at every word");
}
const door = fs.readFileSync(fileOf("dsh-llm-pi-ai"), "utf8");
const idle = Number(/const DEFAULT_STREAM_IDLE_TIMEOUT_MS = ([\d.e]+);/.exec(door)?.[1]);
check([idle >= 60000 && idle <= 600000, /const result = await watchdog\.next\(iterator\);/.test(door)], [true, true], `every provider's stream is read under that clock (${idle / 60000} minutes)`);
check(/"LLM_STREAM_IDLE_TIMEOUT"\) !== void 0\) throw new LlmError\(`pi-ai stream idle timeout after \$\{streamIdleTimeoutMs\}ms`, "TIMEOUT"/.test(door), true, "…and what it says is TIMEOUT, with how long it waited");

// ── it is asked again, so many times and no more ──
{
  const retry = await load("dsh-llm-retry"), log = [], state = {};
  let hear = null, spec = null;
  const session = { append: (type, data) => { log.push([type, data.retry]); Object.assign(state, spec.apply(state, { type, data })); } };
  const ctx = { sessionProjections: { register: async (s) => { spec = s; return { stateOf: () => state }; } }, on: (name, f) => { if (name === "agent/request-error") hear = f; return () => {}; },
    effect: () => {}, fiber: { uid: 1 }, logger: { warn() {}, info() {} } };
  await retry.apply(ctx, {}, { random: () => 0 });
  const policy = { mode: "normal", maxRetries: 3, initialDelayMs: 1, maxDelayMs: 5, multiplier: 2, jitter: 0, jitterRatio: 0, retryableCodes: ["TIMEOUT", "TRANSPORT"] };
  const ask = (code) => hear({ agent: { session }, turn: 1, step: 1, provider: "p", failure: { code, message: "m" }, retryPolicy: policy, signal: new AbortController().signal }, async () => "the turn ends");
  const got = []; for (let i = 0; i < 4; i++) { const r = await ask("TIMEOUT"); got.push(r?.kind || r); }
  check(got, ["retry", "retry", "retry", "the turn ends"], "a silent provider is asked again a bounded number of times, and then the turn ends");
  check(log.filter(([t]) => t === "llm/retry").map(([, n]) => n), [1, 2, 3], "…and every time is written in the conversation: the screen says why it waits");
  check(await ask("INVALID_REQUEST"), "the turn ends", "a refusal is not asked again");
}

// ── a condensation that failed does not go round in silence ──
// Counted on hp-laptop, 2026-12-29: 82 of 199 failed, and in the three conversations that hold 79 of them every turn that
// followed ended with the same cause in front of the person (no balance; longer than the model's window).
const small = fs.readFileSync(fileOf("dsh-compaction-basic"), "utf8");
check(/if \(retries >= policy\.maxOverflowRetries\) return next\(\);/.test(small), true, "a conversation too long for its model is condensed a bounded number of times…");
check(/context-overflow compaction failed: [\s\S]{0,160}preserving the original request error"\}`\);\s*return next\(\);/.test(small), true, "…and when that fails the turn ends with the provider's own reason");
check(/session\.append\("compaction\/end", \{\s*\.\.\.lifecycle,\s*error: errorChain\(error\)/.test(small), true, "…and the failure is written in the conversation's log");
process.exit(failed ? 1 : 0);
