// DGO-2215: a model's card (/api/show) is asked once per (Ollama, name, digest), not every pass. Measured at Exampleu,
// 2026-11-24: every linked office's llm-routes pass asked every model's card every minute, ~175 /api/show an hour from
// each. This test reads `showOf` and its constants out of llm-routes.mjs itself (the file runs a pass on import, as
// test_preset_pairing.mjs says) and runs it on a stand-in Ollama.
// Run: node test_show_cache.mjs   (exit 1 on a failed check; G72 runs it).
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const src = fs.readFileSync(path.join(HERE, "llm-routes.mjs"), "utf8");
const pick = (re, what) => {
  const m = re.exec(src);
  if (!m) { console.error(`FAIL could not find ${what} in llm-routes.mjs`); process.exit(1); }
  return m[0];
};
const parts = [
  pick(/^const SHOW_TTL_S = .*$/m, "SHOW_TTL_S"),
  pick(/^const shows = .*$/m, "shows"),
  pick(/^async function showOf\([\s\S]*?\n}\n/m, "async function showOf"),
];
const asked = [];
const card = { capabilities: ["completion", "tools"], license: "x".repeat(5000),
               model_info: { "qwen3.context_length": 40960, "general.architecture": "qwen3" } };
const getJson = async (url, body) => { asked.push(`${url} ${body ? body.model : ""}`); return card; };
// eslint-disable-next-line no-new-func
const showOf = new Function("process", "getJson", `${parts.join("\n")}\nreturn showOf;`)({ env: {} }, getJson);

let failed = 0;
const check = (ok, what) => { console.log(`${ok ? "PASS" : "FAIL"} ${what}`); if (!ok) failed += 1; };
const B = "http://ollama.exampleu:9100";
const m1 = { name: "qwen3:1.7b", digest: "aaa" };

for (let i = 0; i < 20; i += 1) await showOf(B, m1, null);
check(asked.length === 1, `twenty passes ask one card once (${asked.length})`);
const kept = await showOf(B, m1, null);
check(kept.capabilities.includes("tools") && kept.model_info["qwen3.context_length"] === 40960
      && !("license" in kept) && !("general.architecture" in kept.model_info),
      "only what is read is kept: capabilities and the context length");
await showOf(B, { name: "qwen3:1.7b", digest: "bbb" }, null);
check(asked.length === 2, "a new digest (the model pulled again) asks again");
await showOf(B, m1, null);
check(asked.length === 3, "…and the older digest was let go");
await showOf("http://ollama.hp-laptop:9101", m1, null);
check(asked.length === 4, "another Ollama's model is its own");
await showOf(B, { name: "nodigest" }, null);
await showOf(B, { name: "nodigest" }, null);
check(asked.length === 6, "a tag with no digest is asked every time, as before");

process.exit(failed ? 1 : 0);
