// DGO-3934 (msg 6838): the session list says what keeps a conversation working — its goal and how far into its
// rounds, and messages waiting in its queue — and its row menu can stop a working conversation or pause its goal.
// goalIn/queueIn are read out of web/app.js itself (the code the screen runs).
// Run: node test_session_controls.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web");
const src = readFileSync(path.join(WEB, "app.js"), "utf8");
const css = readFileSync(path.join(WEB, "app.css"), "utf8");
const part = (re, name) => {
  const m = re.exec(src)?.[0];
  if (!m) { console.error(`FAIL could not find ${name} in web/app.js`); process.exit(1); }
  return m;
};
const code = part(/\n  function goalIn\(s\) \{[\s\S]*?\n  \}\n/) + part(/\n  function queueIn\(s\) \{[\s\S]*?\n  \}\n/);
const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const L = (he) => he;
const ic = (n) => `<svg>#${n}</svg>`;
const { goalIn, queueIn } = new Function("esc", "L", "ic", `${code}\nreturn { goalIn, queueIn };`)(esc, L, ic);

let failed = 0;
const check = (ok, what) => { console.log(`${ok ? "ok  " : "FAIL"} ${what}`); if (!ok) failed += 1; };

const goalRow = goalIn({ goal: { objective: "לסיים את הדוח", phase: "active", rounds: 2, max_rounds: 12 } });
check(/goal-in/.test(goalRow) && /גול/.test(goalRow) && /2\/12/.test(goalRow) && /לסיים את הדוח/.test(goalRow),
  "a goal row: phase, rounds of its cap, and the objective in the title");
check(/מושהה/.test(goalIn({ goal: { objective: "x", phase: "paused" } })), "a paused goal says so");
check(goalIn({ goal: null }) === "" && goalIn({}) === "", "no goal: no badge");
check(/queue-in/.test(queueIn({ queue: 3 })) && /3 בתור/.test(queueIn({ queue: 3 })), "a queue row: how many wait");
check(queueIn({ queue: 0 }) === "" && queueIn({}) === "", "an empty queue: no badge");
check(/goalIn\(s\)/.test(part(/\n      <span class="m">[^\n]*\n?/, "")) || src.includes("${state}${liveIn(s)}${goalIn(s)}${queueIn(s)}"),
  "the row prints both badges");
check(/data-act="stop-row"/.test(src) && /data-act="goal-pause"/.test(src), "the row menu offers stop and goal pause");
check(/async function stopRow\(/.test(src) && /async function goalToggle\(/.test(src), "both act through the adapter's endpoints");
check(/goal\/\$\{act\}/.test(src) && /sessions\/\$\{encodeURIComponent\(id\)\}\/cancel/.test(src), "…the same endpoints the sheet uses");
check(/\.row \.m \.goal-in/.test(css) && /\.row \.m \.queue-in/.test(css), "app.css styles both badges");

if (failed) { console.log(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
