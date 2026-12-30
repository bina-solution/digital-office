// DGO-4344 (the owner, 2026-12-27: «לקבוע בכל רגע נתון בהגדרות על איזה מודל כל אחד מהפנים של עזריה»): every face of
// Azaria — default, chat, widget, press, group, live — is read and set in one place (faces.mjs, over engine.mjs's file).
// The real engines on a temp home; the harness's catalog and azaria-group are stood in for. Run: node test_faces.mjs
import http from "node:http";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { createEngines } from "./engine.mjs";
import { createFaces } from "./faces.mjs";

let failed = 0;
const check = (got, want, what) => {
  const ok = JSON.stringify(got) === JSON.stringify(want);
  console.log(`${ok ? "ok  " : "FAIL"} ${what}${ok ? "" : ` — got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`}`);
  if (!ok) failed += 1;
};
const refusal = async (p) => { try { await p; return null; } catch (e) { return [e.status, e.code]; } };

// azaria-group: its settings, as its own API answers them
const grp = { az: { model: "ds", effort: "xhigh" }, writes: [], down: false };
const srv = http.createServer(async (req, res) => {
  let body = ""; for await (const c of req) body += c;
  if (grp.down) return req.socket.destroy();
  if (req.method === "POST") { const b = JSON.parse(body); grp.writes.push(b.azaria); grp.az = { ...grp.az, ...b.azaria }; }
  res.writeHead(200, { "content-type": "application/json" });
  res.end(JSON.stringify({ settings: { azaria: grp.az }, models: [{ v: "opus", d: "Claude · claude-opus-5-6" }, { v: "ds", d: "DeepSeek · deepseek-flash" }] }));
});
await new Promise((r) => srv.listen(0, "127.0.0.1", r));

const home = mkdtempSync(path.join(tmpdir(), "faces-"));
const apps = [{ id: "bina-claude" }, { id: "claude-code" }];
const lists = { "bina-claude": [{ id: "claude-opus-5-6" }, { id: "claude-sonnet-5-6" }], "claude-code": [{ id: "claude-opus-5-6" }] };
const engines = createEngines({ home, tokenOf: async () => "t", ownerLane: "owner" });
engines.catalogOf = async (app) => lists[app] || null;
const ds = { provider: "deepseek", model: "deepseek-flash" };
const cat = { default: { ...ds, reasoningEffort: "high" }, groups: [{ id: "deepseek", name: "DeepSeek", models: [{ id: "deepseek-flash", reasoning: { efforts: [{ id: "low" }, { id: "high" }] } }, { id: "DeepSeek-Pro" }] }] };
const office = [];
const faces = createFaces({ engines, apps: () => apps, groupUrl: `http://127.0.0.1:${srv.address().port}`,
  readMs: 60000,   // the fake group answers in its own time on a busy machine: past the product's 3 s it read as «no model»
  rpc: async () => cat, setOfficeModel: async (c) => { office.push(c); cat.default = { provider: c.provider, model: c.model, ...(c.effort ? { reasoningEffort: c.effort } : {}) }; } });
const kept = () => JSON.parse(readFileSync(engines.file, "utf8"));
const DS = { engine: "azaria", ...ds, effort: "high" };

console.log("— nothing was ever set");
let f = await faces.read();
check(Object.keys(f), ["default", "chat", "widget", "press", "group", "live"], "all six are there");
check([f.default, f.chat, f.press], [DS, { ...DS, follow: true }, { ...DS, follow: true }], "the default is the harness's; a face with no model of its own follows it");
check(f.live, { engine: "claude", app: "bina-claude" }, "Live opens where it always did, until it is chosen");
check(f.group, { engine: "azaria", ...ds, effort: "xhigh" }, "the group's own short name («ds») is read as the model it stands for");

console.log("— the default");
f = await faces.set({ engine: "claude", app: "claude-code", model: "claude-opus-5-6", effort: "xhigh" });
check([f.default, f.widget.follow, f.widget.app], [{ engine: "claude", app: "claude-code", model: "claude-opus-5-6", effort: "xhigh" }, true, "claude-code"], "a Claude app, with its model and level; those that follow move with it");
check([f.group.model, grp.writes.length], ["deepseek-flash", 0], "the group has its own, and is not written");

console.log("— a face of its own, and back");
f = await faces.set({ face: "widget", engine: "azaria", ...ds, effort: "low" });
check([f.widget, f.chat.follow, f.default.app], [{ engine: "azaria", ...ds, effort: "low" }, true, "claude-code"], "the widget alone moves");
f = await faces.set({ face: "live", engine: "claude", app: "bina-claude", model: "claude-sonnet-5-6" });
check(f.live, { engine: "claude", app: "bina-claude", model: "claude-sonnet-5-6" }, "Live on another app's model");
f = await faces.set({ engine: "azaria", ...ds });
check([office.at(-1), f.default, f.widget.effort, f.live.model], [{ engine: "azaria", ...ds }, { engine: "azaria", ...ds }, "low", "claude-sonnet-5-6"], "a new default leaves each face's own model");
f = await faces.set({ face: "widget", follow: true });
check([f.widget, kept().faces.widget], [{ engine: "azaria", ...ds, follow: true }, { follow: true }], "«as the default»");

console.log("— the group");
f = await faces.set({ face: "group", engine: "claude", app: "claude-code", model: "claude-opus-5-6", effort: "high" });
check([grp.az, f.group], [{ model: "claude/claude-opus-5-6", effort: "high" }, { engine: "claude", app: "claude-code", model: "claude-opus-5-6", effort: "high" }], "written to the group in its own words, and read back whole, with its app");
check(engines.handle ? kept().faces.group.app : "", "claude-code", "…and the app is what a caller of «claude» with no app gets");
f = await faces.set({ face: "group", follow: true });
check([grp.az.model, f.group.follow], ["deepseek/deepseek-flash", true], "a group that follows runs on the default");
f = await faces.set({ engine: "claude", app: "bina-claude", model: "claude-sonnet-5-6", effort: "high" });
check([grp.az, f.group.follow], [{ model: "claude/claude-sonnet-5-6", effort: "high" }, true], "…and is written again when the default changes");
grp.az = { model: "ds", effort: "xhigh" };
check((await faces.read()).group, { engine: "azaria", ...ds, effort: "xhigh" }, "«/model ds» in the group itself: read as its own choice, no longer following");
grp.az = { model: "off", effort: "" };
check((await faces.read()).group, { engine: "azaria", ...ds, word: "off" }, "«off» is Azaria herself, on the harness's model");
f = await faces.set({ face: "group", engine: "azaria", provider: "deepseek", model: "DeepSeek-Pro" });
check([grp.az.model, f.group.model], ["deepseek/deepseek-pro", "DeepSeek-Pro"], "a model's own spelling comes back although the group keeps it in small letters");

console.log("— refused, and nothing written");
const before = readFileSync(engines.file, "utf8"), wrote = [grp.writes.length, office.length];
check([await refusal(faces.set({ face: "nose", engine: "azaria", ...ds })), await refusal(faces.set({ face: "chat", engine: "claude", app: "bina-claude-9" })),
       await refusal(faces.set({ face: "chat", engine: "claude", app: "claude-code", model: "claude-sonnet-5-6" })), await refusal(faces.set({ face: "chat", engine: "azaria", provider: "deepseek", model: "nope" })),
       await refusal(faces.set({ face: "chat", engine: "azaria", ...ds, effort: "max" })), await refusal(faces.set({ face: "chat" }))],
  [[400, "face"], [404, "no-app"], [400, "model"], [400, "model"], [400, "model"], [400, "model"]], "an unknown face, app, model of the app, model, level; and no choice at all");
cat.default = null; engines.choose({ engine: "azaria" });
check([await refusal(faces.set({ face: "group", follow: true })), grp.writes.length], [[502, "group"], wrote[0]], "a catalog that was not read is no model: the group is not written «undefined»");
engines.choose({ engine: "claude", app: "bina-claude", model: "claude-sonnet-5-6", effort: "high" });
grp.down = true;
check([(await faces.read()).group, await refusal(faces.set({ face: "group", engine: "azaria", ...ds }))], [null, [502, "group"]], "no group answers: it is not listed, and cannot be set");
check([readFileSync(engines.file, "utf8") === before, grp.writes.length, office.length], [true, ...wrote], "the file, the group and the harness are as they were");

srv.close();
console.log(failed ? `FAILED (${failed})` : "all checks passed");
process.exit(failed ? 1 : 0);
