// DGO-4608 («עזריה מושלם» r08): what a conversation's helpers cost is the conversation's cost. Run: node test_family.mjs
// (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { withHelpers } from "./family.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const cost = (usd) => ({ usd, amount: usd * 4, currency: "₪", rate: 4, text: `₪${(usd * 4).toFixed(2)}`, totalTokens: 10 });
const row = (id, usd, helper_of = null) => ({ id, cost: usd === null ? null : cost(usd), helper_of });
const of = (rows, id) => withHelpers(rows).find((r) => r.id === id).cost;

const rows = [row("p", 1), row("a", 0.5, "p"), row("b", 0.25, "p"), row("a1", 0.25, "a"), row("other", 3)];
const p = of(rows, "p");
check([p.usd, p.text, p.amount], [2, "₪8.00", 8], "its own, its helpers', and the helper's own helper");
check([p.own.usd, p.own.text, p.helpers.count, p.helpers.usd, p.helpers.text], [1, "₪4.00", 3, 1, "₪4.00"], "…and the two parts apart, to say so");
check(of(rows, "a").usd, 0.75, "a helper that opened one carries it too");
check(of(rows, "b"), cost(0.25), "a helper with none: its own price, untouched");
check(of(rows, "other"), cost(3), "a conversation with no helper: untouched");
check(rows[0].cost, cost(1), "the rows it was given are not changed");
check(of([row("p", 1), row("a", null, "p"), row("b", 0, "p")], "p"), cost(1), "helpers that cost nothing change nothing");
check([of([row("p", null), row("a", 2, "p")], "p").usd, of([row("p", null), row("a", 2, "p")], "p").own.usd], [2, 0], "a parent on a free model still says what its helper cost");
check(of([row("x", 1, "y"), row("y", 1, "x")], "x").usd, 2, "two that name each other: each counted once, and it ends");
check(of([row("k", 1, "gone")], "k"), cost(1), "a helper whose parent is not in the list: its own row stands");

const door = readFileSync(path.join(here, "server.mjs"), "utf8");
check(/s\.origin === "subagent" && s\.parentSessionId\) cur\.helperOf = s\.parentSessionId/.test(door), true,
  "the door: only a helper joins — an edited message's fork has a parent too, and is a conversation of its own");
check(/return withHelpers\(\(await live\.sessions\(fresh\)\)\.map\(summary\)\)/.test(door), true, "…and every reader of the list gets the whole");
if (failed) { console.log(`${failed} failed`); process.exit(1); }
console.log("all passed");
