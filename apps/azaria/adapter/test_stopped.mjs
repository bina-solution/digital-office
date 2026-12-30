// test_stopped.mjs — a conversation a person stopped stays stopped: a restart of the app takes up every goal that ran, and
// never one whose last turn a person stopped (DGO-3360). The rule is stopped.mjs; the start's own loop is read out of
// server.mjs and run against a harness that answers here. Run: node test_stopped.mjs
import { readFileSync } from "node:fs";
import { stoppedByPerson } from "./stopped.mjs";

let bad = 0;
const check = (got, want, what) => { const ok = JSON.stringify(got) === JSON.stringify(want); console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`); if (!ok) bad += 1; };
const end = (reason) => ({ type: "turn.end", reason }), stop = (kind) => end({ kind: "aborted", reason: { kind } });
const turn = [{ type: "turn.start" }, { type: "user", text: "x" }, { type: "assistant", text: "בודק" }];
check(stoppedByPerson([...turn, stop("user")]), true, "a person's stop is the last thing in it");
check(stoppedByPerson([...turn, stop("user"), { type: "title", title: "a" }]), true, "a title after it is no new start");
check(stoppedByPerson([...turn, stop("disposed")]), false, "the engine going down is nobody's stop");
check(stoppedByPerson([...turn, end("done")]), false, "a turn that ended by itself");
check(stoppedByPerson([...turn, stop("user"), { type: "user", text: "המשך" }]), false, "a message after the stop is a new start");
check(stoppedByPerson([...turn, stop("user"), ...turn, end("done")]), false, "…and so is a turn after it");
check([stoppedByPerson([]), stoppedByPerson(null)], [false, false], "a conversation with nothing read was stopped by nobody");

const src = readFileSync(new URL("./server.mjs", import.meta.url), "utf8");
const from = src.indexOf("async function rearmGoals("), to = src.indexOf("\n}\n", from) + 2;
const events = { ran: [...turn], stopped: [...turn, stop("user")], down: [...turn, stop("disposed")], unread: null, paused: [...turn] };
const resumed = [], said = [];
const rpc = async (m, a) => m === "session/list" ? { items: Object.keys(events).map((sessionId) => ({ sessionId, updatedAt: new Date().toISOString() })) }
  : m === "goals/get" ? { id: `g-${a.agentId}`, revision: 1, phase: a.agentId === "paused" ? "paused" : "active" } : resumed.push(a.agentId);
const snapshotEvents = async (id) => { if (!events[id]) throw new Error("not read"); return events[id]; };
// eslint-disable-next-line no-new-func
await new Function("rpc", "snapshotEvents", "stoppedByPerson", "console", "setTimeout", `${src.slice(from, to)}\nreturn rearmGoals();`)(
  rpc, snapshotEvents, stoppedByPerson, { log: (m) => said.push(m) }, () => {});
check(resumed, ["ran", "down", "unread"], "after a restart: the goals that ran go on, one a person stopped does not, one that cannot be read goes on as before");
check(said.some((m) => /stopped/.test(m) && /not re-armed/.test(m)), true, "…and the log says which was left, and why");
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
