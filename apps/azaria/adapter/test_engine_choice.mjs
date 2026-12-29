// msg 1895 / DGO-2565, DGO-4344: a NEW conversation on Azaria's screen opens on the model the settings give that face of
// Azaria (`faces`, faces.mjs) — on the HP it opened on Azaria's own model (DeepSeek, msg 2104) although the office's
// default is the Claude app — and a model picked for that one conversation comes before it. The function is read out of web/app.js itself, so this tests the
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
function choice({ pick = null, models = null, face = "chat", signedIn = ["bina-claude"], routableIds = ["deepseek"] } = {}) {
  const st = { pick, models, face };
  const claudeOk = (id) => signedIn.includes(id);
  const routable = (id) => routableIds.includes(id);
  const claudes = () => signedIn.map((id) => ({ id, installed: true, signed_in: true }));
  // eslint-disable-next-line no-new-func
  return new Function("st", "claudeOk", "routable", "claudes", `${body}\nreturn engineChoice();`)(st, claudeOk, routable, claudes);
}

const azariaDefault = { azaria: { default: { provider: "deepseek", model: "deepseek-v4-pro" }, groups: [] } };
const officeClaude = { ...azariaDefault, faces: { chat: { engine: "claude", app: "bina-claude", model: "claude-opus-5-6", follow: true }, widget: { engine: "azaria", provider: "deepseek", model: "deepseek-v4-flash", effort: "high" } } };

check(choice({ models: azariaDefault }), { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro" },
  "a door that names no faces: Azaria's own model, as before");
check(choice({ models: officeClaude }), { engine: "claude", app: "bina-claude", model: "claude-opus-5-6" },
  "the settings say Claude: the new conversation opens there, on the model named");
check(choice({ models: officeClaude, face: "widget" }), { engine: "azaria", provider: "deepseek", model: "deepseek-v4-flash", effort: "high" },
  "the widget has a model of its own: it opens on that one, with its level");
check(choice({ models: { ...azariaDefault, faces: { widget: { engine: "azaria", provider: "zai", model: "glm-5" } } }, face: "widget" }).model, "glm-5",
  "…also while its provider cannot be reached: a model he chose stands");
check(choice({ models: officeClaude, signedIn: [] }), { engine: "claude", app: "bina-claude", model: "claude-opus-5-6" },
  "office default «claude» but the app is not signed in, or did not answer: still Claude, and the screen says what is wrong with it");
check(choice({ models: { ...azariaDefault, faces: { chat: { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro", follow: true } } } }),
  { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro" }, "office default «azaria»: Azaria's own");
check(choice({ models: officeClaude, pick: { engine: "azaria", provider: "deepseek", model: "x" } }),
  { engine: "azaria", provider: "deepseek", model: "x" }, "a model picked for this conversation comes first");
check(choice({ models: officeClaude, signedIn: ["bina-claude", "bina-claude-2"],
  pick: { engine: "claude", app: "bina-claude-2" } }), { engine: "claude", app: "bina-claude-2" },
  "…also another Claude app");
check(choice({ models: officeClaude, pick: { engine: "claude", app: "bina-claude-2" } }).app, "bina-claude-2", "…also one that is signed out: his pick is not changed for him");

// DGO-4489 (msg 8813: «משהו החליף בטעות למודל המקומי של דוגמה»): the Claude app did not answer in time, five cloud providers
// refused every request, and the first provider left was a linked office's Ollama. The conversation opened there, 0 turns.
// The owner's rule (msgs 3979, 4613, and again that evening): no automatic move between models on a failure.
const group = (id, model) => ({ id, models: [{ id: model }] });
const refusing = { azaria: { default: { provider: "anthropic", model: "claude-opus-5-5" }, refusingProviders: ["anthropic", "google"],
  groups: [group("anthropic", "claude-opus-5-5"), group("dgo-ollama-examplen", "qwen3.5:4b"), group("dgo-ollama-local", "qwen3.5:4b"), group("google", "gemini-pro-latest")] },
  faces: { chat: { engine: "claude", app: "claude-code", model: "claude-opus-5-6", follow: true } } };
const chosen = { engine: "claude", app: "claude-code", model: "claude-opus-5-6" };
check([["bina-claude"], []].map((signedIn) => choice({ models: refusing, signedIn, routableIds: ["dgo-ollama-examplen", "dgo-ollama-local"] })), [chosen, chosen],
  "his Claude app does not answer and every cloud provider refuses: the choice stands, not the other Claude app and no local model");
const byDefault = { azaria: refusing.azaria };
check(choice({ models: byDefault, routableIds: ["dgo-ollama-examplen", "dgo-ollama-local"] }), { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5" },
  "a default whose provider refuses stands too, and its refusal is said on the screen");
check(choice({ models: { ...byDefault, faces: { chat: { engine: "azaria", provider: "anthropic", model: "claude-opus-5-5", follow: true } } }, routableIds: ["dgo-ollama-examplen"] }).provider, "anthropic",
  "…also when the face follows it");
// nobody chose, and the harness's own default never had a key here: where a new office starts (DGO-3870), not a move on a failure
const keyless = { azaria: { ...refusing.azaria, default: { provider: "openai", model: "gpt-5.3-codex" }, refusingProviders: [] } };
check(choice({ models: keyless, routableIds: ["dgo-ollama-examplen", "google"] }).provider, "google", "a default with no key: the first cloud provider that has one, wherever it is listed");
check(choice({ models: { azaria: { ...keyless.azaria, refusingProviders: ["google"] } }, routableIds: ["dgo-ollama-examplen"] }).provider, "google", "…and it stays there when that one refuses");
check(choice({ models: keyless, routableIds: ["dgo-ollama-examplen", "dgo-ollama-local"] }), { engine: "claude", app: "bina-claude" }, "…with no cloud key: the signed-in Claude app");
check(choice({ models: keyless, signedIn: [], routableIds: ["dgo-ollama-examplen", "dgo-ollama-local"] }).provider, "dgo-ollama-local", "…else this DGO's own computer");
check(choice({ models: keyless, signedIn: [], routableIds: ["dgo-ollama-examplen"] }).provider, "openai", "…and never another office's");
check(choice({ models: refusing, routableIds: ["dgo-ollama-examplen"], pick: { engine: "azaria", provider: "dgo-ollama-examplen", model: "qwen3.5:4b" } }).provider, "dgo-ollama-examplen",
  "a local model he picked by name is his choice");

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1); }
console.log("all checks passed");
