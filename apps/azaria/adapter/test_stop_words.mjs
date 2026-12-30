// test_stop_words.mjs — what the screen says of a turn the DGO stopped, and of a wait before another attempt (DGO-3360).
// The two functions are read out of web/app.js, so this tests the code the screen runs.   Run: node test_stop_words.mjs
import { readFileSync } from "node:fs";

const src = readFileSync(new URL("../web/app.js", import.meta.url), "utf8");
const part = (name) => new RegExp(`\\n  (?:function ${name}\\([\\s\\S]*?\\n  \\}|const ${name} = [^\\n]*)\\n`).exec(src)?.[0] || (console.error(`FAIL no ${name} in web/app.js`), process.exit(1));
const { stopWhy, retryIn } = new Function("L", `${part("secsHe")}${part("stopWhy")}${part("retryIn")}; return { stopWhy, retryIn };`)((he) => he);
let bad = 0;
const check = (ok, what, got) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — ${JSON.stringify(got)}`}`); if (!ok) bad++; };
const end = (reason) => ({ type: "turn.end", reason });
check(stopWhy(end({ kind: "aborted", reason: { kind: "hook", reason: "אותה פעולה חזרה" } })) === "אותה פעולה חזרה", "the DGO's own stop says why", stopWhy(end({ kind: "aborted", reason: { kind: "hook", reason: "אותה פעולה חזרה" } })));
for (const r of [{ kind: "aborted", reason: { kind: "user" } }, { kind: "aborted" }, "cancelled", null, undefined]) check(stopWhy(end(r)) === "", `a person's stop needs no reason (${JSON.stringify(r)})`, stopWhy(end(r)));
const at = "2026-12-28T10:00:00.000Z", now = Date.parse(at), wait = (ms, after = 0) => retryIn({ type: "retry", at, wait_ms: ms }, now + after);
check(/ בעוד .*40/.test(wait(40000)), "a long wait says how long", wait(40000));
check(/ בעוד .*10/.test(wait(40000, 30000)), "…and how much of it is left", wait(40000, 30000));
check(wait(900) === "" && wait(40000, 50000) === "" && retryIn({ type: "retry.start", at, wait_ms: 40000 }, now) === "" && retryIn({ type: "retry", at }, now) === "", "a moment, a wait that is over, and one nobody measured say nothing", wait(900));
console.log(bad ? `FAIL: ${bad}` : "PASS");
process.exit(bad ? 1 : 0);
