// msg 1895 / DGO-2565: a NEW conversation on Azaria's screen opens with the office's default engine (PUT /v1/engine,
// engine.mjs) when this device has not chosen one — on the HP it opened on Azaria's own model (DeepSeek, msg 2104)
// although the office's default is the Claude app. The function is read out of web/app.js itself, so this tests the
// code the screen runs, not a copy. Run: node test_engine_choice.mjs   (exit 1 on a failed check).
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const src = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web", "app.js"), "utf8");
const body = /\n  function engineChoice\(\) \{[\s\S]*?\n  \}\n/.exec(src)?.[0];
if (!body) { console.error("FAIL could not find engineChoice in web/app.js"); process.exit(1); }

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

// the screen's state and helpers, as engineChoice reads them
function choice({ pick = null, models = null, signedIn = ["bina-claude"], routableIds = ["deepseek"] } = {}) {
  const st = { pick, models };
  const claudeOk = (id) => signedIn.includes(id);
  const routable = (id) => routableIds.includes(id);
  const claudes = () => signedIn.map((id) => ({ id, installed: true, signed_in: true }));
  // eslint-disable-next-line no-new-func
  return new Function("st", "claudeOk", "routable", "claudes", `${body}\nreturn engineChoice();`)(st, claudeOk, routable, claudes);
}

const azariaDefault = { azaria: { default: { provider: "deepseek", model: "deepseek-v4-pro" }, groups: [] } };
const officeClaude = { ...azariaDefault, office_engine: { engine: "claude", app: "bina-claude" } };

check(choice({ models: azariaDefault }), { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro" },
  "no office default (no file): Azaria's own model, as before");
check(choice({ models: officeClaude }), { engine: "claude", app: "bina-claude" },
  "office default «claude» and no choice on the device: the new conversation opens in the Claude app");
check(choice({ models: officeClaude, signedIn: [] }), { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro" },
  "office default «claude» but the app is not signed in: Azaria's own, not a conversation that cannot start");
check(choice({ models: { ...azariaDefault, office_engine: { engine: "azaria", app: null } } }),
  { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro" }, "office default «azaria»: Azaria's own");
check(choice({ models: officeClaude, pick: { engine: "azaria", provider: "deepseek", model: "x" } }),
  { engine: "azaria", provider: "deepseek", model: "x" }, "a choice made on this device still wins");
check(choice({ models: officeClaude, signedIn: ["bina-claude", "bina-claude-2"],
  pick: { engine: "claude", app: "bina-claude-2" } }), { engine: "claude", app: "bina-claude-2" },
  "a device's own Claude app choice still wins");

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
