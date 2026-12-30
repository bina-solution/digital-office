// DGO-3934 (msg 6838): the session list says what keeps a conversation working — its goal and how far into its
// rounds, and messages waiting in its queue — and its row menu can stop a working conversation or pause its goal.
// goalIn/queueIn are read out of web/app.js itself (the code the screen runs).
// Run: node test_session_controls.mjs   (exit 1 on a failed check).
import { mkdtempSync, readFileSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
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
// the harness's own word is «complete» (the live list, 2026-12-29: active, paused, blocked, complete)
check(/הושלם/.test(goalIn({ goal: { objective: "x", phase: "complete" } })), "a finished goal is not shown as one that drives");
const menuCode = part(/\n  const goalHeld = [\s\S]*?\n    : `[^\n]*\n/, "the row's menu");
const menu = new Function("esc", "L", "ic", "fullUi", "outTarget", "officialClaude", `${menuCode}\nreturn ROW_ACTIONS;`)(esc, L, ic, () => "#", "_blank", () => "#");
const row = (engine, more) => menu({ id: "a", engine, ...more });
check(["azaria", "claude"].every((e) => /stop-row/.test(row(e, { running: true })) && !/stop-row/.test(row(e, { running: false }))),
  "a working conversation of either engine can be stopped from its menu, an idle one offers no stop");
const goalMenu = (phase) => row("azaria", { goal: { objective: "x", phase } });
check(/השהיית הגול/.test(goalMenu("active")) && /המשך הגול/.test(goalMenu("paused")) && /המשך הגול/.test(goalMenu("blocked")) && !/goal-pause/.test(goalMenu("complete")),
  "an active goal is paused, one that waits is resumed, a finished one offers neither");
check(goalIn({ goal: null }) === "" && goalIn({}) === "", "no goal: no badge");
check(/queue-in/.test(queueIn({ queue: 3 })) && /3 בתור/.test(queueIn({ queue: 3 })), "a queue row: how many wait");
check(queueIn({ queue: 0 }) === "" && queueIn({}) === "", "an empty queue: no badge");
check(/goalIn\(s\)/.test(part(/\n      <span class="m">[^\n]*\n?/, "")) || src.includes("${state}${liveIn(s)}${goalIn(s)}${queueIn(s)}"),
  "the row prints both badges");
check(/data-act="stop-row"/.test(src) && /data-act="goal-pause"/.test(src), "the row menu offers stop and goal pause");
check(/async function stopRow\(/.test(src) && /async function goalToggle\(/.test(src), "both act through the adapter's endpoints");
check(/goal\/\$\{act\}/.test(src) && /sessions\/\$\{encodeURIComponent\(id\)\}\/cancel/.test(src), "…the same endpoints the sheet uses");
check(/\.row \.m \.goal-in/.test(css) && /\.row \.m \.queue-in/.test(css), "app.css styles both badges");

// THROUGH THE SCREEN'S OWN DOOR: until 2026-12-29 ui.mjs dropped the goal from the row and had no goal route, so none
// of the above reached the screen, while every check here passed on rows it had made up itself.
process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi } = await import("./ui.mjs");
const calls = [];
let harnessGoal = { id: "g1", revision: 7, phase: "active" };
const handle = createUi({
  listSessions: async () => [{ id: "session-1", title: "x", running: true, updated_at: "2026-12-24T10:00:00Z", goal: { objective: "לסיים את הדוח", phase: "active", rounds: 2, max_rounds: 12 } },
    { id: "session-2", title: "y", updated_at: "2026-12-24T10:00:00Z", goal: null }],
  snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {}, office: mkdtempSync(path.join(tmpdir(), "controls-")), claudeApps: () => [{ id: "bina-claude", key: "", title: null, api: "http://127.0.0.1:9", container: "c1" }], claudeToken: async () => "t",
  rpc: async (m, a) => { calls.push([m, a]); if (m === "goals/get") return harnessGoal; if (m === "goals/pause") return { ...harnessGoal, phase: "paused" }; if (m === "goals/resume") return { ...harnessGoal, phase: "active" }; return { groups: [] }; },
});
const server = http.createServer(async (req, res) => { const u = new URL(req.url, "http://x"); if (!(await handle(req, res, u.pathname, u.searchParams))) { res.writeHead(404); res.end(); } });
await new Promise((r) => server.listen(0, "127.0.0.1", r));
const ask = async (p, method = "GET") => {
  const r = await fetch(`http://127.0.0.1:${server.address().port}/ui/${p}`, { method, headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", "content-type": "application/json" }, ...(method === "POST" ? { body: "{}" } : {}) });
  return { status: r.status, body: await r.json().catch(() => null) };
};
const rows = (await ask("sessions")).body.sessions;
const r1 = rows.find((s) => s.id === "session-1"), r2 = rows.find((s) => s.id === "session-2");
check(/2\/12/.test(goalIn(r1)) && /goal-pause/.test(menu(r1)) && goalIn(r2) === "" && !/goal-pause/.test(menu(r2)), "the row the door serves carries its goal to the badge and the menu");
const paused = await ask("sessions/session-1/goal/pause", "POST"), resumed = await ask("sessions/session-1/goal/resume", "POST");
const ref = { agentId: "session-1", ref: { id: "g1", revision: 7 } };
check(paused.status === 200 && paused.body.goal.phase === "paused" && resumed.body.goal.phase === "active"
  && ["goals/pause", "goals/resume"].every((m) => calls.some(([n, a]) => n === m && JSON.stringify(a) === JSON.stringify(ref))), "the door pauses and resumes the harness's goal");
harnessGoal = null;
check((await ask("sessions/session-2/goal/pause", "POST")).status === 404 && (await ask("sessions/session-1/goal/clear", "POST")).status === 404, "no goal, or an act the screen does not offer: refused");
server.close();

if (failed) { console.log(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
process.exit(0);
