// DGO-4605 (requirement r01): a person's stop ends the turn, and what waits in line stays and waits — it is neither lost
// nor sent by itself. Measured live on 2026-12-28 (a message queued, a stop, 20 s later: idle, one message waiting); held
// here on the harness's OWN functions, cut out of its bundles in the image, so a new harness that stops otherwise is seen:
//   1. the door's stop (session/cancel) asks the agent to keep its inbox;
//   2. the agent's cancel, asked so, aborts the turn, clears nothing and wakes nothing.
// What the screen then says («מחכה לשליחה», with «שליחה») is adapter/test_queue_strip.mjs's.
// Where the harness is not installed the test ends as NOT RUN («No module named …», exit 1), never as a pass.
// Run: node test_stop_keeps_queue.mjs   (in the azaria image)
import fs from "node:fs";
import path from "node:path";

const PNPM = "/opt/bina/harness/profile/node_modules/.pnpm";
const bundle = (name) => {
  const d = (fs.existsSync(PNPM) ? fs.readdirSync(PNPM) : []).find((x) => x.startsWith(`@deepseek-ai+${name}@`));
  if (!d) { console.error(`No module named '@deepseek-ai/${name}' — the harness is not installed here; this test runs in the azaria image`); process.exit(1); }
  return fs.readFileSync(path.join(PNPM, d, "node_modules", "@deepseek-ai", name, "lib", "index.js"), "utf8");
};
let failed = 0;
const check = (ok, what) => { if (!ok) failed++; console.log(`${ok ? "ok  " : "FAIL"} ${what}`); };

const door = bundle("dsh-api-session-controller");
check(/\bagent\.cancel\(\{ kind: "user" \}, \{ keepInbox: true \}\)/.test(door), "the door's stop is a person's, and keeps what waits in line");

const loop = bundle("dsh-agent-loop"), from = loop.indexOf("\tcancel(cause, options = {}) {"), to = loop.indexOf("\n\t}\n", from);
check(from > 0 && to > from, "the agent's cancel is where this test reads it");
if (from > 0 && to > from) {
  const agent = new Function(`return { ${loop.slice(from, to + 3)} };`)();
  const stop = (options) => {
    const seen = { cleared: 0, cause: undefined, woke: 0 };
    Object.assign(agent, {
      inbox: { clear: () => { seen.cleared++; } },
      phase: { kind: "running", wakeRequested: false, abort: { abort: (cause) => { seen.cause = cause; } } },
      wakeDriver: () => { seen.woke++; },
    });
    agent.cancel({ kind: "user" }, options);
    return { ...seen, wake: agent.phase.wakeRequested };
  };
  const kept = stop({ keepInbox: true });
  check(kept.cause?.kind === "user", "the running turn is aborted, by the person");
  check(kept.cleared === 0, "what waits in line is not cleared");
  check(kept.woke === 0 && kept.wake === false, "and nothing is woken to send it");
  check(stop({}).cleared === 1, "(a stop that does not ask to keep it does clear it: the option is what holds)");
}
console.log(failed ? `${failed} check(s) failed` : "all checks passed");
process.exit(failed ? 1 : 0);
