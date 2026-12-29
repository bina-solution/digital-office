// DGO-4344 (the owner, msg 8549: «כל הרעיון היה שאוכל להגדיר פה את המודלים»): the settings write
// a face's model — POST /ui/model, the default's when no face is named (faces.mjs, over the door's real engine file). A model of Azaria's catalog goes first (the door's own write, server.mjs
// setOfficeModel: the harness's default, put back the way an operator does it) and the office's engine becomes
// Azaria's own; a refusal changes nothing. A Claude app makes that app the office's engine, and its own model stays
// the app's. Run: node test_office_model.mjs   (exit 1 on a failed check)
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

process.env.DSH_TRUST_PROXY_AUTH_HEADER = "x-test-signed-in";
process.env.BINA_CLAUDE_API = "http://127.0.0.1:9";
process.env.BINA_DS_UI_PEERS = "none.invalid";
const { createUi } = await import("./ui.mjs");
const { createFaces } = await import("./faces.mjs");

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};

const office = mkdtempSync(path.join(tmpdir(), "office-"));
const apps = [{ id: "bina-claude", key: "", api: "http://127.0.0.1:9", container: "c1" },
              { id: "bina-claude-2", key: "2", title: { he: "קלוד קוד" }, api: "http://127.0.0.1:9", container: "c2" }];
const CATALOG = { default: { provider: "deepseek", model: "deepseek-v4-pro" }, groups: [{ id: "deepseek", models: [{ id: "deepseek-v4-pro", reasoning: { efforts: [{ id: "high" }] } }] }] };
let engine = { engine: "claude", app: "bina-claude" }, written = [], chosen = [], refuse = null;
const handle = createUi({ listSessions: async () => [], snapshotEvents: async () => [], prompt: async () => {}, refreshList: () => {},
                          rpc: async () => ({ groups: [] }), office, claudeApps: () => apps, claudeToken: async (app) => `tok-${app}`,
                          faces: (now) => createFaces({ apps: now, rpc: async () => CATALOG, groupUrl: "http://127.0.0.1:9",
                            engines: { current: () => engine, face: () => null, catalogOf: async () => null, choose: (b) => { chosen.push(b); engine = b; } },
                            setOfficeModel: async (b) => { if (refuse) throw refuse; written.push(b); } }) });

async function call(method, p, body) {
  const chunks = body === undefined ? [] : [Buffer.from(JSON.stringify(body))];
  const req = { method, socket: { remoteAddress: "127.0.0.1" }, on() {},
                headers: { "x-test-signed-in": "owner", "sec-fetch-site": "same-origin", ...(body !== undefined ? { "content-type": "application/json" } : {}) },
                async *[Symbol.asyncIterator]() { for (const c of chunks) yield c; } };
  const res = { status: 0, text: "", writeHead(s) { this.status = s; }, end(t) { this.text = t ? String(t) : ""; }, write() {} };
  const u = new URL(p, "http://x");
  await handle(req, res, u.pathname, u.searchParams);
  let data = null;
  try { data = JSON.parse(res.text); } catch { /* not JSON */ }
  return { status: res.status, data };
}
const reset = () => { written = []; chosen = []; refuse = null; engine = { engine: "claude", app: "bina-claude" }; };

// ── a model of Azaria's: the harness's default is written, and the office's engine follows it
reset();
const a = await call("POST", "/ui/model", { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro", effort: "high" });
check([a.status, written, chosen, engine.engine], [200, [{ engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro", effort: "high" }], [{ engine: "azaria" }], "azaria"],
  "a model of the catalog is written for the whole office, and the office's engine becomes Azaria's own");
check([a.data.faces.default.model, a.data.faces.chat.follow], ["deepseek-v4-pro", true], "the answer names every face's model, as the door reads it back");

// ── the door refuses it: nothing changed — no engine moved, and the answer is a refusal
reset();
const why = Object.assign(new Error("the office's default was not saved"), { status: 502, code: "model/not-saved" });
refuse = why;
const b = await call("POST", "/ui/model", { engine: "azaria", provider: "deepseek", model: "deepseek-v4-pro" });
check([b.status, chosen, engine], [502, [], { engine: "claude", app: "bina-claude" }], "a write the door refused moves nothing, the engine stays where it was");

// ── the catalog's own refusal (a model it does not hold, a level its model has not): 400, nothing written
reset();
const c = await call("POST", "/ui/model", { engine: "azaria", provider: "deepseek", model: "nope" });
check([c.status, chosen], [400, []], "a model the catalog does not hold is refused as a request, with the engine untouched");

// ── no model, no engine: refused before anything is written
reset();
const d = await call("POST", "/ui/model", { engine: "azaria", provider: "deepseek" });
const e = await call("POST", "/ui/model", { engine: "azaria" });
check([d.status, e.status, written, chosen], [400, 400, [], []], "a request without a model writes nothing");

// ── a Claude app: that app becomes the office's engine; its own model is the app's
reset();
const f = await call("POST", "/ui/model", { engine: "claude", app: "bina-claude-2" });
check([f.status, chosen, written, engine], [200, [{ engine: "claude", app: "bina-claude-2" }], [], { engine: "claude", app: "bina-claude-2" }],
  "a Claude app of the office becomes the office's engine, and no harness model is written");
const g = await call("POST", "/ui/model", { engine: "claude", app: "bina-claude-9" });
check([g.status, chosen.length], [404, 1], "an app that is not this office's is refused, and the engine stays");
const h = await call("POST", "/ui/model", { engine: "nobody" });
check([h.status, written, chosen.length], [400, [], 1], "an engine that is neither of the two is refused");

const g2 = await call("GET", "/ui/model");
check([g2.status, Object.keys(g2.data.faces)], [200, ["default", "chat", "widget", "press", "group", "live"]], "…and GET says them all (the widget asks before each message)");

// ── the screen: the settings give every face a row that opens the one model sheet, whose pick goes to the door
const web = readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "web", "app.js"), "utf8");
const table = /\n  const FACES = \{[\s\S]*?\n  \};\n/.exec(web)?.[0] || "";
check([...table.matchAll(/\n    (\w+): \{ name:/g)].map((m) => m[1]), ["default", "chat", "widget", "press", "group", "live"], "a row for every face the door knows");
check(/v\.startsWith\("face:"\)\) \{ st\.pop = "models"; st\.popId = null; st\.popFace = v\.slice\(5\);/.test(web), true, "a row opens the model sheet for its face");
check(/api\("model", \{ method: "POST", body: JSON\.stringify\(\{ face, \.\.\.pick \}\) \}\)/.test(web), true, "the pick is written through POST /ui/model, with its face");

console.log(failed ? `FAILED (${failed})` : "all checks passed");
process.exit(failed ? 1 : 0);
